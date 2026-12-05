"""Loopback Access uses the same Login workflow as the desktop."""

import asyncio
from dataclasses import replace
import json
from uuid import UUID, uuid4

import pytest
from websockets.asyncio.client import connect

from allfold.config import AccessService, JournalConfig
from allfold.models import ExternalIds
from allfold.persistence.paper_models import PaperMetadata
from allfold.persistence.paper_repository import PaperRepository
from allfold.persistence.user_state import compare_write_user_state, read_user_state
from safety_config_helpers import A, B, current_library
from settings_api_helpers import form
from test_research_mcp import call, mcp_action, mcp_session, research_read, research_server


def no_provider(_request):
    raise AssertionError('Access does not call a Research Provider')


def test_prepare_access_without_repository_and_observe_the_same_workflow_from_http(tmp_path):
    config, _, _, direct = current_library(tmp_path, method='manual')
    carsi = AccessService.create('Web of Science')
    saved = read_user_state(config)
    compare_write_user_state(config, replace(saved.state, access_services=(direct, carsi)), saved.revision)

    with research_server(tmp_path, no_provider, config=config) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session, connect(
                access['url'].replace('http://', 'ws://').removesuffix('/mcp') + '/api/electron/ws',
                proxy=None,
            ) as native:
                await native.send(json.dumps({'token': 'isolated-bridge'}))
                assert json.loads(await native.recv())['type'] == 'ready'
                tools = {tool.name for tool in (await session.list_tools()).tools}
                assert len(tools) == 14 and 'research_prepare_access' in tools
                state = await research_read(session, 'access')
                assert state['supported'] and not state['active']
                assert [row['id'] for row in state['services']] == [direct.id, carsi.id]
                assert all(row['preparation']['status'] == 'Not prepared' for row in state['services'])
                assert not (tmp_path / 'workspace').exists()
                assert ui.post('/api/login/start', json={'csrf_token': 'wrong',
                    'service_ids': [direct.id]}).status_code == 403
                for selection in ([], ['svc_' + '0' * 32], [direct.id, 'svc_' + '0' * 32]):
                    refused = await session.call_tool('research_prepare_access', {'service_ids': selection})
                    assert refused.isError

                started = await call(session, 'prepare_access', service_ids=[direct.id, carsi.id])
                operation = json.loads(await asyncio.wait_for(native.recv(), 2))
                assert operation['action'] == 'prepare_service'
                assert operation['data']['service_id'] == carsi.id
                assert operation['data']['workflow_id'] == started['workflow_id']
                task = {key: operation[key] for key in ('id', 'action')}
                try:
                    await native.send(json.dumps(task | {'type': 'progress',
                        'data': {'waiting_for_user': True, 'page_id': 31}}))
                    async with asyncio.timeout(3):
                        while True:
                            state = await research_read(session, 'access')
                            waiting = state['services'][1]['preparation']
                            if waiting['waiting_for_user']:
                                break
                            await asyncio.sleep(.02)
                    assert waiting['page_id'] == 31 and waiting['task_id'] == operation['data']['task_id']
                    assert not waiting['resources_released']
                    assert ui.get('/api/login/state').json()['services'][1]['preparation'] == waiting
                    created = await call(session, 'create_workspace', name='Temporary study', repository_id=None)
                    removed = ui.post(f"/api/research/workspaces/{created['workspace']['id']}/remove",
                        json={'csrf_token': csrf, 'repository_id': created['repository_id']})
                    assert removed.status_code == 200
                    settings = ui.get('/api/ui/settings?accepted=true').json()
                    switched = ui.post('/settings/save', data=form(settings) | {'output_dir': 'different-repository'})
                    assert switched.json()['saved']
                    assert (await research_read(session, 'workspaces'))['repository_id'] is None
                    state = await research_read(session, 'access')
                    assert state['active'] and state['finished_at'] is None
                    assert state['services'][1]['preparation'] == waiting
                finally:
                    await native.send(json.dumps(task | {'type': 'result',
                        'data': {'outcome': 'Opened', 'target_page_id': 31, 'resource_closed': True}}))

                operation = json.loads(await asyncio.wait_for(native.recv(), 2))
                task = {key: operation[key] for key in ('id', 'action')}
                try:
                    assert operation['action'] == 'prepare_service'
                    data = operation['data']
                    assert data['service_id'] == direct.id and data['service_entry'] is None
                    assert data['access_url'] == direct.access_url
                    assert data['workflow_id'] == started['workflow_id']
                finally:
                    await native.send(json.dumps(task | {'type': 'result',
                        'data': {'outcome': 'Needs attention', 'reason': 'resource_not_found', 'resource_closed': True}}))
                async with asyncio.timeout(3):
                    while (state := await research_read(session, 'access'))['active']:
                        await asyncio.sleep(.02)
                assert state['finished_at'] and state['resources_released']
                assert state['services'][0]['preparation']['reason'] == 'resource_not_found'
                assert state['services'][1]['preparation']['status'] == 'Opened'
                assert state['services'][1]['preparation']['resources_released']
                assert state['services'] == ui.get('/api/login/state').json()['services']

        asyncio.run(exercise())


