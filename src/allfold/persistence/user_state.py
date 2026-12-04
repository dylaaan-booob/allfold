"""Authoritative Library persistence scoped by canonical configuration path."""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import stat

from pydantic import TypeAdapter

from allfold.config import (
    AccessService, CategoryValues, ConfigurationError, ConfiguredSource, JournalConfig, LibraryState, PROJECT_ROOT,
    normalize_journal_issn, validate_access_mapping, validate_journal_configs, validate_exchange_journals,
)
from allfold.source_identity import PreprintPlatform
from allfold.persistence.safe_write import ContentChangedError


USER_SCOPES_SCHEMA = '(config_path TEXT PRIMARY KEY, revision INTEGER NOT NULL, payload TEXT NOT NULL)'


@dataclass(frozen=True)
class ContentRevision:
    exists: bool
    digest: str | None


@dataclass(frozen=True)
class UserStateSnapshot:
    config_path: Path
    database_path: Path
    state: LibraryState
    revision: ContentRevision
    conversion_pending: bool = False
    retired_access: tuple[tuple[str, str], ...] = ()


class UserStateError(ConfigurationError):
    """Authoritative Library state is unavailable or unsafe."""


def application_data_dir(config_path: Path) -> Path:
    """Shared app data root, with an isolated fallback for external test configs."""
    config_path = config_path.resolve()
    root = PROJECT_ROOT if config_path.is_relative_to(PROJECT_ROOT) else config_path.parent
    return root / ".allfold"


def user_state_path(config_path: Path) -> Path:
    return application_data_dir(config_path) / "user-data.sqlite"


def _safe_path(path: Path) -> None:
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise UserStateError("User state path must not contain a symlink", path=path)
    if path.exists() and not path.is_file():
        raise UserStateError("User state must be a regular file", path=path)


_CATEGORIES = TypeAdapter(CategoryValues)
_CURRENT_COLLECTIONS = {"journals", "access_services", "sources", "platform_categories"}


def validate_user_state(state: LibraryState, *, allow_legacy_names: bool = False) -> LibraryState:
    journals = validate_journal_configs(state.journals)
    validate_exchange_journals(journals, allow_legacy_names=allow_legacy_names)
    validate_access_mapping(journals, state.access_services)
    sources = tuple(ConfiguredSource.model_validate(row) for row in state.sources)
    if len({row.identity for row in sources}) != len(sources):
        raise ConfigurationError("Duplicate configured Source", field="sources")
    categories = {}
    for platform, values in state.platform_categories:
        PreprintPlatform(platform=platform)
        if platform in categories:
            raise ConfigurationError("Duplicate platform Category", field="platform_categories")
        values = _CATEGORIES.validate_python(values)
        if any(not value.isprintable() for value in values):
            raise ConfigurationError("Category values must be printable", field="platform_categories")
        categories[platform] = tuple(dict.fromkeys(values))
    return replace(state, journals=journals, access_services=tuple(state.access_services),
                   sources=sources, platform_categories=tuple(sorted((key, values) for key, values in categories.items() if values)))


def _encode(state: LibraryState) -> str:
    payload = dict(journals=[j.model_dump(mode="json") for j in state.journals],
                   access_services=[s.model_dump(mode="json") for s in state.access_services],
                   sources=[row.model_dump(mode="json") for row in state.sources],
                   platform_categories=dict(state.platform_categories))
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _current_state(raw):
    if any(not isinstance(raw[key], list) for key in ("journals", "access_services", "sources")):
        raise ValueError("Invalid Library collections")
    categories = raw["platform_categories"]
    if not isinstance(categories, dict):
        raise ValueError("Invalid platform Categories")
    return validate_user_state(LibraryState(
        journals=tuple(JournalConfig.model_validate(journal) for journal in raw["journals"]),
        access_services=tuple(AccessService.model_validate(service) for service in raw["access_services"]),
        sources=tuple(ConfiguredSource.model_validate(row) for row in raw["sources"]),
        platform_categories=tuple(categories.items()),
    ), allow_legacy_names=True)


