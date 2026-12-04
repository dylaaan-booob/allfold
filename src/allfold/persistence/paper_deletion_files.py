"""Ownership of a complete Paper's Documents directory during disposal."""
from contextlib import ExitStack
from dataclasses import dataclass
import os
from pathlib import Path
import stat
from uuid import UUID

from allfold.persistence.body_files import _move_exclusive, identity
from allfold.persistence.paper_database import UnsafePaperDatabase
from allfold.persistence.safe_write import _open_directory_nofollow


_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_DISPOSAL = '.paper-deletion'


def _entry(name, parent):
    try:
        return os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _require_directory(name, parent, descriptor):
    current = _entry(name, parent)
    if current is None or not stat.S_ISDIR(current.st_mode) or not os.path.samestat(current, os.fstat(descriptor)):
        raise UnsafePaperDatabase('The managed Paper directory changed')
    return current


def _open_child(stack, name, parent, *, create=False, private=False):
    if create:
        try:
            os.mkdir(name, mode=0o700, dir_fd=parent)
        except FileExistsError:
            pass
    try:
        descriptor = os.open(name, _DIRECTORY, dir_fd=parent)
    except FileNotFoundError:
        if not create:
            return None
        raise
    stack.callback(os.close, descriptor)
    info = _require_directory(name, parent, descriptor)
    if info.st_dev != os.fstat(parent).st_dev:
        raise UnsafePaperDatabase('Managed files cross a filesystem boundary')
    if private and (info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700):
        raise UnsafePaperDatabase('The Paper disposal directory is unsafe')
    return descriptor


def _walk(directory, *, remove=False):
    size = 0
    for name in os.listdir(directory):
        entry = _entry(name, directory)
        if entry is None:
            continue
        if stat.S_ISDIR(entry.st_mode):
            with ExitStack() as stack:
                child = _open_child(stack, name, directory)
                if child is None:
                    continue
                if not os.path.samestat(entry, os.fstat(child)):
                    raise UnsafePaperDatabase('Paper directory contents changed')
                size += _walk(child, remove=remove)
                if remove:
                    _require_directory(name, directory, child)
                    os.rmdir(name, dir_fd=directory)
        elif remove:
            # Unlink non-directories by name. Symlinks never lead traversal.
            os.unlink(name, dir_fd=directory)
        elif stat.S_ISREG(entry.st_mode):
            size += entry.st_size
    return size


@dataclass(frozen=True)
class PaperDirectory:
    documents: tuple[int, int] | None = None
    paper: tuple[int, int] | None = None
    staged: tuple[tuple[int, int], ...] | None = None


@dataclass
class _DirectoryHandles:
    documents: int
    paper: int | None
    disposal: int | None
    slot: int | None
    staged_name: str | None = None
    staged: int | None = None

    @property
    def proof(self):
        return PaperDirectory(
            identity(os.fstat(self.documents)),
            identity(os.fstat(self.paper)) if self.paper is not None else None,
            tuple(identity(os.fstat(fd)) for fd in (self.disposal, self.slot, self.staged))
            if self.staged is not None else None,
        )


