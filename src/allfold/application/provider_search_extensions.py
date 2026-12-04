"""Additional native discovery and relation routes for Research Search."""

from collections import defaultdict
from datetime import date
import re
from urllib.parse import quote, urlencode

from allfold.application.provider_search import _InvalidResponse, _ProviderLimit, _count, _pubmed_articles
from allfold.identifiers import normalize_external_id
from allfold.models import with_metadata_lookup
from allfold.providers.discovery_evidence import normalize_europe_pmc
from allfold.providers.integrated import ResultCountMismatch, request_groups
from allfold.providers.provider_http import Cancelled, DiscoveryError, ProviderBudgetExceeded
from allfold.providers.pubmed import linked_pmids


def keyword_search(run, *, expression, issns, start, end, scope,
                   category=None, sort_by=None, sort_order=None):
    provider = run.client.provider
    if provider == 'europe_pmc':
        return _europe_keyword(run, expression, issns, start, end, scope)
    if provider == 'arxiv':
        return _arxiv_keyword(run, expression, start, end, category, sort_by, sort_order)
    if provider in {'biorxiv', 'medrxiv'}:
        return _preprint_keyword(run, start, end, category)
    raise _InvalidResponse('Provider does not support native Keyword Search')


def _native_operand(value):
    """Keep a caller's native expression within the scoped query operand."""
    depth, quoted, escaped = 0, False, False
    for character in value:
        if escaped:
            escaped = False
        elif character == '\\':
            escaped = True
        elif character == '"':
            quoted = not quoted
        elif not quoted and character == '(':
            depth += 1
        elif not quoted and character == ')':
            depth -= 1
            if depth < 0:
                break
    if depth or quoted or escaped:
        raise _InvalidResponse('Keyword expression contains an unmatched native delimiter')
    return f'({value})'


def _europe_keyword(run, expression, issns, start, end, scope):
    conditions = [_native_operand(expression)] if expression else []
    if start or end:
        conditions.append(f'FIRST_PDATE:[{start or "*"} TO {end or "*"}]')

    def params(group):
        native = ['SRC:PPR'] if scope == 'preprint' else [
            'NOT SRC:PPR', '(' + ' OR '.join(f'ISSN:"{value}"' for value in group) + ')']
        return {'query': ' AND '.join([*native, *conditions]), 'resultType': 'core', 'format': 'json'}

    if len(urlencode(params(()))) > 5800:
        raise _ProviderLimit('Europe PMC: expression exceeds the native GET request budget')
    groups = ((),) if scope == 'preprint' else tuple(request_groups(issns, params))
    for group in groups:
        effective_issns = set(group)
        for rows, total in run.client.europe_pages(params(group)['query'], page_size=lambda: run.page_size(1000)):
            if len(groups) == 1:
                run.matched_total = total
            accepted = []
            for raw in rows:
                run.client.check_cancel()
                try:
                    record = normalize_europe_pmc(raw, None)
                except (ValueError, TypeError, AttributeError, KeyError):
                    run.problem = 'Europe PMC: invalid core publication in scoped search'
                    continue
                if ((scope == 'preprint' and record.publication_type != 'preprint') or
                        (scope == 'journal' and (record.publication_type != 'journal'
                         or not effective_issns.intersection(record.journal_issns)))):
                    run.problem = 'Europe PMC: returned publication is outside the effective scope'
                    continue
                accepted.append(record)
            if rows:
                run.emit((with_metadata_lookup(record, 'europe_pmc', record.external_ids.europe_pmc, 'core',
                    complete=run.problem is None) for record in accepted), len(rows))
            if run.remaining == 0:
                return run.retrieved < total if len(groups) == 1 else True
    return False


def _europe_exact_params(namespace, group):
    clauses = []
    for identity in group:
        if namespace == 'doi':
            escaped = identity.replace('\\', '\\\\').replace('"', '\\"')
            clauses.append(f'DOI:"{escaped}"')
        else:
            source, identifier = identity.split(':', 1)
            clauses.append(f'(SRC:{source} AND EXT_ID:{identifier})')
    return {'query': ' OR '.join(clauses), 'format': 'json', 'resultType': 'core'}


