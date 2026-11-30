"""Isolated Registry data and Settings FormData from the UI JSON projection."""

from contextlib import closing
import sqlite3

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
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("CREATE TABLE IF NOT EXISTS journals (title TEXT, issn TEXT, eissn TEXT, publisher TEXT, source TEXT, status TEXT)")
        with connection:
            connection.execute("DELETE FROM journals")
            connection.executemany("INSERT INTO journals VALUES (?, ?, ?, ?, ?, ?)", rows or [
                ("Biometrics", "0006-341X", None, "Wiley", "SCIE", None),
                ("Annals", "0090-5364", None, "IMS", "SCIE", None),
                ("Annals of Applied Statistics", "1932-6157", None, "IMS", "SCIE", None),
                ("Canonical Source", "1541-0420", None, "Wiley", "Scopus", "Active"),
            ])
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
