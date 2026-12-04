from fastapi.testclient import TestClient

from allfold.config import JournalConfig
from allfold.web.app import create_app
from electron_test_helpers import OfflineBridge
from settings_api_helpers import seed_library
from test_web_app import write_valid_config


def test_followed_platform_category_is_local_and_independent_of_journal_issns(tmp_path):
    config, workspace = write_valid_config(tmp_path)
    seed_library(config, JournalConfig(name='Biometrics', issn='0006-341X', eissn='1541-0420'))

    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        url = '/api/ui/library/sources'
        read = '/api/research/workspaces/views/read'
        snapshot = client.get(url).json()
        assert [row['key'] for row in snapshot['items']] == ['issn:0006-341X']
        result = client.get(url + '/search', params={'q': 'arXiv'}).json()
        assert result['candidates'][0]['identity'] == {'kind': 'platform', 'platform': 'arxiv'}

        command = dict(csrf_token=snapshot['csrf_token'], base_revision=snapshot['revision'],
                       source_key='platform:arxiv', followed=True, categories=['stat.ML', 'cs.AI'])
        assert client.post(url + '/preferences', json=command | {'csrf_token': ''}).status_code == 403
        assert client.post(url + '/preferences', json=command).status_code == 200
        assert client.post(url + '/preferences', json=command | {'categories': ['math.ST']}).status_code == 409
        data = client.get(read, params={'scope': 'followed_sources'}).json()
        assert data['followed_journal_issns'] == ['0006-341X', '1541-0420']
        platform = next(item for item in data['items'] if item['key'] == 'platform:arxiv')
        assert platform['categories'] == ['stat.ML', 'cs.AI']
        assert platform['followed'] is True

        command['base_revision'] = client.get(url).json()['revision']
        del command['categories']
        assert client.post(url + '/preferences', json=command | {'followed': False}).status_code == 200
        assert [row['key'] for row in client.get(url).json()['items']] == ['issn:0006-341X']
        result = client.get(url + '/search', params={'q': 'arXiv'}).json()
        assert result['candidates'][0]['categories'] == ['stat.ML', 'cs.AI']
        assert not workspace.exists()


def test_all_and_followed_use_shared_sources_without_changing_repository_membership(tmp_path):
    from allfold.config import AccessService
    from allfold.models import ExternalIds
    from allfold.persistence.paper_models import PaperMetadata
    from allfold.persistence.paper_repository import PaperRepository
    from allfold.source_identity import OpenAlexSource, PreprintPlatform, SerialSource
    from library_helpers import research_fixture

    config, workspace = write_valid_config(tmp_path)
    service = AccessService.create('Archive service', 'https://example.org/', access_method='manual')
    journal = JournalConfig(name='Biometrics', issn='0006-341X', eissn='1541-0420',
                            group='Statistics', labels=('Read',), access_service_id=service.id)
    seed_library(config, journal, groups=('Statistics',), custom_labels=('Read',), access_services=(service,))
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
        assert set(index) == {'issn:0006-341X', 'platform:medrxiv', 'openalex:S404'}
        assert index['platform:medrxiv']['name'] == 'medRxiv'
        assert index['issn:0006-341X']['paper_count'] == 2
        followed, = client.get(url, params={'followed': True}).json()['items']
        assert followed['identifiers'] == ['0006-341X', '1541-0420']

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

        def follow(key, followed):
            state = client.get(url).json()
            return client.post(url + '/preferences', json=dict(csrf_token=state['csrf_token'],
                               base_revision=state['revision'], source_key=key, followed=followed))

        assert follow('openalex:S404', True).status_code == 200
        assert follow(followed['key'], False).status_code == 200
        assert [row['key'] for row in client.get(url, params={'followed': True}).json()['items']] == ['openalex:S404']
        assert client.get(read, params={'scope': 'followed_sources'}).json()['followed_journal_issns'] == []
        assert [row['paper_id'] for row in papers(source_key=followed['key'])['items']] == [ids['another'], ids['article']]
        assert [row['paper_id'] for row in client.get(read, params={'scope': 'papers', 'repository_id': repository_id,
            'workspace_id': str(other_workspace)}).json()['items']] == [ids['article']]
        view = client.get('/api/ui/workspace').json()
        assert next(row for row in view['papers'] if row['id'] == ids['article'])['access_service_ids'] == [service.id]

        assert follow(followed['key'], True).status_code == 200
        assert client.get(read, params={'scope': 'followed_sources'}).json()['followed_journal_issns'] == ['0006-341X', '1541-0420']
        restored, = client.get('/api/ui/library').json()['library']['journals']
        assert restored == dict(name=journal.name, issn=journal.issn, eissn=journal.eissn,
                                group='Statistics', labels='Read', access_service_id=service.id)


