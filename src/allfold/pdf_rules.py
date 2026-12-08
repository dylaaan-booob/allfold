"""Pure, lazy P1/P2 PDF candidates for an already identified Paper.

These functions perform no requests and make no PDF-success claims. Consume one
candidate, report its result to the discovery coordinator, and only then advance
the iterator. Host routing uses the actual content URL rather than DOI prefixes.
"""

from __future__ import annotations

import json
import re
from importlib.resources import files
from dataclasses import dataclass, field as dataclass_field
from typing import Iterator, Literal
from urllib.parse import parse_qs, quote, unquote, urlsplit, urlunsplit

import httpx

from allfold.identifiers import native_preprint_location, native_rxiv_doi, normalize_external_id, pmlr_body_url, valid_doi
from allfold.pdf_catalog import API_CATALOG, RULE_CATALOG
from allfold.pdf_facts import hosted_preprint_url, is_published_pdf_version
from allfold.url_safety import normalize_public_http_url


ARTICLE_TYPES = frozenset({'journal-article', 'conference-paper'})


def _bounded(value: str | None, limit: int, name: str, *, required: bool = False) -> None:
    if value is None and not required:
        return
    if not isinstance(value, str) or (required and not value) or len(value) > limit or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError(f'invalid {name}')


@dataclass(frozen=True)
class PdfTarget:
    """Immutable original target; DOI request spelling is intentionally retained."""

    paper_id: str
    doi: str | None = None
    platform: str | None = None
    content_host: str | None = None
    article_url: str | None = dataclass_field(default=None, repr=False)
    content_type: str = 'unknown'
    direct_identities: tuple[tuple[str, str], ...] = ()
    preprint_links: tuple[str, ...] = dataclass_field(default=(), repr=False)
    publisher_url: str | None = dataclass_field(default=None, repr=False)

    def __post_init__(self) -> None:
        if not self.paper_id:
            raise ValueError('Paper binding is required')
        for value, limit, name in ((self.paper_id, 128, 'Paper binding'), (self.doi, 512, 'DOI'),
                                   (self.platform, 64, 'platform'), (self.content_host, 253, 'host'),
                                   (self.content_type, 64, 'content type')):
            _bounded(value, limit, name)
        if self.article_url is not None:
            normalize_public_http_url(self.article_url)
        if self.publisher_url is not None:
            normalize_public_http_url(self.publisher_url)
        if not isinstance(self.direct_identities, tuple) or len(self.direct_identities) > 64:
            raise ValueError('Direct Paper identities require a bounded immutable closure')
        for pair in self.direct_identities:
            if (not isinstance(pair, tuple) or len(pair) != 2
                    or not all(isinstance(value, str) for value in pair)
                    or len(pair[1]) > 512 or normalize_external_id(*pair) != pair[1]):
                raise ValueError('Direct Paper identities must be canonical reliable identities')
        if (not isinstance(self.preprint_links, tuple)
                or any(native_preprint_location(url) is None for url in self.preprint_links)):
            raise ValueError('Native preprint links must be official URLs')

    @property
    def direct_dois(self) -> frozenset[str]:
        values = {value for kind, value in self.direct_identities if kind == 'doi'}
        if self.identity_doi:
            values.add(self.identity_doi)
        return frozenset(values)

    @property
    def identity_doi(self) -> str | None:
        return valid_doi(self.doi)

    def on_registered_publisher(self, url: str | None) -> bool:
        if self.content_type not in ARTICLE_TYPES or not self.publisher_url or not url:
            return False
        registered, observed = urlsplit(self.publisher_url), urlsplit(url)
        return (registered.hostname is not None and observed.hostname is not None
                and registered.hostname.removeprefix('www.') == observed.hostname.removeprefix('www.')
                and not (registered.scheme == 'https' and observed.scheme != 'https'))

    @property
    def preprint_identity(self) -> tuple[str, str] | None:
        if self.content_type != 'preprint':
            return None
        families = {(namespace, value) for namespace, value in self.direct_identities if namespace == 'arxiv'}
        families.update((namespace, doi) for namespace, value in self.direct_identities
            if namespace in {'biorxiv', 'medrxiv'} and (doi := native_rxiv_doi(value)))
        rxiv_platforms = {platform for platform, _ in families if platform in {'biorxiv', 'medrxiv'}}
        if self.platform in {'biorxiv', 'medrxiv'}:
            rxiv_platforms.add(self.platform)
        for doi in self.direct_dois:
            if doi.startswith('10.48550/arxiv.'):
                if identifier := normalize_external_id('arxiv', doi.removeprefix('10.48550/arxiv.')):
                    families.add(('arxiv', identifier))
            elif (identifier := native_rxiv_doi(doi)) and rxiv_platforms:
                families.update((platform, identifier) for platform in rxiv_platforms)
        return next(iter(families)) if len(families) == 1 else None


