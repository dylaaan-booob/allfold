"""Bind a Run's short write phase without holding a lock during retrieval."""
from __future__ import annotations

import os
import time
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from threading import Event
from uuid import UUID

from allfold.persistence.paper_repository import InvalidPaperState, PaperRepository, PaperDatabaseMissing
from allfold.persistence.paper_database import DATABASE_NAME
from allfold.persistence.run_qualification import RunQualification

from allfold.config import LoadedConfig, load_config
from allfold.application.browser_services import BrowserServiceSnapshot
from allfold.application.workspace_paths import inspect_workspace_location, validate_workspace_contents
from allfold.integrations.openalex_credentials import read_credential
from allfold.persistence.safe_write import (
    ContentChangedError, TextWriteCommittedError, WorkspaceBusyError, WorkspaceOperationLock,
    workspace_operation_lock,
)
from allfold.persistence.workspace_marker import mark_empty_workspace, workspace_marker_identity


@dataclass
class RunWorkspaceSnapshot:
    config_path: Path
    config: LoadedConfig
    wos_access: BrowserServiceSnapshot | None
    workspace_identity: tuple[int, int]
    database_identity: tuple[int, int]
    workspace_id: UUID
    initial_papers: dict[UUID, RunQualification]
    lock_identity: tuple[int, int]
    _workspace_fd: int
    _database_fd: int
    inputs: object = field(default=None, repr=False)
    _credentials: dict = field(default_factory=dict, repr=False)
    _closed: bool = False

    def credential(self, provider):
        return self.inputs.credential(provider) if self.inputs is not None else self._credentials.get(provider)

    def require_active(self, cancel_event: Event | None = None) -> None:
        if self._closed or cancel_event is not None and cancel_event.is_set():
            raise ContentChangedError("Run cancelled or closed")
        if self.inputs is not None:
            try:
                self.inputs.verify(browser=self.wos_access is not None)
            except InvalidPaperState as error:
                if cancel_event is not None:
                    cancel_event.set()
                raise ContentChangedError("Run authority was revoked") from error

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            try:
                os.close(self._database_fd)
            finally:
                os.close(self._workspace_fd)

    def __enter__(self) -> RunWorkspaceSnapshot:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


def capture_run_workspace(
    config_path: Path, loaded_config: LoadedConfig | None = None, *, create: bool = True, inputs=None,
) -> RunWorkspaceSnapshot:
    """Only a new explicit Run may initialize its Workspace.

    Open directory descriptors retain inode identities after Reset, without
    retaining flock exclusion. No checkpoint or new persistent state is added.
    """
    path = config_path.resolve()
    credentials = {}
    if inputs is None:
        config = loaded_config or load_config(path)
        location = inspect_workspace_location(path, config.output_dir, registry=config.journal_registry,
                                              covers=config.cover_assets_dir)
        wos_access = BrowserServiceSnapshot.read(path, config=config) if 'wos' in config.enabled_providers else None
        credentials = {provider: read_credential(path, provider=provider)[0] for provider in ('pubmed', 'openalex')}
    else:
        inputs.verify()
        config = inputs.config
        location = inputs.workspace_location
        wos_access = inputs.browser if 'wos' in config.enabled_providers else None
    database_identity = None
    marker_identity = None

    def prepare(directory: int) -> None:
        nonlocal database_identity, marker_identity
        info = os.fstat(directory)
        database_identity = validate_workspace_contents(replace(location, identity=(info.st_dev, info.st_ino)))
        if inputs is not None and database_identity != inputs.workspace_database:
            raise ContentChangedError('Paper database changed after accepting the Workspace')
        if database_identity is None:
            if not create:
                raise PaperDatabaseMissing('Paper database is missing; creation must be explicit')
            if location.external:
                marker_identity = mark_empty_workspace(directory)

    require_absent = create and location.identity is None
    with workspace_operation_lock(location.path, create=create, expected_identity=location.identity,
                                  require_absent=require_absent,
                                  expected_ancestor=location.ancestor if require_absent else None,
                                  prepare_directory=prepare) as lock:
        initialized = database_identity is None
        if initialized:
            _verify_initialization_contents(lock, marker_identity)
            repository = PaperRepository.create(location.path, workspace_directory=lock.directory)
        else:
            repository = PaperRepository.open(location.path, expected_database_identity=database_identity, verify_schema=True)
        with repository:
            if initialized and inputs is not None:
                inputs.papers_initialized(repository.database_identity)
            initial_papers = repository.run_qualifications()
            workspace_id = repository.workspace_id
            expected_database = repository.database_identity[1]
        workspace_fd = os.dup(lock.directory)
        database_fd = None
        try:
            database_fd = os.open(DATABASE_NAME, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=lock.directory)
            info = os.fstat(database_fd)
            if (info.st_dev, info.st_ino) != expected_database:
                raise ContentChangedError('Paper database changed during Run initialization')
            lock.verify()
        except BaseException:
            if database_fd is not None:
                os.close(database_fd)
            os.close(workspace_fd)
            raise
        return RunWorkspaceSnapshot(path, config, wos_access, lock.identity,
            (info.st_dev, info.st_ino), workspace_id, initial_papers,
            lock.lock_identity, workspace_fd, database_fd, inputs, credentials)


