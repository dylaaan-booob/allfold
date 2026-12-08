"""Real loopback MCP and HTTP against a disposable Allfold and controlled Provider."""

import asyncio
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time

import httpx
import pymupdf
import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from allfold.application.provider_lookup import provider_client
from allfold.web.app import create_app
from allfold.web.electron_bridge import ElectronBridge
from safety_config_helpers import A, current_library, monitor

READ = '/api/research/workspaces/views/read'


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
def research_server(tmp_path, handler, *, provider="openalex", followed=True, transport_factory=httpx.MockTransport,
                    config=None, native=None):
    if config is None:
        config = current_library(tmp_path)[0] if followed else monitor(tmp_path)
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        authority = f'127.0.0.1:{listener.getsockname()[1]}'
        app = create_app(config, electron_bridge=native or ElectronBridge('isolated-bridge', authority),
                         ui_authority=authority, diagnostics_root=tmp_path / 'diagnostics')

        def factory(requested, **kwargs):
            assert requested in ((provider,) if isinstance(provider, str) else provider)
            if requested == 'openalex':
                kwargs['api_key'] = 'isolated-openalex'
            return provider_client(requested, **(kwargs | {'interval': 0, 'transport': transport_factory(handler)}))

        app.state.workspace_tasks.factory.client_factory = factory
        if native is not None:
            app.state.body_downloads.http_options = {'transport': transport_factory(handler)}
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


def test_mcp_search_select_import_process_and_reuse_shared_material(tmp_path):
    record = work(44)
    requests = []

    def openalex(request):
        requests.append(request.url)
        if request.url.path == '/works/W44':
            return httpx.Response(200, json=record)
        assert request.url.path == '/works'
        return httpx.Response(200, json={'meta': {'count': 1}, 'results': [record]})

    with research_server(tmp_path, openalex) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                created = await call(session, 'create_workspace', name='Materials test', repository_id=None)
                workspace = dict(repository_id=created['repository_id'], workspace_id=created['workspace']['id'])
                search = await call(session, 'search', target=workspace,
                                    query=dict(query_type='keyword', provider='openalex', expression='fixture'))
                search_id = search['search_id']
                assert (await settled_search(session, workspace, search_id))['new_count'] == 1
                staged, = (await research_read(session, 'new_records', **workspace, search_id=search_id))['items']
                selected = await call(session, 'screen', target=workspace, request=dict(action='select',
                    records=[{'staging_id': staged['staging_id']}]))
                paper, = selected['items']
                assert paper['status'] == 'selected'
                target = dict(repository_id=created['repository_id'], paper_id=paper['paper_id'])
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
                        body_material = material
                        result = await call(session, 'locate_material', target=target, material_id=material['material_id'],
                                            representation='processed', result_id=material['processing']['result_id'])
                        assert 'Shared PDF document' in Path(result['path']).read_text()
                        assert Path(result['pages_path']).is_file()
                        assert Path(result['directory'], 'assets').is_dir()
                        processed = result
                assert len(data['paper']['materials']['items']) == 2

                second = await call(session, 'create_workspace', name='Reuse the same Paper',
                                    repository_id=target['repository_id'])
                other = dict(repository_id=target['repository_id'], workspace_id=second['workspace']['id'])
                shared, = (await research_read(session, 'library_papers', repository_id=target['repository_id']))['items']
                selected = await call(session, 'screen', target=other, request=dict(action='select',
                    records=[{'paper_id': shared['paper_id']}]))
                assert selected['items'][0]['paper_id'] == target['paper_id']
                removed = await asyncio.to_thread(ui.post, f"/api/research/workspaces/{workspace['workspace_id']}/remove",
                    json={'repository_id': target['repository_id'], 'csrf_token': csrf})
                assert removed.status_code == 200, removed.text
                before_reuse = list(requests)
                existing = await call(session, 'acquire_material', target=target,
                                      request=dict(kind='body', operation='download'))
                assert existing['outcome'] == 'existing' and existing['material_id'] == body_material['material_id']
                reused = await call(session, 'locate_material', target=target, material_id=existing['material_id'],
                                    representation='processed', result_id=body_material['processing']['result_id'])
                assert reused == processed
                members = (await research_read(session, 'paper', **target))['paper']['workspaces']
                assert {item['id'] for item in members} == {workspace['workspace_id'], other['workspace_id']}
                assert requests == before_reuse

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


