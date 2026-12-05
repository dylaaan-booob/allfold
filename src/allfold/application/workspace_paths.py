"""Location and database checks for the global Repository."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
import stat

from allfold.config import ConfigurationError, DEFAULT_COVER_ASSETS_DIR, PROJECT_ROOT
from allfold.config import resolve_workspace_path as resolve_workspace_path
from allfold.integrations.openalex_credentials import CREDENTIAL_PROVIDERS, credential_path
from allfold.integrations.research_mcp_credentials import mcp_credential_path
from allfold.persistence.paper_database import DATABASE_NAME, PaperStorageError, UnsupportedPaperSchema
from allfold.persistence.paper_repository import PaperRepository
from allfold.persistence.safe_write import _open_directory_nofollow, workspace_lock_key, workspace_lock_root
from allfold.persistence.user_state import application_data_dir

_PROJECT_DIRECTORIES = (
    'src', 'tests', 'electron', 'frontend', 'docs', 'tools', '.github', '.git',
    '.allfold', 'resources', 'examples', 'journal-lists', 'journal-assets',
    '.work', '.venv', 'node_modules', '.agents', '.codex', '.aws', '.pytest_cache',
)
_PROTECTED_COMPONENTS = {
    '.git', 'zotero', '.zotero', 'chrome', 'chromium', 'profiles',
    'application support', 'user data',
}
_SYSTEM_TREES = (
    '/System', '/Applications', '/Library', '/bin', '/sbin', '/usr', '/etc',
    '/dev', '/proc', '/sys', '/boot', '/run', '/private/etc', '/private/var/db',
)


@dataclass(frozen=True)
class WorkspaceLocation:
    path: Path
    identity: tuple[int, int] | None
    external: bool
    ancestor: tuple[tuple[int, int], tuple[str, ...]]

    def same_directory(self, other: WorkspaceLocation) -> bool:
        if self.identity is not None or other.identity is not None:
            return self.identity is not None and self.identity == other.identity
        return self.ancestor == other.ancestor


class RetiredWorkspace(ConfigurationError):
    """The saved Allfold database has an identified retired structure."""


class RepositoryIdentityChanged(ConfigurationError):
    """The saved Repository directory or database no longer has its accepted identity."""


def _fold(path: Path) -> Path:
    return Path(workspace_lock_key(path))


def _protected_overlap(workspace: Path, path: Path) -> bool:
    # The real endpoint protects managed resources reached through aliases.
    candidate = _fold(workspace)
    for root in {_fold(path), _fold(path.resolve())}:
        if candidate.is_relative_to(root) or root.is_relative_to(candidate):
            return True
    return False


def _path_identity(path: Path):
    try:
        info = path.stat()
    except (FileNotFoundError, NotADirectoryError):
        return None
    return info.st_dev, info.st_ino


def inspect_workspace_location(
    config_path: Path, workspace: Path, *, registry: Path, covers: Path, protected_paths=(),
) -> WorkspaceLocation:
    """Check the configured name and walk existing directories without following links."""
    workspace = resolve_workspace_path(config_path, workspace)
    try:
        home = Path.home().resolve()
        candidate = _fold(workspace)
        forbidden_roots = (
            Path('/'), PROJECT_ROOT, config_path.parent, home, Path('/Users'), Path('/home'),
            Path('/Volumes'), Path('/var'), Path('/private/var'), Path('/tmp').resolve(),
            *(home / name for name in ('Desktop', 'Documents', 'Downloads', 'Public', 'Movies', 'Music', 'Pictures')),
        )
        protected = (
            config_path, application_data_dir(config_path), config_path.parent / DEFAULT_COVER_ASSETS_DIR,
            registry, covers, home / 'Library', home / '.config', home / '.local', workspace_lock_root(),
            *(credential_path(config_path, provider=provider) for provider in CREDENTIAL_PROVIDERS),
            mcp_credential_path(config_path),
            *(PROJECT_ROOT / name for name in _PROJECT_DIRECTORIES),
            *(Path(name) for name in _SYSTEM_TREES),
            *protected_paths,
        )
        if (any(_fold(root).is_relative_to(candidate) for root in forbidden_roots)
                or any(part in _PROTECTED_COMPONENTS for part in candidate.parts)
                or any(_protected_overlap(workspace, root) for root in protected)
                or os.path.ismount(workspace)):
            raise ValueError('Repository target is a dangerous location. Choose a dedicated directory.')

        # Retain the closest existing parent and the missing suffix. An absent
        # target under a substituted parent must fail the same acceptance check.
        missing = []
        ancestor = workspace
        while True:
            try:
                directory = _open_directory_nofollow(ancestor)
            except FileNotFoundError:
                missing.insert(0, ancestor.name)
                ancestor = ancestor.parent
            else:
                break
        try:
            info = os.fstat(directory)
            identity = (info.st_dev, info.st_ino)
            if not os.access(ancestor, os.R_OK | os.W_OK | os.X_OK):
                raise PermissionError(f'Repository directory is not readable and writable: {ancestor}')
            if not missing:
                try:
                    os.stat('.git', dir_fd=directory, follow_symlinks=False)
                except FileNotFoundError:
                    pass
                else:
                    raise ValueError('Repository storage cannot be a Git working tree.')
        finally:
            os.close(directory)
        if _path_identity(ancestor) != identity:
            raise ValueError('Repository directory changed while checking its location')
        ancestors = {_path_identity(parent) for parent in (ancestor, *ancestor.parents)} - {None}
        if (any(_path_identity(root) in ancestors for root in protected)
                or not missing and any(identity == _path_identity(parent)
                    for root in (*protected, *forbidden_roots) for parent in (root, *root.resolve().parents))):
            raise ValueError('Repository target is a dangerous location. Choose a dedicated directory.')
        external = _path_identity(PROJECT_ROOT) not in ancestors
        return WorkspaceLocation(workspace, None if missing else identity, external,
                                 (identity, tuple(missing)))
    except (OSError, ValueError, RuntimeError) as error:
        raise ConfigurationError(str(error), field='output_dir', path=config_path) from error


def validate_workspace_contents(location: WorkspaceLocation):
    """Return the verified database identity, or None for an uninitialized Repository."""
    if location.identity is None:
        return None
    try:
        directory = _open_directory_nofollow(location.path)
        try:
            info = os.fstat(directory)
            if (info.st_dev, info.st_ino) != location.identity:
                raise ValueError('Repository directory changed while checking its contents')
            try:
                database = os.stat(DATABASE_NAME, dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                if os.listdir(directory):
                    raise ValueError('Repository directory is not empty and has no Allfold Paper database. '
                                     'Choose a new dedicated directory.')
                return None
            if not stat.S_ISREG(database.st_mode) or database.st_nlink != 1:
                raise ValueError('Paper database must be a single-link regular file')
            identity = (location.identity, (database.st_dev, database.st_ino))
            with PaperRepository.open(location.path, read_only=True, verify_schema=True,
                                      expected_database_identity=identity):
                return identity
        finally:
            os.close(directory)
    except UnsupportedPaperSchema as error:
        raise RetiredWorkspace(str(error), field='output_dir', path=location.path) from error
    except (OSError, PaperStorageError, ValueError) as error:
        raise ConfigurationError(str(error), field='output_dir', path=location.path) from error
