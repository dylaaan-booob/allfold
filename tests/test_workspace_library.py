from allfold.application.workspace import load_workspace
from allfold.persistence.paper_repository import PaperRepository
from allfold.persistence.library_models import PaperMetadata, BodyReference
from allfold.models import ExternalIds


def test_workspace_reads_only_sqlite_and_keeps_identity_only_body(tmp_path):
    workspace = tmp_path / 'workspace'
    assert not load_workspace(workspace).initialized
    assert not workspace.exists()
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        paper = repository.create_or_match(repository.workspace_id, direct_ids=ExternalIds(doi='10.5555/paper'),
            metadata=PaperMetadata(title='A real paper', abstract='Saved')).paper
        paper = repository.complete_body(paper.token, BodyReference(relative_path='Documents/retained.pdf'))
        paper = repository.exclude(paper.token)
        paper = repository.clear_metadata(paper.token)
        repository.unexclude(paper.token)
    snapshot = load_workspace(workspace)
    assert snapshot.initialized
    assert not snapshot.inbox
    assert len(snapshot.downloaded) == 1
    projected = snapshot.downloaded[0]
    assert projected.paper_id == paper.id
    assert projected.title is None and not projected.metadata_present
    assert projected.identity_label == 'doi:10.5555/paper'
    assert not (workspace / 'Papers').exists()


def test_http_run_initializes_single_library_then_reopens_local_read_and_trash(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import os
    from pathlib import Path
    import sqlite3
    from threading import Event, get_ident
    import httpx
    from fastapi.testclient import TestClient
    from allfold.application.collection_planner import ProductionCollectionService
    from allfold.application.collection_runtime import BranchSpec
    from allfold.web.app import create_app
    from allfold.http_client import create_http_client
    from electron_test_helpers import OfflineBridge
    from test_pubmed_discovery import article
    from test_web_app import write_valid_config

    config, workspace = write_valid_config(tmp_path)
    config.write_text(config.read_text() + 'enabled_providers: [pubmed]\n')
    collection_started, release_collection = Event(), Event()
    requests = []
    def respond(request):
        requests.append(request.url)
        if request.url.path.endswith('esearch.fcgi'):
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
    with TestClient(app, base_url='http://localhost') as client:
        empty = client.get('/api/ui-next/workspace')
        assert empty.status_code == 200 and not empty.json()['initialized']
        assert not (workspace / 'papers.sqlite').exists()
        csrf = empty.json()['csrf_token']
        started = client.post('/api/ui-next/run', json={'csrf_token': csrf, 'enabled_providers': ['pubmed']})
        assert started.status_code == 200
        app.state.run_coordinator.join()
        result = client.get('/api/ui-next/run').json()
        assert result['current_result']['created_papers'] == 1
        snapshot = client.get('/api/ui-next/workspace').json()
        item = snapshot['subjects'][0]['journals'][0]['papers'][0]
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
            rejected = client.post(f'/api/ui-next/papers/{paper_id}/reject', json={
                'csrf_token': csrf, 'workspace_id': workspace_id})
            assert rejected.status_code == 200 and rejected.json()['paper']['status'] == 'trash'
        finally:
            app.state.browser_task_lock.release(owner)
    before_reopen = len(requests)
    reopened = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    with TestClient(reopened, base_url='http://localhost') as client:
        snapshot = client.get('/api/ui-next/workspace').json()
        assert snapshot['workspace_id'] == workspace_id
        assert snapshot['counts']['candidates'] == 0 and snapshot['counts']['trash'] == 1
        item = snapshot['trash']['papers'][0]['paper']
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
        result = client.get('/api/ui-next/workspace')
        assert result.status_code == 409
        assert 'initialized' not in result.json()
    assert database.read_bytes() == b'not a SQLite database'


def test_workspace_projection_uses_saved_primary_doi_with_multiple_direct_aliases(tmp_path):
    from allfold.persistence.library_models import DirectIdentity
    from allfold.application.paper_projection import paper_payload
    from allfold.application.paper_task_state import PaperTaskState
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        paper = repository.create_or_match(repository.workspace_id, direct_ids=ExternalIds(doi='10.5555/zzz'),
            additional_identities=(DirectIdentity('doi', '10.5555/aaa'),),
            metadata=PaperMetadata(title='Article', publication_type='journal')).paper
    projected, = load_workspace(workspace).inbox
    assert projected.paper_id == paper.id and projected.external_ids.doi == '10.5555/zzz'
    assert projected.identity_label == 'doi:10.5555/zzz'
    payload = paper_payload(projected, PaperTaskState(), collection_open=False, download_open=False, connected=False)
    assert 'doi' not in payload and payload['external_ids']['doi'] == '10.5555/zzz'


def test_saved_preprint_proof_reopens_without_queries_and_old_routes_are_unmatched(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    import pytest
    from fastapi.testclient import TestClient
    from allfold.models import EvidenceDate, MetadataSource, ProviderRecordRef
    from allfold.persistence.library_models import PreprintResult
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
        paper = repository.complete_body(paper.token, BodyReference(relative_path='Documents/saved.pdf'))
    monkeypatch.setattr('allfold.providers.provider_http.create_http_client',
        lambda **_: pytest.fail('Reading saved evidence dispatched a Provider request'))
    for _ in range(2):
        app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
        with TestClient(app, base_url='http://localhost') as client:
            snapshot = client.get('/api/ui-next/workspace').json()
            item = snapshot['downloaded']['papers'][0]['paper']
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
    from allfold.config import JournalConfig, render_settings_list_text
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from library_application_helpers import create_paper

    config, _, paper = create_paper(tmp_path)
    journals = tmp_path / 'list.md'
    journals.write_text(render_settings_list_text(None,
        (JournalConfig(name='Biometrics', issn='0006-341X', group='Statistics'),),
        path=journals, groups=('Statistics',), custom_labels=(), access_services=()))
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        initial = client.get('/api/ui-next/workspace').json()
        assert initial['subjects'][0]['name'] == 'Statistics'
        body = {'csrf_token': initial['csrf_token'], 'workspace_id': initial['workspace_id']}
        endpoint = f'/api/ui-next/papers/{paper.id}'
        assert client.post(f'{endpoint}/reject', json=body).status_code == 200
        snapshot = client.get('/api/ui-next/workspace').json()
        assert not snapshot['subjects']
        journal = snapshot['trash']['papers'][0]['journal']
        assert journal['key'] == '0006-341X' and journal['source_type'] == 'journal'
        assert journal['group'] == 'Statistics'
        assert snapshot['downloaded']['journals'][0]['group'] == 'Statistics'
        assert client.post(f'{endpoint}/restore', json=body).status_code == 200
        assert client.get('/api/ui-next/workspace').json()['subjects'][0]['name'] == 'Statistics'
        assert client.post(f'{endpoint}/reject', json=body).status_code == 200
        assert client.post(f'{endpoint}/clear-metadata', json=body).status_code == 200
        cleared = client.get('/api/ui-next/workspace').json()['trash']['papers'][0]
        assert not cleared['paper']['metadata_present'] and not cleared['paper']['journal_issns']
        assert cleared['journal']['source_type'] == 'unmapped' and cleared['journal']['group'] is None
        assert cleared['journal']['issn'] is None
