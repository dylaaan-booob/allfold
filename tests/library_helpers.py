"""Isolated SQLite setup for existing application/provider regression fixtures."""
import sqlite3
from contextlib import closing
from uuid import uuid4

from allfold.persistence.paper_database import DATABASE_NAME
from allfold.persistence.paper_models import OutputOwnership
from allfold.persistence.paper_repository import PaperDatabaseMissing, PaperRepository
from allfold.persistence.run_paper_records import metadata_from_run


def seed_paper(repository, *, direct_ids, metadata, additional_identities=()):
    admission = repository.admit_collection(repository.workspace_id, lifecycle_id=uuid4(), branches=(),
        direct_ids=direct_ids, metadata=metadata, additional_identities=additional_identities)
    return repository.finish_collection(admission.token) if admission.admitted else admission.paper


def seed_uncollected_paper(repository, workspace, *, direct_ids, metadata, additional_identities=(),
                           increment_ids=None):
    """Stage a supported saved record from before atomic Collection admission."""
    admission = repository.admit_collection(repository.workspace_id, lifecycle_id=uuid4(),
        branches=('fixture',) if increment_ids is not None else (), direct_ids=direct_ids, metadata=metadata,
        additional_identities=additional_identities)
    assert admission.created and admission.admitted
    if increment_ids is not None:
        repository.commit_collection_branch(admission.token, 'fixture', sequence=1, outcome='completed',
            direct_ids=increment_ids)
    paper = repository.finish_collection(admission.token)
    # No current writer creates a Paper without also recording its first attempt.
    with closing(sqlite3.connect(workspace / DATABASE_NAME)) as connection, connection:
        connection.execute('PRAGMA foreign_keys = ON')
        connection.execute('DELETE FROM paper_collection WHERE paper_id = ?', (str(paper.id),))
    return repository.get(paper.id)


def seed_body(repository, token, relative_path, *, source_url=None, size_bytes=None):
    """Record an already-settled fixture association without opening any file."""
    output = OutputOwnership(temporary='Documents/.fixture-body.pdf', target=relative_path,
        workspace=(0, 0), documents=(0, 0), staging=(0, 0), disposal=(0, 0))
    attempt = repository.begin_download(token, lifecycle_id=uuid4())
    repository.record_download_output(attempt, output)
    return repository.complete_download(attempt, size_bytes=size_bytes, source_url=source_url)


def capture_papers(papers, workspace):
    workspace.mkdir(parents=True, exist_ok=True)
    try:
        repository = PaperRepository.open(workspace)
    except PaperDatabaseMissing:
        repository = PaperRepository.create(workspace)
    with repository:
        return tuple(seed_uncollected_paper(repository, workspace, direct_ids=paper.external_ids,
            metadata=metadata_from_run(paper)) for paper in papers)


def read_papers(workspace):
    with PaperRepository.open(workspace) as repository:
        return repository.list_papers()


def read_paper(workspace, paper_id):
    with PaperRepository.open(workspace) as repository:
        return repository.get(paper_id)
