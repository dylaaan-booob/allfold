"""Source search, Journal scope verification and local Library profiles."""
from contextlib import nullcontext
from pathlib import Path
import os
import re

from allfold.config import ConfigurationError, JournalConfig, normalize_journal_issn, validate_exchange_journals
from allfold.identifiers import normalize_openalex_source_id
from allfold.persistence.journal_registry import (configuration_name, add_options, local_candidates, local_source_candidates,
    title_matches)
from allfold.providers.openalex import OpenAlexNotFoundError, OpenAlexRequestError, SOURCE_ISSN_BATCH_LIMIT


def _valid_issn(value):
    try:
        return normalize_journal_issn(value) if isinstance(value, str) else None
    except ValueError:
        return None


def _live_candidate(payload):
    source_id = normalize_openalex_source_id(str(payload.get('id')))
    title = payload.get('display_name')
    kind = payload.get('type')
    if (not source_id or not isinstance(kind, str) or not kind.strip()
            or not isinstance(title, str) or not title.strip()):
        return None
    numbers = payload.get('issn') or []
    alternate_titles = payload.get('alternate_titles') or []
    if (not isinstance(numbers, list) or not isinstance(alternate_titles, list)
            or any(not isinstance(alias, str) for alias in alternate_titles)):
        return None
    linking = _valid_issn(payload.get('issn_l'))
    identifiers = list(dict.fromkeys(value for raw in [*numbers, linking]
                                     if (value := _valid_issn(raw))))
    publisher = payload.get('host_organization_name')
    if not isinstance(publisher, str) or not re.fullmatch(
            r'(?:https://openalex\.org/)?P\d+', str(payload.get('host_organization'))):
        publisher = None
    aliases = [dict(role='alias', name=name) for name in alternate_titles if name]
    abbreviation = payload.get('abbreviated_title')
    if isinstance(abbreviation, str) and abbreviation:
        aliases.append(dict(role='abbreviation', name=abbreviation))
    return dict(source_id=source_id, type=kind, name=title, aliases=aliases, identifiers=identifiers, issn_l=linking,
                publisher=publisher, origin='openalex_live',
                identity_source=dict(provider='OpenAlex', source_id=source_id, snapshot=None))


def _provider(client):
    from allfold.providers.openalex import OpenAlexClient
    return nullcontext(client) if client is not None else OpenAlexClient(api_key=os.environ.get("OPENALEX_API_KEY"))


def _source_results(page):
    results = page.get('results')
    if not isinstance(results, list) or any(not isinstance(item, dict) for item in results):
        raise OpenAlexRequestError('Invalid OpenAlex Source results')
    return results


def _live_name_candidates(name, provider, *, journals_only=True):
    if journals_only:
        return [row for item in _source_results(provider.search_sources(name))
                if (row := _live_candidate(item)) and row['type'] == 'journal']
    rows = [_live_candidate(item) for item in _source_results(provider.search_sources(name, journals_only=False))]
    if any(row is None for row in rows) or len({row['source_id'] for row in rows}) != len(rows):
        raise OpenAlexRequestError('Invalid OpenAlex Source in name lookup')
    return rows


def _live_issn_candidates(identifiers, provider, *, journals_only=True):
    page = (provider.search_sources_by_issns(identifiers) if journals_only else
            provider.search_sources_by_issns(identifiers, journals_only=False))
    results = _source_results(page)
    meta = page.get('meta')
    count = meta.get('count') if isinstance(meta, dict) else None
    if type(count) is not int or len(results) != min(count, 100):
        raise OpenAlexRequestError('Invalid OpenAlex Source count for exact ISSN lookup')
    rows = []
    seen = set()
    requested = set(identifiers)
    for item in results:
        row = _live_candidate(item)
        if (not row or (journals_only and row['type'] != 'journal') or row['source_id'] in seen
                or requested.isdisjoint(row['identifiers'])):
            raise OpenAlexRequestError('Invalid OpenAlex Source in exact ISSN lookup')
        rows.append(row)
        seen.add(row['source_id'])
    return rows, count == len(results)


def _live_id_candidates(source_id, provider):
    try:
        row = _live_candidate(provider.get_source_by_id(source_id))
    except OpenAlexNotFoundError:
        return []
    if not row or row['source_id'] != source_id:
        raise OpenAlexRequestError(f'Invalid OpenAlex Source in exact lookup for {source_id}')
    return [row]


