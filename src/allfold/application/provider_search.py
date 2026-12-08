"""Run one native Search on a task-owned HTTP Provider client."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import islice
import math
import re
import unicodedata
from urllib.parse import quote, urlencode

from allfold.identifiers import normalize_external_id, normalize_journal_issn, normalize_openalex_source_id
from allfold.models import MetadataLookup, ProviderWorkEvidence, with_metadata_lookup
from allfold.providers.discovery_evidence import normalize_openalex
from allfold.providers.integrated import DiscoveryClient, ResultCountMismatch, request_groups, request_groups_by_unit
from allfold.providers.provider_http import (
    Cancelled, DiscoveryError, ProviderBudgetExceeded, ProviderFailure,
)
from allfold.providers.pubmed import (
    fetch_articles, fetch_record, has_entrez_error, has_keyword_warning,
)
from allfold.source_identity import OpenAlexSource, SerialSource


EXACT_NAMESPACES = {
    "pubmed": ("pmid", "doi"),
    "openalex": ("openalex", "doi"),
    "crossref": ("doi",),
    "europe_pmc": ("europe_pmc", "doi"),
    "arxiv": ("arxiv",),
    "pmlr": ("pmlr",),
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
    relations: Callable | None = None
    relation_count: int = 0
    save_lookups: Callable | None = None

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

    def note_relations(self, count, unresolved=(), *, truncated=False):
        self.client.check_deadline()
        self.relation_count += count
        if self.relations is not None:
            self.relations(count, tuple(unresolved), truncated)

    def exact_lookups(self, namespace, capability, group, matches, *, complete):
        if self.save_lookups is not None:
            self.client.check_deadline()
            self.save_lookups(tuple(MetadataLookup(provider=self.client.provider, namespace=namespace,
                identifier=value, capability=capability, status=(
                    ('matched' if value in matches else 'empty') if complete else 'partial')) for value in group))

    def outcome(self, acquire):
        try:
            limited = acquire()
        except (Cancelled, ProviderBudgetExceeded):
            raise
        except _ProviderLimit as error:
            return SearchOutcome("provider_limit", self.matched_total, str(error))
        except ResultCountMismatch as error:
            return SearchOutcome("upstream_failure", None, str(error))
        except ProviderFailure as error:
            reason = "access_unavailable" if error.kind == "access" else "upstream_failure"
            return SearchOutcome(reason, self.matched_total, str(error))
        except DiscoveryError as error:
            detail = (str(error) if isinstance(error, _InvalidResponse)
                      else f"{self.client.provider}: unreadable or incomplete response")
            return SearchOutcome("upstream_failure", self.matched_total, detail)
        if limited:
            return SearchOutcome("limit_reached", self.matched_total, self.problem)
        if self.problem:
            return SearchOutcome("upstream_failure", self.matched_total, self.problem)
        return SearchOutcome("exhausted" if self.retrieved or self.relation_count else "zero_matches", self.matched_total)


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


def keyword_search(client: DiscoveryClient, *, expression: str | None, issns: tuple[str, ...], start: date | None,
                   end: date | None, limit: int | None, batch: Batch, scope='journal', source_ids=(),
                   keyword_ids=(), topic_ids=(), primary_topic_ids=(), sort=None,
                   category=None, sort_by=None, sort_order=None) -> SearchOutcome:
    """Stream native records from the effective scope within the raw quota."""
    if client.provider not in {"pubmed", "openalex", "europe_pmc", "arxiv", "biorxiv", "medrxiv"}:
        raise DiscoveryError("Selected Provider does not support Keyword Search")
    if limit is not None and (type(limit) is not int or limit < 1):
        raise DiscoveryError("Search limit must be a positive integer")
    if start and end and end < start:
        raise DiscoveryError("Search end precedes start")
    issns = tuple(dict.fromkeys(normalize_journal_issn(value) for value in issns))
    client.check_deadline()
    if scope == 'journal' and not issns:
        return SearchOutcome("zero_matches", 0)
    acquisition = _Acquisition(client, batch, limit)
    if client.provider == 'pubmed':
        expression = validate_pubmed_expression(expression or '')
        return acquisition.outcome(lambda: _pubmed_keyword(acquisition, expression, issns, start, end))
    if client.provider == 'openalex':
        return acquisition.outcome(lambda: _openalex_keyword(acquisition, expression, issns, start, end,
            scope=scope, source_ids=source_ids, keyword_ids=keyword_ids, topic_ids=topic_ids,
            primary_topic_ids=primary_topic_ids, sort=sort))
    from allfold.application.provider_search_extensions import keyword_search as acquire
    return acquisition.outcome(lambda: acquire(acquisition, expression=expression, issns=issns,
        start=start, end=end, scope=scope, category=category, sort_by=sort_by, sort_order=sort_order))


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
        raise _InvalidResponse("PubMed: matches returned without an indexed ISSN from the requested scope")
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
            }, set(ids[offset:offset + size]), size, journals=set(group))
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


def _pubmed_articles(run, params, expected, requested, *, journals=None, ordered=False, allow_incomplete=False):
    xml = run.client.request("/efetch.fcgi", params, response_format="xml")
    items = fetch_articles(xml)
    if len(items) > requested:
        raise _InvalidResponse("PubMed: EFetch returned more records than requested")
    bound, observed = {}, set()
    complete = len(items) == requested
    for element in items:
        try:
            record = fetch_record(element)
        except (ValueError, TypeError, AttributeError):
            run.problem = "PubMed: invalid article in EFetch batch"
            complete = False
            continue
        pmid = record.external_ids.pmid
        if pmid not in expected:
            run.problem = "PubMed: EFetch returned an unexpected PMID"
            complete = False
            continue
        if pmid in observed:
            bound.pop(pmid, None)
            run.problem = "PubMed: EFetch returned a duplicate PMID"
            complete = False
            continue
        observed.add(pmid)
        if journals is not None and (record.publication_type != "journal" or not journals.intersection(record.journal_issns)):
            run.problem = "PubMed: returned article does not match the journal scope"
            continue
        bound[pmid] = record
    # The same PMID can carry additional evidence in another History set.
    values = (bound[key] for key in expected if key in bound) if ordered else bound.values()
    records = tuple(with_metadata_lookup(record, 'pmid', record.external_ids.pmid, 'fetch', complete=complete)
                    for record in values)
    run.emit(records, len(items))
    if len(items) != requested:
        if not allow_incomplete:
            raise _InvalidResponse("PubMed: EFetch returned a shortened batch")
        run.problem = "PubMed: EFetch returned a shortened batch"
    return records


def _openalex_queries(expression, issns, start, end, *, scope, source_ids=(),
                      keyword_ids=(), topic_ids=(), primary_topic_ids=(),
                      sort=None, journal_issn_groups=()):
    from allfold.application.research_vocabulary import concept_identifier

    dates = []
    if start:
        dates.append(f"from_publication_date:{start.isoformat()}")
    if end:
        dates.append(f"to_publication_date:{end.isoformat()}")

    terms = []
    for attribute, vocabulary, values in (("keywords.id", "keyword", keyword_ids), ("topics.id", "topic", topic_ids),
                                           ("primary_topic.id", "topic", primary_topic_ids)):
        if values:
            native = tuple(dict.fromkeys(concept_identifier('openalex', vocabulary, value) for value in values))
            if len(native) > 100:
                raise _ProviderLimit('OpenAlex: a native OR filter accepts at most 100 identifiers')
            terms.append(f"{attribute}:{'|'.join(native)}")
    conditions = {"corpus": "core", "cursor": "*", "per_page": 100}
    if expression:
        field = "search.exact" if re.search(r"\w\*|\w\?\w", expression) else "search"
        conditions[field] = expression
    if sort:
        conditions["sort"] = sort

    def params(group):
        if scope == 'preprint':
            filters = ["type:preprint"]
        elif scope == 'conference':
            filters = [f"locations.source.id:{'|'.join(source_ids)}", "type:!preprint|paratext"]
        else:
            filters = [f"primary_location.source.issn:{'|'.join(group)}", "primary_location.source.type:journal",
                       "type:!preprint|paratext", "primary_location.version:!submittedVersion"]
        return dict(conditions, filter=','.join([*filters, *dates, *terms]))

    if scope != 'journal':
        if len(source_ids) > 100:
            raise _ProviderLimit('OpenAlex: a native OR filter accepts at most 100 identifiers')
        planned = params(())
        if len(urlencode(planned)) > 6000:
            raise _ProviderLimit('OpenAlex: effective query exceeds the URL budget')
        return ((planned, None),)
    groups = (request_groups_by_unit(journal_issn_groups, params) if journal_issn_groups
              else request_groups(issns, params))
    return tuple((params(group), set(group)) for group in groups)


def _openalex_keyword(run, expression, issns, start, end, *, scope, source_ids=(), **options):
    queries = _openalex_queries(expression, issns, start, end, scope=scope, source_ids=source_ids, **options)
    conferences = frozenset(source_ids) if scope == 'conference' else None
    for params, journals in queries:
        if run.remaining == 0:
            return True
        if _openalex_walk(run, params, report_total=len(queries) == 1, journals=journals, conferences=conferences,
                          preprint=scope == 'preprint'):
            return True
    return False


def keyword_aggregate(client, query, issns, *, journal_issn_groups=()):
    """Aggregate the effective Works predicate without retrieving Paper metadata."""
    result = {'matched_count': None}
    if query.result == 'group_by':
        result['groups'] = []
    if query.effective_scope == 'journal' and not issns:
        return result | {'matched_count': 0, 'reason': 'empty_scope'}
    group_limit = (query.aggregate_limit or 25) if query.result == 'group_by' else None
    try:
        plans = _openalex_queries(query.expression, issns, query.from_date, query.to_date, scope=query.effective_scope,
                                  source_ids=query.source_ids,
                                  keyword_ids=query.keyword_ids, topic_ids=query.topic_ids,
                                  primary_topic_ids=query.primary_topic_ids, journal_issn_groups=journal_issn_groups)
        results = [_openalex_aggregate_shard(client, params, group_limit) for params in
                   _openalex_disjoint_shards(plans, query.group_by, group_limit)]
    except _ProviderLimit as error:
        return result | {'reason': 'provider_limit', 'detail': str(error)}

    total = sum(count for count, _rows in results)
    result.update(matched_count=total, reason='exhausted' if total else 'zero_matches')
    if group_limit is None:
        return result
    if len(results) == 1:
        groups = results[0][1]
    elif any(len(groups) > group_limit for _, groups in results):
        return result | {'reason': 'provider_limit',
                         'detail': 'OpenAlex Group By needs every group in each ISSN shard. Increase aggregate_limit or narrow the query.'}
    else:
        groups = _merge_openalex_groups(results)
    result['groups'] = groups[:group_limit]
    if len(groups) > group_limit:
        result['reason'] = 'limit_reached'
    return result


def _openalex_disjoint_shards(plans, group_by, limit):
    shards, prior = [], []
    for params, journals in plans:
        params = dict(params)
        del params['cursor']
        if limit is None:
            params.update(per_page=1, select='id')
        else:
            params.update(group_by=group_by, per_page=limit + 1)
        # An OpenAlex source can use several ISSNs from the effective scope. Exclude all
        # previous positive shards before combining native aggregate counts.
        params['filter'] = ','.join([params['filter'], *prior])
        if len(urlencode(params)) > 6000:
            raise _ProviderLimit('OpenAlex: disjoint ISSN shards exceed the URL budget. Narrow the ISSN scope.')
        shards.append(params)
        if journals:
            prior.append('primary_location.source.issn:!' + '|'.join(sorted(journals)))
    return shards


def _openalex_aggregate_shard(client, params, limit):
    data = client.request('/works', params)
    meta = data.get('meta')
    if not isinstance(meta, dict):
        raise _InvalidResponse('OpenAlex: invalid aggregation metadata')
    if meta.get('timed_out') is True:
        raise _ProviderLimit('OpenAlex returned a timed-out aggregation')
    total = _count(meta.get('count'), 'OpenAlex count')
    if limit is None:
        return total, []
    rows = data.get('group_by')
    if not isinstance(rows, list) or len(rows) > limit + 1:
        raise _InvalidResponse('OpenAlex: invalid Group By response')
    if meta.get('groups_count') is not None and _count(meta['groups_count'], 'OpenAlex group count') != len(rows):
        raise _InvalidResponse('OpenAlex: group count disagrees with the response page')
    return total, _openalex_group_rows(rows, total)


def _openalex_group_rows(rows, total):
    groups, observed = [], set()
    for raw in rows:
        key = raw.get('key') if isinstance(raw, dict) else None
        label = raw.get('key_display_name') if isinstance(raw, dict) else None
        if (type(key) not in {str, int, float, bool} or key in observed or type(key) is float and not math.isfinite(key)
                or not isinstance(label, (str, int, bool)) and (type(label) is not float or not math.isfinite(label))):
            raise _InvalidResponse('OpenAlex: invalid or duplicate Group By key')
        count = _count(raw.get('count'), 'OpenAlex group count')
        if count > total:
            raise _InvalidResponse('OpenAlex: group count exceeds the matched total')
        observed.add(key)
        groups.append({'key': key, 'label': label, 'count': count})
    return groups


def _merge_openalex_groups(results):
    combined = {}
    for _count_in_shard, groups in results:
        for row in groups:
            previous = combined.get(row['key'])
            if previous is None:
                combined[row['key']] = row
            elif previous['label'] != row['label']:
                raise _InvalidResponse('OpenAlex: Group By label changed across ISSN shards')
            else:
                previous['count'] += row['count']
    return sorted(combined.values(), key=lambda item: (-item['count'], str(item['key'])))


def _openalex_walk(run, params, *, report_total, journals=None, conferences=None,
                   namespace=None, identifiers=None, preprint=False,
                   after_page=None, ordered_ids=(), cites=None):
    cursor, previous, observed, fetched, advertised = "*", set(), set(), 0, None
    while True:
        size = run.page_size(100)
        data = run.client.request("/works", dict(params, cursor=cursor, per_page=size))
        meta, rows = data.get("meta"), data.get("results")
        if not isinstance(meta, dict) or not isinstance(rows, list):
            raise _InvalidResponse("OpenAlex: invalid Works response")
        total = _count(meta.get("count"), "OpenAlex count")
        if ordered_ids and total > len(ordered_ids):
            raise _InvalidResponse("OpenAlex: more Works matched than were requested")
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
                work = _openalex_evidence(raw, journals, conferences)
            except (ValueError, TypeError, KeyError, AttributeError):
                run.problem = "OpenAlex: invalid Work in response"
                continue
            if work is None or preprint and work.publication_type != 'preprint':
                run.problem = "OpenAlex: Work is outside the supported result scope"
                continue
            identifier = normalize_external_id(namespace or "openalex", getattr(work.external_ids, namespace or "openalex"))
            if identifiers is not None and identifier not in identifiers:
                run.problem = "OpenAlex: Work does not directly match a requested identifier"
                continue
            native = normalize_external_id("openalex", work.external_ids.openalex)
            if cites is not None and (native == cites or not _openalex_confirms_citation(raw, cites)):
                run.problem = 'OpenAlex: Work does not confirm the requested citation'
                continue
            if native in observed:
                bound.pop(native, None)
                run.problem = "OpenAlex: duplicate Work within one cursor walk"
                continue
            observed.add(native)
            bound[native] = work
        fetched += len(rows)
        if rows:
            records = (bound[value] for value in ordered_ids if value in bound) if ordered_ids else bound.values()
            if after_page is not None:
                after_page(rows, bound)
            run.emit(records, len(rows))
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


def _openalex_conference_location(raw, conferences):
    def matches(location):
        source = location.get('source') or {}
        return (source.get('type') == 'conference' and normalize_openalex_source_id(source.get('id')) in conferences
                and location.get('version') != 'submittedVersion')

    primary = raw.get('primary_location') or {}
    if matches(primary):
        return primary
    return next((location for location in raw.get('locations') or () if isinstance(location, dict)
                 and matches(location)), None)


def _openalex_evidence(raw, journals, conferences=None):
    if not isinstance(raw, dict):
        raise _InvalidResponse("OpenAlex: invalid Work object")
    location = raw.get("primary_location") or {}
    selected = None
    if raw.get("is_xpac") is True or raw.get("type") == "paratext" or raw.get("is_paratext") is True:
        return None
    if conferences is not None:
        selected = _openalex_conference_location(raw, conferences)
        if selected is None or raw.get('type') in {'preprint', 'posted-content'}:
            return None
    if journals is not None:
        source = location.get("source") or {}
        if (source.get("type") != "journal" or raw.get("type") in {"preprint", "posted-content"}
                or location.get("version") == "submittedVersion"):
            return None
        selected = location
    authors = raw.get("authorships") or ()
    shortened_authors = raw.get("is_authors_truncated") is True or (raw.get("authors_count") or 0) > len(authors)
    if shortened_authors:
        # A partial list must not replace a previously verified byline.
        raw = dict(raw, authorships=[])
    work = normalize_openalex(raw, None, selected_location=selected)
    if work is not None and journals is not None:
        source = work.source_identity
        if not isinstance(source, SerialSource) or not journals.intersection(source.identifiers):
            return None
    if work is not None and conferences is not None:
        source = work.source_identity
        if not isinstance(source, OpenAlexSource) or source.source_id not in conferences:
            return None
    if work is not None:
        complete = not shortened_authors and (raw.get('locations_count') or 0) <= len(raw.get('locations') or ())
        work = with_metadata_lookup(work, 'openalex', normalize_external_id('openalex', work.external_ids.openalex),
                                    'work', complete=complete)
    return work


def relation_search(client: DiscoveryClient, *, query_type, direction, namespace, identifier, limit, batch: Batch,
                    note) -> SearchOutcome:
    """Retrieve one Provider's relationship facts and any directly resolved records."""
    run = _Acquisition(client, batch, limit, relations=note)
    if client.provider == 'openalex':
        return run.outcome(lambda: _openalex_relation(run, query_type, direction, namespace, identifier))
    from allfold.application.provider_search_extensions import relation_search as acquire
    return run.outcome(lambda: acquire(run, query_type=query_type, direction=direction,
                                       namespace=namespace, identifier=identifier))


