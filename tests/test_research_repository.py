from dataclasses import replace
from uuid import uuid4

import pytest

from allfold.models import ExternalIds
from allfold.persistence.paper_repository import (
    IdentityConflict, InvalidPaperState, PaperMetadata, PaperRepository, StaleWriteError,
)


def test_two_research_workspaces_share_a_paper_but_not_exclusions(tmp_path):
    with PaperRepository.create(tmp_path) as repository:
        repository_id = repository.repository_id
        first = repository.create_workspace("First")
        second = repository.create_workspace("Second")
        doi = ExternalIds(doi="https://doi.org/10.1234/Shared")
        paper = repository.admit_paper(first.id, direct_ids=doi, metadata=PaperMetadata(title="Shared")).paper
        matched = repository.admit_paper(second.id, direct_ids=doi, metadata=PaperMetadata(title="Other"))
        assert matched.paper.id == paper.id and not matched.created
        assert len(repository.list_papers()) == 1

        exclusion = repository.exclude(first.id, direct_ids=doi)
        assert repository.workspace_snapshot(first.id)[2:] == ((), (exclusion,))
        assert repository.workspace_snapshot(second.id)[2:] == ((paper.id,), ())
        assert repository.get(paper.id).metadata.title == "Shared"

        repository.remove_exclusion(first.id, exclusion.id)
        assert repository.workspace_snapshot(first.id)[2:] == ((), ())
        missing = repository.exclude(first.id, direct_ids=ExternalIds(pmid="123"), title="Future")
        assert repository.match(ExternalIds(pmid="123")) is None
        assert first.id != second.id and repository_id not in {first.id, second.id}
        repository.remove_workspace(second.id)

    with PaperRepository.open(tmp_path, expected_repository_id=repository_id) as repository:
        assert repository.workspace_snapshot(first.id)[3] == (missing,)
        _, deleted, member_ids, _ = repository.workspace_snapshot(second.id)
        assert deleted.removed_at is not None and member_ids == (paper.id,)
        with pytest.raises(InvalidPaperState):
            repository.admit_paper(second.id, direct_ids=doi, metadata=PaperMetadata(title="Shared"))
        restored = repository.restore_workspace(second.id)
        assert restored.id == second.id and restored.removed_at is None
        renamed = repository.rename_workspace(first.id, "Renamed")
        assert renamed.name == "Renamed" and renamed.id == first.id


