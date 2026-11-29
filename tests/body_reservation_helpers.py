"""Control the scheduler handoff when a test exercises the Registry boundary."""
from allfold.application.body_downloads import _BodyRequest
from allfold.persistence.paper_repository import PaperRepository


def reserve_body(registry, paper_id):
    with PaperRepository.open(registry.workspace) as repository:
        paper = repository.get(paper_id)
    request = _BodyRequest(
        primary=paper.primary_identity,
        candidates=None,
        direct=tuple((item.namespace, item.value) for item in paper.identities),
        prior_attempt=paper.download.token.attempt if paper.download else 0,
    )
    return registry.reserve_body_download(paper.id, expected_token=paper.token, body_request=request)


def end_body(reservation):
    registry = reservation.registry
    with PaperRepository.open(registry.workspace) as repository:
        repository.finish_download(reservation.download_token, status='cancelled', reason='cancelled')
    registry.release(reservation)
