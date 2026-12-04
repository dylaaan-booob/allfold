"""Own and publish one complete set of derived files below its material."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
from secrets import token_hex
import stat
from uuid import UUID

from allfold.persistence.body_files import _move_exclusive, identity
from allfold.persistence.paper_database import UnsafePaperDatabase
from allfold.persistence.paper_models import material_directory, material_suffix
from allfold.persistence.safe_write import _open_directory_nofollow


_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_READ = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
_IMAGE = re.compile(r'p[0-9]{3,}-(?:formula|table|picture)-[0-9]{2,}\.png')
_DOCUMENTS = ('document.md', 'pages.json')


def _task_name(task_id):
    if UUID(task_id).hex != task_id:
        raise ValueError('Invalid document task identity')
    return task_id


def _directory_identity(descriptor):
    info = os.fstat(descriptor)
    if info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise UnsafePaperDatabase('Managed document directory is not private')
    return identity(info)


@contextmanager
def _directory(name, parent):
    fd = os.open(name, _DIRECTORY, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def _regular(name, parent):
    info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
        raise UnsafePaperDatabase('Managed document output is not an exclusive regular file')
    return info


def _files(root, image_names, *, sync=False):
    """Verify exact group contents and record the physical file objects."""
    if set(os.listdir(root)) != {*_DOCUMENTS, 'assets'}:
        raise UnsafePaperDatabase('Document output does not contain the expected files')
    with _directory('assets', root) as assets:
        assets_identity = _directory_identity(assets)
        if set(os.listdir(assets)) != set(image_names):
            raise UnsafePaperDatabase('Document output has missing or unexpected images')
        files = {}
        for parent, names in ((root, _DOCUMENTS), (assets, image_names)):
            for name in names:
                info = _regular(name, parent)
                if name != 'document.md' and info.st_size == 0:
                    raise UnsafePaperDatabase('A required document output is empty')
                if sync:
                    fd = os.open(name, _READ, dir_fd=parent)
                    try:
                        if identity(os.fstat(fd)) != identity(info):
                            raise UnsafePaperDatabase('Document output changed before sync')
                        os.fsync(fd)
                    finally:
                        os.close(fd)
                files[name] = list(identity(info))
        if sync:
            os.fsync(assets)
            os.fsync(root)
    return dict(directory=list(_directory_identity(root)), assets=list(assets_identity), files=files)


def _result_images(result):
    files = set(result['files']) - set(_DOCUMENTS)
    if any(not _IMAGE.fullmatch(name) for name in files):
        raise ValueError('Invalid saved document image name')
    return files


class DocumentFiles:
    """Use pinned directories, exact result names and inode-qualified outputs."""

    def __init__(self, repository, paper_id, material_id):
        self.workspace = repository.workspace
        suffix = material_suffix(paper_id, material_id)
        self.path = self.workspace / material_directory(paper_id, suffix)
        self.workspace_identity = repository.database_identity[0]

    def _verify(self, descriptor):
        workspace = _open_directory_nofollow(self.workspace)
        try:
            if identity(os.fstat(workspace)) != self.workspace_identity:
                raise UnsafePaperDatabase('Repository directory changed')
        finally:
            os.close(workspace)
        current = _open_directory_nofollow(self.path)
        try:
            if _directory_identity(current) != _directory_identity(descriptor):
                raise UnsafePaperDatabase('Material directory changed')
        finally:
            os.close(current)

    @contextmanager
    def _parent(self):
        fd = _open_directory_nofollow(self.path)
        try:
            self._verify(fd)
            yield fd
        finally:
            os.close(fd)

    @contextmanager
    def stage(self, task_id):
        # A stopped app may leave a staging directory before recording a start.
        # The pending task can claim a fresh private directory after rebinding.
        temporary = f'.processing-{_task_name(task_id)}-{token_hex(8)}'
        with self._parent() as parent:
            os.mkdir(temporary, 0o700, dir_fd=parent)
            with _directory(temporary, parent) as target:
                output = _DocumentOutput(self, parent, temporary, target, task_id)
                try:
                    yield output
                finally:
                    if not output.associated:
                        output.discard()

    def locate(self, result):
        name = f'processed-{_task_name(result["task_id"])}'
        with self._parent() as parent, _directory(name, parent) as root:
            self._verify_result(root, result)
            self._verify(parent)
            if identity(os.stat(name, dir_fd=parent, follow_symlinks=False)) != tuple(result['directory']):
                raise UnsafePaperDatabase('Document result directory changed')
            return self.path / name

    @staticmethod
    def _verify_result(root, result):
        if _files(root, _result_images(result)) != {key: result[key] for key in ('directory', 'assets', 'files')}:
            raise UnsafePaperDatabase('Document result objects changed')

    def retire(self, result):
        task_id = _task_name(result['task_id'])
        name = f'processed-{task_id}'
        try:
            with self._parent() as parent, _directory(name, parent) as root:
                self._remove(parent, name, root, saved=result)
        except FileNotFoundError:
            pass

    def _remove(self, parent, name, root, *, saved=None):
        self._verify(parent)
        root_identity = _directory_identity(root)
        if saved is not None and root_identity != tuple(saved['directory']):
            raise UnsafePaperDatabase('Document result being retired was replaced')
        discarded = f'.discard-{name.lstrip(".")}'
        _move_exclusive(name, discarded, parent, parent)
        try:
            current = os.stat(discarded, dir_fd=parent, follow_symlinks=False)
            if identity(current) != root_identity:
                raise UnsafePaperDatabase('Unowned document output cannot be retired')
            self._remove_contents(root, saved)
            os.rmdir(discarded, dir_fd=parent)
            os.fsync(parent)
        except BaseException:
            try:
                _move_exclusive(discarded, name, parent, parent)
            except OSError:
                pass
            raise

    @staticmethod
    def _remove_contents(root, saved):
        # Unlink only recognized task outputs. A saved result additionally
        # requires the original inode of each leaf, even if some are missing.
        def own_files(parent, names, allowed):
            for name in names:
                if not allowed(name) or saved is not None and name not in saved['files']:
                    raise UnsafePaperDatabase('Unexpected document output was preserved')
                info = _regular(name, parent)
                if saved is not None and identity(info) != tuple(saved['files'][name]):
                    raise UnsafePaperDatabase('Unowned document output was preserved')

        names = set(os.listdir(root))
        leaves = names - {'assets'}
        own_files(root, leaves, lambda name: name in _DOCUMENTS or saved is None and name == 'receipt.json')
        if 'assets' in names:
            with _directory('assets', root) as assets:
                if saved is not None and _directory_identity(assets) != tuple(saved['assets']):
                    raise UnsafePaperDatabase('Unowned document assets were preserved')
                images = os.listdir(assets)
                own_files(assets, images, _IMAGE.fullmatch)
                for name in images:
                    os.unlink(name, dir_fd=assets)
            os.rmdir('assets', dir_fd=root)
        for name in leaves:
            os.unlink(name, dir_fd=root)


class _DocumentOutput:
    def __init__(self, files, parent, name, descriptor, task_id):
        self.files, self.parent, self.name, self.descriptor = files, parent, name, descriptor
        self.task_id = task_id
        self.associated = False
        self.result = None

    def receipt(self):
        expected = _regular('receipt.json', self.descriptor)
        fd = os.open('receipt.json', _READ, dir_fd=self.descriptor)
        with os.fdopen(fd, 'rb') as receipt:
            if identity(os.fstat(receipt.fileno())) != identity(expected):
                raise UnsafePaperDatabase('Document conversion receipt changed')
            return json.load(receipt)

    def publish(self, images):
        if not isinstance(images, list) or any(not isinstance(name, str) or not _IMAGE.fullmatch(name)
                                               for name in images) or len(set(images)) != len(images):
            raise ValueError('Invalid converted image names')
        _regular('receipt.json', self.descriptor)
        os.unlink('receipt.json', dir_fd=self.descriptor)
        result = dict(task_id=self.task_id, **_files(self.descriptor, images, sync=True))
        self.files._verify(self.parent)
        target = f'processed-{self.task_id}'
        if identity(os.stat(self.name, dir_fd=self.parent, follow_symlinks=False)) != tuple(result['directory']):
            raise UnsafePaperDatabase('Staged document directory changed')
        _move_exclusive(self.name, target, self.parent, self.parent)
        self.name, self.result = target, result
        os.fsync(self.parent)
        self.files.locate(result)
        return result

    def discard(self):
        self.files._remove(self.parent, self.name, self.descriptor, saved=self.result)
