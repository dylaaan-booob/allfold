"""Explicit initialization of the global managed Repository root."""
from dataclasses import replace
import os

from allfold.application.workspace_paths import validate_workspace_contents
from allfold.persistence.paper_database import DATABASE_NAME, PaperStorageError
from allfold.persistence.paper_repository import PaperRepository
from allfold.persistence.safe_write import ContentChangedError, workspace_operation_lock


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
