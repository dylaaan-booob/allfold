"""Task-owned Provider HTTP clients and necessary exact lookup capabilities."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from threading import Event, RLock, local
from urllib.parse import quote, urlencode

from allfold.identifiers import PMLR_ORIGIN, normalize_doi, normalize_external_id, valid_doi
from allfold.progress import ProgressEvent, ActivityUpdate, ActivityKind
from allfold.models import ProviderWorkEvidence, with_metadata_lookup
from allfold.providers.provider_http import (
    Cancelled, DiscoveryError, ProviderBudgetExceeded, ProviderFailure, ProviderHTTPError, ProviderReadClient,
    array_json, object_json,
)

DISCOVERY_PROVIDERS = ('pubmed', 'openalex')
SUPPLEMENT_PROVIDERS = ('europe_pmc', 'crossref', 'arxiv', 'biorxiv', 'medrxiv')
PROVIDERS = DISCOVERY_PROVIDERS + SUPPLEMENT_PROVIDERS
RESEARCH_ONLY_PROVIDERS = ('mesh', 'lcsh', 'opencitations', 'pmlr')
BASE_URLS = {'pubmed':'https://eutils.ncbi.nlm.nih.gov/entrez/eutils', 'openalex':'https://api.openalex.org', 'europe_pmc':'https://www.ebi.ac.uk/europepmc/webservices/rest', 'crossref':'https://api.crossref.org', 'arxiv':'https://export.arxiv.org', 'biorxiv':'https://api.biorxiv.org', 'medrxiv':'https://api.biorxiv.org'}
BASE_URLS.update(mesh='https://id.nlm.nih.gov/mesh', lcsh='https://id.loc.gov',
                 opencitations='https://api.opencitations.net/index/v2', pmlr=PMLR_ORIGIN)


@dataclass(frozen=True)
class SourceScope:
    kind: str
    name: str
    key: str = ''
    issns: tuple[str, ...] = ()


@dataclass(frozen=True)
class DiscoveryResult:
    provider: str
    source: SourceScope
    status: str
    records: tuple[ProviderWorkEvidence, ...] = ()
    limitations: tuple[str, ...] = ()
    candidates: int = 0
    total: int | None = None
    bindings: tuple[tuple[str, str, str], ...] = ()


class IdentityMismatch(DiscoveryError):
    pass


class ResultCountMismatch(DiscoveryError):
    pass


def _short_authorships(raw):
    return (raw.get('is_authors_truncated') is True
            or _positive(raw.get('authors_count') or 0, 'OpenAlex authors_count') > len(raw.get('authorships') or ()))


def _check_openalex_details(listing, details):
    authors = details.get('authorships')
    locations = details.get('locations')
    location_count = details.get('locations_count')
    if ((authors is not None and not isinstance(authors, list))
            or (locations is not None and not isinstance(locations, list))
            or (location_count is not None and (type(location_count) is not int or location_count < 0))):
        raise DiscoveryError('Incomplete: OpenAlex singleton has invalid authorships or locations')
    if _short_authorships(details) or (location_count or 0) > len(locations or ()):
        raise DiscoveryError('Incomplete: OpenAlex singleton still has shortened authorships or locations')
    if not _short_authorships(listing):
        return
    listed = len(listing.get('authorships') or ())
    if not authors or len(authors) < listed:
        raise DiscoveryError('Incomplete: OpenAlex singleton has missing authors')
    expected = listing.get('authors_count')
    if expected is not None and len(authors) != _positive(expected, 'OpenAlex authors_count'):
        raise DiscoveryError('Incomplete: OpenAlex singleton byline disagrees with list author count')
    returned_count = details.get('authors_count')
    if returned_count is not None and (type(returned_count) is not int or returned_count != len(authors)):
        raise DiscoveryError('Incomplete: OpenAlex singleton author count disagrees with byline')
    if (len(authors) == listed and details.get('is_authors_truncated') is not False
            and returned_count != listed):
        raise DiscoveryError('Incomplete: OpenAlex singleton repeated the truncated byline')
    for row in authors:
        author = row.get('author') if isinstance(row, dict) else None
        name = author.get('display_name') if isinstance(author, dict) else None
        if not isinstance(name, str) or not name.strip():
            raise DiscoveryError('Incomplete: OpenAlex singleton has missing author names')


def _openalex_full_keys(record):
    yield 'openalex', normalize_external_id('openalex', record.external_ids.openalex), 'full'
    for doi in (record.external_ids.doi, *record.related_dois):
        if doi:
            yield 'doi', doi, 'full'


def _positive(value, name):
    try:
        number = int(value)
        if number < 0 or isinstance(value, bool):
            raise ValueError
        return number
    except (ValueError, TypeError):
        raise DiscoveryError(f'Invalid {name} in provider response') from None


def request_groups(values, params, *, limit=100):
    return request_groups_by_unit(([value] for value in dict.fromkeys(values)), params, limit=limit)


def request_groups_by_unit(units, params, *, limit=100):
    """Keep small units together within the native item and URL budgets."""
    def fits(values):
        return len(values) <= limit and len(urlencode(params(values))) <= 6000

    group = []
    for unit in units:
        parts = (unit,) if fits(unit) else ([value] for value in unit)
        for part in parts:
            if not fits(part):
                raise DiscoveryError('Provider request exceeds URL budget')
            if group and not fits([*group, *part]):
                yield group
                group = []
            group.extend(part)
    if group:
        yield group


class DiscoveryClient:
    """One provider/host owns rate limits, bounded retry and cancellation checks."""
    def __init__(self, provider, *, api_key=None, cancel_event=None, interval=None,
                 page_size=100, progress_callback=None, **http_options):
        if provider not in PROVIDERS + RESEARCH_ONLY_PROVIDERS:
            raise ValueError('Unknown Discovery Provider')
        self.progress = progress_callback
        self._completing = False
        self._request_trace = local()
        self._completion_responses = {}
        self._exact_batch_plans = {}
        self._settlement_operations = {}
        self._settling = False
        self._progress_requests = {}
        self.provider = provider
        self.api_key = api_key
        self.cancel = cancel_event if cancel_event is not None else Event()
        self.request_guard = None
        if interval is None:
            interval = 0.11 if provider == 'pubmed' and api_key else 0.35
        self._reader = ProviderReadClient(provider, api_key=api_key, interval=interval,
            cancel_event=self.cancel, guard=lambda: self.request_guard and self.request_guard(),
            allow_html=provider == 'pmlr', **http_options)
        self.page_size = max(1, min(page_size, 1000))
        self.cache = {}
        self._cache_lock = RLock()
        self._lookup_lock = RLock()
        self._openalex_details = {}
        self._openalex_full_pending = {}

    @property
    def request_count(self):
        return self._reader.request_count

    @property
    def recovery_observer(self):
        return self._reader.recovery_observer

    @recovery_observer.setter
    def recovery_observer(self, observer):
        self._reader.recovery_observer = observer

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self._reader.http.close()

    def check_cancel(self):
        self._reader.check_authority()

    def check_deadline(self):
        self._reader.check_parent_deadline()

    def begin_completion(self):
        """Discovery/Work has settled; subsequent HTTP belongs to Completion."""
        self._completing = True

    @contextmanager
    def capture_transient_failures(self):
        failures = []
        self._request_trace.failures = failures
        try:
            yield failures
        finally:
            del self._request_trace.failures

    def begin_settlement(self):
        """Permit one extra dispatch for each failed completion HTTP request."""
        with self._cache_lock:
            self._settling = True
            failures = {id(self._completion_responses[key]) for key in self._settlement_operations}
            for cache in (self.cache, self._openalex_details):
                for key in [key for key, value in cache.items() if id(value) in failures]:
                    del cache[key]

    def _request_activity(self, path, params):
        if not self.progress:
            return None
        native = (self.provider == 'arxiv' or self.provider in {'biorxiv', 'medrxiv'} and '/details/' in path
            or self.provider == 'europe_pmc' and str(params.get('query', '')).startswith('SRC:PPR'))
        phase = ('native-version', 'Native version verification') if native else ('base-api', 'Base API completion')
        operation, phase_label = phase if self._completing else ('http', None)
        index = None

        def report(kind, label, detail):
            nonlocal index
            if kind is ActivityKind.WORKING:
                if phase_label is None:
                    return
                if detail == 'Request dispatched':
                    with self._cache_lock:
                        index = self._progress_requests[operation] = self._progress_requests.get(operation, 0) + 1
                name = operation
            elif kind is ActivityKind.RETRYING:
                name = operation + '-retry' if phase_label else 'http_retry'
            else:
                name = operation + '-cooldown'
            self.progress(ProgressEvent(activity=ActivityUpdate(
                kind=kind, source=self.provider, operation=name,
                label=phase_label if kind is ActivityKind.WORKING else label,
                detail=detail, current=index if kind is ActivityKind.WORKING else None, unit='request',
            )))

        return report

    def request(self, path, params, *, response_format="json"):
        self.check_cancel()
        failures = getattr(self._request_trace, 'failures', None)
        if failures is None and not self._settling:
            return self._request(path, params, response_format, self._reader.operation(self._request_activity(path, params)))
        # Settlement reuses parsed responses, including successful pagination
        # prefixes, and replays only the failed prepared HTTP request.
        key = path, tuple(sorted(params.items())), response_format
        with self._cache_lock:
            value = self._completion_responses.get(key)
            final = self._settlement_operations.pop(key, None) if self._settling else None
        if value is None or final is not None:
            operation = final or self._reader.operation(self._request_activity(path, params))
            try:
                value = self._request(path, params, response_format, operation, final=final is not None)
            except DiscoveryError as error:
                value = error
            with self._cache_lock:
                self._completion_responses[key] = value
                if failures is not None and value is operation.failure and operation.can_recheck:
                    self._settlement_operations[key] = operation
        if isinstance(value, Exception):
            if failures is not None:
                with self._cache_lock:
                    if key in self._settlement_operations:
                        failures.append(key)
            raise value
        return value

    def _request(self, path, params, response_format, operation, *, final=False):
        keyed_pubmed = self.provider == 'pubmed' and self.api_key
        headers = {"Authorization": "Bearer " + self.api_key} if self.provider == 'openalex' and self.api_key else {}
        url = BASE_URLS[self.provider] + path

        def prepare():
            # NCBI accepts form POST for these reads. Keep its optional secret
            # out of request URLs and disallow redirects for keyed form data.
            if keyed_pubmed:
                return self._reader.http.build_request('POST', url, data=dict(params, api_key=self.api_key))
            return self._reader.http.build_request('GET', url, params=params, headers=headers)

        publisher_html = self.provider == 'pmlr' and response_format == 'html'

        def decode(response):
            if response_format == "xml" or publisher_html:
                return response.text
            if response_format == "json_array":
                return array_json(self.provider, response)
            data = object_json(self.provider, response)
            if self.provider == 'pubmed':
                from allfold.providers.pubmed import has_entrez_error
                if has_entrez_error(data):
                    raise ProviderFailure('PubMed: Entrez application error', kind='protocol',
                                          code='http_error', outcome='responded')
            return data

        redirects = not keyed_pubmed and not final and self.provider not in RESEARCH_ONLY_PROVIDERS
        return self._reader.read(prepare, operation, decode=decode, follow_redirects=redirects, final=final)

    def _exact_batches(self, namespace, identities, capability, params, *, limit=100):
        key = namespace, tuple(identities), capability
        if self._settling and key in self._exact_batch_plans:
            return self._exact_batch_plans[key]
        missing = [value for value in identities if self.cached_lookup(namespace, value, capability) is None]
        groups = tuple(request_groups(missing, params, limit=limit))
        if getattr(self._request_trace, 'failures', None) is not None and groups:
            self._exact_batch_plans.setdefault(key, groups)
        return groups

    def normalize(self, raw, source):
        from allfold.providers.discovery_evidence import normalize_openalex, normalize_europe_pmc
        normalizer = {'openalex': normalize_openalex, 'europe_pmc': normalize_europe_pmc}.get(self.provider)
        if normalizer is None:
            raise DiscoveryError('Provider normalization unavailable')
        return normalizer(raw, source)

    def europe_pages(self, query, *, result_type="core", page_size=None):
        cursor, seen, count, advertised = '*', set(), 0, None
        while True:
            size = self.page_size if page_size is None else page_size()
            data = self.request('/search', {'query':query, 'format':'json', 'resultType':result_type,
                'pageSize':size, 'cursorMark':cursor})
            total = _positive(data.get('hitCount'), 'hitCount')
            container = data.get('resultList')
            rows = container.get('result') if isinstance(container, dict) else None
            if not isinstance(rows, list) or len(rows) > size:
                raise DiscoveryError('Europe PMC response is missing or exceeds its result page')
            if advertised is not None and advertised != total or count + len(rows) > total:
                raise ResultCountMismatch('Europe PMC: result count changed across pages')
            advertised = total
            count += len(rows)
            yield rows, total
            if count == total:
                return
            following = data.get('nextCursorMark')
            if not rows or not isinstance(following, str) or not following or following == cursor or following in seen:
                raise DiscoveryError('Incomplete: Europe PMC pagination made no progress')
            seen.add(cursor)
            cursor = following

    def lookup(self, namespace, identifier):
        """Exact-identifier metadata lookup; no keyword discovery fallback."""
        if self.provider == 'openalex' and namespace in {'doi','openalex'} or self.provider == 'pubmed' and namespace == 'pmid':
            result = self.lookup_many(namespace, (identifier,))
            if result.status in {'failed','cancelled'}:
                raise DiscoveryError('; '.join(result.limitations))
            return result.records
        return ()


    def lookup_many(self, namespace, identifiers, *, capability=None):
        if self.provider == 'pubmed':
            return self._pubmed_lookup_many(namespace, identifiers, capability=capability or 'summary')
        if self.provider == 'openalex':
            return self._openalex_lookup_many(namespace, identifiers)
        raise DiscoveryError('Batch lookup is unavailable for this Provider identity')

    def resolve_pubmed_dois(self, identifiers, *, batch_callback=None):
        """Return only exact, unambiguous formal DOI/PMID pairs per search batch."""
        from allfold.providers.pubmed import esearch_identifiers

        if self.provider != 'pubmed':
            raise DiscoveryError('DOI to PMID resolution requires PubMed')
        requested, results = {}, {}
        for identifier in identifiers:
            doi = valid_doi(identifier) if isinstance(identifier, str) and identifier.strip() else None
            if not doi or not doi.isprintable() or any(character in doi for character in '"\\'):
                results[identifier] = DiscoveryError('Invalid DOI for PubMed Article Identifier query')
            else:
                requested[doi] = None

        def params(dois):
            return {'db': 'pubmed', 'retmode': 'json', 'retmax': 9999, 'retstart': 0,
                'term': ' OR '.join(f'"{doi}"[aid]' for doi in dois)}

        for doi in tuple(requested):
            if len(urlencode(params([doi]))) > 6000:
                results[doi] = DiscoveryError('DOI exceeds PubMed request URL budget')
                del requested[doi]
        for group in request_groups(requested, params):
            pmids = ()
            try:
                self.check_cancel()
                pmids = esearch_identifiers(self.request('/esearch.fcgi', params(group)))
                matched = self._pubmed_doi_matches(group, pmids)
            except DiscoveryError as error:
                matched = dict.fromkeys(group, error)
            results.update(matched)
            if batch_callback is not None:
                batch_callback(matched, len(pmids))
            if self.cancel.is_set() or any(isinstance(value, Cancelled) for value in matched.values()):
                break
        return results

    def _pubmed_doi_matches(self, dois, pmids):
        if not pmids:
            return dict.fromkeys(dois, ())
        def exact_records(identifiers, capability):
            result = self.lookup_many('pmid', identifiers, capability=capability)
            if result.status == 'complete':
                return {record.external_ids.pmid: record for record in result.records}
            if result.status == 'cancelled':
                raise Cancelled('Run cancelled')
            for identifier in identifiers:
                error = self.cached_lookup('pmid', identifier, capability)
                if isinstance(error, DiscoveryError):
                    raise error
            raise DiscoveryError('; '.join(result.limitations) or f'Incomplete: PubMed DOI identity {capability} batch')

        records = exact_records(pmids, 'summary')
        if set(records) != set(pmids):
            raise DiscoveryError('Incomplete: PubMed DOI identity summaries')
        unresolved = [pmid for pmid, record in records.items()
            if not record.external_ids.doi and record.publication_type != 'preprint']
        if unresolved:
            records.update(exact_records(unresolved, 'fetch'))
        if any(record.publication_type != 'preprint' and not record.external_ids.doi for record in records.values()):
            raise DiscoveryError('Incomplete: PubMed DOI identity record lacks a direct DOI')
        if any(record.publication_type != 'preprint' and record.external_ids.doi not in dois for record in records.values()):
            raise IdentityMismatch('PubMed DOI search returned an unrequested direct DOI')
        matches = {doi: [] for doi in dois}
        for record in records.values():
            if record.publication_type != 'preprint':
                matches[record.external_ids.doi].append(record)
        return {doi: tuple(rows) if len(rows) <= 1 else
            IdentityMismatch('Multiple PubMed records have the same direct DOI') for doi, rows in matches.items()}

    def _remember_pubmed(self, record, capability):
        pmid = record.external_ids.model_dump().get('pmid')
        with self._cache_lock:
            if capability == 'fetch':
                self.cache[('pmid', pmid, 'fetch')] = (record,)
            fetched = self.cache.get(('pmid', pmid, 'fetch'))
            self.cache[('pmid', pmid, 'summary')] = fetched if isinstance(fetched, tuple) else (record,)

    def cached_lookup(self, namespace, identifier, capability='full'):
        normalized = normalize_doi(identifier) if namespace == 'doi' else normalize_external_id(namespace, identifier)
        with self._cache_lock:
            return self.cache.get((namespace, normalized, capability))

    def _pubmed_lookup_many(self, namespace, identifiers, *, capability):
        from allfold.providers.pubmed import fetch_records, summary_records
        if namespace != 'pmid' or capability not in {'summary','fetch'}:
            raise DiscoveryError('PubMed exact batches require PMID and summary/fetch capability')
        requested = list(dict.fromkeys(identifiers))
        records, problems = [], []
        with self._lookup_lock:
            valid = []
            for value in requested:
                normalized = normalize_external_id('pmid', value)
                if not normalized:
                    problems.append('Invalid PubMed PMID')
                else:
                    valid.append(normalized)
            def params(values):
                return {'db':'pubmed', 'id':','.join(values), 'retmode':'xml' if capability == 'fetch' else 'json', 'version':'2.0'}
            for group in self._exact_batches(namespace, valid, capability, params, limit=200):
                try:
                    data = self.request('/efetch.fcgi' if capability == 'fetch' else '/esummary.fcgi', params(group),
                                        response_format='xml' if capability == 'fetch' else 'json')
                    page = fetch_records(data) if capability == 'fetch' else summary_records(data)
                    found = {record.external_ids.pmid for record in page}
                    if not found.issubset(group) or len(found) != len(page):
                        raise IdentityMismatch('PubMed: unexpected or duplicate PMID in exact batch')
                    for record in page:
                        pmid = record.external_ids.pmid
                        previous = self.cached_lookup('pmid', pmid, 'summary')
                        if capability == 'fetch' and isinstance(previous, tuple) and previous:
                            known, = previous
                            if (known.external_ids.doi and record.external_ids.doi
                                    and known.external_ids.doi != record.external_ids.doi
                                    or (known.publication_type == 'preprint') != (record.publication_type == 'preprint')):
                                with self._cache_lock:
                                    self.cache['pmid', pmid, capability] = IdentityMismatch('PubMed: summary and article identities disagree')
                                continue
                            record = record.model_copy(update={
                                'external_ids': record.external_ids.model_copy(update={
                                    'doi': record.external_ids.doi or known.external_ids.doi}),
                                'dates': tuple(dict.fromkeys((*known.dates, *record.dates))),
                                'related_ids': tuple(dict.fromkeys((*known.related_ids, *record.related_ids))),
                            })
                        self._remember_pubmed(with_metadata_lookup(record, 'pmid', pmid, capability,
                            complete=found == set(group)), capability)
                    with self._cache_lock:
                        for value in set(group)-found:
                            self.cache[('pmid',value,capability)] = DiscoveryError('Incomplete: PubMed exact batch omitted PMID ' + value)
                except (DiscoveryError, ValueError, KeyError, TypeError, AttributeError) as error:
                    with self._cache_lock:
                        for value in group:
                            self.cache.setdefault(('pmid',value,capability),error)
                    if isinstance(error,Cancelled):
                        break
            for value in valid:
                cached = self.cached_lookup('pmid',value,capability)
                if isinstance(cached,Exception):
                    problems.append(str(cached))
                elif cached is not None:
                    records.extend(cached)
        unique = {record.provenance.record_id:record for record in records}
        status = 'cancelled' if self.cancel.is_set() else 'partial' if problems and unique else 'failed' if problems else 'complete' if unique else 'empty'
        return DiscoveryResult(self.provider, SourceScope('journal',''), status, tuple(unique.values()),tuple(dict.fromkeys(problems)),len(requested))

    def _openalex_pages(self, params, *, on_timeout=None):
        params = dict(params)
        seen, seen_ids, count, advertised = set(), set(), 0, None
        while True:
            data = self.request('/works',params)
            rows = data.get('results')
            if not isinstance(rows,list):
                raise DiscoveryError('OpenAlex response is missing results')
            meta = data.get('meta', {})
            total = _positive(meta.get('count'), 'count')
            if advertised is not None and total != advertised:
                raise DiscoveryError('Incomplete: OpenAlex advertised total changed across pages')
            advertised = total
            for raw in rows:
                count += 1
                native = normalize_external_id('openalex',raw.get('id')) if isinstance(raw, dict) else None
                # The consumer reports malformed individual records. They still
                # occupy a result row; pagination totals count every returned row.
                if not native:
                    continue
                if native in seen_ids:
                    raise DiscoveryError('Incomplete: OpenAlex duplicate Work across pages')
                seen_ids.add(native)
            if count > total:
                raise DiscoveryError('Incomplete: OpenAlex returned more records than advertised')
            yield rows
            if meta.get('timed_out') is True:
                message = 'Incomplete: OpenAlex search timed out'
                if on_timeout is None:
                    raise DiscoveryError(message)
                on_timeout(message)
                return
            cursor = meta.get('next_cursor')
            if count == total:
                return
            if not self.api_key:
                raise DiscoveryError('Incomplete: OpenAlex cursor paging requires an optional API Key; anonymous first-page evidence retained')
            if not cursor:
                raise DiscoveryError('Truncated: OpenAlex pagination ended before advertised total')
            if not rows or cursor in seen:
                raise DiscoveryError('Incomplete: OpenAlex pagination made no progress')
            seen.add(cursor)
            params['cursor'] = cursor

    def _openalex_record(self, raw):
        source = SourceScope('journal', '')
        try:
            return self._complete_openalex(raw, source), None
        except (Cancelled, ProviderBudgetExceeded):
            raise
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            if not _short_authorships(raw) or not normalize_external_id('openalex', raw.get('id')):
                raise
            # The list Work still owns its title, IDs and other observed fields.
            record = self.normalize(dict(raw, authorships=[]), source)
            if record is not None:
                # New truncation evidence also supersedes a previous list's
                # unflagged byline and any DOI aliases served from that Work.
                with self._cache_lock:
                    previous = self.cached_lookup('openalex', record.external_ids.openalex)
                    for row in (record, *(previous if isinstance(previous, tuple) else ())):
                        for key in _openalex_full_keys(row):
                            self.cache.pop(key, None)
            return record, f'Incomplete: OpenAlex authors could not be verified: {error}'

    def _complete_openalex(self, raw, source):
        native = normalize_external_id('openalex',raw.get('id'))
        if not native:
            raise IdentityMismatch('OpenAlex returned invalid Work identity')
        shortened = _short_authorships(raw) or (raw.get('locations_count') or 0) > len(raw.get('locations') or [])
        pending = None
        with self._cache_lock:
            cached = self._openalex_details.get(native)
            if cached is None and shortened:
                pending = self._openalex_full_pending.get(native)
                if pending is None:
                    self._openalex_full_pending[native] = Event()
        if pending is not None:
            while not pending.wait(0.1):
                self.check_cancel()
            self.check_cancel()
            with self._cache_lock:
                cached = self._openalex_details[native]
        if isinstance(cached, tuple):
            details, record = cached
            _check_openalex_details(raw, details)
            return record
        if not shortened:
            return self.normalize(raw, source)
        if isinstance(cached, Exception):
            raise cached
        try:
            details = self.request('/works/' + native,{})
            if normalize_external_id('openalex',details.get('id')) != native:
                raise IdentityMismatch('OpenAlex singleton returned another Work identity')
            _check_openalex_details(raw, details)
            record = self.normalize(details, source)
            with self._cache_lock:
                self._openalex_details[native] = details, record
            return record
        except (DiscoveryError, ValueError, KeyError, TypeError, AttributeError) as error:
            with self._cache_lock:
                self._openalex_details.setdefault(native,error)
            raise
        finally:
            with self._cache_lock:
                self._openalex_full_pending.pop(native).set()

    def _remember_openalex(self, record):
        with self._cache_lock:
            for key in _openalex_full_keys(record):
                previous = self.cache.get(key)
                rows = previous if isinstance(previous, tuple) else ()
                self.cache[key] = tuple({item.provenance.record_id: item for item in (*rows, record)}.values())

    def _openalex_lookup_many(self, namespace, identifiers):
        if namespace not in {'doi','openalex'}:
            raise DiscoveryError('OpenAlex exact batches require DOI or Work identities')
        requested, problems, records = [], [], {}
        bindings = []
        for value in identifiers:
            normalized = valid_doi(value) if namespace == 'doi' else normalize_external_id(namespace,value)
            if normalized:
                if normalized not in requested:
                    requested.append(normalized)
            else:
                problems.append('Invalid OpenAlex exact lookup identity')
        with self._lookup_lock:
            def params(values):
                field = 'doi' if namespace == 'doi' else 'openalex'
                return {'filter':field + ':' + '|'.join('https://doi.org/'+value if namespace == 'doi' else value.rsplit('/',1)[-1] for value in values),
                        'per_page':min(self.page_size,100), **({'cursor':'*'} if self.api_key else {'page':1})}
            for group in self._exact_batches(namespace, requested, 'full', params):
                found = set()
                try:
                    for page in self._openalex_pages(params(group)):
                        for raw in page:
                            record, limitation = self._openalex_record(raw)
                            if record is None:
                                continue
                            returned = ({record.external_ids.doi,*record.related_dois} if namespace == 'doi' else
                                        {normalize_external_id('openalex',record.external_ids.openalex)})
                            matches = set(group) & returned
                            if not matches:
                                problems.append('OpenAlex exact batch returned an unrequested Work')
                                continue
                            record = with_metadata_lookup(record, 'openalex',
                                normalize_external_id('openalex', record.external_ids.openalex), 'work',
                                complete=limitation is None)
                            if limitation:
                                problems.append(limitation)
                                records[record.provenance.record_id] = record
                                bindings.extend((namespace, value, normalize_external_id('openalex', record.external_ids.openalex))
                                                for value in matches)
                            else:
                                self._remember_openalex(record)
                            found.update(matches)
                    with self._cache_lock:
                        for value in set(group)-found:
                            self.cache[(namespace,value,'full')] = ()
                except (DiscoveryError, ValueError, KeyError, TypeError, AttributeError) as error:
                    problems.append(str(error))
                    with self._cache_lock:
                        for value in set(group) - found:
                            self.cache.setdefault((namespace,value,'full'),error)
                    if isinstance(error,Cancelled):
                        break
            for value in requested:
                cached = self.cached_lookup(namespace,value)
                if isinstance(cached,Exception):
                    problems.append(str(cached))
                elif cached is not None:
                    for record in cached:
                        records[record.provenance.record_id] = record
                        bindings.append((namespace,value,normalize_external_id('openalex',record.external_ids.openalex)))
        status = 'cancelled' if self.cancel.is_set() else 'partial' if problems and records else 'failed' if problems else 'complete' if records else 'empty'
        return DiscoveryResult(self.provider,SourceScope('journal',''),status,tuple(records.values()),tuple(dict.fromkeys(problems)),len(requested),bindings=tuple(bindings))
