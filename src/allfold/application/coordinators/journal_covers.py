"""One explicit Journal cover search; local assets remain independently guarded."""
import base64
import binascii
from concurrent.futures import CancelledError
from contextlib import contextmanager, nullcontext
from copy import deepcopy
from pathlib import Path
import threading

from allfold.browser_diagnostics import format_browser_diagnostic, normalize_browser_diagnostic
from allfold.recovery_diagnostics import normalize_recovery, recovery_progress_message
from allfold.application.coordinators.foreground import ForegroundExecution
from allfold.application.history import observe
from allfold.application.browser_runtime import ElectronDisconnected
from allfold.application.journal_covers import (
    MAX_IMAGE_BYTES, CoverConflict, _save_cover, capture_cover_authority, cover_details, save_crop, upload_cover,
)
from allfold.persistence.paper_repository import InvalidPaperState
from allfold.url_safety import normalize_public_http_url

MAX_IMAGE_BASE64 = 4 * ((MAX_IMAGE_BYTES + 2) // 3)
FAILED_MESSAGE = "未获取到图片"


class JournalCoverSearch:
    def __init__(self, bridge=None, browser_lock=None, *, diagnostics=None, settings_lock=None, workspace_tasks=None,
                 on_change=None, on_cover_change=None):
        self.bridge, self.browser_lock = bridge, browser_lock
        self.workspace_tasks = workspace_tasks
        self.diagnostics = diagnostics
        self._lock = threading.RLock()
        self._asset_lock = threading.Lock()
        self._settings_lock = (settings_lock if settings_lock is not None else
                               workspace_tasks.settings_lock if workspace_tasks is not None else threading.RLock())
        self._writing_asset = False
        self._task = None
        self._execution = ForegroundExecution(self._lock, on_change=on_change)
        self._on_cover_change = on_cover_change

    @property
    def running(self):
        return self._execution.occupied

    def state(self):
        with self._lock:
            task, execution = self._task, self._execution.snapshot()
            state = dict(phase='Idle', request_id=None, journal_key=None, result=None, message='',
                         waiting_for_user=False, supported=bool(self.bridge and self.bridge.connected),
                         admission_open=(not self._execution.closed and (self.workspace_tasks is None
                             or self.workspace_tasks.admission_open(browser=True, workspace=False))),
                         started_at=None, finished_at=None, cancel_requested=False, resources_released=True,
                         busy=self.running or self._writing_asset)
            if task is not None:
                state.update({key: deepcopy(task[key]) for key in (
                    'phase', 'journal_key', 'result', 'message', 'waiting_for_user')})
                state.update(request_id=execution.task_id, started_at=execution.started_at.isoformat(),
                    finished_at=execution.finished_at.isoformat() if execution.finished_at else None,
                    cancel_requested=execution.cancel_requested, resources_released=execution.resources_released)
                if execution.cancel_requested and state['phase'] == 'Running':
                    state.update(message='Stopping; waiting for the browser request to settle', waiting_for_user=False)
            return state

    def start(self, assets_dir: Path, journals, journal_key, *, config_path: Path, inputs=None):
        if not isinstance(journal_key, str) or not journal_key.strip():
            raise ValueError('journal_key is required')
        journal = next((j for j in journals if j.key == journal_key), None)
        if journal is None:
            raise ValueError('Save this Journal before searching')
        if inputs is None and self.workspace_tasks is not None:
            inputs = self.workspace_tasks.capture_inputs(credentials=False)
        with self._settings_lock, self._lock:
            if self._execution.closed or self.running or self._writing_asset:
                raise ValueError('Cover assets are busy or admission is closed')
            if not self.bridge or not self.bridge.connected:
                raise ValueError('Electron runtime is unavailable')
            authority = capture_cover_authority(assets_dir, journal, config_path=config_path)
            owner = self.browser_lock.acquire('covers')
            if owner is None:
                raise ValueError('Another browser workflow is active')
            task = self._task = dict(journal_key=journal.key, result=None, phase='Running',
                message='Searching this Journal', waiting_for_user=False, cleanup_failed=False,
                assets_dir=assets_dir, config_path=config_path, authority=authority)
            execution = self._execution.begin(
                cancel_native=lambda task_id: self.bridge.cancel_task(task_id, task_id),
                release_resources=lambda _: self._release_search(task, owner))
            observe(self.diagnostics, "begin", "covers", execution.task_id)
            try:
                self._execution.launch(execution, lambda: self._run(execution, task, journal, inputs),
                    name='electron-cover-search', host=self.workspace_tasks, inputs=inputs,
                    browser=True, workspace=False, browser_owner=owner,
                    on_finished=lambda _: self._record_completion(execution.task_id, task))
            except BaseException:
                task.update(phase='Failed', message='The cover worker could not be started')
                self._execution.changed()
                observe(self.diagnostics, "finish", execution.task_id, "failed", details={"reason":"failed"})
                raise
            return self.state()

    def _release_search(self, task, owner):
        if task['cleanup_failed']:
            return False
        self.browser_lock.release(owner)
        return True

    def _run(self, execution, task, journal, inputs):
        try:
            with self._lock:
                if execution.stop.is_set():
                    raise InterruptedError()
                with inputs.dispatch(browser=True, workspace=False) if inputs is not None else nullcontext():
                    pending = self.bridge.execute('search_journal_cover',
                        {'journal_key': journal.key, 'name': journal.name, 'task_id':execution.task_id, 'workflow_id':execution.task_id}, lambda data: self._progress(execution, task, data))
            try:
                result = pending.result()
            except ElectronDisconnected:
                raise
            except (CancelledError, OSError, RuntimeError, ValueError):
                result = {'resource_closed': False}
            if not isinstance(result, dict) or result.get('resource_closed') is False:
                with self._lock:
                    task.update(phase='Failed', message='Native resource closure was not confirmed', cleanup_failed=True)
                return
            with self._lock:
                task['recovery'] = normalize_recovery(result.get('recovery'))
                if execution.stop.is_set():
                    raise InterruptedError()
                diagnostic = normalize_browser_diagnostic(result.get('diagnostic'))
                task['diagnostic'] = diagnostic
                if diagnostic:
                    task.update(phase='Failed', message=format_browser_diagnostic(diagnostic))
                    return
            with self._asset_lock:
                with self._lock:
                    if execution.stop.is_set():
                        raise InterruptedError()
                source = normalize_public_http_url(result.get('source_url')) if result.get('source_url') else None
                image = result.get('image_base64')
                if not source or not isinstance(image, str) or len(image) > MAX_IMAGE_BASE64:
                    raise ValueError(FAILED_MESSAGE)
                data = base64.b64decode(image, validate=True)
                if len(data) > MAX_IMAGE_BYTES:
                    raise ValueError('Image too large')
                with self._settings_lock, self._lock:
                    if execution.stop.is_set():
                        raise InterruptedError()
                    if inputs is not None:
                        inputs.verify(browser=True, workspace=False)
                        if self.workspace_tasks.accepted.config.cover_assets_dir != task['assets_dir']:
                            raise InvalidPaperState('Cover assets directory changed')
                    _save_cover(task['assets_dir'], journal.key, data, source_type='downloaded', source_url=source,
                        config_path=task['config_path'], authority=task['authority'], on_change=self._on_cover_change)
                    task.update(phase='Completed', message='Saved', result=cover_details(task['assets_dir'], journal.key))
        except (InterruptedError, InvalidPaperState):
            with self._lock:
                task.update(phase='Cancelled', message='Cancelled')
        except (ValueError, OSError, binascii.Error):
            with self._lock:
                task.update(phase='Failed', message=FAILED_MESSAGE)
        except Exception as error:
            with self._lock:
                if isinstance(error, ElectronDisconnected):
                    task["history_interrupted"] = True
                task.update(phase='Failed', message='Electron cover search failed')
        finally:
            with self._lock:
                task['waiting_for_user'] = False

    def _record_completion(self, task_id, task):
        observe(self.diagnostics, 'finish', task_id,
            'interrupted' if task.get('history_interrupted') else task['phase'].lower(),
            statistics={'downloaded': int(task['phase'] == 'Completed')}, diagnostic=task.get('diagnostic'),
            details={'recovery': task.get('recovery'), 'reason': 'connection_lost' if task.get('history_interrupted') else
                'cancelled' if task['phase'] == 'Cancelled' else 'failed' if task['phase'] == 'Failed' else None})

    def _progress(self, execution, task, data):
        with self._lock:
            if self._task is task and task['phase'] == 'Running' and not execution.stop.is_set():
                waiting = data.get('waiting_for_user') is True
                message = ('Complete verification in BROWSER' if waiting else
                           recovery_progress_message(data.get('recovery_action')) or 'Searching this Journal')
                if waiting != task['waiting_for_user'] or message != task['message']:
                    task.update(waiting_for_user=waiting, message=message)
                    self._execution.changed()

    def cancel(self, request_id):
        return self._execution.cancel(request_id)

    def shutdown(self):
        self._execution.shutdown()

    def join(self):
        self._execution.join()

    @contextmanager
    def _write_asset(self):
        with self._lock:
            if self._execution.closed or self.running or not self._asset_lock.acquire(blocking=False):
                raise CoverConflict('Cover assets are busy or admission is closed')
            self._writing_asset = True
            self._execution.changed()
        try:
            yield
        finally:
            with self._lock:
                self._asset_lock.release()
                self._writing_asset = False
                self._execution.changed()

    def upload(self, assets_dir, journal_key, data, *, config_path: Path):
        with self._write_asset():
            return upload_cover(assets_dir, journal_key, data, config_path=config_path, on_change=self._on_cover_change)

    def crop(self, assets_dir, journal_key, revision, crop, *, config_path: Path):
        with self._write_asset():
            return save_crop(assets_dir, journal_key, revision, crop, config_path=config_path, on_change=self._on_cover_change)
