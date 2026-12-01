"""Real SQLite failure, path and transaction boundaries for the independent library."""

import os
import sqlite3
import time
from uuid import uuid4

import pytest

from allfold.models import ExternalIds
from allfold.persistence.paper_database import (
    DATABASE_NAME, SCHEMA_VERSION, PaperDatabaseBusy, PaperDatabaseCorrupt, PaperStorageError,
    PaperDatabaseExists, PaperDatabaseMissing, UnsafePaperDatabase, UnsupportedPaperSchema,
)
from allfold.persistence.paper_repository import MetadataDelta, PaperMetadata, PaperRepository
from library_helpers import seed_paper


def test_missing_and_explicit_creation_never_touch_other_state(tmp_path):
    workspace = tmp_path / "Workspace"
    workspace.mkdir()
    user_state = tmp_path / ".allfold" / "user-data.sqlite"
    user_state.parent.mkdir()
    user_state.write_bytes(b"untouched user state")
    config = tmp_path / "config.yaml"
    config.write_text("original configuration")
    with pytest.raises(PaperDatabaseMissing):
        PaperRepository.open(workspace)
    assert list(workspace.iterdir()) == []
    with PaperRepository.create(workspace) as library:
        workspace_id = library.workspace_id
        with pytest.raises(PaperDatabaseExists):
            PaperRepository.create(workspace)
    with PaperRepository.open(workspace) as reopened:
        assert reopened.workspace_id == workspace_id
    assert user_state.read_bytes() == b"untouched user state"
    assert config.read_text() == "original configuration"


@pytest.mark.parametrize("contents", [b"not a database", b"", b"SQLite format 3\x00truncated"])
def test_corrupt_or_uninitialized_library_is_never_replaced(tmp_path, contents):
    path = tmp_path / DATABASE_NAME
    path.write_bytes(contents)
    with pytest.raises(PaperDatabaseCorrupt):
        PaperRepository.open(tmp_path)
    with pytest.raises(PaperDatabaseExists):
        PaperRepository.create(tmp_path)
    assert path.read_bytes() == contents


@pytest.mark.parametrize("version", [1, 2, SCHEMA_VERSION + 1])
def test_unknown_schema_is_refused_without_modification(tmp_path, version):
    with PaperRepository.create(tmp_path):
        pass
    path = tmp_path / DATABASE_NAME
    with sqlite3.connect(path) as connection:
        connection.execute(f"PRAGMA user_version = {version}")
    before = path.read_bytes()
    with pytest.raises(UnsupportedPaperSchema):
        PaperRepository.open(tmp_path)
    assert path.read_bytes() == before


def test_explicit_full_validation_refuses_incomplete_current_schema_without_repair(tmp_path):
    with PaperRepository.create(tmp_path):
        pass
    with sqlite3.connect(tmp_path / DATABASE_NAME) as connection:
        connection.execute("DROP TABLE paper_metadata")
    before = (tmp_path / DATABASE_NAME).read_bytes()
    with PaperRepository.open(tmp_path) as library:
        with pytest.raises(PaperDatabaseCorrupt):
            library.validate()
    assert (tmp_path / DATABASE_NAME).read_bytes() == before


@pytest.mark.parametrize("operation", ["open", "create"])
@pytest.mark.parametrize("kind", ["symlink", "hardlink", "directory", "fifo"])
@pytest.mark.parametrize("suffix", ["", "-journal", "-wal", "-shm"])
def test_unsafe_main_and_sidecar_rejected_before_connect(tmp_path, operation, kind, suffix, monkeypatch):
    workspace = tmp_path / "Workspace"
    workspace.mkdir()
    with PaperRepository.create(workspace):
        pass
    path = workspace / DATABASE_NAME
    candidate = path.with_name(path.name + suffix)
    if not suffix:
        path.unlink()
    outside = tmp_path / "outside"
    outside.write_bytes(b"must remain untouched")
    if kind == "symlink":
        candidate.symlink_to(outside)
    elif kind == "hardlink":
        os.link(outside, candidate)
    elif kind == "directory":
        candidate.mkdir()
    else:
        os.mkfifo(candidate)

    # A pre-connection rejection must not invoke SQLite, even for recovery.
    def forbidden_connection(*args, **kwargs):
        pytest.fail("SQLite connected before rejecting an unsafe path")

    monkeypatch.setattr(sqlite3, "connect", forbidden_connection)
    with pytest.raises(UnsafePaperDatabase):
        getattr(PaperRepository, operation)(workspace)
    assert outside.read_bytes() == b"must remain untouched"