class ManagedPaperDeletionFiles:
    def __init__(self, workspace: Path, expected_root):
        self.workspace = workspace
        self.expected_root = expected_root

    def _root(self, stack):
        root = _open_directory_nofollow(self.workspace)
        stack.callback(os.close, root)
        if identity(os.fstat(root)) != self.expected_root:
            raise UnsafePaperDatabase('Repository directory was replaced')
        return root

    def _targets(self, stack, documents, name):
        paper = _open_child(stack, name, documents)
        disposal = _open_child(stack, _DISPOSAL, documents, private=True)
        slot = _open_child(stack, name, disposal, private=True) if disposal is not None else None
        staged = os.listdir(slot) if slot is not None else ()
        if not staged:
            return _DirectoryHandles(documents, paper, disposal, slot)
        if len(staged) != 1:
            raise UnsafePaperDatabase('Conflicting directories for this Paper')
        staged_name, = staged
        pending = _open_child(stack, staged_name, slot)
        if pending is None or staged_name != self._stage_name(name, pending):
            raise UnsafePaperDatabase('The staged Paper directory changed')
        return _DirectoryHandles(documents, paper, disposal, slot, staged_name, pending)

    @staticmethod
    def _stage_name(name, descriptor):
        device, inode = identity(os.fstat(descriptor))
        return f'{name}.{device}-{inode}'

    def estimate(self, paper_id: UUID):
        with ExitStack() as stack:
            root = self._root(stack)
            documents = _open_child(stack, 'Documents', root)
            if documents is None:
                return PaperDirectory(), 0
            targets = self._targets(stack, documents, str(paper_id))
            size = sum(_walk(fd) for fd in (targets.paper, targets.staged) if fd is not None)
            return targets.proof, size

    def _verify_location(self, root, name, target):
        with ExitStack() as stack:
            self._root(stack)
        _require_directory('Documents', root, target.documents)
        _require_directory(_DISPOSAL, target.documents, target.disposal)
        _require_directory(name, target.disposal, target.slot)

    @staticmethod
    def _verify_public(name, target, public):
        if public is not None:
            _require_directory(name, target.documents, public)
        elif _entry(name, target.documents) is not None:
            raise UnsafePaperDatabase('The Paper directory changed. Review deletion again.')

    def dispose(self, paper_id: UUID, expected: PaperDirectory, *, trash=None):
        name = str(paper_id)
        with ExitStack() as stack:
            root = self._root(stack)
            documents = _open_child(stack, 'Documents', root)
            if expected.documents != (identity(os.fstat(documents)) if documents is not None else None):
                raise UnsafePaperDatabase('The Documents directory changed. Review deletion again.')
            if documents is None:
                return
            target = self._targets(stack, documents, name)
            observed = target.proof
            if ((observed.paper is not None and observed.paper != expected.paper)
                    or (observed.staged is not None and observed.staged != expected.staged)):
                raise UnsafePaperDatabase('The Paper directory changed. Review deletion again.')
            if target.paper is None and target.staged is None:
                return
            if target.disposal is None:
                target.disposal = _open_child(stack, _DISPOSAL, target.documents, create=True, private=True)
            if target.slot is None:
                target.slot = _open_child(stack, name, target.disposal, create=True, private=True)
            try:
                if target.staged is not None:
                    self._dispose_directory(paper_id, root, name, target, target.staged, target.staged_name, trash)
                if target.paper is not None:
                    self._dispose_directory(paper_id, root, name, target, target.paper, None, trash)
            finally:
                try:
                    self._verify_location(root, name, target)
                    os.rmdir(name, dir_fd=target.disposal)
                except (OSError, UnsafePaperDatabase):
                    pass

    def _dispose_directory(self, paper_id, root, name, target, directory, staged_name, trash):
        self._verify_location(root, name, target)
        self._verify_public(name, target, target.paper)
        entries = [staged_name] if staged_name is not None else []
        if os.listdir(target.slot) != entries:
            raise UnsafePaperDatabase('The staged Paper directory changed')

        move_from_public = staged_name is None
        public_to_preserve = target.paper if not move_from_public else None
        stage = self._stage_name(name, directory) if move_from_public else staged_name
        moved_without_proof = False
        try:
            if move_from_public:
                _require_directory(name, target.documents, directory)
                _move_exclusive(name, stage, target.documents, target.slot)
                moved_without_proof = True
            _require_directory(stage, target.slot, directory)
            moved_without_proof = False
            self._verify_location(root, name, target)
            self._verify_public(name, target, public_to_preserve)
            if trash is None:
                _walk(directory, remove=True)
                _require_directory(stage, target.slot, directory)
                os.rmdir(stage, dir_fd=target.slot)
            else:
                trash(paper_id, self.workspace, tuple(
                    tuple(map(str, identity(os.fstat(fd))))
                    for fd in (root, target.documents, target.disposal, target.slot, directory)))
            self._verify_location(root, name, target)
            self._verify_public(name, target, public_to_preserve)
            if os.listdir(target.slot):
                raise UnsafePaperDatabase('The Paper directory disposal could not be confirmed')
        finally:
            # Restore the directory when the normal path is free. Otherwise the
            # inode-qualified private path is still available for another preview.
            try:
                self._verify_location(root, name, target)
                if _entry(stage, target.slot) is not None:
                    # Undo our own rename even if the public entry changed during it.
                    if not moved_without_proof:
                        _require_directory(stage, target.slot, directory)
                    _move_exclusive(stage, name, target.slot, target.documents)
            except (OSError, UnsafePaperDatabase):
                pass
