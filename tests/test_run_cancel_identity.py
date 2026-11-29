"""Captured Run identities across the public coordinator and HTTP boundary."""
import threading
from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from fastapi.testclient import TestClient

from allfold.application.coordinators.run_coordinator import RunCoordinator
from allfold.progress import ActivityKind, ActivityUpdate, ProgressEvent
from allfold.web.app import create_app
from electron_test_helpers import OfflineBridge
from safety_config_helpers import current_mapping_document


def test_retired_wos_routes_are_unavailable(tmp_path):
    path, _, _, _ = current_mapping_document(tmp_path)
    app = create_app(path, electron_bridge=OfflineBridge())
    with TestClient(app, base_url='http://localhost') as client:
        csrf = {'csrf_token': app.state.csrf_token}
        assert client.get('/api/ui-next/run-wos').status_code == 404
        assert client.post('/api/ui-next/run-wos', json=csrf).status_code == 404
        assert client.post('/api/ui-next/run-wos/cancel', json={**csrf, 'task_id': 'old'}).status_code == 404


def test_old_cancel_cannot_cancel_replacement_run_or_retarget_wos(tmp_path, monkeypatch):
    path, _, _, _ = current_mapping_document(tmp_path)
    path.write_text(path.read_text() + '\nenabled_providers: [wos]\n')
    entered, release = threading.Event(), threading.Event()
    signals = []
    def isolated_run(*args, **kwargs):
        signals.append(kwargs['cancel_event'])
        entered.set()
        assert release.wait(3)
    monkeypatch.setattr('allfold.application.coordinators.run_coordinator.run_integrated', isolated_run)
    forwarded, continue_cancel = threading.Event(), threading.Event()
    class NativeStage:
        execute_stage = None
        def activity(self, task_id):
            return False, False
        def take_observations(self, task_id):
            return None, None
        def has_unreleased_resources(self, task_id):
            return False
        def cancel(self, task_id):
            forwarded.set()
            assert continue_cancel.wait(3)
            self.cancelled = task_id
    stage = NativeStage()
    coordinator = RunCoordinator(path, wos_stage=stage)
    coordinator.start()
    assert entered.wait(2)
    first = coordinator.snapshot().task_id
    try:
        assert not coordinator.cancel('obsolete')
        assert not signals[0].is_set()
        with ThreadPoolExecutor(max_workers=1) as pool:
            cancelled = pool.submit(coordinator.cancel, first)
            assert forwarded.wait(2)
            assert coordinator.cancel(first)
            release.set()
            coordinator.join()
            entered.clear(); release.clear()
            coordinator.start()
            assert entered.wait(2)
            second = coordinator.snapshot().task_id
            assert second != first
            continue_cancel.set()
            assert cancelled.result(timeout=2)
        assert stage.cancelled == first
        assert not coordinator.cancel(first)
        assert not signals[1].is_set()
    finally:
        continue_cancel.set(); release.set()
        coordinator.join()


def test_public_run_cancel_requires_captured_task_id(tmp_path, monkeypatch):
    path, _, _, _ = current_mapping_document(tmp_path)
    entered, release = threading.Event(), threading.Event()
    def isolated_run(*args, **kwargs):
        entered.set()
        assert release.wait(3)
    monkeypatch.setattr('allfold.application.coordinators.run_coordinator.run_integrated', isolated_run)
    app = create_app(path, electron_bridge=OfflineBridge())
    with TestClient(app, base_url='http://localhost') as client:
        csrf = {'csrf_token': app.state.csrf_token}
        started = client.post('/api/ui-next/run', json=csrf).json()
        assert entered.wait(2)
        try:
            assert client.post('/api/ui-next/run/cancel', json=csrf).status_code == 422
            assert client.post('/api/ui-next/run/cancel', json={'csrf_token': 'wrong',
                'task_id': started['snapshot']['task_id']}).status_code == 403
            assert client.post('/api/ui-next/run/cancel', json={**csrf, 'task_id': 'old'}).status_code == 409
            assert client.post('/api/ui-next/run/cancel', json={**csrf, 'task_id': started['snapshot']['task_id']}).json()['accepted']
        finally:
            release.set()
        app.state.run_coordinator.join()
        assert client.post('/api/ui-next/run/cancel',
            json={**csrf, 'task_id': started['snapshot']['task_id']}).status_code == 409


