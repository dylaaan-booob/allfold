"""One Library source directory and its Paper associations."""

import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from functools import cached_property
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter

from allfold.pagination import next_offset
from allfold.application import journal_lookup
from allfold.config import CategoryValues, ConfigurationError, ConfiguredSource, JournalConfig, configured_journal_issns
from allfold.persistence.paper_database import PaperDatabaseMissing, PaperStorageError
from allfold.providers.openalex import OpenAlexError
from allfold.source_identity import OpenAlexSource, PreprintPlatform, SerialSource, SourceIdentity


PLATFORM_NAMES = {'arxiv': 'arXiv', 'biorxiv': 'bioRxiv', 'medrxiv': 'medRxiv'}
_SOURCE_IDENTITY = TypeAdapter(SourceIdentity)


@dataclass(frozen=True)
class LibrarySource:
    key: str
    identity: SourceIdentity | None
    name: str
    source_type: str | None
    configured: bool = False
    categories: tuple[str, ...] = ()
    identifiers: tuple[str, ...] = ()
    actual_identifiers: tuple[str, ...] = ()
    journal_key: str | None = None
    paper_count: int = 0
    service_id: str | None = None


def _identity_key(identity):
    if isinstance(identity, PreprintPlatform):
        return 'platform:' + identity.platform
    if isinstance(identity, OpenAlexSource):
        return 'openalex:' + identity.source_id
    return 'issn:' + identity.identifiers[0]


def _journal_source(journal, source_id):
    identity = SerialSource(issn=journal.issn, eissn=journal.eissn, openalex_source_id=source_id)
    return LibrarySource(_identity_key(identity), identity, journal.name, 'journal',
                         configured=True, identifiers=journal.identifiers, journal_key=journal.key,
                         service_id=journal.access_service_id)


def _configured_source(source):
    return LibrarySource(_identity_key(source.identity), source.identity, source.name, source.source_type,
                         configured=True)


def _platform_source(platform, categories):
    identity = PreprintPlatform(platform=platform)
    return LibrarySource(_identity_key(identity), identity, PLATFORM_NAMES[platform], 'preprint',
                         categories=categories.get(platform, ()))


def _configured_sources(saved):
    identities = dict(saved.journal_source_ids)
    return [_journal_source(journal, identities.get(journal.key)) for journal in saved.journals] + [
        _configured_source(source) for source in saved.sources]


def configured_scope(saved, *, offset, limit):
    items = _sort_sources(_configured_sources(saved)) if saved is not None else []
    issns = sorted(configured_journal_issns(saved.journals)) if saved is not None else []
    categories = dict(saved.platform_categories) if saved is not None else {}
    stop = None if limit is None else offset + limit
    return dict(items=items[offset:stop], default_journal_issns=issns,
                platform_categories={platform: categories.get(platform, ()) for platform in PLATFORM_NAMES},
                next_offset=next_offset(len(items) - offset, offset, limit))


def _sort_sources(items):
    return sorted(items, key=lambda row: (row.name.casefold(), row.key))


def _paper_source(facts, categories):
    identity = _SOURCE_IDENTITY.validate_json(facts['identity']) if facts['identity'] is not None else None
    if identity is None and facts['issns']:
        issns = json.loads(facts['issns'])
        if issns:
            identity = SerialSource(other_issns=issns)
    name = facts['name']
    source_type = facts['source_type']
    if isinstance(identity, PreprintPlatform):
        return _platform_source(identity.platform, categories)
    if isinstance(identity, OpenAlexSource):
        return LibrarySource(_identity_key(identity), identity, name or identity.source_id, source_type)
    if isinstance(identity, SerialSource):
        return LibrarySource(_identity_key(identity), identity, name or identity.identifiers[0],
                             source_type, identifiers=identity.identifiers)
    if name:
        return LibrarySource('unverified:' + facts['paper_id'], None, name, source_type)
    return None


def _configured_journals(identifiers, journals_by_issn):
    return {journals_by_issn[issn] for issn in identifiers if issn in journals_by_issn}


