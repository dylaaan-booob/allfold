"""Small reusable filesystem primitives for exact text replacement."""

from __future__ import annotations

import errno
import hashlib
import os
import stat
import tempfile
from collections.abc import Callable, Iterable
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from unicodedata import normalize
from uuid import uuid4


_WORKSPACE_LOCK_BASE = Path('/tmp')
WorkspaceAncestor = tuple[tuple[int, int], tuple[str, ...]]


class ContentChangedError(RuntimeError):
    """The target no longer matches the contents previously read by the caller."""


class WorkspaceBusyError(ContentChangedError):
    """Another cooperative operation currently owns the Workspace."""


class CompareReadError(RuntimeError):
    """The target could not be reread before a compare-and-replace operation."""


class TextWriteCommittedError(OSError):
    """The target was written, but subsequent sync or cleanup failed."""

    def __init__(self, message: str, *, file_identity: tuple[int, int] | None = None):
        super().__init__(message)
        self.file_identity = file_identity


def _open_directory_nofollow(path: Path, *, create: bool = False) -> int:
    """Open each path component without traversing a directory symlink."""
    descriptor = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for name in path.parts[1:]:
            if create:
                try:
                    os.mkdir(name, dir_fd=descriptor)
                except FileExistsError:
                    pass
            child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def workspace_lock_key(path: Path) -> str:
    """Group potentially equivalent spellings for exclusion, even while absent."""
    absolute = path.absolute()
    if '..' in absolute.parts:
        raise ValueError('Workspace path cannot contain parent traversal')
    # Case-sensitive volumes may have distinct directories sharing a lock. The
    # key is only for exclusion; the opened object's identity still owns data.
    spelling = '/' + '/'.join(absolute.parts[1:])
    return normalize('NFD', normalize('NFD', spelling).casefold())


def workspace_lock_root() -> Path:
    return _WORKSPACE_LOCK_BASE.resolve() / f'allfold-locks-{os.getuid()}'


@dataclass(frozen=True)
class _WorkspacePathScope:
    directories: tuple[tuple[int, int], ...]
    missing: tuple[str, ...]

    @property
    def ancestor(self) -> tuple[int, int]:
        return self.directories[-1]

    @property
    def identity(self) -> tuple[int, int] | None:
        return None if self.missing else self.ancestor

    @property
    def namespace(self) -> tuple[int, int]:
        if self.missing or len(self.directories) == 1:
            return self.ancestor
        return self.directories[-2]


def _workspace_path_scope(path: Path) -> _WorkspacePathScope:
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(path.anchor, flags)
    names = path.parts[1:]
    directories = []
    try:
        info = os.fstat(directory)
        directories.append((info.st_dev, info.st_ino))
        for index, name in enumerate(names):
            try:
                child = os.open(name, flags, dir_fd=directory)
            except FileNotFoundError:
                missing = names[index:]
                break
            os.close(directory)
            directory = child
            info = os.fstat(directory)
            directories.append((info.st_dev, info.st_ino))
        else:
            missing = ()
        return _WorkspacePathScope(tuple(directories), missing)
    finally:
        os.close(directory)


@dataclass(frozen=True)
class _WorkspacePathOwnership:
    files: tuple[tuple[Path, tuple[int, int]], ...]
    scopes: dict[Path, _WorkspacePathScope]

    def verify(self) -> None:
        for path, identity in self.files:
            target = path.lstat()
            if not stat.S_ISREG(target.st_mode) or (target.st_dev, target.st_ino) != identity:
                raise ContentChangedError('Workspace path lock changed')


