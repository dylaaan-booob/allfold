"""One Paper owner coordinates lazy discovery, Session transport and completion."""
from concurrent.futures import Future
from contextlib import ExitStack, nullcontext
from dataclasses import dataclass, replace, field
from hashlib import sha256
import logging
import time
from types import SimpleNamespace
from typing import Literal
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

from allfold.application.browser_services import browser_workspace_identity
from allfold.application.material_transfer import MaterialTransferError, PublicMaterialTransfer, material_url
from allfold.application.paper_task_state import body_source_payload
from allfold.application.pdf_discovery import saved_pdf_target
from allfold.pagination import fetch_limit, next_offset, sqlite_page
from allfold.pdf_discovery import CandidateResult, CurrentResponse, PdfDiscovery, PdfSourceReadError, SUPPORTED_PDF_TARGET_TYPES
from allfold.pdf_facts import hosted_preprint_url
from allfold.pdf_rules import ARTICLE_TYPES, PdfCandidate, PdfTarget, PdfRuleInputs
from allfold.pdf_responses import access_limited, parse_current_response, reader_context
from allfold.persistence.body_files import ManagedBodyFiles, PDF_SIGNATURE
from allfold.persistence.local_body_files import CurrentBodyFile, material_available
from allfold.persistence.material_imports import ImportSource, create_handoff
from allfold.persistence.paper_database import UnsafePaperDatabase
from allfold.persistence.paper_models import MaterialId, MaterialRecord
from allfold.persistence.paper_repository import PaperRecord, StaleWriteError, InvalidPaperState, PaperStorageError
from allfold.persistence.safe_write import ContentChangedError
from allfold.providers.provider_http import Cancelled, ProviderBudgetExceeded
from allfold.recovery_diagnostics import SCHEMA


_BODY_API_SCOPES = {
    'elsevier': ('api.elsevier.com', '/content/article/'),
    'wiley_tdm': ('api.wiley.com', '/onlinelibrary/tdm/v1/articles/'),
    'aps_harvest': ('harvest.aps.org', '/v2/journals/articles/'),
}


_PUBLIC_MATERIAL_REASONS = frozenset(SCHEMA['fields']['pdf_reason']['enum']) | {
    'failed', 'local_failure', 'closed', 'submission-failed', 'submission_failed', 'cleanup-unconfirmed',
    'output-cleanup', 'material-file', 'incomplete-import', 'redirect-location',
    'supplement-response', 'supplement-transport', 'incomplete-response',
    'version-changed',
}

_LOGGER = logging.getLogger(__name__)


def _material_reason(reason):
    return reason if reason is None or reason in _PUBLIC_MATERIAL_REASONS else 'unknown'


@dataclass(frozen=True)
class _BodyRequest:
    primary: object
    candidates: tuple | None
    progress: object = None
    target: object = None
    facts: tuple = ()
    http_options: object = field(default=None, repr=False)
    direct: tuple = ()
    prior_attempt: int = 0
    service_id: str | None = None
    service_reason: str | None = None
    service_ids: tuple[str, ...] = ()
    kind: str = 'body'
    operation: str = 'download'
    mode: str = 'initial'
    expected_material_id: MaterialId | None = None
    filename: str | None = None
    source_version: str | None = None
    url: str | None = field(default=None, repr=False)
    import_source: ImportSource | None = field(default=None, repr=False)
    public_transfer: object = field(default=None, repr=False)
    captured_paper: PaperRecord | None = field(default=None, repr=False)
    require_abstract: bool = False
    formal_only: bool = False


@dataclass(frozen=True)
class BodyResult:
    status: str
    paper: PaperRecord | None = None
    candidate_result: CandidateResult | None = None
    terminal_reason: str | None = None


@dataclass(frozen=True)
class MaterialTask:
    task_id: str
    attempt: int
    kind: str
    material_id: MaterialId
    expected_material_id: MaterialId | None
    operation: str
    mode: str
    status: str
    reason: str | None
    can_cancel: bool
    received_bytes: int
    total_bytes: int | None
    terminal_status: str | None
    terminal_reason: str | None
    release_state: str
    source_observations: list[dict] | None
    recovery: list[dict] | None
    cleanup_warning: str | None


@dataclass(frozen=True)
class MaterialPage:
    materials: tuple[MaterialRecord, ...]
    availability: tuple[bool | None, ...]
    tasks: tuple[MaterialTask, ...]
    next_offset: int | None


@dataclass(frozen=True)
class MaterialLocation:
    status: Literal['available', 'missing', 'uncheckable']
    original_task_id: UUID
    source_version: str | None
    path: str | None = None


def complete_attempt(reservation, repository, files, output, *, source_url=None, pdf_source=None, fallback_used=None,
                     source_version=None):
    """Publish the closed transport and associate its exact original attempt.

    The caller must already have awaited the actual transport/writer terminal.
    No SQLite write transaction surrounds filesystem publication.
    """
    registry = reservation.registry
    token = reservation.download_token
    with registry.paper_gate():
        registry._require_live(reservation, check_deadline=False)
        registry._require_reservation(reservation, repository)
    size_bytes = files.publish(output)
    for error in files.cleanup_errors:
        registry._fault(reservation, 'body-file-cleanup', error)
    with registry.paper_gate():
        registry._require_live(reservation, check_deadline=False)
        # Filesystem/SQLite are separate operations. Check the original library
        # identity here; the transaction owns Paper/attempt eligibility.
        if registry._identity != registry._path_identity():
            raise StaleWriteError('Workspace path or database was replaced')
        is_pdf = files.verify_published(output, size_bytes)
        if reservation.body_request.formal_only and not is_pdf:
            raise MaterialTransferError('non-pdf')
        replaced = repository.material(reservation.paper_id, token.expected_material_id) if token.expected_material_id else None
        paper = repository.complete_download(token, size_bytes=size_bytes, is_pdf=is_pdf, source_url=source_url,
            pdf_source=pdf_source, fallback_used=fallback_used, source_version=source_version,
            direct_identities=reservation.body_request.direct)
        reservation.committed = True
        if registry.on_original_associated is not None:
            try:
                registry.on_original_associated(registry, paper.id, token.material_id, replaced)
            except Exception as error:
                registry._fault(reservation, 'document-processing-admission', error)
    if replaced is not None:
        try:
            files.retire_replaced_original(output, replaced)
        except (OSError, PaperStorageError) as error:
            registry._fault(reservation, 'body-file-cleanup', error)
    return paper


def _source_projection(url):
    # Signed/session request spelling stays operation-local, never in provenance.
    parsed = urlsplit(url)
    if parsed.username is not None or parsed.password is not None:
        return None
    return urlunsplit((parsed.scheme, parsed.netloc, '/', '', ''))[:2048]


def _managed_files(reservation):
    registry, token = reservation.registry, reservation.download_token
    return ManagedBodyFiles(registry.workspace, token, expected_workspace=registry._identity[0])