@pytest.mark.parametrize('remove_during', ['request', 'error_cleanup', 'close_error'])
def test_remove_stops_only_the_target_short_search_and_releases_its_transport(tmp_path, remove_during):
    from test_provider_retrieval_limits import _issn

    entered = {name: threading.Event() for name in ('target', 'other')}
    closed = {name: threading.Event() for name in entered}
    release = threading.Event()
    calls = []

    class TrackingTransport(httpx.MockTransport):
        def handle_request(self, request):
            self.expression = request.url.params['search']
            return super().handle_request(request)

        def close(self):
            target = self.expression == 'target'
            if target and remove_during != 'request':
                entered['target'].set()
                assert release.wait(6)
            super().close()
            closed[self.expression].set()
            if target and remove_during == 'close_error':
                raise OSError('Controlled Provider close error')

    def openalex(request):
        expression = request.url.params['search']
        calls.append(expression)
        if expression == 'target' and remove_during != 'request':
            return httpx.Response(403)
        if not entered[expression].is_set():
            entered[expression].set()
            assert release.wait(6)
        return httpx.Response(200, json={'meta': {'count': 1}})

    with research_server(tmp_path, openalex, transport_factory=TrackingTransport) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                first = await call(session, 'create_workspace', name='Target', repository_id=None)
                repository_id = first['repository_id']
                second = await call(session, 'create_workspace', name='Other', repository_id=repository_id)
                first_query = dict(query_type='keyword', provider='openalex', result='count', expression='target',
                                   issns=[_issn(9900000 + index) for index in range(101)])
                jobs = [asyncio.create_task(call(session, 'search', target={
                    'repository_id': repository_id, 'workspace_id': row['workspace']['id'],
                }, query=query)) for row, query in ((first, first_query),
                    (second, first_query | {'expression': 'other', 'issns': [A]}))]
                try:
                    for event in entered.values():
                        assert await asyncio.to_thread(event.wait, 3)
                    response = await asyncio.to_thread(ui.post,
                        f"/api/research/workspaces/{first['workspace']['id']}/remove",
                        json={'repository_id': repository_id, 'csrf_token': csrf})
                    assert response.status_code == 200, response.text
                    assert not closed['target'].is_set()
                finally:
                    release.set()
                    cancelled, unaffected = await asyncio.gather(*jobs)
                assert cancelled['reason'] == 'cancelled' and cancelled['matched_count'] is None
                assert unaffected['reason'] == 'exhausted' and unaffected['matched_count'] == 1
                for event in closed.values():
                    assert event.is_set()
                for row in (first, second):
                    history = await research_read(session, 'search_history', repository_id=repository_id,
                                                  workspace_id=row['workspace']['id'])
                    assert history['items'] == []

        asyncio.run(exercise())
    assert sorted(calls) == ['other', 'target']


