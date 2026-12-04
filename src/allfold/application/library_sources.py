"""Configuration-local follows and the sources actually present in a Repository."""

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, model_validator

from allfold.application import journal_lookup
from allfold.config import ConfigurationError, JournalConfig, SourcePreference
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
    followed: bool = False
    categories: tuple[str, ...] = ()
    identifiers: tuple[str, ...] = ()
    actual_identifiers: tuple[str, ...] = ()
    journal_key: str | None = None
    paper_count: int = 0


def _identity_key(identity):
    if isinstance(identity, PreprintPlatform):
        return 'platform:' + identity.platform
    if isinstance(identity, OpenAlexSource):
        return 'openalex:' + identity.source_id
    return 'issn:' + identity.identifiers[0]


def _journal_source(journal, *, followed):
    identity = SerialSource(issn=journal.issn, eissn=journal.eissn)
    return LibrarySource(_identity_key(identity), identity, journal.name, 'journal',
                         followed=followed, identifiers=journal.identifiers, journal_key=journal.key)


def _preferred_source(preference):
    identity = preference.identity
    name = PLATFORM_NAMES[identity.platform] if isinstance(identity, PreprintPlatform) else preference.name
    return LibrarySource(_identity_key(identity), identity, name, preference.source_type, preference.followed,
                         categories=preference.categories)


def _platform_source(platform, preferences):
    identity = PreprintPlatform(platform=platform)
    return _preferred_source(preferences.get(identity) or SourcePreference(
        identity=identity, name=PLATFORM_NAMES[platform], source_type='preprint', followed=False))


def _followed_sources(saved):
    items = [_journal_source(journal, followed=True) for journal in saved.journals]
    items.extend(_preferred_source(preference) for preference in saved.source_preferences if preference.followed)
    return items


def followed_scope(saved, *, offset, limit):
    items = _sort_sources(_followed_sources(saved)) if saved is not None else []
    issns = sorted({issn for journal in saved.journals for issn in journal.identifiers}) if saved is not None else []
    return dict(items=items[offset:offset + limit], followed_journal_issns=issns,
                next_offset=offset + limit if len(items) > offset + limit else None)


def _sort_sources(items):
    return sorted(items, key=lambda row: (row.name.casefold(), row.key))


def _paper_source(facts, preferences):
    identity = _SOURCE_IDENTITY.validate_json(facts['identity']) if facts['identity'] is not None else None
    if identity is None and facts['issns']:
        issns = json.loads(facts['issns'])
        if issns:
            identity = SerialSource(other_issns=issns)
    name = facts['name']
    source_type = facts['source_type']
    if isinstance(identity, PreprintPlatform):
        return _platform_source(identity.platform, preferences)
    if isinstance(identity, OpenAlexSource):
        return LibrarySource(_identity_key(identity), identity, name or identity.source_id, source_type)
    if isinstance(identity, SerialSource):
        return LibrarySource(_identity_key(identity), identity, name or identity.identifiers[0],
                             source_type, identifiers=identity.identifiers)
    if name:
        return LibrarySource('unverified:' + facts['paper_id'], None, name, source_type)
    return None


def _group_papers(facts, preferences):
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
        source = _paper_source(fact, preferences)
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
        matches = {key for issn in numbers for key in direct_sources.get(issn, ())}
        # A reused ISSN cannot merge two independently identified OpenAlex Sources.
        if len(matches) == 1:
            key, = matches
        else:
            linking = {source.identity.issn_l for source, _ in group if source.identity.issn_l}
            key = 'issn:' + min(linking or numbers)
        groups[key].extend(group)
    return groups


