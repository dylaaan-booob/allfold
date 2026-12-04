"""Exact lookup planning and Paper-bound Provider evidence for Metadata Completion."""

from datetime import datetime, timezone
from typing import NamedTuple

from allfold.application.provider_evidence import EvidenceIndex
from allfold.application.provider_lookup import _batch_lookup
from allfold.canonicalize import completion_metadata
from allfold.identifiers import normalize_external_id, strong_identifiers
from allfold.models import EvidenceDateKind, ExternalIds, MetadataLookup, MetadataSource, ProviderWorkEvidence
from allfold.paper_dates import collect_dates, preprint_query_refs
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


def _ref_target(ref):
    provider, identifier = ref.provider, ref.record_id
    namespace = {'doi': 'doi', 'crossref': 'doi', 'pubmed': 'pmid'}.get(provider, provider)
    value = normalize_external_id(namespace, identifier)
    if value is None:
        return None
    if provider in {'biorxiv', 'medrxiv'}:
        return LookupTarget(provider, 'doi', value, 'native')
    if provider == 'arxiv':
        return LookupTarget(provider, 'arxiv', value, 'native')
    if namespace == 'europe_pmc' and value.startswith('PPR:'):
        return LookupTarget('europe_pmc', 'europe_pmc', value, 'native')
    if ref.relation not in {'preprint', 'version'}:
        return None
    if namespace == 'doi':
        if value.startswith('10.48550/arxiv.'):
            return LookupTarget('arxiv', 'arxiv', value.removeprefix('10.48550/arxiv.'), 'native')
        return LookupTarget('europe_pmc', 'doi', value, 'native')
    if namespace == 'pmid':
        return LookupTarget('pubmed', 'pmid', value, 'fetch')
    return None


def lookup_targets(paper):
    """Plan exact capabilities for direct identities and qualified preprint links."""
    metadata = paper.metadata
    preprint = metadata.effective_publication_type == 'preprint'
    direct = {(item.namespace, item.value) for item in paper.identities}
    has_pmid = any(namespace == 'pmid' for namespace, _ in direct)
    requests = set()
    for namespace, value in direct:
        if namespace == 'doi':
            requests.add(LookupTarget('crossref', 'doi', value, 'exact'))
            if not preprint:
                requests.add(LookupTarget('crossref', 'doi', value, 'reverse'))
                if not any(key == 'openalex' for key, _ in direct):
                    requests.add(LookupTarget('openalex', 'doi', value, 'work'))
                if metadata.effective_publication_type == 'journal' and not metadata.abstract and not has_pmid:
                    requests.add(LookupTarget('pubmed', 'doi', value, 'doi-confirmation'))
        elif namespace == 'pmid':
            requests.add(LookupTarget('pubmed', 'pmid', value, 'fetch'))
            if not preprint:
                requests.add(LookupTarget('europe_pmc', 'pmid', value, 'preprints'))
        elif namespace == 'openalex':
            requests.add(LookupTarget('openalex', namespace, value, 'work'))
        elif namespace == 'europe_pmc':
            requests.add(LookupTarget('europe_pmc', namespace, value, 'native' if value.startswith('PPR:') else 'core'))
        elif namespace in {'arxiv', 'biorxiv', 'medrxiv'}:
            requests.add(LookupTarget(namespace, 'arxiv' if namespace == 'arxiv' else 'doi', value, 'native'))
    if preprint and isinstance(source := metadata.source_identity, PreprintPlatform) and source.platform in {'biorxiv', 'medrxiv'}:
        requests.update(LookupTarget(source.platform, 'doi', value, 'native') for ns, value in direct if ns == 'doi')
    refs = (*metadata.preprint_relations, *preprint_query_refs(metadata.preprint_evidence))
    linked = {target for ref in refs if (target := _ref_target(ref)) is not None}
    # A qualified platform choice replaces the generic PPR DOI lookup.
    native_dois = {value for provider, ns, value, _ in requests | linked
                   if ns == 'doi' and provider in {'biorxiv', 'medrxiv'}}
    return requests | {target for target in linked
                       if not (target.provider == 'europe_pmc' and target.namespace == 'doi'
                               and target.identifier in native_dois)}


