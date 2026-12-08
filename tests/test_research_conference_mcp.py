"""Conference discovery and native publication evidence through Research MCP."""

import asyncio
from concurrent.futures import Future
from dataclasses import replace
from pathlib import Path

import httpx
import pymupdf
import pytest

from allfold.config import ConfiguredSource
from allfold.persistence.user_state import compare_write_user_state, read_user_state
from allfold.source_identity import OpenAlexSource
from electron_test_helpers import PendingBridge
from safety_config_helpers import current_library
from test_formal_body_handoff import locate, pdf_with_text, processed_body, stream_call, transfer
from test_research_mcp import call, mcp_action, mcp_session, monitor, research_read, research_server, settled_search, work
from test_research_promotion_mcp import completion, crossref, crossref_paper, screen, search_result, workspace


AISTATS = 'International Conference on Artificial Intelligence and Statistics'
SOURCE = 'S4306419146'
ARXIV = '2604.07191'
PAPER = 'https://proceedings.mlr.press/v300/hirose26a.html'
PUBLICATION = 'pmlr-v300-hirose26a'
PDF = 'https://raw.githubusercontent.com/mlresearch/v300/main/assets/hirose26a/hirose26a.pdf'
TITLE = 'Mixture Proportion Estimation and Weakly-supervised Kernel Test for Conditional Independence'
AUTHORS = ('Yushi Hirose', 'Akito Narahara', 'Takafumi Kanamori')


def configured_conference(tmp_path, *, followed=False):
    config = current_library(tmp_path)[0] if followed else monitor(tmp_path)
    saved = read_user_state(config, allow_missing=True)
    source = ConfiguredSource(identity=OpenAlexSource(source_id=SOURCE), name=AISTATS, source_type='conference')
    compare_write_user_state(config, replace(saved.state, sources=(*saved.state.sources, source)), saved.revision)
    return config


def openalex_conference():
    published = {'source': {'id': f'https://openalex.org/{SOURCE}', 'display_name': AISTATS, 'type': 'conference'},
                 'version': 'publishedVersion', 'landing_page_url': PAPER}
    preprint = {'source': {'id': 'https://openalex.org/S4306400194', 'display_name': 'arXiv', 'type': 'repository'},
                'version': 'submittedVersion', 'landing_page_url': f'https://arxiv.org/abs/{ARXIV}'}
    return {**work(7152366616), 'title': TITLE, 'doi': f'https://doi.org/10.48550/arxiv.{ARXIV}',
            'publication_date': '2026-04-08', 'primary_location': published, 'locations': [published, preprint],
            'authorships': [{'author': {'display_name': author}} for author in AUTHORS]}


def works(*records):
    return httpx.Response(200, json={'meta': {'count': len(records)}, 'results': records})


def official_article():
    authors = ''.join(f'<meta name="citation_author" content="{author}">' for author in AUTHORS)
    return httpx.Response(200, text=f"""<!doctype html><html><head>
      <meta name="citation_publisher" content="PMLR">
      <meta name="citation_title" content="{TITLE}">
      <meta name="citation_abstract_html_url" content="{PAPER}">
      <meta name="citation_conference_title" content="{AISTATS}">
      <meta name="citation_publication_date" content="2026/08/30">
      <meta name="citation_firstpage" content="694"><meta name="citation_lastpage" content="702">
      <meta name="citation_pdf_url" content="{PDF}">{authors}
      </head><body><div id="abstract">The publisher's abstract.</div>
      <code id="bibtex">@InProceedings{{{PUBLICATION},</code></body></html>""",
      headers={'Content-Type': 'text/html; charset=utf-8'})


def official_volume(*, duplicate=False):
    def entry(url):
        return f"""<div class="paper"><p class="title">{TITLE}</p>
            <span class="authors">{', '.join(AUTHORS)}</span>
            <a href="{url}">abs</a></div>"""

    entries = entry(PAPER)
    if duplicate:
        entries += entry('https://proceedings.mlr.press/v300/competing26a.html')
    return httpx.Response(200, text=f"""<!doctype html><html><head>
        <link rel="canonical" href="https://proceedings.mlr.press/v300/"></head>
        <body><h2>Volume 300: {AISTATS}, 2-5 May 2026</h2>{entries}</body></html>""",
        headers={'Content-Type': 'text/html; charset=utf-8'})