def test_reset_clears_only_its_relation_facts_and_preserves_history(tmp_path):
    entered, release, closed = threading.Event(), threading.Event(), threading.Event()

    class TrackingTransport(httpx.MockTransport):
        late = False

        def handle_request(self, request):
            self.late = '/W19' in request.url.path
            return super().handle_request(request)

        def close(self):
            super().close()
            if self.late:
                closed.set()

    def openalex(request):
        seed = request.url.path.split('/')[2]
        if request.url.path.endswith('/references'):
            if seed == 'W19':
                entered.set()
                assert release.wait(6)
            return httpx.Response(200, json={'references': [{'raw_reference_string': f'Reference from {seed}'}]})
        return httpx.Response(200, json={'id': f'https://openalex.org/{seed}'})

    with research_server(tmp_path, openalex, transport_factory=TrackingTransport) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                async def workspace(name, repository_id=None):
                    created = await call(session, 'create_workspace', name=name, repository_id=repository_id)
                    return dict(repository_id=created['repository_id'], workspace_id=created['workspace']['id'])

                async def references(target, seed):
                    started = await call(session, 'search', target=target, query=dict(query_type='citation',
                        provider='openalex', namespace='openalex', identifier=seed, direction='raw_references'))
                    return started['search_id']

                target = await workspace('Reset target')
                other = await workspace('Other', target['repository_id'])
                earlier = await references(target, 'W12')
                retained = await references(other, 'W15')
                before = await settled_search(session, target, earlier)
                await settled_search(session, other, retained)
                assert before['relation_count'] == 1

                for action in ('remove', 'restore'):
                    response = await asyncio.to_thread(ui.post, f"/api/research/workspaces/{target['workspace_id']}/{action}",
                        json={'repository_id': target['repository_id'], 'csrf_token': csrf})
                    assert response.status_code == 200, response.text
                facts = await research_read(session, 'relation_facts', **target, search_id=earlier)
                assert facts['available'] and facts['items'][0]['raw_reference_string'] == 'Reference from W12'

                late = await references(target, 'W19')
                try:
                    assert await asyncio.to_thread(entered.wait, 3)
                    await call(session, 'screen', target=target, request={'action': 'reset_staging'})
                finally:
                    release.set()
                assert await asyncio.to_thread(closed.wait, 3)
                facts = await research_read(session, 'relation_facts', **target, search_id=earlier)
                assert facts['search'] == before
                assert not facts['available'] and facts['items'] == []
                stopped = await research_read(session, 'relation_facts', **target, search_id=late)
                assert not stopped['available'] and stopped['search']['reason'] == 'staging_reset'
                unaffected = await research_read(session, 'relation_facts', **other, search_id=retained)
                assert unaffected['available'] and unaffected['items'][0]['raw_reference_string'] == 'Reference from W15'

        asyncio.run(exercise())


def test_mcp_authorization_survives_restart_and_respects_renderer_and_peer_authority(tmp_path):
    from io import BytesIO
    from zipfile import ZipFile

    def fail_if_called(_):
        pytest.fail('MCP access changes cannot contact a Provider')

    def bearer(token):
        return {'Authorization': 'Bearer ' + token}

    def connects(ui, token):
        async def exercise():
            async with mcp_session({'url': str(ui.base_url.join('/mcp')), 'token': token}) as session:
                assert (await session.list_tools()).tools
        asyncio.run(exercise())

    with research_server(tmp_path, fail_if_called) as (ui, csrf):
        assert ui.post('/mcp').status_code == 404
        assert ui.post('/api/ui/mcp/access', json={'action': 'enable', 'csrf_token': 'wrong'}).status_code == 403
        assert ui.post('/api/ui/mcp/access', headers={'Origin': 'https://foreign.example'},
                       json={'action': 'enable', 'csrf_token': csrf}).status_code == 403
        old = mcp_action(ui, csrf, 'enable')['token']
        assert mcp_action(ui, csrf, 'enable')['token'] == old
        assert old not in (tmp_path / 'monitor.yaml').read_text()
        assert old not in ui.get('/api/ui/settings').text
        archive = ui.post('/api/diagnostics/export', json={'csrf_token': csrf})
        assert archive.status_code == 200
        with ZipFile(BytesIO(archive.content)) as bundle:
            assert all(old.encode() not in bundle.read(name) for name in bundle.namelist())
        assert ui.post('/mcp', headers={**bearer(old), 'Origin': 'https://foreign.example'}).status_code == 403
        assert ui.post('/mcp', headers={**bearer(old), 'Host': 'foreign.example'}).status_code in {400, 403}
        assert ui.post('/mcp', headers=bearer(csrf)).status_code == 401
        connects(ui, old)

    with research_server(tmp_path, fail_if_called) as (ui, csrf):
        assert mcp_action(ui, csrf, 'reveal')['token'] == old
        connects(ui, old)
        replacement = mcp_action(ui, csrf, 'rotate')['token']
        assert old != replacement
        assert ui.get('/mcp', headers=bearer(old)).status_code == 401
        connects(ui, replacement)

    with research_server(tmp_path, fail_if_called) as (ui, csrf):
        assert ui.get('/mcp', headers=bearer(old)).status_code == 401
        connects(ui, replacement)
        mcp_action(ui, csrf, 'disable')
        assert ui.get('/mcp', headers=bearer(replacement)).status_code == 404

    with research_server(tmp_path, fail_if_called) as (ui, csrf):
        assert ui.get('/mcp', headers=bearer(replacement)).status_code == 404
        new_token = mcp_action(ui, csrf, 'enable')['token']
        assert new_token not in {old, replacement}
        connects(ui, new_token)


