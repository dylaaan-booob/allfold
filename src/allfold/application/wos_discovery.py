"""Native Web of Science query and export with captured application access."""
from __future__ import annotations

import re
import secrets
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from allfold.application.browser_runtime import BrowserGateway, ElectronDisconnected
from allfold.application.carsi_entry import service_entry
from allfold.browser_diagnostics import format_browser_diagnostic, normalize_browser_diagnostic
from allfold.identifiers import normalize_journal_issn, strong_identifiers
from allfold.models import ProviderWorkEvidence
from allfold.persistence.paper_repository import InvalidPaperState, PaperStorageError
from allfold.persistence.safe_write import ContentChangedError
from allfold.progress import ActivityKind, ActivityUpdate, ProgressEvent
from allfold.providers.provider_http import Cancelled, ProviderBudgetExceeded
from allfold.providers.wos import (
    WoSRecords, parse_tagged, read_export, record_evidence,
)
from allfold.recovery_diagnostics import merge_recovery, normalize_recovery_action, recovery_progress_message


@dataclass(frozen=True)
class WoSQueryResult:
    records: tuple[ProviderWorkEvidence, ...]
    status: str
    limitations: tuple[str, ...]
    total: int | None
    diagnostic: dict | None
    recovery: list | None
    retrieved: int
    reason: str
    batch_limit: int | None


class _WoSExecutionError(ValueError):
    """Failure messages safe to expose in task history."""