def native_arxiv(comment='AISTATS 2026', authors=AUTHORS, formal_doi=None):
    byline = ''.join(f'<author><name>{author}</name></author>' for author in authors)
    doi = '<arxiv:doi>' + (formal_doi or f'10.48550/arxiv.{ARXIV}') + '</arxiv:doi>'
    return httpx.Response(200, text=f"""<feed xmlns="http://www.w3.org/2005/Atom"
        xmlns:arxiv="http://arxiv.org/schemas/atom"><entry>
        <id>https://arxiv.org/abs/{ARXIV}v1</id>
        <title>{TITLE}</title><summary>The preprint abstract.</summary>
        <published>2026-04-08T00:00:00Z</published><arxiv:comment>{comment}</arxiv:comment>
        {byline}{doi}</entry></feed>""")


def test_keyword_search_uses_an_explicit_configured_conference_source(tmp_path):
    def respond(request):
        assert request.url.host == 'api.openalex.org'
        assert request.url.params['filter'] == f'locations.source.id:{SOURCE},type:!preprint|paratext'
        return works(openalex_conference())

    config = configured_conference(tmp_path)
    with research_server(tmp_path, respond, config=config) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                [source] = (await research_read(session, 'configured_sources'))['items']
                assert (source['key'], source['source_type']) == (f'openalex:{SOURCE}', 'conference')
                target = await workspace(session, 'Conference discovery')
                query = dict(query_type='keyword', provider='openalex', scope='conference', source_ids=[SOURCE])
                row = await search_result(session, target, expression='mixture proportion', **query)
                assert row['title'] == TITLE
                assert row['source_name'] == AISTATS
                assert row['identity'] == {'namespace': 'openalex', 'value': 'W7152366616'}
                invalid_source = await session.call_tool('research_search', {
                    'target': target, 'query': {**query, 'source_ids': ['S1']}})
                assert invalid_source.isError

                journal = await call(session, 'search', target=target, query=dict(
                    query_type='keyword', provider='openalex', expression='mixture proportion'))
                history = await settled_search(session, target, journal['search_id'])
                assert history['reason'] == 'empty_scope'

        asyncio.run(exercise())


@pytest.mark.parametrize('scopes', [('conference', 'journal'), ('journal', 'conference')],
                         ids=['conference-first', 'journal-first'])
def test_keyword_search_preserves_each_location_of_a_work_without_a_doi(tmp_path, scopes):
    record = work(7152366616)
    record.update(doi=None, locations=[record['primary_location'], openalex_conference()['primary_location']])

    def respond(request):
        assert request.url.host == 'api.openalex.org'
        return works(record)

    with research_server(tmp_path, respond, config=configured_conference(tmp_path, followed=True)) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                ws = await workspace(session, 'Journal and conference discovery')
                staged = {}
                for scope in scopes * 2:
                    query = {'source_ids': [SOURCE]} if scope == 'conference' else {}
                    row = await search_result(session, ws, query_type='keyword', provider='openalex',
                                              scope=scope, expression='controlled paper', **query)
                    assert row['source_name'] == (AISTATS if scope == 'conference' else 'Fixture Journal')
                    assert row['identity'] == {'namespace': 'openalex', 'value': 'W7152366616'}
                    assert staged.setdefault(scope, row['staging_id']) == row['staging_id']
                assert staged['journal'] != staged['conference']
                rows = (await research_read(session, 'staging', **ws))['items']
                assert {row['staging_id']: row['source_name'] for row in rows} == {
                    staged['journal']: 'Fixture Journal', staged['conference']: AISTATS,
                }

        asyncio.run(exercise())


