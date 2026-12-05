"""Read-only projections of shared Papers and their actual journals."""
from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from allfold.models import ExternalIds
from allfold.persistence.paper_models import PaperRecord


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


def repository_snapshot(records, *, repository_id, revision):
    papers = [RepositoryPaper(record) for record in records]
    papers.sort(key=lambda paper: paper.title or paper.identity_label)
    papers.sort(key=lambda paper: paper.publication_date or '', reverse=True)
    papers.sort(key=lambda paper: paper.discovered_at.isoformat() if paper.discovered_at else '', reverse=True)
    return RepositorySnapshot(tuple(papers), repository_id=repository_id,
                             revision=revision, initialized=True)