def _old_journals(rows, field):
    if not isinstance(rows, list):
        raise ValueError(f"Invalid old Library collection: {field}")
    journals = []
    for journal in rows:
        if not isinstance(journal, dict):
            raise ValueError("Invalid Library Journal")
        journals.append(JournalConfig.model_validate({
            key: value for key, value in journal.items() if key not in {"group", "labels"}
        }))
    return journals


def _convert_old_state(raw):
    required = {"journals", "access_services", "groups", "custom_labels"}
    optional = {"source_preferences", "unfollowed_journals", "detached_source_access"}
    if set(raw) - optional != required or any(not isinstance(raw[key], list) for key in required - {"journals"}):
        raise ValueError("Invalid Library schema")
    journals = _old_journals(raw["journals"], "journals")
    validate_journal_configs(_old_journals(raw.get("unfollowed_journals", []), "unfollowed_journals"))

    preferences = raw.get("source_preferences", [])
    if not isinstance(preferences, list):
        raise ValueError("Invalid old Library preferences")
    sources, categories = [], {}
    for entry in preferences:
        if not isinstance(entry, dict) or not isinstance(entry.get("identity"), dict):
            raise ValueError("Invalid old Library Source")
        identity = entry["identity"]
        followed = entry.get("followed", True)
        if type(followed) is not bool or identity.get("kind") not in {"platform", "openalex"}:
            raise ValueError("Invalid old Library Source identity")
        if identity.get("kind") == "platform":
            platform = PreprintPlatform.model_validate(identity).platform
            if platform in categories:
                raise ValueError("Duplicate old platform Category")
            categories[platform] = entry.get("categories", [])
        elif followed:
            sources.append({key: entry[key] for key in ("identity", "name", "source_type") if key in entry})

    state = _current_state(dict(journals=journals, access_services=raw["access_services"],
                                platform_categories=categories, sources=sources))
    bindings = raw.get("detached_source_access", {})
    service_names = {service.id: service.name for service in state.access_services}
    if not isinstance(bindings, dict) or any(
            normalize_journal_issn(issn) != issn or not isinstance(service, str) or service not in service_names
            for issn, service in bindings.items()):
        raise ValueError("Invalid old Source access mapping")

    adopted = set()
    migrated = []
    for journal in state.journals:
        eligible = {bindings[issn] for issn in journal.identifiers if issn in bindings}
        service = journal.access_service_id
        if service is None and len(eligible) == 1:
            service, = eligible
            journal = journal.model_copy(update={"access_service_id": service})
        adopted.update(issn for issn in journal.identifiers if bindings.get(issn) == service)
        migrated.append(journal)
    retired = tuple(sorted((issn, service_names[service]) for issn, service in bindings.items()
                           if issn not in adopted))
    return replace(state, journals=tuple(migrated)), retired


def _connect(path: Path, *, create: bool = False, read_only: bool = False):
    _safe_path(path)
    if path.exists() and path.stat().st_nlink != 1:
        raise UserStateError("User state must be a single-link regular file", path=path)
    # SQLite may recover or modify sidecars even while reading the main file.
    # Validate them before opening the connection, not after its first query.
    for suffix in ("-journal", "-wal", "-shm"):
        sidecar = path.with_name(path.name + suffix)
        try:
            info = sidecar.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise UserStateError("User state sidecar must be a single-link regular file", path=sidecar)
    if create:
        path.parent.mkdir(exist_ok=True)
        _safe_path(path)
    elif not path.exists():
        raise UserStateError("User state database is missing", path=path)
    mode = "rwc" if create else "ro" if read_only else "rw"
    return sqlite3.connect(path.as_uri() + f"?mode={mode}", uri=True, timeout=5)