def test_source_read_keeps_followed_config_available_when_papers_cannot_be_opened(tmp_path):
    config, workspace = write_valid_config(tmp_path)
    seed_library(config, JournalConfig(name='Biometrics', issn='0006-341X'))
    workspace.mkdir()
    (workspace / 'papers.sqlite').write_bytes(b'unsafe fixture')
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        directory = client.get('/api/ui/library/sources').json()
        assert directory['repository_id'] is None and directory['repository_issue']
        assert [row['key'] for row in directory['items']] == ['issn:0006-341X']
        assert client.get('/api/research/workspaces/views/read', params={'scope': 'followed_sources'}).json()[
            'followed_journal_issns'] == ['0006-341X']
    assert (workspace / 'papers.sqlite').read_bytes() == b'unsafe fixture'


def test_mcp_reads_the_same_saved_followed_categories_as_http(tmp_path):
    import asyncio

    from test_research_mcp import mcp_action, mcp_session, research_read, research_server

    def reject_provider(request):
        raise AssertionError(f'Local Read attempted a Provider call: {request.url.host}')

    with research_server(tmp_path, reject_provider) as (ui, csrf):
        url = '/api/ui/library/sources'
        before = ui.get(url).json()
        response = ui.post(url + '/preferences', json=dict(
            csrf_token=csrf, base_revision=before['revision'], source_key='platform:biorxiv',
            followed=True, categories=['scientific communication and education']))
        assert response.status_code == 200
        http = ui.get('/api/research/workspaces/views/read', params={'scope': 'followed_sources'}).json()
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                return await research_read(session, 'followed_sources')

        assert asyncio.run(exercise()) == http
        assert next(item for item in http['items'] if item['key'] == 'platform:biorxiv')['categories'] == [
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
        related = [row for row in sources['items'] if row['identity']]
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
        source, = client.get('/api/ui/library/sources', params={'followed': True}).json()['items']
        assert source['identifiers'] == ['0090-5364']
        assert source['actual_identifiers'] == ['0090-5364', '2168-8966'] and source['paper_count'] == 2
        followed = client.get('/api/research/workspaces/views/read', params={'scope': 'followed_sources'}).json()
        assert followed['followed_journal_issns'] == ['0090-5364']


def test_followed_issn_does_not_merge_distinct_openalex_sources(tmp_path):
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
        }
        read = '/api/research/workspaces/views/read'
        assert client.get(read, params={'scope': 'followed_sources'}).json()['followed_journal_issns'] == ['0006-341X']
        for source_key, expected in [('openalex:S101', ['First article']), ('openalex:S102', ['Second article']),
                                     ('issn:0006-341X', [])]:
            result = client.get(read, params=dict(scope='library_papers', repository_id=directory['repository_id'],
                                                  source_key=source_key)).json()
            assert [item['title'] for item in result['items']] == expected


def test_a_known_openalex_journal_requires_explicit_issn_to_follow(tmp_path):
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
        command = dict(csrf_token=before['csrf_token'], base_revision=before['revision'], followed=True)
        unqualified = client.post(url + '/preferences', json=command | {'source_key': 'openalex:S101'})
        assert unqualified.status_code == 409
        assert 'explicit ISSN' in unqualified.text
        assert client.post(url + '/preferences', json=command | {'source_key': 'openalex:S102'}).status_code == 200
        assert [item['key'] for item in client.get(url, params={'followed': True}).json()['items']] == ['openalex:S102']
