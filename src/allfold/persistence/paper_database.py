"""Bounded SQLite connections and the current shared Paper Repository schema."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from secrets import token_bytes
from pathlib import Path
import sqlite3
import stat
from uuid import UUID, uuid4


DATABASE_NAME = "papers.sqlite"
APPLICATION_ID = 0x41464C44  # AFLD; unrelated to configuration-level UserState.
_SIDECARS = ("-journal", "-wal", "-shm")
# Positive identification for destructive rebuild only. The runtime never
# opens this format for business reads or writes.
_RETIRED_SCHEMA = "66c5b69a6721827bd25ee53785abc07b7479402dc10d28c821c9e3c1ba24a1e5"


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
    """Exactly recognized retired storage, eligible for an explicit rebuild."""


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
)


PROJECTION_SCHEMA = (
    "CREATE TABLE repository_state (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), revision INTEGER NOT NULL DEFAULT 0 CHECK (revision >= 0))",
    """CREATE TABLE paper_projection (
        paper_id TEXT PRIMARY KEY NOT NULL REFERENCES paper_core(paper_id) ON DELETE RESTRICT,
        primary_namespace TEXT, primary_value TEXT,
        revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0),
        CHECK ((primary_namespace IS NULL) = (primary_value IS NULL)))""",
)
COMPLETION_SCHEMA = (
    """CREATE TABLE paper_completion_selection (
        paper_id TEXT PRIMARY KEY NOT NULL REFERENCES paper_core(paper_id) ON DELETE RESTRICT)""",
    """CREATE TABLE paper_completion (
        paper_id TEXT PRIMARY KEY NOT NULL REFERENCES paper_core(paper_id) ON DELETE RESTRICT,
        task_id TEXT NOT NULL UNIQUE, operation TEXT NOT NULL CHECK (operation IN ('api', 'web')),
        status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'partial', 'failed', 'cancelled', 'interrupted')),
        automatic INTEGER NOT NULL CHECK (automatic IN (0, 1)),
        cancel_requested INTEGER NOT NULL CHECK (cancel_requested IN (0, 1)),
        reason TEXT CHECK (reason IS NULL OR length(reason) <= 240))""",
    """CREATE TABLE provider_empty_lookup (
        provider TEXT NOT NULL, namespace TEXT NOT NULL, identifier TEXT NOT NULL, capability TEXT NOT NULL,
        PRIMARY KEY (provider, namespace, identifier, capability))""",
)
WORKSPACE_SCHEMA = (
    """CREATE TABLE research_workspace (
        workspace_id TEXT PRIMARY KEY NOT NULL,
        name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
        deleted_at TEXT)""",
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
        suggested_paper_id TEXT REFERENCES paper_core(paper_id) ON DELETE SET NULL,
        quarantined INTEGER NOT NULL DEFAULT 0 CHECK (quarantined IN (0, 1)))""",
    """CREATE TABLE workspace_search_history (
        search_id TEXT PRIMARY KEY NOT NULL,
        workspace_id TEXT NOT NULL REFERENCES research_workspace(workspace_id) ON DELETE RESTRICT,
        query TEXT NOT NULL CHECK (json_valid(query)),
        execution TEXT NOT NULL CHECK (json_valid(execution)),
        started_at TEXT, ended_at TEXT, reason TEXT, issue TEXT,
        retrieved_count INTEGER NOT NULL DEFAULT 0 CHECK (retrieved_count >= 0),
        matched_count INTEGER CHECK (matched_count >= 0),
        identified_count INTEGER NOT NULL DEFAULT 0 CHECK (identified_count >= 0),
        new_count INTEGER NOT NULL DEFAULT 0 CHECK (new_count >= 0))""",
    """CREATE TABLE search_history_result (
        search_id TEXT NOT NULL REFERENCES workspace_search_history(search_id) ON DELETE CASCADE,
        position INTEGER NOT NULL CHECK (position >= 0),
        identities TEXT NOT NULL CHECK (json_valid(identities)),
        title TEXT, staging_id TEXT, paper_id TEXT REFERENCES paper_core(paper_id) ON DELETE SET NULL,
        exclusion_id TEXT, created_new INTEGER NOT NULL DEFAULT 0 CHECK (created_new IN (0, 1)),
        admitted INTEGER NOT NULL DEFAULT 0 CHECK (admitted IN (0, 1)),
        identified INTEGER NOT NULL DEFAULT 0 CHECK (identified IN (0, 1)),
        PRIMARY KEY (search_id, position))""",
)
NOTE_SCHEMA = (
    """CREATE TABLE repository_note_key (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        signing_key BLOB NOT NULL CHECK (length(signing_key) = 32))""",
    """CREATE TABLE workspace_note (
        workspace_id TEXT PRIMARY KEY NOT NULL REFERENCES research_workspace(workspace_id) ON DELETE CASCADE,
        markdown TEXT NOT NULL, revision INTEGER NOT NULL CHECK (revision > 0))""",
    """CREATE TABLE paper_note (
        paper_id TEXT PRIMARY KEY NOT NULL REFERENCES paper_core(paper_id) ON DELETE CASCADE,
        markdown TEXT NOT NULL, revision INTEGER NOT NULL CHECK (revision > 0),
        has_content INTEGER NOT NULL CHECK (has_content IN (0, 1)))""",
)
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