def body_resource_key(url: str) -> str:
    """Compare validated HTTP resources while leaving path, query and request spelling intact."""
    base = url.partition('#')[0]
    parsed = urlsplit(base)
    host = parsed.hostname
    if not host.isascii():
        try:
            host = httpx.URL(scheme=parsed.scheme, host=host).raw_host.decode('ascii')
        except httpx.InvalidURL:
            pass  # An unmappable host supplies only its observed spelling.
    if ':' in host:
        host = '[' + host + ']'
    port = parsed.port
    if port is not None and port != (443 if parsed.scheme == 'https' else 80):
        host += f':{port}'
    query = '?' + parsed.query if '?' in base else ''
    return f'{parsed.scheme}://{host}{parsed.path or "/"}{query}'


@dataclass(frozen=True)
class PdfCandidate:
    target: PdfTarget
    stage: Literal['P1', 'P2', 'P3', 'P4', 'P5']
    rule_id: str
    platform: str
    url: str = dataclass_field(repr=False)
    reader_kind: str | None = None
    referer: str | None = dataclass_field(default=None, repr=False)
    field: str | None = None
    credential: str | None = None
    accept: str | None = None
    action: str | None = None
    # Ephemeral host-captured access inherited only by this source's descendants.
    # Never accepted from the renderer or persisted in discovery facts.
    access: object = dataclass_field(default=None, repr=False, compare=False)
    recover_access: bool = dataclass_field(default=False, repr=False, compare=False)
    referer_observed: bool = dataclass_field(default=False, repr=False, compare=False)
    article_verified: bool = dataclass_field(default=False, repr=False, compare=False)

    # Canonical resource keys learned on this article/Reader chain. Requests use url unchanged.
    excluded_urls: frozenset[str] = dataclass_field(default=frozenset(), repr=False, compare=False)
    source_version: str | None = None
    publisher_entry: str | None = dataclass_field(default=None, repr=False, compare=False)

    def accepts_url(self, url: str) -> bool:
        if not body_url_eligible(self.target, url) or self.excluded_urls and body_resource_key(url) in self.excluded_urls:
            return False
        if self.rule_id == 'R036' and self.source_version == 'publishedVersion':
            return any(namespace == 'pmlr' and pmlr_body_url(identifier, body_resource_key(url))
                       for namespace, identifier in self.target.direct_identities)
        return True

    def accepts_transfer(self, url: str) -> bool:
        if not self.accepts_url(url):
            return False
        return self.target.content_type != 'preprint' or native_preprint_location(url).is_pdf

    def transferred_version(self, url: str) -> str | None:
        if self.target.content_type == 'preprint':
            return native_preprint_location(url).version
        return self.source_version

    def verified_publication_version(self) -> str | None:
        if self.source_version is not None:
            return self.source_version if is_published_pdf_version(self.source_version) else None
        return 'publishedVersion' if self.publisher_entry is not None else None

    def __post_init__(self) -> None:
        if not isinstance(self.target, PdfTarget) or self.stage not in {'P1', 'P2', 'P3', 'P4', 'P5'}:
            raise ValueError('invalid candidate target/stage')
        for value, name in ((self.rule_id, 'rule'), (self.platform, 'platform')):
            _bounded(value, 64, name, required=True)
        if not isinstance(self.url, str) or not normalize_public_http_url(self.url):
            raise ValueError('invalid candidate URL')
        if self.referer is not None:
            normalize_public_http_url(self.referer)
        if self.publisher_entry is not None:
            normalize_public_http_url(self.publisher_entry)
        _bounded(self.source_version, 64, 'PDF source version')


# The existing Atypon response-parser family also shares a DOI PDF entry.
ATYPON_HOSTS = frozenset({
    'onlinelibrary.wiley.com', 'journals.sagepub.com', 'www.tandfonline.com',
    'www.annualreviews.org', 'pubs.aiaa.org', 'www.liebertpub.com',
    'www.worldscientific.com', 'epubs.siam.org',
})

