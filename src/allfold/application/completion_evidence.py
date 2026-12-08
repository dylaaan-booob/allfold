"""Exact lookup planning and Paper-bound Provider evidence for Metadata Completion."""

from datetime import datetime, timezone
from typing import NamedTuple

from allfold.application.provider_evidence import EvidenceIndex
from allfold.application.provider_lookup import _batch_lookup
from allfold.canonicalize import completion_metadata
from allfold.identifiers import strong_identifiers
from allfold.models import EvidenceDateKind, ExternalIds, MetadataLookup, MetadataSource, ProviderWorkEvidence
from allfold.paper_dates import collect_dates, first_public_date
from allfold.paper_versions import linked_version_records, native_version_links
from allfold.pdf_facts import discovery_facts_from_records
from allfold.persistence.paper_models import DirectIdentity, PaperMetadata, SearchCandidate
from allfold.source_identity import PreprintPlatform


class LookupTarget(NamedTuple):
    provider: str
    namespace: str
    identifier: str
    capability: str

    def result(self, status):
        return MetadataLookup(provider=self.provider, namespace=self.namespace, identifier=self.identifier,
                              capability=self.capability, status=status)


def lookup_targets(paper):
    """Plan ordinary and native capabilities for the Paper itself."""
    metadata = paper.metadata
    preprint = metadata.effective_publication_type == 'preprint'
    direct = {(item.namespace, item.value) for item in paper.target_identities}
    has_pmid = any(namespace == 'pmid' for namespace, _ in direct)
    observed = {item.target for item in metadata.lookups}
    requests = set()
    for namespace, value in direct:
        if not preprint:
            relationship = {'doi': ('crossref', 'reverse'), 'pmid': ('europe_pmc', 'preprints')}.get(namespace)
            if relationship:
                provider, capability = relationship
                reverse = LookupTarget(provider, namespace, value, capability)
                if not metadata.preprint_identities or reverse in observed:
                    requests.add(reverse)
        if namespace == 'doi':
            requests.add(LookupTarget('crossref', 'doi', value, 'exact'))
            if not preprint:
                if not metadata.openalex_works:
                    requests.add(LookupTarget('openalex', 'doi', value, 'work'))
                if metadata.effective_publication_type == 'journal' and not metadata.abstract and not has_pmid:
                    requests.add(LookupTarget('pubmed', 'doi', value, 'doi-confirmation'))
        elif lookup := _version_lookup(namespace, value):
            requests.add(lookup)
    if preprint and isinstance(source := metadata.source_identity, PreprintPlatform) and source.platform in {'biorxiv', 'medrxiv'}:
        requests.update(LookupTarget(source.platform, 'doi', value, 'native') for ns, value in direct if ns == 'doi')
    requests.update(LookupTarget('openalex', 'openalex', value, 'work') for value in metadata.openalex_works)
    links = set().union(*native_version_links(metadata, direct))
    links.update((item.namespace, item.value) for item in metadata.preprint_identities)
    requests.update(lookup for namespace, value in links if (lookup := _version_lookup(namespace, value)))
    return requests


def _version_lookup(namespace, value):
    if namespace == 'doi':
        return LookupTarget('crossref', namespace, value, 'exact')
    if namespace == 'pmid':
        return LookupTarget('pubmed', namespace, value, 'fetch')
    if namespace == 'pmlr':
        return LookupTarget('pmlr', namespace, value, 'native')
    if namespace == 'europe_pmc':
        return LookupTarget('europe_pmc', namespace, value, 'native' if value.startswith('PPR:') else 'core')
    if namespace in {'arxiv', 'biorxiv', 'medrxiv'}:
        return LookupTarget(namespace, 'arxiv' if namespace == 'arxiv' else 'doi', value, 'native')
    return None


def satisfied_targets(lookups):
    completed = {fact.target for fact in lookups if fact.complete}
    completed.update((provider, ns, value, 'summary') for provider, ns, value, capability in tuple(completed)
                     if provider == 'pubmed' and capability == 'fetch')
    completed.update((provider, ns, value, 'native') for provider, ns, value, capability in tuple(completed)
                     if provider == 'europe_pmc' and ns == 'europe_pmc' and value.startswith('PPR:')
                     and capability == 'core')
    return completed


def lookup_batch(client, targets, cancel_event):
    target = targets[0]
    ids = tuple(item.identifier for item in targets)
    if target.provider == 'pmlr':
        from allfold.providers.pmlr import lookup_publication

        return {value: (record,) if (record := lookup_publication(client, value)) else () for value in ids}
    if target.provider in {'biorxiv', 'medrxiv'}:
        return {value: client.lookup(target.namespace, value) for value in ids}
    if target.provider == 'europe_pmc' and target.capability == 'core':
        return client.lookup_europe_core(target.namespace, ids)
    return _batch_lookup(client, target.provider, target.namespace, ids, target.capability, cancel_event)


