"""Journal search, scope verification and local Library profiles."""
from contextlib import nullcontext
from pathlib import Path
import os
import re

from allfold.config import ConfigurationError, JournalConfig, normalize_journal_issn, validate_exchange_journals
from allfold.persistence.journal_registry import follow_name, follow_options, local_candidates, title_matches


def _valid_issn(value):
    try:
        return normalize_journal_issn(value) if isinstance(value, str) else None
    except ValueError:
        return None


def _live_candidate(payload):
    source = re.fullmatch(r'(?:https://openalex\.org/)?(S\d+)', str(payload.get('id')))
    title = payload.get('display_name')
    if not source or payload.get('type') != 'journal' or not isinstance(title, str) or not title.strip():
        return None
    linking = _valid_issn(payload.get('issn_l'))
    identifiers = list(dict.fromkeys(value for raw in [*(payload.get('issn') or []), linking]
                                     if (value := _valid_issn(raw))))
    publisher = payload.get('host_organization_name') if re.fullmatch(
        r'(?:https://openalex\.org/)?P\d+', str(payload.get('host_organization'))) else None
    aliases = [dict(role='alias', name=name) for name in payload.get('alternate_titles') or []
               if isinstance(name, str) and name]
    abbreviation = payload.get('abbreviated_title')
    if isinstance(abbreviation, str) and abbreviation:
        aliases.append(dict(role='abbreviation', name=abbreviation))
    source_id = source[1]
    return dict(source_id=source_id, name=title, aliases=aliases, identifiers=identifiers, issn_l=linking,
                publisher=publisher, origin='openalex_live',
                identity_source=dict(provider='OpenAlex', source_id=source_id, snapshot=None))


def _live_candidates(query, client):
    from allfold.providers.openalex import OpenAlexClient, OpenAlexNotFoundError
    identifier = _valid_issn(query)
    with (nullcontext(client) if client is not None else
          OpenAlexClient(api_key=os.environ.get("OPENALEX_API_KEY"))) as provider:
        try:
            payloads = ([provider.get_source_by_issn(identifier)] if identifier else
                        provider.search_sources(query).get("results", []))
        except OpenAlexNotFoundError:
            return []
    return [row for payload in payloads if (row := _live_candidate(payload))
            and (not identifier or identifier in row['identifiers'])]


def search_journals(registry_path: Path, query: str, *, client=None, limit: int | None = 50) -> list[dict]:
    query = query.strip()
    if not query:
        return []
    local = local_candidates(registry_path, query, limit=limit, for_follow=True)
    if local:
        return local
    rows = _live_candidates(query, client)
    identifier = _valid_issn(query)
    for candidate in rows:
        name = follow_name(candidate, query)
        unique = [issn for issn in candidate['identifiers'] if name and (not identifier or issn == identifier)
                  and not local_candidates(registry_path, issn)
                  and not any(other['source_id'] != candidate['source_id'] and issn in other['identifiers']
                              and title_matches(other, name) for other in rows)]
        candidate['follow_options'] = follow_options(name, unique)
    return rows[:limit]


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
    return _live_candidates(identifiers[0] if identifiers else name, client)


def matches_identity(candidate, name, identifiers):
    return bool(identifiers) and set(identifiers).issubset(candidate['identifiers']) and title_matches(candidate, name)


def reliable_range(candidate, identifiers, *, explicit=False):
    # A Source that aggregates three or more ISSNs may span several historical titles.
    return len(candidate['identifiers']) <= 2 or (explicit and len(set(identifiers)) == 1)


def verify_journal(registry_path: Path, journal: JournalConfig, *, client=None) -> JournalConfig:
    validate_exchange_journals((journal,))
    candidates = identity_candidates(registry_path, journal.name, journal.identifiers, client=client)
    matches = [c for c in candidates if matches_identity(c, journal.name, journal.identifiers)]
    if len(matches) != 1 or not reliable_range(matches[0], journal.identifiers, explicit=True):
        raise ConfigurationError(f"Journal {journal.key}: name differs or ISSN/eISSN range is ambiguous or unsupported",
                                 field="journals")
    return journal


def local_journal_metadata(registry_path: Path, journal: JournalConfig) -> dict:
    rows = local_candidates(registry_path, journal.key)
    matches = [row for row in rows if matches_identity(row, journal.name, journal.identifiers)]
    if len(matches) == 1 and reliable_range(matches[0], journal.identifiers):
        return {field: matches[0][field] for field in ('name', 'aliases', 'publisher', 'identity_source')}
    return dict(publisher=None, aliases=[], identity_source=None)
