"""Settings application boundary for monitor and journal configuration."""

from __future__ import annotations

import errno
import hashlib
import os
from dataclasses import dataclass, replace, field
from datetime import date
from enum import Enum
from pathlib import Path
from typing import Any

import yaml
from pydantic import SecretStr

from allfold.integrations.openalex_credentials import read_credential, write_credential, validate_key, OpenAlexCredentialError

from allfold.config import (
    AccessService,
    DEFAULT_COVER_ASSETS_DIR,
    library_resource_paths,
    LibraryState,
    DEFAULT_PROVIDER_ORDER, ENABLED_PROVIDERS,
    validate_entity_mapping,
    validate_access_mapping,
    ConfigurationError,
    InstitutionConfig,
    WorkflowConfig,
    JournalConfig,
    LoadedConfig,
    LogLevel,
    build_loaded_config,
    parse_monitor_definition,
    validate_exchange_journals,
    validate_runtime_config,
)
from allfold.application.journal_lookup import verify_journal
from allfold.application.workspace_paths import (
    WorkspaceLocation, inspect_workspace_location, resolve_workspace_path, validate_workspace_contents,
)
from allfold.providers.openalex import OpenAlexClient, OpenAlexError
from allfold.date_range import (
    DateRangeError,
    DateRangeSpec,
    ResolvedDateRange,
)
from allfold.persistence.safe_write import (
    CompareReadError,
    ContentChangedError,
    create_text_exclusive,
    read_text_exact,
    workspace_path_locks,
    replace_regular_text_if_unchanged as replace_text_if_unchanged,
)
from allfold.search import SearchBackendError, SearchExpressionError
from allfold.persistence.user_state import (
    ContentRevision, UserStateError, read_user_state, user_state_path,
    compare_write_user_state,
)

__all__ = [
    "ContentRevision",
    "MonitorDraft",
    "SettingsIssueSource",
    "SettingsIssue",
    "SettingsLoadResult",
    "SettingsValidationOutcome",
    "SettingsValidationResult",
    "SettingsSaveOutcome",
    "SettingsSaveResult",
    "SettingsSavePlan",
    "SettingsDeletionApproval",
    "SettingsDeletionPlan",
    "plan_settings_deletions",
    "load_settings",
    "validate_settings",
    "prepare_settings_save",
    "save_settings",
]


@dataclass(frozen=True)
class MonitorDraft:
    name: str
    keyword_expression: str
    journals: tuple[JournalConfig, ...]
    date_spec: DateRangeSpec
    output_dir: Path
    log_level: LogLevel | str
    monitor_revision: ContentRevision
    library_revision: ContentRevision
    access_services: tuple[AccessService, ...] = ()
    groups: tuple[str, ...] = ()
    custom_labels: tuple[str, ...] = ()
    institution: InstitutionConfig | None = None
    workflow: WorkflowConfig = WorkflowConfig()
    provider_aliases: dict[str, str] = field(default_factory=dict)
    provider_order: tuple[str, ...] = DEFAULT_PROVIDER_ORDER
    enabled_providers: tuple[str, ...] = ENABLED_PROVIDERS
    crossref_mailto: str = ""
    openalex_key_configured: bool = field(default=False, compare=False)
    openalex_key_revision: str = "missing"
    openalex_key_error: str = field(default="", compare=False)
    openalex_key_action: str = "keep"
    openalex_api_key: SecretStr | None = field(default=None, repr=False)
    pubmed_key_configured: bool = field(default=False, compare=False)
    pubmed_key_revision: str = "missing"
    pubmed_key_error: str = field(default="", compare=False)
    pubmed_key_action: str = "keep"
    pubmed_api_key: SecretStr | None = field(default=None, repr=False)


@dataclass(frozen=True)
class SettingsDeletionPlan:
    services: tuple[AccessService, ...]
    service_members: tuple[tuple[str, tuple[JournalConfig, ...]], ...]

    @property
    def required(self) -> bool:
        return bool(self.services)


@dataclass(frozen=True)
class SettingsDeletionApproval:
    monitor_revision: ContentRevision
    library_revision: ContentRevision
    service_ids: tuple[str, ...]


def plan_settings_deletions(saved: MonitorDraft, proposed: MonitorDraft) -> SettingsDeletionPlan:
    """Derive deleted Services and detached Journals from the saved configuration."""
    remaining = {s.id for s in proposed.access_services}
    removed = tuple(s for s in saved.access_services if s.id not in remaining)
    assigned = {j.key: j.access_service_id for j in proposed.journals}
    members = tuple((s.id, tuple(j for j in saved.journals
                                if j.access_service_id == s.id and j.key in assigned
                                and assigned[j.key] is None)) for s in removed)
    return SettingsDeletionPlan(removed, members)


class SettingsIssueSource(str, Enum):
    MONITOR_CONFIG = "monitor_config"
    LIBRARY = "library"
    VALIDATION = "validation"
    STORAGE = "storage"


@dataclass(frozen=True)
class SettingsIssue:
    source: SettingsIssueSource
    message: str
    field: str | None = None
    path: Path | None = None