def _saved_evidence(paper, metadata):
    direct = {item.namespace: item.value for item in paper.target_identities}
    if paper.primary_identity is not None:
        direct[paper.primary_identity.namespace] = paper.primary_identity.value
    return ProviderWorkEvidence(
        provenance=MetadataSource(provider='repository', record_id=str(paper.id), retrieved_at=datetime.now(timezone.utc)),
        external_ids=ExternalIds(**direct), title=metadata.title, publication_type=metadata.effective_publication_type,
        related_ids=metadata.preprint_relations, associations=metadata.associations)


def _record_matches_family(paper, record):
    preprint = paper.metadata.effective_publication_type == 'preprint'
    if record.publication_type is None:
        return not preprint
    platform = paper.metadata.source_identity
    if isinstance(platform, PreprintPlatform) and isinstance(record.source_identity, PreprintPlatform):
        return platform == record.source_identity
    return (record.publication_type == 'preprint') == preprint


def qualify_records(paper, target, values):
    """Qualify each exact response against its requested target and saved family."""
    keys = {(item.namespace, item.value) for item in paper.target_identities}
    root = (target.namespace, target.identifier)
    accepted, unrelated = EvidenceIndex(values).partition({root})
    direct, linked = [], []
    conflict = bool(unrelated)
    previous_by_namespace = {namespace: {value for key, value in keys if key == namespace}
                             for namespace in ('doi', 'pmid', 'arxiv', 'biorxiv', 'medrxiv', 'pmlr')}
    for record in accepted:
        identifiers = {key for key in strong_identifiers(record.external_ids) if key[0] != 'openalex'}
        if not identifiers & keys:
            if target.namespace == 'openalex' and (record.provenance.provider != 'pmlr'
                    or not linked_version_records((_saved_evidence(paper, paper.metadata),), (record,))):
                conflict = True
                continue
            # A related publication cannot supply ordinary fields or direct aliases.
            # Native details also have to agree with a published DOI when they report one.
            if (paper.metadata.effective_publication_type != 'preprint' and record.publication_type == 'preprint'
                    and record.provenance.provider in {'biorxiv', 'medrxiv'} and record.related_dois
                    and any(namespace == 'doi' for namespace, _ in keys)
                    and not all(('doi', value) in keys for value in record.related_dois)):
                conflict = True
            else:
                linked.append(record)
            continue
        disagrees = any(previous_by_namespace.get(namespace) and value not in previous_by_namespace[namespace]
                        for namespace, value in identifiers)
        if disagrees or not _record_matches_family(paper, record):
            conflict = True
            continue
        direct.append(record)
    # Linked content is valid only through a qualified response root. A related
    # target is already bound by saved Paper evidence.
    if root in keys and not direct:
        linked.clear()
    return tuple(direct), tuple(linked), conflict


def completion_candidate(paper, direct, linked, *, lookups=()):
    """Reuse the Search representation, keeping related facts off the byline and venue."""
    anchor = _saved_evidence(paper, paper.metadata)
    # A direct record can match a secondary alias absent from the representative snapshot.
    represented = strong_identifiers(anchor.external_ids)
    anchors = (anchor, *(anchor.model_copy(update={'external_ids': anchor.external_ids.model_copy(
        update={alias.namespace: alias.value})}) for alias in paper.target_identities
        if (alias.namespace, alias.value) not in represented))
    linked = linked_version_records((*direct, *anchors), linked)
    records = (*direct, *linked)
    canonical = completion_metadata((*direct, *anchors))
    dates = collect_dates(records)
    direct_dates = collect_dates(direct)
    evidence = tuple(dict.fromkeys((*direct_dates, *(date for date in dates if date.kind == EvidenceDateKind.PREPRINT))))
    canonical = canonical.model_copy(update={
        'date_evidence': evidence,
        'metadata': canonical.metadata.model_copy(update={'first_public_at': first_public_date(evidence)}),
        'preprint_relations': tuple(dict.fromkeys(ref for record in direct for ref in record.related_ids if ref.relation)),
        'associations': tuple(ref for ref in canonical.associations if ref not in anchor.associations
                              or any(ref in record.associations for record in direct)),
        'sources': tuple(dict.fromkeys((*(source for source in canonical.sources if source.provider != 'repository'),
                                        *(record.provenance for record in linked)))),
    })
    aliases = {DirectIdentity(*key) for record in direct for key in strong_identifiers(record.external_ids)}
    for record in direct:
        aliases.update(SearchCandidate.native_version_identities(record))
    identities = tuple(sorted(aliases))
    known = {(item.namespace, item.value) for item in (*paper.target_identities, *identities)}
    metadata = PaperMetadata.from_canonical(canonical, records=records)
    return metadata.model_copy(update={
        'lookups': tuple(lookups),
        'discovery_facts': discovery_facts_from_records(records, known,
            preprint_root=paper.metadata.effective_publication_type == 'preprint'),
    }), identities
