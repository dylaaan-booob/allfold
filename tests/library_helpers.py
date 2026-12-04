"""Isolated SQLite setup for application and provider regression fixtures."""
from dataclasses import replace
from uuid import uuid4

from allfold.identifiers import strong_identifiers
from allfold.persistence.paper_models import DirectIdentity, OutputOwnership, PaperMetadata
from allfold.persistence.paper_repository import PaperDatabaseMissing, PaperRepository


def research_fixture(repository):
    return next((workspace for workspace in repository.list_workspaces() if workspace.deleted_at is None), None
                ) or repository.create_workspace('Test Workspace')


def admit_test_paper(repository, *, direct_ids, metadata, additional_identities=()):
    return repository.admit_paper(research_fixture(repository).id, direct_ids=direct_ids,
                                  metadata=metadata, additional_identities=additional_identities)


def queue_test_collection(repository, *, direct_ids, metadata, lifecycle_id, branches, additional_identities=()):
    formal = admit_test_paper(repository, direct_ids=direct_ids, metadata=metadata,
                              additional_identities=additional_identities)
    admission = repository.queue_collection(formal.paper.token, lifecycle_id=lifecycle_id, branches=branches)
    return replace(admission, created=formal.created)


def submit_test_collection(registry, *, direct_ids, metadata, additional_identities=(),
                           register=True, **options):
    with PaperRepository.open(registry.workspace, expected_repository_id=registry.repository_id) as repository:
        formal = admit_test_paper(repository, direct_ids=direct_ids, metadata=metadata,
                                  additional_identities=additional_identities)
    submit = registry.submit if register else registry.admit
    return submit(token=formal.paper.token, **options)


def seed_paper(repository, *, direct_ids, metadata, additional_identities=()):
    admission = queue_test_collection(repository, lifecycle_id=uuid4(), branches=(),
        direct_ids=direct_ids, metadata=metadata, additional_identities=additional_identities)
    return repository.finish_collection(admission.token) if admission.admitted else admission.paper


def seed_uncollected_paper(repository, workspace, *, direct_ids, metadata, additional_identities=(),
                           increment_ids=None):
    aliases = (*additional_identities, *(DirectIdentity(*key) for key in strong_identifiers(increment_ids)))
    return admit_test_paper(repository, direct_ids=direct_ids, metadata=metadata,
                            additional_identities=aliases).paper


def seed_body(repository, token, relative_path, *, source_url=None, size_bytes=None, source_version=None):
    """Record an already-settled fixture association without opening any file."""
    output = OutputOwnership(temporary='Documents/.fixture-body.pdf', target=relative_path,
        workspace=(0, 0), documents=(0, 0), staging=(0, 0), disposal=(0, 0))
    attempt = repository.begin_download(token, lifecycle_id=uuid4())
    repository.record_download_output(attempt, output)
    return repository.complete_download(attempt, size_bytes=size_bytes, source_url=source_url,
                                        source_version=source_version)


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
