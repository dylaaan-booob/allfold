"""Application-owned Paper response assembled from saved facts and exact task observations."""

from dataclasses import asdict, dataclass
from functools import partial
from uuid import UUID

from allfold.application.body_downloads import body_generations, body_qualification
from allfold.application.paper_fields import fields_payload
from allfold.application.paper_task_state import PaperTaskState
from allfold.application.workspace import (
    JournalIndex, WorkspacePaper, WorkspaceSnapshot, journals_for_paper, load_workspace, service_for_journals, workspace_snapshot,
)
from allfold.config import ConfigurationError
from allfold.models import EvidenceDate
from allfold.paper_dates import date_value
from allfold.pdf_facts import stable_discovery_url
from allfold.persistence.paper_database import UnsafePaperDatabase
from allfold.persistence.paper_repository import PaperStorageError, PaperDatabaseMissing, PaperRepository, StaleWriteError
from allfold.url_safety import normalize_public_http_url


_COLLECTION_WARNINGS = {
    'client-cleanup': '采集已结束，但客户端关闭时发生错误。',
    'native-cleanup': '采集已结束，但辅助页面清理失败。',
    'owner-cleanup': '采集已结束，但浏览器占用释放通知失败。',
}
_DOWNLOAD_WARNINGS = {
    'body-file-cleanup': '下载已结束，但临时文件清理失败。',
    'body-native-cleanup': '下载已结束，但辅助页面清理失败。',
    'discovery-client-cleanup': '下载已结束，但客户端关闭时发生错误。',
    'body-owner-cleanup': '下载已结束，但浏览器占用释放通知失败。',
}


def _date_evidence_payload(event: EvidenceDate) -> dict:
    fact = event.model_dump(mode="json", exclude_none=True, exclude={"url"})
    try:
        url = normalize_public_http_url(event.url)
    except ValueError:
        return fact
    if url:
        fact["url"] = url
    return fact


def _metadata_source_payload(source):
    payload = source.model_dump(mode='json', exclude_none=True, exclude={'url'})
    if url := stable_discovery_url(source.url):
        payload['url'] = url
    return payload


def collection_payload(paper, tasks, *, unavailable_reason, manual_service_id):
    saved = paper.collection
    ended = tasks.ended == 'collection'
    status = 'failed' if ended else paper.collection_status
    eligible = paper.metadata is not None and not paper.excluded and status in {'failed', 'cancelled'}
    reason = None
    if eligible and tasks.occupancy.blocks_retry:
        reason = 'paper-busy'
    elif eligible:
        reason = unavailable_reason
    return dict(status=status, attempt=saved.attempt if saved else 0,
        reason='storage-error' if ended else saved.reason if saved else None,
        warning=_COLLECTION_WARNINGS.get(tasks.collection_warning),
        active=tasks.collection_active,
        cleaning_up=tasks.collection_cleaning_up, retry_available=eligible and reason is None, retry_reason=reason,
        retry_service_id=manual_service_id if eligible else None,
        retry=dict(token=dict(metadata_generation=paper.metadata_generation,
                              operation_generation=paper.operation_generation)),
        branches=[dict(name=branch.name, status='failed' if ended and branch.state in {'queued', 'running'} else branch.state)
                  for branch in saved.branches] if saved else [])


def _retry_availability(paper, read, matches, service_methods):
    admission = read.admission
    if not admission.workspace_open:
        return 'workspace-maintenance', None
    pending_browser = (paper.collection is not None and paper.metadata is not None
            and any(identity.namespace == 'doi' for identity in paper.identities)
            and any(branch.name == 'document' and branch.state not in {'completed', 'skipped'}
                    for branch in paper.collection.branches))
    if not pending_browser:
        return None, None
    service, _ = service_for_journals(matches)
    method = service_methods.get(service)
    manual = service if method == 'manual' else None
    if not admission.browser_open:
        return 'workspace-maintenance', manual
    if service is not None and (admission.all_access_changing or service in admission.changing_services
            or admission.authentication_changing and method == 'carsi'):
        return 'workspace-maintenance', manual
    if service is not None and method is None:
        return 'service-missing', None
    if manual is not None and manual not in read.opened_manual_services:
        return 'service-unprepared', manual
    return None, manual


