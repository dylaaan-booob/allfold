"""Real loopback MCP and HTTP against a disposable Allfold and controlled Provider."""

import asyncio
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
import socket
import threading
import time
from uuid import UUID

import httpx
import pymupdf
import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from allfold.application.provider_lookup import provider_client
from allfold.models import ExternalIds
from allfold.persistence.paper_repository import PaperMetadata, PaperRepository
from allfold.web.app import create_app
from allfold.web.electron_bridge import ElectronBridge
from safety_config_helpers import A, current_library, monitor

READ = '/api/research/workspaces/views/read'
ACTIONS = '/api/research/workspaces/actions/'


def work(number):
    return {
        'id': f'https://openalex.org/W{number}', 'type': 'article',
        'doi': f'https://doi.org/10.5555/ai02-{number}', 'title': f'Controlled Paper {number}',
        'publication_date': '2026-10-11',
        'primary_location': {'source': {'id': 'https://openalex.org/S1', 'type': 'journal',
                                        'display_name': 'Fixture Journal', 'issn': [A]}},
        'abstract_inverted_index': {'Synthetic': [0], 'abstract': [1]},
    }


@contextmanager
def research_server(tmp_path, handler, *, provider="openalex", followed=True):
    config = current_library(tmp_path)[0] if followed else monitor(tmp_path)
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        authority = f'127.0.0.1:{listener.getsockname()[1]}'
        app = create_app(config, electron_bridge=ElectronBridge('isolated-bridge', authority),
                         ui_authority=authority, diagnostics_root=tmp_path / 'diagnostics')

        def factory(requested, **kwargs):
            assert requested == provider
            if requested == 'openalex':
                kwargs['api_key'] = 'isolated-openalex'
            return provider_client(requested, **(kwargs | {'interval': 0, 'transport': httpx.MockTransport(handler)}))

        app.state.workspace_tasks.factory.client_factory = factory
        server = uvicorn.Server(uvicorn.Config(app, port=0, log_level='warning', access_log=False, proxy_headers=False))
        thread = threading.Thread(target=server.run, kwargs={'sockets': [listener]})
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started and thread.is_alive() and time.monotonic() < deadline:
                time.sleep(.01)
            assert server.started
            with httpx.Client(base_url=f'http://{authority}', trust_env=False, timeout=10) as ui:
                token = ui.get('/api/business/bootstrap').json()['token']
                return_context = ui.get('/api/ui/workspace')
                ui.headers['X-Allfold-State-Context'] = return_context.headers['X-Allfold-State-Context']
                yield ui, token
        finally:
            server.should_exit = True
            thread.join(12)
            assert not thread.is_alive(), 'Isolated application did not settle Search ownership'


def mcp_action(ui, csrf, action):
    response = ui.post('/api/ui/mcp/access', json={'csrf_token': csrf, 'action': action})
    response.raise_for_status()
    return response.json()


@asynccontextmanager
async def mcp_session(access):
    async with httpx.AsyncClient(headers={'Authorization': 'Bearer ' + access['token']},
                                 trust_env=False, timeout=10) as http:
        async with streamable_http_client(access['url'], http_client=http) as (rx, tx, _):
            async with ClientSession(rx, tx) as session:
                initialized = await session.initialize()
                assert initialized.serverInfo.name == 'Allfold Research'
                yield session


async def call(session, tool, **arguments):
    response = await session.call_tool('research_' + tool, arguments)
    assert not response.isError, response.content
    return response.structuredContent


async def research_read(session, scope, **request):
    return await call(session, 'read', request={'scope': scope, **request})


async def settled_search(session, target, search_id):
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        data = await research_read(session, 'search', **target, search_id=search_id)
        history = data['search']
        if history['ended_at']:
            return history
        await asyncio.sleep(.02)
    pytest.fail(f'Search did not settle: {history}')


