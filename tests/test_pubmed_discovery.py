"""Merged native PubMed discovery and capability-aware exact metadata batches."""
from datetime import date

import httpx
import pytest

from allfold.application.provider_search import exact_lookup, keyword_search
from allfold.providers.integrated import Cancelled, DiscoveryClient, SourceScope

A = SourceScope('journal', 'Journal A', 'a', ('0006-341X',))
B = SourceScope('journal', 'Journal B', 'b', ('0090-5364',))


def article(pmid, issn, doi=None):
    identity = f'<ArticleId IdType="doi">{doi}</ArticleId>' if doi else ''
    return f'''<PubmedArticle><MedlineCitation><PMID>{pmid}</PMID><Article>
    <Journal><ISSN>{issn}</ISSN><Title>Native Journal</Title><JournalIssue><PubDate><Year>2026</Year><Month>Oct</Month></PubDate></JournalIssue></Journal>
    <ArticleTitle>Native <i>causal</i> title</ArticleTitle><Abstract><AbstractText Label="METHODS">Study abstract</AbstractText></Abstract>
    <AuthorList><Author><LastName>Smith</LastName><ForeName>Ada</ForeName></Author></AuthorList>
    <ArticleDate DateType="Electronic"><Year>2026</Year><Month>10</Month><Day>03</Day></ArticleDate>
    </Article></MedlineCitation><PubmedData><ArticleIdList><ArticleId IdType="pubmed">{pmid}</ArticleId>{identity}</ArticleIdList>
    <History><PubMedPubDate PubStatus="received"><Year>2026</Year><Month>04</Month><Day>02</Day></PubMedPubDate><PubMedPubDate PubStatus="accepted"><Year>2026</Year><Month>09</Month><Day>12</Day></PubMedPubDate></History></PubmedData></PubmedArticle>'''


def search(client, *, issns=A.issns, start=date(2026, 10, 1), end=date(2026, 10, 31),
           limit=100, batch=lambda *_: None):
    return keyword_search(client, expression='causal[tiab]', issns=issns,
                          start=start, end=end, limit=limit, batch=batch)


def test_native_history_fetch_preserves_pmid_only_bibliography_and_raw_batch_count():
    calls, pages = [], []
    def response(request):
        calls.append(request.url)
        if request.url.path.endswith('esearch.fcgi'):
            assert request.url.params['retmax'] == '2'
            return httpx.Response(200, json={'esearchresult': {
                'count':'500000', 'idlist':['41','42'], 'webenv':'fixture-history', 'querykey':'1'}})
        assert request.url.params['WebEnv'] == 'fixture-history'
        assert request.url.params['query_key'] == '1'
        assert request.url.params['retmax'] == '1'
        index = int(request.url.params['retstart'])
        rows = article(str(41 + index), A.issns[0] if index == 0 else B.issns[0], '10.5555/a' if index == 0 else None)
        return httpx.Response(200, text='<PubmedArticleSet>' + rows + '</PubmedArticleSet>')

    with DiscoveryClient('pubmed', transport=httpx.MockTransport(response), interval=0, page_size=1) as client:
        result = search(client, issns=(*A.issns, *B.issns), limit=2, batch=lambda *values: pages.append(values))

    assert (result.reason, result.matched_total) == ('limit_reached', 500000)
    assert len(calls) == 3
    [[record_a], [record_b]] = [page[0] for page in pages]
    assert [record.external_ids.pmid for record in (record_a, record_b)] == ['41', '42']
    assert record_b.external_ids.doi is None
    assert record_a.title == 'Native causal title'
    assert record_a.authors[0].name == 'Ada Smith'
    assert record_a.abstract == 'METHODS: Study abstract'
    assert {d.kind.value for d in record_a.dates} == {'received','accepted','published','published-online'}
    assert [(count, total) for _, count, total in pages] == [(1, 500000), (1, 500000)]


