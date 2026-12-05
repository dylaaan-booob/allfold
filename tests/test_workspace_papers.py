import pytest
from fastapi.testclient import TestClient

from allfold.persistence.paper_repository import PaperRepository
from allfold.persistence.paper_models import PaperMetadata
from allfold.models import ExternalIds
from allfold.web.app import create_app
from electron_test_helpers import OfflineBridge
from library_helpers import seed_body, seed_paper
from test_web_app import write_valid_config


def test_only_a_missing_abstract_can_be_entered_through_the_shared_paper(tmp_path):
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from library_application_helpers import create_paper

    config, _, paper = create_paper(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    with TestClient(app, base_url='http://localhost') as client:
        response = client.get('/api/ui/workspace')
        data = response.json()
        client.headers['X-Allfold-State-Context'] = response.headers['X-Allfold-State-Context']
        revision = data['papers'][0]['abstract_revision']
        assert revision and data['papers'][0]['abstract'] is None
        request = dict(repository_id=str(paper.repository_id), csrf_token=data['csrf_token'], revision=revision)
        route = f'/api/papers/{paper.id}'
        assert client.post(route + '/abstract/input', json=request | {'abstract': '  '}).status_code == 422
        saved = client.post(route + '/abstract/input', json=request | {'abstract': 'Entered by the reader'})
        assert saved.status_code == 200, saved.text
        assert saved.json()['paper']['abstract'] == 'Entered by the reader'
        assert saved.json()['paper']['abstract_revision'] is None
        assert client.post(route + '/abstract/input', json=request | {'abstract': 'Overwrite'}).status_code == 409
        assert client.get(route + '/fields').status_code == 404
        assert client.post(route + '/fields/reset', json=request | {'fields': ['abstract']}).status_code == 404


def test_repository_reads_only_sqlite_and_keeps_shared_material(tmp_path):
    config, workspace = write_valid_config(tmp_path)
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        empty = client.get('/api/ui/workspace').json()
        assert not empty['initialized'] and empty['papers'] == []
        assert not workspace.exists()
    workspace.mkdir()
    (workspace / 'unrelated.md').write_text('Existing standalone file')
    with PaperRepository.create(workspace) as repository:
        paper = seed_paper(repository, direct_ids=ExternalIds(doi='10.5555/paper'),
            metadata=PaperMetadata(title='A real paper', abstract='Saved'))
        paper = seed_body(repository, paper.token, 'Documents/retained.pdf')
        topic, = repository.list_workspaces()
        repository.remove_workspace(topic.id)

    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        snapshot = client.get('/api/ui/workspace').json()
        assert snapshot['initialized']
        projected, = snapshot['papers']
        assert projected['body_acquired'] and projected['id'] == str(paper.id)
        assert projected['title'] == 'A real paper' and projected['identity_label'] == 'doi:10.5555/paper'
    assert (workspace / 'unrelated.md').read_text() == 'Existing standalone file'


def test_rollback_journal_unlinked_during_a_public_paper_read_is_safe(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import os
    from pathlib import Path
    import sqlite3
    from threading import Event, get_ident

    from fastapi.testclient import TestClient

    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from library_application_helpers import create_paper

    config, workspace, paper = create_paper(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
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

    with TestClient(app, base_url='http://localhost') as client, ThreadPoolExecutor(1) as reader:
        endpoint = '/api/papers'
        params = {'repository_id': str(paper.repository_id), 'paper_id': str(paper.id)}
        original = client.get(endpoint, params=params)
        assert original.is_success
        connection = sqlite3.connect(workspace / 'papers.sqlite')
        try:
            connection.execute('UPDATE repository_state SET revision = revision + 1')
            with monkeypatch.context() as scheduling:
                scheduling.setattr(Path, 'lstat', stat_during_close)
                overlapping = reader.submit(client.get, endpoint, params=params)
                assert reader_has_inode.wait(5)
                connection.commit()
                writer_closed.set()
                observed = overlapping.result(5)
        finally:
            connection.close()
            writer_closed.set()
        assert observed.is_success, observed.text
        assert observed.json()['papers'][0]['abstract_revision'] == original.json()['papers'][0]['abstract_revision']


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


def test_batch_paper_read_is_bounded_and_distinguishes_detached_and_missing(tmp_path, monkeypatch):
    from uuid import uuid4
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from library_application_helpers import create_paper

    config, workspace, paper = create_paper(tmp_path)
    with PaperRepository.open(workspace) as repository:
        detached = seed_paper(repository, direct_ids=ExternalIds(pmid='47'),
            metadata=PaperMetadata(title='Detached'))
        topic, = repository.list_workspaces()
        assert repository.remove_membership(topic.id, detached.id)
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
    params = [('repository_id', str(paper.repository_id))]
    ids = [('paper_id', str(key)) for key in (detached.id, missing, paper.id)]
    with TestClient(app, base_url='http://localhost') as client:
        result = client.get('/api/papers', params=params + ids)
        assert result.status_code == 200, result.text
        assert result.headers['X-Allfold-State-Context'] == app.state.business_changes.context_stamp
        data = result.json()
        assert data['revision'] == saved_revision
        assert data['missing'] == [str(missing)]
        assert [item['id'] for item in data['papers']] == [str(detached.id), str(paper.id)]
        assert all(not item['body_present'] for item in data['papers'])
        assert unrelated.id not in read_ids and set(read_ids) == {detached.id, missing, paper.id}
        assert all(item['observation'] == data['observation'] for item in data['papers'])
        assert data['papers'][1]['source_key'] == 'issn:0006-341X'
        for invalid in ([], ids + ids, [('paper_id', 'invalid')],
                        [('paper_id', str(uuid4())) for _ in range(65)]):
            assert client.get('/api/papers', params=params + invalid).status_code == 422
        assert client.get('/api/papers', params=[('repository_id', str(uuid4())), *ids]).status_code == 409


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
            response = client.get('/api/papers', params={'repository_id': str(paper.repository_id), 'paper_id': str(paper.id)})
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
            {'repository': True, 'native': False}, {'repository': True, 'native': True},
            {'repository': False, 'native': True}, {'repository': True, 'native': True},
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
        params = {'repository_id': str(paper.repository_id), 'paper_id': str(paper.id)}
        original = client.get('/api/papers', params=params)
        assert original.status_code == 200
        revision = original.json()['papers'][0]['abstract_revision']
        database = workspace / 'papers.sqlite'
        retired = workspace / 'retired.fixture'
        database.rename(retired)
        copyfile(retired, database)
        for response in (client.get('/api/papers', params=params), client.get('/api/ui/workspace')):
            assert response.status_code == 409 and response.json()['repository_invalidated'] is True
        denied = client.post(f'/api/papers/{paper.id}/abstract/input',
            json=dict(repository_id=str(paper.repository_id), csrf_token=app.state.csrf_token,
                      revision=revision, abstract='Refused'))
        assert denied.status_code == 409
        assert app.state.workspace_tasks.peek() is None
        with PaperRepository.open(workspace, read_only=True) as repository:
            assert repository.get(paper.id).metadata.abstract is None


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

    def delay_once(repository, papers, **kwargs):
        snapshot = read(repository, papers, **kwargs)
        if not captured.is_set():
            captured.set()
            assert release.wait(5)
        return snapshot

    monkeypatch.setattr(PaperRepository, 'snapshot_many', delay_once)
    params = {'repository_id': str(paper.repository_id), 'paper_id': str(paper.id)}
    with TestClient(app, base_url='http://localhost') as client, ThreadPoolExecutor() as pool:
        pending = pool.submit(client.get, '/api/papers', params=params)
        try:
            assert captured.wait(5)
            accepted = host.accepted
            host.publish_configuration(replace(accepted, browser=replace(accepted.browser, platform_categories=(('arxiv', ('math.ST',)),))))
        finally:
            release.set()
        interrupted = pending.result(5)
        assert interrupted.status_code == 503 and not interrupted.json().get('repository_invalidated')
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
        response = client.get('/api/papers', params=dict(repository_id=str(paper.repository_id), paper_id=str(paper.id)),
                              headers=headers)
        assert response.status_code == 409 and response.headers['X-Allfold-State-Context'] == changes.context_stamp
        denied = client.post(f'/api/papers/{paper.id}/abstract/input', headers=headers,
            json=dict(repository_id=str(paper.repository_id), csrf_token=app.state.csrf_token,
                      revision='original', abstract='Refused'))
        assert denied.status_code == 409
    with PaperRepository.open(workspace, read_only=True) as repository:
        assert repository.get(paper.id) == paper


def test_queued_workspace_rename_cannot_retarget_a_repository_copy(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from shutil import copyfile
    from threading import Event
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from allfold.web.settings_guard import accept_task_configuration
    from electron_test_helpers import OfflineBridge
    from library_application_helpers import create_paper

    config, workspace, paper = create_paper(tmp_path)
    with PaperRepository.open(workspace, read_only=True) as repository:
        topic, = repository.list_workspaces()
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

    def hold_before_read(repository_id, paper_ids):
        read_reached.set()
        assert release.wait(5)
        return read_batch(repository_id, paper_ids)

    monkeypatch.setattr('allfold.web.ui.accept_task_configuration', hold_after_accept)
    monkeypatch.setattr(app.state.paper_projection, 'batch', hold_before_read)
    with TestClient(app, base_url='http://localhost') as client, ThreadPoolExecutor() as pool:
        stamp = app.state.business_changes.context_stamp
        headers = {'X-Allfold-State-Context': stamp}
        pending = pool.submit(client.post, f'/api/research/workspaces/{topic.id}/rename',
            json=dict(repository_id=str(paper.repository_id), name='Refused name', csrf_token=app.state.csrf_token),
            headers=headers)
        reading = pool.submit(client.get, '/api/papers',
            params=dict(repository_id=str(paper.repository_id), paper_id=str(paper.id)), headers=headers)
        try:
            assert write_reached.wait(5) and read_reached.wait(5)
            config.write_text(config.read_text().replace('output_dir: workspace', 'output_dir: replacement'))
            accept_task_configuration(app)
            assert app.state.workspace_tasks.accepted.workspace_location.path == replacement
            next_stamp = app.state.business_changes.context_stamp
            assert next_stamp != stamp
        finally:
            release.set()
        assert pending.result(5).status_code == 409
        changed = reading.result(5)
        assert changed.status_code == 409 and changed.headers['X-Allfold-State-Context'] == next_stamp
        omitted = client.post(f'/api/research/workspaces/{topic.id}/rename',
            json=dict(repository_id=str(paper.repository_id), name='Unqualified name', csrf_token=app.state.csrf_token))
        assert omitted.status_code == 409 and omitted.headers['X-Allfold-State-Context'] == next_stamp
    for library in (workspace, replacement):
        with PaperRepository.open(library, read_only=True) as repository:
            assert repository.list_workspaces() == (topic,)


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
        repository.fill_missing_abstract(paper.token, 'Replacement Paper abstract')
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
        params = dict(repository_id=str(paper.repository_id), paper_id=str(paper.id))
        original = client.get('/api/ui/workspace', headers=headers).json()
        assert original['initialized'] is initialized
        config.write_text(config.read_text().replace('output_dir: workspace', 'output_dir: replacement'))
        switching = pool.submit(settings_guard.accept_task_configuration, app)
        try:
            assert published.wait(5)
            assert app.state.business_changes.context_stamp == stamp
            current = client.get('/api/ui/workspace', headers=headers)
            assert current.status_code == 200, current.text
            assert current.json()['repository_id'] == original['repository_id']
            assert [item['abstract'] for item in current.json()['papers']] == [item['abstract'] for item in original['papers']]
            batch = client.get('/api/papers', params=params, headers=headers)
            if initialized:
                assert batch.status_code == 200 and batch.json()['papers'][0]['abstract'] == paper.metadata.abstract
            else:
                assert batch.status_code == 409 and 'papers' not in batch.json()
        finally:
            finish.set()
        switching.result(5)
        assert client.get('/api/ui/workspace', headers=headers).status_code == 409
        assert client.get('/api/ui/workspace').json()['papers'][0]['abstract'] == 'Replacement Paper abstract'
        assert client.get('/api/papers', params=params).json()['papers'][0]['abstract'] == 'Replacement Paper abstract'


def test_workspace_projection_uses_saved_primary_doi_with_multiple_direct_aliases(tmp_path):
    from allfold.persistence.paper_models import DirectIdentity
    config, workspace = write_valid_config(tmp_path)
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        paper = seed_paper(repository, direct_ids=ExternalIds(doi='10.5555/zzz'),
            additional_identities=(DirectIdentity('doi', '10.5555/aaa'),),
            metadata=PaperMetadata(title='Article', publication_type='journal'))
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        response = client.get('/api/papers', params={'repository_id': str(paper.repository_id), 'paper_id': str(paper.id)})
        response.raise_for_status()
        projected, = response.json()['papers']
        assert projected['id'] == str(paper.id) and projected['identity_label'] == 'doi:10.5555/zzz'
        assert 'doi' not in projected and projected['external_ids']['doi'] == '10.5555/zzz'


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
    config, workspace, paper = create_paper(tmp_path, abstract='Saved abstract',
        ordinary_dates=('2026-01-02',), first_public_at='2022-04-02',
        preprints=(PreprintResult(provider='arxiv', identifier='2204.12345', date='2022-04-03',
            version='v2', url=url),), preprint_evidence=(proof,), preprint_relations=(relation,), sources=(source,))
    body = workspace / 'Documents' / 'saved.pdf'
    body.parent.mkdir()
    body.write_bytes(b'%PDF-isolated-saved-body')
    with PaperRepository.open(workspace) as repository:
        paper = seed_body(repository, paper.token, 'Documents/saved.pdf')
        body = workspace / paper.body.relative_path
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
            assert 'notes' not in item and item['abstract'] == 'Saved abstract' and item['body_present']
            assert item['sources'][0]['url'] == url
            for method, action in [('GET', 'state'), ('POST', 'start'), ('POST', 'cancel')]:
                retired = client.request(method, f'/api/papers/{paper.id}/preprint-lookup/{action}')
                unmatched = client.request(method, f'/api/papers/{paper.id}/unknown-operation')
                assert retired.status_code == unmatched.status_code == 404
                assert retired.json() == unmatched.json()
        current = read_paper(workspace, paper.id)
        assert current.metadata == paper.metadata and current.body == paper.body
        assert current.identities == paper.identities and current.completion == paper.completion
    assert body.read_bytes() == b'%PDF-isolated-saved-body'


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
            metadata=PaperMetadata(title='A “β” 论文', journal_issns=('0006-341X',), journal='Biometrics', abstract='Fixture abstract',
                discovered_at=stamp, publication_date='2026', ordinary_dates=('2025-02-04',),
                preprint_evidence=(EvidenceDate(kind='preprint', provider='arxiv', year=2024, month=5,
                    url=f'http://127.0.0.1/{private}'),), sources=(MetadataSource(provider='pubmed', record_id='42',
                    retrieved_at=stamp, url=f'https://example.org/source?X-Amz-Signature={private}'),)))
        downloaded = seed_paper(repository, direct_ids=ExternalIds(doi='10.5555/downloaded'),
            metadata=PaperMetadata(title='B', discovered_at=stamp))
        downloaded = seed_body(repository, downloaded.token, f'Documents/{private}.pdf', size_bytes=23)
        other = seed_paper(repository, direct_ids=ExternalIds(pmid='43'),
            metadata=PaperMetadata(title='C', discovered_at=stamp))
        detached = seed_paper(repository, direct_ids=ExternalIds(pmid='44'),
            metadata=PaperMetadata(title='D', discovered_at=stamp))
        topic, = repository.list_workspaces()
        repository.remove_membership(topic.id, detached.id)
        ordered = (rich, downloaded, other, detached)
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
        batch = client.get('/api/papers', params=[('repository_id', str(rich.repository_id)),
                           *(('paper_id', str(p.id)) for p in ordered)])
        assert batch.status_code == 200 and len(converted) == 1
        expected = batch.json()
        observation = expected['observation'] + 1
        papers = expected['papers']
        for paper in papers:
            paper['observation'] = observation
        assert [p['body_present'] for p in papers] == [False, True, False, False]
        assert papers[0]['discovered_at'] == papers[0]['sources'][0]['retrieved_at'] == stamp.isoformat()
        assert papers[0]['preprints'][0]['date'] == '2024-05'
        assert papers[0]['download']['received_bytes'] == 12
        assert papers[0]['download']['source_observations'][0]['subsequent_attempted']
        assert papers[0]['download']['unavailable_reason'] == 'paper-busy'
        expected_wire = JSONResponse(jsonable_encoder(dict(repository_id=rich.repository_id, revision=revision,
            association_revision=expected['association_revision'], observation=observation, initialized=True, papers=papers, sources=[dict(key='issn:0006-341X', name='Biometrics')],
            csrf_token=app.state.csrf_token)),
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