@dataclass
class RepositorySources:
    sources: dict[str, LibrarySource]
    papers: dict[str, list[str]]

    @classmethod
    def read(cls, saved, facts=()):
        sources = {row.key: row for row in _followed_sources(saved)}
        papers = defaultdict(list)
        preferences = {row.identity: row for row in saved.source_preferences}
        journals_by_issn = {issn: row.key for row in sources.values() for issn in row.identifiers}
        retained = {row.key: row for row in (_journal_source(journal, followed=False)
                                            for journal in saved.unfollowed_journals)}
        retained_by_issn = {issn: row.key for row in retained.values() for issn in row.identifiers}

        groups = []
        explicit_matches = Counter()
        for key, group in _group_papers(facts, preferences).items():
            identifiers = tuple(sorted({issn for row, _ in group for issn in row.identifiers}))
            configured = {journals_by_issn[issn] for issn in identifiers if issn in journals_by_issn}
            if key.startswith('openalex:'):
                explicit_matches.update(configured)
            groups.append((key, group, identifiers, configured))
        ambiguous_journals = {key for key, count in explicit_matches.items() if count > 1}

        for key, group, identifiers, configured in groups:
            actual, _ = group[0]
            if key in sources:
                configured.add(key)
            archived = {retained_by_issn[issn] for issn in identifiers if issn in retained_by_issn}
            archived_row = retained[next(iter(archived))] if len(archived) == 1 else None
            if key.startswith('issn:') and archived_row is not None:
                targets = configured or {archived_row.key}
            elif key.startswith('openalex:') and configured & ambiguous_journals:
                targets = (configured - ambiguous_journals) | {key}
            else:
                targets = configured or {key}
            representative = next((row for row, _ in group if isinstance(row.identity, SerialSource)), actual)
            identity = representative.identity
            if isinstance(identity, SerialSource):
                identity = identity.model_copy(update={'other_issns': identifiers})
            paper_ids = [paper_id for _, paper_id in group]
            if key not in targets:
                papers[key].extend(paper_ids)
            for target in targets:
                row = sources.get(target) or retained.get(target) or replace(
                    actual, key=target, identity=identity, identifiers=identifiers,
                    journal_key=archived_row.journal_key if archived_row else None)
                papers[target].extend(paper_ids)
                sources[target] = replace(row, paper_count=len(papers[target]),
                    actual_identifiers=tuple(sorted(set(row.actual_identifiers).union(identifiers))))
        return cls(sources, papers)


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
    preferences = {row.identity: row for row in saved.source_preferences}
    builtin = [_platform_source(key, preferences) for key, name in PLATFORM_NAMES.items()
               if folded in name.casefold()]
    local = {row.key: row for row in local_sources.values()
             if folded in row.name.casefold() or folded in row.key.casefold()
             or folded in {number.casefold() for number in row.identifiers}}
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
    for item in registry:
        identity = OpenAlexSource(source_id=item['source_id'])
        key = _identity_key(identity)
        row = local_sources.get(key) or LibrarySource(
            key, identity, item['name'], item['type'], identifiers=tuple(item['identifiers']))
        if item['type'] == 'journal' and item['identifiers']:
            # A Registry candidate can expose several identifiers. Saved Journal
            # rows and retrieval ranges keep the explicit number(s) they own.
            options = tuple(item.get('follow_options', ()))
            matching = [source for source in local_sources.values() if isinstance(source.identity, SerialSource)
                        and (getattr(source.identity, 'openalex_source_id', None) == identity.source_id
                             or journal_lookup.uniquely_identifies(item, source.name, source.identifiers, registry))]
            if len(matching) == 1:
                row = matching[0]
            results[row.key] = _candidate(row, options=options, registry=item)
        else:
            results[key] = _candidate(row, registry=item)
    return list(results.values()), None


def _candidate(row, *, options=(), registry=None):
    result = dict(vars(row), follow_options=options)
    if registry:
        result.update(source_id=registry['source_id'], aliases=registry['aliases'],
                      publisher=registry['publisher'], identity_source=registry['identity_source'],
                      registry_type=registry['type'])
    return result


class SourceChange(BaseModel):
    model_config = ConfigDict(extra='forbid')

    csrf_token: str | None = None
    base_revision: str
    source_key: Annotated[str, StringConstraints(min_length=1, max_length=1024)]
    followed: bool | None = None
    categories: tuple[str, ...] | None = Field(default=None, max_length=100)
    journal_name: str | None = None
    journal_issn: str | None = None

    @model_validator(mode='after')
    def validate_change(self):
        if self.followed is None and self.categories is None:
            raise ValueError('Supply Follow/Unfollow or Category')
        return self


