from contextlib import closing
import sqlite3
from uuid import uuid4

import pytest

from allfold.models import ExternalIds, MetadataSource, ProviderRecordRef
from allfold.persistence.paper_database import APPLICATION_ID, DATABASE_NAME
from allfold.persistence.paper_models import LiteratureRef, ResearchContext, SearchCandidate
from allfold.persistence.paper_repository import PaperMetadata, PaperRepository, PaperStorageError, StaleWriteError


def test_ai01_database_can_be_qualified_read_only_then_migrated_in_place(tmp_path):
    from allfold.persistence.paper_database import SCHEMA_V6

    repository_id, workspace_id, paper_id, material_id = uuid4(), uuid4(), uuid4(), uuid4()
    staging_id, search_id = uuid4(), uuid4()
    path = tmp_path / DATABASE_NAME
    with closing(sqlite3.connect(path)) as connection, connection:
        for statement in SCHEMA_V6:
            connection.execute(statement)
        connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
        connection.execute("PRAGMA user_version = 6")
        connection.execute("INSERT INTO repository_info VALUES (1, ?)", (str(repository_id),))
        connection.execute("INSERT INTO repository_state VALUES (1, 4)")
        connection.execute("INSERT INTO research_workspace(workspace_id, name, context) VALUES (?, ?, ?)",
                           (str(workspace_id), "Existing topic", '{"topic":"Existing context"}'))
        connection.execute("INSERT INTO paper_core(paper_id) VALUES (?)", (str(paper_id),))
        connection.execute("INSERT INTO paper_projection(paper_id, primary_namespace, primary_value) VALUES (?, 'pmid', '123')",
                           (str(paper_id),))
        connection.execute("INSERT INTO paper_identities VALUES ('pmid', '123', ?)", (str(paper_id),))
        connection.execute("INSERT INTO paper_metadata(paper_id, payload) VALUES (?, ?)",
                           (str(paper_id), '{"title":"Existing Paper"}'))
        connection.execute("INSERT INTO workspace_membership VALUES (?, ?)", (str(workspace_id), str(paper_id)))
        connection.execute("""INSERT INTO paper_material(material_id, paper_id, kind, relative_path, acquired_at, available)
            VALUES (?, ?, 'body', 'Documents/original.pdf', '2026-12-04T00:00:00Z', 0)""", (str(material_id), str(paper_id)))
        connection.execute("INSERT INTO workspace_staging VALUES (?, ?, ?, ?, ?)",
            (str(staging_id), str(workspace_id), '{"pmid":"124"}', '{"title":"Existing staging"}', str(paper_id)))
        connection.execute("INSERT INTO workspace_search_history VALUES (?, ?, ?, ?)", (str(search_id), str(workspace_id),
            '{"provider":"pubmed","query":"Existing query"}', '{"reason":"completed","retrieved_count":1,"matched_count":1}'))
        connection.execute("INSERT INTO search_history_result VALUES (?, 0, ?)", (str(search_id), '{"pmid":"124"}'))
    original = path.stat().st_ino, path.read_bytes()

    with PaperRepository.open(tmp_path, read_only=True, verify_schema=True) as repository:
        assert repository.schema_version == 6
        assert repository.list_workspaces()[0].id == workspace_id
    with pytest.raises(StaleWriteError):
        PaperRepository.open(tmp_path, expected_repository_id=uuid4())
    assert (path.stat().st_ino, path.read_bytes()) == original

    with PaperRepository.open(tmp_path, expected_repository_id=repository_id) as repository:
        assert repository.schema_version > 6
        assert repository.revision == 4
        assert repository.get_context_snapshot(workspace_id) == (0, ResearchContext(topic="Existing context"))
        assert repository.workspace_snapshot(workspace_id)[2] == (paper_id,)
        assert repository.get(paper_id).material.material_id == material_id
        staged, = repository.list_staging(workspace_id)
        assert staged.staging_id == staging_id and staged.title == "Existing staging" and staged.paper_id is None
        assert repository.get_literature(workspace_id, staging_id=staging_id).material is None
        history = repository.get_search_history(workspace_id, search_id)
        assert history.query["query"] == "Existing query" and history.reason == "completed" and history.retrieved_count == 1
        current, = repository.list_search_results(workspace_id, search_id)
        assert current.identity.value == "124"
        repository.validate()
    assert path.stat().st_ino == original[0]

    with PaperRepository.open(tmp_path, read_only=True, verify_schema=True) as repository:
        assert repository.repository_id == repository_id