@dataclass(frozen=True)
class SettingsLoadResult:
    config_path: Path
    journal_registry: Path
    cover_assets_dir: Path
    draft: MonitorDraft
    issues: tuple[SettingsIssue, ...]


class SettingsValidationOutcome(str, Enum):
    VALID = "VALID"
    INVALID = "INVALID"


@dataclass(frozen=True)
class SettingsValidationResult:
    outcome: SettingsValidationOutcome
    issues: tuple[SettingsIssue, ...]
    config: LoadedConfig | None
    resolved_date_range: ResolvedDateRange | None


class SettingsSaveOutcome(str, Enum):
    SAVED = "SAVED"
    INVALID_DRAFT = "INVALID_DRAFT"
    REVISION_CONFLICT = "REVISION_CONFLICT"
    WRITE_FAILED = "WRITE_FAILED"
    PARTIAL_SAVE = "PARTIAL_SAVE"


@dataclass(frozen=True)
class SettingsSaveResult:
    outcome: SettingsSaveOutcome
    validation: SettingsValidationResult
    state: SettingsLoadResult
    issues: tuple[SettingsIssue, ...]
    library_written: bool
    monitor_written: bool
    monitor_revision: ContentRevision
    library_revision: ContentRevision
    openalex_key_written: bool = False
    pubmed_key_written: bool = False


@dataclass(frozen=True)
class _FileSnapshot:
    revision: ContentRevision
    contents: str | None
    issue: SettingsIssue | None


@dataclass(frozen=True)
class SettingsSavePlan:
    config_path: Path
    requested: MonitorDraft = field(repr=False)
    draft: MonitorDraft
    validation: SettingsValidationResult
    previous_workspace: Path
    workspace_location: WorkspaceLocation
    workspace_database: tuple | None
    protected_paths: tuple[Path, ...]
    monitor_snapshot: _FileSnapshot = field(repr=False)
    monitor_target: str | None = field(repr=False)
    library_target: LibraryState | None


@dataclass(frozen=True)
class _DraftFields:
    name: str
    journal_registry: Path | None
    cover_assets_dir: Path
    keyword_expression: str
    output_dir: Path
    date_spec: DateRangeSpec
    log_level: LogLevel | str
    institution: InstitutionConfig | None = None
    workflow: WorkflowConfig = WorkflowConfig()
    provider_aliases: dict[str, str] = field(default_factory=dict)
    provider_order: tuple[str, ...] = DEFAULT_PROVIDER_ORDER
    enabled_providers: tuple[str, ...] = ENABLED_PROVIDERS
    crossref_mailto: str = ""


def _digest(contents: str) -> str:
    return hashlib.sha256(contents.encode("utf-8")).hexdigest()


def _read_snapshot(
    path: Path,
    *,
    source: SettingsIssueSource,
) -> _FileSnapshot:
    try:
        if any(candidate.is_symlink() for candidate in (path, *path.parents)):
            raise OSError("Settings storage path must not contain a symlink")
        if path.exists() and not path.is_file():
            raise OSError("Settings storage must be a regular file")
        contents = read_text_exact(path)
    except FileNotFoundError:
        return _FileSnapshot(
            revision=ContentRevision(exists=False, digest=None),
            contents=None,
            issue=None,
        )
    except UnicodeError as error:
        try:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            digest = None
        return _FileSnapshot(
            revision=ContentRevision(exists=True, digest=digest),
            contents=None,
            issue=SettingsIssue(
                source=source,
                message=f"file is not valid UTF-8: {error}",
                path=path,
            ),
        )
    except OSError as error:
        return _FileSnapshot(
            revision=ContentRevision(exists=path.exists(), digest=None),
            contents=None,
            issue=SettingsIssue(
                source=source,
                message=f"unable to read file: {error}",
                path=path,
            ),
        )
    return _FileSnapshot(
        revision=ContentRevision(exists=True, digest=_digest(contents)),
        contents=contents,
        issue=None,
    )


def _default_fields(config_path: Path) -> _DraftFields:
    return _DraftFields(
        name=config_path.stem,
        journal_registry=None,
        cover_assets_dir=DEFAULT_COVER_ASSETS_DIR,
        keyword_expression="",
        output_dir=Path("workspace"),
        date_spec=DateRangeSpec(date.today().strftime("%Y-%m"), date.today().strftime("%Y-%m")),
        log_level=LogLevel.INFO,
    )


