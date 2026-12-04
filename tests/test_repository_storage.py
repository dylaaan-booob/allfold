from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from allfold.application import repository_storage
from allfold.application.repository_storage import initialize_repository
from allfold.application.workspace_paths import inspect_workspace_location, validate_workspace_contents
from allfold.config import ConfigurationError
from allfold.persistence.paper_repository import PaperRepository
from allfold.persistence.safe_write import ContentChangedError


@dataclass
class AcceptedInputs:
    workspace_location: object
    workspace_database: tuple | None = None
    error: Exception | None = None

    def verify(self):
        pass

    def papers_initialized(self, identity):
        self.workspace_database = identity

    def paper_initialization_failed(self, _directory_identity, error):
        self.error = error


@pytest.fixture
def location(tmp_path, monkeypatch):
    # Isolate the lock namespace even when testing a proposed wrong path.
    lock_base = tmp_path / "locks"
    lock_base.mkdir()
    monkeypatch.setattr("allfold.persistence.safe_write._WORKSPACE_LOCK_BASE", lock_base)
    config_path = tmp_path / "config.yaml"

    def inspect(path: Path):
        return inspect_workspace_location(
            config_path, path, registry=tmp_path / "registry.sqlite", covers=tmp_path / "covers"
        )

    return inspect


@pytest.mark.parametrize("existing", [False, True])
def test_initializes_only_the_configured_empty_repository(tmp_path, location, existing):
    root = tmp_path / "Research Café"
    if existing:
        root.mkdir()
    inputs = AcceptedInputs(location(root))

    identity = initialize_repository(inputs)

    assert identity == inputs.workspace_database
    with PaperRepository.open(root, expected_database_identity=identity, verify_schema=True) as repository:
        assert repository.list_papers() == ()
    assert {path.name for path in root.iterdir()} == {".allfold-operation.lock", "papers.sqlite"}


def test_initialization_refuses_a_file_added_after_path_acceptance(tmp_path, location):
    root = tmp_path / "repository"
    root.mkdir()
    inputs = AcceptedInputs(location(root))
    personal = root / "research.pdf"
    personal.write_bytes(b"untouched")

    with pytest.raises(ConfigurationError, match="not empty"):
        initialize_repository(inputs)

    assert personal.read_bytes() == b"untouched"
    assert sorted(root.iterdir()) == [personal]
    assert inputs.workspace_database is None


def test_file_arriving_under_the_initialization_lock_is_preserved(tmp_path, location, monkeypatch):
    root = tmp_path / "repository"
    root.mkdir()
    inputs = AcceptedInputs(location(root))
    personal = root / "research.pdf"
    original = repository_storage.workspace_operation_lock

    @contextmanager
    def concurrent_arrival(*args, **kwargs):
        with original(*args, **kwargs) as lock:
            personal.write_bytes(b"untouched")
            yield lock

    monkeypatch.setattr(repository_storage, "workspace_operation_lock", concurrent_arrival)
    with pytest.raises(ContentChangedError, match="contents changed"):
        initialize_repository(inputs)

    assert personal.read_bytes() == b"untouched"
    assert not (root / "papers.sqlite").exists()
    assert inputs.workspace_database is None


def test_initialization_refuses_a_replaced_empty_directory(tmp_path, location):
    root = tmp_path / "repository"
    root.mkdir()
    inputs = AcceptedInputs(location(root))
    original = tmp_path / "original"
    root.rename(original)
    root.mkdir()

    with pytest.raises(ContentChangedError):
        initialize_repository(inputs)

    assert list(root.iterdir()) == list(original.iterdir()) == []
    assert inputs.workspace_database is None


def test_initialization_refuses_a_database_that_appeared_after_acceptance(tmp_path, location):
    root = tmp_path / "repository"
    root.mkdir()
    inputs = AcceptedInputs(location(root))
    with PaperRepository.create(root) as repository:
        existing = repository.database_identity

    with pytest.raises(ContentChangedError):
        initialize_repository(inputs)

    with PaperRepository.open(root, expected_database_identity=existing) as repository:
        assert repository.list_papers() == ()
    assert inputs.workspace_database is None


@pytest.mark.parametrize("protected", [".allfold", "covers", "registry.sqlite", "."])
def test_repository_path_does_not_overlap_managed_application_resources(tmp_path, location, protected):
    with pytest.raises(ConfigurationError, match="dedicated directory"):
        location(tmp_path / protected)


def test_path_qualification_does_not_recover_an_interrupted_sqlite_write(tmp_path, location):
    root = tmp_path / "repository"
    root.mkdir()
    with PaperRepository.create(root) as repository:
        identity = repository.database_identity
    database = root / "papers.sqlite"
    clean = database.read_bytes()
    script = """
import os
import sqlite3
import sys
from uuid import uuid4

connection = sqlite3.connect(sys.argv[1])
connection.execute('PRAGMA cache_size = 4')
connection.execute('PRAGMA cache_spill = ON')
connection.execute('BEGIN IMMEDIATE')
for _ in range(20):
    paper_id = str(uuid4())
    connection.execute('INSERT INTO paper_core (paper_id) VALUES (?)', (paper_id,))
    connection.execute('INSERT INTO paper_metadata (paper_id, payload) VALUES (?, ?)', (paper_id, '{"title":"' + 'x' * 20000 + '"}'))
os._exit(0)
"""
    subprocess.run([sys.executable, "-c", script, str(database)], check=True)
    journal = root / "papers.sqlite-journal"
    dirty, pending = database.read_bytes(), journal.read_bytes()
    assert dirty != clean
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
        with pytest.raises(sqlite3.OperationalError) as raised:
            connection.execute("SELECT count(*) FROM paper_core").fetchone()
        assert raised.value.sqlite_errorcode == sqlite3.SQLITE_READONLY_ROLLBACK

    assert validate_workspace_contents(location(root)) == identity
    assert (database.read_bytes(), journal.read_bytes()) == (dirty, pending)

    with PaperRepository.open(root, expected_database_identity=identity) as repository:
        assert repository.list_papers() == ()
    assert not journal.exists()
