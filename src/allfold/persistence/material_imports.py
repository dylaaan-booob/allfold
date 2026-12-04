"""Explicit import inputs, pinned regular files and private handoff slots."""
from contextlib import ExitStack
from dataclasses import dataclass
import os
from pathlib import Path
import stat
from uuid import UUID, uuid4

from allfold.persistence.body_files import ManagedBodyFiles, _move_exclusive, identity
from allfold.persistence.paper_database import UnsafePaperDatabase
from allfold.persistence.safe_write import _open_directory_nofollow


@dataclass(frozen=True)
class MaterialHandoff:
    handoff_id: UUID
    path: str


def _private(info):
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise UnsafePaperDatabase('Material handoff directory is not private')


def create_handoff(workspace, paper_id, expected_workspace):
    handoff_id = uuid4()
    with ExitStack() as resources:
        directories = _handoff_dirs(resources, workspace, paper_id, handoff_id, expected_workspace, create=True)
        _require_live(directories)
        return MaterialHandoff(handoff_id, str(directories[-1][0] / 'original'))


def _handoff_dirs(resources, workspace, paper_id, handoff_id, expected_workspace, *, create=False):
    root_path = Path(workspace)
    root = _open_directory_nofollow(root_path)
    resources.callback(os.close, root)
    if identity(os.fstat(root)) != expected_workspace:
        raise UnsafePaperDatabase('Material handoff Repository changed')
    current_path, current = root_path, root
    directories = [(current_path, current)]
    parts = ('Documents', '.imports', str(UUID(str(paper_id))), str(UUID(str(handoff_id))))
    for name in parts:
        current_path = current_path / name
        if create and name == parts[-1]:
            os.mkdir(name, mode=0o700, dir_fd=current)
        current = ManagedBodyFiles._directory(resources, name, current, create=create)
        if name != 'Documents':
            _private(os.fstat(current))
        directories.append((current_path, current))
    return directories


def _require_live(directories):
    """Verify each original child against its pinned parent and live root."""
    root, pinned_root = directories[0]
    try:
        descriptor = _open_directory_nofollow(root)
    except OSError as error:
        raise UnsafePaperDatabase('Material input directory changed') from error
    try:
        if identity(os.fstat(descriptor)) != identity(os.fstat(pinned_root)):
            raise UnsafePaperDatabase('Material input directory changed')
    finally:
        os.close(descriptor)
    for (_, parent), (path, descriptor) in zip(directories, directories[1:]):
        live = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        if not stat.S_ISDIR(live.st_mode) or identity(live) != identity(os.fstat(descriptor)):
            raise UnsafePaperDatabase('Material input directory changed')
        if path.name != 'Documents':
            _private(live)


def _signature(info):
    return (*identity(info), info.st_size, info.st_mtime_ns, info.st_ctime_ns)


class ImportSource:
    def __init__(self, workspace, paper_id, expected_workspace, *, handoff_id=None,
                 selected_path=None, selected_identity=None):
        if (handoff_id is None) == (selected_path is None):
            raise ValueError('Use one explicit local import input')
        self.workspace = workspace
        self.paper_id = paper_id
        self.expected_workspace = expected_workspace
        self.handoff_id = UUID(str(handoff_id)) if handoff_id is not None else None
        self.selected_path = Path(selected_path) if selected_path is not None else None
        if self.selected_path is not None and (not self.selected_path.is_absolute() or '..' in self.selected_path.parts):
            raise ValueError('A canonical local file selection is required')
        self.signature = None
        with self.open() as source:
            self.signature = _signature(os.fstat(source.stream.fileno()))
            if selected_identity is not None and tuple(map(int, selected_identity)) != self.signature[:2]:
                raise UnsafePaperDatabase('Selected import file changed')

    def open(self):
        return _OpenInput(self)


class _OpenInput:
    def __init__(self, source):
        self.source = source
        self.resources = ExitStack()

    def __enter__(self):
        try:
            source = self.source
            if source.handoff_id is not None:
                self.directories = _handoff_dirs(self.resources, source.workspace, source.paper_id,
                    source.handoff_id, source.expected_workspace)
                self.name = 'original'
            else:
                parent_path = source.selected_path.parent
                parent = _open_directory_nofollow(parent_path)
                self.resources.callback(os.close, parent)
                self.directories = [(parent_path, parent)]
                self.name = source.selected_path.name
            self.directory = self.directories[-1][1]
            descriptor = os.open(self.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=self.directory)
            self.stream = self.resources.enter_context(os.fdopen(descriptor, 'rb'))
            self.verify()
            return self
        except BaseException:
            self.resources.close()
            raise

    def __exit__(self, *_):
        self.resources.close()

    def verify(self):
        _require_live(self.directories)
        opened = os.fstat(self.stream.fileno())
        live = os.stat(self.name, dir_fd=self.directory, follow_symlinks=False)
        if not stat.S_ISREG(opened.st_mode) or _signature(live) != _signature(opened):
            raise UnsafePaperDatabase('Import needs a stable regular file')
        if self.source.handoff_id is not None and (opened.st_nlink != 1 or opened.st_uid != os.getuid()
                or stat.S_IMODE(opened.st_mode) != 0o600 or not stat.S_ISREG(live.st_mode)):
            raise UnsafePaperDatabase('Import handoff requires a private, owned copy')
        if self.source.signature is not None and _signature(opened) != self.source.signature:
            raise UnsafePaperDatabase('Original import changed')
        return opened.st_size

    def consume(self):
        """Remove only the verified application handoff copy after settlement."""
        if self.source.handoff_id is None:
            return
        self.verify()
        retired = uuid4().hex + '.consumed'
        _move_exclusive(self.name, retired, self.directory, self.directory)
        try:
            live = os.stat(retired, dir_fd=self.directory, follow_symlinks=False)
            opened = os.fstat(self.stream.fileno())
            if not stat.S_ISREG(live.st_mode) or _signature(live) != _signature(opened):
                raise UnsafePaperDatabase('Import handoff copy was replaced')
        except BaseException:
            _move_exclusive(retired, self.name, self.directory, self.directory)
            raise
        os.unlink(retired, dir_fd=self.directory)
        slot, directory = self.directories[-1]
        _, parent = self.directories[-2]
        _move_exclusive(slot.name, retired, parent, parent)
        try:
            live = os.stat(retired, dir_fd=parent, follow_symlinks=False)
            if not stat.S_ISDIR(live.st_mode) or identity(live) != identity(os.fstat(directory)):
                raise UnsafePaperDatabase('Import handoff directory was replaced')
            os.rmdir(retired, dir_fd=parent)
        except BaseException:
            _move_exclusive(retired, slot.name, parent, parent)
            raise
