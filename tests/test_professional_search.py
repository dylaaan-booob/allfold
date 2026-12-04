"""Professional Research queries through the application's loopback HTTP boundary."""

import asyncio
import time

import httpx
import pytest

from allfold.application.provider_search import keyword_aggregate
from allfold.application.research_queries import ConceptSearch, KeywordSearch
from allfold.application.research_vocabulary import concept_lookup
from allfold.providers.integrated import DiscoveryClient
from safety_config_helpers import A
from test_provider_retrieval_limits import _issn
from test_research_mcp import ACTIONS, READ, call, mcp_action, mcp_session, research_server, work


def workspace_target(ui, csrf):
    created = ui.post('/api/research/workspaces', json={
        'repository_id': None, 'name': 'Professional Search', 'csrf_token': csrf,
    })
    created.raise_for_status()
    return {'repository_id': created.json()['repository_id'], 'workspace_id': created.json()['workspace']['id']}


def search(ui, csrf, target, **query):
    return ui.post(ACTIONS + 'search', json={'csrf_token': csrf, 'target': target, 'query': query})


def wait_read(ui, params):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        response = ui.get(READ, params=params)
        response.raise_for_status()
        page = response.json()
        if page['search']['ended_at']:
            return page
        time.sleep(.02)
    pytest.fail(f'Search did not settle: {page}')


def test_openalex_filter_only_count_uses_followed_scope_and_core_without_history(tmp_path):
    def provider(request):
        assert request.url.path == '/works'
        params = request.url.params
        assert params['corpus'] == 'core'
        assert params['per_page'] == '1'
        assert 'search' not in params
        assert set(params['filter'].split(',')) == {
            f'primary_location.source.issn:{A}', 'primary_location.source.type:journal',
            'type:!preprint|paratext', 'primary_location.version:!submittedVersion',
            'keywords.id:machine-learning', 'topics.id:T10286|T10287', 'primary_topic.id:T10286',
            'from_publication_date:2023-01-01',
        }
        return httpx.Response(200, json={'meta': {'count': 84}, 'results': [{'id': 'https://openalex.org/W12'}]})

    with research_server(tmp_path, provider) as (ui, csrf):
        target = workspace_target(ui, csrf)
        response = search(ui, csrf, target, query_type='keyword', provider='openalex', result='count',
                          keyword_ids=['https://openalex.org/keywords/machine-learning'],
                          topic_ids=['T10286', 'T10287'], primary_topic_ids=['T10286'], from_date='2023-01-01')
        assert response.status_code == 200, response.text
        assert response.json()['matched_count'] == 84
        assert response.json()['query']['corpus'] == 'core'
        assert ui.get(READ, params={'scope': 'search_history', **target}).json()['items'] == []


def test_openalex_raw_references_preserve_conflicting_ids_without_followup(tmp_path):
    calls = []

    def provider(request):
        calls.append(request.url.path)
        if request.url.path == '/works/W12':
            return httpx.Response(200, json={'id': 'https://openalex.org/W12', 'referenced_works': ['https://openalex.org/W15']})
        assert request.url.path == '/works/W12/references'
        return httpx.Response(200, json={'references': [
            {'raw_doi': 'https://doi.org/10.5555/claimed', 'work_id': 'https://openalex.org/W15',
             'raw_reference_string': 'Publisher bibliography'},
            {'raw_doi': None, 'work_id': None, 'raw_reference_string': 'Text-only source'},
        ]})

    with research_server(tmp_path, provider) as (ui, csrf):
        target = workspace_target(ui, csrf)
        response = search(ui, csrf, target, query_type='citation', provider='openalex', namespace='openalex',
                          identifier='W12', direction='raw_references')
        assert response.status_code == 202, response.text
        params = {'scope': 'relation_facts', **target, 'search_id': response.json()['search_id'], 'limit': 1}
        first = wait_read(ui, params)
        assert first['search']['relation_count'] == 2
        assert first['search']['retrieved_count'] == first['search']['identified_count'] == 0
        assert first['items'][0]['raw_doi'] == 'https://doi.org/10.5555/claimed'
        assert first['items'][0]['work_id'] == 'https://openalex.org/W15'
        assert first['next_offset'] == 1
        second = ui.get(READ, params={**params, 'offset': first['next_offset']}).json()
        assert second['items'][0]['raw_reference_string'] == 'Text-only source'
        assert second['next_offset'] is None
        assert ui.get(READ, params={'scope': 'staging', **target}).json()['items'] == []
    assert calls == ['/works/W12', '/works/W12/references']


