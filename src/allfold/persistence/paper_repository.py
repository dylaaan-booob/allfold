"""SQLite shared Paper identity, metadata, material authority and short writes."""

from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from datetime import datetime, timezone
import json
import re
from typing import Literal
from uuid import UUID, uuid4

from allfold.abstract_text import normalize_abstract_text
from allfold.identifiers import normalize_external_id, strong_identifiers
from allfold.source_identity import OpenAlexSource, PreprintPlatform, SerialSource
from allfold.models import EvidenceDateKind, ExternalIds, ProviderRecordRef, latest_citation_counts, merge_metadata_lookups
from allfold.pagination import sqlite_page
from allfold.persistence.paper_database import (
    PaperDatabaseBusy, PaperDatabaseCorrupt, PaperDatabase, PaperStorageError, PaperDatabaseExists,
    PaperDatabaseMissing, UnsafePaperDatabase, UnsupportedPaperSchema, VERSION_PEER_INDEX_SCHEMA,
)
from allfold.persistence.paper_models import (
    BodyReference, CompletionRecord, ConfirmedPreprint,
    CreationResult, DirectIdentity, DownloadRecord, DownloadToken, EvidenceAvailability, LiteratureAbstractSummary, LiteratureDetail, LiteratureRef,
    LiteratureSummary, MaterialRecord,
    OutputOwnership, PaperMetadata, PaperRecord, PreprintResult, ResearchWorkspace,
    SavedDocumentProcessing, ScreeningResult, SearchCandidate, SearchHistory, VersionRelation, WorkspaceExclusion, WriteToken,
    material_suffix, owns_original_path,
)
from allfold.persistence.research_notes import note_snapshot, verifies_base
from allfold.paper_dates import aggregate_publication_date, date_value, earliest_public_date, merge_dates, native_publication_date
from allfold.paper_versions import (conference_preprint_keys, direct_first_public, explicit_version_ref, preprint_dates,
    native_version_links, projected_first_public, qualified_version_link, version_peer_identity, version_peer_keys)
from allfold.pdf_facts import discovery_target_matches, merge_discovery_facts


class IdentityConflict(PaperStorageError):
    """Direct identities have different saved owners; no implicit merge is allowed."""


class StaleWriteError(PaperStorageError):
    """Repository, Paper or operation authority no longer matches."""


class PaperNotFoundError(PaperStorageError):
    pass


class WorkspaceNotFoundError(PaperStorageError):
    pass


class InvalidPaperState(PaperStorageError):
    """An explicit local operation does not apply to the current content state."""


__all__ = [
    "BodyReference", "DirectIdentity", "IdentityConflict", "InvalidPaperState",
    "PaperDatabaseBusy", "PaperDatabaseCorrupt", "PaperStorageError", "PaperDatabaseExists", "PaperDatabaseMissing",
    "PaperMetadata", "PaperNotFoundError", "PaperRecord", "PaperRepository",
    "PreprintResult", "StaleWriteError", "UnsafePaperDatabase", "UnsupportedPaperSchema", "WorkspaceNotFoundError", "WriteToken",
]


# Selecting the same columns for scoped and full reads also lets SQLite report
# missing required columns before a malformed row reaches the shared decoder.
_CORE = "SELECT paper_id, metadata_generation, operation_generation, body_generation FROM paper_core"
_IDENTITIES = "SELECT paper_id, namespace, normalized_value FROM paper_identities"
_METADATA = "SELECT paper_id, payload, abstract_generation FROM paper_metadata"
_BODY = "SELECT * FROM paper_material WHERE suffix = 'body'"
_DOWNLOAD = "SELECT * FROM paper_download WHERE target_key = 'body'"
_COMPLETION = "SELECT * FROM paper_completion"
_UNOBSERVED = object()
_MEMBER_IS_EXCLUDED = """EXISTS (
    SELECT 1 FROM paper_identities AS identity
    JOIN workspace_exclusion_identity AS exclusion USING (namespace, normalized_value)
    WHERE identity.paper_id = member.paper_id AND exclusion.workspace_id = member.workspace_id)"""
_STAGING_OWNER = """(SELECT CASE WHEN count(DISTINCT p.paper_id) = 1 THEN min(p.paper_id) END
    FROM workspace_staging_identity AS s_alias JOIN paper_identities AS p USING (namespace, normalized_value)
    WHERE s_alias.workspace_id = s.workspace_id AND s_alias.staging_id = s.staging_id)"""


def _summary_fields(payload, fallback_title="NULL"):
    return f"""coalesce(json_extract({payload}, '$.title'), {fallback_title}) AS title,
        coalesce(json_extract({payload}, '$.source_name'), json_extract({payload}, '$.journal'),
                 json_extract({payload}, '$.conference')) AS source_name,
        json_extract({payload}, '$.publication_date') AS publication_date"""


def _abstract_summary(payload, include):
    return f", json_extract({payload}, '$.abstract') AS abstract" if include else ""


def _availability_fields(paper_id):
    # Processing state belongs to this exact original. Association of a new
    # original installs fresh processing state, while retries retain its result.
    return f"""CASE WHEN {paper_id} IS NULL THEN NULL WHEN body.available IS NULL THEN 'not_acquired'
                   WHEN body.available = 0 THEN 'missing' ELSE 'available' END AS body_status,
        CASE WHEN {paper_id} IS NOT NULL THEN json_type(body.processing, '$.result') IS 'object' END AS processed_available,
        CASE WHEN {paper_id} IS NOT NULL THEN coalesce(note.has_content, 0) END AS note_available"""


def _saved_availability(row):
    status = row['body_status']
    if status is None:
        return EvidenceAvailability(None, None, None)
    return EvidenceAvailability(status, bool(row['processed_available']), bool(row['note_available']))


_AVAILABILITY = _availability_fields('p.paper_id')
_AVAILABILITY_JOINS = """LEFT JOIN paper_material AS body ON body.paper_id = p.paper_id AND body.suffix = 'body'
    LEFT JOIN paper_note AS note ON note.paper_id = p.paper_id"""
_PROJECTION = f"""SELECT p.paper_id, p.primary_namespace, p.primary_value, p.revision, {_AVAILABILITY}
    FROM paper_projection AS p {_AVAILABILITY_JOINS}"""
_STAGING_BIBLIOGRAPHY = "CASE WHEN p.paper_id IS NOT NULL THEN m.payload ELSE s.metadata END"
_PAPER_SUMMARY = f"""NULL AS staging_id, p.paper_id, {_summary_fields('m.payload')}, p.primary_namespace,
    p.primary_value, NULL AS exclusion_id, {_AVAILABILITY}"""
_PAPER_SUMMARY_JOINS = f"JOIN paper_metadata AS m USING (paper_id) {_AVAILABILITY_JOINS}"
_STAGING_SUMMARY = f"""s.staging_id, p.paper_id, {_summary_fields('coalesce(m.payload, s.metadata)')},
    coalesce(p.primary_namespace, json_extract(s.identities, '$[0][0]')) AS primary_namespace,
    coalesce(p.primary_value, json_extract(s.identities, '$[0][1]')) AS primary_value,
    NULL AS exclusion_id, {_AVAILABILITY}, 'staging' AS state"""
_STAGING_SUMMARY_FROM = f"""FROM workspace_staging AS s LEFT JOIN paper_projection AS p ON p.paper_id = {_STAGING_OWNER}
    LEFT JOIN paper_metadata AS m ON m.paper_id = p.paper_id {_AVAILABILITY_JOINS}"""


def _identities(direct_ids: ExternalIds) -> tuple[DirectIdentity, ...]:
    direct_ids = ExternalIds.model_validate(
        direct_ids.model_dump(exclude_none=True) if isinstance(direct_ids, ExternalIds) else direct_ids)
    identities = tuple(DirectIdentity(*pair) for pair in sorted(strong_identifiers(direct_ids)))
    return identities


def _extra_identities(values):
    identities = set()
    for identity in values:
        if not isinstance(identity, DirectIdentity):
            raise ValueError("Additional direct identities must be DirectIdentity values")
        value = normalize_external_id(identity.namespace, identity.value)
        if value is None:
            raise ValueError("Invalid reliable additional direct identity")
        identities.update(DirectIdentity(*pair) for pair in strong_identifiers({identity.namespace: value}))
    return tuple(sorted(identities))


def _match_identities(direct_ids, additional_identities):
    identities = tuple(sorted(set(_identities(direct_ids) + _extra_identities(additional_identities))))
    if not identities:
        raise ValueError("At least one reliable direct Paper identity is required")
    return identities


def _identity_keys(identities):
    return {(item.namespace, item.value) for item in identities}


def _publication_identities(identities):
    return tuple(identity for identity in identities if identity.namespace != "openalex")


def _now():
    return datetime.now(timezone.utc).isoformat()


def _issue(value):
    return value.strip()[:240] or None if value is not None else None


def _join_issues(saved, incoming):
    incoming = _issue(incoming)
    if not saved or not incoming or incoming in saved:
        return saved or incoming
    return saved[:118] + " | " + incoming[:119]


def _aliases_json(identities, primary):
    ordered = (primary, *(identity for identity in sorted(identities) if identity != primary))
    return json.dumps([(identity.namespace, identity.value) for identity in ordered], separators=(",", ":"))


def _merge_search_metadata(saved, incoming, *, allow_abstract=True):
    """Reuse saved bibliography and merge independently qualified Provider facts."""
    keys = ("authors", "publication_type", "publication_date")
    changes = {key: getattr(saved, key) or getattr(incoming, key) for key in keys}
    saved_date_sources = tuple(
        item for item in saved.date_evidence
        if item.publication_type != "preprint"
        and item.kind in {EvidenceDateKind.SOURCE, EvidenceDateKind.PUBLISHED, EvidenceDateKind.PUBLISHED_ONLINE}
        and date_value(item) == saved.publication_date
    )
    if (saved_date_sources and all(aggregate_publication_date(item) for item in saved_date_sources)
            and any(native_publication_date(item) and date_value(item) == incoming.publication_date
                    for item in incoming.date_evidence)):
        changes["publication_date"] = incoming.publication_date
    for key in ("author_keywords", "indexed_terms", "topics", "references", "citations", "related_works", "associations"):
        changes[key] = tuple(dict.fromkeys(getattr(saved, key) + getattr(incoming, key)))
    saved_venue = saved.source_name or saved.journal or saved.conference
    incoming_venue = incoming.source_name or incoming.journal or incoming.conference
    same_venue = saved_venue is None or incoming_venue is None or saved_venue == incoming_venue
    saved_source, incoming_source = saved.source_identity, incoming.source_identity
    same_serial = (isinstance(saved_source, SerialSource) and isinstance(incoming_source, SerialSource)
                   and (not saved_source.openalex_source_id or not incoming_source.openalex_source_id
                        or saved_source.openalex_source_id == incoming_source.openalex_source_id)
                   and bool(set(saved_source.identifiers).intersection(incoming_source.identifiers)))
    if same_serial:
        changes["source_identity"] = SerialSource(
            issn=saved_source.issn or incoming_source.issn,
            eissn=saved_source.eissn or incoming_source.eissn,
            issn_l=saved_source.issn_l or incoming_source.issn_l,
            other_issns=saved_source.identifiers + incoming_source.identifiers,
            openalex_source_id=saved_source.openalex_source_id or incoming_source.openalex_source_id,
        )
    if saved_source is None and same_venue:
        changes["source_identity"] = incoming.source_identity
    if (same_serial or saved_source is not None and saved_source == incoming_source
            or same_venue and (saved.source_identity is None or incoming.source_identity is None)):
        for key in ("journal", "conference", "journal_issns", "source_name", "source_type", "volume", "issue", "pages", "article_number"):
            changes[key] = getattr(saved, key) or getattr(incoming, key)

    sources = {}
    for item in (*saved.sources, *incoming.sources):
        sources.setdefault(item.model_dump_json(exclude={"retrieved_at"}), item)
    snapshots = {(fact.source, fact.capability): fact for fact in saved.discovery_facts}
    incoming_snapshots = []
    for fact in incoming.discovery_facts:
        old = snapshots.get((fact.source, fact.capability))
        if old is None or (not any(left and right and left != right for left, right in (
                (old.target_doi, fact.target_doi), (old.target_openalex, fact.target_openalex),
                (old.target_pmlr, fact.target_pmlr)))
                and old.model_dump(exclude={"observed_at"}) != fact.model_dump(exclude={"observed_at"})):
            incoming_snapshots.append(fact)

    changes.update(
        citation_counts=latest_citation_counts((*saved.citation_counts, *incoming.citation_counts)),
        sources=tuple(sources.values()), ordinary_dates=saved.ordinary_dates + incoming.ordinary_dates,
        lookups=merge_metadata_lookups(saved.lookups, incoming.lookups),
        openalex_works=tuple(sorted(set(saved.openalex_works).union(incoming.openalex_works))),
        preprints=saved.preprints + incoming.preprints, date_evidence=merge_dates(saved.date_evidence, incoming.date_evidence),
        preprint_evidence=merge_dates(saved.preprint_evidence, incoming.preprint_evidence),
        preprint_relations=tuple(dict.fromkeys(saved.preprint_relations + incoming.preprint_relations)),
        first_public_at=earliest_public_date(saved.first_public_at, incoming.first_public_at),
        discovery_facts=merge_discovery_facts(saved.discovery_facts, incoming_snapshots),
    )
    if allow_abstract and not saved.abstract and incoming.abstract:
        changes["abstract"] = normalize_abstract_text(incoming.abstract)
    merged = PaperMetadata.model_validate(saved.model_dump() | changes)
    # Capability timestamps reflect an observation, not new bibliographic content.
    if tuple(fact.model_dump(exclude={"observed_at"}) for fact in merged.discovery_facts) == tuple(
            fact.model_dump(exclude={"observed_at"}) for fact in saved.discovery_facts):
        merged = merged.model_copy(update={"discovery_facts": saved.discovery_facts})
    return merged


def _merge_publication_versions(formal, preprint, primary, preprint_ids, formal_ids):
    """Retain the formal bibliography and the dated, version-bound preprint evidence."""
    aliases = set(preprint_ids)
    checked = {DirectIdentity(*key) for key in conference_preprint_keys(formal, _identity_keys(formal_ids))}
    if aliases & checked:
        aliases.update(checked)
        primary = next(item for item in checked if item.namespace == 'arxiv')
    versions = []
    for version in formal.preprint_versions:
        if aliases.intersection(version.identities):
            aliases.update(version.identities)
            primary = version.primary_identity
        else:
            versions.append(version)
    versions.append(ConfirmedPreprint(primary, tuple(sorted(aliases))))
    sources = {}
    for item in (*formal.sources, *preprint.sources):
        sources.setdefault(item.model_dump_json(exclude={"retrieved_at"}), item)
    return PaperMetadata.model_validate(formal.model_dump() | {
        "preprint_versions": tuple(sorted(versions, key=lambda version: version.primary_identity)),
        "discovered_at": min((value for value in (formal.discovered_at, preprint.discovered_at) if value),
                             default=None),
        "lookups": merge_metadata_lookups(formal.lookups, preprint.lookups),
        "date_evidence": merge_dates(formal.date_evidence, preprint_dates(preprint)),
        "preprint_evidence": merge_dates(formal.preprint_evidence, preprint_dates(preprint)),
        "preprints": formal.preprints + preprint.preprints,
        "preprint_relations": tuple(dict.fromkeys((*formal.preprint_relations, *preprint.preprint_relations))),
        "sources": tuple(sources.values()),
    })


def _version_inputs(metadata):
    platform = metadata.source_identity if isinstance(metadata.source_identity, PreprintPlatform) else None
    associations = tuple(ref for ref in metadata.associations if ref.relation or ref.kind == 'hosted_location')
    return (metadata.effective_publication_type == 'preprint', platform, metadata.preprint_relations,
            associations, direct_first_public(metadata), preprint_dates(metadata), metadata.preprint_versions)


def _potential_version_ref(ref):
    return ref.kind == 'hosted_location' or explicit_version_ref(ref, (), preprint=ref.relation == 'published')


def _version_refs(metadata):
    return tuple(ref for ref in (*metadata.preprint_relations, *metadata.associations) if _potential_version_ref(ref))


@dataclass(frozen=True)
class _VersionPaper:
    repository_id: UUID
    id: UUID
    metadata: PaperMetadata
    identities: tuple[DirectIdentity, ...]
    primary_identity: DirectIdentity | None

    @property
    def target_identities(self):
        return set(self.identities) - set(self.metadata.preprint_identities)