def test_pubmed_short_fetch_retains_bound_sibling_and_stops_without_skipping():
    calls, pages = [], []
    def response(request):
        calls.append(request.url)
        if request.url.path.endswith('esearch.fcgi'):
            return httpx.Response(200,json={'esearchresult':{'count':'3','idlist':['41','42','43'],
                'webenv':'fixture','querykey':'1'}})
        return httpx.Response(200,text='<PubmedArticleSet>'+article('41',A.issns[0])+'</PubmedArticleSet>')
    with DiscoveryClient('pubmed', transport=httpx.MockTransport(response), interval=0, page_size=2) as client:
        result = search(client, batch=lambda *values: pages.append(values))
    assert result.reason == 'upstream_failure' and 'shortened batch' in result.detail
    assert [(rows[0].external_ids.pmid, count) for rows, count, _ in pages] == [('41', 1)]
    assert len(calls) == 2


def test_pubmed_invalid_and_out_of_scope_articles_consume_the_raw_quota():
    pages = []
    def respond(request):
        if request.url.path.endswith('esearch.fcgi'):
            assert request.url.params['retmax'] == '3'
            return httpx.Response(200, json={'esearchresult': {
                'count': '10', 'idlist': ['41', '42', '43'], 'webenv': 'history', 'querykey': '1',
            }})
        assert request.url.params['retmax'] == '3'
        xml = article('41', A.issns[0]) + article('42', B.issns[0]) + '<PubmedArticle />'
        return httpx.Response(200, text=f'<PubmedArticleSet>{xml}</PubmedArticleSet>')

    with DiscoveryClient('pubmed', interval=0, transport=httpx.MockTransport(respond)) as client:
        result = search(client, limit=3, batch=lambda *values: pages.append(values))
    assert result.reason == 'limit_reached' and result.matched_total == 10 and result.detail
    [(records, retrieved, total)] = pages
    assert [row.external_ids.pmid for row in records] == ['41']
    assert (retrieved, total) == (3, 10)


def test_pubmed_http_200_application_error_never_becomes_empty_or_leaks_key():
    for body in (
        {'error': 'synthetic-secret-key'},
        {'esearchresult': {'count': '0', 'idlist': [], 'errorlist': {
            'phrasesnotfound': [A.issns[0], 'synthetic-secret-key']}}},
        {'esearchresult': {'count': '0', 'idlist': [], 'errorlist': {
            'phrasesnotfound': [A.issns[0]], 'fieldsnotfound': ['ISSN']}}},
        {'esearchresult': {'count': '0', 'idlist': [], 'errorlist': {'phrasesnotfound': A.issns[0]}}},
    ):
        with DiscoveryClient('pubmed',api_key='synthetic-secret-key',transport=httpx.MockTransport(lambda _:httpx.Response(200,json=body)),interval=0) as client:
            result = search(client)
        assert result.reason == 'upstream_failure' and 'synthetic-secret-key' not in repr(result)
        assert 'Entrez' in result.detail


@pytest.mark.parametrize('error_location', ['unindexed', 'outer', 'esearchresult'])
@pytest.mark.parametrize('count', [0, 1])
def test_pubmed_empty_errors_or_unindexed_issn_do_not_discard_valid_results(error_location, count):
    calls, pages = [], []
    def response(request):
        calls.append(request.url.path)
        if request.url.path.endswith('esearch.fcgi'):
            assert f'{B.issns[0]}[ISSN]' in request.url.params['term']
            data = {'count': str(count), 'idlist': ['41'] if count else [], 'webenv': 'fixture', 'querykey': '1'}
            body = {'esearchresult': data}
            if error_location == 'unindexed':
                data['errorlist'] = {'phrasesnotfound': [B.issns[0]], 'fieldsnotfound': []}
            else:
                (body if error_location == 'outer' else data)['errorlist'] = {'phrasesnotfound': [], 'fieldsnotfound': []}
            return httpx.Response(200, json=body)
        assert request.url.params['WebEnv'] == 'fixture'
        return httpx.Response(200, text='<PubmedArticleSet>' + article('41', A.issns[0]) + '</PubmedArticleSet>')
    with DiscoveryClient('pubmed', transport=httpx.MockTransport(response), interval=0) as client:
        result = search(client, issns=(*A.issns, *B.issns), batch=lambda *values: pages.append(values))
    assert result.reason == ('exhausted' if count else 'zero_matches')
    assert result.matched_total == count and result.detail is None
    assert len(pages) == count and len(calls) == 1 + count


