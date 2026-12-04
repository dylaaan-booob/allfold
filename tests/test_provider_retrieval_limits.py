"""Unbounded native retrieval and finite raw quotas across Provider pages and scopes."""

import httpx
import pytest

from allfold.application.provider_search import keyword_search
from allfold.providers.integrated import DiscoveryClient
from test_openalex_discovery_many import work


@pytest.mark.parametrize('limit', [None, 207])
def test_openalex_drains_native_cursor_pages_up_to_raw_quota(limit):
    total = 5100
    calls, batches = [], []

    def handler(request):
        params = request.url.params
        assert request.url.path == '/works'
        assert params['corpus'] == 'core'
        assert params['search'] == 'learning'
        offset = 0 if params['cursor'] == '*' else int(params['cursor'])
        size = int(params['per_page'])
        calls.append((offset, size))
        next_offset = min(offset + size, total)
        next_cursor = str(next_offset) if next_offset < total else None
        rows = [work(n + 1) for n in range(offset, next_offset)]
        return httpx.Response(200, json={'results': rows, 'meta': {'count': total, 'next_cursor': next_cursor}})

    with DiscoveryClient('openalex', api_key='fixture', transport=httpx.MockTransport(handler), interval=0) as client:
        result = keyword_search(client, expression='learning', issns=('0006-341X',), start=None, end=None,
                                limit=limit, batch=lambda *items: batches.append(items))

    expected = limit or total
    assert result.reason == ('limit_reached' if limit else 'exhausted')
    assert result.matched_total == total
    assert all(len(rows) == count and matched == total for rows, count, matched in batches)
    assert sum(count for _, count, _ in batches) == expected
    assert calls == [(offset, min(100, expected - offset)) for offset in range(0, expected, 100)]


def _issn(number):
    prefix = f'{number:07d}'
    check = (-sum(int(value) * weight for value, weight in zip(prefix, range(8, 1, -1)))) % 11
    return f'{prefix[:4]}-{prefix[4:]}' + ('X' if check == 10 else str(check))


def test_openalex_one_raw_quota_spans_multiple_issn_groups_without_summing_overlapping_totals():
    issns = tuple(_issn(9900000 + offset) for offset in range(101))
    calls, batches = [], []

    def respond(request):
        params = request.url.params
        group = params['filter'].split(',', 1)[0].split(':', 1)[1].split('|')
        calls.append((group, int(params['per_page'])))
        if len(calls) == 1:
            rows = [work(1, (group[0],)), work(2, (group[0],), is_xpac=True)]
        else:
            rows = [work(3, (group[0],))]
        return httpx.Response(200, json={'meta': {'count': len(rows)}, 'results': rows})

    with DiscoveryClient('openalex', transport=httpx.MockTransport(respond), interval=0) as client:
        result = keyword_search(client, expression='learning', issns=issns, start=None, end=None,
                                limit=3, batch=lambda *items: batches.append(items))

    assert [size for _group, size in calls] == [3, 1]
    assert calls[0][0] == list(issns[:100]) and calls[1][0] == [issns[-1]]
    assert result.reason == 'upstream_failure' and result.matched_total is None
    assert [count for _, count, _ in batches] == [2, 1]
    assert [row.external_ids.doi for records, _, _ in batches for row in records] == ['10.5555/1', '10.5555/3']
