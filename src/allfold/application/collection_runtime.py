"""Workspace-owned collection attempts, Paper admission and real resource settlement.

The scheduler counts executing Paper jobs (including client/native cleanup), not
pages. Physical page admission remains the shared native Session's responsibility.
No production collector is installed here; callers supply a complete bounded plan.
"""
from __future__ import annotations

from collections import deque
from concurrent.futures import Future
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
import re
import threading
import time
from uuid import UUID, uuid4

from allfold.application.dynamic_dispatch import DynamicScheduler, SettledFuture
from allfold.application.history import observe
from allfold.application.paper_task_state import DownloadExecution, PaperOccupancy, PaperTaskState
from allfold.application.browser_services import browser_workspace_identity
from allfold.application.task_authority import NativeAccessBinding, TaskAuthority
from allfold.integrations.openalex_credentials import CREDENTIAL_PROVIDERS
from allfold.persistence.safe_write import ContentChangedError
from allfold.persistence.library_database import DATABASE_NAME
from allfold.persistence.paper_repository import (
    CollectionToken, InvalidPaperState, LibraryError, MetadataDelta, PaperRecord, PaperRepository, StaleWriteError,
)
from allfold.providers.integrated import Cancelled, PROVIDERS


_INHERIT_SERVICE = object()
_EXECUTION_SECONDS = 600
_WARNING_PHASES = frozenset({'client-cleanup', 'native-cleanup', 'owner-cleanup',
    'body-file-cleanup', 'body-native-cleanup', 'discovery-client-cleanup', 'body-owner-cleanup'})


class _PaperObservations:
    """A bounded diagnostic history with exact-token reads."""

    def __init__(self):
        self.history = deque()
        self._by_token = {}

    def append(self, token, value):
        self.history.append((token, value))
        self._by_token.setdefault(token, deque()).append(value)
        if len(self.history) > 64:
            evicted, _ = self.history.popleft()
            values = self._by_token[evicted]
            values.popleft()
            if not values:
                del self._by_token[evicted]
            return evicted
        return None

    def for_token(self, token):
        return self._by_token.get(token, ())


@dataclass(frozen=True)
class BranchSpec:
    name: str
    run: object = None
    skip_reason: str | None = None
    providers: tuple[str, ...] = ()
    # Omitted inherits the legacy plan Service; explicit None is independent API.
    service_id: object = _INHERIT_SERVICE
    mailto: str = ''
    # Capability choices discovered from earlier responses remain source-local.
    dynamic_providers: bool = False
    browser: bool = False

    @property
    def required_providers(self):
        return () if self.dynamic_providers else self.providers


@dataclass(eq=False)
class TaskHandle:
    token: CollectionToken
    branches: tuple[BranchSpec, ...]
    authority: object
    caller_deadline: float | None
    service_id: str | None = None
    source_run_id: str | None = None
    workflow_id: str = field(default_factory=lambda: uuid4().hex)
    task_id: str = field(default_factory=lambda: uuid4().hex)
    cancel_event: threading.Event = field(default_factory=threading.Event)
    future: Future = field(default_factory=SettledFuture)
    registered: bool = False
    scheduled: Future | None = None
    browser_owner: object = None
    cancel_pending: bool = False
    branch_tasks: tuple = ()
    inputs: object = field(default=None, repr=False)
    deadline: float | None = field(default=None, init=False)

    @property
    def paper_id(self):
        return self.token.paper_id

    @property
    def workspace_id(self):
        return self.token.workspace_id

    @property
    def lifecycle_id(self):
        return self.token.lifecycle_id

@dataclass(eq=False)
class _BranchTask:
    parent: TaskHandle
    branch: BranchSpec
    authority_captured: bool = False
    authority: object = field(default_factory=lambda: _LocalAuthority())
    cancel_event: threading.Event = field(default_factory=threading.Event)
    future: Future = field(default_factory=SettledFuture)
    scheduled: Future | None = None
    browser_owner: object = None
    cleanup_failed: bool = False
    workflow_id: str = field(default_factory=lambda: uuid4().hex)
    task_id: str = field(default_factory=lambda: uuid4().hex)
    provider_operation: object = field(default=None, repr=False)
    browser_started: bool = False
    final_access: Future | None = None

    def access_complete(self):
        # A successful final native terminal follows actual operation cleanup.
        future = self.final_access
        if future is None or not future.done() or future.cancelled():
            return False
        try:
            value = future.result()
        except Exception:
            return False
        return (isinstance(value, dict) and value.get('outcome') == 'retrieved'
                and value.get('resource_closed') is not False)

    @property
    def token(self):
        return self.parent.token
    @property
    def paper_id(self):
        return self.parent.paper_id
    @property
    def workspace_id(self):
        return self.parent.workspace_id
    @property
    def lifecycle_id(self):
        return self.parent.lifecycle_id
    @property
    def deadline(self):
        return self.parent.deadline
    @property
    def service_id(self):
        return self.branch.service_id
    @property
    def providers(self):
        return self.branch.required_providers


@dataclass(eq=False)
class PaperReservation:
    registry: object
    token: object
    lifecycle_id: UUID
    kind: str
    cancel_event: threading.Event = field(default_factory=threading.Event)
    cancel_reason: str | None = field(default=None, init=False)
    workflow_id: str = field(default_factory=lambda: uuid4().hex)
    task_id: str = field(default_factory=lambda: uuid4().hex)
    released: bool = False
    cleanup_ended: bool = False
    cleanup_failed: bool = False
    # Public discovery reservations need no Service authority by default.
    authority: object = field(default_factory=lambda: _LocalAuthority())
    service_id: str | None = None
    providers: tuple[str, ...] = ()
    caller_deadline: float | None = None
    deadline: float | None = field(default=None, init=False)
    deadline_ms: int | None = field(default=None, init=False)
    future: Future = field(default_factory=SettledFuture)
    scheduled: Future | None = None
    browser_owner: object = None
    download_token: object = None
    body_request: object = field(default=None, repr=False)
    output: object = field(default=None, repr=False)
    access_operation: object = field(default=None, repr=False)
    inputs: object = field(default=None, repr=False)
    browser_started: bool = False

    def guard(self):
        """Verify this exact reservation without capturing a replacement token."""
        self.registry._guard(self)

    @property
    def paper_id(self):
        return self.token.paper_id

    @property
    def workspace_id(self):
        return self.token.workspace_id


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


@dataclass(eq=False)
class _ProviderOperation:
    child: _BranchTask
    name: str
    authority: object
    cancel_event: threading.Event = field(default_factory=threading.Event)
    future: Future = field(default_factory=SettledFuture)

    @property
    def paper_id(self):
        return self.child.paper_id

    @property
    def parent(self):
        return self.child.parent


