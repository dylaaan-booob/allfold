"""Narrow SQLite projections for foreground Run qualification."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from itertools import batched, chain
from sqlite3 import Connection, Row
from uuid import UUID

from allfold.persistence.paper_database import PaperDatabaseCorrupt
from allfold.persistence.paper_models import WriteToken


_IdentityKey = tuple[str, str]
_FIELDS = """p.paper_id, p.excluded, p.metadata_generation, p.operation_generation,
             p.body_generation, m.abstract_generation"""


@dataclass(frozen=True)
class RunQualification:
    token: WriteToken
    excluded: bool

    @property
    def id(self) -> UUID:
        return self.token.paper_id

    @property
    def has_metadata(self) -> bool:
        return self.token.abstract_generation is not None


@dataclass(frozen=True)
class RunIdentityIndex:
    by_identifier: dict[_IdentityKey, RunQualification]
    identities_by_owner: dict[UUID, frozenset[_IdentityKey]]

    def owners(self, keys) -> set[UUID]:
        return {self.by_identifier[key].id for key in keys if key in self.by_identifier}

    def has_doi_free_owner(self, keys) -> bool:
        return any(not any(namespace == 'doi' for namespace, _ in self.identities_by_owner[owner])
                   for owner in self.owners(keys))

    def target(self, keys, initial_papers: dict[UUID, RunQualification]) -> bool:
        owners = self.owners(keys)
        if not owners:
            return True
        if len(owners) > 1:
            return False
        paper = next(self.by_identifier[key] for key in keys if key in self.by_identifier)
        initial = initial_papers.get(paper.id)
        return (not paper.excluded and not paper.has_metadata and initial is not None
            and initial.token == paper.token and not initial.excluded and not initial.has_metadata)


def _qualification(workspace_id: UUID, row: Row) -> RunQualification:
    stored_id = row['paper_id']
    try:
        if not isinstance(stored_id, str):
            raise ValueError('Invalid Paper UUID')
        paper_id = UUID(stored_id)
        if str(paper_id) != stored_id:
            raise ValueError('Noncanonical Paper UUID')
    except ValueError as error:
        raise PaperDatabaseCorrupt('Invalid saved Paper') from error
    token = WriteToken(workspace_id, paper_id, row['metadata_generation'], row['operation_generation'],
        row['abstract_generation'], row['body_generation'])
    return RunQualification(token, bool(row['excluded']))


def read_qualifications(connection: Connection, workspace_id: UUID) -> dict[UUID, RunQualification]:
    # Anchor on the required revision row so even an empty library verifies it.
    rows = connection.execute(f"""SELECT {_FIELDS} FROM library_state AS s
        LEFT JOIN paper_core AS p ON 1
        LEFT JOIN paper_metadata AS m ON m.paper_id = p.paper_id
        WHERE s.singleton = 1 AND s.revision IS NOT NULL""")
    first = rows.fetchone()
    if first is None:
        raise PaperDatabaseCorrupt('Library revision is missing')
    if first['paper_id'] is None:
        return {}
    return {item.id: item for item in (_qualification(workspace_id, row) for row in chain((first,), rows))}


def read_identity_index(connection: Connection, workspace_id: UUID, keys: set[_IdentityKey]) -> RunIdentityIndex:
    owners = {}
    identities = defaultdict(set)
    # 250 pairs stay within SQLite's parameter limit. Both lookups use existing
    # indexes: the direct-identity primary key and identities_by_paper.
    for chunk in batched(sorted(keys), 250):
        placeholders = ','.join(['(?,?)'] * len(chunk))
        parameters = [part for key in chunk for part in key]
        rows = connection.execute(f"""WITH wanted(ns, val) AS (VALUES {placeholders}),
            owners AS MATERIALIZED (
                SELECT DISTINCT k.paper_id FROM wanted CROSS JOIN paper_identities AS k
                WHERE k.namespace = wanted.ns AND k.normalized_value = wanted.val)
            SELECT {_FIELDS}, owners.paper_id AS owner, a.namespace, a.normalized_value
            FROM owners CROSS JOIN paper_identities AS a ON a.paper_id = owners.paper_id
            LEFT JOIN paper_core AS p ON p.paper_id = owners.paper_id
            LEFT JOIN paper_metadata AS m ON m.paper_id = p.paper_id""", parameters)
        for row in rows:
            owner = row['owner']
            if owner not in owners:
                owners[owner] = _qualification(workspace_id, row)
            identities[owner].add((row['namespace'], row['normalized_value']))
    return RunIdentityIndex(
        {key: owners[owner] for owner, keys in identities.items() for key in keys},
        {owners[owner].id: frozenset(keys) for owner, keys in identities.items()},
    )


def read_saved_dois(connection: Connection) -> dict[_IdentityKey, frozenset[str]]:
    """Retain the pre-request DOI aliases for any direct key PubMed may return."""
    rows = connection.execute("""WITH doi_owners AS MATERIALIZED (
        SELECT DISTINCT paper_id FROM paper_identities WHERE namespace = 'doi')
        SELECT a.paper_id, a.namespace, a.normalized_value
        FROM doi_owners CROSS JOIN paper_identities AS a ON a.paper_id = doi_owners.paper_id""")
    identities = defaultdict(list)
    for paper_id, namespace, value in rows:
        identities[paper_id].append((namespace, value))
    by_identifier = {}
    for keys in identities.values():
        dois = frozenset(value for namespace, value in keys if namespace == 'doi')
        by_identifier.update(dict.fromkeys(keys, dois))
    return by_identifier
