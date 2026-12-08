"""Shared external-identifier normalization."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from allfold.url_safety import normalize_public_http_url


_ISSN_PATTERN = re.compile(r"^[0-9]{4}-[0-9]{3}[0-9X]$")


def normalize_journal_issn(raw: str) -> str:
    """Normalize one ISSN/eISSN and validate its checksum."""
    digits = raw.strip().upper().replace("-", "")
    issn = f"{digits[:4]}-{digits[4:]}"
    if not _ISSN_PATTERN.fullmatch(issn):
        raise ValueError(f"invalid ISSN/EISSN {raw!r}; expected NNNN-NNNN")
    values = [10 if character == "X" else int(character) for character in digits]
    if sum(value * weight for value, weight in zip(values, range(8, 0, -1))) % 11:
        raise ValueError(f"invalid ISSN/EISSN checksum for {issn!r}")
    return issn


def normalize_openalex_source_id(raw: Any, *, allow_legacy: bool = False) -> str | None:
    """Recognize a native Source ID or its canonical OpenAlex URL."""
    if not isinstance(raw, str):
        return None
    match = re.fullmatch(r"(?:https://openalex[.]org/)?(S[0-9]+)", raw.strip(), re.I)
    return match[1].upper() if match and (allow_legacy or match[1][1] != '0') else None


def normalize_doi(value: Any) -> str | None:
    """Normalize a DOI without imposing syntax beyond the existing provider contract."""

    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError("invalid DOI")
    doi = value.strip()
    doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", doi, flags=re.IGNORECASE).strip()
    if not doi:
        return None
    return doi.casefold()


def valid_doi(value: str | None) -> str | None:
    doi = normalize_doi(value)
    return doi if doi and re.fullmatch(r"10\.\d{4,9}/[^\s]+", doi) else None



RELIABLE_NAMESPACES = frozenset({"doi", "openalex", "arxiv", "europe_pmc", "pmid", "pmcid", "wos", "biorxiv", "medrxiv", "pmlr"})
PMLR_ORIGIN = 'https://proceedings.mlr.press'


def pmlr_article_identity(value: Any) -> str | None:
    """Read a PMLR volume and article key from an exact publisher landing URL."""
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r'https?://proceedings\.mlr\.press/(v[1-9][0-9]*)/([A-Za-z0-9][A-Za-z0-9_-]*)\.html', value)
    return f'pmlr-{match[1]}-{match[2]}' if match else None


def pmlr_article_path(identifier: str) -> str:
    _, volume, key = identifier.split('-', 2)
    return f'/{volume}/{key}.html'


def pmlr_body_url(identifier: str, url: str | None) -> bool:
    """Recognize the publication's PDF on PMLR or its official volume repository."""
    _, volume, key = identifier.split('-', 2)
    return url in {f'{PMLR_ORIGIN}/{volume}/{key}/{key}.pdf',
                   f'https://raw.githubusercontent.com/mlresearch/{volume}/main/assets/{key}/{key}.pdf'}


def normalize_external_id(namespace: str, value: Any) -> str | None:
    """Normalize only explicit strong identifiers; unknown namespaces are descriptive."""
    if namespace not in RELIABLE_NAMESPACES or not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    if namespace in {"doi", "biorxiv", "medrxiv"}:
        doi = valid_doi(value)
        if doi and doi.startswith("10.48550/arxiv.") and (family := normalize_external_id("arxiv", doi[15:])):
            return "10.48550/arxiv." + family
        if doi and namespace in {"biorxiv", "medrxiv"}:
            return re.sub(r"v[0-9]+$", "", doi)
        return doi
    if namespace == "openalex":
        value = value.removeprefix("https://openalex.org/").upper()
        return value if re.fullmatch(r"W[0-9]+", value) else None
    if namespace == "arxiv":
        value = re.sub(r"^https?://arxiv\.org/abs/", "", value)
        value = re.sub(r"v[0-9]+$", "", value)
        return value if re.fullmatch(r"(?:[0-9]{4}\.[0-9]{4,5}|[a-z-]+(?:\.[A-Z]{2})?/[0-9]{7})", value) else None
    if namespace == "pmlr":
        if re.fullmatch(r'pmlr-v[1-9][0-9]*-[A-Za-z0-9][A-Za-z0-9_-]*', value):
            return value
        return pmlr_article_identity(value)
    if namespace == "europe_pmc":
        source, separator, identifier = value.partition(":")
        return (f"{source.upper()}:{identifier}" if separator and re.fullmatch(r"[A-Za-z0-9]+", source)
                and re.fullmatch(r"[A-Za-z0-9]+", identifier) else None)
    if namespace == "wos":
        match = re.fullmatch(r"WOS:([0-9]+|[A-Z0-9]{15})", value, re.I | re.ASCII)
        if match and any(character.isdigit() for character in match[1]):
            return value.upper()
        return None
    if namespace == "pmid":
        value = re.sub(r"^https?://(?:pubmed\.ncbi\.nlm\.nih\.gov/|(?:www\.)?ncbi\.nlm\.nih\.gov/pubmed/)", "", value, flags=re.I).rstrip("/")
        return value if re.fullmatch(r"[0-9]+", value) else None
    if namespace == "pmcid":
        value, is_uri = re.subn(r"^https?://(?:(?:www\.)?ncbi\.nlm\.nih\.gov/pmc/articles/|pmc\.ncbi\.nlm\.nih\.gov/articles/)", "", value, flags=re.I)
        value = value.rstrip('/').upper()
        if is_uri and value.isascii() and value.isdigit():
            value = 'PMC' + value
        return value if re.fullmatch(r"PMC[0-9]+", value) else None
    return value


