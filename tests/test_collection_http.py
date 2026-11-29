"""Public retry qualification with the production service and real Workspace registry."""
import sqlite3
from threading import Event
from time import monotonic, sleep
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from allfold.application.collection_runtime import BranchSpec
from allfold.persistence.paper_repository import MetadataDelta, PaperRepository, PaperMetadata, BodyReference
from allfold.models import ExternalIds
from allfold.web.app import create_app
from electron_test_helpers import OfflineBridge
from library_application_helpers import create_paper, retry_qualification


def test_reading_a_failed_collection_does_not_construct_its_retry_plan(tmp_path, monkeypatch):
    config, _, paper = create_paper(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    with TestClient(app, base_url='http://localhost') as client:
        registry = app.state.workspace_tasks.current()
        task = registry.submit(direct_ids=ExternalIds(doi='10.5555/decision'), metadata=paper.metadata,
            branches=(BranchSpec('document'), BranchSpec('necessary-api', skip_reason='not applicable')))
        assert task.future.result(3).collection_status == 'failed'

        def unavailable(*args, **kwargs):
            raise ValueError('private configuration detail')

        monkeypatch.setattr(app.state.collection_service, 'plan', unavailable)
        snapshot = client.get('/api/ui-next/workspace').json()
        item = snapshot['subjects'][0]['journals'][0]['papers'][0]
        assert item['collection']['retry_available']
        response = client.post(f'/api/papers/{paper.id}/collection/retry', json={
            'workspace_id': snapshot['workspace_id'], 'csrf_token': snapshot['csrf_token'],
            **retry_qualification(item),
        })
        assert response.status_code == 409 and response.json()['code'] == 'access_unavailable'
        assert 'private configuration detail' not in response.text


def test_retry_during_scoped_maintenance_blocks_only_a_pending_document_with_that_service(tmp_path):
    from dataclasses import replace
    from allfold.config import AccessService
    from allfold.persistence.user_state import compare_write_user_state, load_user_state

    config, _, paper = create_paper(tmp_path)
    saved = load_user_state(config)
    service = AccessService.create('Existing provider', 'https://service.example/')
    journal, = saved.state.journals
    compare_write_user_state(config, replace(saved.state, access_services=(service,),
        journals=(journal.model_copy(update={'access_service_id': service.id}),)), saved.revision)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')

    with TestClient(app, base_url='http://localhost') as client:
        host = app.state.workspace_tasks
        registry = host.current()
        requested = registry.submit(direct_ids=ExternalIds(doi='10.5555/decision'), metadata=paper.metadata,
            branches=(BranchSpec('document'), BranchSpec('necessary-api', skip_reason='fixture'))).future.result(3)
        independent = registry.submit(direct_ids=ExternalIds(doi='10.5555/api-only'), metadata=paper.metadata,
            branches=(BranchSpec('document', skip_reason='fixture'), BranchSpec('necessary-api'))).future.result(3)
        assert {requested.collection_status, independent.collection_status} == {'failed'}

        def papers():
            data = client.get('/api/ui-next/workspace').json()
            return {item['id']: item for group in data['subjects'] for journal in group['journals'] for item in journal['papers']}

        change = host.begin_change(services=(service.id,))
        try:
            projected = papers()
            assert not projected[str(requested.id)]['collection']['retry_available']
            assert projected[str(independent.id)]['collection']['retry_available']
            host.drain_change(change)
        finally:
            host.finish_change(change)
        assert papers()[str(requested.id)]['collection']['retry_available']


@pytest.mark.parametrize('edit', ['notes', 'abstract', 'body', 'abstract-clear-during'])
def test_retry_projection_and_http_retain_original_qualification_after_unrelated_edits(tmp_path, monkeypatch, edit):
    config, workspace, paper = create_paper(tmp_path)
    entered, release = Event(), Event()
    attempts = []

    def api(context):
        attempts.append(True)
        if len(attempts) == 1:
            raise RuntimeError('controlled failure with https://private.invalid/?signature=secret')
        entered.set()
        assert release.wait(5)
        return MetadataDelta(abstract='Retry result')

    monkeypatch.setattr('allfold.application.collection_planner.document_metadata_branch',
        lambda: BranchSpec('document', lambda _: MetadataDelta(ordinary_dates=('2026-11-14',))))
    monkeypatch.setattr('allfold.application.collection_planner.necessary_metadata_branch',
        lambda **_: BranchSpec('necessary-api', api))
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    with TestClient(app, base_url='http://localhost') as client:
        registry = app.state.workspace_tasks.current()
        # Avoid access-dependent native work; collectors above are controlled public branch seams.
        task = registry.submit(direct_ids=ExternalIds(doi='10.5555/decision'),
            metadata=paper.metadata, branches=app.state.collection_service.plan(paper=paper))
        failed = task.future.result(3)
        assert failed.collection_status == 'failed'
        def projected():
            snapshot = client.get('/api/ui-next/workspace').json()
            items = [paper for group in snapshot['subjects'] for journal in group['journals'] for paper in journal['papers']]
            items += [entry['paper'] for entry in snapshot['downloaded']['papers']]
            return snapshot, items[0]
        reservation = registry.reserve(paper.id)
        try:
            snapshot, occupied = projected()
            assert occupied['occupancy']['download'] and not occupied['collection']['retry_available']
            blocked = client.post(f'/api/papers/{paper.id}/collection/retry', json=dict(
                csrf_token=snapshot['csrf_token'], workspace_id=snapshot['workspace_id'], **retry_qualification(occupied)))
            assert blocked.status_code == 409
        finally:
            registry.release(reservation)
        snapshot, item = projected()
        assert item['collection']['retry_available'] is True
        assert item['collection']['attempt'] == 1
        assert 'signature' not in str(item) and 'private.invalid' not in str(item)
        endpoint = f'/api/papers/{paper.id}/collection/retry'
        body = dict(workspace_id=snapshot['workspace_id'], **retry_qualification(item))
        assert client.post(endpoint, json=body).status_code == 403
        body['csrf_token'] = snapshot['csrf_token']
        stale = client.post(endpoint, json={**body, 'workspace_id': str(uuid4())})
        assert stale.status_code == 409 and stale.json()['code'] == 'stale'
        stale = client.post(endpoint, json={**body, 'attempt': 99})
        assert stale.status_code == 409 and stale.json()['code'] == 'stale'
        assert set(body) == {'csrf_token', 'workspace_id', 'attempt', 'token'}
        assert set(body['token']) == {'metadata_generation', 'operation_generation'}
        with PaperRepository.open(workspace) as repository:
            current = repository.get(paper.id)
            if edit == 'body':
                current = repository.complete_body(current.token, BodyReference(relative_path='Documents/associated.pdf'))
                repository.clear_body(current.token)
            elif edit != 'abstract-clear-during':
                repository.edit_metadata(current.token, {edit: 'Manual value'})
        assert projected()[1]['collection']['retry_available']
        if edit == 'notes':
            with sqlite3.connect(workspace / 'papers.sqlite') as blocker:
                blocker.execute('BEGIN IMMEDIATE')
                blocked = client.post(endpoint, json=body)
                assert blocked.status_code == 409 and blocked.json()['code'] == 'storage_busy'
                blocker.rollback()
        try:
            started = client.post(endpoint, json=body)
            assert started.status_code == 200, started.text
            assert entered.wait(2)
            if edit == 'abstract-clear-during':
                with PaperRepository.open(workspace) as repository:
                    current = repository.get(paper.id)
                    repository.edit_metadata(current.token, {'abstract': None})
            assert started.json()['paper']['collection']['attempt'] == 2
            assert not started.json()['paper']['collection']['retry_available']
            assert client.post(endpoint, json=body).status_code == 409
        finally:
            release.set()
        deadline = monotonic() + 3
        while True:
            _, final = projected()
            if final['collection']['status'] == 'completed':
                break
            assert monotonic() < deadline, final
            sleep(.01)
        expected_abstract = {'abstract': 'Manual value', 'abstract-clear-during': None}.get(edit, 'Retry result')
        assert final['abstract'] == expected_abstract
        if edit == 'notes':
            assert final['notes'] == 'Manual value'
        assert final['ordinary_dates'] == ['2026-11-14']
        assert final['collection']['status'] == 'completed'
        assert not final['collection']['retry_available']
        assert client.post(endpoint, json={**body, **retry_qualification(final)}).status_code == 409


def test_known_ended_collection_projects_storage_error_and_explicit_retry_recovers(tmp_path, monkeypatch):
    from allfold.persistence.paper_repository import LibraryError
    config, workspace, paper = create_paper(tmp_path)
    attempts = []
    def api(_):
        attempts.append(True)
        if len(attempts) == 1:
            raise RuntimeError('controlled branch failure')
        return MetadataDelta(abstract='Recovered explicitly')
    monkeypatch.setattr('allfold.application.collection_planner.document_metadata_branch',
        lambda: BranchSpec('document', lambda _: MetadataDelta(ordinary_dates=('2026-11-15',))))
    monkeypatch.setattr('allfold.application.collection_planner.necessary_metadata_branch',
        lambda **_: BranchSpec('necessary-api', api))
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path/'logs')
    with TestClient(app, base_url='http://localhost') as client:
        registry = app.state.workspace_tasks.current()
        with monkeypatch.context() as patch:
            def failed_finish(*args, **kwargs):
                raise LibraryError('controlled terminal store failure')
            patch.setattr(PaperRepository, 'finish_collection', failed_finish)
            task = registry.submit(direct_ids=ExternalIds(doi='10.5555/decision'), metadata=paper.metadata,
                branches=app.state.collection_service.plan(paper=paper))
            with pytest.raises(LibraryError):
                task.future.result(3)
        assert not registry.active
        preview = client.get('/api/ui-next/settings/reset-preview?scope=logs').json()
        reset = client.post('/settings/logs-reset', data={
            'csrf_token': app.state.csrf_token, 'reset_token': preview['reset_token']})
        assert reset.status_code == 200
        snapshot = client.get('/api/ui-next/workspace').json()
        item = snapshot['subjects'][0]['journals'][0]['papers'][0]
        assert item['collection']['status'] == 'failed' and item['collection']['reason'] == 'storage-error'
        assert item['occupancy'] == dict(collection=False, download=False, local=None) and item['collection']['retry_available']
        request = dict(csrf_token=snapshot['csrf_token'], workspace_id=snapshot['workspace_id'], **retry_qualification(item))
        response = client.post(f'/api/papers/{paper.id}/collection/retry', json=request)
        assert response.status_code == 200, response.text
        until = monotonic()+3
        while registry.busy(paper.id) and monotonic() < until:
            sleep(.005)
        with PaperRepository.open(workspace) as repository:
            saved = repository.get(paper.id)
        assert saved.collection_status == 'completed' and saved.collection.attempt == 2
        assert saved.metadata.abstract == 'Recovered explicitly' and saved.metadata.ordinary_dates == ('2026-11-15',)
        assert len(attempts) == 2
        assert client.post(f'/api/papers/{paper.id}/collection/retry', json=request).status_code == 409


