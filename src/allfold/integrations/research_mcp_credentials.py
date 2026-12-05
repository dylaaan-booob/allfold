"""Configuration-scoped local MCP authorization."""

from __future__ import annotations

import ctypes
import errno
import json
import os
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
import re
import stat
import sys

from allfold.persistence.safe_write import (
    ContentChangedError, _open_directory_nofollow, create_private_text_at_identity,
    replace_regular_text_at_identity,
)

_TOKEN = re.compile(r'[A-Za-z0-9_-]{43}')
_STORE_ERROR = 'Research MCP authorization is unavailable. Check the private authorization file.'


class MCPStorageError(RuntimeError):
    pass


def mcp_credential_path(config_path: Path) -> Path:
    return config_path.with_name(f'{config_path.name}.mcp-secrets.json')


def _encode(token: str | None) -> str:
    return json.dumps({'token': token}) + '\n'


def _revision(info) -> tuple[int, int, int]:
    if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_uid != os.getuid() or info.st_nlink != 1):
        raise MCPStorageError(_STORE_ERROR)
    return info.st_dev, info.st_ino, info.st_ctime_ns


@cache
def _darwin_acl_api():
    library = ctypes.CDLL('/usr/lib/libSystem.B.dylib', use_errno=True)
    try:
        get_acl, free_acl = library.acl_get_fd_np, library.acl_free
    except AttributeError:
        raise MCPStorageError(_STORE_ERROR) from None
    get_acl.argtypes = [ctypes.c_int, ctypes.c_int]
    get_acl.restype = ctypes.c_void_p
    free_acl.argtypes = [ctypes.c_void_p]
    free_acl.restype = ctypes.c_int
    return get_acl, free_acl


def _private_revision(descriptor: int) -> tuple[int, int, int]:
    revision = _revision(os.fstat(descriptor))
    if sys.platform == 'darwin':
        # Darwin extended ACLs can grant access outside the POSIX mode bits.
        get_acl, free_acl = _darwin_acl_api()
        ctypes.set_errno(0)
        acl = get_acl(descriptor, 0x100)  # ACL_TYPE_EXTENDED from sys/acl.h
        if acl:
            free_acl(acl)
            raise MCPStorageError(_STORE_ERROR)
        if ctypes.get_errno() != errno.ENOENT:  # No ACL on the open inode.
            raise MCPStorageError(_STORE_ERROR)
    return revision


@dataclass(frozen=True)
class MCPAuthorization:
    token: str | None = field(repr=False)
    directory: tuple[int, int]
    revision: tuple[int, int, int] | None = None


def read_mcp_authorization(path: Path) -> MCPAuthorization:
    try:
        directory = _open_directory_nofollow(path.parent)
        try:
            parent = os.fstat(directory)
            identity = (parent.st_dev, parent.st_ino)
            try:
                descriptor = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            except FileNotFoundError:
                return MCPAuthorization(None, identity)
            with os.fdopen(descriptor, 'rb') as handle:
                revision = _private_revision(handle.fileno())
                # The complete record is a single fixed-format token or null.
                raw = handle.read(len(_encode('x' * 43)) + 1)
                if _revision(os.stat(path.name, dir_fd=directory, follow_symlinks=False)) != revision:
                    raise MCPStorageError(_STORE_ERROR)
            if not os.path.samestat(parent, path.parent.lstat()):
                raise MCPStorageError(_STORE_ERROR)
            data = json.loads(raw)
            token = data['token']
            if ((token is not None and (not isinstance(token, str) or not _TOKEN.fullmatch(token)))
                    or _encode(token).encode() != raw):
                raise MCPStorageError(_STORE_ERROR)
            return MCPAuthorization(token, identity, revision)
        finally:
            os.close(directory)
    except (OSError, ValueError, KeyError, TypeError):
        raise MCPStorageError(_STORE_ERROR) from None


def write_mcp_authorization(path: Path, token: str | None, *, previous: MCPAuthorization) -> None:
    try:
        if previous.revision is None:
            create_private_text_at_identity(path, _encode(token), expected_directory_identity=previous.directory,
                validate_private_stage=_private_revision)
        else:
            def verify():
                if read_mcp_authorization(path) != previous:
                    raise ContentChangedError('Research MCP authorization changed')
            replace_regular_text_at_identity(path, _encode(token), expected_contents=_encode(previous.token),
                expected_directory_identity=previous.directory, expected_file_identity=previous.revision[:2],
                validate_before_replace=verify, validate_private_stage=_private_revision)
    except (OSError, RuntimeError):
        raise MCPStorageError('Research MCP authorization could not be saved. Check Settings for current status.') from None
