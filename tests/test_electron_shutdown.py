"""Normal exit must receive native results before shared admission can settle."""
import asyncio
from concurrent.futures import Future, ThreadPoolExecutor
import threading

import httpx
import pytest
from fastapi.testclient import TestClient

from allfold.application.integrated_run import run_integrated
from allfold.web.app import create_app
from allfold.web.electron_server import drain_application
from electron_test_helpers import OfflineBridge
from integrated_run_helpers import EmptyLookup
from safety_config_helpers import current_library
from test_wos import PreparedWoS, wos_run_config


@pytest.mark.parametrize('lifecycle', ['native_drain', 'lifespan'])
def test_shutdown_receives_native_result_while_credentials_own_admission(tmp_path, lifecycle):
    class NativeBridge(OfflineBridge):
        connected = True

        def __init__(self):
            self.result = Future()
            self.dispatched = threading.Event()

        def execute(self, action, data, progress=None, *, verify_recovery=None):
            if action == 'cas_credentials' and data.get('authentication_paused'):
                self.dispatched.set()
                return self.result
            assert action in {'cas_credentials', 'pause_authentication', 'resume_authentication'}
            result = Future()
            result.set_result({'ok': True})
            return result

    async def scenario():
        config, _, _, _ = current_library(tmp_path)
        bridge = NativeBridge()
        application = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path / 'logs')
        watchdog_fired = threading.Event()

        def unblock_failed_shutdown():
            watchdog_fired.set()
            bridge.result.set_exception(RuntimeError('Shutdown blocked native result delivery'))

        transport = httpx.ASGITransport(app=application)
        lifespan = application.router.lifespan_context(application)
        await lifespan.__aenter__()
        async with httpx.AsyncClient(transport=transport, base_url='http://localhost') as client:
            path = '/api/ui/settings/credentials'
            body = dict(csrf_token=application.state.csrf_token,
                operation='save', username='fixture', password='synthetic-only', expected_revision='missing')
            request = asyncio.create_task(client.post(path, json=body))
            assert await asyncio.to_thread(bridge.dispatched.wait, 2)
            native_received = asyncio.Event()
            shutdown_started = asyncio.Event()

            async def shutdown():
                shutdown_started.set()
                if lifecycle == 'native_drain':
                    await drain_application(application)
                else:
                    await lifespan.__aexit__(None, None, None)

            def native_result():
                native_received.set()
                if not bridge.result.done():
                    bridge.result.set_result({'ok': True})

            # A watchdog prevents this regression itself from hanging the suite.
            watchdog = threading.Timer(1, unblock_failed_shutdown)
            watchdog.start()
            bridge.closing = True
            draining = asyncio.create_task(shutdown())
            try:
                await shutdown_started.wait()
                assert not draining.done()
                native_result()
                await draining
                response = await request
                assert not watchdog_fired.is_set(), 'Exit blocked the native result callback'
                assert native_received.is_set() and response.json() == {'ok': True}
                assert application.state.browser_task_lock.owner is None
                rejected = await client.post(path, json=body)
                assert rejected.status_code == 409
            finally:
                watchdog.cancel()
                watchdog.join()
                if lifecycle == 'native_drain':
                    await lifespan.__aexit__(None, None, None)

    asyncio.run(scenario())