_MATERIAL_SUFFIX_CHECK = """{column} = 'body' OR (
    {column} GLOB 'supplement-[1-9]*' AND length({column}) BETWEEN 12 AND 29
    AND substr({column}, 12) NOT GLOB '*[^0-9]*')"""


MATERIAL_SCHEMA = (
    f"""CREATE TABLE paper_material (
        paper_id TEXT NOT NULL REFERENCES paper_core(paper_id) ON DELETE RESTRICT,
        suffix TEXT NOT NULL CHECK ({_MATERIAL_SUFFIX_CHECK.format(column='suffix')}),
        relative_path TEXT NOT NULL UNIQUE, source_url TEXT, source_version TEXT,
        size_bytes INTEGER CHECK (size_bytes IS NULL OR size_bytes >= 0),
        acquired_at TEXT NOT NULL,
        available INTEGER NOT NULL CHECK (available IN (0, 1)),
        display_name TEXT CHECK (display_name IS NULL OR length(display_name) BETWEEN 1 AND 240),
        acquisition TEXT NOT NULL DEFAULT 'download' CHECK (acquisition IN ('download', 'import')),
        file_device TEXT NOT NULL, file_inode TEXT NOT NULL,
        pdf_source TEXT CHECK (pdf_source IN ('P1', 'P2', 'P3', 'P4', 'P5')),
        fallback_used INTEGER CHECK (fallback_used IN (0, 1)),
        is_pdf INTEGER NOT NULL CHECK (is_pdf IN (0, 1)),
        processing TEXT CHECK (processing IS NULL OR json_type(processing) = 'object'),
        CHECK ((processing IS NOT NULL) = is_pdf),
        CHECK ((pdf_source IS NULL) = (fallback_used IS NULL)),
        PRIMARY KEY (paper_id, suffix))""",
    f"""CREATE TABLE paper_download (
        paper_id TEXT NOT NULL REFERENCES paper_core(paper_id) ON DELETE RESTRICT,
        target_key TEXT NOT NULL CHECK ({_MATERIAL_SUFFIX_CHECK.format(column='target_key')}),
        metadata_generation INTEGER NOT NULL CHECK (metadata_generation > 0),
        operation_generation INTEGER NOT NULL CHECK (operation_generation > 0),
        body_generation INTEGER NOT NULL CHECK (body_generation > 0),
        attempt INTEGER NOT NULL CHECK (attempt > 0), lifecycle_id TEXT NOT NULL,
        primary_namespace TEXT NOT NULL, primary_value TEXT NOT NULL,
        task_id TEXT NOT NULL UNIQUE,
        operation TEXT NOT NULL CHECK (operation IN ('download', 'import')),
        mode TEXT NOT NULL CHECK (mode IN ('initial', 'repair', 'replace')),
        display_name TEXT CHECK (display_name IS NULL OR length(display_name) BETWEEN 1 AND 240),
        status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed', 'cancelled')),
        reason TEXT CHECK (reason IS NULL OR length(reason) <= 240),
        output TEXT CHECK (output IS NULL OR json_valid(output)),
        PRIMARY KEY (paper_id, target_key))""",
    """CREATE TABLE paper_formal_body_attempt (
        paper_id TEXT NOT NULL REFERENCES paper_core(paper_id) ON DELETE CASCADE,
        primary_namespace TEXT NOT NULL,
        primary_value TEXT NOT NULL,
        PRIMARY KEY (paper_id, primary_namespace, primary_value))""",
)

