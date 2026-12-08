"""Evidence Availability through Research MCP and the desktop Paper snapshot."""

import asyncio
from pathlib import Path
from uuid import UUID

import httpx
import pytest

from library_application_helpers import create_paper
from test_formal_body_handoff import pdf_with_text
from test_research_mcp import A, call, mcp_action, mcp_session, research_read, research_server, settled_search, work
from test_research_mcp_supplements import import_supplement, wait_for_supplement


def evidence(item):
    return item['body_status'], item['processed_available'], item['note_available']


def test_four_read_lists_report_the_same_saved_paper_evidence(tmp_path):
    known, unmatched = work(244), work(245)

    def provider(request):
        if request.url.path == '/works':
            return httpx.Response(200, json={'meta': {'count': 2}, 'results': [known, unmatched]})
        return httpx.Response(404)

    with research_server(tmp_path, provider, provider=('openalex', 'crossref', 'pubmed', 'europe_pmc')) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def search(session, target):
            launched = await call(session, 'search', target=target, query=dict(
                query_type='keyword', provider='openalex', expression='fixture'))
            search_id = launched['search_id']
            assert (await settled_search(session, target, search_id))['reason'] == 'exhausted'
            return search_id

        async def exercise():
            async with mcp_session(access) as session:
                created = await call(session, 'create_workspace', name='Screening', repository_id=None)
                repository_id = created['repository_id']
                screening = dict(repository_id=repository_id, workspace_id=created['workspace']['id'])
                search_id = await search(session, screening)
                created = await call(session, 'create_workspace', name='Evidence review', repository_id=repository_id)
                review = dict(repository_id=repository_id, workspace_id=created['workspace']['id'])
                await search(session, review)
                staged = (await research_read(session, 'staging', **review))['items']
                selection = next(row for row in staged if row['title'] == known['title'])
                result = await call(session, 'screen', target=review, request=dict(action='select', records=[
                    {'staging_id': selection['staging_id']},
                ]))
                target = dict(repository_id=repository_id, paper_id=result['items'][0]['paper_id'])

                async def assert_saved(expected):
                    for scope, query in [('papers', review), ('library_papers', dict(repository_id=repository_id)),
                                         ('staging', screening), ('current_results', dict(screening, search_id=search_id)),
                                         ('new_records', dict(screening, search_id=search_id))]:
                        page = await research_read(session, scope, **query)
                        shared, = (row for row in page['items'] if row['title'] == known['title'])
                        assert shared['paper_id'] == target['paper_id'] and evidence(shared) == expected
                        assert 'abstract' not in shared and 'Shared Note text' not in str(page)
                        if scope in ('staging', 'current_results', 'new_records'):
                            candidate, = (row for row in page['items'] if row['title'] == unmatched['title'])
                            assert candidate['paper_id'] is None and evidence(candidate) == (None, None, None)

                await assert_saved(('not_acquired', False, False))
                candidates = (await research_read(session, 'staging', **screening))['items']
                shared, = (row for row in candidates if row['paper_id'] == target['paper_id'])
                detail = await research_read(session, 'paper', **screening, staging_id=shared['staging_id'])
                assert detail['paper']['materials']['items'] == []
                saved = await call(session, 'save_note', target=target, update=dict(revision=0, markdown='Shared Note text'))
                assert saved['outcome'] == 'saved'
                await assert_saved(('not_acquired', False, True))

                catalogue = await asyncio.to_thread(ui.get, '/api/ui/workspace')
                desktop, = catalogue.json()['papers']
                assert evidence(desktop) == ('not_acquired', False, True)
                source = dict(repository_id=repository_id, source_key=f'issn:{A}')
                default, = (await research_read(session, 'library_papers', **source))['items']
                assert evidence(default) == ('not_acquired', False, True) and 'abstract' not in default
                library = await research_read(session, 'library_papers', **source, fields=['abstract'])
                filtered, = library['items']
                assert filtered['paper_id'] == target['paper_id'] and evidence(filtered) == ('not_acquired', False, True)
                assert filtered['abstract'] == 'Synthetic abstract'
                assert 'Shared Note text' not in str(filtered)

                cleared = await call(session, 'save_note', target=target,
                                     update=dict(revision=saved['note']['revision'], markdown='\t \n'))
                assert cleared['note']['revision'] == saved['note']['revision'] + 1
                await assert_saved(('not_acquired', False, False))
                excluded = await call(session, 'screen', target=screening, request=dict(action='exclude', records=[
                    {'staging_id': shared['staging_id']},
                ]))
                assert excluded['items'][0]['status'] == 'excluded'
                history = await research_read(session, 'current_results', **screening, search_id=search_id)
                denied, = (row for row in history['items'] if row['state'] == 'excluded')
                assert denied['paper_id'] is None and evidence(denied) == (None, None, None)

        asyncio.run(exercise())