def _start_reservation(reservation, repository):
    registry = reservation.registry
    with registry.paper_gate():
        registry._require_live(reservation)
        registry._require_reservation(reservation, repository)
        repository.mark_download_running(reservation.download_token)
        timer = registry._start_execution(reservation)
        reservation.deadline_ms = int((time.time() + reservation.deadline - time.monotonic()) * 1000)
        registry.paper_changed(reservation.paper_id)
        return timer


def _finish_unpublished(reservation, repository, result):
    registry = reservation.registry
    if result.status == 'completed' or reservation.cleanup_failed:
        return result
    if result.status in {'cancelled', 'stale'} and reservation.cancel_reason == 'expired':
        result = BodyResult('expired')
    if reservation.output is not None:
        try:
            with _managed_files(reservation) as files:
                files.cleanup(reservation.output)
            repository.record_download_output(reservation.download_token, None)
            reservation.output = None
        except (OSError, ValueError, PaperStorageError) as error:
            registry._fault(reservation, 'body-file-cleanup', error)
            result = BodyResult('local_failure', candidate_result=CandidateResult('local_failure', diagnostic='output-cleanup'))
    cancelled = result.status in {'cancelled', 'stale', 'expired'}
    reason = result.candidate_result.diagnostic if result.candidate_result and not cancelled else None
    if cancelled and reservation.cancel_reason == 'version-changed':
        reason = reservation.cancel_reason
    with registry.paper_gate():
        repository.finish_download(reservation.download_token, status='cancelled' if cancelled else 'failed',
                                   reason=reason or result.status)
        _, attempt, _ = registry.material_observations(reservation.download_token)
        if attempt is not None:
            attempt.terminal_reason = result.terminal_reason
    return result


def _consume_handoff(reservation):
    source = reservation.body_request.import_source
    if source is not None and source.handoff_id is not None:
        try:
            with source.open() as held:
                held.consume()
        except (OSError, PaperStorageError) as error:
            reservation.registry._fault(reservation, 'body-file-cleanup', error)


def _copy_import(source, writer, kind, guard, progress):
    with source.open() as held:
        total = held.verify()
        received = 0
        while True:
            guard()
            chunk = held.stream.read(256 * 1024)
            if not chunk:
                break
            if received == 0 and kind == 'body' and not chunk.startswith(PDF_SIGNATURE):
                raise MaterialTransferError('non-pdf')
            writer.write(chunk)
            received += len(chunk)
            progress(dict(received_bytes=received, total_bytes=total))
        if not received or held.verify() != received:
            raise MaterialTransferError('incomplete-import')


def _run_explicit(reservation, request, progress):
    registry = reservation.registry
    result = BodyResult('failed')
    timer = None
    try:
        with registry._repository() as repository:
            try:
                timer = _start_reservation(reservation, repository)
                with _managed_files(reservation) as files:
                    output = reservation.output = files.prepare()
                    with registry.paper_gate():
                        registry._require_live(reservation)
                        repository.record_download_output(reservation.download_token, output)
                    guard = reservation.guard
                    with files.writer(output) as writer:
                        if request.import_source is not None:
                            _copy_import(request.import_source, writer, request.kind, guard, progress)
                            origin = None
                        else:
                            final_url = request.public_transfer.receive(request.url, writer,
                                guard=guard, progress=progress, deadline=reservation.deadline)
                            origin = _source_projection(final_url)
                    guard()
                    timer.cancel()
                    timer.join()
                    paper = complete_attempt(reservation, repository, files, output, source_url=origin,
                        source_version=request.source_version)
                    result = BodyResult('completed', paper)
            except MaterialTransferError as error:
                result = BodyResult('failed', candidate_result=CandidateResult.failed(str(error)))
            except (TimeoutError, ProviderBudgetExceeded):
                result = BodyResult('expired')
            except Cancelled:
                result = BodyResult('cancelled')
            except StaleWriteError:
                result = BodyResult('cancelled' if reservation.cancel_event.is_set() else 'stale')
            except InvalidPaperState:
                result = BodyResult('cancelled' if reservation.cancel_event.is_set() or registry.stopped else 'stale')
            except (OSError, PaperStorageError):
                result = BodyResult('local_failure', candidate_result=CandidateResult('local_failure', diagnostic='material-file'))
            finally:
                result = _finish_unpublished(reservation, repository, result)
    except Exception as error:
        if result.status != 'completed':
            raise
        registry._fault(reservation, 'body-owner-cleanup', error)
    finally:
        if timer is not None:
            timer.cancel()
            timer.join()
        _consume_handoff(reservation)
    return result


def _record_source(reservation, stage, rule, reason, attempt, *, origin=None, fallback=None, service_id=None):
    if reason not in SCHEMA['fields']['pdf_reason']['enum']:
        reason = 'source-failed'
    value = dict(pdf_stage=stage, pdf_rule=rule, pdf_reason=reason, pdf_attempt=attempt)
    if service_id is not None:
        value['service_id'] = service_id
    if fallback is not None:
        value['fallback_used'] = fallback
    if origin and (public_origin := _source_projection(origin)):
        value['source_origin'] = public_origin
    reservation.registry.record_body_source(reservation, value)


def _consume_access(reservation, repository, files, candidate, progress, *, dispatched, recover_service=False):
    from allfold.application.workspace_registry import PaperAccessBusy, PaperAccessRevoked
    try:
        with reservation.registry.access_operation(reservation, candidate.access) as operation:
            result, output, final_url = _consume(operation, repository, files, candidate, progress,
                dispatched=dispatched, recover_service=recover_service)
            rejected = None
            if output is not None and result.pdf_type and result.transfer_complete:
                if not candidate.accepts_transfer(final_url):
                    rejected = 'source-failed'
                elif reservation.body_request.formal_only and candidate.verified_publication_version() is None:
                    rejected = 'unverified-publication-version'
            if rejected:
                files.cleanup(output)
                repository.record_download_output(reservation.download_token, None)
                reservation.output = None
                result, output, final_url = CandidateResult.failed(rejected), None, ''
            elif result.response is not None and not candidate.accepts_url(result.response.url):
                result = CandidateResult.failed()
            operation.transfer_complete = result.pdf_type and result.transfer_complete
            if not operation.transfer_complete and result.kind != 'local_failure':
                reservation.registry._guard(operation)
    except (PaperAccessBusy, PaperAccessRevoked) as error:
        # Recheck only the parent: user cancel/expiry/stale Paper must still end
        # the whole attempt. Service loss ends just this already settled access.
        reservation.registry._guard(reservation)
        if reservation.output is not None:
            files.cleanup(reservation.output)
            repository.record_download_output(reservation.download_token, None)
            reservation.output = None
        if isinstance(error, PaperAccessBusy):
            result = CandidateResult('skipped', diagnostic='condition-unavailable')
        else:
            result = CandidateResult.failed('service-invalidated')
        output, final_url = None, ''
    # The access operation has settled. Successful output stays pinned through
    # publication. Exceptions keep the existing attempt-level cleanup path.
    if output is None:
        files.release_candidate_directories()
    return result, output, final_url