def test_successful_batches_deduplicate_direct_aliases_and_retain_actual_counts(tmp_path):
    with PaperRepository.create(tmp_path) as repository:
        first = repository.create_workspace("First")
        second = repository.create_workspace("Second")
        query = {"provider": "openalex", "query": "study", "effective_issns": ["0006-341X"]}
        search = repository.start_search(first.id, query)
        metadata = PaperMetadata(title="A study")
        repository.save_search_batch(first.id, search, (
            SearchCandidate(ExternalIds(doi="https://doi.org/10.1234/Study"), metadata),
        ), retrieved_count=2, matched_count=8)
        original, = repository.list_staging(first.id)
        assert original.title == "A study" and original.paper_id is None
        assert not repository.list_staging(second.id)

        repository.save_search_batch(first.id, search, (
            SearchCandidate(ExternalIds(doi="10.1234/study", pmid="42"), metadata),
            SearchCandidate(ExternalIds(pmid="42"), metadata),
            SearchCandidate(ExternalIds(pmid="43")),
        ), retrieved_count=3)
        history = repository.finish_search(first.id, search, reason="cancelled")
        assert history.query == query and history.reason == "cancelled"
        assert history.ended_at >= history.started_at
        assert (history.retrieved_count, history.matched_count, history.identified_count, history.new_count) == (5, 8, 1, 1)
        assert repository.list_papers() == ()

    with PaperRepository.open(tmp_path, read_only=True) as repository:
        current = repository.list_search_results(first.id, search)
        new = repository.list_search_results(first.id, search, view="new")
        assert [item.state for item in current] == ["staging", "unavailable"]
        assert current[0].staging_id == original.staging_id and new == current[:1]
        assert repository.list_search_results(first.id, search, limit=1, offset=1) == current[1:]


def test_select_keeps_history_and_reuses_existing_paper_without_collection(tmp_path):
    with PaperRepository.create(tmp_path) as repository:
        first = repository.create_workspace("First")
        second = repository.create_workspace("Second")
        search = repository.start_search(first.id, {"provider": "pubmed"})
        doi = ExternalIds(doi="10.1234/shared")
        saved = repository.admit_paper(second.id, direct_ids=doi, metadata=PaperMetadata(title="Saved")).paper
        repository.save_search_batch(first.id, search, (
            SearchCandidate(ExternalIds(doi="10.1234/shared", pmid="101"), PaperMetadata(title="Provider result")),
            SearchCandidate(ExternalIds(pmid="102"), PaperMetadata(title="Temporary")),
        ), retrieved_count=2)
        staged = next(item for item in repository.list_staging(first.id) if item.paper_id == saved.id)
        requested = LiteratureRef(staging_id=staged.staging_id)
        selected, missing = repository.select_batch(first.id, (requested, LiteratureRef(staging_id=uuid4())))
        assert selected.status == "selected" and selected.paper_id == saved.id
        assert missing.status == "missing"
        repeated, = repository.select_batch(first.id, (requested,))
        assert repeated.status == "unchanged" and repeated.paper_id == saved.id
        assert repository.workspace_snapshot(first.id)[2] == (saved.id,)
        assert repository.workspace_snapshot(second.id)[2] == (saved.id,)
        assert repository.get(saved.id).collection is None

        repository.reset_staging(first.id)
        assert not repository.list_staging(first.id)
        assert repository.get_search_history(first.id, search).new_count == 2
        admitted, = repository.list_search_results(first.id, search, view="new")
        assert admitted.state == "formal" and admitted.paper_id == saved.id


