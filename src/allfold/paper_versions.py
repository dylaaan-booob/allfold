"""Qualified links between formal publications and native preprints."""

from allfold.identifiers import native_rxiv_doi, normalize_external_id, strong_identifiers
from allfold.models import EvidenceDateKind
from allfold.paper_dates import (aggregate_publication_date, date_value, earliest_public_date, first_public_date,
    inconsistent_first_versions, native_publication_date, preprint_identity)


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
    if ref.kind == 'conference_cross_check':
        return (not preprint and ref.relation == 'preprint' and namespace == 'arxiv'
                and any(key == 'pmlr' for key, _ in identities))
    if ref.relation != expected:
        return False
    return (ref.kind == 'version_relation' or ref.kind is None and ref.version_family is None
            or _legacy_europe_pmc_preprint(ref))


def native_version_links(metadata, identities):
    preprint = metadata.effective_publication_type == 'preprint'
    native = tuple(version_peer_keys(ref) for ref in (*metadata.preprint_relations, *metadata.associations)
                   if ref.kind not in {'hosted_location', 'conference_cross_check'}
                   and explicit_version_ref(ref, identities, preprint=preprint))
    checked = conference_preprint_keys(metadata, identities)
    return (*native, checked) if checked else native


def conference_preprint_keys(metadata, identities):
    """Retain a single independently verified arXiv family for a native conference record."""
    checks = tuple(ref for ref in metadata.preprint_relations if ref.kind == 'conference_cross_check'
                   and explicit_version_ref(ref, identities, preprint=False))
    if len({version_peer_identity(ref) for ref in checks}) == 1:
        return frozenset().union(*(version_peer_keys(ref) for ref in checks))
    return frozenset()


def qualified_version_link(preprint, preprint_keys, formal, formal_keys):
    """A native relation must name the pair without competing formal claims."""
    if preprint_keys & formal_keys:
        return False
    claims = native_version_links(preprint, preprint_keys)
    if claims:
        return all(keys & formal_keys for keys in claims)
    return any(keys & preprint_keys for keys in native_version_links(formal, formal_keys))


def preprint_date_keys(identities, refs=()):
    peers = {key for ref in refs for key in version_peer_keys(ref)}
    return {identity for key in set(identities) | peers if (identity := preprint_identity(*key)) is not None}


def matches_preprint_date(keys, provider, record_id, version_family):
    identity = preprint_identity(provider, record_id)
    return identity is not None and (identity in keys or provider == 'europe_pmc'
                                    and identity.startswith('europe_pmc:PPR:') and version_family in keys)


def preprint_dates(metadata, keys=None):
    return tuple(item for item in (*metadata.date_evidence, *metadata.preprint_evidence)
        if item.kind == EvidenceDateKind.PREPRINT and (keys is None or
        matches_preprint_date(keys, item.provider, item.record_id, item.version_family)))


def _attached_preprint_dates(metadata, identities, saved_peer_keys):
    refs = (ref for ref in (*metadata.preprint_relations, *metadata.associations)
            if explicit_version_ref(ref, identities, preprint=False))
    confirmed = {(identity.namespace, identity.value) for identity in metadata.preprint_identities}
    return preprint_dates(metadata, saved_peer_keys | preprint_date_keys(confirmed, refs))


def direct_first_public(metadata):
    """Read dates of this version without traversing its saved links."""
    preprint = metadata.effective_publication_type == 'preprint'
    evidence = tuple(item for item in (*metadata.date_evidence, *metadata.preprint_evidence)
                     if (item.kind == EvidenceDateKind.PREPRINT) == preprint)
    if not preprint and any(native_publication_date(item) for item in evidence):
        evidence = tuple(item for item in evidence if not aggregate_publication_date(item))
    date = first_public_date(evidence)
    return earliest_public_date(date, None if preprint else metadata.publication_date)


def projected_first_public(metadata, identities, peers=()):
    """Use local dates and directly linked peers, excluding contradicted v1 claims."""
    peer_preprints = tuple((part, keys) for part, keys in peers if part.effective_publication_type == 'preprint')
    peer_publications = tuple(part for part, _ in peers if part.effective_publication_type != 'preprint')
    if metadata.effective_publication_type == 'preprint':
        keys = preprint_date_keys(identities)
        evidence = preprint_dates(metadata) + tuple(item for part in peer_publications for item in preprint_dates(part, keys))
        publications = peer_publications
    else:
        keys = preprint_date_keys(key for _, identities in peer_preprints for key in identities)
        evidence = _attached_preprint_dates(metadata, identities, keys) + tuple(
            item for part, _ in peer_preprints for item in preprint_dates(part))
        publications = (metadata, *peer_publications)
    contradicted = {date_value(item) for item in inconsistent_first_versions(evidence)}
    if any(native_publication_date(item) for item in metadata.date_evidence):
        contradicted.update(date_value(item) for item in metadata.date_evidence if aggregate_publication_date(item))
    saved = metadata.first_public_at if metadata.first_public_at not in contradicted else None
    return earliest_public_date(saved, first_public_date(evidence), *(direct_first_public(part) for part in publications))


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