def test_shutdown_stops_new_run_admission(tmp_path, monkeypatch):
    path, _, _, _ = current_mapping_document(tmp_path)
    dispatched = []
    monkeypatch.setattr('allfold.application.coordinators.run_coordinator.run_integrated',
        lambda *args, **kwargs: dispatched.append(True))
    coordinator = RunCoordinator(path)
    coordinator.shutdown()
    assert coordinator.start().outcome.value == 'START_FAILED'
    coordinator.join()
    assert not dispatched


def test_late_progress_cannot_update_a_replacement_run(tmp_path, monkeypatch):
    path, _, _, _ = current_mapping_document(tmp_path)
    callbacks = []
    entered, release = threading.Event(), threading.Event()

    def isolated_run(*args, progress_callback, **kwargs):
        callbacks.append(progress_callback)
        if len(callbacks) == 2:
            entered.set()
            assert release.wait(3)

    monkeypatch.setattr('allfold.application.coordinators.run_coordinator.run_integrated', isolated_run)
    coordinator = RunCoordinator(path)
    coordinator.start()
    coordinator.join()
    coordinator.start()
    try:
        assert entered.wait(2)
        callbacks[0](ProgressEvent(activity=ActivityUpdate(
            kind=ActivityKind.WORKING, operation='old', label='Late first Run')))
        assert not coordinator.snapshot().activities
    finally:
        release.set()
        coordinator.join()


def test_run_releases_its_slot_before_a_delayed_history_observer(tmp_path, monkeypatch):
    from allfold.application.workspace_tasks import WorkspaceTaskHost

    path, _, _, _ = current_mapping_document(tmp_path)
    running, finish_run = threading.Event(), threading.Event()
    observing, release_observer, observed = threading.Event(), threading.Event(), threading.Event()

    class History:
        def begin(self, *args, **kwargs):
            pass

        def finish(self, *args, **kwargs):
            if not observing.is_set():
                observing.set()
                assert release_observer.wait(5)
                observed.set()
                raise OSError('Isolated diagnostic sink failure')

    def monitor(*args, **kwargs):
        running.set()
        assert finish_run.wait(5)

    monkeypatch.setattr('allfold.application.coordinators.run_coordinator.run_integrated', monitor)
    slot = threading.Lock()
    host = WorkspaceTaskHost(path)
    updates = Queue()
    run = RunCoordinator(path, diagnostics=History(), run_slot=slot, workspace_tasks=host,
                         on_change=lambda: updates.put_nowait('run'))
    run.start()
    try:
        assert running.wait(2)
        assert updates.get(timeout=2) == 'run'
        change = host.begin_change(whole=True)
        assert updates.get(timeout=2) == 'run'
        assert run.snapshot().cancel_requested and not run.snapshot().resources_released
        with ThreadPoolExecutor() as pool:
            drain = pool.submit(host.drain_change, change)
            try:
                finish_run.set()
                assert observing.wait(2)
                drain.result(timeout=2)
            except BaseException:
                release_observer.set()
                raise
        host.finish_change(change)
        first = run.snapshot()
        assert updates.get(timeout=2) == 'run'  # business terminal
        assert updates.get(timeout=2) == 'run'  # actual resource release
        assert first.resources_released and not slot.locked() and not observed.is_set()
        run.clear_released()
        assert run.snapshot().status.value == 'IDLE' and run.snapshot().task_id is None
        assert run.start().outcome.value == 'STARTED'
        assert run.snapshot().task_id != first.task_id
    finally:
        finish_run.set()
        release_observer.set()
        run.join()
        host.shutdown()
        host.join()
    assert observed.wait(2)