def _recovery_fields(config_path: Path, raw: Any) -> _DraftFields:
    defaults = _default_fields(config_path)
    if not isinstance(raw, dict):
        return defaults

    name = raw.get("name")
    keyword = raw.get("keyword_expression")
    registry = raw.get("journal_registry")
    covers = raw.get("cover_assets_dir")
    output = raw.get("output_dir")
    log_level = raw.get("log_level")
    try:
        institution = InstitutionConfig.model_validate(raw["institution"]) if raw.get("institution") is not None else None
    except ValueError:
        institution = None  # Never project invalid or sensitive institution data.

    try:
        workflow = WorkflowConfig.model_validate(raw.get("workflow", {}))
    except ValueError:
        workflow = defaults.workflow

    recovered_name = name.strip() if isinstance(name, str) else defaults.name
    recovered_keyword = (
        keyword.strip() if isinstance(keyword, str) else defaults.keyword_expression
    )
    recovered_registry = Path(registry) if isinstance(registry, str) and registry.strip() else None
    recovered_covers = Path(covers) if isinstance(covers, str) and covers.strip() else defaults.cover_assets_dir
    recovered_output = (
        Path(output) if isinstance(output, str) and output.strip() else defaults.output_dir
    )
    if isinstance(log_level, str):
        try:
            recovered_log: LogLevel | str = LogLevel(log_level.upper())
        except ValueError:
            recovered_log = log_level
    else:
        recovered_log = defaults.log_level

    recovered_date = DateRangeSpec(
        raw.get("from_month", defaults.date_spec.from_month),
        raw.get("to_month", defaults.date_spec.to_month),
    )

    return _DraftFields(
        name=recovered_name,
        journal_registry=recovered_registry,
        cover_assets_dir=recovered_covers,
        keyword_expression=recovered_keyword,
        output_dir=recovered_output,
        date_spec=recovered_date,
        log_level=recovered_log,
        institution=institution,
        workflow=workflow,
        provider_order=raw.get("provider_order", defaults.provider_order),
        enabled_providers=raw.get("enabled_providers", defaults.enabled_providers),
        provider_aliases=raw.get("provider_aliases", {}) if isinstance(raw.get("provider_aliases", {}), dict) else {},
        crossref_mailto=raw.get("crossref_mailto", "") if isinstance(raw.get("crossref_mailto", ""), str) else "",
    )


def _monitor_fields(
    config_path: Path,
    snapshot: _FileSnapshot,
) -> tuple[_DraftFields, tuple[SettingsIssue, ...]]:
    if not snapshot.revision.exists:
        return _default_fields(config_path), (
            SettingsIssue(
                source=SettingsIssueSource.MONITOR_CONFIG,
                message="monitor config file is missing",
                path=config_path,
            ),
        )
    if snapshot.contents is None:
        assert snapshot.issue is not None
        return _default_fields(config_path), (snapshot.issue,)

    try:
        raw = yaml.safe_load(snapshot.contents)
    except yaml.YAMLError as error:
        return _default_fields(config_path), (
            SettingsIssue(
                source=SettingsIssueSource.MONITOR_CONFIG,
                message=f"invalid YAML: {error}",
                path=config_path,
            ),
        )

    try:
        definition = parse_monitor_definition(config_path, raw)
    except ConfigurationError as error:
        return _recovery_fields(config_path, raw), (
            SettingsIssue(
                source=SettingsIssueSource.MONITOR_CONFIG,
                message=str(error),
                field=error.field,
                path=config_path,
            ),
        )

    return (
        _DraftFields(
            name=definition.name,
            journal_registry=definition.journal_registry,
            cover_assets_dir=definition.cover_assets_dir,
            keyword_expression=definition.keyword_expression,
            output_dir=definition.output_dir,
            date_spec=definition.date_spec,
            log_level=definition.log_level,
            institution=definition.institution,
            workflow=definition.workflow,
            enabled_providers=definition.enabled_providers,
            provider_order=definition.provider_order, provider_aliases=definition.provider_aliases, crossref_mailto=definition.crossref_mailto,
        ),
        (),
    )


def _read_library(config_path: Path) -> tuple[LibraryState, ContentRevision, SettingsIssue | None]:
    try:
        snapshot = read_user_state(config_path, allow_missing=True)
        return snapshot.state, snapshot.revision, None
    except UserStateError as error:
        issue = SettingsIssue(SettingsIssueSource.LIBRARY, str(error), field=error.field, path=error.path)
        return LibraryState((), (), (), ()), ContentRevision(True, None), issue


def load_settings(config_path: Path) -> SettingsLoadResult:
    """Load an editable Settings state without accepting or initializing it."""

    config_path = config_path.resolve()
    monitor_snapshot = _read_snapshot(config_path, source=SettingsIssueSource.MONITOR_CONFIG)
    fields, monitor_issues = _monitor_fields(config_path, monitor_snapshot)
    registry, covers = library_resource_paths(config_path, fields.journal_registry, fields.cover_assets_dir)
    library, library_revision, library_issue = _read_library(config_path)
    issues = (*monitor_issues, library_issue) if library_issue is not None else monitor_issues

    credentials = {}
    for provider in ("openalex", "pubmed"):
        try:
            key, key_revision = read_credential(config_path, provider=provider)
            configured, error_text = key is not None, ""
            del key
        except OpenAlexCredentialError as error:
            configured, key_revision, error_text = False, "unreadable", str(error)
        credentials.update({f"{provider}_key_configured": configured,
                            f"{provider}_key_revision": key_revision, f"{provider}_key_error": error_text})
    draft = MonitorDraft(
        **credentials,
        name=fields.name,
        keyword_expression=fields.keyword_expression,
        journals=library.journals,
        access_services=library.access_services,
        groups=library.groups,
        custom_labels=library.custom_labels,
        date_spec=fields.date_spec,
        output_dir=fields.output_dir,
        log_level=fields.log_level,
        monitor_revision=monitor_snapshot.revision,
        library_revision=library_revision,
        institution=fields.institution,
        workflow=fields.workflow,
        enabled_providers=fields.enabled_providers,
        provider_order=fields.provider_order, provider_aliases=fields.provider_aliases, crossref_mailto=fields.crossref_mailto,
    )
    return SettingsLoadResult(
        config_path=config_path,
        journal_registry=registry,
        cover_assets_dir=covers,
        draft=draft,
        issues=issues,
    )