# Exact content Hosts only. Aliases here are known public site Hosts, never
# institution/proxy suffix matching. Unrecognised Hosts still permit generic P3.
HOST_PLATFORMS = {
    'link.springer.com': 'springer', 'onlinelibrary.wiley.com': 'wiley',
    'www.tandfonline.com': 'taylor_francis', 'www.nejm.org': 'nejm',
    'journals.sagepub.com': 'sage', 'www.annualreviews.org': 'annual_reviews',
    'www.frontiersin.org': 'frontiers', 'dl.acm.org': 'acm',
    'projecteuclid.org': 'project_euclid', 'arc.aiaa.org': 'aiaa',
    'www.ajronline.org': 'ajr', 'www.spiedigitallibrary.org': 'spie',
    'www.science.org': 'science', 'www.pnas.org': 'pnas',
    'pubs.rsna.org': 'rsna', 'www.worldscientific.com': 'world_scientific',
    'journals.plos.org': 'plos', 'academic.oup.com': 'oup',
    'www.jstor.org': 'jstor', 'www.cell.com': 'cell',
    'www.sciencedirect.com': 'sciencedirect', 'ieeexplore.ieee.org': 'ieee',
    'www.clinicalkey.com': 'clinicalkey', 'www.nature.com': 'nature',
    'www.palgrave-journals.com': 'nature', 'iopscience.iop.org': 'iop',
    'journals.aps.org': 'aps', 'ascopubs.org': 'asco',
    'ahajournals.org': 'aha', 'www.ahajournals.org': 'aha',
    'journals.healio.com': 'healio', 'journals.uchicago.edu': 'chicago',
    'jmlr.org': 'jmlr', 'www.jmlr.org': 'jmlr',
    'proceedings.mlr.press': 'pmlr', 'pubs.acs.org': 'acs',
    'www.mdpi.com': 'mdpi',
}


def content_host(target: PdfTarget) -> str | None:
    """A real landing URL takes precedence over a stale publisher/Host hint."""
    if target.article_url:
        return urlsplit(target.article_url).hostname
    if target.content_host:
        host = target.content_host.lower()
        # Validate hints as Hosts, not arbitrary netlocs with ports or userinfo.
        if host in HOST_PLATFORMS or host in ATYPON_HOSTS:
            return host
    return None


def content_platform(target: PdfTarget) -> str | None:
    host = content_host(target)
    if _elsevier_linking_pii(target.article_url):
        return 'sciencedirect'
    return HOST_PLATFORMS.get(host) or ('atypon' if host in ATYPON_HOSTS else None)


def _doi(target: PdfTarget) -> str | None:
    if not target.identity_doi:
        return None
    return re.sub(r'^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)', '', target.doi.strip(), flags=re.I).strip()


def _component(value: str) -> str:
    # encodeURIComponent spelling, including literal parentheses. Preserve valid
    # escaped octets exactly; a UTF-8 decode/re-encode would corrupt values such
    # as %FF and rewrite already escaped components.
    return quote(re.sub(r'%(?![0-9a-fA-F]{2})', '%25', value), safe="~()*!.'-_%")


def _path_doi(value: str) -> str:
    # DOI multi-level suffix remains a path; query delimiters do not become URL
    # delimiters. Existing escapes are retained rather than encoded a second time.
    return quote(re.sub(r'%(?![0-9a-fA-F]{2})', '%25', value), safe="/:%~()*!.'-_$&+,;=@")


_P1 = {
    'springer': ('R001', '/content/pdf/{component}.pdf'),
    'wiley': ('R002', '/doi/pdfdirect/{doi}?download=true'),
    'taylor_francis': ('R003', '/doi/pdf/{doi}'),
    'nejm': ('R004', '/doi/pdf/{doi}'),
    'sage': ('R005', '/doi/pdf/{doi}'),
    'annual_reviews': ('R006', '/doi/pdf/{doi}'),
    'frontiers': ('R007', '/articles/{doi}/pdf'),
    'acm': ('R008', '/doi/pdf/{doi}?download=true'),
    'project_euclid': ('R009', '/journalArticle/Download?urlId={component}'),
    'aiaa': ('R010', '/doi/pdf/{doi}'),
    'ajr': ('R011', '/doi/pdf/{doi}?download=true'),
    'science': ('R014', '/doi/pdf/{doi}'),
    'pnas': ('R015', '/doi/pdf/{doi}'),
    'rsna': ('R016', '/doi/pdf/{doi}?download=true'),
    'world_scientific': ('R017', '/doi/pdf/{doi}?download=true'),
}


# Shared with the detached Document and live native form selection.
_BODY_ROUTES = {host: (re.compile(group['path']), group.get('query'))
    for group in json.loads(files('allfold').joinpath('pdf_body_routes.json').read_text())
    for host in group['hosts']}


