from datetime import datetime, timezone
from threading import Event

import pytest

from allfold.application.provider_evidence import EvidenceIndex
from allfold.application.provider_lookup import _batch_lookup
from allfold.models import ExternalIds, MetadataSource, ProviderWorkEvidence
from allfold.providers.integrated import Cancelled, DiscoveryError, DiscoveryResult, SourceScope
from allfold.providers.supplemental import PartialLookup


def evidence(label, *, related=(), kind='journal', **identifiers):
    return ProviderWorkEvidence(title=label, publication_type=kind, external_ids=ExternalIds(**identifiers),
        related_dois=related, provenance=MetadataSource(provider='openalex', record_id=label,
            retrieved_at=datetime(2026, 1, 1, tzinfo=timezone.utc)))


def test_formal_and_related_binding_keep_distinct_waves_and_record_positions():
    doi = '10.5555/root'
    preprint_doi = '10.5555/preprint'
    journal = evidence('journal', doi='10.5555/other', related=(doi,))
    preprint = evidence('preprint', doi=preprint_doi, kind='preprint', related=('10.5555/other',))
    direct_bridge = evidence('bridge', pmid='41', openalex='W9')
    direct_end = evidence('direct end', openalex='W9')
    root = evidence('root', doi=doi, pmid='41', related=(preprint_doi,))
    reverse_only = evidence('reverse only', doi='10.5555/reverse', related=(doi,))
    equal_preprint = preprint.model_copy()
    rows = (direct_end, preprint, journal, direct_bridge, root, reverse_only, preprint, equal_preprint, root)
    roots = {('doi', doi)}

    index = EvidenceIndex(rows)
    assert list(map(id, index.formal(roots))) == list(map(id, (root, root, direct_bridge, direct_end)))
    accepted, rejected = index.partition(roots)
    assert list(map(id, accepted)) == list(map(id, (
        root, root, preprint, direct_bridge, preprint, equal_preprint, direct_end, journal)))
    assert rejected == [reverse_only]


@pytest.mark.parametrize('status', ('complete', 'partial', 'failed', 'cancelled'))
def test_openalex_shared_batch_retains_ordered_bindings_and_partial_rows(status):
    doi = '10.5555/root'
    other = '10.5555/location'
    missing = '10.5555/missing'
    requested = (doi, other, missing)
    work = evidence('shared work', doi='10.5555/preprint', openalex='W11', kind='preprint')
    exact = evidence('exact', doi=doi, openalex='W22')
    unbound = evidence('unbound', doi='10.5555/unbound', openalex='W33')
    calls = []

    class Client:
        def lookup_many(self, namespace, identifiers):
            calls.append((namespace, identifiers))
            return DiscoveryResult('openalex', SourceScope('journal', 'fixture'), status,
                (work, exact, work, unbound), limitations=('fixture limitation',), bindings=(
                    ('doi', doi, 'W11'), ('doi', doi, 'W11'), ('doi', other, 'W11'),
                    ('doi', doi, 'W22'), ('pmid', missing, 'W33'), ('doi', missing, 'W44')))

    result = _batch_lookup(Client(), 'openalex', 'doi', requested, None, None)
    assert calls == [('doi', requested)]
    if status == 'complete':
        assert result[missing] == ()
        direct_rows, location_rows = result[doi], result[other]
    else:
        assert type(result[missing]) is (Cancelled if status == 'cancelled' else DiscoveryError)
        assert str(result[missing]) == 'fixture limitation'
        assert all(isinstance(result[key], PartialLookup) and str(result[key]) == 'fixture limitation'
            for key in (doi, other))
        direct_rows, location_rows = result[doi].records, result[other].records

    assert list(map(id, (direct_rows[0], *direct_rows[3:]))) == list(map(id, (exact, exact, work, work)))
    assert list(map(id, location_rows[2:])) == list(map(id, (work, work)))
    for key, anchors in ((doi, direct_rows[1:3]), (other, location_rows[:2])):
        assert len(anchors) == 2 and anchors[0] is not anchors[1]
        for anchor in anchors:
            assert anchor.provenance.record_id == f'{work.provenance.record_id}:binding:{key}'
            assert anchor.external_ids == ExternalIds(doi=key)
            assert [(item.provider, item.record_id) for item in anchor.related_ids] == [('openalex', 'W11')]


def test_cancelled_batch_does_not_query_provider():
    cancelled = Event()
    cancelled.set()
    requested = ('10.5555/root', '10.5555/other')

    class Client:
        def lookup_many(self, *args):
            pytest.fail('Cancelled batch reached the Provider')

    result = _batch_lookup(Client(), 'openalex', 'doi', requested, None, cancelled)
    assert tuple(result) == requested
    assert all(isinstance(value, Cancelled) for value in result.values())