@pytest.mark.parametrize('damage', ['mode', 'malformed', 'symlink', 'hardlink', 'missing'])
def test_mcp_unsafe_authorization_fails_closed_at_admission_and_restart(tmp_path, damage):
    import os

    def no_requests(_):
        pytest.fail('Authorization may not contact a Provider')

    with research_server(tmp_path, no_requests) as (ui, csrf):
        token = mcp_action(ui, csrf, 'enable')['token']
        path = tmp_path / 'monitor.yaml.mcp-secrets.json'
        assert path.stat().st_mode & 0o777 == 0o600
        if damage == 'mode':
            path.chmod(0o644)
        elif damage == 'malformed':
            path.write_text('not a valid authorization')
        elif damage == 'missing':
            path.unlink()
        elif damage == 'symlink':
            target = path.with_name('isolated-secret-target')
            path.rename(target)
            path.symlink_to(target)
        else:
            os.link(path, path.with_name('isolated-secret-link'))
        assert ui.post('/mcp', headers={'Authorization': f'Bearer {token}'}).status_code == 404

    with research_server(tmp_path, no_requests) as (ui, csrf):
        assert ui.post('/mcp', headers={'Authorization': f'Bearer {token}'}).status_code == 404
        status = mcp_action(ui, csrf, 'status')
        assert not status['enabled'] and 'token' not in status
        if damage != 'missing':
            assert status['error']
            response = ui.post('/api/ui/mcp/access', json={'action': 'enable', 'csrf_token': csrf})
            assert response.status_code == 409
            assert token not in response.text


def test_mcp_authorization_does_not_report_a_failed_save_as_revocation(tmp_path, monkeypatch):
    import os

    with research_server(tmp_path, lambda _: pytest.fail('Unexpected Provider request')) as (ui, csrf):
        token = mcp_action(ui, csrf, 'enable')['token']
        real_replace = os.replace

        def fail_authorization_write(src, dst, **kwargs):
            if Path(dst).name == 'monitor.yaml.mcp-secrets.json':
                raise PermissionError('Fixture blocks the atomic authorization write')
            real_replace(src, dst, **kwargs)

        with monkeypatch.context() as fixture:
            fixture.setattr(os, 'replace', fail_authorization_write)
            for action in ('rotate', 'disable'):
                response = ui.post('/api/ui/mcp/access', json={'action': action, 'csrf_token': csrf})
                assert response.status_code == 409
                assert token not in response.text
                assert mcp_action(ui, csrf, 'reveal')['token'] == token

    with research_server(tmp_path, lambda _: pytest.fail('Unexpected Provider request')) as (ui, csrf):
        assert mcp_action(ui, csrf, 'reveal')['token'] == token