def _europe_exact(run, namespace, values, *, relations=False):
    def params(group):
        return _europe_exact_params(namespace, group)

    by_doi = namespace == 'doi'
    groups = tuple(request_groups(values, params))
    resolved = set()
    for index, group in enumerate(groups):
        allowed = set(group)
        seen = set()
        records = {}
        fetched = total = 0
        quota = run.remaining

        def page_size():
            size = min(run.client.page_size, 1000)
            return size if quota is None else min(size, quota - fetched)

        try:
            pages = run.client.europe_pages(params(group)['query'], page_size=page_size if relations else None)
            for rows, total in pages:
                if not relations and len(groups) == 1:
                    run.matched_total = total
                fetched += len(rows)
                for raw in rows:
                    run.client.check_cancel()
                    try:
                        record = normalize_europe_pmc(raw, None)
                        native = record.external_ids.europe_pmc
                        key = normalize_external_id('doi', raw.get('doi')) if by_doi else native
                    except (ValueError, TypeError, AttributeError, KeyError):
                        run.problem = 'Europe PMC: malformed result during direct identity lookup'
                        continue
                    if key not in allowed or native in seen:
                        run.problem = 'Europe PMC: unexpected or repeated direct identity'
                        records.pop(native, None)
                        continue
                    seen.add(native)
                    records[native] = record, key
                if not by_doi:
                    resolved.update(_emit_europe_exact(run, records, len(rows), by_doi=False))
                    records.clear()
                if fetched == quota:
                    break
        except (Cancelled, ProviderBudgetExceeded):
            raise
        except DiscoveryError as error:
            if isinstance(error, ResultCountMismatch):
                run.matched_total = None
            if by_doi:
                _emit_europe_exact(run, records, fetched, by_doi=True, complete=False)
            raise
        if by_doi:
            resolved.update(_emit_europe_exact(run, records, fetched, by_doi=True, complete=fetched == total))
        if not relations:
            run.exact_lookups(namespace, 'core', group, resolved, complete=fetched == total and run.problem is None)
        if run.remaining == 0:
            return resolved, fetched < total or index + 1 < len(groups)
    return resolved, False


def _emit_europe_exact(run, records, fetched, *, by_doi, complete=True):
    if not fetched:
        return set()
    # A DOI lookup can return a preprint and an independent publication on
    # different pages. Until the group finishes, only native IDs are qualified.
    classes = defaultdict(set)
    for native, (record, key) in records.items():
        doi = key if by_doi else record.external_ids.doi
        if doi:
            classes[doi].add(native.startswith('PPR:'))
    disputed = {doi for doi, families in classes.items() if len(families) > 1}
    if disputed:
        run.problem = 'Europe PMC: a DOI was reported for both a preprint and a formal publication'
    accepted, resolved = [], set()
    for record, key in records.values():
        doi = key if by_doi else record.external_ids.doi
        if doi in disputed or not complete:
            record = record.model_copy(update={'external_ids': record.external_ids.model_copy(update={'doi': None})})
        if not by_doi or key == record.external_ids.doi:
            resolved.add(key)
        accepted.append(record)
    run.emit(accepted, fetched)
    return resolved


def europe_pmc_exact(run, namespace, values):
    _europe_exact(run, namespace, values)


def _arxiv_keyword(run, expression, start, end, category, sort_by, sort_order):
    parts = [_native_operand(expression)] if expression else []
    if category:
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9-]*(?:\.[A-Za-z0-9]+)?', category):
            raise _InvalidResponse('arXiv: invalid Category')
        parts.append('cat:' + category)
    if start or end:
        lower = (start or date(1991, 1, 1)).strftime('%Y%m%d') + '0000'
        upper = (end or date(9999, 12, 31)).strftime('%Y%m%d') + '2359'
        parts.append(f'submittedDate:[{lower} TO {upper}]')
    query = ' AND '.join(parts)
    if not query or len(urlencode({'search_query': query})) > 6000:
        raise _ProviderLimit('arXiv: query is empty or exceeds the native GET request budget')
    offset, advertised = 0, None
    while True:
        size = min(run.page_size(1000), 30000 - offset)
        records, wrong, failures, count, total, native_offset = run.client.arxiv_page(
            query, offset=offset, size=size, sort_by=sort_by, sort_order=sort_order)
        if (native_offset != offset or count > size or offset + count > total
                or advertised is not None and total != advertised):
            run.matched_total = None
            raise _InvalidResponse('arXiv: inconsistent Atom pagination')
        run.matched_total = advertised = total
        accepted = tuple(record for record in records
            if not category or any(term.identifier == category for term in record.indexed_terms))
        if wrong or failures or len(accepted) != len(records):
            run.problem = 'arXiv: invalid or out-of-scope entry in Atom feed'
        if count:
            run.emit((with_metadata_lookup(record, 'arxiv', record.external_ids.arxiv, 'native',
                complete=not wrong and not failures) for record in accepted), count)
        offset += count
        if offset == total:
            return False
        if run.remaining == 0:
            return True
        if offset >= 30000 or not count:
            raise _ProviderLimit('arXiv: native result window ended before all matches were available')