@pytest.mark.parametrize(("operation", "reason"), [("reset", "staging_reset"), ("delete", "workspace_deleted")])
def test_workspace_revocation_fences_an_original_search_after_reopen(tmp_path, operation, reason):
    changes = []
    with PaperRepository.create(tmp_path, on_paper_commit=changes.append) as repository:
        first = repository.create_workspace("First")
        second = repository.create_workspace("Second")
        search = repository.start_search(first.id, {"query": "First"})
        other = repository.start_search(second.id, {"query": "Second"})
        hit = SearchCandidate(ExternalIds(pmid="101"), PaperMetadata(title="First batch"))
        repository.save_search_batch(first.id, search, (hit,), retrieved_count=1)
        with PaperRepository.open(tmp_path) as worker:
            if operation == "reset":
                repository.reset_staging(first.id)
            else:
                repository.delete_workspace(first.id)
                repository.restore_workspace(first.id)
                assert len(repository.list_staging(first.id)) == 1
            with pytest.raises(StaleWriteError):
                worker.save_search_batch(first.id, search, (hit,), retrieved_count=1)
            stopped = worker.finish_search(first.id, search, reason="completed")
            assert stopped.reason == reason and stopped.retrieved_count == 1
            worker.save_search_batch(second.id, other, (hit,), retrieved_count=1)
        assert repository.interrupt_searches() == (second.id,)
        assert changes[-1].workspace_ids == {second.id}
        assert repository.get_search_history(second.id, other).reason == "interrupted"


def test_conflicting_search_alias_quarantines_prior_staging_without_harming_other_work(tmp_path):
    with PaperRepository.create(tmp_path) as repository:
        workspace = repository.create_workspace("Review")
        search = repository.start_search(workspace.id, {"provider": "wos"})
        original = SearchCandidate(ExternalIds(wos="WOS:101", doi="10.1234/original"),
            PaperMetadata(title="Prior hit", references=(ProviderRecordRef(provider="doi", record_id="10.1234/unrelated"),)))
        unrelated = SearchCandidate(ExternalIds(doi="10.1234/unrelated"), PaperMetadata(title="Unrelated"))
        repository.save_search_batch(workspace.id, search, (original, unrelated), retrieved_count=2)
        staged = next(row for row in repository.list_staging(workspace.id) if row.title == "Prior hit")
        conflicting = SearchCandidate(ExternalIds(wos="WOS:101", doi="10.1234/conflict"), PaperMetadata(title="Conflict"))
        progress = repository.save_search_batch(workspace.id, search, (conflicting,), retrieved_count=1)
        assert progress.issue and progress.retrieved_count == 3 and progress.new_count == 2
        assert [row.title for row in repository.list_staging(workspace.id)] == ["Unrelated"]
        result, = repository.select_batch(workspace.id, (LiteratureRef(staging_id=staged.staging_id),))
        assert result.status == "conflict" and repository.list_papers() == ()


def test_exclusion_undo_keeps_search_history_without_restoring_prior_literature(tmp_path):
    with PaperRepository.create(tmp_path) as repository:
        first = repository.create_workspace("First")
        second = repository.create_workspace("Second")
        doi = ExternalIds(doi="10.1234/shared")
        paper = repository.admit_paper(second.id, direct_ids=doi, metadata=PaperMetadata(title="Saved")).paper
        search = repository.start_search(first.id, {"provider": "pubmed"})
        hit = SearchCandidate(ExternalIds(doi=doi.doi, pmid="44"), PaperMetadata(title="Result"))
        repository.save_search_batch(first.id, search, (hit,), retrieved_count=1)
        staged, = repository.list_staging(first.id)
        target = LiteratureRef(staging_id=staged.staging_id)
        excluded, = repository.exclude_batch(first.id, (target,))
        assert excluded.status == "excluded"
        assert repository.workspace_snapshot(second.id)[2] == (paper.id,)
        assert not repository.list_staging(first.id)
        assert [row.state for row in repository.list_search_results(first.id, search)] == ["excluded"]
        repository.save_search_batch(first.id, search, (SearchCandidate(ExternalIds(pmid="44")),), retrieved_count=1)
        assert [row.exclusion_id for row in repository.list_search_results(first.id, search)] == [excluded.exclusion_id]
        assert repository.remove_exclusion(first.id, excluded.exclusion_id)
        assert not repository.list_literature(first.id)
        assert repository.get_search_history(first.id, search).new_count == 1