class BranchContext:
    """One branch's captured writes and execution-owned clients/native requests.

    emit sequences are explicit, positive and local to this branch/attempt.
    Repeated delivery of the same sequence remains a repository no-op. Native
    Futures must be registered here, including when a branch returns early.
    """

    def __init__(self, registry, handle, repository, clients, branch, native):
        self._registry, self._handle, self._repository = registry, handle, repository
        self._clients, self._branch, self._native = clients, branch, native
        self._branch_native = []
        self._sequence = 0
        self.cancel_event, self.deadline = handle.cancel_event, handle.deadline
        self.token = handle.token
        self.workflow_id, self.task_id = handle.workflow_id, handle.task_id

    def guard(self):
        self._registry._guard(self._handle)

    def provider(self, name):
        if name not in self._branch.providers:
            raise InvalidPaperState('Provider was not declared in this branch plan')
        if self._branch.dynamic_providers and name in CREDENTIAL_PROVIDERS:
            raise InvalidPaperState('A credentialed Provider requires its own operation')
        self.guard()
        return self._clients.provider(name)

    @contextmanager
    def provider_operation(self, name):
        if name not in self._branch.providers:
            raise InvalidPaperState('Provider was not declared in this branch plan')
        if self._branch.dynamic_providers and name in CREDENTIAL_PROVIDERS:
            with self._registry._provider_operation(self._handle, name) as operation:
                yield operation
        else:
            yield self.provider(name), self.cancel_event

    def read_paper(self):
        """Read the current projection without renewing captured field eligibility."""
        self.guard()
        with self._registry.paper_gate():
            self._registry._require_live(self._handle)
            return self._repository.require_collection(self.token)

    def native_payload(self):
        """Project captured access/Workspace identity within the remaining parent budget."""
        self.guard()
        access = self._handle.authority.native_access()
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('Collection parent deadline expired')
        return access.payload() | dict(
            workspace_identity=browser_workspace_identity(self._registry.workspace, self._registry._identity[0]),
            paper_id=str(self.token.paper_id), deadline_ms=int((time.time() + remaining) * 1000))

    def emit(self, delta, *, sequence, direct_ids=None):
        self.guard()
        with self._registry.paper_gate():
            self._registry._require_live(self._handle)
            result = self._repository.commit_collection_branch(self.token, self._branch.name,
                sequence=sequence, delta=delta, direct_ids=direct_ids)
            self._sequence = max(self._sequence, sequence)
            return result

    def track_native(self, future):
        if not isinstance(future, Future):
            raise TypeError('Native operations require a real Future')
        self._native.append(future)
        self._branch_native.append(future)
        protected = SettledFuture()

        def terminal(actual):
            try:
                protected.set_result(actual.result())
            except BaseException as error:
                protected.set_exception(error)

        future.add_done_callback(terminal)
        return protected

    def execute_native(self, action, data, *, progress=None, final_access=False):
        self.guard()
        if self._registry.bridge is None:
            raise RuntimeError('No native bridge is available')
        if action == 'release_workflow_pages':
            raise ValueError('Paper native resources settle in their original request')
        self._registry._ensure_browser_owner(self._handle)
        with self._registry.paper_gate():
            self._registry._require_live(self._handle)
            if self._handle.final_access is not None:
                raise InvalidPaperState('The branch already sent its final native access')
            if final_access and (not self._branch.browser or self._branch.providers):
                raise ValueError('Final native access requires a Browser-only branch')
            future = self._registry.bridge.execute(action,
                dict(data) | {'workflow_id': self.workflow_id, 'task_id': self.task_id},
                progress)
            terminal = self.track_native(future)
            if final_access:
                self._handle.final_access = future
            return terminal

    def _finish(self, outcome, *, reason=None, delta=None):
        # Failure/cancellation settlement uses the captured attempt even after
        # Reject/authority invalidation; no metadata is written on that path.
        self._sequence += 1
        if outcome in {'completed', 'skipped'}:
            for future in self._branch_native:
                if future.cancelled():
                    raise _CleanupUnconfirmed('Native Future cancellation is not branch settlement')
                future.result()
            self.guard()
        with self._registry.paper_gate():
            if outcome in {'completed', 'skipped'}:
                self._registry._require_live(self._handle)
            return self._repository.commit_collection_branch(self.token, self._branch.name,
                sequence=self._sequence, delta=delta, outcome=outcome, reason=reason)


