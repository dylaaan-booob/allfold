import pytest

from allfold.application.workspace import PaperStatus, load_workspace
from allfold.persistence.paper_repository import PaperRepository
from allfold.persistence.paper_models import PaperMetadata
from allfold.models import ExternalIds
from library_helpers import seed_body, seed_paper


def test_workspace_reads_only_sqlite_and_keeps_identity_only_body(tmp_path):
    workspace = tmp_path / 'workspace'
    assert not load_workspace(workspace).initialized
    assert not workspace.exists()
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        paper = seed_paper(repository, direct_ids=ExternalIds(doi='10.5555/paper'),
            metadata=PaperMetadata(title='A real paper', abstract='Saved'))
        paper = seed_body(repository, paper.token, 'Documents/retained.pdf')
        paper = repository.exclude(paper.token)
        paper = repository.clear_metadata(paper.token)
        repository.unexclude(paper.token)
    snapshot = load_workspace(workspace)
    assert snapshot.initialized
    projected, = snapshot.papers
    assert projected.status == PaperStatus.DOWNLOADED
    assert projected.paper_id == paper.id
    assert projected.title is None and not projected.metadata_present
    assert projected.identity_label == 'doi:10.5555/paper'
    assert not (workspace / 'Papers').exists()


def test_http_run_initializes_single_library_then_reopens_local_read_and_trash(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import ExitStack
    import os
    from pathlib import Path
    import sqlite3
    from threading import Event, get_ident
    import httpx
    from fastapi.testclient import TestClient
    from allfold.application.collection_planner import ProductionCollectionService
    from allfold.application.collection_runtime import BranchSpec, WorkspaceRegistry
    from allfold.web.app import create_app
    from allfold.http_client import create_http_client
    from electron_test_helpers import OfflineBridge
    from test_pubmed_discovery import article
    from test_web_app import write_valid_config

    config, workspace = write_valid_config(tmp_path)
    config.write_text(config.read_text() + 'enabled_providers: [pubmed]\n')
    collection_started, release_collection = Event(), Event()
    release_discovery, paper_committed, release_registration = Event(), Event(), Event()
    requests = []
    def respond(request):
        requests.append(request.url)
        if request.url.path.endswith('esearch.fcgi'):
            assert release_discovery.wait(10), 'Fixture did not release Run discovery'
            return httpx.Response(200, json={'esearchresult': {'count': '1', 'idlist': ['42'], 'webenv': 'fixture', 'querykey': '1'}})
        if request.url.path.endswith('efetch.fcgi'):
            return httpx.Response(200, text='<PubmedArticleSet>' + article('42', '0006-341X') + '</PubmedArticleSet>')
        if request.url.host == 'www.ebi.ac.uk':
            return httpx.Response(200, json={'hitCount': 0, 'resultList': {'result': []}})
        assert request.url.host == 'api.openalex.org'
        return httpx.Response(200, json={'meta': {'count': 0}, 'results': []})
    def isolated_http(**kwargs):
        return create_http_client(**(kwargs | {'transport': httpx.MockTransport(respond)}))
    monkeypatch.setattr('allfold.providers.provider_http.create_http_client', isolated_http)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    def wait_for_fixture(_context):
        collection_started.set()
        assert release_collection.wait(10), 'Fixture did not release the background collection'
    monkeypatch.setattr(ProductionCollectionService, 'plan',
        lambda self, **kwargs: (BranchSpec('fixture-wait', wait_for_fixture, service_id=None),))
    register = WorkspaceRegistry.register

    def hold_run_after_commit(registry, task):
        paper_committed.set()
        assert release_registration.wait(10), 'Fixture did not release Run registration'
        return register(registry, task)

    monkeypatch.setattr(WorkspaceRegistry, 'register', hold_run_after_commit)
    origin = 'http://127.0.0.1:18767'
    with TestClient(app, base_url=origin) as client, ExitStack() as lifecycle:
        socket = lifecycle.enter_context(client.websocket_connect(
            'ws://127.0.0.1:18767/api/business/ws', headers={'origin': origin}))
        lifecycle.callback(release_collection.set)
        lifecycle.callback(release_registration.set)
        lifecycle.callback(release_discovery.set)
        socket.send_json(dict(type='auth', token=client.get('/api/business/bootstrap').json()['token']))
        ready = socket.receive_json()
        assert ready['type'] == 'ready'

        def changes_before_marker(resource):
            marker = dict(domain='library-cover-image', resource=resource)
            app.state.business_changes.publish(**marker)
            seen = []
            while marker not in seen:
                frame = socket.receive_json()
                assert frame['type'] == 'changed' and frame['context'] == ready['context']
                seen.extend(frame['changes'])
            return seen

        empty = client.get('/api/ui/workspace')
        assert empty.status_code == 200 and not empty.json()['initialized']
        assert not (workspace / 'papers.sqlite').exists()
        csrf = empty.json()['csrf_token']
        started = client.post('/api/ui/run', json={'csrf_token': csrf, 'enabled_providers': ['pubmed']})
        assert started.status_code == 200
        assert dict(domain='workspace-structure', resource='papers-initialized') in changes_before_marker('first-library')
        initialized = client.get('/api/ui/workspace').json()
        assert initialized['initialized'] and initialized['workspace_id'] and initialized['papers'] == []
        release_discovery.set()
        assert paper_committed.wait(5)
        paper_ids = {item['resource'] for item in changes_before_marker('first-paper') if item['domain'] == 'paper'}
        assert len(paper_ids) == 1
        discovered = client.get('/api/papers', params=dict(workspace_id=initialized['workspace_id'], paper_id=paper_ids.pop()))
        assert discovered.status_code == 200
        assert discovered.json()['papers'][0]['journal_key'] == '0006-341X'
        assert client.get('/api/ui/run').json()['snapshot']['status'] == 'RUNNING'
        release_registration.set()
        app.state.run_coordinator.join()
        result = client.get('/api/ui/run').json()
        assert result['current_result']['created_papers'] == 1
        snapshot = client.get('/api/ui/workspace').json()
        item = snapshot['papers'][0]
        assert item['metadata_present'] and 'doi' not in item and 'doi' not in item['external_ids'] and item['external_ids']['pmid'] == '42'
        assert item['ordinary_dates'] == ['2026-04-02', '2026-09-12', '2026-10-03']
        assert not (workspace / 'Papers').exists() and not (workspace / 'Inbox.base').exists()
        workspace_id, paper_id = snapshot['workspace_id'], item['id']
        try:
            assert collection_started.wait(5)
            read_fields = lambda: client.get(f'/api/papers/{paper_id}/fields', params={'workspace_id': workspace_id})
            published = read_fields()
            assert published.status_code == 200, published.text
            assert published.json()['authors'] == ['Ada Smith']

            # Schedule an ordinary journal unlink during the public reader's
            # lstat. Return the opened inode's stat after the real commit to
            # model observing an already-unlinked journal on macOS.
            journal = workspace / 'papers.sqlite-journal'
            reader_has_inode, writer_closed = Event(), Event()
            writer_thread, lstat = get_ident(), Path.lstat
            def stat_during_close(candidate, *args, **kwargs):
                if candidate != journal or get_ident() == writer_thread or reader_has_inode.is_set():
                    return lstat(candidate, *args, **kwargs)
                with journal.open('rb') as old_journal:
                    reader_has_inode.set()
                    assert writer_closed.wait(5)
                    return os.fstat(old_journal.fileno())

            with ThreadPoolExecutor(1) as reader:
                connection = sqlite3.connect(workspace / 'papers.sqlite')
                try:
                    connection.execute('UPDATE library_state SET revision = revision + 1')
                    with monkeypatch.context() as scheduling:
                        scheduling.setattr(Path, 'lstat', stat_during_close)
                        overlapping = reader.submit(read_fields)
                        assert reader_has_inode.wait(5)
                        connection.commit()
                        connection.close()
                        writer_closed.set()
                        fields_response = overlapping.result(5)
                finally:
                    connection.close()
                    writer_closed.set()
            assert fields_response.status_code == 200, fields_response.text
            fields = fields_response.json()
            assert fields['revision'] == published.json()['revision']
        finally:
            release_collection.set()
        # Local actions do not need the global Browser owner or Run slot.
        owner = app.state.browser_task_lock.acquire('fixture')
        try:
            edited = client.post(f'/api/papers/{paper_id}/abstract/input', json={
                'csrf_token': csrf, 'workspace_id': workspace_id, 'revision': fields['revision'], 'abstract': 'Human summary'})
            assert edited.status_code == 200 and edited.json()['paper']['abstract'] == 'Human summary'
            rejected = client.post(f'/api/ui/papers/{paper_id}/reject', json={
                'csrf_token': csrf, 'workspace_id': workspace_id})
            assert rejected.status_code == 200 and rejected.json()['paper']['status'] == 'trash'
        finally:
            app.state.browser_task_lock.release(owner)
    before_reopen = len(requests)
    reopened = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    with TestClient(reopened, base_url='http://localhost') as client:
        snapshot = client.get('/api/ui/workspace').json()
        assert snapshot['workspace_id'] == workspace_id
        assert snapshot['counts']['candidates'] == 0 and snapshot['counts']['trash'] == 1
        item = snapshot['papers'][0]
        assert item['id'] == paper_id and item['abstract'] == 'Human summary'
        assert len(requests) == before_reopen


def test_corrupt_library_get_returns_error_without_overwrite(tmp_path):
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from test_web_app import write_valid_config
    config, workspace = write_valid_config(tmp_path)
    workspace.mkdir()
    database = workspace / 'papers.sqlite'
    database.write_bytes(b'not a SQLite database')
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        result = client.get('/api/ui/workspace')
        assert result.status_code == 409
        assert 'initialized' not in result.json()
    assert database.read_bytes() == b'not a SQLite database'


def test_batch_paper_read_is_bounded_and_distinguishes_hidden_and_missing(tmp_path, monkeypatch):
    from uuid import uuid4
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from library_application_helpers import create_paper

    config, workspace, paper = create_paper(tmp_path)
    with PaperRepository.open(workspace) as repository:
        hidden = seed_paper(repository, direct_ids=ExternalIds(pmid='47'),
            metadata=PaperMetadata(title='Hidden'))
        hidden = repository.exclude(hidden.token)
        hidden = repository.clear_metadata(hidden.token)
        repository.unexclude(hidden.token)
        unrelated = seed_paper(repository, direct_ids=ExternalIds(pmid='48'),
            metadata=PaperMetadata(title='Unrelated'))
        saved_revision = repository.revision

    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    missing = uuid4()
    read = PaperRepository._read
    read_ids = []

    def observe(repository, connection, paper_id):
        read_ids.append(paper_id)
        return read(repository, connection, paper_id)

    def unexpected_journal_read(*args, **kwargs):
        raise AssertionError('Batch loaded full Journal resources')

    monkeypatch.setattr(PaperRepository, '_read', observe)
    monkeypatch.setattr('allfold.web.settings_api.local_journal_metadata', unexpected_journal_read)
    params = [('workspace_id', str(paper.workspace_id))]
    ids = [('paper_id', str(key)) for key in (hidden.id, missing, paper.id)]
    with TestClient(app, base_url='http://localhost') as client:
        result = client.get('/api/papers', params=params + ids)
        assert result.status_code == 200, result.text
        assert result.headers['X-Allfold-State-Context'] == app.state.business_changes.context_stamp
        data = result.json()
        assert data['revision'] == saved_revision
        assert data['missing'] == [str(missing)]
        assert [(item['id'], item['status']) for item in data['papers']] == [
            (str(hidden.id), None), (str(paper.id), 'candidate')]
        assert unrelated.id not in read_ids and set(read_ids) == {hidden.id, missing, paper.id}
        assert all(item['observation'] == data['observation'] for item in data['papers'])
        assert data['papers'][1]['journal_key'] == '0006-341X'
        for invalid in ([], ids + ids, [('paper_id', 'invalid')],
                        [('paper_id', str(uuid4())) for _ in range(65)]):
            assert client.get('/api/papers', params=params + invalid).status_code == 422
        assert client.get('/api/papers', params=[('workspace_id', str(uuid4())), *ids]).status_code == 409


def test_paper_admission_changes_at_the_same_persistent_revision(tmp_path):
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from library_application_helpers import create_paper

    config, _, paper = create_paper(tmp_path)
    bridge = OfflineBridge()
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path / 'logs')
    host = app.state.workspace_tasks
    with TestClient(app, base_url='http://localhost') as client:
        def read():
            response = client.get('/api/papers', params={'workspace_id': str(paper.workspace_id), 'paper_id': str(paper.id)})
            assert response.status_code == 200, response.text
            return response.json()['papers'][0]

        disconnected = read()
        bridge.connected = True
        connected = read()
        maintenance = host.begin_change(require_idle=True)
        try:
            closed = read()
        finally:
            host.finish_change(maintenance)
        reopened = read()
        assert [item['admission'] for item in (disconnected, connected, closed, reopened)] == [
            {'workspace': True, 'native': False}, {'workspace': True, 'native': True},
            {'workspace': False, 'native': True}, {'workspace': True, 'native': True},
        ]
        assert disconnected['revision'] == connected['revision'] == closed['revision'] == reopened['revision']
        assert disconnected['observation'] < connected['observation'] < closed['observation'] < reopened['observation']


