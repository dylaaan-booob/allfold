"""Shared commands through the renderer API and actual repository task host."""
from concurrent.futures import Future
from pathlib import Path
from time import monotonic, sleep
from uuid import UUID

from fastapi.testclient import TestClient

from allfold.persistence.paper_repository import PaperRepository
from allfold.web.app import create_app
from electron_test_helpers import PendingBridge
from library_application_helpers import create_paper


def test_native_import_stops_only_current_web_completion_after_body_commit(tmp_path):
    config, repository_path, paper = create_paper(tmp_path, abstract='Saved before completion')
    original = tmp_path / 'selected.pdf'
    original.write_bytes(b'%PDF-1.7\nselected original')
    info = original.stat()

    class Native(PendingBridge):
        def execute(self, action, data, progress=None, *, verify_recovery=None):
            if action == 'choose_material_file':
                assert data == {}
                result = Future()
                result.set_result(dict(outcome='selected', path=str(original),
                                       identity=[str(info.st_dev), str(info.st_ino)]))
                return result
            assert action == 'extract_paper_metadata'
            return super().execute(action, data, progress, verify_recovery=verify_recovery)

    authority = '127.0.0.1:18767'
    bridge = Native()
    app = create_app(config, electron_bridge=bridge, ui_authority=authority, diagnostics_root=tmp_path / 'logs')
    with TestClient(app, base_url=f'http://{authority}') as client:
        snapshot = client.get('/api/ui/workspace')
        client.headers['X-Allfold-State-Context'] = snapshot.headers['X-Allfold-State-Context']
        body = dict(csrf_token=app.state.csrf_token, repository_id=str(paper.repository_id))
        route = f'/api/papers/{paper.id}'
        started = client.post(f'{route}/completion', json=body | dict(operation='web'))
        assert started.status_code == 202, started.text
        assert bridge.dispatched.wait(2)
        task = UUID(started.json()['task_id']).hex
        try:
            refused = client.post(f'{route}/completion', json=body | dict(operation='api'))
            assert refused.status_code == 409
            injected = client.post(f'{route}/materials/acquire', json=body | dict(
                material=dict(kind='body', operation='import', path=str(original))))
            assert injected.status_code == 422
            accepted = client.post(f'{route}/materials/acquire', json=body | dict(
                material=dict(kind='body', operation='import')))
            assert accepted.status_code == 202, accepted.text
            result_id = accepted.json()['material_id']
            deadline = monotonic() + 4
            while not bridge.cancelled_tasks and monotonic() < deadline:
                sleep(.01)
            assert bridge.cancelled_tasks == [(task, task)]
            with PaperRepository.open(repository_path, read_only=True) as repository:
                saved = repository.get(paper.id)
                assert saved.body_acquired and str(saved.material.material_id) == result_id
                assert saved.completion.active
        finally:
            bridge.future.set_result({'outcome': 'retrieved', 'metadata_status': 'complete',
                'metadata': {'abstract': None, 'dates': ['2026-03-03']}})
        while app.state.workspace_tasks.active and monotonic() < deadline:
            sleep(.01)
        with PaperRepository.open(repository_path, read_only=True) as repository:
            saved = repository.get(paper.id)
            assert saved.metadata == paper.metadata and saved.completion.status == 'cancelled'
        located = client.post(f'{route}/materials/{result_id}/locate', json=body)
        assert located.status_code == 200
        assert Path(located.json()['path']).read_bytes() == original.read_bytes()


def test_older_repository_remains_intact_when_settings_bind_a_fresh_directory(tmp_path):
    from contextlib import closing
    import sqlite3
    from electron_test_helpers import OfflineBridge
    from settings_api_helpers import form

    config, repository_path, paper = create_paper(tmp_path)
    previous = repository_path / 'papers.sqlite'
    with closing(sqlite3.connect(previous)) as connection:
        connection.execute('PRAGMA user_version = 8')
    before = previous.read_bytes()
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    with TestClient(app, base_url='http://localhost') as client:
        refused = client.get('/api/ui/workspace')
        assert refused.status_code == 409 and 'schema 8' in refused.json()['message']
        assert previous.read_bytes() == before
        settings = client.get('/api/ui/settings').json()
        saved = client.post('/settings/save', data=form(settings) | {'output_dir': 'fresh-repository'})
        assert saved.json()['saved'], saved.text
        new = client.get('/api/ui/workspace')
        assert new.status_code == 200 and new.json()['repository_id'] is None
        created = client.post('/api/research/workspaces',
            headers={'X-Allfold-State-Context': new.headers['X-Allfold-State-Context']},
            json=dict(csrf_token=app.state.csrf_token, repository_id=None, name='Fresh Repository'))
        assert created.status_code == 200 and created.json()['repository_id'] != str(paper.repository_id)
        assert previous.read_bytes() == before
