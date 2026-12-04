"""Read-only projections of shared Papers and their actual journals."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from allfold.config import JournalConfig
from allfold.models import ExternalIds
from allfold.persistence.paper_models import PaperRecord
from allfold.persistence.paper_repository import PaperDatabaseMissing, PaperRepository


@dataclass(frozen=True)
class RepositoryPaper:
    record: PaperRecord

    @property
    def paper_id(self):
        return self.record.id

    @property
    def external_ids(self):
        values = {}
        for identity in self.record.identities:
            if identity.namespace != 'doi':
                values.setdefault(identity.namespace, identity.value)
        # DOI display and lookup use the selected direct identity.
        if primary := self.record.primary_identity:
            values[primary.namespace] = primary.value
        return ExternalIds(**values)

    @property
    def identity_label(self):
        primary = self.record.primary_identity
        identity = primary or self.record.identities[0]
        return f'{identity.namespace}:{identity.value}'

    @property
    def actual_journal_issns(self):
        return self.record.metadata.actual_journal_issns

    @property
    def authors(self):
        return tuple(author.name for author in self.record.metadata.authors)

    def __getattr__(self, name):
        if name in type(self.record.metadata).model_fields:
            return getattr(self.record.metadata, name)
        raise AttributeError(name)


@dataclass(frozen=True)
class RepositorySnapshot:
    papers: tuple[RepositoryPaper, ...]
    repository_id: UUID | None = None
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
        positions = {position for identifier in paper.actual_journal_issns
                     for position in self._positions.get(identifier, ())}
        return tuple(self.journals[position] for position in sorted(positions))


def journals_for_paper(paper, journals: Sequence[JournalConfig]):
    """Use only saved bibliographic ISSNs to match active Library journals."""
    identities = set(paper.actual_journal_issns)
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


def load_repository(output_dir: Path, *, expected_database_identity=None) -> RepositorySnapshot:
    """An absent Paper database is a read-only empty state; invalid databases raise."""
    try:
        with PaperRepository.open(output_dir, read_only=True,
                                  expected_database_identity=expected_database_identity) as repository:
            revision, records = repository.snapshot()
            return repository_snapshot(records, repository_id=repository.repository_id, revision=revision)
    except PaperDatabaseMissing:
        if expected_database_identity is not None:
            raise
        return RepositorySnapshot(())


def repository_snapshot(records, *, repository_id, revision):
    papers = [RepositoryPaper(record) for record in records]
    papers.sort(key=lambda paper: paper.title or paper.identity_label)
    papers.sort(key=lambda paper: paper.publication_date or '', reverse=True)
    papers.sort(key=lambda paper: paper.discovered_at.isoformat() if paper.discovered_at else '', reverse=True)
    return RepositorySnapshot(tuple(papers), repository_id=repository_id,
                             revision=revision, initialized=True)