@contextmanager
def _hold_workspace_lock(directory: int, name: str, *, exclusive: bool):
    import fcntl

    flags = os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        descriptor = os.open(name, flags | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
    except FileExistsError:
        descriptor = os.open(name, flags, dir_fd=directory)
    try:
        target = os.fstat(descriptor)
        if (not stat.S_ISREG(target.st_mode) or target.st_nlink != 1 or target.st_size != 0
                or target.st_uid != os.getuid()):
            raise CompareReadError('Workspace path lock is not a safe empty regular file')
        try:
            mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
            fcntl.flock(descriptor, mode | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise WorkspaceBusyError('Workspace operation is already active') from error
        if not os.path.samestat(target, os.stat(name, dir_fd=directory, follow_symlinks=False)):
            raise ContentChangedError('Workspace path lock changed')
        yield target.st_dev, target.st_ino
    finally:
        os.close(descriptor)


@contextmanager
def _workspace_path_locks(paths: Iterable[Path], *, namespace_change: bool = False, may_create: bool = False):
    name_keys = {path.absolute(): workspace_lock_key(path) for path in paths}
    scopes = {path: _workspace_path_scope(path) for path in name_keys}
    namespaces = {identity for scope in scopes.values() for identity in scope.directories}
    exclusive_namespaces = {scope.namespace for scope in scopes.values()
                            if namespace_change or (may_create and scope.missing)}
    root = workspace_lock_root()
    try:
        root.mkdir(mode=0o700)
    except FileExistsError:
        pass
    with ExitStack() as stack:
        directory = _open_directory_nofollow(root)
        stack.callback(os.close, directory)
        info = os.fstat(directory)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise CompareReadError('Workspace lock directory is not private')
        # Filesystem collation can equate names with different Unicode keys.
        # A physical lock covers existing aliases. Ordinary operations share
        # ancestor guards. Creation/detachment exclusively owns the nearest
        # parent, so another spelling also contends while the name is absent.
        files = []
        for namespace in sorted(namespaces):
            device, inode = namespace
            name = f'namespace-{device}-{inode}.lock'
            identity = stack.enter_context(_hold_workspace_lock(directory, name, exclusive=namespace in exclusive_namespaces))
            files.append((root / name, identity))
        names = {hashlib.sha256(os.fsencode(key)).hexdigest() + '.lock' for key in name_keys.values()}
        names.update(f'workspace-{device}-{inode}.lock' for device, inode in
                     (scope.ancestor for scope in scopes.values() if not scope.missing))
        for name in sorted(names):
            identity = stack.enter_context(_hold_workspace_lock(directory, name, exclusive=True))
            files.append((root / name, identity))
        ownership = _WorkspacePathOwnership(tuple(files), scopes)
        ownership.verify()
        if any(_workspace_path_scope(path) != scope for path, scope in scopes.items()):
            raise ContentChangedError('Workspace path changed while acquiring its lock')
        yield ownership


def workspace_path_lock(path: Path, *, namespace_change: bool = False):
    """Exclude operations on a Workspace name and physical directory."""
    return _workspace_path_locks((path,), namespace_change=namespace_change)


def workspace_path_locks(paths: Iterable[Path]):
    """Own every participating name and directory once during a configuration change."""
    return _workspace_path_locks(paths)


@dataclass(frozen=True)
class WorkspaceOperationLock:
    """Live cooperative exclusion, with no persisted workflow state."""

    path: Path
    directory: int
    identity: tuple[int, int]
    lock_identity: tuple[int, int]
    path_lock: _WorkspacePathOwnership | None = None


    def verify(self) -> None:
        try:
            if self.path_lock is not None:
                self.path_lock.verify()
            current = _open_directory_nofollow(self.path)
        except OSError as error:
            raise ContentChangedError("Workspace operation location changed") from error
        try:
            directory = os.fstat(current)
            lock = os.stat(".allfold-operation.lock", dir_fd=current, follow_symlinks=False)
            if ((directory.st_dev, directory.st_ino) != self.identity
                    or not stat.S_ISREG(lock.st_mode) or lock.st_nlink != 1 or lock.st_size != 0
                    or (lock.st_dev, lock.st_ino) != self.lock_identity):
                raise ContentChangedError("Workspace operation lock location changed")
        except OSError as error:
            raise ContentChangedError("Workspace operation lock location changed") from error
        finally:
            os.close(current)


@contextmanager
def workspace_operation_lock(path: Path, *, create: bool = False,
                             expected_identity: tuple[int, int] | None = None,
                             expected_lock_identity: tuple[int, int] | None = None,
                             require_absent: bool = False,
                             expected_ancestor: WorkspaceAncestor | None = None,
                             prepare_directory: Callable[[int], bool] | None = None):
    """Own external exclusion. A true preparation result requires a new internal lock."""
    if require_absent and (not create or expected_identity is not None):
        raise ValueError('An absent Workspace must be explicitly created')
    if expected_ancestor is not None and not require_absent:
        raise ValueError('An expected ancestor applies only when creating an absent Workspace')
    path = path.absolute()
    with _workspace_path_locks((path,), namespace_change=require_absent,
                              may_create=create and expected_identity is None) as ownership:
        scope = ownership.scopes[path]
        if require_absent and scope.identity is not None:
            raise ContentChangedError('Workspace directory appeared after selection')
        bound_identity = expected_identity if expected_identity is not None else scope.identity
        if scope.identity is None and (not create or bound_identity is not None):
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), path)
        if bound_identity is None:
            expected_ancestor = expected_ancestor or (scope.ancestor, scope.missing)
        with _workspace_directory_lock(path, expected_identity=bound_identity,
                                       expected_lock_identity=expected_lock_identity,
                                       expected_ancestor=expected_ancestor,
                                       prepare_directory=prepare_directory) as lock:
            bound = WorkspaceOperationLock(lock.path, lock.directory, lock.identity,
                                           lock.lock_identity, ownership)
            bound.verify()
            yield bound