def _resume_body_access(reservation, repository, files, candidate, progress, *, dispatched, fallback):
    """Retry an affected Session GET before any output can be associated."""
    from allfold.application.task_authority import ServiceAccessUnavailable
    try:
        authority = candidate.access or reservation.registry._authority(reservation.body_request.service_id, (),
            inputs=reservation.inputs)
        access = authority.native_access()
        if not (access.service_entry or access.access_url):
            return fallback
        return _consume_access(reservation, repository, files, replace(candidate, access=authority), progress,
            dispatched=dispatched, recover_service=True)
    except (ServiceAccessUnavailable, InvalidPaperState):
        reservation.registry._guard(reservation)
        return fallback


def _consume(reservation, repository, files, candidate, progress, *, dispatched, recover_service=False):
    registry = reservation.registry
    registry._guard(reservation)
    from allfold.application.native_body_downloads import native_applicable, record_native_dispatch, transfer_native
    if native_applicable(candidate):
        native = transfer_native(reservation, repository, files, candidate, progress, dispatched=dispatched)
        if not (native.result.pdf_type and native.result.transfer_complete) and native.output is not None:
            files.cleanup(native.output)
            repository.record_download_output(reservation.download_token, None)
            reservation.output = None
            return native.result, None, native.final_url
        return native.result, native.output, native.final_url
    if candidate.action:
        return CandidateResult('skipped', diagnostic='native-unavailable'), None, ''
    credential = None
    if candidate.credential:
        secret = dict((reservation.body_request.http_options or {}).get('credentials', ())).get(candidate.credential)
        scope = _BODY_API_SCOPES.get(candidate.credential)
        url = urlsplit(candidate.url)
        if not secret or not scope:
            return CandidateResult('skipped', diagnostic='credential-unavailable'), None, ''
        if (url.scheme != 'https' or url.hostname != scope[0] or (url.port or 443) != 443
                or not url.path.startswith(scope[1])):
            return CandidateResult.failed('credential-scope'), None, ''
        credential = dict(kind=candidate.credential, value=secret)
    output = files.prepare()
    reservation.output = output
    try:
        with registry.paper_gate():
            registry._require_live(reservation)
            repository.record_download_output(reservation.download_token, output)
    except BaseException:
        files.cleanup(output)
        raise
    registry._guard(reservation)
    registry._ensure_browser_owner(reservation)
    remaining = reservation.deadline - time.monotonic()
    payload = reservation.authority.native_access().payload() | dict(
        workspace_identity=browser_workspace_identity(registry._identity[0]),
        workspace_root=str(registry.workspace), paper_id=str(reservation.paper_id),
        output=output.model_dump(mode='json'), attempt=reservation.download_token.attempt,
        attempt_id=f'{reservation.lifecycle_id}:{reservation.download_token.attempt}',
        url=candidate.url, referer=candidate.referer, deadline_ms=int((time.time()+remaining)*1000),
        workflow_id=reservation.workflow_id, task_id=reservation.task_id,
        parent_task_id=reservation.parent_task_id)
    if credential is not None:
        payload['pdf_credential'] = credential
    if candidate.referer is None and candidate.target.article_url:
        payload['cookie_source'] = candidate.target.article_url
    if candidate.recover_access:
        payload['recover_access'] = True
    if recover_service:
        payload['recover_service'] = True
    with registry.paper_gate():
        registry._require_live(reservation)
        registry._require_reservation(reservation, repository)
        future = registry.bridge.execute('stream_paper_body', payload, progress)
        if not isinstance(future, Future):
            raise TypeError('Body transport requires a real native Future')
        reservation.native_future = future
    record_native_dispatch(future, candidate, dispatched)
    value = future.result()  # The authenticated native terminal follows pipeline and fd close.
    registry.record_body_native_recovery(reservation, value)
    if future.cancelled():
        raise RuntimeError('Native Future cancellation does not prove file close')
    if not isinstance(value, dict):
        raise ValueError('Invalid body transport result')
    if value.get('resource_closed') is False:
        error = RuntimeError('Native writer close is unconfirmed')
        registry.fail_reservation(reservation, phase='body-native-cleanup', error=error, unconfirmed=True)
        raise error
    kind = value.get('kind')
    if (kind == 'pdf' and value.get('outcome') == 'stream_complete' and value.get('pdf_type') is True
            and value.get('transfer_complete') is True and tuple(value.get('output_file', ())) == output.file
            and type(value.get('size_bytes')) is int and value['size_bytes'] >= 0):
        return CandidateResult.pdf(transfer_complete=True), output, value['final_url']
    if kind == 'redirect':
        current = value.get('response', {})
        response = CurrentResponse(url=current['url'], content_type='', status=current['status'],
            redirect_url=current['location'])
        result = (CandidateResult.current(response) if parse_current_response(candidate, response)
            else CandidateResult.failed('redirect-scope'))
    elif kind == 'response':
        current = value.get('response', {})
        access=current.get('access')
        if access is None:
            from allfold.http_access import html_access
            detected = html_access(current['body'], current['status'])
            access = {'cloudflare': 'challenge', 'login': 'login'}.get(detected)
        result = CandidateResult('response', response=CurrentResponse(url=current['url'], content_type=current['content_type'],
            status=current['status'], body=current['body'].encode(), access=access, partial=current.get('partial', False),
            context_changed=current.get('context_changed', False), context_key=current.get('context_key')),
            diagnostic='access-'+access if access in {'challenge','login','authorization'} else None)
    else:
        reason = 'file-io' if kind == 'local_failure' else None
        if kind == 'failed':
            diagnostic = value.get('diagnostic_code')
            if diagnostic in SCHEMA['fields']['pdf_reason']['enum']:
                reason = diagnostic
        result = CandidateResult(kind if kind in {'pending','failed','local_failure','cancelled','stale','expired'} else 'failed',
            diagnostic=reason)
    # Never start the next candidate until this writer/output actually settled.
    files.cleanup(output)
    repository.record_download_output(reservation.download_token, None)
    reservation.output = None
    return result, None, ''


