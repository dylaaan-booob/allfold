"""Shared Repository material reservations and resource settlement."""
from __future__ import annotations

from concurrent.futures import Future
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
import threading
import time
from uuid import UUID, uuid4

from allfold.application.dynamic_dispatch import DynamicScheduler, SettledFuture, absolute_deadline
from allfold.application.history import observe
from allfold.application.paper_task_state import DownloadExecution, PaperOccupancy, PaperTaskState
from allfold.application.task_authority import NativeAccessBinding, TaskAuthority
from allfold.config import DEFAULT_WORKFLOW
from allfold.diagnostics import BodySourceObservations
from allfold.persistence.body_files import ManagedBodyFiles
from allfold.persistence.paper_database import DATABASE_NAME
from allfold.persistence.paper_models import DownloadToken, material_suffix
from allfold.recovery_diagnostics import RecoverySummary, merge_recovery
from allfold.persistence.paper_repository import (
    InvalidPaperState, PaperStorageError, PaperRecord, PaperRepository, StaleWriteError,
)


_WARNING_PHASES = frozenset({'body-file-cleanup', 'body-native-cleanup', 'body-reader-cleanup',
                            'discovery-client-cleanup', 'body-owner-cleanup'})


def _reservation_key(token):
    return token.paper_id if token.kind == 'body' else (token.paper_id, token.target_key)


@dataclass
class _BodyEvidence:
    native_recovery: list = field(default_factory=list)
    provider_recovery: RecoverySummary = field(default_factory=RecoverySummary)

    def recovery(self):
        return merge_recovery(self.provider_recovery.snapshot(), self.native_recovery)


@dataclass
class _MaterialAttempt:
    token: DownloadToken
    body_evidence: _BodyEvidence | None
    released: bool = False
    terminal_reason: str | None = None


@dataclass(eq=False)
class PaperReservation:
    registry: object
    download_token: DownloadToken
    body_request: object = field(repr=False)
    authority: object
    caller_deadline: float | None
    cancel_event: threading.Event = field(default_factory=threading.Event)
    cancel_reason: str | None = field(default=None, init=False)
    workflow_id: str = field(default_factory=lambda: uuid4().hex)
    task_id: str = field(default_factory=lambda: uuid4().hex)
    released: bool = False
    cleanup_ended: bool = False
    cleanup_failed: bool = False
    deadline: float | None = field(default=None, init=False)
    deadline_ms: int | None = field(default=None, init=False)
    future: Future = field(default_factory=SettledFuture)
    scheduled: Future | None = None
    output: object = field(default=None, repr=False)
    access_operation: object = field(default=None, repr=False)
    inputs: object = field(default=None, repr=False)
    browser_started: bool = True
    committed: bool = field(default=False, init=False)
    interrupt_transfer: object = field(default=None, repr=False)

    @property
    def key(self):
        return _reservation_key(self.download_token)

    def guard(self):
        """Verify this exact reservation without capturing a replacement token."""
        self.registry._guard(self)

    @property
    def paper_id(self):
        return self.download_token.paper_id

    @property
    def repository_id(self):
        return self.download_token.repository_id

    @property
    def lifecycle_id(self):
        return self.download_token.lifecycle_id


class _LocalAuthority:
    service_id = service_scope = None

    def verify(self):
        pass

    def native_access(self):
        return NativeAccessBinding()


class _CleanupUnconfirmed(RuntimeError):
    """Execution stopped, but real resource disposal could not be established."""


class PaperAccessRevoked(RuntimeError):
    """Only the current access operation lost its Service or Provider context."""


class PaperAccessBusy(RuntimeError):
    """The current source could not acquire its Service scope."""


