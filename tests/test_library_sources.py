from fastapi.testclient import TestClient
import pytest

from allfold.config import JournalConfig
from allfold.web.app import create_app
from electron_test_helpers import OfflineBridge
from settings_api_helpers import registry, seed_library
from test_web_app import write_valid_config


platforms = {'platform:arxiv', 'platform:biorxiv', 'platform:medrxiv'}


def test_platform_category_is_local_and_independent_of_papers_or_journal_issns(tmp_path):
    config, workspace = write_valid_config(tmp_path)
    seed_library(config, JournalConfig(name='Biometrics', issn='0006-341X', eissn='1541-0420'))

    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        url = '/api/ui/library/sources'
        read = '/api/research/workspaces/views/read'
        snapshot = client.get(url).json()
        assert {row['key'] for row in snapshot['items']} == platforms | {'issn:0006-341X'}
        result = client.get(url + '/search', params={'q': 'arXiv'}).json()
        assert result['candidates'][0]['identity'] == {'kind': 'platform', 'platform': 'arxiv'}

        command = dict(csrf_token=snapshot['csrf_token'], base_revision=snapshot['revision'],
                       source_key='platform:arxiv', action='categories', categories=['stat.ML', 'cs.AI'])
        assert client.post(url + '/configuration', json=command | {'csrf_token': ''}).status_code == 403
        assert client.post(url + '/configuration', json=command).status_code == 200
        assert client.post(url + '/configuration', json=command | {'categories': ['math.ST']}).status_code == 409
        data = client.get(read, params={'scope': 'configured_sources'}).json()
        assert data['default_journal_issns'] == ['0006-341X', '1541-0420']
        assert [row['key'] for row in data['items']] == ['issn:0006-341X']
        assert data['platform_categories'] == {'arxiv': ['stat.ML', 'cs.AI'], 'biorxiv': [], 'medrxiv': []}
        result = client.get(url + '/search', params={'q': 'arXiv'}).json()
        assert result['candidates'][0]['categories'] == ['stat.ML', 'cs.AI']
        assert not workspace.exists()


