"""Project configuration, Library entities and Research Scope exchange."""

from __future__ import annotations

import re
import unicodedata
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import Path
from threading import TIMEOUT_MAX
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator, model_validator

from allfold.identifiers import normalize_journal_issn
from allfold.source_identity import OpenAlexSource
from allfold.url_safety import normalize_public_http_url

NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BUNDLED_JOURNAL_REGISTRY = PROJECT_ROOT / "resources" / "journal-registry.sqlite"
DEFAULT_COVER_ASSETS_DIR = Path("journal-assets")


class ConfigurationError(ValueError):
    """A user-facing configuration error with file and field context."""

    def __init__(
        self,
        message: str,
        *,
        field: str | None = None,
        path: Path | None = None,
    ) -> None:
        super().__init__(message)
        self.field = field
        self.path = path


class LogLevel(str, Enum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


DEFAULT_PROVIDER_ORDER = ("pubmed", "openalex", "europe_pmc", "crossref", "arxiv", "biorxiv", "medrxiv", "wos")
_RETIRED_MONITOR_FIELDS = frozenset({"keyword_expression", "from_month", "to_month", "enabled_providers"})


def validate_provider_order(value) -> tuple[str, ...]:
    if (not isinstance(value, (list, tuple)) or len(value) != len(DEFAULT_PROVIDER_ORDER)
            or any(not isinstance(item, str) for item in value)
            or set(value) != set(DEFAULT_PROVIDER_ORDER)):
        raise ValueError("provider_order must contain all supported Providers exactly once")
    return tuple(value)


class JournalConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    name: NonEmptyStr
    issn: str | None = None
    eissn: str | None = None
    access_service_id: str | None = None
    openalex_source_id: str | None = Field(default=None, exclude_if=lambda value: value is None)

    @field_validator("issn", "eissn")
    @classmethod
    def normalize_identity(cls, value: str | None) -> str | None:
        return normalize_journal_issn(value) if value else None

    @field_validator("access_service_id")
    @classmethod
    def normalize_service_id(cls, value: str | None) -> str | None:
        return validate_access_service_id(value) if value else None

    @field_validator("openalex_source_id")
    @classmethod
    def normalize_source_id(cls, value: str | None) -> str | None:
        return OpenAlexSource(source_id=value).source_id if value is not None else None

    @model_validator(mode="after")
    def require_identifier(self):
        if not self.identifiers:
            raise ValueError("Journal requires at least one ISSN or eISSN")
        return self

    @property
    def key(self) -> str:
        return self.issn or self.eissn

    @property
    def identifiers(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(i for i in (self.issn, self.eissn) if i))


def validate_access_service_id(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"svc_[0-9a-f]{32}", value):
        raise ValueError("Service ID must be svc_ followed by 32 lowercase hexadecimal digits")
    return value


class AccessService(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    name: NonEmptyStr
    access_url: str | None = None
    access_method: Literal["carsi", "manual"] = "carsi"

    @classmethod
    def create(cls, name: str, access_url: str | None = None, *,
               access_method: Literal["carsi", "manual"] = "carsi") -> AccessService:
        return cls(id="svc_" + uuid.uuid4().hex, name=name, access_url=access_url,
                   access_method=access_method)

    @field_validator("id")
    @classmethod
    def normalize_identity(cls, value: str) -> str:
        return validate_access_service_id(value)

    @field_validator("access_url")
    @classmethod
    def normalize_url(cls, value: str | None) -> str | None:
        return normalize_public_http_url(value)


class InstitutionConfig(BaseModel):
    """Public preparation context only; never a route or access proof."""

    model_config = ConfigDict(extra="forbid", frozen=True, revalidate_instances="always")
    name: str | None = None
    idp_entity_id: str | None = None
    use_shibboleth: bool = False
    product_tenant_id: str | None = None
    gale_location_id: str | None = None
    institution_resource_url: str | None = None

    @field_validator("name", "idp_entity_id", "product_tenant_id", "gale_location_id",
                     "institution_resource_url", mode="before")
    @classmethod
    def optional_public_text(cls, value: Any) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("must be public text")
        if any(unicodedata.category(c).startswith("C") for c in value):
            raise ValueError("control and invisible characters are forbidden")
        return value.strip() or None

    @field_validator("name")
    @classmethod
    def public_name(cls, value: str | None) -> str | None:
        if value is not None and (len(value) > 120 or not all(
            unicodedata.category(c)[0] in "LNM" or c in " .,'()-_（）" for c in value
        )):
            raise ValueError("use at most 120 letters, numbers, spaces or name punctuation")
        return value

    @property
    def configured(self) -> bool:
        return any((self.name, self.idp_entity_id, self.use_shibboleth, self.product_tenant_id,
                    self.gale_location_id, self.institution_resource_url))

    @field_validator("product_tenant_id", "gale_location_id")
    @classmethod
    def public_identifier(cls, value: str | None) -> str | None:
        if value is not None and len(value) > 512:
            raise ValueError("use at most 512 characters")
        return value

    @field_validator("institution_resource_url")
    @classmethod
    def public_resource_url(cls, value: str | None) -> str | None:
        if value is not None and len(value) > 4096:
            raise ValueError("use at most 4096 characters")
        return normalize_public_http_url(value)

    @field_validator("idp_entity_id")
    @classmethod
    def public_entity_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if len(value) > 512:
            raise ValueError("use a public HTTPS entity ID or URN, at most 512 characters")
        if re.fullmatch(r"urn:[A-Za-z0-9][A-Za-z0-9._-]*:[A-Za-z0-9._:-]+", value):
            return value
        normalize_public_http_url(value)
        parsed = urlsplit(value)
        if (parsed.scheme != "https" or parsed.query or parsed.fragment
                or any(c in value for c in "?%#<>'\"")):
            raise ValueError("entity ID must use HTTPS without query, fragment or encoded payload")
        return value


class DiagnosticsConfig(BaseModel):
    """Startup storage budgets shared by the diagnostic writers."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    history_bytes: int = Field(default=1024 * 1024, strict=True, ge=2048, le=2**53 - 1)
    file_bytes: int = Field(default=1024 * 1024, strict=True, ge=1024, le=2**53 - 1)
    files: int = Field(default=4, strict=True, ge=1, le=2**53 - 1)


WORKFLOW_CONCURRENCY_FIELDS = (
    "managed_page_service_limit", "managed_page_global_limit",
)


# Browser durations may go directly to a Node millisecond timer.
_NODE_TIMER_SECONDS = 2_147_483_647 / 1000
_JS_SAFE_INTEGER = 2**53 - 1
_Seconds = Annotated[float, Field(strict=True, gt=0, le=TIMEOUT_MAX)]
_BrowserSeconds = Annotated[float, Field(strict=True, ge=0.001, le=_NODE_TIMER_SECONDS)]


class ProviderHTTPConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    connect_seconds: _Seconds = 30
    read_seconds: _Seconds = 30
    attempts: int = Field(default=3, strict=True, ge=1)
    recovery_seconds: _Seconds = 90


class WorkflowConfig(BaseModel):
    """Resource budgets for execution, Browser admission and transport."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    managed_page_service_limit: int = Field(default=4, strict=True, ge=3, le=_JS_SAFE_INTEGER)
    managed_page_global_limit: int = Field(default=16, strict=True, ge=4, le=_JS_SAFE_INTEGER)
    user_page_limit: int = Field(default=16, strict=True, ge=1, le=_JS_SAFE_INTEGER)
    scheduler_limit: int = Field(default=4, strict=True, ge=1)
    scheduler_group_limit: int = Field(default=2, strict=True, ge=1)
    metadata_execution_seconds: _Seconds = 600
    body_execution_seconds: _Seconds = 600
    short_query_seconds: _BrowserSeconds = 30
    browser_task_seconds: _BrowserSeconds = 600
    page_load_seconds: _BrowserSeconds = 85
    cover_request_seconds: _BrowserSeconds = 20
    browser_refresh_attempts: int = Field(default=2, strict=True, ge=0, le=_JS_SAFE_INTEGER)
    browser_refresh_delay_seconds: _BrowserSeconds = 0.350
    browser_rate_limit_delay_seconds: _BrowserSeconds = 1
    provider_http: ProviderHTTPConfig = ProviderHTTPConfig()
    supplement_request_seconds: _Seconds = 10
    supplement_redirects: int = Field(default=8, strict=True, ge=0)

    @model_validator(mode="after")
    def validate_scheduler(self):
        if self.scheduler_group_limit > self.scheduler_limit:
            raise ValueError("Scheduler group concurrency cannot exceed total concurrency")
        return self

    def page_limits(self) -> dict[str, int]:
        return {"global_limit": self.managed_page_global_limit, "service_limit": self.managed_page_service_limit,
                "user_limit": self.user_page_limit}

    def browser_timing(self) -> dict[str, int]:
        return {
            "task_ms": round(self.browser_task_seconds * 1000),
            "page_load_ms": round(self.page_load_seconds * 1000),
            "short_query_ms": round(self.short_query_seconds * 1000),
            "cover_request_ms": round(self.cover_request_seconds * 1000),
            "refresh_attempts": self.browser_refresh_attempts,
            "refresh_delay_ms": round(self.browser_refresh_delay_seconds * 1000),
            "rate_limit_delay_ms": round(self.browser_rate_limit_delay_seconds * 1000),
        }

    @model_validator(mode="before")
    @classmethod
    def discard_retired_limits(cls, value):
        if isinstance(value, dict):
            return {key: item for key, item in value.items() if key not in ("prepare_service_concurrency", "pdf_concurrency")}
        return value


DEFAULT_WORKFLOW = WorkflowConfig()


class _Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: NonEmptyStr | None = None
    journal_registry: Path | None = None
    cover_assets_dir: Path = DEFAULT_COVER_ASSETS_DIR
    output_dir: Path | None = None
    log_level: LogLevel = LogLevel.INFO
    institution: InstitutionConfig | None = None
    workflow: WorkflowConfig = DEFAULT_WORKFLOW
    diagnostics: DiagnosticsConfig = DiagnosticsConfig()
    provider_aliases: dict[str, str] = Field(default_factory=dict)
    provider_order: tuple[str, ...] = DEFAULT_PROVIDER_ORDER
    crossref_mailto: str = ""

    @field_validator("provider_order", mode="before")
    @classmethod
    def valid_provider_order(cls, value):
        return validate_provider_order(value)

    @field_validator("provider_aliases")
    @classmethod
    def valid_aliases(cls, value):
        if set(value) - set(DEFAULT_PROVIDER_ORDER):
            raise ValueError("Unknown Provider ID")
        if any(not alias.strip() or len(alias) > 120 or any(ord(c) < 32 for c in alias) for alias in value.values()):
            raise ValueError("Provider aliases must contain 1 to 120 printable characters")
        return {key: alias.strip() for key, alias in value.items()}

    @field_validator("crossref_mailto")
    @classmethod
    def valid_contact(cls, value):
        if value and (not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value) or len(value) > 254):
            raise ValueError("Enter a valid Crossref contact email")
        return value

    @field_validator("institution")
    @classmethod
    def empty_institution(cls, value: InstitutionConfig | None) -> InstitutionConfig | None:
        return value if value is not None and value.configured else None

    @field_validator(
        "name",
        "journal_registry",
        "cover_assets_dir",
        "output_dir",
        "log_level",
        mode="before",
    )
    @classmethod
    def reject_explicit_null(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("must not be null")
        return value

    @field_validator("journal_registry", "cover_assets_dir")
    @classmethod
    def valid_resource_path(cls, value: Path | None) -> Path | None:
        if value is not None and (not value.name or '..' in value.parts):
            raise ValueError("must name a resource without parent traversal")
        return value

    @field_validator("log_level", mode="before")
    @classmethod
    def normalize_log_level(cls, value: Any) -> Any:
        return value.upper() if isinstance(value, str) else value


@dataclass(frozen=True)
class LoadedConfig:
    name: str
    journal_registry: Path
    cover_assets_dir: Path
    output_dir: Path
    log_level: LogLevel
    journals: tuple[JournalConfig, ...]
    institution: InstitutionConfig | None = None
    workflow: WorkflowConfig = DEFAULT_WORKFLOW
    diagnostics: DiagnosticsConfig = DiagnosticsConfig()
    provider_aliases: dict[str, str] = field(default_factory=dict)
    provider_order: tuple[str, ...] = DEFAULT_PROVIDER_ORDER
    crossref_mailto: str = ""
    user_state_revision: str | None = None


@dataclass(frozen=True)
class ApplicationDefinition:
    """Validated application fields before config-relative paths are resolved."""

    name: str
    journal_registry: Path | None
    cover_assets_dir: Path
    output_dir: Path
    log_level: LogLevel
    institution: InstitutionConfig | None = None
    workflow: WorkflowConfig = DEFAULT_WORKFLOW
    diagnostics: DiagnosticsConfig = DiagnosticsConfig()
    provider_aliases: dict[str, str] = field(default_factory=dict)
    provider_order: tuple[str, ...] = DEFAULT_PROVIDER_ORDER
    crossref_mailto: str = ""


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as error:
        raise ConfigurationError(f"{path}: unable to read file: {error}") from error


def _journal_error(
    message: str,
    *,
    path: Path | None = None,
    line_number: int | None = None,
) -> ConfigurationError:
    if path is not None and line_number is not None:
        rendered = f"{path}:{line_number}: {message}"
    elif path is not None:
        rendered = f"{path}: {message}"
    else:
        rendered = message
    return ConfigurationError(rendered, field="journals", path=path)


def validate_journal_configs(
    journals: Sequence[JournalConfig],
    *,
    path: Path | None = None,
    line_numbers: Sequence[int] | None = None,
) -> tuple[JournalConfig, ...]:
    """Validate and normalize the shared journal-domain constraints."""

    if line_numbers is not None and len(line_numbers) != len(journals):
        raise ValueError("line_numbers must correspond to journals")

    identities: dict[str, int | None] = {}
    normalized: list[JournalConfig] = []
    for index, journal in enumerate(journals):
        line_number = line_numbers[index] if line_numbers is not None else None
        try:
            item = JournalConfig.model_validate(journal.model_dump())
        except ValueError as error:
            raise _journal_error(str(error), path=path, line_number=line_number) from error
        for identifier in item.identifiers:
            if identifier in identities:
                first = identities[identifier]
                suffix = f"; first seen at line {first}" if first is not None else ""
                raise _journal_error(f"duplicate or conflicting ISSN/eISSN {identifier!r}{suffix}",
                                     path=path, line_number=line_number)
            identities[identifier] = line_number
        normalized.append(item)
    return tuple(normalized)


def validate_exchange_journals(journals: Sequence[JournalConfig], *, allow_legacy_names: bool = False) -> None:
    """Validate Journal fields used in the Research Scope exchange format."""

    for journal in journals:
        # Earlier Library rows allowed Unicode line separators in Journal names.
        name = journal.name
        safe = _markdown_cell_safe(name) if allow_legacy_names else _single_line_markdown_cell(name)
        if not safe:
            raise ConfigurationError(
                f"journal name {name!r} cannot be represented in the current Markdown journal table", field="journals")


def saveable_journal_name(name: str) -> bool:
    """Allow a Registry title only if the saved Journal and Scope can preserve it verbatim."""
    return bool(name) and name == name.strip() and _single_line_markdown_cell(name)


def _single_line_markdown_cell(value: str) -> bool:
    return _markdown_cell_safe(value) and value.splitlines() == [value]


def _markdown_cell_safe(value: str) -> bool:
    return (
        "|" not in value
        and "\n" not in value
        and "\r" not in value
        and all(not unicodedata.category(char).startswith("C") for char in value)
    )


def _format_validation_error(path: Path, error: ValidationError) -> ConfigurationError:
    detail = error.errors()[0]
    field = ".".join(str(part) for part in detail["loc"]) or "configuration"
    return ConfigurationError(
        f"{path}: field {field!r}: {detail['msg']}",
        field=field,
        path=path,
    )


def resolve_workspace_path(config_path: Path, value: Path) -> Path:
    """Resolve relative to the saved configuration without following Workspace links."""
    candidate = config_path.parent / value
    if not value.name.strip() or ".." in value.parts or "\x00" in str(value) or candidate.anchor != "/":
        raise ConfigurationError(
            "Workspace must name a directory without parent traversal",
            field="output_dir", path=config_path,
        )
    return candidate


def library_resource_paths(config_path: Path, journal_registry: Path | None,
                           cover_assets_dir: Path) -> tuple[Path, Path]:
    """Resolve configuration-relative resources without following links."""
    registry = (config_path.parent / journal_registry).absolute() if journal_registry else BUNDLED_JOURNAL_REGISTRY
    covers = (config_path.parent / cover_assets_dir).absolute()
    return registry, covers


def parse_application_definition(path: Path, raw: Any) -> ApplicationDefinition:
    """Validate application fields and apply config-file defaults without I/O."""

    path = path.resolve()
    if not isinstance(raw, dict):
        raise ConfigurationError(
            f"{path}: configuration must be a YAML mapping",
            path=path,
        )

    # Existing application YAML may still carry retired search inputs. They have no runtime state.
    application = {key: value for key, value in raw.items() if key not in _RETIRED_MONITOR_FIELDS}
    try:
        settings = _Settings.model_validate(application)
    except ValidationError as error:
        raise _format_validation_error(path, error) from error

    return ApplicationDefinition(
        name=settings.name if settings.name is not None else path.stem,
        journal_registry=settings.journal_registry,
        cover_assets_dir=settings.cover_assets_dir,
        output_dir=(
            settings.output_dir
            if settings.output_dir is not None
            else Path("workspace")
        ),
        log_level=settings.log_level,
        institution=settings.institution,
        workflow=settings.workflow,
        diagnostics=settings.diagnostics,
        provider_order=settings.provider_order, provider_aliases=settings.provider_aliases, crossref_mailto=settings.crossref_mailto,
    )


def build_loaded_config(
    path: Path,
    definition: ApplicationDefinition,
    journals: Sequence[JournalConfig],
) -> LoadedConfig:
    """Resolve paths and journal-domain rules into the runtime config model."""

    path = path.resolve()
    normalized_journals = validate_journal_configs(journals)
    registry, covers = library_resource_paths(path, definition.journal_registry, definition.cover_assets_dir)
    if path.is_relative_to(PROJECT_ROOT):
        for field, resource in (("journal_registry", registry), ("cover_assets_dir", covers)):
            if not resource.resolve().is_relative_to(PROJECT_ROOT):
                raise ConfigurationError(f"{field} must stay inside the project", field=field, path=path)
    return LoadedConfig(
        name=definition.name,
        journal_registry=registry,
        cover_assets_dir=covers,
        output_dir=resolve_workspace_path(path, definition.output_dir),
        log_level=definition.log_level,
        journals=normalized_journals,
        institution=definition.institution,
        workflow=definition.workflow,
        diagnostics=definition.diagnostics,
        provider_order=definition.provider_order, provider_aliases=definition.provider_aliases, crossref_mailto=definition.crossref_mailto,
    )


def load_config(path: Path, *, contents: str | None = None, read_only: bool = False) -> LoadedConfig:
    path = path.resolve()
    if contents is None:
        contents = _read_text(path)
    try:
        raw = yaml.safe_load(contents)
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None)
        location = f":{mark.line + 1}:{mark.column + 1}" if mark is not None else ""
        raise ConfigurationError(
            f"{path}{location}: invalid YAML: {error}",
            path=path,
        ) from error

    definition = parse_application_definition(path, raw)
    config = build_loaded_config(path, definition, ())
    from allfold.persistence.user_state import load_user_state
    snapshot = load_user_state(path, read_only=read_only)
    return replace(config, journals=snapshot.state.journals, user_state_revision=snapshot.revision.digest)


def validate_access_services(services: Sequence[AccessService]) -> tuple[AccessService, ...]:
    normalized: list[AccessService] = []
    identities: set[str] = set()
    names: set[str] = set()
    for service in services:
        try:
            item = AccessService.model_validate(service.model_dump())
        except ValueError as error:
            raise ConfigurationError(str(error), field="access_services") from error
        name_key = item.name.strip().casefold()
        if item.id in identities:
            raise ConfigurationError(f"duplicate Access Service ID {item.id}", field="access_services")
        if name_key in names:
            raise ConfigurationError(f"conflicting Access Service name {item.name!r}", field="access_services")
        if any(not _markdown_cell_safe(value) for value in (item.name, item.access_url) if value is not None):
            raise ConfigurationError("Access Service content cannot be represented in Markdown", field="access_services")
        identities.add(item.id)
        names.add(name_key)
        normalized.append(item)
    return tuple(normalized)


def validate_access_mapping(journals: Sequence[JournalConfig], services: Sequence[AccessService]) -> None:
    identities = {service.id for service in validate_access_services(services)}
    for journal in validate_journal_configs(journals):
        if journal.access_service_id is not None and journal.access_service_id not in identities:
            raise ConfigurationError(
                f"Journal {journal.key} references unknown Access Service {journal.access_service_id}",
                field="access_services",
            )


class ConfiguredSource(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    identity: OpenAlexSource
    name: NonEmptyStr
    source_type: NonEmptyStr | None = None


CategoryValues = Annotated[
    tuple[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)], ...],
    Field(max_length=100),
]


@dataclass(frozen=True)
class LibraryState:
    journals: tuple[JournalConfig, ...] = ()
    access_services: tuple[AccessService, ...] = ()
    sources: tuple[ConfiguredSource, ...] = ()
    platform_categories: tuple[tuple[str, tuple[str, ...]], ...] = ()


def configured_journal_issns(journals: Sequence[JournalConfig]) -> frozenset[str]:
    return frozenset(issn for journal in journals for issn in journal.identifiers)