def test_search_only_changes_reliable_aliases_after_a_body_has_ever_been_acquired(tmp_path):
    from datetime import datetime, timedelta, timezone
    from library_helpers import seed_body

    changes = []
    with PaperRepository.create(tmp_path, on_paper_commit=changes.append) as repository:
        workspace = repository.create_workspace("Research")
        doi = ExternalIds(doi="10.1234/shared")
        paper = repository.admit_paper(workspace.id, direct_ids=doi, metadata=PaperMetadata(title="Saved")).paper
        search = repository.start_search(workspace.id, {"provider": "pubmed"})
        source = MetadataSource(provider="pubmed", record_id="701", retrieved_at=datetime.now(timezone.utc))
        metadata = PaperMetadata(title="Provider", abstract="Independent abstract evidence", publication_date="2026-01",
                                 sources=(source,))
        repository.save_search_batch(workspace.id, search, (SearchCandidate(doi, metadata),), retrieved_count=1)
        enriched = repository.get(paper.id)
        assert enriched.metadata.abstract == metadata.abstract and enriched.metadata.title == "Saved"
        reread = metadata.model_copy(update={"sources": (source.model_copy(update={
            "retrieved_at": source.retrieved_at + timedelta(hours=1)}),)})
        repository.save_search_batch(workspace.id, search, (SearchCandidate(doi, reread),), retrieved_count=1)
        assert repository.get(paper.id).revision == enriched.revision and not changes[-1].paper_ids

        acquired = seed_body(repository, enriched.token, "Documents/owned.pdf")
        missing = repository.mark_body_missing(acquired.token, acquired.body)
        candidate = SearchCandidate(ExternalIds(doi=doi.doi, pmid="701"), metadata.model_copy(update={
            "ordinary_dates": ("2026-01-08",), "abstract": "A different abstract"}))
        repository.save_search_batch(workspace.id, search, (candidate,), retrieved_count=1)
        current = repository.get(paper.id)
        assert current.metadata == missing.metadata and current.material == missing.material
        assert repository.match(ExternalIds(pmid="701")).id == paper.id
        assert changes[-1].paper_ids == {paper.id} and changes[-1].workspace_ids == {workspace.id}


def test_context_revision_is_independent_and_guards_even_an_identical_stale_write(tmp_path):
    with PaperRepository.create(tmp_path) as repository:
        first = repository.create_workspace("First")
        second = repository.create_workspace("Second")
        initial, _ = repository.get_context_snapshot(first.id)
        context = ResearchContext(topic="New question")
        with PaperRepository.open(tmp_path) as editor:
            editor.set_research_context(first.id, context, expected_revision=initial)
        repository.rename_workspace(first.id, "Renamed")
        with pytest.raises(StaleWriteError):
            repository.set_research_context(first.id, context, expected_revision=initial)
        assert repository.get_context_snapshot(first.id) == (initial + 1, context)
        assert repository.get_context_snapshot(second.id) == (0, ResearchContext())


@pytest.mark.parametrize("deleted", [False, True])
def test_shared_alias_requalifies_other_workspaces_staging_and_exclusions(tmp_path, deleted):
    with PaperRepository.create(tmp_path) as repository:
        first = repository.create_workspace("First")
        second = repository.create_workspace("Second")
        left = repository.start_search(first.id, {"provider": "openalex"})
        right = repository.start_search(second.id, {"provider": "pubmed"})
        doi = ExternalIds(doi="10.1234/previously-unknown")
        repository.save_search_batch(first.id, left, (SearchCandidate(doi, PaperMetadata(title="Pending")),),
                                     retrieved_count=1)
        excluded = repository.exclude(first.id, direct_ids=ExternalIds(pmid="71"), title="Excluded")
        saved = repository.admit_paper(second.id, direct_ids=doi, metadata=PaperMetadata(title="Shared")).paper
        if deleted:
            repository.delete_workspace(first.id)
        hit = SearchCandidate(ExternalIds(doi=doi.doi, pmid="71"), PaperMetadata(title="Independent hit"))
        repository.save_search_batch(second.id, right, (hit,), retrieved_count=1)
        if deleted:
            repository.restore_workspace(first.id)
        assert repository.list_staging(first.id) == ()
        assert repository.workspace_snapshot(second.id)[2] == (saved.id,)
        result, = repository.list_search_results(first.id, left)
        assert result.state == "excluded" and result.exclusion_id == excluded.id and result.paper_id is None