def download_payload(paper, tasks, *, available, connected):
    permitted, reason = body_qualification(paper, occupied=tasks.occupancy.any, ended=tasks.ended,
        connected=connected, available=available)
    saved, current = paper.download, tasks.download
    ended = tasks.ended == 'body'
    records = [dict(item) for item in tasks.source_observations]
    for index, item in enumerate(records):
        item['subsequent_attempted'] = any(later['pdf_attempt'] > item['pdf_attempt'] for later in records[index+1:])
    return dict(status='failed' if ended else saved.status if saved else 'not_started',
        attempt=saved.token.attempt if saved else 0, reason='storage-error' if ended else saved.reason if saved else None,
        warning=_DOWNLOAD_WARNINGS.get(tasks.download_warning), source_observations=records,
        active=current is not None, cleaning_up=bool(current and current.cleaning_up),
        available=permitted, unavailable_reason=reason,
        task_id=current.task_id if current else None, deadline_ms=current.deadline_ms if current else None,
        cancel_available=bool(current and current.cancel_available),
        received_bytes=current.received_bytes if current else 0, total_bytes=current.total_bytes if current else None,
        progress_sequence=current.progress_sequence if current else 0,
        pdf_source=paper.body.pdf_source if paper.body else None,
        fallback_used=paper.body.fallback_used if paper.body else None,
        qualification=body_generations(paper) if permitted or paper.body is not None else None)


def paper_payload(paper: WorkspacePaper, tasks: PaperTaskState, *, workspace_open, retry_reason,
                  download_open, connected, retry_manual_service_id=None) -> dict:
    metadata = paper.record.metadata
    proof_keys = {(item.provider, item.version, date_value(item)) for item in paper.preprint_evidence}
    preprints = [item.model_dump(mode='json', exclude_none=True) for item in paper.preprints
                 if (item.provider, item.version, item.date) not in proof_keys]
    preprints.extend(dict(_date_evidence_payload(item), date=date_value(item)) for item in paper.preprint_evidence)
    return dict(id=str(paper.paper_id), workspace_id=str(paper.record.workspace_id),
        revision=paper.record.revision, metadata_present=paper.metadata_present,
        excluded=paper.record.excluded, status=paper.status.value if paper.status else None,
        title=paper.title, identity_label=paper.identity_label,
        identities=[dict(namespace=identity.namespace, value=identity.value) for identity in paper.record.identities],
        primary_identity=(dict(namespace=paper.record.primary_identity.namespace,
                               value=paper.record.primary_identity.value) if paper.record.primary_identity else None),
        publication_date=paper.publication_date, abstract=paper.abstract, journal=paper.journal,
        conference=paper.conference, publication_type=paper.publication_type,
        first_public_at=paper.first_public_at, ordinary_dates=list(paper.ordinary_dates), preprints=preprints,
        preprint_relations=[ref.model_dump(mode='json', exclude_none=True) for ref in paper.preprint_relations],
        indexed_terms=[term.model_dump(mode='json', exclude_none=True) for term in paper.indexed_terms],
        author_keywords=list(paper.author_keywords), authors=list(paper.authors),
        external_ids=paper.external_ids.model_dump(exclude_none=True),
        sources=[_metadata_source_payload(source) for source in paper.sources],
        journal_issns=list(paper.journal_issns),
        discovered_at=paper.discovered_at.isoformat() if paper.discovered_at else None,
        notes=metadata.notes if metadata else None,
        collection=collection_payload(paper.record, tasks, unavailable_reason=retry_reason,
                                      manual_service_id=retry_manual_service_id),
        body_present=paper.record.body is not None,
        download=download_payload(paper.record, tasks, available=download_open, connected=connected),
        occupancy=asdict(tasks.occupancy), admission=dict(workspace=workspace_open, native=connected))


@dataclass(frozen=True)
class WorkspaceView:
    workspace: WorkspaceSnapshot
    sources: tuple[tuple[str, str], ...]
    papers: dict[UUID, dict]
    observation: int


