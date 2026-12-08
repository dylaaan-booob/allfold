"""Revision guard for a reader supplying an absent abstract."""

import hashlib

from allfold.persistence.paper_repository import StaleWriteError
from allfold.persistence.safe_write import workspace_operation_lock


def missing_abstract_revision(paper):
    if (paper.metadata.abstract or '').strip():
        return None
    authority = (paper.repository_id, paper.id, paper.metadata_generation,
                 paper.operation_generation, paper.abstract_generation,
                 paper.primary_identity.namespace, paper.primary_identity.value)
    return hashlib.sha256(':'.join(map(str, authority)).encode('ascii')).hexdigest()


def fill_missing_abstract(registry, repository_id, paper_id, revision, abstract):
    with workspace_operation_lock(registry.workspace, create=False):
        with registry._repository(expected_repository_id=repository_id) as repository:
            paper = repository.get(paper_id)
            if missing_abstract_revision(paper) != revision:
                raise StaleWriteError('The Abstract is no longer missing or editable')
            return repository.fill_missing_abstract(paper.token, abstract, expected_target=paper.primary_identity)