def test_configured_and_actual_sources_share_paper_associations_and_remove_only_its_mapping(tmp_path):
    from allfold.config import AccessService
    from allfold.models import ExternalIds
    from allfold.persistence.paper_models import PaperMetadata
    from allfold.persistence.paper_repository import PaperRepository
    from allfold.source_identity import OpenAlexSource, PreprintPlatform, SerialSource
    from library_helpers import research_fixture

    config, workspace = write_valid_config(tmp_path)
    registry(tmp_path, [('Biometrics', ('0006-341X', '1541-0420'), 'Publisher', ())])
    service = AccessService.create('Archive service', 'https://example.org/', access_method='manual')
    journal = JournalConfig(name='Biometrics', issn='0006-341X', eissn='1541-0420',
                            access_service_id=service.id)
    seed_library(config, journal, access_services=(service,))
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        workspace_id = research_fixture(repository).id
        other_workspace = repository.create_workspace('Shared references').id
        repository_id = str(repository.repository_id)
        articles = (
            ('article', PaperMetadata(title='Legacy article', journal='Biometrics',
                                      journal_issns=('1541-0420',))),
            ('another', PaperMetadata(title='Serial article', source_name='Biometrics',
                                     source_identity=SerialSource(issn_l='0006-341X', eissn='1541-0420'))),
            ('preprint', PaperMetadata(title='Archived preprint', publication_type='preprint',
                                      source_identity=PreprintPlatform(platform='medrxiv'))),
            ('chapter', PaperMetadata(title='Chapter record', source_name='A Book', source_identity=OpenAlexSource(source_id='S404'))),
        )
        ids = {}
        for suffix, metadata in articles:
            identity = ExternalIds(doi='10.5555/lib-' + suffix)
            stored = repository.admit_paper(workspace_id, direct_ids=identity, metadata=metadata)
            ids[suffix] = str(stored.paper.id)
            if suffix == 'article':
                same = repository.admit_paper(other_workspace, direct_ids=identity, metadata=metadata)
                assert same.paper.id == stored.paper.id

    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        url = '/api/ui/library/sources'
        read = '/api/research/workspaces/views/read'
        scope = client.get(url).json()
        index = {row['key']: row for row in scope['items']}
        assert scope['repository_id'] == repository_id and scope['repository_issue'] is None
        assert set(index) == platforms | {'issn:0006-341X', 'openalex:S404'}
        assert index['platform:medrxiv']['name'] == 'medRxiv'
        assert index['issn:0006-341X']['paper_count'] == 2
        configured = index['issn:0006-341X']
        assert configured['configured'] and configured['service_id'] == service.id
        assert configured['identifiers'] == ['0006-341X', '1541-0420']

        def papers(**fields):
            return client.get(read, params={'scope': 'library_papers', 'repository_id': repository_id,
                                            **fields}).json()

        result = papers(source_key='issn:0006-341X', limit=1)
        assert [row['paper_id'] for row in result['items']] == [ids['another']]
        assert result['next_offset'] == 1
        result = papers(source_key='issn:0006-341X', limit=1, offset=1)
        assert [row['paper_id'] for row in result['items']] == [ids['article']]
        assert result['next_offset'] is None
        assert [row['paper_id'] for row in papers(source_key='platform:medrxiv')['items']] == [ids['preprint']]

        def configure(key, action, **choice):
            state = client.get(url).json()
            return client.post(url + '/configuration', json=dict(csrf_token=state['csrf_token'],
                               base_revision=state['revision'], source_key=key, action=action, **choice))

        assert configure('openalex:S404', 'add').status_code == 200
        assert configure(configured['key'], 'remove').status_code == 200
        directory = client.get(url).json()
        assert [row['key'] for row in directory['items'] if row['configured']] == ['openalex:S404']
        assert [row['id'] for row in directory['services']] == [service.id]
        assert next(row for row in directory['items'] if row['key'] == configured['key'])['service_id'] is None
        assert client.get(read, params={'scope': 'configured_sources'}).json()['default_journal_issns'] == []
        assert [row['paper_id'] for row in papers(source_key=configured['key'])['items']] == [ids['another'], ids['article']]
        assert [row['paper_id'] for row in client.get(read, params={'scope': 'papers', 'repository_id': repository_id,
            'workspace_id': str(other_workspace)}).json()['items']] == [ids['article']]
        view = client.get('/api/ui/workspace').json()
        article = next(row for row in view['papers'] if row['id'] == ids['article'])
        assert article['source_key'] == configured['key']
        assert article['access_service_ids'] == []
        assert view['association_revision'] == directory['association_revision']

        assert configure(configured['key'], 'add', journal_name=journal.name).status_code == 200
        assert client.get(read, params={'scope': 'configured_sources'}).json()['default_journal_issns'] == ['0006-341X']
        restored, = client.get('/api/ui/library').json()['library']['journals']
        assert restored['access_service_id'] == ''


def test_source_read_keeps_configured_sources_available_when_papers_cannot_be_opened(tmp_path):
    config, workspace = write_valid_config(tmp_path)
    seed_library(config, JournalConfig(name='Biometrics', issn='0006-341X'))
    workspace.mkdir()
    (workspace / 'papers.sqlite').write_bytes(b'unsafe fixture')
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        directory = client.get('/api/ui/library/sources').json()
        assert directory['repository_id'] is None and directory['repository_issue']
        assert {row['key'] for row in directory['items']} == platforms | {'issn:0006-341X'}
        assert client.get('/api/research/workspaces/views/read', params={'scope': 'configured_sources'}).json()[
            'default_journal_issns'] == ['0006-341X']
    assert (workspace / 'papers.sqlite').read_bytes() == b'unsafe fixture'