def test_search_openalex_exact_keeps_prior_work_on_failure_and_refuses_related_doi():
    from allfold.application.provider_search import exact_lookup
    from allfold.providers.integrated import DiscoveryClient
    from test_openalex_discovery_many import work
    import httpx

    calls, batches = [], []

    def respond(request):
        calls.append(request.url)
        if request.url.params["cursor"] == "*":
            assert request.url.params["filter"] == "doi:https://doi.org/10.5555/1|https://doi.org/10.5555/search"
            related = work(99, locations=[{"landing_page_url": "https://doi.org/10.5555/search"}])
            return httpx.Response(200, json={
                "meta": {"count": 3, "next_cursor": "later"}, "results": [work(1), related],
            })
        return httpx.Response(403)

    with DiscoveryClient("openalex", api_key="fixture", interval=0, transport=httpx.MockTransport(respond)) as client:
        outcome = exact_lookup(client, namespace="doi", identifiers=("10.5555/1", "10.5555/search"),
                               batch=lambda *item: batches.append(item))

    assert len(calls) == 2
    assert all(url.path == "/works" for url in calls)
    assert outcome.reason == "access_unavailable"
    [(records, retrieved, matched)] = batches
    assert [row.external_ids.doi for row in records] == ["10.5555/1"]
    assert (retrieved, matched) == (2, 3)


def test_search_crossref_exact_repeats_query_and_cancels_after_a_committed_page():
    from threading import Event
    import httpx

    from allfold.application.provider_lookup import provider_client
    from allfold.application.provider_search import exact_lookup

    cancel = Event()
    paths, batches = [], []
    doi = "10.5555/native"

    def respond(request):
        paths.append(request.url)
        assert request.url.params["filter"] == "doi:10.5555/native"
        return httpx.Response(200, json={"message": {"total-results": 2, "next-cursor": "second", "items": [
            {"DOI": doi, "type": "journal-article", "title": ["Native title"]},
        ]}})

    def store(records, retrieved, total):
        batches.append((records, retrieved, total))
        cancel.set()

    for _ in range(2):
        cancel.clear()
        with provider_client("crossref", cancel_event=cancel, transport=httpx.MockTransport(respond), interval=0) as client:
            with pytest.raises(Cancelled):
                exact_lookup(client, namespace="doi", identifiers=(doi,), batch=store)
    assert [path.params["cursor"] for path in paths] == ["*", "*"]
    assert [(rows[0].external_ids.doi, count) for rows, count, _ in batches] == [(doi, 1), (doi, 1)]


@pytest.mark.parametrize("provider", ["biorxiv", "medrxiv"])
def test_search_native_preprint_exact_uses_only_the_explicit_server(provider):
    import httpx

    from allfold.application.provider_lookup import provider_client
    from allfold.application.provider_search import exact_lookup

    calls, batches = [], []
    doi = "10.1101/2026.09.01.123456"
    other = "biorxiv" if provider == "medrxiv" else "medrxiv"

    def respond(request):
        calls.append(request.url.path)
        return httpx.Response(200, json={"messages": [{"status": "ok"}], "collection": [
            {"doi": doi, "title": "Wrong server", "date": "2026-09-01", "version": "1", "server": other},
            {"doi": doi, "title": "Native preprint", "date": "2026-09-02", "version": "2", "server": provider},
        ]})

    with provider_client(provider, transport=httpx.MockTransport(respond), interval=0) as client:
        result = exact_lookup(client, namespace="doi", identifiers=(doi,), batch=lambda *values: batches.append(values))
    assert calls == [f"/details/{provider}/{doi}/na/json"]
    assert result.reason == "upstream_failure"
    [(rows, retrieved, _matched)] = batches
    assert retrieved == 2 and [row.title for row in rows] == ["Native preprint"]


def test_search_arxiv_exact_binds_requested_family_and_counts_unrelated_native_rows():
    import httpx

    from allfold.application.provider_lookup import provider_client
    from allfold.application.provider_search import exact_lookup

    batch = []
    content = """<feed xmlns="http://www.w3.org/2005/Atom">
      <entry><id>http://arxiv.org/abs/2401.12345v2</id><title>Explicit preprint</title></entry>
      <entry><id>http://arxiv.org/abs/2401.45678</id><title>Unrequested</title></entry>
    </feed>"""

    def respond(request):
        assert request.url.path == "/api/query"
        assert request.url.params["id_list"] == "2401.12345"
        return httpx.Response(200, text=content)

    with provider_client("arxiv", transport=httpx.MockTransport(respond), interval=0) as client:
        result = exact_lookup(client, namespace="arxiv", identifiers=("https://arxiv.org/abs/2401.12345v3",),
                              batch=lambda *values: batch.append(values))
    assert result.reason == "upstream_failure"
    [(rows, retrieved, _matched)] = batch
    assert retrieved == 2 and [row.external_ids.arxiv for row in rows] == ["2401.12345"]