def _openalex_confirms_citation(raw, seed):
    references = raw.get('referenced_works')
    # The native cites filter is the relation fact. Discard a conflicting
    # explicit list, except when OpenAlex's documented list cap may hide the seed.
    if references is None:
        return True
    return isinstance(references, list) and (len(references) >= 5000 or any(
        normalize_external_id('openalex', item) == seed for item in references))


def _openalex_relation(run, query_type, direction, namespace, identifier):
    native = identifier if namespace == 'openalex' else 'doi:' + quote(identifier, safe='')
    try:
        raw = run.client.request(f'/works/{native}', {'select': 'id,doi,referenced_works,related_works'})
    except ProviderHTTPError as error:
        if error.status != 404:
            raise
        run.matched_total = 0
        return False
    seed = normalize_external_id('openalex', raw.get('id'))
    identity = seed if namespace == 'openalex' else normalize_external_id('doi', raw.get('doi'))
    if seed is None or identity != identifier:
        raise _InvalidResponse('OpenAlex: returned Work does not directly confirm the requested seed')

    if direction == 'raw_references':
        return _openalex_raw_references(run, seed)
    if direction == 'citations':
        def note_page(rows, bound):
            unresolved = ({'relation': 'citations', 'namespace': 'openalex', 'identifier': value}
                          for item in rows if isinstance(item, dict)
                          if (value := normalize_external_id('openalex', item.get('id'))) and value not in bound)
            run.note_relations(len(rows), unresolved)

        return _openalex_walk(run, {'filter': f'cites:{seed}', 'corpus': 'core'}, report_total=True,
                              after_page=note_page, cites=seed)
    field, relation = ('related_works', 'related') if query_type == 'related' else ('referenced_works', 'references')
    return _openalex_resolve_targets(run, raw.get(field), seed, relation)