@pytest.mark.parametrize('operation', ['session_reset', 'shutdown'])
def test_browser_maintenance_waits_for_run_export_and_page_release(tmp_path, monkeypatch, operation):
    class Bridge(OfflineBridge):
        can_settle_resources = True

        def __init__(self):
            self.calls = []
            self.cancelled = threading.Event()
            self.workflow_ids = []
            self.query_waiting = threading.Event()
            self.query = Future()
            self.export_started = threading.Event()
            self.export = Future()
            self.cleanup_started = threading.Event()
            self.cleanup = Future()
            self.reset_started = threading.Event()
            self.queries = 0

        @property
        def connected(self):
            return not self.closing

        def execute(self, action, data, progress=None, *, verify_recovery=None):
            self.calls.append((action, data))
            result = Future()
            if action == 'wos_query':
                self.queries += 1
                if self.queries == 1:
                    progress({'waiting_for_user': True})
                    self.query_waiting.set()
                    return self.query
                result.set_result(dict(page_id=71, total=0, batch_limit=1))
            elif action == 'wos_export':
                self.export_started.set()
                return self.export
            elif action == 'release_workflow_pages':
                self.cleanup_started.set()
                return self.cleanup
            else:
                assert action == 'browser_session_reset'
                self.reset_started.set()
                result.set_result({'ok': True})
            return result

        def cancel_workflow(self, workflow_id):
            self.workflow_ids.append(workflow_id)
            self.cancelled.set()

    config = wos_run_config(tmp_path)
    bridge = Bridge()
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path / 'logs')
    monkeypatch.setattr(app.state.login, 'prepared_authority', PreparedWoS().prepared_authority)
    monkeypatch.setattr('allfold.application.coordinators.run_coordinator.run_integrated',
        lambda path, **kwargs: run_integrated(path, lookup_factory=EmptyLookup, **kwargs))
    run = app.state.run_coordinator

    with TestClient(app, base_url='http://localhost') as client, ThreadPoolExecutor(max_workers=1) as pool:
        csrf = {'csrf_token': app.state.csrf_token}
        started = client.post('/api/ui/run', json=csrf)
        assert started.status_code == 200
        first = started.json()['snapshot']['task_id']
        try:
            assert bridge.query_waiting.wait(3)
            state = client.get('/api/ui/run').json()
            assert state['snapshot']['task_id'] == first and state['snapshot']['waiting_for_user']
            assert 'Complete login or verification' in state['progress']['announcement_message']
            bridge.query.set_result(dict(page_id=71, total=1, batch_limit=1))
            assert bridge.export_started.wait(3)
            state = client.get('/api/ui/run').json()
            assert not state['snapshot']['waiting_for_user']
            assert 'Exporting 1–1/1' in state['progress']['announcement_message']
            if operation == 'shutdown':
                # New native business dispatch is closed while the socket still
                # accepts the terminal export and captured page release.
                bridge.closing = True
                maintenance = pool.submit(lambda: asyncio.run(drain_application(app)))
            else:
                maintenance = pool.submit(client.post, '/api/browser/session/reset',
                    json={**csrf, 'confirmation': 'reset'})
            assert bridge.cancelled.wait(3) and bridge.workflow_ids == [first]
            assert not maintenance.done() and not bridge.reset_started.is_set()
            assert app.state.run_slot.locked() and app.state.browser_task_lock.owner is not None
            assert not bridge.cleanup_started.is_set() and not bridge.export.done()
            bridge.export.set_result({'diagnostic': {'stage': 'wos_download', 'code': 'download_cancelled'}})
            assert bridge.cleanup_started.wait(3)
            assert not maintenance.done() and not bridge.reset_started.is_set()
            assert app.state.run_slot.locked() and app.state.browser_task_lock.owner is not None
            assert bridge.calls[-1] == ('release_workflow_pages', {'workflow_id': first, 'task_id': first})
        finally:
            if not bridge.query.done():
                bridge.query.set_result({})
            if not bridge.export.done():
                bridge.export.set_result({})
            bridge.cleanup.set_result({'released': True})
        result = maintenance.result(timeout=5)
        assert not app.state.run_slot.locked() and app.state.browser_task_lock.owner is None
        assert run.snapshot().result.outcome.value == 'CANCELLED'
        history, = app.state.diagnostics.history()['records']
        assert history['task_id'] == first and history['outcome'] == 'cancelled'
        if operation == 'session_reset':
            assert result.status_code == 200 and bridge.calls[-1][0] == 'browser_session_reset'
            started = client.post('/api/ui/run', json=csrf)
            assert started.status_code == 200 and started.json()['snapshot']['task_id'] != first
            run.join()
            assert run.snapshot().result.facts.details['discovery_status'] == 'empty'
            assert bridge.workflow_ids == [first]
        else:
            assert client.post('/api/ui/run', json=csrf).status_code == 409


def test_browser_session_reset_allows_active_api_only_run_to_finish(tmp_path, monkeypatch):
    from test_integrated_run import client_for

    class Bridge(OfflineBridge):
        connected = True

        def execute(self, action, data, progress=None, *, verify_recovery=None):
            assert action == 'browser_session_reset'
            result = Future()
            result.set_result({'ok': True})
            return result

    config, _, _, _ = current_library(tmp_path)
    config.write_text(config.read_text() + '\nenabled_providers: [pubmed]\n')
    app = create_app(config, electron_bridge=Bridge(), diagnostics_root=tmp_path / 'logs')
    entered, release = threading.Event(), threading.Event()

    def rows():
        entered.set()
        assert release.wait(5)
        return ()

    monkeypatch.setattr('allfold.application.coordinators.run_coordinator.run_integrated',
        lambda path, **kwargs: run_integrated(path, client_factory=client_for(rows), lookup_factory=EmptyLookup, **kwargs))
    with TestClient(app, base_url='http://localhost') as client:
        csrf = {'csrf_token': app.state.csrf_token}
        assert client.post('/api/ui/run', json=csrf).status_code == 200
        try:
            assert entered.wait(3)
            response = client.post('/api/browser/session/reset', json={**csrf, 'confirmation': 'reset'})
            assert response.status_code == 200
            assert app.state.run_slot.locked() and app.state.run_coordinator.snapshot().worker_alive
        finally:
            release.set()
        app.state.run_coordinator.join()
        assert app.state.run_coordinator.snapshot().result.outcome.value == 'COMPLETED'


