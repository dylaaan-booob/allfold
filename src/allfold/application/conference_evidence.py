"""Targeted verification of a conference publication discovered through OpenAlex."""

import re

from allfold.identifiers import pmlr_article_identity
from allfold.models import MetadataSource, ProviderRecordRef
from allfold.paper_dates import collect_dates
from allfold.providers.pmlr import bibliography_key, check_proceedings, lookup_publication
from allfold.providers.provider_http import Cancelled, DiscoveryError, ProviderBudgetExceeded


OPENALEX_PUBLICATION_PROVIDERS = ('openalex', 'pmlr', 'arxiv')
_CONFERENCE_ALIASES = {'international conference on artificial intelligence and statistics': ('aistats',)}


def conference_publication(clients, work):
    """Replace the discovery bibliography only when the issuer confirms its record."""
    hints = {ref.record_id for ref in work.associations if ref.provider == 'pmlr' and ref.kind == 'hosted_location'}
    if work.provenance.provider != 'openalex' or work.external_ids.doi is not None or len(hints) != 1:
        return work
    try:
        publisher = lookup_publication(clients.provider('pmlr'), hints.pop())
    except (Cancelled, ProviderBudgetExceeded):
        raise
    except DiscoveryError:
        return work
    if (publisher is None or bibliography_key(publisher.title) != bibliography_key(work.title)
            or bibliography_key(publisher.conference) != bibliography_key(work.conference)
            or work.authors and _byline(publisher) != _byline(work)):
        return work
    formal = publisher.model_copy(update={
        'provenance': publisher.provenance.model_copy(update={'role': work.provenance.role}),
        'external_ids': publisher.external_ids.model_copy(update={'openalex': work.external_ids.openalex}),
        'source_identity': work.source_identity,
        'locations': (work.provenance, *(source for source in work.locations
            if source.version == 'publishedVersion' and pmlr_article_identity(source.url) == publisher.provenance.record_id)),
        'associations': work.associations, 'lookups': publisher.lookups + work.lookups,
        'references': work.references, 'related_works': work.related_works, 'citation_counts': work.citation_counts,
        'indexed_terms': work.indexed_terms, 'provider_topics': work.provider_topics,
    })
    try:
        return _pair_preprint(clients, formal, work)
    except (Cancelled, ProviderBudgetExceeded):
        raise
    except DiscoveryError:
        # The official article remains usable while verification of its
        # preprint relationship is still an incomplete Work lookup.
        return formal.model_copy(update={'lookups': tuple(
            lookup.model_copy(update={'status': 'partial'}) if lookup.provider == 'openalex' else lookup
            for lookup in formal.lookups)})


def _byline(record):
    return tuple(bibliography_key(author.name) for author in record.authors)


def _declares_conference(preprint, formal, year):
    name = bibliography_key(formal.conference)
    names = '|'.join(re.escape(value) for value in (name, *_CONFERENCE_ALIASES.get(name, ())))
    declaration = rf'(?:(?:accepted (?:at|by|for|to)|published (?:at|in)|to appear (?:at|in)|presented at) )?(?:(?:{names}) {year}|{year} (?:{names}))'
    confirmed = False
    for field in preprint.source_fields:
        if field.tag not in {'comment', 'journal_ref'}:
            continue
        for raw in field.values:
            claim = bibliography_key(raw)
            if re.fullmatch(declaration, claim):
                confirmed = True
            elif field.tag == 'journal_ref' or re.search(rf'\b(?:{names}) (?:19|20)\d{{2}}\b', claim):
                return False
    return confirmed


def _pair_preprint(clients, formal, work):
    arxiv_ids = {ref.record_id for ref in work.associations if ref.provider == 'arxiv' and ref.kind == 'hosted_location'}
    if len(arxiv_ids) != 1:
        return formal
    arxiv_id = arxiv_ids.pop()
    own_doi = '10.48550/arxiv.' + arxiv_id
    if set(work.related_dois) - {own_doi}:
        return formal
    native = clients.provider('arxiv').lookup('arxiv', arxiv_id)
    if len(native) != 1:
        return formal
    preprint, = native
    if (preprint.related_dois or preprint.related_ids or not all(_byline(preprint))
            or bibliography_key(preprint.title) != bibliography_key(formal.title)
            or _byline(preprint) != _byline(formal)):
        return formal
    volume = check_proceedings(clients.provider('pmlr'), formal, clients.request_cache)
    if volume is None or not _declares_conference(preprint, formal, volume[0]):
        return formal
    year, volume_url = volume
    doi = preprint.external_ids.doi or (own_doi if own_doi in work.related_dois else None)
    proof = ProviderRecordRef(provider='arxiv', record_id=arxiv_id, peer_doi=doi,
        relation='preprint', kind='conference_cross_check', note=f'{formal.conference}, {year}')
    volume_source = MetadataSource(provider='pmlr', record_id='v' + formal.volume,
                                   url=volume_url, retrieved_at=formal.provenance.retrieved_at)
    return formal.model_copy(update={
        'related_ids': (*formal.related_ids, proof),
        'locations': (*formal.locations, volume_source, preprint.provenance),
        'dates': (*formal.dates, *collect_dates((preprint,))),
    })
