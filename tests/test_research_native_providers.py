"""Research Search through one Provider per execution, with controlled native protocols."""

import asyncio
from datetime import date

import httpx
import pytest

from allfold.application.provider_lookup import provider_client
from allfold.application.provider_search import exact_lookup, keyword_search, relation_search
from test_research_mcp import call, mcp_action, mcp_session, research_read, research_server, settled_search


_ISSN = '2376-5992'


def _epmc_article(identifier, *, source='MED', doi=None, serial=_ISSN):
    record = {'source': source, 'id': identifier, 'title': f'Publication {identifier}', 'doi': doi,
              'firstPublicationDate': '2024-03-01'}
    if source == 'MED':
        record['journalInfo'] = {'journal': {'essn': serial, 'title': 'A reliable journal'}}
    else:
        record['bookOrReportDetails'] = {'publisher': 'bioRxiv'}
    return record


def _epmc_search(rows, total=None, next_cursor=None):
    return httpx.Response(200, json={
        'hitCount': len(rows) if total is None else total,
        'nextCursorMark': next_cursor, 'resultList': {'result': rows},
    })


def test_europe_pmc_keyword_saved_issns_enforce_actual_scope_and_keep_prior_batch():
    saved = []

    def respond(request):
        params = request.url.params
        assert request.url.path.endswith('/search')
        assert f'ISSN:"{_ISSN}"' in params['query'] and 'NOT SRC:PPR' in params['query']
        assert 'FIRST_PDATE:[2024-01-01 TO 2024-12-31]' in params['query']
        assert '(TITLE_ABS:(learning OR inference))' in params['query']
        if params['cursorMark'] == '*':
            return _epmc_search([_epmc_article('211'), _epmc_article('212', serial='1932-6203')],
                                total=3, next_cursor='fixture-next')
        return httpx.Response(403)

    with provider_client('europe_pmc', interval=0, transport=httpx.MockTransport(respond)) as client:
        outcome = keyword_search(client, expression='TITLE_ABS:(learning OR inference)', issns=(_ISSN,),
            start=date(2024, 1, 1), end=date(2024, 12, 31), limit=None,
            batch=lambda records, count, total: saved.append(([record.external_ids.pmid for record in records], count, total)))
    assert outcome.reason == 'access_unavailable'
    assert saved == [(['211'], 2, 3)]


def test_europe_pmc_direct_doi_lookup_keeps_independent_preprint_and_publication():
    preprint = _epmc_article('PPR22', source='PPR', doi='10.1101/123456')
    preprint['commentCorrectionList'] = {'commentCorrection': [
        {'type': 'Preprint of', 'source': 'MED', 'id': '43', 'doi': '10.5555/formal'}]}
    saved = []

    def respond(request):
        assert request.url.params['query'] == 'DOI:"10.1101/123456" OR DOI:"10.5555/formal"'
        return _epmc_search([preprint, _epmc_article('43', doi='10.5555/formal')])

    with provider_client('europe_pmc', interval=0, transport=httpx.MockTransport(respond)) as client:
        outcome = exact_lookup(client, namespace='doi', identifiers=('10.1101/123456', '10.5555/formal'),
            batch=lambda records, *_: saved.extend(records))
    assert outcome.reason == 'exhausted'
    assert {item.publication_type: item.external_ids.doi for item in saved} == {
        'preprint': '10.1101/123456', 'journal': '10.5555/formal',
    }
    published, = [ref for ref in saved[0].related_ids if ref.relation == 'published']
    assert (published.record_id, published.peer_doi) == ('MED:43', '10.5555/formal')


@pytest.mark.parametrize(('direction', 'native_key'), [('references', 'reference'), ('citations', 'citation')])
def test_europe_pmc_native_relation_rows_are_resolved_only_by_exact_source_id(direction, native_key):
    native, batches = [], []

    def respond(request):
        path = request.url.path
        if path.endswith('/MED/43/' + direction):
            assert request.url.params['page'] == '1'
            return httpx.Response(200, json={'hitCount': 2, native_key + 'List': {native_key: [
                {'source': 'MED', 'id': '211', 'title': 'Matched', 'match': 'Y'},
                {'source': 'REF', 'title': 'Unmatched historical work', 'match': 'N'},
            ]}})
        assert path.endswith('/search') and request.url.params['query'] == '(SRC:MED AND EXT_ID:211)'
        return _epmc_search([_epmc_article('211')])

    with provider_client('europe_pmc', interval=0, transport=httpx.MockTransport(respond)) as client:
        outcome = relation_search(client, query_type='citation', direction=direction,
            namespace='europe_pmc', identifier='MED:43', limit=None,
            batch=lambda rows, count, total: batches.append((rows, count)),
            note=lambda count, unresolved, _truncated: native.append((count, list(unresolved))))
    assert outcome.reason == 'exhausted'
    assert sum(count for count, _ in native) == 2
    assert [item for _count, items in native for item in items] == [
        {'title': 'Unmatched historical work', 'relation': direction}]
    assert [(rows[0].title, count) for rows, count in batches] == [('Publication 211', 1)]