def _snapshot(config_path: Path, row) -> UserStateSnapshot:
    generation, payload = row
    if not isinstance(generation, int) or generation < 1:
        raise ValueError("Invalid user state revision")
    digest = hashlib.sha256(f"{config_path}\0{generation}\0{payload}".encode()).hexdigest()
    raw = json.loads(payload)
    if not isinstance(raw, dict):
        raise ValueError("Invalid Library schema")
    revision = ContentRevision(True, digest)
    if set(raw) == _CURRENT_COLLECTIONS:
        return UserStateSnapshot(config_path, user_state_path(config_path), _current_state(raw), revision)
    state, retired = _convert_old_state(raw)
    return UserStateSnapshot(config_path, user_state_path(config_path), state, revision,
                             conversion_pending=True, retired_access=retired)


def _row(connection, config_path):
    return connection.execute("SELECT revision, payload FROM user_scopes WHERE config_path = ?", (str(config_path),)).fetchone()


def read_user_state(config_path: Path, *, allow_missing: bool = False) -> UserStateSnapshot:
    config_path = config_path.resolve()
    path = user_state_path(config_path)
    try:
        _safe_path(path)
        if allow_missing and not path.exists():
            return UserStateSnapshot(config_path, path, LibraryState(), ContentRevision(False, None))
        with closing(_connect(path, read_only=True)) as connection:
            row = _row(connection, config_path)
            if row is None:
                if allow_missing:
                    return UserStateSnapshot(config_path, path, LibraryState(), ContentRevision(False, None))
                raise UserStateError("Current configuration has no user state", path=path)
            return _snapshot(config_path, row)
    except (sqlite3.Error, ValueError, OSError) as error:
        raise UserStateError(f"Unable to read user state: {error}", path=path) from error


def load_user_state(config_path: Path, *, read_only=False) -> UserStateSnapshot:
    """An unused configuration starts with an empty Library."""
    snapshot = read_user_state(config_path, allow_missing=True)
    if read_only or snapshot.retired_access or (snapshot.revision.exists and not snapshot.conversion_pending):
        return snapshot
    try:
        return compare_write_user_state(config_path, snapshot.state, snapshot.revision)
    except ContentChangedError:
        # Another first writer initialized this same configuration.
        return read_user_state(config_path)


def compare_write_user_state(config_path: Path, state: LibraryState,
                             expected_revision: ContentRevision, *, confirm_conversion=False) -> UserStateSnapshot:
    """Commit validated state only while this config's original revision still matches."""
    config_path = config_path.resolve()
    path = user_state_path(config_path)
    state = validate_user_state(state, allow_legacy_names=expected_revision.exists)
    try:
        create = not expected_revision.exists and not path.exists()
        with closing(_connect(path, create=create)) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                if create:
                    connection.execute("CREATE TABLE IF NOT EXISTS user_scopes " + USER_SCOPES_SCHEMA)
                row = _row(connection, config_path)
                if row is None:
                    if confirm_conversion or expected_revision != ContentRevision(False, None):
                        raise ContentChangedError("User state changed after it was opened")
                    connection.execute("INSERT INTO user_scopes (config_path, revision, payload) VALUES (?, 1, ?)",
                                       (str(config_path), _encode(state)))
                else:
                    previous = _snapshot(config_path, row)
                    if previous.revision != expected_revision:
                        raise ContentChangedError("User state changed after it was opened")
                    if previous.retired_access and not confirm_conversion:
                        raise UserStateError("Open Library Sources to review the old access mappings before converting.")
                    if confirm_conversion and (not previous.conversion_pending or state != previous.state):
                        raise ContentChangedError("Library conversion no longer matches the reviewed state.")
                    payload = _encode(state)
                    if payload != row[1]:
                        preserved = {(j.name, j.issn, j.eissn) for j in previous.state.journals}
                        validate_exchange_journals([j for j in state.journals if (j.name, j.issn, j.eissn) not in preserved])
                        connection.execute("UPDATE user_scopes SET revision = revision + 1, payload = ? WHERE config_path = ?", (payload, str(config_path)))
                result = _snapshot(config_path, _row(connection, config_path))
                connection.commit()
                return result
            except BaseException:
                connection.rollback()
                raise
    except (sqlite3.Error, OSError) as error:
        raise UserStateError(f"Unable to write user state: {error}", path=path) from error
