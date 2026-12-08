"""Read and screening contracts through a disposable loopback Research session."""

import asyncio
from contextlib import closing
import sqlite3
from uuid import UUID, uuid4

import pytest

from allfold.config import ConfiguredSource, LibraryState
from allfold.models import ExternalIds
from allfold.persistence.paper_models import LiteratureRef, PaperMetadata, SearchCandidate
from allfold.persistence.paper_repository import PaperRepository
from allfold.persistence.user_state import compare_write_user_state, read_user_state
from allfold.source_identity import OpenAlexSource
from safety_config_helpers import monitor
from test_research_mcp import READ, call, mcp_action, mcp_session, research_read, research_server


def _stage(repository, workspace_id, count):
    search = repository.start_search(workspace_id, {'provider': 'openalex'})
    repository.save_search_batch(workspace_id, search, tuple(
        SearchCandidate(ExternalIds(doi=f'10.5555/read-{1000 + index}'),
                        PaperMetadata(title=f'Record {index}', abstract=f'Provider abstract {index}'))
        for index in range(count)), retrieved_count=count)
    repository.finish_search(workspace_id, search, matched_count=count)
    return str(search)


def test_research_read_reads_all_or_an_explicit_page_with_optional_abstracts(tmp_path):
    def respond(_request):
        pytest.fail('Reading saved results must be local')

    with research_server(tmp_path, respond) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                workspace = await call(session, 'create_workspace', name='Summary reads', repository_id=None)
                target = dict(repository_id=workspace['repository_id'], workspace_id=workspace['workspace']['id'])
                other = await call(session, 'create_workspace', name='Shared metadata', repository_id=target['repository_id'])
                with PaperRepository.open(tmp_path / 'workspace') as repository:
                    search_id = _stage(repository, UUID(target['workspace_id']), 107)
                    shared = repository.admit_paper(UUID(other['workspace']['id']), direct_ids=ExternalIds(doi='10.5555/read-1000'),
                        metadata=PaperMetadata(title='Shared correct title')).paper
                params = dict(target, search_id=search_id)
                for scope in ('current_results', 'new_records'):
                    full = await research_read(session, scope, **params)
                    assert full['next_offset'] is None and len(full['items']) == 107
                    assert all('abstract' not in item for item in full['items'])
                    bounded = await research_read(session, scope, **params, limit=102, fields=['abstract'])
                    assert bounded['next_offset'] == 102 and len(bounded['items']) == 102
                    assert bounded['items'][0]['paper_id'] == str(shared.id)
                    assert bounded['items'][0]['title'] == 'Shared correct title' and bounded['items'][0]['abstract'] is None
                    assert bounded['items'][1]['abstract'] == 'Provider abstract 1'
                    tail = await research_read(session, scope, **params, limit=None, offset=102, fields=['abstract'])
                    assert tail['next_offset'] is None and [item['abstract'] for item in tail['items']] == [
                        f'Provider abstract {index}' for index in range(102, 107)]
                staging = await research_read(session, 'staging', **target, limit=None, offset=105, fields=['abstract'])
                assert [item['abstract'] for item in staging['items']] == ['Provider abstract 1', None]
                assert staging['next_offset'] is None
                papers = await research_read(session, 'papers', repository_id=target['repository_id'],
                                             workspace_id=other['workspace']['id'], fields=['abstract'])
                assert papers['items'][0]['paper_id'] == str(shared.id) and papers['items'][0]['abstract'] is None
                result = ui.get(READ, params={'scope': 'current_results', **params, 'limit': '102', 'offset': '2',
                                            'fields': 'abstract'})
                assert result.status_code == 200, result.text
                assert len(result.json()['items']) == 102 and result.json()['next_offset'] == 104

                admitted, last = (await research_read(session, 'current_results', **params, offset=105))['items']
                with PaperRepository.open(tmp_path / 'workspace') as repository:
                    owner = UUID(target['workspace_id'])
                    selected, = repository.select_batch(owner, (LiteratureRef(staging_id=UUID(admitted['staging_id'])),))
                    assert selected.status == 'selected'
                    assert repository.remove_membership(owner, selected.paper_id)
                    repository.delete_unreferenced_paper(selected.paper_id)
                excluded = await call(session, 'screen', target=target, request={
                    'action': 'exclude', 'records': [{'staging_id': last['staging_id']}],
                })
                await call(session, 'screen', target=target, request={'action': 'reset_staging'})
                for scope in ('current_results', 'new_records'):
                    followup = await research_read(session, scope, **params, limit=1, fields=['abstract'])
                    assert followup['next_offset'] == 1
                    unavailable, = followup['items']
                    final = await research_read(session, scope, **params, offset=followup['next_offset'], fields=['abstract'])
                    excluded_row, = final['items']
                    assert unavailable['state'] == 'unavailable' and unavailable['abstract'] is None
                    assert unavailable['paper_id'] is None and unavailable['staging_id'] is None
                    assert excluded_row['exclusion_id'] == excluded['items'][0]['exclusion_id']
                    assert excluded_row['state'] == 'excluded' and excluded_row['abstract'] is None
                    assert followup['search']['retrieved_count'] == followup['search']['new_count'] == 107
                    assert final['next_offset'] is None

        asyncio.run(exercise())