def _create_workspace_directory(path: Path, expected_ancestor: WorkspaceAncestor) -> int:
    identity, names = expected_ancestor
    if not names or len(names) >= len(path.parts) or path.parts[-len(names):] != names:
        raise ValueError('Workspace path does not match the expected missing names')
    directory = _open_directory_nofollow(path.parents[len(names) - 1])
    try:
        opened = os.fstat(directory)
        if (opened.st_dev, opened.st_ino) != identity:
            raise ContentChangedError('Workspace parent directory changed after selection')
        for name in names:
            try:
                os.mkdir(name, dir_fd=directory)
            except FileExistsError as error:
                raise ContentChangedError('Workspace directory appeared after selection') from error
            created = os.stat(name, dir_fd=directory, follow_symlinks=False)
            child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = child
            if not os.path.samestat(created, os.fstat(directory)):
                raise ContentChangedError('New Workspace directory changed')
        return directory
    except BaseException:
        os.close(directory)
        raise


@contextmanager
def _workspace_directory_lock(path: Path, *, expected_identity: tuple[int, int] | None = None,
                              expected_lock_identity: tuple[int, int] | None = None,
                              expected_ancestor: WorkspaceAncestor | None = None,
                              prepare_directory: Callable[[int], bool] | None = None):
    """Retain the existing internal identity fence for Paper/import operations.

    Explicit Reset may delete this marker under the external path lock. Ordinary
    writers still reject marker replacement; platforms without flock fail closed.
    """
    import fcntl

    directory: int | None = None
    descriptor: int | None = None
    try:
        directory = (_open_directory_nofollow(path) if expected_ancestor is None
                     else _create_workspace_directory(path, expected_ancestor))
        parent = os.fstat(directory)
        if expected_identity is not None and (parent.st_dev, parent.st_ino) != expected_identity:
            raise ContentChangedError("Original Workspace directory changed")
        require_new_lock = False
        if prepare_directory is not None:
            current = _open_directory_nofollow(path)
            try:
                if not os.path.samestat(parent, os.fstat(current)):
                    raise ContentChangedError('Workspace directory changed before initialization')
                require_new_lock = prepare_directory(directory)
            finally:
                os.close(current)
        flags = os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
        # Exclusive creation avoids macOS concurrent O_CREAT/O_NOFOLLOW opens
        # returning ENOENT for an inode that the other process just created.
        if expected_lock_identity is not None:
            descriptor = os.open(".allfold-operation.lock", flags, dir_fd=directory)
        else:
            try:
                descriptor = os.open(
                    ".allfold-operation.lock", flags | os.O_CREAT | os.O_EXCL,
                    0o600, dir_fd=directory,
                )
            except FileExistsError as error:
                if require_new_lock:
                    raise ContentChangedError('Workspace contents changed during initialization') from error
                descriptor = os.open(".allfold-operation.lock", flags, dir_fd=directory)
        target = os.fstat(descriptor)
        if not stat.S_ISREG(target.st_mode) or target.st_nlink != 1 or target.st_size != 0:
            raise CompareReadError("Workspace operation lock is not a safe empty regular file")
        if expected_lock_identity is not None and (target.st_dev, target.st_ino) != expected_lock_identity:
            raise ContentChangedError("Original Workspace operation lock changed")
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise WorkspaceBusyError("Workspace operation is already active") from error
        parent = os.fstat(directory)
        lock = WorkspaceOperationLock(path, directory, (parent.st_dev, parent.st_ino), (target.st_dev, target.st_ino))
        lock.verify()
        yield lock
    finally:
        # Closing releases flock even after an exception or process exit. Keep
        # the empty inode for future users; it contains no attempt/queue data.
        if descriptor is not None:
            os.close(descriptor)
        if directory is not None:
            os.close(directory)


