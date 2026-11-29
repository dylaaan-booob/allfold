"""Prepare the selected Services in the shared Browser Session."""

from concurrent.futures import CancelledError, as_completed, wait
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from pathlib import Path
import threading
from uuid import uuid4

from allfold.application.browser_runtime import ElectronDisconnected
from allfold.application.browser_services import BrowserServiceSnapshot
from allfold.application.carsi_entry import service_entry
from allfold.application.history import observe
from allfold.browser_diagnostics import normalize_browser_diagnostic
from allfold.persistence.paper_repository import InvalidPaperState
from allfold.recovery_diagnostics import normalize_recovery, normalize_recovery_action


@dataclass(frozen=True)
class ServicePreparation:
    status: str = 'Not prepared'
    task_id: str | None = None
    workflow_id: str | None = None
    page_id: int | None = None
    reason: str | None = None
    diagnostic: dict | None = None
    waiting_for_user: bool = False
    recovery_action: str | None = None
    recovery: list | None = None
    pdf_source: str | None = None


@dataclass
class _ServiceAccess:
    service_id: str
    workflow_id: str
    task_id: str
    owner: object
    scope: dict
    finished: threading.Event = field(default_factory=threading.Event)
    registration: object = None
    pending: object = None
    revoked: bool = False
    cleanup_failed: bool = False


