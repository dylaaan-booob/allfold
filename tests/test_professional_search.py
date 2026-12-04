"""Professional Research queries through the application's loopback HTTP boundary."""

import httpx

from safety_config_helpers import A
from test_research_mcp import ACTIONS, READ, research_server


def workspace_target(ui, csrf):
    created = ui.post('/api/research/workspaces', json={
        'repository_id': None, 'name': 'Professional Search', 'csrf_token': csrf,
    })
    created.raise_for_status()
    return {'repository_id': created.json()['repository_id'], 'workspace_id': created.json()['workspace']['id']}


def search(ui, csrf, target, **query):
    return ui.post(ACTIONS + 'search', json={'csrf_token': csrf, 'target': target, 'query': query})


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
        import time
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            first = ui.get(READ, params=params).json()
            if first.get('search', {}).get('ended_at'):
                break
            time.sleep(.02)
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