class WorkspaceRegistry:
    def __init__(self, workspace, *, factory, browser_lock=None, bridge=None,
                 diagnostics=None, admission_lock=None, authority_capture=None, inputs_capture=None,
                 limit=4, group_limit=2, on_papers_changed=None, expected_library=None):
        self.workspace = Path(workspace).absolute()
        self.factory, self.browser_lock, self.bridge = factory, browser_lock, bridge
        self.diagnostics = diagnostics
        self._body_observations = _PaperObservations()
        self._on_papers_changed = on_papers_changed
        self._gate = admission_lock if admission_lock is not None else threading.RLock()
        self._authority_capture = authority_capture
        self._inputs_capture = inputs_capture
        self.lifecycle_id = uuid4()
        self._stopped = False
        self._shutdown_started = False
        self._tasks, self._reservations, self._faults = {}, {}, _PaperObservations()
        # Exact tokens whose work ended but whose necessary terminal write did
        # not. These are not active owners and are retried only by an explicit
        # operation on that Paper, never by projection, a timer or a scan.
        self._ended_attempts = {}
        self._local_operations = {}
        self._settled_condition = threading.Condition(self._gate)
        workspace_id, library_identity = expected_library or (None, None)
        with PaperRepository.open(self.workspace, expected_workspace_id=workspace_id,
                                  expected_library_identity=library_identity, on_paper_commit=self._paper_committed) as repository:
            self.workspace_id = repository.workspace_id
            self._identity = repository.library_identity
            repository.interrupt_collections(self.lifecycle_id)
            repository.interrupt_downloads(self.lifecycle_id)
        self._scheduler = DynamicScheduler(limit=limit, group_limit=group_limit)
        # Parent workers may wait for these bounded children, never their own pool.
        self._branch_scheduler = DynamicScheduler(limit=max(2, limit), group_limit=group_limit)

    @staticmethod
    def path_identity(workspace):
        return tuple((info.st_dev, info.st_ino) for info in
                     (workspace.stat(), (workspace / DATABASE_NAME).stat()))

    def _path_identity(self):
        return self.path_identity(self.workspace)

    def library_is_current(self):
        return self._path_identity() == self._identity

    @contextmanager
    def _repository(self, *, expected_workspace_id=None):
        if expected_workspace_id is not None and expected_workspace_id != self.workspace_id:
            raise StaleWriteError('Different Workspace identity')
        if not self.library_is_current():
            raise StaleWriteError('Workspace path or database was replaced')
        with PaperRepository.open(self.workspace, expected_workspace_id=self.workspace_id,
                                  on_paper_commit=self._paper_committed) as repository:
            if self._identity != repository.library_identity or not self.library_is_current():
                raise StaleWriteError('Workspace path or database was replaced')
            yield repository

    def _paper_committed(self, commit):
        if commit.workspace_id == self.workspace_id and commit.library_identity == self._identity:
            self._papers_changed(commit.paper_ids)

    def _papers_changed(self, paper_ids):
        if self._on_papers_changed is not None:
            try:
                self._on_papers_changed(self, paper_ids)
            except Exception:
                # An invalidation is a hint. It cannot obstruct a task's
                # release or change the result of committed work.
                pass

    def paper_changed(self, paper_id):
        self._papers_changed((paper_id,))

    def paper_gate(self):
        return self._gate

    @property
    def stopped(self):
        with self._gate:
            return self._stopped

    @property
    def faults(self):
        with self._gate:
            return tuple(dict(fault) for _, fault in self._faults.history)

    @property
    def active(self):
        with self._gate:
            return bool(self._tasks or self._reservations or self._local_operations)

    @property
    def browser_owner_ids(self):
        with self._gate:
            accesses = tuple(item.access_operation for item in self._reservations.values() if item.access_operation is not None)
            return frozenset(task.browser_owner.id for task in (*self._branch_tasks(), *self._reservations.values(), *accesses)
                             if task.browser_owner is not None)

    def _branch_tasks(self):
        return tuple(branch for task in self._tasks.values() for branch in task.branch_tasks)

    def _local_blocks_collection(self, paper_id):
        # Ordinary reads coexist with collection. A retained ended lease means
        # native cleanup is unconfirmed and still excludes work.
        return any(owner.destructive or owner.cleanup_failed or owner.cleanup_ended
                   for owner in self._local_operations.get(paper_id, ()))

    def busy(self, paper_id, workspace_id=None, *, include_local_reads=True):
        if workspace_id is not None and UUID(str(workspace_id)) != self.workspace_id:
            return False
        paper_id = UUID(str(paper_id))
        with self._gate:
            local = (paper_id in self._local_operations if include_local_reads else self._local_blocks_collection(paper_id))
            return paper_id in self._tasks or paper_id in self._reservations or local

    def ended_kind(self, paper):
        with self._gate:
            token = self._ended_attempts.get(paper.id)
            if token is None or paper.workspace_id != self.workspace_id:
                return None
            if isinstance(token, CollectionToken):
                saved = paper.collection
                return 'collection' if saved and CollectionToken(saved.write, saved.attempt, saved.lifecycle_id) == token else None
            return 'body' if paper.download and paper.download.token == token else None

    @staticmethod
    def _collection_token(paper):
        saved = paper.collection
        return CollectionToken(saved.write, saved.attempt, saved.lifecycle_id) if saved else None

    def _warning_for_token(self, token):
        return next((fault['phase'] for fault in reversed(self._faults.for_token(token))
                     if fault['phase'] in _WARNING_PHASES), None)

    def paper_states(self, library_identity, papers):
        """Copy finite observations for records read from this physical library."""
        if library_identity != self._identity:
            return None
        with self._gate:
            states = {}
            for paper in papers:
                if paper.workspace_id != self.workspace_id:
                    continue
                collection = self._tasks.get(paper.id)
                reservation = self._reservations.get(paper.id)
                local = None
                for owner in self._local_operations.get(paper.id, ()):
                    local = ('delete' if owner.destructive else
                             'cleaning_up' if owner.cleanup_ended or owner.cleanup_failed else 'read')
                    if local != 'read':
                        break
                occupancy = PaperOccupancy(collection is not None, reservation is not None, local)
                collection_token = self._collection_token(paper)
                download_token = paper.download.token if paper.download else None
                collection_warning = self._warning_for_token(collection_token)
                download_warning = self._warning_for_token(download_token)
                observations = self._body_observations.for_token(download_token)
                ended = self.ended_kind(paper)
                if not (occupancy.any or ended or collection_warning or download_warning or observations):
                    continue
                current_collection = collection is not None and collection.token == collection_token
                cleaning = bool(current_collection and (collection.cancel_event.is_set() or paper.collection.cancel_requested
                    or not paper.collection.active or any(child.cleanup_failed for child in collection.branch_tasks)
                    or all(branch.state not in {'queued', 'running'} for branch in paper.collection.branches)))
                download = None
                if reservation is not None and download_token is not None and reservation.download_token == download_token:
                    progress = getattr(reservation, 'progress', {})
                    stopping = (reservation.cancel_event.is_set() or reservation.cleanup_failed
                                or reservation.cleanup_ended or not paper.download.active)
                    download = DownloadExecution(reservation.task_id, stopping, not stopping,
                        reservation.deadline_ms, progress.get('received_bytes', 0),
                        progress.get('total_bytes'), progress.get('sequence', 0))
                states[paper.id] = PaperTaskState(occupancy, current_collection, cleaning, download, ended,
                    collection_warning if not current_collection else None,
                    download_warning if download is None else None,
                    tuple(observations))
            return self._stopped, states

    def record_body_source(self, reservation, values):
        with self._gate:
            if self._reservations.get(reservation.paper_id) is reservation:
                evicted = self._body_observations.append(reservation.download_token, tuple(values.items()))
                ids = (reservation.paper_id,) if evicted is None else (reservation.paper_id, evicted.paper_id)
                self._papers_changed(ids)

    def settle_ended(self, paper_id):
        """Finish only a known ended original attempt, at explicit admission."""
        with self._gate:
            paper_id = UUID(str(paper_id))
            token = self._ended_attempts.get(paper_id)
            if token is None:
                return
            with self._repository() as repository:
                paper = repository.get(paper_id)
                if self.ended_kind(paper) == 'collection':
                    for branch in paper.collection.branches:
                        if branch.state in {'queued', 'running'}:
                            repository.commit_collection_branch(token, branch.name,
                                sequence=branch.last_sequence + 1, outcome='failed', reason='storage-error')
                    repository.finish_collection(token, failed=True, reason='storage-error')
                elif self.ended_kind(paper) == 'body':
                    repository.finish_download(token, status='failed', reason='storage-error')
            if self._ended_attempts.get(paper_id) == token:
                del self._ended_attempts[paper_id]
                self.paper_changed(paper_id)

    @staticmethod
    def _plan(branches, no_applicable=False, service_id=None):
        plan = tuple(branches)
        if not plan and not no_applicable:
            raise ValueError('An empty plan requires explicit no_applicable=True')
        if len(plan) > 16:
            raise ValueError('Collection plans have at most 16 branches')
        names = set()
        for branch in plan:
            if (not isinstance(branch, BranchSpec) or not isinstance(branch.name, str)
                    or re.fullmatch(r'[a-zA-Z0-9_.-]{1,64}', branch.name) is None or branch.name in names):
                raise ValueError('Collection branches require unique bounded names')
            names.add(branch.name)
            if (branch.skip_reason is not None and (not isinstance(branch.skip_reason, str)
                    or not branch.skip_reason or len(branch.skip_reason) > 240 or branch.run is not None)):
                raise ValueError('A skipped branch needs only a bounded applicability reason')
            if branch.run is not None and not callable(branch.run):
                raise ValueError('Branch execution must be callable')
            if any(provider not in PROVIDERS for provider in branch.providers):
                raise ValueError('Unknown declared Provider')
        return tuple(BranchSpec(branch.name, branch.run, branch.skip_reason,
                                tuple(sorted(set(branch.providers))),
                                service_id if branch.service_id is _INHERIT_SERVICE else branch.service_id,
                                branch.mailto, branch.dynamic_providers, branch.browser) for branch in plan)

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

    @staticmethod
    def _caller_deadline(deadline):
        if deadline is None:
            return None
        value = float(deadline)
        if not 0 < value < float('inf'):
            raise ValueError('Caller deadline must be a finite absolute time')
        return value

    def _start_execution(self, handle):
        """Arm the budget once under the Paper gate after the worker claims it."""
        if handle.deadline is not None:
            raise InvalidPaperState('Paper task already started')
        started_at = time.monotonic()
        deadline = started_at + _EXECUTION_SECONDS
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
        parent = handle.parent if isinstance(handle, _BranchTask) else handle
        owners = self._reservations if isinstance(handle, PaperReservation) else self._tasks
        if (owners.get(handle.paper_id) is not parent or handle.lifecycle_id != self.lifecycle_id
                or handle.cancel_event.is_set() or parent.cancel_event.is_set()):
            raise StaleWriteError('Captured Paper task owner is no longer valid')
        deadline = parent.caller_deadline if parent.deadline is None else parent.deadline
        if check_deadline and deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError('Paper task parent deadline expired')
        try:
            completed_access = isinstance(handle, _BranchTask) and handle.access_complete()
            browser = getattr(handle, 'browser_started', False) or isinstance(handle, _BranchTask) and handle.branch.browser
            if completed_access:
                if parent.inputs is not None:
                    parent.inputs.verify()
            else:
                self._check_admission(handle.authority, inputs=parent.inputs, browser=browser)
        except Exception as error:
            raise StaleWriteError('Captured access authority was revoked') from error

    def _guard(self, handle):
        # Network/recovery checks are process-local. The corresponding read or
        # write transaction verifies the actual Paper/Workspace/attempt.
        self._require_live(handle)

    def _require_reservation(self, handle, repository):
        if isinstance(handle, PaperAccessOperation):
            handle = handle.parent
        paper = repository.get(handle.paper_id)
        if handle.kind == 'body':
            direct = getattr(handle.body_request, 'direct', ())
            if direct and direct != tuple((identity.namespace, identity.value) for identity in paper.identities):
                raise StaleWriteError('Original Paper identity closure changed')
            return repository.require_download(handle.download_token)
        if (paper.token != handle.token
                or paper.excluded or paper.metadata is None
                or paper.collection is not None and paper.collection.active):
            raise StaleWriteError('Captured Paper authority changed')
        return paper

    def _ensure_browser_owner(self, handle):
        with self._gate:
            if isinstance(handle, (_BranchTask, PaperReservation)):
                handle.browser_started = True
            self._require_live(handle)
            if handle.browser_owner is not None or self.browser_lock is None:
                return
        scope = handle.authority.service_scope
        owner = self.browser_lock.acquire('collection', scopes=(scope,) if scope else (), shared=True)
        if owner is None:
            if scope and isinstance(handle, PaperAccessOperation):
                raise PaperAccessBusy('Browser Service is currently controlled')
            raise InvalidPaperState('Browser authority is currently controlled')
        try:
            with self._gate:
                self._require_live(handle)
                if handle.browser_owner is None:
                    handle.browser_owner = owner
                    if isinstance(handle, _BranchTask) and len(handle.parent.branch_tasks) == 1:
                        handle.parent.browser_owner = owner
                    return
        except BaseException:
            self.browser_lock.release(owner)
            raise
        self.browser_lock.release(owner)

    def _new_handle(self, admission, plan, caller_deadline, service_id=None, source_run_id=None, *, inputs):
        handle = TaskHandle(admission.token, plan, _LocalAuthority(), caller_deadline, service_id, source_run_id, inputs=inputs)
        handle.branch_tasks = tuple(_BranchTask(handle, branch) for branch in plan)
        if len(handle.branch_tasks) == 1:
            child = handle.branch_tasks[0]
            child.workflow_id, child.task_id = handle.workflow_id, handle.task_id
        self._tasks[handle.paper_id] = handle
        self.paper_changed(handle.paper_id)
        return handle

    def admit(self, *, direct_ids, metadata, branches, service_id=None,
              source_run_id=None, caller_deadline=None, no_applicable=False,
              additional_identities=(), expected_token=None, allow_rebuild=False, inputs=None):
        plan = self._plan(branches, no_applicable, service_id)
        caller_deadline = self._caller_deadline(caller_deadline)
        inputs = self._capture_inputs(inputs)
        with self._gate:
            self._require_open()
            if inputs is not None:
                inputs.verify()
            with self._repository() as repository:
                paper = repository.match(direct_ids, additional_identities=additional_identities)
                if paper is not None:
                    self.settle_ended(paper.id)
                    paper = repository.get(paper.id)
                if paper and self._local_blocks_collection(paper.id):
                    return paper
                reservation = self._reservations.get(paper.id) if paper else None
                if reservation is not None and reservation.kind == 'body':
                    # A reliable match that is busy stays that same Paper. No
                    # collection intent may mutate the active body's authority.
                    return paper
                if reservation is not None:
                    raise InvalidPaperState('Another operation owns this Paper')
                admission = repository.admit_collection(self.workspace_id, lifecycle_id=self.lifecycle_id,
                    branches=tuple(branch.name for branch in plan), direct_ids=direct_ids, metadata=metadata,
                    additional_identities=additional_identities, expected_token=expected_token,
                    allow_rebuild=allow_rebuild)
                if not admission.admitted:
                    return self._tasks.get(admission.paper.id, admission.paper)
                handle = self._new_handle(admission, plan, caller_deadline, service_id, source_run_id, inputs=inputs)
        self._observe(handle, 'queued', 'workflow_started')
        return handle

    def submit(self, **kwargs):
        handle = self.admit(**kwargs)
        return self.register(handle) if isinstance(handle, TaskHandle) else handle

    def register(self, handle):
        if not isinstance(handle, TaskHandle):
            raise TypeError('Registration requires the captured TaskHandle')
        with self._gate:
            if self._tasks.get(handle.paper_id) is not handle:
                if handle.future.done() and handle.lifecycle_id == self.lifecycle_id:
                    return handle
                raise InvalidPaperState('Registration requires this registry\'s current captured owner')
            if handle.registered:
                return handle
            handle.registered = True
            try:
                self._require_live(handle)
            except TimeoutError:
                reason = 'expired'
            except Exception as error:
                reason = 'revoked' if isinstance(error, StaleWriteError) or self.stopped else 'registration_failed'
            else:
                try:
                    scheduled = self._scheduler.submit(handle.service_id,
                        lambda: self._run(handle), cancel_event=handle.cancel_event,
                        deadline=handle.caller_deadline, discarded=lambda reason: self._discard(handle, reason))
                except Exception:
                    reason = 'submission_failed'
                else:
                    handle.scheduled = scheduled
                    scheduled.add_done_callback(lambda done: self._settled(handle, done))
                    return handle
        self._settle_unscheduled(handle, reason)
        return handle

    def _retry_qualification(self, paper_id, branches, service_id, expected_token, expected_attempt, *, inputs):
        paper_id = UUID(str(paper_id))
        with self._gate:
            self._require_open()
            if self.busy(paper_id, include_local_reads=False):
                raise InvalidPaperState('Previous Paper resources have not settled')
            with self._repository() as repository:
                paper = repository.get(paper_id)
            ended = self.ended_kind(paper) == 'collection'
            if paper.excluded or paper.metadata is None or (not ended and paper.collection_status not in {'failed', 'cancelled'}):
                raise InvalidPaperState('Retry requires a settled failed or cancelled full Paper')
            if expected_token is not None and (expected_token.workspace_id != self.workspace_id
                    or expected_token.paper_id != paper_id
                    or expected_token.metadata_generation != paper.metadata_generation
                    or expected_token.operation_generation != paper.operation_generation):
                raise StaleWriteError('Captured Paper authority changed')
            if expected_attempt is not None and paper.collection.attempt != expected_attempt:
                raise StaleWriteError('Captured collection attempt changed')
            if ended:
                self.settle_ended(paper_id)
                with self._repository() as repository:
                    paper = repository.get(paper_id)
        plan = self._plan(branches(paper) if callable(branches) else branches,
            no_applicable=True, service_id=service_id)
        if {branch.name for branch in paper.collection.branches} != {branch.name for branch in plan}:
            raise InvalidPaperState('Retry must preserve the complete captured branch plan')
        successful = {branch.name for branch in paper.collection.branches if branch.state in {'completed', 'skipped'}}
        pending = tuple(branch for branch in plan if branch.name not in successful)
        # Plan and capture access for the pending branches outside the Paper gate.
        authorities = {branch.name: self._authority(branch.service_id, branch.required_providers, inputs=inputs)
                       for branch in pending if branch.skip_reason is None}
        return paper, plan, pending, authorities

    def retry(self, paper_id, *, branches, service_id=None, caller_deadline=None,
              expected_token=None, expected_attempt=None, inputs=None):
        caller_deadline = self._caller_deadline(caller_deadline)
        inputs = self._capture_inputs(inputs)
        paper, plan, pending, authorities = self._retry_qualification(
            paper_id, branches, service_id, expected_token, expected_attempt, inputs=inputs)
        with self._gate:
            self._require_open()
            if inputs is not None:
                inputs.verify(browser=any(branch.browser for branch in pending))
            for authority in authorities.values():
                self._check_admission(authority)
            if self.busy(paper.id, include_local_reads=False):
                raise InvalidPaperState('Previous Paper resources have not settled')
            with self._repository() as repository:
                admission = repository.retry_collection(expected_token if expected_token is not None else paper.token,
                    expected_attempt=expected_attempt if expected_attempt is not None else paper.collection.attempt,
                    lifecycle_id=self.lifecycle_id, branches=tuple(branch.name for branch in plan))
            handle = self._new_handle(admission, pending, caller_deadline, service_id, inputs=inputs)
            for child in handle.branch_tasks:
                if child.branch.name in authorities:
                    child.authority = authorities[child.branch.name]
                    child.authority_captured = True
        self._observe(handle, 'queued', 'workflow_started')
        return self.register(handle)

    def reuse_body_attempt(self, paper, prior_attempt):
        """Only the original start request can reuse an occupied Download."""
        with self._gate:
            owner = self._reservations.get(paper.id)
            if owner is None or owner.kind != 'body':
                return None
            original = owner.download_token
            if (paper.download is not None and paper.download.token == original
                    and prior_attempt == owner.body_request.prior_attempt
                    and paper.token.body_identity == original.write.body_identity):
                return owner
            raise StaleWriteError('Captured Download attempt changed')

    def reserve(self, paper_id, *, kind='download', expected_token=None,
                service_id=None, providers=(), caller_deadline=None, body_request=None, inputs=None,
                reuse_existing=True):
        if kind not in {'download', 'body'}:
            raise ValueError('Unknown Paper reservation kind')
        if kind == 'body' and body_request is None:
            raise ValueError('A captured body request is required')
        paper_id = UUID(str(paper_id))
        providers = tuple(sorted(set(providers)))
        if not set(providers) <= set(PROVIDERS):
            raise ValueError('Unknown reservation Provider')
        # A body attempt binds only Workspace/Paper. Its actual access operations
        # acquire Service authority separately; collection/read-only rules stay strict.
        if kind == 'body':
            service_id = None
        inputs = self._capture_inputs(inputs)
        authority = (self._authority(service_id, providers, inputs=inputs)
                     if service_id is not None or providers or kind == 'body' else _LocalAuthority())
        caller_deadline = self._caller_deadline(caller_deadline)
        with self._gate:
            self._require_open()
            if inputs is not None:
                inputs.verify(browser=kind == 'body')
            self._check_admission(authority)
            existing = self._reservations.get(paper_id)
            if existing is not None and kind == existing.kind and reuse_existing:
                if kind == 'download':
                    return existing
                with self._repository() as repository:
                    current = repository.get(paper_id)
                if expected_token is None or current.token.body_identity != expected_token.body_identity:
                    raise StaleWriteError('Captured Download lifetime changed')
                return self.reuse_body_attempt(current, body_request.prior_attempt)
            if self.busy(paper_id):
                raise InvalidPaperState('Another operation owns this Paper')
            self.settle_ended(paper_id)
            with self._repository() as repository:
                paper = repository.get(paper_id)
                if paper.excluded or paper.metadata is None or paper.collection is not None and paper.collection.active:
                    raise InvalidPaperState('Paper is not eligible while excluded, empty or collecting')
                if kind == 'body' and paper.body is not None:
                    return paper
                if expected_token is not None and (paper.token.body_identity != expected_token.body_identity
                        if kind == 'body' else paper.token != expected_token):
                    raise StaleWriteError('Captured Paper authority changed')
                download_token = None
                if kind == 'body':
                    if paper.primary_identity != body_request.primary:
                        raise StaleWriteError('Captured primary Paper identity changed')
                    if (paper.download.token.attempt if paper.download else 0) != body_request.prior_attempt:
                        raise StaleWriteError('Captured Download attempt changed')
                    if getattr(body_request, 'direct', ()) != tuple((identity.namespace, identity.value) for identity in paper.identities):
                        raise StaleWriteError('Captured Paper identity closure changed')
                    if paper.download is not None and paper.download.output is not None:
                        from allfold.persistence.body_files import ManagedBodyFiles
                        try:
                            with ManagedBodyFiles(self.workspace, paper.id, paper.download.token.attempt,
                                    expected_workspace=self._identity[0]) as files:
                                files.cleanup(paper.download.output, associated=True)
                        except (OSError, ValueError, LibraryError) as error:
                            self._fault(paper, 'body-file-cleanup', error)
                    download_token = repository.begin_download(paper.token, lifecycle_id=self.lifecycle_id)
            reservation = PaperReservation(self, paper.token, self.lifecycle_id, kind)
            reservation.download_token = download_token
            reservation.body_request = body_request
            reservation.inputs = inputs
            reservation.browser_started = kind == 'body'
            reservation.authority, reservation.service_id = authority, service_id
            reservation.providers = providers
            reservation.caller_deadline = caller_deadline
            self._reservations[paper_id] = reservation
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
            if self._reservations.get(reservation.paper_id) is reservation:
                if reservation.cleanup_failed:
                    raise InvalidPaperState('Reservation cleanup could not be confirmed')
                reservation.cleanup_ended = True
                del self._reservations[reservation.paper_id]
                reservation.released = True
                self.paper_changed(reservation.paper_id)
                self._settled_condition.notify_all()

    def fail_reservation(self, reservation, *, phase, error, unconfirmed=False):
        """Record an auxiliary fault; only unknown native settlement retains work."""
        if phase not in {'discovery-client-cleanup', 'discovery-native-cleanup', 'discovery-owner-cleanup',
                         'body-native-cleanup', 'body-reader-cleanup', 'body-file-cleanup', 'body-owner-cleanup', 'body-terminal-write'}:
            raise ValueError('Unknown reservation cleanup phase')
        if isinstance(reservation, PaperAccessOperation):
            reservation = reservation.parent
        with self._gate:
            if reservation.registry is not self:
                raise InvalidPaperState('Reservation belongs to another Workspace registry')
            if self._reservations.get(reservation.paper_id) is reservation:
                reservation.cleanup_failed |= unconfirmed
            self._fault(reservation, phase, error)
            self._settled_condition.notify_all()

    def _fault(self, handle, phase, error):
        token = (handle.download.token if isinstance(handle, PaperRecord) and handle.download
                 else getattr(handle, 'download_token', None) or handle.token)
        with self._gate:
            evicted = self._faults.append(token, {'paper_id': str(token.paper_id),
                'attempt': getattr(token, 'attempt', None), 'phase': phase, 'reason': type(error).__name__})
            ids = (token.paper_id,) if evicted is None else (token.paper_id, evicted.paper_id)
            self._papers_changed(ids)

    def _observe(self, handle, status, event):
        details = dict(kind='collection', stage='collection', workflow_id=handle.workflow_id,
            task_id=handle.task_id, workspace_id=str(handle.workspace_id),
            paper_id=str(handle.paper_id), attempt=handle.token.attempt, collection_status=status)
        if handle.service_id is not None:
            details['service_id'] = handle.service_id
        if handle.source_run_id is not None:
            details['parent_task_id'] = handle.source_run_id
        observe(self.diagnostics, 'event', event, details)

    def _settle_unscheduled(self, handle, reason):
        try:
            self._discard(handle, reason)
        except Exception as error:
            done = SettledFuture()
            done.set_exception(error)
            self._settled(handle, done)
        else:
            self._settled(handle, None)

    def _discard(self, handle, reason):
        cancelled = reason in {'closed', 'cancelled', 'expired', 'revoked'} or handle.cancel_event.is_set()
        with self._gate:
            if cancelled and not handle.cancel_event.is_set():
                handle.cancel_event.set()
                self.paper_changed(handle.paper_id)
            with self._repository() as repository:
                if cancelled:
                    repository.request_collection_cancel(handle.token, reason=reason)
                paper = repository.get(handle.paper_id)
                for branch in paper.collection.branches:
                    if branch.state in {'queued', 'running'}:
                        repository.commit_collection_branch(handle.token, branch.name, sequence=branch.last_sequence + 1,
                            outcome='cancelled' if cancelled else 'failed', reason=reason)
        return bool(not cancelled)

    def _discard_branch(self, child, reason):
        cancelled = child.cancel_event.is_set() or child.parent.cancel_event.is_set() or reason in {
            'closed', 'cancelled', 'expired', 'revoked'}
        with self._gate, self._repository() as repository:
            paper = repository.get(child.paper_id)
            saved = next(branch for branch in paper.collection.branches if branch.name == child.branch.name)
            if saved.state in {'queued', 'running'}:
                repository.commit_collection_branch(child.token, child.branch.name, sequence=saved.last_sequence + 1,
                    outcome='cancelled' if cancelled else 'failed', reason=reason)
        return not cancelled

    def _branch_settled(self, child, done):
        try:
            result = done.result()
        except BaseException as error:
            child.future.set_exception(error)
        else:
            child.future.set_result(result)

    def _run(self, handle):
        timer = None
        try:
            with self._gate, self._repository() as repository:
                self._require_live(handle)
                repository.mark_collection_running(handle.token)
                timer = self._start_execution(handle)
            for child in handle.branch_tasks:
                with self._gate:
                    if child.future.done():
                        continue
                    try:
                        child.scheduled = self._branch_scheduler.submit(child.service_id,
                            lambda child=child: self._run_branch(child), cancel_event=child.cancel_event,
                            deadline=child.deadline,
                            discarded=lambda reason, child=child: self._discard_branch(child, reason))
                    except Exception:
                        child.future.set_result(self._discard_branch(child, 'submission_failed'))
                    else:
                        child.scheduled.add_done_callback(lambda done, child=child: self._branch_settled(child, done))
            failed, errors = False, []
            # Join every child even when another cleanup faults.
            for child in handle.branch_tasks:
                try:
                    failed = bool(child.future.result()) or failed
                except BaseException as error:
                    errors.append(error)
            if errors:
                raise errors[0]
            return failed
        except Exception as error:
            if any(child.future.done() and child.future.exception() is not None for child in handle.branch_tasks):
                raise
            reason = ('expired' if isinstance(error, TimeoutError) else 'revoked' if handle.cancel_event.is_set()
                      or self.stopped or isinstance(error, StaleWriteError) else 'execution_failed')
            self._discard(handle, reason)
            return True
        finally:
            if timer is not None:
                timer.cancel()
                timer.join()

    def _run_branch(self, child):
        native = []
        try:
            # Construct the configured access from original inputs after durable admission.
            if child.branch.skip_reason is None and not child.authority_captured:
                child.authority = self._authority(child.service_id, child.providers, inputs=child.parent.inputs)
            self._guard(child)
            if child.authority.service_scope is not None:
                self._ensure_browser_owner(child)
            with self._repository() as repository:
                context = BranchContext(self, child, repository, None, child.branch, native)
                try:
                    if child.branch.skip_reason is not None:
                        context._finish('skipped', reason=child.branch.skip_reason)
                    else:
                        if self.factory is None or not callable(getattr(self.factory, 'open', None)):
                            raise RuntimeError('Collection client factory is unavailable')
                        with self._clients(child) as clients:
                            context._clients = clients
                            if child.branch.run is None:
                                raise RuntimeError('Collection branch implementation is missing')
                            result = child.branch.run(context)
                            if result is not None and not isinstance(result, MetadataDelta):
                                raise TypeError('A collection branch returns MetadataDelta or None')
                            context._finish('completed', delta=result)
                except _CleanupUnconfirmed:
                    raise
                except Exception as error:
                    cancelled = (child.cancel_event.is_set() or child.parent.cancel_event.is_set()
                                 or self.stopped or isinstance(error, (StaleWriteError, TimeoutError)))
                    context._finish('cancelled' if cancelled else 'failed',
                        reason='storage-error' if isinstance(error, LibraryError) and not cancelled else type(error).__name__)
                    return not cancelled
            return False
        except _CleanupUnconfirmed as error:
            with self._gate:
                child.cleanup_failed = True
            self._fault(child, 'native-cleanup', error)
            raise
        except Exception as error:
            return self._discard_branch(child, 'revoked' if child.cancel_event.is_set()
                or child.parent.cancel_event.is_set() or self.stopped
                or isinstance(error, (StaleWriteError, TimeoutError)) else
                'storage-error' if isinstance(error, LibraryError) else type(error).__name__)
        finally:
            try:
                native_unconfirmed = False
                for future in native:
                    try:
                        value = future.result()
                        if isinstance(value, dict) and value.get('resource_closed') is False:
                            native_unconfirmed = True
                    except BaseException:
                        native_unconfirmed = native_unconfirmed or future.cancelled()
                if native_unconfirmed:
                    raise _CleanupUnconfirmed('Native resource settlement is unconfirmed')
                # Paper requests include actual item/page cleanup in their Main
                # terminal. Only foreground WoS uses cross-request page loans.
            except Exception as error:
                with self._gate:
                    if isinstance(error, _CleanupUnconfirmed):
                        child.cleanup_failed = True
                    self._fault(child, 'native-cleanup', error)
                if isinstance(error, _CleanupUnconfirmed):
                    raise
            finally:
                if child.browser_owner is not None and not child.cleanup_failed:
                    try:
                        self.browser_lock.release(child.browser_owner)
                    except Exception as error:
                        self._fault(child, 'owner-cleanup', error)
                    finally:
                        with self._gate:
                            child.browser_owner = None
                            if len(child.parent.branch_tasks) == 1:
                                child.parent.browser_owner = None

    @contextmanager
    def _clients(self, handle, *, operation=None):
        resources = ExitStack()
        try:
            options = {'mailto': handle.branch.mailto} if handle.branch.mailto else {}
            authority = operation.authority if operation is not None else handle.authority
            if operation is not None:
                providers = (operation.name,)
            elif handle.branch.dynamic_providers:
                providers = tuple(name for name in handle.branch.providers if name not in CREDENTIAL_PROVIDERS)
            else:
                providers = handle.providers
            if credential := getattr(authority, 'credential', None):
                options['credential'] = credential
            clients = resources.enter_context(self.factory.open(
                cancel_event=operation.cancel_event if operation is not None else handle.cancel_event,
                request_guard=(lambda: self._guard_provider(operation)) if operation is not None else (lambda: self._guard(handle)),
                deadline=handle.deadline, providers=providers,
                **options))
            yield clients
        finally:
            try:
                resources.close()
            except Exception as error:
                self._fault(handle, 'client-cleanup', error)

    def _guard_provider(self, operation):
        self._require_live(operation.child)
        try:
            operation.authority.verify()
        except Exception as error:
            raise ContentChangedError('Captured Provider authority was revoked') from error
        if operation.cancel_event.is_set() or operation.child.provider_operation is not operation:
            raise ContentChangedError('Captured Provider operation was stopped')

    @contextmanager
    def _provider_operation(self, child, name):
        self._guard(child)
        try:
            authority = self._authority(None, (name,), inputs=child.parent.inputs)
        except InvalidPaperState as error:
            raise ContentChangedError('Captured Provider authority was revoked') from error
        operation = _ProviderOperation(child, name, authority)
        try:
            with self._gate:
                if child.provider_operation is not None:
                    raise InvalidPaperState('A Provider operation is already active')
                child.provider_operation = operation
                self._guard_provider(operation)
            with self._clients(child, operation=operation) as clients:
                yield clients.provider(name), operation.cancel_event
        except Cancelled as error:
            self._guard(child)
            if operation.cancel_event.is_set():
                raise ContentChangedError('Captured Provider operation was stopped') from error
            raise
        finally:
            with self._gate:
                if child.provider_operation is operation:
                    child.provider_operation = None
            operation.future.set_result(None)

    def _settled(self, handle, done):
        paper, failure = None, None
        try:
            failed = bool(done.result()) if done is not None else True
            with self._gate, self._repository() as repository:
                paper = repository.finish_collection(handle.token, failed=failed)
        except BaseException as error:
            failure = error
            self._fault(handle, 'terminal-write', error)
        finally:
            with self._gate:
                if (self._tasks.get(handle.paper_id) is handle
                        and not any(child.cleanup_failed for child in handle.branch_tasks)):
                    if failure is not None:
                        self._ended_attempts[handle.paper_id] = handle.token
                    del self._tasks[handle.paper_id]
                    self.paper_changed(handle.paper_id)
                    self._settled_condition.notify_all()
        if not handle.future.done():
            if failure is not None:
                handle.future.set_exception(failure)
            else:
                handle.future.set_result(paper)
        # SQLite is the collection terminal record. A synchronous duplicate
        # diagnostic here would still occupy an executor thread after Future
        # callbacks, even with the Paper and scheduler counters released.

    def _invalidate(self, handle, reason):
        with self._gate, self._repository() as repository:
            repository.request_collection_cancel(handle.token, reason=reason)

    def _signal(self, target):
        target.cancel_event.set()
        self._scheduler.wake()
        self._branch_scheduler.wake()
        if isinstance(target, _ProviderOperation):
            return
        if isinstance(target, PaperReservation) and target.access_operation is not None:
            self._signal(target.access_operation)
        elif isinstance(target, TaskHandle):
            for child in target.branch_tasks:
                self._signal(child)
        else:
            if isinstance(target, _BranchTask) and (operation := target.provider_operation) is not None:
                operation.cancel_event.set()
            if self.bridge is not None and (not isinstance(target, PaperAccessOperation) or target.browser):
                self.bridge.cancel_task(target.workflow_id, target.task_id)

    def _prepare_cancel_target(self, target, reason='cancelled'):
        with self._gate:
            if isinstance(target, PaperAccessOperation):
                if (self._reservations.get(target.paper_id) is not target.parent
                        or target.parent.access_operation is not target):
                    return False
                target.cancel_event.set()
                return True
            if isinstance(target, _ProviderOperation):
                if target.child.provider_operation is not target:
                    return False
                target.cancel_event.set()
                return True
            current = self._tasks.get(target.paper_id) if isinstance(target, (TaskHandle, _BranchTask)) else self._reservations.get(target.paper_id)
            if current is not (target.parent if isinstance(target, _BranchTask) else target):
                return False
            if isinstance(target, TaskHandle):
                try:
                    self._invalidate(target, reason)
                except Exception as error:
                    self._fault(target, 'cancel-write', error)
            if not target.cancel_event.is_set():
                if isinstance(target, PaperReservation):
                    target.cancel_reason = reason
                target.cancel_event.set()
                self.paper_changed(target.paper_id)
            if isinstance(target, TaskHandle) and not target.registered:
                target.registered = True
                target.cancel_pending = True
        return True

    def signal_cancel_targets(self, targets):
        """Use captured resources outside host/configuration/Paper write locks."""
        for target in targets:
            try:
                self._signal(target)
            except Exception as error:
                self._fault(target, 'cancel-signal', error)
            with self._gate:
                pending = isinstance(target, TaskHandle) and target.cancel_pending
                if pending:
                    target.cancel_pending = False
            if pending:
                self._settle_unscheduled(target, 'cancelled')
            elif isinstance(target, _BranchTask):
                with self._gate:
                    if target.scheduled is None and not target.future.done():
                        try:
                            target.future.set_result(self._discard_branch(target, 'cancelled'))
                        except Exception as error:
                            target.future.set_exception(error)

    def _cancel_target(self, target, reason='cancelled'):
        if not self._prepare_cancel_target(target, reason):
            return False
        self.signal_cancel_targets((target,))
        return True

    def prepare_cancel_paper(self, paper_id, workspace_id=None):
        """Capture and revoke only the owner present in this Paper transaction."""
        if workspace_id is not None and UUID(str(workspace_id)) != self.workspace_id:
            return ()
        with self._gate:
            paper_id = UUID(str(paper_id))
            targets = (self._tasks.get(paper_id), self._reservations.get(paper_id))
            return tuple(target for target in targets if target is not None and self._prepare_cancel_target(target))

    def cancel_paper(self, paper_id, workspace_id=None):
        targets = self.prepare_cancel_paper(paper_id, workspace_id)
        self.signal_cancel_targets(targets)
        return bool(targets)

    def prepare_cancel_services(self, service_ids, *, all_access=False, providers=(), browser=False, authentication=False):
        selected = frozenset(service_ids)
        providers = frozenset(providers)
        with self._gate:
            def affected(task):
                auth = getattr(task.authority, 'authentication', False)
                if authentication and isinstance(task, _BranchTask) and task.service_id and task.parent.inputs is not None:
                    auth = any(service.id == task.service_id and service.access_method == 'carsi'
                        for service in task.parent.inputs.browser.services)
                needs_browser = (task.browser if isinstance(task, PaperAccessOperation) else task.browser_started
                    or isinstance(task, _BranchTask) and task.branch.browser)
                return (all_access and task.service_id is not None or task.service_id in selected
                        or bool(providers.intersection(task.providers))
                        or browser and needs_browser or authentication and auth)
            targets = [reservation for reservation in self._reservations.values() if affected(reservation)]
            targets.extend(reservation.access_operation for reservation in self._reservations.values()
                if reservation not in targets and reservation.access_operation is not None and affected(reservation.access_operation))
            for task in self._tasks.values():
                children = tuple(child for child in task.branch_tasks if child.branch.skip_reason is None
                    and affected(child) and (child.cleanup_failed or not child.future.done() and not child.access_complete()))
                if children and len(children) == len(task.branch_tasks) and all(not child.cleanup_failed for child in children):
                    targets.append(task)
                else:
                    targets.extend(children)
                    targets.extend(child.provider_operation for child in task.branch_tasks if child not in children
                        and child.provider_operation is not None and child.provider_operation.name in providers)
            return tuple(target for target in targets if self._prepare_cancel_target(target))

    def _target_owned(self, target):
        """Whether the exact target still owns resources after its Future ended."""
        with self._gate:
            if isinstance(target, _ProviderOperation):
                return target.child.provider_operation is target
            if isinstance(target, PaperAccessOperation):
                return target.parent.access_operation is target
            if isinstance(target, _BranchTask):
                return self._tasks.get(target.paper_id) is target.parent and target.cleanup_failed
            return self._tasks.get(target.paper_id) is target or self._reservations.get(target.paper_id) is target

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
            tasks, reservations = tuple(self._tasks.values()), tuple(self._reservations.values())
            local_operations = tuple(owner for owners in self._local_operations.values() for owner in owners)
        for target in (*tasks, *reservations):
            self._cancel_target(target)
        for owner in local_operations:
            try:
                owner.cancel_native()
            except Exception as error:
                self._fault(owner, 'local-body-cancel-signal', error)
        for task in tasks:
            with self._gate:
                if task.registered:
                    continue
                task.registered = True
            self._settle_unscheduled(task, 'closed')
        self._scheduler.close()

    def join(self):
        self._scheduler.join()
        self._branch_scheduler.close()
        self._branch_scheduler.join()
        with self._settled_condition:
            self._settled_condition.wait_for(lambda: all(reservation.cleanup_ended
                                                       for reservation in self._reservations.values())
                and all(owner.cleanup_ended for owners in self._local_operations.values() for owner in owners))
