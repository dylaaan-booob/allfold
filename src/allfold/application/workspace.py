"""Read-only production projections of the single SQLite Paper database."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from uuid import UUID

from allfold.config import JournalConfig
from allfold.models import ExternalIds
from allfold.persistence.paper_models import PaperRecord
from allfold.persistence.paper_repository import PaperDatabaseMissing, PaperRepository


class PaperStatus(str, Enum):
    CANDIDATE = 'candidate'
    DOWNLOADED = 'downloaded'
    TRASH = 'trash'


@dataclass(frozen=True)
class WorkspacePaper:
    """A full or identity-only record; absent metadata is never fabricated."""
    record: PaperRecord

    @property
    def paper_id(self):
        return self.record.id

    @property
    def metadata_present(self):
        return self.record.metadata is not None

    @property
    def status(self):
        return (PaperStatus.TRASH if self.record.excluded else PaperStatus.DOWNLOADED
                if self.record.body is not None else PaperStatus.CANDIDATE if self.metadata_present else None)

    @property
    def external_ids(self):
        values = {}
        for identity in self.record.identities:
            if identity.namespace != 'doi':
                values.setdefault(identity.namespace, identity.value)
        # DOI display and lookup use the saved main identity, never an alias
        # chosen by identity-table ordering after an unresolved v1 upgrade.
        if primary := self.record.primary_identity:
            values[primary.namespace] = primary.value
        return ExternalIds(**values)

    @property
    def identity_label(self):
        primary = self.record.primary_identity
        identity = primary or self.record.identities[0]
        return f'{identity.namespace}:{identity.value}'

    @property
    def authors(self):
        return tuple(author.name for author in self.record.metadata.authors) if self.metadata_present else ()

    def __getattr__(self, name):
        metadata = self.record.metadata
        if metadata is not None and name in type(metadata).model_fields:
            return getattr(metadata, name)
        if name in {'sources', 'author_keywords', 'indexed_terms', 'journal_issns', 'ordinary_dates', 'preprints',
                    'preprint_evidence', 'preprint_relations'}:
            return ()
        if name in {'title', 'journal', 'conference', 'publication_type', 'publication_date', 'abstract',
                    'first_public_at', 'discovered_at'}:
            return None
        raise AttributeError(name)


@dataclass(frozen=True)
class WorkspaceIssue:
    path: Path
    message: str


@dataclass(frozen=True)
class WorkspaceSnapshot:
    papers: tuple[WorkspacePaper, ...]
    issues: tuple[WorkspaceIssue, ...] = ()
    workspace_id: UUID | None = None
    revision: int = 0
    initialized: bool = False


class JournalIndex:
    """ISSN/eISSN positions in this read's accepted Journal order."""

    def __init__(self, journals: Sequence[JournalConfig]):
        self.journals = journals
        self._positions = defaultdict(list)
        for position, journal in enumerate(journals):
            for identifier in journal.identifiers:
                self._positions[identifier].append(position)

    def matches(self, paper):
        positions = {position for identifier in paper.journal_issns
                     for position in self._positions.get(identifier, ())}
        return tuple(self.journals[position] for position in sorted(positions))


def journals_for_paper(paper, journals: Sequence[JournalConfig]):
    """Only saved ISSNs establish Journal ownership; cleared records are unassigned."""
    identities = set(paper.journal_issns)
    return tuple(journal for journal in journals if identities.intersection(journal.identifiers))


def journal_for_paper(paper, journals):
    matches = journals_for_paper(paper, journals)
    return matches[0] if len(matches) == 1 else None


def paper_service_assignment(paper, journals):
    return service_for_journals(journals_for_paper(paper, journals))


def service_for_journals(matches):
    choices = {journal.access_service_id for journal in matches}
    if len(choices) == 1 and None not in choices:
        return next(iter(choices)), 'assigned'
    return None, 'ambiguous' if len(choices) > 1 else 'unassigned'


def load_workspace(output_dir: Path, *, expected_database_identity=None) -> WorkspaceSnapshot:
    """An absent Paper database is a read-only empty state; invalid databases raise."""
    try:
        with PaperRepository.open(output_dir, read_only=True,
                                  expected_database_identity=expected_database_identity) as repository:
            revision, records = repository.snapshot()
            return workspace_snapshot(records, workspace_id=repository.workspace_id, revision=revision)
    except PaperDatabaseMissing:
        if expected_database_identity is not None:
            raise
        return WorkspaceSnapshot(())


def workspace_snapshot(records, *, workspace_id, revision):
    papers = [WorkspacePaper(record) for record in records]
    papers.sort(key=lambda paper: paper.title or paper.identity_label)
    papers.sort(key=lambda paper: paper.publication_date or '', reverse=True)
    papers.sort(key=lambda paper: paper.discovered_at.isoformat() if paper.discovered_at else '', reverse=True)
    return WorkspaceSnapshot(tuple(papers), workspace_id=workspace_id,
                             revision=revision, initialized=True)