@pytest.mark.skipif(sys.platform != 'darwin', reason='macOS ACLs can grant access alongside mode 0600')
@pytest.mark.parametrize('action', ['enable', 'rotate', 'read'])
def test_mcp_authorization_rejects_added_or_inherited_macos_acl(tmp_path, action):
    with research_server(tmp_path, lambda _: pytest.fail('Unexpected Provider request')) as (ui, csrf):
        path = tmp_path / 'monitor.yaml.mcp-secrets.json'
        token = None if action == 'enable' else mcp_action(ui, csrf, 'enable')['token']
        if action == 'read':
            subprocess.run(['/bin/chmod', '+a', 'everyone allow read', path], check=True)
            assert path.stat().st_mode & 0o777 == 0o600
            assert ui.post('/mcp', headers={'Authorization': f'Bearer {token}'}).status_code == 404
            assert not mcp_action(ui, csrf, 'status')['enabled']
        else:
            subprocess.run(['/bin/chmod', '+a', 'everyone allow read,file_inherit,only_inherit', tmp_path], check=True)
            response = ui.post('/api/ui/mcp/access', json={'action': action, 'csrf_token': csrf})
            assert response.status_code == 409
            assert 'token' not in response.json()
            if action == 'enable':
                assert not path.exists()
            else:
                assert mcp_action(ui, csrf, 'reveal')['token'] == token
            assert not list(tmp_path.glob('.monitor.yaml.mcp-secrets.json.*.tmp'))
    if action == 'read':
        with research_server(tmp_path, lambda _: pytest.fail('Unexpected Provider request')) as (ui, csrf):
            assert ui.post('/mcp', headers={'Authorization': f'Bearer {token}'}).status_code == 404
            assert not mcp_action(ui, csrf, 'status')['enabled']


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


