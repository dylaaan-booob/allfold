"""Native OpenAlex keyword batches and independent necessary Work lookup."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Event

import httpx
import pytest

from allfold.application.provider_search import keyword_search
from allfold.providers.integrated import Cancelled, DiscoveryClient, SourceScope

A = SourceScope('journal','Journal A','a',('0006-341X','1541-0420'))
B = SourceScope('journal','Journal B','b',('0090-5364',))


def work(number, issns=('0006-341X',), **fields):
    return {'id':f'https://openalex.org/W{number}', 'doi':f'https://doi.org/10.5555/{number}',
        'title':f'Native title {number}', 'publication_date':'2026-10-03',
        'primary_location':{'source':{'id':'https://openalex.org/S1','display_name':'Native Journal','type':'journal','issn':list(issns)}},
        'authorships':[{'author':{'display_name':'A. Author'}}], 'locations':[], **fields}


def search(client, *, issns=A.issns, expression='causal', batch=lambda *_: None):
    return keyword_search(client, expression=expression, issns=issns, start=date(2026, 10, 1),
                          end=date(2026, 10, 31), limit=None, batch=batch)


def test_native_issn_scope_and_wildcard_request_preserve_bibliographic_journal():
    calls, pages = [], []
    def response(request):
        calls.append(request)
        assert request.url.path == '/works'
        params = request.url.params
        assert params['corpus'] == 'core' and params['cursor'] == '*'
        assert 'primary_location.source.issn:0006-341X|1541-0420|0090-5364' in params['filter']
        assert 'primary_location.source.type:journal' in params['filter']
        assert params['search.exact'] == 'causal AND statist*'
        return httpx.Response(200,json={'meta':{'count':2,'next_cursor':None},'results':[work(2,B.issns),work(1)]})
    with DiscoveryClient('openalex', transport=httpx.MockTransport(response), interval=0) as client:
        result = search(client, issns=(*A.issns, *B.issns), expression='causal AND statist*',
                        batch=lambda *values: pages.append(values))
    assert (result.reason, result.matched_total) == ('exhausted', 2)
    assert len(calls) == 1
    [(rows, count, _)] = pages
    assert count == 2
    assert [(row.external_ids.doi, row.journal_issns) for row in rows] == [
        ('10.5555/2', B.issns), ('10.5555/1', ('0006-341X',)),
    ]


def test_exact_batch_maps_location_doi_completes_locations_and_isolates_preprint_pmid():
    calls = []
    formal, preprint = '10.1093/nar/gkag979','10.1101/2026.09.01.123456'
    def response(request):
        calls.append(request)
        row = work(7223175244,doi='https://doi.org/'+formal, ids={'pmid':'https://pubmed.ncbi.nlm.nih.gov/42239170/'},locations_count=2,
            locations=[{'landing_page_url':'https://doi.org/'+formal}])
        if request.url.path == '/works/W7223175244':
            row['locations'].append({'landing_page_url':'https://www.biorxiv.org/content/'+preprint+'v1'})
            return httpx.Response(200,json=row)
        return httpx.Response(200,json={'meta':{'count':1},'results':[row]})
    with DiscoveryClient('openalex',transport=httpx.MockTransport(response),interval=0) as client:
        result = client.lookup_many('doi',[formal,preprint])
        repeated = client.lookup_many('openalex',['W7223175244'])
    assert result.status == 'complete' and len(result.records) == 1
    record = result.records[0]
    assert record.external_ids.model_dump().get('pmid') is None
    assert any(ref.provider == 'pmid' and ref.record_id == '42239170' and ref.relation is None for ref in record.related_ids)
    assert any(ref.provider == 'biorxiv' for ref in record.associations)
    assert len(record.locations) == 2 and len(result.bindings) == 2
    assert repeated.records == result.records and len(calls) == 2


def test_anonymous_pagination_reports_provider_limit_and_keeps_first_page():
    pages = []
    with DiscoveryClient('openalex', interval=0, transport=httpx.MockTransport(lambda _: httpx.Response(200,
        json={'meta':{'count':2,'next_cursor':'second'},'results':[work(1)]}))) as client:
        result = search(client, batch=lambda *values: pages.append(values))
    assert result.reason == 'provider_limit' and result.matched_total == 2
    assert len(pages) == 1 and pages[0][1] == 1
    assert 'API key' in result.detail


def test_concurrent_identical_exact_batches_share_one_request_and_cache_empty():
    entered, release, calls = Event(), Event(), []
    def response(request):
        calls.append(request); entered.set(); assert release.wait(5)
        return httpx.Response(200,json={'meta':{'count':1},'results':[work(1)]})
    with DiscoveryClient('openalex',interval=0,transport=httpx.MockTransport(response)) as client, ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(client.lookup_many,'doi',['10.5555/1','10.5555/missing'])
        assert entered.wait(5)
        second = pool.submit(client.lookup_many,'doi',['10.5555/1','10.5555/missing'])
        release.set()
        assert first.result().records == second.result().records
        assert client.cached_lookup('doi','10.5555/missing') == ()
    assert len(calls) == 1


def test_exact_pagination_failure_keeps_verified_records_and_caches_missing_target_failure():
    calls = []
    with DiscoveryClient('openalex',api_key='synthetic-key',interval=0,transport=httpx.MockTransport(lambda request:
        calls.append(request) or httpx.Response(200,json={'meta':{'count':2},'results':[work(2)]}))) as client:
        first = client.lookup_many('doi',['10.5555/1','10.5555/2'])
        repeated = client.lookup_many('doi',['10.5555/1','10.5555/2'])
        assert isinstance(client.cached_lookup('doi','10.5555/1'),Exception)
    assert first.status == repeated.status == 'partial'
    assert [record.external_ids.doi for record in first.records] == ['10.5555/2']
    assert first.records == repeated.records and len(calls)==1
    assert any('pagination ended' in value for value in first.limitations)


def test_truncated_locations_with_wrong_singleton_identity_fail_without_binding_or_replay():
    calls = []
    def response(request):
        calls.append(request)
        if request.url.path == '/works/W1':
            return httpx.Response(200,json=work(2))
        return httpx.Response(200,json={'meta':{'count':1},'results':[work(1,locations_count=2)]})
    with DiscoveryClient('openalex',interval=0,transport=httpx.MockTransport(response)) as client:
        first = client.lookup_many('doi',['10.5555/1'])
        repeated = client.lookup_many('doi',['10.5555/1'])
    assert first.status == repeated.status == 'failed' and not first.records and not first.bindings
    assert 'another Work identity' in first.limitations[0] and len(calls)==2


def test_keyword_search_does_not_wait_for_necessary_detail_completion():
    singleton_entered, release = Event(), Event()
    batches = []

    def respond(request):
        if request.url.path == '/works/W1':
            singleton_entered.set()
            assert release.wait(5)
            return httpx.Response(200, json=work(1, locations_count=1,
                locations=[{'landing_page_url':'https://arxiv.org/abs/2201.12345'}]))
        return httpx.Response(200, json={'meta':{'count':1},'results':[work(1, locations_count=1)]})

    with DiscoveryClient('openalex', interval=0, transport=httpx.MockTransport(respond)) as client, \
            ThreadPoolExecutor(max_workers=2) as pool:
        necessary = pool.submit(client.lookup_many, 'doi', ['10.5555/1'])
        try:
            assert singleton_entered.wait(5)
            native = pool.submit(search, client, batch=lambda *values: batches.append(values))
            assert native.result(timeout=3).reason == 'exhausted'
        finally:
            release.set()
        details = necessary.result(timeout=5)
    assert len(batches[0][0]) == 1
    assert len(details.records[0].locations) == 1


@pytest.mark.parametrize('bad_record', ['parse', 'identity', 'preprint', 'expansion'])
def test_invalid_work_keeps_verified_neighbors_later_pages_and_raw_counts(bad_record):
    calls, pages = [], []
    bad = work(2)
    if bad_record == 'parse':
        bad['abstract_inverted_index'] = {'invalid': None}
    elif bad_record == 'identity':
        bad['id'] = 'invalid-work'
    elif bad_record == 'preprint':
        bad['type'] = 'preprint'
    else:
        bad['is_xpac'] = True
    def respond(request):
        calls.append(request.url.path)
        assert request.url.path == '/works'
        later = request.url.params['cursor'] == 'second'
        return httpx.Response(200, json={'meta': {'count':4, 'next_cursor':None if later else 'second'},
            'results':[work(4, B.issns)] if later else [work(1), bad, work(3)]})
    with DiscoveryClient('openalex', api_key='synthetic-key', interval=0, transport=httpx.MockTransport(respond)) as client:
        result = search(client, issns=(*A.issns, *B.issns), batch=lambda *values: pages.append(values))
    assert result.reason == 'upstream_failure'
    assert calls == ['/works', '/works']
    assert [count for _, count, _ in pages] == [3, 1]
    assert [[row.external_ids.doi for row in rows] for rows, _, _ in pages] == [
        ['10.5555/1', '10.5555/3'], ['10.5555/4'],
    ]


def test_missing_title_preserves_verified_identity_without_detail_request():
    batches = []
    def respond(request):
        assert request.url.path == '/works'
        return httpx.Response(200, json={'meta': {'count': 1}, 'results':[work(2, title=None)]})
    with DiscoveryClient('openalex', interval=0, transport=httpx.MockTransport(respond)) as client:
        outcome = search(client, batch=lambda *values: batches.append(values))
    assert outcome.reason == 'exhausted'
    [(rows, retrieved, _)] = batches
    assert retrieved == 1 and rows[0].title is None and rows[0].external_ids.doi == '10.5555/2'


@pytest.mark.parametrize('revocation', ['cancel', 'workspace'])
def test_completed_page_survives_authority_revocation_in_next_request(revocation):
    from allfold.persistence.safe_write import ContentChangedError

    calls, batches = [], []
    cancel = Event()
    def response(request):
        calls.append(request.url)
        if request.url.params['cursor'] == 'second':
            if revocation == 'cancel':
                cancel.set()
            else:
                raise ContentChangedError('Controlled Workspace revocation')
        return httpx.Response(200, json={'meta':{'count':2,'next_cursor':'second'},'results':[work(1)]})
    with DiscoveryClient('openalex', api_key='synthetic-key', interval=0,
                         cancel_event=cancel, transport=httpx.MockTransport(response)) as client:
        with pytest.raises(Cancelled if revocation == 'cancel' else ContentChangedError):
            search(client, batch=lambda *values: batches.append(values))
    assert [url.params['cursor'] for url in calls] == ['*', 'second']
    assert [row.external_ids.openalex for rows, _, _ in batches for row in rows] == ['https://openalex.org/W1']


@pytest.mark.parametrize('singleton', ['unavailable', 'wrong_work', 'still_flagged', 'missing_authors',
                                       'shorter_than_count', 'unnamed_author', 'malformed_name', 'same_unknown_total',
                                       'contradictory_count', 'malformed_count', 'changed_total',
                                       'byline_not_array', 'locations_not_array', 'invalid_locations_count', 'non_object',
                                       'null_locations', 'malformed_primary_location'])
def test_incomplete_authors_leave_other_fields_usable_without_full_cache(singleton):
    listing = work(1, is_authors_truncated=True, authors_count=2, abstract_inverted_index={'Verified': [0]})
    details = work(1, authorships=[{'author': {'display_name': 'Correct A'}},
                                   {'author': {'display_name': 'Correct B'}}])
    if singleton == 'wrong_work':
        details = work(2)
    elif singleton == 'still_flagged':
        details['is_authors_truncated'] = True
    elif singleton == 'missing_authors':
        del details['authorships']
    elif singleton == 'shorter_than_count':
        details['authorships'].pop()
    elif singleton == 'unnamed_author':
        details['authorships'][1] = {}
    elif singleton == 'changed_total':
        details['authorships'].append({'author': {'display_name': 'Correct C'}})
        details['authors_count'] = 3
    elif singleton == 'byline_not_array':
        details['authorships'] = 7
    elif singleton == 'locations_not_array':
        details['locations'] = 7
    elif singleton == 'invalid_locations_count':
        details['locations_count'] = 'unknown'
    elif singleton == 'non_object':
        details = []
    elif singleton == 'null_locations':
        details['locations'] = None
    elif singleton == 'malformed_primary_location':
        details['primary_location'] = 7
    elif singleton == 'contradictory_count':
        details['authors_count'] = 1
    elif singleton == 'malformed_count':
        details['authors_count'] = '?'
    elif singleton == 'malformed_name':
        details['authorships'][0]['author']['display_name'] = 7
    elif singleton == 'same_unknown_total':
        listing.pop('authors_count')
        details['authorships'] = listing['authorships']

    def response(request):
        if request.url.path == '/works/W1':
            return httpx.Response(404 if singleton == 'unavailable' else 200, json=details)
        return httpx.Response(200, json={'meta': {'count': 1}, 'results': [listing]})

    with DiscoveryClient('openalex', interval=0, transport=httpx.MockTransport(response)) as client:
        exact = client.lookup_many('doi', ['10.5555/1'])
        repeated = client.lookup_many('doi', ['10.5555/1'])
        for result in (exact, repeated):
            assert result.status == 'partial'
            row, = result.records
            assert row.title == 'Native title 1' and row.abstract == 'Verified'
            assert row.external_ids.doi == '10.5555/1' and not row.authors
            assert any('author' in problem for problem in result.limitations)
        assert not isinstance(client.cached_lookup('doi', '10.5555/1'), tuple)
        assert not isinstance(client.cached_lookup('openalex', 'W1'), tuple)


def test_later_timeout_keeps_verified_pages_and_denies_exact_negative_cache():
    def respond(request):
        second = request.url.params.get('cursor') == 'second'
        return httpx.Response(200, json={'meta': {'count': 2, 'timed_out': second, 'next_cursor': 'second'},
                                        'results': [work(2 if second else 1)]})

    with DiscoveryClient('openalex', api_key='test', interval=0, transport=httpx.MockTransport(respond)) as client:
        result = client.lookup_many('openalex', ['W1', 'W2', 'W3'])
        assert result.status == 'partial'
        assert [r.title for r in result.records] == ['Native title 1', 'Native title 2']
        assert isinstance(client.cached_lookup('openalex', 'W3'), Exception)


@pytest.mark.parametrize('contradiction', ['overcount', 'duplicate', 'changed_total'])
def test_unstable_cursor_walk_keeps_the_verified_prefix(contradiction):
    pages = []
    def respond(request):
        second = request.url.params.get('cursor') == 'second'
        results = [work(1)] if not second else [work(2), work(1 if contradiction == 'duplicate' else 3)]
        count = 2 if contradiction == 'overcount' else 3
        if second and contradiction == 'changed_total':
            count = 4
        return httpx.Response(200, json={'meta':{'count':count, 'next_cursor':'second'},'results':results})

    with DiscoveryClient('openalex', api_key='test', interval=0, transport=httpx.MockTransport(respond)) as client:
        outcome = search(client, batch=lambda *values: pages.append(values))
    assert outcome.reason == 'upstream_failure'
    assert [row.title for row in pages[0][0]] == ['Native title 1']
    if contradiction == 'duplicate':
        assert [row.title for row in pages[1][0]] == ['Native title 2']
        assert pages[1][1] == 2
    else:
        assert len(pages) == 1 and outcome.matched_total is None


def test_repeated_native_search_contacts_provider_and_hides_a_short_list_byline():
    calls, batches = [], []
    def respond(request):
        calls.append(request.url.path)
        assert request.url.path == '/works'
        return httpx.Response(200, json={'meta':{'count':1},'results':[
            work(1, is_authors_truncated=len(calls) > 1)]})
    with DiscoveryClient('openalex', interval=0, transport=httpx.MockTransport(respond)) as client:
        for _ in range(2):
            result = search(client, batch=lambda *values: batches.append(values))
            assert result.reason == 'exhausted'
    assert calls == ['/works', '/works']
    assert batches[0][0][0].authors and not batches[1][0][0].authors


def test_overlapping_issn_requests_keep_new_evidence_for_the_same_work():
    from test_provider_retrieval_limits import _issn

    first, last = A.issns[0], B.issns[0]
    issns = (first, *(_issn(9900000 + offset) for offset in range(117)), last)
    batches, matched_scopes = [], []

    def respond(request):
        scopes = request.url.params['filter'].split(',')[0].removeprefix('primary_location.source.issn:')
        applicable = {first, last}.intersection(scopes.split('|'))
        rows = []
        if applicable:
            matched_scopes.append(applicable)
            abstract = {'Added': [0], 'evidence': [1]} if last in applicable else None
            rows.append(work(11, (first, last), abstract_inverted_index=abstract))
        return httpx.Response(200, json={'meta': {'count': len(rows), 'next_cursor': None}, 'results': rows})

    with DiscoveryClient('openalex', interval=0, transport=httpx.MockTransport(respond)) as client:
        result = search(client, issns=issns, batch=lambda *values: batches.append(values))

    assert matched_scopes == [{first}, {last}]
    assert [count for _, count, _ in batches] == [1, 1]
    assert [[(row.external_ids.openalex, row.abstract) for row in rows] for rows, _, _ in batches] == [
        [('https://openalex.org/W11', None)], [('https://openalex.org/W11', 'Added evidence')],
    ]
    assert (result.reason, result.matched_total) == ('exhausted', None)


def test_later_access_denial_keeps_first_page_and_known_total():
    batches = []

    def respond(request):
        if request.url.params['cursor'] == 'remaining':
            return httpx.Response(403, text='Synthetic private provider error')
        return httpx.Response(200, json={
            'meta': {'count': 2, 'next_cursor': 'remaining'}, 'results': [work(11)],
        })

    with DiscoveryClient('openalex', api_key='fixture', interval=0, transport=httpx.MockTransport(respond)) as client:
        result = search(client, batch=lambda *values: batches.append(values))

    assert (result.reason, result.matched_total) == ('access_unavailable', 2)
    assert [(records[0].external_ids.openalex, count) for records, count, _ in batches] == [('https://openalex.org/W11', 1)]
    assert '403' in result.detail and 'Synthetic private' not in result.detail
