"""Convert current Run evidence into the single Paper database contract."""
from __future__ import annotations

from allfold.models import EvidenceDateKind, ProviderRecordRef
from allfold.paper_dates import date_value, known_preprint_families, preprint_query_refs
from allfold.persistence.paper_models import PaperMetadata, PreprintResult
from allfold.identifiers import strong_identifiers
from allfold.pdf_facts import discovery_facts_from_records


def metadata_from_run(paper, *, records=(), first_public_complete=True):
    """Keep bibliography and independent proof; no old workflow status is stored."""
    ordinary = tuple(date_value(item) for item in paper.date_evidence
        if item.kind != EvidenceDateKind.PREPRINT and item.publication_type != 'preprint'
        and item.month is not None and item.provider != 'workspace')
    preprint_evidence = tuple(item for item in paper.date_evidence if item.kind == EvidenceDateKind.PREPRINT)
    relations = set(preprint_query_refs(preprint_evidence))
    relations.update(ref for record in records for ref in record.related_ids if ref.provider == "openalex")
    # Preserve only families established by the existing relation algorithm.
    # A preprint's link back to its formal article must not become another
    # unresolved Preprint family on the saved formal Paper.
    for identity, family in known_preprint_families(records).items():
        namespace, _, identifier = identity.partition(':')
        relations.add(ProviderRecordRef(provider=namespace, record_id=identifier,
            relation='preprint', version_family=family))
    preprints = []
    for item in preprint_evidence:
        if item.provider not in {'arxiv', 'biorxiv', 'medrxiv', 'europe_pmc', 'crossref'} or not item.record_id:
            continue
        identifier = item.record_id
        if item.provider in {'biorxiv', 'medrxiv'} and identifier.rpartition(':')[2].isdigit():
            identifier = identifier.rpartition(':')[0]
        try:
            preprints.append(PreprintResult(provider=item.provider, identifier=identifier, date=date_value(item),
                version=item.version, url=item.url, version_family=item.version_family, first_version=item.first_version))
        except ValueError:
            # The complete native fact above remains available; a source record
            # label is not always a supported normalized query identifier.
            pass
    saved_values = {record.first_public_at for record in records if record.first_public_at}
    first_public = (paper.metadata.first_public_at if first_public_complete else
        next(iter(saved_values)) if len(saved_values) == 1 else None)
    return PaperMetadata(**paper.metadata.model_dump(exclude={'first_public_at'}),
        discovered_at=paper.workflow.discovered_at, authors=paper.authors,
        journal_issns=paper.journal_issns, indexed_terms=paper.indexed_terms,
        sources=paper.sources, ordinary_dates=ordinary, preprints=tuple(preprints),
        discovery_facts=discovery_facts_from_records(records, strong_identifiers(paper.external_ids),
            preprint_root=paper.metadata.publication_type == 'preprint'),
        preprint_evidence=preprint_evidence,
        preprint_relations=tuple(sorted(relations, key=lambda ref: ref.model_dump_json())),
        first_public_at=first_public)