def test_pubmed_summary_v2_dates_are_independent_and_fetch_is_stronger_capability():
    calls = []
    def response(request):
        calls.append(request)
        if request.url.path.endswith('efetch.fcgi'):
            return httpx.Response(200,text='<PubmedArticleSet>'+article('41',A.issns[0])+'</PubmedArticleSet>')
        return httpx.Response(200,json={'errorlist':{'phrasesnotfound':[], 'fieldsnotfound':[]},
            'result':{'uids':['41'],'41':{'uid':'41','title':'Summary title','pubdate':'2026 Oct',
            'epubdate':'2026 Sep 30','history':[{'pubstatus':'received','date':'2026/03/01 00:00'},
            {'pubstatus':'accepted','date':'2026 Sep 10 00:00'},{'pubstatus':'entrez','date':'2026 Oct 2 00:00'}],
            'references':[{'reftype':'PreprintIn','pmid':'40'}]}}})
    with DiscoveryClient('pubmed',transport=httpx.MockTransport(response),interval=0) as client:
        summary = client.lookup_many('pmid',['41'],capability='summary')
        fetched = client.lookup_many('pmid',['41'],capability='fetch')
        repeated = client.lookup_many('pmid',['41'],capability='summary')
    assert summary.status == 'complete' and {event.kind.value for event in summary.records[0].dates} == {'received','accepted','published-online','published'}
    assert summary.records[0].publication_date == '2026-10'
    assert summary.records[0].related_ids[0].relation == 'preprint'
    assert repeated.records == fetched.records and len(calls)==2


def test_pubmed_anonymous_and_keyed_pacing_are_optional_and_cancel_stops_dispatch():
    from threading import Event
    from test_provider_resilience import Clock

    for key, expected in ((None, 0.35), ('synthetic-key', 0.11)):
        calls, clock = [], Clock()

        def respond(request):
            calls.append(clock.now)
            return httpx.Response(200, json={})

        with DiscoveryClient('pubmed', api_key=key, transport=httpx.MockTransport(respond),
                             **clock.options()) as client:
            client.request('/esearch.fcgi', {})
            client.request('/esearch.fcgi', {})
        assert calls == pytest.approx([100, 100 + expected])

    cancel = Event()
    cancel.set()
    with DiscoveryClient('pubmed', cancel_event=cancel, transport=httpx.MockTransport(
            lambda _: pytest.fail('Canceled lookup dispatched'))) as cancelled:
        with pytest.raises(Cancelled):
            search(cancelled)


def test_direct_formal_pmid_survives_merged_work_with_preprint_pmid():
    from allfold.canonicalize import canonicalize_records
    from allfold.providers.pubmed import fetch_records
    formal_doi = '10.1093/nar/gkag979'
    formal, = fetch_records('<PubmedArticleSet>'+article('42908400',A.issns[0],formal_doi)+'</PubmedArticleSet>')
    with DiscoveryClient('openalex',transport=httpx.MockTransport(lambda _:httpx.Response(200,json={}))) as client:
        merged = client.normalize({'id':'https://openalex.org/W7223175244','doi':formal_doi,'title':'Merged Work',
            'ids':{'pmid':'https://pubmed.ncbi.nlm.nih.gov/42239170/'},'type':'article'},A)
    paper, = canonicalize_records((merged,formal)).papers
    assert paper.external_ids.model_dump()['pmid'] == '42908400'
    assert paper.external_ids.doi == formal_doi and paper.external_ids.openalex == 'https://openalex.org/W7223175244'
    assert any(ref.provider=='pmid' and ref.record_id=='42239170' for ref in merged.related_ids)