def test_mcp_reads_the_same_saved_platform_categories_as_http(tmp_path):
    import asyncio

    from test_research_mcp import mcp_action, mcp_session, research_read, research_server

    def reject_provider(request):
        raise AssertionError(f'Local Read attempted a Provider call: {request.url.host}')

    with research_server(tmp_path, reject_provider) as (ui, csrf):
        url = '/api/ui/library/sources'
        before = ui.get(url).json()
        response = ui.post(url + '/configuration', json=dict(
            csrf_token=csrf, base_revision=before['revision'], source_key='platform:biorxiv',
            action='categories', categories=['scientific communication and education']))
        assert response.status_code == 200
        http = ui.get('/api/research/workspaces/views/read', params={'scope': 'configured_sources'}).json()
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                return await research_read(session, 'configured_sources')

        assert asyncio.run(exercise()) == http
        assert http['platform_categories']['biorxiv'] == [
            'scientific communication and education']


def test_repository_sources_join_reported_serial_aliases_and_qualify_unverified_names(tmp_path):
    from allfold.models import ExternalIds
    from allfold.persistence.paper_models import PaperMetadata
    from allfold.persistence.paper_repository import PaperRepository
    from allfold.source_identity import SerialSource
    from library_helpers import research_fixture

    config, workspace = write_valid_config(tmp_path)
    seed_library(config)
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        workspace_id = research_fixture(repository).id
        for index, metadata in enumerate((
            PaperMetadata(title='With reported ISSN roles', source_name='Journal of Library Studies',
                          source_identity=SerialSource(issn_l='0090-5364', eissn='2168-8966')),
            PaperMetadata(title='With electronic identifier', journal='Journal of Library Studies',
                          journal_issns=('2168-8966',)),
            PaperMetadata(title='Unverified A', conference='Proceedings'),
            PaperMetadata(title='Unverified B', conference='Proceedings'),
        )):
            repository.admit_paper(workspace_id, direct_ids=ExternalIds(doi=f'10.5555/alias-{index}'),
                                   metadata=metadata)

    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        sources = client.get('/api/ui/library/sources').json()
        related = [row for row in sources['items'] if row['identity'] and row['identity']['kind'] == 'serial']
        assert len(related) == 1, related
        serial = related[0]
        assert set(serial['identifiers']) == {'0090-5364', '2168-8966'}
        assert serial['paper_count'] == 2
        unverified = [row for row in sources['items'] if not row['identity']]
        assert len(unverified) == 2
        assert all(row['paper_count'] == 1 and row['key'].startswith('unverified:') for row in unverified)
        query = dict(scope='library_papers', repository_id=sources['repository_id'], source_key=serial['key'])
        assert [row['title'] for row in client.get('/api/research/workspaces/views/read', params=query).json()['items']] == [
            'With electronic identifier', 'With reported ISSN roles']

    seed_library(config, JournalConfig(name='Journal of Library Studies', issn='0090-5364'))
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        source, = [row for row in client.get('/api/ui/library/sources').json()['items'] if row['configured']]
        assert source['identifiers'] == ['0090-5364']
        assert source['actual_identifiers'] == ['0090-5364', '2168-8966'] and source['paper_count'] == 2
        followed = client.get('/api/research/workspaces/views/read', params={'scope': 'configured_sources'}).json()
        assert followed['default_journal_issns'] == ['0090-5364']


def test_configured_issn_does_not_merge_distinct_openalex_sources(tmp_path):
    from allfold.models import ExternalIds
    from allfold.persistence.paper_models import PaperMetadata
    from allfold.persistence.paper_repository import PaperRepository
    from allfold.source_identity import SerialSource
    from library_helpers import research_fixture

    config, workspace = write_valid_config(tmp_path)
    seed_library(config, JournalConfig(name='Biometrics', issn='0006-341X'))
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        workspace_id = research_fixture(repository).id
        for suffix, source_id, title in [('first', 'S101', 'First article'), ('second', 'S102', 'Second article')]:
            repository.admit_paper(workspace_id, direct_ids=ExternalIds(doi=f'10.5555/{suffix}'),
                metadata=PaperMetadata(title=title, source_name=f'Source {source_id}',
                    source_identity=SerialSource(issn='0006-341X', openalex_source_id=source_id)))

    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        directory = client.get('/api/ui/library/sources').json()
        assert {row['key']: row['paper_count'] for row in directory['items']} == {
            'issn:0006-341X': 0, 'openalex:S101': 1, 'openalex:S102': 1,
            **dict.fromkeys(platforms, 0),
        }
        read = '/api/research/workspaces/views/read'
        assert client.get(read, params={'scope': 'configured_sources'}).json()['default_journal_issns'] == ['0006-341X']
        for source_key, expected in [('openalex:S101', ['First article']), ('openalex:S102', ['Second article']),
                                     ('issn:0006-341X', [])]:
            result = client.get(read, params=dict(scope='library_papers', repository_id=directory['repository_id'],
                                                  source_key=source_key)).json()
            assert [item['title'] for item in result['items']] == expected