def _route_doi(value):
    decoded = unquote(value, errors='surrogateescape')
    # Decode one layer on each side. Keep non-UTF-8 escapes distinct and never
    # use a decoded spelling as the request URL.
    if re.fullmatch(r'10\.[0-9]{4,9}/[^\s]+', value, re.I) or re.fullmatch(r'10\.[0-9]{4,9}/[^\s]+', decoded, re.I):
        return decoded.casefold()
    return None


def body_url_eligible(target: PdfTarget, url: str) -> bool:
    """Reject an explicit role or a comparable foreign DOI, leaving request bytes intact."""
    if target.content_type == 'preprint':
        location = native_preprint_location(url)
        return location is not None and location.identity == target.preprint_identity
    if target.content_type in ARTICLE_TYPES and hosted_preprint_url(url):
        return False
    parsed = urlsplit(url)
    host = parsed.hostname
    query = None
    if host == 'journals.plos.org':
        fields = parse_qs(parsed.query, keep_blank_values=True)
        types = fields.get('type')
        if types and 'manuscript' in types:
            return False
        if not re.fullmatch(r'/[a-z]+/article/file', parsed.path):
            return True
        if types == ['supplementary']:
            return False
        if types != ['printable']:
            return True
        query = 'id'
    else:
        route = _BODY_ROUTES.get(host)
        if not route:
            return True
        pattern, query = route
        match = pattern.fullmatch(parsed.path)
        if not match:
            return True
    if query:
        # Query parsing already decoded the component once.
        values = parse_qs(parsed.query, keep_blank_values=True, errors='surrogateescape').get(query, ())
        if len(values) != 1 or not values[0].strip():
            return True
        owner = valid_doi(values[0])
    else:
        owner = _route_doi(match[1])
    if not owner or not target.direct_dois:
        return True
    owners = {owner}
    if host == 'link.springer.com' and owner.endswith('_reference'):
        # A regular DOI ending in _reference and Springer's in-press filename
        # are both meaningful interpretations of this route.
        owners.add(owner.removesuffix('_reference'))
    return any(_route_doi(doi) in owners for doi in target.direct_dois)


def iter_preprint_candidates(target: PdfTarget, *, known_links=()) -> Iterator[PdfCandidate]:
    if (identity := target.preprint_identity) is None:
        return
    platform, identifier = identity
    if platform == 'arxiv':
        pdf = 'https://arxiv.org/pdf/' + identifier
        article = None
    else:
        article = f'https://www.{platform}.org/content/{identifier}'
        pdf = article + '.full.pdf'
    entries = []
    articles = []
    for url in (*target.preprint_links, *known_links):
        location = native_preprint_location(url)
        if location is None or location.identity != identity:
            continue
        if location.is_pdf:
            entries.append(url)
        elif platform != 'arxiv':
            parsed = urlsplit(url)
            path = parsed.path.removesuffix('.full') + '.full.pdf'
            entries.append(urlunsplit((parsed.scheme, parsed.netloc, path, '', '')))
            articles.append(url)
    entries.append(pdf)
    entries.extend(articles)
    if article:
        entries.append(article)
    for url in dict.fromkeys(entries):
        yield PdfCandidate(target, 'P1', 'PREPRINT', platform, url)


def iter_p1_candidates(target: PdfTarget, inputs: PdfRuleInputs | None = None) -> Iterator[PdfCandidate]:
    """Yield only eligible DOI templates, without precomputing later stages."""
    _check_inputs(target, inputs)
    doi = _doi(target)
    host, platform = content_host(target), content_platform(target)
    if not doi or target.content_type not in ARTICLE_TYPES:
        return
    if platform == 'project_euclid' and target.content_type != 'journal-article':
        return
    if platform in _P1:
        rule, expression = _P1[platform]
        yield PdfCandidate(target, 'P1', rule, platform,
                           'https://' + host + expression.format(doi=_path_doi(doi), component=_component(doi)))
        if platform == 'springer' and inputs and 'springer_in_press' in inputs.conditions:
            yield PdfCandidate(target, 'P1', 'R019', platform,
                               'https://' + host + '/content/pdf/' + _path_doi(doi) + '_reference.pdf')
    elif platform == 'atypon' and target.content_type == 'journal-article':
        yield PdfCandidate(target, 'P1', 'R039', platform,
                           'https://' + host + '/doi/pdf/' + _path_doi(doi))
    elif platform == 'spie':
        journal = target.content_type == 'journal-article'
        yield PdfCandidate(target, 'P1', 'R012' if journal else 'R013', platform,
                           'https://' + host + ('/journalArticle' if journal else '/Proceedings')
                           + '/Download?urlId=' + _component(doi))
    elif platform == 'plos' and target.content_type == 'journal-article':
        slug = _identifier(inputs, 'journal_slug')
        if slug in {'plosone', 'plosbiology', 'plosmedicine', 'ploscompbiol', 'plosgenetics',
                    'plospathogens', 'plosntds', 'plosclimate', 'ploswater', 'plosglobpublichealth',
                    'plosdigitalhealth', 'ploscomplexsystems', 'plosmentalhealth'}:
            yield PdfCandidate(target, 'P1', 'R018', platform, 'https://' + host + '/' + slug
                               + '/article/file?id=' + _component(doi) + '&type=printable')