@pytest.mark.parametrize('limit, reason', [(1, 'limit_reached'), (None, 'upstream_failure')])
def test_europe_pmc_doi_relation_fallback_retains_unqualified_link(limit, reason):
    doi = '10.5555/unqualified-relation'
    preprint = _epmc_article('PPR80', source='PPR', doi=doi)
    published = _epmc_article('81', doi=doi)
    retrieved, references = [], []
    requests = []

    def respond(request):
        if request.url.path.endswith('/MED/43/references'):
            return httpx.Response(200, json={'hitCount': 1, 'referenceList': {'reference': [
                {'doi': doi, 'match': 'N'},
            ]}})
        assert request.url.params['query'] == f'DOI:"{doi}"'
        cursor = request.url.params['cursorMark']
        requests.append(cursor)
        if cursor == '*':
            return _epmc_search([preprint], total=2, next_cursor='publication')
        assert cursor == 'publication'
        return _epmc_search([published], total=2)

    with provider_client('europe_pmc', interval=0, transport=httpx.MockTransport(respond)) as client:
        outcome = relation_search(client, query_type='citation', direction='references', namespace='europe_pmc',
            identifier='MED:43', limit=limit, batch=lambda rows, count, _total: retrieved.append((rows, count)),
            note=lambda _count, unresolved, _truncated: references.extend(unresolved))
    assert outcome.reason == reason
    assert sum(count for _rows, count in retrieved) == (limit or 2)
    assert requests == (['*'] if limit else ['*', 'publication'])
    assert references == [{'relation': 'references', 'namespace': 'doi', 'identifier': doi}]
    assert [(row.external_ids.europe_pmc, row.external_ids.doi) for rows, _count in retrieved for row in rows] == (
        [('PPR:PPR80', None)] if limit else [('PPR:PPR80', None), ('MED:81', None)])


def _pubmed_xml(ids):
    return '<PubmedArticleSet>' + ''.join(
        f'<PubmedArticle><MedlineCitation><PMID>{pmid}</PMID><Article><ArticleTitle>Paper {pmid}</ArticleTitle>'
        '</Article></MedlineCitation></PubmedArticle>' for pmid in ids) + '</PubmedArticleSet>'


def test_pubmed_similar_preserves_elink_rank_when_efetch_reorders():
    retrieved, links = [], []

    def respond(request):
        if request.url.path.endswith('/elink.fcgi'):
            assert request.url.params['linkname'] == 'pubmed_pubmed'
            return httpx.Response(200, text='''<eLinkResult><LinkSet><DbFrom>pubmed</DbFrom><IdList><Id>11</Id></IdList>
              <LinkSetDb><DbTo>pubmed</DbTo><LinkName>pubmed_pubmed</LinkName>
              <Link><Id>11</Id></Link><Link><Id>13</Id></Link><Link><Id>12</Id></Link>
              </LinkSetDb></LinkSet></eLinkResult>''')
        assert request.url.path.endswith('/efetch.fcgi')
        return httpx.Response(200, text=_pubmed_xml(['12', '13']))

    with provider_client('pubmed', interval=0, transport=httpx.MockTransport(respond)) as client:
        outcome = relation_search(client, query_type='related', direction=None,
            namespace='pmid', identifier='11', limit=None,
            batch=lambda rows, *_: retrieved.extend(row.external_ids.pmid for row in rows),
            note=lambda count, _facts, _truncated: links.append(count))
    assert outcome.reason == 'exhausted'
    assert retrieved == ['13', '12']
    assert sum(links) == 2


@pytest.mark.parametrize('platform', ['biorxiv', 'medrxiv'])
def test_native_date_pages_keep_versions_under_one_preprint_identity(platform):
    def row(version):
        return {'doi': '10.64898/123456', 'server': platform, 'date': f'2026-10-0{version}',
                'version': str(version), 'category': 'biostatistics', 'title': 'A longitudinal preprint',
                'jatsxml': 'https://example.com/metadata.xml', 'published': '10.5555/published'}

    def response(request):
        assert f'/details/{platform}/2026-10-01/2026-10-31/' in request.url.path
        offset = int(request.url.path.split('/')[-2])
        assert request.url.params['category'] == 'biostatistics'
        return httpx.Response(200, json={'messages': [
            {'status': 'ok', 'category': 'biostatistics', 'cursor': str(offset), 'count': 1, 'total': '2'},
        ], 'collection': [row(offset + 1)]})

    with provider_client(platform, interval=0, transport=httpx.MockTransport(response)) as client:
        fetched = []
        outcome = keyword_search(client, expression=None, issns=(),
            start=date(2026, 10, 1), end=date(2026, 10, 31), limit=None, scope='preprint',
            category='biostatistics', batch=lambda rows, *_: fetched.extend(rows))
    assert outcome.reason == 'exhausted'
    assert {item.external_ids.doi for item in fetched} == {'10.64898/123456'}
    assert [(item.provenance.version, item.dates[0].first_version) for item in fetched] == [('1', True), ('2', False)]
    assert all(item.provenance.pdf_url is None and item.source_identity.platform == platform for item in fetched)
    assert fetched[1].provenance.landing_url == f'https://www.{platform}.org/content/10.64898/123456v2'
    assert all(item.related_ids[0].relation == 'published' for item in fetched)


