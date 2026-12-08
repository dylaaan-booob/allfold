"""Strong-identity provider evidence consolidation and create-only canonicalization."""

from __future__ import annotations

import re
import json
import unicodedata
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from html.parser import HTMLParser

from allfold.paper_dates import date_value as _date_value
from allfold.identifiers import normalize_doi, normalize_external_id, strong_identifiers, evidence_identifiers
from allfold.source_identity import PreprintPlatform, SerialSource, reliable_serial_identifiers
from allfold.models import (
    Author,
    CanonicalMetadata,
    CanonicalPaper,
    latest_citation_counts,
    EvidenceDate,
    EvidenceDateKind,
    ExternalIds,
    MetadataSource,
    ProviderRecordRef,
    ProviderWorkEvidence,
)


_DATE_PRECEDENCE = (
    EvidenceDateKind.PUBLISHED,
)


@dataclass(frozen=True)
class CanonicalizationIssue:
    stage: str
    message: str
    record_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class CanonicalizationResult:
    papers: tuple[CanonicalPaper, ...]
    issues: tuple[CanonicalizationIssue, ...]


@dataclass(frozen=True)
class EvidenceCluster:
    evidence: tuple[ProviderWorkEvidence, ...]


@dataclass(frozen=True)
class EvidenceConsolidationResult:
    clusters: tuple[EvidenceCluster, ...]
    issues: tuple[CanonicalizationIssue, ...]