@pytest.mark.parametrize('path_changed', [False, True])
def test_prepare_access_with_an_unusable_repository(tmp_path, path_changed):
    config, _, _, direct = current_library(tmp_path, method='manual')
    unavailable = tmp_path / ('other-repository' if path_changed else 'workspace')
    unavailable.mkdir()
    unrelated = unavailable / 'independent.txt'
    unrelated.write_text('Fixture data')

    with research_server(tmp_path, no_provider, config=config) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')
        if path_changed:
            config.write_text(config.read_text().replace('output_dir: workspace', 'output_dir: other-repository'))

        async def exercise():
            async with mcp_session(access) as session, connect(
                access['url'].replace('http://', 'ws://').removesuffix('/mcp') + '/api/electron/ws',
                proxy=None,
            ) as native:
                await native.send(json.dumps({'token': 'isolated-bridge'}))
                assert json.loads(await native.recv())['type'] == 'ready'
                for desktop in (False, True):
                    if desktop:
                        response = ui.post('/api/login/start',
                            json={'csrf_token': csrf, 'service_ids': [direct.id]})
                        assert response.status_code == 200, response.text
                        started = response.json()
                    else:
                        started = await call(session, 'prepare_access', service_ids=[direct.id])
                    operation = json.loads(await asyncio.wait_for(native.recv(), 2))
                    try:
                        assert operation['action'] == 'prepare_service'
                        assert operation['data']['workflow_id'] == started['workflow_id']
                        assert operation['data']['access_url'] == direct.access_url
                    finally:
                        await native.send(json.dumps(dict(id=operation['id'], action=operation['action'],
                            type='result', data={'outcome': 'Opened', 'target_page_id': 31, 'resource_closed': True})))
                    async with asyncio.timeout(3):
                        while (state := await research_read(session, 'access'))['active']:
                            await asyncio.sleep(.02)
                    assert state['resources_released'] and state['services'][0]['preparation']['status'] == 'Opened'
                refused = await session.call_tool('research_create_workspace',
                    {'name': 'No unsafe initialization', 'repository_id': None})
                assert refused.isError

        asyncio.run(exercise())
    assert list(unavailable.iterdir()) == [unrelated]
    assert unrelated.read_text() == 'Fixture data'


def test_paper_access_uses_the_current_repository_and_actual_carriers(tmp_path):
    config, _, journal, direct = current_library(tmp_path, method='manual')
    saved = read_user_state(config)
    compare_write_user_state(config, replace(saved.state,
        journals=(journal, JournalConfig(name='Other journal', eissn=B))), saved.revision)

    with research_server(tmp_path, no_provider, config=config) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                created = await call(session, 'create_workspace', name='Access fixture', repository_id=None)
                workspace = UUID(created['workspace']['id'])
                with PaperRepository.open(tmp_path / 'workspace') as repository:
                    papers = [repository.admit_paper(workspace, direct_ids=ExternalIds(doi=f'10.5555/access-{index}'),
                        metadata=PaperMetadata(title='Fixture paper', journal_issns=issns)).paper
                        for index, issns in enumerate(((A,), (A, B), ('0028-0836',)), start=1)]
                for paper, assignment, service_ids in zip(papers, ('assigned', 'ambiguous', 'unassigned'),
                                                           ([direct.id], [direct.id], []), strict=True):
                    state = await research_read(session, 'access',
                        repository_id=created['repository_id'], paper_id=str(paper.id))
                    assert state['repository_id'] == created['repository_id']
                    assert state['paper'] == dict(id=str(paper.id), assignment=assignment,
                        service_id=direct.id if assignment == 'assigned' else None, service_ids=service_ids)
                    assert [row['id'] for row in state['services']] == service_ids
                for qualifier in ({}, {'repository_id': str(uuid4())}):
                    refused = await session.call_tool('research_read',
                        {'request': {'scope': 'access', 'paper_id': str(papers[0].id), **qualifier}})
                    assert refused.isError

        asyncio.run(exercise())