def test_arxiv_mcp_stages_and_selects_without_a_followed_journal(tmp_path):
    feed = '''<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom"
        xmlns:os="http://a9.com/-/spec/opensearch/1.1/">
      <os:totalResults>1</os:totalResults><os:startIndex>0</os:startIndex>
      <entry><id>https://arxiv.org/abs/2401.12345v3</id><title>Example preprint</title>
        <published>2024-01-01T10:15:00Z</published><updated>2024-02-01T10:15:00Z</updated>
        <arxiv:doi>10.5555/published</arxiv:doi><category term="stat.ML"/>
        <arxiv:primary_category term="stat.ML"/>
        <link rel="related" type="application/pdf" href="https://arxiv.org/pdf/2401.12345v3"/>
      </entry></feed>'''

    def respond(request):
        assert request.url.host == 'export.arxiv.org'
        assert 'cat:stat.ML' in request.url.params['search_query']
        assert 'submittedDate:[202401010000 TO 202401312359]' in request.url.params['search_query']
        assert request.url.params['sortBy'] == 'submittedDate'
        return httpx.Response(200, text=feed)

    with research_server(tmp_path, respond, provider='arxiv', followed=False) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                target = await _new_target(session)
                start = await call(session, 'search', target=target, query={'query_type': 'keyword',
                    'provider': 'arxiv', 'category': 'stat.ML', 'sort_by': 'submittedDate',
                    'from_date': '2024-01-01', 'to_date': '2024-01-31'})
                search_id = start['search_id']
                history = await settled_search(session, target, search_id)
                assert (history['retrieved_count'], history['identified_count'], history['new_count']) == (1, 1, 1)
                result = await research_read(session, 'new_records', **target, search_id=search_id)
                [row] = result['items']
                selection = await call(session, 'screen', target=target,
                    request={'action': 'select', 'records': [{'staging_id': row['staging_id']}]})
                detail = (await research_read(session, 'paper', **target, paper_id=selection['items'][0]['paper_id'],
                    fields=['sources', 'relations', 'terms', 'dates']))['paper']
                metadata = detail['metadata']
                assert metadata['source_identity'] == {'kind': 'platform', 'platform': 'arxiv'}
                assert metadata['sources'][0]['pdf_url'] == 'https://arxiv.org/pdf/2401.12345v3'
                assert any(item['relation'] == 'published' and item['record_id'] == '10.5555/published'
                           for item in metadata['preprint_relations'])
                assert metadata['indexed_terms'][0]['identifier'] == 'stat.ML'
                assert {(row['version'], row['first_version']) for row in metadata['preprint_evidence']} == {
                    ('v1', True), ('v3', False)}

        asyncio.run(exercise())


async def _new_target(session):
    created = await call(session, 'create_workspace', name='Native evidence', repository_id=None)
    return {'repository_id': created['repository_id'], 'workspace_id': created['workspace']['id']}


def test_opencitations_mcp_has_relationships_and_no_paper_provider(tmp_path):
    requests = []
    cited = [f'pmid:{number}' for number in range(200, 251)]

    def respond(request):
        requests.append(request.url)
        assert request.url.host == 'api.opencitations.net'
        return httpx.Response(200, json=[
            {'oci': '12-13', 'citing': 'pmid:111', 'cited': 'omid:br/13'},
            {'oci': '12-14', 'citing': 'pmid:111', 'cited': ' '.join(cited)},
        ])

    with research_server(tmp_path, respond, provider='opencitations', followed=False) as (ui, csrf):
        access = mcp_action(ui, csrf, 'enable')

        async def exercise():
            async with mcp_session(access) as session:
                target = await _new_target(session)
                receipt = await call(session, 'search', target=target, query={'query_type': 'citation',
                    'provider': 'opencitations', 'namespace': 'pmid', 'identifier': '111', 'direction': 'references'})
                search_id = receipt['search_id']
                history = await settled_search(session, target, search_id)
                assert history['reason'] == 'exhausted'
                assert (history['relation_count'], history['retrieved_count'], history['new_count']) == (2, 0, 0)
                relations = await research_read(session, 'relation_facts', **target, search_id=search_id)
                assert [item['oci'] for item in relations['items']] == ['12-13', '12-14']
                assert relations['items'][0]['identifiers'] == [{'namespace': 'omid', 'identifier': 'br/13'}]
                assert relations['items'][1]['identifiers'] == [
                    {'namespace': 'pmid', 'identifier': item.removeprefix('pmid:')} for item in cited]
                assert (await research_read(session, 'staging', **target))['items'] == []

        asyncio.run(exercise())
    assert len(requests) == 1