@pytest.mark.parametrize("operation", ["open", "create"])
def test_parent_symlink_and_traversal_are_rejected(tmp_path, operation):
    workspace = tmp_path / "Workspace"
    workspace.mkdir()
    (tmp_path / "alias").symlink_to(workspace, target_is_directory=True)
    with pytest.raises(UnsafePaperDatabase):
        getattr(PaperRepository, operation)(tmp_path / "alias")
    with pytest.raises(UnsafePaperDatabase):
        getattr(PaperRepository, operation)(workspace / ".." / "Workspace")
    assert list(workspace.iterdir()) == []


def test_creation_refuses_orphan_sidecars_without_consuming_them(tmp_path):
    journal = tmp_path / (DATABASE_NAME + "-journal")
    journal.write_bytes(b"orphaned journal")
    with pytest.raises(PaperDatabaseExists):
        PaperRepository.create(tmp_path)
    assert not (tmp_path / DATABASE_NAME).exists()
    assert journal.read_bytes() == b"orphaned journal"


@pytest.mark.parametrize("relative_path", [
    "/Documents/file.pdf", "../file.pdf", "Documents/../file.pdf", "Documents/./file.pdf",
    "Documents//file.pdf", "Documents/", "Documents", "file.pdf", "C:/Documents/file.pdf",
    "Documents/C:/file.pdf", "Documents\\file.pdf", "Documents/a\x00.pdf", "Documents/a\n.pdf",
])
def test_invalid_body_reference_does_not_write_or_touch_files(tmp_path, relative_path):
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(b"existing PDF")
    with PaperRepository.create(tmp_path) as library:
        paper = seed_paper(library, direct_ids=ExternalIds(pmid="123"), metadata=PaperMetadata(title="Article"))
        token = library.begin_download(paper.token, lifecycle_id=uuid4())
        queued = library.get(paper.id)
        output = dict(temporary="Documents/.isolated.pdf", target=relative_path,
            workspace=(0, 0), documents=(0, 0), staging=(0, 0), disposal=(0, 0))
        with pytest.raises(ValueError, match="managed Documents/ relative path"):
            library.record_download_output(token, output)
        assert library.get(paper.id) == queued
    assert outside.read_bytes() == b"existing PDF"


def test_sql_failure_rolls_back_new_core_identities_and_field_changes(tmp_path):
    path = tmp_path / DATABASE_NAME
    commits = []
    with PaperRepository.create(tmp_path, on_paper_commit=commits.append) as library:
        admission = library.admit_collection(library.workspace_id, lifecycle_id=uuid4(), branches=("api",),
            direct_ids=ExternalIds(pmid="123"), metadata=PaperMetadata(title="Article"))
        paper, token = admission.paper, admission.token
        with sqlite3.connect(path) as injector:
            injector.execute("""CREATE TRIGGER fail_new_metadata BEFORE INSERT ON paper_metadata
                BEGIN SELECT RAISE(ABORT, 'injected insert failure'); END""")
            injector.execute("""CREATE TRIGGER fail_changed_metadata BEFORE UPDATE ON paper_metadata
                BEGIN SELECT RAISE(ABORT, 'injected update failure'); END""")
        with pytest.raises(PaperStorageError, match="injected insert failure"):
            library.admit_collection(library.workspace_id, lifecycle_id=uuid4(), branches=(),
                direct_ids=ExternalIds(wos="WOS:456"), metadata=PaperMetadata(title="Must roll back"))
        with pytest.raises(PaperStorageError, match="injected update failure"):
            library.commit_collection_branch(token, "api", sequence=1,
                delta=MetadataDelta(abstract="Must roll back"), direct_ids=ExternalIds(pmcid="PMC789"))
        assert [event.paper_ids for event in commits] == [{paper.id}]
        assert library.list_papers() == (paper,)
        assert library.match(ExternalIds(wos="WOS:456")) is None
        assert library.match(ExternalIds(pmcid="PMC789")) is None
        with sqlite3.connect(path) as injector:
            injector.execute("DROP TRIGGER fail_new_metadata")
            injector.execute("DROP TRIGGER fail_changed_metadata")
    with PaperRepository.open(tmp_path) as reopened:
        assert reopened.get(paper.id) == paper
        saved = reopened.commit_collection_branch(token, "api", sequence=1,
            delta=MetadataDelta(abstract="After rollback"), outcome="completed")
        assert saved.metadata.abstract == "After rollback"
        assert reopened.finish_collection(token).collection_status == "completed"