def _group_papers(facts, categories, journals_by_issn, journal_ids):
    groups = defaultdict(list)
    serial_only = []
    direct_sources = defaultdict(set)
    parents = {}

    def root(issn):
        while issn in parents:
            parent = parents[issn]
            if parent in parents:
                parents[issn] = parents[parent]
            issn = parent
        return issn

    for fact in facts:
        source = _paper_source(fact, categories)
        if source is None:
            continue
        entry = source, fact['paper_id']
        if not isinstance(source.identity, SerialSource):
            groups[source.key].append(entry)
            continue
        if source_id := getattr(source.identity, 'openalex_source_id', None):
            key = 'openalex:' + source_id
            for issn in source.identifiers:
                direct_sources[issn].add(key)
            groups[key].append(entry)
        else:
            first, *others = source.identifiers
            for issn in others:
                ancestor, related = root(issn), root(first)
                if ancestor != related:
                    parents[ancestor] = related
            serial_only.append(entry)

    by_serial_root = defaultdict(list)
    for entry in serial_only:
        by_serial_root[root(entry[0].identifiers[0])].append(entry)
    for group in by_serial_root.values():
        numbers = {issn for source, _ in group for issn in source.identifiers}
        matches = set()
        for issn in numbers:
            observed = direct_sources.get(issn, ())
            bound = journal_ids.get(journals_by_issn.get(issn))
            # A verified assignment constrains evidence for its own ISSN.
            if bound is None:
                matches.update(observed)
            elif bound in observed:
                matches.add(bound)
        configured = _configured_journals(numbers, journals_by_issn)
        identities = {journal_ids.get(journal) for journal in configured}
        verified = identities - {None}
        qualified = matches == identities or (len(configured) < 2 and not verified)
        if len(matches) == 1 and qualified:
            key, = matches
        else:
            linking = {source.identity.issn_l for source, _ in group if source.identity.issn_l}
            conflicting = bool(verified) and not matches.issubset(verified)
            prefix = 'serial:' if len(configured) > 1 or conflicting else 'issn:'
            key = prefix + min(linking or numbers)
        groups[key].extend(group)
    return groups


def _split_verified_carriers(group, key, journals, journals_by_issn):
    """Preserve unambiguous carrier ownership in existing configurations of one Source."""
    carriers = defaultdict(list)
    for row, paper_id in group:
        actual = journals.intersection(_configured_journals(row.identifiers, journals_by_issn))
        carrier = next(iter(actual)) if len(actual) == 1 else key
        carriers[carrier].append((row, paper_id))
    return carriers


@dataclass(frozen=True)
class RepositorySources:
    sources: dict[str, LibrarySource]
    papers: dict[str, list[str]]
    paper_keys: dict[str, str]

    def source_for_paper(self, paper_id):
        return self.sources.get(self.paper_keys.get(str(paper_id)))

    @cached_property
    def association_revision(self):
        identities = {key: self.sources[key].name for key in self.papers}
        payload = json.dumps((self.paper_keys, identities), sort_keys=True)
        return hashlib.sha256(payload.encode()).hexdigest()

    @classmethod
    def read(cls, saved, facts=()):
        categories = dict(saved.platform_categories)
        sources = {row.key: row for row in _configured_sources(saved)}
        for platform in PLATFORM_NAMES:
            row = _platform_source(platform, categories)
            sources[row.key] = row
        papers = defaultdict(list)
        paper_keys = {}
        journals_by_issn = {issn: row.key for row in sources.values() for issn in row.identifiers}
        journal_ids = {'issn:' + issn: 'openalex:' + source_id for issn, source_id in saved.journal_source_ids}
        journals_by_source_id = defaultdict(set)
        for key, source_id in journal_ids.items():
            journals_by_source_id[source_id].add(key)

        groups = []
        explicit_matches = Counter()
        for key, group in _group_papers(facts, categories, journals_by_issn, journal_ids).items():
            verified = journals_by_source_id.get(key, ())
            carriers = (_split_verified_carriers(group, key, verified, journals_by_issn)
                        if len(verified) > 1 and key not in sources else {key: group})
            for carrier, entries in carriers.items():
                identifiers = tuple(sorted({issn for row, _ in entries for issn in row.identifiers}))
                configured = _configured_journals(identifiers, journals_by_issn)
                if carrier != key:
                    configured = {carrier}
                elif key.startswith('openalex:'):
                    configured.difference_update(journal_ids)
                    explicit_matches.update(configured)
                    configured.update(verified)
                groups.append((carrier, entries, identifiers, configured))
        ambiguous_journals = {key for key, count in explicit_matches.items() if count > 1}

        for key, group, identifiers, configured in groups:
            # A Paper belongs to exactly one Source. Explicit Source IDs cannot
            # merge across reused ISSNs or be copied into two configured rows.
            if key.startswith('serial:') or key in sources:
                target = key
            else:
                matches = configured - ambiguous_journals if key.startswith('openalex:') else configured
                target = next(iter(matches)) if len(matches) == 1 else key
            representative = next((row for row, _ in group if isinstance(row.identity, SerialSource)), group[0][0])
            identity = representative.identity
            if isinstance(identity, SerialSource):
                source_id = key.removeprefix('openalex:') if key.startswith('openalex:') else identity.openalex_source_id
                identity = identity.model_copy(update={'other_issns': identifiers, 'openalex_source_id': source_id})
            row = sources.get(target) or replace(representative, key=target, identity=identity, identifiers=identifiers)
            paper_ids = [paper_id for _, paper_id in group]
            papers[target].extend(paper_ids)
            paper_keys.update((paper_id, target) for paper_id in paper_ids)
            sources[target] = replace(row, paper_count=len(papers[target]),
                actual_identifiers=tuple(sorted(set(row.actual_identifiers).union(identifiers))))
        return cls(sources, dict(papers), paper_keys)