VERSION_PEER_INDEX_SCHEMA = (
    """CREATE TABLE paper_version_peer_index (
        namespace TEXT NOT NULL,
        normalized_value TEXT NOT NULL,
        paper_id TEXT NOT NULL REFERENCES paper_core(paper_id) ON DELETE CASCADE,
        PRIMARY KEY (namespace, normalized_value, paper_id))""",
    "CREATE INDEX version_peer_index_by_paper ON paper_version_peer_index(paper_id)",
    """CREATE TRIGGER paper_version_peer_insert AFTER INSERT ON paper_metadata
        WHEN coalesce(json_array_length(NEW.payload, '$.preprint_relations'), 0) > 0
          OR coalesce(json_array_length(NEW.payload, '$.associations'), 0) > 0
        BEGIN INSERT OR IGNORE INTO paper_version_peer_index VALUES ('', '', NEW.paper_id); END""",
    """CREATE TRIGGER paper_version_peer_update AFTER UPDATE OF payload ON paper_metadata
        WHEN json_extract(OLD.payload, '$.preprint_relations') IS NOT json_extract(NEW.payload, '$.preprint_relations')
          OR json_extract(OLD.payload, '$.associations') IS NOT json_extract(NEW.payload, '$.associations')
        BEGIN INSERT OR IGNORE INTO paper_version_peer_index VALUES ('', '', NEW.paper_id); END""",
)
_SCHEMA_WITHOUT_VERSION_INDEX = (
    PAPER_SCHEMA + PROJECTION_SCHEMA + COMPLETION_SCHEMA + WORKSPACE_SCHEMA + NOTE_SCHEMA + _RESEARCH_INDEXES + MATERIAL_SCHEMA)
SCHEMA = _SCHEMA_WITHOUT_VERSION_INDEX + VERSION_PEER_INDEX_SCHEMA


def _schema_definitions(connection):
    return {(row["type"], row["name"]): " ".join(row["sql"].split()) for row in connection.execute(
        "SELECT type, name, sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*' AND sql IS NOT NULL")}


def _expected_schema(statements):
    definitions = {}
    for statement in statements:
        words = statement.split()
        kind, name = ('index', words[3]) if words[1] == 'UNIQUE' else (words[1].lower(), words[2])
        definitions[(kind, name)] = ' '.join(words)
    return definitions


def _schema_fingerprint(definitions):
    canonical = json.dumps(sorted((kind, name, sql) for (kind, name), sql in definitions.items()),
                           separators=(',', ':'))
    return sha256(canonical.encode()).hexdigest()


def _validate_paths(workspace: Path) -> Path:
    path = workspace / DATABASE_NAME
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise UnsafePaperDatabase("Paper database path and parents must not contain symlinks")
    if not workspace.is_dir():
        raise PaperDatabaseMissing("An existing Workspace directory is required")
    for candidate in (path, *(path.with_name(path.name + suffix) for suffix in _SIDECARS)):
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