def test_material_reads_verify_current_original_and_processed_files_independently(tmp_path):
    config, _, saved = create_paper(tmp_path, abstract='Saved abstract of the formal article.')
    target = dict(repository_id=str(saved.repository_id), paper_id=str(saved.id))
    original_pdf = pdf_with_text('The acquired original contains preprint evidence.')

    with research_server(tmp_path, lambda _: pytest.fail('Evidence Read uses local facts'), config=config) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                async def import_pdf(content, version, **options):
                    handoff = await call(session, 'material_handoff', target=target)
                    path = Path(handoff['path'])
                    path.write_bytes(content)
                    path.chmod(0o600)
                    return await call(session, 'acquire_material', target=target, request=dict(
                        kind='body', operation='import', handoff_id=handoff['handoff_id'], source_version=version,
                        **options))

                async def details(material_id):
                    page = (await research_read(session, 'paper', **target))['paper']['materials']
                    return next((item for item in page['items'] if item['material_id'] == material_id), None)

                async def after_conversion(receipt, status):
                    async with asyncio.timeout(12):
                        while True:
                            body = await details(receipt['material_id'])
                            if (body and UUID(body['original_task_id']) == UUID(receipt['task_id'])
                                    and body['processing']['status'] == status):
                                return body
                            await asyncio.sleep(.02)

                async def locate(material_id, **options):
                    return await call(session, 'locate_material', target=target, material_id=material_id, **options)

                async def library_evidence():
                    record, = (await research_read(session, 'library_papers', repository_id=target['repository_id']))['items']
                    return evidence(record)

                body = await after_conversion(await import_pdf(original_pdf, 'preprint'), 'succeeded')
                material_id = body['material_id']
                assert body['source_version'] == body['processing']['result_source_version'] == 'preprint'
                assert body['available'] is True and body['processing']['result_available'] is True
                original = await locate(material_id)
                assert original['source_version'] == 'preprint' and original['original_task_id'] == body['original_task_id']
                original_path = Path(original['path'])
                assert original['status'] == 'available' and original_path.read_bytes() == original_pdf
                selection = dict(representation='processed', result_id=body['processing']['result_id'])
                result = await locate(material_id, **selection)
                markdown = Path(result['path'])
                assert result['source_version'] == 'preprint' and result['original_task_id'] == body['original_task_id']
                assert result['status'] == 'available' and 'preprint evidence' in markdown.read_text()

                appendix = await import_supplement(session, target, b'x,y\n1,2\n', filename='data.csv', source_version='Appendix 1')
                supplement = await wait_for_supplement(session, target, appendix)
                assert supplement['kind'] == 'supplement' and supplement['source_version'] == 'Appendix 1'
                assert supplement['processing'] is None
                separate = await locate(supplement['material_id'])
                assert separate['source_version'] == 'Appendix 1' and Path(separate['path']).read_text() == 'x,y\n1,2\n'

                preserved = original_path.with_suffix('.preserved')
                original_path.rename(preserved)
                original_path.symlink_to(preserved)
                assert (await details(material_id))['available'] is None
                unchecked = await locate(material_id)
                assert unchecked['status'] == 'uncheckable' and unchecked.get('path') is None
                assert await locate(material_id, **selection) == result
                original_path.unlink()
                preserved.rename(original_path)

                preserved = markdown.with_suffix('.preserved')
                markdown.rename(preserved)
                markdown.symlink_to(preserved)
                checked = await details(material_id)
                assert checked['available'] is True and checked['processing']['result_available'] is None
                unchecked = await locate(material_id, **selection)
                assert unchecked['status'] == 'uncheckable' and unchecked.get('path') is None
                assert unchecked['result_id'] == result['result_id'] and unchecked['source_version'] == 'preprint'
                assert await library_evidence() == ('available', True, False)
                markdown.unlink()
                preserved.rename(markdown)

                markdown.chmod(0)
                assert (await details(material_id))['processing']['result_available'] is None
                assert (await locate(material_id, **selection))['status'] == 'uncheckable'
                markdown.chmod(0o600)

                preserved = markdown.parent.parent / 'preserved.md'
                markdown.rename(preserved)
                assert (await details(material_id))['processing']['result_available'] is False
                assert (await locate(material_id, **selection))['status'] == 'missing'
                assert await library_evidence() == ('available', True, False)
                preserved.rename(markdown)

                original_path.unlink()
                actual = await details(material_id)
                assert actual['available'] is False and actual['processing']['result_available'] is True
                assert await library_evidence() == ('available', True, False)
                missing = await locate(material_id)
                assert missing['status'] == 'missing' and missing.get('path') is None and missing['source_version'] == 'preprint'
                assert await library_evidence() == ('missing', True, False)
                assert await locate(material_id, **selection) == result

                repair = await import_pdf(original_pdf, None, mode='repair', expected_material_id=material_id,
                                          expected_original_task_id=body['original_task_id'])
                repaired = await after_conversion(repair, 'succeeded')
                assert repaired['source_version'] is None and repaired['processing']['result_source_version'] is None
                repaired_result = await locate(material_id, representation='processed')
                assert repaired_result['result_id'] != result['result_id'] and not markdown.exists()

                replacement = await import_pdf(b'%PDF-1.7\nA damaged file.\n', 'author manuscript', mode='replace',
                                                expected_material_id=material_id, expected_original_task_id=repaired['original_task_id'])
                failed = await after_conversion(replacement, 'failed')
                assert failed['available'] is True and failed['processing']['result_id'] is None
                assert failed['source_version'] == 'author manuscript' and await library_evidence() == ('available', False, False)
                retired = await session.call_tool('research_locate_material', dict(target=target, material_id=material_id,
                    representation='processed', result_id=repaired_result['result_id']))
                assert retired.isError and not Path(repaired_result['directory']).exists()
                assert await locate(supplement['material_id']) == separate

        asyncio.run(exercise())