def _openalex_raw_references(run, seed):
    data = run.client.request(f'/works/{seed}/references', {})
    references = data.get('references')
    if not isinstance(references, list):
        raise _InvalidResponse('OpenAlex: invalid raw reference list')

    def facts():
        for item in islice(references, run.limit):
            if not isinstance(item, dict):
                run.problem = 'OpenAlex: invalid raw reference entry'
                continue
            fact = {'relation': 'raw_references'}
            for field in ('raw_reference_string', 'raw_doi', 'work_id'):
                value = item.get(field)
                fact[field] = value[:2048] if isinstance(value, str) else None
            yield fact

    run.matched_total = len(references)
    limited = run.limit is not None and len(references) > run.limit
    run.note_relations(len(references), facts(), truncated=limited)
    return limited


def _openalex_resolve_targets(run, values, seed, relation):
    if not isinstance(values, list):
        raise _InvalidResponse('OpenAlex: invalid Work relationship IDs')
    if not values:
        run.matched_total = 0
        return False
    normalized = [normalize_external_id('openalex', value) for value in values]
    identifiers = tuple(dict.fromkeys(value for value in normalized if value and value != seed))
    if None in normalized or seed in normalized:
        run.problem = 'OpenAlex: invalid or self-referencing Work ID in relationship list'
    run.note_relations(len(values))
    offset = 0
    while offset < len(identifiers):
        if run.remaining == 0:
            _openalex_unresolved(run, identifiers[offset:], (), relation)
            return True
        group = identifiers[offset:offset + run.page_size(100)]
        allowed, found = set(group), set()
        try:
            _openalex_walk(run, {'filter': 'ids.openalex:' + '|'.join(group), 'corpus': 'core'}, report_total=False,
                          identifiers=allowed, ordered_ids=group, after_page=lambda _raw, bound: found.update(bound))
        except (Cancelled, ProviderBudgetExceeded):
            raise
        except DiscoveryError:
            _openalex_unresolved(run, group, found, relation)
            raise
        _openalex_unresolved(run, group, found, relation)
        offset += len(group)
    return False


