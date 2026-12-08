"""Shared commands through the renderer API and actual repository task host."""
from concurrent.futures import Future
from pathlib import Path
from time import monotonic, sleep

from fastapi.testclient import TestClient
import pytest

from allfold.application.research import PaperTarget
from allfold.persistence.paper_repository import InvalidPaperState, PaperRepository
from allfold.web.app import create_app
from electron_test_helpers import PendingBridge
from library_application_helpers import create_paper
from test_document_metadata import envelope


def test_desktop_reset_staging_preserves_note_and_keeps_screening_on_mcp(tmp_path):
    from allfold.models import ExternalIds
    from allfold.persistence.paper_models import PaperMetadata, SearchCandidate
    from electron_test_helpers import OfflineBridge

    config, workspace, paper = create_paper(tmp_path)
    with PaperRepository.open(workspace) as repository:
        topic, = repository.list_workspaces()
        search = repository.start_search(topic.id, {'provider': 'openalex', 'expression': 'isolated sample'})
        repository.save_search_batch(topic.id, search, (
            SearchCandidate(ExternalIds(pmid='102'), PaperMetadata(title='Staged Paper')),
        ), retrieved_count=1)
        repository.finish_search(topic.id, search, reason='exhausted')

    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    with TestClient(app, base_url='http://localhost') as client:
        state = client.get('/api/ui/workspace')
        client.headers['X-Allfold-State-Context'] = state.headers['X-Allfold-State-Context']
        path = '/api/research/workspaces'
        target = dict(repository_id=str(paper.repository_id), workspace_id=str(topic.id))
        body = dict(csrf_token=state.json()['csrf_token'], target=target)

        def read(scope, **params):
            response = client.get(path + '/views/read', params=dict(target, scope=scope, **params))
            assert response.is_success, response.text
            return response.json()

        response = client.post(path + '/actions/save-note', json=body | {
            'update': {'revision': 0, 'markdown': '# Working synthesis'}})
        assert response.is_success, response.text
        note = response.json()['note']
        assert read('staging')['items'][0]['title'] == 'Staged Paper'
        reset = client.post(path + '/actions/reset-staging', json=body)
        assert reset.status_code == 200, reset.text
        assert read('staging')['items'] == []
        assert read('search', search_id=str(search))['search']['retrieved_count'] == 1
        assert read('papers')['items'][0]['paper_id'] == str(paper.id)
        screening = {'action': 'exclude', 'records': [{'paper_id': str(paper.id)}]}
        assert not client.post(path + '/actions/screen', json=body | {'screening': screening}).is_success
        assert read('workspace_note')['note'] == note
        detail = read('paper', paper_id=str(paper.id))['paper']
        assert [item['name'] for item in detail['workspaces']] == [topic.name]


def test_native_import_leaves_current_web_completion_running_after_body_commit(tmp_path):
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
        target = PaperTarget(repository_id=paper.repository_id, paper_id=paper.id)
        assert client.post(f'{route}/completion', json=body | dict(operation='web')).status_code == 404
        started = app.state.research.complete_metadata(target, 'web')
        assert bridge.dispatched.wait(2)
        try:
            with pytest.raises(InvalidPaperState):
                app.state.research.complete_metadata(target, 'api')
            professional = client.post(f'{route}/materials/acquire', json=body | dict(
                material=dict(kind='supplement', operation='download', url='https://public.example/appendix.pdf')))
            assert professional.status_code == 422
            injected = client.post(f'{route}/materials/acquire', json=body | dict(
                material=dict(kind='body', operation='import', path=str(original))))
            assert injected.status_code == 422
            accepted = client.post(f'{route}/materials/acquire', json=body | dict(
                material=dict(kind='body', operation='import')))
            assert accepted.status_code == 202, accepted.text
            result_id = accepted.json()['material_id']
            deadline = monotonic() + 4
            while monotonic() < deadline:
                with PaperRepository.open(repository_path, read_only=True) as repository:
                    saved = repository.get(paper.id)
                if saved.body_acquired:
                    break
                sleep(.01)
            assert saved.body_acquired and str(saved.material.material_id) == result_id
            assert not bridge.cancelled_tasks
            assert saved.completion.task_id == started.task_id and saved.completion.active
        finally:
            bridge.future.set_result(envelope(abstract=None, dates=[{'value': '2026-03-03', 'precision': 'day'}]))
        while app.state.workspace_tasks.active and monotonic() < deadline:
            sleep(.01)
        with PaperRepository.open(repository_path, read_only=True) as repository:
            saved = repository.get(paper.id)
            assert saved.metadata.abstract == paper.metadata.abstract
            assert saved.metadata.ordinary_dates == ('2026-03-03',)
            assert saved.completion.status == 'completed'
        located = client.post(f'{route}/materials/{result_id}/locate', json=body)
        assert located.status_code == 200
        assert Path(located.json()['path']).read_bytes() == original.read_bytes()


def test_older_repository_remains_intact_when_settings_bind_a_fresh_directory(tmp_path):
    from electron_test_helpers import OfflineBridge
    from safety_config_helpers import current_library
    from settings_api_helpers import form, retired_repository

    config = current_library(tmp_path)[0]
    repository_path = config.parent / 'workspace'
    retired_id, _ = retired_repository(repository_path)
    previous = repository_path / 'papers.sqlite'
    before = previous.read_bytes()
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    with TestClient(app, base_url='http://localhost') as client:
        refused = client.get('/api/ui/workspace')
        assert refused.status_code == 409 and 'retired structure' in refused.json()['message']
        assert previous.read_bytes() == before
        settings = client.get('/api/ui/settings').json()
        saved = client.post('/settings/save', data=form(settings) | {'output_dir': 'fresh-repository'})
        assert saved.json()['saved'], saved.text
        new = client.get('/api/ui/workspace')
        assert new.status_code == 200 and new.json()['repository_id'] is None
        created = client.post('/api/research/workspaces',
            headers={'X-Allfold-State-Context': new.headers['X-Allfold-State-Context']},
            json=dict(csrf_token=app.state.csrf_token, repository_id=None, name='Fresh Repository'))
        assert created.status_code == 200 and created.json()['repository_id'] != retired_id
        assert previous.read_bytes() == before
