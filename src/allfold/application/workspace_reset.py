"""Explicit permanent deletion of the configured Workspace tree."""

from __future__ import annotations

import os
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import yaml

from allfold.application.workspace_paths import inspect_workspace_location, resolve_workspace_path
from allfold.config import library_resource_paths, parse_application_definition
from allfold.persistence.safe_write import (
    CompareReadError, ContentChangedError,
    WorkspaceAncestor, _open_directory_nofollow, workspace_path_lock,
)
from allfold.persistence.workspace_marker import workspace_marker_identity


class ResetRefused(RuntimeError):
    """The configured deletion target cannot be safely established."""


@dataclass(frozen=True)
class ResetPlan:
    workspace: Path
    configuration: bytes
    workspace_identity: tuple[int, int] | None
    ancestor: WorkspaceAncestor
    marker_identity: tuple[int, int] | None = None


@dataclass(frozen=True)
class ResetResult:
    success: bool
    message: str
    workspace_invalidated: bool = False


def workspace_target_identity(workspace: Path) -> tuple[int, int] | None:
    try:
        descriptor = _open_directory_nofollow(workspace)
    except FileNotFoundError:
        return None
    try:
        info = os.fstat(descriptor)
        return info.st_dev, info.st_ino
    finally:
        os.close(descriptor)


def preview_reset(config_path: Path, *, protected_paths: tuple[Path, ...] = ()) -> ResetPlan:
    """Bind confirmation to the configured directory and its Reset authorization."""
    config_path = config_path.resolve()
    try:
        raw = config_path.read_bytes()
        definition = parse_application_definition(config_path, yaml.safe_load(raw))
        workspace = resolve_workspace_path(config_path, definition.output_dir)
        registry, covers = library_resource_paths(config_path, definition.journal_registry, definition.cover_assets_dir)
        location = inspect_workspace_location(config_path, workspace, registry=registry, covers=covers,
                                              protected_paths=protected_paths)
        marker_identity = None
        if location.external and location.identity is not None:
            directory = _open_directory_nofollow(location.path)
            try:
                info = os.fstat(directory)
                if (info.st_dev, info.st_ino) != location.identity:
                    raise ResetRefused('Workspace directory changed')
                marker_identity = workspace_marker_identity(directory)
                if marker_identity is None:
                    raise ResetRefused('External Workspace has no valid dedicated Workspace marker. '
                                       'Switch Workspace or manage the directory after quitting Allfold.')
            finally:
                os.close(directory)
        if config_path.read_bytes() != raw:
            raise ContentChangedError('Configuration changed during Reset preview')
        return ResetPlan(location.path, raw, location.identity, location.ancestor, marker_identity)
    except (OSError, ValueError, RuntimeError, yaml.YAMLError) as error:
        raise ResetRefused(str(error)) from error


def execute_reset(config_path: Path, expected: ResetPlan, *, protected_paths: tuple[Path, ...] = ()) -> ResetResult:
    """Delete the entire tree once; failures never imply restoration or safe retry."""
    custody = None
    workspace_invalidated = False
    try:
        if not shutil.rmtree.avoids_symlink_attacks:
            raise ResetRefused('Safe directory-relative deletion is unavailable')
        if preview_reset(config_path, protected_paths=protected_paths) != expected:
            raise ResetRefused('Workspace or configuration changed; reload Settings to confirm')
        with workspace_path_lock(expected.workspace, namespace_change=True) as ownership:
            if preview_reset(config_path, protected_paths=protected_paths) != expected:
                raise ResetRefused('Workspace or configuration changed; reload Settings to confirm')
            if expected.workspace_identity is None:
                return ResetResult(True, 'Workspace is already absent. A later explicit Run can recreate it.')
            parent = _open_directory_nofollow(expected.workspace.parent)
            try:
                info = os.stat(expected.workspace.name, dir_fd=parent, follow_symlinks=False)
                if (not stat.S_ISDIR(info.st_mode)
                        or (info.st_dev, info.st_ino) != expected.workspace_identity):
                    raise ResetRefused('Workspace directory changed')
                # Take the root out of its public name before deletion. If the
                # rename captured a competing object, keep it intact and report it.
                slot = f'.allfold-reset-{uuid4().hex}'
                os.mkdir(slot, 0o700, dir_fd=parent)
                custody = expected.workspace.parent / slot
                private = os.open(slot, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
                try:
                    os.rename(expected.workspace.name, 'workspace', src_dir_fd=parent, dst_dir_fd=private)
                    captured = os.stat('workspace', dir_fd=private, follow_symlinks=False)
                    if (not stat.S_ISDIR(captured.st_mode)
                            or (captured.st_dev, captured.st_ino) != expected.workspace_identity):
                        raise ResetRefused(f'Workspace root changed; captured object was not deleted at {custody / "workspace"}')
                    workspace_invalidated = True
                    if expected.marker_identity is not None:
                        directory = os.open('workspace', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=private)
                        try:
                            if (not os.path.samestat(captured, os.fstat(directory))
                                    or workspace_marker_identity(directory) != expected.marker_identity):
                                raise ResetRefused('External Workspace marker changed; captured directory was not deleted')
                        finally:
                            os.close(directory)
                    ownership.verify()
                    # CPython's descriptor-based traversal does not follow links
                    # within the confirmed root. Its public name is never deleted.
                    shutil.rmtree('workspace', dir_fd=private)
                finally:
                    os.close(private)
                os.rmdir(slot, dir_fd=parent)
                custody = None
                try:
                    os.stat(expected.workspace.name, dir_fd=parent, follow_symlinks=False)
                except FileNotFoundError:
                    pass
                else:
                    raise ResetRefused('Workspace is still present or was replaced')
                current = _open_directory_nofollow(expected.workspace.parent)
                try:
                    if not os.path.samestat(os.fstat(parent), os.fstat(current)):
                        raise ResetRefused('Workspace parent path changed')
                finally:
                    os.close(current)
                if config_path.read_bytes() != expected.configuration or workspace_target_identity(expected.workspace) is not None:
                    raise ResetRefused('Configuration or Workspace changed during Reset')
            finally:
                os.close(parent)
        return ResetResult(True, 'Workspace permanently deleted. A later explicit Run can recreate it.',
                           workspace_invalidated=workspace_invalidated)
    except (ResetRefused, CompareReadError, ContentChangedError, OSError, ValueError) as error:
        remaining = f' Any remaining or unconfirmed contents may be at {custody}.' if custody is not None else ''
        return ResetResult(False, f'Reset failed: {error}.{remaining} Some contents may already be permanently deleted. '
                           'There is no recovery or automatic retry.',
                           workspace_invalidated=workspace_invalidated)