def _openalex_unresolved(run, group, found, relation):
    unresolved = tuple({'relation': relation, 'namespace': 'openalex', 'identifier': value}
                       for value in group if value not in found)
    if unresolved:
        run.note_relations(0, unresolved)


def validate_exact_identifier(provider: str, namespace: str, identifier: str) -> str:
    """Normalize one identity supported by the selected native exact route."""
    if namespace not in EXACT_NAMESPACES.get(provider, ()):
        raise DiscoveryError("Selected Provider does not support this exact identity namespace")
    value = normalize_external_id(namespace, identifier)
    if not value or not value.isprintable() or len(urlencode({"id": value})) > 5500:
        raise DiscoveryError("Invalid or oversized exact identifier")
    if namespace == "doi":
        reserved = {'pubmed': '"\\', 'openalex': ',|!+"\\', 'crossref': ',"\\',
                    'europe_pmc': '"\\'}.get(provider, "")
        if any(character in value for character in reserved):
            raise DiscoveryError("DOI contains syntax reserved by the selected Provider")
    return value


def exact_lookup(client: DiscoveryClient, *, namespace: str, identifiers: tuple[str, ...], batch: Batch,
                 save_lookups=None) -> SearchOutcome:
    """Stream only direct matches to the supplied identities, without journal/date/keyword limits."""
    values = tuple(dict.fromkeys(validate_exact_identifier(client.provider, namespace, item)
                                for item in identifiers))
    client.check_deadline()
    run = _Acquisition(client, batch, save_lookups=save_lookups)
    return run.outcome(lambda: _exact(run, namespace, values))


