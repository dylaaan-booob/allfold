"""Research Notes through the shared Streamable HTTP MCP and desktop API."""

import asyncio
from uuid import uuid4

from test_research_mcp import READ, call, mcp_action, mcp_session, research_read, research_server


def no_provider(request):
    raise AssertionError(f'Notes must not contact a Provider: {request.url.host}')


async def create_workspace(session, name, repository_id=None):
    result = await call(session, 'create_workspace', name=name, repository_id=repository_id)
    return dict(repository_id=result['repository_id'], workspace_id=result['workspace']['id'])


async def save_note(session, target, revision, markdown, base=None):
    update = dict(revision=revision, markdown=markdown)
    if base is not None:
        update['base'] = base
    return await call(session, 'save_note', target=target, update=update)


def test_workspace_note_round_trips_between_mcp_and_desktop(tmp_path):
    markdown = '# Methods\n\nA comparison with $p = 1/2$.  \r\n'
    with research_server(tmp_path, no_provider) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                methods = await create_workspace(session, 'Methods')
                applications = await create_workspace(session, 'Applications', methods['repository_id'])
                initial = (await research_read(session, 'workspace_note', **methods))['note']
                assert (initial['revision'], initial['markdown']) == (0, '')
                changed = await save_note(session, methods, initial['revision'], markdown)
                assert changed['outcome'] == 'saved'
                assert (changed['note']['revision'], changed['note']['markdown']) == (1, markdown)

                unrelated = (await research_read(session, 'workspace_note', **applications))['note']
                assert (unrelated['revision'], unrelated['markdown']) == (0, '')
                await save_note(session, applications, unrelated['revision'], 'Independent synthesis.')
                assert (await research_read(session, 'workspace_note', **methods))['note'] == changed['note']
                assert (await research_read(session, 'workspace_note', **applications))['note']['markdown'] == 'Independent synthesis.'
                return methods, changed['note']

        methods, saved = asyncio.run(exercise())
        desktop = ui.get(READ, params={'scope': 'workspace_note', **methods})
        assert desktop.status_code == 200
        assert desktop.json()['note'] == saved
        cleared = ui.post('/api/research/workspaces/actions/save-note', json={
            'csrf_token': csrf, 'target': methods, 'update': {'revision': 1, 'markdown': ''}})
        assert cleared.status_code == 200
        assert (cleared.json()['note']['revision'], cleared.json()['note']['markdown']) == (2, '')
        assert ui.get(READ, params={'scope': 'workspace_note', **methods}).json()['note'] == cleared.json()['note']
        stale = ui.post('/api/research/workspaces/actions/save-note', json={
            'csrf_token': csrf, 'target': methods, 'update': {'revision': 1, 'markdown': ''}})
        assert stale.json()['outcome'] == 'reload_required'
        assert stale.json()['note'] == cleared.json()['note']
        bound = {'csrf_token': csrf, 'repository_id': methods['repository_id']}
        workspace_path = f"/api/research/workspaces/{methods['workspace_id']}"
        for action in ('rename', 'remove', 'restore'):
            response = ui.post(f'{workspace_path}/{action}', json=bound | ({'name': 'New label'} if action == 'rename' else {}))
            assert response.status_code == 200
            assert ui.get(READ, params={'scope': 'workspace_note', **methods}).json()['note'] == cleared.json()['note']
            if action == 'remove':
                rejected = ui.post('/api/research/workspaces/actions/save-note', json={
                    'csrf_token': csrf, 'target': methods, 'update': {'revision': 2, 'markdown': 'Moved'}})
                assert rejected.status_code == 409
        assert ui.get(READ, params={'scope': 'workspace_note', **(methods | {'workspace_id': str(uuid4())})}).status_code == 404


