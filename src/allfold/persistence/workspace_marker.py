"""Identity-bound proof for resetting a dedicated external Workspace."""

from __future__ import annotations

import errno
import os
import stat
from uuid import uuid4

from allfold.persistence.safe_write import ContentChangedError, WorkspaceOperationLock


_MARKER = '.allfold-workspace'


def _marker_contents(directory: os.stat_result, marker: os.stat_result) -> bytes:
    birth = getattr(directory, 'st_birthtime_ns', getattr(directory, 'st_birthtime', '-'))
    return (f'allfold-workspace-v1 {directory.st_dev} {directory.st_ino} {birth} '
            f'{marker.st_dev} {marker.st_ino}\n').encode('ascii')


def workspace_marker_identity(directory: int) -> tuple[int, int] | None:
    """Validate the proof through the already opened Workspace directory."""
    try:
        descriptor = os.open(_MARKER, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    except OSError as error:
        if error.errno in (errno.ENOENT, errno.ELOOP):
            return None
        raise
    try:
        marker = os.fstat(descriptor)
        if (not stat.S_ISREG(marker.st_mode) or marker.st_nlink != 1
                or marker.st_uid != os.getuid() or stat.S_IMODE(marker.st_mode) != 0o600):
            return None
        contents = _marker_contents(os.fstat(directory), marker)
        if marker.st_size != len(contents) or os.read(descriptor, len(contents) + 1) != contents:
            return None
        try:
            current = os.stat(_MARKER, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            return None
        if not os.path.samestat(marker, current):
            return None
        return marker.st_dev, marker.st_ino
    finally:
        os.close(descriptor)


def verify_initializer_files(lock: WorkspaceOperationLock, *created: tuple[int, int]) -> None:
    """Allow only files this initialization created, including its internal lock."""
    lock.verify()
    expected = {lock.lock_identity, *created}
    for name in os.listdir(lock.directory):
        info = os.stat(name, dir_fd=lock.directory, follow_symlinks=False)
        identity = info.st_dev, info.st_ino
        if identity not in expected:
            raise ContentChangedError('Workspace contents changed during initialization')
        expected.remove(identity)
    if expected:
        raise ContentChangedError('Workspace contents changed during initialization')


def mark_empty_workspace(lock: WorkspaceOperationLock) -> None:
    """Publish a single-link proof before creating the database."""
    verify_initializer_files(lock)
    directory = lock.directory
    temporary = f'{_MARKER}-{uuid4().hex}.tmp'
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600,
                         dir_fd=directory)
    with os.fdopen(descriptor, 'wb') as handle:
        marker = os.fstat(handle.fileno())
        identity = marker.st_dev, marker.st_ino
        try:
            handle.write(_marker_contents(os.fstat(directory), marker))
            handle.flush()
            os.fsync(handle.fileno())
            verify_initializer_files(lock, identity)
            current = os.stat(temporary, dir_fd=directory, follow_symlinks=False)
            if not os.path.samestat(marker, current):
                raise ContentChangedError('Workspace marker changed during initialization')
            # Only a complete, synced marker can be published. An interruption
            # between link and unlink leaves a two-link file that Reset refuses.
            os.link(temporary, _MARKER, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
        finally:
            try:
                current = os.stat(temporary, dir_fd=directory, follow_symlinks=False)
                if os.path.samestat(marker, current):
                    os.unlink(temporary, dir_fd=directory)
            except FileNotFoundError:
                pass
        try:
            verify_initializer_files(lock, identity)
            if workspace_marker_identity(directory) != identity:
                raise ContentChangedError('Workspace marker could not be verified')
        except (ContentChangedError, OSError):
            # Keep the original descriptor so a concurrent rename cannot redirect
            # revocation onto a replacement file. An empty marker grants no rights.
            os.ftruncate(handle.fileno(), 0)
            os.fsync(handle.fileno())
            raise