def satisfied_targets(lookups):
    completed = {fact.target for fact in lookups if fact.complete}
    completed.update((provider, ns, value, 'summary') for provider, ns, value, capability in tuple(completed)
                     if provider == 'pubmed' and capability == 'fetch')
    completed.update((provider, ns, value, 'native') for provider, ns, value, capability in tuple(completed)
                     if provider == 'europe_pmc' and ns == 'europe_pmc' and value.startswith('PPR:')
                     and capability == 'core')
    return completed


def first_public_dependencies(paper, targets):
    direct_pmids = {item.value for item in paper.identities if item.namespace == 'pmid'}
    return {target for target in targets if target.capability in {'native', 'reverse', 'preprints'}
            or (target.provider, target.capability) == ('pubmed', 'fetch')
            and (target.identifier not in direct_pmids or paper.metadata.effective_publication_type == 'preprint')}


def first_public_discovery_targets(paper, targets):
    """Exact responses that can add a verified relationship or expose its formal DOI."""
    formal_without_doi = (paper.metadata.effective_publication_type != 'preprint'
                          and not any(item.namespace == 'doi' for item in paper.identities))
    routes = {('crossref', 'exact'), ('europe_pmc', 'core'), ('pubmed', 'fetch'), ('pubmed', 'doi-confirmation')}
    return {target for target in targets if (target.provider, target.capability) in routes
            or formal_without_doi and (target.provider, target.capability) == ('openalex', 'work')}


def lookup_batch(client, targets, cancel_event):
    target = targets[0]
    ids = tuple(item.identifier for item in targets)
    if target.provider in {'biorxiv', 'medrxiv'}:
        return {value: client.lookup(target.namespace, value) for value in ids}
    if target.provider == 'europe_pmc' and target.capability == 'core':
        return client.lookup_europe_core(target.namespace, ids)
    return _batch_lookup(client, target.provider, target.namespace, ids, target.capability, cancel_event)


def _saved_evidence(paper, metadata):
    direct = {item.namespace: item.value for item in paper.identities}
    if paper.primary_identity is not None:
        direct[paper.primary_identity.namespace] = paper.primary_identity.value
    return ProviderWorkEvidence(
        provenance=MetadataSource(provider='repository', record_id=str(paper.id), retrieved_at=datetime.now(timezone.utc)),
        external_ids=ExternalIds(**direct), title=metadata.title, publication_type=metadata.effective_publication_type)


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
    keys = {(item.namespace, item.value) for item in paper.identities}
    root = (target.namespace, target.identifier)
    accepted, unrelated = EvidenceIndex(values).partition({root})
    direct, linked = [], []
    conflict = bool(unrelated)
    previous_by_namespace = {namespace: {value for key, value in keys if key == namespace}
                             for namespace in ('doi', 'pmid', 'arxiv', 'biorxiv', 'medrxiv')}
    for record in accepted:
        identifiers = strong_identifiers(record.external_ids)
        if not identifiers & keys:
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
        update={alias.namespace: alias.value})}) for alias in paper.identities
        if (alias.namespace, alias.value) not in represented))
    records = (*direct, *linked)
    canonical = completion_metadata((*direct, *anchors))
    dates = collect_dates(records)
    direct_dates = collect_dates(direct)
    evidence = tuple(dict.fromkeys((*direct_dates, *(date for date in dates if date.kind == EvidenceDateKind.PREPRINT))))
    canonical = canonical.model_copy(update={
        'date_evidence': evidence,
        'preprint_relations': tuple(dict.fromkeys((*canonical.preprint_relations, *(
            ref for record in linked for ref in record.related_ids if ref.relation in {'preprint', 'version', 'published'})))),
        'sources': tuple(dict.fromkeys((*(record.provenance for record in direct), *(record.provenance for record in linked)))),
    })
    aliases = {DirectIdentity(*key) for record in direct for key in strong_identifiers(record.external_ids)}
    for record in direct:
        aliases.update(SearchCandidate.native_version_identities(record))
    identities = tuple(sorted(aliases))
    known = {(item.namespace, item.value) for item in (*paper.identities, *identities)}
    metadata = PaperMetadata.from_canonical(canonical, records=records, first_public_complete=False)
    return metadata.model_copy(update={
        'lookups': tuple(lookups),
        'discovery_facts': discovery_facts_from_records(records, known,
            preprint_root=paper.metadata.effective_publication_type == 'preprint'),
    }), identities
