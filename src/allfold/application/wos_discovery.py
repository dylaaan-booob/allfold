"""Native Web of Science Discovery under an admitted parent Run."""
from __future__ import annotations

import re
import secrets
import tempfile
import threading
from contextlib import nullcontext
from pathlib import Path

from allfold.application.browser_runtime import BrowserGateway, ElectronDisconnected
from allfold.application.carsi_entry import service_entry
from allfold.application.integrated_run import IntegratedDiscovery
from allfold.application.run_commit import RunWorkspaceSnapshot
from allfold.application.run_state import RunIdentifierFact, RunJournalFact
from allfold.browser_diagnostics import format_browser_diagnostic, normalize_browser_diagnostic
from allfold.config import ConfigurationError
from allfold.date_range import resolve_date_range
from allfold.identifiers import strong_identifiers
from allfold.persistence.journal_registry import local_candidates
from allfold.persistence.paper_repository import InvalidPaperState
from allfold.persistence.safe_write import ContentChangedError
from allfold.progress import ActivityKind, ActivityUpdate, ProgressEvent
from allfold.providers.integrated import DiscoveryResult, SourceScope
from allfold.providers.wos import (
    WoSRecords, combined_query, compile_wos_query, match_journal, parse_tagged,
    read_export, record_evidence, record_paper,
)
from allfold.recovery_diagnostics import merge_recovery, normalize_recovery_action, recovery_progress_message