class LoginCoordinator:
    def __init__(self, bridge, browser_lock, *, diagnostics=None, workspace_tasks=None):
        self.bridge, self.browser_lock, self.diagnostics = bridge, browser_lock, diagnostics
        self.workspace_tasks = workspace_tasks
        self._mutex = threading.RLock()
        self._worker = None
        self._stop = threading.Event()
        self._scope_id = None
        self._workflow_id = None
        self._results = {}
        self._phase = 'idle'
        self._closed_pages = set()
        self._invalidated_services = set()

    @property
    def running(self):
        return self._worker is not None and self._worker.is_alive()

    def snapshot(self, saved):
        with self._mutex:
            return {
                'active': self.running, 'workflow_id': self._workflow_id,
                'phase': self._phase, 'scope': saved.scope,
                'services': [
                    {'id': service.id, 'name': service.name, 'access_method': service.access_method,
                     'access_url': service.access_url,
                     'preparation': self._result(saved, service.id) or ServicePreparation()}
                    for service in saved.services
                ],
            }

    def _result(self, saved, service_id):
        if self._scope_id == saved.scope_id and service_id not in self._invalidated_services:
            return self._results.get(service_id)
        return None

    def prepared_authority(self, saved, service_id):
        with self._mutex:
            result = self._result(saved, service_id)
            return result if result is not None and result.status == 'Opened' else None

    def prepared_page(self, saved, service_id):
        binding = self.prepared_authority(saved, service_id)
        return binding.page_id if binding is not None else None

    def invalidate_pages(self, page_ids):
        with self._mutex:
            closed = set(page_ids)
            if self.running:
                self._closed_pages.update(closed)
            for service_id, result in tuple(self._results.items()):
                if result.page_id in closed:
                    self._results[service_id] = replace(result, page_id=None)

    def forget_services(self, scope_id, service_ids):
        with self._mutex:
            if self._scope_id == scope_id:
                if self.running:
                    self._invalidated_services.update(self._results.keys() & set(service_ids))
                else:
                    for service_id in service_ids:
                        self._results.pop(service_id, None)

    def reset(self):
        with self._mutex:
            self._results.clear()
            self._invalidated_services.clear()
            self._phase = 'idle'
            self._workflow_id = None

    def start(self, config_path: Path, *, manual_service_id=None, service_ids=None, inputs=None):
        if inputs is None and self.workspace_tasks is not None:
            inputs = self.workspace_tasks.capture_inputs(credentials=False)
        saved = inputs.browser if inputs is not None else BrowserServiceSnapshot.read(config_path)
        if not self.bridge.connected:
            raise ValueError('Browser runtime unavailable')
        if manual_service_id is not None:
            services = tuple(s for s in saved.services if s.id == manual_service_id and s.access_method == 'manual')
            if not services or not services[0].access_url:
                raise ValueError('Choose a saved Manual Service with an access URL')
            entries = {}
        else:
            available = tuple(s for s in saved.services if s.access_method == 'carsi')
            chosen = set(service_ids or ())
            services = tuple(s for s in available if s.id in chosen)
            if not services or chosen != {s.id for s in services}:
                raise ValueError('Choose saved CARSI Services to prepare')
            entries = {s.id: service_entry(s, saved.institution) for s in services}
        admission = self.workspace_tasks.settings_lock if self.workspace_tasks else nullcontext()
        with admission, self._mutex:
            if self.running:
                raise ValueError('Login is already active')
            workflow_id = uuid4().hex
            results = {}
            for service in services:
                reason = (entries.get(service.id) or {}).get('unavailable_reason')
                results[service.id] = ServicePreparation(
                    status='Unavailable' if reason else 'Not prepared', reason=reason,
                    task_id=uuid4().hex, workflow_id=workflow_id)
            accesses, batch = {}, None

            def run():
                try:
                    self._run(saved, services, entries, accesses, inputs)
                finally:
                    if batch is not None:
                        batch.release()

            worker = threading.Thread(target=run, name='allfold-login', daemon=False)
            try:
                if self.workspace_tasks is not None:
                    batch = self.workspace_tasks.register_foreground(inputs, browser=True, workspace=False,
                        cancel=lambda: self.cancel(workflow_id), wait=worker.join)
                for service in services:
                    if results[service.id].status == 'Unavailable':
                        continue
                    owner = self.browser_lock.acquire('login', scopes={saved.service_scope(service.id)})
                    if owner is None:
                        raise ValueError('Another Browser workflow is active')
                    access = _ServiceAccess(service.id, workflow_id, results[service.id].task_id, owner,
                        dict(service_ids=(service.id,), browser=True, authentication=service.id in entries,
                             workspace=False))
                    accesses[service.id] = access
                    if self.workspace_tasks is not None:
                        access.registration = self.workspace_tasks.register_foreground(inputs, **access.scope,
                            cancel=lambda access=access: self._revoke(access),
                            wait=access.finished.wait, browser_owner=owner)
                self._stop = threading.Event()
                self._closed_pages.clear()
                self._workflow_id = workflow_id
                if self._scope_id != saved.scope_id:
                    self._results.clear()
                    self._invalidated_services.clear()
                self._scope_id = saved.scope_id
                self._invalidated_services.difference_update(results)
                self._results.update(results)
                self._phase = 'preparing'
                observe(self.diagnostics, 'begin', 'login', workflow_id)
                self._worker = worker
                worker.start()
            except BaseException:
                for access in accesses.values():
                    self._finish_access(access)
                if batch is not None:
                    batch.release()
                if self._workflow_id == workflow_id:
                    self._phase = 'failed'
                    observe(self.diagnostics, 'finish', workflow_id, 'failed')
                raise
            return self.snapshot(saved)

    def _progress(self, access, data):
        with self._mutex:
            if self._stop.is_set() or access.revoked or access.finished.is_set():
                return
            service_id = access.service_id
            current = self._results[service_id]
            page = data.get('page_id')
            if page in self._closed_pages:
                return
            self._results[service_id] = replace(current, waiting_for_user=data.get('waiting_for_user') is True
                if 'waiting_for_user' in data else current.waiting_for_user,
                recovery_action=normalize_recovery_action(data.get('recovery_action')),
                page_id=page if type(page) is int and page > 0 else current.page_id)

    def _finish_access(self, access):
        if not access.finished.is_set():
            if not access.cleanup_failed:
                self.browser_lock.release(access.owner)
                if access.registration is not None:
                    access.registration.release()
            access.finished.set()

    def _revoke(self, access):
        with self._mutex:
            if access.finished.is_set():
                return
            access.revoked = True
            self._results[access.service_id] = replace(self._results[access.service_id],
                status='Canceled', reason='cancelled', waiting_for_user=False, page_id=None)
            if access.pending is None:
                self._finish_access(access)
            elif not access.pending.done():
                self.bridge.cancel_task(access.workflow_id, access.task_id)

    def _dispatch(self, saved, service, entry, access, inputs, *, first):
        with self._mutex:
            if self._stop.is_set() or access.revoked:
                return None
            self.browser_lock.require(access.owner)
            try:
                with inputs.dispatch(**access.scope) if inputs is not None else nullcontext():
                    self._results[service.id] = replace(self._results[service.id], status='Preparing')
                    access.pending = self.bridge.execute('prepare_service' if entry is not None else 'visit_manual_service', {
                        'service_id': service.id, 'service_scope': saved.scope,
                        'workflow_id': access.workflow_id, 'task_id': access.task_id,
                        'access_url': service.access_url, 'service_entry': entry, 'first_entry': first,
                    }, lambda progress: self._progress(access, progress))
            except InvalidPaperState:
                self._revoke(access)
            return access.pending

    def _settle(self, access, inputs):
        try:
            data = access.pending.result()
        except ElectronDisconnected:
            data = {'reason': 'connection_lost'}
        except CancelledError:
            data = {'resource_closed': False}
        except (OSError, RuntimeError, ValueError):
            data = {'reason': 'failed'}
        with self._mutex:
            access.cleanup_failed = not isinstance(data, dict) or data.get('resource_closed') is False
            if access.cleanup_failed:
                data = {'reason': 'cleanup_unconfirmed'}
            if inputs is not None:
                try:
                    inputs.verify(**access.scope)
                except InvalidPaperState:
                    access.revoked = True
            diagnostic = normalize_browser_diagnostic(data.get('diagnostic'))
            target = data.get('target_page_id')
            opened = data.get('outcome') == 'Opened' and type(target) is int and target > 0
            stopped = self._stop.is_set() or access.revoked
            status = ('Failed' if access.cleanup_failed else 'Canceled' if stopped else 'Opened' if opened else
                      'Needs attention' if data.get('outcome') in {'Opened', 'Needs attention'} else 'Failed')
            self._results[access.service_id] = replace(self._results[access.service_id], status=status,
                waiting_for_user=False, diagnostic=diagnostic, recovery_action=None,
                recovery=normalize_recovery(data.get('recovery')) or None,
                page_id=target if opened and not stopped and target not in self._closed_pages else None,
                pdf_source='ebsco' if opened and not stopped and data.get('pdf_source') == 'ebsco' else None,
                reason='cancelled' if stopped and not access.cleanup_failed else (diagnostic or {}).get('code') or data.get('reason'))
            self._finish_access(access)
            return opened and not stopped

    def _run(self, saved, services, entries, accesses, inputs):
        phase = 'completed'
        try:
            eligible = iter(s for s in services if s.id in accesses)
            for first in eligible:
                access = accesses[first.id]
                if self._dispatch(saved, first, entries.get(first.id), access, inputs, first=True) is not None:
                    if self._settle(access, inputs):
                        break
                    if not access.revoked or self._stop.is_set():
                        phase = 'completed' if self._results[first.id].status == 'Needs attention' else 'failed'
                        return
            pending = {}
            try:
                for service in eligible:
                    access = accesses[service.id]
                    future = self._dispatch(saved, service, entries.get(service.id), access, inputs, first=False)
                    if future is not None:
                        pending[future] = access
            finally:
                # Registration and cancellation both use the coordinator mutex.
                # Each submitted operation keeps its owner through native settlement.
                try:
                    for future in as_completed(pending):
                        self._settle(pending[future], inputs)
                finally:
                    wait(pending)
        except ElectronDisconnected:
            phase = 'interrupted'
        except (OSError, RuntimeError, ValueError):
            phase = 'failed'
        finally:
            try:
                with self._mutex:
                    stopped = self._stop.is_set()
                    self._phase = 'canceled' if stopped else phase
                    for service in services:
                        current = self._results[service.id]
                        if current.status in {'Not prepared', 'Preparing'}:
                            self._results[service.id] = replace(current, status='Canceled' if stopped else 'Needs attention',
                                reason='cancelled' if stopped else 'first_service_incomplete', waiting_for_user=False)
                    counts = {status: sum(self._results[s.id].status == label for s in services)
                              for status, label in [('opened','Opened'), ('needs_attention','Needs attention'),
                                                    ('failed','Failed'), ('unavailable','Unavailable')]}
                    outcome = ('cancelled' if stopped else phase if phase != 'completed' else
                        'partial' if counts['opened'] and (counts['failed'] or counts['needs_attention']) else
                        'failed' if counts['failed'] else 'needs_attention' if counts['needs_attention'] else
                        'opened' if counts['opened'] else 'no_effect')
                    observe(self.diagnostics, 'finish', self._workflow_id, outcome, statistics={'services': len(services), **counts},
                        details={'results': [{'service_id': s.id,
                            'outcome': self._results[s.id].status.lower().replace(' ', '_').replace('canceled', 'cancelled'),
                            'reason': self._results[s.id].reason, 'diagnostic': self._results[s.id].diagnostic,
                            'recovery': self._results[s.id].recovery} for s in services]})
            finally:
                with self._mutex:
                    for access in accesses.values():
                        self._finish_access(access)
                    for service_id in self._invalidated_services:
                        self._results.pop(service_id, None)
                    self._invalidated_services.clear()

    def cancel(self, workflow_id):
        with self._mutex:
            if not self.running or self._workflow_id != workflow_id:
                return False
            self._stop.set()
            self.bridge.cancel_workflow(workflow_id)
            return True

    def shutdown(self):
        self.cancel(self._workflow_id)

    def join(self):
        if self._worker is not None:
            self._worker.join()