@pytest.mark.parametrize('caller_limit', [None, 1])
def test_openalex_related_search_stages_confirmed_works_and_reports_unresolved_targets(tmp_path, caller_limit):
    def provider(request):
        if request.url.path == '/works/W12':
            return httpx.Response(200, json={'id': 'https://openalex.org/W12',
                                              'related_works': ['https://openalex.org/W15', 'https://openalex.org/W16']})
        assert request.url.path == '/works'
        assert request.url.params['filter'] == ('ids.openalex:W15' if caller_limit else 'ids.openalex:W15|W16')
        return httpx.Response(200, json={'meta': {'count': 1}, 'results': [work(15)]})

    with research_server(tmp_path, provider) as (ui, csrf):
        target = workspace_target(ui, csrf)
        response = search(ui, csrf, target, query_type='related', provider='openalex', namespace='openalex',
                          identifier='W12', limit=caller_limit)
        assert response.status_code == 202, response.text
        lookup = {**target, 'search_id': response.json()['search_id']}
        facts = wait_read(ui, {'scope': 'relation_facts', **lookup})
        assert facts['search']['relation_count'] == 2
        assert facts['search']['reason'] == ('limit_reached' if caller_limit else 'exhausted')
        assert facts['search']['retrieved_count'] == facts['search']['identified_count'] == 1
        assert facts['items'] == [{'relation': 'related', 'namespace': 'openalex', 'identifier': 'W16'}]
        rows = ui.get(READ, params={'scope': 'current_results', **lookup}).json()['items']
        assert [row['title'] for row in rows] == ['Controlled Paper 15']


@pytest.mark.parametrize('overflow', [False, True])
def test_openalex_group_by_merges_disjoint_complete_shards_only(overflow):
    issns = tuple(_issn(9900000 + offset) for offset in range(101))
    calls = []

    def provider(request):
        params = request.url.params
        calls.append(params['filter'])
        assert (params['group_by'], params['per_page'], params['corpus']) == ('publication_year', '3', 'core')
        assert params['search'] == 'causality OR interference'
        rows = ([{'key': '2025', 'key_display_name': '2025', 'count': 9},
                 {'key': '2024', 'key_display_name': '2024', 'count': 8}] if len(calls) == 1 else
                [{'key': '2024', 'key_display_name': '2024', 'count': 6}])
        if overflow and len(calls) == 2:
            rows.extend([{'key': '2022', 'key_display_name': '2022', 'count': 5},
                         {'key': '2021', 'key_display_name': '2021', 'count': 4}])
        return httpx.Response(200, json={'meta': {'count': sum(row['count'] for row in rows), 'groups_count': len(rows)},
                                          'group_by': rows})

    query = KeywordSearch(query_type='keyword', provider='openalex', expression='causality OR interference',
                          result='group_by', group_by='publication_year', aggregate_limit=2)
    with DiscoveryClient('openalex', transport=httpx.MockTransport(provider), interval=0) as client:
        result = keyword_aggregate(client, query, issns)
    assert calls[1].split(',')[0] == f'primary_location.source.issn:{issns[-1]}'
    assert f"primary_location.source.issn:!{'|'.join(issns[:100])}" in calls[1]
    if overflow:
        assert (result['matched_count'], result['reason'], result['groups']) == (32, 'provider_limit', [])
    else:
        assert result == {'matched_count': 23, 'reason': 'exhausted',
                          'groups': [{'key': '2024', 'label': '2024', 'count': 14},
                                     {'key': '2025', 'label': '2025', 'count': 9}]}


def test_openalex_preprints_apply_native_date_and_sort_without_followed_issns(tmp_path):
    calls = []

    def provider(request):
        params = request.url.params
        calls.append(params['cursor'])
        assert params['filter'] == 'type:preprint,from_publication_date:2025-01-01'
        assert (params['per_page'], params['sort'], params['corpus']) == ('1', 'publication_date:desc', 'core')
        row = {**work(35), 'type': 'preprint', 'primary_location': {'source': {
            'id': 'https://openalex.org/S4306400194', 'type': 'repository', 'display_name': 'arXiv'}}}
        return httpx.Response(200, json={'meta': {'count': 3, 'next_cursor': 'beyond limit'}, 'results': [row]})

    with research_server(tmp_path, provider) as (ui, csrf):
        target = workspace_target(ui, csrf)
        response = search(ui, csrf, target, query_type='keyword', provider='openalex', scope='preprint',
                          from_date='2025-01-01', sort='publication_date:desc', limit=1)
        assert response.status_code == 202, response.text
        page = wait_read(ui, {'scope': 'current_results', **target, 'search_id': response.json()['search_id']})
        assert page['search']['reason'] == 'limit_reached'
        assert [row['title'] for row in page['items']] == ['Controlled Paper 35']
    assert calls == ['*']


