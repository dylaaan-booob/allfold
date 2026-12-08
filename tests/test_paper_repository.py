"""Paper repository contracts using disposable Workspaces and real SQLite connections."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from itertools import permutations
import sqlite3
from threading import Barrier
from uuid import uuid4

import pytest

from allfold.models import EvidenceDate, ExternalIds, ProviderRecordRef
from allfold.persistence.paper_database import DATABASE_NAME
from allfold.persistence.body_files import ManagedBodyFiles
from allfold.persistence.paper_repository import (
    BodyReference, IdentityConflict, InvalidPaperState, PaperMetadata,
    PaperNotFoundError, PaperRepository, PreprintResult, StaleWriteError, WorkspaceNotFoundError,
)
from allfold.persistence.paper_models import DirectIdentity, LiteratureRef, SearchCandidate
from library_helpers import begin_test_completion, merge_test_completion, research_fixture, seed_body, seed_paper


def test_create_close_reopen_preserves_workspace_and_paper(tmp_path):
    workspace = tmp_path / "Workspace"
    workspace.mkdir()
    with PaperRepository.create(workspace) as library:
        repository_id = library.repository_id
        result = library.admit_paper(
            library.create_workspace("Topic").id,
            direct_ids=ExternalIds(doi="https://doi.org/10.1234/EXAMPLE"),
            metadata=PaperMetadata(title=" A real title "),
        )
        assert result.created
        paper = result.paper
    with PaperRepository.open(workspace, expected_repository_id=repository_id) as reopened:
        assert reopened.repository_id == repository_id
        assert reopened.get(paper.id) == paper
        assert reopened.list_papers() == (paper,)
        assert paper.metadata.title == "A real title"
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


def admit_for_completion(library, *, direct_ids=None, metadata=None):
    paper = seed_paper(library, direct_ids=ExternalIds(doi="10.1234/main") if direct_ids is None else direct_ids,
                       metadata=PaperMetadata(title="An article") if metadata is None else metadata)
    return begin_test_completion(library, paper)


def test_version_peer_admission_earlier_date_and_deletion_publish_affected_papers(tmp_path):
    commits = []
    arxiv = '2509.14522'
    with PaperRepository.create(tmp_path, on_paper_commit=commits.append) as library:
        formal_workspace = library.create_workspace('Formal')
        preprint_workspace = library.create_workspace('Preprint')
        formal = library.admit_paper(formal_workspace.id, direct_ids=ExternalIds(doi='10.5555/formal', openalex='W12'),
            metadata=PaperMetadata(title='Formal', publication_type='journal', publication_date='2026-04',
                associations=(ProviderRecordRef(provider='arxiv', record_id=arxiv, relation='preprint', kind='version_relation'),))).paper
        create(library, pmid='123')

        def projected():
            return library.snapshot(paper_id=formal.id, include_versions=True)[1][0]

        unresolved = projected()
        assert unresolved.metadata.first_public_at == '2026-04'
        assert unresolved.version_relations[0].paper_id is None
        commits.clear()

        v1 = EvidenceDate(kind='preprint', provider='arxiv', record_id=arxiv, year=2025, month=9,
                          first_version=True, version='v1', publication_type='preprint')
        preprint = library.admit_paper(preprint_workspace.id, direct_ids=ExternalIds(arxiv=arxiv),
            metadata=PaperMetadata(title='Preprint', publication_type='preprint', preprint_evidence=(v1,))).paper
        linked = projected()
        assert linked.metadata.first_public_at == '2025-09'
        assert linked.version_relations[0].paper_id == preprint.id
        assert [event.paper_ids for event in commits] == [{formal.id, preprint.id}]
        assert linked.revision == unresolved.revision + 1

        preprint = begin_test_completion(library, preprint)
        commits.clear()
        earlier = v1.model_copy(update={'day': 18, 'month': 8})
        merge_test_completion(library, preprint, preprint_evidence=(earlier,))
        dated = projected()
        assert dated.metadata.first_public_at == '2025-08-18'
        assert [event.paper_ids for event in commits] == [{formal.id, preprint.id}]
        assert dated.revision == linked.revision + 1

        commits.clear()
        merge_test_completion(library, preprint, abstract='New abstract')
        assert [event.paper_ids for event in commits] == [{preprint.id}]
        assert projected().revision == dated.revision

        library.remove_membership(preprint_workspace.id, preprint.id)
        commits.clear()
        library.delete_unreferenced_paper(preprint.id)
        after_deletion = projected()
        assert after_deletion.metadata.first_public_at == '2026-04'
        assert after_deletion.version_relations == unresolved.version_relations
        assert [event.paper_ids for event in commits] == [{formal.id, preprint.id}]
        assert after_deletion.revision == dated.revision + 1


@pytest.mark.parametrize('alias_last', [True, False])
def test_saved_version_peer_is_invalidated_by_alias_or_native_relationship(tmp_path, alias_last):
    commits = []
    with PaperRepository.create(tmp_path, on_paper_commit=commits.append) as library:
        workspace = library.create_workspace('Versions')
        doi = '10.5555/formal'
        formal_ids = ExternalIds(doi=doi) if alias_last else ExternalIds(doi=doi, pmid='42')
        formal_metadata = PaperMetadata(title='Formal', publication_type='journal', publication_date='2026-04')
        formal = library.admit_paper(workspace.id, direct_ids=formal_ids, metadata=formal_metadata).paper
        ref = ProviderRecordRef(provider='europe_pmc', record_id='MED:42', relation='published', kind='version_relation')
        preprint = library.admit_paper(workspace.id, direct_ids=ExternalIds(europe_pmc='PPR:PPR471'),
            metadata=PaperMetadata(title='Preprint', publication_type='preprint',
                preprint_relations=(ref,) if alias_last else ())).paper
        assert not library.snapshot(paper_id=formal.id, include_versions=True)[1][0].version_relations

        if alias_last:
            commits.clear()
            library.admit_paper(workspace.id, direct_ids=ExternalIds(doi=doi, pmid='42'), metadata=formal_metadata)
        else:
            preprint = begin_test_completion(library, preprint)
            commits.clear()
            merge_test_completion(library, preprint, preprint_relations=(ref,))

        assert [event.paper_ids for event in commits] == [{formal.id, preprint.id}]
        _, (published, draft) = library.snapshot_many((formal.id, preprint.id), include_versions=True)
        assert published.version_relations[0].paper_id == preprint.id
        assert draft.version_relations[0].paper_id == formal.id


def test_selecting_unrelated_papers_does_not_scan_saved_relationships(library):
    workspace = library.create_workspace('Versions')
    library.admit_paper(workspace.id, direct_ids=ExternalIds(doi='10.5555/formal', openalex='W12'),
        metadata=PaperMetadata(title='Formal', publication_type='journal',
            associations=(ProviderRecordRef(provider='arxiv', record_id='2509.14522', kind='hosted_location'),)))
    library.admit_paper(workspace.id, direct_ids=ExternalIds(arxiv='2509.14522'),
        metadata=PaperMetadata(title='Preprint', publication_type='preprint'))
    search = library.start_search(workspace.id, {'provider': 'pubmed'})
    rows = tuple(SearchCandidate(ExternalIds(pmid=str(number)), PaperMetadata(title='Unrelated'))
                 for number in range(100, 120))
    library.save_search_batch(workspace.id, search, rows, retrieved_count=len(rows))
    items = tuple(LiteratureRef(staging_id=item.staging_id) for item in library.list_staging(workspace.id))
    statements = []
    library._database.connection.set_trace_callback(statements.append)
    try:
        assert [item.status for item in library.select_batch(workspace.id, items)] == ['selected'] * len(rows)
    finally:
        library._database.connection.set_trace_callback(None)
    assert not any('JSON_EACH' in sql.upper() and 'PAPER_METADATA' in sql.upper() for sql in statements)


def test_legacy_version_index_upgrade_keeps_papers_and_observes_other_writers(tmp_path):
    path = tmp_path / DATABASE_NAME
    arxiv = '2509.14522'
    new_arxiv = '2509.14523'
    with PaperRepository.create(tmp_path) as library:
        workspace = library.create_workspace('Versions')
        formal = library.admit_paper(workspace.id, direct_ids=ExternalIds(doi='10.5555/formal', openalex='W12'),
            metadata=PaperMetadata(title='Formal', publication_type='journal',
                associations=(ProviderRecordRef(provider='arxiv', record_id=arxiv, relation='preprint', kind='version_relation'),))).paper
    with sqlite3.connect(path) as old_writer:
        old_writer.execute('DROP TRIGGER paper_version_peer_insert')
        old_writer.execute('DROP TRIGGER paper_version_peer_update')
        old_writer.execute('DROP TABLE paper_version_peer_index')
        old_writer.commit()
        original = path.read_bytes()
        with PaperRepository.open(tmp_path, read_only=True) as library:
            [view] = library.snapshot(paper_id=formal.id, include_versions=True)[1]
            assert view.version_relations[0].identifier == arxiv and view.version_relations[0].paper_id is None
        assert path.read_bytes() == original

        commits = []
        with PaperRepository.open(tmp_path, on_paper_commit=commits.append) as library:
            preprint = library.admit_paper(workspace.id, direct_ids=ExternalIds(arxiv=arxiv),
                metadata=PaperMetadata(title='Preprint', publication_type='preprint')).paper
            assert commits[-1].paper_ids == {formal.id, preprint.id}
            assert library.get(formal.id).metadata == formal.metadata
            assert library.repository_id == formal.repository_id
            library.validate()

        # A connection opened before the upgrade can still add raw relationship evidence.
        alternate = formal.metadata.associations[0].model_copy(update={'record_id': new_arxiv})
        updated = formal.metadata.model_copy(update={'associations': (alternate,)})
        old_writer.execute('UPDATE paper_metadata SET payload = ? WHERE paper_id = ?',
                           (updated.model_dump_json(), str(formal.id)))
        old_writer.commit()
        with PaperRepository.open(tmp_path, read_only=True) as library:
            [old_peer] = library.snapshot(paper_id=preprint.id, include_versions=True)[1]
            assert not old_peer.version_relations

    with PaperRepository.open(tmp_path, on_paper_commit=commits.append) as library:
        new_peer = library.admit_paper(workspace.id, direct_ids=ExternalIds(arxiv=new_arxiv),
            metadata=PaperMetadata(title='Other preprint', publication_type='preprint')).paper
        assert commits[-1].paper_ids == {formal.id, new_peer.id}
        [view] = library.snapshot(paper_id=new_peer.id, include_versions=True)[1]
        assert view.version_relations[0].paper_id == formal.id
        library.remove_membership(workspace.id, formal.id)
        library.delete_unreferenced_paper(formal.id)
        assert commits[-1].paper_ids == {formal.id, new_peer.id}
        library.validate()


@pytest.mark.parametrize("ids", [
    {"pmid": "https://pubmed.ncbi.nlm.nih.gov/12345/"}, {"wos": "wos:12345"},
    {"pmcid": "pmc12345"},
    {"arxiv": "https://arxiv.org/abs/2401.12345v2"}, {"europe_pmc": "med:12345"},
    {"biorxiv": "10.1101/2026.01.01.123456"}, {"medrxiv": "10.1101/2026.01.01.123457"},
])
def test_supported_direct_identity_can_create_without_doi(library, ids):
    paper = create(library, **ids)
    assert library.match(ExternalIds(**ids)).id == paper.id


@pytest.mark.parametrize("ids", [{}, {"crossref": "unknown"}, {"doi": "not-a-doi"}, {"dblp": "retired", "pmid": "123"}])
def test_missing_or_retired_reliable_identity_cannot_create(library, ids):
    with pytest.raises(ValueError):
        admit_for_completion(library, direct_ids=ExternalIds(**ids),
                                metadata=PaperMetadata(title="A title"))
    assert library.list_papers() == ()


@pytest.mark.parametrize("title", [None, "", " \n\t"])
def test_invalid_title_cannot_create(library, title):
    with pytest.raises(ValueError):
        admit_for_completion(library, direct_ids=ExternalIds(pmid="123"),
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
    workspace_id = library.create_workspace("Concurrent topic").id
    barrier = Barrier(4)

    def worker(spelling):
        with PaperRepository.open(tmp_path / "Workspace") as connection:
            barrier.wait(timeout=5)
            return connection.admit_paper(workspace_id, direct_ids=ExternalIds(doi=spelling),
                                               metadata=PaperMetadata(title="Concurrent article"))

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = tuple(pool.map(worker, ("10.1234/SAME", "https://doi.org/10.1234/same",
                                          "doi:10.1234/Same", "10.1234/same")))
    assert len({result.paper.id for result in results}) == 1
    assert sum(result.created for result in results) == 1
    assert len(library.list_papers()) == 1


def test_wrong_workspace_does_not_create(library, tmp_path):
    with pytest.raises(WorkspaceNotFoundError):
        library.admit_paper(uuid4(), direct_ids=ExternalIds(pmid="123"), metadata=PaperMetadata(title="Title"))
    assert library.list_papers() == ()
    with pytest.raises(StaleWriteError):
        PaperRepository.open(tmp_path / "Workspace", expected_repository_id=uuid4())


def test_dates_merge_by_precision_without_preprint_or_publication_inference(library):
    paper = admit_for_completion(library, direct_ids=ExternalIds(pmid="123"),
                  metadata=PaperMetadata(title="Article", publication_date="2024"))
    first = PaperMetadata(title="Article", ordinary_dates=("2027-02", "2024-02-29", "2027-02-03"),
                          preprints=(PreprintResult(provider="arxiv", identifier="2401.12345v2", date="2027-02-03"),))
    second = PaperMetadata(title="Article", ordinary_dates=("2027-02-04", "2027-02", "2024-02-29"))
    expected = ("2024-02-29", "2027-02-03", "2027-02-04")
    library.commit_completion(paper.token, paper.completion.task_id, first)
    merged = library.commit_completion(paper.token, paper.completion.task_id, second)
    assert merged.metadata.ordinary_dates == expected
    assert merged.metadata.publication_date == "2024"
    assert len(merged.metadata.preprints) == 1
    assert merged.metadata.preprints[0].identifier == "2401.12345"
    assert library.match(ExternalIds(arxiv="2401.12345")) is None
    other = admit_for_completion(library, direct_ids=ExternalIds(pmid="456"))
    library.commit_completion(other.token, other.completion.task_id, second)
    reversed_result = library.commit_completion(other.token, other.completion.task_id, first)
    assert reversed_result.metadata.ordinary_dates == expected
    assert reversed_result.metadata.publication_date is None
    preprint_only = admit_for_completion(library, direct_ids=ExternalIds(pmid="789"))
    result = merge_test_completion(library, preprint_only, preprints=first.preprints)
    assert result.metadata.ordinary_dates == ()


@pytest.mark.parametrize("dates", tuple(permutations(("2026-03", "2026-03-13", "2026-03-14"))))
def test_date_arrival_order_and_duplicates_have_the_same_result(library, dates):
    paper = admit_for_completion(library)
    for value in dates:
        result = merge_test_completion(library, paper, ordinary_dates=(value, value))
    assert result.metadata.ordinary_dates == ("2026-03-13", "2026-03-14")


@pytest.mark.parametrize("value", ["2026", "2026-00", "2026-13", "2026-02-29", "2024-04-31", "2026-2", "0000-01"])
def test_invalid_or_year_only_ordinary_date_is_rejected_without_guessing(library, value):
    admission = admit_for_completion(library)
    with pytest.raises(ValueError):
        merge_test_completion(library, admission, ordinary_dates=(value,))
    assert library.get(admission.id) == admission


@pytest.mark.parametrize('original_abstract', ['Methods: Results: Existing formal abstract', 'Abstract', 'No abstract available.', '…', '  Literal <T> &lt; notation\n\nMethods  '])
def test_existing_abstract_and_user_fields_survive_all_automatic_candidates(library, original_abstract):
    metadata = PaperMetadata(title="  Title  ", abstract=original_abstract)
    admission = admit_for_completion(library, direct_ids=ExternalIds(pmid="123"), metadata=metadata)
    for candidate in (None, "", " \n", "New automatic abstract"):
        result = merge_test_completion(library, admission, abstract=candidate)
        assert result.metadata == admission.metadata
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
    paper = admit_for_completion(library)
    result = merge_test_completion(library, paper, abstract=candidate)
    assert result.metadata.abstract == expected
    merged = merge_test_completion(library, paper, ordinary_dates=("2026-11",))
    assert merged.metadata.abstract == expected


@pytest.mark.parametrize("candidate", ["Abstract", "Summary:", "<h2>Abstract</h2>", "<h3>Methods</h3>", "<script>unsafe()</script>", "<!-- no abstract -->", '<img alt="No text"/>',
    'No abstract available', 'No abstract available.', 'No abstract\navailable.', '<p>Abstract unavailable.</p>', 'Please sign in to read the abstract.', 'Read more', '…', '...'])
def test_ineligible_abstract_does_not_claim_first_candidate(library, candidate):
    paper = admit_for_completion(library)
    empty = merge_test_completion(library, paper, abstract=candidate)
    assert empty.metadata.abstract is None
    populated = merge_test_completion(library, paper, abstract="Short complete result.")
    assert populated.metadata.abstract == "Short complete result."


def test_empty_abstract_does_not_claim_first_candidate(library):
    paper = admit_for_completion(library)
    for empty in (None, "", " \n\t", "<p> </p>"):
        result = merge_test_completion(library, paper, abstract=empty)
        assert result.metadata.abstract is None
    result = merge_test_completion(library, paper, abstract="<p>First valid abstract</p>")
    assert result.metadata.abstract == "First valid abstract"
    later = merge_test_completion(library, paper, abstract="Second")
    assert later.metadata.abstract == "First valid abstract"


def test_manual_abstract_revokes_only_older_abstract_candidates(library):
    paper = admit_for_completion(library)
    library.fill_missing_abstract(paper.token, 'Human abstract')
    result = merge_test_completion(library, paper, abstract='Old candidate', ordinary_dates=('2026-11',))
    assert result.metadata.abstract == 'Human abstract'
    assert result.metadata.ordinary_dates == ('2026-11',)
    with pytest.raises(StaleWriteError):
        library.fill_missing_abstract(paper.token, 'Stale Abstract')


def test_concurrent_automatic_abstracts_fill_once_without_lost_dates(library, tmp_path):
    paper = admit_for_completion(library)
    barrier = Barrier(3)

    def worker(index):
        with PaperRepository.open(tmp_path / "Workspace") as repository:
            barrier.wait(timeout=5)
            return merge_test_completion(repository, paper, abstract=f"Candidate {index}", ordinary_dates=(f"2026-11-0{index}",))

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = tuple(pool.map(worker, (1, 2, 3)))
    assert len({result.metadata.abstract for result in results}) == 1
    assert library.get(paper.id).metadata.ordinary_dates == ("2026-11-01", "2026-11-02", "2026-11-03")


def test_incremental_identities_are_atomic_and_survive_exclusion(library):
    paper = admit_for_completion(library, direct_ids=ExternalIds(doi="10.1234/first"))
    merged = merge_test_completion(library, paper, identities=(DirectIdentity("doi", '10.1234/first'), DirectIdentity('doi', "10.1234/second"), DirectIdentity('pmid', "123"),))
    assert len(merged.identities) == 3
    assert library.match(ExternalIds(doi="10.1234/second")).id == merged.id
    other = create(library, wos="WOS:456")
    with pytest.raises(IdentityConflict):
        merge_test_completion(library, paper, abstract="Must roll back", identities=(DirectIdentity('wos', "WOS:456"), DirectIdentity('pmcid', "PMC789"),))
    assert library.get(merged.id) == merged
    assert library.get(other.id) == other
    assert library.match(ExternalIds(pmcid="PMC789")) is None
    library.finish_completion(paper.id, paper.completion.task_id, status="completed")
    finished = library.get(paper.id)
    library.exclude(research_fixture(library).id, direct_ids=ExternalIds(doi="10.1234/first"))
    assert library.get(finished.id).identities == merged.identities
    assert library.match(ExternalIds(doi="10.1234/first")).id == merged.id
    assert library.match(ExternalIds(doi="10.1234/second")).id == merged.id


def test_wrong_workspace_or_missing_paper_tokens_do_not_mutate(library):
    paper = admit_for_completion(library)
    wrong_workspace = replace(paper.token, repository_id=uuid4())
    missing_paper = replace(paper.token, paper_id=uuid4())
    with pytest.raises(StaleWriteError):
        library.commit_completion(wrong_workspace, paper.completion.task_id, PaperMetadata(title="Invalid"))
    with pytest.raises(PaperNotFoundError):
        library.commit_completion(missing_paper, paper.completion.task_id, PaperMetadata(title="Invalid"))
    assert library.get(paper.id) == paper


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
    with ManagedBodyFiles(workspace, attempt) as files:
        proof = files.prepare()
        library.record_download_output(attempt, proof)
        (workspace / proof.temporary).write_bytes(name.encode())
        saved = library.complete_download(attempt, size_bytes=files.publish(proof), is_pdf=False)
        files.cleanup(proof, associated=True)
        assert (workspace / saved.body.relative_path).read_bytes() == name.encode()
    assert library.get(paper.id) == saved
    with pytest.raises(InvalidPaperState, match="already has a body"):
        library.begin_download(saved.token, lifecycle_id=uuid4())
    assert library.get(paper.id) == saved
    cleared = library.mark_body_missing(saved.token, saved.body)
    with pytest.raises(StaleWriteError):
        library.begin_download(saved.token, lifecycle_id=uuid4())
    assert library.get(paper.id) == cleared


def test_invalid_model_copy_is_revalidated_before_creation(library):
    with pytest.raises(ValueError):
        admit_for_completion(library, direct_ids=ExternalIds(pmid="123"),
                                metadata=PaperMetadata(title="Valid").model_copy(update={"title": " "}))
    with pytest.raises(ValueError):
        admit_for_completion(library, direct_ids=ExternalIds(pmid="123").model_copy(update={"dblp": "retired"}),
                                metadata=PaperMetadata(title="Valid"))
    assert library.list_papers() == ()


def test_library_snapshot_revision_covers_local_edits_and_identity_primary_is_stable(library):
    from datetime import datetime, timezone

    discovered = datetime(2026, 1, 2, 3, 4, tzinfo=timezone.utc)
    first_revision, papers = library.snapshot()
    assert first_revision == 0 and papers == ()
    admission = admit_for_completion(library, direct_ids=ExternalIds(doi='10.1234/primary', pmid='123'),
        metadata=PaperMetadata(title='Original title', discovered_at=discovered))
    created = admission
    assert created.primary_identity == DirectIdentity('doi', '10.1234/primary')
    before, _ = library.snapshot()
    edited = library.fill_missing_abstract(created.token, 'Human abstract')
    merged = merge_test_completion(library, admission, identities=(DirectIdentity("doi", '10.1234/primary'), DirectIdentity('doi', '10.1234/alias'),))
    revision, papers = library.snapshot()
    assert revision > before > first_revision
    assert papers == (merged,)
    assert merged.revision > edited.revision > created.revision
    assert merged.primary_identity == created.primary_identity
    assert merged.metadata.discovered_at == discovered


def test_primary_identity_and_all_formal_ids_survive_multi_identity_capture(library):
    identities = (DirectIdentity('doi', '10.1234/another'), DirectIdentity('openalex', 'W123'))
    paper = seed_paper(library, direct_ids=ExternalIds(doi='10.1234/primary'),
        additional_identities=identities, metadata=PaperMetadata(title='Article'))
    assert paper.primary_identity == DirectIdentity('doi', '10.1234/primary')
    assert library.match(ExternalIds(doi='10.1234/another')).id == paper.id
    library.exclude(research_fixture(library).id, direct_ids=ExternalIds(doi='10.1234/primary'))
    saved = library.get(paper.id)
    assert saved.primary_identity == paper.primary_identity
    assert set(saved.identities) == {DirectIdentity('doi', '10.1234/primary'), identities[0]}
    assert saved.metadata.openalex_works == ('W123',)
    assert library.match(ExternalIds(openalex='W123')) is None
