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
    CreationResult, DirectIdentity, DownloadRecord, DownloadToken, MaterialRecord, MetadataDelta,
    OutputOwnership, PaperMetadata, PaperRecord, PreprintResult, ResearchContext, ResearchWorkspace,
    RetryToken, WorkspaceExclusion, WriteToken,
)
from allfold.paper_dates import merge_dates
from allfold.pdf_facts import discovery_target_matches, merge_discovery_facts


class IdentityConflict(PaperStorageError):
    """Direct identities have different saved owners; no implicit merge is allowed."""


class StaleWriteError(PaperStorageError):
    """Repository, Paper or operation authority no longer matches."""


class PaperNotFoundError(PaperStorageError):
    pass


class WorkspaceNotFoundError(PaperStorageError):
    pass


class InvalidPaperState(PaperStorageError):
    """An explicit local operation does not apply to the current content state."""


__all__ = [
    "BodyReference", "DirectIdentity", "IdentityConflict", "InvalidPaperState",
    "CollectionAdmission", "CollectionBranch", "CollectionRecord", "CollectionToken",
    "PaperDatabaseBusy", "PaperDatabaseCorrupt", "PaperStorageError", "PaperDatabaseExists", "PaperDatabaseMissing",
    "MetadataDelta", "PaperMetadata", "PaperNotFoundError", "PaperRecord", "PaperRepository",
    "PreprintResult", "RetryToken", "StaleWriteError", "UnsafePaperDatabase", "UnsupportedPaperSchema", "WorkspaceNotFoundError", "WriteToken",
]


# Selecting the same columns for scoped and full reads also lets SQLite report
# missing required columns before a malformed row reaches the shared decoder.
_CORE = "SELECT paper_id, metadata_generation, operation_generation, body_generation FROM paper_core"
_IDENTITIES = "SELECT paper_id, namespace, normalized_value FROM paper_identities"
_METADATA = "SELECT paper_id, payload, abstract_generation FROM paper_metadata"
_BODY = "SELECT * FROM paper_material WHERE kind = 'body'"
_PROJECTION = "SELECT paper_id, primary_namespace, primary_value, revision FROM paper_projection"
_COLLECTION = "SELECT * FROM paper_collection"
_BRANCHES = "SELECT * FROM paper_collection_branch"
_DOWNLOAD = "SELECT * FROM paper_download"
_MEMBER_IS_EXCLUDED = """EXISTS (
    SELECT 1 FROM paper_identities AS identity
    JOIN workspace_exclusion_identity AS exclusion USING (namespace, normalized_value)
    WHERE identity.paper_id = member.paper_id AND exclusion.workspace_id = member.workspace_id)"""


def _identities(direct_ids: ExternalIds) -> tuple[DirectIdentity, ...]:
    direct_ids = ExternalIds.model_validate(
        direct_ids.model_dump(exclude_none=True) if isinstance(direct_ids, ExternalIds) else direct_ids)
    identities = tuple(DirectIdentity(*pair) for pair in sorted(strong_identifiers(direct_ids)))
    return identities


def _extra_identities(values):
    identities = set()
    for identity in values:
        if not isinstance(identity, DirectIdentity):
            raise ValueError("Additional direct identities must be DirectIdentity values")
        value = normalize_external_id(identity.namespace, identity.value)
        if value is None:
            raise ValueError("Invalid reliable additional direct identity")
        identities.update(DirectIdentity(*pair) for pair in strong_identifiers({identity.namespace: value}))
    return tuple(sorted(identities))


def _match_identities(direct_ids, additional_identities):
    identities = tuple(sorted(set(_identities(direct_ids) + _extra_identities(additional_identities))))
    if not identities:
        raise ValueError("At least one reliable direct Paper identity is required")
    return identities