def test_topic_detail_via_mcp_returns_native_keyword_objects(tmp_path):
    def provider(request):
        assert request.url.path == '/topics/T10286'
        return httpx.Response(200, json={'id': 'https://openalex.org/T10286', 'display_name': 'Information Retrieval',
            'keywords': [{'id': 'https://openalex.org/keywords/information-retrieval',
                          'display_name': 'information retrieval', 'score': .6}]})

    with research_server(tmp_path, provider) as (ui, csrf):
        target = workspace_target(ui, csrf)
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                return await call(session, 'search', target=target, query={'query_type': 'concept', 'provider': 'openalex',
                    'vocabulary': 'topic', 'identifier': 'https://openalex.org/T10286'})

        result = asyncio.run(exercise())
        assert result['items'][0]['keywords'] == [{'id': 'https://openalex.org/keywords/information-retrieval',
                                                  'label': 'information retrieval', 'score': .6}]
        assert ui.get(READ, params={'scope': 'search_history', **target}).json()['items'] == []


def test_mesh_prefix_and_descriptor_details_use_the_nlm_authority():
    resource = 'http://id.nlm.nih.gov/mesh/D015242'

    def provider(request):
        if request.url.path == '/mesh/lookup/descriptor':
            assert request.url.params['match'] == 'startswith'
            return httpx.Response(200, json=[{'resource': resource, 'label': 'Ofloxacin'}])
        if request.url.path == '/mesh/D015242.json':
            return httpx.Response(200, json={'@id': resource, 'label': {'@value': 'Ofloxacin'},
                'broaderDescriptor': 'http://id.nlm.nih.gov/mesh/D024841',
                'preferredConcept': 'http://id.nlm.nih.gov/mesh/M0023430'})
        if request.url.path == '/mesh/lookup/details':
            assert request.url.params['descriptor'] == 'D015242'
            return httpx.Response(200, json={'descriptor': resource,
                'terms': [{'resource': 'http://id.nlm.nih.gov/mesh/T044626', 'label': 'Ru-43280', 'preferred': False}],
                'qualifiers': [], 'seealso': []})
        assert request.url.path == '/mesh/M0023430.json'
        return httpx.Response(200, json={'@id': 'http://id.nlm.nih.gov/mesh/M0023430',
                                         'scopeNote': {'@value': 'An antibacterial agent.'}})

    with DiscoveryClient('mesh', transport=httpx.MockTransport(provider), interval=0) as client:
        concept = {'query_type': 'concept', 'provider': 'mesh', 'vocabulary': 'descriptor'}
        possible = concept_lookup(client, ConceptSearch(**concept, prefix='oflox'))['items']
        assert [entry['term_id'] for entry in possible] == ['D015242']
        detail, = concept_lookup(client, ConceptSearch(**concept, identifier=possible[0]['term_id']))['items']
    assert detail['broader'] == ['http://id.nlm.nih.gov/mesh/D024841']
    assert detail['aliases'] == ['Ru-43280']
    assert detail['scope_note'] == 'An antibacterial agent.'


def test_lcsh_prefix_and_detail_keep_the_authorized_heading():
    resource = 'http://id.loc.gov/authorities/subjects/sh2014002839'
    mads = 'http://www.loc.gov/mads/rdf/v1#'

    def provider(request):
        if request.url.path == '/authorities/subjects/suggest2/':
            assert request.url.params['searchtype'] == 'leftanchored'
            assert request.url.params['memberOf'].endswith('/collection_LCSHAuthorizedHeadings')
            return httpx.Response(200, json={'hits': [{'uri': resource, 'aLabel': 'Quantum computing',
                                                      'vLabel': 'Quantum computation'}]})
        assert request.url.path == '/authorities/subjects/sh2014002839.jsonld'
        return httpx.Response(200, json=[
            {'@id': '_:variant', mads + 'variantLabel': [{'@value': 'Quantum computation'}]},
            {'@id': resource, mads + 'authoritativeLabel': [{'@language': 'en', '@value': 'Quantum computing'}],
             mads + 'hasVariant': [{'@id': '_:variant'}]},
        ])

    with DiscoveryClient('lcsh', transport=httpx.MockTransport(provider), interval=0) as client:
        concept = {'query_type': 'concept', 'provider': 'lcsh', 'vocabulary': 'subject'}
        entry, = concept_lookup(client, ConceptSearch(**concept, prefix='quantum comp'))['items']
        detail, = concept_lookup(client, ConceptSearch(**concept, identifier=entry['term_id']))['items']
    assert detail['database'] == 'LCSH'
    assert detail['label'] == 'Quantum computing'
    assert detail['aliases'] == ['Quantum computation']


