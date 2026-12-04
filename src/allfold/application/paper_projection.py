"""Application-owned Paper response assembled from saved facts and exact task observations."""

from collections import defaultdict
from dataclasses import asdict, dataclass
from uuid import UUID

from allfold.application.body_downloads import body_generations, body_qualification
from allfold.application.library_sources import RepositorySources
from allfold.application.paper_fields import fields_payload
from allfold.application.paper_task_state import PaperTaskState
from allfold.application.workspace import (
    RepositoryPaper, RepositorySnapshot, repository_snapshot,
)
from allfold.config import ConfigurationError
from allfold.models import EvidenceDate
from allfold.paper_dates import date_value
from allfold.pdf_facts import stable_discovery_url
from allfold.persistence.paper_database import UnsafePaperDatabase
from allfold.persistence.document_files import DocumentFiles
from allfold.persistence.document_state import processing_payload
from allfold.persistence.safe_write import ContentChangedError
from allfold.persistence.paper_repository import PaperStorageError, PaperDatabaseMissing, PaperRepository, StaleWriteError
from allfold.url_safety import normalize_public_http_url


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


def completion_payload(completion):
    if completion is None:
        return None
    return dict(asdict(completion), task_id=str(completion.task_id), active=completion.active)


def _material_payload(material):
    if material is None:
        return None
    reference = material.reference
    return dict(id=material.material_id, original_task_id=str(material.original_task_id), source_version=material.source_version,
                acquired_at=material.acquired_at.isoformat(), available=material.available,
                size_bytes=reference.size_bytes, pdf_source=reference.pdf_source,
                fallback_used=reference.fallback_used, source_url=reference.source_url,
                display_name=material.display_name, acquisition=material.acquisition,
                is_pdf=material.is_pdf, processing=processing_payload(material))


def material_page_payload(repository, paper_id, page, processing):
    items = []
    for material, available in zip(page.materials, page.availability, strict=True):
        result = (material.processing or {}).get('result')
        result_available = False
        if result is not None:
            try:
                DocumentFiles(repository, paper_id, material.material_id).locate(result)
            except FileNotFoundError:
                pass
            except (OSError, PaperStorageError, ValueError):
                result_available = None
            else:
                result_available = True
        facts = _material_payload(material)
        facts.pop('id')
        items.append(dict(facts, material_id=material.material_id, kind=material.kind, available=available,
            processing=processing_payload(material, result_available=result_available,
                ended_before_save=processing.ended_before_save(repository, paper_id, material))))
    return dict(items=items, tasks=page.tasks, next_offset=page.next_offset)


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
        operation=saved.token.operation if saved else None, mode=saved.token.mode if saved else None,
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


def paper_payload(paper: RepositoryPaper, tasks: PaperTaskState, *, repository_open,
                  download_open, connected, source=None, completion=None) -> dict:
    proof_keys = {(item.provider, item.version, date_value(item)) for item in paper.preprint_evidence}
    preprints = [item.model_dump(mode='json', exclude_none=True) for item in paper.preprints
                 if (item.provider, item.version, item.date) not in proof_keys]
    preprints.extend(dict(_date_evidence_payload(item), date=date_value(item)) for item in paper.preprint_evidence)
    return dict(id=str(paper.paper_id), repository_id=str(paper.record.repository_id),
        revision=paper.record.revision, source_key=source.key if source else None,
        source_name=source.name if source else None,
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
        journal_issns=list(paper.actual_journal_issns),
        source_identity=paper.source_identity.model_dump(mode="json") if paper.source_identity else None,
        discovered_at=paper.discovered_at.isoformat() if paper.discovered_at else None,
        completion=completion_payload(completion or paper.record.completion),
        body_present=paper.record.body is not None, body_acquired=paper.record.body_acquired,
        material=_material_payload(paper.record.material),
        download=download_payload(paper.record, tasks, available=download_open, connected=connected),
        occupancy=asdict(tasks.occupancy), admission=dict(repository=repository_open, native=connected))


@dataclass(frozen=True)
class RepositoryView:
    repository: RepositorySnapshot
    sources: tuple[tuple[str, str], ...]
    papers: dict[UUID, dict]
    observation: int
    association_revision: str | None