@dataclass(eq=False)
class PaperAccessOperation:
    """Temporary native owner under the original Paper reservation.

    Uses the same cancellation, authority and settlement paths as other owners;
    it never admits another Paper attempt or retains a Service on the parent.
    """
    parent: PaperReservation
    authority: object
    browser: bool = True
    cancel_event: threading.Event = field(default_factory=threading.Event)
    future: Future = field(default_factory=SettledFuture)
    task_id: str = field(default_factory=lambda: uuid4().hex)
    browser_owner: object = None
    native_future: Future | None = None
    transfer_complete: bool = False

    @property
    def workflow_id(self):
        return self.parent.workflow_id

    @property
    def parent_task_id(self):
        return self.parent.task_id

    def __getattr__(self, name):
        return getattr(self.parent, name)

    def guard(self):
        self.registry._guard(self)

    @property
    def service_id(self):
        return self.authority.service_id

    @property
    def providers(self):
        return getattr(self.authority, 'providers', ())

    @property
    def output(self):
        return self.parent.output

    @output.setter
    def output(self, value):
        self.parent.output = value


class WorkspaceRegistry:
    def __init__(self, workspace, *, factory, browser_lock=None, bridge=None,
                 diagnostics=None, admission_lock=None, authority_capture=None, inputs_capture=None,
                 limit=DEFAULT_WORKFLOW.scheduler_limit, group_limit=DEFAULT_WORKFLOW.scheduler_group_limit,
                 on_resources_changed=None, expected_database=None,
                 on_original_associated=None):
        self.workspace = Path(workspace).absolute()
        self.factory, self.browser_lock, self.bridge = factory, browser_lock, bridge
        self.diagnostics = diagnostics
        self.body_sources = getattr(diagnostics, 'body_sources', None) or BodySourceObservations()
        self._attempts = {}
        self._on_resources_changed = on_resources_changed
        self.on_original_associated = on_original_associated
        self._gate = admission_lock if admission_lock is not None else threading.RLock()
        self._authority_capture = authority_capture
        self._inputs_capture = inputs_capture
        self.lifecycle_id = uuid4()
        self._stopped = False
        self._shutdown_started = False
        self._reservations = {}
        self._faults = {}
        # Exact tokens whose work ended but whose necessary terminal write did
        # not. These are not active owners and are retried only by an explicit
        # operation on that Paper, never by projection, a timer or a scan.
        self._ended_attempts = {}
        self._local_operations = {}
        self._formal_body_waiters = {}
        self._settled_condition = threading.Condition(self._gate)
        repository_id, database_identity = expected_database or (None, None)
        with PaperRepository.open(self.workspace, expected_repository_id=repository_id, verify_schema=True,
                                  expected_database_identity=database_identity, on_paper_commit=self._paper_committed) as repository:
            self.repository_id = repository.repository_id
            self._identity = repository.database_identity
            repository.interrupt_completions()
            repository.interrupt_downloads(self.lifecycle_id)
            repository.interrupt_searches()
        self._scheduler = DynamicScheduler(limit=limit, group_limit=group_limit)

    @staticmethod
    def path_identity(workspace):
        return tuple((info.st_dev, info.st_ino) for info in
                     (workspace.stat(), (workspace / DATABASE_NAME).stat()))

    def _path_identity(self):
        return self.path_identity(self.workspace)

    def database_is_current(self):
        return self._path_identity() == self._identity

    @contextmanager
    def _repository(self, *, expected_repository_id=None):
        if expected_repository_id is not None and expected_repository_id != self.repository_id:
            raise StaleWriteError('Different Repository identity')
        if not self.database_is_current():
            raise StaleWriteError('Workspace path or database was replaced')
        with PaperRepository.open(self.workspace, expected_repository_id=self.repository_id,
                                  expected_database_identity=self._identity,
                                  on_paper_commit=self._paper_committed) as repository:
            if self._identity != repository.database_identity or not self.database_is_current():
                raise StaleWriteError('Workspace path or database was replaced')
            yield repository

    def _paper_committed(self, commit):
        if commit.repository_id == self.repository_id and commit.database_identity == self._identity:
            self._resources_changed('paper', commit.paper_ids)
            self._resources_changed('research-workspace', commit.workspace_ids)

    def _resources_changed(self, domain, ids):
        if ids and self._on_resources_changed is not None:
            try:
                self._on_resources_changed(self, domain, ids)
            except Exception:
                # An invalidation is a hint. It cannot obstruct a task's
                # release or change the result of committed work.
                pass

    def paper_changed(self, paper_id):
        self._resources_changed('paper', (paper_id,))

    def paper_gate(self):
        return self._gate

    @property
    def stopped(self):
        with self._gate:
            return self._stopped

    @property
    def faults(self):
        with self._gate:
            return tuple(dict(fault) for phases in self._faults.values() for _, fault in phases.values())

    @property
    def active(self):
        with self._gate:
            return bool(self._reservations or self._local_operations)

    @property
    def browser_owner_ids(self):
        with self._gate:
            accesses = tuple(item.access_operation for item in self._reservations.values() if item.access_operation is not None)
            return frozenset(task.browser_owner.id for task in accesses
                             if task.browser_owner is not None)

    def busy(self, paper_id, repository_id=None):
        if repository_id is not None and UUID(str(repository_id)) != self.repository_id:
            return False
        paper_id = UUID(str(paper_id))
        with self._gate:
            return paper_id in self._local_operations or any(
                owner.paper_id == paper_id for owner in self._reservations.values())

    def ended_kind(self, paper):
        with self._gate:
            token = self._ended_attempts.get(paper.id)
            if token is not None and paper.repository_id == self.repository_id and paper.download and paper.download.token == token:
                return 'body'
            return None

    def _warning_for_token(self, token):
        if token is None:
            return None
        faults = self._faults.get(token.paper_id, {})
        return next((fault['phase'] for recorded, fault in reversed(tuple(faults.values()))
                     if recorded == token and fault['phase'] in _WARNING_PHASES), None)

    def _attempt_for(self, token):
        return self._attempts.get(token.paper_id, {}).get(token.target_key)

    def material_observations(self, token):
        """While holding the Paper gate, match the repository's complete attempt token."""
        key = _reservation_key(token)
        owner = self._reservations.get(key)
        attempt = self._attempt_for(token)
        return (owner if owner is not None and owner.download_token == token else None,
                attempt if attempt is not None and attempt.token == token else None,
                self._ended_attempts.get(key) == token)

    def paper_states(self, database_identity, papers):
        """Copy finite observations for records read from this physical database."""
        if database_identity != self._identity:
            return None
        with self._gate:
            states = {}
            for paper in papers:
                if paper.repository_id != self.repository_id:
                    continue
                reservation = self._reservations.get(paper.id)
                local = None
                for owner in self._local_operations.get(paper.id, ()):
                    local = 'cleaning_up' if owner.cleanup_ended or owner.cleanup_failed else 'read'
                    if local != 'read':
                        break
                occupancy = PaperOccupancy(reservation is not None, local)
                download_token = paper.download.token if paper.download else None
                download_warning = self._warning_for_token(download_token)
                attempt = self._attempt_for(download_token) if download_token is not None else None
                evidence = attempt.body_evidence if attempt is not None and attempt.token == download_token else None
                observations = self.body_sources.for_attempt(download_token) if evidence is not None else ()
                ended = self.ended_kind(paper)
                if not (occupancy.any or ended or download_warning or observations):
                    continue
                download = None
                if reservation is not None and download_token is not None and reservation.download_token == download_token:
                    progress = getattr(reservation, 'progress', {})
                    stopping = (reservation.cancel_event.is_set() or reservation.cleanup_failed
                                or reservation.cleanup_ended or not paper.download.active)
                    download = DownloadExecution(reservation.task_id, stopping, not stopping,
                        reservation.deadline_ms, progress.get('received_bytes', 0),
                        progress.get('total_bytes'), progress.get('sequence', 0))
                states[paper.id] = PaperTaskState(occupancy, download, ended,
                    download_warning if download is None else None,
                    tuple(observations))
            return self._stopped, states

    def _current_body_evidence(self, handle):
        if isinstance(handle, PaperAccessOperation):
            reservation = handle.parent
            if reservation.access_operation is not handle:
                return None
        else:
            reservation = handle
        if reservation.download_token.kind == 'body' and self._reservations.get(reservation.key) is reservation:
            return self._attempt_for(reservation.download_token).body_evidence
        return None

    def record_body_source(self, reservation, values):
        with self._gate:
            if self._current_body_evidence(reservation) is not None and observe(self.body_sources, 'record', dict(values,
                    paper_id=str(reservation.paper_id), attempt=reservation.download_token.attempt,
                    workflow_id=reservation.workflow_id, task_id=reservation.task_id,
                    repository_id=str(reservation.repository_id))):
                self.paper_changed(reservation.paper_id)

    def record_body_native_recovery(self, operation, result):
        if not isinstance(result, dict) or not result.get('recovery'):
            return
        with self._gate:
            evidence = self._current_body_evidence(operation)
            if evidence is not None:
                evidence.native_recovery = merge_recovery(evidence.native_recovery, result['recovery'])
                self.paper_changed(operation.paper_id)

    def record_body_provider_recovery(self, handle, event, details):
        with self._gate:
            evidence = self._current_body_evidence(handle)
            if evidence is not None:
                evidence.provider_recovery.record(event, details)
                self.paper_changed(handle.paper_id)

    def clear_body_evidence(self):
        with self._gate:
            changed = []
            for paper_id, targets in self._attempts.items():
                attempt = targets.get('body')
                if attempt is not None and attempt.body_evidence is not None:
                    attempt.body_evidence = None
                    changed.append(paper_id)
            self._resources_changed('paper', changed)

    def forget_paper(self, paper_id):
        with self._gate:
            for attempt in self._attempts.pop(paper_id, {}).values():
                self._ended_attempts.pop(_reservation_key(attempt.token), None)
            self._faults.pop(paper_id, None)
            self._formal_body_waiters.pop(paper_id, None)
            self.body_sources.discard(str(self.repository_id), str(paper_id))

    def settle_ended(self, paper_id):
        """Finish only a known ended original attempt, at explicit admission."""
        with self._gate:
            paper_id = UUID(str(paper_id))
            token = self._ended_attempts.get(paper_id)
            if token is None:
                return
            with self._repository() as repository:
                paper = repository.get(paper_id)
                if self.ended_kind(paper) == 'body':
                    repository.finish_download(token, status='failed', reason='storage-error')
            if self._ended_attempts.get(paper_id) == token:
                del self._ended_attempts[paper_id]
                self.paper_changed(paper_id)

    def _authority(self, service_id, providers, *, inputs):
        if self._authority_capture is None:
            if service_id is not None or providers:
                raise InvalidPaperState('Service/Provider work requires captured authority')
            authority = _LocalAuthority()
        elif inputs is None:
            authority = self._authority_capture(service_id, providers)
        else:
            authority = self._authority_capture(service_id, providers, inputs=inputs)
        if (authority is None or authority.service_id != service_id
                or service_id is not None and not authority.service_scope):
            raise InvalidPaperState('Service work requires a trustworthy scoped authority')
        authority.verify()
        return authority

    def _capture_inputs(self, inputs=None):
        if inputs is None and self._inputs_capture is not None:
            inputs = self._inputs_capture()
        return inputs

    def _start_execution(self, handle):
        """Arm the budget once under the Paper gate after the worker claims it."""
        if handle.deadline is not None:
            raise InvalidPaperState('Paper task already started')
        started_at = time.monotonic()
        workflow = handle.inputs.config.workflow if handle.inputs is not None else DEFAULT_WORKFLOW
        deadline = started_at + workflow.body_execution_seconds
        if handle.caller_deadline is not None:
            if handle.caller_deadline <= started_at:
                raise TimeoutError('Paper task caller deadline expired')
            deadline = min(deadline, handle.caller_deadline)
        handle.deadline = deadline
        timer = threading.Timer(max(0, deadline - time.monotonic()),
                                lambda: self._cancel_target(handle, 'expired'))
        timer.daemon = True
        timer.start()
        return timer

    def _require_open(self):
        if self._stopped:
            raise InvalidPaperState('Workspace task admission is closed')

    @staticmethod
    def _check_admission(authority, *, inputs=None, browser=False):
        if isinstance(authority, TaskAuthority):
            authority.verify(browser=browser)
        else:
            if inputs is not None:
                inputs.verify(browser=browser)
            authority.verify()

    def _require_live(self, handle, *, check_deadline=True):
        if isinstance(handle, PaperAccessOperation):
            self._require_live(handle.parent, check_deadline=check_deadline)
            try:
                self._check_admission(handle.authority, inputs=handle.inputs, browser=handle.browser)
            except Exception as error:
                raise PaperAccessRevoked('Paper source access was revoked') from error
            if handle.parent.access_operation is not handle or handle.cancel_event.is_set():
                raise PaperAccessRevoked('Paper source access operation was stopped')
            return
        self._require_open()
        if (self._reservations.get(handle.key) is not handle or handle.lifecycle_id != self.lifecycle_id
                or handle.cancel_event.is_set()):
            raise StaleWriteError('Captured Paper task owner is no longer valid')
        deadline = handle.caller_deadline if handle.deadline is None else handle.deadline
        if check_deadline and deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError('Material task deadline expired')
        try:
            self._check_admission(handle.authority, inputs=handle.inputs, browser=handle.browser_started)
        except Exception as error:
            raise StaleWriteError('Captured access authority was revoked') from error

    def _guard(self, handle):
        # Network/recovery checks are process-local. The corresponding read or
        # write transaction verifies the actual Paper/Workspace/attempt.
        self._require_live(handle)

    def _require_reservation(self, handle, repository):
        if isinstance(handle, PaperAccessOperation):
            handle = handle.parent
        paper = repository.require_download(handle.download_token)
        if handle.download_token.kind == 'body' and not set(handle.body_request.direct) <= {
                (identity.namespace, identity.value) for identity in paper.target_identities}:
            raise StaleWriteError('Original Paper candidate identities changed')
        return paper

    def _ensure_browser_owner(self, operation: PaperAccessOperation):
        with self._gate:
            self._require_live(operation)
            if operation.browser_owner is not None or self.browser_lock is None:
                return
        scope = operation.authority.service_scope
        owner = self.browser_lock.acquire('download', scopes=(scope,) if scope else (), shared=True)
        if owner is None:
            if scope:
                raise PaperAccessBusy('Browser Service is currently controlled')
            raise InvalidPaperState('Browser authority is currently controlled')
        try:
            with self._gate:
                self._require_live(operation)
                if operation.browser_owner is None:
                    operation.browser_owner = owner
                    return
        except BaseException:
            self.browser_lock.release(owner)
            raise
        self.browser_lock.release(owner)

    def body_busy(self, paper_id):
        with self._gate:
            return paper_id in self._reservations or paper_id in self._local_operations

    def defer_formal_body(self, paper, resume):
        """Wait on the actual owners of Body and revoke only the displaced version."""
        with self._gate:
            if not self.body_busy(paper.id):
                return False, None
            self._formal_body_waiters[paper.id] = resume
            owner = self._reservations.get(paper.id)
            if (owner is not None and owner.download_token.primary != paper.primary_identity
                    and not owner.cancel_event.is_set() and self._prepare_cancel_target(owner, 'version-changed')):
                return True, owner
            return True, None

    def resume_formal_body(self, paper_id):
        with self._gate:
            if self._stopped or self.body_busy(paper_id):
                return
            resume = self._formal_body_waiters.pop(paper_id, None)
        if resume is not None:
            resume()

    def reuse_body_attempt(self, paper, prior_attempt):
        """Coalesce matching concurrent admission from the same captured Body state."""
        with self._gate:
            owner = self._reservations.get(paper.id)
            if owner is None:
                return None
            original = owner.download_token
            if (original.operation == 'download' and original.mode == 'initial'
                    and paper.download is not None and paper.download.token == original
                    and prior_attempt == owner.body_request.prior_attempt
                    and paper.primary_identity == original.primary
                    and paper.token.body_identity == original.write.body_identity):
                return owner
            raise StaleWriteError('Captured Download attempt changed')

    def _settle_previous_output(self, repository, previous):
        if previous is None or previous.output is None or previous.active:
            return
        token = previous.token
        try:
            with ManagedBodyFiles(self.workspace, token, expected_workspace=self._identity[0]) as files:
                files.cleanup(previous.output)
        except (OSError, ValueError, PaperStorageError) as error:
            self._fault(previous, 'body-file-cleanup', error)
            # Initial Body retries can continue after the old writer is closed.
            # The new task owns an independent pathname and does not claim the old one.
            if token.kind != 'body' or token.mode != 'initial':
                raise InvalidPaperState('Previous material output must settle before retry') from None
            return
        repository.record_download_output(token, None, expected=previous.output)

    def reserve_body_download(self, paper_id, *, expected_token, body_request, caller_deadline=None, inputs=None):
        paper_id = UUID(str(paper_id))
        inputs = self._capture_inputs(inputs)
        authority = self._authority(None, (), inputs=inputs)
        caller_deadline = absolute_deadline(caller_deadline)
        is_body = body_request.kind == 'body'
        browser = is_body and body_request.operation == 'download'
        with self._gate:
            self._require_open()
            if inputs is not None:
                inputs.verify(browser=browser)
            self._check_admission(authority)
            with self._repository() as repository:
                paper = repository.get(paper_id)
                previous = None
                if is_body:
                    if paper.token.body_identity != expected_token.body_identity:
                        raise StaleWriteError('Captured Body generation changed')
                    if self.body_busy(paper_id):
                        if paper_id in self._reservations and browser and body_request.mode == 'initial':
                            return self.reuse_body_attempt(paper, body_request.prior_attempt)
                        raise InvalidPaperState('Another operation owns this body')
                    self.settle_ended(paper_id)
                    paper = repository.get(paper_id)
                    if (paper.download.token.attempt if paper.download else 0) != body_request.prior_attempt:
                        raise StaleWriteError('Captured body attempt changed')
                    previous = paper.download
                if is_body and paper.primary_identity != body_request.primary:
                    raise StaleWriteError('Captured primary Paper identity changed')
                if is_body and not set(body_request.direct) <= {
                        (identity.namespace, identity.value) for identity in paper.target_identities}:
                    raise StaleWriteError('Captured Paper candidate identities changed')
                if not is_body and body_request.expected_material_id is not None:
                    key = (paper_id, material_suffix(paper_id, body_request.expected_material_id))
                    if key in self._reservations:
                        raise InvalidPaperState('Another operation owns this supplement')
                    previous = repository.supplement_repair_attempt(paper_id, body_request.expected_material_id)
                    if (ended := self._ended_attempts.get(key)) is not None:
                        if previous is not None and previous.token == ended:
                            repository.finish_download(ended, status='failed', reason='storage-error')
                            previous = repository.supplement_repair_attempt(paper_id, body_request.expected_material_id)
                        del self._ended_attempts[key]
                self._settle_previous_output(repository, previous)
                download_token = repository.begin_download(paper.token, lifecycle_id=self.lifecycle_id,
                    kind=body_request.kind, operation=body_request.operation, mode=body_request.mode,
                    expected_material_id=body_request.expected_material_id, display_name=body_request.filename,
                    require_abstract=body_request.require_abstract, expected_primary=body_request.primary,
                    automatic_formal=body_request.formal_only)
            reservation = PaperReservation(self, download_token,
                body_request, authority, caller_deadline, task_id=download_token.task_id, inputs=inputs,
                browser_started=browser)
            self._reservations[reservation.key] = reservation
            evidence = _BodyEvidence() if browser else None
            self._attempts.setdefault(paper_id, {})[download_token.target_key] = _MaterialAttempt(download_token, evidence)
            if is_body:
                self.body_sources.discard(str(self.repository_id), str(paper_id))
            faults = self._faults.get(paper_id)
            if faults is not None:
                for key in tuple(faults):
                    if key[0] == download_token.target_key:
                        del faults[key]
                if not faults:
                    self._faults.pop(paper_id)
            self.paper_changed(paper_id)
            return reservation

    @contextmanager
    def access_operation(self, reservation, authority=None, *, browser=True):
        """Release one access binding only after its original native resources end."""
        operation = PaperAccessOperation(reservation, authority or reservation.authority, browser=browser)
        with self._gate:
            self._require_live(reservation)
            if reservation.access_operation is not None:
                raise InvalidPaperState('Another access operation owns this Paper')
            reservation.access_operation = operation
        try:
            self._guard(operation)
            yield operation
        finally:
            native = operation.native_future
            if native is not None and (not native.done() or native.cancelled()):
                error = _CleanupUnconfirmed('Paper access resource settlement is unconfirmed')
                self.fail_reservation(reservation, phase='body-native-cleanup', error=error, unconfirmed=True)
            if not reservation.cleanup_failed:
                if operation.browser_owner is not None:
                    try:
                        self.browser_lock.release(operation.browser_owner)
                        operation.browser_owner = None
                    except BaseException as error:
                        self.fail_reservation(reservation, phase='body-owner-cleanup', error=error)
                with self._gate:
                    reservation.access_operation = None
                    if operation.transfer_complete:
                        reservation.browser_started = False
                operation.future.set_result(None)
            else:
                error = _CleanupUnconfirmed('Paper access cleanup is unconfirmed')
                operation.future.set_exception(error)
                raise error

    def release(self, reservation):
        with self._gate:
            if reservation.registry is not self:
                raise InvalidPaperState('Reservation belongs to another Workspace registry')
            if self._reservations.get(reservation.key) is reservation:
                if reservation.cleanup_failed:
                    raise InvalidPaperState('Reservation cleanup could not be confirmed')
                reservation.cleanup_ended = True
                del self._reservations[reservation.key]
                reservation.released = True
                self._attempt_for(reservation.download_token).released = True
                self.paper_changed(reservation.paper_id)
                self._settled_condition.notify_all()

    def fail_reservation(self, reservation, *, phase, error, unconfirmed=False):
        """Record an auxiliary fault; only unknown native settlement retains work."""
        if phase not in {'discovery-client-cleanup',
                         'body-native-cleanup', 'body-reader-cleanup', 'body-file-cleanup', 'body-owner-cleanup', 'body-terminal-write'}:
            raise ValueError('Unknown reservation cleanup phase')
        if isinstance(reservation, PaperAccessOperation):
            reservation = reservation.parent
        with self._gate:
            if reservation.registry is not self:
                raise InvalidPaperState('Reservation belongs to another Workspace registry')
            if self._reservations.get(reservation.key) is reservation:
                reservation.cleanup_failed |= unconfirmed
            self._fault(reservation, phase, error)
            self._settled_condition.notify_all()

    def _fault(self, handle, phase, error):
        token = (handle.download.token if isinstance(handle, PaperRecord) and handle.download
                 else getattr(handle, 'download_token', None) or handle.token)
        with self._gate:
            if isinstance(token, DownloadToken):
                attempt = self._attempt_for(token)
                if attempt is not None and attempt.token != token:
                    return
            phases = self._faults.setdefault(token.paper_id, {})
            key = (getattr(token, 'target_key', None), phase, type(error).__name__)
            phases.pop(key, None)
            phases[key] = (token, {'paper_id': str(token.paper_id),
                'attempt': getattr(token, 'attempt', None), 'phase': phase, 'reason': type(error).__name__})
            self.paper_changed(token.paper_id)

    def _signal(self, target):
        target.cancel_event.set()
        self._scheduler.wake()
        if isinstance(target, PaperReservation):
            if target.interrupt_transfer is not None:
                target.interrupt_transfer()
            if target.access_operation is not None:
                self._signal(target.access_operation)
            elif target.browser_started and self.bridge is not None:
                self.bridge.cancel_task(target.workflow_id, target.task_id)
        elif self.bridge is not None and target.browser:
            self.bridge.cancel_task(target.workflow_id, target.task_id)

    def _prepare_cancel_target(self, target, reason='cancelled'):
        with self._gate:
            if isinstance(target, PaperAccessOperation):
                if (self._reservations.get(target.parent.key) is not target.parent
                        or target.parent.access_operation is not target):
                    return False
                target.cancel_event.set()
                return True
            if self._reservations.get(target.key) is not target or target.committed:
                return False
            if not target.cancel_event.is_set():
                target.cancel_reason = reason
                target.cancel_event.set()
                self.paper_changed(target.paper_id)
            return True

    def signal_cancel_targets(self, targets):
        """Use captured resources outside host and Paper write locks."""
        for target in targets:
            try:
                self._signal(target)
            except Exception as error:
                self._fault(target, 'cancel-signal', error)

    def _cancel_target(self, target, reason='cancelled'):
        if not self._prepare_cancel_target(target, reason):
            return False
        self.signal_cancel_targets((target,))
        return True

    def prepare_cancel_services(self, service_ids, *, all_access=False, providers=(), browser=False, authentication=False):
        selected = frozenset(service_ids)
        providers = frozenset(providers)
        with self._gate:
            def affected(task):
                auth = getattr(task.authority, 'authentication', False)
                needs_browser = task.browser
                return (all_access and task.service_id is not None or task.service_id in selected
                        or bool(providers.intersection(task.providers))
                        or browser and needs_browser or authentication and auth)
            targets = [reservation for reservation in self._reservations.values()
                       if browser and reservation.browser_started]
            targets.extend(reservation.access_operation for reservation in self._reservations.values()
                if reservation not in targets and reservation.access_operation is not None and affected(reservation.access_operation))
            return tuple(target for target in targets if self._prepare_cancel_target(target))

    def _target_owned(self, target):
        """Whether the exact target still owns resources after its Future ended."""
        with self._gate:
            if isinstance(target, PaperAccessOperation):
                return target.parent.access_operation is target
            return self._reservations.get(target.key) is target

    def cancel_services(self, service_ids, *, all_access=False, providers=()):
        targets = self.prepare_cancel_services(service_ids, all_access=all_access, providers=providers)
        self.signal_cancel_targets(targets)
        return targets

    def close_admission(self):
        """Revoke dispatch under a short host lock; cancellation runs separately."""
        with self._gate:
            self._stopped = True

    def shutdown(self):
        with self._gate:
            if self._shutdown_started:
                return
            self._shutdown_started = True
            self._stopped = True
            reservations = tuple(self._reservations.values())
            local_operations = tuple(owner for owners in self._local_operations.values() for owner in owners)
        for target in reservations:
            self._cancel_target(target)
        for owner in local_operations:
            try:
                owner.cancel_native()
            except Exception as error:
                self._fault(owner, 'local-body-cancel-signal', error)
        self._scheduler.close()

    def join(self):
        self._scheduler.join()
        with self._settled_condition:
            self._settled_condition.wait_for(lambda: all(reservation.cleanup_ended
                                                       for reservation in self._reservations.values())
                and all(owner.cleanup_ended for owners in self._local_operations.values() for owner in owners))