def read_library_sources(host, *, include_repository=True):
    with host.settings_lock:
        configuration, epoch = host.capture_paper_configuration()
        if configuration is None:
            raise ConfigurationError('Library configuration has not been accepted.')
        issue = repository_id = None
        if include_repository:
            try:
                with host.research_repository(read_only=True) as repository:
                    projection = RepositorySources.read(configuration.browser, repository.library_source_facts())
                    repository_id = repository.repository_id
            except PaperDatabaseMissing as error:
                if configuration.workspace_database is not None or host.has_observed_database(configuration, epoch):
                    issue = str(error)
            except (PaperStorageError, OSError, ValueError) as error:
                issue = str(error)
        if repository_id is None:
            projection = RepositorySources.read(configuration.browser)
        return configuration, projection, repository_id, issue


def search_library_sources(configuration, query, local_sources):
    folded = query.strip().casefold()
    if not folded:
        return [], None
    saved = configuration.browser
    categories = dict(saved.platform_categories)
    builtin = [_platform_source(key, categories) for key, name in PLATFORM_NAMES.items()
               if folded in name.casefold()]
    local = {row.key: row for row in local_sources.values()
             if folded in row.name.casefold() or folded in row.key.casefold()
             or folded in {number.casefold() for number in (*row.identifiers, *row.actual_identifiers)}}
    if folded in PLATFORM_NAMES:
        return [_candidate(local.get(row.key, row)) for row in builtin], None

    results = {row.key: _candidate(row) for row in builtin}
    results.update((key, _candidate(row)) for key, row in local.items())
    try:
        registry = journal_lookup.search_sources(configuration.config.journal_registry, query)
    except (ConfigurationError, OpenAlexError, OSError) as error:
        if results:
            return list(results.values()), str(error)
        raise
    serials = [source for source in local_sources.values() if isinstance(source.identity, SerialSource)]
    for item in registry:
        identity = OpenAlexSource(source_id=item['source_id'])
        key = _identity_key(identity)
        row = local_sources.get(key) or LibrarySource(
            key, identity, item['name'], item['type'], identifiers=tuple(item['identifiers']))
        if item['type'] == 'journal' and item['identifiers'] and not row.configured:
            # A Registry candidate can expose several identifiers. Saved Journal
            # rows and retrieval ranges keep the explicit number(s) they own.
            options = tuple(item.get('add_options', ()))
            verified = [source for source in serials if source.configured
                        and source.identity.openalex_source_id == identity.source_id]
            matching = verified or [source for source in serials
                        if source.identity.openalex_source_id == identity.source_id
                        or (source.identity.openalex_source_id is None
                            and journal_lookup.uniquely_identifies(item, source.name, source.identifiers, registry))]
            if len(matching) == 1:
                row = matching[0]
            results[row.key] = _candidate(row, options=() if verified else options, registry=item)
        else:
            results[key] = _candidate(row, registry=item)
    return list(results.values()), None


def _candidate(row, *, options=(), registry=None):
    result = dict(vars(row), add_options=options)
    if registry:
        result.update(source_id=registry['source_id'], aliases=registry['aliases'],
                      publisher=registry['publisher'], identity_source=registry['identity_source'],
                      registry_type=registry['type'], origin=registry['origin'])
    return result


class SourceChange(BaseModel):
    model_config = ConfigDict(extra='forbid')

    csrf_token: str | None = None
    base_revision: str
    source_key: Annotated[str, StringConstraints(min_length=1, max_length=1024)]
    action: Literal['add', 'remove', 'categories']
    categories: CategoryValues | None = None
    journal_name: str | None = None
    journal_issn: str | None = None


