"""Bounded SQLite connections and versioned schema for the shared Paper Repository."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import stat
from uuid import UUID, uuid4

from allfold.identifiers import strong_identifiers


DATABASE_NAME = "papers.sqlite"
SCHEMA_VERSION = 8
APPLICATION_ID = 0x41464C44  # AFLD; unrelated to configuration-level UserState.


@dataclass(frozen=True)
class PaperCommit:
    repository_id: UUID
    database_identity: tuple[tuple[int, int], tuple[int, int]]
    paper_ids: frozenset[UUID]
    workspace_ids: frozenset[UUID] = frozenset()


class PaperStorageError(Exception):
    """A Paper database operation failed without a fallback store or destructive repair."""


class PaperDatabaseMissing(PaperStorageError):
    pass


class PaperDatabaseExists(PaperStorageError):
    pass


class UnsafePaperDatabase(PaperStorageError):
    pass


class PaperDatabaseCorrupt(PaperStorageError):
    pass


class UnsupportedPaperSchema(PaperStorageError):
    pass


class PaperDatabaseBusy(PaperStorageError):
    pass


PAPER_SCHEMA = (
    "CREATE TABLE repository_info (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), repository_id TEXT NOT NULL UNIQUE)",
    """CREATE TABLE paper_core (
        paper_id TEXT PRIMARY KEY NOT NULL,
        metadata_generation INTEGER NOT NULL DEFAULT 1 CHECK (metadata_generation > 0),
        operation_generation INTEGER NOT NULL DEFAULT 1 CHECK (operation_generation > 0),
        body_generation INTEGER NOT NULL DEFAULT 1 CHECK (body_generation > 0))""",
    """CREATE TABLE paper_identities (
        namespace TEXT NOT NULL, normalized_value TEXT NOT NULL,
        paper_id TEXT NOT NULL REFERENCES paper_core(paper_id) ON DELETE RESTRICT,
        PRIMARY KEY (namespace, normalized_value))""",
    "CREATE INDEX identities_by_paper ON paper_identities(paper_id)",
    """CREATE TABLE paper_metadata (
        paper_id TEXT PRIMARY KEY NOT NULL REFERENCES paper_core(paper_id) ON DELETE RESTRICT,
        payload TEXT NOT NULL CHECK (json_valid(payload)),
        abstract_generation INTEGER NOT NULL DEFAULT 1 CHECK (abstract_generation > 0))""",
    """CREATE TABLE paper_material (
        material_id TEXT PRIMARY KEY NOT NULL,
        paper_id TEXT NOT NULL REFERENCES paper_core(paper_id) ON DELETE RESTRICT,
        kind TEXT NOT NULL CHECK (kind IN ('body', 'supplement')),
        relative_path TEXT NOT NULL UNIQUE, source_url TEXT, source_version TEXT,
        size_bytes INTEGER CHECK (size_bytes IS NULL OR size_bytes >= 0),
        acquired_at TEXT NOT NULL,
        available INTEGER NOT NULL CHECK (available IN (0, 1)),
        pdf_source TEXT CHECK (pdf_source IN ('P1', 'P2', 'P3', 'P4', 'P5')),
        fallback_used INTEGER CHECK (fallback_used IN (0, 1)),
        CHECK ((pdf_source IS NULL) = (fallback_used IS NULL)))""",
    "CREATE UNIQUE INDEX current_body_by_paper ON paper_material(paper_id) WHERE kind = 'body'",
)


PROJECTION_SCHEMA = (
    "CREATE TABLE repository_state (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), revision INTEGER NOT NULL DEFAULT 0 CHECK (revision >= 0))",
    """CREATE TABLE paper_projection (
        paper_id TEXT PRIMARY KEY NOT NULL REFERENCES paper_core(paper_id) ON DELETE RESTRICT,
        primary_namespace TEXT, primary_value TEXT,
        revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0),
        CHECK ((primary_namespace IS NULL) = (primary_value IS NULL)))""",
)
COLLECTION_SCHEMA = (
    """CREATE TABLE paper_collection (
        paper_id TEXT PRIMARY KEY NOT NULL REFERENCES paper_core(paper_id) ON DELETE RESTRICT,
        metadata_generation INTEGER NOT NULL CHECK (metadata_generation > 0),
        operation_generation INTEGER NOT NULL CHECK (operation_generation > 0),
        abstract_generation INTEGER NOT NULL CHECK (abstract_generation > 0),
        body_generation INTEGER NOT NULL CHECK (body_generation > 0),
        attempt INTEGER NOT NULL CHECK (attempt > 0), lifecycle_id TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed', 'cancelled')),
        cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK (cancel_requested IN (0, 1)),
        reason TEXT CHECK (reason IS NULL OR length(reason) <= 240))""",
    """CREATE TABLE paper_collection_branch (
        paper_id TEXT NOT NULL REFERENCES paper_collection(paper_id) ON DELETE CASCADE,
        name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 64),
        state TEXT NOT NULL CHECK (state IN ('queued', 'running', 'completed', 'skipped', 'failed', 'cancelled')),
        last_sequence INTEGER NOT NULL DEFAULT 0 CHECK (last_sequence >= 0),
        reason TEXT CHECK (reason IS NULL OR length(reason) <= 240),
        PRIMARY KEY (paper_id, name))""",
)
DOWNLOAD_SCHEMA = (
    """CREATE TABLE paper_download (
        paper_id TEXT PRIMARY KEY NOT NULL REFERENCES paper_core(paper_id) ON DELETE RESTRICT,
        metadata_generation INTEGER NOT NULL CHECK (metadata_generation > 0),
        operation_generation INTEGER NOT NULL CHECK (operation_generation > 0),
        body_generation INTEGER NOT NULL CHECK (body_generation > 0),
        attempt INTEGER NOT NULL CHECK (attempt > 0), lifecycle_id TEXT NOT NULL,
        primary_namespace TEXT NOT NULL, primary_value TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed', 'cancelled')),
        reason TEXT CHECK (reason IS NULL OR length(reason) <= 240),
        output TEXT CHECK (output IS NULL OR json_valid(output)))""",
)
WORKSPACE_SCHEMA = (
    """CREATE TABLE research_workspace (
        workspace_id TEXT PRIMARY KEY NOT NULL,
        name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
        deleted_at TEXT,
        context TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(context)))""",
    """CREATE TABLE workspace_membership (
        workspace_id TEXT NOT NULL REFERENCES research_workspace(workspace_id) ON DELETE RESTRICT,
        paper_id TEXT NOT NULL REFERENCES paper_core(paper_id) ON DELETE RESTRICT,
        PRIMARY KEY (workspace_id, paper_id))""",
    "CREATE INDEX memberships_by_paper ON workspace_membership(paper_id)",
    """CREATE TABLE workspace_exclusion (
        workspace_id TEXT NOT NULL REFERENCES research_workspace(workspace_id) ON DELETE RESTRICT,
        exclusion_id TEXT NOT NULL, title TEXT,
        PRIMARY KEY (workspace_id, exclusion_id))""",
    """CREATE TABLE workspace_exclusion_identity (
        workspace_id TEXT NOT NULL, namespace TEXT NOT NULL, normalized_value TEXT NOT NULL,
        exclusion_id TEXT NOT NULL,
        PRIMARY KEY (workspace_id, namespace, normalized_value),
        FOREIGN KEY (workspace_id, exclusion_id)
            REFERENCES workspace_exclusion(workspace_id, exclusion_id) ON DELETE CASCADE)""",
    "CREATE INDEX exclusion_identities_by_record ON workspace_exclusion_identity(workspace_id, exclusion_id)",
    """CREATE TABLE workspace_staging (
        staging_id TEXT PRIMARY KEY NOT NULL,
        workspace_id TEXT NOT NULL REFERENCES research_workspace(workspace_id) ON DELETE RESTRICT,
        identities TEXT NOT NULL CHECK (json_valid(identities)),
        metadata TEXT NOT NULL CHECK (json_valid(metadata)),
        suggested_paper_id TEXT REFERENCES paper_core(paper_id) ON DELETE SET NULL)""",
    """CREATE TABLE workspace_search_history (
        search_id TEXT PRIMARY KEY NOT NULL,
        workspace_id TEXT NOT NULL REFERENCES research_workspace(workspace_id) ON DELETE RESTRICT,
        query TEXT NOT NULL CHECK (json_valid(query)),
        execution TEXT NOT NULL CHECK (json_valid(execution)))""",
    """CREATE TABLE search_history_result (
        search_id TEXT NOT NULL REFERENCES workspace_search_history(search_id) ON DELETE CASCADE,
        position INTEGER NOT NULL CHECK (position >= 0),
        identities TEXT NOT NULL CHECK (json_valid(identities)),
        PRIMARY KEY (search_id, position))""",
)
SCHEMA_V6 = PAPER_SCHEMA + PROJECTION_SCHEMA + COLLECTION_SCHEMA + DOWNLOAD_SCHEMA + WORKSPACE_SCHEMA
_RESEARCH_COLUMNS = {
    "research_workspace": ("context_revision INTEGER NOT NULL DEFAULT 0 CHECK (context_revision >= 0)",),
    "workspace_staging": ("quarantined INTEGER NOT NULL DEFAULT 0 CHECK (quarantined IN (0, 1))",),
    "workspace_search_history": (
        "started_at TEXT", "ended_at TEXT", "reason TEXT", "issue TEXT",
        "retrieved_count INTEGER NOT NULL DEFAULT 0 CHECK (retrieved_count >= 0)",
        "matched_count INTEGER CHECK (matched_count >= 0)",
        "identified_count INTEGER NOT NULL DEFAULT 0 CHECK (identified_count >= 0)",
        "new_count INTEGER NOT NULL DEFAULT 0 CHECK (new_count >= 0)",
    ),
    "search_history_result": (
        "title TEXT", "staging_id TEXT", "paper_id TEXT REFERENCES paper_core(paper_id) ON DELETE SET NULL",
        "exclusion_id TEXT", "created_new INTEGER NOT NULL DEFAULT 0 CHECK (created_new IN (0, 1))",
        "admitted INTEGER NOT NULL DEFAULT 0 CHECK (admitted IN (0, 1))",
        "identified INTEGER NOT NULL DEFAULT 0 CHECK (identified IN (0, 1))",
    ),
}
_RESEARCH_INDEXES = (
    "CREATE INDEX membership_order_by_workspace ON workspace_membership(workspace_id)",
    "CREATE INDEX exclusions_by_workspace ON workspace_exclusion(workspace_id)",
    "CREATE UNIQUE INDEX staging_by_workspace ON workspace_staging(workspace_id, staging_id)",
    "CREATE INDEX active_staging_by_workspace ON workspace_staging(workspace_id) WHERE quarantined = 0",
    """CREATE TABLE workspace_staging_identity (
        workspace_id TEXT NOT NULL, namespace TEXT NOT NULL, normalized_value TEXT NOT NULL,
        staging_id TEXT NOT NULL,
        PRIMARY KEY (workspace_id, namespace, normalized_value),
        FOREIGN KEY (workspace_id, staging_id)
            REFERENCES workspace_staging(workspace_id, staging_id) ON DELETE CASCADE)""",
    "CREATE INDEX staging_aliases_by_record ON workspace_staging_identity(workspace_id, staging_id)",
    "CREATE INDEX staging_aliases_across_workspaces ON workspace_staging_identity(namespace, normalized_value)",
    "CREATE INDEX searches_by_workspace ON workspace_search_history(workspace_id)",
    "CREATE INDEX open_searches ON workspace_search_history(workspace_id) WHERE started_at IS NOT NULL AND ended_at IS NULL",
    "CREATE INDEX searches_by_staging ON search_history_result(staging_id)",
    "CREATE INDEX results_by_search_staging ON search_history_result(search_id, staging_id)",
    "CREATE INDEX results_by_search_paper ON search_history_result(search_id, paper_id)",
    "CREATE INDEX results_by_search_exclusion ON search_history_result(search_id, exclusion_id)",
    """CREATE TABLE search_history_result_identity (
        search_id TEXT NOT NULL, namespace TEXT NOT NULL, normalized_value TEXT NOT NULL,
        position INTEGER NOT NULL,
        PRIMARY KEY (search_id, namespace, normalized_value, position),
        FOREIGN KEY (search_id, position) REFERENCES search_history_result(search_id, position) ON DELETE CASCADE)""",
    "CREATE INDEX search_result_aliases ON search_history_result_identity(search_id, position)",
)


def _research_schema(statement):
    columns = _RESEARCH_COLUMNS.get(statement.split()[2])
    if not columns:
        return statement
    fields, separator, primary_key = statement[:-1].partition(",\n        PRIMARY KEY")
    return fields + ", " + ", ".join(columns) + separator + primary_key + ")"


SCHEMA = tuple(map(_research_schema, SCHEMA_V6)) + _RESEARCH_INDEXES


def _legacy_direct_identities(payload):
    values = json.loads(payload)
    if isinstance(values, dict):
        values = list(values.items())
    if not isinstance(values, list):
        return ()
    identities = set()
    for item in values:
        if isinstance(item, dict):
            item = (item.get("namespace"), item.get("value"))
        if isinstance(item, (tuple, list)) and len(item) == 2 and isinstance(item[0], str):
            identities.update(strong_identifiers({item[0]: item[1]}))
    return sorted(identities)


def _legacy_execution(payload):
    values = json.loads(payload)
    if not isinstance(values, dict):
        values = {}

    def count(key, default=0):
        value = values.get(key)
        return value if type(value) is int and 0 <= value < 2**63 else default

    def timestamp(key):
        value = values.get(key)
        try:
            return value if isinstance(value, str) and datetime.fromisoformat(value).utcoffset() is not None else None
        except ValueError:
            return None

    def description(key):
        value = values.get(key)
        return value.strip()[:240] or None if isinstance(value, str) else None

    return (timestamp("started_at"), timestamp("ended_at"), description("reason"), description("issue"),
            count("retrieved_count"), count("matched_count", None), count("identified_count"), count("new_count"))


def _schema_definitions(connection):
    return {row["name"]: " ".join(row["sql"].split()) for row in connection.execute(
        "SELECT name, sql FROM sqlite_schema WHERE type IN ('table', 'index') AND sql IS NOT NULL")}


def _expected_schema(statements):
    definitions = {}
    for statement in statements:
        words = statement.split()
        definitions[words[3] if words[1] == 'UNIQUE' else words[2]] = ' '.join(words)
    return definitions


def _validate_paths(workspace: Path) -> Path:
    path = workspace / DATABASE_NAME
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise UnsafePaperDatabase("Paper database path and parents must not contain symlinks")
    if not workspace.is_dir():
        raise PaperDatabaseMissing("An existing Workspace directory is required")
    for candidate in (path, *(path.with_name(path.name + suffix) for suffix in ("-journal", "-wal", "-shm"))):
        try:
            info = candidate.lstat()
            # macOS can return the old inode after a concurrent SQLite commit
            # unlinks its journal. Check what is at the optional path now.
            if candidate != path and stat.S_ISREG(info.st_mode) and info.st_nlink == 0:
                info = candidate.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise UnsafePaperDatabase("Paper database and sidecars must be single-link regular files")
    return path


def _sqlite_error(error: sqlite3.Error) -> PaperStorageError:
    code = getattr(error, "sqlite_errorcode", 0) & 0xFF
    if code in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
        return PaperDatabaseBusy("Paper database is busy; the bounded wait expired")
    if code in {sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB}:
        return PaperDatabaseCorrupt("Paper database is not a valid SQLite database")
    return PaperStorageError(f"Paper database operation failed: {error}")


class PaperDatabase:
    """One thread-confined connection. Concurrent workers open separate repositories."""

    def __init__(self, workspace: Path, *, create: bool, timeout: float, read_only=False, on_paper_commit=None,
                 expected_identity=None, workspace_directory: int | None = None, verify_schema: bool = False):
        if not 0 <= timeout <= 5:
            raise ValueError("SQLite timeout must be between zero and five seconds")
        workspace = Path(workspace).absolute()
        if ".." in workspace.parts:
            raise UnsafePaperDatabase("Workspace path must not contain traversal")
        self.workspace = workspace
        self.path = _validate_paths(workspace)
        self.connection = None
        self._read_only = read_only
        self._on_paper_commit = on_paper_commit if not read_only else None
        self._paper_changes = self._workspace_changes = None
        try:
            if create:
                if any(self.path.with_name(self.path.name + suffix).exists() for suffix in ("-journal", "-wal", "-shm")):
                    raise PaperDatabaseExists("Creation refuses existing SQLite sidecars")
                workspace_info = os.fstat(workspace_directory) if workspace_directory is not None else workspace.stat()
                if not os.path.samestat(workspace_info, workspace.stat()):
                    raise UnsafePaperDatabase("Workspace changed before creating the Paper database")
                target = self.path.name if workspace_directory is not None else self.path
                try:
                    descriptor = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600,
                                         dir_fd=workspace_directory)
                except FileExistsError as error:
                    raise PaperDatabaseExists("Paper database already exists; open it explicitly") from error
                try:
                    created = os.fstat(descriptor)
                    expected_identity = ((workspace_info.st_dev, workspace_info.st_ino),
                                         (created.st_dev, created.st_ino))
                finally:
                    os.close(descriptor)
            elif not self.path.exists():
                raise PaperDatabaseMissing("Paper database is missing; creation must be explicit")
            _validate_paths(workspace)  # Before SQLite can recover or touch any sidecar.
            self._file_identity = self._identity()
            if expected_identity is not None and self._file_identity != expected_identity:
                raise UnsafePaperDatabase("Workspace or database was replaced before opening")
            mode = "ro" if read_only else "rw"
            uri = self.path.as_uri() + f"?mode={mode}"
            qualifying = read_only and verify_schema
            immutable = qualifying and self._uses_wal()
            if immutable:
                # An ordinary read-only WAL connection can create or write
                # sidecars even if this database is rejected. Qualify only the
                # checkpointed schema here. The live schema is checked again
                # before business recovery.
                uri += "&immutable=1"
            if create:
                self._connect(uri, timeout)
                with self.transaction(write=True) as connection:
                    for statement in SCHEMA:
                        connection.execute(statement)
                    connection.execute("INSERT INTO repository_info VALUES (1, ?)", (str(uuid4()),))
                    connection.execute("INSERT INTO repository_state VALUES (1, 0)")
                    connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
                    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                    self.repository_id = self._validate_schema(connection)
                    self.schema_version = SCHEMA_VERSION
            else:
                try:
                    self._connect_existing(uri, timeout, verify_schema=verify_schema)
                except (sqlite3.Error, PaperStorageError) as error:
                    original = error if isinstance(error, sqlite3.Error) else error.__cause__
                    if (not qualifying or immutable
                            or getattr(original, "sqlite_errorcode", None) != sqlite3.SQLITE_READONLY_ROLLBACK):
                        raise
                    # A hot rollback journal can leave uncommitted schema pages
                    # in the main file. Check its Allfold identity and supported
                    # version without recovery. The authorized writable open
                    # verifies the committed schema after SQLite rolls back.
                    self.close()
                    _validate_paths(workspace)
                    if self._identity() != self._file_identity:
                        raise UnsafePaperDatabase("Workspace or database was replaced before checking its schema")
                    self._connect_existing(uri + "&immutable=1", timeout, verify_schema=False)
        except BaseException as error:
            self.close()
            if isinstance(error, sqlite3.Error):
                raise _sqlite_error(error) from error
            raise

    def _connect(self, uri, timeout):
        self.connection = sqlite3.connect(uri, uri=True, timeout=timeout, isolation_level=None)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.execute("PRAGMA synchronous = FULL")

    def _connect_existing(self, uri, timeout, *, verify_schema):
        self._connect(uri, timeout)
        with self.transaction() as connection:
            self.schema_version = self._schema_version(connection)
            self.repository_id = self._repository_identity(connection)
            if verify_schema:
                self._verify_schema_definitions(connection, self.schema_version)

    def _identity(self):
        return tuple((info.st_dev, info.st_ino) for info in (self.workspace.stat(), self.path.stat()))

    def _uses_wal(self):
        descriptor = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(descriptor)
            if (info.st_dev, info.st_ino) != self._file_identity[1]:
                raise UnsafePaperDatabase("Paper database changed before checking its format")
            header = os.read(descriptor, 20)
            return header.startswith(b"SQLite format 3\0") and 2 in header[18:20]
        finally:
            os.close(descriptor)

    @property
    def identity(self):
        return self._file_identity

    def _schema_version(self, connection):
        if connection.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
            raise PaperDatabaseCorrupt("Not an Allfold Paper database")
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version not in (6, 7, SCHEMA_VERSION):
            raise UnsupportedPaperSchema(f"Unsupported Paper database schema {version}; supported versions are 6 through {SCHEMA_VERSION}")
        return version

    def _repository_identity(self, connection):
        try:
            rows = connection.execute("SELECT repository_id FROM repository_info WHERE singleton = 1").fetchall()
            if len(rows) != 1:
                raise ValueError("Missing Repository identity")
            return UUID(rows[0][0])
        except (ValueError, sqlite3.Error) as error:
            raise PaperDatabaseCorrupt("Invalid Paper database schema or Repository identity") from error

    @staticmethod
    def _verify_schema_definitions(connection, version):
        if _schema_definitions(connection) != _expected_schema(SCHEMA_V6 if version == 6 else SCHEMA):
            raise PaperDatabaseCorrupt("Paper database schema does not match its recorded version")

    def _validate_schema(self, connection):
        version = self._schema_version(connection)
        self._verify_schema_definitions(connection, version)
        if connection.execute("PRAGMA quick_check").fetchall()[0][0] != "ok":
            raise PaperDatabaseCorrupt("Paper database integrity check failed")
        if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise PaperDatabaseCorrupt("Paper database contains broken references")
        return self._repository_identity(connection)

    def migrate(self):
        """Upgrade a bound Repository in its original transaction and inode."""
        if self._read_only or self.schema_version == SCHEMA_VERSION:
            return
        with self.transaction(write=True) as connection:
            version = self._schema_version(connection)
            if self._validate_schema(connection) != self.repository_id:
                raise PaperDatabaseCorrupt("Repository identity changed before migrating")
            if version == 6:
                for table, columns in _RESEARCH_COLUMNS.items():
                    for column in columns:
                        connection.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
                for statement in _RESEARCH_INDEXES:
                    connection.execute(statement)
                self._index_legacy_research(connection)
            if version in (6, 7):
                # Before AI03 canonicalization put ordinary identity-link
                # evidence into related_works. Preserve each entry as an
                # association, including for Papers with frozen metadata.
                for table, field in (("paper_metadata", "payload"), ("workspace_staging", "metadata")):
                    connection.execute(f"""UPDATE {table}
                        SET {field} = json_remove(json_set({field}, '$.associations',
                              json_extract({field}, '$.related_works')), '$.related_works')
                        WHERE json_type({field}, '$.associations') IS NULL
                          AND json_array_length({field}, '$.related_works') > 0""")
                connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                self._validate_schema(connection)
        self.schema_version = SCHEMA_VERSION

    @staticmethod
    def _index_legacy_research(connection):
        # AI01 reserved these tables without product writers. Preserve their
        # contents and index reliable aliases if already present.
        for search_id, execution in connection.execute("SELECT search_id, execution FROM workspace_search_history"):
            connection.execute("""UPDATE workspace_search_history SET started_at = ?, ended_at = ?, reason = ?, issue = ?,
                retrieved_count = ?, matched_count = ?, identified_count = ?, new_count = ? WHERE search_id = ?""",
                (*_legacy_execution(execution), search_id))
        for row in connection.execute("SELECT workspace_id, staging_id, identities FROM workspace_staging"):
            workspace, staging, payload = row
            identities = _legacy_direct_identities(payload)
            quarantined = not identities
            if identities:
                connection.execute("UPDATE workspace_staging SET identities = ? WHERE staging_id = ?",
                                   (json.dumps(identities), staging))
            for namespace, value in identities:
                key = (workspace, namespace, value)
                indexed = connection.execute("""INSERT OR IGNORE INTO workspace_staging_identity
                    VALUES (?, ?, ?, ?)""", (*key, staging)).rowcount
                if not indexed:
                    quarantined = True
                    connection.execute("""UPDATE workspace_staging SET quarantined = 1 WHERE staging_id = (
                        SELECT staging_id FROM workspace_staging_identity
                        WHERE workspace_id = ? AND namespace = ? AND normalized_value = ?)""", key)
            if quarantined:
                connection.execute("UPDATE workspace_staging SET quarantined = 1 WHERE staging_id = ?", (staging,))
        for search_id, position, payload in connection.execute("SELECT search_id, position, identities FROM search_history_result"):
            identities = _legacy_direct_identities(payload)
            if identities:
                connection.execute("UPDATE search_history_result SET identities = ? WHERE search_id = ? AND position = ?",
                                   (json.dumps(identities), search_id, position))
                connection.executemany("INSERT INTO search_history_result_identity VALUES (?, ?, ?, ?)",
                    [(search_id, namespace, value, position) for namespace, value in identities])

    def validate(self):
        """Explicit full diagnostic; ordinary current-format opens only read identity."""
        with self.transaction(write=True) as connection:
            if self._validate_schema(connection) != self.repository_id:
                raise PaperDatabaseCorrupt("Repository identity changed after opening")

    def record_paper_change(self, paper_id: UUID) -> None:
        if self._paper_changes is not None:
            self._paper_changes.add(paper_id)

    def record_workspace_change(self, workspace_id: UUID) -> None:
        if self._workspace_changes is not None:
            self._workspace_changes.add(workspace_id)

    @contextmanager
    def transaction(self, *, write=False):
        if self.connection is None:
            raise PaperStorageError("Paper database is closed")
        _validate_paths(self.workspace)
        if self._identity() != self._file_identity:
            raise UnsafePaperDatabase("Workspace or database was replaced after opening")
        try:
            self.connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            notify = write and self._on_paper_commit is not None
            changes, workspace_changes = set(), set()
            self._paper_changes = changes if notify else None
            self._workspace_changes = workspace_changes if notify else None
            try:
                yield self.connection
                # A replacement during the short operation must roll back the
                # original handle rather than committing into a retired database.
                _validate_paths(self.workspace)
                if self._identity() != self._file_identity:
                    raise UnsafePaperDatabase("Workspace or database was replaced during operation")
                self.connection.commit()
            except BaseException:
                self.connection.rollback()
                raise
            finally:
                self._paper_changes = self._workspace_changes = None
        except sqlite3.Error as error:
            raise _sqlite_error(error) from error
        if changes or workspace_changes:
            # Commit owns the result. A failed wake cannot turn it into a
            # failed command or interfere with closing the connection.
            try:
                self._on_paper_commit(PaperCommit(self.repository_id, self.identity,
                                                 frozenset(changes), frozenset(workspace_changes)))
            except Exception:
                pass

    def close(self):
        if self.connection is not None:
            self.connection.close()
            self.connection = None
