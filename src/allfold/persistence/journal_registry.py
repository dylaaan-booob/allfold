"""Read Sources from a fixed, read-only OpenAlex Journal Registry."""
from contextlib import closing
from pathlib import Path
import sqlite3
import stat
import unicodedata

from allfold.config import ConfigurationError, normalize_journal_issn, saveable_journal_name


def normalized_title(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def title_matches(candidate, name):
    return normalized_title(name) in {
        normalized_title(title) for title in (candidate['name'], *(alias['name'] for alias in candidate['aliases']))
    }


def follow_name(candidate, query):
    """A clicked result can use its main title or a verified, explicitly entered alias."""
    if title_matches(candidate, query):
        return query
    if len(candidate['identifiers']) <= 2:
        return candidate['name']
    return None


def follow_options(name, identifiers):
    if not name or not saveable_journal_name(name):
        return []
    return [dict(name=name, identifier=identifier) for identifier in identifiers]


def _matching_keys(connection, query, identifier, limit, prefer_exact):
    if identifier:
        return [key for key, in connection.execute(
            'SELECT journal_id FROM identifiers WHERE issn=? ORDER BY journal_id LIMIT ?',
            (identifier, -1 if limit is None else limit))]
    norm = normalized_title(query)
    keys = [key for key, in connection.execute(
        'SELECT journal_id FROM name_keys WHERE norm=? ORDER BY journal_id LIMIT ?',
        (norm, -1 if limit is None else limit))]
    if (prefer_exact and keys) or (limit is not None and len(keys) >= limit):
        return keys
    # Scope needs every exact match. Substring suggestions only help the user refine a name.
    cap = (50 if prefer_exact else -1) if limit is None else limit + len(keys)
    extra = connection.execute('SELECT DISTINCT journal_id FROM name_keys WHERE instr(norm,?) > 0 LIMIT ?', (norm, cap))
    return list(dict.fromkeys([*keys, *(key for key, in extra)]))[:limit]


def _read_candidate(connection, key, snapshot):
    title, linking, publisher = connection.execute(
        'SELECT j.title,j.issn_l,p.name FROM journals j LEFT JOIN publishers p ON p.id=j.publisher_id WHERE j.id=?',
        (key,)).fetchone()
    if not isinstance(title, str) or not title.strip() or (publisher is not None and not isinstance(publisher, str)):
        raise ValueError('expected a Journal title and text publisher')
    aliases = []
    for role, name in connection.execute('SELECT role,name FROM aliases WHERE journal_id=? ORDER BY role,name', (key,)):
        if role not in ('alias', 'abbreviation') or not isinstance(name, str) or not name.strip():
            raise ValueError('invalid Journal alias')
        aliases.append(dict(role=role, name=name))
    identifiers = [normalize_journal_issn(value) for value, in connection.execute(
        'SELECT issn FROM identifiers WHERE journal_id=? ORDER BY issn', (key,))]
    if linking is not None:
        linking = normalize_journal_issn(linking)
    return dict(source_id=f'S{key}', name=title, aliases=aliases, identifiers=identifiers, issn_l=linking,
                publisher=publisher, origin='registry',
                identity_source=dict(provider='OpenAlex', source_id=f'S{key}', snapshot=snapshot))


def _snapshot_date(connection, path):
    unsupported = 'Unsupported Journal Registry format. Remove the journal_registry setting to use the bundled OpenAlex directory.'
    if (connection.execute('PRAGMA application_id').fetchone()[0] != 0x41464A52
            or connection.execute('PRAGMA user_version').fetchone()[0] != 1):
        raise ConfigurationError(unsupported, field='journal_registry', path=path)
    try:
        # Prepare the required columns before reporting a miss, even when no record was read.
        connection.execute(
            'SELECT j.id,j.title,j.issn_l,j.publisher_id,p.id,p.name,i.issn,i.journal_id,'
            'a.journal_id,a.role,a.name,n.norm,n.journal_id '
            'FROM journals j,publishers p,identifiers i,aliases a,name_keys n LIMIT 0')
        metadata = dict(connection.execute('SELECT key,value FROM metadata'))
    except sqlite3.OperationalError as error:
        raise ConfigurationError(unsupported, field='journal_registry', path=path) from error
    snapshot = metadata.get('snapshot_date')
    if (metadata.get('format') != 'allfold-openalex-journals-v1' or not isinstance(snapshot, str)
            or not snapshot.strip() or metadata.get('license') != 'CC0-1.0'):
        raise ConfigurationError('Invalid OpenAlex Journal Registry metadata. Remove the journal_registry '
                                 'setting to use the bundled directory.', field='journal_registry', path=path)
    return snapshot


def local_candidates(registry_path: Path, query: str, *, limit=None, prefer_exact=False, for_follow=False) -> list[dict]:
    path = registry_path.absolute()
    try:
        identifier = normalize_journal_issn(query)
    except ValueError:
        identifier = None
    try:
        if any(parent.is_symlink() for parent in path.parents) or not stat.S_ISREG(path.lstat().st_mode):
            raise OSError("Registry must be a regular file in a path without symlinks")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as connection:
            snapshot = _snapshot_date(connection, path)
            rows = []
            for key in _matching_keys(connection, query, identifier, limit, prefer_exact):
                try:
                    candidate = _read_candidate(connection, key, snapshot)
                except (AttributeError, TypeError, ValueError) as error:
                    raise ConfigurationError(f'Invalid Journal Registry row for {query} (S{key}): {error}',
                                             field='journal_registry', path=path) from error
                if for_follow:
                    name = follow_name(candidate, query)
                    # The saved name + single ISSN must distinguish this Source after its ID is discarded.
                    unique = [issn for issn in candidate['identifiers'] if name and (not identifier or issn == identifier)
                              and not connection.execute(
                                'SELECT 1 FROM identifiers i JOIN name_keys n ON n.journal_id=i.journal_id '
                                'WHERE i.issn=? AND n.norm=? AND i.journal_id!=? LIMIT 1',
                                (issn, normalized_title(name), key)).fetchone()]
                    candidate['follow_options'] = follow_options(name, unique)
                rows.append(candidate)
            return rows
    except (sqlite3.Error, OSError) as error:
        raise ConfigurationError(f'Journal Registry unavailable: {path}: {error}', field='journal_registry', path=path) from error