def change_source(state, change, registry_path, projection):
    key = change.source_key
    kind, sep, value = key.partition(':')
    if not sep or not value:
        raise ValueError('Invalid Source key')
    row = projection.sources.get(key)
    if change.action == 'categories':
        if kind != 'platform' or change.categories is None:
            raise ConfigurationError('Category is available for built-in preprint platforms')
        platform = PreprintPlatform(platform=value).platform
        categories = dict(state.platform_categories)
        categories[platform] = change.categories
        return replace(state, platform_categories=tuple(categories.items())), key
    if change.categories is not None:
        raise ConfigurationError('Save platform Category separately from Source configuration')
    if change.action == 'remove':
        if row is None or not row.configured:
            raise ConfigurationError('Configured Source is unavailable')
        if row.journal_key is not None:
            return replace(state, journals=tuple(journal for journal in state.journals if journal.key != row.journal_key)), key
        return replace(state, sources=tuple(source for source in state.sources if source.identity != row.identity)), key
    if row is not None and row.configured:
        return state, key

    if kind == 'issn':
        journal = JournalConfig(name=change.journal_name or (row.name if row else ''),
                                issn=change.journal_issn or value)
        if journal.key != value and (row is None or journal.key not in row.identifiers):
            raise ConfigurationError('The ISSN does not identify the selected Source')
        return _add_journal(state, registry_path, projection, journal)
    if kind != 'openalex':
        raise ConfigurationError('Source has no verified identity for configuration')

    identity = OpenAlexSource(source_id=value)
    candidate = None
    if row is None or change.journal_issn is not None:
        candidate = next((source for source in journal_lookup.search_sources(registry_path, identity.source_id)
                          if source['source_id'] == identity.source_id), None)
    source_type = candidate['type'] if candidate else row.source_type if row else None
    identifiers = candidate['identifiers'] if candidate else ()
    if source_type == 'journal' and (identifiers or row and row.actual_identifiers):
        if not change.journal_issn:
            raise ConfigurationError('Choose an explicit ISSN to add this Journal')
        journal = JournalConfig(name=change.journal_name or '', issn=change.journal_issn)
        if candidate is None or not journal_lookup.matches_identity(candidate, journal.name, journal.identifiers):
            raise ConfigurationError('The name and ISSN do not identify this Registry Journal')
        return _add_journal(state, registry_path, projection, journal, source_id=identity.source_id)
    if change.journal_issn or change.journal_name:
        raise ConfigurationError('ISSN selection is only available for verified Journals')
    if candidate is None and row is None:
        raise ConfigurationError('Registry Source is unavailable')
    source = ConfiguredSource(identity=identity, name=candidate['name'] if candidate else row.name,
                              source_type=source_type)
    return replace(state, sources=(*state.sources, source)), key


def _add_journal(state, registry_path, projection, journal, *, source_id=None):
    existing = next((row for row in state.journals if journal.key in row.identifiers), None)
    if existing is not None:
        existing_key = 'issn:' + existing.key
        existing_id = projection.sources[existing_key].identity.openalex_source_id
        if source_id is None or existing_id is not None:
            if source_id is not None and existing_id != source_id:
                raise ConfigurationError('This ISSN belongs to a different saved Source.')
            return state, existing_key
    candidate = journal_lookup.verified_journal_candidate(registry_path, journal)
    if source_id is not None and candidate['source_id'] != source_id:
        raise ConfigurationError('The verified Journal differs from the selected Source.')
    matches = [saved for saved in state.journals if journal_lookup.matches_saved_journal(registry_path, candidate, saved,
                source_id=projection.sources['issn:' + saved.key].identity.openalex_source_id)]
    if existing is not None and existing not in matches:
        raise ConfigurationError('This ISSN belongs to a different saved Source.')
    direct_key = 'openalex:' + candidate['source_id']
    direct = direct_key in projection.sources and projection.sources[direct_key].configured
    if len(matches) + direct > 1:
        raise ConfigurationError('Multiple saved Sources match this Journal. Review the existing Source configurations.')
    if direct:
        return state, direct_key
    if matches:
        saved, = matches
        key = 'issn:' + saved.key
        if projection.sources[key].identity.openalex_source_id is None:
            verified = journal_lookup.retain_live_journal_identity(saved, candidate)
            state = replace(state, journals=tuple(verified if row.key == saved.key else row for row in state.journals))
        return state, key
    journal = journal_lookup.retain_live_journal_identity(journal, candidate)
    return replace(state, journals=(*state.journals, journal)), 'issn:' + journal.key
