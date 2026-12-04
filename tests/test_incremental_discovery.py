import httpx

from allfold.providers.integrated import DiscoveryClient


def test_openalex_batches_all_unknown_ids_maps_unordered_pages_and_reports_missing():
    identifiers = [f'W{n}' for n in range(1, 206)]
    requested = []
    def handler(request):
        values = request.url.params['filter'].removeprefix('openalex:').split('|')
        requested.extend(values)
        assert len(values) <= 100
        rows = [{'id': f'https://openalex.org/{value}', 'title': f'Title {value}', 'type': 'article'}
                for value in reversed(values) if value != 'W203']
        # An unrelated record must not be associated by position.
        rows.append({'id': 'https://openalex.org/W9999', 'title': 'Wrong identity'})
        return httpx.Response(200, json={'meta': {'count': len(rows), 'next_cursor': None}, 'results': rows})
    with DiscoveryClient('openalex', transport=httpx.MockTransport(handler), interval=0) as client:
        result = client.lookup_many('openalex', identifiers)
    assert requested == identifiers
    assert len(result.records) == 204
    assert {record.external_ids.openalex.rsplit('/', 1)[-1] for record in result.records} == set(identifiers) - {'W203'}
    assert result.status == 'partial'
    assert client.cached_lookup('openalex','W203') == ()
    assert 'OpenAlex exact batch returned an unrequested Work' in result.limitations


def test_openalex_shortened_detail_lists_use_exact_singleton_and_keep_whole_authors():
    calls = []
    def handler(request):
        calls.append(request.url.path)
        raw = {'id': 'https://openalex.org/W1', 'title': 'Complete byline', 'authors_count': 101,
            'authorships': [{'author': {'display_name': f'Author {n}'}} for n in range(101 if request.url.path.endswith('/W1') else 100)],
            'locations_count': 0, 'locations': []}
        return httpx.Response(200, json=raw if request.url.path.endswith('/W1') else {'meta': {'count': 1}, 'results': [raw]})
    with DiscoveryClient('openalex', transport=httpx.MockTransport(handler), interval=0) as client:
        result = client.lookup_many('openalex', ['W1'])
    assert calls == ['/works', '/works/W1']
    assert len(result.records[0].authors) == 101 and not result.limitations