def accepted_settings(accepted) -> SettingsLoadResult:
    """Project the accepted editor baseline without reading external edits."""
    browser = accepted.browser
    revision = ContentRevision(True, browser.scope['config_revision'])
    fields, issues = _monitor_fields(browser.config_path, _FileSnapshot(revision, browser.config_contents, None))
    credentials = {}
    for provider, key, key_revision in accepted.credentials:
        unavailable = provider in accepted.unavailable_credentials
        credentials.update({f'{provider}_key_configured': not unavailable and key is not None,
                            f'{provider}_key_revision': 'unreadable' if unavailable else key_revision,
                            f'{provider}_key_error': 'Saved API Key is unavailable.' if unavailable else ''})
    draft = MonitorDraft(name=fields.name, keyword_expression=fields.keyword_expression,
        journals=browser.journals, access_services=browser.services,
        groups=browser.groups, custom_labels=browser.custom_labels, date_spec=fields.date_spec,
        output_dir=fields.output_dir, log_level=fields.log_level, monitor_revision=revision,
        library_revision=browser.revision, institution=fields.institution, workflow=fields.workflow,
        provider_aliases=fields.provider_aliases, provider_order=fields.provider_order,
        enabled_providers=fields.enabled_providers, crossref_mailto=fields.crossref_mailto, **credentials)
    return SettingsLoadResult(browser.config_path, accepted.config.journal_registry,
                              accepted.config.cover_assets_dir, draft, issues)


def _draft_monitor_mapping(
    draft: MonitorDraft,
    *,
    storage_fields: _DraftFields,
) -> dict[str, object]:
    raw: dict[str, object] = {
        "name": draft.name,
        "cover_assets_dir": storage_fields.cover_assets_dir,
        "keyword_expression": draft.keyword_expression,
        "enabled_providers": draft.enabled_providers,
        "provider_order": draft.provider_order,
        "provider_aliases": draft.provider_aliases,
        "crossref_mailto": draft.crossref_mailto,
        "output_dir": draft.output_dir,
        "log_level": draft.log_level,
    }
    if storage_fields.journal_registry is not None:
        raw["journal_registry"] = storage_fields.journal_registry
    raw["from_month"] = draft.date_spec.from_month
    raw["to_month"] = draft.date_spec.to_month
    raw["institution"] = draft.institution
    raw["workflow"] = draft.workflow
    return raw


def validate_settings(
    config_path: Path,
    draft: MonitorDraft,
    *,
    protected_paths=(),
) -> SettingsValidationResult:
    """Validate an unsaved draft using the runtime deterministic rule boundary."""

    config_path = config_path.resolve()
    monitor_snapshot = _read_snapshot(
        config_path,
        source=SettingsIssueSource.MONITOR_CONFIG,
    )
    storage_fields, _ = _monitor_fields(config_path, monitor_snapshot)
    try:
        definition = parse_monitor_definition(
            config_path,
            _draft_monitor_mapping(
                draft,
                storage_fields=storage_fields,
            ),
        )
        for provider in ("openalex", "pubmed"):
            action = getattr(draft, f"{provider}_key_action")
            secret = getattr(draft, f"{provider}_api_key")
            if action not in {"keep", "replace", "clear"}:
                raise ConfigurationError("Invalid API Key action", field=f"{provider}_api_key")
            if action == "replace" and not validate_key(secret.get_secret_value() if secret else None, provider=provider):
                raise ConfigurationError("API Key has an invalid format", field=f"{provider}_api_key")
        validate_access_mapping(draft.journals, draft.access_services)
        config = build_loaded_config(config_path, definition, draft.journals)
        _workspace_selection(config_path, config, protected_paths)
        # New or renamed Journals receive the strict exchange check in verify_journal.
        validate_exchange_journals(config.journals, allow_legacy_names=True)
        validate_entity_mapping(draft.journals, draft.groups, draft.custom_labels)
        resolved = validate_runtime_config(config, today=date.today())
    except ConfigurationError as error:
        return SettingsValidationResult(
            outcome=SettingsValidationOutcome.INVALID,
            issues=(
                SettingsIssue(
                    source=SettingsIssueSource.VALIDATION,
                    message=str(error),
                    field=error.field,
                    path=error.path or config_path,
                ),
            ),
            config=None,
            resolved_date_range=None,
        )
    except SearchExpressionError as error:
        return SettingsValidationResult(
            outcome=SettingsValidationOutcome.INVALID,
            issues=(
                SettingsIssue(
                    source=SettingsIssueSource.VALIDATION,
                    message=str(error),
                    field="keyword_expression",
                    path=config_path,
                ),
            ),
            config=None,
            resolved_date_range=None,
        )
    except SearchBackendError as error:
        return SettingsValidationResult(
            outcome=SettingsValidationOutcome.INVALID,
            issues=(
                SettingsIssue(
                    source=SettingsIssueSource.VALIDATION,
                    message=str(error),
                    field="keyword_expression",
                    path=config_path,
                ),
            ),
            config=None,
            resolved_date_range=None,
        )
    except DateRangeError as error:
        return SettingsValidationResult(
            outcome=SettingsValidationOutcome.INVALID,
            issues=(
                SettingsIssue(
                    source=SettingsIssueSource.VALIDATION,
                    message=str(error),
                    field=error.field,
                    path=config_path,
                ),
            ),
            config=None,
            resolved_date_range=None,
        )

    return SettingsValidationResult(
        outcome=SettingsValidationOutcome.VALID,
        issues=(),
        config=config,
        resolved_date_range=resolved,
    )