def test_commit_failure_does_not_publish_and_next_commit_remains_usable(tmp_path):
    commits = []
    with PaperRepository.create(tmp_path, timeout=0, on_paper_commit=commits.append) as library:
        with sqlite3.connect(tmp_path / DATABASE_NAME, isolation_level=None) as reader:
            reader.execute("BEGIN")
            assert not reader.execute("SELECT paper_id FROM paper_core").fetchall()
            with pytest.raises(PaperDatabaseBusy):
                library.admit_collection(library.workspace_id, lifecycle_id=uuid4(), branches=(),
                    direct_ids=ExternalIds(pmid="123"), metadata=PaperMetadata(title="Commit blocked"))
            assert not commits
            reader.rollback()
        assert library.list_papers() == ()
        paper = library.admit_collection(library.workspace_id, lifecycle_id=uuid4(), branches=(),
            direct_ids=ExternalIds(pmid="123"), metadata=PaperMetadata(title="Committed")).paper
        assert [event.paper_ids for event in commits] == [{paper.id}]


def test_schema_enforces_identity_uniqueness_and_foreign_keys(tmp_path):
    with PaperRepository.create(tmp_path) as library:
        first = seed_paper(library, direct_ids=ExternalIds(pmid="123"), metadata=PaperMetadata(title="First"))
        second = seed_paper(library, direct_ids=ExternalIds(pmid="456"), metadata=PaperMetadata(title="Second"))
        with sqlite3.connect(tmp_path / DATABASE_NAME) as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute("INSERT INTO paper_identities VALUES ('pmid', '123', ?)", (str(second.id),))
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute("INSERT INTO paper_identities VALUES ('pmid', '789', 'missing')")
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute("DELETE FROM paper_core WHERE paper_id = ?", (str(first.id),))
        assert len(library.list_papers()) == 2


def test_busy_wait_is_bounded_and_connection_remains_usable(tmp_path):
    with PaperRepository.create(tmp_path, timeout=0.05) as library:
        with sqlite3.connect(tmp_path / DATABASE_NAME) as blocker:
            blocker.execute("BEGIN IMMEDIATE")
            started = time.monotonic()
            with pytest.raises(PaperDatabaseBusy):
                library.admit_collection(library.workspace_id, lifecycle_id=uuid4(), branches=(),
                    direct_ids=ExternalIds(pmid="123"), metadata=PaperMetadata(title="Wait is bounded"))
            assert time.monotonic() - started < 2
            blocker.rollback()
        assert library.list_papers() == ()
        assert library.admit_collection(library.workspace_id, lifecycle_id=uuid4(), branches=(),
            direct_ids=ExternalIds(pmid="123"), metadata=PaperMetadata(title="After busy")).created
    with pytest.raises(PaperStorageError, match="closed"):
        library.list_papers()
    library.close()
    with PaperRepository.open(tmp_path) as reopened:
        assert len(reopened.list_papers()) == 1


