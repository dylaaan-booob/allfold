from datetime import datetime, timezone

from allfold.models import ExternalIds, MetadataSource, ProviderWorkEvidence


def evidence(provider, *, title='Title', pmid=None):
    return ProviderWorkEvidence(title=title, publication_type='journal', external_ids=ExternalIds(doi='10.5555/evidence', **({'pmid': pmid} if pmid else {})),
        provenance=MetadataSource(provider=provider, record_id='same-record', retrieved_at=datetime(2026, 1, 1, tzinfo=timezone.utc)))


def test_formal_metadata_priority_and_relation_notes_are_stable():
    from allfold.canonicalize import completion_metadata
    from allfold.models import Author
    rows=tuple(evidence(provider,pmid='42',title=provider+' title').model_copy(update={
        'authors':(Author(name=provider+' author'),),
        'provenance':evidence(provider).provenance.model_copy(update={'role':'supplement' if provider=='pubmed' else 'discovery'})})
        for provider in ('openalex','pubmed'))
    for records in (rows,tuple(reversed(rows))):
        paper=completion_metadata(records)
        assert paper.metadata.title=='pubmed title'
        assert [author.name for author in paper.authors]==['pubmed author']
    notes=tuple(evidence('europe_pmc').model_copy(update={'provenance':evidence('europe_pmc').provenance.model_copy(
        update={'note':note})}) for note in ('Matched by title and first author','Verified source','Matched by title and first author'))
    for records in (notes,tuple(reversed(notes))):
        source,=completion_metadata(records).sources
        assert source.note=='Matched by title and first author; Verified source'
