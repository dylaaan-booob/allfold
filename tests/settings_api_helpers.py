"""Isolated Registry data and Settings FormData from the UI JSON projection."""

from contextlib import closing
from pathlib import Path
import sqlite3
import unicodedata

from allfold.config import LibraryState, WORKFLOW_CONCURRENCY_FIELDS
from allfold.persistence.user_state import compare_write_user_state, read_user_state


REGISTRY_FIXTURE = "resources/journal-registry.sqlite"


def seed_library(config, *journals, groups=(), custom_labels=(), access_services=()):
    saved = read_user_state(config, allow_missing=True)
    return compare_write_user_state(config,
        LibraryState(journals, groups, custom_labels, access_services), saved.revision)


def registry(root, rows=None):
    path = root / REGISTRY_FIXTURE
    path.parent.mkdir(exist_ok=True)
    if rows is None:
        rows = [
            ('Biometrics', ('0006-341X',), 'Wiley', ()),
            ('Annals', ('0090-5364',), 'IMS', ()),
            ('Annals of Applied Statistics', ('1932-6157',), 'IMS', ()),
            ('Canonical Source', ('1541-0420',), 'Wiley', ()),
        ]
    path.unlink(missing_ok=True)
    schema = Path(__file__).resolve().parents[1] / 'src/allfold/persistence/open_registry_schema.sql'
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.executescript(schema.read_text())
        connection.executemany('INSERT INTO metadata VALUES (?,?)', [
            ('format', 'allfold-openalex-journals-v1'), ('snapshot_date', '2026-10-14'), ('license', 'CC0-1.0')])
        for key, (title, identifiers, publisher, aliases) in enumerate(rows, start=1):
            if publisher is not None:
                connection.execute('INSERT INTO publishers VALUES (?,?)', (key, publisher))
            connection.execute('INSERT INTO journals VALUES (?,?,?,?)',
                               (key, title, identifiers[0] if identifiers else None, key if publisher is not None else None))
            connection.executemany('INSERT INTO identifiers VALUES (?,?)', [(v, key) for v in identifiers])
            connection.executemany("INSERT INTO aliases VALUES (?,'alias',?)", [(key, v) for v in aliases])
            for value in (title, *aliases):
                if isinstance(value, str):
                    norm = ' '.join(unicodedata.normalize('NFKC', value).casefold().split())
                    connection.execute('INSERT OR IGNORE INTO name_keys VALUES (?,?)', (norm, key))
    return path


def form(state):
    import json
    v = state["values"]
    library = v["library"]
    data = {key: v[key] for key in (
        "name", "keyword_expression", "openalex_key_revision", "crossref_mailto", "from_month", "to_month", "output_dir", "log_level",
        "monitor_revision_exists", "monitor_revision_digest", "library_revision_exists",
        "library_revision_digest", *WORKFLOW_CONCURRENCY_FIELDS,
        "institution_name", "institution_idp_entity_id",
    )}
    data.update({f"provider_alias_{key}": value for key, value in v["provider_aliases"].items()})
    data.update(csrf_token=state["csrf_token"], settings_group=library["groups"], settings_custom_label=library["custom_labels"], provider_order=v["provider_order"], enabled_providers=v["enabled_providers"])
    data["institution_use_shibboleth"] = "1" if v["institution_use_shibboleth"] else ""
    for source, mapping in (
        ("journals", {"journal_name": "name", "journal_issn": "issn", "journal_eissn": "eissn", "journal_group": "group", "journal_labels": "labels",
                      "journal_access_service_id": "access_service_id"}),
        ("access_services", {"service_id": "id", "service_name": "name",
                             "service_access_url": "access_url", "service_access_method": "access_method"}),
    ):
        for target, field in mapping.items():
            data[target] = [row[field] for row in library[source]]
    return data
