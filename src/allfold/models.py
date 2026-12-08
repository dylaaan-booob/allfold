"""Canonical paper and supporting domain models."""

from __future__ import annotations

from datetime import date as Date
from datetime import datetime, timezone
from enum import Enum
import re
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from allfold.pdf_facts import PdfDiscoveryFacts, stable_discovery_url
from allfold.source_identity import SourceIdentity

NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class DomainModel(BaseModel):
    """Shared strict defaults for immutable domain values."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


def parse_publication_date(value: Any) -> str | None:
    """Normalize Paper dates without inventing missing month or day components."""
    if value is None:
        return None
    if type(value) is Date:  # YAML Paper frontmatter may decode a complete date as datetime.date.
        return value.isoformat()
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}(?:-[0-9]{2}(?:-[0-9]{2})?)?", value):
        raise ValueError("publication_date must be YYYY, YYYY-MM, YYYY-MM-DD or null")
    parts = [int(part) for part in value.split("-")]
    if not 1 <= parts[0] <= 9999 or (len(parts) >= 2 and not 1 <= parts[1] <= 12):
        raise ValueError("publication_date has an invalid year or month")
    if len(parts) == 3:
        Date(*parts)  # Validate the actual calendar date, including leap years.
    return value


class CanonicalMetadata(DomainModel):
    title: NonEmptyStr
    journal: NonEmptyStr | None = None
    conference: NonEmptyStr | None = None
    publication_type: Literal["journal", "conference", "preprint"] | None = None
    first_public_at: str | None = None
    publication_date: str | None = None
    abstract: str | None = None
    author_keywords: tuple[NonEmptyStr, ...] = ()

    @field_validator("publication_date", "first_public_at", mode="before")
    @classmethod
    def validate_publication_date(cls, value: Any) -> str | None:
        return parse_publication_date(value)


class ExternalIds(BaseModel):
    """Known external identifiers plus future provider-specific identifiers."""

    model_config = ConfigDict(extra="allow", frozen=True, str_strip_whitespace=True)

    openalex: NonEmptyStr | None = None
    doi: NonEmptyStr | None = None
    arxiv: NonEmptyStr | None = None
    crossref: NonEmptyStr | None = None

    @model_validator(mode="before")
    @classmethod
    def validate_all_identifiers(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        cleaned: dict[str, Any] = {}
        for key, identifier in value.items():
            if not isinstance(key, str) or not key.strip():
                raise ValueError("external identifier names must be non-empty strings")
            if key.strip().casefold() == "dblp":
                raise ValueError("Retired external identifier namespace is not supported")
            if identifier is None and key in {"openalex", "doi", "arxiv", "crossref"}:
                cleaned[key] = None
                continue
            if not isinstance(identifier, str) or not identifier.strip():
                raise ValueError(f"external identifier {key!r} must be a non-empty string")
            cleaned[key.strip()] = identifier.strip()
        return cleaned


class Author(DomainModel):
    name: NonEmptyStr
    openalex_id: NonEmptyStr | None = None
    orcid: NonEmptyStr | None = None


class MetadataSource(DomainModel):
    provider: NonEmptyStr
    record_id: NonEmptyStr
    retrieved_at: datetime
    role: Literal["discovery", "supplement"] | None = None
    url: NonEmptyStr | None = None
    version: NonEmptyStr | None = None
    pdf_url: NonEmptyStr | None = None
    landing_url: NonEmptyStr | None = None
    licenses: tuple[NonEmptyStr, ...] = ()
    note: NonEmptyStr | None = None

    @field_validator("pdf_url", "landing_url")
    @classmethod
    def validate_source_link(cls, value):
        if value is not None and stable_discovery_url(value) != value:
            raise ValueError("Native source links must be stable public URLs")
        return value

    @field_validator("retrieved_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.utcoffset() is None:
            raise ValueError("retrieved_at must include a timezone")
        return value


_METADATA_CAPABILITIES = {
    'pubmed': {'pmid': {'summary', 'fetch'}, 'doi': {'doi-confirmation'}},
    'openalex': {'openalex': {'work'}, 'doi': {'work'}},
    'crossref': {'doi': {'exact', 'reverse'}},
    'europe_pmc': {'europe_pmc': {'core', 'native'}, 'doi': {'core', 'native'}, 'pmid': {'preprints'}},
    'arxiv': {'arxiv': {'native'}},
    'pmlr': {'pmlr': {'native'}},
    'biorxiv': {'doi': {'native'}},
    'medrxiv': {'doi': {'native'}},
}


class MetadataLookupTarget(DomainModel):
    """One exact, normalized Provider purpose."""

    provider: Literal["pubmed", "openalex", "crossref", "europe_pmc", "arxiv", "biorxiv", "medrxiv", "pmlr"]
    namespace: Literal["pmid", "doi", "openalex", "europe_pmc", "arxiv", "pmlr"]
    identifier: NonEmptyStr
    capability: Literal["summary", "fetch", "doi-confirmation", "work", "exact", "reverse", "core", "preprints", "native"]

    @model_validator(mode="after")
    def validate_target(self):
        from allfold.identifiers import normalize_external_id

        if (normalize_external_id(self.namespace, self.identifier) != self.identifier
                or self.capability not in _METADATA_CAPABILITIES[self.provider].get(self.namespace, ())):
            raise ValueError("Metadata lookup requires a supported capability and normalized identity")
        return self

    @property
    def target(self):
        return self.provider, self.namespace, self.identifier, self.capability


class MetadataLookup(MetadataLookupTarget):
    """One observed response for a Provider purpose."""

    status: Literal["matched", "empty", "partial", "failed", "cancelled"]

    @property
    def complete(self):
        return self.status in {"matched", "empty"}


def merge_metadata_lookups(saved, incoming):
    facts = {item.target: item for item in saved}
    for item in incoming:
        previous = facts.get(item.target)
        if previous is None or not previous.complete or item.complete:
            facts[item.target] = item
    return tuple(facts[key] for key in sorted(facts))


def with_metadata_lookup(record, namespace, identifier, capability, *, complete):
    lookup = MetadataLookup(provider=record.provenance.provider, namespace=namespace, identifier=identifier,
                            capability=capability, status="matched" if complete else "partial")
    return record.model_copy(update={"lookups": merge_metadata_lookups(record.lookups, (lookup,))})


class ProviderRecordRef(DomainModel):
    provider: NonEmptyStr
    record_id: NonEmptyStr
    relation: Literal["preprint", "version", "published"] | None = None
    kind: Literal["hosted_location", "work_link", "version_relation", "conference_cross_check"] | None = None
    version_family: NonEmptyStr | None = None
    peer_doi: NonEmptyStr | None = None
    note: NonEmptyStr | None = None


class EvidenceDateKind(str, Enum):
    SOURCE = "source-date"
    PUBLISHED = "published"
    PUBLISHED_ONLINE = "published-online"
    ACCEPTED = "accepted"
    RECEIVED = "received"
    PREPRINT = "preprint"


class EvidenceDate(DomainModel):
    source_label: NonEmptyStr | None = None
    kind: EvidenceDateKind
    provider: NonEmptyStr | None = None
    record_id: NonEmptyStr | None = None
    version: NonEmptyStr | None = None
    version_family: NonEmptyStr | None = None
    publication_type: Literal["journal", "conference", "preprint"] | None = None
    # True only when the source establishes the first/earliest public version.
    first_version: bool = False
    url: NonEmptyStr | None = None
    year: Annotated[int, Field(strict=True, ge=1, le=9999)]
    month: Annotated[int, Field(strict=True, ge=1, le=12)] | None = None
    day: Annotated[int, Field(strict=True, ge=1, le=31)] | None = None

    @model_validator(mode="after")
    def validate_partial_date(self) -> EvidenceDate:
        if self.day is not None and self.month is None:
            raise ValueError("day requires month")
        if self.month is not None:
            Date(self.year, self.month, self.day or 1)
        return self


class ProviderTopic(DomainModel):
    """Reconstructible provider taxonomy, distinct from author keywords."""

    value: NonEmptyStr
    source: NonEmptyStr | None = None
    kind: NonEmptyStr | None = None
    identifier: NonEmptyStr | None = None
    role: Literal["primary", "major"] | None = None
    namespace: NonEmptyStr | None = None
    parent_identifier: NonEmptyStr | None = None


class CitationCount(DomainModel):
    """One Provider's last observed citation count."""

    provider: NonEmptyStr
    count: Annotated[int, Field(strict=True, ge=0)]
    observed_at: datetime