@pytest.mark.parametrize('primary_type', ['journal', 'conference'])
def test_openalex_primary_doi_and_secondary_conference_require_separate_publication_evidence(tmp_path, primary_type):
    mixed = openalex_conference()
    doi = '10.5555/separate-publication'
    source = work(7152366616)['primary_location']['source'] | {'type': primary_type, 'display_name': 'Separate venue'}
    primary = {'source': source, 'version': 'publishedVersion', 'landing_page_url': f'https://doi.org/{doi}'}
    mixed.update(doi=f'https://doi.org/{doi}', primary_location=primary,
                 locations=[primary, mixed['primary_location']])

    def respond(request):
        if request.url.host == 'proceedings.mlr.press':
            return official_article()
        if request.url.host == 'api.crossref.org':
            return httpx.Response(200, json={'message': {'total-results': 0, 'items': []}})
        assert request.url.host == 'api.openalex.org'
        return works(mixed)

    with research_server(tmp_path, respond, config=configured_conference(tmp_path),
                         provider=('openalex', 'pmlr', 'crossref')) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                ws = await workspace(session, 'Distinct formal publications')
                conference = await search_result(session, ws, query_type='keyword', provider='openalex',
                    scope='conference', source_ids=[SOURCE], expression='mixture proportion')
                assert conference['source_name'] == AISTATS
                assert conference['identity'] == {'namespace': 'openalex', 'value': 'W7152366616'}
                assert (await screen(session, ws, 'select', conference))['status'] == 'conflict'

                extension = await search_result(session, ws, query_type='exact', provider='openalex',
                                                 namespace='doi', identifiers=[doi])
                assert extension['identity'] == {'namespace': 'doi', 'value': doi}
                assert extension['source_name'] == 'Separate venue'
                primary_paper = await screen(session, ws, 'select', extension)
                assert primary_paper['status'] == 'selected'
                [pending] = (await research_read(session, 'staging', **ws))['items']
                assert pending['staging_id'] == conference['staging_id'] and pending['paper_id'] is None

                native = await search_result(session, ws, query_type='exact', provider='pmlr',
                                             namespace='pmlr', identifiers=[PAPER])
                assert native['identity'] == {'namespace': 'pmlr', 'value': PUBLICATION}
                conference_paper = await screen(session, ws, 'select', native)
                assert conference_paper['status'] == 'selected'
                assert conference_paper['paper_id'] != primary_paper['paper_id']

        asyncio.run(exercise())


@pytest.mark.parametrize('preprint_selected', [False, True])
def test_conference_cross_evidence_links_preprint_and_formal_under_one_paper(tmp_path, preprint_selected):
    bridge = PendingBridge()
    content = pdf_with_text('This is the PMLR publication linked to the selected preprint.')

    def respond(request):
        if request.url.host == 'proceedings.mlr.press':
            return official_volume() if request.url.path == '/v300/' else official_article()
        if request.url.host == 'export.arxiv.org':
            return native_arxiv()
        if request.url.host == 'api.crossref.org':
            return httpx.Response(200, json={'message': {'total-results': 0, 'items': []}})
        assert request.url.host == 'api.openalex.org'
        return works(openalex_conference())

    config = configured_conference(tmp_path)
    with research_server(tmp_path, respond, config=config, provider=('openalex', 'pmlr', 'arxiv', 'crossref'),
                         native=bridge) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                ws = await workspace(session, 'Confirmed conference version')

                async def exact_preprint():
                    return await search_result(session, ws, query_type='exact', provider='arxiv',
                                               namespace='arxiv', identifiers=[ARXIV])

                if preprint_selected:
                    selected = await screen(session, ws, 'select', await exact_preprint())
                    assert selected['status'] == 'selected'
                formal = await search_result(session, ws, query_type='exact', provider='openalex',
                                             namespace='openalex', identifiers=['W7152366616'])
                if preprint_selected:
                    assert formal['paper_id'] == selected['paper_id']
                else:
                    selected = await screen(session, ws, 'select', formal)
                    assert selected['status'] == 'selected'
                target = {'repository_id': ws['repository_id'], 'paper_id': selected['paper_id']}
                assert (await exact_preprint())['paper_id'] == selected['paper_id']
                detail = (await research_read(session, 'paper', **target, fields=['dates', 'relations', 'sources']))['paper']
                assert detail['summary']['identity'] == {'namespace': 'pmlr', 'value': PUBLICATION}
                assert {'namespace': 'doi', 'value': f'10.48550/arxiv.{ARXIV}'} in detail['identities']
                assert detail['metadata']['first_public_at'] == '2026-04-08'
                assert detail['metadata']['publication_date'] == '2026-08-30'
                assert detail['metadata']['version_relations'] == [
                    {'relation': 'preprint', 'namespace': 'arxiv', 'identifier': ARXIV, 'paper_id': selected['paper_id']}]
                sources = detail['metadata']['sources']
                assert any(source['provider'] == 'openalex' and source['url'] == PAPER for source in sources)
                assert any(source['provider'] == 'pmlr' and source['record_id'] == 'v300' for source in sources)
                entry = await stream_call(bridge)
                assert entry['url'] == PDF and entry['referer'] == PAPER
                transfer(bridge, entry, content)
                body, task = await processed_body(session, target)
                assert task['mode'] == 'initial'
                assert body['source_version'] == 'publishedVersion' and body['pdf_source'] == 'P2'
                assert (await locate(session, target, body)).read_bytes() == content

        asyncio.run(exercise())


