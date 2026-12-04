"""Verify the saved research bibliography produced from native metadata."""

from allfold.canonicalize import canonicalize_records
from allfold.persistence.paper_models import PaperMetadata
from allfold.providers.discovery_evidence import normalize_openalex
from allfold.providers.pubmed import fetch_records


def test_openalex_terms_relations_and_primary_publication_source():
    work = normalize_openalex({
        'id': 'https://openalex.org/W1',
        'doi': 'https://doi.org/10.5555/journal',
        'title': 'Formal work',
        'type': 'article',
        'publication_date': '2022-01-01',
        'publication_date_precision': 'year',
        'primary_location': {'source': {
            'id': 'https://openalex.org/S2', 'type': 'journal',
            'display_name': 'Journal of Example Data', 'issn': ['1932-6203'],
        }},
        'locations': [{'landing_page_url': 'https://arxiv.org/abs/2201.12345v2'}],
        'keywords': [{'id': 'https://openalex.org/keywords/example-term', 'display_name': 'Example term'}],
        'topics': [{'id': 'https://openalex.org/T12', 'display_name': 'Example topic'}],
        'primary_topic': {'id': 'https://openalex.org/T12', 'display_name': 'Example topic'},
        'referenced_works': ['https://openalex.org/W3'],
        'related_works': ['https://openalex.org/W4'],
        'cited_by_count': 12,
    }, None)
    [paper] = canonicalize_records((work,)).papers
    metadata = PaperMetadata.from_canonical(paper, records=(work,))
    assert paper.metadata.publication_date == '2022'
    assert metadata.source_type == 'journal'
    assert metadata.source_identity.openalex_source_id == 'S2'
    assert metadata.author_keywords == ()
    assert [(term.identifier, term.role) for term in metadata.indexed_terms] == [('example-term', None)]
    assert [(topic.identifier, topic.role) for topic in metadata.topics] == [('T12', 'primary')]
    assert [ref.record_id for ref in metadata.references] == ['W3']
    assert [ref.record_id for ref in metadata.related_works] == ['W4']
    assert [(ref.provider, ref.record_id) for ref in metadata.associations] == [('arxiv', '2201.12345')]
    assert [(fact.provider, fact.count) for fact in metadata.citation_counts] == [('openalex', 12)]
    assert paper.external_ids.arxiv is None


def test_pubmed_references_and_terms_are_separate_from_article_identity():
    [record] = fetch_records('''<PubmedArticleSet><PubmedArticle>
      <MedlineCitation><PMID>621</PMID><Article>
        <ArticleTitle>A journal paper</ArticleTitle>
      </Article><KeywordList Owner="NOTNLM"><Keyword MajorTopicYN="N">Author term</Keyword></KeywordList>
      <MeshHeadingList><MeshHeading><DescriptorName UI="D018352" MajorTopicYN="Y">Probability</DescriptorName>
        <QualifierName UI="Q000379" MajorTopicYN="N">methods</QualifierName>
      </MeshHeading></MeshHeadingList></MedlineCitation>
      <PubmedData><ArticleIdList><ArticleId IdType="pubmed">621</ArticleId></ArticleIdList>
        <ReferenceList><Reference><Citation>A cited article</Citation><ArticleIdList>
          <ArticleId IdType="pubmed">622</ArticleId><ArticleId IdType="doi">10.5555/cited</ArticleId>
        </ArticleIdList></Reference></ReferenceList>
      </PubmedData></PubmedArticle></PubmedArticleSet>''')
    [paper] = canonicalize_records((record,)).papers
    metadata = PaperMetadata.from_canonical(paper, records=(record,))
    assert metadata.author_keywords == ('Author term',)
    assert [(term.identifier, term.role) for term in metadata.indexed_terms] == [
        ('D018352', 'major'), ('Q000379', None)]
    assert {(ref.provider, ref.record_id) for ref in metadata.references} == {
        ('pmid', '622'), ('doi', '10.5555/cited')}
    assert paper.external_ids.pmid == '621'
    assert paper.external_ids.doi is None


