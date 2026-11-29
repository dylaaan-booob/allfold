"""Paper repository contracts using disposable Workspaces and real SQLite connections."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from itertools import permutations
from threading import Barrier
from uuid import uuid4

import pytest

from allfold.models import ExternalIds
from allfold.persistence.body_files import ManagedBodyFiles
from allfold.persistence.paper_repository import (
    BodyReference, IdentityConflict, InvalidPaperState, MetadataDelta, PaperMetadata,
    PaperNotFoundError, PaperRepository, PreprintResult, StaleWriteError,
)
from library_helpers import seed_body, seed_paper


def test_create_close_reopen_preserves_workspace_and_paper(tmp_path):
    workspace = tmp_path / "Workspace"
    workspace.mkdir()
    with PaperRepository.create(workspace) as library:
        workspace_id = library.workspace_id
        result = library.admit_collection(
            workspace_id, lifecycle_id=uuid4(), branches=(),
            direct_ids=ExternalIds(doi="https://doi.org/10.1234/EXAMPLE"),
            metadata=PaperMetadata(title=" A real title ", notes="Keep my notes"),
        )
        assert result.created and result.admitted
        paper = library.finish_collection(result.token)
    with PaperRepository.open(workspace, expected_workspace_id=workspace_id) as reopened:
        assert reopened.workspace_id == workspace_id
        assert reopened.get(paper.id) == paper
        assert reopened.list_papers() == (paper,)
        assert paper.metadata.title == "A real title"
        assert paper.metadata.notes == "Keep my notes"
        assert {(identity.namespace, identity.value) for identity in paper.identities} == {
            ("doi", "10.1234/example"),
        }


@pytest.fixture
def library(tmp_path):
    workspace = tmp_path / "Workspace"
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        yield repository


def create(library, **ids):
    return seed_paper(library, direct_ids=ExternalIds(**(ids or {"doi": "10.1234/main"})),
                      metadata=PaperMetadata(title="An article"))


def admit(library, *, direct_ids=None, metadata=None, branches=("api",), **qualification):
    return library.admit_collection(library.workspace_id, lifecycle_id=uuid4(), branches=branches,
        direct_ids=ExternalIds(doi="10.1234/main") if direct_ids is None else direct_ids,
        metadata=PaperMetadata(title="An article") if metadata is None else metadata, **qualification)


@pytest.mark.parametrize("ids", [
    {"pmid": "https://pubmed.ncbi.nlm.nih.gov/12345/"}, {"wos": "wos:12345"},
    {"openalex": "https://openalex.org/W12345"}, {"pmcid": "pmc12345"},
    {"arxiv": "https://arxiv.org/abs/2401.12345v2"}, {"europe_pmc": "med:12345"},
    {"biorxiv": "10.1101/2026.01.01.123456"}, {"medrxiv": "10.1101/2026.01.01.123457"},
])
def test_supported_direct_identity_can_create_without_doi(library, ids):
    paper = create(library, **ids)
    assert library.match(ExternalIds(**ids)).id == paper.id


@pytest.mark.parametrize("ids", [{}, {"crossref": "unknown"}, {"doi": "not-a-doi"}, {"dblp": "retired", "pmid": "123"}])
def test_missing_or_retired_reliable_identity_cannot_create(library, ids):
    with pytest.raises(ValueError):
        admit(library, direct_ids=ExternalIds(**ids),
                                metadata=PaperMetadata(title="A title"))
    assert library.list_papers() == ()


@pytest.mark.parametrize("title", [None, "", " \n\t"])
def test_invalid_title_cannot_create(library, title):
    with pytest.raises(ValueError):
        admit(library, direct_ids=ExternalIds(pmid="123"),
                                metadata={"title": title})
    assert library.list_papers() == ()


def test_title_and_unknown_ids_never_merge_papers(library):
    first = create(library, pmid="123")
    second = create(library, pmid="456")
    assert first.id != second.id


def test_multi_identity_conflict_has_no_partial_rows_or_new_index(library):
    first, second = create(library, pmid="123"), create(library, doi="10.1234/other")
    with pytest.raises(IdentityConflict):
        create(library, pmid="123", doi="10.1234/other", wos="WOS:999")
    assert library.match(ExternalIds(wos="WOS:999")) is None
    assert set(library.list_papers()) == {first, second}


def test_concurrent_normalized_identity_creation_has_one_uuid(library, tmp_path):
    workspace_id = library.workspace_id
    barrier = Barrier(4)

    def worker(spelling):
        with PaperRepository.open(tmp_path / "Workspace") as connection:
            barrier.wait(timeout=5)
            return connection.admit_collection(workspace_id, lifecycle_id=uuid4(), branches=(), direct_ids=ExternalIds(doi=spelling),
                                               metadata=PaperMetadata(title="Concurrent article"))

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = tuple(pool.map(worker, ("10.1234/SAME", "https://doi.org/10.1234/same",
                                          "doi:10.1234/Same", "10.1234/same")))
    assert len({result.paper.id for result in results}) == 1
    assert sum(result.created for result in results) == 1
    assert sum(result.admitted for result in results) == 1
    assert len({result.token for result in results}) == 1
    assert len(library.list_papers()) == 1


def test_wrong_workspace_does_not_create(library, tmp_path):
    with pytest.raises(StaleWriteError):
        library.admit_collection(uuid4(), lifecycle_id=uuid4(), branches=(), direct_ids=ExternalIds(pmid="123"), metadata=PaperMetadata(title="Title"))
    assert library.list_papers() == ()
    with pytest.raises(StaleWriteError):
        PaperRepository.open(tmp_path / "Workspace", expected_workspace_id=uuid4())


def test_exclusion_clear_and_rebuild_keep_identity_and_invalidate_old_writes(library):
    ids = ExternalIds(doi="10.1234/main", pmid="123")
    original = admit(library, direct_ids=ids)
    paper, token = original.paper, original.token
    excluded = library.exclude(paper.token)
    for stale in (token, replace(token, write=excluded.token)):
        with pytest.raises(StaleWriteError):
            library.commit_collection_branch(stale, "api", sequence=1, delta=MetadataDelta(abstract="Late result"))
    library.commit_collection_branch(token, "api", sequence=1, outcome="cancelled")
    library.finish_collection(token)
    cleared = library.clear_metadata(excluded.token)
    assert cleared.metadata is None and cleared.excluded
    assert cleared.identities == paper.identities
    assert library.match(ExternalIds(pmid="123")).id == paper.id
    excluded_hit = admit(library, direct_ids=ids, metadata=PaperMetadata(title="Do not recreate"))
    assert not excluded_hit.created and not excluded_hit.admitted and excluded_hit.paper == cleared
    released = library.unexclude(cleared.token)
    assert released.metadata is None
    with pytest.raises(StaleWriteError):
        admit(library, direct_ids=ids)
    rebuilt = admit(library, direct_ids=ExternalIds(pmid="123", wos="WOS:456"),
        metadata=PaperMetadata(title="Fresh Run result"), expected_token=released.token, allow_rebuild=True)
    assert rebuilt.paper.id == paper.id
    assert rebuilt.paper.metadata.title == "Fresh Run result"
    assert rebuilt.paper.metadata_generation > cleared.metadata_generation
    for old in (paper, excluded, cleared, released):
        with pytest.raises(StaleWriteError):
            admit(library, direct_ids=ids, expected_token=old.token, allow_rebuild=True)
    with pytest.raises(StaleWriteError):
        library.commit_collection_branch(token, "api", sequence=2, delta=MetadataDelta(abstract="Old result"))
    new = library.commit_collection_branch(rebuilt.token, "api", sequence=1, delta=MetadataDelta(abstract="New result"))
    assert new.metadata.abstract == "New result"


def test_dates_merge_by_precision_without_preprint_or_publication_inference(library):
    paper = admit(library, direct_ids=ExternalIds(pmid="123"),
                  metadata=PaperMetadata(title="Article", publication_date="2024"))
    first = MetadataDelta(ordinary_dates=("2027-02", "2024-02-29", "2027-02-03"),
                          preprints=(PreprintResult(provider="arxiv", identifier="2401.12345v2", date="2027-02-03"),))
    second = MetadataDelta(ordinary_dates=("2027-02-04", "2027-02", "2024-02-29"))
    expected = ("2024-02-29", "2027-02-03", "2027-02-04")
    library.commit_collection_branch(paper.token, "api", sequence=1, delta=first)
    merged = library.commit_collection_branch(paper.token, "api", sequence=2, delta=second)
    assert merged.metadata.ordinary_dates == expected
    assert merged.metadata.publication_date == "2024"
    assert len(merged.metadata.preprints) == 1
    assert merged.metadata.preprints[0].identifier == "2401.12345"
    assert library.match(ExternalIds(arxiv="2401.12345")) is None
    other = admit(library, direct_ids=ExternalIds(pmid="456"))
    library.commit_collection_branch(other.token, "api", sequence=1, delta=second)
    reversed_result = library.commit_collection_branch(other.token, "api", sequence=2, delta=first)
    assert reversed_result.metadata.ordinary_dates == expected
    assert reversed_result.metadata.publication_date is None
    preprint_only = admit(library, direct_ids=ExternalIds(pmid="789"))
    result = library.commit_collection_branch(preprint_only.token, "api", sequence=1,
        delta=MetadataDelta(preprints=first.preprints))
    assert result.metadata.ordinary_dates == ()


@pytest.mark.parametrize("dates", tuple(permutations(("2026-03", "2026-03-13", "2026-03-14"))))
def test_date_arrival_order_and_duplicates_have_the_same_result(library, dates):
    paper = admit(library)
    for sequence, value in enumerate(dates, 1):
        result = library.commit_collection_branch(paper.token, "api", sequence=sequence,
            delta=MetadataDelta(ordinary_dates=(value, value)))
    assert result.metadata.ordinary_dates == ("2026-03-13", "2026-03-14")


@pytest.mark.parametrize("value", ["2026", "2026-00", "2026-13", "2026-02-29", "2024-04-31", "2026-2", "0000-01"])
def test_invalid_or_year_only_ordinary_date_is_rejected_without_guessing(library, value):
    admission = admit(library)
    with pytest.raises(ValueError):
        library.commit_collection_branch(admission.token, "api", sequence=1, delta={"ordinary_dates": (value,)})
    assert library.get(admission.paper.id) == admission.paper


@pytest.mark.parametrize('original_abstract', ['Methods: Results: Existing formal abstract', 'Abstract', 'No abstract available.', '…', '  Literal <T> &lt; notation\n\nMethods  '])
def test_existing_abstract_and_user_fields_survive_all_automatic_candidates(library, original_abstract):
    metadata = PaperMetadata(title="  Title  ", abstract=original_abstract, notes="  Keep\nnotes\n ")
    admission = admit(library, direct_ids=ExternalIds(pmid="123"), metadata=metadata)
    for sequence, candidate in enumerate((None, "", " \n", "New automatic abstract"), 1):
        result = library.commit_collection_branch(admission.token, "api", sequence=sequence,
            delta=MetadataDelta(abstract=candidate))
        assert result.metadata == admission.paper.metadata
        assert result.metadata.abstract == original_abstract


@pytest.mark.parametrize("candidate, expected", [
    ("We estimate <T> and x < y.", "We estimate <T> and x < y."),
    ("We refer to <p> and estimate <T>.", "We refer to <p> and estimate <T>."),
    ("<p>First line.<br/>Second line with &lt;T&gt;.</p>", "First line.\nSecond line with <T>."),
    ("<p>Scientific <T>notation</T> and <X/>.</p>", "Scientific <T>notation</T> and <X/>."),
    ("<h2>Abstract</h2><h3>Background</h3><p>α &lt; β; P &lt; 0.05.</p><h3>Methods</h3><p>First line.<br>Second line.</p><h3>Results</h3><p>n &gt; 2.</p>",
     "Background\nα < β; P < 0.05.\nMethods\nFirst line.\nSecond line.\nResults\nn > 2."),
    ("Abstract:\nBackground: α < β.\nMethods: n < 5.\nResults: x ≥ 2.",
     "Background: α < β.\nMethods: n < 5.\nResults: x ≥ 2."),
])
def test_new_abstract_preserves_internal_headings_science_and_paragraphs(library, candidate, expected):
    paper = admit(library)
    result = library.commit_collection_branch(paper.token, "api", sequence=1, delta=MetadataDelta(abstract=candidate))
    assert result.metadata.abstract == expected
    library.edit_metadata(result.token, {"notes": "Human notes"})
    merged = library.commit_collection_branch(paper.token, "api", sequence=2,
        delta=MetadataDelta(ordinary_dates=("2026-11",)))
    assert merged.metadata.abstract == expected


@pytest.mark.parametrize("candidate", ["Abstract", "Summary:", "<h2>Abstract</h2>", "<h3>Methods</h3>", "<script>unsafe()</script>", "<!-- no abstract -->", '<img alt="No text"/>',
    'No abstract available', 'No abstract available.', 'No abstract\navailable.', '<p>Abstract unavailable.</p>', 'Please sign in to read the abstract.', 'Read more', '…', '...'])
def test_ineligible_abstract_does_not_claim_first_candidate(library, candidate):
    paper = admit(library)
    empty = library.commit_collection_branch(paper.token, "api", sequence=1, delta=MetadataDelta(abstract=candidate))
    assert empty.metadata.abstract is None
    populated = library.commit_collection_branch(paper.token, "api", sequence=2,
        delta=MetadataDelta(abstract="Short complete result."))
    assert populated.metadata.abstract == "Short complete result."


def test_empty_abstract_does_not_claim_first_candidate_and_unrelated_edits_preserve_authority(library):
    paper = admit(library)
    for sequence, empty in enumerate((None, "", " \n\t", "<p> </p>"), 1):
        result = library.commit_collection_branch(paper.token, "api", sequence=sequence,
            delta=MetadataDelta(abstract=empty))
        assert result.metadata.abstract is None
    edited = library.edit_metadata(paper.paper.token, {"title": "Human title", "notes": "Human notes"})
    result = library.commit_collection_branch(paper.token, "api", sequence=5,
        delta=MetadataDelta(abstract="<p>First valid abstract</p>"))
    assert result.metadata.title == edited.metadata.title
    assert result.metadata.notes == "Human notes"
    assert result.metadata.abstract == "First valid abstract"
    later = library.commit_collection_branch(paper.token, "api", sequence=6, delta=MetadataDelta(abstract="Second"))
    assert later.metadata.abstract == "First valid abstract"


@pytest.mark.parametrize("manual", ["Human abstract", "", None])


def test_manual_abstract_edit_revokes_only_older_abstract_candidates(library, manual):
    paper = admit(library)
    library.edit_metadata(paper.paper.token, {"abstract": manual, "notes": "Human notes"})
    result = library.commit_collection_branch(paper.token, "api", sequence=1,
        delta=MetadataDelta(abstract="Old candidate", ordinary_dates=("2026-11",)))
    assert result.metadata.abstract == (manual or None)
    assert result.metadata.ordinary_dates == ("2026-11",)
    assert result.metadata.notes == "Human notes"
    with pytest.raises(StaleWriteError):
        library.edit_metadata(paper.paper.token, {"abstract": "Stale local edit"})
    if not manual:
        library.commit_collection_branch(paper.token, "api", sequence=2, outcome="failed")
        failed = library.finish_collection(paper.token)
        retry = library.retry_collection(failed.token, expected_attempt=paper.token.attempt,
            lifecycle_id=uuid4(), branches=("api",))
        refreshed = library.commit_collection_branch(retry.token, "api", sequence=1,
            delta=MetadataDelta(abstract="Fresh candidate"))
        assert refreshed.metadata.abstract == "Fresh candidate"


def test_concurrent_automatic_abstracts_fill_once_without_lost_dates(library, tmp_path):
    paper = admit(library, branches=("candidate-1", "candidate-2", "candidate-3"))
    barrier = Barrier(3)

    def worker(index):
        with PaperRepository.open(tmp_path / "Workspace") as repository:
            barrier.wait(timeout=5)
            return repository.commit_collection_branch(paper.token, f"candidate-{index}", sequence=1,
                delta=MetadataDelta(abstract=f"Candidate {index}", ordinary_dates=(f"2026-11-0{index}",)))

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = tuple(pool.map(worker, (1, 2, 3)))
    assert len({result.metadata.abstract for result in results}) == 1
    assert library.get(paper.paper.id).metadata.ordinary_dates == ("2026-11-01", "2026-11-02", "2026-11-03")


def test_incremental_identities_are_atomic_and_all_survive_clearing(library):
    paper = admit(library, direct_ids=ExternalIds(doi="10.1234/first"))
    merged = library.commit_collection_branch(paper.token, "api", sequence=1,
        direct_ids=ExternalIds(doi="10.1234/second", pmid="123"))
    assert len(merged.identities) == 3
    assert library.match(ExternalIds(doi="10.1234/second")).id == merged.id
    other = create(library, wos="WOS:456")
    with pytest.raises(IdentityConflict):
        library.commit_collection_branch(paper.token, "api", sequence=2, delta=MetadataDelta(abstract="Must roll back"),
            direct_ids=ExternalIds(wos="WOS:456", pmcid="PMC789"))
    assert library.get(merged.id) == merged
    assert library.get(other.id) == other
    assert library.match(ExternalIds(pmcid="PMC789")) is None
    library.commit_collection_branch(paper.token, "api", sequence=2, outcome="completed")
    finished = library.finish_collection(paper.token)
    cleared = library.clear_metadata(library.exclude(finished.token).token)
    assert cleared.identities == merged.identities
    assert library.match(ExternalIds(doi="10.1234/first")).id == merged.id
    assert library.match(ExternalIds(doi="10.1234/second")).id == merged.id


def test_restore_never_reactivates_pre_exclusion_tokens(library):
    original = admit(library)
    paper = original.paper
    restored = library.restore(library.exclude(paper.token).token)
    assert not restored.excluded
    assert restored.metadata == paper.metadata
    with pytest.raises(StaleWriteError):
        library.commit_collection_branch(original.token, "api", sequence=1, delta=MetadataDelta(abstract="Stale"))
    with pytest.raises(StaleWriteError):
        library.begin_download(paper.token, lifecycle_id=uuid4())
    library.commit_collection_branch(original.token, "api", sequence=1, outcome="cancelled")
    cancelled = library.finish_collection(original.token)
    retry = library.retry_collection(cancelled.token, expected_attempt=original.token.attempt,
        lifecycle_id=uuid4(), branches=("api",))
    fresh = library.commit_collection_branch(retry.token, "api", sequence=1, delta=MetadataDelta(abstract="Fresh"))
    assert fresh.metadata.abstract == "Fresh"


def test_only_released_placeholders_accept_new_run_results(library):
    paper = create(library)
    ids = ExternalIds(doi="10.1234/main")
    metadata = PaperMetadata(title="New result")
    with pytest.raises(InvalidPaperState):
        library.clear_metadata(paper.token)
    match = admit(library, direct_ids=ids, metadata=metadata)
    assert not match.created and not match.admitted and match.paper == paper
    with pytest.raises(InvalidPaperState):
        library.unexclude(paper.token)
    excluded = library.exclude(paper.token)
    excluded_hit = admit(library, direct_ids=ids, metadata=metadata)
    assert not excluded_hit.created and not excluded_hit.admitted and excluded_hit.paper == excluded
    cleared = library.clear_metadata(excluded.token)
    cleared_hit = admit(library, direct_ids=ids, metadata=metadata)
    assert not cleared_hit.created and not cleared_hit.admitted and cleared_hit.paper == cleared
    with pytest.raises(InvalidPaperState):
        library.restore(cleared.token)
    released = library.unexclude(cleared.token)
    with pytest.raises(StaleWriteError):
        admit(library, direct_ids=ExternalIds(pmid="999"), metadata=metadata,
            expected_token=released.token, allow_rebuild=True)
    with pytest.raises(InvalidPaperState):
        library.edit_metadata(released.token, {"notes": "Cannot invent content"})
    with pytest.raises(ValueError):
        admit(library, direct_ids=ids, metadata={"title": " "}, expected_token=released.token, allow_rebuild=True)
    assert library.get(paper.id) == released


def test_wrong_workspace_or_missing_paper_tokens_do_not_mutate(library):
    paper = admit(library)
    wrong_workspace = replace(paper.token, write=replace(paper.token.write, workspace_id=uuid4()))
    missing_paper = replace(paper.token, write=replace(paper.token.write, paper_id=uuid4()))
    with pytest.raises(StaleWriteError):
        library.commit_collection_branch(wrong_workspace, "api", sequence=1, delta=MetadataDelta(abstract="Wrong Workspace"))
    with pytest.raises(PaperNotFoundError):
        library.commit_collection_branch(missing_paper, "api", sequence=1, delta=MetadataDelta(abstract="Missing Paper"))
    assert library.get(paper.paper.id) == paper.paper


def test_arxiv_doi_mapping_reuses_existing_direct_normalization(library):
    paper = create(library, arxiv="2401.12345v1")
    matched = create(library, doi="10.48550/arXiv.2401.12345v2")
    assert matched.id == paper.id


def test_concurrent_download_admissions_have_one_current_body_slot(library, tmp_path):
    paper = create(library)
    workspace = tmp_path / "Workspace"
    barrier = Barrier(2)

    def worker(name):
        with PaperRepository.open(workspace) as repository:
            barrier.wait(timeout=5)
            try:
                return repository.begin_download(paper.token, lifecycle_id=uuid4()), name
            except InvalidPaperState:
                return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        (attempt, name), = (result for result in pool.map(worker, ("first", "second")) if result is not None)
    with ManagedBodyFiles(workspace, paper.id, attempt.attempt) as files:
        proof = files.prepare()
        library.record_download_output(attempt, proof)
        (workspace / proof.temporary).write_bytes(name.encode())
        saved = library.complete_download(attempt, size_bytes=files.publish(proof))
        files.cleanup(proof, associated=True)
        assert (workspace / saved.body.relative_path).read_bytes() == name.encode()
    assert library.get(paper.id) == saved
    with pytest.raises(InvalidPaperState, match="already has a body"):
        library.begin_download(saved.token, lifecycle_id=uuid4())
    assert library.get(paper.id) == saved
    cleared = library.clear_current_body(saved.token, saved.body)
    with pytest.raises(StaleWriteError):
        library.begin_download(saved.token, lifecycle_id=uuid4())
    assert library.get(paper.id) == cleared


def test_rebuild_conflicting_identity_is_atomic_and_retains_placeholder(library):
    paper = create(library, pmid="123")
    other = create(library, wos="WOS:456")
    placeholder = library.unexclude(library.clear_metadata(library.exclude(paper.token).token).token)
    with pytest.raises(IdentityConflict):
        admit(library, direct_ids=ExternalIds(pmid="123", wos="WOS:456", pmcid="PMC789"),
              metadata=PaperMetadata(title="Conflicting Run result"), expected_token=placeholder.token,
              allow_rebuild=True)
    assert library.get(paper.id) == placeholder
    assert library.get(other.id) == other
    assert library.match(ExternalIds(pmcid="PMC789")) is None


def test_invalid_model_copy_is_revalidated_before_creation(library):
    with pytest.raises(ValueError):
        admit(library, direct_ids=ExternalIds(pmid="123"),
                                metadata=PaperMetadata(title="Valid").model_copy(update={"title": " "}))
    with pytest.raises(ValueError):
        admit(library, direct_ids=ExternalIds(pmid="123").model_copy(update={"dblp": "retired"}),
                                metadata=PaperMetadata(title="Valid"))
    assert library.list_papers() == ()


def test_body_slot_survives_metadata_clear_and_can_be_obtained_again(library, tmp_path):
    paper = create(library)
    path = "Documents/paper.pdf"
    source_url = "https://example.org/paper.pdf"
    body = BodyReference(relative_path=path, source_url=source_url, size_bytes=42)
    linked = seed_body(library, paper.token, path, source_url=source_url, size_bytes=42)
    assert linked.body == body
    assert not (tmp_path / "Workspace" / "Documents").exists()
    with pytest.raises(StaleWriteError):
        library.begin_download(paper.token, lifecycle_id=uuid4())
    excluded = library.exclude(linked.token)
    with pytest.raises(StaleWriteError):
        library.begin_download(excluded.token, lifecycle_id=uuid4())
    cleared = library.clear_metadata(excluded.token)
    assert cleared.body == body
    with pytest.raises(StaleWriteError):
        library.begin_download(cleared.token, lifecycle_id=uuid4())
    released = library.unexclude(cleared.token)
    with pytest.raises(StaleWriteError):
        library.begin_download(released.token, lifecycle_id=uuid4())
    rebuilt = admit(library, metadata=PaperMetadata(title="New result"), expected_token=released.token,
        allow_rebuild=True)
    assert rebuilt.paper.body == body
    without_body = library.clear_current_body(rebuilt.paper.token, body)
    assert without_body.body is None and without_body.metadata == rebuilt.paper.metadata
    assert without_body.identities == paper.identities
    # A body-local edit does not invalidate unrelated metadata work.
    updated = library.commit_collection_branch(rebuilt.token, "api", sequence=1, outcome="completed",
        delta=MetadataDelta(abstract="Valid metadata"))
    assert updated.metadata.abstract == "Valid metadata"
    settled = library.finish_collection(rebuilt.token)
    assert seed_body(library, settled.token, path, source_url=source_url, size_bytes=42).body == body
    with PaperRepository.open(tmp_path / "Workspace") as reopened:
        assert reopened.get(paper.id).body == body


def test_library_snapshot_revision_covers_local_edits_and_identity_primary_is_stable(library):
    from datetime import datetime, timezone
    from allfold.persistence.paper_repository import DirectIdentity

    discovered = datetime(2026, 1, 2, 3, 4, tzinfo=timezone.utc)
    first_revision, papers = library.snapshot()
    assert first_revision == 0 and papers == ()
    admission = admit(library, direct_ids=ExternalIds(doi='10.1234/primary', pmid='123'),
        metadata=PaperMetadata(title='Original title', discovered_at=discovered))
    created = admission.paper
    assert created.primary_identity == DirectIdentity('doi', '10.1234/primary')
    before, _ = library.snapshot()
    edited = library.edit_metadata(created.token, {'title': 'Human title'})
    merged = library.commit_collection_branch(admission.token, 'api', sequence=1, direct_ids=ExternalIds(doi='10.1234/alias'))
    revision, papers = library.snapshot()
    assert revision > before > first_revision
    assert papers == (merged,)
    assert merged.revision > edited.revision > created.revision
    assert merged.primary_identity == created.primary_identity
    assert merged.metadata.discovered_at == discovered


def test_primary_identity_and_all_formal_ids_survive_multi_identity_capture(library):
    from allfold.persistence.paper_repository import DirectIdentity
    identities = (DirectIdentity('doi', '10.1234/another'), DirectIdentity('openalex', 'W123'))
    paper = seed_paper(library, direct_ids=ExternalIds(doi='10.1234/primary'),
        additional_identities=identities, metadata=PaperMetadata(title='Article'))
    assert paper.primary_identity == DirectIdentity('doi', '10.1234/primary')
    assert library.match(ExternalIds(doi='10.1234/another')).id == paper.id
    cleared = library.clear_metadata(library.exclude(paper.token).token)
    assert cleared.primary_identity == paper.primary_identity
    assert set(cleared.identities) == {DirectIdentity('doi', '10.1234/primary'), *identities}