def test_staged_conference_relation_reuses_the_paper_selected_in_another_workspace(tmp_path):
    def respond(request):
        if request.url.host == 'proceedings.mlr.press':
            return official_volume() if request.url.path == '/v300/' else official_article()
        if request.url.host == 'export.arxiv.org':
            return native_arxiv()
        if request.url.host == 'api.crossref.org':
            return httpx.Response(200, json={'message': {'total-results': 0, 'items': []}})
        assert request.url.host == 'api.openalex.org'
        return works(openalex_conference())

    with research_server(tmp_path, respond, config=configured_conference(tmp_path),
                         provider=('openalex', 'pmlr', 'arxiv', 'crossref')) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                first = await workspace(session, 'Version discovery')
                second = await workspace(session, 'Proceedings reading', first['repository_id'])
                preprint = await search_result(session, first, query_type='exact', provider='arxiv',
                                               namespace='arxiv', identifiers=[ARXIV])
                linked = await search_result(session, first, query_type='exact', provider='openalex',
                                             namespace='openalex', identifiers=['W7152366616'])
                assert linked['identity'] == {'namespace': 'pmlr', 'value': PUBLICATION}
                assert preprint['staging_id'] != linked['staging_id']

                publisher = await search_result(session, second, query_type='exact', provider='pmlr',
                                                namespace='pmlr', identifiers=[PAPER])
                formal = await screen(session, second, 'select', publisher)
                assert formal['status'] == 'selected'
                paper = {'repository_id': second['repository_id'], 'paper_id': formal['paper_id']}
                details = (await research_read(session, 'paper', **paper, fields=['relations']))['paper']
                assert details['metadata']['version_relations'] == []
                note = await call(session, 'save_note', target=paper,
                                  update={'revision': 0, 'markdown': 'Read the proceedings version.'})

                admitted = await screen(session, first, 'select', preprint)
                assert admitted['status'] == 'selected'
                library = (await research_read(session, 'library_papers', repository_id=first['repository_id']))['items']
                assert (admitted['paper_id'], [entry['paper_id'] for entry in library]) == (
                    formal['paper_id'], [formal['paper_id']])
                details = (await research_read(session, 'paper', **paper, fields=['relations']))['paper']
                assert details['summary']['identity'] == {'namespace': 'pmlr', 'value': PUBLICATION}
                assert details['metadata']['version_relations'] == [
                    {'relation': 'preprint', 'namespace': 'arxiv', 'identifier': ARXIV, 'paper_id': formal['paper_id']}]
                [item] = (await research_read(session, 'paper_notes', **paper))['items']
                assert item['note'] == note['note']

        asyncio.run(exercise())


