"""Library and Workspace have independent accepted read projections."""
from functools import partial

import httpx
import pytest
from fastapi.testclient import TestClient

from allfold.config import AccessService, JournalConfig
from allfold.providers import openalex
from allfold.web.app import create_app
from electron_test_helpers import OfflineBridge
from settings_api_helpers import REGISTRY_FIXTURE, registry, seed_library
from test_web_app import write_valid_config


def test_library_reads_preserve_configured_journals_and_only_explicit_search_uses_openalex(tmp_path, monkeypatch):
    config, _ = write_valid_config(tmp_path)
    service = AccessService.create('Fixture Service', 'https://example.org', access_method='manual')
    missing = JournalConfig(name='My Journal', eissn='1234-5679', access_service_id=service.id)
    local = JournalConfig(name='Biometrics', issn='0006-341X')
    seed_library(config, missing, local, access_services=(service,))
    requests = []

    def transport(request):
        requests.append((request.url.path, request.url.params['filter']))
        source = dict(id='https://openalex.org/S888', type='journal', host_organization='https://openalex.org/P7',
                      display_name='Remote Journal', issn_l=missing.key, issn=[missing.key],
                      host_organization_name='Remote Publisher')
        return httpx.Response(200, json={'meta': {'count': 1}, 'results': [source]})

    monkeypatch.setattr(openalex, 'OpenAlexClient',
                        partial(openalex.OpenAlexClient, transport=httpx.MockTransport(transport)))
    app = create_app(config, electron_bridge=OfflineBridge())
    with TestClient(app, base_url='http://localhost') as client:
        saved = client.get('/api/ui/settings?accepted=true').json()['values']
        for _ in range(2):
            response = client.get('/api/ui/library')
            assert response.status_code == 200
            library = response.json()
            assert requests == []
            assert library['library'] == saved['library']
            assert library['library_revision_digest'] == saved['library_revision_digest']
            assert library['journal_metadata'][missing.key] == dict(publisher=None, aliases=[], identity_source=None)
            assert library['journal_metadata'][local.key]['publisher'] == 'Wiley'
            assert library['issues'] == []

        def search(key):
            response = client.get('/api/ui/library/sources/search', params={'q': key})
            assert response.status_code == 200
            return next(row for row in response.json()['candidates'] if row.get('origin'))

        assert search(local.key)['origin'] == 'registry'
        assert requests == []
        assert search(missing.key)['publisher'] == 'Remote Publisher'
        assert requests == [('/sources', f'issn:{missing.key}')]
        assert client.get('/api/ui/library').json()['journal_metadata'][missing.key] == dict(publisher=None, aliases=[], identity_source=None)
        assert len(requests) == 1


@pytest.mark.parametrize(('reply', 'expected_status'), [
    ({'meta': {'count': 0}, 'results': []}, 200),
    ({'meta': {'count': 2}, 'results': []}, 409),
    ({'results': []}, 409),
    (None, 409),
])
def test_live_issn_search_distinguishes_empty_results_from_lookup_errors(tmp_path, monkeypatch, reply, expected_status):
    config, _ = write_valid_config(tmp_path)
    def transport(request):
        assert request.url.path == '/sources'
        assert request.url.params['filter'] == 'issn:1234-5679'
        return httpx.Response(200, json=reply) if reply is not None else httpx.Response(404)

    monkeypatch.setattr(openalex, 'OpenAlexClient',
                        partial(openalex.OpenAlexClient, transport=httpx.MockTransport(transport)))
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        response = client.get('/api/ui/library/sources/search', params={'q': '1234-5679'})
        assert response.status_code == expected_status
        if expected_status == 200:
            assert response.json() == {'candidates': [], 'registry_issue': None}
        else:
            assert response.json()['message']


def test_accepted_library_is_available_without_readable_papers(tmp_path):
    config, workspace = write_valid_config(tmp_path)
    workspace.mkdir()
    (workspace / 'papers.sqlite').write_bytes(b'invalid paper database')
    journal = JournalConfig(name='Biometrics', issn='0006-341X')
    seed_library(config, journal)

    app = create_app(config, electron_bridge=OfflineBridge())
    with TestClient(app, base_url='http://localhost') as client:
        response = client.get('/api/ui/library')
        assert response.status_code == 200
        library = response.json()
        assert library['library']['journals'][0]['name'] == 'Biometrics'
        assert library['library_revision_exists'] == '1'
        assert library['journal_metadata']['0006-341X']['publisher'] == 'Wiley'
        assert library['covers']['0006-341X']['state'] == 'Generated'
        assert client.get('/api/ui/workspace').status_code == 409