def require_settled_database(workspace):
    """An explicit rebuild does not take ownership of pending SQLite recovery."""
    path = _validate_paths(workspace)
    for suffix in _SIDECARS:
        try:
            path.with_name(path.name + suffix).lstat()
        except FileNotFoundError:
            continue
        raise PaperDatabaseBusy('SQLite sidecars are present. Close any older Allfold instance before rebuilding.')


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
                 expected_identity=None, workspace_directory: int | None = None, verify_schema: bool = False,
                 immutable: bool = False):
        if not 0 <= timeout <= 5:
            raise ValueError("SQLite timeout must be between zero and five seconds")
        workspace = Path(workspace).absolute()
        if ".." in workspace.parts:
            raise UnsafePaperDatabase("Workspace path must not contain traversal")
        self.workspace = workspace
        self.path = _validate_paths(workspace)
        self.connection = None
        self.repository_id = None
        self._read_only = read_only
        self._on_paper_commit = on_paper_commit if not read_only else None
        self._paper_changes = self._workspace_changes = None
        try:
            if create:
                if any(self.path.with_name(self.path.name + suffix).exists() for suffix in _SIDECARS):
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
            immutable = read_only and (immutable or qualifying and self._uses_wal())
            if immutable:
                # An ordinary read-only WAL connection can create or write
                # sidecars even if this database is rejected. Qualify only the
                # checkpointed schema here. The live schema is checked again
                # before business recovery.
                uri += "&immutable=1"
            if create:
                self._connect(uri, timeout)
                with self.transaction(write=True) as connection:
                    self.repository_id = self._initialize_schema(connection)
            else:
                try:
                    self._connect_existing(uri, timeout, verify_schema=verify_schema)
                except (sqlite3.Error, PaperStorageError) as error:
                    original = error if isinstance(error, sqlite3.Error) else error.__cause__
                    if (not qualifying or immutable
                            or getattr(original, "sqlite_errorcode", None) != sqlite3.SQLITE_READONLY_ROLLBACK):
                        raise
                    # Keep qualification read-only even when SQLite asks to
                    # recover a rollback journal. A writable bind verifies the
                    # committed structure again after SQLite recovery.
                    self.close()
                    _validate_paths(workspace)
                    if self._identity() != self._file_identity:
                        raise UnsafePaperDatabase("Workspace or database was replaced before checking its schema")
                    self._connect_existing(uri + "&immutable=1", timeout, verify_schema=True)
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
            self._require_application(connection)
            self.repository_id = self._repository_identity(connection)
            if verify_schema:
                self._verify_schema_definitions(connection)

    def _initialize_schema(self, connection):
        for statement in SCHEMA:
            connection.execute(statement)
        connection.execute("INSERT INTO repository_info VALUES (1, ?)", (str(uuid4()),))
        connection.execute("INSERT INTO repository_note_key VALUES (1, ?)", (token_bytes(32),))
        connection.execute("INSERT INTO repository_state VALUES (1, 0)")
        connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
        return self._validate_schema(connection)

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

    @staticmethod
    def _require_application(connection):
        if connection.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
            raise PaperDatabaseCorrupt("Not an Allfold Paper database")

    def _repository_identity(self, connection):
        try:
            rows = connection.execute("SELECT repository_id FROM repository_info WHERE singleton = 1").fetchall()
            if len(rows) != 1:
                raise ValueError("Missing Repository identity")
            return UUID(str(rows[0][0]))
        except (ValueError, sqlite3.Error) as error:
            raise PaperDatabaseCorrupt("Invalid Paper database schema or Repository identity") from error

    @staticmethod
    def _verify_schema_definitions(connection):
        definitions = _schema_definitions(connection)
        if definitions == _expected_schema(SCHEMA) or definitions == _expected_schema(_SCHEMA_WITHOUT_VERSION_INDEX):
            return
        if _schema_fingerprint(definitions) == _RETIRED_SCHEMA:
            PaperDatabase._verify_integrity(connection)
            raise UnsupportedPaperSchema("This Allfold Repository uses a retired structure. Review Rebuild Repository in Settings.")
        raise PaperDatabaseCorrupt("Unrecognized Allfold Paper database structure")

    @staticmethod
    def _verify_integrity(connection):
        if [row[0] for row in connection.execute("PRAGMA quick_check")] != ["ok"]:
            raise PaperDatabaseCorrupt("Paper database integrity check failed")
        if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise PaperDatabaseCorrupt("Paper database contains broken references")

    def _validate_schema(self, connection):
        self._require_application(connection)
        self._verify_schema_definitions(connection)
        self._verify_integrity(connection)
        return self._repository_identity(connection)

    def require_retired(self, connection):
        """Prove ownership and recognized retirement without interpreting business state."""
        self._require_application(connection)
        if _schema_fingerprint(_schema_definitions(connection)) != _RETIRED_SCHEMA:
            raise PaperDatabaseCorrupt("Repository rebuild requires the recognized retired Allfold structure")
        self._verify_integrity(connection)
        if self._repository_identity(connection) != self.repository_id:
            raise UnsafePaperDatabase("Repository identity changed")

    def rebuild_retired(self, verify_target):
        """Replace the retired schema as one SQLite transaction, with a new UUID."""
        self.connection.execute("PRAGMA foreign_keys = OFF")
        self.connection.execute("PRAGMA secure_delete = ON")
        with self.transaction(write=True) as connection:
            self.require_retired(connection)
            verify_target(connection)
            tables = connection.execute(
                "SELECT name FROM sqlite_schema WHERE type = 'table' AND name NOT GLOB 'sqlite_*'").fetchall()
            for (name,) in tables:
                # The exact retired definitions above authenticate every table name.
                connection.execute(f'DROP TABLE "{name}"')
            repository_id = self._initialize_schema(connection)
        self.repository_id = repository_id
        return repository_id

    def validate(self):
        """Explicit full diagnostic; ordinary current-format opens only read identity."""
        with self.transaction(write=True) as connection:
            if self._validate_schema(connection) != self.repository_id:
                raise PaperDatabaseCorrupt("Repository identity changed after opening")

    def record_paper_change(self, paper_id: UUID) -> bool:
        if self._paper_changes is None or paper_id in self._paper_changes:
            return False
        self._paper_changes.add(paper_id)
        return True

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
            self._paper_changes = changes if write else None
            self._workspace_changes = workspace_changes if notify else None
            try:
                # An in-place rebuild can change the Repository UUID on this
                # inode. BEGIN IMMEDIATE keeps the qualified UUID stable until
                # this write settles.
                if (write and self.repository_id is not None
                        and self._repository_identity(self.connection) != self.repository_id):
                    raise UnsafePaperDatabase("Repository identity changed after opening")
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
        if notify and (changes or workspace_changes):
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