@pytest.mark.parametrize('date_label', ['published', 'issued'])
@pytest.mark.parametrize('preprint_linked', [False, True])
def test_crossref_conference_publication_replaces_an_earlier_openalex_date(tmp_path, preprint_linked, date_label):
    doi = '10.5555/conference-date'
    discovered = openalex_conference()
    location = {**discovered['primary_location'], 'landing_page_url': f'https://doi.org/{doi}'}
    discovered.update(doi=f'https://doi.org/{doi}', primary_location=location, locations=[location])
    publisher = crossref_paper(doi)
    publisher.pop('published')
    publisher.update(type='proceedings-article', event={'name': AISTATS},
                     **{date_label: {'date-parts': [[2026, 8, 30]]}})
    published = False

    def respond(request):
        if request.url.host == 'api.openalex.org':
            return works(discovered)
        if request.url.host == 'export.arxiv.org':
            return native_arxiv(formal_doi=doi)
        assert request.url.host == 'api.crossref.org'
        if published and request.url.params['filter'] == f'doi:{doi}':
            return crossref(publisher)
        return crossref()

    with research_server(tmp_path, respond, config=configured_conference(tmp_path),
                         provider=('openalex', 'crossref', 'arxiv')) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            nonlocal published
            async with mcp_session(access) as session:
                ws = await workspace(session, 'Conference publication date')
                candidate = await search_result(session, ws, query_type='keyword', provider='openalex',
                    scope='conference', source_ids=[SOURCE], expression='conference publication')
                if preprint_linked:
                    await search_result(session, ws, query_type='exact', provider='arxiv',
                                        namespace='arxiv', identifiers=[ARXIV])
                selected = await screen(session, ws, 'select', candidate)
                paper = {'repository_id': ws['repository_id'], 'paper_id': selected['paper_id']}
                assert (await completion(session, paper))['status'] == 'completed'
                initial = (await research_read(session, 'paper', **paper, fields=['dates']))['paper']['metadata']
                assert initial['publication_date'] == '2026-04-08'
                [source_date] = [fact for fact in initial['date_evidence'] if fact['provider'] == 'openalex']
                assert source_date['kind'] == 'source-date'

                published = True
                match = await search_result(session, ws, query_type='exact', provider='crossref',
                                            namespace='doi', identifiers=[doi])
                assert match['paper_id'] == selected['paper_id']
                metadata = (await research_read(session, 'paper', **paper, fields=['dates']))['paper']['metadata']
                expected_dates = {('openalex', 2026, 4, 8), ('crossref', 2026, 8, 30)}
                if preprint_linked:
                    expected_dates.add(('arxiv', 2026, 4, 8))
                assert metadata['publication_date'] == '2026-08-30'
                assert metadata['first_public_at'] == ('2026-04-08' if preprint_linked else '2026-08-30')
                assert {(fact['provider'], fact['year'], fact['month'], fact['day'])
                        for fact in metadata['date_evidence']} == expected_dates

        asyncio.run(exercise())