def _document_candidates(reservation, repository, candidate, response=None):
    """Use fixed article/reader Document access under the original body authority."""
    reader = reader_context(candidate, response.url) if response is not None else None
    if reader is None:
        article = candidate.target.article_url
        confirmed = urlsplit(article or '')
        current = urlsplit(response.url) if response is not None else confirmed
        if (article is None or (current.scheme,current.netloc,current.path) != (confirmed.scheme,confirmed.netloc,confirmed.path)
                or confirmed.hostname not in {'www.sciencedirect.com', 'sciencedirect.com'}):
            return None
    from allfold.application.pdf_discovery import PdfDiscoveryContext
    from allfold.application.document_metadata import read_document_pdf_clues, DocumentMetadataFailed
    context = PdfDiscoveryContext(reservation, repository)
    blocked = False
    try:
        try:
            parsed = read_document_pdf_clues(context,
                confirmed_article_url=candidate.target.article_url, reader=reader)
        except DocumentMetadataFailed:
            parsed = None
            value = context.native[-1].result() if context.native else None
            diagnostic = value.get('diagnostic', {}) if isinstance(value, dict) else {}
            if isinstance(diagnostic, dict):
                blocked = (diagnostic.get('code') in {'verification_page','content_access_blocked','site_restricted'}
                    or diagnostic.get('code') == 'http_error' and diagnostic.get('status') in {401,403,407,418,429})
    finally:
        try:
            context.close_native()
        except BaseException as error:
            from allfold.application.workspace_registry import _CleanupUnconfirmed
            reservation.registry.fail_reservation(reservation, phase='body-reader-cleanup', error=error,
                unconfirmed=isinstance(error, _CleanupUnconfirmed))
            raise
    if time.monotonic() >= reservation.deadline:
        raise TimeoutError('Body reader parent deadline expired')
    context.guard()
    if blocked:
        raise PdfSourceReadError('Reader access refused', diagnostic='access-blocked')
    return replace(parsed, current_candidates=tuple(replace(candidate, url=item.url, reader_kind=item.reader_kind,
        referer=item.referer, action=item.action, credential=None, accept=None)
        for item in parsed.current_candidates)) if parsed is not None else None


class _BodyDiscoveryIO:
    """Reuse scoped PDF/API IO and the established live reader under this owner."""
    def __init__(self, reservation, repository):
        from allfold.pdf_http import PdfDiscoveryIO
        self.reservation, self.repository = reservation, repository
        self.io = PdfDiscoveryIO(None)
        self.resources = ExitStack()
        self.oce_authority = None
        self.recovered_challenges = set()
        self.ebsco_record = None
        self.ebsco_viewer_url = None
        self.openalex_available = reservation.body_request.candidates is None

    def _http(self):
        if self.io.http is None:
            reservation = self.reservation
            registry = reservation.registry
            options = dict(reservation.body_request.http_options or {})
            options['recovery_observer'] = lambda event, details: registry.record_body_provider_recovery(
                reservation, event, details)
            http, _openalex = self.resources.enter_context(registry.factory.open_pdf_discovery(
                cancel_event=reservation.cancel_event, request_guard=reservation.guard,
                deadline=reservation.deadline, http_options=options,
                limits=reservation.inputs.config.workflow.provider_http if reservation.inputs else None))
            self.io.http = http
        return self.io

    def query_missing(self, *args):
        yield from self._http().query_missing(*args)

    def openalex(self, doi):
        from allfold.application.pdf_discovery import query_captured_openalex
        return query_captured_openalex(self.reservation, doi, self.reservation.body_request.http_options)

    def document(self, target):
        return self._read(lambda operation, io: io.document(target))

    def ebsco_candidates(self, target, probe_direct=False):
        request = self.reservation.body_request
        if not request.service_id or not target.identity_doi or target.content_type not in {'journal-article', 'unknown'}:
            return None
        from allfold.application.task_authority import ServiceAccessUnavailable
        try:
            authority = self.reservation.registry._authority(request.service_id, (), inputs=self.reservation.inputs)
        except ServiceAccessUnavailable:
            return None
        except (OSError, ValueError, RuntimeError, InvalidPaperState):
            raise PdfSourceReadError('EBSCO access changed', diagnostic='service-invalidated',
                service_id=request.service_id) from None
        binding = authority.native_access()
        if binding.pdf_source != 'ebsco' and not (probe_direct and binding.access_url):
            return None
        return self._read_ebsco(target, authority, 'ebsco')

    def ebsco_viewer(self, candidate):
        return self._read_ebsco(candidate.target, candidate.access, 'ebsco-viewer',
            prepared_record=self.ebsco_record, prepared_viewer=self.ebsco_viewer_url)

    def _read_ebsco(self, target, authority, mode, *, prepared_record=None, prepared_viewer=None):
        parsed = self._read(lambda operation, io: io.document(target, prepared_source=mode,
            prepared_record=prepared_record, prepared_viewer=prepared_viewer), authority)
        if parsed is None or not parsed.current_candidates:
            raise PdfSourceReadError('No licensed EBSCO PDF entry', diagnostic='no-pdf-entry',
                service_id=authority.service_id)
        if mode == 'ebsco':
            self.ebsco_record = (parsed.current_landing_url
                if any(item.field == 'ebsco_download_link' for item in parsed.current_candidates) else None)
            self.ebsco_viewer_url = parsed.ebsco_viewer_url
        return tuple(PdfCandidate(target, 'P4', 'R073', 'ebsco', item.url,
                referer=item.referer, field=item.field if mode == 'ebsco' else None, access=authority, referer_observed=True)
            for item in parsed.current_candidates
            if item.stage == 'P4' and item.rule_id == 'R073' and item.action is None and item.reader_kind is None)

    def reader(self, candidate, response):
        # The same live parser also handles a ScienceDirect article fallback.
        def read(operation, _io):
            parsed = _document_candidates(operation, self.repository, candidate, response)
            if parsed is not None or response.access != 'challenge' or candidate.action or candidate.credential:
                return parsed
            actual, request, source = (sha256(urlsplit(value or '')._replace(fragment='').geturl().encode()).digest()
                                       for value in (response.url, candidate.url, candidate.referer))
            challenge = (actual, request, source, operation.service_id, response.status, response.context_key)
            if challenge in self.recovered_challenges or reader_context(candidate, response.url):
                return None
            self.recovered_challenges.add(challenge)
            # Recovery and transfer share one native owner so the actual Page
            # context is available to the succeeding Session GET.
            return SimpleNamespace(current_candidates=(replace(candidate, url=response.url,
                reader_kind=None, recover_access=True),))
        return self._read(read, candidate.access)

    def oce_access(self, candidate, response):
        if response.status != 200 or access_limited(response):
            return False
        from allfold.application.task_authority import ServiceAccessUnavailable
        request = self.reservation.body_request
        if request.service_reason:
            raise PdfSourceReadError('Institutional Reader needs an unambiguous saved Service',
                diagnostic=request.service_reason, service_id=request.service_id, service_ids=request.service_ids)
        if self.oce_authority is None:
            try:
                self.oce_authority = self.reservation.registry._authority(request.service_id, (), inputs=self.reservation.inputs)
            except ServiceAccessUnavailable as error:
                raise PdfSourceReadError('Institutional Reader access is unavailable',
                    diagnostic=error.diagnostic, service_id=request.service_id) from None
            except (OSError, ValueError, RuntimeError, InvalidPaperState):
                raise PdfSourceReadError('Institutional Reader access changed',
                    diagnostic='service-invalidated', service_id=request.service_id) from None
        return self._read(lambda operation, io: io.oce_access(candidate, response), self.oce_authority)

    def oce_reader(self, candidate, response):
        parsed = self._read(lambda operation, io: io.oce_reader(candidate, response), self.oce_authority)
        if parsed is not None:
            # The retained institution capability also owns its observed PDF,
            # including HTTPS/CDN continuations. P5 starts independently.
            values = parsed.current_candidates
            if not values and parsed.reader_result is not None:
                navigation = parsed.reader_result
                values = (replace(candidate, url=navigation.url, referer=navigation.referer,
                    action=None, reader_kind=None),)
            parsed = replace(parsed, current_candidates=tuple(replace(candidate,
                url=item.url, referer=item.referer, action=item.action, reader_kind=item.reader_kind,
                access=self.oce_authority) for item in values))
        return parsed

    def _read(self, read, authority=None):
        from allfold.application.workspace_registry import PaperAccessBusy, PaperAccessRevoked, _CleanupUnconfirmed
        from allfold.application.pdf_discovery import PdfDiscoveryContext
        from allfold.pdf_http import PdfDiscoveryIO
        try:
            with self.reservation.registry.access_operation(self.reservation, authority) as operation:
                context = PdfDiscoveryContext(operation, self.repository)
                try:
                    try:
                        parsed = read(operation, PdfDiscoveryIO(None, document_context=context))
                        context.guard()
                        return parsed
                    except PdfSourceReadError:
                        context.guard()
                        value = context.native[-1].result() if context.native else None
                        diagnostic = value.get('diagnostic', {}) if isinstance(value, dict) else {}
                        if isinstance(diagnostic, dict) and (diagnostic.get('code') in {
                                'verification_page', 'content_access_blocked', 'site_restricted'}
                                or diagnostic.get('code') == 'http_error' and diagnostic.get('status') in {401,403,407,418,429}):
                            raise PdfSourceReadError('Document access refused', diagnostic='access-blocked') from None
                        raise
                finally:
                    try:
                        context.close_native()
                    except BaseException as error:
                        self.reservation.registry.fail_reservation(self.reservation, phase='body-reader-cleanup', error=error,
                            unconfirmed=isinstance(error, _CleanupUnconfirmed))
                        raise
        except (PaperAccessBusy, PaperAccessRevoked) as error:
            self.reservation.registry._guard(self.reservation)
            diagnostic = 'condition-unavailable' if isinstance(error, PaperAccessBusy) else 'service-invalidated'
            raise PdfSourceReadError('Institutional Reader access is unavailable', diagnostic=diagnostic,
                service_id=authority.service_id if authority else None) from None

    def close(self):
        try:
            self.resources.close()
        except BaseException as error:
            self.reservation.registry.fail_reservation(self.reservation, phase='discovery-client-cleanup', error=error)


