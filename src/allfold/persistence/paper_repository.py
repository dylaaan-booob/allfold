"""SQLite Paper identity, metadata, collection qualification and short writes."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from datetime import datetime, timezone
import re
from uuid import UUID, uuid4

from allfold.abstract_text import normalize_abstract_text
from allfold.identifiers import normalize_external_id, strong_identifiers
from allfold.models import ExternalIds
from allfold.persistence.paper_database import (
    PaperDatabaseBusy, PaperDatabaseCorrupt, PaperDatabase, PaperStorageError, PaperDatabaseExists,
    PaperDatabaseMissing, UnsafePaperDatabase, UnsupportedPaperSchema,
)
from allfold.persistence.paper_models import (
    BodyReference, CollectionAdmission, CollectionBranch, CollectionRecord, CollectionToken,
    DownloadToken, DownloadRecord, OutputOwnership, CreationResult, DirectIdentity, MetadataDelta, PaperMetadata, PaperRecord, PreprintResult, RetryToken, WriteToken,
)
from allfold.persistence.run_qualification import (
    RunIdentityIndex, RunQualification, read_identity_index, read_qualifications, read_saved_dois,
)
from allfold.pdf_facts import discovery_target_matches, merge_discovery_facts


class IdentityConflict(PaperStorageError):
    """Direct identities have different saved owners; no implicit merge is allowed."""


class StaleWriteError(PaperStorageError):
    """Workspace, Paper or operation authority no longer matches."""


class PaperNotFoundError(PaperStorageError):
    pass


class InvalidPaperState(PaperStorageError):
    """An explicit local operation does not apply to the current content state."""


__all__ = [
    "BodyReference", "DirectIdentity", "IdentityConflict", "InvalidPaperState",
    "CollectionAdmission", "CollectionBranch", "CollectionRecord", "CollectionToken",
    "PaperDatabaseBusy", "PaperDatabaseCorrupt", "PaperStorageError", "PaperDatabaseExists", "PaperDatabaseMissing",
    "MetadataDelta", "PaperMetadata", "PaperNotFoundError", "PaperRecord", "PaperRepository",
    "PreprintResult", "RetryToken", "StaleWriteError", "UnsafePaperDatabase", "UnsupportedPaperSchema", "WriteToken",
]


# Selecting the same columns for scoped and full reads also lets SQLite report
# missing required columns before a malformed row reaches the shared decoder.
_CORE = "SELECT paper_id, excluded, metadata_generation, operation_generation, body_generation FROM paper_core"
_IDENTITIES = "SELECT paper_id, namespace, normalized_value FROM paper_identities"
_METADATA = "SELECT paper_id, payload, abstract_generation FROM paper_metadata"
_BODY = "SELECT paper_id, relative_path, source_url, size_bytes FROM paper_body"
_BODY_SOURCE = "SELECT paper_id, pdf_source, fallback_used FROM paper_body_source"
_PROJECTION = "SELECT paper_id, primary_namespace, primary_value, revision FROM paper_projection"
_COLLECTION = "SELECT * FROM paper_collection"
_BRANCHES = "SELECT * FROM paper_collection_branch"
_DOWNLOAD = "SELECT * FROM paper_download"


def _identities(direct_ids: ExternalIds) -> tuple[DirectIdentity, ...]:
    direct_ids = ExternalIds.model_validate(
        direct_ids.model_dump(exclude_none=True) if isinstance(direct_ids, ExternalIds) else direct_ids)
    identities = tuple(DirectIdentity(*pair) for pair in sorted(strong_identifiers(direct_ids)))
    if not identities:
        raise ValueError("At least one reliable direct Paper identity is required")
    return identities


def _extra_identities(values):
    identities = set()
    for identity in values:
        if not isinstance(identity, DirectIdentity):
            raise ValueError("Additional direct identities must be DirectIdentity values")
        value = normalize_external_id(identity.namespace, identity.value)
        if value is None:
            raise ValueError("Invalid reliable additional direct identity")
        identities.add(DirectIdentity(identity.namespace, value))
    return tuple(sorted(identities))


def _match_identities(direct_ids, additional_identities):
    return tuple(sorted(set(_identities(direct_ids) + _extra_identities(additional_identities))))


class PaperRepository:
    def __init__(self, database: PaperDatabase):
        self._database = database
        self.workspace_id = database.workspace_id

    @classmethod
    def create(cls, workspace: Path, *, timeout: float = 2, on_paper_commit=None,
               workspace_directory: int | None = None) -> PaperRepository:
        """Create only in an existing directory and only when the database is absent."""
        return cls(PaperDatabase(workspace, create=True, timeout=timeout, on_paper_commit=on_paper_commit,
                                 workspace_directory=workspace_directory))

    @classmethod
    def open(cls, workspace: Path, *, expected_workspace_id: UUID | None = None,
             expected_database_identity=None, timeout: float = 2, read_only=False, on_paper_commit=None,
             verify_schema: bool = False) -> PaperRepository:
        repository = cls(PaperDatabase(workspace, create=False, timeout=timeout, read_only=read_only,
                                         on_paper_commit=on_paper_commit, expected_identity=expected_database_identity,
                                         verify_schema=verify_schema))
        if expected_workspace_id is not None and repository.workspace_id != expected_workspace_id:
            repository.close()
            raise StaleWriteError("Different Workspace identity")
        return repository

    @property
    def database_identity(self):
        return self._database.identity

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self._database.close()

    def validate(self):
        """Run explicit full schema/integrity/reference diagnostics without repair."""
        self._database.validate()

    def _read(self, connection, paper_id: UUID) -> PaperRecord:
        key = (str(paper_id),)

        def one(query):
            return connection.execute(query + " WHERE paper_id = ?", key).fetchone()

        row = one(_CORE)
        if row is None:
            raise PaperNotFoundError(str(paper_id))
        identities = connection.execute(_IDENTITIES + " WHERE paper_id = ? ORDER BY namespace, normalized_value", key)
        collection = one(_COLLECTION)
        branches = connection.execute(_BRANCHES + " WHERE paper_id = ? ORDER BY name", key) if collection else ()
        return self._decode(paper_id, row, identities=identities, metadata=one(_METADATA), body=one(_BODY),
            body_source=one(_BODY_SOURCE) if self._database.schema_version >= 5 else None,
            projection=one(_PROJECTION), collection=collection, branches=branches,
            download=one(_DOWNLOAD) if self._database.schema_version >= 4 else None)

    def _read_all(self, connection):
        def by_paper(query):
            return {row["paper_id"]: row for row in connection.execute(query)}

        def children(query):
            groups = defaultdict(list)
            for row in connection.execute(query):
                groups[row["paper_id"]].append(row)
            return groups

        core = by_paper(_CORE + " ORDER BY rowid")
        if not core:
            return ()
        metadata = by_paper(_METADATA)
        bodies = by_paper(_BODY)
        sources = by_paper(_BODY_SOURCE) if self._database.schema_version >= 5 else {}
        projections = by_paper(_PROJECTION)
        collections = by_paper(_COLLECTION)
        downloads = by_paper(_DOWNLOAD) if self._database.schema_version >= 4 else {}
        identities = children(_IDENTITIES + " ORDER BY paper_id, namespace, normalized_value")
        branches = children(_BRANCHES + " ORDER BY paper_id, name") if collections else {}

        papers = []
        # As in a point read, each enumerated UUID addresses its canonical spelling.
        for stored_id in core:
            paper_id = UUID(stored_id)
            key = str(paper_id)
            row = core.get(key)
            if row is None:
                raise PaperNotFoundError(key)
            papers.append(self._decode(paper_id, row, identities=identities.get(key, ()), metadata=metadata.get(key),
                body=bodies.get(key), body_source=sources.get(key), projection=projections.get(key),
                collection=collections.get(key), branches=branches.get(key, ()), download=downloads.get(key)))
        return tuple(papers)

    def _decode(self, paper_id, row, *, identities, metadata, body, body_source, projection, collection, branches, download):
        if projection is None:
            raise PaperDatabaseCorrupt("Paper projection is missing")
        try:
            collection_record = None
            if collection is not None:
                if collection["metadata_generation"] != row["metadata_generation"]:
                    raise ValueError("Collection belongs to another metadata lifetime")
                saved_branches = tuple(CollectionBranch(branch["name"], branch["state"], branch["last_sequence"], branch["reason"])
                                       for branch in branches)
                collection_record = CollectionRecord(collection["metadata_generation"], collection["attempt"],
                    UUID(collection["lifecycle_id"]), collection["status"], bool(collection["cancel_requested"]),
                    collection["reason"], saved_branches, WriteToken(self.workspace_id, paper_id,
                        collection["metadata_generation"], collection["operation_generation"],
                        collection["abstract_generation"], collection["body_generation"]))
            download_record = None
            if download is not None:
                captured = WriteToken(self.workspace_id, paper_id, download["metadata_generation"],
                    download["operation_generation"], None, download["body_generation"])
                download_record = DownloadRecord(DownloadToken(captured, download["attempt"], UUID(download["lifecycle_id"]),
                    DirectIdentity(download["primary_namespace"], download["primary_value"])), download["status"],
                    download["reason"], OutputOwnership.model_validate_json(download["output"]) if download["output"] else None)
            body_record = None
            if body is not None:
                fields = dict(relative_path=body["relative_path"], source_url=body["source_url"], size_bytes=body["size_bytes"])
                if body_source:
                    fields.update(pdf_source=body_source["pdf_source"], fallback_used=bool(body_source["fallback_used"]))
                body_record = BodyReference.model_validate(fields)
            return PaperRecord(self.workspace_id, UUID(row["paper_id"]), bool(row["excluded"]),
                               row["metadata_generation"], row["operation_generation"],
                               metadata["abstract_generation"] if metadata else None, row["body_generation"],
                               tuple(DirectIdentity(item["namespace"], item["normalized_value"]) for item in identities),
                               PaperMetadata.model_validate_json(metadata["payload"]) if metadata else None, body_record,
                               DirectIdentity(projection["primary_namespace"], projection["primary_value"])
                               if projection["primary_namespace"] else None,
                               projection["revision"], collection_record, download_record)
        except ValueError as error:
            raise PaperDatabaseCorrupt("Invalid saved Paper") from error

    def get(self, paper_id: UUID) -> PaperRecord:
        with self._database.transaction() as connection:
            return self._read(connection, paper_id)

    @property
    def revision(self) -> int:
        with self._database.transaction() as connection:
            return connection.execute("SELECT revision FROM library_state WHERE singleton = 1").fetchone()[0]

    def snapshot(self, *, paper_id: UUID | None = None) -> tuple[int, tuple[PaperRecord, ...]]:
        """One coherent UI snapshot; qualification tokens are not revisions."""
        with self._database.transaction() as connection:
            revision = connection.execute("SELECT revision FROM library_state WHERE singleton = 1").fetchone()[0]
            if paper_id is not None:
                return revision, (self._read(connection, paper_id),)
            return revision, self._read_all(connection)

    def snapshot_many(self, paper_ids: tuple[UUID, ...]) -> tuple[int, tuple[PaperRecord, ...]]:
        """Read only requested records with their one SQLite snapshot revision."""
        with self._database.transaction() as connection:
            revision = connection.execute("SELECT revision FROM library_state WHERE singleton = 1").fetchone()[0]
            papers = []
            for key in paper_ids:
                try:
                    papers.append(self._read(connection, key))
                except PaperNotFoundError:
                    continue
            return revision, tuple(papers)

    def list_papers(self) -> tuple[PaperRecord, ...]:
        return self.snapshot()[1]

    def run_qualifications(self) -> dict[UUID, RunQualification]:
        with self._database.transaction() as connection:
            return read_qualifications(connection, self.workspace_id)

    def run_identity_index(self, keys) -> RunIdentityIndex:
        if not keys:
            return RunIdentityIndex({}, {})
        expansions = {strong_identifiers({namespace: value}) for namespace, value in set(keys)}
        if not all(expansions):
            raise ValueError('At least one reliable direct Paper identity is required')
        with self._database.transaction() as connection:
            index = read_identity_index(connection, self.workspace_id, set().union(*expansions))
        # As in a point match, a single arXiv DOI can imply two conflicting keys.
        for expansion in expansions:
            if len(expansion) > 1 and len(owners := index.owners(expansion)) > 1:
                raise IdentityConflict(f"Direct identities belong to different Papers: {', '.join(sorted(map(str, owners)))}")
        return index

    def run_identity_targets(self, roots, initial_papers, reverse_candidates):
        """Take qualifier and potential reverse-lookup DOI views at the same time."""
        with self._database.transaction() as connection:
            index = read_identity_index(connection, self.workspace_id, set().union(*roots.values()))
            targets = tuple(number for number, keys in roots.items() if index.target(keys, initial_papers))
            saved_dois = read_saved_dois(connection) if reverse_candidates.intersection(targets) else {}
        return targets, saved_dois

    def _changed(self, connection, paper_id):
        connection.execute("UPDATE library_state SET revision = revision + 1 WHERE singleton = 1")
        connection.execute("UPDATE paper_projection SET revision = revision + 1 WHERE paper_id = ?", (str(paper_id),))
        self._database.record_paper_change(paper_id)

    @staticmethod
    def _new_metadata(metadata):
        if metadata.discovered_at is None:
            return metadata.model_copy(update={"discovered_at": datetime.now(timezone.utc)})
        return metadata

    @staticmethod
    def _primary(direct_ids, identities):
        doi = normalize_external_id("doi", direct_ids.model_dump(exclude_none=True).get("doi"))
        if doi:
            return DirectIdentity("doi", doi)
        priority = ("pmid", "pmcid", "wos", "openalex", "europe_pmc", "arxiv", "biorxiv", "medrxiv")
        return min(identities, key=lambda item: (priority.index(item.namespace), item.value))

    def _match(self, connection, identities):
        owners = {row[0] for identity in identities for row in connection.execute(
            "SELECT paper_id FROM paper_identities WHERE namespace = ? AND normalized_value = ?",
            (identity.namespace, identity.value))}
        if len(owners) > 1:
            raise IdentityConflict(f"Direct identities belong to different Papers: {', '.join(sorted(owners))}")
        return UUID(next(iter(owners))) if owners else None

    def match(self, direct_ids: ExternalIds, *, additional_identities: tuple[DirectIdentity, ...] = ()) -> PaperRecord | None:
        identities = _match_identities(direct_ids, additional_identities)
        with self._database.transaction() as connection:
            owner = self._match(connection, identities)
            return self._read(connection, owner) if owner else None

    def match_id(self, direct_ids: ExternalIds, *, additional_identities: tuple[DirectIdentity, ...] = ()) -> UUID | None:
        identities = _match_identities(direct_ids, additional_identities)
        with self._database.transaction() as connection:
            return self._match(connection, identities)

    def _add_identities(self, connection, paper_id, identities):
        owner = self._match(connection, identities)
        if owner is not None and owner != paper_id:
            raise IdentityConflict("A direct identity already belongs to another Paper")
        connection.executemany("INSERT OR IGNORE INTO paper_identities VALUES (?, ?, ?)",
                               [(identity.namespace, identity.value, str(paper_id)) for identity in identities])

    def _create_or_match(self, connection, direct_ids, identities, metadata):
        owner = self._match(connection, identities)
        if owner is not None:
            return CreationResult(self._read(connection, owner), False)
        self._require_discovery_targets(metadata.discovery_facts, identities)
        paper_id = uuid4()
        connection.execute("INSERT INTO paper_core (paper_id) VALUES (?)", (str(paper_id),))
        self._add_identities(connection, paper_id, identities)
        primary = self._primary(direct_ids, identities)
        connection.execute("INSERT INTO paper_projection VALUES (?, ?, ?, 1)",
                           (str(paper_id), primary.namespace, primary.value))
        connection.execute("UPDATE library_state SET revision = revision + 1 WHERE singleton = 1")
        connection.execute("INSERT INTO paper_metadata (paper_id, payload) VALUES (?, ?)",
                           (str(paper_id), metadata.model_dump_json()))
        self._database.record_paper_change(paper_id)
        return CreationResult(self._read(connection, paper_id), True)

    @staticmethod
    def _collection_branches(branches):
        names = tuple(branches)
        if len(names) > 16 or any(not isinstance(name, str) or re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", name) is None for name in names):
            raise ValueError("Collection requires at most 16 bounded branch names")
        return tuple(sorted(set(names)))

    def _queue_collection(self, connection, paper, lifecycle_id, branches, *, created=False):
        attempt = paper.collection.attempt + 1 if paper.collection else 1
        connection.execute("""INSERT INTO paper_collection VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', 0, NULL)
            ON CONFLICT(paper_id) DO UPDATE SET attempt = excluded.attempt, lifecycle_id = excluded.lifecycle_id,
            operation_generation = excluded.operation_generation, abstract_generation = excluded.abstract_generation,
            body_generation = excluded.body_generation, status = 'queued', cancel_requested = 0, reason = NULL""",
                           (str(paper.id), paper.metadata_generation, paper.operation_generation,
                            paper.abstract_generation, paper.body_generation, attempt, str(lifecycle_id)))
        saved = {branch.name: branch for branch in paper.collection.branches} if paper.collection else {}
        connection.execute("DELETE FROM paper_collection_branch WHERE paper_id = ?", (str(paper.id),))
        for name in branches:
            previous = saved.get(name)
            state = previous.state if previous and previous.state in {"completed", "skipped"} else "queued"
            connection.execute("INSERT INTO paper_collection_branch VALUES (?, ?, ?, 0, ?)",
                               (str(paper.id), name, state, previous.reason if state == "skipped" else None))
        self._changed(connection, paper.id)
        paper = self._read(connection, paper.id)
        return CollectionAdmission(paper, CollectionToken(paper.token, attempt, lifecycle_id), True, created)

    def admit_collection(self, workspace_id: UUID, *, lifecycle_id: UUID, branches: tuple[str, ...],
                         direct_ids: ExternalIds, metadata: PaperMetadata,
                         additional_identities: tuple[DirectIdentity, ...] = (),
                         expected_token: WriteToken | None = None, allow_rebuild: bool = False) -> CollectionAdmission:
        """Commit identity creation/matching and queued authority in one short transaction."""
        lifecycle_id = UUID(str(lifecycle_id))
        branches = self._collection_branches(branches)
        identities = _match_identities(direct_ids, additional_identities)
        metadata = self._new_metadata(PaperMetadata.model_validate(metadata))
        with self._database.transaction(write=True) as connection:
            if workspace_id != self.workspace_id:
                raise StaleWriteError("Different Workspace identity")
            owner = self._match(connection, identities)
            if expected_token is not None:
                if owner != expected_token.paper_id:
                    raise StaleWriteError("Run result no longer matches its original Paper")
                self._require_token(connection, expected_token)
            result = self._create_or_match(connection, direct_ids, identities, metadata)
            paper = result.paper
            if paper.excluded:
                return CollectionAdmission(paper, None, False, result.created)
            if paper.metadata is None:
                if expected_token is None or not allow_rebuild:
                    raise StaleWriteError("Rebuild requires original released-placeholder qualification")
                paper = self._rebuild(connection, paper, identities, metadata)
            elif not set(identities) <= set(paper.identities):
                self._add_identities(connection, paper.id, identities)
                self._changed(connection, paper.id)
                paper = self._read(connection, paper.id)
            if paper.download is not None and paper.download.active:
                return CollectionAdmission(paper, None, False, result.created)
            if paper.collection is None and paper.primary_identity.namespace != "doi" and direct_ids.doi:
                # The first collection may learn its formal DOI on this Run.
                # Use that explicit direct DOI, never an alias's iteration order;
                # an already selected DOI remains authoritative.
                primary = self._primary(direct_ids, identities)
                connection.execute("UPDATE paper_projection SET primary_namespace = ?, primary_value = ? WHERE paper_id = ?",
                                   (primary.namespace, primary.value, str(paper.id)))
                self._changed(connection, paper.id)
                paper = self._read(connection, paper.id)
            if paper.collection is not None:
                token = CollectionToken(paper.collection.write, paper.collection.attempt, paper.collection.lifecycle_id) if paper.collection.active else None
                return CollectionAdmission(paper, token, False, result.created)
            return self._queue_collection(connection, paper, lifecycle_id, branches, created=result.created)

    def retry_collection(self, token: WriteToken | RetryToken, *, expected_attempt: int, lifecycle_id: UUID,
                         branches: tuple[str, ...]) -> CollectionAdmission:
        """Explicit retry only; the application also holds its shared Paper occupation gate."""
        lifecycle_id = UUID(str(lifecycle_id))
        branches = self._collection_branches(branches)
        if type(expected_attempt) is not int or expected_attempt < 1:
            raise StaleWriteError("Retry requires the captured collection attempt")
        with self._database.transaction(write=True) as connection:
            paper = self._require_token(connection, token, automatic=True)
            if paper.collection is not None and paper.collection.attempt != expected_attempt:
                raise StaleWriteError("Captured collection attempt changed")
            if paper.collection is None or paper.collection.status not in {"failed", "cancelled"}:
                raise InvalidPaperState("Retry requires a settled failed or cancelled collection")
            if not {branch.name for branch in paper.collection.branches} <= set(branches):
                raise InvalidPaperState("Retry cannot discard captured collection branches")
            return self._queue_collection(connection, paper, lifecycle_id, branches)

    def _require_collection(self, connection, token: CollectionToken, *, settlement=False) -> PaperRecord:
        if not isinstance(token, CollectionToken) or token.workspace_id != self.workspace_id:
            raise StaleWriteError("Different Workspace or missing captured collection authority")
        paper = self._read(connection, token.paper_id)
        collection = paper.collection
        if (collection is None or collection.attempt != token.attempt or collection.lifecycle_id != token.lifecycle_id
                or collection.write != token.write):
            raise StaleWriteError("Collection attempt or lifecycle changed")
        if not settlement:
            self._require_token(connection, token.write, automatic=True)
            if collection.cancel_requested or not collection.active:
                raise StaleWriteError("Collection execution authority has ended")
        return paper

    def require_collection(self, token: CollectionToken) -> PaperRecord:
        """Recheck captured execution authority without renewing an old result's token."""
        with self._database.transaction() as connection:
            return self._require_collection(connection, token)

    def mark_collection_running(self, token: CollectionToken) -> PaperRecord:
        with self._database.transaction(write=True) as connection:
            paper = self._require_collection(connection, token)
            if paper.collection.status == "queued":
                connection.execute("UPDATE paper_collection SET status = 'running' WHERE paper_id = ?", (str(paper.id),))
                self._changed(connection, paper.id)
            return self._read(connection, paper.id)

    @staticmethod
    def _collection_reason(reason):
        if reason is not None and (not isinstance(reason, str) or len(reason) > 240):
            raise ValueError("Collection reason must be at most 240 characters")
        return reason

    def commit_collection_branch(self, token: CollectionToken, branch: str, *, sequence: int,
                                 delta: MetadataDelta | None = None, outcome: str = "running",
                                 reason: str | None = None, direct_ids: ExternalIds | None = None) -> PaperRecord:
        """Commit a captured branch increment/result once; sequence is local to this attempt."""
        if type(sequence) is not int or sequence <= 0:
            raise ValueError("Branch sequence must be a positive integer")
        if outcome not in {"running", "completed", "skipped", "failed", "cancelled"}:
            raise ValueError("Invalid branch outcome")
        reason = self._collection_reason(reason)
        if outcome == "skipped" and not reason:
            raise ValueError("A skipped branch requires an applicability reason")
        delta = MetadataDelta.model_validate(delta) if delta is not None else None
        identities = _identities(direct_ids) if direct_ids is not None else ()
        settlement = outcome in {"failed", "cancelled"} and delta is None and not identities
        with self._database.transaction(write=True) as connection:
            paper = self._require_collection(connection, token, settlement=True)
            saved = next((item for item in paper.collection.branches if item.name == branch), None)
            if saved is None:
                raise StaleWriteError("Branch was not captured at admission")
            if sequence <= saved.last_sequence:
                if not settlement:
                    self._require_token(connection, token.write, automatic=True)
                    if paper.collection.cancel_requested or paper.collection.status in {"failed", "cancelled"}:
                        raise StaleWriteError("Collection execution authority has ended")
                return paper
            if not settlement:
                self._require_collection(connection, token)
            if not paper.collection.active or saved.state in {"completed", "skipped", "failed", "cancelled"}:
                raise StaleWriteError("Collection branch already settled")
            if delta is not None or identities:
                self._merge_metadata(connection, paper, token.write, delta or MetadataDelta(), identities)
            connection.execute("""UPDATE paper_collection_branch SET state = ?, last_sequence = ?, reason = ?
                WHERE paper_id = ? AND name = ?""", (outcome, sequence, reason, str(paper.id), branch))
            self._changed(connection, paper.id)
            return self._read(connection, paper.id)

    def request_collection_cancel(self, token: CollectionToken, *, reason: str | None = None) -> PaperRecord:
        """Invalidate execution now; queued/running continues to occupy the Paper through cleanup."""
        reason = self._collection_reason(reason)
        with self._database.transaction(write=True) as connection:
            paper = self._require_collection(connection, token, settlement=True)
            if paper.collection.active and not paper.collection.cancel_requested:
                connection.execute("UPDATE paper_collection SET cancel_requested = 1, reason = ? WHERE paper_id = ?",
                                   (reason, str(paper.id)))
                self._changed(connection, paper.id)
            return self._read(connection, paper.id)

    def finish_collection(self, token: CollectionToken, *, reason: str | None = None,
                          failed: bool = False) -> PaperRecord:
        """Aggregate only after the owner has joined all branch writes and real resource cleanup."""
        reason = self._collection_reason(reason)
        with self._database.transaction(write=True) as connection:
            paper = self._require_collection(connection, token, settlement=True)
            collection = paper.collection
            if not collection.active:
                return paper
            states = {branch.state for branch in collection.branches}
            if states & {"queued", "running"}:
                raise InvalidPaperState("Collection branches have not all settled")
            revoked = (collection.cancel_requested or paper.excluded
                       or paper.operation_generation != token.write.operation_generation)
            status = ("cancelled" if revoked else "failed" if failed or "failed" in states else
                      "cancelled" if "cancelled" in states else "completed")
            failure_reason = next((branch.reason for branch in collection.branches
                                   if branch.state in {"failed", "cancelled"} and branch.reason), None)
            connection.execute("UPDATE paper_collection SET status = ?, reason = ? WHERE paper_id = ?",
                               (status, reason or collection.reason or failure_reason, str(paper.id)))
            self._changed(connection, paper.id)
            return self._read(connection, paper.id)

    def interrupt_collections(self, lifecycle_id: UUID) -> tuple[UUID, ...]:
        """Explicit lifecycle initialization only: mark stale work failed, never replay it."""
        lifecycle_id = UUID(str(lifecycle_id))
        with self._database.transaction(write=True) as connection:
            ids = tuple(UUID(row[0]) for row in connection.execute(
                "SELECT paper_id FROM paper_collection WHERE lifecycle_id != ? AND status IN ('queued', 'running') ORDER BY paper_id",
                (str(lifecycle_id),)))
            for paper_id in ids:
                self._read(connection, paper_id)
                connection.execute("UPDATE paper_collection SET status = 'failed', reason = 'interrupted' WHERE paper_id = ?",
                                   (str(paper_id),))
                connection.execute("""UPDATE paper_collection_branch SET state = 'failed', reason = 'interrupted'
                    WHERE paper_id = ? AND state IN ('queued', 'running')""", (str(paper_id),))
                self._changed(connection, paper_id)
            return ids

    @staticmethod
    def _require_collection_idle(paper):
        if paper.download is not None and paper.download.active:
            raise InvalidPaperState("Download owns this Paper until real cleanup settles")
        if paper.collection is not None and paper.collection.active:
            raise InvalidPaperState("Collection owns this Paper until real cleanup settles")

    def _require_token(self, connection, token: WriteToken, *, automatic=False) -> PaperRecord:
        if token.workspace_id != self.workspace_id:
            raise StaleWriteError("Different Workspace identity")
        paper = self._read(connection, token.paper_id)
        if (paper.metadata_generation != token.metadata_generation
                or paper.operation_generation != token.operation_generation):
            raise StaleWriteError("Paper metadata or operation generation changed")
        if automatic and (paper.excluded or paper.metadata is None):
            raise StaleWriteError("Automatic writes require unexcluded, complete metadata")
        return paper

    def _merge_metadata(self, connection, paper, token, delta, identities):
        self._require_discovery_targets(delta.discovery_facts, (*paper.identities, *identities))
        if identities:
            self._add_identities(connection, paper.id, identities)
        changes = {
                "ordinary_dates": paper.metadata.ordinary_dates + delta.ordinary_dates,
                "preprints": paper.metadata.preprints + delta.preprints,
                "sources": tuple(dict.fromkeys(paper.metadata.sources + delta.sources)),
                "discovery_facts": merge_discovery_facts(paper.metadata.discovery_facts, delta.discovery_facts),
                "preprint_evidence": tuple(dict.fromkeys(paper.metadata.preprint_evidence + delta.preprint_evidence)),
                "preprint_relations": tuple(dict.fromkeys(paper.metadata.preprint_relations + delta.preprint_relations)),
                "first_public_at": paper.metadata.first_public_at or delta.first_public_at,
        }
        if (delta.abstract and not paper.metadata.abstract
                and paper.abstract_generation == token.abstract_generation):
            changes["abstract"] = normalize_abstract_text(delta.abstract)
        metadata = PaperMetadata.model_validate(paper.metadata.model_dump() | changes)
        connection.execute("UPDATE paper_metadata SET payload = ? WHERE paper_id = ?",
                           (metadata.model_dump_json(), str(paper.id)))

    @staticmethod
    def _require_discovery_targets(facts, identities):
        keys = {(identity.namespace, identity.value) for identity in identities}
        if any(not discovery_target_matches(item, keys) for item in facts):
            raise IdentityConflict("PDF discovery facts do not belong to this Paper's direct identities")

    def edit_metadata(self, token: WriteToken, changes: dict) -> PaperRecord:
        """Apply explicitly named local edits to the latest payload, including in the recycle bin."""
        editable = {"title", "journal", "conference", "publication_type", "publication_date", "abstract",
                    "authors", "author_keywords", "journal_issns", "indexed_terms", "notes"}
        if not changes.keys() <= editable:
            raise ValueError("Local edit contains non-editable metadata fields")
        with self._database.transaction(write=True) as connection:
            paper = self._require_token(connection, token)
            if paper.metadata is None:
                raise InvalidPaperState("An identity placeholder has no editable metadata")
            if "abstract" in changes and token.abstract_generation != paper.abstract_generation:
                raise StaleWriteError("Abstract was manually edited after this token")
            metadata = PaperMetadata.model_validate(paper.metadata.model_dump() | changes)
            connection.execute("UPDATE paper_metadata SET payload = ?, abstract_generation = abstract_generation + ? WHERE paper_id = ?",
                               (metadata.model_dump_json(), int("abstract" in changes), str(paper.id)))
            self._changed(connection, paper.id)
            return self._read(connection, paper.id)

    def exclude(self, token: WriteToken) -> PaperRecord:
        with self._database.transaction(write=True) as connection:
            paper = self._require_token(connection, token)
            if not paper.excluded:
                connection.execute("UPDATE paper_core SET excluded = 1, operation_generation = operation_generation + 1 WHERE paper_id = ?",
                                   (str(paper.id),))
            self._changed(connection, paper.id)
            return self._read(connection, paper.id)

    def restore(self, token: WriteToken) -> PaperRecord:
        """Restore a full record; clearing exclusion on a placeholder uses unexclude."""
        with self._database.transaction(write=True) as connection:
            paper = self._require_token(connection, token)
            if paper.metadata is None:
                raise InvalidPaperState("Use unexclude for a cleared identity placeholder")
            if paper.excluded:
                connection.execute("UPDATE paper_core SET excluded = 0, operation_generation = operation_generation + 1 WHERE paper_id = ?",
                                   (str(paper.id),))
            self._changed(connection, paper.id)
            return self._read(connection, paper.id)

    def clear_metadata(self, token: WriteToken) -> PaperRecord:
        with self._database.transaction(write=True) as connection:
            paper = self._require_token(connection, token)
            if not paper.excluded:
                raise InvalidPaperState("Metadata can only be cleared in the recycle bin")
            self._require_collection_idle(paper)
            if paper.metadata is not None:
                connection.execute("DELETE FROM paper_collection WHERE paper_id = ?", (str(paper.id),))
                connection.execute("DELETE FROM paper_metadata WHERE paper_id = ?", (str(paper.id),))
                connection.execute("UPDATE paper_core SET metadata_generation = metadata_generation + 1, operation_generation = operation_generation + 1 WHERE paper_id = ?",
                                   (str(paper.id),))
            self._changed(connection, paper.id)
            return self._read(connection, paper.id)

    def unexclude(self, token: WriteToken) -> PaperRecord:
        """Release a cleared identity placeholder, without reconstructing its content."""
        with self._database.transaction(write=True) as connection:
            paper = self._require_token(connection, token)
            if paper.metadata is not None:
                raise InvalidPaperState("Use restore for a complete Paper")
            if paper.excluded:
                connection.execute("UPDATE paper_core SET excluded = 0, operation_generation = operation_generation + 1 WHERE paper_id = ?",
                                   (str(paper.id),))
            self._changed(connection, paper.id)
            return self._read(connection, paper.id)

    def _rebuild(self, connection, paper, identities, metadata):
        if paper.excluded or paper.metadata is not None:
            raise InvalidPaperState("Rebuild requires cleared metadata and released exclusion")
        if self._match(connection, identities) != paper.id:
            raise IdentityConflict("New Run result must directly identify this placeholder")
        self._require_discovery_targets(metadata.discovery_facts, (*paper.identities, *identities))
        self._add_identities(connection, paper.id, identities)
        connection.execute("INSERT INTO paper_metadata (paper_id, payload) VALUES (?, ?)",
                           (str(paper.id), metadata.model_dump_json()))
        connection.execute("UPDATE paper_core SET metadata_generation = metadata_generation + 1, operation_generation = operation_generation + 1 WHERE paper_id = ?",
                           (str(paper.id),))
        self._changed(connection, paper.id)
        return self._read(connection, paper.id)

    def clear_current_body(self, token: WriteToken, body: BodyReference, *, require_excluded=False) -> PaperRecord:
        """Clear only a captured association after a separately verified local operation.

        Metadata edits, collection and exclusion are independent of local reading.
        Neither this transaction nor BodyReference confers filesystem authority.
        """
        with self._database.transaction(write=True) as connection:
            if token.workspace_id != self.workspace_id:
                raise StaleWriteError('Different Workspace identity')
            paper = self._read(connection, token.paper_id)
            if paper.body_generation != token.body_generation or paper.body != body:
                raise StaleWriteError('Original body association changed')
            if require_excluded and (not paper.excluded or paper.operation_generation != token.operation_generation):
                raise StaleWriteError('Original Trash qualification changed')
            connection.execute('DELETE FROM paper_body WHERE paper_id = ?', (str(paper.id),))
            connection.execute('UPDATE paper_core SET body_generation = body_generation + 1 WHERE paper_id = ?', (str(paper.id),))
            self._changed(connection, paper.id)
            return self._read(connection, paper.id)

    def begin_download(self, token, *, lifecycle_id):
        with self._database.transaction(write=True) as connection:
            paper = self._require_token(connection, token, automatic=True)
            if paper.token.body_identity != token.body_identity:
                raise StaleWriteError("Body generation changed")
            if paper.body is not None:
                raise InvalidPaperState("Paper already has a body")
            self._require_collection_idle(paper)
            attempt = paper.download.token.attempt + 1 if paper.download else 1
            primary = paper.primary_identity
            connection.execute("""INSERT INTO paper_download VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'queued', NULL, NULL)
                ON CONFLICT(paper_id) DO UPDATE SET metadata_generation=excluded.metadata_generation,
                operation_generation=excluded.operation_generation, body_generation=excluded.body_generation,
                attempt=excluded.attempt, lifecycle_id=excluded.lifecycle_id,
                primary_namespace=excluded.primary_namespace, primary_value=excluded.primary_value,
                status='queued', reason=NULL, output=NULL""", (str(paper.id), paper.metadata_generation,
                paper.operation_generation, paper.body_generation, attempt, str(lifecycle_id), primary.namespace, primary.value))
            self._changed(connection, paper.id)
            return self._read(connection, paper.id).download.token

    def _require_download(self, connection, token, *, settlement=False):
        if token.workspace_id != self.workspace_id:
            raise StaleWriteError("Different download Workspace")
        paper = self._read(connection, token.paper_id)
        if paper.download is None or paper.download.token != token:
            raise StaleWriteError("Different download attempt")
        if not settlement and (not paper.download.active or paper.excluded or paper.metadata is None
                or paper.token.body_identity != token.write.body_identity
                or paper.primary_identity != token.primary or paper.body is not None
                or paper.collection is not None and paper.collection.active):
            raise StaleWriteError("Captured body authority changed")
        return paper

    def require_download(self, token):
        with self._database.transaction() as connection:
            return self._require_download(connection, token)

    def mark_download_running(self, token):
        with self._database.transaction(write=True) as connection:
            paper = self._require_download(connection, token)
            if paper.download.status == 'queued':
                connection.execute("UPDATE paper_download SET status='running' WHERE paper_id=?", (str(paper.id),))
                self._changed(connection, paper.id)
            return self._read(connection, paper.id)

    def record_download_output(self, token, output):
        output = OutputOwnership.model_validate(output) if output is not None else None
        with self._database.transaction(write=True) as connection:
            paper = self._require_download(connection, token, settlement=True)
            if paper.download.status == 'completed':
                raise InvalidPaperState("Completed body ownership cannot be changed")
            if output is not None:
                self._require_download(connection, token)
                if paper.download.output is not None:
                    raise InvalidPaperState("Previous output must be settled first")
            connection.execute("UPDATE paper_download SET output=? WHERE paper_id=?",
                (output.model_dump_json() if output else None, str(paper.id)))
            self._changed(connection, paper.id)

    def adopt_native_output(self, token, expected, actual):
        """Persist one observed inode under the original native-directory capability."""
        expected, actual = OutputOwnership.model_validate(expected), OutputOwnership.model_validate(actual)
        if (expected.native_directory is None or expected.file is not None or actual.file is None
                or actual.model_copy(update={'file': None}) != expected):
            raise InvalidPaperState('Native output proof changed')
        with self._database.transaction(write=True) as connection:
            paper = self._require_download(connection, token, settlement=True)
            if paper.download.output == actual:
                return
            if paper.download.status == 'completed' or paper.download.output != expected:
                raise InvalidPaperState('Native output no longer belongs to this attempt')
            connection.execute("UPDATE paper_download SET output=? WHERE paper_id=?", (actual.model_dump_json(), str(paper.id)))
            self._changed(connection, paper.id)

    def finish_download(self, token, *, status, reason=None):
        if status not in {'failed', 'cancelled'}:
            raise ValueError('Only actual failure/cancellation settlement is permitted')
        reason = self._collection_reason(reason)
        with self._database.transaction(write=True) as connection:
            paper = self._require_download(connection, token, settlement=True)
            if paper.download.status == 'completed':
                return paper
            if paper.download.status != status or paper.download.reason != reason:
                connection.execute("UPDATE paper_download SET status=?, reason=? WHERE paper_id=?",
                    (status, reason, str(paper.id)))
                self._changed(connection, paper.id)
            return self._read(connection, paper.id)

    def complete_download(self, token, *, size_bytes, source_url=None, pdf_source=None, fallback_used=None,
                          direct_identities=None):
        with self._database.transaction(write=True) as connection:
            paper = self._require_download(connection, token, settlement=True)
            if paper.download.status == 'completed':
                return paper
            self._require_download(connection, token)
            if direct_identities is not None and tuple((item.namespace, item.value) for item in paper.identities) != direct_identities:
                raise StaleWriteError('Original Paper identity closure changed')
            output = paper.download.output
            if output is None:
                raise InvalidPaperState('No proven download output')
            body = BodyReference(relative_path=output.target, source_url=source_url, size_bytes=size_bytes,
                pdf_source=pdf_source, fallback_used=fallback_used)
            if (pdf_source is None) != (fallback_used is None):
                raise ValueError('Successful provenance is either finite and complete or unknown')
            connection.execute('INSERT INTO paper_body VALUES (?, ?, ?, ?)',
                (str(paper.id), body.relative_path, body.source_url, body.size_bytes))
            if pdf_source is not None:
                connection.execute('INSERT INTO paper_body_source VALUES (?, ?, ?)',
                    (str(paper.id), body.pdf_source, int(body.fallback_used)))
            connection.execute('UPDATE paper_core SET body_generation=body_generation+1 WHERE paper_id=?', (str(paper.id),))
            connection.execute("UPDATE paper_download SET status='completed', reason=NULL, output=NULL WHERE paper_id=?", (str(paper.id),))
            self._changed(connection, paper.id)
            return self._read(connection, paper.id)

    def interrupt_downloads(self, lifecycle_id):
        with self._database.transaction(write=True) as connection:
            ids = tuple(UUID(row[0]) for row in connection.execute(
                "SELECT paper_id FROM paper_download WHERE lifecycle_id != ? AND status IN ('queued','running')", (str(lifecycle_id),)))
            for paper_id in ids:
                self._read(connection, paper_id)
                connection.execute("UPDATE paper_download SET status='failed', reason='interrupted' WHERE paper_id=?", (str(paper_id),))
                self._changed(connection, paper_id)
            return ids