def read_text_exact(path: Path) -> str:
    """Read UTF-8 without newline or Unicode normalization."""

    return path.read_bytes().decode("utf-8")


@dataclass(frozen=True)
class WorkspaceTextDirectory:
    """Writes stay on the opened directory even if its path is substituted."""

    lock: WorkspaceOperationLock
    directory: int
    identity: tuple[int, int]
    name: str | None = None

    @property
    def path(self) -> Path:
        return self.lock.path if self.name is None else self.lock.path / self.name

    def verify(self) -> None:
        self.lock.verify()
        if self.name is not None:
            current = os.stat(self.name, dir_fd=self.lock.directory, follow_symlinks=False)
            if not stat.S_ISDIR(current.st_mode) or (current.st_dev, current.st_ino) != self.identity:
                raise ContentChangedError("Workspace child directory identity changed")

    def create(self, name: str, contents: str) -> None:
        self.verify()
        _create_text_in_directory(self.directory, name, contents, verify=self.verify)

    def replace(self, name: str, contents: str, *, expected_contents: str) -> None:
        self.verify()
        target = os.stat(name, dir_fd=self.directory, follow_symlinks=False)
        replace_regular_text_at_identity(
            self.path / name, contents, expected_contents=expected_contents,
            expected_file_identity=(target.st_dev, target.st_ino),
            expected_directory_identity=self.identity,
            expected_workspace_identity=self.lock.identity,
            operation_lock=self.lock,
        )


@contextmanager
def workspace_text_directory(lock: WorkspaceOperationLock, name: str, *, create: bool = True):
    lock.verify()
    if create:
        try:
            os.mkdir(name, dir_fd=lock.directory)
        except FileExistsError:
            pass
    directory = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=lock.directory)
    try:
        target = os.fstat(directory)
        bound = WorkspaceTextDirectory(lock, directory, (target.st_dev, target.st_ino), name)
        bound.verify()
        yield bound
    finally:
        os.close(directory)