class WoSBrowserQuery:
    """Execute an explicit native query without admitting or writing Papers."""

    def __init__(self, login, *, bridge: BrowserGateway, browser_lock, workspace_tasks):
        self.login = login
        self.bridge = bridge
        self.browser_lock = browser_lock
        self.workspace_tasks = workspace_tasks
        self._lock = threading.RLock()
        self._active = None

    def execute(self, *, inputs, service_id: str, query: str, cancel_event: threading.Event,
                workflow_id: str, progress_callback=None, limit: int | None = None,
                records_callback: Callable[[tuple[ProviderWorkEvidence, ...], int, int | None], None] | None = None,
                deadline: float | None = None, followed_issns: tuple[str, ...] | None = None) -> WoSQueryResult:
        """Stream evidence and per-batch raw counts, or collect evidence for the caller."""
        if not isinstance(workflow_id, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,128}', workflow_id):
            raise ValueError('WoS requires a valid workflow identity')
        if not isinstance(query, str) or not query.strip():
            raise ValueError('WoS requires a native query')
        if limit is not None and (type(limit) is not int or limit <= 0):
            raise ValueError('WoS acquisition limit must be a positive integer')
        scope_issns = None if followed_issns is None else frozenset(normalize_journal_issn(issn) for issn in followed_issns)
        if scope_issns == frozenset():
            return WoSQueryResult((), 'empty', (), 0, None, None, 0, 'empty_scope', None)
        saved = inputs.browser
        service = next((candidate for candidate in saved.services if candidate.id == service_id), None)
        if service is None or service.name != 'Web of Science':
            raise ValueError('Choose a saved Web of Science Service')
        access_scope = dict(service_ids=(service.id,), browser=True, workspace=False,
                            authentication=service.access_method == 'carsi')
        owner = registration = task = None
        settled = threading.Event()
        try:
            with self.workspace_tasks.settings_lock:
                inputs.verify(**access_scope)
                if cancel_event.is_set():
                    raise Cancelled('WoS query cancelled before admission')
                if not self.bridge.connected:
                    raise ElectronDisconnected('Electron browser runtime is unavailable')
                prepared = self.login.prepared_authority(saved, service.id)
                if service.access_method == 'manual' and prepared is None:
                    raise ValueError('Open the Manual Web of Science Service with Visit')
                entry = service_entry(service, saved.institution)
                if entry and entry.get('unavailable_reason'):
                    raise ValueError(entry['unavailable_reason'])
                page = prepared.page_id if prepared else None
                owner = self.browser_lock.acquire('wos', scopes={saved.service_scope(service.id)}, shared=True,
                    pages={page} if page is not None else ())
                if owner is None:
                    raise ValueError('Another browser workflow is active')
                with self._lock:
                    if self._active is not None:
                        raise ValueError('WoS is already active or cleaning up')
                    task = dict(id=workflow_id, owner=owner, inputs=inputs, service=service,
                        service_entry=entry, cancelled=cancel_event, revoked=threading.Event(),
                        access_scope=access_scope, pending=None, cleanup_failed=False,
                        progress_callback=progress_callback, records_callback=records_callback,
                        evidence=[], records=WoSRecords() if records_callback is None else None,
                        query=query, limit=limit, deadline=deadline, scope_issns=scope_issns, search_total=None,
                        batch_limit=None, seen_uts=set(), retrieved=0, delivered=0, issues=[],
                        reason='exhausted', waiting_for_user=False,
                        stage='WoS Query',
                        detail='Using prepared WoS page' if page is not None else 'Opening WoS in the shared Browser session')
                    registration = self.workspace_tasks.register_foreground(inputs, **access_scope,
                        cancel=lambda: self._revoke(task), wait=settled.wait, browser_owner=owner)
                    self._active = task
            self._retrieve(task)
            return self._result(task)
        finally:
            confirmed = task is None or not task['cleanup_failed']
            try:
                with self._lock:
                    if owner is not None and confirmed:
                        self.browser_lock.release(owner)
                    if self._active is task and confirmed:
                        self._active = None
            finally:
                if registration is not None and confirmed:
                    registration.release()
                settled.set()

    def _revoke(self, task):
        with self._lock:
            if self._active is task and not task['revoked'].is_set():
                task['revoked'].set()
                notify = self._mark_pending_cancel(task)
            else:
                notify = False
        if notify:
            self.bridge.cancel_workflow(task['id'])

    @staticmethod
    def _mark_pending_cancel(task):
        pending = task['pending']
        if pending is not None and task.get('cancel_sent') is not pending and not pending.done():
            task['cancel_sent'] = pending
            return True
        return False

    def cancel(self, workflow_id: str) -> bool:
        with self._lock:
            task = self._active
            if task is None or task['id'] != workflow_id:
                return False
            task['cancelled'].set()
            notify = self._mark_pending_cancel(task)
        if notify:
            self.bridge.cancel_workflow(workflow_id)
        return True

    def _require_active(self, task):
        if task['cancelled'].is_set():
            raise Cancelled('WoS query cancelled')
        if task['revoked'].is_set():
            raise InvalidPaperState('WoS access authority was revoked')
        task['inputs'].verify(**task['access_scope'])
        self.browser_lock.require(task['owner'])

    def _consume_export(self, task, first, expected, filename, relative, root):
        try:
            text, _ = read_export(filename, relative, root)
            parsed = parse_tagged(text)
        except (ValueError, OSError) as failure:
            # Never echo a filesystem path or arbitrary downloaded content.
            raise _WoSExecutionError('WoS export could not be read') from failure
        issues = list(parsed.issues)
        count = len(parsed.records)
        if count != expected:
            issues.append('batch_count_mismatch')
        if issues:
            # The positional range and framing must both hold before delivery.
            task['issues'].extend(f'{first}-{first + expected - 1}: {issue}' for issue in issues)
            return (), count, False
        records = []
        scope_issns = task['scope_issns']
        for position, raw in enumerate(parsed.records, first):
            try:
                warnings = []
                evidence = record_evidence(raw, warnings=warnings)
            except (ValueError, TypeError):
                issues.append(f'record_{position}_unusable')
                continue
            if scope_issns is not None and scope_issns.isdisjoint(evidence.journal_issns):
                issues.append(f'record_{position}_outside_followed_issns')
                continue
            ut = evidence.external_ids.wos
            if ut in task['seen_uts']:
                issues.append('duplicate_UT_in_query')
            if ut:
                task['seen_uts'].add(ut)
            for warning in warnings:
                for reason in warning['reasons']:
                    if reason not in {'EA_fallback', 'year_only'}:
                        issues.append(f'record_{position}_date:{reason}')
            records.append(evidence)
            if evidence.title is None:
                task['issues'].append(f'record_{position}_missing_title')
        task['issues'].extend(f'{first}-{first + expected - 1}: {issue}' for issue in issues)
        return tuple(records), count, True

    def _electron_call(self, task, action, data):
        with self._lock:
            self._require_active(task)
            inputs = task['inputs']
            with inputs.dispatch(**task['access_scope']):
                if task['deadline'] is not None:
                    remaining = task['deadline'] - time.monotonic()
                    if remaining <= 0:
                        raise ProviderBudgetExceeded('WoS execution budget expired')
                    data['deadline_ms'] = int((time.time() + remaining) * 1000)
                pending = task['pending'] = self.bridge.execute(action, {
                    **data, 'task_id': task['id'], 'workflow_id': task['id'],
                    'service_id': task['service'].id, 'service_scope': inputs.browser.scope,
                    'service_entry': task['service_entry'],
                }, lambda value: self._electron_progress(task, value))
                task['dispatched'] = True
        try:
            while True:
                try:
                    result = pending.result(timeout=0.1)
                    break
                except TimeoutError:
                    if pending.done():
                        result = pending.result()
                        break
                    if task['cancelled'].is_set():
                        self.cancel(task['id'])
        finally:
            with self._lock:
                task['pending'] = None
                if pending.cancelled():
                    task['cleanup_failed'] = True
        if not isinstance(result, dict) or result.get('resource_closed') is False:
            task['cleanup_failed'] = True
            raise RuntimeError('WoS native resource closure was not confirmed')
        if result.get('recovery'):
            task['recovery'] = merge_recovery(task.get('recovery'), result['recovery'])
        self._require_active(task)
        if 'diagnostic' in result:
            diagnostic = normalize_browser_diagnostic(result['diagnostic']) or {}
            task['diagnostic'] = diagnostic or None
            if diagnostic.get('code') == 'canceled':
                raise Cancelled('WoS query cancelled')
            if diagnostic.get('code') in {'timeout', 'cooldown_budget'}:
                raise ProviderBudgetExceeded(format_browser_diagnostic(diagnostic))
            if diagnostic.get('stage') == 'wos_dom' and diagnostic.get('code') == 'server_unexpected_error':
                raise _WoSExecutionError('WoS 服务端异常（Server.unexpectedError），本次运行已终止，请稍后重试。')
            codes = {'control_not_unique', 'control_disabled', 'input_value_mismatch',
                'core_collection_unverified', 'stale_search_results', 'export_range_unverified',
                'download_observer_busy', 'action_expired', 'export_content_unverified', 'unknown_dom_step', 'dom_step_failed'}
            steps = {'openContent', 'configureCustom', 'custom', 'editCustom', 'customReady', 'setCustom', 'saveCustom', 'verifyCustom', 'ready', 'search', 'result', 'exportMenu', 'controlReady', 'plainText', 'dialog',
                'configure', 'contentReady', 'selectContent', 'arm', 'export', 'links'}
            if (diagnostic.get('stage') == 'wos_dom'
                    and diagnostic.get('code') in codes and diagnostic.get('step') in steps):
                raise _WoSExecutionError(f"WoS {action.removeprefix('wos_')} [{diagnostic['step']}]: {diagnostic['code']}.")
            if (diagnostic.get('stage') == 'wos_download'
                    and diagnostic.get('code') in {'download_interrupted', 'download_cancelled',
                        'download_failed', 'download_ambiguous', 'download_not_attributable'}):
                raise _WoSExecutionError(f"WoS export [download]: {diagnostic['code']}.")
            raise _WoSExecutionError(format_browser_diagnostic(diagnostic))
        return result

    def _electron_progress(self, task, value):
        with self._lock:
            if self._active is not task:
                return
            if not self.bridge.connected:
                task['cancelled'].set()
            if task['cancelled'].is_set() or task['revoked'].is_set():
                return
            if isinstance(value.get('waiting_for_user'), bool):
                task['waiting_for_user'] = value['waiting_for_user']
            task['recovery_action'] = normalize_recovery_action(value.get('recovery_action'))
            detail = ('Complete login or verification in BROWSER' if task['waiting_for_user'] else
                      recovery_progress_message(task['recovery_action']))
            self._publish_progress(task, detail)

    def _publish_progress(self, task, detail=None):
        callback = task['progress_callback']
        if callback:
            recovery = task.get('recovery_action')
            kind = (ActivityKind.WAITING if task['waiting_for_user'] or recovery == 'cooldown_wait' else
                    ActivityKind.RETRYING if recovery else ActivityKind.WORKING)
            callback(ProgressEvent(activity=ActivityUpdate(kind=kind, operation='wos',
                source='wos', label=task['stage'], detail=detail or task['detail'])))

    def _retrieve(self, task):
        failure_reason = 'query_failed'
        try:
            self._publish_progress(task)
            query = self._electron_call(task, 'wos_query', {'query': task['query']})
            total, page = query.get('total'), query.get('page_id')
            if type(total) is not int or total < 0 or type(page) is not int or page <= 0:
                raise _WoSExecutionError('Unattributable WoS search result')
            task['search_total'] = total
            limit = query.get('batch_limit')
            if type(limit) is not int or limit < 0 or (total > 0 and limit == 0):
                raise _WoSExecutionError('Invalid native export batch limit')
            task['batch_limit'] = limit
            if total:
                failure_reason = 'export_failed'
                self._export_batches(task, page, total, limit)
        except (Cancelled, ElectronDisconnected):
            task['cancelled'].set()
        except (InvalidPaperState, ContentChangedError):
            task['revoked'].set()
            task['issues'].append('WoS access authority was revoked')
        except ProviderBudgetExceeded:
            task['reason'] = 'timeout'
            task['issues'].append('WoS execution budget expired')
        except _WoSExecutionError as error:
            task['reason'] = failure_reason
            task['issues'].append(str(error))
        except PaperStorageError:
            raise
        except Exception:
            task['reason'] = failure_reason
            task['issues'].append('WoS browser execution failed')
        finally:
            # Query lends this workflow its results Document. Native Futures and
            # connected page release must settle before returning the owner.
            try:
                with self._lock:
                    if task['waiting_for_user']:
                        task.update(waiting_for_user=False, recovery_action=None, detail='Releasing WoS pages')
                        self._publish_progress(task)
            finally:
                if task.get('dispatched'):
                    self._release_pages(task)

    def _release_pages(self, task):
        if not self.bridge.can_settle_resources:
            task['cancelled'].set()
            self.bridge.wait_for_native_drain()
        else:
            try:
                result = self.bridge.execute('release_workflow_pages', {
                    'workflow_id': task['id'], 'task_id': task['id'],
                }).result()
                if not isinstance(result, dict) or type(result.get('released')) is not bool:
                    raise RuntimeError('WoS page cleanup could not be confirmed')
            except ElectronDisconnected:
                task['cancelled'].set()
                self.bridge.wait_for_native_drain()
            except Exception:
                task['cleanup_failed'] = True
        if task['cleanup_failed']:
            task['cancelled'].set()
            task['issues'].append('WoS page cleanup could not be confirmed')

    def _export_batches(self, task, page, total, limit):
        target = total if task['limit'] is None else min(total, task['limit'])
        directory = secrets.token_hex(16)
        for first in range(1, target + 1, limit):
            last = min(first + limit - 1, target)
            with tempfile.TemporaryDirectory(prefix='allfold-wos-') as temporary:
                root = Path(temporary).resolve()
                relative = f'allfold-wos/{directory}/{secrets.token_hex(16)}.txt'
                filename = root / relative
                filename.parent.mkdir(parents=True, exist_ok=True)
                with self._lock:
                    task.update(stage='Official Export', detail=f'Exporting {first}–{last}/{total}',
                                waiting_for_user=False, recovery_action=None)
                    self._publish_progress(task)
                result = self._electron_call(task, 'wos_export', dict(page_id=page,
                    first=first, last=last, download_root=str(root), filename=str(filename)))
                if result.get('filename') != str(filename):
                    raise _WoSExecutionError('Export path did not match the issued batch')
                page = result.get('page_id')
                if type(page) is not int or page <= 0:
                    raise _WoSExecutionError('Unattributable WoS export')
                records, count, verified = self._consume_export(task, first, last - first + 1,
                                                               str(filename), relative, root)
            task['retrieved'] += count
            self._require_active(task)
            callback = task['records_callback']
            if callback is not None and count:
                callback(records, count, total)
            if not verified:
                raise _WoSExecutionError('WoS export did not match its assigned batch')
            if callback is None:
                for record in records:
                    task['records'].add(record)
                task['evidence'].extend(records)
            task['delivered'] += len(records)
        if target < total:
            task['reason'] = 'caller_limit'

    @staticmethod
    def _conflict_keys(record):
        keys = strong_identifiers(record.external_ids)
        # For a DOI-bearing WoS record, PM is evidence until independently confirmed.
        return (frozenset(key for key in keys if key[0] != 'pmid')
                if record.external_ids.doi else keys)

    def _eligible_records(self, task, records):
        union = task['records']
        if not union.conflicts:
            return tuple(records)
        conflicted = {identity for record in records if union.identity_key(record) in union.conflicts
                      for identity in self._conflict_keys(record)}
        return tuple(record for record in records
                     if conflicted.isdisjoint(self._conflict_keys(record)))

    def _result(self, task):
        ledger = task['records']
        records = self._eligible_records(task, task['evidence']) if ledger is not None else ()
        conflicts = ledger.conflicts if ledger is not None else ()
        problems = tuple(dict.fromkeys((*task['issues'],
            *(f'{identity}: conflicting incoming WoS records' for identity in sorted(conflicts)))))
        reason = task['reason']
        if task['cleanup_failed']:
            status, reason = 'cancelled', 'cleanup_unconfirmed'
        elif task['revoked'].is_set():
            status, reason = 'cancelled', 'authority_revoked'
        elif task['cancelled'].is_set():
            status, reason = 'cancelled', 'cancelled'
        elif reason == 'caller_limit':
            status = 'partial'
        elif problems:
            status = 'partial' if (records if ledger is not None else task['delivered']) else 'failed'
            if reason == 'exhausted':
                reason = 'partial_evidence'
        elif task['search_total'] == 0:
            status, reason = 'empty', 'zero_matches'
        else:
            status = 'complete'
        return WoSQueryResult(records, status, problems, task['search_total'],
                              task.get('diagnostic'), task.get('recovery'), task['retrieved'],
                              reason, task['batch_limit'])