def test_workspace_snapshot_crossing_retry_admission_uses_one_attempt(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    config, _, paper = create_paper(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    first_read, retry_running, show_snapshot, finish = Event(), Event(), Event(), Event()
    read = PaperRepository.snapshot

    def hold_earlier_facts(repository, *, paper_id=None):
        snapshot = read(repository, paper_id=paper_id)
        if paper_id is None and not first_read.is_set():
            first_read.set()
            assert show_snapshot.wait(5)
        return snapshot

    def collect(_):
        retry_running.set()
        assert finish.wait(5)

    with TestClient(app, base_url='http://localhost') as client, ThreadPoolExecutor() as pool:
        registry = app.state.workspace_tasks.current()
        failed = registry.submit(direct_ids=ExternalIds(doi='10.5555/decision'), metadata=paper.metadata,
            branches=(BranchSpec('document', skip_reason='fixture'), BranchSpec('necessary-api'))).future.result(3)
        assert failed.collection_status == 'failed'
        prior = client.get('/api/ui-next/workspace').json()['subjects'][0]['journals'][0]['papers'][0]
        monkeypatch.setattr(PaperRepository, 'snapshot', hold_earlier_facts)
        monkeypatch.setattr(app.state.collection_service, 'plan', lambda **_: (
            BranchSpec('document', skip_reason='fixture'), BranchSpec('necessary-api', collect)))
        reading = pool.submit(client.get, '/api/ui-next/workspace')
        try:
            assert first_read.wait(2)
            accepted = client.post(f'/api/papers/{paper.id}/collection/retry', json=dict(
                csrf_token=app.state.csrf_token, workspace_id=str(paper.workspace_id), **retry_qualification(prior)))
            assert accepted.status_code == 200 and retry_running.wait(2)
            show_snapshot.set()
            response = reading.result(3).json()['subjects'][0]['journals'][0]['papers'][0]
            assert response['collection']['attempt'] == 2 and response['collection']['active']
            assert response['occupancy']['collection'] and not response['collection']['cleaning_up']
        finally:
            show_snapshot.set()
            finish.set()


def test_projection_of_a_later_external_library_never_binds_or_normalizes_it(tmp_path):
    from test_web_app import write_valid_config
    config, workspace = write_valid_config(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    with TestClient(app, base_url='http://localhost') as client:
        assert app.state.workspace_tasks.peek() is None
        workspace.mkdir()
        with PaperRepository.create(workspace) as repository:
            failed = repository.admit_collection(repository.workspace_id, lifecycle_id=uuid4(),
                branches=('document', 'necessary-api'), direct_ids=ExternalIds(pmid='42'), metadata=PaperMetadata(title='Failed'))
            for name in ('document', 'necessary-api'):
                repository.commit_collection_branch(failed.token, name, sequence=1, outcome='failed')
            repository.finish_collection(failed.token)
            queued = repository.admit_collection(repository.workspace_id, lifecycle_id=uuid4(),
                branches=('document', 'necessary-api'), direct_ids=ExternalIds(pmid='43'), metadata=PaperMetadata(title='Queued'))
            before = repository.snapshot()
        snapshot = client.get('/api/ui-next/workspace')
        assert snapshot.status_code == 200
        assert app.state.workspace_tasks.peek() is None
        items = {item['title']: item for group in snapshot.json()['subjects']
                 for journal in group['journals'] for item in journal['papers']}
        assert items['Failed']['collection']['retry_available']
        assert items['Queued']['collection']['status'] == 'queued'
        assert not items['Queued']['collection']['active']
        with PaperRepository.open(workspace) as repository:
            assert repository.snapshot() == before
            assert repository.get(queued.paper.id).collection_status == 'queued'


def test_state_reads_keep_the_accepted_workspace_until_an_explicit_boundary(tmp_path, monkeypatch):
    config, workspace, paper = create_paper(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    host = app.state.workspace_tasks
    accepted = host.accepted
    other = tmp_path / 'different'
    other.mkdir()
    with PaperRepository.create(other) as repository:
        repository.create_or_match(repository.workspace_id, direct_ids=ExternalIds(pmid='42'),
            metadata=PaperMetadata(title='Different Workspace'))
        other_id = repository.workspace_id
    before = PaperRepository.open(workspace, read_only=True)
    with before:
        original = before.snapshot()

    def unexpected(*args, **kwargs):
        pytest.fail('A state read called the execution admission path')

    monkeypatch.setattr(host, 'capture_inputs', unexpected)
    monkeypatch.setattr(host, 'current', unexpected)
    monkeypatch.setattr(host, 'read_configuration', unexpected)
    contents = config.read_text().replace('output_dir: workspace', 'output_dir: different')
    config.write_text(contents.replace('keyword_expression: causal', 'keyword_expression: inference'))
    with TestClient(app, base_url='http://localhost') as client:
        view = client.get('/api/ui-next/workspace').json()
        assert view['workspace_id'] == str(paper.workspace_id) != str(other_id)
        assert client.get('/api/login/state').status_code == 200
        assert client.get('/settings/covers/search').status_code == 200
        assert client.get('/api/ui-next/run').json()['next_run']['inputs']['keyword_expression'] == 'inference'
        assert host.accepted is accepted
        with PaperRepository.open(workspace, read_only=True) as repository:
            assert repository.snapshot() == original


def test_retry_never_forces_not_started_excluded_or_identity_only_metadata(tmp_path):
    config, workspace, paper = create_paper(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    with TestClient(app, base_url='http://localhost') as client:
        def denied(item, snapshot):
            assert not item['collection']['retry_available']
            body = dict(csrf_token=snapshot['csrf_token'], workspace_id=snapshot['workspace_id'], **retry_qualification(item))
            body['attempt'] = max(1, body['attempt'])
            assert client.post(f'/api/papers/{paper.id}/collection/retry', json=body).status_code == 409
        snapshot = client.get('/api/ui-next/workspace').json()
        denied(snapshot['subjects'][0]['journals'][0]['papers'][0], snapshot)
        with PaperRepository.open(workspace) as repository:
            current = repository.get(paper.id)
            current = repository.complete_body(current.token, BodyReference(relative_path='Documents/retained.pdf'))
            repository.exclude(current.token)
        snapshot = client.get('/api/ui-next/workspace').json()
        denied(snapshot['trash']['papers'][0]['paper'], snapshot)
        with PaperRepository.open(workspace) as repository:
            current = repository.get(paper.id)
            current = repository.clear_metadata(current.token)
            repository.unexclude(current.token)
        snapshot = client.get('/api/ui-next/workspace').json()
        item = snapshot['downloaded']['papers'][0]['paper']
        assert not item['metadata_present']
        denied(item, snapshot)


def test_captured_retry_after_workspace_reset_cannot_rebind_to_a_recreated_library(tmp_path, monkeypatch):
    config, workspace, paper = create_paper(tmp_path)
    def failed(_):
        raise RuntimeError('Controlled branch failure')
    monkeypatch.setattr('allfold.application.collection_planner.document_metadata_branch',
        lambda: BranchSpec('document', failed))
    monkeypatch.setattr('allfold.application.collection_planner.necessary_metadata_branch',
        lambda **_: BranchSpec('necessary-api', skip_reason='Not applicable'))
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    with TestClient(app, base_url='http://localhost') as client:
        registry = app.state.workspace_tasks.current()
        registry.submit(direct_ids=ExternalIds(doi='10.5555/decision'), metadata=paper.metadata,
            branches=app.state.collection_service.plan(paper=paper)).future.result(3)
        snapshot = client.get('/api/ui-next/workspace').json()
        item = snapshot['subjects'][0]['journals'][0]['papers'][0]
        request = dict(csrf_token=snapshot['csrf_token'], workspace_id=snapshot['workspace_id'], **retry_qualification(item))
        preview = client.get('/api/ui-next/settings/reset-preview').json()
        reset = client.post('/settings/workspace-reset', data=dict(csrf_token=snapshot['csrf_token'], reset_token=preview['reset_token']))
        assert reset.status_code == 200, reset.text
        assert not workspace.exists()
        workspace.mkdir()
        with PaperRepository.create(workspace) as repository:
            replacement_id = repository.workspace_id
            replacement = repository.snapshot()
        response = client.post(f'/api/papers/{paper.id}/collection/retry', json=request)
        assert response.status_code == 409 and response.json()['code'] == 'stale'
        with PaperRepository.open(workspace, expected_workspace_id=replacement_id) as repository:
            assert repository.snapshot() == replacement
