"""Attempt-owned original files and no-clobber managed publication.

Python pins directory descriptors for creation/publication/removal. Main may open
only the exclusively created inode in the recorded capability; no truncation or
write is allowed until its descriptor and directory identities match.
"""
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import os
import re
import ctypes
import sys
from pathlib import Path
import stat
from uuid import uuid4

from allfold.persistence.paper_models import OutputOwnership, owns_original_path
from allfold.persistence.paper_database import UnsafePaperDatabase
from allfold.persistence.safe_write import _open_directory_nofollow


def identity(info):
    return info.st_dev, info.st_ino


def _move_exclusive(source, destination, source_directory, destination_directory):
    """Atomic no-clobber rename into the service-private disposal directory.

    POSIX rename can overwrite a concurrent destination. macOS's supported
    renameatx_np (Linux renameat2 for development) supplies the required primitive;
    no helper executable or third-party package is involved.
    """
    library = ctypes.CDLL(None, use_errno=True)
    symbol, flag = ('renameatx_np', 4) if sys.platform == 'darwin' else ('renameat2', 1)
    function = getattr(library, symbol, None)
    if function is None:
        raise OSError('No atomic no-clobber rename support')
    function.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    function.restype = ctypes.c_int
    if function(source_directory, os.fsencode(source), destination_directory, os.fsencode(destination), flag) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


PDF_SIGNATURE = b'%PDF-'


@dataclass(frozen=True)
class _OutputDirectories:
    documents: int
    staging: int
    disposal: int
    paper: int
    material: int