def test_two_workspaces_share_one_paper_note_and_list_only_summaries(tmp_path):
    from test_research_mcp import settled_search, work
    import httpx

    def openalex(request):
        assert request.url.path == '/works'
        return httpx.Response(200, json={'meta': {'count': 1}, 'results': [work(90)]})

    with research_server(tmp_path, openalex) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                methods = await create_workspace(session, 'Methods')
                repository_id = methods['repository_id']
                applications = await create_workspace(session, 'Applications', repository_id)
                search = await call(session, 'search', target=methods,
                                    query=dict(query_type='keyword', provider='openalex', expression='fixture'))
                await settled_search(session, methods, search['search_id'])
                staged, = (await research_read(session, 'staging', **methods))['items']
                selected = await call(session, 'screen', target=methods,
                    request=dict(action='select', records=[{'staging_id': staged['staging_id']}]))
                paper_id = selected['items'][0]['paper_id']
                target = dict(repository_id=repository_id, paper_id=paper_id)
                item, = (await research_read(session, 'paper_notes', **target))['items']
                assert (item['note']['revision'], item['note']['markdown']) == (0, '')
                note = (await save_note(session, target, 0, 'Shared physical evidence.'))['note']
                await call(session, 'screen', target=applications,
                    request=dict(action='select', records=[{'paper_id': paper_id}]))
                for workspace in (methods, applications):
                    summary, = (await research_read(session, 'papers', **workspace))['items']
                    assert summary['paper_id'] == paper_id
                    assert 'Shared physical evidence.' not in str(summary)
                missing = str(uuid4())
                batch = await research_read(session, 'paper_notes', repository_id=repository_id,
                                            paper_ids=[missing, paper_id])
                assert batch['items'] == [dict(paper_id=missing, note=None), dict(paper_id=paper_id, note=note)]
                return target, note

        target, note = asyncio.run(exercise())
        assert ui.get(READ, params={'scope': 'paper_notes', **target}).json()['items'][0]['note'] == note


def test_note_merges_verify_exact_base_after_restart_and_review_each_current_revision(tmp_path):
    with research_server(tmp_path, no_provider) as (ui, csrf):
        async def prepare():
            async with mcp_session(mcp_action(ui, csrf, 'enable')) as session:
                target = await create_workspace(session, 'Concurrent editors')
                other = await create_workspace(session, 'Other target', target['repository_id'])
                base = (await save_note(session, target, 0, 'Intro\n\nShared paragraph\n\nResult'))['note']
                other_base = (await save_note(session, other, 0, base['markdown']))['note']
                current = (await save_note(session, target, base['revision'], 'New intro\n\nShared paragraph\n\nResult'))['note']
                return target, base, other_base, current

        target, base, other_base, current = asyncio.run(prepare())

    with research_server(tmp_path, no_provider) as (ui, csrf):
        async def review():
            async with mcp_session(mcp_action(ui, csrf, 'reveal')) as session:
                proposed = 'Intro\n\nShared paragraph\n\nRevised result'
                tampered = base | {'markdown': base['markdown'] + '\n'}
                for unusable in (None, tampered, other_base):
                    retry = await save_note(session, target, base['revision'], proposed, unusable)
                    assert retry['outcome'] == 'reload_required'
                    assert retry['note'] == current and 'merge' not in retry

                candidate = await save_note(session, target, base['revision'], proposed, base)
                assert candidate['outcome'] == 'merge_required'
                assert candidate['note'] == current
                merged = 'New intro\n\nShared paragraph\n\nRevised result'
                assert candidate['merge'] == {'markdown': merged, 'conflicted': False}
                assert (await research_read(session, 'workspace_note', **target))['note'] == current

                third = (await save_note(session, target, current['revision'],
                                         'New intro\n\nShared paragraph\n\nDifferent result'))['note']
                retry = await save_note(session, target, candidate['note']['revision'], merged, candidate['note'])
                assert retry['outcome'] == 'merge_required' and retry['note'] == third
                assert retry['merge'] == {
                    'markdown': 'New intro\n\nShared paragraph\n\n<<<<<<< Proposed\nRevised result\n=======\nDifferent result\n>>>>>>> Current\n',
                    'conflicted': True,
                }
                assert (await research_read(session, 'workspace_note', **target))['note'] == third
                reviewed = await save_note(session, target, third['revision'],
                                           'New intro\n\nShared paragraph\n\nBoth results retained')
                assert reviewed['outcome'] == 'saved'
                assert reviewed['note']['revision'] == third['revision'] + 1

        asyncio.run(review())