def test_reset_erases_temporary_relationships_even_when_they_link_to_a_shared_paper(tmp_path):
    with PaperRepository.create(tmp_path) as repository:
        first = repository.create_workspace("First")
        second = repository.create_workspace("Second")
        search = repository.start_search(first.id, {"provider": "pubmed"})
        pending = ExternalIds(pmid="101")
        repository.admit_paper(second.id, direct_ids=pending, metadata=PaperMetadata(title="Shared only"))
        repository.save_search_batch(first.id, search, (
            SearchCandidate(pending),
            SearchCandidate(ExternalIds(pmid="102")),
            SearchCandidate(ExternalIds(pmid="103"), PaperMetadata(title="Select")),
        ), retrieved_count=3)
        staged = next(item for item in repository.list_staging(first.id) if item.title == "Select")
        selected, = repository.select_batch(first.id, (LiteratureRef(staging_id=staged.staging_id),))
        repository.reset_staging(first.id)
        result, = repository.list_search_results(first.id, search)
        assert result.paper_id == selected.paper_id and result.state == "formal"
        history = repository.get_search_history(first.id, search)
        assert (history.retrieved_count, history.identified_count, history.new_count) == (3, 2, 2)
    with closing(sqlite3.connect(tmp_path / DATABASE_NAME)) as connection:
        assert connection.execute("SELECT staging_id, paper_id FROM search_history_result").fetchall() == [(None, str(selected.paper_id))]
        assert connection.execute("SELECT normalized_value FROM search_history_result_identity").fetchall() == [("103",)]


def test_alias_requalifies_another_workspaces_staging_as_formal(tmp_path):
    with PaperRepository.create(tmp_path) as repository:
        first = repository.create_workspace("First")
        second = repository.create_workspace("Second")
        doi = ExternalIds(doi="10.1234/paper")
        pmid = ExternalIds(pmid="81")
        metadata = PaperMetadata(title="Study")
        paper = repository.admit_paper(first.id, direct_ids=doi, metadata=metadata).paper
        earlier = repository.start_search(first.id, {"provider": "pubmed"})
        repository.save_search_batch(first.id, earlier, (SearchCandidate(pmid, metadata),), retrieved_count=1)
        assert len(repository.list_staging(first.id)) == 1
        saved_history = repository.finish_search(first.id, earlier)

        search = repository.start_search(second.id, {"provider": "pubmed"})
        repository.save_search_batch(second.id, search, (
            SearchCandidate(ExternalIds(doi=doi.doi, pmid="81"), metadata),
        ), retrieved_count=1)

        assert repository.list_staging(first.id) == ()
        result, = repository.list_search_results(first.id, earlier, view="new")
        assert result.state == "formal" and result.staging_id is None and result.paper_id == paper.id
        assert repository.get_search_history(first.id, earlier) == saved_history


def test_excluded_search_settles_direct_aliases_without_writing_shared_bibliography(tmp_path):
    with PaperRepository.create(tmp_path) as repository:
        first = repository.create_workspace("First")
        second = repository.create_workspace("Second")
        doi = ExternalIds(doi="10.1234/shared")
        pmid = ExternalIds(pmid="82")
        metadata = PaperMetadata(title="Shared")
        saved = repository.admit_paper(second.id, direct_ids=doi, metadata=metadata).paper
        exclusion = repository.exclude(first.id, direct_ids=pmid)
        search = repository.start_search(first.id, {"provider": "pubmed"})
        repository.save_search_batch(first.id, search, (
            SearchCandidate(ExternalIds(doi=doi.doi, pmid="82"),
                            PaperMetadata(title="Incoming", abstract="New abstract", author_keywords=("term",))),
        ), retrieved_count=1)

        assert repository.match_id(pmid) == saved.id
        assert repository.get(saved.id).metadata == saved.metadata
        assert repository.workspace_snapshot(second.id)[2] == (saved.id,)
        assert repository.list_staging(first.id) == ()
        hit, = repository.list_search_results(first.id, search)
        assert hit.state == "excluded" and hit.exclusion_id == exclusion.id