def test_batch_rejects_an_observed_database_replaced_with_the_same_uuid(tmp_path):
    from shutil import copyfile
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from test_web_app import write_valid_config

    config, workspace = write_valid_config(tmp_path)
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        paper = seed_paper(repository, direct_ids=ExternalIds(pmid='49'),
            metadata=PaperMetadata(title='Observed'))
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    host = app.state.workspace_tasks
    change = host.begin_change(whole=True)
    host.drain_change(change)
    host.finish_change(change)
    with TestClient(app, base_url='http://localhost') as client:
        assert app.state.workspace_tasks.peek() is None
        params = {'workspace_id': str(paper.workspace_id), 'paper_id': str(paper.id)}
        assert client.get('/api/papers', params=params).status_code == 200
        database = workspace / 'papers.sqlite'
        retired = workspace / 'retired.fixture'
        database.rename(retired)
        copyfile(retired, database)
        for response in (client.get('/api/papers', params=params), client.get('/api/ui/workspace')):
            assert response.status_code == 409 and response.json()['workspace_invalidated'] is True
        denied = client.post(f'/api/ui/papers/{paper.id}/reject',
            json=dict(workspace_id=str(paper.workspace_id), csrf_token=app.state.csrf_token))
        assert denied.status_code == 409
        assert app.state.workspace_tasks.peek() is None
        with PaperRepository.open(workspace, read_only=True) as repository:
            assert not repository.get(paper.id).excluded


