from functools import partial

import httpx
from fastapi.testclient import TestClient

from allfold.providers import openalex
from allfold.web.app import create_app
from electron_test_helpers import OfflineBridge
from settings_api_helpers import registry, seed_library
from test_web_app import write_valid_config


def test_source_registry_candidates_add_with_their_qualified_identity(tmp_path, monkeypatch):
    config, _ = write_valid_config(tmp_path)
    seed_library(config)

    registry(tmp_path, [('Fixture Journal', ('0006-341X', '1541-0420'), 'Fixture Publisher', ())])
    requests = []

    def transport(request):
        requests.append(request.url.path)
        assert request.url.path == '/sources/S87654321'
        return httpx.Response(200, json=dict(id='https://openalex.org/S87654321', type='conference',
                                             display_name='Fixture proceedings', issn=[]))

    monkeypatch.setattr(openalex, 'OpenAlexClient',
                        partial(openalex.OpenAlexClient, transport=httpx.MockTransport(transport)))
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        url = '/api/ui/library/sources'

        def add(source, **choice):
            saved = client.get(url).json()
            response = client.post(url + '/configuration', json=dict(csrf_token=saved['csrf_token'],
                base_revision=saved['revision'], source_key=source['key'], action='add', **choice))
            assert response.status_code == 200, response.text
            return response.json()

        journal, = client.get(url + '/search', params={'q': '0006-341X'}).json()['candidates']
        assert journal['registry_type'] == 'journal'
        assert set(journal['identifiers']) == {'0006-341X', '1541-0420'}
        assert add(journal, journal_issn='0006-341X', journal_name='Fixture Journal')['source_key'] == 'issn:0006-341X'
        assert not requests

        conference, = client.get(url + '/search', params={'q': 'S87654321'}).json()['candidates']
        assert conference['identity'] == dict(kind='openalex', source_id='S87654321')
        assert conference['registry_type'] == 'conference'
        add(conference)
        data = client.get('/api/research/workspaces/views/read', params={'scope': 'configured_sources'}).json()
        assert data['default_journal_issns'] == ['0006-341X']
        assert {item['key']: item['source_type'] for item in data['items']} == {
            'issn:0006-341X': 'journal', 'openalex:S87654321': 'conference'}
        assert requests == ['/sources/S87654321', '/sources/S87654321']


def test_full_bundled_registry_adds_nonjournal_via_its_native_source_id(tmp_path, monkeypatch):
    from pathlib import Path
    from allfold.application import journal_lookup

    base = Path(__file__).resolve().parents[1]
    config = tmp_path / 'settings.yaml'
    config.write_bytes((base / 'config.template.yaml').read_bytes())

    def no_network(*_args):
        raise AssertionError('The bundled Registry owns this Source lookup')

    monkeypatch.setattr(journal_lookup, '_provider', no_network)
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        url = '/api/ui/library/sources'
        for source_id, kind in [('S4393179698', 'metadata'), ('S2764384286', 'repository'),
                                ('S49978999', 'book series')]:
            row, = client.get(url + '/search', params={'q': source_id}).json()['candidates']
            assert row['identity'] == {'kind': 'openalex', 'source_id': source_id}
            assert row['registry_type'] == kind
            assert row['add_options'] == []
        version = client.get(url).json()
        result = client.post(url + '/configuration', json=dict(csrf_token=version['csrf_token'],
            base_revision=version['revision'], source_key='openalex:S49978999', action='add'))
        assert result.status_code == 200, result.text
        followed = client.get('/api/research/workspaces/views/read', params={'scope': 'configured_sources'}).json()
        assert followed['default_journal_issns'] == []
        assert [row['key'] for row in followed['items']] == ['openalex:S49978999']


def test_direct_openalex_source_id_joins_a_serial_and_even_without_its_carrier_ids(tmp_path):
    from allfold.models import ExternalIds
    from allfold.persistence.paper_models import PaperMetadata
    from allfold.persistence.paper_repository import PaperRepository
    from allfold.source_identity import OpenAlexSource, SerialSource
    from library_helpers import research_fixture

    config, workspace = write_valid_config(tmp_path)
    seed_library(config)
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        workspace_id = research_fixture(repository).id
        for index, identity in enumerate((
            OpenAlexSource(source_id='S9001'),
            SerialSource(issn='0006-341X', eissn='1541-0420', openalex_source_id='S9001'),
            SerialSource(issn='1541-0420', openalex_source_id='S9002'),
            SerialSource(eissn='1541-0420'),
        )):
            repository.admit_paper(workspace_id, direct_ids=ExternalIds(doi=f'10.5555/openalex-join-{index}'),
                                   metadata=PaperMetadata(title=f'Publication {index}', source_name='Fixture title',
                                                          source_identity=identity))

    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        saved = client.get('/api/ui/library/sources').json()
        index = {row['key']: row for row in saved['items']}
        assert {key: row['paper_count'] for key, row in index.items()} == {
            'openalex:S9001': 2, 'openalex:S9002': 1, 'issn:1541-0420': 1,
            'platform:arxiv': 0, 'platform:biorxiv': 0, 'platform:medrxiv': 0}
        assert index['openalex:S9001']['actual_identifiers'] == ['0006-341X', '1541-0420']
        query = dict(scope='library_papers', repository_id=saved['repository_id'], source_key='openalex:S9001')
        assert [row['title'] for row in client.get('/api/research/workspaces/views/read', params=query).json()['items']] == [
            'Publication 1', 'Publication 0']


def test_source_lookup_does_not_alias_legacy_spelling_to_another_catalogue_key():
    from allfold.identifiers import normalize_openalex_source_id
    from allfold.source_identity import OpenAlexSource

    assert normalize_openalex_source_id('S04393179698') is None
    assert OpenAlexSource(source_id='S04393179698').source_id == 'S04393179698'
    assert normalize_openalex_source_id('https://openalex.org/S4393179698') == 'S4393179698'