def test_exact_lookup_checks_the_publisher_before_admitting_a_doi_free_paper(tmp_path):
    def respond(request):
        if request.url.host == 'proceedings.mlr.press':
            assert request.url.path == '/v300/hirose26a.html'
            return official_article()
        if request.url.host == 'export.arxiv.org':
            return httpx.Response(200, text='<feed xmlns="http://www.w3.org/2005/Atom"></feed>')
        assert request.url.host == 'api.openalex.org'
        return works(openalex_conference())

    class PublicPdf(PendingBridge):
        def execute(self, action, data, progress=None, **kwargs):
            done = Future()
            if action == 'stream_paper_body' and data['url'] == PDF:
                target = Path(data['workspace_root']) / data['output']['temporary']
                with pymupdf.open() as document:
                    document.new_page().insert_text((70, 70), 'Fixture main publication page')
                    target.write_bytes(document.tobytes())
                done.set_result(dict(kind='pdf', outcome='stream_complete', pdf_type=True, transfer_complete=True,
                    output_file=data['output']['file'], size_bytes=target.stat().st_size, final_url=PDF))
            else:
                done.set_result(dict(kind='failed', diagnostic_code='not-found'))
            return done

    config = configured_conference(tmp_path)
    with research_server(tmp_path, respond, config=config, provider=('openalex', 'pmlr', 'arxiv'),
                         native=PublicPdf()) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                ws = await workspace(session, 'Native publisher identity')
                discovered = await search_result(session, ws, query_type='keyword', provider='openalex',
                    scope='conference', source_ids=[SOURCE], expression='mixture proportion')
                assert (await screen(session, ws, 'select', discovered))['status'] == 'conflict'
                resolved = await search_result(session, ws, query_type='exact', provider='openalex',
                                               namespace='openalex', identifiers=['W7152366616'])
                assert resolved['staging_id'] == discovered['staging_id']
                assert resolved['identity'] == {'namespace': 'pmlr', 'value': PUBLICATION}
                assert resolved['publication_date'] == '2026-08-30'
                admitted = await screen(session, ws, 'select', resolved)
                assert admitted['status'] == 'selected'
                target = {'repository_id': ws['repository_id'], 'paper_id': admitted['paper_id']}
                details = (await research_read(session, 'paper', **target,
                                              fields=['abstract', 'sources', 'relations', 'dates']))['paper']
                assert details['metadata']['source_identity'] == {'kind': 'openalex', 'source_id': SOURCE}
                assert details['metadata']['source_name'] == AISTATS
                assert details['metadata']['abstract'] == "The publisher's abstract."
                assert details['metadata']['first_public_at'] == '2026-08-30'
                assert details['identities'] == [{'namespace': 'pmlr', 'value': PUBLICATION}]
                assert details['metadata']['version_relations'] == []
                [publisher] = [item for item in details['metadata']['sources'] if item['provider'] == 'pmlr']
                assert (publisher['record_id'], publisher['url'], publisher['pdf_url']) == (PUBLICATION, PAPER, PDF)
                match = await search_result(session, ws, query_type='exact', provider='pmlr',
                                            namespace='pmlr', identifiers=[PAPER])
                assert match['paper_id'] == target['paper_id']
                acquisition = await call(session, 'acquire_material', target=target, request=dict(kind='body', operation='download'))
                assert acquisition['outcome'] == 'accepted'
                async with asyncio.timeout(6):
                    while True:
                        paper = (await research_read(session, 'paper', **target))['paper']
                        tasks = [task for task in paper['materials']['tasks'] if task['task_id'] == acquisition['task_id']]
                        if tasks and tasks[0]['release_state'] == 'released':
                            break
                        await asyncio.sleep(.02)
                assert tasks[0]['terminal_status'] == 'completed'
                located = await call(session, 'locate_material', target=target, material_id=acquisition['material_id'])
                with pymupdf.open(located['path']) as document:
                    assert 'Fixture main publication page' in document[0].get_text()

        asyncio.run(exercise())


@pytest.mark.parametrize('conflict', ['duplicate', 'wrong_year', 'byline_order', 'competing_doi'])
def test_conference_candidates_with_conflicting_evidence_remain_independent(tmp_path, conflict):
    def respond(request):
        if request.url.host == 'proceedings.mlr.press':
            return official_volume(duplicate=conflict == 'duplicate') if request.url.path == '/v300/' else official_article()
        if request.url.host == 'export.arxiv.org':
            return native_arxiv(comment='AISTATS 2025' if conflict == 'wrong_year' else 'AISTATS 2026',
                authors=AUTHORS[::-1] if conflict == 'byline_order' else AUTHORS,
                formal_doi='10.5555/other-publication' if conflict == 'competing_doi' else None)
        assert request.url.host == 'api.openalex.org'
        return works(openalex_conference())

    config = configured_conference(tmp_path)
    with research_server(tmp_path, respond, config=config, provider=('openalex', 'pmlr', 'arxiv')) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                ws = await workspace(session, 'Conflicting proceedings evidence')
                formal = await search_result(session, ws, query_type='exact', provider='openalex',
                                             namespace='openalex', identifiers=['W7152366616'])
                selected = await screen(session, ws, 'select', formal)
                preprint = await search_result(session, ws, query_type='exact', provider='arxiv',
                                               namespace='arxiv', identifiers=[ARXIV])
                assert preprint['paper_id'] is None
                target = {'repository_id': ws['repository_id'], 'paper_id': selected['paper_id']}
                details = (await research_read(session, 'paper', **target, fields=['dates', 'relations']))['paper']
                assert details['identities'] == [{'namespace': 'pmlr', 'value': PUBLICATION}]
                assert details['metadata']['first_public_at'] == '2026-08-30'
                assert details['metadata']['version_relations'] == []

        asyncio.run(exercise())