class PaperProjection:
    def __init__(self, host):
        self._host = host

    def _capture_configuration(self):
        accepted, epoch = self._host.capture_paper_configuration()
        if accepted is None:
            raise ConfigurationError(self._host.configuration_error or 'Workspace configuration has not been accepted')
        if accepted.workspace_issue is not None:
            raise UnsafePaperDatabase(accepted.workspace_issue)
        return accepted, epoch

    def _open(self, accepted, workspace_id=None):
        if accepted.workspace_database is None:
            raise PaperDatabaseMissing('Paper database is missing; creation must be explicit')
        return PaperRepository.open(accepted.config.output_dir, expected_workspace_id=workspace_id,
            expected_database_identity=accepted.workspace_database, read_only=True)

    def workspace(self):
        accepted, epoch = self._capture_configuration()
        saved = accepted.browser
        try:
            with self._open(accepted) as repository:
                read = self._host.read_papers(accepted, epoch, repository)
                workspace = workspace_snapshot(read.papers, workspace_id=repository.workspace_id,
                                               revision=read.revision)
            items = self._project(workspace.papers, read, saved, full=True)
            observation = read.observation
        except PaperDatabaseMissing as error:
            if self._host.has_observed_database(accepted, epoch):
                raise UnsafePaperDatabase('Bound Workspace database is missing') from error
            workspace, items = WorkspaceSnapshot(()), {}
            observation = 0
        sources = tuple((journal.key, journal.name) for journal in
                        sorted(saved.journals, key=lambda journal: (journal.name.casefold(), journal.key)))
        return WorkspaceView(workspace, sources, items, observation)

    def single(self, paper_id, workspace_id, *, fields=False):
        accepted, epoch = self._capture_configuration()
        with self._open(accepted, workspace_id) as repository:
            read = self._host.read_papers(accepted, epoch, repository, paper_id=paper_id)
        paper, = read.papers
        payload = self._project((WorkspacePaper(paper),), read, accepted.browser)[paper_id]
        result = dict(workspace_id=paper.workspace_id, revision=read.revision, observation=read.observation, paper=payload)
        if fields:
            result['fields'] = fields_payload(paper, read.revision)
        return result

    def batch(self, workspace_id, paper_ids):
        accepted, epoch = self._capture_configuration()
        try:
            repository = self._open(accepted, workspace_id)
        except StaleWriteError as error:
            raise UnsafePaperDatabase('Different Workspace identity') from error
        with repository:
            read = self._host.read_papers(accepted, epoch, repository, paper_ids=paper_ids)
        items = self._project((WorkspacePaper(paper) for paper in read.papers), read, accepted.browser)
        return dict(workspace_id=workspace_id, revision=read.revision, observation=read.observation,
            papers=list(items.values()), missing=[paper_id for paper_id in paper_ids if paper_id not in items])

    def fields(self, paper_id, workspace_id):
        accepted, epoch = self._capture_configuration()
        with self._open(accepted, workspace_id) as repository:
            read = self._host.read_papers(accepted, epoch, repository, paper_id=paper_id)
        paper, = read.papers
        return fields_payload(paper, read.revision)

    def health(self):
        try:
            accepted, _ = self._capture_configuration()
            workspace = (WorkspaceSnapshot(()) if accepted.workspace_database is None
                         else load_workspace(accepted.config.output_dir,
                            expected_database_identity=accepted.workspace_database))
        except (ConfigurationError, PaperStorageError, OSError) as error:
            return dict(health_workspace=None, health_config_error=str(error))
        return dict(health_workspace=dict(initialized=workspace.initialized, issues=workspace.issues),
                    health_config_error=None)

    def _project(self, papers, read, saved, *, full=False):
        matches_for = JournalIndex(saved.journals).matches if full else partial(journals_for_paper, journals=saved.journals)
        empty = PaperTaskState()
        service_methods = {service.id: service.access_method for service in saved.services}
        items = {}
        for paper in papers:
            matches = matches_for(paper)
            journal = matches[0] if len(matches) == 1 else None
            retry_reason, manual_service = _retry_availability(paper.record, read, matches, service_methods)
            items[paper.paper_id] = dict(paper_payload(paper, read.states.get(paper.paper_id, empty),
                workspace_open=read.admission.workspace_open,
                retry_reason=retry_reason, retry_manual_service_id=manual_service,
                download_open=read.admission.browser_open, connected=read.connected),
                journal_key=journal.key if journal else None, observation=read.observation)
        return items