@pytest.mark.parametrize('search, rows, expected', [
    (['43', '42'], {'42': '10.1093/bioinformatics/btag793', '43': '10.5555/second'}, '42'),
    (['42', '43'], {'42': '10.1093/bioinformatics/btag793', '43': '10.1093/bioinformatics/btag793'}, 'conflict'),
    (['42'], {'42': '10.5555/unrequested'}, 'conflict'),
    (['42', '43'], {'42': '10.1093/bioinformatics/btag793'}, 'incomplete'),
    (['42', '42'], {'42': '10.1093/bioinformatics/btag793'}, 'incomplete'),
    ([], {}, None),
])
def test_pubmed_resolves_only_direct_unambiguous_dois_in_complete_batches(search, rows, expected):
    from allfold.providers.integrated import DiscoveryError, IdentityMismatch
    target, other = '10.1093/bioinformatics/btag793', '10.5555/second'
    calls = []
    def response(request):
        calls.append(request)
        if request.url.path.endswith('esearch.fcgi'):
            assert request.url.params['term'] == f'"{target}"[aid] OR "{other}"[aid]'
            return httpx.Response(200, json={'esearchresult': {'count': str(len(search)), 'idlist': search}})
        assert request.url.path.endswith('esummary.fcgi')
        assert set(request.url.params['id'].split(',')) == set(search)
        return httpx.Response(200, json={'result': {'uids': list(rows), **{
            pmid: {'uid': pmid, 'articleids': [{'idtype': 'doi', 'value': doi}],
                'history': [{'pubstatus': 'received', 'date': '2026/01/06'},
                    {'pubstatus': 'entrez', 'date': '2026/09/01'}]}
            for pmid, doi in rows.items()}}})
    with DiscoveryClient('pubmed', transport=httpx.MockTransport(response), interval=0) as client:
        matches = client.resolve_pubmed_dois((f'https://doi.org/{target.upper()}', other, target))
        value = matches[target]
        if expected == 'conflict':
            assert isinstance(value, IdentityMismatch)
        elif expected == 'incomplete':
            assert isinstance(value, DiscoveryError)
        elif expected is None:
            assert value == ()
        else:
            match, = value
            assert match.external_ids.pmid == expected and match.external_ids.doi == target
            assert [date.kind.value for date in match.dates] == ['received']
            reused = client.lookup_many('pmid', [expected], capability='summary')
            assert reused.records == value
    assert len(calls) == (1 if not search or len(set(search)) != len(search) else 2)


def test_pubmed_doi_batches_respect_transport_limit_and_stop_on_cancel():
    from threading import Event
    from urllib.parse import parse_qs

    from allfold.providers.integrated import Cancelled, DiscoveryError

    dois = [f'10.5555/article{i:03d}' for i in range(230)]
    invalid = '10.5555/query"[Title]'
    for stop in (False, True):
        cancel, calls = Event(), []

        def handler(request):
            assert request.method == 'POST' and not request.url.query
            fields = parse_qs(request.content.decode())
            assert fields['api_key'] == ['synthetic-key']
            assert len(request.content) < 6000
            calls.append(fields['term'][0])
            if stop and len(calls) == 2:
                cancel.set()
            return httpx.Response(200, json={'esearchresult': {'count': '0', 'idlist': []}})

        with DiscoveryClient('pubmed', api_key='synthetic-key', cancel_event=cancel, interval=0,
                transport=httpx.MockTransport(handler)) as client:
            values = client.resolve_pubmed_dois([*dois, invalid])
        assert isinstance(values[invalid], DiscoveryError)
        assert calls == [' OR '.join(f'"{doi}"[aid]' for doi in dois[offset:offset + 100])
            for offset in ([0, 100] if stop else [0, 100, 200])]
        assert all(values[doi] == () for doi in dois[:100])
        if stop:
            assert isinstance(values[dois[100]], Cancelled) and dois[200] not in values
        else:
            assert all(values[doi] == () for doi in dois)


def test_pubmed_doi_resolution_fetches_missing_direct_doi_and_retains_summary_history():
    doi = '10.5555/formal'
    calls = []

    def handler(request):
        path = request.url.path.rsplit('/', 1)[-1]
        calls.append(path)
        if path == 'esearch.fcgi':
            return httpx.Response(200, json={'esearchresult': {'count': '2', 'idlist': ['41', '42']}})
        if path == 'esummary.fcgi':
            return httpx.Response(200, json={'result': {'uids': ['41', '42'],
                '41': {'uid': '41', 'pubtype': ['Preprint'], 'articleids': [{'idtype': 'doi', 'value': doi}]},
                '42': {'uid': '42', 'history': [{'pubstatus': 'received', 'date': '2026/01/06'}]}}})
        assert request.url.params['id'] == '42'
        xml = article('42', A.issns[0], doi).split('<History>')[0] + '</PubmedData></PubmedArticle>'
        return httpx.Response(200, text='<PubmedArticleSet>' + xml + '</PubmedArticleSet>')

    with DiscoveryClient('pubmed', interval=0, transport=httpx.MockTransport(handler)) as client:
        matches = client.resolve_pubmed_dois((doi,))
        resolved, = matches[doi]
        fetched = client.lookup_many('pmid', ['42'], capability='fetch')
        assert fetched.records == (resolved,)
    assert resolved.external_ids.pmid == '42'
    assert [(date.month, date.day) for date in resolved.dates if date.kind.value == 'received'] == [(1, 6)]
    assert calls == ['esearch.fcgi', 'esummary.fcgi', 'efetch.fcgi']