def test_existing_repository_preserves_legacy_associations_and_history_on_upgrade(tmp_path):
    from contextlib import closing
    import sqlite3

    from allfold.models import ExternalIds, ProviderRecordRef
    from allfold.persistence.paper_database import DATABASE_NAME
    from allfold.persistence.paper_models import SearchCandidate
    from allfold.persistence.paper_repository import PaperRepository

    related = ProviderRecordRef(provider='doi', record_id='10.5555/other')
    metadata = PaperMetadata(title='An existing article', related_works=(related,))
    with PaperRepository.create(tmp_path) as repository:
        repository_id = repository.repository_id
        workspace_id = repository.create_workspace('Retained Workspace').id
        enrolled = repository.admit_paper(workspace_id, direct_ids=ExternalIds(pmid='1'), metadata=metadata)
        search_id = repository.start_search(workspace_id, {'provider': 'pubmed'})
        repository.save_search_batch(workspace_id, search_id,
            (SearchCandidate(ExternalIds(pmid='2'), metadata),), retrieved_count=1)
        repository.finish_search(workspace_id, search_id)
        [staged] = repository.list_staging(workspace_id)

    path = tmp_path / DATABASE_NAME
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("PRAGMA user_version = 7")
        connection.execute("UPDATE paper_metadata SET payload = json_remove(payload, '$.associations')")
        connection.execute("UPDATE workspace_staging SET metadata = json_remove(metadata, '$.associations')")
    prior = path.read_bytes()
    with PaperRepository.open(tmp_path, read_only=True, verify_schema=True) as repository:
        assert repository.schema_version == 7
    assert path.read_bytes() == prior

    with PaperRepository.open(tmp_path, expected_repository_id=repository_id) as repository:
        assert repository.schema_version == 8
        assert repository.workspace_snapshot(workspace_id)[2] == (enrolled.paper.id,)
        history = repository.get_search_history(workspace_id, search_id)
        assert (history.retrieved_count, history.identified_count, history.new_count) == (1, 1, 1)
        for key in ({'paper_id': enrolled.paper.id}, {'staging_id': staged.staging_id}):
            detail = repository.get_literature(workspace_id, **key)
            assert detail.metadata.associations == (related,)
            assert detail.metadata.related_works == ()


def test_a_shared_doi_claim_cannot_merge_a_known_preprint_into_a_formal_paper(tmp_path):
    from allfold.models import ExternalIds
    from allfold.persistence.paper_models import SearchCandidate
    from allfold.persistence.paper_repository import PaperRepository

    doi = "10.5555/conflicting-provider-claim"
    with PaperRepository.create(tmp_path) as repository:
        workspace = repository.create_workspace('Type conflict')
        formal = repository.admit_paper(workspace.id, direct_ids=ExternalIds(doi=doi),
            metadata=PaperMetadata(title='Published journal article', publication_type='journal')).paper
        search = repository.start_search(workspace.id, {'provider': 'europe_pmc'})
        history = repository.save_search_batch(workspace.id, search,
            (SearchCandidate(ExternalIds(doi=doi, europe_pmc='PPR:PPR33'),
                PaperMetadata(title='Independently posted preprint', publication_type='preprint')),), retrieved_count=1)
        assert history.retrieved_count == 1 and history.identified_count == 0
        assert 'preprint' in history.issue.lower()
        assert repository.list_search_results(workspace.id, search) == ()
        selected = repository.get_literature(workspace.id, paper_id=formal.id)
        assert selected.metadata.publication_type == 'journal'
        assert {(item.namespace, item.value) for item in selected.identities} == {('doi', doi)}


def test_existing_collection_can_use_ordinary_identity_evidence_without_searching_related_works(tmp_path):
    from allfold.application.necessary_metadata import necessary_work_requests, paper_evidence
    from allfold.models import ExternalIds, ProviderRecordRef
    from allfold.persistence.paper_repository import PaperRepository

    with PaperRepository.create(tmp_path) as repository:
        workspace = repository.create_workspace('Metadata purposes')
        start = repository.admit_paper(workspace.id, direct_ids=ExternalIds(doi='10.5555/direct'),
            metadata=PaperMetadata(title='A saved article',
                associations=(ProviderRecordRef(provider='openalex', record_id='W17'),
                              ProviderRecordRef(provider='openalex', record_id='W19', kind='work_link')),
                related_works=(ProviderRecordRef(provider='openalex', record_id='W18'),)))
        evidence = paper_evidence(start.paper)
    work = necessary_work_requests((evidence,))
    assert {item.identifier for item in work} == {'W17'}