def _search(registry_path, query, *, client, limit, journals_only):
    query = query.strip()
    if not query or limit == 0:
        return []
    local = local_source_candidates(registry_path, query, limit=limit, for_configuration=True, journals_only=journals_only)
    if local:
        return local
    identifier = _valid_issn(query)
    source_id = normalize_openalex_source_id(query) if not journals_only else None
    with _provider(client) as provider:
        if identifier:
            checked = [identifier]
            peers, complete = _live_issn_candidates(checked, provider, journals_only=journals_only)
            rows = peers[:limit]
        else:
            matches = (_live_id_candidates(source_id, provider) if source_id else
                       _live_name_candidates(query, provider, journals_only=journals_only))
            rows = matches[:limit]
            numbers = dict.fromkeys(issn for row in rows if row['type'] == 'journal' and configuration_name(row, query)
                                    for issn in row['identifiers'])
            checked = [issn for issn in list(numbers)[:SOURCE_ISSN_BATCH_LIMIT] if not local_candidates(registry_path, issn)]
            peers, complete = _live_issn_candidates(checked, provider) if checked else ([], True)
    journals = [row for row in rows if row['type'] == 'journal']
    journal_peers = [row for row in peers if row['type'] == 'journal']
    for row in journals:
        name = configuration_name(row, query)
        unique = [issn for issn in row['identifiers'] if complete and name and issn in checked
                  and uniquely_identifies(row, name, (issn,), journals)
                  and uniquely_identifies(row, name, (issn,), journal_peers)]
        row['add_options'] = add_options(name, unique)
    return rows


def search_journals(registry_path: Path, query: str, *, client=None, limit: int | None = 50) -> list[dict]:
    return _search(registry_path, query, client=client, limit=limit, journals_only=True)


def search_sources(registry_path: Path, query: str, *, client=None, limit: int | None = 50) -> list[dict]:
    """Look up an OpenAlex Source by name, Source ID or reliable ISSN."""
    return _search(registry_path, query, client=client, limit=limit, journals_only=False)


def identity_candidates(registry_path, name, identifiers, *, client):
    """Resolve an explicit Journal identity before considering a live fallback."""
    for identifier in identifiers:
        local = local_candidates(registry_path, identifier)
        if local:
            return local
    if name:
        local = local_candidates(registry_path, name, prefer_exact=True)
        if identifiers:
            local = [c for c in local if title_matches(c, name)]
        if local:
            return local
    with _provider(client) as provider:
        identifier = identifiers[0] if identifiers else _valid_issn(name)
        if not identifier:
            return _live_name_candidates(name, provider)
        candidates, complete = _live_issn_candidates([identifier], provider)
    if not complete:
        raise OpenAlexRequestError('Too many OpenAlex Sources share this ISSN to verify the Journal')
    return candidates


def matches_identity(candidate, name, identifiers):
    return bool(identifiers) and set(identifiers).issubset(candidate['identifiers']) and title_matches(candidate, name)


def uniquely_identifies(candidate, name, identifiers, peers):
    matches = [peer['source_id'] for peer in peers if matches_identity(peer, name, identifiers)]
    return matches == [candidate['source_id']]


def reliable_range(candidate, identifiers, *, explicit=False):
    # A Source that aggregates three or more ISSNs may span several historical titles.
    return len(candidate['identifiers']) <= 2 or (explicit and len(set(identifiers)) == 1)


def verified_journal_candidate(registry_path: Path, journal: JournalConfig, *, client=None) -> dict:
    validate_exchange_journals((journal,))
    candidates = identity_candidates(registry_path, journal.name, journal.identifiers, client=client)
    matches = [c for c in candidates if matches_identity(c, journal.name, journal.identifiers)]
    if len(matches) != 1 or not reliable_range(matches[0], journal.identifiers, explicit=True):
        raise ConfigurationError(f"Journal {journal.key}: name differs or ISSN/eISSN range is ambiguous or unsupported",
                                 field="journals")
    return matches[0]


def verify_journal(registry_path: Path, journal: JournalConfig, *, client=None) -> JournalConfig:
    verified_journal_candidate(registry_path, journal, client=client)
    return journal


def matches_saved_journal(registry_path, candidate, journal, *, source_id=None, client=None):
    if source_id is None and journal.openalex_source_id is not None:
        source_id = _current_journal_source_id(registry_path, journal)
    if source_id is not None:
        return source_id == candidate['source_id']
    if (not reliable_range(candidate, journal.identifiers, explicit=True)
            or not matches_identity(candidate, journal.name, journal.identifiers)):
        return False
    peers = identity_candidates(registry_path, journal.name, journal.identifiers, client=client)
    return uniquely_identifies(candidate, journal.name, journal.identifiers, peers)


def retain_live_journal_identity(journal, candidate):
    if candidate.get('origin') == 'openalex_live':
        return journal.model_copy(update={'openalex_source_id': candidate['source_id']})
    return journal


def local_journal_metadata(registry_path: Path, journal: JournalConfig, *, explicit=False) -> dict:
    rows = local_candidates(registry_path, journal.key)
    matches = [row for row in rows if matches_identity(row, journal.name, journal.identifiers)]
    if len(matches) == 1 and reliable_range(matches[0], journal.identifiers, explicit=explicit):
        return {field: matches[0][field] for field in ('name', 'aliases', 'publisher', 'identity_source')}
    return dict(publisher=None, aliases=[], identity_source=None)


def _current_journal_source_id(registry_path, journal):
    try:
        evidence = local_journal_metadata(registry_path, journal, explicit=True)['identity_source']
    except ConfigurationError:
        evidence = None
    return evidence['source_id'] if evidence is not None else journal.openalex_source_id


def journal_source_ids(registry_path, journals):
    return tuple((journal.key, source_id) for journal in journals
                 if (source_id := _current_journal_source_id(registry_path, journal)) is not None)
