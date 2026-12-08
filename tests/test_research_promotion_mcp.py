"""Paper admission and Promotion through the public Research MCP."""

import asyncio
from pathlib import Path

import httpx
import pymupdf
import pytest

from test_research_mcp import call, mcp_action, mcp_session, research_read, research_server, settled_search, work


async def workspace(session, name, repository_id=None):
    created = await call(session, 'create_workspace', name=name, repository_id=repository_id)
    return {'repository_id': created['repository_id'], 'workspace_id': created['workspace']['id']}


async def search_result(session, target, **query):
    started = await call(session, 'search', target=target, query=query)
    settled = await settled_search(session, target, started['search_id'])
    assert settled['reason'] == 'exhausted', settled
    [row] = (await research_read(session, 'current_results', **target, search_id=started['search_id']))['items']
    return row


async def screen(session, target, action, row):
    ref = {'staging_id': row['staging_id']} if row['staging_id'] else {'paper_id': row['paper_id']}
    [result] = (await call(session, 'screen', target=target, request={'action': action, 'records': [ref]}))['items']
    return result


@pytest.mark.parametrize('aggregate_doi', [None, 'https://doi.org/10.48550/arxiv.2401.06543'])
def test_work_discovery_stays_staged_until_targeted_lookup_finds_a_publication_id(tmp_path, aggregate_doi):
    discovered = work(186)
    identity_missing = {**discovered, 'doi': aggregate_doi}

    def respond(request):
        record = identity_missing if 'search' in request.url.params else discovered
        return httpx.Response(200, json={'meta': {'count': 1}, 'results': [record]})

    with research_server(tmp_path, respond) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                target = await workspace(session, 'Work discovery')
                initial = await search_result(session, target, query_type='keyword', provider='openalex',
                                              expression='identity')
                assert initial['identity'] == {'namespace': 'openalex', 'value': 'W186'}
                refused = await screen(session, target, 'select', initial)
                assert refused['status'] == 'conflict'
                assert 'reliable' in refused['issue']
                [pending] = (await research_read(session, 'staging', **target))['items']
                assert pending['staging_id'] == initial['staging_id']
                assert (await research_read(session, 'papers', **target))['items'] == []

                resolved = await search_result(session, target, query_type='exact', provider='openalex',
                                               namespace='openalex', identifiers=['W186'])
                assert resolved['staging_id'] == initial['staging_id']
                assert resolved['identity'] == {'namespace': 'doi', 'value': '10.5555/ai02-186'}
                admitted = await screen(session, target, 'select', resolved)
                assert admitted['status'] == 'selected'
                assert admitted['paper_id']

        asyncio.run(exercise())


ARXIV = '2401.06543'
FORMAL = '10.5555/confirmed-formal'


def arxiv(version_doi=None):
    relation = f'<arxiv:doi>{version_doi}</arxiv:doi>' if version_doi else ''
    return httpx.Response(200, text=f'''
      <feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
        <entry><id>https://arxiv.org/abs/{ARXIV}v1</id>
          <title>Original preprint title</title><author><name>Preprint Author</name></author>
          <summary>Original preprint abstract.</summary><published>2024-01-03T00:00:00Z</published>
          {relation}</entry>
      </feed>''')


def crossref_paper(doi=FORMAL, *, relation=None):
    paper = {'DOI': doi, 'title': ['Final published title'], 'type': 'journal-article',
             'container-title': ['Publication Journal'], 'author': [{'given': 'Formal', 'family': 'Author'}],
             'abstract': '<jats:p>Formal text.</jats:p>', 'published': {'date-parts': [[2025, 3, 2]]}}
    if relation is not None:
        paper['relation'] = {'has-preprint': [{'id-type': 'arxiv', 'id': relation}]}
    return paper


def crossref(*papers):
    return httpx.Response(200, json={'message': {'total-results': len(papers), 'items': list(papers)}})


async def completion(session, target):
    async with asyncio.timeout(8):
        while True:
            task = (await research_read(session, 'completion', **target))['completion']
            if task and task['status'] != 'running':
                return task
            await asyncio.sleep(.02)


async def arxiv_search(session, target):
    return await search_result(session, target, query_type='exact', provider='arxiv',
                               namespace='arxiv', identifiers=[ARXIV])


async def formal_search(session, target, doi=FORMAL):
    return await search_result(session, target, query_type='exact', provider='crossref', namespace='doi', identifiers=[doi])