def _verify_initialization_contents(lock: WorkspaceOperationLock, marker_identity: tuple[int, int] | None) -> None:
    lock.verify()
    expected = {lock.lock_identity}
    if marker_identity is not None:
        if workspace_marker_identity(lock.directory) != marker_identity:
            raise ContentChangedError('Workspace marker changed during initialization')
        expected.add(marker_identity)
    for name in os.listdir(lock.directory):
        info = os.stat(name, dir_fd=lock.directory, follow_symlinks=False)
        identity = info.st_dev, info.st_ino
        if identity not in expected:
            raise ContentChangedError('Workspace contents changed during initialization')
        expected.remove(identity)
    if expected:
        raise ContentChangedError('Workspace contents changed during initialization')


def _verify_snapshot(snapshot: RunWorkspaceSnapshot, lock: WorkspaceOperationLock) -> None:
    if snapshot._closed:
        raise ContentChangedError("Run Workspace snapshot is closed")
    lock.verify()
    if lock.identity != snapshot.workspace_identity or lock.lock_identity != snapshot.lock_identity:
        raise ContentChangedError("Run Workspace was reset or replaced")
    # Verify rather than create: a missing/replaced database cannot revive the Run.
    descriptor = os.open(DATABASE_NAME, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=lock.directory)
    try:
        info = os.fstat(descriptor)
        if (info.st_dev, info.st_ino) != snapshot.database_identity:
            raise ContentChangedError("Run Paper database was replaced")
    finally:
        os.close(descriptor)
    with PaperRepository.open(snapshot.config.output_dir, expected_workspace_id=snapshot.workspace_id,
                              expected_database_identity=(snapshot.workspace_identity, snapshot.database_identity)):
        pass


@contextmanager
def commit_run_workspace(snapshot: RunWorkspaceSnapshot, *, cancel_event: Event | None = None):
    """Recheck identity and create atomically within one short cooperative lock."""
    snapshot.require_active(cancel_event)
    try:
        with ExitStack() as stack:
            deadline = time.monotonic() + 5
            signal = cancel_event or Event()
            while True:
                snapshot.require_active(signal)
                try:
                    lock = stack.enter_context(workspace_operation_lock(
                        snapshot.config.output_dir, create=False,
                        expected_identity=snapshot.workspace_identity,
                        expected_lock_identity=snapshot.lock_identity,
                    ))
                    break
                except WorkspaceBusyError:
                    if time.monotonic() >= deadline:
                        raise
                    signal.wait(0.02)
            _verify_snapshot(snapshot, lock)
            snapshot.require_active(cancel_event)
            yield lock
    except TextWriteCommittedError:
        # A body write has already committed; retain its positive-write result.
        raise
    except OSError as error:
        raise ContentChangedError("Run Workspace or database location changed") from error