@pytest.mark.parametrize('separate_dois', [False, True])
def test_europe_pmc_native_versions_share_one_selected_paper(tmp_path, separate_dois):
    later = {'source': 'PPR', 'id': 'PPR102', 'title': 'Later preprint', 'versionNumber': '2',
             'firstPublicationDate': '2025-03-05', 'versionList': {'version': [
                 {'source': 'PPR', 'id': 'PPR101', 'versionNumber': '1', 'firstPublishDate': '2025-01-09'},
                 {'source': 'MED', 'id': '103', 'doi': '10.5555/published'},
             ]}, 'commentCorrectionList': {'commentCorrection': [
                 {'type': 'Preprint in', 'source': 'PPR', 'id': 'PPR104'},
             ]}}
    earlier = {'source': 'PPR', 'id': 'PPR101', 'title': 'Earlier preprint', 'versionNumber': '1',
               'firstPublicationDate': '2025-01-09', 'versionList': {'version': [
                   {'source': 'PPR', 'id': 'PPR105', 'firstPublishDate': '2025-04-14'},
               ]}}
    if separate_dois:
        later['doi'] = '10.5555/version-two'
        earlier['doi'] = '10.5555/version-one'

    def provider(request):
        assert request.url.path.endswith('/search') and 'SRC:PPR' in request.url.params['query']
        if request.url.params['cursorMark'] == '*':
            return httpx.Response(200, json={'hitCount': 2, 'resultList': {'result': [later]},
                                              'nextCursorMark': 'next-preprint-version'})
        assert request.url.params['cursorMark'] == 'next-preprint-version'
        return httpx.Response(200, json={'hitCount': 2, 'resultList': {'result': [earlier]}})

    with research_server(tmp_path, provider, provider='europe_pmc') as (ui, csrf):
        target = workspace_target(ui, csrf)
        response = search(ui, csrf, target, query_type='keyword', provider='europe_pmc', scope='preprint',
                          expression='evidence')
        assert response.status_code == 202, response.text
        page = wait_read(ui, {'scope': 'current_results', **target, 'search_id': response.json()['search_id']})
        assert (page['search']['retrieved_count'], page['search']['new_count'], page['search']['reason']) == (2, 1, 'exhausted')
        staged, = ui.get(READ, params={'scope': 'staging', **target}).json()['items']
        access = mcp_action(ui, csrf, 'enable')

        async def select():
            async with mcp_session(access) as session:
                return await call(session, 'screen', target=target,
                                  request={'action': 'select', 'records': [{'staging_id': staged['staging_id']}]})

        item, = asyncio.run(select())['items']
        paper = ui.get(READ, params={'scope': 'paper', **target, 'paper_id': item['paper_id'],
                                     'fields': ['dates', 'relations']}).json()['paper']
        expected = {('europe_pmc', 'PPR:PPR101'), ('europe_pmc', 'PPR:PPR102'), ('europe_pmc', 'PPR:PPR105')}
        if separate_dois:
            expected |= {('doi', '10.5555/version-one'), ('doi', '10.5555/version-two')}
        assert {(identity['namespace'], identity['value']) for identity in paper['identities']} == expected
        dates = paper['metadata']['preprint_evidence']
        assert {(date['record_id'], date['version']) for date in dates if date['first_version']} == {('PPR:PPR101', '1')}
        unnumbered, = [date for date in dates if date['record_id'] == 'PPR:PPR105']
        assert unnumbered['version'] is None and not unnumbered['first_version']
        assert any(ref['record_id'] == 'MED:103' and ref['relation'] == 'published'
                   for ref in paper['metadata']['preprint_relations'])