def test_concurrent_formal_admission_and_conflicts_are_atomic(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    with PaperRepository.create(tmp_path) as repository:
        first = repository.create_workspace("First")
        second = repository.create_workspace("Second")
        separate = repository.admit_paper(second.id, direct_ids=ExternalIds(pmid="123"),
                                          metadata=PaperMetadata(title="Separate")).paper
    barrier = Barrier(2)

    def admit(workspace_id, doi):
        with PaperRepository.open(tmp_path) as repository:
            barrier.wait(timeout=5)
            return repository.admit_paper(workspace_id, direct_ids=ExternalIds(doi=doi),
                                          metadata=PaperMetadata(title="Shared"))

    with ThreadPoolExecutor(max_workers=2) as pool:
        first_submit = pool.submit(admit, first.id, "10.1234/same")
        second_submit = pool.submit(admit, second.id, "https://doi.org/10.1234/SAME")
        first_result, second_result = first_submit.result(), second_submit.result()
    assert first_result.paper.id == second_result.paper.id
    assert sum((first_result.created, second_result.created)) == 1

    with PaperRepository.open(tmp_path) as repository:
        paper_id = first_result.paper.id
        before = repository.revision
        with pytest.raises(IdentityConflict):
            repository.admit_paper(first.id,
                direct_ids=ExternalIds(doi="10.1234/same", pmid="123", pmcid="PMC123"),
                metadata=PaperMetadata(title="Conflicting"))
        assert repository.revision == before
        assert repository.workspace_snapshot(first.id)[2] == (paper_id,)
        assert repository.workspace_snapshot(second.id)[2] == (separate.id, paper_id)
        assert repository.match(ExternalIds(pmcid="PMC123")) is None

        repository.remove_membership(first.id, paper_id)
        assert repository.workspace_snapshot(first.id)[2] == ()
        assert {item.id for item in repository.list_papers()} == {paper_id, separate.id}


def test_excluding_by_one_direct_id_blocks_formal_admission_by_alias(tmp_path):
    with PaperRepository.create(tmp_path) as repository:
        first = repository.create_workspace("First")
        second = repository.create_workspace("Second")
        metadata = PaperMetadata(title="Example")
        repository.exclude(first.id, direct_ids=ExternalIds(pmid="123"))
        shared = repository.admit_paper(second.id,
            direct_ids=ExternalIds(pmid="123", doi="10.1234/example"), metadata=metadata).paper
        with pytest.raises(InvalidPaperState):
            repository.admit_paper(first.id, direct_ids=ExternalIds(doi="10.1234/example"), metadata=metadata)
        assert repository.workspace_snapshot(first.id)[2] == ()
        assert repository.workspace_snapshot(second.id)[2] == (shared.id,)


@pytest.mark.parametrize('deleted', [False, True])
def test_new_alias_honors_existing_exclusion_in_its_workspace(tmp_path, deleted):
    changes = []
    with PaperRepository.create(tmp_path, on_paper_commit=changes.append) as repository:
        first = repository.create_workspace('First')
        second = repository.create_workspace('Second')
        doi = ExternalIds(doi='10.1234/example')
        metadata = PaperMetadata(title='Example')
        paper = repository.admit_paper(first.id, direct_ids=doi, metadata=metadata).paper
        exclusion = repository.exclude(first.id, direct_ids=ExternalIds(pmid='123'))
        if deleted:
            repository.remove_workspace(first.id)

        shared = repository.admit_paper(second.id,
            direct_ids=ExternalIds(doi=doi.doi, pmid='123'), metadata=metadata).paper
        assert shared.id == paper.id and shared.metadata == paper.metadata
        assert repository.workspace_snapshot(second.id)[2] == (paper.id,)
        if deleted:
            assert changes[-1].workspace_ids == {second.id}
            assert repository.workspace_snapshot(first.id)[2] == (paper.id,)
            repository.restore_workspace(first.id)
            assert changes[-1].workspace_ids == {first.id}
        else:
            assert changes[-1].workspace_ids == {first.id, second.id}
        assert repository.workspace_snapshot(first.id)[2:] == ((), (exclusion,))
        assert repository.workspace_snapshot(second.id)[2] == (paper.id,)


def test_shared_download_survives_exclusion_and_deleted_workspace_and_freezes_metadata(tmp_path):
    from allfold.persistence.paper_models import OutputOwnership

    with PaperRepository.create(tmp_path) as repository:
        first = repository.create_workspace("First")
        second = repository.create_workspace("Second")
        doi = ExternalIds(doi="10.1234/pdf")
        metadata = PaperMetadata(title="Example", abstract="Saved before acquisition")
        paper = repository.admit_paper(first.id, direct_ids=doi, metadata=metadata).paper
        repository.admit_paper(second.id, direct_ids=doi, metadata=metadata)
        token = repository.begin_download(paper.token, lifecycle_id=uuid4())
        repository.record_download_output(token, OutputOwnership(
            temporary="Documents/.test.pdf", target=token.relative_path, file=(1, 5),
            workspace=(1, 1), documents=(1, 2), staging=(1, 3), disposal=(1, 4),
            paper_directory=(1, 6), material_directory=(1, 7)))
        repository.exclude(first.id, direct_ids=doi)
        repository.remove_workspace(second.id)
        saved = repository.complete_download(token, size_bytes=512, is_pdf=False, source_version="Version of Record")
        assert saved.material.available and saved.material.source_version == "Version of Record"
        with pytest.raises(StaleWriteError):
            repository.edit_metadata(saved.token, {"abstract":"Frozen"})
        missing = repository.mark_body_missing(saved.token, saved.body)
        assert missing.material.material_id == saved.material.material_id
        assert missing.body_acquired and missing.body is None and not missing.material.available

    with PaperRepository.open(tmp_path) as repository:
        missing = repository.get(paper.id)
        assert missing.body_acquired and missing.metadata == saved.metadata
        assert missing.material == replace(saved.material, available=False)
        with pytest.raises(StaleWriteError):
            repository.edit_metadata(missing.token, {"abstract":"Still frozen"})
        with pytest.raises(StaleWriteError):
            repository.mark_body_missing(saved.token, saved.body)
        with pytest.raises(StaleWriteError):
            repository.begin_completion(missing.id, task_id=uuid4(), operation='api')
        assert repository.workspace_snapshot(second.id)[2] == (paper.id,)


def test_supplement_materials_have_independent_ids_and_do_not_freeze_the_body(tmp_path):
    from contextlib import closing
    import sqlite3

    from library_helpers import seed_body

    with PaperRepository.create(tmp_path) as repository:
        workspace = repository.create_workspace('Materials')
        paper = repository.admit_paper(workspace.id, direct_ids=ExternalIds(doi='10.1234/example'),
                                       metadata=PaperMetadata(title='Example')).paper
    supplements = ('supplement-1', 'supplement-2')
    with closing(sqlite3.connect(tmp_path / 'papers.sqlite')) as db, db:
        db.executemany("""INSERT INTO paper_material
            (suffix, paper_id, relative_path, acquired_at, available, file_device, file_inode, is_pdf)
            VALUES (?, ?, ?, '2026-12-04T01:00:00+00:00', 1, '0', '0', 0)""",
            [(suffix, str(paper.id), f'Documents/{paper.id}/{suffix}/original-{uuid4().hex}.zip')
             for suffix in supplements])
    with PaperRepository.open(tmp_path, verify_schema=True) as repository:
        unchanged = repository.get(paper.id)
        assert not unchanged.body_acquired and unchanged.material is None
        taken = seed_body(repository, unchanged.token, 'Documents/body.pdf')
        assert taken.body_acquired and taken.material.material_id == f'{paper.id}-body'
        materials, _ = repository.materials(paper.id, offset=0, limit=10)
        assert tuple(item.material_id for item in materials[1:]) == tuple(f'{paper.id}-{suffix}' for suffix in supplements)
        assert repository.list_papers() == (taken,)


def test_source_identity_and_paper_relationships_are_persisted_without_merging(tmp_path):
    from allfold.models import ProviderRecordRef
    from allfold.source_identity import OpenAlexSource, PreprintPlatform, SerialSource

    with PaperRepository.create(tmp_path) as repository:
        workspace = repository.create_workspace("Sources")
        preprint = repository.admit_paper(workspace.id, direct_ids=ExternalIds(arxiv="2401.12345v1"),
            metadata=PaperMetadata(title="Preprint", source_identity=PreprintPlatform(platform="arxiv"))).paper
        version = repository.admit_paper(workspace.id, direct_ids=ExternalIds(doi="10.48550/arxiv.2401.12345v2"),
            metadata=PaperMetadata(title="Preprint revision")).paper
        assert version.id == preprint.id
        assert repository.match(ExternalIds(doi="10.48550/arxiv.2401.12345v3")).id == preprint.id
        related = ProviderRecordRef(provider="doi", record_id="10.1234/related")
        formal = repository.admit_paper(workspace.id, direct_ids=ExternalIds(doi="10.1234/formal"),
            metadata=PaperMetadata(title="Published", source_identity=SerialSource(issn_l="0006-341X"),
                references=(related,), citations=(related,), related_works=(related,),
                preprint_relations=(ProviderRecordRef(provider="arxiv", record_id="2401.12345", relation="preprint"),))).paper
        other = repository.admit_paper(workspace.id, direct_ids=ExternalIds(pmid="48"), metadata=PaperMetadata(
            title="Non-serial", source_identity=OpenAlexSource(source_id="https://openalex.org/S42"))).paper
        unknown = repository.admit_paper(workspace.id, direct_ids=ExternalIds(pmid="49"), metadata=PaperMetadata(
            title="Unknown source", source_name="Conference Book", conference="Research Conference", pages="1–12")).paper
        assert len({formal.id, preprint.id, other.id, unknown.id}) == 4
        assert formal.metadata.actual_journal_issns == ("0006-341X",)
        assert not other.metadata.actual_journal_issns and unknown.metadata.source_identity is None
        assert unknown.metadata.pages == "1–12"
        assert repository.match(ExternalIds(doi="10.1234/related")) is None


@pytest.mark.parametrize('venue_issns', [{}, {'issn_l': '0006-341X', 'issn': ['0006-341X']}])
def test_actual_source_is_taken_from_the_work_and_not_the_query_scope(venue_issns):
    from allfold.canonicalize import canonicalize_records
    from allfold.providers.discovery_evidence import normalize_openalex
    from allfold.providers.integrated import SourceScope
    from allfold.source_identity import OpenAlexSource

    followed = SourceScope("journal", name="Followed Journal", issns=("0006-341X",))
    source = {"id":"https://openalex.org/S71", "display_name":"Conference archive", "type":"repository", **venue_issns}
    actual = {"id":"https://openalex.org/W100", "title":"Study", "primary_location":{"source":source}}
    unknown = {"id":"https://openalex.org/W101", "title":"Other study"}
    actual_record = normalize_openalex(actual, followed)
    unknown_record = normalize_openalex(unknown, followed)
    known, unknown = canonicalize_records((actual_record, unknown_record)).papers
    saved = PaperMetadata.from_canonical(known, records=(actual_record,))
    assert saved.source_identity == OpenAlexSource(source_id="S71")
    assert saved.source_name == "Conference archive" and not saved.actual_journal_issns
    assert saved.journal is None and saved.discovery_facts
    assert unknown.source_name is None and not unknown.journal_issns


@pytest.mark.parametrize('platform', ['biorxiv', 'medrxiv'])
def test_europe_pmc_preprint_has_its_attested_source(platform):
    from allfold.canonicalize import canonicalize_records
    from allfold.providers.discovery_evidence import normalize_europe_pmc
    from allfold.source_identity import PreprintPlatform

    evidence = normalize_europe_pmc({
        'source': 'PPR', 'id': 'PPR123', 'doi': '10.1101/123456', 'title': 'Preprint',
        'bookOrReportDetails': {'publisher': platform},
    }, None)
    paper, = canonicalize_records([evidence]).papers
    assert PaperMetadata.from_canonical(paper).source_identity == PreprintPlatform(platform=platform)


def test_context_is_scoped_and_survives_workspace_soft_deletion(tmp_path):
    from allfold.persistence.paper_models import ResearchConcept, ResearchContext, VocabularyIdentifier

    context = ResearchContext(topic="Study", questions=("Research question?",), concepts=(
        ResearchConcept(name="Population", terms=("Cohort",),
                        database_identifiers=(VocabularyIdentifier(database="MeSH", term_id="D123"),)),))
    with PaperRepository.create(tmp_path) as repository:
        first = repository.create_workspace("First")
        second = repository.create_workspace("Second")
        repository.set_research_context(first.id, context)
        repository.remove_workspace(first.id)
        with pytest.raises(InvalidPaperState):
            repository.set_research_context(first.id, ResearchContext(topic="Unexpected"))
    with PaperRepository.open(tmp_path) as repository:
        assert repository.get_research_context(second.id) == ResearchContext()
        assert repository.get_research_context(first.id) == context
        repository.restore_workspace(first.id)
        assert repository.get_research_context(first.id) == context


@pytest.mark.parametrize('source_id, expected', [('S101', ('0006-341X', '1541-0420')), ('S102', ('0006-341X',))])
def test_search_merges_serial_numbers_only_for_compatible_source_ids(tmp_path, source_id, expected):
    from allfold.persistence.paper_models import SearchCandidate
    from allfold.source_identity import SerialSource

    with PaperRepository.create(tmp_path) as repository:
        workspace = repository.create_workspace('Serial evidence')
        ids = ExternalIds(doi='10.5555/fixed-paper')
        paper = repository.admit_paper(workspace.id, direct_ids=ids, metadata=PaperMetadata(
            title='Example', source_name='Journal', source_identity=SerialSource(issn='0006-341X',
                openalex_source_id='S101'))).paper
        search_id = repository.start_search(workspace.id, {'provider': 'openalex'})
        repository.save_search_batch(workspace.id, search_id, (SearchCandidate(ids, PaperMetadata(
            title='Example', source_name='Journal', source_identity=SerialSource(issn='0006-341X',
                eissn='1541-0420', openalex_source_id=source_id))),), retrieved_count=1)
        metadata = repository.get(paper.id).metadata
        assert metadata.source_identity.openalex_source_id == 'S101'
        assert metadata.actual_journal_issns == expected