def test_replaced_open_database_is_rejected(tmp_path):
    with PaperRepository.create(tmp_path) as library:
        path = tmp_path / DATABASE_NAME
        path.rename(tmp_path / "original.sqlite")
        path.write_bytes(b"replacement")
        with pytest.raises(UnsafePaperDatabase):
            library.list_papers()
        assert path.read_bytes() == b"replacement"


def test_open_and_reads_do_not_wait_for_another_connection_reserved_write_lock(tmp_path):
    with PaperRepository.create(tmp_path) as library:
        paper = seed_paper(library, direct_ids=ExternalIds(pmid="123"),
            metadata=PaperMetadata(title="Available while writer is reserved"))
    with sqlite3.connect(tmp_path / DATABASE_NAME) as blocker:
        blocker.execute("BEGIN IMMEDIATE")
        with PaperRepository.open(tmp_path, expected_workspace_id=paper.workspace_id, timeout=0) as reader:
            assert reader.get(paper.id) == paper
            with pytest.raises(PaperDatabaseBusy):
                reader.edit_metadata(paper.token, {"notes": "Still a real write"})
        blocker.rollback()


def test_current_open_qualifies_identity_without_write_or_full_database_scans(tmp_path, monkeypatch):
    with PaperRepository.create(tmp_path) as library:
        workspace_id = library.workspace_id
    statements = []
    connect = sqlite3.connect
    def observed_connection(*args, **kwargs):
        connection = connect(*args, **kwargs)
        connection.set_trace_callback(statements.append)
        return connection
    monkeypatch.setattr(sqlite3, "connect", observed_connection)
    with PaperRepository.open(tmp_path, expected_workspace_id=workspace_id) as library:
        assert library.list_papers() == ()
    sql = "\n".join(statements).lower()
    assert "pragma foreign_keys = on" in sql
    assert "pragma application_id" in sql and "pragma user_version" in sql
    assert "begin immediate" not in sql
    assert all(value not in sql for value in ("sqlite_schema", "quick_check", "foreign_key_check"))


@pytest.mark.parametrize('invalid', ['application', 'workspace_uuid', 'missing_workspace'])
def test_current_open_refuses_wrong_application_or_invalid_workspace_identity(tmp_path, invalid):
    with PaperRepository.create(tmp_path):
        pass
    path = tmp_path / DATABASE_NAME
    with sqlite3.connect(path) as connection:
        if invalid == 'application':
            connection.execute('PRAGMA application_id = 0')
        elif invalid == 'workspace_uuid':
            connection.execute("UPDATE library_info SET workspace_id = 'invalid'")
        else:
            connection.execute('DELETE FROM library_info')
    original = path.read_bytes()
    with pytest.raises(PaperDatabaseCorrupt):
        PaperRepository.open(tmp_path)
    assert path.read_bytes() == original


@pytest.mark.parametrize('version', [3, 4])
def test_supported_old_version_still_requires_exact_schema_before_migration(tmp_path, version):
    with PaperRepository.create(tmp_path):
        pass
    path = tmp_path / DATABASE_NAME
    with sqlite3.connect(path) as connection:
        connection.execute('DROP TABLE paper_body_source')
        if version == 3:
            connection.execute('DROP TABLE paper_download')
        connection.execute('DROP TABLE paper_metadata')
        connection.execute(f'PRAGMA user_version = {version}')
    original = path.read_bytes()
    with pytest.raises(PaperDatabaseCorrupt):
        PaperRepository.open(tmp_path)
    assert path.read_bytes() == original