def _native_category(value):
    return ' '.join(value.replace('_', ' ').split()).casefold() if isinstance(value, str) else ''


def _preprint_keyword(run, start, end, category):
    if start is None or end is None:
        raise _InvalidResponse('Native date-range search requires both date endpoints')
    client = run.client
    path = f'/details/{client.provider}/{start}/{end}'
    cursor, advertised = 0, None
    params = {'category': category} if category else {}
    while True:
        data = client.request(f'{path}/{cursor}/json', params)
        messages, rows = data.get('messages'), data.get('collection', [])
        if (not isinstance(messages, list) or len(messages) != 1 or not isinstance(messages[0], dict)
                or not isinstance(rows, list)):
            raise _InvalidResponse(f'{client.provider}: invalid date-range response')
        status = messages[0]
        name = str(status.get('status', '')).strip().casefold()
        if name in {'no posts found', 'no results found'} and not rows and not cursor:
            run.matched_total = 0
            return False
        if name != 'ok':
            raise _InvalidResponse(f'{client.provider}: native date-range query failed')
        if category and _native_category(status.get('category')) != _native_category(category):
            raise _InvalidResponse(f'{client.provider}: server did not apply the requested Category')
        total = _count(status.get('total'), 'preprint total')
        count = _count(status.get('count'), 'preprint page count')
        if (cursor != _count(status.get('cursor'), 'preprint cursor') or count != len(rows)
                or cursor + count > total or advertised is not None and advertised != total):
            run.matched_total = None
            raise _InvalidResponse(f'{client.provider}: inconsistent date-range cursor or count')
        run.matched_total = advertised = total
        quota = run.remaining
        accepted = []
        for raw in rows[:quota]:
            client.check_cancel()
            try:
                doi = normalize_external_id('doi', raw.get('doi'))
                if not doi or not doi.startswith(('10.1101/', '10.64898/')):
                    raise ValueError('missing native DOI')
                day = date.fromisoformat(raw.get('date', ''))
                if not start <= day <= end or category and _native_category(raw.get('category')) != _native_category(category):
                    raise ValueError('record outside native scope')
                accepted.append(client.preprint_record(raw, doi))
            except (ValueError, TypeError, AttributeError):
                run.problem = f'{client.provider}: invalid or out-of-scope preprint'
        if rows:
            run.emit(accepted, count)
        cursor += count
        if quota is not None and count > quota:
            run.problem = (run.problem + '; ' if run.problem else '') + f'{client.provider}: last native page exceeded the remaining quota'
            return True
        if cursor == total:
            return False
        if run.remaining == 0:
            return True
        if not count:
            raise _ProviderLimit(f'{client.provider}: native cursor ended before all matches were available')


def relation_search(run, *, query_type, direction, namespace, identifier):
    provider = run.client.provider
    if provider == 'pubmed':
        return _pubmed_relations(run, query_type, direction, identifier)
    if provider == 'europe_pmc':
        return _europe_relations(run, direction, namespace, identifier)
    if provider == 'opencitations':
        return _index_relations(run, direction, namespace, identifier)
    raise _InvalidResponse('Provider does not support the requested relation')


_PUBMED_LINKS = {
    'references': ('pubmed_pubmed_refs', 5000),
    'citations': ('pubmed_pubmed_citedin', 5000),
    'related': ('pubmed_pubmed', 500),
}


def _pubmed_relations(run, query_type, direction, seed):
    link, maximum = _PUBMED_LINKS['related' if query_type == 'related' else direction]
    xml = run.client.request('/elink.fcgi', {'db': 'pubmed', 'dbfrom': 'pubmed', 'id': seed,
        'cmd': 'neighbor', 'linkname': link, 'retmode': 'xml'}, response_format='xml')
    native = linked_pmids(xml, seed, link)
    ids = tuple(dict.fromkeys(value for value in native if value != seed))
    label = 'related' if query_type == 'related' else direction
    run.note_relations(len(native) - native.count(seed))
    # EFetch is paged across the ordered unique native links, counting the
    # actual returned records. An unavailable PMID does not consume quota.
    def params(group):
        return {'db': 'pubmed', 'id': ','.join(group), 'retmode': 'xml'}
    offset = 0
    while offset < len(ids) and run.remaining != 0:
        size = run.page_size(200)
        group = ids[offset:offset + size]
        offset += len(group)
        retrieved = ()
        try:
            retrieved = _pubmed_articles(run, params(group), group, len(group), ordered=True, allow_incomplete=True)
        except _InvalidResponse as error:
            run.problem = str(error)
        except Exception:
            run.note_relations(0, ({'relation': label, 'namespace': 'pmid', 'identifier': value}
                                  for value in (*group, *ids[offset:])))
            raise
        resolved = {record.external_ids.pmid for record in retrieved}
        run.note_relations(0, ({'relation': label, 'namespace': 'pmid', 'identifier': value}
                               for value in group if value not in resolved))
    if offset < len(ids):
        run.note_relations(0, ({'relation': label, 'namespace': 'pmid', 'identifier': value}
                               for value in ids[offset:]))
        return True
    if len(native) >= maximum:
        raise _ProviderLimit('PubMed: ELink reached the advertised native link window')
    return False


