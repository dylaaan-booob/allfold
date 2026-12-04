"""HTTP observations of internal shared Paper tasks during the workflow cutover."""
from threading import Event
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from allfold.application.collection_runtime import BranchSpec
from allfold.models import ExternalIds
from allfold.persistence.paper_repository import InvalidPaperState, MetadataDelta, PaperRepository, PaperMetadata
from allfold.web.app import create_app
from electron_test_helpers import OfflineBridge
from library_application_helpers import create_paper
from library_helpers import queue_test_collection, seed_paper


def test_known_ended_collection_projects_storage_error_without_public_retry(tmp_path, monkeypatch):
    from allfold.persistence.paper_repository import PaperStorageError
    config, workspace, paper = create_paper(tmp_path)
    attempts = []
    def api(_):
        attempts.append(True)
        if len(attempts) == 1:
            raise RuntimeError('controlled branch failure')
        return MetadataDelta(abstract='Recovered explicitly')
    branches = (BranchSpec('document', lambda _: MetadataDelta(ordinary_dates=('2026-11-15',))),
                BranchSpec('necessary-api', api))
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path/'logs')
    with TestClient(app, base_url='http://localhost') as client:
        registry = app.state.workspace_tasks.current()
        with monkeypatch.context() as patch:
            def failed_finish(*args, **kwargs):
                raise PaperStorageError('controlled terminal store failure')
            patch.setattr(PaperRepository, 'finish_collection', failed_finish)
            task = registry.submit(token=paper.token, branches=branches)
            with pytest.raises(PaperStorageError):
                task.future.result(3)
        assert not registry.active
        preview = client.get('/api/ui/settings/reset-preview?scope=logs').json()
        reset = client.post('/settings/logs-reset', data={
            'csrf_token': app.state.csrf_token, 'reset_token': preview['reset_token']})
        assert reset.status_code == 200
        snapshot = client.get('/api/ui/workspace').json()
        item = snapshot['papers'][0]
        assert item['collection']['status'] == 'failed' and item['collection']['reason'] == 'storage-error'
        assert item['occupancy'] == dict(collection=False, download=False, local=None)
        assert 'retry_available' not in item['collection']
        route = f'/api/papers/{paper.id}/collection/retry'
        assert client.post(route, json={'csrf_token': snapshot['csrf_token']}).status_code == 404
        recovered = registry.retry(paper.id, branches=branches, expected_token=paper.token, expected_attempt=1)
        recovered.future.result(3)
        with PaperRepository.open(workspace) as repository:
            saved = repository.get(paper.id)
        assert saved.collection_status == 'completed' and saved.collection.attempt == 2
        assert saved.metadata.abstract == 'Recovered explicitly' and saved.metadata.ordinary_dates == ('2026-11-15',)
        assert len(attempts) == 2
        with pytest.raises(InvalidPaperState):
            registry.retry(paper.id, branches=branches, expected_token=paper.token, expected_attempt=1)


@pytest.mark.parametrize('batch', [False, True])
def test_workspace_and_batch_reads_crossing_retry_admission_use_one_attempt(tmp_path, monkeypatch, batch):
    from concurrent.futures import ThreadPoolExecutor

    config, _, paper = create_paper(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    first_read, retry_running, show_snapshot, finish = Event(), Event(), Event(), Event()
    read_method = 'snapshot_many' if batch else 'snapshot'
    read = getattr(PaperRepository, read_method)

    def hold_earlier_facts(repository, *args, **kwargs):
        snapshot = read(repository, *args, **kwargs)
        if not first_read.is_set():
            first_read.set()
            assert show_snapshot.wait(5)
        return snapshot

    def collect(_):
        retry_running.set()
        assert finish.wait(5)

    with TestClient(app, base_url='http://localhost') as client, ThreadPoolExecutor() as pool:
        registry = app.state.workspace_tasks.current()
        failed = registry.submit(token=paper.token, branches=(BranchSpec('document', skip_reason='fixture'), BranchSpec('necessary-api'))).future.result(3)
        assert failed.collection_status == 'failed'
        prior = client.get('/api/ui/workspace').json()['papers'][0]
        monkeypatch.setattr(PaperRepository, read_method, hold_earlier_facts)
        route = '/api/papers' if batch else '/api/ui/workspace'
        params = dict(repository_id=str(paper.repository_id), paper_id=str(paper.id)) if batch else None
        reading = pool.submit(client.get, route, params=params)
        try:
            assert first_read.wait(2)
            task = registry.retry(paper.id, expected_token=failed.token, expected_attempt=1,
                branches=(BranchSpec('document', skip_reason='fixture'), BranchSpec('necessary-api', collect)))
            assert retry_running.wait(2)
            show_snapshot.set()
            view = reading.result(3).json()
            response = view['papers'][0]
            assert response['observation'] == view['observation'] > prior['observation']
            assert response['collection']['attempt'] == 2 and response['collection']['active']
            assert response['occupancy']['collection'] and not response['collection']['cleaning_up']
        finally:
            show_snapshot.set()
            finish.set()
        task.future.result(3)


def test_projection_of_a_later_external_library_never_binds_or_normalizes_it(tmp_path):
    from test_web_app import write_valid_config
    config, workspace = write_valid_config(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    with TestClient(app, base_url='http://localhost') as client:
        assert app.state.workspace_tasks.peek() is None
        workspace.mkdir()
        with PaperRepository.create(workspace) as repository:
            failed = queue_test_collection(repository, lifecycle_id=uuid4(),
                branches=('document', 'necessary-api'), direct_ids=ExternalIds(pmid='42'), metadata=PaperMetadata(title='Failed'))
            for name in ('document', 'necessary-api'):
                repository.commit_collection_branch(failed.token, name, sequence=1, outcome='failed')
            repository.finish_collection(failed.token)
            queued = queue_test_collection(repository, lifecycle_id=uuid4(),
                branches=('document', 'necessary-api'), direct_ids=ExternalIds(pmid='43'), metadata=PaperMetadata(title='Queued'))
            before = repository.snapshot()
        snapshot = client.get('/api/ui/workspace')
        assert snapshot.status_code == 200
        assert app.state.workspace_tasks.peek() is None
        assert not snapshot.json()['initialized']
        assert snapshot.json()['papers'] == []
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
        seed_paper(repository, direct_ids=ExternalIds(pmid='42'),
            metadata=PaperMetadata(title='Different Workspace'))
        other_id = repository.repository_id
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
        view = client.get('/api/ui/workspace').json()
        assert view['repository_id'] == str(paper.repository_id) != str(other_id)
        assert client.get('/api/login/state').status_code == 200
        assert client.get('/api/ui/library/covers/search').status_code == 200
        assert client.get('/api/research/workspaces').json()['repository_id'] == view['repository_id']
        assert host.accepted is accepted
        with PaperRepository.open(workspace, read_only=True) as repository:
            assert repository.snapshot() == original