def _create_text_in_directory(directory: int, name: str, contents: str, *, verify: Callable[[], None],
                              validate_private_stage: Callable[[int], object] | None = None) -> None:
    temporary = f".{name}.{uuid4().hex}.tmp"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o600, dir_fd=directory)
    committed = False
    try:
        with os.fdopen(descriptor, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            if validate_private_stage is not None:
                validate_private_stage(handle.fileno())
            handle.write(contents.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        verify()
        os.link(temporary, name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
        committed = True
        os.unlink(temporary, dir_fd=directory)
        temporary = None
        os.fsync(directory)
    except OSError as error:
        if committed:
            raise TextWriteCommittedError(str(error)) from error
        raise
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary, dir_fd=directory)
            except OSError as error:
                if committed:
                    raise TextWriteCommittedError(str(error)) from error
                raise


def create_private_text_at_identity(path: Path, contents: str, *, expected_directory_identity: tuple[int, int],
                                    validate_private_stage: Callable[[int], object]) -> None:
    """Create a complete owner-only file in the verified parent without replacing anything."""
    def verify_directory(descriptor):
        parent = os.fstat(descriptor)
        if (parent.st_dev, parent.st_ino) != expected_directory_identity:
            raise ContentChangedError("original parent directory changed")

    def verify():
        current = _open_directory_nofollow(path.parent)
        try:
            verify_directory(current)
        finally:
            os.close(current)

    directory = _open_directory_nofollow(path.parent)
    try:
        verify_directory(directory)
        _create_text_in_directory(directory, path.name, contents, verify=verify,
                                  validate_private_stage=validate_private_stage)
    finally:
        os.close(directory)


def create_text_exclusive(path: Path, contents: str) -> None:
    """Create complete UTF-8 text without replacing a concurrently created path."""

    created = False
    try:
        with path.open("x", encoding="utf-8", newline="") as handle:
            created = True
            handle.write(contents)
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        if created:
            try:
                path.unlink()
            except OSError:
                pass
        raise


def atomic_create_text(path: Path, contents: str) -> None:
    """Atomically create complete UTF-8 text without replacing an existing path."""

    temporary: Path | None = None
    descriptor: int | None = None
    try:
        descriptor, temporary_name = tempfile.mkstemp(
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
        )
        temporary = Path(temporary_name)
        handle = os.fdopen(descriptor, "w", encoding="utf-8", newline="")
        descriptor = None
        with handle:
            handle.write(contents)
            handle.flush()
            os.fsync(handle.fileno())

        # 先完成同目录临时文件，再用硬链接建立目标，避免首次创建时暴露半写文件。
        # 目标已存在时 link 会失败，因此不会覆盖并发创建的用户对象。
        os.link(temporary, path)
        temporary.unlink()
        temporary = None
    except Exception:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        raise


def atomic_replace_text(path: Path, contents: str) -> None:
    """Replace a path with complete UTF-8 text using a same-directory temp file."""

    temporary: Path | None = None
    descriptor: int | None = None
    try:
        mode = stat.S_IMODE(path.stat().st_mode)

        descriptor, temporary_name = tempfile.mkstemp(
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
        )
        temporary = Path(temporary_name)
        handle = os.fdopen(descriptor, "w", encoding="utf-8", newline="")
        descriptor = None
        with handle:
            handle.write(contents)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
        temporary = None
    except Exception:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        raise


def replace_text_if_unchanged(
    path: Path,
    contents: str,
    *,
    expected_contents: str,
) -> None:
    """Replace only when the target still exactly matches a prior UTF-8 read."""

    try:
        current = read_text_exact(path)
    except (OSError, UnicodeError) as error:
        raise CompareReadError(str(error)) from error
    if current != expected_contents:
        raise ContentChangedError("target changed after it was read")
    atomic_replace_text(path, contents)


def replace_regular_text_if_unchanged(
    path: Path,
    contents: str,
    *,
    expected_contents: str,
) -> None:
    """Compare a regular target without following a substituted symlink.

    This retains the existing compare/replace model, not an OS-level CAS.
    """

    nofollow = getattr(os, "O_NOFOLLOW", None)
    if nofollow is None:
        raise CompareReadError("No-follow file comparison is unavailable on this platform")
    descriptor: int | None = None
    try:
        # Nonblocking open lets fstat reject a FIFO without waiting for a writer.
        descriptor = os.open(path, os.O_RDONLY | nofollow | os.O_NONBLOCK)
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode):
            raise ContentChangedError("target is no longer a regular file")
        with os.fdopen(descriptor, "rb") as handle:
            descriptor = None
            current = handle.read().decode("utf-8")
            located = path.lstat()
            if (
                not stat.S_ISREG(located.st_mode)
                or (located.st_dev, located.st_ino) != (opened.st_dev, opened.st_ino)
            ):
                raise ContentChangedError("target location changed during comparison")
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENOENT, errno.ENOTDIR):
            raise ContentChangedError("target location changed before comparison") from error
        raise CompareReadError("Cannot read the regular target for comparison") from error
    except UnicodeError as error:
        raise CompareReadError("Cannot decode the regular target for comparison") from error
    finally:
        if descriptor is not None:
            os.close(descriptor)
    if current != expected_contents:
        raise ContentChangedError("target changed after it was read")
    atomic_replace_text(path, contents)