def latest_citation_counts(facts):
    by_provider = {}
    for fact in facts:
        previous = by_provider.get(fact.provider)
        if previous is None or fact.observed_at > previous.observed_at:
            by_provider[fact.provider] = fact
    return tuple(by_provider[key] for key in sorted(by_provider))


class SourceFieldEvidence(DomainModel):
    """Returned native values and availability, without inferring missing facts."""

    tag: NonEmptyStr
    status: Literal["unselected", "absent", "valid", "parse-invalid"]
    values: tuple[str, ...] = ()


class ProviderWorkEvidence(DomainModel):
    """Operation-local provider facts; unsaved records are discarded after the operation."""

    provenance: MetadataSource
    lookups: tuple[MetadataLookup, ...] = ()
    source_fields: tuple[SourceFieldEvidence, ...] = ()
    source_publication_type: NonEmptyStr | None = None
    document_types: tuple[NonEmptyStr, ...] = ()
    source_identity: SourceIdentity | None = None
    source_name: NonEmptyStr | None = None
    source_type: NonEmptyStr | None = None
    references: tuple[ProviderRecordRef, ...] = ()
    citations: tuple[ProviderRecordRef, ...] = ()
    related_works: tuple[ProviderRecordRef, ...] = ()
    associations: tuple[ProviderRecordRef, ...] = ()
    citation_counts: tuple[CitationCount, ...] = ()
    journal_issns: tuple[str, ...] = ()
    volume: NonEmptyStr | None = None
    issue: NonEmptyStr | None = None
    pages: NonEmptyStr | None = None
    article_number: NonEmptyStr | None = None
    title: NonEmptyStr | None = None
    journal: NonEmptyStr | None = None
    conference: NonEmptyStr | None = None
    publication_type: Literal["journal", "conference", "preprint"] | None = None
    first_public_at: str | None = None
    publication_date: str | None = None
    related_dois: tuple[NonEmptyStr, ...] = ()
    related_ids: tuple[ProviderRecordRef, ...] = ()
    locations: tuple[MetadataSource, ...] = ()
    indexed_terms: tuple[ProviderTopic, ...] = ()
    abstract: str | None = None
    author_keywords: tuple[NonEmptyStr, ...] = ()
    provider_topics: tuple[ProviderTopic, ...] = ()
    fields_of_study: tuple[NonEmptyStr, ...] = ()
    authors: tuple[Author, ...] = ()
    external_ids: ExternalIds = Field(default_factory=ExternalIds)
    dates: tuple[EvidenceDate, ...] = ()
    supplements: tuple[ProviderRecordRef, ...] = ()
    discovery_facts: tuple[PdfDiscoveryFacts, ...] = Field(default=(), max_length=3)

    @field_validator("publication_date", "first_public_at", mode="before")
    @classmethod
    def validate_publication_date(cls, value: Any) -> str | None:
        return parse_publication_date(value)


class Workflow(DomainModel):
    discovered_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("discovered_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.utcoffset() is None:
            raise ValueError("discovered_at must include a timezone")
        return value


class CanonicalPaper(DomainModel):
    id: UUID = Field(default_factory=uuid4)
    metadata: CanonicalMetadata
    external_ids: ExternalIds = Field(default_factory=ExternalIds)
    authors: tuple[Author, ...] = ()
    sources: tuple[MetadataSource, ...] = ()
    workflow: Workflow = Field(default_factory=Workflow)
    journal_issns: tuple[str, ...] = ()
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
    preprint_relations: tuple[ProviderRecordRef, ...] = ()
    topics: tuple[ProviderTopic, ...] = ()
    indexed_terms: tuple[ProviderTopic, ...] = ()
    date_evidence: tuple[EvidenceDate, ...] = ()

    @property
    def doi(self) -> str | None:
        return self.external_ids.doi