def test_native_preprint_completion_promotes_the_same_paper_to_the_formal_bibliography(tmp_path):
    def respond(request):
        if request.url.host.endswith('arxiv.org'):
            return arxiv(FORMAL)
        if request.url.host == 'api.openalex.org':
            return httpx.Response(200, json={'meta': {'count': 0}, 'results': []})
        assert request.url.host == 'api.crossref.org'
        assert request.url.params['filter'] == 'doi:' + FORMAL
        return crossref(crossref_paper())

    with research_server(tmp_path, respond, provider=('arxiv', 'crossref', 'openalex')) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                ws = await workspace(session, 'Preprint to formal')
                preprint = await arxiv_search(session, ws)
                admitted = await screen(session, ws, 'select', preprint)
                assert admitted['status'] == 'selected'
                target = {'repository_id': ws['repository_id'], 'paper_id': admitted['paper_id']}
                assert (await completion(session, target))['status'] == 'completed'
                details = (await research_read(session, 'paper', **target, fields=['dates', 'abstract']))['paper']
                assert details['summary']['identity'] == {'namespace': 'doi', 'value': FORMAL}
                assert details['metadata']['title'] == 'Final published title'
                assert details['metadata']['abstract'] == 'Formal text.'
                assert details['metadata']['publication_date'] == '2025-03-02'
                assert details['metadata']['first_public_at'] == '2024-01-03'
                assert [author['name'] for author in details['metadata']['authors']] == ['Formal Author']
                assert (await formal_search(session, ws))['paper_id'] == target['paper_id']
                assert (await arxiv_search(session, ws))['paper_id'] == target['paper_id']
                [saved] = (await research_read(session, 'papers', **ws))['items']
                assert saved['paper_id'] == target['paper_id']

        asyncio.run(exercise())


def test_formal_discovery_confirms_the_native_preprint_without_admitting_another_paper(tmp_path):
    second = '10.5555/independent-journal'

    def respond(request):
        host = request.url.host
        if host.endswith('arxiv.org'):
            return arxiv()
        if host == 'api.openalex.org':
            return httpx.Response(200, json={'meta': {'count': 0}, 'results': []})
        assert host == 'api.crossref.org'
        if request.url.params['filter'] == 'doi:' + second:
            return crossref(crossref_paper(second))
        assert request.url.params['filter'] == 'doi:' + FORMAL
        return crossref(crossref_paper(relation=ARXIV))

    with research_server(tmp_path, respond, provider=('arxiv', 'crossref', 'openalex')) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                ws = await workspace(session, 'Formal to preprint')
                result = await screen(session, ws, 'select', await formal_search(session, ws))
                target = {'repository_id': ws['repository_id'], 'paper_id': result['paper_id']}
                assert (await completion(session, target))['status'] == 'completed'
                preprint = await arxiv_search(session, ws)
                assert preprint['paper_id'] == target['paper_id']
                details = (await research_read(session, 'paper', **target, fields=['dates', 'relations']))['paper']
                assert details['metadata']['first_public_at'] == '2024-01-03'
                assert details['metadata']['version_relations'] == [
                    {'relation': 'preprint', 'namespace': 'arxiv', 'identifier': ARXIV, 'paper_id': target['paper_id']}]
                independent = await screen(session, ws, 'select', await formal_search(session, ws, second))
                assert independent['status'] == 'selected'
                assert independent['paper_id'] != target['paper_id']

        asyncio.run(exercise())