def test_serial_with_two_saved_journals_has_its_own_paper_scope(tmp_path):
    from allfold.config import AccessService
    from allfold.models import ExternalIds
    from allfold.persistence.paper_models import PaperMetadata
    from allfold.persistence.paper_repository import PaperRepository
    from allfold.source_identity import SerialSource
    from library_helpers import research_fixture

    config, workspace = write_valid_config(tmp_path)
    print_service = AccessService.create('Print service')
    online_service = AccessService.create('Online service')
    seed_library(config,
        JournalConfig(name='Saved print journal', issn='0006-341X', access_service_id=print_service.id),
        JournalConfig(name='Saved online journal', eissn='1541-0420', access_service_id=online_service.id),
        access_services=(print_service, online_service))
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        workspace_id = research_fixture(repository).id
        stored = repository.admit_paper(workspace_id, direct_ids=ExternalIds(doi='10.5555/ambiguous-serial'),
            metadata=PaperMetadata(title='Paper with conflicting configured aliases', source_name='Reported journal',
                source_identity=SerialSource(issn_l='0006-341X', eissn='1541-0420')))
        paper_id = str(stored.paper.id)

    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        directory = client.get('/api/ui/library/sources').json()
        configured = {row['key']: (row['service_id'], row['paper_count'])
                      for row in directory['items'] if row['configured']}
        assert configured == {'issn:0006-341X': (print_service.id, 0), 'issn:1541-0420': (online_service.id, 0)}
        actual, = [row for row in directory['items'] if row['paper_count']]
        assert not actual['configured'] and actual['service_id'] is None
        assert set(actual['actual_identifiers']) == {'0006-341X', '1541-0420'}
        paper, = client.get('/api/ui/workspace').json()['papers']
        assert paper['id'] == paper_id and paper['source_key'] == actual['key']
        result = client.get('/api/research/workspaces/views/read', params=dict(
            scope='library_papers', repository_id=directory['repository_id'], source_key=actual['key'])).json()
        assert [row['paper_id'] for row in result['items']] == [paper_id]


