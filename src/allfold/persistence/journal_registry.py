"""Read Sources from a fixed, read-only OpenAlex Registry."""
from contextlib import closing
from pathlib import Path
import sqlite3
import stat
import unicodedata

from allfold.config import ConfigurationError, normalize_journal_issn, saveable_journal_name
from allfold.identifiers import normalize_openalex_source_id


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


def _matching_keys(connection, query, identifier, limit, prefer_exact, journals_only):
    maximum = -1 if limit is None else limit
    if not journals_only and (source_id := normalize_openalex_source_id(query)):
        return [key for key, in connection.execute(
            'SELECT id FROM sources WHERE id=? LIMIT ?', (source_id[1:], maximum))]
    restrict = " AND EXISTS(SELECT 1 FROM sources s WHERE s.id=c.source_id AND s.type='journal')" if journals_only else ""
    if identifier:
        return [key for key, in connection.execute(
            f'SELECT source_id FROM identifiers c WHERE issn=?{restrict} ORDER BY source_id LIMIT ?',
            (identifier, maximum))]
    norm = normalized_title(query)
    keys = [key for key, in connection.execute(
        f'SELECT source_id FROM name_keys c WHERE norm=?{restrict} ORDER BY source_id LIMIT ?',
        (norm, maximum))]
    if (prefer_exact and keys) or (limit is not None and len(keys) >= limit):
        return keys
    # Scope needs every exact match. Substring suggestions only help the user refine a name.
    cap = (50 if prefer_exact else -1) if limit is None else limit + len(keys)
    extra = connection.execute(
        f'SELECT DISTINCT source_id FROM name_keys c WHERE instr(norm,?) > 0{restrict} LIMIT ?', (norm, cap))
    return list(dict.fromkeys([*keys, *(key for key, in extra)]))[:limit]


def _read_candidate(connection, key, snapshot):
    title, linking, publisher, kind = connection.execute(
        'SELECT s.title,s.issn_l,p.name,s.type FROM sources s LEFT JOIN publishers p ON p.id=s.publisher_id WHERE s.id=?',
        (key,)).fetchone()
    if (not isinstance(title, str) or not title.strip() or not isinstance(kind, str) or not kind.strip()
            or (publisher is not None and not isinstance(publisher, str))):
        raise ValueError('expected a Source title and type and a text publisher')
    aliases = []
    for role, name in connection.execute('SELECT role,name FROM aliases WHERE source_id=? ORDER BY role,name', (key,)):
        if role not in ('alias', 'abbreviation') or not isinstance(name, str) or not name.strip():
            raise ValueError('invalid Source alias')
        aliases.append(dict(role=role, name=name))
    identifiers = [normalize_journal_issn(value) for value, in connection.execute(
        'SELECT issn FROM identifiers WHERE source_id=? ORDER BY issn', (key,))]
    if linking is not None:
        linking = normalize_journal_issn(linking)
    return dict(source_id=f'S{key}', type=kind, name=title, aliases=aliases, identifiers=identifiers, issn_l=linking,
                publisher=publisher, origin='registry',
                identity_source=dict(provider='OpenAlex', source_id=f'S{key}', snapshot=snapshot))


def _snapshot_date(connection, path):
    unsupported = 'Unsupported Journal Registry format. Remove the journal_registry setting to use the bundled OpenAlex directory.'
    version = connection.execute('PRAGMA user_version').fetchone()[0]
    formats = {1: 'allfold-openalex-journals-v1', 2: 'allfold-openalex-sources-v2'}
    if (connection.execute('PRAGMA application_id').fetchone()[0] != 0x41464A52
            or version not in formats):
        raise ConfigurationError(unsupported, field='journal_registry', path=path)
    try:
        if version == 1:
            # Retain custom journal-only registries without modifying the file.
            connection.executescript("""
                CREATE TEMP VIEW sources AS
                    SELECT id,title,issn_l,publisher_id,'journal' AS type FROM main.journals;
                CREATE TEMP VIEW identifiers AS SELECT issn,journal_id AS source_id FROM main.identifiers;
                CREATE TEMP VIEW aliases AS SELECT journal_id AS source_id,role,name FROM main.aliases;
                CREATE TEMP VIEW name_keys AS SELECT norm,journal_id AS source_id FROM main.name_keys;
            """)
        # Prepare the required columns before reporting a miss, even when no record was read.
        connection.execute(
            'SELECT s.id,s.title,s.issn_l,s.publisher_id,s.type,p.id,p.name,i.issn,i.source_id,'
            'a.source_id,a.role,a.name,n.norm,n.source_id '
            'FROM sources s,publishers p,identifiers i,aliases a,name_keys n LIMIT 0')
        metadata = dict(connection.execute('SELECT key,value FROM metadata'))
    except sqlite3.OperationalError as error:
        raise ConfigurationError(unsupported, field='journal_registry', path=path) from error
    snapshot = metadata.get('snapshot_date')
    if (metadata.get('format') != formats[version] or not isinstance(snapshot, str)
            or not snapshot.strip() or metadata.get('license') != 'CC0-1.0'):
        raise ConfigurationError('Invalid OpenAlex Journal Registry metadata. Remove the journal_registry '
                                 'setting to use the bundled directory.', field='journal_registry', path=path)
    return snapshot


def local_source_candidates(registry_path: Path, query: str, *, limit=None, prefer_exact=False,
                            for_follow=False, journals_only=False) -> list[dict]:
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
            for key in _matching_keys(connection, query, identifier, limit, prefer_exact, journals_only):
                try:
                    candidate = _read_candidate(connection, key, snapshot)
                except (AttributeError, TypeError, ValueError) as error:
                    raise ConfigurationError(f'Invalid Journal Registry row for {query} (S{key}): {error}',
                                             field='journal_registry', path=path) from error
                if for_follow and candidate['type'] == 'journal':
                    name = follow_name(candidate, query)
                    # The saved name + single ISSN must distinguish this Source after its ID is discarded.
                    unique = [issn for issn in candidate['identifiers'] if name and (not identifier or issn == identifier)
                              and not connection.execute(
                                'SELECT 1 FROM identifiers i JOIN name_keys n USING(source_id) '
                                'JOIN sources s ON s.id=i.source_id '
                                "WHERE i.issn=? AND n.norm=? AND i.source_id!=? AND s.type='journal' LIMIT 1",
                                (issn, normalized_title(name), key)).fetchone()]
                    candidate['follow_options'] = follow_options(name, unique)
                rows.append(candidate)
            return rows
    except (sqlite3.Error, OSError) as error:
        raise ConfigurationError(f'Journal Registry unavailable: {path}: {error}', field='journal_registry', path=path) from error


def local_candidates(registry_path: Path, query: str, *, limit=None, prefer_exact=False, for_follow=False) -> list[dict]:
    return local_source_candidates(registry_path, query, limit=limit, prefer_exact=prefer_exact,
                                   for_follow=for_follow, journals_only=True)