def _render_monitor_yaml(
    draft: MonitorDraft,
    *,
    storage_fields: _DraftFields,
) -> str:
    values: dict[str, object] = {
        "name": draft.name,
        "cover_assets_dir": str(storage_fields.cover_assets_dir),
        "keyword_expression": draft.keyword_expression,
        "enabled_providers": list(draft.enabled_providers),
        "provider_order": list(draft.provider_order),
        "provider_aliases": draft.provider_aliases,
        "crossref_mailto": draft.crossref_mailto,
        "output_dir": str(draft.output_dir),
    }
    if storage_fields.journal_registry is not None:
        values["journal_registry"] = str(storage_fields.journal_registry)
    values["from_month"] = draft.date_spec.from_month
    values["to_month"] = draft.date_spec.to_month
    values["log_level"] = (
        draft.log_level.value
        if isinstance(draft.log_level, LogLevel)
        else str(draft.log_level)
    )
    if draft.institution is not None and draft.institution.configured:
        values["institution"] = draft.institution.model_dump(exclude_none=True)
    values["workflow"] = draft.workflow.model_dump(exclude_none=True)
    return yaml.safe_dump(values, sort_keys=False, allow_unicode=True)


def _write_snapshot_target(
    path: Path,
    contents: str,
    snapshot: _FileSnapshot,
) -> None:
    if snapshot.revision.exists:
        if snapshot.contents is None:
            raise CompareReadError("existing file could not be read exactly")
        replace_text_if_unchanged(
            path,
            contents,
            expected_contents=snapshot.contents,
        )
    else:
        create_text_exclusive(path, contents)


def _result_from_state(
    *,
    outcome: SettingsSaveOutcome,
    validation: SettingsValidationResult,
    state: SettingsLoadResult,
    issues: tuple[SettingsIssue, ...],
    library_written: bool,
    monitor_written: bool,
) -> SettingsSaveResult:
    return SettingsSaveResult(
        outcome=outcome,
        validation=validation,
        state=state,
        issues=issues,
        library_written=library_written,
        monitor_written=monitor_written,
        monitor_revision=state.draft.monitor_revision,
        library_revision=state.draft.library_revision,
    )