def replace_regular_text_at_identity(
    path: Path,
    contents: str,
    *,
    expected_contents: str,
    expected_directory_identity: tuple[int, int],
    expected_file_identity: tuple[int, int],
    expected_workspace_identity: tuple[int, int] | None = None,
    operation_lock: WorkspaceOperationLock | None = None,
    validate_before_replace: Callable[[], None] | None = None,
    validate_private_stage: Callable[[int], object] | None = None,
) -> None:
    """Compare/write bound to the original directory and regular-file objects.

    When a workspace identity is supplied, the Papers directory is opened
    relative to that verified workspace object as an additional causality
    boundary. This retains the compare/replace model, not an OS-level
    transactional CAS. A private stage validator checks an owner-only
    replacement before it receives content.
    """
    workspace: int | None = None
    directory: int | None = None
    descriptor: int | None = None
    temporary: str | None = None
    try:
        try:
            if expected_workspace_identity is None:
                directory = os.open(
                    path.parent,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                )
            else:
                workspace = (os.dup(operation_lock.directory) if operation_lock is not None else os.open(
                    path.parent.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                ))
                opened_workspace = os.fstat(workspace)
                if (
                    opened_workspace.st_dev,
                    opened_workspace.st_ino,
                ) != expected_workspace_identity:
                    raise ContentChangedError(
                        "original workspace identity changed"
                    )
                directory = os.open(
                    path.parent.name,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                    dir_fd=workspace,
                )
            parent = os.fstat(directory)
            if (parent.st_dev, parent.st_ino) != expected_directory_identity:
                raise ContentChangedError("original directory identity changed")
            descriptor = os.open(
                path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory,
            )
            target = os.fstat(descriptor)
            if (not stat.S_ISREG(target.st_mode)
                    or (target.st_dev, target.st_ino) != expected_file_identity):
                raise ContentChangedError("original regular file identity changed")
            with os.fdopen(descriptor, "rb") as handle:
                descriptor = None
                current = handle.read()
        except OSError as error:
            if error.errno in (errno.ELOOP, errno.ENOENT, errno.ENOTDIR):
                raise ContentChangedError("original location changed before comparison") from error
            raise CompareReadError("Cannot read the original target for comparison") from error
        if current != expected_contents.encode("utf-8"):
            raise ContentChangedError("original target contents changed")

        def check_location() -> None:
            if operation_lock is not None:
                operation_lock.verify()
            try:
                if expected_workspace_identity is not None:
                    current_workspace = path.parent.parent.lstat()
                    if (
                        not stat.S_ISDIR(current_workspace.st_mode)
                        or (
                            current_workspace.st_dev,
                            current_workspace.st_ino,
                        )
                        != expected_workspace_identity
                    ):
                        raise ContentChangedError(
                            "original workspace identity changed"
                        )
                parent = path.parent.lstat()
                target = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
            except OSError as error:
                if error.errno in (errno.ELOOP, errno.ENOENT, errno.ENOTDIR):
                    raise ContentChangedError("original location disappeared") from error
                raise CompareReadError("Cannot verify the original location") from error
            if (not stat.S_ISDIR(parent.st_mode)
                    or (parent.st_dev, parent.st_ino) != expected_directory_identity
                    or not stat.S_ISREG(target.st_mode)
                    or (target.st_dev, target.st_ino) != expected_file_identity):
                raise ContentChangedError("original location changed during comparison")
            # An editor can modify the same inode while the temporary file is
            # prepared. Recheck bytes as well as location at the final boundary.
            current_descriptor = os.open(
                path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory,
            )
            with os.fdopen(current_descriptor, "rb") as current_handle:
                current_stat = os.fstat(current_handle.fileno())
                if (not stat.S_ISREG(current_stat.st_mode)
                        or (current_stat.st_dev, current_stat.st_ino) != expected_file_identity
                        or current_handle.read() != expected_contents.encode("utf-8")):
                    raise ContentChangedError("original target changed during preparation")

        check_location()
        # Create and replace relative to the same directory; never traverse the
        # parent path again for temporary creation, replacement, or cleanup.
        name = f".{path.name}.{uuid4().hex}.tmp"
        descriptor = os.open(
            name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory,
        )
        temporary = name
        with os.fdopen(descriptor, "wb") as handle:
            descriptor = None
            if validate_private_stage is not None:
                os.fchmod(handle.fileno(), 0o600)
                validate_private_stage(handle.fileno())
            handle.write(contents.encode("utf-8"))
            handle.flush()
            if validate_private_stage is None:
                os.fchmod(handle.fileno(), stat.S_IMODE(target.st_mode))
            os.fsync(handle.fileno())
            replacement_stat = os.fstat(handle.fileno())
            replacement_identity = (replacement_stat.st_dev, replacement_stat.st_ino)
        if validate_before_replace is not None:
            validate_before_replace()
        check_location()
        os.replace(temporary, path.name, src_dir_fd=directory, dst_dir_fd=directory)
        temporary = None
        try:
            os.fsync(directory)
        except OSError as error:
            raise TextWriteCommittedError(str(error), file_identity=replacement_identity) from error
    finally:
        if descriptor is not None:
            os.close(descriptor)
        if temporary is not None:
            try:
                os.unlink(temporary, dir_fd=directory)
            except OSError:
                pass
        if directory is not None:
            os.close(directory)
        if workspace is not None:
            os.close(workspace)


def source_file_identity(path: Path) -> tuple[tuple[int, int], tuple[int, int]]:
    """Snapshot a regular file and its real parent for compare-before-write operations."""
    parent = path.parent.lstat()
    file = path.lstat()
    if not stat.S_ISDIR(parent.st_mode) or not stat.S_ISREG(file.st_mode):
        raise ContentChangedError("source is not a regular file in a real directory")
    return (parent.st_dev, parent.st_ino), (file.st_dev, file.st_ino)