def _check_inputs(target: PdfTarget, inputs: PdfRuleInputs | None) -> None:
    if inputs is not None and inputs.target != target:
        raise ValueError('PDF rule inputs belong to another target')


@dataclass(frozen=True)
class PdfRuleInputs:
    """Verified facts bound to this exact Paper, never ordinary metadata.sources."""

    target: PdfTarget
    identifiers: tuple[tuple[str, str], ...] = ()
    conditions: frozenset[str] = frozenset()
    alternative_ids: tuple[str, ...] = ()
    known_pdf_urls: tuple[KnownPdfUrl, ...] = ()
    clinicalkey_query: str | None = dataclass_field(default=None, repr=False)
    credentials: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if not isinstance(self.target, PdfTarget):
            raise ValueError('original PDF target binding is required')
        if not isinstance(self.identifiers, tuple):
            raise ValueError('identifiers must be a bounded immutable tuple')
        for pair in self.identifiers:
            if not isinstance(pair, tuple) or len(pair) != 2:
                raise ValueError('identifier entries must be immutable kind/value pairs')
            kind, value = pair
            _bounded(kind, 64, 'identifier kind', required=True)
            _bounded(value, 512, 'identifier', required=True)
        if not isinstance(self.conditions, frozenset) or len(self.conditions) > 16:
            raise ValueError('conditions must be a bounded immutable set')
        for condition in self.conditions:
            _bounded(condition, 64, 'condition', required=True)
        if not isinstance(self.alternative_ids, tuple):
            raise ValueError('alternative IDs must be a bounded immutable tuple')
        for value in self.alternative_ids:
            _bounded(value, 512, 'alternative ID', required=True)
        if not isinstance(self.known_pdf_urls, tuple):
            raise ValueError('PDF URLs must be a bounded immutable tuple')
        if any(not isinstance(item, KnownPdfUrl) for item in self.known_pdf_urls):
            raise ValueError('PDF URLs must have an explicit source field')
        if sum(len(v.encode()) for pair in self.identifiers for v in pair) + sum(len(v.encode()) for v in self.alternative_ids) + sum(len(v.url.encode()) for v in self.known_pdf_urls) > 1048576:
            raise ValueError('PDF inputs exceed the memory budget')
        _bounded(self.clinicalkey_query, 1024, 'ClinicalKey query')
        if self.clinicalkey_query and any(c in self.clinicalkey_query for c in '#?\\'):
            raise ValueError('invalid ClinicalKey query')
        if not isinstance(self.credentials, frozenset) or not self.credentials <= {'ieee', 'elsevier', 'wiley_tdm', 'aps_harvest', 'springer_metadata'}:
            raise ValueError('credentials contain capability names only, never credential values')


def _identifier(inputs: PdfRuleInputs | None, kind: str) -> str | None:
    return next((value for name, value in inputs.identifiers if name == kind), None) if inputs else None


@dataclass(frozen=True)
class KnownPdfUrl:
    """An explicit target PDF field, not a URL inferred from metadata.sources."""

    url: str = dataclass_field(repr=False)
    rule_id: str
    field: str
    referer: str | None = dataclass_field(default=None, repr=False)
    reader_kind: str | None = None
    source_version: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.url, str) or not normalize_public_http_url(self.url):
            raise ValueError('invalid known PDF URL')
        item = RULE_CATALOG.get(self.rule_id) or API_CATALOG.get(self.rule_id)
        if not item or item.status in {'historical', 'extension', 'non-pdf', 'reference'} or self.rule_id == 'API01':
            raise ValueError('explicit PDF source rule and field are required')
        _bounded(self.field, 128, 'PDF source field', required=True)
        _bounded(self.reader_kind, 64, 'reader kind')
        _bounded(self.source_version, 64, 'PDF source version')
        if self.referer:
            normalize_public_http_url(self.referer)


_PII = re.compile(r'[SB][0-9]{7}[0-9X][0-9]{7}[0-9X]')
_CELL_PII = re.compile(r'[SB][0-9]{4}-[0-9]{4}\([0-9]{2}\)[0-9]{5}-[0-9X]')
_UUID = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', re.I)