def test_mcp_import_and_locate_shared_material_after_workspace_deletion(tmp_path):
    def unused_provider(_request):
        pytest.fail('Shared material operations should not contact a Provider')

    with research_server(tmp_path, unused_provider) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                created = await call(session, 'create_workspace', name='Materials test', repository_id=None)
                with PaperRepository.open(tmp_path / 'workspace') as repository:
                    workspace_id = UUID(created['workspace']['id'])
                    paper = repository.admit_paper(workspace_id, direct_ids=ExternalIds(doi='10.5555/shared-material'),
                        metadata=PaperMetadata(title='Shared material', abstract='An abstract')).paper
                    repository.remove_workspace(workspace_id)
                target = dict(repository_id=created['repository_id'], paper_id=str(paper.id))
                with pymupdf.open() as original:
                    original.new_page().insert_textbox(pymupdf.Rect(72, 180, 480, 440),
                        'Shared PDF document read with local tools. The experiment ran across several independent '
                        'study sites. Observations remained stable throughout the trial.', fontsize=13)
                    pdf = original.tobytes()
                for kind, content in (('body', pdf), ('supplement', b'fixture,data\n')):
                    handoff = await call(session, 'material_handoff', target=target)
                    staged = Path(handoff['path'])
                    staged.write_bytes(content)
                    staged.chmod(0o600)
                    accepted = await call(session, 'acquire_material', target=target,
                        request=dict(kind=kind, operation='import', handoff_id=handoff['handoff_id'], filename='same.pdf'))
                    assert accepted['outcome'] == 'accepted'
                    deadline = time.monotonic() + 12
                    while True:
                        data = await research_read(session, 'paper', **target)
                        material = next((item for item in data['paper']['materials']['items']
                                         if item['material_id'] == accepted['material_id']), None)
                        if material is not None and (kind == 'supplement' or material['processing']['result_available']):
                            break
                        assert time.monotonic() < deadline, data
                        await asyncio.sleep(.02)
                    assert material['available'] and material['kind'] == kind
                    assert 'path' not in material
                    located = await call(session, 'locate_material', target=target, material_id=material['material_id'])
                    assert located['status'] == 'available' and Path(located['path']).read_bytes() == content
                    if kind == 'body':
                        result = await call(session, 'locate_material', target=target, material_id=material['material_id'],
                                            representation='processed', result_id=material['processing']['result_id'])
                        assert 'Shared PDF document' in Path(result['path']).read_text()
                        assert Path(result['pages_path']).is_file()
                        assert Path(result['directory'], 'assets').is_dir()
                assert len(data['paper']['materials']['items']) == 2
                for scope in ('material', 'materials'):
                    removed = await session.call_tool('research_read', dict(request=dict(scope=scope, **target)))
                    assert removed.isError
                forbidden = await session.call_tool('research_acquire_material', dict(target=target,
                    request=dict(kind='supplement', operation='import', path=str(staged))))
                assert forbidden.isError

        asyncio.run(exercise())


