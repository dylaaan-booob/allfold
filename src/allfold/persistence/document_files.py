"""Own and publish one complete set of derived files below its material."""

from contextlib import contextmanager
import json
import logging
import os
from pathlib import Path
import re
from secrets import token_hex
import stat
from tempfile import TemporaryFile
from uuid import UUID

from allfold.persistence.body_files import _move_exclusive, identity
from allfold.persistence.paper_database import UnsafePaperDatabase
from allfold.persistence.paper_models import DocumentOutputOwnership, material_directory, material_suffix
from allfold.persistence.safe_write import _open_directory_nofollow


_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_READ = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
_IMAGE = re.compile(r'p[0-9]{3,}-(?:formula|table|picture)-[0-9]{2,}\.png')
_DOCUMENTS = ('document.md', 'pages.json')
_LOG = logging.getLogger(__name__)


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


@contextmanager
def _displaced(parent, name, expected, *, disposal=None):
    """Remove only the verified inode after displacing it without clobbering."""
    discarded = f'.discard-{name.lstrip(".")}'
    target = parent if disposal is None else disposal
    _move_exclusive(name, discarded, parent, target)
    try:
        current = os.stat(discarded, dir_fd=target, follow_symlinks=False)
        if identity(current) != tuple(expected):
            raise UnsafePaperDatabase('Unowned document output was preserved')
        yield discarded
    except BaseException:
        try:
            _move_exclusive(discarded, name, target, parent)
        except OSError:
            pass
        raise


@contextmanager
def _disposal(parent):
    name = f'.disposal-{token_hex(8)}'
    os.mkdir(name, mode=0o700, dir_fd=parent)
    with _directory(name, parent) as disposal:
        expected = _directory_identity(disposal)
        try:
            yield disposal
        finally:
            if not os.listdir(disposal) and identity(os.stat(name, dir_fd=parent, follow_symlinks=False)) == expected:
                os.rmdir(name, dir_fd=parent)


def _files(root, image_names, *, sync=False, expected=None):
    """Verify exact group contents and record the physical file objects."""
    directory = list(_directory_identity(root))
    if expected is not None and directory != expected['directory']:
        raise UnsafePaperDatabase('Document result directory changed')
    if set(os.listdir(root)) - {*_DOCUMENTS, 'assets'}:
        raise UnsafePaperDatabase('Document output has unexpected entries')
    with _directory('assets', root) as assets:
        assets_identity = list(_directory_identity(assets))
        if expected is not None and assets_identity != expected['assets']:
            raise UnsafePaperDatabase('Document result assets directory changed')
        if set(os.listdir(assets)) - set(image_names):
            raise UnsafePaperDatabase('Document output has unexpected images')
        files = {}
        for parent, names in ((root, _DOCUMENTS), (assets, image_names)):
            for name in names:
                info = _regular(name, parent)
                if name != 'document.md' and info.st_size == 0:
                    raise UnsafePaperDatabase('A required document output is empty')
                fd = os.open(name, _READ, dir_fd=parent)
                try:
                    if identity(os.fstat(fd)) != identity(info):
                        raise UnsafePaperDatabase('Document output changed while opening it')
                    if sync:
                        os.fsync(fd)
                finally:
                    os.close(fd)
                files[name] = list(identity(info))
        if sync:
            os.fsync(assets)
            os.fsync(root)
    return dict(directory=directory, assets=assets_identity, files=files)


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
            with _directory(temporary, parent) as target, TemporaryFile() as receipt:
                output = _DocumentOutput(self, parent, temporary, target, task_id, receipt)
                try:
                    yield output
                finally:
                    if not output.associated:
                        try:
                            output.discard()
                        except (OSError, UnsafePaperDatabase, ValueError):
                            _LOG.warning('An unconfirmed document output was retained in staging')

    def locate(self, result):
        name = f'processed-{_task_name(result["task_id"])}'
        with self._parent() as parent, _directory(name, parent) as root:
            self._verify_result(root, result)
            self._verify(parent)
            if identity(os.stat(name, dir_fd=parent, follow_symlinks=False)) != tuple(result['directory']):
                raise UnsafePaperDatabase('Document result directory changed')
            return self.path / name

    def checked_location(self, result):
        try:
            return True, self.locate(result)
        except FileNotFoundError:
            return False, None
        except (OSError, UnsafePaperDatabase, ValueError):
            return None, None

    @staticmethod
    def _verify_result(root, result):
        if _files(root, _result_images(result), expected=result)['files'] != result['files']:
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
        with _disposal(parent) as disposal, _displaced(parent, name, root_identity, disposal=disposal) as discarded:
            self._remove_contents(root, saved)
            os.rmdir(discarded, dir_fd=disposal)
        os.fsync(parent)

    @staticmethod
    def _remove_contents(root, saved):
        owners = saved['files'] if saved is not None else {}

        def own_files(parent, names, allowed):
            for name in names:
                if not allowed(name) or name not in owners:
                    raise UnsafePaperDatabase('Unexpected document output was preserved')
                if identity(_regular(name, parent)) != tuple(owners[name]):
                    raise UnsafePaperDatabase('Unowned document output was preserved')

        def unlink_files(parent, names):
            for name in names:
                with _displaced(parent, name, owners[name]) as discarded:
                    _regular(discarded, parent)
                    os.unlink(discarded, dir_fd=parent)

        names = set(os.listdir(root))
        leaves = names - {'assets'}
        own_files(root, leaves, lambda name: name in _DOCUMENTS)
        if 'assets' in names:
            with _directory('assets', root) as assets:
                if saved is None or saved.get('assets') is None or _directory_identity(assets) != tuple(saved['assets']):
                    raise UnsafePaperDatabase('Unowned document assets were preserved')
                images = os.listdir(assets)
                own_files(assets, images, _IMAGE.fullmatch)
                with _displaced(root, 'assets', saved['assets']) as discarded:
                    unlink_files(assets, images)
                    os.rmdir(discarded, dir_fd=root)
        unlink_files(root, leaves)


class _DocumentOutput:
    def __init__(self, files, parent, name, descriptor, task_id, receipt):
        self.files, self.parent, self.name, self.descriptor = files, parent, name, descriptor
        self.task_id = task_id
        self.associated = False
        self.result = None
        self.ownership = None
        self._receipt_file = receipt

    @property
    def receipt_descriptor(self):
        return self._receipt_file.fileno()

    def receipt(self):
        self._receipt_file.seek(0)
        result = json.load(self._receipt_file)
        # A partial receipt can authorize disposal of specific child-created
        # inodes, even when the result is ineligible for publication.
        raw_ownership = result.get('ownership') if isinstance(result, dict) else None
        ownership = DocumentOutputOwnership.model_validate(raw_ownership).model_dump(mode='json')
        self.ownership = dict(ownership, directory=list(_directory_identity(self.descriptor)))
        return result

    def publish(self, images):
        if not isinstance(images, list) or any(not isinstance(name, str) or not _IMAGE.fullmatch(name)
                                               for name in images) or len(set(images)) != len(images):
            raise ValueError('Invalid converted image names')
        result = dict(task_id=self.task_id, **_files(self.descriptor, images, sync=True))
        if result['files'] != self.ownership['files'] or result['assets'] != self.ownership['assets']:
            raise UnsafePaperDatabase('Conversion output does not match the child-owned files')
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
        if self.ownership is None:
            try:
                self.receipt()
            except ValueError:
                pass
        self.files._remove(self.parent, self.name, self.descriptor, saved=self.result or self.ownership)
