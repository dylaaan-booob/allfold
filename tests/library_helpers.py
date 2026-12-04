"""Isolated SQLite setup for application and provider regression fixtures."""
from datetime import datetime, timezone
from uuid import uuid4

from allfold.persistence.paper_models import PaperMetadata
from allfold.persistence.paper_repository import PaperDatabaseMissing, PaperRepository


def research_fixture(repository):
    active = next((workspace for workspace in repository.list_workspaces() if workspace.deleted_at is None), None)
    return active or repository.create_workspace('Test Workspace')


def admit_test_paper(repository, *, direct_ids, metadata, additional_identities=()):
    return repository.admit_paper(research_fixture(repository).id, direct_ids=direct_ids,
                                  metadata=metadata, additional_identities=additional_identities)


def seed_paper(repository, *, direct_ids, metadata, additional_identities=()):
    return admit_test_paper(repository, direct_ids=direct_ids, metadata=metadata,
                           additional_identities=additional_identities).paper


def begin_test_completion(repository, paper, operation='api'):
    return repository.begin_completion(paper.id, task_id=uuid4(), operation=operation)


def merge_test_completion(repository, captured, *, identities=(), **fields):
    return repository.commit_completion(captured.token, captured.completion.task_id,
        PaperMetadata(title=captured.metadata.title, **fields), identities=identities)


def seed_body(repository, token, relative_path, *, source_url=None, size_bytes=None, source_version=None):
    """Record an already-settled fixture association, with file proof when present."""
    paper = repository.get(token.paper_id)
    mode = 'initial' if paper.material is None else 'replace' if paper.material.available else 'repair'
    attempt = repository.begin_download(token, lifecycle_id=uuid4(), mode=mode,
        expected_material_id=paper.material.material_id if paper.material else None)
    source = repository.workspace / relative_path
    destination = repository.workspace / attempt.relative_path
    if source.exists():
        destination.parent.mkdir(parents=True, exist_ok=True)
        source.rename(destination)
        info = destination.stat(follow_symlinks=False)
        device, inode = str(info.st_dev), str(info.st_ino)
    else:
        device, inode = '0', '0'
    with repository._database.transaction(write=True) as connection:
        connection.execute("DELETE FROM paper_material WHERE paper_id = ? AND suffix = 'body'", (str(paper.id),))
        connection.execute("""INSERT INTO paper_material
            (paper_id, suffix, relative_path, source_url, source_version, size_bytes, acquired_at, available,
             file_device, file_inode, is_pdf)
            VALUES (?, 'body', ?, ?, ?, ?, ?, 1, ?, ?, 0)""", (str(paper.id), attempt.relative_path,
                source_url, source_version, size_bytes, datetime.now(timezone.utc).isoformat(), device, inode))
        connection.execute('UPDATE paper_core SET body_generation = body_generation + 1 WHERE paper_id = ?', (str(paper.id),))
        connection.execute("""UPDATE paper_download SET status = 'completed', reason = NULL, output = NULL
            WHERE paper_id = ? AND target_key = 'body'""", (str(paper.id),))
        repository._changed(connection, paper.id)
    return repository.get(paper.id)


def capture_papers(papers, workspace):
    workspace.mkdir(parents=True, exist_ok=True)
    try:
        repository = PaperRepository.open(workspace)
    except PaperDatabaseMissing:
        repository = PaperRepository.create(workspace)
    with repository:
        return tuple(admit_test_paper(repository, direct_ids=paper.external_ids,
                                     metadata=PaperMetadata.from_canonical(paper)).paper for paper in papers)


def read_papers(workspace):
    with PaperRepository.open(workspace) as repository:
        return repository.list_papers()


def read_paper(workspace, paper_id):
    with PaperRepository.open(workspace) as repository:
        return repository.get(paper_id)


def read_material_acquisition(service, paper):
    with service.host.research_repository(read_only=True, expected_repository_id=paper.repository_id) as repository:
        return service.materials(repository, paper.id)
