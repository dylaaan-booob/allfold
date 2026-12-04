"""Shared Paper, research, and task authority values."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import ConfigDict, Field, field_validator

from allfold.source_identity import SerialSource, SourceIdentity, reliable_serial_identifiers
from allfold.abstract_text import normalize_abstract_text
from allfold.identifiers import normalize_external_id, strong_identifiers
from allfold.pdf_facts import PdfDiscoveryFacts, discovery_facts_from_records, merge_discovery_facts
from allfold.paper_dates import date_value, known_preprint_families, preprint_query_refs
from allfold.models import (
    Author, CanonicalPaper, CitationCount, DomainModel, EvidenceDate, EvidenceDateKind, ExternalIds, MetadataSource, NonEmptyStr,
    ProviderRecordRef, ProviderTopic, ProviderWorkEvidence, parse_publication_date,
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
    discovery_facts: tuple[PdfDiscoveryFacts, ...] = Field(default=(), max_length=3)
    ordinary_dates: tuple[str, ...] = ()
    preprints: tuple[PreprintResult, ...] = ()
    preprint_evidence: tuple[EvidenceDate, ...] = ()
    preprint_relations: tuple[ProviderRecordRef, ...] = ()
    first_public_at: str | None = None

    @classmethod
    def from_canonical(cls, paper: CanonicalPaper, *, records: tuple[ProviderWorkEvidence, ...] = (),
                       first_public_complete=True) -> PaperMetadata:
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
        relations = set(paper.preprint_relations).union(preprint_query_refs(proof))
        for identity, family in known_preprint_families(records).items():
            provider, _, record_id = identity.partition(":")
            relations.add(ProviderRecordRef(provider=provider, record_id=record_id,
                                           relation="preprint", version_family=family))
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
        first_public = paper.metadata.first_public_at
        if not first_public_complete:
            qualified_dates = {record.first_public_at for record in records if record.first_public_at}
            first_public = qualified_dates.pop() if len(qualified_dates) == 1 else None
        return cls.model_validate(paper.metadata.model_dump() | fields | {
            "discovered_at": paper.workflow.discovered_at, "ordinary_dates": ordinary,
            "discovery_facts": facts, "preprint_evidence": proof, "preprints": tuple(preprints),
            "preprint_relations": tuple(sorted(relations, key=lambda ref: ref.model_dump_json())),
            "first_public_at": first_public,
        })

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


class MetadataDelta(DomainModel):
    """Eligible automatic candidates for narrow, evidence-driven updates."""

    model_config = ConfigDict(revalidate_instances="always", str_strip_whitespace=False)
    abstract: str | None = None
    ordinary_dates: tuple[str, ...] = ()
    preprints: tuple[PreprintResult, ...] = ()
    sources: tuple[MetadataSource, ...] = ()
    discovery_facts: tuple[PdfDiscoveryFacts, ...] = Field(default=(), max_length=3)
    date_evidence: tuple[EvidenceDate, ...] = ()
    preprint_evidence: tuple[EvidenceDate, ...] = ()
    preprint_relations: tuple[ProviderRecordRef, ...] = ()
    first_public_at: str | None = None

    @field_validator("preprint_evidence")
    @classmethod
    def validate_preprint_evidence(cls, values):
        return PaperMetadata.validate_preprint_evidence(values)

    @field_validator("first_public_at", mode="before")
    @classmethod
    def validate_first_public(cls, value):
        return parse_publication_date(value)

    @field_validator("abstract")
    @classmethod
    def validate_abstract(cls, value: str | None) -> str | None:
        # Qualification is pure; the transaction normalizes a new candidate once.
        return value if normalize_abstract_text(value) else None

    @field_validator("ordinary_dates")
    @classmethod
    def validate_ordinary_dates(cls, value):
        return normalize_ordinary_dates(value)


class BodyReference(DomainModel):
    """One logical PDF result; it conveys no filesystem or download authority."""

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


@dataclass(frozen=True)
class MaterialRecord:
    """The latest successfully associated original, including a confirmed missing original."""
    material_id: UUID
    reference: BodyReference
    source_version: str | None
    acquired_at: datetime
    available: bool


@dataclass(frozen=True)
class ResearchWorkspace:
    id: UUID
    name: str
    deleted_at: datetime | None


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


@dataclass(frozen=True, order=True)
class DirectIdentity:
    namespace: str
    value: str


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
    def normalize_evidence(record: ProviderWorkEvidence) -> PaperMetadata | None:
        from allfold.canonicalize import canonicalize_records

        try:
            papers = canonicalize_records((record,)).papers
            if papers:
                return PaperMetadata.from_canonical(papers[0], records=(record,), first_public_complete=False).model_copy(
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
class LiteratureDetail:
    summary: LiteratureSummary
    metadata: PaperMetadata
    identities: tuple[DirectIdentity, ...]
    material: MaterialRecord | None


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
        return (self.repository_id, self.paper_id, self.metadata_generation,
                self.operation_generation, self.body_generation)


@dataclass(frozen=True)
class RetryToken:
    """Original Paper lifetime authority; field edit generations do not admit Retry."""
    repository_id: UUID
    paper_id: UUID
    metadata_generation: int
    operation_generation: int


CollectionStatus = Literal["queued", "running", "completed", "failed", "cancelled"]
CollectionBranchState = Literal["queued", "running", "completed", "skipped", "failed", "cancelled"]


@dataclass(frozen=True)
class CollectionBranch:
    name: str
    state: CollectionBranchState
    last_sequence: int = 0
    reason: str | None = None


@dataclass(frozen=True)
class CollectionRecord:
    metadata_generation: int
    attempt: int
    lifecycle_id: UUID
    status: CollectionStatus
    cancel_requested: bool
    reason: str | None
    branches: tuple[CollectionBranch, ...]
    write: WriteToken

    @property
    def active(self) -> bool:
        """Includes cancellation/cleanup until the owner confirms actual settlement."""
        return self.status in {"queued", "running"}


@dataclass(frozen=True)
class CollectionToken:
    write: WriteToken
    attempt: int
    lifecycle_id: UUID

    @property
    def repository_id(self) -> UUID:
        return self.write.repository_id

    @property
    def paper_id(self) -> UUID:
        return self.write.paper_id


class OutputOwnership(DomainModel):
    """Private inode facts; planned names alone never authorize removal/writing."""
    temporary: str
    target: str
    workspace: tuple[int, int]
    documents: tuple[int, int]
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

    @property
    def paper_id(self):
        return self.write.paper_id

    @property
    def repository_id(self):
        return self.write.repository_id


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
    collection: CollectionRecord | None = None
    download: DownloadRecord | None = None

    @property
    def body_acquired(self) -> bool:
        return self.material is not None

    @property
    def body(self) -> BodyReference | None:
        return self.material.reference if self.material and self.material.available else None

    @property
    def collection_status(self) -> str:
        return self.collection.status if self.collection is not None else "not_started"

    @property
    def token(self) -> WriteToken:
        return WriteToken(self.repository_id, self.id, self.metadata_generation,
                          self.operation_generation, self.abstract_generation, self.body_generation)


@dataclass(frozen=True)
class CreationResult:
    paper: PaperRecord
    created: bool


@dataclass(frozen=True)
class CollectionAdmission:
    paper: PaperRecord
    token: CollectionToken | None
    admitted: bool