def test_completion_rechecks_a_new_native_conference_relation(tmp_path):
    available = False

    def respond(request):
        if request.url.host == 'proceedings.mlr.press':
            return official_volume() if request.url.path == '/v300/' else official_article()
        if request.url.host == 'export.arxiv.org':
            return native_arxiv() if available else httpx.Response(200, text='<feed xmlns="http://www.w3.org/2005/Atom"/>')
        if request.url.host == 'api.crossref.org':
            return httpx.Response(200, json={'message': {'total-results': 0, 'items': []}})
        assert request.url.host == 'api.openalex.org'
        return works(openalex_conference())

    config = configured_conference(tmp_path)
    with research_server(tmp_path, respond, config=config, provider=('openalex', 'pmlr', 'arxiv', 'crossref')) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            nonlocal available
            async with mcp_session(access) as session:
                ws = await workspace(session, 'Conference relation refresh')
                formal = await search_result(session, ws, query_type='exact', provider='openalex',
                                             namespace='openalex', identifiers=['W7152366616'])
                selected = await screen(session, ws, 'select', formal)
                target = {'repository_id': ws['repository_id'], 'paper_id': selected['paper_id']}
                assert (await completion(session, target))['status'] == 'completed'
                available = True
                refreshed = await call(session, 'complete_metadata', target=target, operation='api', refresh=True)
                settled = await completion(session, target)
                assert settled['task_id'] == refreshed['task_id']
                assert settled['status'] == 'completed'
                details = (await research_read(session, 'paper', **target, fields=['dates', 'relations']))['paper']
                assert details['metadata']['first_public_at'] == '2026-04-08'
                assert details['metadata']['version_relations'] == [
                    {'relation': 'preprint', 'namespace': 'arxiv', 'identifier': ARXIV, 'paper_id': selected['paper_id']}]

        asyncio.run(exercise())


def test_first_select_rechecks_an_unavailable_conference_relation_after_native_identity_is_verified(tmp_path):
    bridge = PendingBridge()
    available = False
    preprint_requests = []

    def respond(request):
        if request.url.host == 'proceedings.mlr.press':
            return official_volume() if request.url.path == '/v300/' else official_article()
        if request.url.host == 'export.arxiv.org':
            preprint_requests.append(available)
            return native_arxiv() if available else httpx.Response(503)
        if request.url.host == 'api.crossref.org':
            return httpx.Response(200, json={'message': {'total-results': 0, 'items': []}})
        assert request.url.host == 'api.openalex.org'
        return works(openalex_conference())

    config = configured_conference(tmp_path)
    config.write_text(config.read_text() + '\nworkflow:\n  provider_http:\n    attempts: 1\n')
    with research_server(tmp_path, respond, config=config, provider=('openalex', 'pmlr', 'arxiv', 'crossref'),
                         native=bridge) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            nonlocal available
            async with mcp_session(access) as session:
                ws = await workspace(session, 'Conference relationship initially unavailable')
                publication = await search_result(session, ws, query_type='exact', provider='openalex',
                                                   namespace='openalex', identifiers=['W7152366616'])
                assert publication['identity'] == {'namespace': 'pmlr', 'value': PUBLICATION}
                assert preprint_requests == [False]
                available = True
                selected = await screen(session, ws, 'select', publication)
                assert selected['status'] == 'selected'
                target = {'repository_id': ws['repository_id'], 'paper_id': selected['paper_id']}
                assert (await completion(session, target))['status'] == 'completed'
                detail = (await research_read(session, 'paper', **target, fields=['relations']))['paper']
                assert detail['metadata']['version_relations'] == [
                    {'relation': 'preprint', 'namespace': 'arxiv', 'identifier': ARXIV, 'paper_id': selected['paper_id']}]
                entry = await stream_call(bridge)
                assert entry['url'] == PDF
                transfer(bridge, entry, pdf_with_text('Confirmed conference publication.'))
                body, _ = await processed_body(session, target)
                assert body['source_version'] == 'publishedVersion'

        try:
            asyncio.run(exercise())
        finally:
            if bridge.future is not None and not bridge.future.done():
                bridge.future.set_result({'kind': 'cancelled'})