def save_settings(
    config_path: Path, draft: MonitorDraft, *, client: OpenAlexClient | None = None,
    deletion_approval: SettingsDeletionApproval | None = None, prepared: SettingsSavePlan | None = None,
) -> SettingsSaveResult:
    """Commit prepared inputs under the existing Workspace and revision fences."""
    config_path = config_path.absolute()
    if prepared is None:
        prepared = prepare_settings_save(config_path, draft, client=client, deletion_approval=deletion_approval)
        if isinstance(prepared, SettingsSaveResult):
            return prepared
    elif prepared.config_path != config_path or prepared.requested != draft:
        raise ValueError("Prepared Settings must match the submitted draft and configuration path")
    draft = prepared.draft
    new = prepared.workspace_location.path
    paths = [new]
    try:
        old = resolve_workspace_path(config_path, prepared.previous_workspace)
        config = prepared.validation.config
        inspect_workspace_location(config_path, old, registry=config.journal_registry, covers=config.cover_assets_dir,
                                   protected_paths=prepared.protected_paths)
        paths.append(old)
    except ConfigurationError:
        # A repair may leave invalid configuration text behind. It can never
        # authorize an operation against that old path.
        pass

    def verify_workspace():
        ownership.verify()
        try:
            actual = _workspace_selection(config_path, prepared.validation.config, prepared.protected_paths)
        except ConfigurationError as error:
            raise ContentChangedError(str(error)) from error
        if actual != (prepared.workspace_location, prepared.workspace_database):
            raise ContentChangedError('Workspace directory or Paper database changed during Save')

    try:
        with workspace_path_locks(paths) as ownership:
            if conflict := _credential_conflict(config_path, draft, prepared.validation):
                return conflict
            result = _commit_settings(prepared, verify_workspace=verify_workspace)
            if result.outcome is not SettingsSaveOutcome.SAVED:
                return result
            written = {}
            for provider in _changed_credentials(draft):
                action = getattr(draft, f"{provider}_key_action")
                secret = getattr(draft, f"{provider}_api_key")
                target_key = secret.get_secret_value() if action == "replace" and secret else None
                revision = getattr(draft, f"{provider}_key_revision")
                try:
                    verify_workspace()
                    write_credential(config_path, provider=provider, action=action, key=target_key, revision=revision)
                except (OpenAlexCredentialError, ContentChangedError, CompareReadError, OSError) as error:
                    committed = False
                    try:
                        actual_key, actual_revision = read_credential(config_path, provider=provider)
                        committed = actual_revision != revision and actual_key == target_key
                    except OpenAlexCredentialError:
                        pass
                    written[f"{provider}_key_written"] = committed
                    partial = result.library_written or result.monitor_written or any(written.values())
                    outcome = SettingsSaveOutcome.PARTIAL_SAVE if partial else (
                        SettingsSaveOutcome.REVISION_CONFLICT if isinstance(error, ContentChangedError) else SettingsSaveOutcome.WRITE_FAILED)
                    return replace(result, outcome=outcome, state=load_settings(config_path), **written,
                        issues=(SettingsIssue(SettingsIssueSource.STORAGE,
                            f"{provider} API Key save did not finish; reload and reconcile Settings", field=f"{provider}_api_key"),))
                written[f"{provider}_key_written"] = True
            return replace(result, state=load_settings(config_path), **written)

    except (CompareReadError, ContentChangedError, OSError) as error:
        invalid_path = isinstance(error, OSError) and error.errno in (errno.ELOOP, errno.ENOTDIR)
        return _result_from_state(
            outcome=SettingsSaveOutcome.INVALID_DRAFT if invalid_path else SettingsSaveOutcome.WRITE_FAILED,
            validation=prepared.validation,
            state=load_settings(config_path),
            issues=(SettingsIssue(SettingsIssueSource.STORAGE, f"Workspace path change refused: {error}"),),
            library_written=False, monitor_written=False,
        )


def _changed_credentials(draft: MonitorDraft) -> tuple[str, ...]:
    return tuple(provider for provider in ("openalex", "pubmed")
                 if getattr(draft, f"{provider}_key_action") != "keep")


def _credential_conflict(config_path: Path, draft: MonitorDraft,
                         validation: SettingsValidationResult) -> SettingsSaveResult | None:
    for provider in _changed_credentials(draft):
        try:
            _, actual = read_credential(config_path, provider=provider)
            if actual != getattr(draft, f"{provider}_key_revision"):
                raise ContentChangedError("Credentials changed; reload Settings")
        except (OpenAlexCredentialError, ContentChangedError) as error:
            return _result_from_state(outcome=SettingsSaveOutcome.REVISION_CONFLICT,
                validation=validation, state=load_settings(config_path),
                issues=(SettingsIssue(SettingsIssueSource.STORAGE, str(error), field=f"{provider}_api_key"),),
                library_written=False, monitor_written=False)
    return None