class PaperRepository:
    def __init__(self, database: PaperDatabase):
        self._database = database
        self.repository_id = database.repository_id
        self._versions_before_write = None

    @classmethod
    def create(cls, workspace: Path, *, timeout: float = 2, on_paper_commit=None,
               workspace_directory: int | None = None) -> PaperRepository:
        """Create only in an existing directory and only when the database is absent."""
        return cls(PaperDatabase(workspace, create=True, timeout=timeout, on_paper_commit=on_paper_commit,
                                 workspace_directory=workspace_directory))

    @classmethod
    def open(cls, workspace: Path, *, expected_repository_id: UUID | None = None,
             expected_database_identity=None, timeout: float = 2, read_only=False, on_paper_commit=None,
             verify_schema: bool = False) -> PaperRepository:
        repository = cls(PaperDatabase(workspace, create=False, timeout=timeout, read_only=read_only,
                                         on_paper_commit=on_paper_commit, expected_identity=expected_database_identity,
                                         verify_schema=verify_schema or expected_database_identity is None))
        if expected_repository_id is not None and repository.repository_id != expected_repository_id:
            repository.close()
            raise StaleWriteError("Different Repository identity")
        return repository

    @property
    def database_identity(self):
        return self._database.identity

    @property
    def workspace(self) -> Path:
        return self._database.workspace

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self._database.close()

    def validate(self):
        """Run explicit full schema/integrity/reference diagnostics without repair."""
        self._database.validate()

    def _read(self, connection, paper_id: UUID) -> PaperRecord:
        key = (str(paper_id),)

        def one(query):
            return connection.execute(query + " WHERE paper_id = ?", key).fetchone()

        row = one(_CORE)
        if row is None:
            raise PaperNotFoundError(str(paper_id))
        identities = connection.execute(_IDENTITIES + " WHERE paper_id = ? ORDER BY namespace, normalized_value", key)
        body = connection.execute(_BODY + " AND paper_id = ?", key).fetchone()
        return self._decode(paper_id, row, identities=identities, metadata=one(_METADATA), body=body,
            projection=connection.execute(_PROJECTION + " WHERE p.paper_id = ?", key).fetchone(),
            download=connection.execute(_DOWNLOAD + " AND paper_id = ?", key).fetchone(),
            completion=one(_COMPLETION))

    def _read_all(self, connection):
        def by_paper(query):
            return {row["paper_id"]: row for row in connection.execute(query)}

        def children(query):
            groups = defaultdict(list)
            for row in connection.execute(query):
                groups[row["paper_id"]].append(row)
            return groups

        core = by_paper(_CORE + " ORDER BY rowid")
        if not core:
            return ()
        metadata = by_paper(_METADATA)
        bodies = by_paper(_BODY)
        projections = by_paper(_PROJECTION)
        downloads = by_paper(_DOWNLOAD)
        completions = by_paper(_COMPLETION)
        identities = children(_IDENTITIES + " ORDER BY paper_id, namespace, normalized_value")

        papers = []
        # As in a point read, each enumerated UUID addresses its canonical spelling.
        for stored_id in core:
            paper_id = UUID(stored_id)
            key = str(paper_id)
            row = core.get(key)
            if row is None:
                raise PaperNotFoundError(key)
            papers.append(self._decode(paper_id, row, identities=identities.get(key, ()), metadata=metadata.get(key),
                body=bodies.get(key), projection=projections.get(key),
                download=downloads.get(key),
                completion=completions.get(key)))
        return tuple(papers)

    def _decode(self, paper_id, row, *, identities, metadata, body, projection, download, completion):
        if projection is None or metadata is None:
            raise PaperDatabaseCorrupt("Paper projection or metadata is missing")
        try:
            return PaperRecord(self.repository_id, UUID(row["paper_id"]),
                               row["metadata_generation"], row["operation_generation"],
                               metadata["abstract_generation"], row["body_generation"],
                               tuple(DirectIdentity(item["namespace"], item["normalized_value"]) for item in identities),
                               PaperMetadata.model_validate_json(metadata["payload"]), self._decode_material(body),
                               _saved_availability(projection),
                               DirectIdentity(projection["primary_namespace"], projection["primary_value"])
                               if projection["primary_namespace"] else None,
                               projection["revision"], self._decode_download(paper_id, download), self._completion(completion))
        except ValueError as error:
            raise PaperDatabaseCorrupt("Invalid saved Paper") from error

    @staticmethod
    def _decode_material(body):
        if body is None:
            return None
        reference = BodyReference(relative_path=body["relative_path"], source_url=body["source_url"],
            size_bytes=body["size_bytes"], pdf_source=body["pdf_source"],
            fallback_used=bool(body["fallback_used"]) if body["fallback_used"] is not None else None)
        acquired_at = datetime.fromisoformat(body["acquired_at"])
        if acquired_at.utcoffset() is None:
            raise ValueError("Material acquisition requires a timezone")
        paper_id, suffix = UUID(body["paper_id"]), body["suffix"]
        if not owns_original_path(paper_id, suffix, reference.relative_path):
            raise ValueError("Original path does not belong to the saved Paper material")
        try:
            processing = (SavedDocumentProcessing.model_validate_json(body['processing']).model_dump(
                mode='json', exclude_none=True) if body['processing'] is not None else None)
        except ValueError as error:
            raise PaperDatabaseCorrupt('Invalid saved document processing state') from error
        return MaterialRecord(paper_id, suffix, reference, body["source_version"], acquired_at,
            bool(body["available"]), (int(body["file_device"]), int(body["file_inode"])),
            bool(body["is_pdf"]), processing,
            body["display_name"], body["acquisition"])

    def _decode_download(self, paper_id, row):
        if row is None:
            return None
        captured = WriteToken(self.repository_id, paper_id, row["metadata_generation"], row["operation_generation"],
                              None, row["body_generation"])
        token = DownloadToken(captured, row["attempt"], UUID(row["lifecycle_id"]),
            DirectIdentity(row["primary_namespace"], row["primary_value"]), row["target_key"],
            row["task_id"], row["operation"], row["mode"], row["display_name"])
        output = OutputOwnership.model_validate_json(row["output"]) if row["output"] else None
        return DownloadRecord(token, row["status"], row["reason"], output)

    def get(self, paper_id: UUID) -> PaperRecord:
        with self._database.transaction() as connection:
            return self._read(connection, paper_id)

    @property
    def revision(self) -> int:
        with self._database.transaction() as connection:
            return connection.execute("SELECT revision FROM repository_state WHERE singleton = 1").fetchone()[0]

    def snapshot(self, *, paper_id: UUID | None = None, include_versions=False) -> tuple[int, tuple[PaperRecord, ...]]:
        """One coherent UI snapshot; qualification tokens are not revisions."""
        with self._database.transaction() as connection:
            revision = connection.execute("SELECT revision FROM repository_state WHERE singleton = 1").fetchone()[0]
            if paper_id is not None:
                papers = (self._read(connection, paper_id),)
            else:
                papers = self._read_all(connection)
            if include_versions:
                papers = self._project_versions(connection, papers, complete=paper_id is None)
            return revision, papers

    def snapshot_many(self, paper_ids: tuple[UUID, ...], *, include_versions=False) -> tuple[int, tuple[PaperRecord, ...]]:
        """Read only requested records with their one SQLite snapshot revision."""
        with self._database.transaction() as connection:
            revision = connection.execute("SELECT revision FROM repository_state WHERE singleton = 1").fetchone()[0]
            papers = []
            for key in paper_ids:
                try:
                    papers.append(self._read(connection, key))
                except PaperNotFoundError:
                    continue
            return revision, self._project_versions(connection, papers) if include_versions else tuple(papers)

    def _read_version_paper(self, connection, paper_id, *, missing_ok=False):
        row = connection.execute("""SELECT payload, primary_namespace, primary_value FROM paper_metadata
            JOIN paper_projection USING (paper_id) WHERE paper_id = ?""", (str(paper_id),)).fetchone()
        if row is None:
            if missing_ok:
                return None
            raise PaperDatabaseCorrupt('Missing Paper version metadata')
        primary = DirectIdentity(row['primary_namespace'], row['primary_value']) if row['primary_namespace'] else None
        return _VersionPaper(self.repository_id, paper_id, self._literature_metadata(row['payload']),
                             self._paper_identities(connection, paper_id), primary)

    def _project_versions(self, connection, papers, *, complete=False):
        versions = self._version_projection(connection, papers, complete=complete)
        return tuple(replace(paper, version_relations=versions[paper.id][0],
            metadata=paper.metadata.model_copy(update={'first_public_at': versions[paper.id][1]})) for paper in papers)

    def _version_projection(self, connection, papers, *, complete=False):
        """Resolve direct peers from the same SQLite snapshot as the selected Papers."""
        selected = {paper.id: paper for paper in papers}
        if not selected:
            return {}
        cached = selected.copy()
        outgoing, incoming = defaultdict(dict), defaultdict(dict)

        def identities(paper):
            return {(identity.namespace, identity.value) for identity in paper.identities}

        def lookup(paper_id):
            if paper_id not in cached:
                cached[paper_id] = self._read_version_paper(connection, paper_id)
            return cached[paper_id]

        def add_relation(links, source, direction, identity, peer_id):
            key = peer_id if peer_id is not None else identity
            links[source.id].setdefault(key, VersionRelation(direction, *identity, peer_id))

        def resolve(source, ref):
            source_keys = identities(source)
            preprint = source.metadata.effective_publication_type == 'preprint'
            if not explicit_version_ref(ref, source_keys, preprint=preprint):
                return
            identity = version_peer_identity(ref)
            keys = tuple(DirectIdentity(*key) for key in version_peer_keys(ref))
            try:
                peer_id = self._match(connection, keys)
            except IdentityConflict:
                peer_id = None
            peer = lookup(peer_id) if peer_id is not None else None
            if peer is not None:
                peer_platform = peer.metadata.source_identity
                peer_preprint = peer.metadata.effective_publication_type == 'preprint'
                if peer_preprint == preprint or (isinstance(peer_platform, PreprintPlatform)
                        and identity[0] in {'arxiv', 'biorxiv', 'medrxiv'} and peer_platform.platform != identity[0]):
                    peer = None
            if source.id in selected:
                add_relation(outgoing, source, 'published' if preprint else 'preprint', identity, peer.id if peer else None)
            if peer is not None and peer.id in selected:
                namespaces = ('arxiv', 'doi') if preprint else ('doi',)
                by_namespace = {item.namespace: item for item in reversed(source.identities)}
                reverse = next((by_namespace[ns] for ns in namespaces if ns in by_namespace), source.primary_identity)
                if reverse is not None:
                    add_relation(incoming, peer, 'preprint' if preprint else 'published',
                                 (reverse.namespace, reverse.value), source.id)

        for paper in selected.values():
            for ref in _version_refs(paper.metadata):
                resolve(paper, ref)
        if not complete:
            wanted = {key for paper in selected.values() for key in identities(paper)}
            for source_id in self._incoming_version_sources(connection, wanted).difference(selected):
                source = lookup(source_id)
                for ref in _version_refs(source.metadata):
                    if version_peer_keys(ref) & wanted:
                        resolve(source, ref)

        result = {}
        for paper in selected.values():
            # Prefer the explicit identifier observed on this Paper when both
            # Papers describe the same edge.
            links = incoming[paper.id] | outgoing[paper.id]
            for version in paper.metadata.preprint_versions:
                identity = version.primary_identity
                links[(identity.namespace, identity.value)] = VersionRelation(
                    "preprint", identity.namespace, identity.value, paper.id)
            relations = tuple(sorted(links.values(), key=lambda item: (item.namespace, item.identifier)))
            peers = (lookup(relation.paper_id) for relation in relations if relation.paper_id not in (None, paper.id))
            first = projected_first_public(paper.metadata, identities(paper),
                                          tuple((peer.metadata, identities(peer)) for peer in peers))
            result[paper.id] = (relations, first)
        return result

    @staticmethod
    def _legacy_version_refs(connection):
        rows = connection.execute("""SELECT paper_id, ref.value FROM paper_metadata,
                json_each(payload, '$.preprint_relations') AS ref
            WHERE json_extract(ref.value, '$.relation') IN ('preprint', 'published')
               OR json_extract(ref.value, '$.kind') = 'hosted_location'
            UNION ALL SELECT paper_id, ref.value FROM paper_metadata, json_each(payload, '$.associations') AS ref
            WHERE json_extract(ref.value, '$.kind') = 'hosted_location'
               OR json_extract(ref.value, '$.relation') IN ('preprint', 'published')""")
        for paper_id, payload in rows:
            ref = ProviderRecordRef.model_validate_json(payload)
            if _potential_version_ref(ref):
                yield UUID(paper_id), ref

    @staticmethod
    def _has_version_index(connection):
        return connection.execute("SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = 'paper_version_peer_index'").fetchone() is not None

    def _ensure_version_index(self, connection):
        if self._has_version_index(connection):
            return
        for statement in VERSION_PEER_INDEX_SCHEMA:
            connection.execute(statement)
        connection.executemany("INSERT OR IGNORE INTO paper_version_peer_index VALUES (?, ?, ?)",
            [(namespace, value, str(paper_id)) for paper_id, ref in self._legacy_version_refs(connection)
             for namespace, value in version_peer_keys(ref)])

    @staticmethod
    def _version_index_sources(connection, keys):
        return {UUID(row[0]) for key in keys for row in connection.execute("""SELECT paper_id FROM paper_version_peer_index
            WHERE namespace = ? AND normalized_value = ?""", key)}

    def _incoming_version_sources(self, connection, keys):
        if self._has_version_index(connection):
            return self._version_index_sources(connection, {*keys, ('', '')}) if keys else set()
        return {paper_id for paper_id, ref in self._legacy_version_refs(connection) if version_peer_keys(ref) & keys}

    def _refresh_version_index(self, connection):
        # Triggers keep writes through an already-bound older connection visible until reindexed.
        for paper_id in self._version_index_sources(connection, (('', ''),)):
            paper = self._read_version_paper(connection, paper_id)
            keys = {key for ref in _version_refs(paper.metadata) for key in version_peer_keys(ref)}
            connection.execute('DELETE FROM paper_version_peer_index WHERE paper_id = ?', (str(paper_id),))
            connection.executemany('INSERT INTO paper_version_peer_index VALUES (?, ?, ?)',
                                   [(namespace, value, str(paper_id)) for namespace, value in keys])

    def _before_version_write(self, connection, paper_id, *, identities=(), metadata=None, creating=False):
        if self._versions_before_write is None:
            self._ensure_version_index(connection)
            self._versions_before_write = {}
        previous = self._read_version_paper(connection, paper_id) if not creating else None
        keys = {(item.namespace, item.value) for item in identities}
        if previous is not None:
            keys.update((item.namespace, item.value) for item in previous.identities)
        affected = {paper_id} if previous is not None else set()
        targets = {key for payload in (previous.metadata if previous else None, metadata) if payload is not None
                   for ref in _version_refs(payload) for key in version_peer_keys(ref)}
        for source_id in self._incoming_version_sources(connection, keys) - {paper_id}:
            source = self._read_version_paper(connection, source_id)
            for ref in _version_refs(source.metadata):
                peer_keys = version_peer_keys(ref)
                if peer_keys & keys:
                    affected.add(source_id)
                    targets.update(peer_keys)
        affected.update(UUID(key) for key in self._identity_owners(connection, (DirectIdentity(*key) for key in targets)))
        # A candidate is recorded before its first possible change, even for a multi-row Search batch.
        papers = tuple(self._read_version_paper(connection, key) for key in affected - self._versions_before_write.keys())
        self._versions_before_write.update(self._version_projection(connection, papers))

    @contextmanager
    def _version_write(self):
        """Collect peer changes once, around the first and last version mutation."""
        with self._database.transaction(write=True) as connection:
            try:
                yield connection
                if self._has_version_index(connection):
                    self._refresh_version_index(connection)
                before = self._versions_before_write
                if before:
                    papers = tuple(paper for key in before
                                   if (paper := self._read_version_paper(connection, key, missing_ok=True)) is not None)
                    after = self._version_projection(connection, papers)
                    for paper_id, projected in after.items():
                        if before[paper_id] != projected and self._database.record_paper_change(paper_id):
                            # The source write already advanced the Repository revision.
                            connection.execute("UPDATE paper_projection SET revision = revision + 1 WHERE paper_id = ?",
                                               (str(paper_id),))
            finally:
                self._versions_before_write = None

    def list_papers(self) -> tuple[PaperRecord, ...]:
        return self.snapshot()[1]

    @staticmethod
    def _read_workspace(connection, workspace_id, *, require_active=False):
        row = connection.execute("""SELECT workspace_id, name, deleted_at
            FROM research_workspace WHERE workspace_id = ?""", (str(workspace_id),)).fetchone()
        if row is None:
            raise WorkspaceNotFoundError(str(workspace_id))
        if require_active and row['deleted_at'] is not None:
            raise InvalidPaperState("This Research Workspace has been removed")
        return row

    @staticmethod
    def _workspace(row):
        try:
            deleted_at = datetime.fromisoformat(row['deleted_at']) if row['deleted_at'] is not None else None
            if deleted_at is not None and deleted_at.utcoffset() is None:
                raise ValueError("Workspace deletion time requires a timezone")
            return ResearchWorkspace(UUID(row['workspace_id']), row['name'], deleted_at)
        except ValueError as error:
            raise PaperDatabaseCorrupt("Invalid Research Workspace") from error

    @staticmethod
    def _workspace_name(name):
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
            raise ValueError("Workspace name must have 1 to 120 characters")
        return name.strip()

    def _workspace_changed(self, connection, workspace_id):
        connection.execute("UPDATE repository_state SET revision = revision + 1 WHERE singleton = 1")
        self._database.record_workspace_change(workspace_id)

    def research_snapshot(self) -> tuple[int, tuple[ResearchWorkspace, ...]]:
        with self._database.transaction() as connection:
            revision = connection.execute("SELECT revision FROM repository_state WHERE singleton = 1").fetchone()[0]
            return revision, tuple(self._workspace(row) for row in connection.execute(
                "SELECT workspace_id, name, deleted_at FROM research_workspace ORDER BY rowid"))

    def list_workspaces(self, *, limit: int | None = None, offset: int = 0,
                        active_only: bool = False) -> tuple[ResearchWorkspace, ...]:
        pagination = sqlite_page(limit, offset)
        with self._database.transaction() as connection:
            condition = " WHERE deleted_at IS NULL" if active_only else ""
            return tuple(self._workspace(row) for row in connection.execute(
                "SELECT workspace_id, name, deleted_at FROM research_workspace" + condition
                + " ORDER BY rowid LIMIT ? OFFSET ?", pagination))

    def workspace_snapshot(self, workspace_id: UUID) -> tuple[
        int, ResearchWorkspace, tuple[UUID, ...], tuple[WorkspaceExclusion, ...]
    ]:
        with self._database.transaction() as connection:
            revision = connection.execute("SELECT revision FROM repository_state WHERE singleton = 1").fetchone()[0]
            workspace = self._workspace(self._read_workspace(connection, workspace_id))
            members = tuple(UUID(row[0]) for row in connection.execute(
                "SELECT paper_id FROM workspace_membership WHERE workspace_id = ? ORDER BY rowid", (str(workspace_id),)))
            exclusions = defaultdict(list)
            for row in connection.execute("""SELECT e.exclusion_id, e.title, i.namespace, i.normalized_value
                FROM workspace_exclusion AS e JOIN workspace_exclusion_identity AS i
                    USING (workspace_id, exclusion_id)
                WHERE e.workspace_id = ? ORDER BY e.rowid, i.namespace, i.normalized_value""", (str(workspace_id),)):
                exclusions[(row['exclusion_id'], row['title'])].append(
                    DirectIdentity(row['namespace'], row['normalized_value']))
            return revision, workspace, members, tuple(
                WorkspaceExclusion(UUID(key), title, tuple(identities))
                for (key, title), identities in exclusions.items())

    def require_active_workspace(self, workspace_id: UUID):
        with self._database.transaction() as connection:
            self._read_workspace(connection, workspace_id, require_active=True)

    def paper_workspaces(self, paper_id: UUID) -> tuple[ResearchWorkspace, ...]:
        with self._database.transaction() as connection:
            rows = connection.execute("""SELECT w.workspace_id, w.name, w.deleted_at
                FROM workspace_membership AS member JOIN research_workspace AS w USING (workspace_id)
                WHERE member.paper_id = ? ORDER BY w.deleted_at IS NOT NULL, w.name, w.workspace_id""",
                (str(paper_id),))
            return tuple(self._workspace(row) for row in rows)

    def create_workspace(self, name: str) -> ResearchWorkspace:
        name = self._workspace_name(name)
        workspace = ResearchWorkspace(uuid4(), name, None)
        with self._database.transaction(write=True) as connection:
            connection.execute("INSERT INTO research_workspace (workspace_id, name) VALUES (?, ?)",
                               (str(workspace.id), name))
            self._workspace_changed(connection, workspace.id)
        return workspace

    def rename_workspace(self, workspace_id: UUID, name: str) -> ResearchWorkspace:
        name = self._workspace_name(name)
        with self._database.transaction(write=True) as connection:
            row = self._read_workspace(connection, workspace_id, require_active=True)
            if row['name'] != name:
                connection.execute("UPDATE research_workspace SET name = ? WHERE workspace_id = ?",
                                   (name, str(workspace_id)))
                self._workspace_changed(connection, workspace_id)
        return ResearchWorkspace(workspace_id, name, None)

    def remove_workspace(self, workspace_id: UUID) -> ResearchWorkspace:
        return self._set_workspace_removed(workspace_id, remove=True)

    def restore_workspace(self, workspace_id: UUID) -> ResearchWorkspace:
        return self._set_workspace_removed(workspace_id, remove=False)

    def _set_workspace_removed(self, workspace_id, *, remove):
        with self._database.transaction(write=True) as connection:
            state = self._workspace(self._read_workspace(connection, workspace_id))
            if (state.removed_at is not None) == remove:
                return state
            removed_at = datetime.now(timezone.utc) if remove else None
            connection.execute("UPDATE research_workspace SET deleted_at = ? WHERE workspace_id = ?",
                               (removed_at.isoformat() if removed_at else None, str(workspace_id)))
            if remove:
                self._end_searches(connection, "workspace_removed", workspace_id)
            else:
                connection.execute(f"""DELETE FROM workspace_membership AS member
                    WHERE member.workspace_id = ? AND {_MEMBER_IS_EXCLUDED}""", (str(workspace_id),))
                stages = connection.execute("""SELECT workspace_id, staging_id, suggested_paper_id,
                    json_extract(metadata, '$.publication_type') AS publication_type FROM workspace_staging
                    WHERE workspace_id = ? AND quarantined = 0 ORDER BY rowid""", (str(workspace_id),)).fetchall()
                self._requalify_staging_rows(connection, stages)
            self._workspace_changed(connection, workspace_id)
            return ResearchWorkspace(workspace_id, state.name, removed_at)

    def deletion_targets(self, workspace_id: UUID | None):
        with self._database.transaction() as connection:
            return self._deletion_targets(connection, workspace_id)

    def _deletion_targets(self, connection, workspace_id):
        if workspace_id is None:
            rows = connection.execute("""SELECT p.paper_id FROM paper_core AS p
                WHERE NOT EXISTS (SELECT 1 FROM workspace_membership AS m WHERE m.paper_id = p.paper_id)
                ORDER BY p.paper_id""")
            return None, tuple(UUID(row[0]) for row in rows)
        workspace = self._workspace(self._read_workspace(connection, workspace_id))
        if workspace.removed_at is None:
            raise InvalidPaperState('Only a Removed Workspace can be deleted')
        rows = connection.execute("""SELECT m.paper_id FROM workspace_membership AS m
            WHERE m.workspace_id = ? AND NOT EXISTS (SELECT 1 FROM workspace_membership AS other
                WHERE other.paper_id = m.paper_id AND other.workspace_id <> m.workspace_id)
            ORDER BY m.paper_id""", (str(workspace_id),))
        return workspace, tuple(UUID(row[0]) for row in rows)

    def delete_removed_workspace(self, workspace: ResearchWorkspace, paper_ids: tuple[UUID, ...]) -> None:
        with self._database.transaction(write=True) as connection:
            if self._deletion_targets(connection, workspace.id) != (workspace, paper_ids):
                raise StaleWriteError('Deletion targets changed. Review the current selection.')
            for table in ('workspace_membership', 'workspace_exclusion', 'workspace_staging',
                          'workspace_search_history', 'research_workspace'):
                connection.execute(f'DELETE FROM {table} WHERE workspace_id = ?', (str(workspace.id),))
            self._workspace_changed(connection, workspace.id)

    def require_unreferenced_paper(self, paper_id: UUID) -> None:
        # Use a write transaction to also check the current Repository UUID.
        with self._database.transaction(write=True) as connection:
            self._require_unreferenced_paper(connection, paper_id)

    @staticmethod
    def _require_unreferenced_paper(connection, paper_id):
        key = (str(paper_id),)
        if connection.execute('SELECT 1 FROM paper_core WHERE paper_id = ?', key).fetchone() is None:
            raise PaperNotFoundError(str(paper_id))
        if connection.execute('SELECT 1 FROM workspace_membership WHERE paper_id = ?', key).fetchone():
            raise InvalidPaperState('A Workspace retains this Paper')

    def delete_unreferenced_paper(self, paper_id: UUID) -> None:
        with self._version_write() as connection:
            self._require_unreferenced_paper(connection, paper_id)
            self._before_version_write(connection, paper_id)
            key = (str(paper_id),)
            for row in connection.execute("""SELECT workspace_id FROM workspace_staging WHERE suggested_paper_id = ?
                UNION SELECT h.workspace_id FROM search_history_result AS r
                    JOIN workspace_search_history AS h USING (search_id) WHERE r.paper_id = ?""", key * 2):
                self._database.record_workspace_change(UUID(row[0]))
            # Staging and Search History keep their own facts through ON DELETE SET NULL.
            for table in ('paper_download', 'paper_material', 'paper_completion', 'paper_completion_selection',
                          'paper_identities', 'paper_metadata', 'paper_projection', 'paper_core'):
                connection.execute(f'DELETE FROM {table} WHERE paper_id = ?', key)
            self._changed(connection, paper_id)

    def read_workspace_note(self, workspace_id):
        with self._database.transaction() as connection:
            self._read_workspace(connection, workspace_id)
            key = self._note_key(connection)
            row = connection.execute("SELECT markdown, revision FROM workspace_note WHERE workspace_id = ?",
                                     (str(workspace_id),)).fetchone()
            return note_snapshot(key, 'workspace', workspace_id, *(row if row is not None else ('', 0)))

    def read_paper_notes(self, paper_ids):
        with self._database.transaction() as connection:
            key = self._note_key(connection)
            rows = connection.execute("""SELECT p.paper_id, coalesce(n.markdown, ''), coalesce(n.revision, 0)
                FROM paper_core AS p LEFT JOIN paper_note AS n USING (paper_id)
                WHERE p.paper_id IN (SELECT value FROM json_each(?))""",
                (json.dumps([str(paper_id) for paper_id in paper_ids]),))
            notes = {UUID(paper_id): note_snapshot(key, 'paper', paper_id, markdown, revision)
                     for paper_id, markdown, revision in rows}
            return tuple(dict(paper_id=paper_id, note=notes.get(paper_id)) for paper_id in paper_ids)

    @staticmethod
    def _note_key(connection):
        row = connection.execute("SELECT signing_key FROM repository_note_key WHERE singleton = 1").fetchone()
        if row is None or not isinstance(row[0], bytes) or len(row[0]) != 32:
            raise PaperDatabaseCorrupt("Invalid Repository Note signing key")
        return row[0]

    def save_note(self, owner: Literal['workspace', 'paper'], object_id: UUID, update):
        with self._database.transaction(write=True) as connection:
            if owner == 'workspace':
                self._read_workspace(connection, object_id, require_active=True)
            elif connection.execute("SELECT 1 FROM paper_core WHERE paper_id = ?", (str(object_id),)).fetchone() is None:
                raise PaperNotFoundError(str(object_id))
            key = self._note_key(connection)
            row = connection.execute(f"SELECT markdown, revision FROM {owner}_note WHERE {owner}_id = ?",
                                     (str(object_id),)).fetchone()
            current = note_snapshot(key, owner, object_id, *(row if row is not None else ('', 0)))
            if current.revision != update.revision:
                outcome = 'merge_required' if verifies_base(key, owner, object_id, update, current) else 'reload_required'
                return outcome, current
            if current.markdown == update.markdown:
                return 'saved', current
            note = note_snapshot(key, owner, object_id, update.markdown, current.revision + 1)
            values = (str(object_id), note.markdown, note.revision)
            if owner == 'workspace':
                connection.execute("""INSERT INTO workspace_note (workspace_id, markdown, revision) VALUES (?, ?, ?)
                    ON CONFLICT (workspace_id) DO UPDATE SET markdown = excluded.markdown, revision = excluded.revision""", values)
                self._workspace_changed(connection, object_id)
            else:
                connection.execute("""INSERT INTO paper_note (paper_id, markdown, revision, has_content) VALUES (?, ?, ?, ?)
                    ON CONFLICT (paper_id) DO UPDATE SET markdown = excluded.markdown, revision = excluded.revision,
                    has_content = excluded.has_content""", (*values, bool(note.markdown.strip())))
                self._changed(connection, object_id)
            return 'saved', note

    @staticmethod
    def _read_search(connection, workspace_id, search_id):
        row = connection.execute("""SELECT * FROM workspace_search_history WHERE workspace_id = ? AND search_id = ?""",
                                 (str(workspace_id), str(search_id))).fetchone()
        if row is None:
            raise InvalidPaperState("Search does not belong to this Research Workspace")
        return row

    @staticmethod
    def _history(row) -> SearchHistory:
        def time(column):
            value = row[column]
            if value is None:
                return None
            parsed = datetime.fromisoformat(value)
            if parsed.utcoffset() is None:
                raise ValueError("Search execution times require a timezone")
            return parsed

        try:
            query = json.loads(row["query"])
            if not isinstance(query, dict):
                raise ValueError("Search query facts must be an object")
            relation_count = None
            if query.get('query_type') in ('citation', 'related'):
                execution = json.loads(row["execution"])
                relation_count = execution.get('relation_count') if isinstance(execution, dict) else None
            if relation_count is not None and (type(relation_count) is not int or relation_count < 0):
                raise ValueError("Invalid relation count")
            return SearchHistory(UUID(row["search_id"]), UUID(row["workspace_id"]), query,
                time("started_at"), time("ended_at"), row["reason"], row["issue"], row["retrieved_count"],
                row["matched_count"], row["identified_count"], row["new_count"], relation_count)
        except ValueError as error:
            raise PaperDatabaseCorrupt("Invalid saved Search History") from error

    def start_search(self, workspace_id: UUID, query: dict) -> UUID:
        if not isinstance(query, dict):
            raise ValueError("Search query facts must be an object")
        payload = json.dumps(query, allow_nan=False, separators=(",", ":"))
        execution = '{"relation_count":0}' if query.get('query_type') in ('citation', 'related') else '{}'
        search_id = uuid4()
        with self._database.transaction(write=True) as connection:
            self._read_workspace(connection, workspace_id, require_active=True)
            connection.execute("""INSERT INTO workspace_search_history
                (search_id, workspace_id, query, execution, started_at) VALUES (?, ?, ?, ?, ?)""",
                (str(search_id), str(workspace_id), payload, execution, _now()))
            self._workspace_changed(connection, workspace_id)
        return search_id

    def get_search_history(self, workspace_id: UUID, search_id: UUID) -> SearchHistory:
        with self._database.transaction() as connection:
            return self._history(self._read_search(connection, workspace_id, search_id))

    def list_search_history(self, workspace_id: UUID, *, limit: int | None = 50, offset: int = 0) -> tuple[SearchHistory, ...]:
        pagination = sqlite_page(limit, offset)
        with self._database.transaction() as connection:
            self._read_workspace(connection, workspace_id)
            return tuple(self._history(row) for row in connection.execute("""SELECT * FROM workspace_search_history
                WHERE workspace_id = ? ORDER BY rowid DESC LIMIT ? OFFSET ?""", (str(workspace_id), *pagination)))

    def finish_search(self, workspace_id: UUID, search_id: UUID, *, reason: str = "completed",
                      matched_count=_UNOBSERVED, issue: str | None = None) -> SearchHistory:
        reason = _issue(reason)
        if (not reason or matched_count is not _UNOBSERVED and matched_count is not None
                and (type(matched_count) is not int or matched_count < 0)):
            raise ValueError("Invalid Search result counts or end reason")
        with self._database.transaction(write=True) as connection:
            row = self._read_search(connection, workspace_id, search_id)
            if row["ended_at"] is not None:
                return self._history(row)
            if matched_count is _UNOBSERVED:
                matched_count = row["matched_count"]
            connection.execute("""UPDATE workspace_search_history SET ended_at = ?, reason = ?, issue = ?,
                matched_count = ? WHERE search_id = ?""",
                (_now(), reason, _join_issues(row["issue"], issue), matched_count, str(search_id)))
            self._workspace_changed(connection, workspace_id)
            return self._history(self._read_search(connection, workspace_id, search_id))

    @staticmethod
    def _end_searches(connection, reason, workspace_id=None):
        where = " AND workspace_id = ?" if workspace_id is not None else ""
        arguments = (_now(), reason, str(workspace_id)) if workspace_id is not None else (_now(), reason)
        return {UUID(row[0]) for row in connection.execute(
            """UPDATE workspace_search_history SET ended_at = ?, reason = ? WHERE started_at IS NOT NULL
            AND ended_at IS NULL""" + where + " RETURNING workspace_id", arguments)}

    def interrupt_searches(self) -> tuple[UUID, ...]:
        """Settle unfinished searches from the previous owned Repository lifetime."""
        with self._database.transaction(write=True) as connection:
            affected = tuple(sorted(self._end_searches(connection, "interrupted")))
            for workspace_id in affected:
                self._workspace_changed(connection, workspace_id)
            return affected

    def reset_staging(self, workspace_id: UUID) -> int:
        with self._database.transaction(write=True) as connection:
            self._read_workspace(connection, workspace_id, require_active=True)
            stopped = self._end_searches(connection, "staging_reset", workspace_id)
            removed_relationships = connection.execute("""DELETE FROM search_history_result AS result WHERE search_id IN (
                SELECT search_id FROM workspace_search_history WHERE workspace_id = :workspace)
                AND admitted = 0 AND NOT EXISTS (SELECT 1 FROM workspace_exclusion AS exclusion
                    WHERE exclusion.workspace_id = :workspace AND exclusion.exclusion_id = result.exclusion_id)""",
                dict(workspace=str(workspace_id))).rowcount
            released_relationships = connection.execute("""UPDATE search_history_result SET staging_id = NULL
                WHERE staging_id IS NOT NULL AND search_id IN (
                    SELECT search_id FROM workspace_search_history WHERE workspace_id = ?)""",
                (str(workspace_id),)).rowcount
            removed = connection.execute("DELETE FROM workspace_staging WHERE workspace_id = ?",
                                         (str(workspace_id),)).rowcount
            if removed or stopped or removed_relationships or released_relationships:
                self._workspace_changed(connection, workspace_id)
            return removed

    def save_search_batch(self, workspace_id: UUID, search_id: UUID, rows: tuple[SearchCandidate, ...], *,
                          retrieved_count: int, matched_count: int | None = None,
                          issue: str | None = None, relation_count: int | None = None,
                          completion_changes=None) -> SearchHistory:
        if (type(retrieved_count) is not int or retrieved_count < 0 or len(rows) > retrieved_count
                or matched_count is not None and (type(matched_count) is not int or matched_count < 0)
                or relation_count is not None and (type(relation_count) is not int or relation_count < 0)):
            raise ValueError("Invalid Search batch counts")
        prepared = []
        for row in rows:
            identities = tuple(sorted(set(_identities(row.direct_ids) + _extra_identities(row.additional_identities))))
            if identities:
                metadata = PaperMetadata.model_validate(row.metadata) if row.metadata is not None else None
                prepared.append((identities, metadata, row.titleless_evidence))
        with self._version_write() as connection:
            history = self._read_search(connection, workspace_id, search_id)
            if history["started_at"] is None or history["ended_at"] is not None:
                raise StaleWriteError("This Search no longer has authority to save batches")
            self._read_workspace(connection, workspace_id, require_active=True)
            workspace_key, search_key = str(workspace_id), str(search_id)
            new_count = identified_count = 0
            batch_issue = _join_issues(history["issue"], issue)
            for identities, metadata, titleless in prepared:
                evidence = metadata or titleless
                kind = evidence.publication_type if evidence is not None else None
                source = evidence.source_identity if evidence is not None else None
                staging, known = self._related_staging(connection, workspace_key, identities, kind, source)
                try:
                    owner = self._match(connection, known)
                    try:
                        owner = self._saved_relation_owner(connection, _publication_identities(identities), metadata, owner)
                    except IdentityConflict as error:
                        if owner is None:
                            raise
                        batch_issue = _join_issues(batch_issue, str(error))
                    previous = self._paper_identities(connection, owner) if owner is not None else ()
                    known.update(previous)
                    combined = set(identities)
                    verified = combined.union(previous)
                    for row in staging:
                        prior = self._staging_identities(connection, workspace_key, row["staging_id"])
                        quarantined = row["quarantined"] and not set(identities).issubset(previous)
                        preprint_versions = kind == row["publication_type"] == "preprint"
                        if quarantined or not row["quarantined"] and self._conflicting_claims(
                                prior, combined, verified, preprint_versions=preprint_versions):
                            raise IdentityConflict("Conflicting direct identities for a staged record")
                        if not row["quarantined"]:
                            combined.update(prior)
                    if self._conflicting_anchors(previous, identities, previous, namespaces={"wos"}):
                        raise IdentityConflict("Conflicting direct identifiers for a WoS record")
                    if any(self._different_publication_families(kind, row["publication_type"])
                           and _publication_identities(self._staging_identities(connection, workspace_key, row["staging_id"]))
                           and not set(_publication_identities(identities)).intersection(previous)
                           for row in staging):
                        batch_issue = _join_issues(batch_issue, "Conflicting preprint and formal publication identities")
                        continue
                    exclusions = self._exclusion_ids(connection, workspace_id, _publication_identities(known) or known)
                    if len(exclusions) > 1:
                        raise IdentityConflict("Direct identities match different Workspace exclusions")
                except IdentityConflict as error:
                    self._quarantine_staging(connection, staging)
                    batch_issue = _join_issues(batch_issue, str(error))
                    continue
                blocked_staging = any(row["quarantined"] for row in staging)
                staging = tuple(row for row in staging if not row["quarantined"])
                exclusion = next(iter(exclusions), None)
                if exclusion is None and titleless is not None:
                    saved_title = self._search_match_title(connection, owner, staging)
                    if saved_title is not None:
                        metadata = SearchCandidate.normalize_evidence(titleless.model_copy(update={"title": saved_title}))
                if exclusion is None and metadata is not None:
                    try:
                        self._require_discovery_targets(metadata.discovery_facts, known)
                    except IdentityConflict:
                        batch_issue = _join_issues(batch_issue, "Provider discovery facts could not be matched to their direct identities")
                        continue
                before = self._read_version_paper(connection, owner) if completion_changes is not None and owner else None
                try:
                    updated = owner is not None and self._update_search_paper(
                        connection, owner, previous, known, metadata if exclusion is None or
                        self._paper_family_conflict(connection, owner, kind) else None)
                except IdentityConflict as error:
                    batch_issue = _join_issues(batch_issue, str(error))
                    continue
                if before is not None:
                    after = self._read_version_paper(connection, owner)
                    saved = completion_changes.get(owner)
                    completion_changes[owner] = (saved[0] if saved else before, after)
                if updated:
                    refreshed, _ = self._related_staging(connection, workspace_key, identities, kind, source)
                    blocked_staging = blocked_staging or any(row["quarantined"] for row in refreshed)
                    staging = tuple(row for row in refreshed if not row["quarantined"])
                if exclusion is not None and self._extend_exclusion(connection, workspace_key, exclusion, known):
                    self._note_excluded_results(connection, workspace_key, exclusion, known)
                formal = owner is not None and self._has_membership(connection, workspace_id, owner)
                stage_id, created, title = None, False, metadata.title if metadata is not None else None
                primary = self._primary(ExternalIds(), known)
                if formal or exclusion is not None:
                    self._discard_staging(connection, staging, paper_id=owner, exclusion_id=exclusion, admitted=formal)
                elif not blocked_staging and (staging or metadata is not None or owner is not None):
                    stage_id, created, title = self._save_staging(
                        connection, workspace_key, staging, owner, known, primary, metadata)
                new_count += created
                identified_count += self._remember_search_result(connection, search_key,
                    _publication_identities(known) or known, primary,
                    title=title, staging_id=stage_id, paper_id=owner, exclusion_id=exclusion, created=created, admitted=formal,
                    identified=stage_id is not None or owner is not None or exclusion is not None)

            connection.execute("""UPDATE workspace_search_history SET retrieved_count = retrieved_count + ?,
                matched_count = coalesce(?, matched_count), identified_count = identified_count + ?,
                new_count = new_count + ?, issue = ?, execution = CASE WHEN ? IS NULL THEN execution ELSE
                    json_set(execution, '$.relation_count', coalesce(json_extract(execution, '$.relation_count'), 0) + ?)
                    END WHERE search_id = ?""",
                (retrieved_count, matched_count, identified_count, new_count, batch_issue, relation_count, relation_count, search_key))
            self._workspace_changed(connection, workspace_id)
            return self._history(self._read_search(connection, workspace_id, search_id))

    @staticmethod
    def _paper_identities(connection, paper_id):
        return tuple(DirectIdentity(*row) for row in connection.execute("""SELECT namespace, normalized_value
            FROM paper_identities WHERE paper_id = ? ORDER BY namespace, normalized_value""", (str(paper_id),)))

    @staticmethod
    def _staging_identities(connection, workspace_key, staging_id):
        row = connection.execute("SELECT identities FROM workspace_staging WHERE workspace_id = ? AND staging_id = ?",
                                 (workspace_key, staging_id)).fetchone()
        if row is None:
            return ()
        identities = tuple(sorted(DirectIdentity(*key) for key in json.loads(row["identities"])))
        return _publication_identities(identities) or identities

    @staticmethod
    def _staging_alias_matches(connection, workspace_key, identity):
        if identity.namespace == "openalex":
            # Several Work-only candidates can share this discovery key.
            aliases = "CROSS JOIN json_each(s.identities) AS i"
            match = """json_extract(s.identities, '$[0][0]') = 'openalex'
                AND json_extract(i.value, '$[0]') = ? AND json_extract(i.value, '$[1]') = ?"""
        else:
            aliases = "JOIN workspace_staging_identity AS i USING (workspace_id, staging_id)"
            match = "i.namespace = ? AND i.normalized_value = ?"
        return connection.execute(f"""SELECT s.staging_id, s.rowid, s.quarantined,
            json_extract(s.metadata, '$.publication_type') AS publication_type,
            coalesce(json_extract(s.metadata, '$.source_identity.source_id'),
                json_extract(s.metadata, '$.source_identity.openalex_source_id')) AS source_id
            FROM workspace_staging AS s {aliases} WHERE s.workspace_id = ? AND {match}""",
            (workspace_key, identity.namespace, identity.value))

    def _related_staging(self, connection, workspace_key, identities, publication_type, source):
        known = set(identities)
        formal = {"journal", "conference"}
        source_id = (source.source_id if isinstance(source, OpenAlexSource)
                     else source.openalex_source_id if isinstance(source, SerialSource) else None)
        stages = {}
        inspected = set()
        owners = set()
        while known - inspected:
            for identity in known - inspected:
                inspected.add(identity)
                matches = self._staging_alias_matches(connection, workspace_key, identity).fetchall()
                if identity.namespace == "openalex":
                    matches = [row for row in matches if not (
                        publication_type in formal and row["publication_type"] in formal
                        and (publication_type != row["publication_type"] or (
                            source_id is not None and row["source_id"] is not None and source_id != row["source_id"])))]
                    if len(matches) > 1:
                        same_source = [row for row in matches
                            if (row["publication_type"], row["source_id"]) == (publication_type, source_id)]
                        matches = same_source if len(same_source) == 1 else ()
                for row in matches:
                    if row["staging_id"] not in stages:
                        stages[row["staging_id"]] = row
                        if not row["quarantined"]:
                            known.update(self._staging_identities(connection, workspace_key, row["staging_id"]))
                owner = connection.execute("""SELECT paper_id FROM paper_identities
                    WHERE namespace = ? AND normalized_value = ?""", (identity.namespace, identity.value)).fetchone()
                if owner is not None and owner[0] not in owners:
                    owners.add(owner[0])
                    known.update(self._paper_identities(connection, owner[0]))
        return tuple(sorted(stages.values(), key=lambda row: row["rowid"])), known

    @staticmethod
    def _different_publication_families(left, right):
        return bool(left and right and (left == "preprint") != (right == "preprint"))

    def _paper_family_conflict(self, connection, paper_id, kind, identities=()):
        if paper_id is None or kind is None:
            return False
        paper = self._read_version_paper(connection, paper_id)
        return (self._different_publication_families(kind, paper.metadata.effective_publication_type)
                and not (kind == "preprint" and set(identities).intersection(paper.metadata.preprint_identities)))

    @staticmethod
    def _conflicting_anchors(prior, incoming, verified, *, namespaces=None):
        shared = set(prior).intersection(incoming)
        if not shared or namespaces is not None and not any(identity.namespace in namespaces for identity in shared):
            return False
        return PaperRepository._conflicting_claims(prior, incoming, verified)

    @staticmethod
    def _conflicting_claims(prior, incoming, verified, *, preprint_versions=False):
        for namespace in ("doi", "pmid"):
            left = {key for key in prior if key.namespace == namespace}
            right = {key for key in incoming if key.namespace == namespace}
            if left and right and left.isdisjoint(right) and not left.union(right).issubset(verified):
                if namespace == "doi" and preprint_versions:
                    old = {key for key in prior if key.namespace == "europe_pmc" and key.value.startswith("PPR:")}
                    new = {key for key in incoming if key.namespace == "europe_pmc" and key.value.startswith("PPR:")}
                    if old & new and len(old | new) > 1:
                        continue  # Direct aliases of an explicit native version family can have different DOIs.
                return True
        return False

    @staticmethod
    def _quarantine_staging(connection, staging):
        connection.executemany("UPDATE workspace_staging SET quarantined = 1 WHERE staging_id = ? AND quarantined = 0",
                               [(row["staging_id"],) for row in staging])

    @staticmethod
    def _search_match_title(connection, paper_id, staging):
        if paper_id is not None:
            row = connection.execute("SELECT json_extract(payload, '$.title') FROM paper_metadata WHERE paper_id = ?",
                                     (str(paper_id),)).fetchone()
        elif staging:
            row = connection.execute("SELECT json_extract(metadata, '$.title') FROM workspace_staging WHERE staging_id = ?",
                                     (staging[0]["staging_id"],)).fetchone()
        else:
            return None
        if row is None:
            raise PaperDatabaseCorrupt("Matched literature lacks saved metadata")
        return row[0]

    @staticmethod
    def _target_keys(paper):
        return _identity_keys(paper.target_identities)

    def _saved_relation_owner(self, connection, identities, metadata, direct_owner):
        if not identities or metadata is None or metadata.effective_publication_type is None:
            return direct_owner
        keys = _identity_keys(identities)
        outgoing = tuple(DirectIdentity(*key) for group in native_version_links(metadata, keys) for key in group)
        candidates = {UUID(value) for value in self._identity_owners(connection, outgoing)}
        candidates.update(self._incoming_version_sources(connection, keys))
        owners = {direct_owner} if direct_owner is not None else set()
        incoming_preprint = metadata.effective_publication_type == "preprint"
        for paper_id in candidates - owners:
            paper = self._read_version_paper(connection, paper_id)
            if self._different_publication_families(metadata.effective_publication_type, paper.metadata.effective_publication_type):
                saved_keys = self._target_keys(paper)
                if incoming_preprint:
                    pair = metadata, keys, paper.metadata, saved_keys
                else:
                    pair = paper.metadata, saved_keys, metadata, keys
                if qualified_version_link(*pair):
                    owners.add(paper_id)
        if len(owners) > 1:
            raise IdentityConflict("Conflicting version evidence names two saved Papers")
        return next(iter(owners), None)

    def _write_paired_version(self, connection, paper, identities, metadata):
        """Recheck both concrete versions inside the same write transaction."""
        identities = _publication_identities(identities)
        incoming_keys, saved_keys = _identity_keys(identities), self._target_keys(paper)
        incoming_preprint = metadata.effective_publication_type == "preprint"
        known_preprint = incoming_preprint and bool(incoming_keys & _identity_keys(paper.metadata.preprint_identities))
        if incoming_preprint:
            pair = metadata, incoming_keys, paper.metadata, saved_keys
            formal, preprint = paper.metadata, metadata
            preprint_ids = identities
            preprint_primary = self._primary(ExternalIds(), identities) if identities else None
        else:
            pair = paper.metadata, saved_keys, metadata, incoming_keys
            formal, preprint = metadata, paper.metadata
            preprint_ids = paper.identities
            preprint_primary = paper.primary_identity
        if not known_preprint and not qualified_version_link(*pair):
            raise IdentityConflict("Preprint and formal publication identities lack qualifying evidence")
        if incoming_preprint:
            claims = native_version_links(metadata, incoming_keys)
            if claims and not all(claim & saved_keys for claim in claims):
                raise IdentityConflict("Preprint claims a competing formal publication")
        owner = self._match(connection, identities)
        if owner is not None and owner != paper.id:
            raise IdentityConflict("Conflicting version evidence names two saved Papers")
        formal_ids = paper.target_identities if incoming_preprint else identities
        merged = _merge_publication_versions(formal, preprint, preprint_primary, preprint_ids, formal_ids)
        added = set((*identities, *merged.preprint_identities)).difference(paper.identities)
        if not added and merged == paper.metadata:
            return paper
        self._require_discovery_targets(formal.discovery_facts,
            identities if not incoming_preprint else set(paper.identities) - set(paper.metadata.preprint_identities))
        self._before_version_write(connection, paper.id, identities=added, metadata=merged)
        connection.execute("UPDATE paper_metadata SET payload = ? WHERE paper_id = ?",
                           (merged.model_dump_json(), str(paper.id)))
        if not incoming_preprint:
            primary = self._primary(ExternalIds(), identities)
            connection.execute("""UPDATE paper_projection SET primary_namespace = ?, primary_value = ?
                WHERE paper_id = ?""", (primary.namespace, primary.value, str(paper.id)))
        self._add_identities(connection, paper.id, added)
        self._changed(connection, paper.id)
        return self._read(connection, paper.id)

    def _update_search_paper(self, connection, paper_id, previous, identities, metadata):
        if metadata is not None:
            paper = self._read_version_paper(connection, paper_id)
            if self._different_publication_families(paper.metadata.effective_publication_type, metadata.effective_publication_type):
                separate = tuple(item for item in identities if item not in previous
                    or item in paper.metadata.preprint_identities)
                self._write_paired_version(connection, paper, separate, metadata)
                return True
        added = set(_publication_identities(identities)).difference(previous)
        updated = None
        versions_changed = False
        if metadata is not None:
            row = connection.execute("""SELECT payload, abstract_generation FROM paper_metadata
                WHERE paper_id = ?""", (str(paper_id),)).fetchone()
            if row is None:
                raise PaperDatabaseCorrupt("Paper metadata is missing")
            saved = self._literature_metadata(row["payload"])
            merged = _merge_search_metadata(saved, metadata, allow_abstract=row["abstract_generation"] == 1)
            if saved != merged:
                updated = merged
                versions_changed = _version_inputs(saved) != _version_inputs(merged)
        if added or versions_changed:
            self._before_version_write(connection, paper_id, identities=added, metadata=updated)
        if updated is not None:
            connection.execute("UPDATE paper_metadata SET payload = ? WHERE paper_id = ?",
                               (updated.model_dump_json(), str(paper_id)))
        if added:
            self._add_identities(connection, paper_id, added)
        if added or updated is not None:
            self._changed(connection, paper_id)
        return bool(added)

    @staticmethod
    def _extend_exclusion(connection, workspace_key, exclusion_id, identities):
        return connection.executemany("INSERT OR IGNORE INTO workspace_exclusion_identity VALUES (?, ?, ?, ?)",
            [(workspace_key, item.namespace, item.value, str(exclusion_id)) for item in identities]).rowcount

    @staticmethod
    def _has_membership(connection, workspace_id, paper_id):
        return connection.execute("SELECT 1 FROM workspace_membership WHERE workspace_id = ? AND paper_id = ?",
                                  (str(workspace_id), str(paper_id))).fetchone() is not None

    @staticmethod
    def _literature_metadata(payload):
        try:
            return PaperMetadata.model_validate_json(payload)
        except ValueError as error:
            raise PaperDatabaseCorrupt("Invalid saved literature metadata") from error

    def _save_staging(self, connection, workspace_key, stages, owner, identities, primary, metadata):
        staging_id = stages[0]["staging_id"] if stages else str(uuid4())
        aliases = _aliases_json(identities, primary)
        paper_key = str(owner) if owner is not None else None
        saved = None
        publication_ids = _publication_identities(identities)
        for stage in stages:
            if metadata is not None and publication_ids and not _publication_identities(
                    self._staging_identities(connection, workspace_key, stage["staging_id"])):
                continue
            payload = connection.execute("SELECT metadata FROM workspace_staging WHERE staging_id = ?",
                                         (stage["staging_id"],)).fetchone()[0]
            stage_metadata = self._literature_metadata(payload)
            saved = stage_metadata if saved is None else _merge_search_metadata(saved, stage_metadata)
        if metadata is not None:
            saved = _merge_search_metadata(saved, metadata) if saved is not None else self._new_metadata(metadata)
        if saved is None:
            payload = connection.execute("SELECT payload FROM paper_metadata WHERE paper_id = ?", (paper_key,)).fetchone()
            if payload is None:
                raise PaperDatabaseCorrupt("Paper metadata is missing")
            saved = self._literature_metadata(payload[0])
        payload = saved.model_dump_json()
        if stages:
            for stage in stages[1:]:
                old_id = stage["staging_id"]
                connection.execute("UPDATE search_history_result SET staging_id = ? WHERE staging_id = ?", (staging_id, old_id))
                connection.execute("DELETE FROM workspace_staging WHERE staging_id = ?", (old_id,))
            connection.execute("""UPDATE workspace_staging SET identities = ?, metadata = ?, suggested_paper_id = ?
                WHERE staging_id = ? AND (identities IS NOT ? OR metadata IS NOT ? OR suggested_paper_id IS NOT ?)""",
                (aliases, payload, paper_key, staging_id, aliases, payload, paper_key))
        else:
            connection.execute("""INSERT INTO workspace_staging
                (staging_id, workspace_id, identities, metadata, suggested_paper_id) VALUES (?, ?, ?, ?, ?)""",
                (staging_id, workspace_key, aliases, payload, paper_key))
        if publication_ids:
            connection.execute("DELETE FROM workspace_staging_identity WHERE staging_id = ? AND namespace = 'openalex'",
                               (staging_id,))
        connection.executemany("INSERT OR IGNORE INTO workspace_staging_identity VALUES (?, ?, ?, ?)",
            [(workspace_key, item.namespace, item.value, staging_id) for item in publication_ids])
        return staging_id, not stages, saved.title

    @staticmethod
    def _discard_staging(connection, stages, *, paper_id=None, exclusion_id=None, admitted=False):
        paper_key = str(paper_id) if paper_id is not None else None
        for row in stages:
            stage = row["staging_id"]
            connection.execute("""UPDATE search_history_result SET paper_id = coalesce(?, paper_id),
                exclusion_id = coalesce(?, exclusion_id), admitted = max(admitted, ?) WHERE staging_id = ?""",
                (paper_key, exclusion_id, admitted, stage))
            connection.execute("DELETE FROM workspace_staging WHERE staging_id = ?", (stage,))

    @staticmethod
    def _remember_search_result(connection, search_key, identities, primary, *, title, staging_id, paper_id, exclusion_id,
                                created, admitted, identified):
        positions = {row[0] for key in identities for row in connection.execute("""SELECT position
            FROM search_history_result_identity WHERE search_id = ? AND namespace = ? AND normalized_value = ?""",
            (search_key, key.namespace, key.value))}
        paper_key = str(paper_id) if paper_id is not None else None
        previous_identified = 0
        if positions:
            position = min(positions)
            known = set(identities)
            for previous in sorted(positions):
                row = connection.execute("""SELECT title, staging_id, created_new, admitted, identified FROM search_history_result
                    WHERE search_id = ? AND position = ?""", (search_key, previous)).fetchone()
                title = title or row["title"]
                staging_id = staging_id or row["staging_id"]
                created = created or row["created_new"]
                admitted = admitted or row["admitted"]
                previous_identified += row["identified"]
                identified = identified or row["identified"]
                known.update(DirectIdentity(*key) for key in connection.execute("""SELECT namespace, normalized_value
                    FROM search_history_result_identity WHERE search_id = ? AND position = ?""", (search_key, previous)))
                if previous != position:
                    connection.execute("DELETE FROM search_history_result WHERE search_id = ? AND position = ?",
                                       (search_key, previous))
            identities = known
            connection.execute("""UPDATE search_history_result SET identities = ?, title = ?, staging_id = ?,
                paper_id = ?, exclusion_id = ?, created_new = ?, admitted = ?, identified = ? WHERE search_id = ? AND position = ?""",
                (_aliases_json(identities, primary), title, staging_id, paper_key, exclusion_id, created, admitted, identified,
                 search_key, position))
        else:
            position = connection.execute("""SELECT coalesce(max(position), -1) + 1 FROM search_history_result
                WHERE search_id = ?""", (search_key,)).fetchone()[0]
            connection.execute("""INSERT INTO search_history_result (search_id, position, identities, title, staging_id,
                paper_id, exclusion_id, created_new, admitted, identified) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (search_key, position, _aliases_json(identities, primary), title, staging_id, paper_key, exclusion_id,
                 created, admitted, identified))
        connection.executemany("INSERT OR IGNORE INTO search_history_result_identity VALUES (?, ?, ?, ?)",
            [(search_key, key.namespace, key.value, position) for key in identities])
        return int(identified) - previous_identified

    @staticmethod
    def _literature_summary(row):
        def key(column):
            return UUID(row[column]) if row[column] is not None else None

        try:
            identity = DirectIdentity(row["primary_namespace"], row["primary_value"]) if row["primary_namespace"] else None
            fields = (key("staging_id"), key("paper_id"), row["title"], row["source_name"],
                      row["publication_date"], identity, row["state"], key("exclusion_id"))
            availability = asdict(_saved_availability(row))
            if "abstract" in row.keys():
                return LiteratureAbstractSummary(*fields, abstract=row["abstract"], **availability)
            return LiteratureSummary(*fields, **availability)
        except ValueError as error:
            raise PaperDatabaseCorrupt("Invalid saved literature summary") from error

    def library_source_facts(self, *, expected_revision=None):
        """Read the bibliography needed by the Source directory at one Repository revision."""
        with self._database.transaction() as connection:
            if expected_revision is not None:
                revision = connection.execute("SELECT revision FROM repository_state WHERE singleton = 1").fetchone()[0]
                if revision != expected_revision:
                    raise StaleWriteError("Paper sources changed during the Repository read")
            return tuple(self._library_source_facts(connection))

    @staticmethod
    def _library_source_facts(connection):
        return connection.execute("""SELECT paper_id,
            coalesce(json_extract(payload, '$.source_name'), json_extract(payload, '$.journal'),
                     json_extract(payload, '$.conference')) AS name,
            coalesce(json_extract(payload, '$.source_type'), json_extract(payload, '$.publication_type')) AS source_type,
            json_extract(payload, '$.source_identity') AS identity,
            json_extract(payload, '$.journal_issns') AS issns
            FROM paper_metadata ORDER BY rowid""")

    def list_library(self, *, limit: int | None = 50, offset: int = 0, include_abstract=False,
                     select_source_papers=None) -> tuple[LiteratureSummary, ...]:
        pagination = sqlite_page(limit, offset)
        abstract = _abstract_summary('m.payload', include_abstract)
        with self._database.transaction() as connection:
            where, parameters = '', pagination
            if select_source_papers is not None:
                paper_ids = select_source_papers(self._library_source_facts(connection))
                if not paper_ids:
                    return ()
                where = 'WHERE p.paper_id IN (SELECT value FROM json_each(?))'
                parameters = (json.dumps(paper_ids), *pagination)
            return tuple(self._literature_summary(row) for row in connection.execute(f"""SELECT {_PAPER_SUMMARY},
                'shared' AS state{abstract} FROM paper_projection AS p {_PAPER_SUMMARY_JOINS}
                {where} ORDER BY p.rowid DESC LIMIT ? OFFSET ?""", parameters))

    def _staging_page(self, connection, workspace_id, limit, offset, *, include_abstract):
        abstract = _abstract_summary(_STAGING_BIBLIOGRAPHY, include_abstract)
        return tuple(self._literature_summary(row) for row in connection.execute(f"""SELECT {_STAGING_SUMMARY}{abstract}
            {_STAGING_SUMMARY_FROM} WHERE s.workspace_id = ? AND s.quarantined = 0
            ORDER BY s.rowid DESC LIMIT ? OFFSET ?""", (str(workspace_id), limit, offset)))

    def list_staging(self, workspace_id: UUID, *, limit: int | None = 50, offset: int = 0, include_abstract=False) -> tuple[LiteratureSummary, ...]:
        pagination = sqlite_page(limit, offset)
        with self._database.transaction() as connection:
            self._read_workspace(connection, workspace_id)
            return self._staging_page(connection, workspace_id, *pagination, include_abstract=include_abstract)

    def list_workspace_papers(self, workspace_id: UUID, *, limit: int | None = 50, offset: int = 0, include_abstract=False) -> tuple[LiteratureSummary, ...]:
        pagination = sqlite_page(limit, offset)
        abstract = _abstract_summary("m.payload", include_abstract)
        with self._database.transaction() as connection:
            self._read_workspace(connection, workspace_id)
            return tuple(self._literature_summary(row) for row in connection.execute(f"""SELECT {_PAPER_SUMMARY},
                'formal' AS state{abstract} FROM workspace_membership AS member JOIN paper_projection AS p USING (paper_id)
                {_PAPER_SUMMARY_JOINS} WHERE member.workspace_id = ? ORDER BY member.rowid DESC LIMIT ? OFFSET ?""",
                (str(workspace_id), *pagination)))

    def list_exclusions(self, workspace_id: UUID, *, limit: int | None = 50, offset: int = 0) -> tuple[WorkspaceExclusion, ...]:
        pagination = sqlite_page(limit, offset)
        with self._database.transaction() as connection:
            self._read_workspace(connection, workspace_id)
            grouped = defaultdict(list)
            for row in connection.execute("""WITH page AS (
                SELECT rowid AS position, workspace_id, exclusion_id, title FROM workspace_exclusion
                WHERE workspace_id = ? ORDER BY rowid DESC LIMIT ? OFFSET ?)
                SELECT exclusion_id, title, namespace, normalized_value FROM page
                JOIN workspace_exclusion_identity USING (workspace_id, exclusion_id)
                ORDER BY position DESC, namespace, normalized_value""", (str(workspace_id), *pagination)):
                grouped[(row[0], row[1])].append(DirectIdentity(row[2], row[3]))
            return tuple(WorkspaceExclusion(UUID(key), title, tuple(identities)) for (key, title), identities in grouped.items())

    def list_search_results(self, workspace_id: UUID, search_id: UUID, *, view: Literal["current", "new"] = "current",
                            limit: int | None = 50, offset: int = 0, include_abstract=False) -> tuple[LiteratureSummary, ...]:
        if view not in {"current", "new"}:
            raise ValueError("Unknown Search History result view")
        limit, offset = sqlite_page(limit, offset)
        abstract = _abstract_summary(f"CASE WHEN e.exclusion_id IS NULL THEN {_STAGING_BIBLIOGRAPHY} END", include_abstract)
        availability = _availability_fields('CASE WHEN e.exclusion_id IS NULL THEN p.paper_id END')
        # Formal admission preserves the Paper reference. Staging IDs survive
        # in History after Reset, but no longer grant access to removed rows.
        with self._database.transaction() as connection:
            self._read_search(connection, workspace_id, search_id)
            return tuple(self._literature_summary(row) for row in connection.execute(f"""
                SELECT CASE WHEN e.exclusion_id IS NULL THEN s.staging_id END AS staging_id,
                    CASE WHEN e.exclusion_id IS NULL THEN p.paper_id END AS paper_id,
                    {_summary_fields('CASE WHEN e.exclusion_id IS NULL THEN coalesce(m.payload, s.metadata) END', 'coalesce(e.title, r.title)')},
                    coalesce(p.primary_namespace, json_extract(r.identities, '$[0][0]')) AS primary_namespace,
                    coalesce(p.primary_value, json_extract(r.identities, '$[0][1]')) AS primary_value,
                    e.exclusion_id, {availability},
                    CASE WHEN e.exclusion_id IS NOT NULL THEN 'excluded' WHEN s.staging_id IS NOT NULL THEN 'staging'
                        WHEN member.paper_id IS NOT NULL THEN 'formal' WHEN p.paper_id IS NOT NULL THEN 'shared'
                        ELSE 'unavailable' END AS state{abstract}
                FROM search_history_result AS r
                LEFT JOIN workspace_staging AS s ON s.staging_id = r.staging_id AND s.workspace_id = :workspace
                LEFT JOIN paper_projection AS p ON p.paper_id = CASE WHEN s.staging_id IS NULL
                    THEN r.paper_id ELSE {_STAGING_OWNER} END
                LEFT JOIN paper_metadata AS m ON m.paper_id = p.paper_id
                {_AVAILABILITY_JOINS}
                LEFT JOIN workspace_exclusion AS saved_exclusion ON saved_exclusion.workspace_id = :workspace
                    AND saved_exclusion.exclusion_id = r.exclusion_id
                LEFT JOIN workspace_exclusion AS e ON e.workspace_id = :workspace AND e.exclusion_id = coalesce(
                    saved_exclusion.exclusion_id, (SELECT min(exclusion.exclusion_id) FROM paper_identities AS alias
                        JOIN workspace_exclusion_identity AS exclusion USING (namespace, normalized_value)
                        WHERE exclusion.workspace_id = :workspace AND alias.paper_id = coalesce(p.paper_id,
                            (SELECT CASE WHEN count(DISTINCT owner.paper_id) = 1 THEN min(owner.paper_id) END
                             FROM search_history_result_identity AS observed
                             JOIN paper_identities AS owner USING (namespace, normalized_value)
                             WHERE observed.search_id = r.search_id AND observed.position = r.position))))
                LEFT JOIN workspace_membership AS member ON member.workspace_id = :workspace AND member.paper_id = p.paper_id
                WHERE r.search_id = :search AND (:is_new = 0 OR r.created_new = 1)
                    AND (s.staging_id IS NULL OR s.quarantined = 0)
                    AND (s.staging_id IS NOT NULL OR p.paper_id IS NOT NULL OR e.exclusion_id IS NOT NULL
                         OR (r.staging_id IS NULL AND r.exclusion_id IS NULL))
                    AND (s.staging_id IS NULL OR NOT EXISTS (SELECT 1 FROM search_history_result AS duplicate
                        WHERE duplicate.search_id = r.search_id AND duplicate.staging_id = r.staging_id
                            AND duplicate.position < r.position AND (:is_new = 0 OR duplicate.created_new = 1)))
                    AND (p.paper_id IS NULL OR s.staging_id IS NOT NULL OR saved_exclusion.exclusion_id IS NOT NULL
                        OR NOT EXISTS (SELECT 1 FROM search_history_result AS duplicate
                            WHERE duplicate.search_id = r.search_id AND duplicate.paper_id = r.paper_id
                                AND duplicate.position < r.position AND (:is_new = 0 OR duplicate.created_new = 1)))
                    AND (e.exclusion_id IS NULL OR NOT EXISTS (SELECT 1 FROM search_history_result AS duplicate
                        WHERE duplicate.search_id = r.search_id AND duplicate.exclusion_id = r.exclusion_id
                            AND duplicate.position < r.position AND (:is_new = 0 OR duplicate.created_new = 1)))
                ORDER BY r.position LIMIT :limit OFFSET :offset""",
                dict(workspace=str(workspace_id), search=str(search_id), is_new=view == "new", limit=limit, offset=offset)))

    def get_literature(self, workspace_id: UUID | None, *, staging_id: UUID | None = None,
                       paper_id: UUID | None = None, include_versions=False) -> LiteratureDetail:
        item = LiteratureRef(staging_id=staging_id, paper_id=paper_id)
        with self._database.transaction() as connection:
            if workspace_id is not None:
                self._read_workspace(connection, workspace_id)
            if item.staging_id is not None:
                row = connection.execute(f"""SELECT {_STAGING_SUMMARY}, s.metadata {_STAGING_SUMMARY_FROM}
                    WHERE s.workspace_id = ? AND s.staging_id = ? AND s.quarantined = 0""",
                    (str(workspace_id), str(item.staging_id))).fetchone()
                if row is None:
                    raise PaperNotFoundError(str(item.staging_id))
                identities = self._staging_identities(connection, str(workspace_id), str(item.staging_id))
                owner = self._match(connection, identities)
                if owner is None:
                    return LiteratureDetail(self._literature_summary(row), self._literature_metadata(row["metadata"]),
                                            identities, None)
                paper_id = owner
            else:
                state = "formal" if self._has_membership(connection, workspace_id, paper_id) else "shared"
                row = connection.execute(f"""SELECT {_PAPER_SUMMARY}, ? AS state FROM paper_projection AS p
                    {_PAPER_SUMMARY_JOINS} WHERE p.paper_id = ?""", (state, str(paper_id))).fetchone()
                if row is None:
                    raise PaperNotFoundError(str(paper_id))
            paper = self._read(connection, paper_id)
            if include_versions:
                paper, = self._project_versions(connection, (paper,))
            return LiteratureDetail(self._literature_summary(row), paper.metadata, paper.identities, paper.material,
                                    paper.version_relations)

    def select_batch(self, workspace_id: UUID, items: tuple[LiteratureRef, ...], *,
                     first_selections: list[UUID] | None = None) -> tuple[ScreeningResult, ...]:
        """Select each item atomically, preserving the result for every requested item."""
        return tuple(self._screen_item(workspace_id, item, exclude=False, first_selections=first_selections)
                     for item in items)

    def exclude_batch(self, workspace_id: UUID, items: tuple[LiteratureRef, ...]) -> tuple[ScreeningResult, ...]:
        return tuple(self._screen_item(workspace_id, item, exclude=True) for item in items)

    def _screen_item(self, workspace_id, item, *, exclude, first_selections=None):
        try:
            with self._version_write() as connection:
                self._read_workspace(connection, workspace_id, require_active=True)
                if item.staging_id is not None:
                    result = self._screen_staged(connection, workspace_id, item, exclude=exclude)
                else:
                    identities = self._paper_identities(connection, item.paper_id)
                    if not identities:
                        raise PaperNotFoundError(str(item.paper_id))
                    result = self._apply_screening(connection, workspace_id, item, item.paper_id, identities, None,
                                                   exclude=exclude)
                first_select = result.status == "selected" and connection.execute(
                    "INSERT OR IGNORE INTO paper_completion_selection(paper_id) VALUES (?)", (str(result.paper_id),)).rowcount
            if first_select and first_selections is not None:
                first_selections.append(result.paper_id)
            return result
        except PaperNotFoundError:
            return ScreeningResult(item, "missing", issue="Literature is no longer available")
        except IdentityConflict:
            return ScreeningResult(item, "conflict", issue="Direct identities conflict")

    def _screen_staged(self, connection, workspace_id, item, *, exclude):
        stage = str(item.staging_id)
        row = connection.execute("""SELECT metadata, quarantined FROM workspace_staging
            WHERE workspace_id = ? AND staging_id = ?""", (str(workspace_id), stage)).fetchone()
        if row is None:
            # A retry can report the existing effect of its earlier submission.
            # Removal or Undo does not grant authority to replay old screening.
            replay = self._screening_replay(connection, workspace_id, item, exclude=exclude)
            if replay is None:
                raise PaperNotFoundError(stage)
            return replay
        if row["quarantined"]:
            raise IdentityConflict("This staged record has conflicting identities")
        identities = self._staging_identities(connection, str(workspace_id), stage)
        if not exclude and not _publication_identities(identities):
            return ScreeningResult(item, "conflict", issue="Select requires a reliable publication or native preprint identity")
        metadata = self._literature_metadata(row["metadata"])
        owner = self._saved_relation_owner(connection, _publication_identities(identities),
                                          metadata, self._match(connection, identities))
        return self._apply_screening(connection, workspace_id, item, owner, identities, metadata, exclude=exclude)

    @staticmethod
    def _screening_replay(connection, workspace_id, item, *, exclude):
        row = connection.execute("""SELECT result.paper_id, result.exclusion_id FROM search_history_result AS result
            JOIN workspace_search_history AS history USING (search_id)
            LEFT JOIN workspace_membership AS member ON member.workspace_id = history.workspace_id
                AND member.paper_id = result.paper_id
            LEFT JOIN workspace_exclusion AS exclusion ON exclusion.workspace_id = history.workspace_id
                AND exclusion.exclusion_id = result.exclusion_id
            WHERE history.workspace_id = :workspace AND result.staging_id = :staging
                AND CASE WHEN :exclude THEN exclusion.exclusion_id IS NOT NULL ELSE member.paper_id IS NOT NULL END
            LIMIT 1""", dict(workspace=str(workspace_id), staging=str(item.staging_id), exclude=exclude)).fetchone()
        if row is None:
            return None
        return ScreeningResult(item, "unchanged", UUID(row[0]) if row[0] else None,
                               UUID(row[1]) if exclude and row[1] else None)

    def _select_staged_versions(self, connection, workspace_id, identities, metadata):
        """Use qualified staged evidence, including a counterpart already saved elsewhere."""
        role = metadata.effective_publication_type
        if role is None:
            return identities, metadata, None
        workspace_key = str(workspace_id)
        keys = _identity_keys(identities)
        outgoing = set().union(*native_version_links(metadata, keys))
        candidates = {}
        for namespace, value in outgoing:
            candidates.update((row["staging_id"], row["metadata"]) for row in connection.execute("""
                SELECT s.staging_id, s.metadata FROM workspace_staging AS s
                JOIN workspace_staging_identity AS i USING (workspace_id, staging_id)
                WHERE s.workspace_id = ? AND s.quarantined = 0 AND i.namespace = ? AND i.normalized_value = ?""",
                (workspace_key, namespace, value)))
        # The other staged version can carry the only native assertion.
        for row in connection.execute("""SELECT staging_id, metadata FROM workspace_staging
            WHERE workspace_id = ? AND quarantined = 0 AND
            (CASE WHEN ? THEN json_extract(metadata, '$.publication_type') IN ('journal', 'conference')
             ELSE json_extract(metadata, '$.publication_type') = 'preprint' END)
            AND (json_array_length(metadata, '$.preprint_relations') > 0
                 OR json_array_length(metadata, '$.associations') > 0)""", (workspace_key, role == "preprint")):
            candidates.setdefault(row["staging_id"], row["metadata"])
        matches = []
        for stage, payload in candidates.items():
            peer = self._literature_metadata(payload)
            if not self._different_publication_families(role, peer.effective_publication_type):
                continue
            peer_ids = _publication_identities(self._staging_identities(connection, workspace_key, stage))
            if not peer_ids:
                continue
            peer_keys = _identity_keys(peer_ids)
            if role == "preprint":
                pair = metadata, keys, peer, peer_keys
            else:
                pair = peer, peer_keys, metadata, keys
            if not qualified_version_link(*pair):
                continue
            peer_owner = self._match(connection, peer_ids)
            saved_peer = self._read_version_paper(connection, peer_owner) if peer_owner is not None else None
            if saved_peer is not None:
                saved_ids = saved_peer.target_identities
                # A preprint alias of a different formal publication supplies no ownership of this version.
                if not saved_ids.intersection(peer_ids) or self._different_publication_families(
                        saved_peer.metadata.effective_publication_type, peer.effective_publication_type):
                    continue
                if self._conflicting_claims(saved_ids, peer_ids, saved_ids,
                        preprint_versions=peer.effective_publication_type == "preprint"):
                    raise IdentityConflict("A saved Paper contradicts the staged counterpart identities")
            matches.append((peer_ids, peer, saved_peer))
        if len(matches) > 1 and role == "preprint":
            raise IdentityConflict("Staged preprint matches competing formal publications")
        owned = [match for match in matches if match[2] is not None]
        if len({match[2].id for match in owned}) > 1:
            raise IdentityConflict("Staged version evidence names two saved Papers")
        counterpart = owned[0] if owned else None
        selected = identities
        for peer_ids, peer, saved_peer in matches:
            if saved_peer is not None:
                continue
            if role == "preprint":
                preprint_primary = self._primary(ExternalIds(), identities)
                metadata = _merge_publication_versions(peer, metadata, preprint_primary, identities, peer_ids)
            else:
                preprint_primary = self._primary(ExternalIds(), peer_ids)
                metadata = _merge_publication_versions(metadata, peer, preprint_primary, peer_ids, identities)
            identities = tuple(sorted(set(identities).union(peer_ids)))
        # Pairing with a saved counterpart requires the selected version's own direct identities.
        return (selected if counterpart is not None else identities), metadata, counterpart

    def _apply_screening(self, connection, workspace_id, item, owner, identities, metadata, *, exclude):
        known = set(identities)
        previous = self._paper_identities(connection, owner) if owner is not None else ()
        known.update(previous)
        if exclude:
            if metadata is not None:
                title = metadata.title
            elif owner is not None:
                title = connection.execute("SELECT json_extract(payload, '$.title') FROM paper_metadata WHERE paper_id = ?",
                                           (str(owner),)).fetchone()[0]
            else:
                title = None
            exclusion, changed = self._write_exclusion(connection, workspace_id, known, title, owner)
            return ScreeningResult(item, "excluded" if changed else "unchanged", owner, exclusion.id)

        counterpart = None
        if owner is None:
            selected, metadata, counterpart = self._select_staged_versions(
                connection, workspace_id, _publication_identities(known), metadata)
            if counterpart is None:
                checked = tuple(sorted(DirectIdentity(*key) for key in conference_preprint_keys(metadata, _identity_keys(selected))))
                if checked and not set(checked).issubset(metadata.preprint_identities):
                    primary = next(item for item in checked if item.namespace == 'arxiv')
                    metadata = metadata.model_copy(update={'preprint_versions': (*metadata.preprint_versions,
                        ConfirmedPreprint(primary, checked))})
                known = set((*selected, *metadata.preprint_identities))
            else:
                peer_ids, peer, saved_peer = counterpart
                owner = saved_peer.id
                previous = saved_peer.identities
                formal, formal_ids = (peer, peer_ids) if metadata.effective_publication_type == "preprint" else (metadata, selected)
                checked = (DirectIdentity(*key) for key in conference_preprint_keys(formal, _identity_keys(formal_ids)))
                known = set((*selected, *previous, *peer_ids, *metadata.preprint_identities, *checked))
        if self._exclusion_ids(connection, workspace_id, known):
            return ScreeningResult(item, "conflict", owner, issue="This literature is excluded from the Workspace")
        if owner is None:
            owner = self._create_paper(connection, ExternalIds(), sorted(known), metadata).id
        elif counterpart is not None:
            # Restore the staged version evidence before pairing with the specifically selected version.
            peer_known = set(previous).union(peer_ids)
            self._require_discovery_targets(peer.discovery_facts, peer_known)
            self._update_search_paper(connection, owner, previous, peer_known, peer)
            saved_peer = self._read_version_paper(connection, owner)
            self._write_paired_version(connection, saved_peer, selected, metadata)
        elif metadata is not None:
            self._require_discovery_targets(metadata.discovery_facts, known)
            self._update_search_paper(connection, owner, previous, known, metadata)
        added, removed = self._admit_membership(connection, workspace_id, owner, known)
        if added or removed:
            self._workspace_changed(connection, workspace_id)
        return ScreeningResult(item, "selected" if added else "unchanged", owner)

    def _matching_staging(self, connection, workspace_id, identities, owner):
        workspace_key = str(workspace_id)
        stages = {row["staging_id"]: row for identity in identities
                  for row in self._staging_alias_matches(connection, workspace_key, identity) if not row["quarantined"]}
        matching = []
        for stage in stages.values():
            aliases = self._staging_identities(connection, workspace_key, stage["staging_id"])
            try:
                actual_owner = self._match(connection, aliases)
            except IdentityConflict:
                continue
            if (actual_owner is None or actual_owner == owner) and not self._paper_family_conflict(
                    connection, owner, stage["publication_type"], aliases):
                matching.append(stage)
        return matching

    def _admit_membership(self, connection, workspace_id, paper_id, identities):
        changed = connection.execute("INSERT OR IGNORE INTO workspace_membership VALUES (?, ?)",
                                     (str(workspace_id), str(paper_id))).rowcount
        stages = self._matching_staging(connection, workspace_id, identities, paper_id)
        self._discard_staging(connection, stages, paper_id=paper_id, admitted=True)
        return bool(changed), bool(stages)

    def _requalify_staging(self, connection, stage):
        workspace_key, stage_key = stage["workspace_id"], stage["staging_id"]
        identities = set(self._staging_identities(connection, workspace_key, stage_key))
        try:
            owner = self._match(connection, identities)
            if owner is not None:
                confirmed = self._paper_identities(connection, owner)
                if (self._conflicting_anchors(identities, confirmed, confirmed)
                        or self._paper_family_conflict(connection, owner, stage["publication_type"], identities)):
                    raise IdentityConflict("A shared Paper contradicts the staged identities")
                identities.update(confirmed)
            exclusions = self._exclusion_ids(connection, workspace_key, identities)
            if len(exclusions) > 1:
                raise IdentityConflict("This staged record matches conflicting exclusions")
        except IdentityConflict:
            self._quarantine_staging(connection, (stage,))
            return True, None
        if exclusions:
            self._discard_staging(connection, (stage,), paper_id=owner, exclusion_id=next(iter(exclusions)))
            return True, None
        if owner is not None and self._has_membership(connection, workspace_key, owner):
            self._discard_staging(connection, (stage,), paper_id=owner, admitted=True)
            return True, None
        paper_key = str(owner) if owner is not None else None
        if stage["suggested_paper_id"] != paper_key:
            connection.execute("UPDATE workspace_staging SET suggested_paper_id = ? WHERE staging_id = ?", (paper_key, stage_key))
            return True, owner
        return False, owner

    def _requalify_paper_staging(self, connection, paper_id):
        stages = connection.execute("""SELECT DISTINCT s.workspace_id, s.staging_id, s.suggested_paper_id, s.rowid,
            json_extract(s.metadata, '$.publication_type') AS publication_type
            FROM paper_identities AS p JOIN workspace_staging_identity AS i USING (namespace, normalized_value)
            JOIN workspace_staging AS s USING (workspace_id, staging_id) JOIN research_workspace AS w USING (workspace_id)
            WHERE p.paper_id = ? AND s.quarantined = 0 AND w.deleted_at IS NULL ORDER BY s.rowid""", (str(paper_id),)).fetchall()
        return self._requalify_staging_rows(connection, stages)

    def _requalify_staging_rows(self, connection, stages):
        affected = set()
        accepted = defaultdict(list)
        for stage in stages:
            changed, owner = self._requalify_staging(connection, stage)
            workspace = stage["workspace_id"]
            if changed:
                affected.add(UUID(workspace))
            if owner is not None:
                accepted[workspace, owner].append(stage)
        for (workspace, paper_id), group in accepted.items():
            if len(group) > 1:
                verified = set(self._paper_identities(connection, paper_id))
                identities = set()
                conflict = False
                for stage in group:
                    aliases = self._staging_identities(connection, workspace, stage["staging_id"])
                    conflict = conflict or self._conflicting_claims(aliases, identities, verified)
                    identities.update(aliases)
                if conflict:
                    self._quarantine_staging(connection, group)
                else:
                    self._save_staging(connection, workspace, group, paper_id, identities,
                                       self._primary(ExternalIds(), identities), None)
                affected.add(UUID(workspace))
        return affected

    @staticmethod
    def _exclusion_ids(connection, workspace_id, identities):
        return {row[0] for identity in identities for row in connection.execute(
            """SELECT exclusion_id FROM workspace_exclusion_identity
                WHERE workspace_id = ? AND namespace = ? AND normalized_value = ?""",
            (str(workspace_id), identity.namespace, identity.value))}

    def admit_paper(self, workspace_id: UUID, *, direct_ids: ExternalIds, metadata: PaperMetadata,
                    additional_identities: tuple[DirectIdentity, ...] = ()) -> CreationResult:
        """Formal admission is an atomic identity match and an explicit membership write."""
        direct_ids = ExternalIds.model_validate(direct_ids)
        observed = _match_identities(direct_ids, additional_identities)
        identities = _publication_identities(observed)
        if not identities:
            raise ValueError("At least one reliable publication or native preprint identity is required")
        works = tuple(sorted({identity.value for identity in observed if identity.namespace == "openalex"}))
        metadata = self._new_metadata(PaperMetadata.model_validate(metadata))
        if works:
            metadata = metadata.model_copy(update={"openalex_works": works})
        with self._version_write() as connection:
            self._read_workspace(connection, workspace_id, require_active=True)
            owner = self._match(connection, identities)
            paper = self._read(connection, owner) if owner is not None else None
            known = set(identities).union(paper.identities if paper is not None else ())
            if self._exclusion_ids(connection, workspace_id, known):
                raise InvalidPaperState("This Paper is excluded from the target Workspace")
            if paper is None:
                paper = self._create_paper(connection, direct_ids, identities, metadata)
            elif known.difference(paper.identities):
                added = known.difference(paper.identities)
                self._before_version_write(connection, paper.id, identities=added)
                self._add_identities(connection, paper.id, added)
                self._changed(connection, paper.id)
                paper = self._read(connection, paper.id)
            changed, removed = self._admit_membership(connection, workspace_id, paper.id, known)
            if changed or removed:
                self._workspace_changed(connection, workspace_id)
            return CreationResult(paper, created=owner is None)

    def remove_membership(self, workspace_id: UUID, paper_id: UUID) -> bool:
        with self._database.transaction(write=True) as connection:
            self._read_workspace(connection, workspace_id, require_active=True)
            removed = self._remove_membership(connection, workspace_id, paper_id)
            if removed:
                self._workspace_changed(connection, workspace_id)
            return removed

    @staticmethod
    def _remove_membership(connection, workspace_id, paper_id):
        return bool(connection.execute("DELETE FROM workspace_membership WHERE workspace_id = ? AND paper_id = ?",
                                       (str(workspace_id), str(paper_id))).rowcount)

    def exclude(self, workspace_id: UUID, *, direct_ids: ExternalIds, title: str | None = None,
                additional_identities: tuple[DirectIdentity, ...] = ()) -> WorkspaceExclusion:
        identities = _match_identities(direct_ids, additional_identities)
        if title is not None:
            title = title.strip() or None
        with self._database.transaction(write=True) as connection:
            self._read_workspace(connection, workspace_id, require_active=True)
            owner = self._match(connection, identities)
            if owner is not None:
                paper = self._read(connection, owner)
                identities = tuple(sorted(set(identities + paper.identities)))
                title = title or paper.metadata.title
            return self._write_exclusion(connection, workspace_id, identities, title, owner)[0]

    def _write_exclusion(self, connection, workspace_id, identities, title, owner):
        matches = self._exclusion_ids(connection, workspace_id, identities)
        if len(matches) > 1:
            raise IdentityConflict("Direct identities match different exclusions in the target Workspace")
        workspace_key = str(workspace_id)
        changed = False
        if matches:
            exclusion_id = matches.pop()
            saved = connection.execute("""SELECT title FROM workspace_exclusion WHERE workspace_id = ? AND exclusion_id = ?""",
                                       (workspace_key, exclusion_id)).fetchone()[0]
            title = title or saved
            if title != saved:
                connection.execute("""UPDATE workspace_exclusion SET title = ? WHERE workspace_id = ? AND exclusion_id = ?""",
                                   (title, workspace_key, exclusion_id))
                changed = True
        else:
            exclusion_id = str(uuid4())
            connection.execute("INSERT INTO workspace_exclusion VALUES (?, ?, ?)", (workspace_key, exclusion_id, title))
            changed = True
        added = self._extend_exclusion(connection, workspace_key, exclusion_id, identities)
        removed = owner is not None and self._remove_membership(connection, workspace_id, owner)
        stages = self._matching_staging(connection, workspace_id, identities, owner)
        self._discard_staging(connection, stages, paper_id=owner, exclusion_id=exclusion_id)
        relationships = self._note_excluded_results(connection, workspace_key, exclusion_id, identities)
        changed = bool(changed or added or removed or stages or relationships)
        if changed:
            self._workspace_changed(connection, workspace_id)
        saved = tuple(DirectIdentity(*row) for row in connection.execute("""SELECT namespace, normalized_value
            FROM workspace_exclusion_identity WHERE workspace_id = ? AND exclusion_id = ? ORDER BY namespace, normalized_value""",
            (workspace_key, exclusion_id)))
        return WorkspaceExclusion(UUID(exclusion_id), title, saved), changed

    @staticmethod
    def _note_excluded_results(connection, workspace_key, exclusion_id, identities):
        return connection.executemany("""UPDATE search_history_result SET exclusion_id = ?
            WHERE exclusion_id IS NOT ? AND (search_id, position) IN (
                SELECT ref.search_id, ref.position FROM workspace_search_history AS search
                JOIN search_history_result_identity AS ref USING (search_id)
                WHERE search.workspace_id = ? AND ref.namespace = ? AND ref.normalized_value = ?)""",
            [(exclusion_id, exclusion_id, workspace_key, item.namespace, item.value) for item in identities]).rowcount

    def remove_exclusion(self, workspace_id: UUID, exclusion_id: UUID) -> bool:
        with self._database.transaction(write=True) as connection:
            self._read_workspace(connection, workspace_id, require_active=True)
            removed = connection.execute("DELETE FROM workspace_exclusion WHERE workspace_id = ? AND exclusion_id = ?",
                                         (str(workspace_id), str(exclusion_id))).rowcount
            if removed:
                self._workspace_changed(connection, workspace_id)
            return bool(removed)

    def _changed(self, connection, paper_id):
        connection.execute("UPDATE repository_state SET revision = revision + 1 WHERE singleton = 1")
        connection.execute("UPDATE paper_projection SET revision = revision + 1 WHERE paper_id = ?", (str(paper_id),))
        self._database.record_paper_change(paper_id)

    @staticmethod
    def _new_metadata(metadata):
        if metadata.discovered_at is None:
            return metadata.model_copy(update={"discovered_at": datetime.now(timezone.utc)})
        return metadata

    @staticmethod
    def _primary(direct_ids, identities):
        doi = normalize_external_id("doi", direct_ids.model_dump(exclude_none=True).get("doi"))
        if doi:
            return DirectIdentity("doi", doi)
        priority = ("doi", "pmlr", "pmid", "pmcid", "wos", "europe_pmc", "arxiv", "biorxiv", "medrxiv", "openalex")
        return min(identities, key=lambda item: (priority.index(item.namespace), item.value))

    @staticmethod
    def _identity_owners(connection, identities):
        return {row[0] for identity in _publication_identities(identities) for row in connection.execute(
            "SELECT paper_id FROM paper_identities WHERE namespace = ? AND normalized_value = ?",
            (identity.namespace, identity.value))}

    def _match(self, connection, identities):
        owners = self._identity_owners(connection, identities)
        if len(owners) > 1:
            raise IdentityConflict(f"Direct identities belong to different Papers: {', '.join(sorted(owners))}")
        return UUID(next(iter(owners))) if owners else None

    def match(self, direct_ids: ExternalIds, *, additional_identities: tuple[DirectIdentity, ...] = ()) -> PaperRecord | None:
        identities = _match_identities(direct_ids, additional_identities)
        with self._database.transaction() as connection:
            owner = self._match(connection, identities)
            return self._read(connection, owner) if owner else None

    def match_id(self, direct_ids: ExternalIds, *, additional_identities: tuple[DirectIdentity, ...] = ()) -> UUID | None:
        identities = _match_identities(direct_ids, additional_identities)
        with self._database.transaction() as connection:
            return self._match(connection, identities)

    def _add_identities(self, connection, paper_id, identities):
        identities = _publication_identities(identities)
        owner = self._match(connection, identities)
        if owner is not None and owner != paper_id:
            raise IdentityConflict("A direct identity already belongs to another Paper")
        inserted = connection.executemany("INSERT OR IGNORE INTO paper_identities VALUES (?, ?, ?)",
            [(identity.namespace, identity.value, str(paper_id)) for identity in identities]).rowcount
        if inserted:
            # New aliases can identify the target of a previously independent exclusion.
            affected = connection.execute(f"""DELETE FROM workspace_membership AS member
                WHERE member.paper_id = ? AND {_MEMBER_IS_EXCLUDED}
                AND member.workspace_id IN (SELECT workspace_id FROM research_workspace WHERE deleted_at IS NULL)
                RETURNING workspace_id""", (str(paper_id),)).fetchall()
            affected_workspaces = {UUID(workspace[0]) for workspace in affected}
            affected_workspaces.update(self._requalify_paper_staging(connection, paper_id))
            for workspace_id in affected_workspaces:
                self._workspace_changed(connection, workspace_id)

    def _create_paper(self, connection, direct_ids, identities, metadata):
        self._require_discovery_targets(metadata.discovery_facts, identities)
        paper_id = uuid4()
        self._before_version_write(connection, paper_id, identities=identities, metadata=metadata, creating=True)
        connection.execute("INSERT INTO paper_core (paper_id) VALUES (?)", (str(paper_id),))
        target_ids = set(identities) - set(metadata.preprint_identities)
        primary = self._primary(direct_ids, target_ids)
        connection.execute("INSERT INTO paper_projection VALUES (?, ?, ?, 1)",
                           (str(paper_id), primary.namespace, primary.value))
        connection.execute("UPDATE repository_state SET revision = revision + 1 WHERE singleton = 1")
        connection.execute("INSERT INTO paper_metadata (paper_id, payload) VALUES (?, ?)",
                           (str(paper_id), metadata.model_dump_json()))
        self._add_identities(connection, paper_id, identities)
        self._database.record_paper_change(paper_id)
        return self._read(connection, paper_id)

    @staticmethod
    def _completion(row):
        if row is None:
            return None
        return CompletionRecord(UUID(row["task_id"]), row["operation"], row["status"],
                                bool(row["automatic"]), bool(row["cancel_requested"]), row["reason"])

    def read_completion(self, paper_id):
        with self._database.transaction() as connection:
            if not connection.execute("SELECT 1 FROM paper_core WHERE paper_id = ?", (str(paper_id),)).fetchone():
                raise PaperNotFoundError(str(paper_id))
            return self._completion(connection.execute(_COMPLETION + " WHERE paper_id = ?", (str(paper_id),)).fetchone())

    def begin_completion(self, paper_id, *, task_id, operation, automatic=False, expected_task_id=None,
                         enriched=False):
        with self._database.transaction(write=True) as connection:
            paper = self._read(connection, paper_id)
            current = paper.completion
            if expected_task_id is not None and (current is None or current.task_id != expected_task_id):
                raise StaleWriteError("Completion task changed")
            if expected_task_id is not None and current.status not in {"partial", "failed", "cancelled", "interrupted"}:
                raise InvalidPaperState("Retry requires a settled incomplete Metadata Completion")
            if automatic and expected_task_id is None:
                selected = connection.execute(
                    "SELECT 1 FROM paper_completion_selection WHERE paper_id = ?", (str(paper_id),)).fetchone()
                if not selected or current is not None and not enriched:
                    return None
            if current is not None and current.active:
                raise InvalidPaperState("Metadata Completion already owns this Paper")
            if operation not in {"api", "web"}:
                raise ValueError("Unknown Metadata Completion operation")
            connection.execute("""INSERT INTO paper_completion VALUES (?, ?, ?, 'running', ?, 0, NULL)
                ON CONFLICT(paper_id) DO UPDATE SET task_id=excluded.task_id, operation=excluded.operation,
                status='running', automatic=excluded.automatic, cancel_requested=0, reason=NULL""",
                (str(paper_id), str(task_id), operation, int(automatic)))
            self._changed(connection, paper_id)
            return self._read(connection, paper_id)

    @staticmethod
    def _require_completion_task(paper, task_id):
        if paper.completion is None or paper.completion.task_id != task_id:
            raise StaleWriteError("Completion task changed")
        return paper.completion

    def require_completion(self, token, task_id):
        with self._database.transaction() as connection:
            return self._completion_write(connection, token, task_id)

    def _completion_write(self, connection, token, task_id):
        paper = self._require_token(connection, token)
        task = self._require_completion_task(paper, task_id)
        if not task.active or task.cancel_requested:
            raise StaleWriteError("Completion no longer owns this Paper")
        return paper

    def commit_completion(self, token, task_id, metadata, *, identities=(), versions=(),
                          expected_target=None, guard=None):
        """Use the same evidence merge as Search under the active Completion authority."""
        with self._version_write() as connection:
            if guard is not None:
                guard()
            paper = self._completion_write(connection, token, task_id)
            if expected_target is not None and expected_target not in paper.target_identities:
                raise StaleWriteError("Completion's publication version changed")
            identities = _publication_identities(_extra_identities(identities))
            if self._different_publication_families(paper.metadata.effective_publication_type,
                                                    metadata.effective_publication_type):
                raise IdentityConflict("Completion evidence describes a different publication family")
            known = set(paper.target_identities)
            if self._conflicting_claims(known, identities, known,
                    preprint_versions=paper.metadata.effective_publication_type == "preprint"):
                raise IdentityConflict("Completion returned conflicting direct identities")
            known.update(identities)
            self._require_discovery_targets(metadata.discovery_facts, known)
            selected = []
            for version in versions:
                version_ids = _publication_identities(_match_identities(version.direct_ids, version.additional_identities))
                if version.metadata is not None and self._different_publication_families(
                        metadata.effective_publication_type, version.metadata.effective_publication_type):
                    selected.append((version_ids, version.metadata))
            merged = _merge_search_metadata(paper.metadata, metadata,
                allow_abstract=paper.abstract_generation == token.abstract_generation
                    and (not paper.completion.automatic or paper.abstract_generation == 1))
            added = known.difference(paper.identities)
            if added or _version_inputs(paper.metadata) != _version_inputs(merged):
                self._before_version_write(connection, paper.id, identities=added, metadata=merged)
            if added:
                self._add_identities(connection, paper.id, added)
            if merged != paper.metadata:
                connection.execute("UPDATE paper_metadata SET payload = ? WHERE paper_id = ?",
                                   (merged.model_dump_json(), str(paper.id)))
            if added or merged != paper.metadata:
                self._changed(connection, paper.id)
                paper = self._read(connection, paper.id)
            self._record_empty_lookups(connection, metadata.lookups)
            for version_ids, version_metadata in selected:
                if self._different_publication_families(paper.metadata.effective_publication_type,
                                                        version_metadata.effective_publication_type):
                    paper = self._write_paired_version(connection, paper, version_ids, version_metadata)
                else:
                    if not set(version_ids).intersection(paper.target_identities):
                        raise IdentityConflict("Completion found competing formal publications")
            return paper

    def advance_completion_to_web(self, token, task_id):
        with self._database.transaction(write=True) as connection:
            paper = self._completion_write(connection, token, task_id)
            if not paper.completion.automatic or paper.completion.operation != "api":
                raise InvalidPaperState("Completion has no automatic Web continuation")
            if paper.metadata.abstract or not paper.abstract_generation == token.abstract_generation == 1:
                return None
            connection.execute("UPDATE paper_completion SET operation = 'web' WHERE paper_id = ?", (str(paper.id),))
            self._changed(connection, paper.id)
            return self._read(connection, paper.id)

    def request_completion_cancel(self, paper_id, task_id, *, reason="cancelled"):
        with self._database.transaction(write=True) as connection:
            task = self._require_completion_task(self._read(connection, paper_id), task_id)
            if task.active and not task.cancel_requested:
                connection.execute("UPDATE paper_completion SET cancel_requested = 1, reason = ? WHERE paper_id = ?",
                                   (reason, str(paper_id)))
                self._changed(connection, paper_id)
                return self._completion(connection.execute(_COMPLETION + " WHERE paper_id = ?", (str(paper_id),)).fetchone())
            return task

    def finish_completion(self, paper_id, task_id, *, status, reason=None):
        with self._database.transaction(write=True) as connection:
            paper = self._read(connection, paper_id)
            task = self._require_completion_task(paper, task_id)
            if not task.active:
                return task
            if task.cancel_requested:
                status, reason = "cancelled", task.reason or "cancelled"
            connection.execute("UPDATE paper_completion SET status = ?, reason = ? WHERE paper_id = ?",
                               (status, reason, str(paper_id)))
            self._changed(connection, paper_id)
            return self._completion(connection.execute(_COMPLETION + " WHERE paper_id = ?", (str(paper_id),)).fetchone())

    def interrupt_completions(self):
        with self._database.transaction(write=True) as connection:
            papers = connection.execute("""UPDATE paper_completion SET status = 'interrupted', reason = 'application_restart'
                WHERE status = 'running' RETURNING paper_id""").fetchall()
            for row in papers:
                self._changed(connection, UUID(row["paper_id"]))

    def save_search_lookups(self, workspace_id, search_id, lookups):
        """Save exact capability results with this Search's qualified target."""
        with self._version_write() as connection:
            history = self._read_search(connection, workspace_id, search_id)
            if history["started_at"] is None or history["ended_at"] is not None:
                raise StaleWriteError("This Search no longer has authority to save lookup results")
            self._read_workspace(connection, workspace_id, require_active=True)
            self._record_empty_lookups(connection, lookups)
            for item in lookups:
                if item.status == "empty":
                    continue
                result = connection.execute("""SELECT result.paper_id, result.staging_id
                    FROM search_history_result_identity AS identity
                    JOIN search_history_result AS result USING (search_id, position)
                    WHERE identity.search_id = ? AND identity.namespace = ? AND identity.normalized_value = ?
                        AND result.identified = 1 AND result.exclusion_id IS NULL""",
                    (str(search_id), item.namespace, item.identifier)).fetchone()
                if result is None:
                    continue
                if result["paper_id"] is not None:
                    paper = self._read(connection, UUID(result["paper_id"]))
                    metadata = paper.metadata.model_copy(update={"lookups": (item,)})
                    self._update_search_paper(connection, paper.id, paper.identities, paper.identities, metadata)
                if result["staging_id"] is not None:
                    stage = connection.execute("""SELECT metadata FROM workspace_staging
                        WHERE workspace_id = ? AND staging_id = ? AND quarantined = 0""",
                        (str(workspace_id), result["staging_id"])).fetchone()
                    if stage is not None:
                        metadata = self._literature_metadata(stage["metadata"])
                        merged = merge_metadata_lookups(metadata.lookups, (item,))
                        if merged != metadata.lookups:
                            connection.execute("UPDATE workspace_staging SET metadata = ? WHERE staging_id = ?",
                                (metadata.model_copy(update={"lookups": merged}).model_dump_json(), result["staging_id"]))

    @staticmethod
    def _record_empty_lookups(connection, lookups):
        connection.executemany("INSERT OR IGNORE INTO provider_empty_lookup VALUES (?, ?, ?, ?)",
                               (item.target for item in lookups if item.status == "empty"))
        connection.executemany("""DELETE FROM provider_empty_lookup
            WHERE provider = ? AND namespace = ? AND identifier = ? AND capability = ?""",
            (item.target for item in lookups if item.status == "matched"))

    def foreign_lookup_targets(self, paper_id, requests):
        with self._database.transaction() as connection:
            return {target for target in requests if self._identity_owners(
                connection, _identities(ExternalIds(**{target.namespace: target.identifier}))) - {str(paper_id)}}

    def empty_lookups(self, requests):
        with self._database.transaction() as connection:
            return {request for request in requests if connection.execute(
                "SELECT 1 FROM provider_empty_lookup WHERE provider = ? AND namespace = ? AND identifier = ? AND capability = ?",
                request).fetchone() is not None}

    def _require_token(self, connection, token: WriteToken) -> PaperRecord:
        if token.repository_id != self.repository_id:
            raise StaleWriteError("Different Repository identity")
        paper = self._read(connection, token.paper_id)
        if (paper.metadata_generation != token.metadata_generation
                or paper.operation_generation != token.operation_generation):
            raise StaleWriteError("Paper metadata or operation generation changed")
        return paper

    @staticmethod
    def _require_discovery_targets(facts, identities):
        keys = {(identity.namespace, identity.value) for identity in identities}
        if any(not discovery_target_matches(item, keys) for item in facts):
            raise IdentityConflict("PDF discovery facts do not belong to this Paper's direct identities")

    def fill_missing_abstract(self, token: WriteToken, abstract: str, *, expected_target=None) -> PaperRecord:
        if not isinstance(abstract, str) or not abstract.strip():
            raise ValueError('Enter a nonempty Abstract')
        with self._database.transaction(write=True) as connection:
            paper = self._require_token(connection, token)
            if (expected_target is not None and expected_target not in paper.target_identities
                    or token.abstract_generation != paper.abstract_generation or (paper.metadata.abstract or '').strip()):
                raise StaleWriteError('The Abstract is no longer missing or editable')
            metadata = paper.metadata.model_copy(update={'abstract': abstract})
            connection.execute("UPDATE paper_metadata SET payload = ?, abstract_generation = abstract_generation + 1 WHERE paper_id = ?",
                               (metadata.model_dump_json(), str(paper.id)))
            self._changed(connection, paper.id)
            return self._read(connection, paper.id)

    def materials(self, paper_id, *, offset, limit):
        """Read a material catalogue and its latest task records in one snapshot."""
        paging = sqlite_page(limit, offset)
        paper_id = UUID(str(paper_id))
        with self._database.transaction() as connection:
            self._read(connection, paper_id)
            material_rows = connection.execute("""SELECT * FROM paper_material WHERE paper_id = ?
                ORDER BY CAST(substr(suffix, 12) AS INTEGER) LIMIT ? OFFSET ?""", (str(paper_id), *paging))
            task_rows = connection.execute("""SELECT * FROM paper_download WHERE paper_id = ?
                ORDER BY (status IN ('queued', 'running')) DESC, rowid DESC LIMIT ? OFFSET ?""",
                (str(paper_id), *paging))
            return (tuple(self._decode_material(row) for row in material_rows),
                    tuple(self._decode_download(paper_id, row) for row in task_rows))

    def _material(self, connection, paper_id, material_id):
        try:
            suffix = material_suffix(paper_id, material_id)
        except ValueError as error:
            raise StaleWriteError("Material ID does not identify an original of the captured Paper") from error
        row = connection.execute("SELECT * FROM paper_material WHERE paper_id = ? AND suffix = ?",
                                 (str(paper_id), suffix)).fetchone()
        if row is None:
            raise StaleWriteError("Original material association changed")
        return self._decode_material(row)

    def material(self, paper_id, material_id):
        with self._database.transaction() as connection:
            return self._material(connection, paper_id, material_id)

    def mark_body_missing(self, token: WriteToken, body: BodyReference) -> PaperRecord:
        """Record confirmed absence for the captured original and retain its acquisition."""
        with self._database.transaction(write=True) as connection:
            if token.repository_id != self.repository_id:
                raise StaleWriteError("Different Repository identity")
            paper = self._read(connection, token.paper_id)
            if paper.body_generation != token.body_generation or paper.body != body or paper.body is None:
                raise StaleWriteError("Original body association changed")
            self._set_material_missing(connection, paper.id, paper.material)
            return self._read(connection, paper.id)

    def mark_material_missing(self, paper_id, material):
        with self._database.transaction(write=True) as connection:
            saved = self._material(connection, paper_id, material.material_id)
            if not saved.same_original(material):
                raise StaleWriteError("Original material association changed")
            if saved.available:
                self._set_material_missing(connection, paper_id, saved)

    def _set_material_missing(self, connection, paper_id, saved):
        connection.execute("UPDATE paper_material SET available = 0 WHERE paper_id = ? AND suffix = ?",
                           (str(paper_id), saved.suffix))
        if saved.kind == "body":
            connection.execute("UPDATE paper_core SET body_generation = body_generation + 1 WHERE paper_id = ?",
                               (str(paper_id),))
        self._changed(connection, paper_id)

    @staticmethod
    def _download_params(paper_id, target_key):
        return str(paper_id), target_key

    def _download_record(self, connection, paper_id, target_key):
        row = connection.execute("SELECT * FROM paper_download WHERE paper_id = ? AND target_key = ?",
                                 self._download_params(paper_id, target_key)).fetchone()
        return self._decode_download(paper_id, row)

    def supplement_repair_attempt(self, paper_id, material_id):
        with self._database.transaction() as connection:
            return self._download_record(connection, paper_id, material_suffix(paper_id, material_id))

    def formal_body_attempted(self, paper_id, primary):
        with self._database.transaction() as connection:
            return connection.execute("""SELECT 1 FROM paper_formal_body_attempt
                WHERE paper_id = ? AND primary_namespace = ? AND primary_value = ?""",
                (str(paper_id), primary.namespace, primary.value)).fetchone() is not None

    def _require_material_target(self, connection, paper, kind, mode, expected_material_id):
        if kind == 'body' and mode == 'initial':
            if paper.body_acquired:
                raise InvalidPaperState("Paper already has a body original")
            return
        if mode != 'initial':
            original = self._material(connection, paper.id, expected_material_id)
            if original.kind != kind:
                raise StaleWriteError("Original material kind changed")
            if mode == 'repair' and original.available:
                raise InvalidPaperState("Repair requires a confirmed missing original")
            if mode == 'replace' and not original.available:
                raise InvalidPaperState("Replacement requires an available original")

    @staticmethod
    def _next_supplement_suffix(connection, paper_id):
        # Reserve numbers in admission order so simultaneous acquisitions never
        # share a writable path or a material that has already been associated.
        highest = connection.execute("""SELECT max(number) FROM (
            SELECT CAST(substr(suffix, 12) AS INTEGER) AS number
                FROM paper_material WHERE paper_id = ?
            UNION ALL SELECT CAST(substr(target_key, 12) AS INTEGER)
                FROM paper_download WHERE paper_id = ?)""", (str(paper_id), str(paper_id))).fetchone()[0]
        return f"supplement-{(highest or 0) + 1}"

    def begin_download(self, token, *, lifecycle_id, kind='body', operation='download', mode='initial',
                       expected_material_id=None, display_name=None, require_abstract=False, expected_primary=None,
                       automatic_formal=False):
        if (kind not in {'body', 'supplement'} or operation not in {'download', 'import'}
                or mode not in {'initial', 'repair', 'replace'} or (expected_material_id is None) != (mode == 'initial')):
            raise ValueError('Invalid material target')
        with self._database.transaction(write=True) as connection:
            if token.repository_id != self.repository_id:
                raise StaleWriteError("Different material Repository")
            paper = self._read(connection, token.paper_id)
            if kind == 'body' and paper.token.body_identity != token.body_identity:
                raise StaleWriteError("Body generation changed")
            if kind == 'body' and mode == 'initial' and require_abstract and not paper.metadata.abstract:
                raise InvalidPaperState("Initial body acquisition requires an Abstract")
            self._require_material_target(connection, paper, kind, mode, expected_material_id)
            if kind == 'body':
                target_key = 'body'
            elif expected_material_id is None:
                target_key = self._next_supplement_suffix(connection, paper.id)
            else:
                target_key = material_suffix(paper.id, expected_material_id)
            saved = self._download_record(connection, paper.id, target_key)
            if saved is not None and saved.active:
                raise InvalidPaperState("Material target already has an acquisition")
            if saved is not None and saved.output is not None and (kind != 'body' or mode != 'initial'):
                raise InvalidPaperState("Previous material output must settle before retry")
            attempt = saved.token.attempt + 1 if saved else 1
            primary = paper.primary_identity
            if primary is None:
                raise InvalidPaperState("Material acquisition requires a primary identity")
            if kind == 'body' and expected_primary is not None and primary != expected_primary:
                raise StaleWriteError("Captured Body version changed")
            if automatic_formal:
                if (kind != 'body' or operation != 'download' or not paper.metadata.preprint_versions
                        or paper.metadata.effective_publication_type not in {'journal', 'conference'}):
                    raise InvalidPaperState("Automatic formal Body requires a confirmed published target")
                inserted = connection.execute("INSERT OR IGNORE INTO paper_formal_body_attempt VALUES (?, ?, ?)",
                    (str(paper.id), primary.namespace, primary.value))
                if not inserted.rowcount:
                    raise InvalidPaperState("This formal Body already had an automatic acquisition")
            connection.execute("""INSERT INTO paper_download VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                'queued', NULL, NULL) ON CONFLICT(paper_id, target_key) DO UPDATE SET
                metadata_generation=excluded.metadata_generation, operation_generation=excluded.operation_generation,
                body_generation=excluded.body_generation, attempt=excluded.attempt, lifecycle_id=excluded.lifecycle_id,
                primary_namespace=excluded.primary_namespace, primary_value=excluded.primary_value,
                task_id=excluded.task_id,
                operation=excluded.operation, mode=excluded.mode, display_name=excluded.display_name,
                status='queued', reason=NULL, output=NULL""", (str(paper.id), target_key, paper.metadata_generation,
                paper.operation_generation, paper.body_generation, attempt, str(lifecycle_id), primary.namespace, primary.value,
                uuid4().hex, operation, mode, display_name))
            self._changed(connection, paper.id)
            return self._download_record(connection, paper.id, target_key).token

    def _require_download(self, connection, token, *, settlement=False):
        if token.repository_id != self.repository_id:
            raise StaleWriteError("Different material Repository")
        paper = self._read(connection, token.paper_id)
        saved = self._download_record(connection, paper.id, token.target_key)
        if saved is None or saved.token != token:
            raise StaleWriteError("Different material acquisition")
        if not settlement:
            if not saved.active or (token.kind == 'body' and (paper.primary_identity != token.primary
                    or paper.token.body_identity != token.write.body_identity)):
                raise StaleWriteError("Captured material authority changed")
            self._require_material_target(connection, paper, token.kind, token.mode, token.expected_material_id)
        return paper, saved

    def require_download(self, token):
        with self._database.transaction() as connection:
            return self._require_download(connection, token)[0]

    def mark_download_running(self, token):
        with self._database.transaction(write=True) as connection:
            paper, saved = self._require_download(connection, token)
            if saved.status == 'queued':
                connection.execute("UPDATE paper_download SET status='running' WHERE paper_id = ? AND target_key = ?",
                                   self._download_params(paper.id, token.target_key))
                self._changed(connection, paper.id)
            return self._read(connection, paper.id)

    def record_download_output(self, token, output, *, expected=_UNOBSERVED):
        """Record writer ownership or clear a captured, ended attempt's output."""
        output = OutputOwnership.model_validate(output) if output is not None else None
        with self._database.transaction(write=True) as connection:
            paper, saved = self._require_download(connection, token, settlement=True)
            if saved.status == 'completed':
                raise InvalidPaperState("Completed material ownership cannot be changed")
            if expected is not _UNOBSERVED and (saved.active or saved.output != expected):
                raise StaleWriteError("Previous material output changed before settlement")
            if output is not None:
                self._require_download(connection, token)
                if saved.output is not None or output.target != token.relative_path:
                    raise InvalidPaperState("Output does not belong to this acquisition")
            connection.execute("UPDATE paper_download SET output = ? WHERE paper_id = ? AND target_key = ?",
                (output.model_dump_json() if output else None, *self._download_params(paper.id, token.target_key)))
            self._changed(connection, paper.id)

    def adopt_native_output(self, token, expected, actual):
        """Persist one observed inode under the original native-directory capability."""
        expected, actual = OutputOwnership.model_validate(expected), OutputOwnership.model_validate(actual)
        if (expected.native_directory is None or expected.file is not None or actual.file is None
                or actual.model_copy(update={'file': None}) != expected):
            raise InvalidPaperState('Native output proof changed')
        with self._database.transaction(write=True) as connection:
            paper, saved = self._require_download(connection, token, settlement=True)
            if saved.output == actual:
                return
            if saved.status == 'completed' or saved.output != expected:
                raise InvalidPaperState('Native output no longer belongs to this acquisition')
            connection.execute("UPDATE paper_download SET output = ? WHERE paper_id = ? AND target_key = ?",
                (actual.model_dump_json(), *self._download_params(paper.id, token.target_key)))
            self._changed(connection, paper.id)

    def finish_download(self, token, *, status, reason=None):
        if status not in {'failed', 'cancelled'}:
            raise ValueError('Only actual failure/cancellation settlement is permitted')
        if reason is not None:
            reason = str(reason)[:240]
        with self._database.transaction(write=True) as connection:
            paper, saved = self._require_download(connection, token, settlement=True)
            if saved.status == 'completed':
                return paper
            if saved.status != status or saved.reason != reason:
                connection.execute("UPDATE paper_download SET status = ?, reason = ? WHERE paper_id = ? AND target_key = ?",
                    (status, reason, *self._download_params(paper.id, token.target_key)))
                self._changed(connection, paper.id)
            return self._read(connection, paper.id)

    def complete_download(self, token, *, size_bytes, is_pdf, source_url=None, pdf_source=None, fallback_used=None,
                          direct_identities=None, source_version: str | None = None):
        if type(is_pdf) is not bool:
            raise ValueError("Original PDF type must be observed at association")
        if source_version is not None:
            if not isinstance(source_version, str) or not source_version.strip() or len(source_version) > 240:
                raise ValueError("Material source version requires bounded explicit text")
            source_version = source_version.strip()
        with self._database.transaction(write=True) as connection:
            paper, saved = self._require_download(connection, token, settlement=True)
            if saved.status == 'completed':
                original = self._material(connection, paper.id, token.material_id)
                if not original.available or original.reference.relative_path != token.relative_path:
                    raise StaleWriteError("The completed acquisition is no longer the available original")
                return paper
            self._require_download(connection, token)
            if token.kind == 'body' and direct_identities is not None and not set(direct_identities) <= {
                    (item.namespace, item.value) for item in paper.target_identities}:
                raise StaleWriteError('Original Paper candidate identities changed')
            if saved.output is None or saved.output.target != token.relative_path or saved.output.file is None:
                raise InvalidPaperState('No proven material output')
            original = BodyReference(relative_path=saved.output.target, source_url=source_url, size_bytes=size_bytes,
                pdf_source=pdf_source, fallback_used=fallback_used)
            if (pdf_source is None) != (fallback_used is None):
                raise ValueError('Successful provenance is either finite and complete or unknown')
            processing = json.dumps({"status": "pending", "task_id": uuid4().hex}) if is_pdf else None
            connection.execute("""INSERT INTO paper_material
                (paper_id, suffix, relative_path, source_url, source_version, size_bytes,
                 acquired_at, available, pdf_source, fallback_used, display_name, acquisition,
                 file_device, file_inode, is_pdf, processing)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(paper_id, suffix) DO UPDATE SET
                    relative_path=excluded.relative_path, source_url=excluded.source_url,
                    source_version=excluded.source_version, size_bytes=excluded.size_bytes,
                    acquired_at=excluded.acquired_at, available=1,
                    pdf_source=excluded.pdf_source, fallback_used=excluded.fallback_used,
                    display_name=excluded.display_name, acquisition=excluded.acquisition,
                    file_device=excluded.file_device, file_inode=excluded.file_inode,
                    is_pdf=excluded.is_pdf, processing=excluded.processing""", (
                    str(paper.id), token.target_key, original.relative_path, original.source_url,
                    source_version, original.size_bytes, datetime.now(timezone.utc).isoformat(), original.pdf_source,
                    None if original.fallback_used is None else int(original.fallback_used),
                    token.display_name, token.operation, *map(str, saved.output.file), int(is_pdf), processing))
            if token.kind == 'body':
                connection.execute('UPDATE paper_core SET body_generation = body_generation + 1 WHERE paper_id = ?',
                                   (str(paper.id),))
            connection.execute("""UPDATE paper_download SET status = 'completed', reason = NULL, output = NULL
                WHERE paper_id = ? AND target_key = ?""", self._download_params(paper.id, token.target_key))
            self._changed(connection, paper.id)
            return self._read(connection, paper.id)

    def interrupt_downloads(self, lifecycle_id):
        with self._database.transaction(write=True) as connection:
            ids = tuple(UUID(row[0]) for row in connection.execute("""SELECT DISTINCT paper_id
                FROM paper_download WHERE lifecycle_id != ? AND status IN ('queued','running')""", (str(lifecycle_id),)))
            if ids:
                connection.execute("""UPDATE paper_download SET status = 'failed', reason = 'interrupted'
                    WHERE lifecycle_id != ? AND status IN ('queued','running')""", (str(lifecycle_id),))
                for paper_id in ids:
                    self._changed(connection, paper_id)
            return ids