def test_explicit_refresh_checks_cached_purposes_after_a_body_has_been_acquired(tmp_path):
    source = {**work(198), 'publication_date': '2025-01-01'}
    doi = '10.5555/ai02-198'
    available = False
    seen = []

    def respond(request):
        host = request.url.host
        seen.append(host)
        if host == 'api.openalex.org':
            return httpx.Response(200, json={'meta': {'count': 1}, 'results': [source]})
        assert host == 'api.crossref.org'
        assert request.url.params['filter'] == 'doi:' + doi
        if not available:
            return crossref()
        formal = crossref_paper(doi)
        formal['container-title'] = ['Fixture Journal']
        return crossref(formal)

    with research_server(tmp_path, respond, provider=('crossref', 'openalex')) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            nonlocal available
            async with mcp_session(access) as session:
                ws = await workspace(session, 'Refresh an acquired Paper')
                initial = await search_result(session, ws, query_type='exact', provider='openalex',
                                              namespace='doi', identifiers=[doi])
                miss = await call(session, 'search', target=ws,
                                  query=dict(query_type='exact', provider='crossref', namespace='doi', identifiers=[doi]))
                assert (await settled_search(session, ws, miss['search_id']))['identified_count'] == 0
                admitted = await screen(session, ws, 'select', initial)
                target = {'repository_id': ws['repository_id'], 'paper_id': admitted['paper_id']}
                first = await completion(session, target)
                assert first['status'] == 'completed'
                assert seen.count('api.crossref.org') == 1

                handoff = await call(session, 'material_handoff', target=target)
                pdf = Path(handoff['path'])
                with pymupdf.open() as document:
                    document.new_page().insert_text((72, 72), 'PDF retained while its bibliography is updated.')
                    pdf.write_bytes(document.tobytes())
                pdf.chmod(0o600)
                acquired = await call(session, 'acquire_material', target=target, request={
                    'kind': 'body', 'operation': 'import', 'handoff_id': handoff['handoff_id'], 'filename': 'body.pdf'})
                async with asyncio.timeout(8):
                    while True:
                        before = (await research_read(session, 'paper', **target))['paper']
                        if before['materials']['items']:
                            break
                        await asyncio.sleep(.02)
                assert before['metadata']['authors'] == []

                available = True
                receipt = await call(session, 'complete_metadata', target=target, operation='api', refresh=True)
                assert receipt['task_id'] != first['task_id']
                assert (await completion(session, target))['status'] == 'completed'
                after = (await research_read(session, 'paper', **target, fields=['dates']))['paper']
                assert [author['name'] for author in after['metadata']['authors']] == ['Formal Author']
                assert after['metadata']['publication_date'] == '2025-03-02'
                assert after['metadata']['first_public_at'] == '2025-03-02'
                assert after['materials']['items'][0]['material_id'] == acquired['material_id']
                assert seen.count('api.crossref.org') == 2
                assert seen.count('api.openalex.org') == 2

        asyncio.run(exercise())


def test_first_select_adopts_a_formal_version_already_confirmed_in_staging(tmp_path):
    def respond(request):
        if request.url.host.endswith('arxiv.org'):
            return arxiv(FORMAL)
        if request.url.host == 'api.openalex.org':
            return httpx.Response(200, json={'meta': {'count': 0}, 'results': []})
        assert request.url.host == 'api.crossref.org'
        return crossref(crossref_paper())

    with research_server(tmp_path, respond, provider=('arxiv', 'crossref', 'openalex')) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                ws = await workspace(session, 'Confirmed versions in Staging')
                await formal_search(session, ws)
                preprint = await arxiv_search(session, ws)
                selected = await screen(session, ws, 'select', preprint)
                [saved] = (await research_read(session, 'papers', **ws))['items']
                assert saved['paper_id'] == selected['paper_id']
                assert saved['identity'] == {'namespace': 'doi', 'value': FORMAL}
                assert (await research_read(session, 'staging', **ws))['items'] == []

        asyncio.run(exercise())


def test_later_native_evidence_applies_the_existing_exclusion_only_in_its_workspace(tmp_path):
    revealed = False

    def respond(request):
        if request.url.host.endswith('arxiv.org'):
            return arxiv(FORMAL if revealed else None)
        if request.url.host == 'api.openalex.org':
            return httpx.Response(200, json={'meta': {'count': 0}, 'results': []})
        assert request.url.host == 'api.crossref.org'
        return crossref(crossref_paper())

    with research_server(tmp_path, respond, provider=('arxiv', 'crossref', 'openalex')) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            nonlocal revealed
            async with mcp_session(access) as session:
                retained = await workspace(session, 'Retain')
                filtered = await workspace(session, 'Exclude formal', retained['repository_id'])
                approved = await screen(session, retained, 'select', await arxiv_search(session, retained))
                paper = {'repository_id': retained['repository_id'], 'paper_id': approved['paper_id']}
                previous = await completion(session, paper)
                assert previous['status'] == 'completed'
                assert (await screen(session, filtered, 'select', await arxiv_search(session, filtered)))['paper_id'] == paper['paper_id']
                excluded = await screen(session, filtered, 'exclude', await formal_search(session, filtered))
                assert excluded['status'] == 'excluded' and excluded['paper_id'] is None

                revealed = True
                assert (await arxiv_search(session, retained))['paper_id'] == paper['paper_id']
                async with asyncio.timeout(8):
                    while (await completion(session, paper))['task_id'] == previous['task_id']:
                        await asyncio.sleep(.02)
                assert (await research_read(session, 'papers', **filtered))['items'] == []
                [saved] = (await research_read(session, 'papers', **retained))['items']
                assert saved['paper_id'] == paper['paper_id']
                assert saved['identity'] == {'namespace': 'doi', 'value': FORMAL}
                formal = await formal_search(session, filtered)
                assert formal['state'] == 'excluded' and formal['exclusion_id'] == excluded['exclusion_id']

        asyncio.run(exercise())