def _europe_relations(run, direction, namespace, identifier):
    seed = 'MED:' + identifier if namespace == 'pmid' else identifier
    source, article = seed.split(':', 1)
    path = f'/{source}/{article}/{direction}'
    field = 'citation' if direction == 'citations' else 'reference'
    # The REST endpoint uses 1-based page numbers with a fixed page size. Keep
    # that size across the walk so a subsequent small quota cannot shift offsets.
    size = min(run.page_size(100), 100)
    page, fetched, advertised = 1, 0, None
    while True:
        data = run.client.request(path, {'format': 'json', 'pageSize': size, 'page': page})
        total = _count(data.get('hitCount'), 'Europe PMC relation count')
        container = data.get(field + 'List')
        rows = container.get(field) if isinstance(container, dict) else [] if total == 0 else None
        if (not isinstance(rows, list) or len(rows) > size or fetched + len(rows) > total
                or advertised is not None and advertised != total):
            raise _InvalidResponse('Europe PMC: inconsistent reference or citation page')
        run.note_relations(len(rows))
        advertised = total
        resolved, lookups = set(), defaultdict(dict)
        facts = []
        for raw in rows:
            fact = {'relation': direction}
            if isinstance(raw, dict):
                source_id, target_id = raw.get('source'), raw.get('id')
                native = normalize_external_id('europe_pmc', f'{source_id}:{target_id}') \
                    if isinstance(source_id, str) and isinstance(target_id, str) else None
                doi = normalize_external_id('doi', raw.get('doi'))
                if raw.get('match') == 'N':
                    native = None
                if native:
                    fact.update(namespace='europe_pmc', identifier=native)
                elif doi:
                    fact.update(namespace='doi', identifier=doi)
                for key in ('title', 'journalAbbreviation', 'authorString', 'pubYear', 'citationType'):
                    value = raw.get(key)
                    if isinstance(value, str):
                        fact[key] = value[:480]
                    elif type(value) is int:
                        fact[key] = value
                if fact.get('identifier') and fact['identifier'] != seed:
                    lookups[fact['namespace']][fact['identifier']] = fact
            facts.append(fact)
        limited = False
        try:
            for space, records in lookups.items():
                values = tuple(records)
                if run.remaining is not None:
                    limited = limited or len(values) > run.remaining
                    values = values[:run.remaining]
                if values:
                    keys, incomplete = _europe_exact(run, space, values, relations=True)
                    resolved.update((space, key) for key in keys)
                    limited = limited or incomplete
        finally:
            run.note_relations(0, (item for item in facts
                if (item.get('namespace'), item.get('identifier')) not in resolved))
        fetched += len(rows)
        if fetched == total:
            return limited
        if run.remaining == 0:
            return True
        if not rows or len(rows) < size:
            raise _ProviderLimit('Europe PMC: relation pagination ended before the reported total')
        page += 1


def _index_relations(run, direction, namespace, identifier):
    path = '/' + direction + '/' + quote(f'{namespace}:{identifier}', safe=':/')
    rows = run.client.request(path, {}, response_format='json_array')
    if any(not isinstance(row, dict) or not all(isinstance(row.get(key), str) for key in ('oci', 'citing', 'cited'))
           for row in rows):
        raise _InvalidResponse('OpenCitations Index: missing native relationship facts')
    limited = run.limit is not None and len(rows) > run.limit
    run.note_relations(len(rows), (_index_fact(row, direction) for row in rows[:run.limit]), truncated=limited)
    return limited


def _index_fact(row, direction):
    target = 'cited' if direction == 'references' else 'citing'
    identifiers = []
    for token in row[target].split():
        namespace, separator, value = token.partition(':')
        if separator and namespace in {'doi', 'pmid', 'omid', 'openalex', 'isbn', 'issn', 'arxiv'} and value:
            identifiers.append({'namespace': namespace, 'identifier': value[:480]})
    return {key: value[:1200] for key in ('oci', 'citing', 'cited', 'creation', 'timespan', 'journal_sc', 'author_sc')
            if isinstance(value := row.get(key), str)} | {'relation': direction, 'identifiers': identifiers[:50]}