def _valid_id(inputs: PdfRuleInputs | None, kinds: tuple[str, ...], pattern: re.Pattern | str) -> str | None:
    if inputs:
        return next((value for kind, value in inputs.identifiers
                     if kind in kinds and re.fullmatch(pattern, value)), None)
    return None


def _elsevier_linking_pii(article_url: str | None) -> str | None:
    if not article_url:
        return None
    url = urlsplit(article_url)
    if url.scheme != 'https' or url.hostname != 'linkinghub.elsevier.com' or url.port not in {None, 443}:
        return None
    match = re.fullmatch(r'/retrieve/pii/([^/]+)/?', url.path)
    return match[1] if match and _PII.fullmatch(match[1]) else None


def linkinghub_article_origin(article_url: str | None) -> str | None:
    """Return the publisher origin for a qualified Elsevier registered entry."""
    return 'https://www.sciencedirect.com' if _elsevier_linking_pii(article_url) else None


def _pii(target: PdfTarget, inputs: PdfRuleInputs | None) -> str | None:
    if pii := _elsevier_linking_pii(target.article_url):
        return pii
    if value := _valid_id(inputs, ('pii',), _PII):
        return value
    if inputs:
        if value := next((value for value in inputs.alternative_ids if _PII.fullmatch(value)), None):
            return value
    if target.article_url:
        path = unquote(urlsplit(target.article_url).path)
        matched = re.search(r'/pii/([^/]+)(?:/|$)', path)
        if matched and _PII.fullmatch(matched[1]):
            return matched[1]
    return None


def _cell_pii(target: PdfTarget, inputs: PdfRuleInputs | None) -> str | None:
    if value := _valid_id(inputs, ('cell_pii',), _CELL_PII):
        return value
    if target.article_url:
        url = urlsplit(target.article_url)
        matched = re.fullmatch(r'/[^/]+/(?:fulltext|pdfExtended)/([^/]+)/?', unquote(url.path))
        value = matched[1] if matched else None
        if url.path == '/action/showPdf':
            value = next(iter(parse_qs(url.query).get('pii', ())), None)
        if value and _CELL_PII.fullmatch(value):
            return value
    return None


def _ieee_number(target: PdfTarget, inputs: PdfRuleInputs | None) -> str | None:
    if value := _valid_id(inputs, ('article_number', 'arnumber'), r'[0-9]{1,16}'):
        return value
    if target.article_url:
        url = urlsplit(target.article_url)
        if matched := re.fullmatch(r'/document/([0-9]{1,16})/?', url.path):
            return matched[1]
        if url.path in {'/xpl/documentDetails.jsp', '/stamp/stamp.jsp', '/stampPDF/getPDF.jsp'}:
            value = next(iter(parse_qs(url.query).get('arnumber', ())), '')
            if re.fullmatch(r'[0-9]{1,16}', value):
                return value
    return None


def _oup_resource(target: PdfTarget, inputs: PdfRuleInputs | None) -> str | None:
    if value := _valid_id(inputs, ('resource_id',), r'[0-9]{1,16}'):
        return value
    if target.article_url:
        url = urlsplit(target.article_url)
        # Canonical journal article /journal/article/volume/issue/page/resourceId;
        # article-abstract and advance-article are the same article resource kind.
        matched = re.fullmatch(r'/[^/]+/(?:article|article-abstract)/[^/]+/[^/]+/[^/]+/([0-9]{1,16})/?', url.path)
        if not matched:
            matched = re.fullmatch(r'/[^/]+/advance-article(?:-abstract)?/doi/10\.[0-9]{4,9}/.+/([0-9]{1,16})/?', url.path)
        if matched:
            return matched[1]
        if url.path == '/Citation/Download':
            query = parse_qs(url.query)
            value = next(iter(query.get('resourceId', ())), '')
            if query.get('resourceType') == ['3'] and re.fullmatch(r'[0-9]{1,16}', value):
                return value
    return None


def _jstor_stable(target: PdfTarget, inputs: PdfRuleInputs | None) -> str | None:
    value = _identifier(inputs, 'jstor_stable_id')
    if not value and target.article_url:
        if matched := re.fullmatch(r'/stable/(?!pdf(?:plus)?/)(.+?)/?', urlsplit(target.article_url).path):
            value = unquote(matched[1])
    if value and not _UUID.fullmatch(value) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._()/-]{0,255}', value):
        if all(part not in {'', '.', '..'} for part in value.split('/')):
            return value
    return None