class WoSDiscoveryStage:
    def __init__(self, login, *, bridge: BrowserGateway, browser_lock, workspace_tasks=None, on_change=None):
        self.login = login
        self.bridge = bridge
        self.browser_lock = browser_lock
        self.workspace_tasks = workspace_tasks
        self._on_change = on_change or (lambda: None)
        self._lock = threading.RLock()
        self._active = None
        self._observations = None

    def activity(self, workflow_id: str | None) -> tuple[bool, bool]:
        # Presentation can read the captured reference without a lock inversion
        # with progress callbacks into the parent coordinator.
        task = self._active
        if task is None or task['id'] != workflow_id:
            return False, False
        return True, task['waiting_for_user'] and not (task['cancelled'].is_set() or task['revoked'].is_set())

    def take_observations(self, workflow_id: str):
        with self._lock:
            if self._observations is None or self._observations[0] != workflow_id:
                return None, None
            _, diagnostic, recovery = self._observations
            self._observations = None
            return diagnostic, recovery

    def has_unreleased_resources(self, workflow_id: str) -> bool:
        with self._lock:
            return self._active is not None and self._active['id'] == workflow_id

    def execute_stage(self, workspace_snapshot: RunWorkspaceSnapshot, *,
                      cancel_event: threading.Event, workflow_id: str,
                      progress_callback=None, records_callback=None) -> IntegratedDiscovery:
        """Use the parent's Workspace, identity and stop signal in its native worker."""
        if not isinstance(workflow_id, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,128}', workflow_id):
            raise ValueError('WoS Discovery requires a parent Run identity')
        workspace_snapshot.require_active(cancel_event)
        config = workspace_snapshot.config
        saved = workspace_snapshot.wos_access
        if saved is None:
            raise ValueError('Web of Science is not selected for this Run')
        matches = [service for service in saved.services if service.name == 'Web of Science']
        if len(matches) != 1:
            raise ValueError('Save one Web of Science Service in ACCESS, then open Workflows → Login')
        service = matches[0]
        access_scope = dict(service_ids=(service.id,), browser=True,
                            authentication=service.access_method == 'carsi')
        inputs = workspace_snapshot.inputs
        if inputs is not None:
            inputs.verify(**access_scope)
        if not self.bridge.connected:
            raise ValueError('Electron browser runtime is unavailable')

        compiled = compile_wos_query(config.keyword_ast)
        dates = resolve_date_range(config.date_spec)
        query = combined_query(compiled, config.journals, dates.from_date, dates.to_date)
        not_listed, warnings = self._journal_hints(config)
        prepared = self.login.prepared_authority(saved, service.id)
        if service.access_method == 'manual' and prepared is None:
            raise ValueError('Open the Manual Web of Science Service with Visit')
        entry = service_entry(service, saved.institution)
        if entry and entry.get('unavailable_reason'):
            raise ValueError(entry['unavailable_reason'])

        page = prepared.page_id if prepared else None
        owner = registration = task = None
        settled = threading.Event()
        admission = self.workspace_tasks.settings_lock if self.workspace_tasks else nullcontext()
        try:
            with admission:
                owner = self.browser_lock.acquire('wos', scopes={saved.service_scope(service.id)}, shared=True,
                    pages={page} if page is not None else ())
                if owner is None:
                    raise ValueError('Another browser workflow is active')
                with self._lock:
                    if self._active is not None:
                        raise ValueError('WoS is already active or cleaning up')
                    task = dict(id=workflow_id, owner=owner, snapshot=workspace_snapshot, service=service,
                        service_entry=entry, cancelled=cancel_event, revoked=threading.Event(),
                        access_scope=access_scope, pending=None, cleanup_failed=False, progress_callback=progress_callback,
                        evidence=[], records=WoSRecords(), query=query, search_total=None, query_finished=False,
                        seen_uts=set(), batches=[], not_listed=not_listed, warnings=warnings,
                        issues=[], date_warnings=[], journal_counts={}, raw_records=0,
                        unmatched_journal_records=0, matched_journal_records=0, eligible_records=0, no_doi=0,
                        identifiers={identifier: journal for journal in config.journals for identifier in journal.identifiers},
                        waiting_for_user=False, stage='WoS Query',
                        detail='Using prepared WoS page' if page is not None else 'Opening WoS in the shared Browser session')
                    if self.workspace_tasks is not None and inputs is not None:
                        registration = self.workspace_tasks.register_foreground(inputs, **access_scope,
                            cancel=lambda task=task: self._revoke(task), wait=settled.wait, browser_owner=owner)
                    self._active = task
                    self._on_change()
            self._retrieve(task, records_callback)
            return self._discovery(task)
        finally:
            confirmed = task is None or not task['cleanup_failed']
            try:
                with self._lock:
                    if owner is not None and confirmed:
                        self.browser_lock.release(owner)
                    if task is not None and self._active is task:
                        self._observations = (workflow_id, task.get('diagnostic'), task.get('recovery'))
                        task['snapshot'] = None
                        if confirmed:
                            self._active = None
                            self._on_change()
            finally:
                if registration is not None and confirmed:
                    registration.release()
                settled.set()

    def _revoke(self, task):
        with self._lock:
            if self._active is task and not task['revoked'].is_set():
                task['revoked'].set()
                self._on_change()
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
            self._request_cancel(task)
            notify = self._mark_pending_cancel(task)
        if notify:
            self.bridge.cancel_workflow(workflow_id)
        return True

    def check_dispatch_authority(self, cancel_event: threading.Event) -> None:
        # Revocation stops new API dispatch. The native Future still settles
        # with its original owner, including after an Electron disconnect.
        task = self._active
        if task is not None and task['cancelled'] is cancel_event and not self.bridge.connected:
            self._request_cancel(task)

    def _request_cancel(self, task):
        if not task['cancelled'].is_set():
            task['cancelled'].set()
            self._on_change()

    def _current(self, task):
        snapshot = task['snapshot']
        snapshot.require_active(task['cancelled'])
        if task['revoked'].is_set():
            raise InvalidPaperState('WoS access authority was revoked')
        self.browser_lock.require(task['owner'])

    @staticmethod
    def _journal_hints(config):
        not_listed, warnings = {}, []
        try:
            for journal in config.journals:
                candidates = local_candidates(config.journal_registry, journal.key)
                sources = {source['source'] for candidate in candidates
                           if (candidate['issn'], candidate['eissn']) == (journal.issn, journal.eissn)
                           for source in candidate['sources']}
                if not sources & {'SCIE', 'SSCI', 'ESCI', 'AHCI'}:
                    not_listed[journal.key] = journal.name
            if not_listed:
                warnings.append('未列入当前本地 WoS 来源清单（非实时收录核查，仍参与检索）：' +
                                '、'.join(not_listed.values()))
        except ConfigurationError as error:
            not_listed = {}
            warnings.append(f'无法核对本地 WoS 来源清单；仍使用保存的标识检索：{error}')
        return not_listed, warnings

    def _consume_export(self, task, batch, filename, root):
        issues = []
        try:
            text, _ = read_export(filename, batch['relative_name'], root)
            parsed = parse_tagged(text)
            issues.extend(parsed.issues)
            batch['exported'] = len(parsed.records)
            task['raw_records'] += len(parsed.records)
            if len(parsed.records) > batch['expected']:
                issues.append('batch_count_mismatch')
            usable = parsed.records if len(parsed.records) <= batch['expected'] else []
            for position, raw in enumerate(usable, batch['first']):
                ut = ' '.join(raw.get('UT', [])).strip().upper()
                if ut and ut in task['seen_uts']:
                    issues.append('duplicate_UT_in_query')
                if ut:
                    task['seen_uts'].add(ut)
                journal = match_journal(raw, task['identifiers'])
                if journal is not None:
                    task['journal_counts'][journal.key] = task['journal_counts'].get(journal.key, 0) + 1
                if journal is None:
                    task['unmatched_journal_records'] += 1
                    continue
                task['matched_journal_records'] += 1
                try:
                    warnings = []
                    evidence = record_evidence(raw, journal, warnings)
                except (ValueError, TypeError):
                    issues.append(f'record_{position}_unusable')
                    continue
                finally:
                    for warning in warnings:
                        warning['reasons'] = [reason for reason in warning['reasons']
                                              if reason not in {'EA_fallback', 'year_only'}]
                        if not warning['reasons']:
                            continue
                        warning['record_number'] = position
                        task['date_warnings'].append(warning)
                task['eligible_records'] += 1
                batch['eligible'] += 1
                task['evidence'].append(evidence)
                if not evidence.external_ids.doi:
                    task['no_doi'] += 1
                try:
                    paper = record_paper(raw, journal)
                except (ValueError, TypeError):
                    issues.append(f'record_{position}_unusable')
                    continue
                task['records'].add(paper)
            if batch['exported'] != batch['expected']:
                issues.append('batch_count_mismatch')
        except (ValueError, OSError) as failure:
            # Never echo a filesystem path or arbitrary downloaded content.
            issues.append('export_read_failed:' + type(failure).__name__)
        return issues

    def _electron_call(self, task, action, data):
        with self._lock:
            self._current(task)
            inputs = task['snapshot'].inputs
            with inputs.dispatch(**task['access_scope']) if inputs is not None else nullcontext():
                pending = task['pending'] = self.bridge.execute(action, {
                    **data, 'task_id': task['id'], 'workflow_id': task['id'],
                    'service_id': task['service'].id, 'service_scope': task['snapshot'].wos_access.scope,
                    'service_entry': task['service_entry'],
                }, lambda value: self._electron_progress(task, value))
                task['dispatched'] = True
        try:
            result = pending.result()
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
        task['snapshot'].require_active(task['cancelled'])
        if 'diagnostic' in result:
            diagnostic = result['diagnostic']
            task['diagnostic'] = normalize_browser_diagnostic(diagnostic)
            if (isinstance(diagnostic, dict) and diagnostic.get('stage') == 'wos_dom'
                    and diagnostic.get('code') == 'server_unexpected_error'):
                raise ValueError('WoS 服务端异常（Server.unexpectedError），本次运行已终止，请稍后重试。')
            codes = {'control_not_unique', 'control_disabled', 'input_value_mismatch',
                'core_collection_unverified', 'stale_search_results', 'export_range_unverified',
                'download_observer_busy', 'action_expired', 'export_content_unverified', 'unknown_dom_step', 'dom_step_failed'}
            steps = {'openContent', 'configureCustom', 'custom', 'editCustom', 'customReady', 'setCustom', 'saveCustom', 'verifyCustom', 'ready', 'search', 'result', 'exportMenu', 'controlReady', 'plainText', 'dialog',
                'configure', 'contentReady', 'selectContent', 'arm', 'export', 'links'}
            if (isinstance(diagnostic, dict) and diagnostic.get('stage') == 'wos_dom'
                    and diagnostic.get('code') in codes and diagnostic.get('step') in steps):
                raise ValueError(f"WoS {action.removeprefix('wos_')} [{diagnostic['step']}]: {diagnostic['code']}.")
            if (isinstance(diagnostic, dict) and diagnostic.get('stage') == 'wos_download'
                    and diagnostic.get('code') in {'download_interrupted', 'download_cancelled',
                        'download_failed', 'download_ambiguous', 'download_not_attributable'}):
                raise ValueError(f"WoS export [download]: {diagnostic['code']}.")
            raise ValueError(format_browser_diagnostic(result.get('diagnostic')))
        return result

    def _electron_progress(self, task, value):
        with self._lock:
            if self._active is not task:
                return
            self.check_dispatch_authority(task['cancelled'])
            if task['cancelled'].is_set() or task['revoked'].is_set():
                return
            task['waiting_for_user'] = value.get('waiting_for_user') is True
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

    def _retrieve(self, task, records_callback):
        try:
            self._publish_progress(task)
            query = self._electron_call(task, 'wos_query', {'query': task['query']})
            total, page = query.get('total'), query.get('page_id')
            if type(total) is not int or total < 0 or type(page) is not int or page <= 0:
                raise ValueError('Unattributable WoS search result')
            task['search_total'] = total
            task['query_finished'] = total == 0
            limit = query.get('batch_limit')
            if type(limit) is not int or limit < 0 or (total > 0 and limit == 0):
                raise ValueError('Invalid native export batch limit')
            if total:
                self._export_batches(task, page, total, limit, records_callback)
        except ElectronDisconnected:
            self._request_cancel(task)
        except InvalidPaperState:
            task['issues'].append('WoS access authority was revoked')
        except Exception as error:
            task['issues'].append(str(error) if isinstance(error, (ValueError, OSError, ContentChangedError))
                                  else 'WoS browser execution failed')
        finally:
            # Query lends this workflow its results Document. Native Futures and
            # connected page release must settle before returning the owner.
            with self._lock:
                if task['waiting_for_user']:
                    task.update(waiting_for_user=False, recovery_action=None, detail='Releasing WoS pages')
                    self._publish_progress(task)
            if not self.bridge.can_settle_resources:
                self._request_cancel(task)
                if task.get('dispatched'):
                    self.bridge.wait_for_native_drain()
            else:
                try:
                    result = self.bridge.execute('release_workflow_pages', {
                        'workflow_id': task['id'], 'task_id': task['id'],
                    }).result()
                    if not isinstance(result, dict) or type(result.get('released')) is not bool:
                        raise RuntimeError('WoS page cleanup could not be confirmed')
                except ElectronDisconnected:
                    self._request_cancel(task)
                    if task.get('dispatched'):
                        self.bridge.wait_for_native_drain()
                except Exception:
                    task['cleanup_failed'] = True
            if task['cleanup_failed']:
                self._request_cancel(task)
                task['issues'].append('WoS page cleanup could not be confirmed')

    def _export_batches(self, task, page, total, limit, records_callback):
        with tempfile.TemporaryDirectory(prefix='allfold-wos-') as temporary:
            root = Path(temporary).resolve()
            for first in range(1, total + 1, limit):
                last = min(first + limit - 1, total)
                relative = f"allfold-wos/{task['id']}/{secrets.token_hex(16)}.txt"
                filename = root / relative
                filename.parent.mkdir(parents=True, exist_ok=True)
                batch = dict(first=first, last=last, expected=last-first+1, exported=0, eligible=0,
                             complete=False, issues=[], relative_name=relative)
                task['batches'].append(batch)
                with self._lock:
                    task.update(stage='Official Export', detail=f'Exporting {first}–{last}/{total}',
                                waiting_for_user=False, recovery_action=None)
                    self._publish_progress(task)
                result = self._electron_call(task, 'wos_export', dict(page_id=page,
                    first=first, last=last, download_root=str(root), filename=str(filename)))
                if result.get('filename') != str(filename):
                    raise ValueError('Export path did not match the issued batch')
                page = result.get('page_id')
                if type(page) is not int or page <= 0:
                    raise ValueError('Unattributable WoS export')
                previous = len(task['evidence'])
                batch['issues'] = self._consume_export(task, batch, str(filename), root)
                batch['complete'] = not batch['issues']
                if batch['issues']:
                    task['issues'].extend(f'{first}-{last}: {issue}' for issue in batch['issues'])
                    return
                if records_callback:
                    verified = self._eligible_records(task, task['evidence'][previous:])
                    if verified:
                        records_callback(verified)
            task['query_finished'] = True

    @staticmethod
    def _eligible_records(task, records):
        # A later batch can quarantine identities already submitted for Work lookup.
        union = task['records']
        conflicted = {identity for key in union.conflicts
                      for identity in strong_identifiers(union.papers[key].external_ids)}
        return tuple(record for record in records
                     if not conflicted.intersection(strong_identifiers(record.external_ids)))

    def _discovery(self, task):
        records = self._eligible_records(task, task['evidence'])
        conflicts = task['records'].conflicts
        problems = (*task['issues'],
                    *(f'{identity}: conflicting incoming WoS records' for identity in sorted(conflicts)))
        if unmatched := task['unmatched_journal_records']:
            problems += (f'Incomplete: {unmatched} exported WoS record(s) lack a unique followed journal match',)
        status = ('cancelled' if task['cancelled'].is_set() else 'partial' if problems and records else
                  'failed' if problems else 'complete' if records else 'empty')
        config = task['snapshot'].config
        not_listed = task['not_listed']
        counts = task['journal_counts']
        results = tuple(DiscoveryResult('wos', SourceScope('journal', journal.name, journal.key, journal.identifiers),
            status, tuple(record for record in records if journal.key in record.monitor_journal_issns),
            tuple(dict.fromkeys((*problems, *task['warnings']))), counts.get(journal.key, 0), task['search_total'])
            for journal in config.journals)
        journals = tuple(RunJournalFact(key=journal.key, name=journal.name,
            status='hint' if journal.key in not_listed else 'observed',
            records=counts.get(journal.key),
            identifiers=tuple(RunIdentifierFact(issn=issn, status='local_not_listed')
                for issn in journal.identifiers) if journal.key in not_listed else ())
            for journal in config.journals if journal.key in not_listed or counts.get(journal.key))
        statistics = dict(returned_records=task['raw_records'], conflicts=len(conflicts),
            **{key: task[key] for key in ('matched_journal_records', 'unmatched_journal_records',
                                         'eligible_records', 'no_doi')})
        details = dict(search_total=task['search_total'], query_finished=task['query_finished'],
            batches=[{key: value for key, value in batch.items() if key != 'relative_name'}
                     for batch in task['batches']], date_warnings=task['date_warnings'])
        return IntegratedDiscovery(records, results, status, details, journals, statistics)
