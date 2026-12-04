"""Explicit initialization and rebuilding of the global managed Repository."""
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
import os
import re
import stat
from uuid import UUID, uuid4

from allfold.application.workspace_paths import WorkspaceLocation, validate_workspace_contents
from allfold.persistence.body_files import _move_exclusive
from allfold.persistence.paper_database import (
    DATABASE_NAME, PaperDatabase, PaperStorageError, UnsafePaperDatabase, require_settled_database,
)
from allfold.persistence.paper_repository import PaperRepository
from allfold.persistence.safe_write import ContentChangedError, _open_directory_nofollow, workspace_operation_lock


def initialize_repository(inputs):
    """Create the database in the accepted empty directory under its storage lock."""
    inputs.verify()
    if inputs.workspace_database is not None:
        raise ContentChangedError("Repository database has already been initialized")
    location = inputs.workspace_location

    def require_empty(directory):
        info = os.fstat(directory)
        opened_location = replace(location, identity=(info.st_dev, info.st_ino))
        if validate_workspace_contents(opened_location) is not None:
            raise ContentChangedError("Repository database appeared after path acceptance")
        return True

    require_absent = location.identity is None
    with workspace_operation_lock(
        location.path, create=True, expected_identity=location.identity,
        require_absent=require_absent, expected_ancestor=location.ancestor if require_absent else None,
        prepare_directory=require_empty,
    ) as lock:
        inputs.verify()
        lock.verify()
        if os.listdir(lock.directory) != [".allfold-operation.lock"]:
            raise ContentChangedError("Repository contents changed during initialization")
        try:
            with PaperRepository.create(location.path, workspace_directory=lock.directory) as repository:
                identity = repository.database_identity
            database = os.stat(DATABASE_NAME, dir_fd=lock.directory, follow_symlinks=False)
            lock.verify()
            if (lock.identity, (database.st_dev, database.st_ino)) != identity:
                raise ContentChangedError("Repository database changed during initialization")
        except (PaperStorageError, ContentChangedError, OSError, ValueError) as error:
            lock.verify()
            inputs.paper_initialization_failed(lock.identity, error)
            raise
        inputs.papers_initialized(identity)
        return identity


@dataclass(frozen=True)
class RepositoryRebuildTarget:
    location: WorkspaceLocation
    repository_id: UUID
    database_stamp: tuple[int, int, int, int]
    documents_identity: tuple[int, int] | None
    originals: tuple[tuple[str, tuple[int, int, int, int]], ...]

    @property
    def database_identity(self):
        return self.location.identity, self.database_stamp[:2]