def test_browser_session_reset_cancels_run_before_wos_admission_resumes(tmp_path, monkeypatch):
    class Bridge(OfflineBridge):
        connected = True

        def execute(self, action, data, progress=None, *, verify_recovery=None):
            assert action == 'browser_session_reset'
            result = Future()
            result.set_result({'ok': True})
            return result

    config = wos_run_config(tmp_path)
    app = create_app(config, electron_bridge=Bridge(), diagnostics_root=tmp_path / 'logs')
    stage_entered, resume_stage = threading.Event(), threading.Event()
    run = app.state.run_coordinator
    prepared = PreparedWoS()
    cancel_signals = []

    def pause_before_browser_admission(saved, service_id):
        stage_entered.set()
        assert resume_stage.wait(3)
        return prepared.prepared_authority(saved, service_id)

    def run_with_cancel_signal(path, **kwargs):
        cancel_signals.append(kwargs['cancel_event'])
        return run_integrated(path, lookup_factory=EmptyLookup, **kwargs)

    monkeypatch.setattr(app.state.login, 'prepared_authority', pause_before_browser_admission)
    monkeypatch.setattr('allfold.application.coordinators.run_coordinator.run_integrated', run_with_cancel_signal)
    with TestClient(app, base_url='http://localhost') as client, ThreadPoolExecutor(max_workers=1) as pool:
        csrf = {'csrf_token': app.state.csrf_token}
        assert client.post('/api/ui/run', json=csrf).status_code == 200
        try:
            assert stage_entered.wait(3)
            reset = pool.submit(client.post, '/api/browser/session/reset', json={**csrf, 'confirmation': 'reset'})
            assert cancel_signals[0].wait(2)
            assert not reset.done()
            resume_stage.set()
            assert reset.result(timeout=3).status_code == 200
            assert run.snapshot().result.outcome.value == 'CANCELLED'
        finally:
            resume_stage.set()


def test_wos_page_loan_survives_a_disconnected_query_until_native_drain(tmp_path, monkeypatch):
    class Bridge(OfflineBridge):
        connected = True

        def __init__(self):
            self.query = Future()
            self.dispatched = threading.Event()
            self.waiting_for_drain = threading.Event()
            self.native_drained = threading.Event()

        def execute(self, action, data, progress=None, *, verify_recovery=None):
            assert action == 'wos_query'
            self.dispatched.set()
            return self.query

        def wait_for_native_drain(self):
            self.waiting_for_drain.set()
            assert self.native_drained.wait(5)

    config = wos_run_config(tmp_path)
    bridge = Bridge()
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path / 'logs')
    monkeypatch.setattr(app.state.login, 'prepared_authority', PreparedWoS().prepared_authority)
    monkeypatch.setattr('allfold.application.coordinators.run_coordinator.run_integrated',
        lambda path, **kwargs: run_integrated(path, lookup_factory=EmptyLookup, **kwargs))

    with TestClient(app, base_url='http://localhost') as client:
        started = client.post('/api/ui/run', json={'csrf_token': app.state.csrf_token})
        assert started.status_code == 200
        try:
            assert bridge.dispatched.wait(2)
            bridge.connected = False
            bridge.query.set_result(dict(page_id=71, total=0, batch_limit=1))
            assert bridge.waiting_for_drain.wait(2)
            state = client.get('/api/ui/run').json()
            assert not state['snapshot']['resources_released']
            assert app.state.run_slot.locked() and app.state.browser_task_lock.owner is not None
        finally:
            bridge.native_drained.set()
        app.state.run_coordinator.join()
        state = client.get('/api/ui/run').json()
        assert state['current_result']['status'] == 'cancelled'
        assert state['snapshot']['resources_released'] and app.state.browser_task_lock.owner is None


def test_bridge_loss_allows_saving_a_retained_draft_after_native_settlement(tmp_path):
    from allfold.application.browser_runtime import ElectronDisconnected
    from allfold.web.electron_bridge import ElectronBridge
    from test_settings_autosave import patch_body

    config, *_ = current_library(tmp_path)
    bridge = ElectronBridge('fixture', 'localhost')
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path/'logs')
    lost = threading.Event()
    bridge.solver_drained = lost.set
    with TestClient(app, base_url='http://localhost') as client:
        draft = patch_body(client.get('/api/ui/settings').json(), name='Retained draft')
        with client.websocket_connect('ws://localhost/api/electron/ws') as socket:
            socket.send_json({'token': 'fixture'})
            assert socket.receive_json()['type'] == 'ready'
            pending = bridge.execute('prepare_service', {'workflow_id': 'lost', 'task_id': 'active'})
            assert socket.receive_json()['action'] == 'prepare_service'
            socket.close()
            assert lost.wait(2)
        assert not pending.done()
        assert client.post('/api/ui/settings/autosave', json=draft).status_code == 409
        bridge.native_drained()
        with pytest.raises(ElectronDisconnected):
            pending.result(2)
        assert not app.state.stopping
        saved = client.post('/api/ui/settings/autosave', json=draft).json()
        assert saved['saved'] and client.get('/api/ui/settings').json()['values']['name'] == 'Retained draft'
        with pytest.raises(ElectronDisconnected):
            bridge.execute('prepare_service', {'workflow_id': 'late', 'task_id': 'new'}).result(2)