def test_paper_read_follows_body_evidence_through_cancellation_release_and_retry(tmp_path):
    from concurrent.futures import Future
    from datetime import datetime, timezone
    from electron_test_helpers import PendingBridge
    from library_application_helpers import create_paper
    from library_helpers import seed_paper
    from allfold.models import ExternalIds
    from allfold.pdf_facts import crossref_discovery_facts
    from allfold.persistence.paper_models import PaperMetadata
    from allfold.persistence.paper_repository import PaperRepository

    def facts(doi, candidates):
        return crossref_discovery_facts({'DOI': doi, 'link': [
            {'URL': f'https://repository.example/{name}.pdf', 'content-type': 'application/pdf'}
            for name in candidates]}, datetime.now(timezone.utc))

    fallback = facts('10.5555/decision', ('first', 'next'))
    config, workspace, paper = create_paper(tmp_path, abstract='Saved Abstract', discovery_facts=(fallback,))
    with PaperRepository.open(workspace) as repository:
        doi = '10.5555/other'
        other = seed_paper(repository, direct_ids=ExternalIds(doi=doi), metadata=PaperMetadata(
            title='Other Paper', publication_type='journal', abstract='Synthetic',
            discovery_facts=(facts(doi, ('one', 'two', 'three')),)))

    class Native(PendingBridge):
        def execute(self, action, data, progress=None, **kwargs):
            if data.get('paper_id') == str(other.id):
                future = Future()
                future.set_result(dict(kind='failed', diagnostic_code='not-found'))
                return future
            return super().execute(action, data, progress, **kwargs)

    native = Native()
    recovery = [{'recovery_action': 'pdf_get', 'count': 1, 'outcome': 'exhausted',
        'first': {'stage': 'download', 'url': 'https://example.org/first?signature=PRIVATE', 'status': 503},
        'last': {'stage': 'download', 'status': 503, 'error': 'PRIVATE'}}]
    with research_server(tmp_path, lambda _: httpx.Response(404), config=config, native=native) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')
        target = dict(repository_id=str(paper.repository_id), paper_id=str(paper.id))
        acquire = dict(kind='body', operation='download')
        async def exercise():
            async with mcp_session(access) as session:
                async def task(paper_id=target['paper_id']):
                    payload = await research_read(session, 'paper', **(target | {'paper_id': paper_id}))
                    return payload['paper']['materials']['tasks'][0]

                async def released(paper_id=target['paper_id']):
                    deadline = time.monotonic() + 5
                    while True:
                        current = await task(paper_id)
                        if current.get('release_state') == 'released':
                            return current
                        assert time.monotonic() < deadline, current
                        await asyncio.sleep(.01)

                try:
                    receipt = await call(session, 'acquire_material', target=target, request=acquire)
                    assert receipt['outcome'] == 'accepted'
                    assert await asyncio.to_thread(native.dispatched.wait, 3)
                    first = await task()
                    assert first['task_id'] == receipt['task_id'] and first['attempt'] == receipt['attempt']
                    assert first['release_state'] == 'pending'
                    assert [(item['pdf_attempt'], item['pdf_reason']) for item in first['source_observations']] == [(1, 'attempt-started')]
                    native.dispatched.clear()
                    native.future.set_result(dict(kind='failed', diagnostic_code='access-blocked', recovery=recovery))
                    assert await asyncio.to_thread(native.dispatched.wait, 3)
                    active = await task()
                    assert active['terminal_status'] is None and active['terminal_reason'] is None
                    assert any(item['pdf_reason'] == 'access-blocked' and item['pdf_attempt'] == 1 and item['subsequent_attempted']
                               for item in active['source_observations'])
                    summary, = active['recovery']
                    assert summary['recovery_action'] == 'pdf_get' and summary['outcome'] == 'exhausted'
                    assert summary['last']['status'] == 503
                    assert 'PRIVATE' not in str(active) and 'https://' not in str(active)
                    other_target = target | {'paper_id': str(other.id)}
                    assert (await call(session, 'acquire_material', target=other_target, request=acquire))['outcome'] == 'accepted'
                    other_result = await released(str(other.id))
                    assert other_result['terminal_status'] == 'failed'
                    assert other_result['terminal_reason'] == 'no-pdf-candidates'
                    assert other_result['reason'] == 'not-found'
                    assert any(item['pdf_attempt'] == 3 and item['pdf_reason'] == 'not-found'
                               for item in other_result['source_observations'])
                    assert active == await task()
                    exported = await asyncio.to_thread(ui.post, '/api/diagnostics/export', json={'csrf_token': csrf})
                    from io import BytesIO
                    from zipfile import ZipFile
                    with ZipFile(BytesIO(exported.content)) as archive:
                        assert receipt['task_id'] in archive.read('events.jsonl').decode()
                    cancelled = await asyncio.to_thread(ui.post, f"/api/papers/{paper.id}/tasks/cancel", json={
                        'csrf_token': csrf, 'repository_id': target['repository_id'],
                        'task_id': receipt['task_id'], 'attempt': receipt['attempt']})
                    assert cancelled.json() == {'accepted': True}
                    stopping = await task()
                    assert stopping['status'] == 'cancelling' and stopping['release_state'] == 'pending'
                    assert stopping['terminal_status'] is None
                    native.future.set_result(dict(kind='cancelled', diagnostic_code='access-blocked'))
                    terminal = await released()
                    assert terminal['terminal_status'] == 'cancelled' and terminal['terminal_reason'] == 'cancelled'
                    assert terminal['release_state'] == 'released'
                    assert any(item['pdf_attempt'] == 1 and item['subsequent_attempted']
                               for item in terminal['source_observations'])
                    native.dispatched.clear()
                    retried = await call(session, 'acquire_material', target=target, request=acquire)
                    assert retried['attempt'] == receipt['attempt'] + 1 and retried['task_id'] != receipt['task_id']
                    assert await asyncio.to_thread(native.dispatched.wait, 3)
                    current = await task()
                    assert [(item['pdf_attempt'], item['pdf_reason']) for item in current['source_observations']] == [(1, 'attempt-started')]
                    assert current['recovery'] == []
                    assert current['terminal_status'] is None and current['release_state'] == 'pending'
                    native.future.set_result(dict(kind='cancelled'))
                    assert (await released())['terminal_status'] == 'cancelled'
                    native.connected = False
                    plan = await asyncio.to_thread(ui.get, '/api/ui/settings/reset-preview?scope=logs')
                    reset = await asyncio.to_thread(ui.post, '/settings/logs-reset', data={
                        'csrf_token': csrf, 'reset_token': plan.json()['reset_token']})
                    assert reset.status_code == 200 and reset.json()['reset_success']
                    cleared = await task()
                    assert cleared['source_observations'] is None and cleared['recovery'] is None
                    assert cleared['terminal_status'] == 'cancelled' and cleared['release_state'] == 'released'
                    cleared_other = await task(str(other.id))
                    assert cleared_other['terminal_reason'] == 'no-pdf-candidates'
                    assert cleared_other['source_observations'] is None
                finally:
                    if native.future is not None and not native.future.done():
                        native.future.set_result(dict(kind='cancelled'))

        asyncio.run(exercise())