def _file_stamp(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _database_stamp(directory):
    info = os.stat(DATABASE_NAME, dir_fd=directory, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise UnsafePaperDatabase('Paper database is no longer a single-link regular file')
    return _file_stamp(info)


@contextmanager
def _documents(directory):
    try:
        descriptor = os.open('Documents', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
    except FileNotFoundError:
        yield None
        return
    try:
        info = os.fstat(descriptor)
        if info.st_dev != os.fstat(directory).st_dev:
            raise UnsafePaperDatabase('Managed Documents must stay on the Repository filesystem')
        yield descriptor
    finally:
        os.close(descriptor)


def _documents_identity(directory, descriptor):
    try:
        live = os.stat('Documents', dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        if descriptor is None:
            return None
        raise ContentChangedError('Managed Documents disappeared')
    if descriptor is None or not os.path.samestat(live, os.fstat(descriptor)):
        raise ContentChangedError('Managed Documents changed')
    return live.st_dev, live.st_ino


def _retired_originals(connection, documents):
    """Only AI04 database-associated originals with recorded inode ownership."""
    originals = []
    for material_id, paper_id, kind, path, device, inode in connection.execute(
        'SELECT material_id, paper_id, kind, relative_path, file_device, file_inode '
        'FROM paper_material ORDER BY relative_path'
    ):
        if not all(isinstance(value, str) for value in (material_id, paper_id, kind, path, device, inode)):
            raise UnsafePaperDatabase('Retired original has malformed ownership facts')
        name = path.removeprefix('Documents/')
        stem, dot, extension = name.rpartition('.')
        allowed = {str(UUID(material_id))} if kind == 'supplement' else {str(UUID(material_id)), str(UUID(paper_id))}
        if (path != f'Documents/{name}' or stem not in allowed or not dot
                or not re.fullmatch(r'[a-z0-9]{1,12}', extension) or kind == 'body' and extension != 'pdf'):
            raise UnsafePaperDatabase('Retired original has an unrecognized managed path')
        saved = int(device), int(inode)
        if documents is None:
            continue
        try:
            info = os.stat(name, dir_fd=documents, follow_symlinks=False)
        except FileNotFoundError:
            continue
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or (info.st_dev, info.st_ino) != saved):
            raise UnsafePaperDatabase('Retired original no longer matches its recorded file')
        originals.append((name, _file_stamp(info)))
    return tuple(originals)


def inspect_rebuild_target(location: WorkspaceLocation) -> RepositoryRebuildTarget:
    """Preview a settled, recognized Repository and its proven originals."""
    if location.identity is None:
        raise UnsafePaperDatabase('Repository rebuild requires an existing Allfold database')
    require_settled_database(location.path)
    directory = _open_directory_nofollow(location.path)
    try:
        info = os.fstat(directory)
        if (info.st_dev, info.st_ino) != location.identity:
            raise ContentChangedError('Repository directory changed during rebuild preview')
        before = _database_stamp(directory)
        database_identity = location.identity, before[:2]
        with _documents(directory) as documents, closing(PaperDatabase(
            location.path, create=False, timeout=2, read_only=True, immutable=True,
            expected_identity=database_identity
        )) as database:
            with database.transaction() as connection:
                database.require_retired(connection)
                originals = _retired_originals(connection, documents)
                documents_identity = _documents_identity(directory, documents)
                require_settled_database(location.path)
                if _database_stamp(directory) != before:
                    raise ContentChangedError('Retired database changed during rebuild preview')
            return RepositoryRebuildTarget(location, database.repository_id, before, documents_identity, originals)
    finally:
        os.close(directory)


def _retire_originals(lock, documents, target):
    deleted, warnings = 0, []
    if not target.originals:
        return deleted, warnings
    try:
        stage = '.rebuild-' + uuid4().hex
        lock.verify()
        if _documents_identity(lock.directory, documents) != target.documents_identity:
            raise ContentChangedError('Managed Documents changed')
        os.mkdir(stage, mode=0o700, dir_fd=documents)
        disposal = os.open(stage, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=documents)
        try:
            private = os.fstat(disposal)
            if private.st_uid != os.getuid() or stat.S_IMODE(private.st_mode) != 0o700:
                raise UnsafePaperDatabase('Rebuild disposal directory is not private')
            for name, expected in target.originals:
                try:
                    lock.verify()
                    if _documents_identity(lock.directory, documents) != target.documents_identity:
                        raise ContentChangedError('Managed Documents changed')
                    current = os.stat(name, dir_fd=documents, follow_symlinks=False)
                    if not stat.S_ISREG(current.st_mode) or current.st_nlink != 1 or _file_stamp(current) != expected:
                        raise ContentChangedError('Retired original changed before cleanup')
                    _move_exclusive(name, name, documents, disposal)
                    try:
                        moved = os.stat(name, dir_fd=disposal, follow_symlinks=False)
                        if not stat.S_ISREG(moved.st_mode) or moved.st_nlink != 1 or _file_stamp(moved) != expected:
                            raise ContentChangedError('Retired original changed during cleanup')
                    except BaseException:
                        _move_exclusive(name, name, disposal, documents)
                        raise
                    os.unlink(name, dir_fd=disposal)
                    deleted += 1
                except (OSError, PaperStorageError, ContentChangedError):
                    warnings.append(f'Could not clear retired original {name}.')
            if not os.path.samestat(private, os.stat(stage, dir_fd=documents, follow_symlinks=False)):
                raise ContentChangedError('Rebuild disposal directory changed')
            os.rmdir(stage, dir_fd=documents)
            os.fsync(documents)
        finally:
            os.close(disposal)
    except (OSError, PaperStorageError, ContentChangedError):
        warnings.append('Retired file cleanup did not finish.')
    return deleted, warnings


def rebuild_repository(target: RepositoryRebuildTarget):
    """In one transaction replace the retired schema, then clear proven originals."""
    with workspace_operation_lock(target.location.path, expected_identity=target.location.identity) as lock:
        require_settled_database(lock.path)
        if _database_stamp(lock.directory) != target.database_stamp:
            raise ContentChangedError('Retired database changed since the rebuild preview')
        with _documents(lock.directory) as documents:
            with closing(PaperDatabase(lock.path, create=False, timeout=2,
                                       expected_identity=target.database_identity)) as database:
                def verify(connection):
                    lock.verify()
                    if (database.repository_id != target.repository_id
                            or _database_stamp(lock.directory) != target.database_stamp
                            or _documents_identity(lock.directory, documents) != target.documents_identity
                            or _retired_originals(connection, documents) != target.originals):
                        raise ContentChangedError('Retired Repository changed since the rebuild preview')
                repository_id = database.rebuild_retired(verify)
            deleted, warnings = _retire_originals(lock, documents, target)
        return {'path': target.location.path, 'repository_id': repository_id,
                'deleted_originals': deleted, 'warnings': warnings}