@pytest.mark.parametrize(('bad_title', 'bad_publisher'), [(' ', 'Example'), ('Damaged', b'\xff')])
def test_registry_record_error_is_local_to_its_journal(tmp_path, bad_title, bad_publisher):
    config, _ = write_valid_config(tmp_path)
    journals = (JournalConfig(name='First', issn='0006-341X'),
                JournalConfig(name='Middle', issn='1234-5679'),
                JournalConfig(name='Last', eissn='1932-6157'))
    seed_library(config, *journals)
    registry(tmp_path, [
        ('First', ('0006-341X',), 'Wiley', ()),
        (bad_title, ('1234-5679',), bad_publisher, ()),
        ('Last', ('1932-6157',), 'IMS', ()),
    ])

    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        saved = client.get('/api/ui/settings?accepted=true').json()['values']['library']
        response = client.get('/api/ui/library')
        assert response.status_code == 200
        snapshot = response.json()
        assert snapshot['library'] == saved
        assert set(snapshot['covers']) == {journal.key for journal in journals}
        assert {key: item['publisher'] for key, item in snapshot['journal_metadata'].items()} == {
            '0006-341X': 'Wiley', '1932-6157': 'IMS'}
        issue, = snapshot['issues']
        assert issue['field'] == 'journal_registry' and journals[1].key in issue['message']


def test_unavailable_registry_reports_one_issue_and_preserves_the_library(tmp_path):
    config, _ = write_valid_config(tmp_path)
    journals = (JournalConfig(name='First', issn='0006-341X'), JournalConfig(name='Last', issn='0090-5364'))
    seed_library(config, *journals)
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        snapshot = client.get('/api/ui/library').json()
        (config.parent / REGISTRY_FIXTURE).unlink()
        response = client.get('/api/ui/library')
        assert response.status_code == 200
        unavailable = response.json()
        assert unavailable['library'] == snapshot['library'] and unavailable['covers'] == snapshot['covers']
        assert unavailable['journal_metadata'] == {}
        issue, = unavailable['issues']
        assert issue['field'] == 'journal_registry' and 'unavailable' in issue['message']


def test_conflicting_registry_component_cannot_supply_a_publication_profile(tmp_path):
    config, _ = write_valid_config(tmp_path)
    journal = JournalConfig(name='Selected pair', issn='0006-341X', eissn='1541-0420')
    seed_library(config, journal)
    registry(tmp_path, [
        ('Other title', ('0006-341X', '1541-0420'), 'Other publisher', ('Selected pair',)),
        ('Selected pair', ('0006-341X', '1541-0420'), 'Selected publisher', ()),
    ])
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        snapshot = client.get('/api/ui/library').json()
        assert snapshot['library']['journals'][0]['name'] == journal.name
        assert snapshot['journal_metadata'][journal.key] == dict(publisher=None, aliases=[], identity_source=None)
        assert snapshot['issues'] == []


def test_configured_journals_do_not_create_repository_papers(tmp_path):
    config, _ = write_valid_config(tmp_path)
    journals = (JournalConfig(name='Biometrics', issn='0006-341X'),
                JournalConfig(name='Annals', issn='0090-5364'))
    seed_library(config, *journals)

    app = create_app(config, electron_bridge=OfflineBridge())
    with TestClient(app, base_url='http://localhost') as client:
        workspace = client.get('/api/ui/workspace').json()
        assert workspace['sources'] == [] and workspace['papers'] == []
        assert [journal['name'] for journal in client.get('/api/ui/library').json()['library']['journals']] == [
            'Biometrics', 'Annals',
        ]
        assert {'journals', 'groups', 'issues'}.isdisjoint(workspace)


def test_fresh_library_uses_bundled_registry_without_loading_a_markdown_seed(tmp_path):
    from pathlib import Path

    project = Path(__file__).resolve().parents[1]
    config = tmp_path / 'fresh.yaml'
    config.write_bytes((project / 'config.template.yaml').read_bytes())
    (tmp_path / 'list.md').write_text('Unrelated input left on disk')
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        response = client.get('/api/ui/library')
        assert response.status_code == 200
        assert response.json()['library'] == dict(journals=[], access_services=[])
        assert response.json()['library_revision_exists'] == '1'
        results = client.get('/api/ui/library/sources/search', params={'q': '0006-341X'})
        assert results.status_code == 200
        assert any(row['origin'] == 'registry' for row in results.json()['candidates'])
        assert client.get('/api/ui/workspace').json()['initialized'] is False
    assert (tmp_path / 'list.md').read_text() == 'Unrelated input left on disk'
    assert (tmp_path / '.allfold' / 'user-data.sqlite').is_file()
    assert not (tmp_path / 'workspace').exists()