def test_loopback_mcp_runs_search_read_select_and_revisioned_context(tmp_path):
    requests = []

    def openalex(request):
        requests.append(request)
        assert request.url.path == '/works'
        assert request.url.params['search'] == 'causal AND inference'
        assert request.url.params['corpus'] == 'core'
        assert f'primary_location.source.issn:{A}' in request.url.params['filter']
        return httpx.Response(200, json={'meta': {'count': 1, 'next_cursor': None}, 'results': [work(143)]})

    with research_server(tmp_path, openalex) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                tools = {tool.name for tool in (await session.list_tools()).tools}
                assert {'research_read', 'research_search', 'research_screen', 'research_update_context',
                        'research_cancel', 'research_create_workspace'} <= tools
                guide = await research_read(session, 'query_guide')
                assert 'doi' in guide['exact']['crossref']
                assert (await research_read(session, 'workspaces'))['repository_id'] is None
                created = await call(session, 'create_workspace', name='Causal inference', repository_id=None)
                target = {'repository_id': created['repository_id'], 'workspace_id': created['workspace']['id']}
                workspaces = await research_read(session, 'workspaces', repository_id=target['repository_id'])
                assert workspaces['items'][0]['id'] == target['workspace_id']

                saved = await research_read(session, 'context', **target)
                edit = {'revision': saved['revision'], 'context': {'topic': 'Causal inference',
                    'questions': ['Which estimators allow interference?'],
                    'concepts': [{'name': 'Interference', 'terms': ['spillover'],
                                  'database_identifiers': [{'database': 'Fixture', 'term_id': 'T1'}]}]}}
                changed = await call(session, 'update_context', target=target, update=edit)
                assert changed['revision'] > edit['revision']
                stale = await session.call_tool('research_update_context', {'target': target, 'update': edit})
                assert stale.isError
                query = {'query_type': 'keyword', 'provider': 'openalex', 'expression': 'causal AND inference'}
                rejected_scope = await call(session, 'search', target=target, query={**query, 'issns': []})
                assert rejected_scope['search']['reason'] == 'empty_scope'
                started = await call(session, 'search', target=target, query=query)
                search_id = started['search_id']

            # A new MCP client can read the same application-owned Search.
            async with mcp_session(access) as session:
                history = await settled_search(session, target, search_id)
                assert (history['matched_count'], history['retrieved_count'], history['identified_count'],
                        history['new_count']) == (1, 1, 1, 1)
                staged = await research_read(session, 'new_records', **target, search_id=search_id, limit=1)
                row, = staged['items']
                assert row['paper_id'] is None and row['title'] == 'Controlled Paper 143'
                assert 'abstract' not in row
                detail = await research_read(session, 'paper', **target, staging_id=row['staging_id'],
                                             fields=['abstract'])
                assert detail['paper']['metadata']['abstract'] == 'Synthetic abstract'
                selection = await call(session, 'screen', target=target,
                                       request={'action': 'select', 'records': [{'staging_id': row['staging_id']}]})
                assert selection['items'][0]['status'] == 'selected'
                paper_id = selection['items'][0]['paper_id']
                assert paper_id
                repeated = await call(session, 'search', target=target, query=query)
                history = await settled_search(session, target, repeated['search_id'])
                assert history['retrieved_count'] == 1 and history['finding'] == 'no_new_records'
                assert (await research_read(session, 'staging', **target))['items'] == []
                await call(session, 'screen', target=target, request={'action': 'reset_staging'})
                admitted = await research_read(session, 'new_records', **target, search_id=search_id)
                assert admitted['search']['new_count'] == 1
                assert admitted['items'][0]['paper_id'] == paper_id
                return target, paper_id

        target, paper_id = asyncio.run(exercise())
        assert len(requests) == 2
        current = ui.get(READ, params={'scope': 'context', **target}).json()
        assert current['context']['concepts'][0]['terms'] == ['spillover']
        papers = ui.get(READ, params={'scope': 'papers', **target}).json()
        assert papers['items'][0]['paper_id'] == paper_id
        async def exclude():
            async with mcp_session(access) as session:
                return await call(session, 'screen', target=target,
                                  request={'action': 'exclude', 'records': [{'paper_id': paper_id}]})

        assert asyncio.run(exclude())['items'][0]['status'] == 'excluded'
        assert ui.get(READ, params={'scope': 'papers', **target}).json()['items'] == []
        assert mcp_action(ui, csrf, 'status')['last_request']


@pytest.mark.parametrize(('stop', 'reason'), [('cancel', 'cancelled'), ('reset', 'staging_reset'),
                                              ('remove_restore', 'workspace_removed')])
def test_search_batches_survive_cancel_and_revoked_tasks_cannot_repopulate(tmp_path, stop, reason):
    entered, release = threading.Event(), threading.Event()

    def openalex(request):
        cursor = request.url.params['cursor']
        if cursor == '*':
            return httpx.Response(200, json={'meta': {'count': 2, 'next_cursor': 'continuation'}, 'results': [work(5)]})
        entered.set()
        assert release.wait(8)
        return httpx.Response(200, json={'meta': {'count': 2, 'next_cursor': None}, 'results': [work(6)]})

    with research_server(tmp_path, openalex) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                created = await call(session, 'create_workspace', name='First', repository_id=None)
                target = {'repository_id': created['repository_id'], 'workspace_id': created['workspace']['id']}
                started = await call(session, 'search', target=target,
                    query={'query_type': 'keyword', 'provider': 'openalex', 'expression': 'causation'})
                search_id = started['search_id']

            assert await asyncio.to_thread(entered.wait, 5)
            async with mcp_session(access) as session:
                view = await research_read(session, 'current_results', **target, search_id=search_id)
                assert view['search']['ended_at'] is None
                assert [row['title'] for row in view['items']] == ['Controlled Paper 5']
                if stop == 'cancel':
                    receipt = await call(session, 'cancel', target=target, search_id=search_id)
                    assert receipt['cancellation_requested']
                elif stop == 'reset':
                    await call(session, 'screen', target=target, request={'action': 'reset_staging'})
                else:
                    for action in ('remove', 'restore'):
                        response = await asyncio.to_thread(ui.post, f"/api/research/workspaces/{target['workspace_id']}/{action}",
                            json={'repository_id': target['repository_id'], 'csrf_token': csrf})
                        assert response.status_code == 200, response.text
                release.set()
                history = await settled_search(session, target, search_id)
                assert (history['reason'], history['retrieved_count'], history['new_count']) == (reason, 1, 1)
                items = (await research_read(session, 'staging', **target))['items']
                assert [item['title'] for item in items] == ([] if stop == 'reset' else ['Controlled Paper 5'])
        try:
            asyncio.run(exercise())
        finally:
            release.set()


