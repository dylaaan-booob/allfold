"""Qualified links between formal publications and native preprints."""

from allfold.identifiers import native_rxiv_doi, normalize_external_id, strong_identifiers
from allfold.models import EvidenceDateKind
from allfold.paper_dates import earliest_public_date, first_public_date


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
    if ref.peer_doi is not None:
        keys.update(strong_identifiers({'doi': ref.peer_doi}))
    if namespace in {'biorxiv', 'medrxiv'}:
        keys.add(('doi', value))
    if namespace == 'europe_pmc':
        prefix, identifier = value.split(':', 1)
        if prefix in {'MED', 'PMC'}:
            alias = 'pmid' if prefix == 'MED' else 'pmcid'
            if normalized := normalize_external_id(alias, identifier):
                keys.add((alias, normalized))
    return frozenset(keys)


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
    # Plain publication links predate the explicit marker. Old synthetic
    # preprint-family refs carry a family, so they are not publication links.
    return ref.kind == 'version_relation' or ref.kind is None and ref.version_family is None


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