def test_late_native_relation_reports_two_saved_owners_without_merging_them(tmp_path):
    revealed = False

    def respond(request):
        if request.url.host.endswith('arxiv.org'):
            return arxiv(FORMAL if revealed else None)
        if request.url.host == 'api.openalex.org':
            return httpx.Response(200, json={'meta': {'count': 0}, 'results': []})
        assert request.url.host == 'api.crossref.org'
        return crossref(crossref_paper())

    with research_server(tmp_path, respond, provider=('arxiv', 'crossref', 'openalex')) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            nonlocal revealed
            async with mcp_session(access) as session:
                ws = await workspace(session, 'Version ownership conflict')
                preprint = await screen(session, ws, 'select', await arxiv_search(session, ws))
                formal = await screen(session, ws, 'select', await formal_search(session, ws))
                preprint_target = {'repository_id': ws['repository_id'], 'paper_id': preprint['paper_id']}
                formal_target = {'repository_id': ws['repository_id'], 'paper_id': formal['paper_id']}
                assert (await completion(session, preprint_target))['status'] == 'completed'
                assert (await completion(session, formal_target))['status'] == 'completed'
                assert preprint['paper_id'] != formal['paper_id']

                revealed = True
                started = await call(session, 'search', target=ws, query=dict(
                    query_type='exact', provider='arxiv', namespace='arxiv', identifiers=[ARXIV]))
                history = await settled_search(session, ws, started['search_id'])
                assert 'two saved Papers' in history['issue']
                await call(session, 'complete_metadata', target=preprint_target, operation='api', refresh=True)
                assert (await completion(session, preprint_target))['reason'] == 'version_identity_conflict'
                saved = (await research_read(session, 'papers', **ws))['items']
                assert {item['paper_id']: item['identity']['value'] for item in saved} == {
                    preprint['paper_id']: ARXIV, formal['paper_id']: FORMAL}

        asyncio.run(exercise())


def test_competing_formal_claim_cannot_redirect_a_promoted_paper(tmp_path):
    claimed = FORMAL
    competing = '10.5555/competing-formal'

    def respond(request):
        if request.url.host.endswith('arxiv.org'):
            return arxiv(claimed)
        if request.url.host == 'api.openalex.org':
            return httpx.Response(200, json={'meta': {'count': 0}, 'results': []})
        assert request.url.host == 'api.crossref.org'
        identifier = request.url.params['filter'].removeprefix('doi:')
        return crossref(crossref_paper(identifier))

    with research_server(tmp_path, respond, provider=('arxiv', 'crossref', 'openalex')) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            nonlocal claimed
            async with mcp_session(access) as session:
                ws = await workspace(session, 'Competing formal claims')
                selected = await screen(session, ws, 'select', await arxiv_search(session, ws))
                target = {'repository_id': ws['repository_id'], 'paper_id': selected['paper_id']}
                assert (await completion(session, target))['status'] == 'completed'
                claimed = competing
                started = await call(session, 'search', target=ws, query=dict(
                    query_type='exact', provider='arxiv', namespace='arxiv', identifiers=[ARXIV]))
                history = await settled_search(session, ws, started['search_id'])
                assert 'competing formal publication' in history['issue']
                [saved] = (await research_read(session, 'papers', **ws))['items']
                assert saved['paper_id'] == target['paper_id']
                assert saved['identity'] == {'namespace': 'doi', 'value': FORMAL}
                independent = await screen(session, ws, 'select', await formal_search(session, ws, competing))
                assert independent['paper_id'] != target['paper_id']

        asyncio.run(exercise())
