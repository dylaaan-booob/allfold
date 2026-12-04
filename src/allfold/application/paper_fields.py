"""Existing local Abstract input and selected field clearing, independent of collectors."""
import hashlib
import json

from allfold.persistence.paper_repository import InvalidPaperState, PaperRepository, StaleWriteError
from allfold.persistence.safe_write import workspace_operation_lock


def field_revision(paper):
    metadata = paper.metadata
    values = dict(repository_id=str(paper.repository_id), paper_id=str(paper.id),
        metadata_generation=paper.metadata_generation, operation_generation=paper.operation_generation,
        abstract_generation=paper.abstract_generation, body_acquired=paper.body_acquired,
        fields={name: metadata.model_dump(mode='json')[name] for name in ('abstract', 'authors', 'publication_date')})
    return hashlib.sha256(json.dumps(values, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def fields_payload(paper, revision):
    if paper.body_acquired:
        raise InvalidPaperState('Paper metadata is frozen after body acquisition')
    metadata = paper.metadata
    return dict(repository_id=str(paper.repository_id), snapshot_revision=revision,
        revision=field_revision(paper), abstract=metadata.abstract,
        authors=[author.name for author in metadata.authors], publication_date=metadata.publication_date)


def edit_paper_fields(workspace, repository_id, paper_id, revision, *, reset_fields=None, abstract=None,
                      workspace_registry=None):
    with workspace_operation_lock(workspace, create=False):
        with (workspace_registry._repository(expected_repository_id=repository_id) if workspace_registry else
                PaperRepository.open(workspace, expected_repository_id=repository_id)) as repository:
            paper = repository.get(paper_id)
            fields_payload(paper, repository.revision)
            if field_revision(paper) != revision:
                raise StaleWriteError('Paper fields changed; refresh before editing')
            if reset_fields is not None:
                if not reset_fields or set(reset_fields) - {'abstract', 'authors', 'publication_date'}:
                    raise ValueError('Select Abstract, Authors or Date to clear')
                changes = {name: () if name == 'authors' else None for name in reset_fields}
            else:
                if not isinstance(abstract, str) or not abstract.strip():
                    raise ValueError('Enter a nonempty Abstract')
                changes = {'abstract': abstract}
            return repository.edit_metadata(paper.token, changes)