def test_history_reflects_a_later_exclusion_alias_and_current_membership(tmp_path):
    with PaperRepository.create(tmp_path) as repository:
        first = repository.create_workspace("First")
        second = repository.create_workspace("Second")
        doi = ExternalIds(doi="10.1234/paper")
        metadata = PaperMetadata(title="Study")
        paper = repository.admit_paper(first.id, direct_ids=doi, metadata=metadata).paper
        earlier = repository.start_search(first.id, {"provider": "openalex"})
        repository.save_search_batch(first.id, earlier, (SearchCandidate(doi, metadata),), retrieved_count=1)
        saved_history = repository.finish_search(first.id, earlier)
        assert repository.list_search_results(first.id, earlier)[0].state == "formal"
        exclusion = repository.exclude(first.id, direct_ids=ExternalIds(pmid="83"))

        search = repository.start_search(second.id, {"provider": "pubmed"})
        repository.save_search_batch(second.id, search, (
            SearchCandidate(ExternalIds(doi=doi.doi, pmid="83"), metadata),
        ), retrieved_count=1)

        hit, = repository.list_search_results(first.id, earlier)
        assert hit.state == "excluded" and hit.exclusion_id == exclusion.id and hit.paper_id is None
        repository.remove_exclusion(first.id, exclusion.id)
        hit, = repository.list_search_results(first.id, earlier)
        assert hit.state == "shared" and hit.paper_id == paper.id
        assert repository.get_search_history(first.id, earlier) == saved_history


def test_temporary_history_does_not_keep_unowned_paper_and_staging_can_be_selected(tmp_path):
    with PaperRepository.create(tmp_path) as repository:
        first = repository.create_workspace("First")
        second = repository.create_workspace("Second")
        doi = ExternalIds(doi="10.1234/temporary")
        paper = repository.admit_paper(second.id, direct_ids=doi, metadata=PaperMetadata(title="Shared")).paper
        search = repository.start_search(first.id, {"provider": "openalex"})
        repository.save_search_batch(first.id, search, (
            SearchCandidate(doi, PaperMetadata(title="Own Search evidence")),
        ), retrieved_count=1, matched_count=1)
        saved_history = repository.finish_search(first.id, search)
        hit, = repository.list_search_results(first.id, search)
        assert hit.state == "staging" and hit.paper_id == paper.id
        assert repository.remove_membership(second.id, paper.id)

        # There is no public Paper cleanup command. Model removal of the
        # unowned Paper while keeping SQLite's foreign key checks enabled.
        with closing(sqlite3.connect(tmp_path / DATABASE_NAME)) as connection, connection:
            connection.execute("PRAGMA foreign_keys = ON")
            for table in ("paper_metadata", "paper_identities", "paper_projection", "paper_core"):
                connection.execute(f"DELETE FROM {table} WHERE paper_id = ?", (str(paper.id),))

        staged, = repository.list_staging(first.id)
        assert staged.staging_id == hit.staging_id and staged.paper_id is None
        selected, = repository.select_batch(first.id, (LiteratureRef(staging_id=staged.staging_id),))
        assert selected.status == "selected" and selected.paper_id != paper.id
        assert repository.get(selected.paper_id).metadata.title == "Own Search evidence"
        final, = repository.list_search_results(first.id, search)
        assert final.state == "formal" and final.paper_id == selected.paper_id
        assert repository.get_search_history(first.id, search) == saved_history