def needs_p2_query(target: PdfTarget, inputs: PdfRuleInputs, *, known_refresh=False) -> bool:
    """One DOI/type gate for missing routable fields or a known PDF refresh."""
    if not target.identity_doi or target.content_type not in ARTICLE_TYPES:
        return False
    if known_refresh:
        return True
    platform = content_platform(target)
    required = {'sciencedirect': _pii, 'cell': _cell_pii, 'ieee': _ieee_number,
        'oup': _oup_resource, 'jstor': _jstor_stable}
    if platform in required:
        return required[platform](target, inputs) is None
    return platform is None or (platform == 'springer'
        and not any(item.rule_id == 'API09' for item in inputs.known_pdf_urls))


def _article_transform(target: PdfTarget, platform: str | None, inputs: PdfRuleInputs | None) -> tuple[str, str] | None:
    if target.article_url:
        url = urlsplit(target.article_url)
        path, rule, converted, route_doi = url.path, None, None, None
        if platform == 'nature':
            matched = re.fullmatch(r'(/[^/]+/journal/(?:[^/]+/)+)(?:full|abs)/([^/]+)\.html', path)
            if matched:
                rule, converted = 'R028', matched[1] + 'pdf/' + matched[2] + '.pdf'
        elif platform == 'iop':
            if re.fullmatch(r'/article/10\.[0-9]{4,9}/.+', path) or re.fullmatch(r'/[0-9]{4}-[0-9]{3}[0-9X]/[0-9]+/[0-9]+/[^/]+(?:/meta)?', path):
                base = re.sub(r'/(?:meta|pdf)/?$', '', path.rstrip('/'))
                rule, converted = 'R029', base + '/pdf'
                if base.startswith('/article/'):
                    route_doi = base[len('/article/'):]
        elif platform == 'aps':
            if matched := re.fullmatch(r'/([a-z][a-z0-9-]*)/abstract/(10\.[0-9]{4,9}/.+)', path):
                rule, converted = 'R030', '/' + matched[1] + '/pdf/' + matched[2]
                route_doi = matched[2]
        elif platform in {'asco', 'aha', 'healio', 'chicago'}:
            rule, origin, destination = {
                'asco': ('R031', 'full', 'pdfdirect'), 'aha': ('R032', 'reader', 'pdf'),
                'healio': ('R033', 'epdf', 'pdf'), 'chicago': ('R034', 'full', 'pdf'),
            }[platform]
            if matched := re.fullmatch(r'/doi/' + origin + r'/(10\.[0-9]{4,9}/.+)', path):
                converted = '/doi/' + destination + '/' + matched[1]
                route_doi = matched[1]
        elif platform == 'jmlr':
            if matched := re.fullmatch(r'/papers/v([0-9]+)/([A-Za-z0-9_-]+)\.html', path):
                volume, key = matched.groups()
                rule, converted = 'R035', f'/papers/volume{volume}/{key}/{key}.pdf'
        elif platform == 'pmlr' and not any(namespace == 'pmlr' for namespace, _ in target.direct_identities):
            if matched := re.fullmatch(r'/v([0-9]+)/([A-Za-z0-9_-]+)\.html', path):
                volume, key = matched.groups()
                rule, converted = 'R036', f'/v{volume}/{key}/{key}.pdf'
        if converted:
            # Compare one decoded layer on both sides without losing distinct
            # non-UTF-8 octets. The request still keeps its original spelling.
            if (route_doi and target.direct_dois and all(_route_doi(route_doi) != _route_doi(doi)
                    for doi in target.direct_dois)):
                return None
            # Preserve query spelling/order, filename case and existing escapes.
            # Fragment is not part of a request and is not copied to candidates.
            return rule, urlunsplit((url.scheme, url.netloc, converted, url.query, ''))
    elif doi := _doi(target):
        if platform == 'iop' and inputs and 'iop_doi_article' in inputs.conditions:
            return 'R029', 'https://iopscience.iop.org/article/' + _path_doi(doi) + '/pdf'
        if platform == 'aps' and (slug := _valid_id(inputs, ('journal_slug',), r'[a-z][a-z0-9-]{0,31}')):
            return 'R030', 'https://journals.aps.org/' + slug + '/pdf/' + _path_doi(doi)
    return None