def test_batch_interrupted_by_a_catalog_save_is_retryable_without_invalidating_workspace(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from dataclasses import replace
    from threading import Event
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from library_application_helpers import create_paper

    config, _, paper = create_paper(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    host = app.state.workspace_tasks
    captured, release = Event(), Event()
    read = PaperRepository.snapshot_many

    def delay_once(repository, papers):
        snapshot = read(repository, papers)
        if not captured.is_set():
            captured.set()
            assert release.wait(5)
        return snapshot

    monkeypatch.setattr(PaperRepository, 'snapshot_many', delay_once)
    params = {'workspace_id': str(paper.workspace_id), 'paper_id': str(paper.id)}
    with TestClient(app, base_url='http://localhost') as client, ThreadPoolExecutor() as pool:
        pending = pool.submit(client.get, '/api/papers', params=params)
        try:
            assert captured.wait(5)
            accepted = host.accepted
            host.publish_configuration(replace(accepted, browser=replace(accepted.browser, groups=('New group',))))
        finally:
            release.set()
        interrupted = pending.result(5)
        assert interrupted.status_code == 503 and not interrupted.json().get('workspace_invalidated')
        assert client.get('/api/papers', params=params).json()['papers'][0]['id'] == str(paper.id)


def test_stale_context_cannot_send_paper_reads_or_commands_to_the_new_context(tmp_path):
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from library_application_helpers import create_paper

    config, workspace, paper = create_paper(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    with TestClient(app, base_url='http://localhost') as client:
        changes = app.state.business_changes
        stamp = changes.context_stamp
        changes.advance_context()
        headers = {'X-Allfold-State-Context': stamp}
        response = client.get('/api/papers', params=dict(workspace_id=str(paper.workspace_id), paper_id=str(paper.id)),
                              headers=headers)
        assert response.status_code == 409 and response.headers['X-Allfold-State-Context'] == changes.context_stamp
        denied = client.post(f'/api/ui/papers/{paper.id}/reject',
            headers=headers, json=dict(workspace_id=str(paper.workspace_id), csrf_token=app.state.csrf_token))
        assert denied.status_code == 409
    with PaperRepository.open(workspace, read_only=True) as repository:
        assert repository.get(paper.id) == paper


def test_admitted_paper_request_cannot_retarget_a_workspace_copy_while_queued(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from shutil import copyfile
    from threading import Event
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from allfold.web.settings_guard import accept_task_configuration
    from electron_test_helpers import OfflineBridge
    from library_application_helpers import create_paper

    config, workspace, paper = create_paper(tmp_path)
    replacement = tmp_path / 'replacement'
    replacement.mkdir()
    copyfile(workspace / 'papers.sqlite', replacement / 'papers.sqlite')
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    write_reached, read_reached, release = Event(), Event(), Event()
    read_batch = app.state.paper_projection.batch

    def hold_after_accept(application):
        accepted = accept_task_configuration(application)
        write_reached.set()
        assert release.wait(5)
        return accepted

    def hold_before_read(workspace_id, paper_ids):
        read_reached.set()
        assert release.wait(5)
        return read_batch(workspace_id, paper_ids)

    monkeypatch.setattr('allfold.web.ui.accept_task_configuration', hold_after_accept)
    monkeypatch.setattr(app.state.paper_projection, 'batch', hold_before_read)
    with TestClient(app, base_url='http://localhost') as client, ThreadPoolExecutor() as pool:
        stamp = app.state.business_changes.context_stamp
        headers = {'X-Allfold-State-Context': stamp}
        pending = pool.submit(client.post, f'/api/ui/papers/{paper.id}/reject',
            json=dict(workspace_id=str(paper.workspace_id), expected_status='candidate', csrf_token=app.state.csrf_token),
            headers=headers)
        reading = pool.submit(client.get, '/api/papers',
            params=dict(workspace_id=str(paper.workspace_id), paper_id=str(paper.id)), headers=headers)
        try:
            assert write_reached.wait(5) and read_reached.wait(5)
            config.write_text(config.read_text().replace('output_dir: workspace', 'output_dir: replacement'))
            accept_task_configuration(app)
            assert app.state.workspace_tasks.peek().workspace == replacement
            next_stamp = app.state.business_changes.context_stamp
            assert next_stamp != stamp
        finally:
            release.set()
        assert pending.result(5).status_code == 409
        changed = reading.result(5)
        assert changed.status_code == 409 and changed.headers['X-Allfold-State-Context'] == next_stamp
    for library in (workspace, replacement):
        with PaperRepository.open(library, read_only=True) as repository:
            assert not repository.get(paper.id).excluded


@pytest.mark.parametrize('initialized', [False, True])
def test_workspace_reads_stay_on_old_path_until_context_advances(tmp_path, monkeypatch, initialized):
    from concurrent.futures import ThreadPoolExecutor
    from shutil import copyfile
    from threading import Event
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from allfold.web import settings_guard
    from electron_test_helpers import OfflineBridge
    from library_application_helpers import create_paper

    config, workspace, paper = create_paper(tmp_path)
    replacement = tmp_path / 'replacement'
    if initialized:
        replacement.mkdir()
        copyfile(workspace / 'papers.sqlite', replacement / 'papers.sqlite')
    else:
        workspace.rename(replacement)
    with PaperRepository.open(replacement) as repository:
        repository.edit_metadata(paper.token, {'title': 'Replacement Paper'})
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    published, finish = Event(), Event()
    settle = settings_guard.settle_settings_effects

    def delay_publication(application, effects):
        if effects.get('workspace_changed'):
            published.set()
            assert finish.wait(5)
        return settle(application, effects)

    monkeypatch.setattr(settings_guard, 'settle_settings_effects', delay_publication)
    with TestClient(app, base_url='http://localhost') as client, ThreadPoolExecutor() as pool:
        stamp = app.state.business_changes.context_stamp
        headers = {'X-Allfold-State-Context': stamp}
        params = dict(workspace_id=str(paper.workspace_id), paper_id=str(paper.id))
        original = client.get('/api/ui/workspace', headers=headers).json()
        assert original['initialized'] is initialized
        config.write_text(config.read_text().replace('output_dir: workspace', 'output_dir: replacement'))
        switching = pool.submit(settings_guard.accept_task_configuration, app)
        try:
            assert published.wait(5)
            assert app.state.business_changes.context_stamp == stamp
            current = client.get('/api/ui/workspace', headers=headers)
            assert current.status_code == 200, current.text
            assert current.json()['workspace_id'] == original['workspace_id']
            assert [item['title'] for item in current.json()['papers']] == [item['title'] for item in original['papers']]
            batch = client.get('/api/papers', params=params, headers=headers)
            if initialized:
                assert batch.status_code == 200 and batch.json()['papers'][0]['title'] == paper.metadata.title
            else:
                assert batch.status_code == 409 and 'papers' not in batch.json()
        finally:
            finish.set()
        switching.result(5)
        assert client.get('/api/ui/workspace', headers=headers).status_code == 409
        assert client.get('/api/ui/workspace').json()['papers'][0]['title'] == 'Replacement Paper'
        assert client.get('/api/papers', params=params).json()['papers'][0]['title'] == 'Replacement Paper'


def test_decision_receipt_survives_its_follow_up_projection_failure(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from allfold.persistence.paper_repository import PaperDatabaseBusy
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from library_application_helpers import create_paper

    config, workspace, paper = create_paper(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')

    def unavailable(*args, **kwargs):
        raise PaperDatabaseBusy('Isolated read failure')

    monkeypatch.setattr(app.state.paper_projection, 'single', unavailable)
    with TestClient(app, base_url='http://localhost') as client:
        response = client.post(f'/api/ui/papers/{paper.id}/reject',
            json=dict(workspace_id=str(paper.workspace_id), csrf_token=app.state.csrf_token))
        assert response.status_code == 200
        assert response.json()['outcome'] == 'reject' and response.json()['refresh_error']
        assert 'paper' not in response.json()
    with PaperRepository.open(workspace, read_only=True) as repository:
        assert repository.get(paper.id).excluded


def test_workspace_projection_uses_saved_primary_doi_with_multiple_direct_aliases(tmp_path):
    from allfold.persistence.paper_models import DirectIdentity
    from allfold.application.paper_projection import paper_payload
    from allfold.application.paper_task_state import PaperTaskState
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        paper = seed_paper(repository, direct_ids=ExternalIds(doi='10.5555/zzz'),
            additional_identities=(DirectIdentity('doi', '10.5555/aaa'),),
            metadata=PaperMetadata(title='Article', publication_type='journal'))
    projected, = load_workspace(workspace).papers
    assert projected.status == PaperStatus.CANDIDATE
    assert projected.paper_id == paper.id and projected.external_ids.doi == '10.5555/zzz'
    assert projected.identity_label == 'doi:10.5555/zzz'
    payload = paper_payload(projected, PaperTaskState(), workspace_open=False, retry_reason='workspace-maintenance',
                            download_open=False, connected=False)
    assert 'doi' not in payload and payload['external_ids']['doi'] == '10.5555/zzz'


def test_saved_preprint_proof_reopens_without_queries_and_old_routes_are_unmatched(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    import pytest
    from fastapi.testclient import TestClient
    from allfold.models import EvidenceDate, MetadataSource, ProviderRecordRef
    from allfold.persistence.paper_models import PreprintResult
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from library_application_helpers import create_paper, read_paper

    url = 'https://arxiv.org/abs/2204.12345'
    proof = EvidenceDate(kind='preprint', provider='arxiv', record_id='2204.12345',
        year=2022, month=4, day=2, version='v1', version_family='arxiv:2204.12345',
        first_version=True, publication_type='preprint', url=url)
    relation = ProviderRecordRef(provider='arxiv', record_id='2204.12345', relation='preprint')
    source = MetadataSource(provider='arxiv', record_id='2204.12345', url=url,
        retrieved_at=datetime(2026, 1, 1, tzinfo=timezone.utc), role='supplement')
    config, workspace, paper = create_paper(tmp_path, notes='Saved notes', abstract='Saved abstract',
        ordinary_dates=('2026-01-02',), first_public_at='2022-04-02',
        preprints=(PreprintResult(provider='arxiv', identifier='2204.12345', date='2022-04-03',
            version='v2', url=url),), preprint_evidence=(proof,), preprint_relations=(relation,), sources=(source,))
    body = workspace / 'Documents' / 'saved.pdf'
    body.parent.mkdir()
    body.write_bytes(b'%PDF-isolated-saved-body')
    with PaperRepository.open(workspace) as repository:
        paper = seed_body(repository, paper.token, 'Documents/saved.pdf')
    monkeypatch.setattr('allfold.providers.provider_http.create_http_client',
        lambda **_: pytest.fail('Reading saved evidence dispatched a Provider request'))
    for _ in range(2):
        app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
        with TestClient(app, base_url='http://localhost') as client:
            snapshot = client.get('/api/ui/workspace').json()
            item = snapshot['papers'][0]
            assert item['id'] == str(paper.id) and item['first_public_at'] == '2022-04-02'
            assert item['ordinary_dates'] == ['2026-01-02']
            assert {entry['date'] for entry in item['preprints']} == {'2022-04-02', '2022-04-03'}
            assert all(entry['url'] == url for entry in item['preprints'])
            assert item['preprint_relations'] == [relation.model_dump(mode='json', exclude_none=True)]
            assert item['notes'] == 'Saved notes' and item['abstract'] == 'Saved abstract' and item['body_present']
            assert item['sources'][0]['url'] == url
            for method, action in [('GET', 'state'), ('POST', 'start'), ('POST', 'cancel')]:
                retired = client.request(method, f'/api/papers/{paper.id}/preprint-lookup/{action}')
                unmatched = client.request(method, f'/api/papers/{paper.id}/unknown-operation')
                assert retired.status_code == unmatched.status_code == 404
                assert retired.json() == unmatched.json()
        current = read_paper(workspace, paper.id)
        assert current.metadata == paper.metadata and current.body == paper.body
        assert current.identities == paper.identities and current.collection_status == paper.collection_status
    assert body.read_bytes() == b'%PDF-isolated-saved-body'


def test_trash_retains_authoritative_journal_group_until_metadata_is_cleared(tmp_path):
    from fastapi.testclient import TestClient
    from allfold.config import JournalConfig
    from settings_api_helpers import seed_library
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from library_application_helpers import create_paper

    config, _, paper = create_paper(tmp_path)
    seed_library(config, JournalConfig(name='Biometrics', issn='0006-341X', group='Statistics'),
                 groups=('Statistics',))
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        initial = client.get('/api/ui/workspace').json()
        assert initial['sources'] == [{'key': '0006-341X', 'name': 'Biometrics'}]
        assert initial['papers'][0]['status'] == 'candidate'
        assert initial['papers'][0]['journal_key'] == '0006-341X'
        body = {'csrf_token': initial['csrf_token'], 'workspace_id': initial['workspace_id']}
        endpoint = f'/api/ui/papers/{paper.id}'
        assert client.post(f'{endpoint}/reject', json=body).status_code == 200
        snapshot = client.get('/api/ui/workspace').json()
        assert snapshot['counts']['candidates'] == 0
        assert snapshot['papers'][0]['status'] == 'trash'
        assert snapshot['sources'] == [{'key': '0006-341X', 'name': 'Biometrics'}]
        assert snapshot['papers'][0]['journal_key'] == '0006-341X'
        assert client.post(f'{endpoint}/restore', json=body).status_code == 200
        restored = client.get('/api/ui/workspace').json()['papers'][0]
        assert restored['status'] == 'candidate' and restored['journal_key'] == '0006-341X'
        assert client.post(f'{endpoint}/reject', json=body).status_code == 200
        assert client.post(f'{endpoint}/clear-metadata', json=body).status_code == 200
        cleared = client.get('/api/ui/workspace').json()['papers'][0]
        assert cleared['status'] == 'trash' and not cleared['metadata_present']
        assert cleared['journal_key'] is None and not cleared['journal_issns']


def test_workspace_uses_current_journal_matches_for_display_and_retry(tmp_path, monkeypatch):
    from uuid import uuid4
    from fastapi.testclient import TestClient
    from allfold.config import AccessService, JournalConfig
    from allfold.web.app import create_app
    from allfold.web.settings_guard import accept_task_configuration
    from electron_test_helpers import OfflineBridge
    from settings_api_helpers import seed_library
    from test_web_app import write_valid_config

    config, workspace = write_valid_config(tmp_path)
    a = AccessService.create('First', 'https://first.example/', access_method='manual')
    b = AccessService.create('Second', 'https://second.example/', access_method='manual')
    first = JournalConfig(name='Stored Journal', issn='0006-341X', eissn='1541-0420', access_service_id=a.id)
    second = JournalConfig(name='Other Journal', issn='0090-5364', access_service_id=a.id)
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        def failed(suffix, identifiers):
            task = repository.admit_collection(repository.workspace_id, lifecycle_id=uuid4(), branches=('document',),
                direct_ids=ExternalIds(doi=f'10.5555/{suffix}'),
                metadata=PaperMetadata(title=suffix, journal='Saved venue', journal_issns=identifiers))
            repository.commit_collection_branch(task.token, 'document', sequence=1, outcome='failed')
            return repository.finish_collection(task.token)
        unique = failed('unique', (first.eissn, first.issn, first.eissn))
        multiple = failed('multiple', (second.issn, first.eissn))
        revision = repository.revision

    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    originals = JournalConfig.identifiers
    with TestClient(app, base_url='http://localhost') as client:
        previous_observation = 0
        for journals, key, manual in [
            ((first,), first.key, a.id),
            ((second, first), None, a.id),
            ((first, second.model_copy(update={'access_service_id': b.id})), None, None),
            ((first, second.model_copy(update={'access_service_id': None})), None, None),
            ((), None, None),
            ((second.model_copy(update={'access_service_id': b.id}),), second.key, b.id),
        ]:
            seed_library(config, *journals, access_services=(a, b))
            accept_task_configuration(app)
            # Reading Journal identifiers should cost one pass over the accepted Library.
            inspected = []
            def identifiers(journal):
                inspected.append(journal.key)
                return originals.fget(journal)
            with monkeypatch.context() as patch:
                patch.setattr(JournalConfig, 'identifiers', property(identifiers))
                response = client.get('/api/ui/workspace')
            assert response.status_code == 200, response.text
            data = response.json()
            assert data['revision'] == revision and data['observation'] > previous_observation
            previous_observation = data['observation']
            rows = {paper['id']: paper for paper in data['papers']}
            assert rows[str(unique.id)]['journal_key'] == (first.key if first in journals else None)
            item = rows[str(multiple.id)]
            assert item['journal_key'] == key
            assert item['collection']['retry_service_id'] == manual
            assert item['collection']['retry_reason'] == ('service-unprepared' if manual else None)
            assert item['journal'] == 'Saved venue' and item['journal_issns'] == [second.issn, first.eissn]
            assert len(inspected) <= len(journals)
    with PaperRepository.open(workspace, read_only=True) as reader:
        assert reader.snapshot() == (revision, (unique, multiple))


def test_full_workspace_wire_matches_generic_encoding_of_projected_papers(tmp_path, monkeypatch):
    from dataclasses import replace
    from datetime import datetime
    from fastapi.encoders import jsonable_encoder
    from fastapi.responses import JSONResponse
    from fastapi.testclient import TestClient
    from allfold.application.paper_task_state import DownloadExecution, PaperOccupancy, PaperTaskState
    from allfold.models import EvidenceDate, MetadataSource
    from allfold.persistence.paper_repository import PaperDatabaseBusy
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from test_web_app import write_valid_config

    config, workspace = write_valid_config(tmp_path)
    stamp = datetime.fromisoformat('2025-10-01T01:02:03+08:00')
    private = 'PRIVATE-FIXTURE-MARKER'
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        rich = seed_paper(repository, direct_ids=ExternalIds(doi='10.5555/rich', pmid='42'),
            metadata=PaperMetadata(title='A “β” 论文', journal_issns=('0006-341X',), notes='line 1\n行二',
                discovered_at=stamp, publication_date='2026', ordinary_dates=('2025-02-04',),
                preprint_evidence=(EvidenceDate(kind='preprint', provider='arxiv', year=2024, month=5,
                    url=f'http://127.0.0.1/{private}'),), sources=(MetadataSource(provider='pubmed', record_id='42',
                    retrieved_at=stamp, url=f'https://example.org/source?X-Amz-Signature={private}'),)))
        downloaded = seed_paper(repository, direct_ids=ExternalIds(doi='10.5555/downloaded'),
            metadata=PaperMetadata(title='B', discovered_at=stamp))
        downloaded = seed_body(repository, downloaded.token, f'Documents/{private}.pdf', size_bytes=23)
        trash = seed_paper(repository, direct_ids=ExternalIds(pmid='43'),
            metadata=PaperMetadata(title='C', discovered_at=stamp))
        trash = repository.exclude(trash.token)
        hidden = seed_paper(repository, direct_ids=ExternalIds(pmid='44'), metadata=PaperMetadata(title='Clear'))
        hidden = repository.unexclude(repository.clear_metadata(repository.exclude(hidden.token).token).token)
        ordered = (rich, downloaded, trash, hidden)
        revision = repository.revision

    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    host = app.state.workspace_tasks
    capture = host.read_papers
    def with_progress(*args, **kwargs):
        return replace(capture(*args, **kwargs), states={rich.id: PaperTaskState(occupancy=PaperOccupancy(download=True),
            download=DownloadExecution('synthetic-task', False, True, 400, 12, 23, 2),
            source_observations=((('pdf_attempt', 1), ('source', 'P2')), (('pdf_attempt', 2), ('source', 'P4'))))})
    monkeypatch.setattr(host, 'read_papers', with_progress)
    converted = []
    def observe_encoder(data):
        converted.append(tuple(data))
        return jsonable_encoder(data)
    monkeypatch.setattr('allfold.web.ui.jsonable_encoder', observe_encoder)

    with TestClient(app, base_url='http://localhost') as client:
        batch = client.get('/api/papers', params=[('workspace_id', str(rich.workspace_id)),
                           *(('paper_id', str(p.id)) for p in ordered)])
        assert batch.status_code == 200 and len(converted) == 1
        expected = batch.json()
        observation = expected['observation'] + 1
        papers = expected['papers']
        for paper in papers:
            paper['observation'] = observation
        assert [p['status'] for p in papers] == ['candidate', 'downloaded', 'trash', None]
        assert papers[0]['discovered_at'] == papers[0]['sources'][0]['retrieved_at'] == stamp.isoformat()
        assert papers[0]['preprints'][0]['date'] == '2024-05'
        assert papers[0]['download']['received_bytes'] == 12
        assert papers[0]['download']['source_observations'][0]['subsequent_attempted']
        assert papers[0]['download']['unavailable_reason'] == 'paper-busy'
        expected_wire = JSONResponse(jsonable_encoder(dict(workspace_id=rich.workspace_id, revision=revision,
            observation=observation, initialized=True, papers=papers, sources=[dict(key='0006-341X', name='Biometrics')],
            csrf_token=app.state.csrf_token, counts=dict(candidates=1, downloaded=1, trash=1))),
            headers={'Cache-Control': 'no-store'})
        result = client.get('/api/ui/workspace')
        assert result.status_code == expected_wire.status_code == 200
        assert private.encode() not in result.content
        assert result.content == expected_wire.body
        assert dict(result.headers) == dict(expected_wire.headers) | {
            'x-allfold-state-context': app.state.business_changes.context_stamp}
        assert len(converted) == 1

        def busy(*args, **kwargs):
            raise PaperDatabaseBusy('fixture busy')
        monkeypatch.setattr(host, 'read_papers', busy)
        failed = client.get('/api/ui/workspace')
        assert failed.status_code == 503 and failed.content == b'{"message":"fixture busy"}'
        assert converted[-1] == ('message',)