def _run(reservation, request, progress):
    registry = reservation.registry
    result = BodyResult('failed')
    timer = None
    try:
        with registry._repository() as repository:
            try:
                timer = _start_reservation(reservation, repository)
                with ExitStack() as resources:
                    files = resources.enter_context(_managed_files(reservation))
                    io = _BodyDiscoveryIO(reservation, repository)
                    resources.callback(io.close)
                    options = request.http_options or {}
                    capabilities = frozenset(name for name, secret in dict(options.get('credentials', ())).items() if secret)
                    selected = PdfRuleInputs(request.target, credentials=capabilities)
                    transferred = {}
                    recovered_service = False
                    def consume(candidate):
                        nonlocal result, recovered_service
                        candidate_result, output, final_url = _consume_access(reservation, repository, files, candidate, progress,
                            dispatched=coordinator.source_dispatched)
                        if (not recovered_service and request.service_id and not candidate.action and not candidate.credential
                                and candidate_result.diagnostic == 'access-login'):
                            recovered_service = True
                            candidate_result, output, final_url = _resume_body_access(
                                reservation, repository, files, candidate, progress, dispatched=coordinator.source_dispatched,
                                fallback=(candidate_result, output, final_url))
                        result = BodyResult(candidate_result.kind, candidate_result=candidate_result)
                        if output is not None:
                            transferred.update(output=output, final_url=final_url)
                        if candidate_result.pdf_type and candidate_result.transfer_complete:
                            timer.cancel()
                            timer.join()
                        return candidate_result
                    coordinator = PdfDiscovery(request.target, facts=request.facts, inputs=selected, io=io,
                        candidates=request.candidates, guard=lambda: registry._guard(reservation),
                        cancel_event=reservation.cancel_event, deadline=reservation.deadline,
                        observe=lambda value: _record_source(reservation, value['stage'], value['rule'], value['reason'],
                            value['attempt'], origin=value['origin'], fallback=value['fallback'], service_id=value.get('service_id')))
                    discovery = coordinator.run(consume)
                    if discovery.status == 'transferred':
                        candidate = discovery.candidate
                        version = (candidate.verified_publication_version() if request.formal_only else
                                   candidate.transferred_version(transferred['final_url']))
                        saved = complete_attempt(reservation, repository, files, transferred['output'],
                            source_url=_source_projection(transferred['final_url']), pdf_source=discovery.pdf_source,
                            fallback_used=discovery.fallback_used, source_version=version)
                        result = BodyResult('completed', saved, CandidateResult.pdf(transfer_complete=True))
                        _record_source(reservation, discovery.pdf_source, discovery.candidate.rule_id, 'transferred',
                            coordinator.source_attempt,
                            origin=transferred['final_url'], fallback=discovery.fallback_used)
                    elif discovery.status in {'cancelled', 'stale', 'expired', 'local-failure'}:
                        result = BodyResult(discovery.status.replace('-', '_'), candidate_result=result.candidate_result)
                    elif discovery.status == 'exhausted' and any(reason == 'native-unsupported'
                            for _, _, reason in discovery.diagnostics):
                        result = BodyResult('failed', candidate_result=CandidateResult('skipped', diagnostic='native-unsupported'))
                    elif result.status == 'skipped':
                        result = BodyResult('failed', candidate_result=result.candidate_result)
                    else:
                        reason = (result.candidate_result.diagnostic if result.candidate_result else None) or next((code
                            for _, _, code in reversed(discovery.diagnostics) if code not in {'partial-response','no-pdf-entry'}), None)
                        result = BodyResult('failed', candidate_result=CandidateResult.failed(reason or 'no-pdf-candidates'))
                    if discovery.status == 'exhausted':
                        result = replace(result, terminal_reason='no-pdf-candidates')
            except MaterialTransferError as error:
                result = BodyResult('failed', candidate_result=CandidateResult.failed(str(error)))
            except (TimeoutError, ProviderBudgetExceeded):
                result = BodyResult('expired')
            except Cancelled:
                result = BodyResult('cancelled')
            except StaleWriteError:
                result = BodyResult('cancelled' if reservation.cancel_event.is_set() else 'stale')
            except InvalidPaperState:
                result = BodyResult('cancelled' if reservation.cancel_event.is_set() or registry.stopped else 'stale')
            except FileExistsError:
                result = BodyResult('local_failure', candidate_result=CandidateResult('local_failure', diagnostic='path-conflict'))
            except PaperStorageError:
                if result.status != 'completed':
                    result = BodyResult('local_failure', candidate_result=CandidateResult('local_failure', diagnostic='storage-error'))
            except Exception:
                if result.status != 'completed':
                    result = BodyResult('local_failure', candidate_result=CandidateResult('local_failure', diagnostic='local-completion'))
            finally:
                result = _finish_unpublished(reservation, repository, result)
    except Exception as error:
        if result.status != 'completed':
            raise
        registry._fault(reservation, 'body-owner-cleanup', error)
    finally:
        if timer is not None:
            timer.cancel()
            timer.join()
    return result