class PaperProjection:
    def __init__(self, host, *, completion=None):
        self._host = host
        self._completion = completion
        self._source_snapshot = None

    def _capture_configuration(self):
        accepted, epoch = self._host.capture_paper_configuration()
        if accepted is None:
            raise ConfigurationError(self._host.configuration_error or 'Workspace configuration has not been accepted')
        if accepted.workspace_issue is not None:
            raise UnsafePaperDatabase(accepted.workspace_issue)
        return accepted, epoch

    def _open(self, accepted, repository_id=None):
        if accepted.workspace_database is None:
            raise PaperDatabaseMissing('Paper database is missing; creation must be explicit')
        return PaperRepository.open(accepted.config.output_dir, expected_repository_id=repository_id,
            expected_database_identity=accepted.workspace_database, read_only=True)

    def repository(self):
        accepted, epoch = self._capture_configuration()
        try:
            with self._open(accepted) as repository:
                read, sources = self._read_with_sources(accepted, epoch, repository)
                snapshot = repository_snapshot(read.papers, repository_id=repository.repository_id,
                                               revision=read.revision)
            items = self._project(snapshot.papers, read, accepted, sources)
            observation = read.observation
            association_revision = sources.association_revision
        except PaperDatabaseMissing as error:
            if accepted.workspace_database is not None or self._host.has_observed_database(accepted, epoch):
                raise UnsafePaperDatabase('Bound Repository database is missing') from error
            snapshot, items = RepositorySnapshot(()), {}
            observation = 0
            association_revision = None
        names = {}
        for paper in items.values():
            if paper['source_key'] is not None:
                names.setdefault(paper['source_key'], paper['source_name'])
        sources = tuple(sorted(names.items(), key=lambda source: (source[1].casefold(), source[0])))
        return RepositoryView(snapshot, sources, items, observation, association_revision)

    def single(self, paper_id, repository_id, *, fields=False):
        accepted, epoch = self._capture_configuration()
        with self._open(accepted, repository_id) as repository:
            read, sources = self._read_with_sources(accepted, epoch, repository, paper_id=paper_id)
        paper, = read.papers
        payload = self._project((RepositoryPaper(paper),), read, accepted, sources)[paper_id]
        result = dict(repository_id=paper.repository_id, revision=read.revision, observation=read.observation,
                      association_revision=sources.association_revision, paper=payload)
        if fields:
            result['fields'] = fields_payload(paper, read.revision)
        return result

    def batch(self, repository_id, paper_ids):
        accepted, epoch = self._capture_configuration()
        try:
            repository = self._open(accepted, repository_id)
        except StaleWriteError as error:
            raise UnsafePaperDatabase('Different Repository identity') from error
        with repository:
            read, sources = self._read_with_sources(accepted, epoch, repository, paper_ids=paper_ids)
        items = self._project((RepositoryPaper(paper) for paper in read.papers), read, accepted, sources)
        return dict(repository_id=repository_id, revision=read.revision, observation=read.observation,
            association_revision=sources.association_revision, papers=list(items.values()), missing=[paper_id for paper_id in paper_ids if paper_id not in items])

    def fields(self, paper_id, repository_id):
        accepted, epoch = self._capture_configuration()
        with self._open(accepted, repository_id) as repository:
            read = self._host.read_papers(accepted, epoch, repository, paper_id=paper_id)
        paper, = read.papers
        return fields_payload(paper, read.revision)

    def health(self):
        try:
            projection = self.repository()
        except (ConfigurationError, ContentChangedError, PaperStorageError, ValueError, OSError) as error:
            return dict(health_repository=None, health_config_error=str(error))
        return dict(health_repository=dict(initialized=projection.repository.initialized), health_config_error=None)

    def _read_with_sources(self, accepted, epoch, repository, **selection):
        read = self._host.read_papers(accepted, epoch, repository, **selection)
        try:
            sources = self._read_sources(repository, read.revision, accepted.browser)
        except StaleWriteError:
            read = self._host.read_papers(accepted, epoch, repository, **selection)
            sources = self._read_sources(repository, read.revision, accepted.browser)
        return read, sources

    def _read_sources(self, repository, revision, browser):
        key = (repository.repository_id, repository.database_identity, revision, browser.revision)
        cached = self._source_snapshot
        if cached is not None and cached[0] == key:
            return cached[1]
        facts = repository.library_source_facts(expected_revision=revision)
        sources = RepositorySources.read(browser, facts)
        self._source_snapshot = key, sources
        return sources

    def _project(self, papers, read, accepted, sources):
        scope = accepted.browser
        by_issn = defaultdict(set)
        for journal in scope.journals:
            if journal.access_service_id is not None:
                for issn in journal.identifiers:
                    by_issn[issn].add(journal.access_service_id)
        empty = PaperTaskState()
        items = {}
        for paper in papers:
            completion = (self._completion.observed_state(accepted.workspace_database, paper.record.repository_id,
                paper.paper_id, paper.record.completion) if self._completion is not None else paper.record.completion)
            items[paper.paper_id] = dict(paper_payload(paper, read.states.get(paper.paper_id, empty),
                repository_open=read.admission.workspace_open, download_open=read.admission.browser_open,
                connected=read.connected, source=sources.source_for_paper(paper.paper_id), completion=completion),
                observation=read.observation,
                access_service_ids=sorted({service_id for issn in paper.actual_journal_issns
                                           for service_id in by_issn.get(issn, ())}))
        return items