def test_source_configuration_and_cover_updates_keep_saved_paper_facts(tmp_path):
    from allfold.models import ExternalIds
    from allfold.persistence.paper_models import PaperMetadata
    from allfold.persistence.paper_repository import PaperRepository
    from library_helpers import read_paper, research_fixture, seed_body, seed_paper
    from test_cover_authority import image_data
    from test_settings_autosave import patch_body

    config, workspace = write_valid_config(tmp_path)
    registry(tmp_path, [('Biometrics', ('0006-341X', '1541-0420'), 'Wiley', ())])
    journal = JournalConfig(name='Biometrics', issn='0006-341X', eissn='1541-0420')
    seed_library(config, journal)
    body = workspace / 'Documents/kept.pdf'
    body.parent.mkdir(parents=True)
    content = b'%PDF-isolated-fixture'
    body.write_bytes(content)
    with PaperRepository.create(workspace) as repository:
        paper = seed_paper(repository, direct_ids=ExternalIds(doi='10.5555/source-change'),
            metadata=PaperMetadata(title='Saved article', journal='Biometrics',
                                   journal_issns=('1541-0420',), abstract='Saved abstract'))
        saved_paper = seed_body(repository, paper.token, 'Documents/kept.pdf', size_bytes=len(content))
        body = workspace / saved_paper.body.relative_path

    app = create_app(config, electron_bridge=OfflineBridge())
    origin = 'http://127.0.0.1:18767'
    with TestClient(app, base_url=origin) as client, client.websocket_connect(
            'ws://127.0.0.1:18767/api/business/ws', headers={'origin': origin}) as socket:
        socket.send_json({'type': 'auth', **client.get('/api/business/bootstrap').json()})
        ready = socket.receive_json()

        def changes_before(resource):
            marker = {'domain': 'history', 'resource': resource}
            app.state.business_changes.publish(**marker)
            changes = []
            while marker not in changes:
                frame = socket.receive_json()
                assert frame['type'] == 'changed' and frame['context'] == ready['context']
                changes.extend(frame['changes'])
            return changes

        settings = client.get('/api/ui/settings?accepted=true').json()
        endpoint = '/api/ui/settings/autosave'
        view = client.get('/api/ui/workspace').json()
        assert view['papers'][0]['source_key'] == 'issn:0006-341X'
        assert view['sources'] == [{'key': 'issn:0006-341X', 'name': 'Biometrics'}]
        settings = client.post(endpoint, json=patch_body(settings, access_services=[{
            'id': 'svc_' + '1'*32, 'name': 'New Service', 'access_method': 'manual',
            'access_url': 'https://example.org/'}])).json()
        assert settings['saved']
        changes = changes_before('classifications')
        assert {'domain': 'library'} in changes and {'domain': 'workspace-structure'} not in changes
        assert client.get('/api/ui/library').json()['library']['access_services'][0]['name'] == 'New Service'

        cover_endpoint = f'/api/ui/library/covers/{journal.key}'
        result = client.post(cover_endpoint + '/upload', data={'csrf_token': settings['csrf_token']},
                             files={'file': ('synthetic.png', image_data(), 'image/png')})
        assert result.json()['ok']
        changes = changes_before('cover')
        assert {'domain': 'library-cover-image', 'resource': journal.key} in changes
        assert {'domain': 'workspace-structure'} not in changes
        assert client.get('/api/ui/library').json()['covers'][journal.key]['state'] == 'Uploaded'

        row, = settings['values']['library']['journals']
        for rows in ([], [row]):
            settings = client.post(endpoint, json=patch_body(settings, journals=rows)).json()
            assert settings['saved']
            changes = changes_before('configured' if rows else 'removed')
            assert {'domain': 'library'} in changes and {'domain': 'workspace-structure'} not in changes
            current = client.get('/api/ui/workspace').json()
            assert current['repository_id'] == view['repository_id'] and current['revision'] == view['revision']
            actual_key = 'issn:0006-341X' if rows else 'issn:1541-0420'
            assert current['sources'] == [{'key': actual_key, 'name': 'Biometrics'}]
            assert current['papers'][0] == {**view['papers'][0], 'source_key': actual_key,
                                            'observation': current['papers'][0]['observation']}
            assert current['papers'][0]['body_present'] and current['papers'][0]['body_acquired']
            assert read_paper(workspace, paper.id) == saved_paper
            assert body.read_bytes() == content

        library_before = client.get('/api/ui/library').json()
        with app.state.workspace_tasks.research_repository(expected_repository_id=paper.repository_id) as repository:
            target = research_fixture(repository)
            repository.exclude(target.id, direct_ids=ExternalIds(doi='10.5555/source-change'))
        changes = changes_before('membership')
        assert {'domain': 'research-workspace', 'resource': str(target.id)} in changes
        assert {'domain': 'paper', 'resource': str(paper.id)} not in changes
        assert {'domain': 'library'} not in changes
        assert client.get('/api/ui/library').json() == library_before
        assert read_paper(workspace, paper.id) == saved_paper