def _settled(reservation, actual):
    registry = reservation.registry
    if reservation.future.done():
        return
    try:
        result = actual.result()
    except BaseException as error:
        registry.fail_reservation(reservation, phase='body-terminal-write', error=error)
        if not reservation.cleanup_failed:
            with registry.paper_gate():
                if registry._reservations.get(reservation.key) is reservation:
                    registry._ended_attempts[reservation.key] = reservation.download_token
        result, failure = None, error
    else:
        failure = None
    finally:
        with registry._settled_condition:
            if not reservation.cleanup_failed:
                try:
                    registry.release(reservation)
                except Exception as error:
                    registry._fault(reservation, 'body-owner-cleanup', error)
            reservation.cleanup_ended = True
            if reservation.cleanup_failed:
                registry.paper_changed(reservation.paper_id)
            registry._settled_condition.notify_all()
    if failure is not None:
        reservation.future.set_exception(failure)
    else:
        reservation.future.set_result(result)
    if reservation.download_token.kind == 'body':
        registry.resume_formal_body(reservation.paper_id)


def _discard(reservation, reason):
    try:
        with reservation.registry._repository() as repository:
            repository.finish_download(reservation.download_token, status='cancelled',
                reason=reservation.cancel_reason if reservation.cancel_reason == 'version-changed' else reason)
    finally:
        _consume_handoff(reservation)
    return BodyResult('expired' if reason == 'expired' else 'cancelled')


def submit_body_download(host, paper, *, candidates=None, service_id=None, caller_deadline=None, progress=None,
                         target=None, facts=(), http_options=None, service_reason=None, service_ids=(), inputs=None,
                         mode='initial', expected_material_id=None, filename=None, require_abstract=False,
                         formal_only=False):
    """Trusted composition entry; public callers supply identities through the service."""
    inputs = inputs if inputs is not None else host.capture_inputs()
    registry = host.current(inputs=inputs)
    if registry.repository_id != paper.repository_id:
        raise StaleWriteError('Download belongs to another Repository')
    # Local content and accepted work win before target validation, access or gate.
    with registry.paper_gate():
        with registry._repository() as repository:
            current = repository.get(paper.id)
            if current.body is not None and mode == 'initial':
                return BodyResult('completed', current)
    primary = paper.primary_identity
    primary_doi = primary.value if primary is not None and primary.namespace == 'doi' else None
    direct = tuple((item.namespace, item.value) for item in paper.target_identities)
    if candidates is not None:
        candidates = tuple(candidates)
        if not candidates or not isinstance(candidates[0], PdfCandidate):
            raise ValueError('Confirmed candidates are required')
        target = candidates[0].target
        if any(not isinstance(candidate, PdfCandidate) or candidate.target != target for candidate in candidates):
            raise ValueError('Candidates must share one original Paper target')
    is_preprint = paper.metadata.effective_publication_type == 'preprint'
    if (not isinstance(target, PdfTarget) or target.paper_id != str(paper.id) or target.direct_identities != direct
            or target.identity_doi != primary_doi or target.content_type not in SUPPORTED_PDF_TARGET_TYPES
            or (target.content_type == 'preprint') != is_preprint):
        raise ValueError('Original saved Paper target is required')
    if is_preprint and (service_id is not None or service_ids):
        raise ValueError('Native preprint access does not use institutions')
    if is_preprint and target.preprint_identity is None:
        raise InvalidPaperState('Preprint Download requires a verified native entrance')
    if registry.bridge is None or not registry.bridge.connected:
        raise InvalidPaperState('Selected Session bridge is unavailable')
    reservation = registry.reserve_body_download(paper.id, expected_token=paper.token,
        caller_deadline=caller_deadline, inputs=inputs,
        body_request=_BodyRequest(primary, candidates, progress, target, tuple(facts), http_options, direct,
            paper.download.token.attempt if paper.download else 0, service_id,
            service_reason or ('service-unassigned' if service_id is None and not is_preprint else None),
            tuple(service_ids or ((service_id,) if service_id else ())), mode=mode,
            expected_material_id=expected_material_id, filename=filename, captured_paper=paper, require_abstract=require_abstract,
            formal_only=formal_only))
    return _schedule_material(reservation, _run, progress)


def _schedule_material(reservation, run, progress=None):
    registry = reservation.registry
    with registry.paper_gate():
        if reservation.scheduled is not None:
            return reservation
        reservation.progress = dict(received_bytes=0, total_bytes=None, sequence=0)
        def report(value):
            # Only finite byte observations cross into public projection. Native
            # ownership facts, URLs and credentials remain inside the transport.
            if not isinstance(value, dict):
                return
            with registry.paper_gate():
                if (registry._reservations.get(reservation.key) is not reservation
                        or reservation.cancel_event.is_set() or reservation.cleanup_ended):
                    return
                received, total = value.get('received_bytes'), value.get('total_bytes')
                current = reservation.progress
                if type(received) is int and 0 <= received <= 9007199254740991:
                    current['received_bytes'] = max(current['received_bytes'], received)
                if type(total) is int and 0 < total <= 9007199254740991:
                    current['total_bytes'] = total
                # A fallback can report fewer bytes than the preceding source.
                # Its observed transfer still advances the exact task sequence.
                current['sequence'] += 1
                registry.paper_changed(reservation.paper_id)
            if progress is not None:
                progress(value)
        try:
            # Access groups are captured by individual sources after admission.
            reservation.scheduled = registry._scheduler.submit(None,
                lambda: run(reservation, reservation.body_request, report), cancel_event=reservation.cancel_event,
                deadline=reservation.caller_deadline, discarded=lambda reason: _discard(reservation, reason))
            reservation.scheduled.add_done_callback(lambda actual: _settled(reservation, actual))
        except BaseException:
            actual = Future()
            try:
                result = _discard(reservation, 'submission-failed')
            except BaseException as error:
                actual.set_exception(error)
                _settled(reservation, actual)
                raise
            actual.set_result(result)
            _settled(reservation, actual)
            raise
    return reservation


