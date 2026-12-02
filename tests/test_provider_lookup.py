from datetime import datetime, timezone
from threading import Event

import pytest

from allfold.application.provider_lookup import _batch_lookup, bind_records, formal_records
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

    assert list(map(id, formal_records(rows, roots))) == list(map(id, (root, root, direct_bridge, direct_end)))
    accepted, rejected = bind_records(rows, roots)
    assert list(map(id, accepted)) == list(map(id, (
        root, root, preprint, direct_bridge, preprint, equal_preprint, direct_end, journal)))
    assert rejected == [reverse_only]


def test_verified_evidence_keeps_provider_capability_and_response_multiplicity():
    from allfold.application.necessary_metadata import NecessaryRequest, VerifiedResponse
    from allfold.application.run_evidence import VerifiedIndex

    doi, related = '10.5555/root', '10.5555/related'
    work = evidence('related Work', doi=related)
    root = evidence('root', doi=doi, pmid='41', related=(related,))
    partial = VerifiedResponse(NecessaryRequest('openalex', 'doi', related, 'work'), (work,), complete=False)
    reverse = VerifiedResponse(NecessaryRequest('crossref', 'doi', doi, 'reverse'))
    summary = VerifiedResponse(NecessaryRequest('pubmed', 'pmid', '41', 'summary'))
    unrelated = VerifiedResponse(NecessaryRequest('openalex', 'doi', '10.5555/other', 'work'))
    fetch = VerifiedResponse(NecessaryRequest('pubmed', 'pmid', '41', 'fetch'))

    index = VerifiedIndex((partial, reverse, summary, unrelated, partial, fetch))
    assert list(map(id, index.for_records((root, root)))) == list(map(id, (partial, reverse, summary, partial, fetch)))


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