@pytest.mark.parametrize('other_issns', [(), ('0090-5364',)], ids=['two-identifiers', 'historical-range'])
def test_registry_journal_aliases_share_source_without_expanding_access_or_search(tmp_path, other_issns):
    from allfold.config import AccessService
    from allfold.models import ExternalIds
    from allfold.persistence.paper_models import PaperMetadata
    from allfold.persistence.paper_repository import PaperRepository
    from allfold.source_identity import SerialSource
    from library_helpers import research_fixture

    config, workspace = write_valid_config(tmp_path)
    print_issn, online_issn = '0006-341X', '1541-0420'
    registry(tmp_path, [('Biometrics', (print_issn, online_issn, *other_issns), None, ('Online Biometrics',))])
    service = AccessService.create('Saved archive')
    seed_library(config, JournalConfig(name='Biometrics', issn=print_issn, access_service_id=service.id),
                 access_services=(service,))
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        workspace_id = research_fixture(repository).id
        for title, identity in (
            ('Print Paper', SerialSource(issn=print_issn)),
            ('Online Paper', SerialSource(eissn=online_issn, openalex_source_id='S1')),
        ):
            repository.admit_paper(workspace_id, direct_ids=ExternalIds(doi=f'10.5555/{title.split()[0]}'),
                metadata=PaperMetadata(title=title, source_name='Biometrics', source_identity=identity))

    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        url = '/api/ui/library/sources'
        read = '/api/research/workspaces/views/read'
        print_key = f'issn:{print_issn}'
        directory = client.get(url).json()
        journal, = (row for row in directory['items'] if row['paper_count'])
        assert journal['key'] == print_key and journal['paper_count'] == 2
        assert journal['identifiers'] == [print_issn] and journal['service_id'] == service.id
        assert set(journal['actual_identifiers']) == {print_issn, online_issn}
        workspace_papers = client.get('/api/ui/workspace').json()['papers']
        assert {row['source_key'] for row in workspace_papers} == {print_key}
        assert {row['title']: row['access_service_ids'] for row in workspace_papers} == {
            'Print Paper': [service.id], 'Online Paper': []}
        result = client.get(read, params=dict(scope='library_papers', repository_id=directory['repository_id'],
                                              source_key=print_key)).json()
        assert {row['title'] for row in result['items']} == {'Print Paper', 'Online Paper'}
        aliased = client.get(url + '/search', params={'q': online_issn}).json()['candidates']
        assert [(row['key'], row['configured']) for row in aliased] == [(print_key, True)]

        for key in ('openalex:S1', f'issn:{online_issn}'):
            duplicate = client.post(url + '/configuration', json={
                'action': 'add', 'source_key': key, 'base_revision': directory['revision'],
                'csrf_token': directory['csrf_token'], 'journal_name': 'Online Biometrics',
                'journal_issn': online_issn,
            })
            assert duplicate.status_code == 200, duplicate.text
            assert duplicate.json() == {'revision': directory['revision'], 'source_key': print_key}
        configured = client.get(read, params={'scope': 'configured_sources'}).json()
        assert [row['key'] for row in configured['items']] == [print_key]
        assert configured['default_journal_issns'] == [print_issn]


@pytest.mark.parametrize('scenario', ['saved-aliases', 'inferred-source', 'conflicting-id'])
def test_source_projection_keeps_the_papers_actual_configured_carrier(tmp_path, scenario):
    from allfold.config import AccessService
    from allfold.models import ExternalIds
    from allfold.persistence.paper_models import PaperMetadata
    from allfold.persistence.paper_repository import PaperRepository
    from allfold.source_identity import OpenAlexSource, SerialSource

    config, workspace = write_valid_config(tmp_path)
    print_number, online_number, alternate = '0006-341X', '1541-0420', '0090-5364'
    registry(tmp_path, [('Biometrics', (print_number, online_number, alternate), None, ('Online Biometrics',))])
    print_service = AccessService.create('Print archive')
    print_journal = JournalConfig(name='Biometrics', issn=print_number, access_service_id=print_service.id)
    workspace.mkdir()
    if scenario != 'conflicting-id':
        online_service = AccessService.create('Online archive')
        online_journal = JournalConfig(name='Online Biometrics', eissn=online_number, access_service_id=online_service.id)
        seed_library(config, print_journal, online_journal, access_services=(print_service, online_service))
        evidence = {
            'Print': SerialSource(issn=print_number, other_issns=(alternate,), openalex_source_id='S1'),
            'Online': SerialSource(eissn=online_number, openalex_source_id='S1'),
            'Plain both carriers': SerialSource(issn=print_number, eissn=online_number),
            'Plain alternate': SerialSource(issn=alternate),
        }
        if scenario == 'saved-aliases':
            evidence.update({
                'Without carrier': OpenAlexSource(source_id='S1'),
                'With both carriers': SerialSource(issn=print_number, eissn=online_number, openalex_source_id='S1'),
            })
        expected = dict.fromkeys(evidence, 'openalex:S1')
        expected.update(Print=f'issn:{print_number}', Online=f'issn:{online_number}')
        expected_access = dict.fromkeys(evidence, [])
        both = sorted((print_service.id, online_service.id))
        expected_access.update(Print=[print_service.id], Online=[online_service.id],
                               **{'Plain both carriers': both})
        if scenario == 'saved-aliases':
            expected_access['With both carriers'] = both
    else:
        seed_library(config, print_journal, access_services=(print_service,))
        evidence = {
            'Print': SerialSource(issn=print_number),
            'Conflicting ID': SerialSource(issn=print_number, openalex_source_id='S44'),
        }
        expected = {'Print': f'issn:{print_number}', 'Conflicting ID': 'openalex:S44'}
        expected_access = {'Print': [print_service.id], 'Conflicting ID': []}
    with PaperRepository.create(workspace) as repository:
        topic = repository.create_workspace('Fixture topic')
        for index, (title, identity) in enumerate(evidence.items()):
            repository.admit_paper(topic.id, direct_ids=ExternalIds(doi=f'10.5555/source-carrier-{index}'),
                metadata=PaperMetadata(title=title, source_type='journal', source_name='Biometrics', source_identity=identity))

    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        papers = client.get('/api/ui/workspace').json()['papers']
        assert {paper['title']: paper['source_key'] for paper in papers} == expected
        assert {paper['title']: paper['access_service_ids'] for paper in papers} == expected_access
        directory = client.get('/api/ui/library/sources').json()
        for key in set(expected.values()):
            row = next(row for row in directory['items'] if row['key'] == key)
            titles = {title for title, actual_key in expected.items() if key == actual_key}
            assert row['paper_count'] == len(titles)
            assert row['configured'] is key.startswith('issn:')
            if key == 'openalex:S1':
                assert row['identity']['openalex_source_id'] == 'S1'
            view = client.get('/api/research/workspaces/views/read', params=dict(
                scope='library_papers', repository_id=directory['repository_id'], source_key=key)).json()
            assert {paper['title'] for paper in view['items']} == titles