def body_download_availability(paper, *, occupied, connected, available, ended):
    """Project readiness for the current initial or repair Download action."""
    if paper.body is not None:
        return False, 'local-body'
    if paper.primary_identity is None or not paper.body_acquired and not paper.metadata.abstract:
        return False, 'metadata-required'
    if paper.metadata.effective_publication_type == 'preprint' and saved_pdf_target(paper)[0].preprint_identity is None:
        return False, 'unsupported-content-type'
    if occupied or paper.download is not None and paper.download.active and ended != 'body':
        return False, 'paper-busy'
    if not connected or not available:
        return False, 'access-unavailable'
    return True, None


class BodyDownloadService:
    """Qualify shared Paper material operations through the Repository host."""
    def __init__(self, host, *, http_options=None, supplement_transport=None):
        self.host, self.http_options = host, http_options
        self.supplement_transport = supplement_transport

    def start_formal(self, repository_id, paper_id, *, origin, original_registry=None):
        """Consider a formal Body after a committed Select or version change."""
        stop = None
        try:
            with self.host.settings_lock:
                origin.verify()
                if original_registry is not None and self.host.peek() is not original_registry:
                    return
                inputs = self.host.capture_inputs()
                if inputs.workspace_database != origin.workspace_database:
                    return
                registry = self.host.current(inputs=inputs)
                if registry.repository_id != repository_id:
                    return
                with registry.paper_gate(), registry._repository() as repository:
                    paper = repository.get(paper_id)
                    if not paper.metadata.preprint_versions or paper.primary_identity is None:
                        return
                    if repository.formal_body_attempted(paper.id, paper.primary_identity):
                        return
                    waiting, stop = registry.defer_formal_body(paper,
                        lambda: self.start_formal(repository_id, paper_id, origin=inputs, original_registry=registry))
                    if not waiting and registry.bridge is not None and registry.bridge.connected:
                        self._admit_formal(repository, paper, inputs)
        except (ContentChangedError, PaperStorageError, OSError, RuntimeError, ValueError) as error:
            _LOGGER.debug('Automatic formal Body could not start: %s', type(error).__name__)
        finally:
            if stop is not None:
                registry.signal_cancel_targets((stop,))

    def _admit_formal(self, repository, paper, inputs):
        target, facts = saved_pdf_target(paper)
        if target.content_type not in ARTICLE_TYPES or not (target.article_url or any(fact.candidates for fact in facts)):
            return
        if paper.body is not None:
            paper = self._observe_body(repository, paper)
        material = paper.material
        if material is None:
            if not paper.metadata.abstract:
                return
            mode = 'initial'
        elif not material.available:
            mode = 'repair'
        elif ((material.source_version or '').casefold() == 'preprint'
              or material.acquisition == 'download' and hosted_preprint_url(material.reference.source_url)):
            mode = 'replace'
        else:
            return
        expected = material.material_id if material is not None else None
        self._download(paper, inputs, target, facts, mode=mode, expected_material_id=expected, formal_only=True)

    def metadata_updated(self, before, after, *, origin):
        if after.metadata.preprint_versions and (
                before.primary_identity != after.primary_identity
                or before.target_identities != after.target_identities
                or before.metadata.preprint_versions != after.metadata.preprint_versions
                or not before.metadata.abstract and after.metadata.abstract
                or before.metadata.discovery_facts != after.metadata.discovery_facts):
            self.start_formal(after.repository_id, after.id, origin=origin)

    def _download(self, paper, inputs, target, facts, *, mode, expected_material_id=None, filename=None,
                  formal_only=False):
        service_id, reason, service_ids = self._service(paper, inputs.browser)
        return submit_body_download(self.host, paper, target=target, facts=facts, service_id=service_id,
            service_reason=reason, service_ids=service_ids, inputs=inputs, http_options=self.http_options,
            mode=mode, expected_material_id=expected_material_id, filename=filename, require_abstract=True,
            formal_only=formal_only)

    def _service(self, paper, browser):
        from allfold.application.browser_services import paper_access_scope
        service_id, assignment, related = paper_access_scope(paper.metadata, browser)
        if paper.metadata.effective_publication_type == 'preprint':
            return service_id, None, related
        return service_id, {'ambiguous': 'service-ambiguous', 'unassigned': 'service-unassigned'}.get(assignment), related

    @staticmethod
    def _observe_body(repository, paper):
        with CurrentBodyFile(repository.workspace, paper.material,
                             expected_workspace=repository.database_identity[0]) as current:
            if not current.verify():
                return repository.mark_body_missing(paper.token, paper.body)
        return paper

    def start_material(self, paper_id, repository_id, *, kind, operation, mode='initial', expected_material_id=None,
                       expected_original_task_id=None, filename=None, url=None, handoff_id=None, source_version=None, inputs=None,
                       selected_path=None, selected_identity=None):
        """Start one new acquisition. Selected paths are supplied only by trusted native code."""
        if (kind not in {'body', 'supplement'} or operation not in {'download', 'import'}
                or mode not in {'initial', 'repair', 'replace'} or (expected_material_id is None) != (mode == 'initial')
                or (expected_original_task_id is None) != (mode == 'initial')):
            raise ValueError('Invalid material target')
        if filename is None and selected_path is not None:
            from pathlib import Path
            filename = Path(selected_path).name
        if filename is not None:
            if (not isinstance(filename, str) or not 1 <= len(filename.strip()) <= 240
                    or filename.strip() in {'.', '..'} or any(ord(char) < 32 or char in '/\\:\x7f' for char in filename)):
                raise ValueError('A bounded material filename is required')
            filename = filename.strip()
        if source_version is not None:
            if (operation != 'import' or not isinstance(source_version, str)
                    or not 1 <= len(source_version.strip()) <= 240 or any(ord(char) < 32 for char in source_version)):
                raise ValueError('Only Import may supply an explicit version')
            source_version = source_version.strip()
        if operation == 'import':
            if url is not None or (handoff_id is None) == (selected_path is None):
                raise ValueError('Import requires exactly one local handoff or selection')
        elif handoff_id is not None or selected_path is not None or (url is None) != (kind == 'body'):
            raise ValueError('Supplement Download requires a URL and Body Download uses its saved identity')
        if url is not None:
            url = material_url(url)

        inputs = inputs if inputs is not None else self.host.capture_inputs()
        registry = self.host.current(inputs=inputs)
        if registry.repository_id != UUID(str(repository_id)):
            raise StaleWriteError('Different Repository')
        with self.host.settings_lock, registry.paper_gate():
            with registry._repository() as repository:
                paper = repository.get(UUID(str(paper_id)))
                if expected_material_id is not None:
                    selected = repository.material(paper.id, expected_material_id)
                    if selected.kind != kind or selected.original_task_id != UUID(str(expected_original_task_id)):
                        raise StaleWriteError('The observed original material changed')
                    if kind == 'supplement' and mode == 'repair' and selected.available:
                        with CurrentBodyFile(repository.workspace, selected,
                                expected_workspace=repository.database_identity[0]) as original:
                            if not original.verify():
                                repository.mark_material_missing(paper.id, selected)
                if kind == 'body' and paper.body is not None and mode in {'initial', 'repair'}:
                    paper = self._observe_body(repository, paper)
            if kind == 'body' and mode == 'initial' and paper.body_acquired:
                if paper.body is not None:
                    return BodyResult('existing', paper)
                raise InvalidPaperState('A missing original requires explicit repair')
            if kind == 'body' and mode == 'initial' and not paper.metadata.abstract:
                raise InvalidPaperState('Initial body acquisition requires an Abstract')
            if kind == 'body' and operation == 'download':
                target, facts = saved_pdf_target(paper)
                return self._download(paper, inputs, target, facts,
                    mode=mode, expected_material_id=expected_material_id, filename=filename)
            source, transfer = None, None
            if operation == 'import':
                try:
                    source = ImportSource(registry.workspace, paper.id, registry._identity[0],
                        handoff_id=handoff_id, selected_path=selected_path, selected_identity=selected_identity)
                except (OSError, PaperStorageError):
                    raise InvalidPaperState('Local import input is unavailable or unsafe') from None
                if source.handoff_id is not None and any(
                        owner.body_request.import_source is not None
                        and owner.body_request.import_source.handoff_id == source.handoff_id
                        for owner in registry._reservations.values()):
                    raise InvalidPaperState('Import handoff already owns an acquisition')
            else:
                transfer = (self.supplement_transport() if self.supplement_transport is not None
                            else PublicMaterialTransfer(workflow=inputs.config.workflow))
            request = _BodyRequest(paper.primary_identity, None,
                direct=tuple((item.namespace, item.value) for item in paper.target_identities),
                prior_attempt=paper.download.token.attempt if paper.download else 0,
                kind=kind, operation=operation, mode=mode, expected_material_id=expected_material_id,
                filename=filename, source_version=source_version, url=url, import_source=source, public_transfer=transfer,
                require_abstract=True)
            reservation = registry.reserve_body_download(paper.id, expected_token=paper.token,
                body_request=request, inputs=inputs)
            if transfer is not None:
                reservation.interrupt_transfer = transfer.interrupt
            return _schedule_material(reservation, _run_explicit)

    def handoff(self, paper_id, repository_id, *, inputs=None):
        """Reserve a private pathname for a same-user client's explicit copy."""
        with self.host.research_repository(inputs, expected_repository_id=UUID(str(repository_id))) as repository:
            paper = repository.get(UUID(str(paper_id)))
            return create_handoff(repository.workspace, paper.id, repository.database_identity[0])

    def materials(self, repository, paper_id, *, offset=0, limit=None):
        sqlite_page(limit, offset)
        registry = self.host.peek()
        if registry is not None and (registry.repository_id != repository.repository_id
                or registry._identity != repository.database_identity):
            registry = None
        with registry.paper_gate() if registry is not None else nullcontext():
            materials, saved = repository.materials(paper_id, offset=offset, limit=fetch_limit(limit))
            tasks = []
            for record in saved[:limit]:
                token = record.token
                owner, attempt, ended = registry.material_observations(token) if registry is not None else (None, None, False)
                status, reason = record.status, _material_reason(record.reason)
                if ended and record.active:
                    status, reason = 'failed', 'storage-error'
                terminal_status, terminal_reason = (status, reason) if ended or not record.active else (None, None)
                if terminal_status == 'failed' and token.kind == 'body' and token.operation == 'download' and not ended:
                    terminal_reason = (_material_reason(attempt.terminal_reason) or reason) if attempt is not None else None
                release_state = 'unknown'
                if attempt is not None and attempt.released:
                    release_state = 'released'
                if owner is not None:
                    unconfirmed = owner.cleanup_failed or owner.cleanup_ended
                    release_state = 'unconfirmed' if unconfirmed else 'pending'
                    if unconfirmed:
                        status, reason = 'cleaning_up', 'cleanup-unconfirmed'
                    elif record.active and owner.cancel_event.is_set():
                        status, reason = 'cancelling', _material_reason(owner.cancel_reason)
                evidence = attempt.body_evidence if attempt is not None else None
                progress = getattr(owner, 'progress', {})
                tasks.append(MaterialTask(token.task_id, token.attempt, token.kind, token.material_id,
                    token.expected_material_id, token.operation, token.mode, status, reason,
                    owner is not None and status in {'queued', 'running'},
                    progress.get('received_bytes', 0), progress.get('total_bytes'),
                    terminal_status, terminal_reason, release_state,
                    body_source_payload(registry.body_sources.for_attempt(token)) if evidence is not None else None,
                    evidence.recovery() if evidence is not None else None,
                    registry._warning_for_token(token) if registry is not None else None))
            availability = tuple(material_available(repository.workspace, item,
                expected_workspace=repository.database_identity[0]) for item in materials[:limit])
            return MaterialPage(materials[:limit], availability, tuple(tasks),
                next_offset(max(len(materials), len(saved)), offset, limit))

    def locate(self, paper_id, repository_id, material_id, *, inputs=None):
        """Check one current managed file and record only independently confirmed absence."""
        with self.host.research_repository(inputs, expected_repository_id=UUID(str(repository_id))) as repository:
            registry = self.host.peek()
            if registry is not None and (registry.repository_id != repository.repository_id
                    or registry._identity != repository.database_identity):
                registry = None
            with registry.paper_gate() if registry is not None else nullcontext():
                paper_id = UUID(str(paper_id))
                material = repository.material(paper_id, material_id)
                evidence = dict(original_task_id=material.original_task_id, source_version=material.source_version)
                if not material.available:
                    return MaterialLocation('missing', **evidence)
                with ExitStack() as files:
                    try:
                        current = files.enter_context(CurrentBodyFile(repository.workspace, material,
                            expected_workspace=repository.database_identity[0]))
                        available = current.verify()
                    except (OSError, UnsafePaperDatabase):
                        return MaterialLocation('uncheckable', **evidence)
                    if available:
                        return MaterialLocation('available', path=str(current.workspace.joinpath(*current.parts)), **evidence)
                    repository.mark_material_missing(paper_id, material)
                    return MaterialLocation('missing', **evidence)

    def cancel(self, paper_id, repository_id, task_id, attempt, *, inputs=None):
        if type(attempt) is not int:
            return False
        paper_id = UUID(str(paper_id))
        with self.host.settings_lock:
            if inputs is not None:
                inputs.verify()
            registry = self.host.peek()
            if registry is None or registry.repository_id != UUID(str(repository_id)):
                return False
            with registry.paper_gate():
                owner = next((owner for owner in registry._reservations.values() if owner.task_id == task_id), None)
                if (owner is None or owner.paper_id != paper_id or owner.committed
                        or owner.download_token.attempt != attempt):
                    return False
                accepted = registry._prepare_cancel_target(owner)
        if accepted:
            registry.signal_cancel_targets((owner,))
        return accepted