def test_mcp_enable_and_revoke_are_separate_from_renderer_and_origin_authority(tmp_path):
    def fail_if_called(_):
        pytest.fail('MCP access changes cannot contact a Provider')

    with research_server(tmp_path, fail_if_called) as (ui, csrf):
        assert ui.post('/mcp').status_code == 404
        assert ui.post('/api/ui/mcp/access', json={'action': 'enable', 'csrf_token': 'wrong'}).status_code == 403
        assert ui.post('/api/ui/mcp/access', headers={'Origin': 'https://foreign.example'},
                       json={'action': 'enable', 'csrf_token': csrf}).status_code == 403
        old = mcp_action(ui, csrf, 'enable')
        fake_origin = {'Origin': 'https://foreign.example', 'Authorization': 'Bearer ' + old['token']}
        assert ui.post('/mcp', headers=fake_origin).status_code == 403
        assert ui.post('/mcp', headers={'Authorization': 'Bearer ' + csrf}).status_code == 401
        replacement = mcp_action(ui, csrf, 'rotate')
        assert old['token'] != replacement['token']
        assert ui.get('/mcp', headers={'Authorization': 'Bearer ' + old['token']}).status_code == 401

        async def connects():
            async with mcp_session(replacement) as session:
                assert (await session.list_tools()).tools

        asyncio.run(connects())
        mcp_action(ui, csrf, 'disable')
        assert ui.get('/mcp', headers={'Authorization': 'Bearer ' + replacement['token']}).status_code == 404


def test_mcp_search_admission_uses_the_latest_persisted_library(tmp_path):
    from dataclasses import replace

    from allfold.persistence.user_state import compare_write_user_state, read_user_state
    from safety_config_helpers import B

    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(200, json={'meta': {'count': 0}, 'results': [], 'group_by': []})

    with research_server(tmp_path, respond) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                created = await call(session, 'create_workspace', name='Latest Library', repository_id=None)
                target = {'repository_id': created['repository_id'], 'workspace_id': created['workspace']['id']}
                config = tmp_path / 'monitor.yaml'
                saved = read_user_state(config)
                compare_write_user_state(config, replace(saved.state, journals=()), saved.revision)

                query = {'query_type': 'keyword', 'provider': 'openalex', 'expression': 'selection bias'}
                for fields in ({}, {'issns': []}, {'issns': [A, B]}):
                    receipt = await call(session, 'search', target=target, query=query | fields)
                    history = await settled_search(session, target, receipt['search_id'])
                    assert history['query']['issns'] == sorted(fields.get('issns', []))
                    assert history['reason'] == ('zero_matches' if fields.get('issns') else 'empty_scope')
                for aggregate in ({'result': 'count'}, {'result': 'group_by', 'group_by': 'publication_year'}):
                    result = await call(session, 'search', target=target, query=query | aggregate | {'issns': [A, B]})
                    assert result['matched_count'] == 0
                    assert result['query']['issns'] == sorted([A, B])

        asyncio.run(exercise())
        assert len(calls) == 3
        assert all(request.url.params['filter'].startswith(f'primary_location.source.issn:{A}|{B},')
                   for request in calls)


def test_fastmcp_startup_preserves_application_transport_log_privacy(tmp_path):
    import subprocess
    import sys

    config, _, _, _ = current_library(tmp_path)
    script = """
from pathlib import Path
import sys
import httpx
from allfold.logging_setup import configure_logging
from allfold.web.app import create_app
from allfold.web.electron_bridge import ElectronBridge

create_app(Path(sys.argv[1]), electron_bridge=ElectronBridge("fixture", "127.0.0.1:18767"),
           diagnostics_root=Path(sys.argv[1]).with_name("diagnostics"))
log = configure_logging("DEBUG")
with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200))) as client:
    client.get("https://fixture.example/works?search=synthetic-private-query")
log.error("project-log-still-active")
"""
    result = subprocess.run([sys.executable, '-c', script, str(config)], check=True,
                            text=True, capture_output=True, timeout=10)
    assert 'project-log-still-active' in result.stderr
    assert 'synthetic-private-query' not in result.stderr