@pytest.mark.parametrize("restore", [False, True])
def test_one_shared_identity_consolidates_two_pending_rows_in_another_workspace(tmp_path, restore):
    with PaperRepository.create(tmp_path) as repository:
        first = repository.create_workspace("First")
        second = repository.create_workspace("Second")
        earlier = repository.start_search(first.id, {"provider": "openalex"})
        doi = ExternalIds(doi="10.1234/study")
        pmid = ExternalIds(pmid="99")
        metadata = PaperMetadata(title="Study")
        repository.save_search_batch(first.id, earlier, (SearchCandidate(doi, metadata), SearchCandidate(pmid, metadata)),
                                     retrieved_count=2)
        assert len(repository.list_staging(first.id)) == 2
        paper = repository.admit_paper(second.id, direct_ids=doi, metadata=metadata).paper
        if restore:
            repository.delete_workspace(first.id)
        search = repository.start_search(second.id, {"provider": "pubmed"})
        repository.save_search_batch(second.id, search, (SearchCandidate(ExternalIds(doi=doi.doi, pmid="99"), metadata),),
                                     retrieved_count=1)
        if restore:
            repository.restore_workspace(first.id)
        staged, = repository.list_staging(first.id)
        assert staged.paper_id == paper.id and repository.workspace_snapshot(first.id)[2] == ()
        current, = repository.list_search_results(first.id, earlier, view="new")
        assert current.staging_id == staged.staging_id
        assert repository.get_search_history(first.id, earlier).new_count == 2


def test_one_search_consolidates_observed_positions_and_clears_an_uncertain_matched_total(tmp_path):
    with PaperRepository.create(tmp_path) as repository:
        workspace = repository.create_workspace("Research")
        search = repository.start_search(workspace.id, {"provider": "openalex"})
        doi = "10.1234/bridged"
        metadata = PaperMetadata(title="Same work")
        observed = repository.save_search_batch(workspace.id, search, (
            SearchCandidate(ExternalIds(doi=doi), metadata), SearchCandidate(ExternalIds(pmid="42"), metadata),
        ), retrieved_count=2, matched_count=8, issue="Earlier identity note")
        assert observed.identified_count == 2
        expanded = SearchCandidate(ExternalIds(doi=doi, pmid="42"), metadata)
        repository.save_search_batch(workspace.id, search, (expanded,), retrieved_count=1)
        settled = repository.finish_search(workspace.id, search, reason="upstream_failure", matched_count=None,
                                           issue="Provider total changed")
        assert (settled.identified_count, settled.new_count, settled.matched_count) == (1, 2, None)
        assert "Earlier identity note" in settled.issue and "Provider total changed" in settled.issue
        assert len(repository.list_search_results(workspace.id, search)) == 1


def test_a_failed_history_write_rolls_back_the_complete_batch(tmp_path):
    committed = []
    with PaperRepository.create(tmp_path, on_paper_commit=committed.append) as repository:
        workspace = repository.create_workspace("Research")
        search = repository.start_search(workspace.id, {"provider": "pubmed"})
        retained = SearchCandidate(ExternalIds(pmid="11"), PaperMetadata(title="Retained"))
        repository.save_search_batch(workspace.id, search, (retained,), retrieved_count=1)
        with closing(sqlite3.connect(tmp_path / DATABASE_NAME)) as connection, connection:
            connection.execute("""CREATE TRIGGER simulate_history_failure BEFORE INSERT ON search_history_result
                WHEN NEW.title = 'Unavailable write' BEGIN SELECT RAISE(ABORT, 'simulated write failure'); END""")
        callbacks = len(committed)
        with pytest.raises(PaperStorageError, match="simulated write failure"):
            repository.save_search_batch(workspace.id, search, (
                SearchCandidate(ExternalIds(pmid="12"), PaperMetadata(title="Roll back")),
                SearchCandidate(ExternalIds(pmid="13"), PaperMetadata(title="Unavailable write")),
            ), retrieved_count=2)
        assert len(committed) == callbacks
        assert [item.title for item in repository.list_staging(workspace.id)] == ["Retained"]
        assert repository.get_search_history(workspace.id, search).retrieved_count == 1
