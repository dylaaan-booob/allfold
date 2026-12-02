"""History/export/reset HTTP seams, isolated from browser and personal data."""
import io
import zipfile

from fastapi.testclient import TestClient
from electron_test_helpers import OfflineBridge
from allfold.application.run_commit import capture_run_workspace
from allfold.web.app import create_app


def configuration(tmp_path):
    config = tmp_path / 'monitor.yaml'
    config.write_text('keyword_expression: synthetic\noutput_dir: workspace\nfrom_month: 2026-01\nto_month: 2026-01\n')
    return config


def test_history_export_and_logs_reset_require_csrf_one_use_and_leave_workspace(tmp_path):
    config = configuration(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    app.state.diagnostics.begin('run', 'run_one', provider='integrated')
    app.state.diagnostics.finish('run_one', 'partial', statistics={'retrieved': 7})
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    preserved = workspace / 'private.txt'
    preserved.write_text('real data placeholder')
    with TestClient(app, base_url='http://localhost') as client:
        csrf = app.state.csrf_token
        assert client.get('/api/history').json()['records'][0]['outcome'] == 'partial'
        assert client.post('/api/diagnostics/export', json={'task_id': 'run_one'}).status_code == 403
        exported = client.post('/api/diagnostics/export', json={'csrf_token': csrf, 'task_id': 'run_one'})
        assert exported.status_code == 200
        assert zipfile.is_zipfile(io.BytesIO(exported.content))
        preview = client.get('/api/ui/settings/reset-preview?scope=logs').json()
        assert preview['reset_plan']['scope'] == 'logs'
        data = {'csrf_token': csrf, 'reset_token': preview['reset_token']}
        assert client.post('/settings/logs-reset', data={**data, 'csrf_token': 'wrong'}).status_code == 403
        response = client.post('/settings/logs-reset', data=data)
        assert response.status_code == 200, response.text
        assert response.json()['reset_success']
        assert client.post('/settings/logs-reset', data=data).status_code == 409
        assert client.get('/api/history').json()['records'] == []
    assert preserved.read_text() == 'real data placeholder'


def test_workspace_reset_needs_no_word_and_keeps_pre_reset_history(tmp_path):
    config = configuration(tmp_path)
    with capture_run_workspace(config):
        pass
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    app.state.diagnostics.begin('run', 'old_run')
    app.state.diagnostics.finish('old_run', 'completed')
    workspace = tmp_path / 'workspace'
    (workspace / 'snapshot.json').write_text('old result')
    with TestClient(app, base_url='http://localhost') as client:
        preview = client.get('/api/ui/settings/reset-preview?scope=workspace').json()
        response = client.post('/settings/workspace-reset', data={
            'csrf_token': app.state.csrf_token, 'reset_token': preview['reset_token']})
        assert response.status_code == 200, response.text
        assert not workspace.exists()
        history = client.get('/api/history').json()
        assert history['records'][0]['task_id'] == 'old_run'
        assert history['records'][0]['before_workspace_reset']


def test_partial_workspace_reset_marks_old_history_after_the_target_moves(tmp_path, monkeypatch):
    import allfold.application.workspace_reset as reset

    config = configuration(tmp_path)
    with capture_run_workspace(config):
        pass
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    app.state.diagnostics.begin('run', 'old_run')
    app.state.diagnostics.finish('old_run', 'completed')
    workspace = tmp_path / 'workspace'
    (workspace / 'snapshot.json').write_text('old result')
    unrelated = tmp_path / 'unrelated.txt'
    unrelated.write_text('preserved')
    def fail_delete(name, *, dir_fd):
        raise OSError('synthetic deletion failure after custody rename')
    fail_delete.avoids_symlink_attacks = True
    monkeypatch.setattr(reset.shutil, 'rmtree', fail_delete)
    with TestClient(app, base_url='http://localhost') as client:
        preview = client.get('/api/ui/settings/reset-preview?scope=workspace').json()
        data = {'csrf_token': app.state.csrf_token, 'reset_token': preview['reset_token']}
        response = client.post('/settings/workspace-reset', data=data)
        assert response.status_code == 409, response.text
        assert not response.json()['reset_success']
        assert response.json()['reset_result']['workspace_invalidated']
        assert not workspace.exists()
        assert client.get('/api/history').json()['records'][0]['before_workspace_reset']
        assert client.post('/settings/workspace-reset', data=data).status_code == 409
    captured = next(tmp_path.glob('.allfold-reset-*/workspace'))
    assert (captured / 'snapshot.json').read_text() == 'old result'
    assert unrelated.read_text() == 'preserved'
    assert config.read_text().startswith('keyword_expression: synthetic')


def test_logs_reset_refuses_active_work_and_disconnected_native_files(tmp_path):
    config = configuration(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    app.state.diagnostics.begin('prepare', 'save')
    with TestClient(app, base_url='http://localhost') as client:
        preview = client.get('/api/ui/settings/reset-preview?scope=logs').json()
        owner = app.state.browser_task_lock.acquire('prepare')
        try:
            response = client.post('/settings/logs-reset', data={
                'csrf_token': app.state.csrf_token, 'reset_token': preview['reset_token']})
            assert response.status_code == 409
            assert len(client.get('/api/history').json()['records']) == 1
        finally:
            app.state.browser_task_lock.release(owner)
        native = app.state.diagnostics.root / 'scopes' / app.state.diagnostics.scope_id / 'electron'
        native.mkdir(mode=0o700)
        record = native / 'events.0.jsonl'
        record.write_text('native writer may still be running')
        preview = client.get('/api/ui/settings/reset-preview?scope=logs').json()
        assert preview['reset_token'] is None
        assert record.read_text() == 'native writer may still be running'


def test_native_partial_reset_reports_failure_and_preserves_python_history(tmp_path):
    from concurrent.futures import Future
    class NativeBridge(OfflineBridge):
        connected = True
        def execute(self, action, data):
            assert action == 'diagnostics_reset'
            future = Future()
            if data['operation'] == 'preview':
                future.set_result({'scope_id': data['scope_id'], 'available': True,
                                   'token': 'native_token', 'status': {'incomplete': False}})
            else:
                assert data['expected']['token'] == 'native_token'
                future.set_result({'scope_id': data['scope_id'], 'success': False,
                    'partial': True, 'deleted': 1, 'failed': 1, 'status': {'incomplete': True}})
            return future
    config = configuration(tmp_path)
    app = create_app(config, electron_bridge=NativeBridge(), diagnostics_root=tmp_path / 'logs')
    app.state.diagnostics.begin('run', 'run_one')
    with TestClient(app, base_url='http://localhost') as client:
        preview = client.get('/api/ui/settings/reset-preview?scope=logs').json()
        data = {'csrf_token': app.state.csrf_token, 'reset_token': preview['reset_token']}
        response = client.post('/settings/logs-reset', data=data)
        assert response.status_code == 409
        assert response.json()['reset_result']['native']['partial']
        assert len(client.get('/api/history').json()['records']) == 1
        assert client.post('/settings/logs-reset', data=data).status_code == 409


def test_workspace_confirmation_survives_wait_and_remains_single_use(tmp_path, monkeypatch):
    import allfold.web.app as web
    from types import SimpleNamespace
    clock = [1.0]
    monkeypatch.setattr(web, 'time', SimpleNamespace(monotonic=lambda: clock[0]), raising=False)
    config = configuration(tmp_path)
    workspace = tmp_path / 'workspace'
    with capture_run_workspace(config):
        pass
    (workspace / 'data').write_text('preserved')
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    with TestClient(app, base_url='http://localhost') as client:
        preview = client.get('/api/ui/settings/reset-preview').json()
        clock[0] += 90 * 24 * 60 * 60
        data = {'csrf_token': app.state.csrf_token, 'reset_token': preview['reset_token']}
        response = client.post('/settings/workspace-reset', data=data)
        assert response.status_code == 200
        assert not workspace.exists()
        assert client.post('/settings/workspace-reset', data=data).status_code == 409


def test_logs_reset_and_run_start_keep_the_slot_through_actual_work(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from allfold.application.coordinators import run_coordinator
    from electron_test_helpers import OfflineBridge
    from test_web_app import write_valid_config

    config, _ = write_valid_config(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    run_entered, run_release = Event(), Event()
    reset_entered, reset_release = Event(), Event()
    reset_logs = app.state.diagnostics.reset

    def monitor(*args, **kwargs):
        run_entered.set()
        assert run_release.wait(5)

    def delayed_reset(preview):
        reset_entered.set()
        assert reset_release.wait(5)
        return reset_logs(preview)

    monkeypatch.setattr(run_coordinator, 'run_integrated', monitor)
    monkeypatch.setattr(app.state.diagnostics, 'reset', delayed_reset)
    with TestClient(app, base_url='http://localhost') as client, ThreadPoolExecutor(max_workers=2) as pool:
        csrf = app.state.csrf_token

        def reset_request():
            preview = client.get('/api/ui/settings/reset-preview?scope=logs').json()
            return client.post('/settings/logs-reset', data={
                'csrf_token': csrf, 'reset_token': preview['reset_token']})

        assert client.post('/api/ui/run', json={'csrf_token': csrf}).status_code == 200
        try:
            assert run_entered.wait(2)
            refused = pool.submit(reset_request).result(3)
            assert refused.status_code == 409 and not reset_entered.is_set()
        finally:
            run_release.set()
            app.state.run_coordinator.join()

        reset = pool.submit(reset_request)
        try:
            assert reset_entered.wait(2)
            assert client.post('/api/ui/run', json={'csrf_token': csrf}).status_code == 409
            assert not reset.done()
        finally:
            reset_release.set()
        assert reset.result(3).status_code == 200
