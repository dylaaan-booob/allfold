"""History/export/reset HTTP seams, isolated from browser and personal data."""
import io
import json
import zipfile

from fastapi.testclient import TestClient
from electron_test_helpers import OfflineBridge
from allfold.web.app import create_app


def configuration(tmp_path):
    config = tmp_path / 'monitor.yaml'
    config.write_text('name: Synthetic\noutput_dir: workspace\n')
    return config


def test_history_export_and_logs_reset_require_csrf_one_use_and_leave_workspace(tmp_path):
    config = configuration(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    app.state.diagnostics.begin('covers', 'run_one')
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
    app.state.diagnostics.begin('covers', 'run_one')
    with TestClient(app, base_url='http://localhost') as client:
        preview = client.get('/api/ui/settings/reset-preview?scope=logs').json()
        data = {'csrf_token': app.state.csrf_token, 'reset_token': preview['reset_token']}
        response = client.post('/settings/logs-reset', data=data)
        assert response.status_code == 409
        assert response.json()['reset_result']['native']['partial']
        assert len(client.get('/api/history').json()['records']) == 1
        assert client.post('/settings/logs-reset', data=data).status_code == 409


def test_configured_diagnostic_budgets_apply_to_http_and_survive_an_ordinary_settings_save(tmp_path):
    from dataclasses import replace
    from allfold.application.settings import load_settings, save_settings, SettingsSaveOutcome
    from allfold.config import load_config

    config = configuration(tmp_path)
    with config.open('a') as output:
        output.write('diagnostics:\n  history_bytes: 2048\n  file_bytes: 2048\n  files: 5\n')
    before = load_settings(config)
    saved = save_settings(config, replace(before.draft, name='Renamed Synthetic'))
    assert saved.outcome is SettingsSaveOutcome.SAVED
    assert load_config(config).diagnostics.model_dump() == dict(history_bytes=2048, file_bytes=2048, files=5)
    root = tmp_path / 'logs'
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=root)
    for index in range(24):
        task = f'cover_{index}'
        app.state.diagnostics.begin('covers', task)
        app.state.diagnostics.finish(task, 'completed')
    with TestClient(app, base_url='http://localhost') as client:
        history = client.get('/api/history').json()
        assert history['records'][0]['task_id'] == 'cover_23' and history['integrity']['evicted_history'] > 0
        exported = client.post('/api/diagnostics/export', json={'csrf_token': app.state.csrf_token})
        assert exported.status_code == 200
        with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
            assert json.loads(archive.read('manifest.json'))['limits'] == dict(
                history_bytes=2048, file_bytes=2048, producer_files=5)
    events = list((root / 'scopes' / app.state.diagnostics.scope_id / 'python').glob('events*.jsonl'))
    assert len(events) == 5 and all(path.stat().st_size <= 2048 for path in events)