def _exact(run, namespace, values):
    client = run.client
    if client.provider == "openalex":
        _exact_openalex(run, namespace, values)
    elif client.provider == "pubmed":
        _exact_pubmed(run, namespace, values)
    elif client.provider == "europe_pmc":
        from allfold.application.provider_search_extensions import europe_pmc_exact
        europe_pmc_exact(run, namespace, values)
    elif client.provider == 'pmlr':
        from allfold.providers.pmlr import lookup_publication

        for identifier in values:
            try:
                record = lookup_publication(client, identifier)
            except (Cancelled, ProviderBudgetExceeded):
                raise
            except DiscoveryError:
                run.problem = 'PMLR: exact publication could not be confirmed'
                continue
            if record is not None:
                run.emit((record,), 1)
            run.exact_lookups('pmlr', 'native', (identifier,), {identifier} if record else set(), complete=True)
    else:
        _exact_supplemental(run, values)
    return False


def _exact_openalex(run, namespace, values):
    def params(group):
        field = "doi" if namespace == "doi" else "ids.openalex"
        native = ("https://doi.org/" + value for value in group) if namespace == "doi" else group
        return {"filter": field + ":" + "|".join(native), "cursor": "*", "per_page": 100}

    groups = tuple(request_groups(values, params))
    for group in groups:
        matched, partial = set(), set()
        def observe(_raw, bound):
            for item in bound.values():
                target = normalize_external_id(namespace, getattr(item.external_ids, namespace))
                matched.add(target)
                if not all(lookup.complete for lookup in item.lookups):
                    partial.add(target)

        previous_problem, run.problem = run.problem, None
        try:
            _openalex_walk(run, params(group), report_total=len(groups) == 1, namespace=namespace,
                           identifiers=set(group), after_page=observe)
            if run.problem is None:
                run.exact_lookups(namespace, 'work', tuple(value for value in group if value not in partial), matched,
                                  complete=True)
        finally:
            run.problem = run.problem or previous_problem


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
            complete = tuple(key for key, rows in matches.items() if not isinstance(rows, Exception))
            run.exact_lookups('doi', 'doi-confirmation', complete, {key for key in complete if matches[key]},
                              complete=True)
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
            seen, matched = set(), set()
            previous_problem, run.problem = run.problem, None
            try:
                for page, total in client.crossref_pages(",".join("doi:" + value for value in group)):
                    if len(groups) == 1:
                        run.matched_total = total
                    def records(raw):
                        doi = normalize_external_id("doi", raw.get("DOI"))
                        if doi not in allowed:
                            return ()
                        matched.add(doi)
                        return client.crossref_record(raw)
                    _emit_exact_page(run, page, records, seen=seen)
                run.exact_lookups('doi', 'exact', group, matched, complete=run.problem is None)
            finally:
                run.problem = run.problem or previous_problem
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
            completed = tuple(key for key, rows in results.items() if not isinstance(rows, Exception))
            run.exact_lookups('arxiv', 'native', completed, {key for key in completed if results[key]},
                              complete=not unexpected)
    else:
        for doi in values:
            try:
                page = client.native_preprint_rows(doi)
            except (Cancelled, ProviderBudgetExceeded):
                raise
            except DiscoveryError:
                run.problem = f"{client.provider}: exact DOI response could not be retrieved"
                continue
            previous_problem, run.problem = run.problem, None
            _emit_exact_page(run, page, lambda raw: (client.preprint_record(raw, doi),), seen=set())
            run.exact_lookups('doi', 'native', (doi,), {doi} if page else set(), complete=run.problem is None)
            run.problem = run.problem or previous_problem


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