def prepare_settings_save(
    config_path: Path,
    draft: MonitorDraft,
    *, client: OpenAlexClient | None = None, deletion_approval: SettingsDeletionApproval | None = None,
    protected_paths=(),
) -> SettingsSavePlan | SettingsSaveResult:
    """Resolve the exact write targets without Settings or Workspace locks."""

    config_path = config_path.absolute()
    requested = draft
    validation = validate_settings(config_path, draft, protected_paths=protected_paths)
    if validation.outcome is SettingsValidationOutcome.INVALID:
        state = load_settings(config_path)
        return _result_from_state(
            outcome=SettingsSaveOutcome.INVALID_DRAFT,
            validation=validation,
            state=state,
            issues=validation.issues,
            library_written=False,
            monitor_written=False,
        )

    stored_state = load_settings(config_path)
    if conflict := _credential_conflict(config_path, draft, validation):
        return conflict

    monitor_snapshot = _read_snapshot(
        config_path,
        source=SettingsIssueSource.MONITOR_CONFIG,
    )
    _, library_revision, library_issue = _read_library(config_path)
    read_issues = tuple(
        issue
        for issue in (monitor_snapshot.issue, library_issue)
        if issue is not None
    )
    if read_issues:
        state = load_settings(config_path)
        return _result_from_state(
            outcome=SettingsSaveOutcome.WRITE_FAILED,
            validation=validation,
            state=state,
            issues=read_issues,
            library_written=False,
            monitor_written=False,
        )

    if (
        monitor_snapshot.revision != draft.monitor_revision
        or library_revision != draft.library_revision
        or stored_state.draft.monitor_revision != draft.monitor_revision
        or stored_state.draft.library_revision != draft.library_revision
    ):
        state = load_settings(config_path)
        return _result_from_state(
            outcome=SettingsSaveOutcome.REVISION_CONFLICT,
            validation=validation,
            state=state,
            issues=(
                SettingsIssue(
                    source=SettingsIssueSource.STORAGE,
                    message="Settings files changed after they were opened",
                ),
            ),
            library_written=False,
            monitor_written=False,
        )

    storage_fields, _ = _monitor_fields(config_path, monitor_snapshot)
    library_unchanged = (
        (draft.journals, draft.access_services, draft.groups, draft.custom_labels)
        == (stored_state.draft.journals, stored_state.draft.access_services,
            stored_state.draft.groups, stored_state.draft.custom_labels)
    )
    # 缺失的 Monitor 可以由用户明确提交的有效 Draft 首次创建；
    # 已存在但损坏的 Monitor，以及任何 Journal/Mapping 问题都不能借此覆盖。
    blocking_issues = tuple(
        issue for issue in stored_state.issues
        if not (
            not monitor_snapshot.revision.exists
            and issue.source is SettingsIssueSource.MONITOR_CONFIG
            and issue.message == "monitor config file is missing"
        )
    )
    try:
        if blocking_issues:
            raise ConfigurationError("Settings storage has unresolved issues; reload or repair explicitly")
        deletion_plan = plan_settings_deletions(stored_state.draft, draft)
        if deletion_plan.required:
            expected = SettingsDeletionApproval(
                draft.monitor_revision, draft.library_revision,
                tuple(s.id for s in deletion_plan.services),
            )
            if deletion_approval != expected:
                raise ConfigurationError("Deletion requires current Settings Preview/Confirm",
                                         field="access_services")
    except ConfigurationError as error:
        return _result_from_state(
            outcome=SettingsSaveOutcome.INVALID_DRAFT, validation=validation,
            state=stored_state,
            issues=(SettingsIssue(SettingsIssueSource.LIBRARY, str(error),
                                  field=error.field, path=user_state_path(config_path)),),
            library_written=False, monitor_written=False,
        )

    try:
        if not library_unchanged:
            draft = _resolve_settings_targets(draft, stored_state, client)
            validation = validate_settings(config_path, draft, protected_paths=protected_paths)
        if validation.outcome is SettingsValidationOutcome.INVALID:
            raise ConfigurationError("; ".join(i.message for i in validation.issues))
        if validation.config is not None:
            draft = replace(draft, institution=validation.config.institution,
                            workflow=validation.config.workflow)
        location, database = _workspace_selection(config_path, validation.config, protected_paths)
    except (ConfigurationError, OpenAlexError, ValueError) as error:
        return _result_from_state(
            outcome=SettingsSaveOutcome.INVALID_DRAFT, validation=validation,
            state=load_settings(config_path),
            issues=(SettingsIssue(SettingsIssueSource.VALIDATION, str(error)),),
            library_written=False, monitor_written=False,
        )

    # Provider work is transient. Recheck BOTH original revisions before any write.
    monitor_snapshot = _read_snapshot(config_path, source=SettingsIssueSource.MONITOR_CONFIG)
    _, library_revision, _ = _read_library(config_path)
    if monitor_snapshot.revision != draft.monitor_revision or library_revision != draft.library_revision:
        return _result_from_state(
            outcome=SettingsSaveOutcome.REVISION_CONFLICT, validation=validation,
            state=load_settings(config_path),
            issues=(SettingsIssue(SettingsIssueSource.STORAGE, "Settings files changed during metadata resolution"),),
            library_written=False, monitor_written=False,
        )
    library_changed = (
        not draft.library_revision.exists
        or (draft.journals, draft.access_services, draft.groups, draft.custom_labels)
        != (stored_state.draft.journals, stored_state.draft.access_services,
            stored_state.draft.groups, stored_state.draft.custom_labels)
    )
    monitor_changed = (not monitor_snapshot.revision.exists
        or _draft_monitor_mapping(draft, storage_fields=storage_fields)
        != _draft_monitor_mapping(stored_state.draft, storage_fields=storage_fields))

    return SettingsSavePlan(
        config_path=config_path,
        requested=requested,
        draft=draft,
        validation=validation,
        previous_workspace=stored_state.draft.output_dir,
        workspace_location=location,
        workspace_database=database,
        protected_paths=tuple(protected_paths),
        monitor_snapshot=monitor_snapshot,
        monitor_target=_render_monitor_yaml(draft, storage_fields=storage_fields) if monitor_changed else None,
        library_target=LibraryState(draft.journals, draft.groups, draft.custom_labels, draft.access_services)
        if library_changed else None,
    )


def _workspace_selection(config_path, config, protected_paths):
    location = inspect_workspace_location(config_path, config.output_dir, registry=config.journal_registry,
                                          covers=config.cover_assets_dir, protected_paths=protected_paths)
    return location, validate_workspace_contents(location)