@pytest.mark.parametrize('capability', ['summary', 'fetch'])
@pytest.mark.parametrize('outcome', ['cancelled', 'conflict', 'http_failure'])
def test_pubmed_doi_resolution_preserves_exact_request_outcomes(capability, outcome):
    from threading import Event

    from allfold.providers.integrated import Cancelled, IdentityMismatch, ProviderHTTPError

    doi, pmid = '10.5555/formal', '42'
    cancel = Event()
    calls = []

    def respond(request):
        path = request.url.path.rsplit('/', 1)[-1]
        calls.append(path)
        if path == 'esearch.fcgi':
            return httpx.Response(200, json={'esearchresult': {'count': '1', 'idlist': [pmid]}})
        if path == 'esummary.fcgi' and capability == 'fetch':
            return httpx.Response(200, json={'result': {'uids': [pmid], pmid: {'uid': pmid}}})
        if outcome == 'cancelled':
            cancel.set()
            return httpx.Response(200, json={})
        if outcome == 'http_failure':
            return httpx.Response(400)
        if capability == 'fetch':
            return httpx.Response(200, text='<PubmedArticleSet>' +
                article('43', A.issns[0], doi) + '</PubmedArticleSet>')
        return httpx.Response(200, json={'result': {'uids': [pmid], pmid: {
            'uid': pmid, 'articleids': [{'idtype': 'doi', 'value': doi},
                {'idtype': 'doi', 'value': '10.5555/other'}]}}})

    with DiscoveryClient('pubmed', interval=0, cancel_event=cancel, transport=httpx.MockTransport(respond)) as client:
        result = client.resolve_pubmed_dois((doi,))[doi]
    assert isinstance(result, {'cancelled': Cancelled, 'conflict': IdentityMismatch,
        'http_failure': ProviderHTTPError}[outcome])
    assert calls == ['esearch.fcgi', 'esummary.fcgi'] + (['efetch.fcgi'] if capability == 'fetch' else [])


def test_successful_pubmed_summary_can_follow_an_unavailable_fetch():
    def respond(request):
        if request.url.path.endswith('efetch.fcgi'):
            return httpx.Response(404)
        assert request.url.path.endswith('esummary.fcgi')
        return httpx.Response(200, json={'result': {'uids': ['42'], '42': {'uid': '42',
            'history': [{'pubstatus': 'received', 'date': '2026/01/06'}]}}})

    with DiscoveryClient('pubmed', interval=0, transport=httpx.MockTransport(respond)) as client:
        assert client.lookup_many('pmid', ('42',), capability='fetch').status == 'failed'
        summary = client.lookup_many('pmid', ('42',), capability='summary')
    assert summary.status == 'complete'
    record, = summary.records
    assert [(item.kind.value, item.day) for item in record.dates] == [('received', 6)]