def test_screening_preserves_every_explicit_item_beyond_one_hundred(tmp_path):
    with research_server(tmp_path, lambda _: pytest.fail('The fixtures have complete local bibliography')) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                first = await call(session, 'create_workspace', name='Shared origin', repository_id=None)
                second = await call(session, 'create_workspace', name='Large batch', repository_id=first['repository_id'])
                target = dict(repository_id=second['repository_id'], workspace_id=second['workspace']['id'])
                with PaperRepository.open(tmp_path / 'workspace') as repository:
                    origin = UUID(first['workspace']['id'])
                    papers = [repository.admit_paper(origin, direct_ids=ExternalIds(wos=f'WOS:{1000 + index}'),
                        metadata=PaperMetadata(title=f'Paper {index}', abstract=f'Existing abstract {index}')).paper
                        for index in range(106)]
                refs = [{'paper_id': str(paper.id)} for paper in papers]
                selected = await call(session, 'screen', target=target, request={'action': 'select', 'records': refs})
                assert [item['status'] for item in selected['items']] == ['selected'] * 106
                assert [item['paper_id'] for item in selected['items']] == [ref['paper_id'] for ref in refs]

                page = await research_read(session, 'papers', **target, limit=104, fields=['abstract'])
                assert len(page['items']) == 104 and page['next_offset'] == 104
                tail = await research_read(session, 'papers', **target, offset=104, fields=['abstract'])
                assert [item['abstract'] for item in tail['items']] == ['Existing abstract 1', 'Existing abstract 0']
                library = await research_read(session, 'library_papers', repository_id=target['repository_id'], offset=104)
                assert len(library['items']) == 2 and library['next_offset'] is None

                excluded = await call(session, 'screen', target=target, request={'action': 'exclude', 'records': refs})
                assert [item['status'] for item in excluded['items']] == ['excluded'] * 106
                stored = await research_read(session, 'exclusions', **target, limit=101)
                assert len(stored['items']) == 101 and stored['next_offset'] == 101
                remaining = await research_read(session, 'exclusions', **target, offset=101)
                assert len(remaining['items']) == 5 and remaining['next_offset'] is None
                exclusion_ids = [item['exclusion_id'] for item in excluded['items']]
                undone = await call(session, 'screen', target=target,
                                    request={'action': 'undo_exclusion', 'exclusion_ids': exclusion_ids})
                assert [item['removed'] for item in undone['items']] == [True] * 106
                assert (await research_read(session, 'papers', **target))['items'] == []
                assert len((await research_read(session, 'library_papers', repository_id=target['repository_id']))['items']) == 106

        asyncio.run(exercise())


