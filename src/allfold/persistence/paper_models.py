"""Shared Paper, research, and task authority values."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import re
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import ConfigDict, Field, StrictInt, StringConstraints, field_validator

from allfold.source_identity import PreprintPlatform, SerialSource, SourceIdentity, reliable_serial_identifiers
from allfold.identifiers import normalize_external_id, strong_identifiers
from allfold.pdf_facts import PdfDiscoveryFacts, discovery_facts_from_records, merge_discovery_facts
from allfold.paper_dates import date_value
from allfold.models import (
    Author, CanonicalPaper, CitationCount, DomainModel, EvidenceDate, EvidenceDateKind, ExternalIds, MetadataLookup,
    MetadataSource, NonEmptyStr, ProviderRecordRef, ProviderTopic, ProviderWorkEvidence, merge_metadata_lookups,
    parse_publication_date,
)


def normalize_ordinary_dates(values: tuple[str, ...]) -> tuple[str, ...]:
    """An independent set, with month precision superseded by any known day in it."""
    for value in values:
        if parse_publication_date(value) is None or len(value) not in {7, 10}:
            raise ValueError("Ordinary dates require YYYY-MM or YYYY-MM-DD precision")
    days = {value for value in values if len(value) == 10}
    day_months = {value[:7] for value in days}
    return tuple(sorted(days | {value for value in values if len(value) == 7 and value not in day_months}))


class PreprintResult(DomainModel):
    """Caller-verified related results, never direct identities or ordinary dates."""

    model_config = ConfigDict(revalidate_instances="always")

    provider: Literal["arxiv", "biorxiv", "medrxiv", "europe_pmc", "crossref"]
    identifier: NonEmptyStr
    date: str | None = None
    version: NonEmptyStr | None = None
    url: NonEmptyStr | None = None
    version_family: NonEmptyStr | None = None
    first_version: bool = False

    @field_validator("identifier")
    @classmethod
    def validate_identifier(cls, value, info):
        provider = info.data.get("provider")
        normalized = normalize_external_id("doi" if provider == "crossref" else provider, value)
        if normalized is None:
            raise ValueError("Invalid supported Preprint identifier")
        return normalized

    @field_validator("date", mode="before")
    @classmethod
    def validate_date(cls, value):
        return parse_publication_date(value)


@dataclass(frozen=True, order=True)
class DirectIdentity:
    namespace: str
    value: str


@dataclass(frozen=True)
class ConfirmedPreprint:
    primary_identity: DirectIdentity
    identities: tuple[DirectIdentity, ...]


class PaperMetadata(DomainModel):
    model_config = ConfigDict(revalidate_instances="always", str_strip_whitespace=False)

    title: NonEmptyStr
    discovered_at: datetime | None = None
    journal: NonEmptyStr | None = None
    conference: NonEmptyStr | None = None
    publication_type: Literal["journal", "conference", "preprint"] | None = None
    publication_date: str | None = None
    abstract: str | None = None
    authors: tuple[Author, ...] = ()
    author_keywords: tuple[NonEmptyStr, ...] = ()
    journal_issns: tuple[NonEmptyStr, ...] = ()
    source_identity: SourceIdentity | None = None
    source_name: NonEmptyStr | None = None
    source_type: NonEmptyStr | None = None
    volume: NonEmptyStr | None = None
    issue: NonEmptyStr | None = None
    pages: NonEmptyStr | None = None
    article_number: NonEmptyStr | None = None
    references: tuple[ProviderRecordRef, ...] = ()
    citations: tuple[ProviderRecordRef, ...] = ()
    related_works: tuple[ProviderRecordRef, ...] = ()
    associations: tuple[ProviderRecordRef, ...] = ()
    citation_counts: tuple[CitationCount, ...] = ()
    date_evidence: tuple[EvidenceDate, ...] = ()
    topics: tuple[ProviderTopic, ...] = ()
    indexed_terms: tuple[ProviderTopic, ...] = ()
    sources: tuple[MetadataSource, ...] = ()
    lookups: tuple[MetadataLookup, ...] = ()
    discovery_facts: tuple[PdfDiscoveryFacts, ...] = Field(default=(), max_length=3)
    ordinary_dates: tuple[str, ...] = ()
    preprints: tuple[PreprintResult, ...] = ()
    preprint_evidence: tuple[EvidenceDate, ...] = ()
    preprint_relations: tuple[ProviderRecordRef, ...] = ()
    first_public_at: str | None = None
    preprint_versions: tuple[ConfirmedPreprint, ...] = ()
    openalex_works: tuple[str, ...] = ()

    @property
    def preprint_identities(self) -> tuple[DirectIdentity, ...]:
        return tuple(identity for version in self.preprint_versions for identity in version.identities)

    @classmethod
    def from_canonical(cls, paper: CanonicalPaper, *, records: tuple[ProviderWorkEvidence, ...] = ()) -> PaperMetadata:
        """Persist bibliography and evidence for the captured direct Paper."""
        fields = paper.model_dump(include={
            "authors", "sources", "journal_issns", "source_identity", "source_name", "volume",
            "issue", "pages", "article_number", "references", "citations", "related_works",
            "topics", "indexed_terms", "date_evidence", "associations", "citation_counts", "source_type",
        })
        records = tuple(records)
        ordinary = tuple(date_value(item) for item in paper.date_evidence
                         if item.kind != EvidenceDateKind.PREPRINT and item.publication_type != "preprint"
                         and item.month is not None and item.provider != "repository")
        proof = tuple(item for item in paper.date_evidence if item.kind == EvidenceDateKind.PREPRINT)
        preprints = []
        for item in proof:
            if item.provider not in {"arxiv", "biorxiv", "medrxiv", "europe_pmc", "crossref"} or not item.record_id:
                continue
            identifier = item.record_id
            if item.provider in {"biorxiv", "medrxiv"} and identifier.rpartition(":")[2].isdigit():
                identifier = identifier.rpartition(":")[0]
            try:
                preprints.append(PreprintResult(provider=item.provider, identifier=identifier, date=date_value(item),
                    version=item.version, url=item.url, version_family=item.version_family, first_version=item.first_version))
            except ValueError:
                # A source event label need not be a supported query identifier.
                continue
        facts = discovery_facts_from_records(records, strong_identifiers(paper.external_ids),
                                             preprint_root=paper.metadata.publication_type == "preprint")
        return cls.model_validate(paper.metadata.model_dump() | fields | {
            "discovered_at": paper.workflow.discovered_at, "ordinary_dates": ordinary,
            "openalex_works": tuple(sorted({value for namespace, value in strong_identifiers(paper.external_ids)
                                            if namespace == "openalex"})),
            "discovery_facts": facts, "preprint_evidence": proof, "preprints": tuple(preprints),
            "lookups": merge_metadata_lookups((), (lookup for record in records for lookup in record.lookups)),
            "preprint_relations": paper.preprint_relations,
        })

    @property
    def effective_publication_type(self):
        return "preprint" if isinstance(self.source_identity, PreprintPlatform) else self.publication_type

    @property
    def actual_journal_issns(self) -> tuple[str, ...]:
        if isinstance(self.source_identity, SerialSource):
            return self.source_identity.identifiers
        return self.journal_issns if self.source_identity is None else ()

    @field_validator("journal_issns")
    @classmethod
    def validate_serial_identifiers(cls, values):
        return reliable_serial_identifiers(values)

    @field_validator("discovered_at")
    @classmethod
    def validate_discovered_at(cls, value):
        if value is not None and value.utcoffset() is None:
            raise ValueError("discovered_at must include a timezone")
        return value

    @field_validator("preprint_evidence")
    @classmethod
    def validate_preprint_evidence(cls, values):
        if any(item.kind != EvidenceDateKind.PREPRINT for item in values):
            raise ValueError("Only independent Preprint proof belongs in preprint_evidence")
        return tuple(sorted(set(values), key=lambda item: item.model_dump_json()))

    @field_validator("discovery_facts")
    @classmethod
    def validate_discovery_facts(cls, values):
        return merge_discovery_facts((), values)

    @field_validator("publication_date", "first_public_at", mode="before")
    @classmethod
    def validate_publication_date(cls, value: Any) -> str | None:
        return parse_publication_date(value)

    @field_validator("abstract")
    @classmethod
    def validate_abstract(cls, value: str | None) -> str | None:
        # Existing/base text is never reinterpreted by a new candidate algorithm.
        return value if value is not None and value.strip() else None

    @field_validator("ordinary_dates")
    @classmethod
    def validate_ordinary_dates(cls, value):
        return normalize_ordinary_dates(value)

    @field_validator("preprints")
    @classmethod
    def validate_preprints(cls, value):
        return tuple(sorted(set(value), key=lambda result: result.model_dump_json()))


class BodyReference(DomainModel):
    """One managed original reference without filesystem authority."""

    model_config = ConfigDict(revalidate_instances="always", str_strip_whitespace=False)
    relative_path: str
    source_url: NonEmptyStr | None = None
    size_bytes: int | None = Field(default=None, strict=True, ge=0)
    pdf_source: Literal['P1', 'P2', 'P3', 'P4', 'P5'] | None = None
    fallback_used: bool | None = Field(default=None, strict=True)

    @field_validator("relative_path")
    @classmethod
    def validate_relative_path(cls, value):
        parts = value.split("/")
        if (len(parts) < 2 or parts[0] != "Documents" or any(part in {"", ".", ".."} for part in parts)
                or "\\" in value or ":" in value or any(ord(character) < 32 for character in value)):
            raise ValueError("Body must use a managed Documents/ relative path without traversal")
        return value


_MATERIAL_SUFFIX = r"(?:body|supplement-[1-9][0-9]{0,17})"
_MATERIAL_ID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}-" + _MATERIAL_SUFFIX
_ORIGINAL_NAME = r"original-(?P<task>[0-9a-f]{32})\.[a-z0-9]{1,12}"
MaterialId = Annotated[str, StringConstraints(pattern=f"^{_MATERIAL_ID}$")]
DocumentTaskId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]


def material_suffix(paper_id, material_id: MaterialId) -> str:
    """Resolve an exact material ID owned by the given Paper."""
    prefix = f"{UUID(str(paper_id))}-"
    if not isinstance(material_id, str) or not material_id.startswith(prefix):
        raise ValueError("Material ID does not belong to the Paper")
    suffix = material_id[len(prefix):]
    if not re.fullmatch(_MATERIAL_SUFFIX, suffix):
        raise ValueError("Invalid material suffix")
    return suffix


def material_directory(paper_id, suffix):
    if not re.fullmatch(_MATERIAL_SUFFIX, suffix):
        raise ValueError("Invalid material suffix")
    return f"Documents/{UUID(str(paper_id))}/{suffix}"


def original_path(paper_id, suffix, task_id, extension):
    name = f"original-{task_id}{extension}"
    if not re.fullmatch(_ORIGINAL_NAME, name):
        raise ValueError("Original file requires an exact acquisition task and extension")
    return f"{material_directory(paper_id, suffix)}/{name}"


def owns_original_path(paper_id, suffix, relative_path):
    parent, _, name = relative_path.rpartition("/")
    return parent == material_directory(paper_id, suffix) and bool(re.fullmatch(_ORIGINAL_NAME, name))


class DocumentOutputOwnership(DomainModel):
    assets: tuple[StrictInt, StrictInt] | None
    files: dict[str, tuple[StrictInt, StrictInt]]


class DocumentResultOwnership(DocumentOutputOwnership):
    task_id: DocumentTaskId
    directory: tuple[StrictInt, StrictInt]
    assets: tuple[StrictInt, StrictInt]


class SavedDocumentProcessing(DomainModel):
    status: Literal['pending', 'queued', 'running', 'succeeded', 'failed', 'cancelled', 'interrupted']
    task_id: DocumentTaskId
    result: DocumentResultOwnership | None = None
    reason: Annotated[str, StringConstraints(max_length=240)] | None = None
    warnings: list[Annotated[str, StringConstraints(max_length=240)]] | None = Field(default=None, max_length=8)


@dataclass(frozen=True)
class MaterialRecord:
    """The latest successfully associated original, including a confirmed missing original."""
    paper_id: UUID
    suffix: str
    reference: BodyReference
    source_version: str | None
    acquired_at: datetime
    available: bool
    file_identity: tuple[int, int] = field(repr=False)
    is_pdf: bool
    processing: dict | None
    display_name: str | None = None
    acquisition: Literal["download", "import"] = "download"

    @property
    def material_id(self):
        return f"{self.paper_id}-{self.suffix}"

    @property
    def original_task_id(self):
        return UUID(re.fullmatch(_ORIGINAL_NAME, self.reference.relative_path.rsplit('/', 1)[-1])['task'])

    def same_original(self, other):
        return other is not None and (self.material_id, self.reference.relative_path, self.file_identity) == (
            other.material_id, other.reference.relative_path, other.file_identity)

    @property
    def kind(self):
        return "body" if self.suffix == "body" else "supplement"


@dataclass(frozen=True)
class ResearchWorkspace:
    id: UUID
    name: str
    removed_at: datetime | None


class VocabularyIdentifier(DomainModel):
    database: NonEmptyStr
    term_id: NonEmptyStr


class ResearchConcept(DomainModel):
    name: NonEmptyStr
    terms: tuple[NonEmptyStr, ...] = ()
    database_identifiers: tuple[VocabularyIdentifier, ...] = ()


class ResearchContext(DomainModel):
    topic: NonEmptyStr | None = None
    questions: tuple[NonEmptyStr, ...] = ()
    concepts: tuple[ResearchConcept, ...] = ()


@dataclass(frozen=True)
class WorkspaceExclusion:
    id: UUID
    title: str | None
    identities: tuple[DirectIdentity, ...]


@dataclass(frozen=True)
class SearchCandidate:
    """A verified direct Provider hit and its optional normalized bibliography."""

    direct_ids: ExternalIds
    metadata: PaperMetadata | None = None
    additional_identities: tuple[DirectIdentity, ...] = ()
    titleless_evidence: ProviderWorkEvidence | None = None

    @staticmethod
    def native_version_identities(record: ProviderWorkEvidence) -> tuple[DirectIdentity, ...]:
        if record.provenance.provider != 'europe_pmc' or record.publication_type != 'preprint':
            return ()
        # Only Europe PMC's native PPR versionList produces these version references.
        return tuple(DirectIdentity('europe_pmc', ref.record_id) for ref in record.related_ids
                     if ref.provider == 'europe_pmc' and ref.relation == 'version'
                     and ref.record_id.startswith('PPR:') and ref.record_id != record.external_ids.europe_pmc)

    @staticmethod
    def normalize_evidence(record: ProviderWorkEvidence) -> PaperMetadata | None:
        from allfold.canonicalize import canonicalize_records

        try:
            papers = canonicalize_records((record,)).papers
            if papers:
                return PaperMetadata.from_canonical(papers[0], records=(record,)).model_copy(
                    update={"discovered_at": None})
        except ValueError:
            pass
        return None


@dataclass(frozen=True)
class SearchHistory:
    id: UUID
    workspace_id: UUID
    query: dict
    started_at: datetime | None
    ended_at: datetime | None
    reason: str | None
    issue: str | None
    retrieved_count: int
    matched_count: int | None
    identified_count: int
    new_count: int
    relation_count: int | None = None


@dataclass(frozen=True)
class LiteratureRef:
    staging_id: UUID | None = None
    paper_id: UUID | None = None

    def __post_init__(self):
        if (self.staging_id is None) == (self.paper_id is None):
            raise ValueError("Specify one staging ID or Paper ID")


@dataclass(frozen=True)
class LiteratureSummary:
    staging_id: UUID | None
    paper_id: UUID | None
    title: str | None
    source_name: str | None
    publication_date: str | None
    identity: DirectIdentity | None
    state: Literal["staging", "formal", "excluded", "shared", "unavailable", "conflict"]
    exclusion_id: UUID | None = None
    body_available: bool | None = None


@dataclass(frozen=True)
class LiteratureAbstractSummary(LiteratureSummary):
    abstract: str | None = None


@dataclass(frozen=True)
class VersionRelation:
    relation: Literal['preprint', 'published']
    namespace: str
    identifier: str
    paper_id: UUID | None


@dataclass(frozen=True)
class LiteratureDetail:
    summary: LiteratureSummary
    metadata: PaperMetadata
    identities: tuple[DirectIdentity, ...]
    material: MaterialRecord | None
    version_relations: tuple[VersionRelation, ...] = ()


@dataclass(frozen=True)
class ScreeningResult:
    item: LiteratureRef
    status: Literal["selected", "excluded", "unchanged", "missing", "conflict"]
    paper_id: UUID | None = None
    exclusion_id: UUID | None = None
    issue: str | None = None


@dataclass(frozen=True)
class WriteToken:
    repository_id: UUID
    paper_id: UUID
    metadata_generation: int
    operation_generation: int
    abstract_generation: int | None
    body_generation: int

    @property
    def body_identity(self):
        return (self.repository_id, self.paper_id, self.body_generation)


CompletionOperation = Literal["api", "web"]
CompletionStatus = Literal["running", "completed", "partial", "failed", "cancelled", "interrupted"]


@dataclass(frozen=True)
class CompletionRecord:
    task_id: UUID
    operation: CompletionOperation
    status: CompletionStatus
    automatic: bool
    cancel_requested: bool
    reason: str | None = None

    @property
    def active(self) -> bool:
        return self.status == "running"


class OutputOwnership(DomainModel):
    """Private inode facts; planned names alone never authorize removal/writing."""
    temporary: str
    target: str
    workspace: tuple[int, int]
    documents: tuple[int, int]
    paper_directory: tuple[int, int]
    material_directory: tuple[int, int]
    staging: tuple[int, int]
    disposal: tuple[int, int]
    file: tuple[int, int] | None = None
    native_directory: tuple[int, int] | None = None

    @field_validator("temporary", "target")
    @classmethod
    def validate_path(cls, value):
        return BodyReference.validate_relative_path(value)


@dataclass(frozen=True)
class DownloadToken:
    write: WriteToken
    attempt: int
    lifecycle_id: UUID
    primary: DirectIdentity
    target_key: str
    task_id: str
    operation: Literal["download", "import"]
    mode: Literal["initial", "repair", "replace"]
    display_name: str | None

    @property
    def paper_id(self):
        return self.write.paper_id

    @property
    def repository_id(self):
        return self.write.repository_id

    @property
    def kind(self):
        return "body" if self.target_key == "body" else "supplement"

    @property
    def material_id(self):
        return f"{self.paper_id}-{self.target_key}"

    @property
    def expected_material_id(self):
        return None if self.mode == "initial" else self.material_id

    @property
    def extension(self):
        if self.kind == "body":
            return ".pdf"
        _, dot, suffix = (self.display_name or "").rpartition(".")
        return "." + suffix.lower() if dot and re.fullmatch(r"[A-Za-z0-9]{1,12}", suffix) else ".bin"

    @property
    def relative_path(self):
        return original_path(self.paper_id, self.target_key, self.task_id, self.extension)


@dataclass(frozen=True)
class DownloadRecord:
    token: DownloadToken
    status: str
    reason: str | None
    output: OutputOwnership | None

    @property
    def active(self):
        return self.status in {"queued", "running"}


@dataclass(frozen=True)
class PaperRecord:
    repository_id: UUID
    id: UUID
    metadata_generation: int
    operation_generation: int
    abstract_generation: int
    body_generation: int
    identities: tuple[DirectIdentity, ...]
    metadata: PaperMetadata
    material: MaterialRecord | None
    primary_identity: DirectIdentity | None = None
    revision: int = 0
    download: DownloadRecord | None = None
    completion: CompletionRecord | None = None
    version_relations: tuple[VersionRelation, ...] = ()

    @property
    def target_identities(self) -> tuple[DirectIdentity, ...]:
        """Direct aliases of the currently displayed publication version."""
        preprints = set(self.metadata.preprint_identities)
        return tuple(identity for identity in self.identities if identity not in preprints)

    @property
    def body_acquired(self) -> bool:
        return self.material is not None

    @property
    def body(self) -> BodyReference | None:
        return self.material.reference if self.material and self.material.available else None

    @property
    def token(self) -> WriteToken:
        return WriteToken(self.repository_id, self.id, self.metadata_generation,
                          self.operation_generation, self.abstract_generation, self.body_generation)


@dataclass(frozen=True)
class CreationResult:
    paper: PaperRecord
    created: bool