@pytest.mark.parametrize('parent_changed', [True, False])
def test_split_window_checks_distinct_child_pmids_and_parent_sample(parent_changed):
    left = [str(i) for i in range(1, 5002)]
    right = [str(i) for i in range(5001, 10001)]  # PMID 5001 has both publication dates.
    parent = ['156000'] if parent_changed else ['1']
    seen, raw_counts, retmaxes = [], [], []

    def response(request):
        params = request.url.params
        size = int(params['retmax'])
        if request.url.path.endswith('/esearch.fcgi'):
            retmaxes.append(size)
            term = params['term']
            if '2026/10/01:2026/10/02[dp]' in term:
                assert size == 1
                count, ids, history = 10000, parent, ''
            elif '2026/10/01:2026/10/01[dp]' in term:
                count, ids, history = len(left), left, 'left'
            else:
                assert '2026/10/02:2026/10/02[dp]' in term
                count, ids, history = len(right), right, 'right'
            return httpx.Response(200, json={'esearchresult': {
                'count': str(count), 'idlist': ids[:size], 'webenv': history, 'querykey': '1'}})
        ids = left if params['WebEnv'] == 'left' else right
        start = int(params['retstart'])
        rows = ''.join(f'<PubmedArticle><MedlineCitation><PMID>{pmid}</PMID><Article>'
                       '<Journal><ISSN>0006-341X</ISSN></Journal></Article></MedlineCitation></PubmedArticle>'
                       for pmid in ids[start:start + size])
        return httpx.Response(200, text=f'<PubmedArticleSet>{rows}</PubmedArticleSet>')

    def batch(rows, count, _total):
        seen.extend(row.external_ids.pmid for row in rows)
        raw_counts.append(count)

    with DiscoveryClient('pubmed', interval=0, transport=httpx.MockTransport(response)) as client:
        result = search(client, end=date(2026, 10, 2), limit=None, batch=batch)
    assert set(seen) == set(left) | set(right)
    assert len(seen) == sum(raw_counts) == len(left) + len(right)
    assert result.reason == ('upstream_failure' if parent_changed else 'exhausted')
    assert result.matched_total == (None if parent_changed else 10000)
    assert retmaxes == [1, 1, 5001, 1, 5000]


def test_pubmed_exact_results_are_not_restricted_to_a_followed_issn():
    pages = []
    def respond(request):
        assert request.url.path.endswith('/efetch.fcgi')
        assert request.url.params['id'] == '18672'
        return httpx.Response(200, text='<PubmedArticleSet>' + article('18672', B.issns[0]) + '</PubmedArticleSet>')

    with DiscoveryClient('pubmed', interval=0, transport=httpx.MockTransport(respond)) as client:
        outcome = exact_lookup(client, namespace='pmid', identifiers=('https://pubmed.ncbi.nlm.nih.gov/18672/',),
                               batch=lambda *values: pages.append(values))
    assert outcome.reason == 'exhausted'
    [(rows, count, _)] = pages
    assert count == 1 and rows[0].journal_issns == B.issns


def test_overlapping_issn_history_sets_keep_native_updates_for_the_same_pmid():
    from test_provider_retrieval_limits import _issn

    first, last = A.issns[0], B.issns[0]
    issns = (first, *(_issn(9900000 + offset) for offset in range(117)), last)
    batches, fetched_scopes = [], []

    def respond(request):
        if request.url.path.endswith('esearch.fcgi'):
            term = request.url.params['term']
            matches = [value for value in (first, last) if f'{value}[ISSN]' in term]
            return httpx.Response(200, json={'esearchresult': {
                'count': str(int(bool(matches))), 'idlist': ['41'] if matches else [],
                'webenv': matches[0] if matches else 'empty', 'querykey': '1',
            }})
        scope = request.url.params['WebEnv']
        fetched_scopes.append(scope)
        row = article('41', first).replace('</MedlineCitation>',
            f'<MedlineJournalInfo><ISSNLinking>{last}</ISSNLinking></MedlineJournalInfo></MedlineCitation>')
        if scope == last:
            row = row.replace('Study abstract', 'Added evidence')
        return httpx.Response(200, text=f'<PubmedArticleSet>{row}</PubmedArticleSet>')

    with DiscoveryClient('pubmed', interval=0, transport=httpx.MockTransport(respond)) as client:
        result = search(client, issns=issns, limit=None, batch=lambda *values: batches.append(values))

    assert fetched_scopes == [first, last]
    assert [count for _, count, _ in batches] == [1, 1]
    assert [[(row.external_ids.pmid, row.abstract) for row in rows] for rows, _, _ in batches] == [
        [('41', 'METHODS: Study abstract')], [('41', 'METHODS: Added evidence')],
    ]
    assert (result.reason, result.matched_total) == ('exhausted', None)