def test_read_limit_and_offset_use_sqlite_integer_bounds_and_allow_unbounded_configured_sources(tmp_path):
    config = monitor(tmp_path)
    saved = read_user_state(config, allow_missing=True)
    sources = tuple(ConfiguredSource(identity=OpenAlexSource(source_id=f'S{1000 + index}'), name=f'Fixture {index:03}')
                    for index in range(109))
    compare_write_user_state(config, LibraryState(sources=sources), saved.revision)

    with research_server(tmp_path, lambda _: pytest.fail('Configured sources and workspaces are local'),
                         followed=False) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                configured = await research_read(session, 'configured_sources')
                assert len(configured['items']) == 109 and configured['next_offset'] is None
                end = await research_read(session, 'configured_sources', offset=106, limit=None)
                assert [item['name'] for item in end['items']] == ['Fixture 106', 'Fixture 107', 'Fixture 108']
                assert end['next_offset'] is None

                workspace = await call(session, 'create_workspace', name='First', repository_id=None)
                maximum = 2**63 - 1
                with PaperRepository.open(tmp_path / 'workspace') as repository:
                    for index in range(43):
                        saved = repository.create_workspace(f'Fixture workspace {index}')
                    repository.remove_workspace(saved.id)
                page = await research_read(session, 'workspaces', limit=maximum, offset=1)
                assert len(page['items']) == 42 and page['next_offset'] is None
                exhausted = await research_read(session, 'workspaces', limit=maximum, offset=maximum)
                assert exhausted['items'] == [] and exhausted['next_offset'] is None
                for params in ({'limit': False}, {'limit': '2'}, {'limit': 0}, {'limit': 1.5},
                               {'offset': -1}, {'offset': maximum + 1}, {'limit': maximum + 1}):
                    refused = await session.call_tool('research_read', {'request': dict(scope='workspaces', **params)})
                    assert refused.isError, params

                rendered = ui.get(READ, params={'scope': 'workspaces', 'repository_id': workspace['repository_id'],
                                               'limit': str(maximum), 'offset': str(maximum)})
                assert rendered.status_code == 200 and rendered.json()['items'] == []
                assert ui.get(READ, params={'scope': 'workspaces', 'limit': '1.5'}).status_code == 422

        asyncio.run(exercise())


def test_materials_and_search_history_support_offsets_without_a_limit(tmp_path):
    with research_server(tmp_path, lambda _: pytest.fail('Materials and history are local')) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                workspace = await call(session, 'create_workspace', name='Saved originals', repository_id=None)
                fields = dict(repository_id=workspace['repository_id'], workspace_id=workspace['workspace']['id'])
                with PaperRepository.open(tmp_path / 'workspace') as repository:
                    owner = UUID(fields['workspace_id'])
                    paper = repository.admit_paper(owner, direct_ids=ExternalIds(doi='10.5555/library'),
                                                   metadata=PaperMetadata(title='Saved originals')).paper
                    searches = []
                    for index in range(104):
                        search = repository.start_search(owner, {'provider': 'openalex', 'expression': f'Topic {index}'})
                        repository.finish_search(owner, search, matched_count=0)
                        searches.append(str(search))
                # Fixture originals deliberately have no current availability.
                with closing(sqlite3.connect(tmp_path / 'workspace' / 'papers.sqlite')) as database, database:
                    database.executemany("""INSERT INTO paper_material
                        (suffix, paper_id, relative_path, acquired_at, available, file_device, file_inode, is_pdf)
                        VALUES (?, ?, ?, '2026-12-04T01:00:00+00:00', 0, '0', '0', 0)""",
                        [(suffix, str(paper.id), f'Documents/{paper.id}/{suffix}/original-{uuid4().hex}.zip')
                         for suffix in (f'supplement-{index}' for index in range(1, 107))])
                params = dict(repository_id=fields['repository_id'], paper_id=str(paper.id))
                holdings = await research_read(session, 'paper', **params, limit=101)
                assert holdings['paper']['materials']['next_offset'] == 101
                full = await research_read(session, 'paper', **params)
                assert len(full['paper']['materials']['items']) == 106
                assert full['paper']['materials']['next_offset'] is None
                tail = await research_read(session, 'paper', **params, offset=101)
                assert [item['material_id'] for item in tail['paper']['materials']['items']] == [
                    f'{paper.id}-supplement-{index}' for index in range(102, 107)]
                assert not any(item['available'] for item in tail['paper']['materials']['items'])
                history = await research_read(session, 'search_history', **fields, limit=103)
                assert [row['id'] for row in history['items']] == list(reversed(searches[1:]))
                assert history['next_offset'] == 103
                final = await research_read(session, 'search_history', **fields, offset=103)
                assert [row['id'] for row in final['items']] == searches[:1] and final['next_offset'] is None

        asyncio.run(exercise())