@pytest.mark.parametrize('version', [3, 4, 5])
def test_full_snapshot_scans_each_relation_once_and_matches_point_reads(tmp_path, version):
    from contextlib import closing
    from allfold.persistence.paper_models import OutputOwnership
    from library_helpers import seed_body

    path = tmp_path / DATABASE_NAME
    with PaperRepository.create(tmp_path) as repository:
        assert repository.snapshot() == (0, ())
        first = repository.admit_collection(repository.workspace_id, lifecycle_id=uuid4(),
            branches=('document', 'api'), direct_ids=ExternalIds(pmid='111', doi='10.5555/z'),
            metadata=PaperMetadata(title='保留', journal_issns=('0006-341X',), ordinary_dates=('2026-05',)))
        for name in ('document', 'api'):
            repository.commit_collection_branch(first.token, name, sequence=1, outcome='completed')
        repository.finish_collection(first.token)
        body = seed_body(repository, first.paper.token, 'Documents/copy.pdf', size_bytes=23)
        second = seed_paper(repository, direct_ids=ExternalIds(pmid='222'), metadata=PaperMetadata(title='Clear'))
        repository.clear_metadata(repository.exclude(second.token).token)
        pending = seed_paper(repository, direct_ids=ExternalIds(doi='10.5555/pending'), metadata=PaperMetadata(title='Pending'))
        attempt = repository.begin_download(pending.token, lifecycle_id=uuid4())
        ownership = OutputOwnership(temporary='Documents/.pending.pdf', target='Documents/pending.pdf',
            workspace=(1, 2), documents=(1, 3), staging=(1, 4), disposal=(1, 5), file=(1, 6))
        repository.record_download_output(attempt, ownership)
        revision = repository.revision
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute('UPDATE paper_core SET rowid = 4 WHERE paper_id = ?', (str(body.id),))
        if version < 5:
            connection.execute('DROP TABLE paper_body_source')
        else:
            connection.execute("INSERT INTO paper_body_source VALUES (?, 'P3', 1)", (str(body.id),))
        if version == 3:
            connection.execute('DROP TABLE paper_download')
        connection.execute(f'PRAGMA user_version = {version}')
    before = path.read_bytes()
    with PaperRepository.open(tmp_path, read_only=True) as reader:
        rich, cleared, active = reader.get(body.id), reader.get(second.id), reader.get(pending.id)
        if version >= 4:
            assert active.download.token == attempt and active.download.output == ownership
        else:
            assert active.download is None
        assert rich.body.pdf_source == ('P3' if version == 5 else None)
        assert rich.body.fallback_used == (True if version == 5 else None)
        assert (rich.download is not None) == (version >= 4)
        assert [identity.namespace for identity in rich.identities] == ['doi', 'pmid']
        assert [branch.name for branch in rich.collection.branches] == ['api', 'document']
        assert cleared.metadata is None and cleared.excluded
        assert reader.snapshot_many((rich.id, uuid4(), cleared.id)) == (revision, (rich, cleared))
        statements = []
        reader._database.connection.set_trace_callback(statements.append)
        assert reader.snapshot() == (revision, (cleared, active, rich))
        selects = [sql.lower().split(' from ')[1].split()[0] for sql in statements if sql.startswith('SELECT')]
        tables = {'library_state', 'paper_core', 'paper_metadata', 'paper_body', 'paper_projection',
                  'paper_identities', 'paper_collection', 'paper_collection_branch'}
        if version >= 4:
            tables.add('paper_download')
        if version >= 5:
            tables.add('paper_body_source')
        assert set(selects) == tables and len(selects) == len(tables)
    assert path.read_bytes() == before


def test_malformed_current_metadata_columns_fail_at_the_storage_boundary(tmp_path):
    with PaperRepository.create(tmp_path) as repository:
        paper = seed_paper(repository, direct_ids=ExternalIds(pmid='47'), metadata=PaperMetadata(title='Saved'))
    path = tmp_path / DATABASE_NAME
    with sqlite3.connect(path) as connection:
        connection.execute('ALTER TABLE paper_metadata RENAME COLUMN payload TO missing_payload')
    before = path.read_bytes()
    with PaperRepository.open(tmp_path, read_only=True) as reader:
        with pytest.raises(PaperStorageError, match='no such column'):
            reader.get(paper.id)
        with pytest.raises(PaperStorageError, match='no such column'):
            reader.snapshot()
    assert path.read_bytes() == before