def _normalize_text(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


_REPRESENTATIONAL_PUNCTUATION = str.maketrans({
    **{character: "-" for character in "‐‑‒–—―"},
    "‘": "'", "’": "'", "“": '"', "”": '"', "…": "...",
})
_SECTION_LABELS = "background|objective|objectives|methods|results|conclusion|conclusions"
_STRUCTURAL_LABEL = re.compile(
    rf"^\s*(?:{_SECTION_LABELS})\s*:\s*", re.IGNORECASE,
)
_LABEL_TEXT = re.compile(rf"(?:{_SECTION_LABELS})\s*:?", re.IGNORECASE)
_HTML_ABSTRACT_TAGS = frozenset({
    "a", "abbr", "b", "bdi", "bdo", "blockquote", "br", "cite", "code",
    "dd", "del", "div", "dl", "dt", "em", "h1", "h2", "h3", "h4", "h5", "h6",
    "hr", "i", "ins", "kbd", "li", "mark", "ol", "p", "pre", "q", "s", "samp",
    "small", "span", "strong", "sub", "sup", "time", "u", "ul", "var", "wbr",
})
_JATS_ABSTRACT_TAGS = frozenset({
    "abstract", "sec", "title", "label", "p", "italic", "bold", "underline",
    "overline", "strike", "monospace", "sc", "sub", "sup", "ext-link", "xref",
    "named-content", "styled-content", "list", "list-item", "break",
})


def _abstract_markup_tag(tag: str) -> str | None:
    # 只接受明确的 HTML/JATS 标签；未知名称或命名空间可能是科学正文。
    if tag.startswith("jats:"):
        local = tag.removeprefix("jats:")
        return local if local in _JATS_ABSTRACT_TAGS else None
    return tag if tag in _HTML_ABSTRACT_TAGS | _JATS_ABSTRACT_TAGS else None


class _AbstractText(HTMLParser):
    """只去除已确认的 markup，保留模糊尖括号正文和明确的段落边界。"""

    _blocks = {
        "abstract", "sec", "title", "label", "p", "div", "blockquote", "dd", "dl",
        "dt", "h1", "h2", "h3", "h4", "h5", "h6", "li", "ol", "pre", "ul",
        "list", "list-item",
    }
    _heading_tags = {"title", "label", "h1", "h2", "h3", "h4", "h5", "h6"}
    _void_tags = {"br", "break", "hr", "wbr"}

    def __init__(self, source: str) -> None:
        super().__init__(convert_charrefs=True)
        self.source = source
        self.line_offsets = [0, *(match.end() for match in re.finditer("\n", source))]
        self.parts: list[str] = []
        self.open_tags: list[tuple[str, int]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        markup = _abstract_markup_tag(tag)
        if markup is None:
            self.parts.append(self.get_starttag_text())
            return
        if markup in self._void_tags:
            if markup != "wbr":
                self.parts.append("\n")
            return
        # 合法标签名也可能是科研 token；等对应 end 到达后才确认 markup。
        self.open_tags.append((markup, len(self.parts)))
        self.parts.append(self.get_starttag_text())

    def handle_endtag(self, tag: str) -> None:
        markup = _abstract_markup_tag(tag)
        matched = next((
            index for index in range(len(self.open_tags) - 1, -1, -1)
            if self.open_tags[index][0] == markup
        ), None)
        if markup is None or matched is None:
            # HTMLParser 会折叠标签大小写，按原位置保留未知结束 token。
            line, column = self.getpos()
            start = self.line_offsets[line - 1] + column
            self.parts.append(self.source[start:self.source.index(">", start) + 1])
            return
        _, start = self.open_tags[matched]
        del self.open_tags[matched:]
        self.parts[start] = "\n" if markup in self._blocks else ""
        if markup in self._heading_tags:
            heading = unicodedata.normalize("NFKC", "".join(self.parts[start + 1:])).strip()
            if _LABEL_TEXT.fullmatch(heading):
                del self.parts[start + 1:]
        if markup in self._blocks:
            self.parts.append("\n")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        markup = _abstract_markup_tag(tag)
        if markup is None:
            self.parts.append(self.get_starttag_text())
        elif markup in self._blocks or markup in self._void_tags - {"wbr"}:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def normalize_abstract(value: str) -> str:
    """Normalize abstract text for existing canonicalization and library candidates."""
    parser = _AbstractText(value)
    parser.feed(value)
    parser.close()
    text = unicodedata.normalize("NFKC", "".join(parser.parts)).translate(
        _REPRESENTATIONAL_PUNCTUATION
    )
    # 独立 label 还需开头、空行或句末边界，避免删除换行拆开的正文词。
    raw_lines = text.splitlines()
    lines: list[str] = []
    previous_body = ""
    for index, raw_line in enumerate(raw_lines):
        line = raw_line.strip()
        if _LABEL_TEXT.fullmatch(line):
            boundary = (
                not previous_body
                or not raw_lines[index - 1].strip()
                or previous_body.rstrip("\"')]} ").endswith((".", "!", "?", "。"))
            )
            has_body = any(
                following.strip() and not _LABEL_TEXT.fullmatch(following.strip())
                for following in raw_lines[index + 1:]
            )
            if boundary and has_body:
                continue
        else:
            # colon-only label 不能绕过边界判断；此处只处理同一行带正文的形式。
            line = _STRUCTURAL_LABEL.sub("", line)
        lines.append(line)
        if line:
            previous_body = line
    return " ".join(" ".join(lines).split())


def _record_key(record: ProviderWorkEvidence) -> tuple[str, str]:
    return (
        record.provenance.provider.strip().casefold(),
        record.provenance.record_id,
    )


def _provider_label(provider: str) -> str:
    labels = {
        "pubmed": "PubMed",
        "openalex": "OpenAlex",
        "crossref": "Crossref",
        "semantic_scholar": "Semantic Scholar",
    }
    normalized = provider.strip().casefold()
    return labels.get(normalized, provider.strip())


def _is_complete_date(value: EvidenceDate) -> bool:
    return value.month is not None and value.day is not None


def evidence_key(record: ProviderWorkEvidence) -> str:
    """Deduplicate operation-local facts independently of retrieval timestamps."""
    def facts(value):
        if isinstance(value, dict):
            return {key: facts(item) for key, item in value.items() if key not in {'retrieved_at', 'observed_at'}}
        if isinstance(value, list):
            return [facts(item) for item in value]
        return value
    return json.dumps(facts(record.model_dump(mode='json')), sort_keys=True, ensure_ascii=False)


def _nonempty_conflicts(
    values: Iterable[str | None],
    normalizer: Callable[[str], str],
) -> bool:
    normalized = {
        normalizer(value)
        for value in values
        if value is not None
    }
    return len(normalized) > 1


def _author_ids_conflict(left: Author, right: Author) -> bool:
    return any(
        getattr(left, namespace) is not None
        and getattr(right, namespace) is not None
        and getattr(left, namespace) != getattr(right, namespace)
        for namespace in ("openalex_id", "orcid")
    )


def _author_name_tokens(name: str) -> tuple[str, ...]:
    value = _normalize_text(name).translate(_REPRESENTATIONAL_PUNCTUATION)
    if value.count(",") == 1:
        family, given = value.split(",")
        value = f"{given.strip()} {family.strip()}"
    return tuple(token for token in re.split(r"[.\s]+", value) if token)


def _author_names_equivalent(left: str, right: str) -> bool:
    """仅比较同一 DOI 内作者姓名的兼容表示。"""
    left_tokens = _author_name_tokens(left)
    right_tokens = _author_name_tokens(right)
    if not left_tokens or not right_tokens or len(left_tokens) != len(right_tokens):
        return False
    if left_tokens[-1] != right_tokens[-1]:
        return False
    return all(
        a == b
        or (len(a) == 1 and a.isalpha() and b.isalpha() and b.startswith(a))
        or (len(b) == 1 and b.isalpha() and a.isalpha() and a.startswith(b))
        for a, b in zip(left_tokens[:-1], right_tokens[:-1], strict=True)
    )


def _author_lists_conflict(
    left: Sequence[Author],
    right: Sequence[Author],
) -> bool:
    if not left or not right:
        return False
    if len(left) != len(right):
        return True
    for left_author, right_author in zip(left, right, strict=True):
        if _author_ids_conflict(left_author, right_author) or not _author_names_equivalent(
            left_author.name, right_author.name
        ):
            return True
    return False


def _author_evidence_conflicts(
    records: Sequence[ProviderWorkEvidence],
) -> bool:
    return any(
        _author_lists_conflict(left.authors, right.authors)
        for left_index, left in enumerate(records)
        for right in records[left_index + 1 :]
    )


def _keyword_signature(keywords: Sequence[str]) -> tuple[str, ...]:
    return tuple(_normalize_text(keyword) for keyword in keywords)


def _external_identifiers(record: ProviderWorkEvidence) -> dict[str, str]:
    identifiers: dict[str, str] = {}
    for namespace, value in record.external_ids.model_dump(
        exclude_none=True
    ).items():
        if not isinstance(value, str):
            continue
        normalized_namespace = namespace.strip().casefold()
        if normalized_namespace == "doi":
            normalized_value = normalize_doi(value)
            if normalized_value is not None:
                identifiers[normalized_namespace] = normalized_value
        else:
            identifiers[normalized_namespace] = value.strip()
    return identifiers


def _identifier_values(
    records: Sequence[ProviderWorkEvidence],
    *,
    exclude: frozenset[str] = frozenset(),
) -> dict[str, set[str]]:
    values: dict[str, set[str]] = defaultdict(set)
    for record in records:
        for namespace, identifier in _external_identifiers(record).items():
            if namespace not in exclude:
                values[namespace].add(identifier)
    return values


def _snapshot_issues(
    records: Sequence[ProviderWorkEvidence],
) -> list[CanonicalizationIssue]:
    current = [
        record
        for record in records
        if record.provenance.retrieved_at
        == max(item.provenance.retrieved_at for item in records)
    ]
    provider = _provider_label(current[0].provenance.provider)
    record_id = current[0].provenance.record_id
    issues: list[CanonicalizationIssue] = []

    for field in ("title", "journal", "abstract"):
        values = [getattr(record, field) for record in current]
        normalizer = normalize_abstract if field == "abstract" else _normalize_text
        if _nonempty_conflicts(values, normalizer):
            issues.append(
                CanonicalizationIssue(
                    stage="metadata_conflict",
                    record_ids=(record_id,),
                    message=(
                        f"equally recent snapshots have conflicting "
                        f"{provider} {field}"
                    ),
                )
            )
    if _author_evidence_conflicts(current):
        issues.append(
            CanonicalizationIssue(
                stage="metadata_conflict",
                record_ids=(record_id,),
                message=f"equally recent {provider} snapshots conflict on authors",
            )
        )
    publication_dates = {
        record.publication_date
        for record in current
        if record.publication_date is not None
    }
    if len(publication_dates) > 1:
        issues.append(
            CanonicalizationIssue(
                stage="date_conflict",
                record_ids=(record_id,),
                message=(
                    f"equally recent {provider} snapshots conflict on "
                    "publication_date"
                ),
            )
        )
    keyword_sets = {
        _keyword_signature(record.author_keywords)
        for record in current
        if record.author_keywords
    }
    if len(keyword_sets) > 1:
        issues.append(
            CanonicalizationIssue(
                stage="metadata_conflict",
                record_ids=(record_id,),
                message=(
                    f"equally recent {provider} snapshots conflict on "
                    "author_keywords"
                ),
            )
        )
    for namespace, values in _identifier_values(current).items():
        if len(values) > 1:
            issues.append(
                CanonicalizationIssue(
                    stage="identifier_conflict",
                    record_ids=(record_id,),
                    message=(
                        f"equally recent {provider} snapshots conflict on "
                        f"{namespace} identifier"
                    ),
                )
            )

    date_values: dict[
        tuple[EvidenceDateKind, str | None], set[tuple[int, int | None, int | None]]
    ] = defaultdict(set)
    for record in current:
        for item in record.dates:
            if _is_complete_date(item):
                # Native fields such as published and published-print share a
                # business kind but can legitimately describe different dates.
                date_values[item.kind, item.source_label].add((item.year, item.month, item.day))
    for (date_kind, _source_label), values in date_values.items():
        if len(values) > 1:
            issues.append(
                CanonicalizationIssue(
                    stage="date_conflict",
                    record_ids=(record_id,),
                    message=(
                        f"equally recent {provider} snapshots conflict on "
                        f"{date_kind.value} date"
                    ),
                )
            )
    return issues


def _normalize_retrievals(
    records: Sequence[ProviderWorkEvidence],
) -> tuple[list[ProviderWorkEvidence], list[CanonicalizationIssue]]:
    grouped: dict[tuple[str, str, str], list[ProviderWorkEvidence]] = defaultdict(list)
    for record in records:
        # A provider record ID can occur with distinct DOIs; never discard either work.
        grouped[(*_record_key(record), _record_doi(record) or "")].append(record)

    normalized: list[ProviderWorkEvidence] = []
    issues: list[CanonicalizationIssue] = []
    for key in sorted(grouped):
        snapshots = grouped[key]
        issues.extend(_snapshot_issues(snapshots))
        # Keep bounded invocation evidence: another snapshot may supply missing
        # fields or date/identity evidence. Source provenance is deduplicated later.
        normalized.extend(sorted(snapshots, key=evidence_key))
    return normalized, issues


def _record_doi(record: ProviderWorkEvidence) -> str | None:
    return normalize_external_id("doi", record.external_ids.doi)


def _group_records(
    records: Sequence[ProviderWorkEvidence],
) -> list[tuple[int, ...]]:
    components: list[set[int]] = []
    identifiers: list[set[tuple[str, str]]] = []
    for index, record in enumerate(records):
        keys = set(evidence_identifiers(record))
        matches = [position for position, existing in enumerate(identifiers) if keys & existing]
        group = {index}
        for position in reversed(matches):
            group.update(components.pop(position))
            keys.update(identifiers.pop(position))
        components.append(group)
        identifiers.append(keys)
    return [tuple(sorted(group)) for group in components]


def _doi_evidence_issues(
    doi: str,
    records: Sequence[ProviderWorkEvidence],
) -> list[CanonicalizationIssue]:
    # A connected research work may contain several DOI/version records. Only
    # compare observations of the selected DOI within the same declared version.
    records = tuple(record for record in records if _record_doi(record) == doi)
    issues: list[CanonicalizationIssue] = []
    record_ids = tuple(
        sorted({record.provenance.record_id for record in records})
    )
    by_provider: dict[tuple[str, str], list[ProviderWorkEvidence]] = defaultdict(list)
    for record in records:
        by_provider[(record.provenance.provider.strip().casefold(), record.provenance.version or "")].append(record)

    for provider_key, provider_records in sorted(by_provider.items()):
        provider = _provider_label(provider_records[0].provenance.provider)
        for field in ("title", "journal", "abstract"):
            values = [getattr(record, field) for record in provider_records]
            normalizer = (
                normalize_abstract if field == "abstract" else _normalize_text
            )
            if _nonempty_conflicts(values, normalizer):
                issues.append(
                    CanonicalizationIssue(
                        stage="metadata_conflict",
                        record_ids=record_ids,
                        message=(
                            f"DOI {doi} has conflicting "
                            f"{provider} {field}"
                        ),
                    )
                )
        if _author_evidence_conflicts(provider_records):
            issues.append(
                CanonicalizationIssue(
                    stage="metadata_conflict",
                    record_ids=record_ids,
                    message=(
                        f"DOI {doi} has conflicting "
                        f"{provider} authors"
                    ),
                )
            )
        publication_dates = {
            record.publication_date
            for record in provider_records
            if record.publication_date is not None
        }
        if len(publication_dates) > 1:
            issues.append(
                CanonicalizationIssue(
                    stage="date_conflict",
                    record_ids=record_ids,
                    message=(
                        f"DOI {doi} has conflicting "
                        f"{provider} publication_date"
                    ),
                )
            )
        keyword_sets = {
            _keyword_signature(record.author_keywords)
            for record in provider_records
            if record.author_keywords
        }
        if len(keyword_sets) > 1:
            issues.append(
                CanonicalizationIssue(
                    stage="metadata_conflict",
                    record_ids=record_ids,
                    message=(
                        f"DOI {doi} has conflicting "
                        f"{provider} author_keywords"
                    ),
                )
            )
        for namespace, values in _identifier_values(
            provider_records,
            exclude=frozenset({provider_key}),
        ).items():
            if len(values) > 1:
                issues.append(
                    CanonicalizationIssue(
                        stage="identifier_conflict",
                        record_ids=record_ids,
                        message=(
                            f"DOI {doi} has conflicting "
                            f"{provider} {namespace} identifiers"
                        ),
                    )
                )
    return issues


def _publication_date(record: ProviderWorkEvidence) -> str | None:
    if record.publication_date:
        return record.publication_date
    # Bibliographic dates belong to one source version; no cross-version mixing.
    for kind in _DATE_PRECEDENCE:
        values = [_date_value(item) for item in record.dates if item.kind == kind]
        if values:
            return min(values)
    return None


def _deduplicate_sources(
    records: Iterable[ProviderWorkEvidence],
) -> tuple[MetadataSource, ...]:
    sources: dict[tuple[str, str], MetadataSource] = {}
    observed = (source for record in records for source in
                ((record.provenance, *record.locations) if record.provenance.provider == 'pmlr' else (record.provenance,)))
    for source in observed:
        key = (source.provider, source.record_id)
        existing = sources.get(key)
        if existing is None:
            sources[key] = source
        else:
            selected = max((existing, source), key=lambda item: (item.retrieved_at, item.model_dump_json()))
            sources[key] = selected.model_copy(update={
                "role": "discovery" if "discovery" in {existing.role, source.role} else selected.role,
                "licenses": tuple(sorted(set(existing.licenses + source.licenses))),
                "note": "; ".join(sorted({part for note in (existing.note, source.note) if note for part in note.split("; ") if part})) or None,
            })
    return tuple(sources[key] for key in sorted(sources))


def _merged_external_ids(
    representative: ProviderWorkEvidence,
    records: Sequence[ProviderWorkEvidence],
) -> ExternalIds:
    values = representative.external_ids.model_dump(exclude_none=False)
    for record in records:
        for namespace, identifier in record.external_ids.model_dump(
            exclude_none=True
        ).items():
            if values.get(namespace) is None:
                values[namespace] = identifier
    return ExternalIds.model_validate(values)





def _is_preprint(record: ProviderWorkEvidence) -> bool:
    return record.publication_type == "preprint" or (
        record.publication_type is None and record.provenance.provider in {"arxiv", "biorxiv", "medrxiv"})


def _finalize_dates(records, direct_records):
    from allfold.paper_dates import collect_dates, first_public_date
    from allfold.paper_versions import linked_version_records

    evidence = collect_dates(records)
    if len(records) == len(direct_records):
        return {"first_public_at": first_public_date(evidence)}, evidence
    linked = linked_version_records(direct_records, (record for record in records if record not in direct_records))
    return {"first_public_at": first_public_date(collect_dates((*direct_records, *linked)))}, evidence


def _source_identity(record: ProviderWorkEvidence):
    if _is_preprint(record):
        platforms = {namespace for namespace, _ in evidence_identifiers(record)
                     if namespace in {"arxiv", "biorxiv", "medrxiv"}}
        if len(platforms) == 1:
            return PreprintPlatform(platform=platforms.pop())
    if record.source_identity is not None:
        return record.source_identity
    if not _is_preprint(record) and (identifiers := reliable_serial_identifiers(record.journal_issns)):
        return SerialSource(other_issns=identifiers)
    return None


def _build_paper(
    component: Sequence[int],
    records: Sequence[ProviderWorkEvidence],
    issues: list[CanonicalizationIssue],
    *,
    linked_evidence=False,
) -> CanonicalPaper | None:
    evidence = tuple(records[index] for index in component)
    record_ids = tuple(sorted({record.provenance.record_id for record in evidence}))
    if not any(evidence_identifiers(record) for record in evidence):
        issues.append(CanonicalizationIssue("missing_identity", "provider evidence has no reliable identity", record_ids))
        return None
    order = {provider: rank for rank, provider in enumerate((
        "wos", "pubmed", "crossref", "europe_pmc", "openalex", "arxiv", "biorxiv", "medrxiv"))}
    ordered = sorted(evidence, key=lambda record: (
        _is_preprint(record),
        order.get(record.provenance.provider.casefold(), 99),
        record.provenance.role == "supplement",
        _record_key(record), evidence_key(record),
    ))
    primary = next(record for record in ordered if evidence_identifiers(record))
    direct_records = tuple(record for record in ordered if _is_preprint(record) == _is_preprint(primary))
    if linked_evidence:
        # Completion also receives relation-linked results. Only the component
        # rooted at the selected Work contributes bibliography and direct IDs.
        position = direct_records.index(primary)
        group = next(group for group in _group_records(direct_records) if position in group)
        direct_records = tuple(direct_records[index] for index in group)

    def field(name):
        return next((getattr(record, name) for record in direct_records if getattr(record, name)), None)

    title = field("title")
    if title is None and linked_evidence:
        # Native publication-link responses can lack a formal title. The
        # completion view can display the linked work's title.
        title = next((record.title for record in ordered if record.title), None)
    if title is None:
        issues.append(CanonicalizationIssue("insufficient_metadata", "provider evidence lacks title", record_ids))
        return None
    doi = next((value for record in direct_records if (value := _record_doi(record))), None)
    abstract = next((record.abstract for record in direct_records
                     if record.abstract and normalize_abstract(record.abstract)), None)
    if doi:
        issues.extend(_doi_evidence_issues(doi, direct_records))
    source_record = next((record for record in direct_records
                          if record.source_identity or record.journal or record.conference or record.source_name), primary)
    source = _source_identity(source_record)
    if source is None:
        name = source_record.source_name or source_record.journal or source_record.conference
        source = next((identity for record in direct_records
                       if (record.source_name or record.journal or record.conference) == name
                       and (identity := _source_identity(record)) is not None), None)
    source_name = source_record.source_name or source_record.journal or source_record.conference
    journal, conference = source_record.journal, source_record.conference
    preprint_relations = tuple(dict.fromkeys(ref for record in ordered for ref in record.related_ids if ref.relation))
    associations = tuple(dict.fromkeys(
        ref for record in direct_records for ref in (*record.associations, *record.related_ids) if not ref.relation))
    preprint_dois = {ref.record_id for ref in preprint_relations if ref.provider in {"doi", "biorxiv", "medrxiv"}}
    associations += tuple(ProviderRecordRef(provider="doi", record_id=value)
                     for value in sorted({value for record in direct_records for value in record.related_dois}
                                         - preprint_dois - ({doi} if doi else set()))
                     if ProviderRecordRef(provider="doi", record_id=value) not in associations)
    dates, date_evidence = _finalize_dates(ordered, direct_records)
    return CanonicalPaper(
        date_evidence=date_evidence,
        metadata=CanonicalMetadata(
            **dates,
            title=title,
            journal=journal,
            conference=conference,
            publication_type=primary.publication_type or (
                "preprint" if _is_preprint(primary) else "conference" if conference else "journal" if journal else None),
            publication_date=next((value for record in direct_records if (value := _publication_date(record))), None),
            abstract=abstract,
            author_keywords=field("author_keywords") or (),
        ),
        external_ids=_merged_external_ids(primary, direct_records).model_copy(
            update={"doi": doi},
        ),
        authors=field("authors") or (),
        indexed_terms=tuple(dict.fromkeys(term for record in direct_records for term in record.indexed_terms)),
        topics=tuple(dict.fromkeys(term for record in direct_records for term in record.provider_topics)),
        sources=_deduplicate_sources(evidence),
        source_identity=source, source_name=source_name, source_type=source_record.source_type,
        journal_issns=source.identifiers if isinstance(source, SerialSource) else (),
        volume=source_record.volume, issue=source_record.issue, pages=source_record.pages,
        article_number=source_record.article_number,
        references=tuple(dict.fromkeys(ref for record in direct_records for ref in record.references)),
        citations=tuple(dict.fromkeys(ref for record in direct_records for ref in record.citations)),
        related_works=tuple(dict.fromkeys(ref for record in direct_records for ref in record.related_works)),
        associations=associations, preprint_relations=preprint_relations,
        citation_counts=latest_citation_counts(fact for record in direct_records for fact in record.citation_counts),
    )


def canonicalize_records(
    records: Sequence[ProviderWorkEvidence],
) -> CanonicalizationResult:
    """Consolidate provider-neutral evidence into canonical papers."""

    normalized, components, issues = _consolidation_parts(records)
    papers = tuple(
        paper
        for component in components
        if (paper := _build_paper(component, normalized, issues)) is not None
    )
    unique_issues = sorted(
        set(issues),
        key=lambda issue: (issue.stage, issue.record_ids, issue.message),
    )
    return CanonicalizationResult(
        papers=papers, issues=tuple(unique_issues),
    )


def _consolidation_parts(
    records: Sequence[ProviderWorkEvidence],
) -> tuple[
    list[ProviderWorkEvidence],
    list[tuple[int, ...]],
    list[CanonicalizationIssue],
]:
    normalized, issues = _normalize_retrievals(records)
    return normalized, _group_records(normalized), issues


def consolidate_evidence(
    records: Sequence[ProviderWorkEvidence],
) -> EvidenceConsolidationResult:
    """Normalize snapshots and group only by shared reliable identities."""

    normalized, components, issues = _consolidation_parts(records)
    clusters = tuple(
        EvidenceCluster(
            evidence=tuple(normalized[index] for index in component)
        )
        for component in components
    )
    unique_issues = sorted(
        set(issues),
        key=lambda issue: (issue.stage, issue.record_ids, issue.message),
    )
    return EvidenceConsolidationResult(
        clusters=clusters,
        issues=tuple(unique_issues),
    )


def completion_metadata(records: Sequence[ProviderWorkEvidence]) -> CanonicalPaper:
    """Combine response-bound facts for one selected Paper, including linked versions.

    This does not establish identity or create a Paper. The caller validates the
    response chain against its saved target and commits only eligible fields.
    """
    normalized, issues = _normalize_retrievals(records)
    paper = _build_paper(tuple(range(len(normalized))), normalized, issues, linked_evidence=True)
    if paper is None:
        raise ValueError('Completion response has insufficient metadata')
    return paper
