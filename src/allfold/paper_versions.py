"""Qualified links between formal publications and native preprints."""

from allfold.identifiers import native_rxiv_doi, normalize_external_id, strong_identifiers
from allfold.models import EvidenceDateKind
from allfold.paper_dates import earliest_public_date, first_public_date, preprint_identity


def version_peer_identity(ref):
    namespace = {'crossref': 'doi'}.get(ref.provider, ref.provider)
    if namespace not in {'doi', 'arxiv', 'biorxiv', 'medrxiv', 'europe_pmc'}:
        return None
    value = normalize_external_id(namespace, ref.record_id)
    if value is None or namespace in {'biorxiv', 'medrxiv'} and not native_rxiv_doi(value):
        return None
    if namespace == 'doi' and value.startswith('10.48550/arxiv.'):
        arxiv = normalize_external_id('arxiv', value.removeprefix('10.48550/arxiv.'))
        if arxiv is not None:
            return 'arxiv', arxiv
    return namespace, value


def version_peer_keys(ref):
    identity = version_peer_identity(ref)
    if identity is None:
        return frozenset()
    namespace, value = identity
    keys = {identity}
    doi = ref.peer_doi
    if doi is None and namespace == 'europe_pmc' and _legacy_europe_pmc_preprint(ref):
        doi = ref.version_family.removeprefix('doi:') if ref.version_family.startswith('doi:') else None
    if doi is not None:
        keys.update(strong_identifiers({'doi': doi}))
    if namespace in {'biorxiv', 'medrxiv'}:
        keys.add(('doi', value))
    if namespace == 'europe_pmc':
        prefix, identifier = value.split(':', 1)
        if prefix in {'MED', 'PMC'}:
            alias = 'pmid' if prefix == 'MED' else 'pmcid'
            if normalized := normalize_external_id(alias, identifier):
                keys.add((alias, normalized))
    return frozenset(keys)


def _legacy_europe_pmc_preprint(ref):
    # Before the marker, only a native comment/correction carried its own
    # note. An unannotated family ref can also come from synthetic evidence.
    if ref.kind is not None or ref.relation != 'preprint' or not ref.note or not ref.version_family:
        return False
    namespace, _, value = ref.version_family.partition(':')
    if ref.provider == 'doi':
        return namespace == 'doi' and normalize_external_id('doi', ref.record_id) == value
    target = normalize_external_id('europe_pmc', ref.record_id)
    return ref.provider == 'europe_pmc' and target is not None and target.startswith('PPR:') and (
        namespace == 'europe_pmc' and value == target or namespace == 'doi' and normalize_external_id('doi', value) is not None)


def explicit_version_ref(ref, identities, *, preprint):
    """Distinguish native publication links from inferred chains or ordinary associations."""
    keys = version_peer_keys(ref)
    if not keys or keys.intersection(identities):
        return False
    expected = 'published' if preprint else 'preprint'
    namespace, value = version_peer_identity(ref)
    if expected == 'published' and (namespace in {'arxiv', 'biorxiv', 'medrxiv'}
            or namespace == 'europe_pmc' and value.startswith('PPR:')):
        return False
    if ref.kind == 'hosted_location':
        return not preprint and ref.provider in {'arxiv', 'biorxiv', 'medrxiv'} and any(
            key == 'openalex' for key, _ in identities)
    if ref.relation != expected:
        return False
    return (ref.kind == 'version_relation' or ref.kind is None and ref.version_family is None
            or _legacy_europe_pmc_preprint(ref))


def preprint_date_keys(identities, refs=()):
    peers = {key for ref in refs for key in version_peer_keys(ref)}
    return {identity for key in set(identities) | peers if (identity := preprint_identity(*key)) is not None}


def matches_preprint_date(keys, provider, record_id, version_family):
    if provider in {'biorxiv', 'medrxiv'} and record_id and record_id.rpartition(':')[2].isdigit():
        record_id = record_id.rpartition(':')[0]
    identity = preprint_identity(provider, record_id)
    return identity is not None and (identity in keys or provider == 'europe_pmc'
                                    and identity.startswith('europe_pmc:PPR:') and version_family in keys)


def qualified_first_versions(metadata, keys):
    return tuple(item for item in (*metadata.date_evidence, *metadata.preprint_evidence)
        if item.kind == EvidenceDateKind.PREPRINT and item.first_version and
        matches_preprint_date(keys, item.provider, item.record_id, item.version_family))


def attached_first_public(metadata, identities):
    """Read local v1 evidence for an explicit peer, including an unsaved peer."""
    if metadata.effective_publication_type == 'preprint':
        return None
    refs = (ref for ref in (*metadata.preprint_relations, *metadata.associations)
            if explicit_version_ref(ref, identities, preprint=False))
    return first_public_date(qualified_first_versions(metadata, preprint_date_keys((), refs)))


def direct_first_public(metadata):
    """Read dates of this version without traversing its saved links."""
    preprint = metadata.effective_publication_type == 'preprint'
    date = first_public_date(item for item in (*metadata.date_evidence, *metadata.preprint_evidence)
                             if (item.kind == EvidenceDateKind.PREPRINT) == preprint)
    return earliest_public_date(date, None if preprint else metadata.publication_date)


def linked_version_records(records, candidates):
    """An independent native assertion binds a candidate in either direction."""
    def identified(values):
        return [(record, strong_identifiers(record.external_ids), record.publication_type == 'preprint') for record in values]

    def names(record, keys, preprint, other_keys):
        return any(explicit_version_ref(ref, keys, preprint=preprint) and version_peer_keys(ref) & other_keys
                   for ref in (*record.related_ids, *record.associations))

    direct = identified(records)
    return tuple(candidate for candidate, keys, preprint in identified(candidates)
        if any(other_preprint != preprint and
                (names(record, direct_keys, other_preprint, keys) or names(candidate, keys, preprint, direct_keys))
                for record, direct_keys, other_preprint in direct))