def _commit_settings(plan: SettingsSavePlan, *, verify_workspace) -> SettingsSaveResult:
    config_path, draft, validation = plan.config_path, plan.draft, plan.validation
    monitor_snapshot, monitor_target = plan.monitor_snapshot, plan.monitor_target
    library_changed, monitor_changed = plan.library_target is not None, monitor_target is not None
    if (_read_snapshot(config_path, source=SettingsIssueSource.MONITOR_CONFIG).revision != draft.monitor_revision
            or _read_library(config_path)[1] != draft.library_revision):
        return _result_from_state(
            outcome=SettingsSaveOutcome.REVISION_CONFLICT, validation=validation,
            state=load_settings(config_path),
            issues=(SettingsIssue(SettingsIssueSource.STORAGE, "Settings files changed after Save preparation"),),
            library_written=False, monitor_written=False,
        )

    try:
        verify_workspace()
        # State-only Save still checks the monitor revision at the actual write boundary.
        if library_changed and _read_snapshot(
            config_path, source=SettingsIssueSource.MONITOR_CONFIG,
        ).revision != draft.monitor_revision:
            raise ContentChangedError("monitor config changed before Library write")
        if library_changed:
            compare_write_user_state(config_path, plan.library_target, draft.library_revision)
    except (ContentChangedError, FileExistsError) as error:
        state = load_settings(config_path)
        return _result_from_state(
            outcome=SettingsSaveOutcome.REVISION_CONFLICT,
            validation=validation,
            state=state,
            issues=(
                SettingsIssue(
                    source=SettingsIssueSource.STORAGE,
                    message=f"Settings revision conflict before Library write: {error}",
                ),
            ),
            library_written=False,
            monitor_written=False,
        )
    except (CompareReadError, OSError, UserStateError) as error:
        state = load_settings(config_path)
        # A storage error can follow commit; reload the scope to report the actual result.
        committed = library_changed and not state.issues and (
            state.draft.journals, state.draft.groups, state.draft.custom_labels, state.draft.access_services
        ) == (draft.journals, draft.groups, draft.custom_labels, draft.access_services)
        return _result_from_state(
            outcome=SettingsSaveOutcome.PARTIAL_SAVE if committed else SettingsSaveOutcome.WRITE_FAILED,
            validation=validation,
            state=state,
            issues=(
                SettingsIssue(
                    source=SettingsIssueSource.LIBRARY,
                    message=f"unable to finish Library write: {error}",
                    path=user_state_path(config_path),
                ),
            ),
            library_written=committed,
            monitor_written=False,
        )

    try:
        verify_workspace()
        if not library_changed and _read_library(config_path)[1] != draft.library_revision:
            raise ContentChangedError("Library changed before monitor configuration write")
        if monitor_changed:
            _write_snapshot_target(config_path, monitor_target, monitor_snapshot)
    except (ContentChangedError, FileExistsError) as error:
        state = load_settings(config_path)
        return _result_from_state(
            outcome=SettingsSaveOutcome.PARTIAL_SAVE if library_changed else SettingsSaveOutcome.REVISION_CONFLICT,
            validation=validation,
            state=state,
            issues=(
                SettingsIssue(
                    source=SettingsIssueSource.MONITOR_CONFIG,
                    message=f"monitor config changed before it could be written: {error}",
                    path=config_path,
                ),
            ),
            library_written=library_changed,
            monitor_written=False,
        )
    except (CompareReadError, OSError) as error:
        state = load_settings(config_path)
        committed = monitor_changed and state.draft.monitor_revision.digest == _digest(monitor_target)
        return _result_from_state(
            outcome=SettingsSaveOutcome.PARTIAL_SAVE if library_changed or committed else SettingsSaveOutcome.WRITE_FAILED,
            validation=validation,
            state=state,
            issues=(
                SettingsIssue(
                    source=SettingsIssueSource.MONITOR_CONFIG,
                    message=f"unable to finish monitor config write: {error}",
                    path=config_path,
                ),
            ),
            library_written=library_changed,
            monitor_written=committed,
        )

    state = load_settings(config_path)
    return _result_from_state(
        outcome=SettingsSaveOutcome.SAVED,
        validation=validation,
        state=state,
        issues=state.issues,
        library_written=library_changed,
        monitor_written=monitor_changed,
    )


def _resolve_settings_targets(draft: MonitorDraft, stored: SettingsLoadResult,
                              client: OpenAlexClient | None) -> MonitorDraft:
    saved = {(journal.issn, journal.eissn): journal for journal in stored.draft.journals}
    from allfold.application.carsi_catalog import validate_carsi_service, CatalogError
    old_services = {service.id: service for service in stored.draft.access_services}
    services = []
    for service in draft.access_services:
        old = old_services.get(service.id)
        if service.access_method == "carsi" and service != old:
            try:
                resource = validate_carsi_service(service.name)
            except CatalogError as error:
                raise ConfigurationError(str(error), field="access_services") from error
            service = service.model_copy(update={"access_url": resource.access_url})
        elif service.access_method == "manual" and service != old and not service.access_url:
            raise ConfigurationError("Manual Service requires a public HTTP(S) URL", field="access_services")
        services.append(service)
    journals = []
    for journal in draft.journals:
        old = saved.get((journal.issn, journal.eissn))
        if old is not None and journal.name == old.name:
            journals.append(journal)
        else:
            journals.append(verify_journal(stored.journal_registry, journal, client=client))
    return replace(draft, journals=tuple(journals), access_services=tuple(services))