class ManagedBodyFiles:
    def __init__(self, workspace, token, *, expected_workspace=None):
        self.workspace = Path(workspace).absolute()
        self.paper, self.suffix = str(token.paper_id), token.target_key
        self.relative_target = token.relative_path
        self.target = self.relative_target.rsplit('/', 1)[1]
        self.stem = f'{self.paper}.{token.attempt}.{token.task_id}'
        if token.attempt < 1 or '..' in self.workspace.parts:
            raise ValueError('Canonical Workspace and positive attempt required')
        self.expected_workspace = expected_workspace
        self._stack = ExitStack()
        self._candidate_directories = ExitStack()
        self.cleanup_errors = []

    def __enter__(self):
        try:
            # Pin every component from /, never resolve through a symlink.
            descriptor = self._directory(self._stack, '/', None)
            for component in self.workspace.parts[1:]:
                descriptor = self._directory(self._stack, component, descriptor)
            self.root = descriptor
            if self.expected_workspace is not None and identity(os.fstat(self.root)) != self.expected_workspace:
                raise UnsafePaperDatabase('Captured Workspace directory changed')
            self._stack.callback(self.release_candidate_directories)
            return self
        except BaseException:
            self._stack.close()
            raise

    def __exit__(self, *_):
        self._stack.close()

    def release_candidate_directories(self):
        """Release only the settled candidate's pins, keeping the Workspace pinned."""
        self._candidate_directories.close()

    @staticmethod
    def _directory(owner, name, parent, *, create=False):
        if create:
            try:
                os.mkdir(name, mode=0o700, dir_fd=parent)
            except FileExistsError:
                pass
            else:
                os.fsync(parent)
        descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        owner.callback(os.close, descriptor)
        return descriptor

    def _final_directories(self, owner, proof=None):
        documents = self._directory(owner, 'Documents', self.root, create=proof is None)
        paper = self._directory(owner, self.paper, documents, create=proof is None)
        material = self._directory(owner, self.suffix, paper, create=proof is None)
        if proof is not None and (identity(os.fstat(self.root)) != proof.workspace
                or identity(os.fstat(documents)) != proof.documents or identity(os.fstat(paper)) != proof.paper_directory
                or identity(os.fstat(material)) != proof.material_directory):
            raise UnsafePaperDatabase('Published original directory changed')
        self._live_final(documents, paper, material)
        return documents, paper, material

    def _directories(self, proof=None):
        owner = self._candidate_directories
        documents, paper, material = self._final_directories(owner, proof)
        staging = self._directory(owner, '.downloads', documents, create=proof is None)
        disposal = self._directory(owner, '.cleanup', staging, create=proof is None)
        private = os.fstat(disposal)
        if private.st_uid != os.getuid() or stat.S_IMODE(private.st_mode) != 0o700:
            raise UnsafePaperDatabase('Disposal directory must remain private')
        if proof is not None and (identity(os.fstat(staging)) != proof.staging
                or identity(os.fstat(disposal)) != proof.disposal):
            raise UnsafePaperDatabase('Managed output directories changed')
        directories = _OutputDirectories(documents, staging, disposal, paper, material)
        self._live(directories)
        return directories

    @staticmethod
    def _require_directory(name, parent, descriptor):
        info = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if not stat.S_ISDIR(info.st_mode) or identity(info) != identity(os.fstat(descriptor)):
            raise UnsafePaperDatabase('Managed directory changed')

    def _live_final(self, documents, paper, material):
        current = _open_directory_nofollow(self.workspace)
        try:
            if identity(os.fstat(current)) != identity(os.fstat(self.root)):
                raise UnsafePaperDatabase('Workspace directory changed')
        finally:
            os.close(current)
        self._require_directory('Documents', self.root, documents)
        self._require_directory(self.paper, documents, paper)
        self._require_directory(self.suffix, paper, material)

    def _live(self, directories):
        self._live_final(directories.documents, directories.paper, directories.material)
        self._require_directory('.downloads', directories.documents, directories.staging)
        self._require_directory('.cleanup', directories.staging, directories.disposal)

    def _temporary_name(self, proof):
        temporary = f'{self.stem}.part'
        if proof.native_directory is not None:
            match = re.fullmatch(r'Documents/\.downloads/(' + re.escape(self.stem)
                + r'\.[a-f0-9]{32}\.native/body\.part)', proof.temporary)
            if match is None:
                raise UnsafePaperDatabase('Native output does not belong to this Paper/attempt')
            temporary = match[1]
        if proof.temporary != f'Documents/.downloads/{temporary}' or proof.target != self.relative_target:
            raise UnsafePaperDatabase('Output does not belong to this Paper/attempt')
        return temporary

    def _proof(self, directories, name, **ownership):
        return OutputOwnership(temporary=f'Documents/.downloads/{name}', target=self.relative_target,
            workspace=identity(os.fstat(self.root)), documents=identity(os.fstat(directories.documents)),
            paper_directory=identity(os.fstat(directories.paper)), material_directory=identity(os.fstat(directories.material)),
            staging=identity(os.fstat(directories.staging)), disposal=identity(os.fstat(directories.disposal)), **ownership)

    def _require_absent_target(self, directory):
        try:
            os.stat(self.target, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            return
        raise FileExistsError('Managed original target already exists')

    def _native(self, staging, proof):
        temporary = self._temporary_name(proof)
        name = temporary.split('/')[0]
        descriptor = self._directory(self._candidate_directories, name, staging)
        info = os.fstat(descriptor)
        live = os.stat(name, dir_fd=staging, follow_symlinks=False)
        if (identity(info) != proof.native_directory or identity(live) != proof.native_directory
                or not stat.S_ISDIR(live.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o700):
            raise UnsafePaperDatabase('Native output directory changed')
        return descriptor

    def _location(self, staging, proof):
        temporary = self._temporary_name(proof)
        if proof.native_directory is None:
            return temporary, staging
        return 'body.part', self._native(staging, proof)

    @staticmethod
    def _owned(name, directory, proof, *, missing=False):
        try:
            info = os.stat(name, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            if missing:
                return None
            raise
        if not stat.S_ISREG(info.st_mode) or identity(info) != proof.file or info.st_nlink not in {1, 2}:
            raise UnsafePaperDatabase('Output is no longer the owned regular file')
        return info

    def prepare(self):
        directories = self._directories()
        name = f'{self.stem}.part'
        self._require_absent_target(directories.material)
        self._live(directories)
        descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=directories.staging)
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise UnsafePaperDatabase('Output is not an exclusive regular file')
            proof = self._proof(directories, name, file=identity(info))
            self._live(directories)
            return proof
        finally:
            os.close(descriptor)

    @contextmanager
    def writer(self, proof):
        """Open only the exclusive output reserved by this exact attempt."""
        directories = self._directories(proof)
        name, directory = self._location(directories.staging, proof)
        info = self._owned(name, directory, proof)
        if info.st_nlink != 1 or info.st_size != 0:
            raise UnsafePaperDatabase('Material output is no longer empty and exclusive')
        with os.fdopen(os.open(name, os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory), 'wb') as stream:
            opened = os.fstat(stream.fileno())
            if identity(opened) != proof.file or opened.st_nlink != 1 or opened.st_size != 0:
                raise UnsafePaperDatabase('Material writer did not open the planned inode')
            self._live(directories)
            yield stream
            stream.flush()
            os.fsync(stream.fileno())

    def prepare_native(self):
        """Reserve a private, never-reused directory, leaving Chromium's leaf absent.

        Electron 45 replaces an existing save leaf, and can remove a cancelled
        leaf after done. A native attempt therefore never shares its pathname
        with a placeholder, later candidate or later attempt.
        """
        directories = self._directories()
        self._require_absent_target(directories.material)
        name = f'{self.stem}.{uuid4().hex}.native'
        os.mkdir(name, mode=0o700, dir_fd=directories.staging)
        descriptor = self._directory(self._candidate_directories, name, directories.staging)
        proof = self._proof(directories, f'{name}/body.part', native_directory=identity(os.fstat(descriptor)))
        self._live(directories)
        self._native(directories.staging, proof)
        return proof

    def adopt_native(self, proof, observed_file):
        """Qualify Main's observed native inode, never a planned filename alone."""
        if proof.native_directory is None or proof.file is not None:
            raise UnsafePaperDatabase('A pending native capability is required')
        self._temporary_name(proof)
        directories = self._directories(proof)
        directory = self._native(directories.staging, proof)
        if os.listdir(directory) != ['body.part']:
            raise UnsafePaperDatabase('Native output contains unknown objects')
        actual = proof.model_copy(update={'file': tuple(observed_file)})
        info = self._owned('body.part', directory, actual)
        if info.st_nlink != 1:
            raise UnsafePaperDatabase('Native output has an unrelated link')
        self._live(directories)
        self._native(directories.staging, proof)
        return actual

    def publish(self, proof):
        directories = self._directories(proof)
        temporary, source = self._location(directories.staging, proof)
        info = self._owned(temporary, source, proof)
        if info.st_nlink != 1:
            raise UnsafePaperDatabase('Temporary output has an external link')
        self._live(directories)
        # linkat publishes without clobbering a file that appeared after prepare.
        os.link(temporary, self.target, src_dir_fd=source, dst_dir_fd=directories.material, follow_symlinks=False)
        self._owned(self.target, directories.material, proof)
        os.fsync(directories.material)
        self._live_final(directories.documents, directories.paper, directories.material)
        # Retiring auxiliary output cannot undo a durable original.
        try:
            self._live(directories)
            self._retire(temporary, source, directories.disposal, proof)
        except (OSError, UnsafePaperDatabase) as error:
            self.cleanup_errors.append(error)
        if proof.native_directory is not None:
            try:
                self._live(directories)
                self._remove_native(directories.staging, directories.disposal, proof)
            except (OSError, UnsafePaperDatabase) as error:
                self.cleanup_errors.append(error)
        return info.st_size

    def verify_published(self, proof, size_bytes):
        """Check the exact published inode and observe its five-byte PDF type."""
        self._temporary_name(proof)
        with ExitStack() as opened:
            documents, paper, material = self._final_directories(opened, proof)
            descriptor = os.open(self.target, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=material)
            opened.callback(os.close, descriptor)
            info = os.fstat(descriptor)
            if (not stat.S_ISREG(info.st_mode) or identity(info) != proof.file
                    or info.st_nlink not in {1, 2} or info.st_size != size_bytes):
                raise UnsafePaperDatabase('Published original changed')
            is_pdf = os.read(descriptor, len(PDF_SIGNATURE)) == PDF_SIGNATURE
            if self._owned(self.target, material, proof).st_size != size_bytes:
                raise UnsafePaperDatabase('Published original changed')
            self._live_final(documents, paper, material)
            return is_pdf

    def _retire(self, name, directory, disposal, proof):
        # Move first, then verify the moved inode. A competing replacement of the
        # publicly addressed source can never be unlinked by this cleanup. Restore
        # an unexpected object without clobbering anything that appeared meanwhile.
        slot = f'{self.stem}.{name}.removed'
        pending = self._owned(slot, disposal, proof, missing=True)
        if pending is not None:
            os.unlink(slot, dir_fd=disposal)
        if self._owned(name, directory, proof, missing=True) is None:
            return
        _move_exclusive(name, slot, directory, disposal)
        try:
            self._owned(slot, disposal, proof)
        except BaseException:
            _move_exclusive(slot, name, disposal, directory)
            raise
        os.unlink(slot, dir_fd=disposal)

    def cleanup(self, proof, *, associated=False):
        self._temporary_name(proof)
        directories = self._directories(proof)
        try:
            temporary, source = self._location(directories.staging, proof)
        except FileNotFoundError:
            if proof.native_directory is None:
                raise
            temporary, source = None, None
        entries = [(temporary, source)] if source is not None else []
        if not associated and proof.file is not None:
            entries.append((self.target, directories.material))
        for name, descriptor in entries:
            self._live(directories)
            if proof.file is None:
                if os.listdir(source):
                    raise UnsafePaperDatabase('Unobserved native output remains unknown')
            else:
                self._retire(name, descriptor, directories.disposal, proof)
        if proof.native_directory is not None and source is not None:
            self._remove_native(directories.staging, directories.disposal, proof)

    def retire_replaced_original(self, proof, original):
        relative_path = original.reference.relative_path
        if not owns_original_path(self.paper, self.suffix, relative_path) or relative_path == proof.target:
            raise UnsafePaperDatabase('Replaced file is not an independent original of this material')
        directories = self._directories(proof)
        self._live(directories)
        self._retire(relative_path.rsplit('/', 1)[1], directories.material, directories.disposal,
            proof.model_copy(update={'file': original.file_identity}))
        os.fsync(directories.material)

    def _remove_native(self, staging, disposal, proof):
        directory = self._native(staging, proof)
        name = proof.temporary.split('/')[-2]
        if os.listdir(directory):
            raise UnsafePaperDatabase('Native output contains unknown objects')
        slot = name + '.removed'
        _move_exclusive(name, slot, staging, disposal)
        moved = os.stat(slot, dir_fd=disposal, follow_symlinks=False)
        if not stat.S_ISDIR(moved.st_mode) or identity(moved) != proof.native_directory:
            _move_exclusive(slot, name, disposal, staging)
            raise UnsafePaperDatabase('Native directory was replaced during cleanup')
        try:
            os.rmdir(slot, dir_fd=disposal)
        except BaseException:
            _move_exclusive(slot, name, disposal, staging)
            raise
