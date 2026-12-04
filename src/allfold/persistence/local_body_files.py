"""Current material file authority, independent of historical download output."""
from contextlib import ExitStack
import os
from pathlib import Path
import stat

from allfold.persistence.body_files import identity
from allfold.persistence.paper_database import PaperStorageError, UnsafePaperDatabase
from allfold.persistence.safe_write import _open_directory_nofollow


class CurrentBodyFile:
    def __init__(self, workspace, material, *, expected_workspace):
        self.workspace = Path(workspace).absolute()
        if '..' in self.workspace.parts:
            raise UnsafePaperDatabase('Canonical Workspace required')
        self.relative_path = material.reference.relative_path
        self.parts = self.relative_path.split('/')
        self.expected_workspace = expected_workspace
        self.expected_file = material.file_identity
        self._stack = ExitStack()
        self.directories = []
        self.missing_name = None
        self.file = None
        self.descriptor = None

    def __enter__(self):
        try:
            self.root = _open_directory_nofollow(self.workspace)
            self._stack.callback(os.close, self.root)
            if identity(os.fstat(self.root)) != self.expected_workspace:
                raise UnsafePaperDatabase('Workspace directory changed')
            parent = self.root
            for name in self.parts[:-1]:
                try:
                    descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
                except FileNotFoundError:
                    self.missing_name = name
                    break
                self._stack.callback(os.close, descriptor)
                self.directories.append((name, parent, descriptor))
                parent = descriptor
            self.parent = parent
            if self.missing_name is None:
                try:
                    descriptor = os.open(self.parts[-1], os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=parent)
                except FileNotFoundError:
                    self.missing_name = self.parts[-1]
                else:
                    self._stack.callback(os.close, descriptor)
                    info = os.fstat(descriptor)
                    self._regular(info)
                    self.file = identity(info)
                    self.descriptor = descriptor
            self.verify()
            return self
        except BaseException:
            self._stack.close()
            raise

    def __exit__(self, *_):
        try:
            self._stack.close()
        finally:
            self.descriptor = None

    @staticmethod
    def _regular(info):
        if not stat.S_ISREG(info.st_mode):
            raise UnsafePaperDatabase('Body must remain a regular file')

    def _live(self):
        current = _open_directory_nofollow(self.workspace)
        try:
            if identity(os.fstat(current)) != self.expected_workspace:
                raise UnsafePaperDatabase('Workspace directory changed')
        finally:
            os.close(current)
        for name, parent, descriptor in self.directories:
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if not stat.S_ISDIR(info.st_mode) or identity(info) != identity(os.fstat(descriptor)):
                raise UnsafePaperDatabase('Body directory changed')

    def verify(self):
        """Return False only for confirmed absence in the original live parents."""
        self._live()
        if self.missing_name is not None:
            try:
                os.stat(self.missing_name, dir_fd=self.parent, follow_symlinks=False)
            except FileNotFoundError:
                self._live()
                return False
            raise UnsafePaperDatabase('Missing body location changed')
        try:
            info = os.stat(self.parts[-1], dir_fd=self.parent, follow_symlinks=False)
        except FileNotFoundError:
            self._live()
            return False
        self._regular(info)
        if identity(info) != self.file or self.file != self.expected_file:
            raise UnsafePaperDatabase('Managed file changed')
        self._live()
        return True

    def payload(self):
        if not self.verify():
            raise FileNotFoundError('Body is absent')
        return dict(relative_path=self.relative_path, workspace=self.expected_workspace,
            directories=[identity(os.fstat(descriptor)) for _, _, descriptor in self.directories], file=self.file)


def material_available(workspace, material, *, expected_workspace):
    """Read availability without altering the association or returning a pathname."""
    if not material.available:
        return False
    try:
        with CurrentBodyFile(workspace, material, expected_workspace=expected_workspace) as file:
            return file.verify()
    except (OSError, PaperStorageError):
        return None