class PaperRepository:
    def __init__(self, database: PaperDatabase):
        self._database = database
        self.repository_id = database.repository_id

    @classmethod
    def create(cls, workspace: Path, *, timeout: float = 2, on_paper_commit=None,
               workspace_directory: int | None = None) -> PaperRepository:
        """Create only in an existing directory and only when the database is absent."""
        return cls(PaperDatabase(workspace, create=True, timeout=timeout, on_paper_commit=on_paper_commit,
                                 workspace_directory=workspace_directory))

    @classmethod
    def open(cls, workspace: Path, *, expected_repository_id: UUID | None = None,
             expected_database_identity=None, timeout: float = 2, read_only=False, on_paper_commit=None,
             verify_schema: bool = False) -> PaperRepository:
        repository = cls(PaperDatabase(workspace, create=False, timeout=timeout, read_only=read_only,
                                         on_paper_commit=on_paper_commit, expected_identity=expected_database_identity,
                                         verify_schema=verify_schema))
        if expected_repository_id is not None and repository.repository_id != expected_repository_id:
            repository.close()
            raise StaleWriteError("Different Repository identity")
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
        body = connection.execute(_BODY + " AND paper_id = ?", key).fetchone()
        return self._decode(paper_id, row, identities=identities, metadata=one(_METADATA), body=body,
            projection=one(_PROJECTION), collection=collection, branches=branches, download=one(_DOWNLOAD))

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
        projections = by_paper(_PROJECTION)
        collections = by_paper(_COLLECTION)
        downloads = by_paper(_DOWNLOAD)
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
                body=bodies.get(key), projection=projections.get(key),
                collection=collections.get(key), branches=branches.get(key, ()), download=downloads.get(key)))
        return tuple(papers)

    def _decode(self, paper_id, row, *, identities, metadata, body, projection, collection, branches, download):
        if projection is None or metadata is None:
            raise PaperDatabaseCorrupt("Paper projection or metadata is missing")
        try:
            collection_record = None
            if collection is not None:
                if collection["metadata_generation"] != row["metadata_generation"]:
                    raise ValueError("Collection belongs to another metadata lifetime")
                saved_branches = tuple(CollectionBranch(branch["name"], branch["state"], branch["last_sequence"], branch["reason"])
                                       for branch in branches)
                collection_record = CollectionRecord(collection["metadata_generation"], collection["attempt"],
                    UUID(collection["lifecycle_id"]), collection["status"], bool(collection["cancel_requested"]),
                    collection["reason"], saved_branches, WriteToken(self.repository_id, paper_id,
                        collection["metadata_generation"], collection["operation_generation"],
                        collection["abstract_generation"], collection["body_generation"]))
            download_record = None
            if download is not None:
                captured = WriteToken(self.repository_id, paper_id, download["metadata_generation"],
                    download["operation_generation"], None, download["body_generation"])
                download_record = DownloadRecord(DownloadToken(captured, download["attempt"], UUID(download["lifecycle_id"]),
                    DirectIdentity(download["primary_namespace"], download["primary_value"])), download["status"],
                    download["reason"], OutputOwnership.model_validate_json(download["output"]) if download["output"] else None)
            material = None
            if body is not None:
                reference = BodyReference(relative_path=body["relative_path"], source_url=body["source_url"],
                    size_bytes=body["size_bytes"], pdf_source=body["pdf_source"],
                    fallback_used=bool(body["fallback_used"]) if body["fallback_used"] is not None else None)
                acquired_at = datetime.fromisoformat(body["acquired_at"])
                if acquired_at.utcoffset() is None:
                    raise ValueError("Material acquisition requires a timezone")
                material = MaterialRecord(UUID(body["material_id"]), reference,
                                          body["source_version"], acquired_at, bool(body["available"]))
            return PaperRecord(self.repository_id, UUID(row["paper_id"]),
                               row["metadata_generation"], row["operation_generation"],
                               metadata["abstract_generation"], row["body_generation"],
                               tuple(DirectIdentity(item["namespace"], item["normalized_value"]) for item in identities),
                               PaperMetadata.model_validate_json(metadata["payload"]), material,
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
            return connection.execute("SELECT revision FROM repository_state WHERE singleton = 1").fetchone()[0]

    def snapshot(self, *, paper_id: UUID | None = None) -> tuple[int, tuple[PaperRecord, ...]]:
        """One coherent UI snapshot; qualification tokens are not revisions."""
        with self._database.transaction() as connection:
            revision = connection.execute("SELECT revision FROM repository_state WHERE singleton = 1").fetchone()[0]
            if paper_id is not None:
                return revision, (self._read(connection, paper_id),)
            return revision, self._read_all(connection)

    def snapshot_many(self, paper_ids: tuple[UUID, ...]) -> tuple[int, tuple[PaperRecord, ...]]:
        """Read only requested records with their one SQLite snapshot revision."""
        with self._database.transaction() as connection:
            revision = connection.execute("SELECT revision FROM repository_state WHERE singleton = 1").fetchone()[0]
            papers = []
            for key in paper_ids:
                try:
                    papers.append(self._read(connection, key))
                except PaperNotFoundError:
                    continue
            return revision, tuple(papers)

    def list_papers(self) -> tuple[PaperRecord, ...]:
        return self.snapshot()[1]

    @staticmethod
    def _read_workspace(connection, workspace_id, *, require_active=False):
        row = connection.execute("""SELECT workspace_id, name, deleted_at, context
            FROM research_workspace WHERE workspace_id = ?""", (str(workspace_id),)).fetchone()
        if row is None:
            raise WorkspaceNotFoundError(str(workspace_id))
        if require_active and row['deleted_at'] is not None:
            raise InvalidPaperState("This Research Workspace has been deleted")
        return row

    @staticmethod
    def _workspace(row):
        try:
            deleted_at = datetime.fromisoformat(row['deleted_at']) if row['deleted_at'] is not None else None
            if deleted_at is not None and deleted_at.utcoffset() is None:
                raise ValueError("Workspace deletion time requires a timezone")
            return ResearchWorkspace(UUID(row['workspace_id']), row['name'], deleted_at)
        except ValueError as error:
            raise PaperDatabaseCorrupt("Invalid Research Workspace") from error

    @staticmethod
    def _workspace_name(name):
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
            raise ValueError("Workspace name must have 1 to 120 characters")
        return name.strip()

    def _workspace_changed(self, connection, workspace_id):
        connection.execute("UPDATE repository_state SET revision = revision + 1 WHERE singleton = 1")
        self._database.record_workspace_change(workspace_id)

    def research_snapshot(self) -> tuple[int, tuple[ResearchWorkspace, ...]]:
        with self._database.transaction() as connection:
            revision = connection.execute("SELECT revision FROM repository_state WHERE singleton = 1").fetchone()[0]
            return revision, tuple(self._workspace(row) for row in connection.execute(
                "SELECT workspace_id, name, deleted_at FROM research_workspace ORDER BY rowid"))

    def list_workspaces(self) -> tuple[ResearchWorkspace, ...]:
        return self.research_snapshot()[1]

    def workspace_snapshot(self, workspace_id: UUID) -> tuple[
        int, ResearchWorkspace, tuple[UUID, ...], tuple[WorkspaceExclusion, ...]
    ]:
        with self._database.transaction() as connection:
            revision = connection.execute("SELECT revision FROM repository_state WHERE singleton = 1").fetchone()[0]
            workspace = self._workspace(self._read_workspace(connection, workspace_id))
            members = tuple(UUID(row[0]) for row in connection.execute(
                "SELECT paper_id FROM workspace_membership WHERE workspace_id = ? ORDER BY rowid", (str(workspace_id),)))
            exclusions = defaultdict(list)
            for row in connection.execute("""SELECT e.exclusion_id, e.title, i.namespace, i.normalized_value
                FROM workspace_exclusion AS e JOIN workspace_exclusion_identity AS i
                    USING (workspace_id, exclusion_id)
                WHERE e.workspace_id = ? ORDER BY e.rowid, i.namespace, i.normalized_value""", (str(workspace_id),)):
                exclusions[(row['exclusion_id'], row['title'])].append(
                    DirectIdentity(row['namespace'], row['normalized_value']))
            return revision, workspace, members, tuple(
                WorkspaceExclusion(UUID(key), title, tuple(identities))
                for (key, title), identities in exclusions.items())

    def create_workspace(self, name: str) -> ResearchWorkspace:
        name = self._workspace_name(name)
        workspace = ResearchWorkspace(uuid4(), name, None)
        with self._database.transaction(write=True) as connection:
            connection.execute("INSERT INTO research_workspace (workspace_id, name) VALUES (?, ?)",
                               (str(workspace.id), name))
            self._workspace_changed(connection, workspace.id)
        return workspace

    def rename_workspace(self, workspace_id: UUID, name: str) -> ResearchWorkspace:
        name = self._workspace_name(name)
        with self._database.transaction(write=True) as connection:
            row = self._read_workspace(connection, workspace_id, require_active=True)
            if row['name'] != name:
                connection.execute("UPDATE research_workspace SET name = ? WHERE workspace_id = ?",
                                   (name, str(workspace_id)))
                self._workspace_changed(connection, workspace_id)
        return ResearchWorkspace(workspace_id, name, None)

    def delete_workspace(self, workspace_id: UUID) -> ResearchWorkspace:
        return self._set_workspace_deleted(workspace_id, delete=True)

    def restore_workspace(self, workspace_id: UUID) -> ResearchWorkspace:
        return self._set_workspace_deleted(workspace_id, delete=False)

    def _set_workspace_deleted(self, workspace_id, *, delete):
        with self._database.transaction(write=True) as connection:
            state = self._workspace(self._read_workspace(connection, workspace_id))
            if (state.deleted_at is not None) == delete:
                return state
            deleted_at = datetime.now(timezone.utc) if delete else None
            connection.execute("UPDATE research_workspace SET deleted_at = ? WHERE workspace_id = ?",
                               (deleted_at.isoformat() if deleted_at else None, str(workspace_id)))
            if not delete:
                connection.execute(f"""DELETE FROM workspace_membership AS member
                    WHERE member.workspace_id = ? AND {_MEMBER_IS_EXCLUDED}""", (str(workspace_id),))
            self._workspace_changed(connection, workspace_id)
            return ResearchWorkspace(workspace_id, state.name, deleted_at)

    def get_research_context(self, workspace_id: UUID) -> ResearchContext:
        with self._database.transaction() as connection:
            row = self._read_workspace(connection, workspace_id)
            try:
                return ResearchContext.model_validate_json(row['context'])
            except ValueError as error:
                raise PaperDatabaseCorrupt("Invalid Research Context") from error

    def set_research_context(self, workspace_id: UUID, context: ResearchContext) -> None:
        payload = ResearchContext.model_validate(context).model_dump_json()
        with self._database.transaction(write=True) as connection:
            row = self._read_workspace(connection, workspace_id, require_active=True)
            if row['context'] != payload:
                connection.execute("UPDATE research_workspace SET context = ? WHERE workspace_id = ?", (payload, str(workspace_id)))
                self._workspace_changed(connection, workspace_id)

    @staticmethod
    def _exclusion_ids(connection, workspace_id, identities):
        return {row[0] for identity in identities for row in connection.execute(
            """SELECT exclusion_id FROM workspace_exclusion_identity
                WHERE workspace_id = ? AND namespace = ? AND normalized_value = ?""",
            (str(workspace_id), identity.namespace, identity.value))}

    def admit_paper(self, workspace_id: UUID, *, direct_ids: ExternalIds, metadata: PaperMetadata,
                    additional_identities: tuple[DirectIdentity, ...] = ()) -> CreationResult:
        """Formal admission is an atomic identity match and an explicit membership write."""
        direct_ids = ExternalIds.model_validate(direct_ids)
        identities = _match_identities(direct_ids, additional_identities)
        metadata = self._new_metadata(PaperMetadata.model_validate(metadata))
        with self._database.transaction(write=True) as connection:
            self._read_workspace(connection, workspace_id, require_active=True)
            owner = self._match(connection, identities)
            paper = self._read(connection, owner) if owner is not None else None
            known = set(identities).union(paper.identities if paper is not None else ())
            if self._exclusion_ids(connection, workspace_id, known):
                raise InvalidPaperState("This Paper is excluded from the target Workspace")
            if paper is None:
                paper = self._create_paper(connection, direct_ids, identities, metadata)
            elif known.difference(paper.identities):
                self._add_identities(connection, paper.id, known)
                self._changed(connection, paper.id)
                paper = self._read(connection, paper.id)
            changed = connection.execute("INSERT OR IGNORE INTO workspace_membership VALUES (?, ?)",
                                         (str(workspace_id), str(paper.id))).rowcount
            if changed:
                self._workspace_changed(connection, workspace_id)
            return CreationResult(paper, created=owner is None)

    def remove_membership(self, workspace_id: UUID, paper_id: UUID) -> bool:
        with self._database.transaction(write=True) as connection:
            self._read_workspace(connection, workspace_id, require_active=True)
            removed = self._remove_membership(connection, workspace_id, paper_id)
            if removed:
                self._workspace_changed(connection, workspace_id)
            return removed

    @staticmethod
    def _remove_membership(connection, workspace_id, paper_id):
        return bool(connection.execute("DELETE FROM workspace_membership WHERE workspace_id = ? AND paper_id = ?",
                                       (str(workspace_id), str(paper_id))).rowcount)

    def exclude(self, workspace_id: UUID, *, direct_ids: ExternalIds, title: str | None = None,
                additional_identities: tuple[DirectIdentity, ...] = ()) -> WorkspaceExclusion:
        identities = _match_identities(direct_ids, additional_identities)
        if title is not None:
            title = title.strip() or None
        with self._database.transaction(write=True) as connection:
            self._read_workspace(connection, workspace_id, require_active=True)
            owner = self._match(connection, identities)
            if owner is not None:
                paper = self._read(connection, owner)
                identities = tuple(sorted(set(identities + paper.identities)))
                title = title or paper.metadata.title
            matches = self._exclusion_ids(connection, workspace_id, identities)
            if len(matches) > 1:
                raise IdentityConflict("Direct identities match different exclusions in the target Workspace")
            if matches:
                exclusion_id = matches.pop()
                saved = connection.execute("""SELECT title FROM workspace_exclusion
                    WHERE workspace_id = ? AND exclusion_id = ?""", (str(workspace_id), exclusion_id)).fetchone()[0]
                title = title or saved
                if title != saved:
                    connection.execute("""UPDATE workspace_exclusion SET title = ?
                        WHERE workspace_id = ? AND exclusion_id = ?""", (title, str(workspace_id), exclusion_id))
            else:
                exclusion_id = str(uuid4())
                connection.execute("INSERT INTO workspace_exclusion VALUES (?, ?, ?)", (str(workspace_id), exclusion_id, title))
            connection.executemany("INSERT OR IGNORE INTO workspace_exclusion_identity VALUES (?, ?, ?, ?)",
                [(str(workspace_id), item.namespace, item.value, exclusion_id) for item in identities])
            if owner is not None:
                self._remove_membership(connection, workspace_id, owner)
            self._workspace_changed(connection, workspace_id)
            saved = tuple(DirectIdentity(*row) for row in connection.execute("""SELECT namespace, normalized_value
                FROM workspace_exclusion_identity WHERE workspace_id = ? AND exclusion_id = ?
                ORDER BY namespace, normalized_value""", (str(workspace_id), exclusion_id)))
            return WorkspaceExclusion(UUID(exclusion_id), title, saved)

    def remove_exclusion(self, workspace_id: UUID, exclusion_id: UUID) -> bool:
        with self._database.transaction(write=True) as connection:
            self._read_workspace(connection, workspace_id, require_active=True)
            removed = connection.execute("DELETE FROM workspace_exclusion WHERE workspace_id = ? AND exclusion_id = ?",
                                         (str(workspace_id), str(exclusion_id))).rowcount
            if removed:
                self._workspace_changed(connection, workspace_id)
            return bool(removed)

    def _changed(self, connection, paper_id):
        connection.execute("UPDATE repository_state SET revision = revision + 1 WHERE singleton = 1")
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
        priority = ("doi", "pmid", "pmcid", "wos", "openalex", "europe_pmc", "arxiv", "biorxiv", "medrxiv")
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
        inserted = connection.executemany("INSERT OR IGNORE INTO paper_identities VALUES (?, ?, ?)",
            [(identity.namespace, identity.value, str(paper_id)) for identity in identities]).rowcount
        if inserted:
            # New aliases can identify the target of a previously independent exclusion.
            affected = connection.execute(f"""DELETE FROM workspace_membership AS member
                WHERE member.paper_id = ? AND {_MEMBER_IS_EXCLUDED}
                AND member.workspace_id IN (SELECT workspace_id FROM research_workspace WHERE deleted_at IS NULL)
                RETURNING workspace_id""", (str(paper_id),)).fetchall()
            for workspace in affected:
                self._workspace_changed(connection, UUID(workspace[0]))

    def _create_paper(self, connection, direct_ids, identities, metadata):
        self._require_discovery_targets(metadata.discovery_facts, identities)
        paper_id = uuid4()
        connection.execute("INSERT INTO paper_core (paper_id) VALUES (?)", (str(paper_id),))
        self._add_identities(connection, paper_id, identities)
        primary = self._primary(direct_ids, identities)
        connection.execute("INSERT INTO paper_projection VALUES (?, ?, ?, 1)",
                           (str(paper_id), primary.namespace, primary.value))
        connection.execute("UPDATE repository_state SET revision = revision + 1 WHERE singleton = 1")
        connection.execute("INSERT INTO paper_metadata (paper_id, payload) VALUES (?, ?)",
                           (str(paper_id), metadata.model_dump_json()))
        self._database.record_paper_change(paper_id)
        return self._read(connection, paper_id)

    @staticmethod
    def _collection_branches(branches):
        names = tuple(branches)
        if len(names) > 16 or any(not isinstance(name, str) or re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", name) is None for name in names):
            raise ValueError("Collection requires at most 16 bounded branch names")
        return tuple(sorted(set(names)))

    def _queue_collection(self, connection, paper, lifecycle_id, branches):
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
        return CollectionAdmission(paper, CollectionToken(paper.token, attempt, lifecycle_id), True)

    def queue_collection(self, token: WriteToken, *, lifecycle_id: UUID, branches: tuple[str, ...]) -> CollectionAdmission:
        """Admit a metadata task only for an explicitly supplied, already formal Paper."""
        lifecycle_id = UUID(str(lifecycle_id))
        branches = self._collection_branches(branches)
        with self._database.transaction(write=True) as connection:
            paper = self._require_token(connection, token)
            if paper.body_acquired or paper.download is not None and paper.download.active:
                return CollectionAdmission(paper, None, False)
            if paper.collection is not None:
                return CollectionAdmission(paper, None, False)
            return self._queue_collection(connection, paper, lifecycle_id, branches)

    def retry_collection(self, token: WriteToken | RetryToken, *, expected_attempt: int, lifecycle_id: UUID,
                         branches: tuple[str, ...]) -> CollectionAdmission:
        """Explicit retry only; the application also holds its shared Paper occupation gate."""
        lifecycle_id = UUID(str(lifecycle_id))
        branches = self._collection_branches(branches)
        if type(expected_attempt) is not int or expected_attempt < 1:
            raise StaleWriteError("Retry requires the captured collection attempt")
        with self._database.transaction(write=True) as connection:
            paper = self._require_token(connection, token, metadata_write=True)
            if paper.collection is not None and paper.collection.attempt != expected_attempt:
                raise StaleWriteError("Captured collection attempt changed")
            if paper.collection is None or paper.collection.status not in {"failed", "cancelled"}:
                raise InvalidPaperState("Retry requires a settled failed or cancelled collection")
            if not {branch.name for branch in paper.collection.branches} <= set(branches):
                raise InvalidPaperState("Retry cannot discard captured collection branches")
            return self._queue_collection(connection, paper, lifecycle_id, branches)

    def _require_collection(self, connection, token: CollectionToken, *, settlement=False) -> PaperRecord:
        if not isinstance(token, CollectionToken) or token.repository_id != self.repository_id:
            raise StaleWriteError("Different Repository or missing captured collection authority")
        paper = self._read(connection, token.paper_id)
        collection = paper.collection
        if (collection is None or collection.attempt != token.attempt or collection.lifecycle_id != token.lifecycle_id
                or collection.write != token.write):
            raise StaleWriteError("Collection attempt or lifecycle changed")
        if not settlement:
            self._require_token(connection, token.write, metadata_write=True)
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
        identities = _match_identities(direct_ids, ()) if direct_ids is not None else ()
        settlement = outcome in {"failed", "cancelled"} and delta is None and not identities
        with self._database.transaction(write=True) as connection:
            paper = self._require_collection(connection, token, settlement=True)
            saved = next((item for item in paper.collection.branches if item.name == branch), None)
            if saved is None:
                raise StaleWriteError("Branch was not captured at admission")
            if sequence <= saved.last_sequence:
                if not settlement:
                    self._require_token(connection, token.write, metadata_write=True)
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
            revoked = (collection.cancel_requested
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

    def _require_token(self, connection, token: WriteToken | RetryToken, *, metadata_write=False) -> PaperRecord:
        if token.repository_id != self.repository_id:
            raise StaleWriteError("Different Repository identity")
        paper = self._read(connection, token.paper_id)
        if (paper.metadata_generation != token.metadata_generation
                or paper.operation_generation != token.operation_generation):
            raise StaleWriteError("Paper metadata or operation generation changed")
        if metadata_write and paper.body_acquired:
            raise StaleWriteError("Paper metadata is frozen after body acquisition")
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
                "date_evidence": merge_dates(paper.metadata.date_evidence, delta.date_evidence),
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
        """Apply a local field edit only while the shared Paper is unfrozen."""
        editable = {"title", "journal", "conference", "publication_type", "publication_date", "abstract",
                    "authors", "author_keywords", "journal_issns", "indexed_terms"}
        if not changes.keys() <= editable:
            raise ValueError("Local edit contains non-editable metadata fields")
        with self._database.transaction(write=True) as connection:
            paper = self._require_token(connection, token, metadata_write=True)
            if "abstract" in changes and token.abstract_generation != paper.abstract_generation:
                raise StaleWriteError("Abstract was manually edited after this token")
            metadata = PaperMetadata.model_validate(paper.metadata.model_dump() | changes)
            connection.execute("UPDATE paper_metadata SET payload = ?, abstract_generation = abstract_generation + ? WHERE paper_id = ?",
                               (metadata.model_dump_json(), int("abstract" in changes), str(paper.id)))
            self._changed(connection, paper.id)
            return self._read(connection, paper.id)

    def mark_body_missing(self, token: WriteToken, body: BodyReference) -> PaperRecord:
        """Record confirmed absence for the captured original and retain its acquisition."""
        with self._database.transaction(write=True) as connection:
            if token.repository_id != self.repository_id:
                raise StaleWriteError("Different Repository identity")
            paper = self._read(connection, token.paper_id)
            if paper.body_generation != token.body_generation or paper.body != body or paper.body is None:
                raise StaleWriteError("Original body association changed")
            connection.execute("UPDATE paper_material SET available = 0 WHERE material_id = ?",
                               (str(paper.material.material_id),))
            connection.execute("UPDATE paper_core SET body_generation = body_generation + 1 WHERE paper_id = ?",
                               (str(paper.id),))
            self._changed(connection, paper.id)
            return self._read(connection, paper.id)

    def begin_download(self, token, *, lifecycle_id):
        with self._database.transaction(write=True) as connection:
            paper = self._require_token(connection, token)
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
        if token.repository_id != self.repository_id:
            raise StaleWriteError("Different download Repository")
        paper = self._read(connection, token.paper_id)
        if paper.download is None or paper.download.token != token:
            raise StaleWriteError("Different download attempt")
        if not settlement and (not paper.download.active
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
                          direct_identities=None, source_version: str | None = None):
        if source_version is not None:
            if not isinstance(source_version, str) or not source_version.strip():
                raise ValueError("Material source version requires explicit text")
            source_version = source_version.strip()
        with self._database.transaction(write=True) as connection:
            paper = self._require_download(connection, token, settlement=True)
            if paper.download.status == 'completed':
                if paper.body is None or paper.body_generation != token.write.body_generation + 1:
                    raise StaleWriteError("The completed download is no longer the current original")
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
            connection.execute("""INSERT INTO paper_material
                (paper_id, material_id, kind, relative_path, source_url, source_version, size_bytes,
                 acquired_at, available, pdf_source, fallback_used)
                VALUES (?, ?, 'body', ?, ?, ?, ?, ?, 1, ?, ?)
                ON CONFLICT(paper_id) WHERE kind = 'body' DO UPDATE SET material_id = excluded.material_id,
                relative_path = excluded.relative_path, source_url = excluded.source_url,
                source_version = excluded.source_version, size_bytes = excluded.size_bytes,
                acquired_at = excluded.acquired_at, available = 1, pdf_source = excluded.pdf_source,
                fallback_used = excluded.fallback_used""", (
                    str(paper.id), str(uuid4()), body.relative_path, body.source_url, source_version,
                    body.size_bytes, datetime.now(timezone.utc).isoformat(), body.pdf_source,
                    None if body.fallback_used is None else int(body.fallback_used)))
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
