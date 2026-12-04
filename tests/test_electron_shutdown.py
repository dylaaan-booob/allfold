"""Normal exit must receive native results before shared admission can settle."""
import asyncio
from concurrent.futures import Future, ThreadPoolExecutor
import threading

import httpx
import pytest
from fastapi.testclient import TestClient

from allfold.application.wos_discovery import WoSBrowserQuery
from allfold.web.app import create_app
from allfold.web.electron_server import drain_application
from electron_test_helpers import OfflineBridge
from safety_config_helpers import current_library
from test_wos import PreparedWoS, wos_arguments, wos_config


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
        application_ready, stop_application = asyncio.Event(), asyncio.Event()

        async def serve_lifespan():
            # ASGI enters and leaves lifespan in one task. The MCP session
            # manager's cancellation scope follows that task's lifetime.
            async with application.router.lifespan_context(application):
                application_ready.set()
                await stop_application.wait()

        lifespan = asyncio.create_task(serve_lifespan())
        await application_ready.wait()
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
                    stop_application.set()
                    await lifespan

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
                stop_application.set()
                await lifespan

    asyncio.run(scenario())


@pytest.mark.parametrize('operation', ['session_reset', 'shutdown'])
def test_browser_maintenance_waits_for_wos_export_and_page_release(tmp_path, operation):
    class Bridge(OfflineBridge):
        can_settle_resources = True

        def __init__(self):
            self.calls = []
            self.cancelled = threading.Event()
            self.export_started = threading.Event()
            self.export = Future()
            self.cleanup_started = threading.Event()
            self.cleanup = Future()
            self.reset_started = threading.Event()

        @property
        def connected(self):
            return not self.closing

        def execute(self, action, data, progress=None, *, verify_recovery=None):
            self.calls.append((action, data))
            result = Future()
            if action == 'wos_query':
                progress({'waiting_for_user': True})
                result.set_result(dict(page_id=71, total=1, batch_limit=1))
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
            assert workflow_id == 'wos-active'
            self.cancelled.set()

    config = wos_config(tmp_path)
    bridge = Bridge()
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path / 'logs')
    host = app.state.workspace_tasks
    lock = app.state.browser_task_lock
    query = WoSBrowserQuery(PreparedWoS(), bridge=bridge, browser_lock=lock, workspace_tasks=host)
    events = []
    arguments = wos_arguments(host, workflow_id='wos-active')
    with TestClient(app, base_url='http://localhost') as client, ThreadPoolExecutor(max_workers=2) as pool:
        work = pool.submit(query.execute, **arguments, progress_callback=events.append)
        try:
            assert bridge.export_started.wait(3)
            assert any('Complete login or verification' in event.activity.detail for event in events)
            assert any('Exporting 1–1/1' in event.activity.detail for event in events)
            if operation == 'shutdown':
                # New work is closed while the bridge still accepts native settlement.
                bridge.closing = True
                maintenance = pool.submit(lambda: asyncio.run(drain_application(app)))
            else:
                maintenance = pool.submit(client.post, '/api/browser/session/reset',
                    json={'csrf_token': app.state.csrf_token, 'confirmation': 'reset'})
            assert bridge.cancelled.wait(3)
            assert not maintenance.done() and not bridge.reset_started.is_set()
            assert lock.owner is not None and not bridge.cleanup_started.is_set()
            bridge.export.set_result({'diagnostic': {'stage': 'wos_download', 'code': 'download_cancelled'}})
            assert bridge.cleanup_started.wait(3)
            assert not maintenance.done() and lock.owner is not None
            assert bridge.calls[-1] == ('release_workflow_pages', {'workflow_id': 'wos-active', 'task_id': 'wos-active'})
        finally:
            if not bridge.export.done():
                bridge.export.set_result({})
            bridge.cleanup.set_result({'released': True})
        result = maintenance.result(timeout=5)
        assert work.result(timeout=3).status == 'cancelled'
        assert lock.owner is None
        if operation == 'session_reset':
            assert result.status_code == 200 and bridge.calls[-1][0] == 'browser_session_reset'


def test_browser_session_reset_preserves_an_independent_provider_operation(tmp_path):
    class Bridge(OfflineBridge):
        connected = True

        def execute(self, action, data, progress=None, *, verify_recovery=None):
            assert action == 'browser_session_reset'
            future = Future()
            future.set_result({'ok': True})
            return future

    config, *_ = current_library(tmp_path)
    app = create_app(config, electron_bridge=Bridge(), diagnostics_root=tmp_path / 'logs')
    host = app.state.workspace_tasks
    cancelled, released = threading.Event(), threading.Event()
    with TestClient(app, base_url='http://localhost') as client:
        inputs = host.capture_inputs()
        owner = host.register_foreground(inputs, providers=('pubmed',), cancel=cancelled.set, wait=released.wait)
        try:
            response = client.post('/api/browser/session/reset',
                json={'csrf_token': app.state.csrf_token, 'confirmation': 'reset'})
            assert response.status_code == 200
            assert not cancelled.is_set()
            inputs.verify(providers=('pubmed',))
        finally:
            owner.release()
            released.set()


def test_wos_page_loan_survives_a_disconnected_query_until_native_drain(tmp_path):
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

    config = wos_config(tmp_path)
    bridge = Bridge()
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path / 'logs')
    host = app.state.workspace_tasks
    lock = app.state.browser_task_lock
    query = WoSBrowserQuery(PreparedWoS(), bridge=bridge, browser_lock=lock, workspace_tasks=host)

    with ThreadPoolExecutor(max_workers=1) as pool:
        work = pool.submit(query.execute, **wos_arguments(host))
        try:
            assert bridge.dispatched.wait(2)
            bridge.connected = False
            bridge.query.set_result(dict(page_id=71, total=0, batch_limit=1))
            assert bridge.waiting_for_drain.wait(2)
            assert not work.done() and lock.owner is not None
        finally:
            bridge.native_drained.set()
        assert work.result(timeout=3).status == 'cancelled'
        assert lock.owner is None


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