@pytest.mark.parametrize('result', ['count', 'group_by'])
def test_openalex_aggregation_keeps_selected_issn_pairs_in_the_same_shard(tmp_path, result):
    from collections import Counter

    from allfold.config import JournalConfig
    from safety_config_helpers import monitor
    from settings_api_helpers import seed_library

    single = tuple(_issn(9900000 + index) for index in range(99))
    pair = (_issn(9900099), _issn(9900100))
    temporary = _issn(9900101)
    journals = [JournalConfig(name=f'Fixture Journal {index}', issn=number) for index, number in enumerate(single)]
    journals.append(JournalConfig(name='Two identifiers', issn=pair[0], eissn=pair[1]))
    seed_library(monitor(tmp_path), *journals)
    calls = []
    field = 'primary_location.source.issn:'
    works = [(2024, {single[0]}), (2024, set(pair)), (2025, {single[-1], pair[1], temporary}),
             (2025, {temporary})]

    def provider(request):
        positive, *negative = [value.removeprefix(field) for value in request.url.params['filter'].split(',')
                                            if value.startswith(field)]
        selected = set(positive.split('|'))
        excluded = {number for clause in negative for number in clause.removeprefix('!').split('|')}
        calls.append((selected, excluded))
        counts = Counter(year for year, numbers in works if selected & numbers and excluded.isdisjoint(numbers))
        groups = [{'key': year, 'key_display_name': str(year), 'count': count} for year, count in counts.items()]
        return httpx.Response(200, json={'meta': {'count': sum(counts.values())}, 'group_by': groups})

    with research_server(tmp_path, provider, followed=False) as (ui, csrf):
        target = workspace_target(ui, csrf)
        aggregate = {'group_by': 'publication_year'} if result == 'group_by' else {}
        response = search(ui, csrf, target, query_type='keyword', provider='openalex', result=result,
                          issns=[*single, *pair, temporary], **aggregate)
        response.raise_for_status()
        returned = response.json()
        assert returned['query']['issns'] == sorted((*single, *pair, temporary))
        assert returned['matched_count'] == 4
        if result == 'group_by':
            assert returned['groups'] == [{'key': 2024, 'label': '2024', 'count': 2},
                                          {'key': 2025, 'label': '2025', 'count': 2}]
    assert calls == [(set(single), set()), (set((*pair, temporary)), set(single))]


@pytest.mark.parametrize('second_status', [200, 403])
def test_europe_pmc_doi_lookup_qualifies_native_papers_across_cursor_pages(tmp_path, second_status):
    doi = '10.5555/shared-across-europe-pmc-pages'
    preprint = {'source': 'PPR', 'id': 'PPR21', 'title': 'Preprint', 'doi': doi}
    published = {'source': 'MED', 'id': '42', 'title': 'Journal article', 'doi': doi,
                 'journalInfo': {'journal': {'title': 'Synthetic journal'}}}

    def provider(request):
        assert request.url.path.endswith('/search') and request.url.params['query'] == f'DOI:"{doi}"'
        if request.url.params['cursorMark'] == '*':
            return httpx.Response(200, json={'hitCount': 2, 'nextCursorMark': 'next-europe-doi',
                                              'resultList': {'result': [preprint]}})
        assert request.url.params['cursorMark'] == 'next-europe-doi'
        if second_status != 200:
            return httpx.Response(second_status)
        return httpx.Response(200, json={'hitCount': 2, 'resultList': {'result': [published]}})

    with research_server(tmp_path, provider, provider='europe_pmc') as (ui, csrf):
        target = workspace_target(ui, csrf)
        response = search(ui, csrf, target, query_type='exact', provider='europe_pmc', namespace='doi', identifiers=[doi])
        assert response.status_code == 202, response.text
        page = wait_read(ui, {'scope': 'current_results', **target, 'search_id': response.json()['search_id']})
        expected = {'PPR:PPR21'}
        reason = 'access_unavailable'
        if second_status == 200:
            expected.add('MED:42')
            reason = 'upstream_failure'
        history = page['search']
        assert history['matched_count'] == 2 and history['reason'] == reason
        assert history['retrieved_count'] == history['identified_count'] == history['new_count'] == len(expected)
        staged = ui.get(READ, params={'scope': 'staging', **target}).json()['items']
        assert len(staged) == len(expected)
        for row in staged:
            result = ui.get(READ, params={'scope': 'paper', **target, 'staging_id': row['staging_id']}).json()['paper']
            actual = {(item['namespace'], item['value']) for item in result['identities']}
            assert all(namespace != 'doi' for namespace, _value in actual)
            expected.remove(next(value for namespace, value in actual if namespace == 'europe_pmc'))
        assert not expected