@pytest.mark.parametrize('version, damage, message', [
    (3, 'DELETE FROM paper_projection', 'Paper projection is missing'),
    (3, 'UPDATE paper_collection SET metadata_generation = 12', 'Invalid saved Paper'),
    (4, "UPDATE paper_metadata SET payload = '{}'", 'Invalid saved Paper'),
    (4, "UPDATE paper_download SET lifecycle_id = 'invalid'", 'Invalid saved Paper'),
    (5, "UPDATE paper_download SET output = '{}'", 'Invalid saved Paper'),
    (5, "UPDATE paper_body SET relative_path = '../outside.pdf'", 'Invalid saved Paper'),
])
def test_malformed_records_fail_identically_in_full_point_and_bounded_reads(tmp_path, version, damage, message):
    from library_helpers import seed_body
    with PaperRepository.create(tmp_path) as repository:
        paper = seed_paper(repository, direct_ids=ExternalIds(doi='10.5555/fixture'), metadata=PaperMetadata(title='Saved'))
        seed_body(repository, paper.token, 'Documents/body.pdf')
    path = tmp_path / DATABASE_NAME
    with sqlite3.connect(path) as connection:
        if version < 5:
            connection.execute('DROP TABLE paper_body_source')
        if version == 3:
            connection.execute('DROP TABLE paper_download')
        connection.execute(f'PRAGMA user_version = {version}')
        connection.execute(damage)
    before = path.read_bytes()
    with PaperRepository.open(tmp_path, read_only=True) as reader:
        for read in (reader.snapshot, lambda: reader.get(paper.id), lambda: reader.snapshot_many((paper.id,))):
            with pytest.raises(PaperDatabaseCorrupt, match=message):
                read()
    assert path.read_bytes() == before


def test_full_snapshot_uses_canonical_uuid_lookup_for_malformed_stored_ids(tmp_path):
    from allfold.persistence.paper_repository import PaperNotFoundError
    with PaperRepository.create(tmp_path) as repository:
        paper = seed_paper(repository, direct_ids=ExternalIds(pmid='47'), metadata=PaperMetadata(title='Saved'))
        revision = repository.revision
    path = tmp_path / DATABASE_NAME
    # A second stored spelling of a UUID enumerates the same canonical record.
    with sqlite3.connect(path) as connection:
        connection.execute('INSERT INTO paper_core (paper_id) VALUES (?)', (paper.id.hex,))
    with PaperRepository.open(tmp_path, read_only=True) as reader:
        assert reader.snapshot() == (revision, (paper, paper))
    with sqlite3.connect(path) as connection:
        connection.execute('UPDATE paper_core SET paper_id = ? WHERE paper_id = ?', (uuid4().hex, paper.id.hex))
    with PaperRepository.open(tmp_path, read_only=True) as reader:
        with pytest.raises(PaperNotFoundError):
            reader.snapshot()
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE paper_core SET paper_id = 'bad UUID' WHERE rowid = 2")
    with PaperRepository.open(tmp_path, read_only=True) as reader:
        with pytest.raises(ValueError, match='UUID'):
            reader.snapshot()


def test_full_snapshot_refuses_file_replaced_during_table_scans(tmp_path):
    from shutil import copyfile
    with PaperRepository.create(tmp_path) as repository:
        seed_paper(repository, direct_ids=ExternalIds(pmid='47'), metadata=PaperMetadata(title='Original'))
    path = tmp_path / DATABASE_NAME
    retired = tmp_path / 'original.sqlite'
    original = path.read_bytes()
    with PaperRepository.open(tmp_path, read_only=True) as reader:
        def replace_file(sql):
            if 'FROM paper_metadata' in sql and not retired.exists():
                path.rename(retired)
                copyfile(retired, path)
        reader._database.connection.set_trace_callback(replace_file)
        with pytest.raises(UnsafePaperDatabase, match='replaced during operation'):
            reader.snapshot()
    assert path.read_bytes() == retired.read_bytes() == original
