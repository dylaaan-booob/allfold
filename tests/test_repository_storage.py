from dataclasses import dataclass
from pathlib import Path

import pytest

from allfold.application.repository_storage import initialize_repository
from allfold.application.workspace_paths import inspect_workspace_location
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