@pytest.mark.parametrize('carrier_count', [1, 2])
def test_source_projection_keeps_unresolved_serial_links_with_conflicting_evidence(tmp_path, carrier_count):
    from allfold.models import ExternalIds
    from allfold.persistence.paper_models import PaperMetadata
    from allfold.persistence.paper_repository import PaperRepository
    from allfold.source_identity import SerialSource

    config, workspace = write_valid_config(tmp_path)
    name, print_number, online_number, other_number = 'Biometrics', '0006-341X', '1541-0420', '0090-5364'
    registry(tmp_path, [(name, (print_number, online_number), None, ())])
    carriers = (JournalConfig(name=name, issn=print_number), JournalConfig(name=name, eissn=online_number))
    seed_library(config, *carriers[:carrier_count])
    evidence = {
        'Verified journal': SerialSource(issn=print_number, openalex_source_id='S1'),
        'Other Source': SerialSource(issn=other_number, openalex_source_id='S2'),
        'Mixed identifiers': SerialSource(issn=print_number, eissn=online_number, other_issns=(other_number,)),
        'Other ISSN only': SerialSource(issn=other_number),
    }
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        topic = repository.create_workspace('Conflicting sources')
        for index, (title, identity) in enumerate(evidence.items()):
            repository.admit_paper(topic.id, direct_ids=ExternalIds(doi=f'10.5555/source-conflict-{index}'),
                metadata=PaperMetadata(title=title, source_type='journal', source_name=name, source_identity=identity))

    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        paper_rows = client.get('/api/ui/workspace').json()['papers']
        unresolved = f'serial:{print_number}'
        assert {paper['title']: paper['source_key'] for paper in paper_rows} == {
            'Verified journal': f'issn:{print_number}', 'Other Source': 'openalex:S2',
            'Mixed identifiers': unresolved, 'Other ISSN only': unresolved,
        }
        directory = client.get('/api/ui/library/sources').json()
        row = next(row for row in directory['items'] if row['key'] == unresolved)
        assert not row['configured'] and row['identity']['openalex_source_id'] is None
        view = client.get('/api/research/workspaces/views/read', params=dict(
            scope='library_papers', repository_id=directory['repository_id'], source_key=unresolved)).json()
        assert {paper['title'] for paper in view['items']} == {'Mixed identifiers', 'Other ISSN only'}