def change_source(state, change, registry_path, projection):
    kind, sep, value = change.source_key.partition(':')
    if not sep or not value:
        raise ValueError('Invalid Source key')
    if kind == 'issn':
        return _change_journal(state, change, registry_path, value)
    if kind == 'openalex' and change.journal_issn is not None:
        if not change.followed:
            raise ConfigurationError('Use the saved Journal Source to Unfollow')
        identity = OpenAlexSource(source_id=value)
        sources = journal_lookup.search_sources(registry_path, identity.source_id)
        candidate = next((row for row in sources if row['source_id'] == identity.source_id), None)
        choice = JournalConfig(name=change.journal_name or '', issn=change.journal_issn)
        if (candidate is None or candidate['type'] != 'journal' or
                not journal_lookup.matches_identity(candidate, choice.name, choice.identifiers)):
            raise ConfigurationError('The specified name and ISSN do not identify this Registry Journal')
        return _change_journal(state, change, registry_path, None)

    if kind == 'platform':
        identity = PreprintPlatform(platform=value)
        preference = SourcePreference(identity=identity, name=PLATFORM_NAMES[value],
                                      source_type='preprint', followed=False)
    elif kind == 'openalex':
        identity = OpenAlexSource(source_id=value)
        previous = next((row for row in state.source_preferences if row.identity == identity), None)
        known = projection.sources.get(_identity_key(identity))
        if (change.followed and known and known.source_type == 'journal'
                and (known.identifiers or known.actual_identifiers)):
            raise ConfigurationError('Choose an explicit ISSN to follow this Journal')
        if previous or known:
            record = previous or known
            preference = SourcePreference(identity=identity, name=record.name, source_type=record.source_type,
                                          followed=bool(previous and previous.followed))
        else:
            result = journal_lookup.search_sources(registry_path, identity.source_id)
            candidate = next((row for row in result if row['source_id'] == identity.source_id), None)
            if candidate is None:
                raise ConfigurationError('Registry Source is unavailable')
            if candidate['type'] == 'journal' and candidate['identifiers']:
                raise ConfigurationError('Choose an explicit ISSN to follow this Journal')
            preference = SourcePreference(identity=identity, name=candidate['name'],
                                          source_type=candidate['type'], followed=False)
    else:
        raise ConfigurationError('Source has no verified follow identity')

    previous = next((row for row in state.source_preferences if row.identity == identity), preference)
    edited = SourcePreference(identity=identity, name=previous.name, source_type=previous.source_type,
        followed=previous.followed if change.followed is None else change.followed,
        categories=previous.categories if change.categories is None else change.categories)
    entries = [row for row in state.source_preferences if row.identity != identity]
    if edited.followed or edited.categories:
        entries.append(edited)
    return replace(state, source_preferences=tuple(entries)), _identity_key(identity)


def restore_journal_configuration(journal, state):
    return journal.model_copy(update={
        'group': journal.group if journal.group in state.groups else None,
        'labels': tuple(label for label in journal.labels if label in state.custom_labels),
        'access_service_id': (journal.access_service_id if any(
            service.id == journal.access_service_id for service in state.access_services) else None),
    })


def _change_journal(state, change, registry_path, key):
    if change.categories is not None:
        raise ConfigurationError('Category is available for built-in preprint platforms')
    active = next((row for row in state.journals if row.key == key), None)
    if not change.followed:
        return replace(state, journals=tuple(row for row in state.journals if row.key != key)), change.source_key
    if active is not None:
        return state, 'issn:' + active.key
    retained = next((row for row in state.unfollowed_journals
                     if row.key == key or change.journal_issn in row.identifiers), None)
    if retained is not None:
        journal = restore_journal_configuration(retained, state)
    else:
        journal = JournalConfig(name=change.journal_name or '', issn=change.journal_issn or key)
        journal = journal_lookup.verify_journal(registry_path, journal)
    return replace(state, journals=(*state.journals, journal)), 'issn:' + journal.key