def iter_p2_candidates(target: PdfTarget, inputs: PdfRuleInputs | None = None) -> Iterator[PdfCandidate]:
    """Yield known target PDF fields, then qualified IDs/URL conversions.

    Missing identifiers produce no request here. The outer coordinator may make
    one applicable missing-fact query and invoke this pure service with new facts.
    Reader candidates remain readers until their current response is interpreted.
    """
    _check_inputs(target, inputs)
    if target.content_type not in ARTICLE_TYPES:
        return
    host, platform = content_host(target), content_platform(target)
    if inputs:
        for known in inputs.known_pdf_urls:
            url = urlsplit(known.url)
            if url.hostname == 'journals.plos.org' and '/article/file' in url.path and 'manuscript' in parse_qs(url.query).get('type', ()):
                continue
            yield PdfCandidate(target, 'P2', known.rule_id, platform or target.platform or 'unknown',
                               known.url, known.reader_kind, known.referer, known.field, source_version=known.source_version)
    if platform == 'sciencedirect' and (pii := _pii(target, inputs)):
        article = urlsplit(target.article_url or '')
        registered_origin = linkinghub_article_origin(target.article_url)
        origin = registered_origin or (urlunsplit((article.scheme, article.netloc, '', '', ''))
            if article.hostname == host else 'https://' + host)
        url = origin + '/science/article/pii/' + pii + '/pdfft'
        # DOI registration supplies the PII even if Linking Hub cannot redirect.
        # Send the Referer only when the route supplies an article page.
        from_linkinghub = registered_origin is not None
        referer = None if from_linkinghub else target.article_url
        yield PdfCandidate(target, 'P2', 'R024', platform, url + '?download=true',
            referer=referer, referer_observed=from_linkinghub)
        yield PdfCandidate(target, 'P2', 'R024', platform, url,
            referer=referer, referer_observed=from_linkinghub)
    elif platform == 'cell' and (pii := _cell_pii(target, inputs)):
        yield PdfCandidate(target, 'P2', 'R023', platform, 'https://' + host + '/action/showPdf?pii=' + _component(pii))
    elif platform == 'ieee' and (number := _ieee_number(target, inputs)):
        yield PdfCandidate(target, 'P2', 'R025', platform,
                           'https://' + host + '/stampPDF/getPDF.jsp?tp=&arnumber=' + number + '&ref=')
        yield PdfCandidate(target, 'P2', 'R025', platform,
                           'https://' + host + '/stamp/stamp.jsp?tp=&arnumber=' + number, 'ieee_stamp')
    elif platform == 'oup' and (resource := _oup_resource(target, inputs)):
        yield PdfCandidate(target, 'P2', 'R020', platform, 'https://' + host
                           + '/Citation/Download?resourceId=' + resource + '&resourceType=3&citationFormat=2', 'oup_citation')
    elif platform == 'jstor' and (stable := _jstor_stable(target, inputs)):
        yield PdfCandidate(target, 'P2', 'R022', platform, 'https://' + host + '/stable/pdfplus/'
                           + quote(stable, safe='/().-_') + '.pdf')
    elif (platform == 'clinicalkey' and inputs
          and {'clinicalkey_access', 'clinicalkey_session_ready'} <= inputs.conditions
          and (pii := _pii(target, inputs))):
        url = 'https://' + host + '/service/content/pdf/watermarked/1-s2.0-' + pii + '.pdf'
        if inputs.clinicalkey_query:
            url += '?' + inputs.clinicalkey_query
        yield PdfCandidate(target, 'P2', 'R026', platform, url)
    if transformed := _article_transform(target, platform, inputs):
        rule, url = transformed
        yield PdfCandidate(target, 'P2', rule, platform, url)
    if inputs:
        doi = _doi(target)
        if (platform in {'sciencedirect', 'cell'} and 'elsevier' in inputs.credentials
                and 'elsevier_pdf_access' in inputs.conditions):
            pii = _pii(target, inputs) if platform == 'sciencedirect' else _cell_pii(target, inputs)
            locator = 'doi/' + _component(doi) if doi else 'pii/' + _component(pii) if pii else None
            if locator:
                yield PdfCandidate(target, 'P2', 'API06', platform,
                                   'https://api.elsevier.com/content/article/' + locator,
                                   credential='elsevier', accept='application/pdf')
        elif (doi and platform == 'wiley' and 'wiley_tdm' in inputs.credentials
              and 'wiley_tdm_access' in inputs.conditions):
            yield PdfCandidate(target, 'P2', 'API07', platform,
                               'https://api.wiley.com/onlinelibrary/tdm/v1/articles/' + _component(doi),
                               credential='wiley_tdm', accept='application/pdf')
        elif doi and platform == 'aps':
            oa = 'aps_harvest_oa' in inputs.conditions
            if oa or ('aps_harvest' in inputs.credentials and 'aps_harvest_authorized' in inputs.conditions):
                yield PdfCandidate(target, 'P2', 'API08', platform,
                                   'https://harvest.aps.org/v2/journals/articles/' + _path_doi(doi),
                                   credential=None if oa else 'aps_harvest', accept='application/pdf')