@pytest.mark.parametrize('existing', [False, True], ids=['new-journal', 'existing-journal'])
def test_online_verified_journal_identity_survives_reload_and_settings_save(tmp_path, monkeypatch, existing):
    import httpx

    from allfold.config import AccessService
    from allfold.models import ExternalIds
    from allfold.persistence.paper_models import PaperMetadata
    from allfold.persistence.paper_repository import PaperRepository
    from allfold.providers import openalex
    from allfold.source_identity import SerialSource
    from settings_api_helpers import form

    config, workspace = write_valid_config(tmp_path)
    registry(tmp_path, [])
    title, print_issn, online_issn = 'Online verification fixture', '0006-341X', '1541-0420'
    service = AccessService.create('Archive service', 'https://example.org/', access_method='manual')
    journals = (JournalConfig(name=title, issn=print_issn),) if existing else ()
    seed_library(config, *journals, access_services=(service,))
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        topic = repository.create_workspace('Fixture topic')
        repository.admit_paper(topic.id, direct_ids=ExternalIds(doi='10.5555/library-online-alias'),
            metadata=PaperMetadata(title='Alternate carrier Paper', source_name=title, source_type='journal',
                source_identity=SerialSource(eissn=online_issn, openalex_source_id='S199')))
    source = dict(id='S199', display_name=title, type='journal', issn=[print_issn, online_issn])
    calls = []

    def fixture(request):
        if request.url.path == '/sources/S199':
            return httpx.Response(200, json=source)
        assert request.url.path == '/sources'
        filter_value = request.url.params['filter']
        calls.append(filter_value)
        assert online_issn in filter_value or print_issn in filter_value
        return httpx.Response(200, json={'meta': {'count': 1}, 'results': [source]})

    constructor = openalex.OpenAlexClient
    monkeypatch.setattr(openalex, 'OpenAlexClient',
        lambda **options: constructor(**options, interval=0, transport=httpx.MockTransport(fixture)))
    url = '/api/ui/library/sources'
    print_key = f'issn:{print_issn}'
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        directory = client.get(url).json()
        assert calls == []
        configured = client.post(url + '/configuration', json={
            'action': 'add', 'source_key': 'openalex:S199', 'base_revision': directory['revision'],
            'csrf_token': directory['csrf_token'], 'journal_name': title, 'journal_issn': online_issn if existing else print_issn,
        })
        assert configured.status_code == 200, configured.text
        assert configured.json()['source_key'] == print_key
        assert configured.json()['revision'] != directory['revision']

    def reject_live(*args, **options):
        raise AssertionError('Reading an already configured identity must work offline')

    monkeypatch.setattr(openalex, 'OpenAlexClient', reject_live)
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        # Change a Library field via Settings without resubmitting Registry evidence.
        draft = form(client.get('/api/ui/settings').json())
        draft['journal_access_service_id'] = [service.id]
        saved = client.post('/settings/save', data=draft)
        assert saved.status_code == 200 and saved.json()['saved'], saved.text
        directory = client.get(url).json()
        journal, = (row for row in directory['items'] if row['paper_count'])
        assert journal['key'] == print_key and journal['service_id'] == service.id
        assert journal['identifiers'] == [print_issn] and journal['actual_identifiers'] == [online_issn]
        paper, = client.get('/api/ui/workspace').json()['papers']
        assert paper['source_key'] == print_key and paper['access_service_ids'] == []
        scope = client.get('/api/research/workspaces/views/read', params={'scope': 'configured_sources'}).json()
        assert scope['default_journal_issns'] == [print_issn]

    monkeypatch.setattr(openalex, 'OpenAlexClient',
        lambda **options: constructor(**options, interval=0, transport=httpx.MockTransport(fixture)))
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        candidates = client.get(url + '/search', params={'q': online_issn}).json()['candidates']
        assert [(row['key'], row['configured']) for row in candidates] == [(print_key, True)]