def strong_identifiers(external_ids: Any) -> frozenset[tuple[str, str]]:
    values = external_ids.model_dump(exclude_none=True) if hasattr(external_ids, "model_dump") else external_ids
    identities = {(namespace, normalized) for namespace, value in (values or {}).items()
                  if (normalized := normalize_external_id(namespace, value)) is not None}
    for namespace, value in tuple(identities):
        if namespace == "doi" and value.startswith("10.48550/arxiv."):
            if arxiv := normalize_external_id("arxiv", value.removeprefix("10.48550/arxiv.")):
                identities.add(("arxiv", arxiv))
    return frozenset(identities)


def paper_identifiers(paper: Any) -> frozenset[tuple[str, str]]:
    return strong_identifiers(paper.external_ids)


def evidence_identifiers(record: Any) -> frozenset[tuple[str, str]]:
    """Direct identifiers only: version relations never establish Paper ownership."""
    return strong_identifiers(record.external_ids)


def related_identifiers(record: Any) -> frozenset[tuple[str, str]]:
    """Operation-local query links, never a persistent identity index."""
    identities = set(evidence_identifiers(record))
    for doi in record.related_dois:
        identities.update(strong_identifiers({'doi': doi}))
    for reference in record.related_ids:
        namespace = ('doi' if reference.provider in {'biorxiv', 'medrxiv'} else
                     'pmid' if reference.provider == 'pubmed' else reference.provider)
        identities.update(strong_identifiers({namespace: reference.record_id}))
    return frozenset(identities)


def native_rxiv_doi(value: str) -> str | None:
    """Recognize a DOI that can name a bioRxiv or medRxiv article route."""
    doi = normalize_external_id('biorxiv', value)
    return doi if doi and re.fullmatch(r'10\.(?:1101|64898)/[a-z0-9][a-z0-9.-]*', doi) else None


@dataclass(frozen=True)
class NativePreprintLocation:
    platform: str
    identifier: str
    version: str | None
    is_pdf: bool

    @property
    def identity(self) -> tuple[str, str]:
        return self.platform, self.identifier


def native_preprint_location(value: Any) -> NativePreprintLocation | None:
    """Identify the exact native article or body route and its explicit version."""
    if not isinstance(value, str):
        return None
    try:
        if not normalize_public_http_url(value):
            return None
        url = urlsplit(value)
        if url.port not in {None, 80 if url.scheme == 'http' else 443}:
            return None
    except ValueError:
        return None
    if url.hostname in {'arxiv.org', 'www.arxiv.org', 'export.arxiv.org'}:
        matched = re.fullmatch(r'/(abs|pdf)/(.+?)(v[1-9][0-9]{0,62})?(\.pdf)?', url.path)
        if matched and (identifier := normalize_external_id('arxiv', matched[2])) == matched[2]:
            if matched[1] == 'pdf' or not matched[4]:
                return NativePreprintLocation('arxiv', identifier, matched[3], matched[1] == 'pdf')
    for platform in ('biorxiv', 'medrxiv'):
        if url.hostname in {platform + '.org', 'www.' + platform + '.org'}:
            matched = re.fullmatch(r'/content/((?:10\.1101|10\.64898)/[A-Za-z0-9.-]+?)(v[1-9][0-9]{0,62})?(\.full(?:\.pdf)?)?', url.path)
            if matched and (doi := native_rxiv_doi(matched[1])) == matched[1].casefold():
                return NativePreprintLocation(platform, doi, matched[2], matched[3] == '.full.pdf')
    return None


def supported_preprint_uri(value: Any) -> tuple[str, str] | None:
    """Interpret an official preprint relation without session or query fields."""
    if location := native_preprint_location(value):
        url = urlsplit(value)
        if not (url.query or url.fragment):
            return location.identity
    return None
