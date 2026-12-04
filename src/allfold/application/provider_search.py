"""Run one native Search on a task-owned HTTP Provider client."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
import re
import unicodedata
from urllib.parse import urlencode

from allfold.identifiers import normalize_external_id, normalize_journal_issn
from allfold.models import ProviderWorkEvidence
from allfold.providers.discovery_evidence import normalize_europe_pmc, normalize_openalex
from allfold.providers.integrated import DiscoveryClient, ResultCountMismatch, request_groups
from allfold.providers.provider_http import (
    Cancelled, DiscoveryError, ProviderBudgetExceeded, ProviderFailure,
)
from allfold.providers.pubmed import (
    fetch_articles, fetch_record, has_entrez_error, has_keyword_warning,
)
from allfold.source_identity import SerialSource


EXACT_NAMESPACES = {
    "pubmed": ("pmid", "doi"),
    "openalex": ("openalex", "doi"),
    "crossref": ("doi",),
    "europe_pmc": ("europe_pmc",),
    "arxiv": ("arxiv",),
    "biorxiv": ("doi",),
    "medrxiv": ("doi",),
}

Batch = Callable[[tuple[ProviderWorkEvidence, ...], int, int | None], None]
_PUBMED_WINDOW = 9999


@dataclass(frozen=True)
class SearchOutcome:
    reason: str
    matched_total: int | None = None
    detail: str | None = None


class _ProviderLimit(DiscoveryError):
    pass


class _InvalidResponse(DiscoveryError):
    """Protocol errors with fixed detail safe for Search History."""


@dataclass
class _Acquisition:
    client: DiscoveryClient
    batch: Batch
    limit: int | None = None
    retrieved: int = 0
    matched_total: int | None = None
    problem: str | None = None

    @property
    def remaining(self):
        return None if self.limit is None else self.limit - self.retrieved

    def page_size(self, maximum):
        size = min(self.client.page_size, maximum)
        return size if self.remaining is None else min(size, self.remaining)

    def emit(self, records, count):
        self.client.check_deadline()
        evidence = tuple(record.model_copy(update={
            "provenance": record.provenance.model_copy(update={"role": "discovery"}),
        }) for record in records)
        self.retrieved += count
        self.batch(evidence, count, self.matched_total)
        self.client.check_deadline()

    def outcome(self, acquire):
        try:
            limited = acquire()
        except (Cancelled, ProviderBudgetExceeded):
            raise
        except _ProviderLimit as error:
            return SearchOutcome("provider_limit", self.matched_total, str(error))
        except ResultCountMismatch as error:
            return SearchOutcome("upstream_failure", None, str(error))
        except DiscoveryError as error:
            detail = (str(error) if isinstance(error, (_InvalidResponse, ProviderFailure))
                      else f"{self.client.provider}: unreadable or incomplete response")
            return SearchOutcome("upstream_failure", self.matched_total, detail)
        if limited:
            return SearchOutcome("limit_reached", self.matched_total, self.problem)
        if self.problem:
            return SearchOutcome("upstream_failure", self.matched_total, self.problem)
        return SearchOutcome("exhausted" if self.retrieved else "zero_matches", self.matched_total)


def validate_pubmed_expression(expression: str) -> str:
    """Keep native Boolean operators/fields inside a single Entrez operand."""
    expression = unicodedata.normalize("NFKC", expression.strip()).replace("“", '"').replace("”", '"')
    if (not expression or "\\" in expression or re.search(r"#[0-9]", expression)
            or any(not character.isprintable() and character not in "\n\r\t" for character in expression)):
        raise DiscoveryError("Invalid characters in PubMed term")
    depth, quoted, field = 0, False, False
    for character in expression:
        if character == '"':
            if field:
                raise DiscoveryError("Invalid PubMed field tag")
            quoted = not quoted
        elif character in "[]()":
            if quoted or field and character != "]":
                raise DiscoveryError("Invalid delimiter in PubMed phrase or field tag")
            if character == "(":
                depth += 1
            elif character == ")":
                depth -= 1
                if depth < 0:
                    raise DiscoveryError("Unbalanced parentheses in PubMed term")
            elif character == "[":
                field = True
            elif field:
                field = False
            else:
                raise DiscoveryError("Unbalanced field tags in PubMed term")
    if depth or field or quoted:
        raise DiscoveryError("Unbalanced parentheses, quotes, or field tags in PubMed term")
    return expression


def keyword_search(client: DiscoveryClient, *, expression: str, issns: tuple[str, ...], start: date | None,
                   end: date | None, limit: int | None, batch: Batch) -> SearchOutcome:
    """Intersect the native expression with followed ISSNs and stream within the raw quota."""
    if client.provider not in {"pubmed", "openalex"}:
        raise DiscoveryError("Selected Provider does not support Keyword Search")
    if limit is not None and (type(limit) is not int or limit < 1):
        raise DiscoveryError("Search limit must be a positive integer")
    if start and end and end < start:
        raise DiscoveryError("Search end precedes start")
    expression = validate_pubmed_expression(expression) if client.provider == "pubmed" else expression.strip()
    if not expression:
        raise DiscoveryError("Keyword Search requires a native expression")
    issns = tuple(dict.fromkeys(normalize_journal_issn(value) for value in issns))
    client.check_deadline()
    if not issns:
        return SearchOutcome("zero_matches", 0)
    acquisition = _Acquisition(client, batch, limit)
    search = _pubmed_keyword if client.provider == "pubmed" else _openalex_keyword
    return acquisition.outcome(lambda: search(acquisition, expression, issns, start, end))


def _count(value, field):
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,16}", value):
        return int(value)
    raise _InvalidResponse(f"Invalid {field} in Provider response")


def _pubmed_search(client, params, issns):
    data = client.request("/esearch.fcgi", params).get("esearchresult")
    if not isinstance(data, dict) or has_entrez_error(data, queried_issns=issns):
        raise _InvalidResponse("PubMed: invalid ESearch result or Entrez application error")
    total = _count(data.get("count"), "PubMed ESearch count")
    missing = (data.get("errorlist") or {}).get("phrasesnotfound") or ()
    if total and set(issns).issubset(missing):
        raise _InvalidResponse("PubMed: matches returned without an indexed followed ISSN")
    return data, total


def _pubmed_keyword(run, expression, issns, start, end):
    def params(group, lower, upper, maximum):
        journals = " OR ".join(value + "[ISSN]" for value in group)
        term = f"({expression}) AND ({journals})"
        if lower or upper:
            first = (lower or date.min).isoformat().replace("-", "/")
            last = (upper or date.max).isoformat().replace("-", "/")
            term += f" AND ({first}:{last}[dp])"
        return {"db": "pubmed", "retmode": "json", "usehistory": "y", "retmax": maximum,
                "retstart": 0, "term": term}

    groups = tuple(request_groups(issns, lambda group: params(group, start or date.min, end or date.max, _PUBMED_WINDOW)))
    seen = set()

    def window(group, lower, upper, *, report_total=False):
        # A capped search requests only the necessary UIDs. A broader
        # window uses the first UID to check continuity while partitioning.
        bounded = run.remaining is not None and run.remaining <= _PUBMED_WINDOW
        maximum = run.remaining if bounded else 1
        data, total = _pubmed_search(run.client, params(group, lower, upper, maximum), group)
        if report_total:
            run.matched_total = total
        if has_keyword_warning(data):
            run.matched_total = None
            run.problem = "PubMed: native expression could only be partially interpreted"
        sample = _pubmed_uids(data, min(maximum, total))
        if not total:
            return set(), False
        first, last = lower or date.min, upper or date.max
        if total > _PUBMED_WINDOW and not bounded and first != last:
            middle = first + (last - first) // 2
            found, limited = window(group, first, middle)
            if not limited and run.remaining != 0:
                later, limited = window(group, middle + timedelta(days=1), last)
                found.update(later)
            if not limited and (len(found) != total or not set(sample).issubset(found)):
                if run.remaining == 0 and len(found) < total:
                    return found, True
                run.matched_total = None
                raise _InvalidResponse("PubMed: publication-date partitions disagree with the parent PMID set")
            return found, limited

        wanted = min(total, maximum if bounded else _PUBMED_WINDOW)
        ids = sample
        if wanted > maximum:
            data, confirmed = _pubmed_search(run.client, params(group, lower, upper, wanted), group)
            ids = _pubmed_uids(data, wanted)
            if confirmed != total or not set(sample).issubset(ids):
                run.matched_total = None
                raise _InvalidResponse("PubMed: PMID set changed before EFetch")
            if has_keyword_warning(data):
                run.matched_total = None
                run.problem = "PubMed: native expression could only be partially interpreted"
        history, key = data.get("webenv"), data.get("querykey")
        if not isinstance(history, str) or not history or not re.fullmatch(r"[0-9]+", str(key)):
            raise _InvalidResponse("PubMed: missing ESearch History identity")
        found = set()
        for offset in range(0, wanted, min(run.client.page_size, 200)):
            size = min(run.client.page_size, 200, wanted - offset)
            records = _pubmed_articles(run, {
                "db": "pubmed", "retmode": "xml", "WebEnv": history, "query_key": key,
                "retstart": offset, "retmax": size,
            }, set(ids[offset:offset + size]), size, journals=set(group), seen=seen)
            found.update(record.external_ids.pmid for record in records)
        if wanted < total and not bounded:
            raise _ProviderLimit("PubMed: one publication date exceeds the 9,999-UID window. Narrow the native query.")
        return found, wanted < total

    for group in groups:
        if run.remaining == 0:
            return True
        _, limited = window(group, start, end, report_total=len(groups) == 1)
        if limited:
            return True
    return False


def _pubmed_uids(data, wanted):
    ids = data.get("idlist")
    if (not isinstance(ids, list) or len(ids) != wanted
            or any(not isinstance(pmid, str) or not re.fullmatch(r"[0-9]+", pmid) for pmid in ids)
            or len(set(ids)) != wanted or str(data.get("retstart", "0")) != "0"):
        raise _InvalidResponse("PubMed: ESearch returned a shortened or invalid PMID set")
    return ids


def _pubmed_articles(run, params, expected, requested, *, journals=None, seen=None):
    xml = run.client.request("/efetch.fcgi", params, response_format="xml")
    items = fetch_articles(xml)
    if len(items) > requested:
        raise _InvalidResponse("PubMed: EFetch returned more records than requested")
    bound, observed = {}, set()
    for element in items:
        try:
            record = fetch_record(element)
        except (ValueError, TypeError, AttributeError):
            run.problem = "PubMed: invalid article in EFetch batch"
            continue
        pmid = record.external_ids.pmid
        if pmid not in expected:
            run.problem = "PubMed: EFetch returned an unexpected PMID"
            continue
        if pmid in observed:
            bound.pop(pmid, None)
            run.problem = "PubMed: EFetch returned a duplicate PMID"
            continue
        observed.add(pmid)
        if journals is not None and (record.publication_type != "journal" or not journals.intersection(record.journal_issns)):
            run.problem = "PubMed: returned article does not match the followed journal scope"
            continue
        bound[pmid] = record
    records = tuple(record for pmid, record in bound.items() if seen is None or pmid not in seen)
    if seen is not None:
        seen.update(bound)
    run.emit(records, len(items))
    if len(items) != requested:
        raise _InvalidResponse("PubMed: EFetch returned a shortened batch")
    return tuple(bound.values())


def _openalex_keyword(run, expression, issns, start, end):
    search_key = "search.exact" if re.search(r"\w\*|\w\?\w", expression) else "search"
    dates = []
    if start:
        dates.append(f"from_publication_date:{start.isoformat()}")
    if end:
        dates.append(f"to_publication_date:{end.isoformat()}")

    def params(group):
        filters = [f"primary_location.source.issn:{'|'.join(group)}", "primary_location.source.type:journal", *dates]
        return {search_key: expression, "filter": ",".join(filters), "corpus": "core",
                "cursor": "*", "per_page": 100}

    groups = tuple(request_groups(issns, params))
    seen = set()
    for group in groups:
        if run.remaining == 0:
            return True
        if _openalex_walk(run, params(group), report_total=len(groups) == 1, journals=set(group), seen=seen):
            return True
    return False


def _openalex_walk(run, params, *, report_total, journals=None, namespace=None, identifiers=None, seen):
    cursor, previous, observed, fetched, advertised = "*", set(), set(), 0, None
    while True:
        size = run.page_size(100)
        data = run.client.request("/works", dict(params, cursor=cursor, per_page=size))
        meta, rows = data.get("meta"), data.get("results")
        if not isinstance(meta, dict) or not isinstance(rows, list):
            raise _InvalidResponse("OpenAlex: invalid Works response")
        total = _count(meta.get("count"), "OpenAlex count")
        timed_out = meta.get("timed_out") is True
        if not timed_out and advertised is not None and total != advertised:
            run.matched_total = None
            raise _InvalidResponse("OpenAlex: matched total changed across pages")
        advertised = total
        if report_total:
            run.matched_total = None if timed_out else total
        if len(rows) > size or not timed_out and fetched + len(rows) > total:
            run.matched_total = None
            raise _InvalidResponse("OpenAlex: returned more records than requested or matched")

        bound = {}
        for raw in rows:
            run.client.check_cancel()
            try:
                work = _openalex_evidence(raw, journals)
            except (ValueError, TypeError, KeyError, AttributeError):
                run.problem = "OpenAlex: invalid Work in response"
                continue
            if work is None:
                run.problem = "OpenAlex: Work is outside the supported result scope"
                continue
            identifier = normalize_external_id(namespace or "openalex", getattr(work.external_ids, namespace or "openalex"))
            if identifiers is not None and identifier not in identifiers:
                run.problem = "OpenAlex: Work does not directly match a requested identifier"
                continue
            native = normalize_external_id("openalex", work.external_ids.openalex)
            if native in observed:
                bound.pop(native, None)
                run.problem = "OpenAlex: duplicate Work within one cursor walk"
                continue
            observed.add(native)
            if native not in seen:
                bound[native] = work
        seen.update(bound)
        fetched += len(rows)
        if rows:
            run.emit(bound.values(), len(rows))
        if timed_out:
            raise _ProviderLimit("OpenAlex: search timed out after returning a partial response")
        if fetched == total:
            return False
        if run.remaining == 0:
            return True
        following = meta.get("next_cursor")
        if not isinstance(following, str) or not following:
            raise _ProviderLimit("OpenAlex: cursor ended before the matched total")
        if not rows or following in previous or following == cursor:
            raise _InvalidResponse("OpenAlex: cursor made no progress")
        if not run.client.api_key:
            raise _ProviderLimit("OpenAlex: continuing after the first cursor page requires an API key")
        previous.add(cursor)
        cursor = following


def _openalex_evidence(raw, journals):
    if not isinstance(raw, dict):
        raise _InvalidResponse("OpenAlex: invalid Work object")
    location = raw.get("primary_location") or {}
    if raw.get("is_xpac") is True or raw.get("type") == "paratext" or raw.get("is_paratext") is True:
        return None
    if journals is not None:
        source = location.get("source") or {}
        if (source.get("type") != "journal" or raw.get("type") in {"preprint", "posted-content"}
                or location.get("version") == "submittedVersion"):
            return None
    authors = raw.get("authorships") or ()
    if raw.get("is_authors_truncated") is True or (raw.get("authors_count") or 0) > len(authors):
        # A partial list must not replace a previously verified byline.
        raw = dict(raw, authorships=[])
    work = normalize_openalex(raw, None)
    if work is not None and journals is not None:
        source = work.source_identity
        if not isinstance(source, SerialSource) or not journals.intersection(source.identifiers):
            return None
    return work


def validate_exact_identifier(provider: str, namespace: str, identifier: str) -> str:
    """Normalize one identity supported by the selected native exact route."""
    if namespace not in EXACT_NAMESPACES.get(provider, ()):
        raise DiscoveryError("Selected Provider does not support this exact identity namespace")
    value = normalize_external_id(namespace, identifier)
    if not value or not value.isprintable() or len(urlencode({"id": value})) > 5500:
        raise DiscoveryError("Invalid or oversized exact identifier")
    if namespace == "europe_pmc" and not re.fullmatch(r"PPR:[A-Za-z0-9]+", value):
        raise DiscoveryError("Europe PMC requires an explicit PPR identifier")
    if namespace == "doi":
        reserved = {'pubmed': '"\\', 'openalex': ',|!+"\\', 'crossref': ',"\\'}.get(provider, "")
        if any(character in value for character in reserved):
            raise DiscoveryError("DOI contains syntax reserved by the selected Provider")
    return value


def exact_lookup(client: DiscoveryClient, *, namespace: str, identifiers: tuple[str, ...], batch: Batch) -> SearchOutcome:
    """Stream only direct matches to the supplied identities, without journal/date/keyword limits."""
    values = tuple(dict.fromkeys(validate_exact_identifier(client.provider, namespace, item)
                                for item in identifiers))
    client.check_deadline()
    run = _Acquisition(client, batch)
    return run.outcome(lambda: _exact(run, namespace, values))


def _exact(run, namespace, values):
    client = run.client
    if client.provider == "openalex":
        _exact_openalex(run, namespace, values)
    elif client.provider == "pubmed":
        _exact_pubmed(run, namespace, values)
    else:
        _exact_supplemental(run, values)
    return False


def _exact_openalex(run, namespace, values):
    def params(group):
        field = "doi" if namespace == "doi" else "ids.openalex"
        native = ("https://doi.org/" + value for value in group) if namespace == "doi" else group
        return {"filter": field + ":" + "|".join(native), "cursor": "*", "per_page": 100}

    groups = tuple(request_groups(values, params))
    seen = set()
    for group in groups:
        _openalex_walk(run, params(group), report_total=len(groups) == 1, namespace=namespace,
                       identifiers=set(group), seen=seen)


def _exact_pubmed(run, namespace, values):
    if namespace == "doi":
        def on_batch(matches, count):
            records = []
            for value in matches.values():
                if isinstance(value, (Cancelled, ProviderBudgetExceeded)):
                    raise value
                if isinstance(value, Exception):
                    run.problem = "PubMed: incomplete or ambiguous DOI confirmation"
                else:
                    records.extend(value)
            if count:
                run.emit(records, count)
        matches = run.client.resolve_pubmed_dois(values, batch_callback=on_batch)
        if any(isinstance(value, Exception) for value in matches.values()):
            run.problem = "PubMed: incomplete or ambiguous DOI confirmation"
        return

    def params(group):
        return {"db": "pubmed", "id": ",".join(group), "retmode": "xml"}

    for group in request_groups(values, params, limit=min(run.client.page_size, 200)):
        try:
            _pubmed_articles(run, params(group), set(group), len(group))
        except _InvalidResponse as error:
            run.problem = str(error)


def _exact_supplemental(run, values):
    client = run.client
    if client.provider == "crossref":
        groups = tuple(client.doi_groups(values, "doi"))
        for group in groups:
            allowed = set(group)
            seen = set()
            for page, total in client.crossref_pages(",".join("doi:" + value for value in group)):
                if len(groups) == 1:
                    run.matched_total = total
                def records(raw):
                    if normalize_external_id("doi", raw.get("DOI")) not in allowed:
                        return ()
                    return client.crossref_record(raw)
                _emit_exact_page(run, page, records, seen=seen)
    elif client.provider == "europe_pmc":
        def params(group):
            terms = " OR ".join("EXT_ID:" + value.split(":", 1)[1] for value in group)
            return {"query": f"SRC:PPR AND ({terms})", "resultType": "core", "format": "json"}
        groups = tuple(request_groups(values, params))
        for group in groups:
            allowed = set(group)
            seen = set()
            for page, total in client.europe_pages(params(group)["query"]):
                if len(groups) == 1:
                    run.matched_total = total
                def records(raw):
                    if f"{raw.get('source')}:{raw.get('id')}" not in allowed:
                        return ()
                    return (normalize_europe_pmc(raw, None),)
                _emit_exact_page(run, page, records, seen=seen)
    elif client.provider == "arxiv":
        for offset in range(0, len(values), 200):
            group = values[offset:offset + 200]
            try:
                results, unexpected, count = client.arxiv_exact_batch(group)
            except (Cancelled, ProviderBudgetExceeded):
                raise
            except DiscoveryError:
                run.problem = "arXiv: exact result feed could not be retrieved"
                continue
            if unexpected or any(isinstance(item, Exception) for item in results.values()):
                run.problem = "arXiv: invalid or unrequested identity in exact result feed"
            if count:
                run.emit((record for value in results.values() if not isinstance(value, Exception) for record in value), count)
    else:
        for doi in values:
            try:
                page = client.native_preprint_rows(doi)
            except (Cancelled, ProviderBudgetExceeded):
                raise
            except DiscoveryError:
                run.problem = f"{client.provider}: exact DOI response could not be retrieved"
                continue
            _emit_exact_page(run, page, lambda raw: (client.preprint_record(raw, doi),), seen=set())


def _emit_exact_page(run, page, normalize, *, seen):
    bound, duplicates = {}, set()
    for raw in page:
        try:
            records = normalize(raw)
        except (ValueError, TypeError, KeyError, AttributeError):
            records = ()
        if not records:
            run.problem = f"{run.client.provider}: invalid or unrequested identity in exact response"
            continue
        for record in records:
            identifier = record.provenance.record_id
            if identifier in seen or identifier in bound:
                bound.pop(identifier, None)
                duplicates.add(identifier)
                run.problem = f"{run.client.provider}: repeated identity in exact response"
            elif identifier not in duplicates:
                bound[identifier] = record
    seen.update(bound)
    if page:
        run.emit(bound.values(), len(page))