def test_current_registry_identity_supersedes_saved_online_evidence(tmp_path):
    from allfold.models import ExternalIds
    from allfold.persistence.paper_models import PaperMetadata
    from allfold.persistence.paper_repository import PaperRepository
    from allfold.source_identity import SerialSource
    from settings_api_helpers import form

    config, workspace = write_valid_config(tmp_path)
    name, print_number, online_number = 'Biometrics', '0006-341X', '1541-0420'
    seed_library(config, JournalConfig(name=name, issn=print_number, openalex_source_id='S199'))
    registry(tmp_path, [(name, (print_number, online_number), None, ())])
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        topic = repository.create_workspace('Current Registry')
        for source_id in ('S1', 'S199'):
            repository.admit_paper(topic.id, direct_ids=ExternalIds(doi=f'10.5555/source-{source_id}'),
                metadata=PaperMetadata(title=source_id, source_type='journal', source_name=name,
                    source_identity=SerialSource(eissn=online_number, openalex_source_id=source_id)))

    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        key = f'issn:{print_number}'
        url = '/api/ui/library/sources'
        row, = (row for row in client.get(url).json()['items'] if row['configured'])
        assert row['identity']['openalex_source_id'] == 'S1' and row['paper_count'] == 1
        papers = client.get('/api/ui/workspace').json()['papers']
        assert {paper['title']: paper['source_key'] for paper in papers} == {'S1': key, 'S199': 'openalex:S199'}
        candidates = client.get(url + '/search', params={'q': online_number}).json()['candidates']
        assert [(row['key'], row['configured']) for row in candidates if row['configured']] == [(key, True)]

        draft = form(client.get('/api/ui/settings').json())
        draft.update(journal_name=[name, name], journal_issn=[print_number, online_number],
                     journal_eissn=['', ''], journal_access_service_id=['', ''])
        result = client.post('/settings/save', data=draft)
        assert not result.json().get('saved') and 'same verified Source' in result.text


def test_a_known_openalex_journal_requires_explicit_issn_to_configure(tmp_path):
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
        repository.admit_paper(workspace_id, direct_ids=ExternalIds(doi='10.5555/serial-article'), metadata=PaperMetadata(
            title='Serial article', source_type='journal',
            source_identity=SerialSource(issn='0006-341X', openalex_source_id='S101')))
        repository.admit_paper(workspace_id, direct_ids=ExternalIds(doi='10.5555/openalex-article'), metadata=PaperMetadata(
            title='Article from a journal without ISSN', source_type='journal', source_identity=OpenAlexSource(source_id='S102')))

    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        url = '/api/ui/library/sources'
        before = client.get(url).json()
        command = dict(csrf_token=before['csrf_token'], base_revision=before['revision'], action='add')
        unqualified = client.post(url + '/configuration', json=command | {'source_key': 'openalex:S101'})
        assert unqualified.status_code == 409
        assert 'explicit ISSN' in unqualified.text
        assert client.post(url + '/configuration', json=command | {'source_key': 'openalex:S102'}).status_code == 200
        assert [item['key'] for item in client.get(url).json()['items'] if item['configured']] == ['openalex:S102']


def test_staging_does_not_create_a_library_source_and_select_does_not_expand_default_scope(tmp_path):
    from allfold.models import ExternalIds
    from allfold.persistence.paper_models import LiteratureRef, PaperMetadata, SearchCandidate
    from allfold.persistence.paper_repository import PaperRepository
    from allfold.source_identity import OpenAlexSource

    config, workspace = write_valid_config(tmp_path)
    seed_library(config)
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        topic = repository.create_workspace('Confirmed topic')
        search = repository.start_search(topic.id, {'provider': 'openalex'})
        repository.save_search_batch(topic.id, search, (SearchCandidate(
            ExternalIds(doi='10.5555/isolated'), PaperMetadata(title='One result',
                source_name='Fixture conference', source_identity=OpenAlexSource(source_id='S711'),
                source_type='conference')),), retrieved_count=1, matched_count=1)
        repository.finish_search(topic.id, search)
        staging, = repository.list_staging(topic.id)

        with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
            url = '/api/ui/library/sources'
            assert {row['key'] for row in client.get(url).json()['items']} == platforms
            selected, = repository.select_batch(topic.id, (LiteratureRef(staging_id=staging.staging_id),))
            assert selected.status == 'selected'
            source, = (row for row in client.get(url).json()['items'] if row['key'] == 'openalex:S711')
            assert source['paper_count'] == 1 and not source['configured']
            assert client.get('/api/research/workspaces/views/read', params={'scope': 'configured_sources'}).json()[
                'default_journal_issns'] == []
            assert client.get('/api/ui/workspace').json()['papers'][0]['source_key'] == source['key']
