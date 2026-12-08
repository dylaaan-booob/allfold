"""Shared, exact Paper metadata tasks. Storage authority and cleanup are independent."""

from concurrent.futures import Future, wait
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
import logging
from threading import Event, RLock
from time import monotonic, time
from uuid import UUID, uuid4

from allfold.application.dynamic_dispatch import absolute_deadline
from allfold.application.browser_services import browser_workspace_identity, paper_access_scope
from allfold.application.conference_evidence import OPENALEX_PUBLICATION_PROVIDERS, conference_publication
from allfold.application.completion_evidence import (
    LookupTarget, completion_candidate, lookup_batch, lookup_targets,
    qualify_records, satisfied_targets,
)
from allfold.application.document_metadata import DocumentMetadataFailed, _paper_identity, document_metadata_evidence
from allfold.application.provider_lookup import LookupSettlement
from allfold.application.task_authority import TaskAuthority
from allfold.identifiers import strong_identifiers, supported_preprint_uri
from allfold.integrations.openalex_credentials import OpenAlexCredentialError
from allfold.persistence.paper_models import SearchCandidate
from allfold.persistence.paper_repository import IdentityConflict, InvalidPaperState, PaperRepository, PaperStorageError, StaleWriteError
from allfold.persistence.safe_write import ContentChangedError
from allfold.providers.provider_http import Cancelled, DiscoveryError, ProviderBudgetExceeded, WAIT_FOR_AUTHORITY_INTERVAL


_LOGGER = logging.getLogger(__name__)


@dataclass
class _CompletionJob:
    token: object
    task_id: UUID
    inputs: object
    scheduler: object
    caller_deadline: float | None
    refresh: bool = False
    refresh_targets: frozenset = frozenset()
    derived_targets: set = field(default_factory=set)
    skip_targets: frozenset = frozenset()
    added_targets: set = field(default_factory=set)
    deadline: float = field(init=False)
    stopped: Event = field(default_factory=Event)
    settled: Event = field(default_factory=Event)
    native_lock: RLock = field(default_factory=RLock)
    reason: str | None = None
    native: Future | None = None
    native_cancel_sent: bool = False
    cleanup_unconfirmed: bool = False

    @property
    def key(self):
        return self.token.repository_id, self.token.paper_id

    def stop(self, reason):
        with self.native_lock:
            if not self.stopped.is_set():
                self.reason = reason
                self.stopped.set()
                self.scheduler.wake()


@dataclass(frozen=True)
class _CompletionEnding:
    task_id: UUID
    status: str
    reason: str | None


@dataclass(eq=False)
class _LookupBatch:
    subscribers: dict
    deadline: float
    initial: Future = field(default_factory=Future)
    rechecked: Future = field(default_factory=Future)
    settled: Future = field(default_factory=Future)
    stopped: Event = field(default_factory=Event)


class MetadataCompletionService:
    """One owner for API or Web Completion per Paper, through actual resource release."""

    def __init__(self, host, *, bridge, login, browser_lock, on_metadata_changed=None):
        self.host, self.bridge, self.login, self.browser_lock = host, bridge, login, browser_lock
        self.on_metadata_changed = on_metadata_changed
        self._jobs = {}
        self._ended = {}
        self._lookups = {}
        self._lock = RLock()

    def read(self, repository_id, paper_id):
        paper_id = UUID(str(paper_id))
        with self.host.research_repository(read_only=True, expected_repository_id=UUID(str(repository_id))) as repository:
            task = repository.read_completion(paper_id)
            return self.observed_state(repository.database_identity, repository.repository_id, paper_id, task)

    def observed_state(self, database_identity, repository_id, paper_id, task):
        """Project a known terminal result while its exact durable row awaits settlement."""
        if task is None or not task.active:
            return task
        with self._lock:
            ending = self._ended.get((database_identity, repository_id, paper_id))
        if ending is not None and ending.task_id == task.task_id:
            return replace(task, status=ending.status, reason='storage_error')
        return task

    def start(self, repository_id, paper_id, operation, *, caller_deadline=None, refresh=False, refresh_targets=None):
        if refresh_targets is not None and (refresh or not refresh_targets):
            raise ValueError('Specify a nonempty refresh_targets list or refresh=true')
        if (refresh or refresh_targets) and operation != 'api':
            raise ValueError('Refreshing lookup targets requires API Completion')
        selected = frozenset(LookupTarget(*item.target) for item in refresh_targets or ())
        return self._start(repository_id, paper_id, operation, caller_deadline=absolute_deadline(caller_deadline),
                           refresh=refresh, refresh_targets=selected)

    def start_selected(self, repository_id, paper_id, *, origin):
        try:
            return self._start(repository_id, paper_id, 'api', automatic=True, origin=origin)
        except (PaperStorageError, ContentChangedError, OSError, RuntimeError) as error:
            # A completed Select must remain successful even if a later task
            # cannot start, for example during Repository maintenance.
            _LOGGER.debug('Automatic Metadata Completion could not start: %s', type(error).__name__)
            return None

    def start_enriched(self, repository_id, before, after, *, origin):
        requested = lookup_targets(after) - lookup_targets(before)
        return self._continue_enrichment(repository_id, after.id, requested, origin=origin)

    def _continue_enrichment(self, repository_id, paper_id, requested, *, origin):
        if not requested:
            return None
        try:
            return self._start(repository_id, paper_id, 'api', automatic=True, requested=requested, origin=origin)
        except (PaperStorageError, ContentChangedError, OSError, RuntimeError) as error:
            _LOGGER.debug('New Metadata Completion targets could not start: %s', type(error).__name__)
            return None

    def retry(self, repository_id, paper_id, task_id):
        current = self.read(repository_id, paper_id)
        task_id = UUID(str(task_id))
        if current is None or current.task_id != task_id:
            raise StaleWriteError('Completion task changed')
        return self._start(repository_id, paper_id, 'api' if current.automatic else current.operation,
                           automatic=current.automatic, expected_task_id=task_id)

    def cancel(self, repository_id, paper_id, task_id):
        key = UUID(str(repository_id)), UUID(str(paper_id))
        task_id = UUID(str(task_id))
        with self.host.research_repository(expected_repository_id=key[0]) as repository:
            self._recover_ending(repository, key[1], expected_task_id=task_id)
            task = repository.request_completion_cancel(key[1], task_id)
            with self._lock:
                job = self._jobs.get(key)
            if job is not None and job.task_id == task_id:
                job.stop('cancelled')
        if job is not None and job.task_id == task_id:
            self._cancel_native(job)
        return task

    def _start(self, repository_id, paper_id, operation, *, automatic=False, expected_task_id=None,
               caller_deadline=None, refresh=False, refresh_targets=frozenset(), requested=None, origin=None):
        key = UUID(str(repository_id)), UUID(str(paper_id))
        with self.host.settings_lock:
            if origin is not None:
                origin.verify()
            inputs = self.host.capture_inputs()
            if origin is not None and inputs.workspace_database != origin.workspace_database:
                return None
            with self._lock:
                if existing := self._jobs.get(key):
                    if automatic and expected_task_id is None:
                        if requested:
                            existing.added_targets.update(requested)
                        return None
                    raise InvalidPaperState('Metadata Completion already owns this Paper')
            registry = self.host.current(inputs=inputs)
            with self.host.research_repository(inputs, expected_repository_id=key[0]) as repository:
                if not automatic or expected_task_id is not None:
                    self._recover_ending(repository, key[1], expected_task_id=expected_task_id)
                skip = frozenset()
                if requested is not None or refresh_targets:
                    current = repository.get(key[1])
                    targets = lookup_targets(current)
                    if refresh_targets - targets:
                        raise ValueError('Refresh targets must belong to the current Paper lookup plan')
                if requested is not None:
                    if not (targets & requested) - satisfied_targets(current.metadata.lookups):
                        return None
                    skip = frozenset(targets - requested)
                task_id = uuid4()
                paper = repository.begin_completion(key[1], task_id=task_id, operation=operation,
                    automatic=automatic, expected_task_id=expected_task_id, enriched=requested is not None)
                if paper is None:
                    return None
                job = _CompletionJob(paper.token, task_id, inputs, registry._scheduler, caller_deadline,
                                     refresh=refresh, refresh_targets=refresh_targets, skip_targets=skip)
                registration = None
                try:
                    registration = self._register(job)
                    with self._lock:
                        self._jobs[key] = job
                    job.scheduler.submit('metadata-completion', lambda: self._run(job, paper.completion, registration),
                        cancel_event=job.stopped, deadline=job.caller_deadline,
                        discarded=lambda reason: self._discard(job, registration, reason))
                except BaseException:
                    self._settle(job, registration, 'failed', 'worker_start_failed')
                    raise
                return paper.completion

    def _register(self, job, **scope):
        return self.host.register_foreground(job.inputs,
            cancel=lambda: self._cancel_native(job), wait=job.settled.wait,
            request_cancel=lambda: job.stop('authority_revoked'), **scope)

    def _cancel_native(self, job):
        with job.native_lock:
            if not isinstance(job.native, Future) or job.native.done() or job.native_cancel_sent:
                return
            job.native_cancel_sent = True
        try:
            self.bridge.cancel_task(job.task_id.hex, job.task_id.hex)
        except (OSError, RuntimeError):
            _LOGGER.debug('Native Completion cancellation could not be sent')

    @staticmethod
    def _guard(job, **scope):
        if job.stopped.is_set():
            raise Cancelled('Metadata Completion was stopped')
        try:
            job.inputs.verify(**scope)
        except InvalidPaperState as error:
            job.stop('authority_revoked')
            raise Cancelled('Metadata Completion authority was revoked') from error
        if monotonic() >= job.deadline:
            raise TimeoutError('Metadata Completion budget expired')

    @contextmanager
    def _repository(self, job, **scope):
        with self.host.research_repository(job.inputs, expected_repository_id=job.key[0]) as repository:
            self._guard(job, **scope)
            yield repository

    def _current(self, job):
        with self._repository(job) as repository:
            return repository.require_completion(job.token, job.task_id)

    def _save(self, job, direct, linked, *, lookups=(), source_paper=None, **scope):
        with self._repository(job, **scope) as repository:
            paper = repository.require_completion(job.token, job.task_id)
            source = source_paper or paper
            metadata, identities = completion_candidate(source, direct, linked, lookups=lookups)
            versions = tuple(SearchCandidate(record.external_ids, candidate, SearchCandidate.native_version_identities(record))
                             for record in linked if (candidate := SearchCandidate.normalize_evidence(record)) is not None)
            saved = repository.commit_completion(job.token, job.task_id, metadata, identities=identities,
                versions=versions, expected_target=source.primary_identity, guard=lambda: self._guard(job, **scope))
        if job.refresh_targets:
            job.derived_targets.update(lookup_targets(saved) - lookup_targets(paper))
        if self.on_metadata_changed is not None:
            self.on_metadata_changed(paper, saved, origin=job.inputs)
        return saved

    def _absorb(self, job, target, value, **scope):
        if isinstance(value, Cancelled):
            raise value
        incomplete = isinstance(value, Exception)
        records = tuple(getattr(value, 'records', ())) if incomplete else tuple(value)
        paper = self._current(job)
        direct, linked, conflicts = qualify_records(paper, target, records)
        adapter_lookups = tuple(lookup for record in direct for lookup in record.lookups
            if lookup.provider == target.provider
            and (lookup.provider == record.provenance.provider or lookup.target == target)
            and (lookup.namespace, lookup.identifier) in strong_identifiers(record.external_ids))
        incomplete |= conflicts or any(lookup.target == target and not lookup.complete for lookup in adapter_lookups)
        status = ('partial' if direct or linked else 'failed') if incomplete else ('matched' if records else 'empty')
        try:
            useful = tuple(lookup for lookup in adapter_lookups if lookup.target != target)
            if incomplete:
                useful = tuple(lookup.model_copy(update={'status': 'partial'}) for lookup in useful)
            self._save(job, direct, linked, lookups=(*useful, target.result(status)), source_paper=paper, **scope)
        except IdentityConflict:
            self._save(job, (), (), lookups=(target.result('failed'),), source_paper=paper, **scope)
            status = 'failed'
        return status

    def _api(self, job):
        attempted, outcomes = set(), []
        identity_conflict = False
        while True:
            with self._repository(job) as repository:
                paper = repository.require_completion(job.token, job.task_id)
                targets = lookup_targets(paper)
                if job.refresh_targets:
                    targets.intersection_update(job.refresh_targets | job.derived_targets)
                bypass = targets if job.refresh else job.refresh_targets
                complete = satisfied_targets(paper.metadata.lookups) - bypass
                with self._lock:
                    job.added_targets.difference_update(attempted | complete)
                    pending = targets - attempted - complete - (job.skip_targets - job.added_targets)
                conflicts = repository.foreign_lookup_targets(paper.id, pending)
                cached = repository.empty_lookups(pending - conflicts - bypass)
            if conflicts:
                attempted.update(conflicts)
                outcomes.extend('failed' for _ in conflicts)
                identity_conflict = True
                pending.difference_update(conflicts)
            if cached:
                self._save(job, (), (), lookups=tuple(target.result('empty') for target in sorted(cached)))
                continue
            if not pending:
                break
            first = min(pending)
            group = tuple(sorted(item for item in pending
                if (item.provider, item.namespace, item.capability) == (first.provider, first.namespace, first.capability)))
            attempted.update(group)
            with self._lock:
                job.added_targets.difference_update(group)
            verify_publisher = (first.provider, first.namespace) == ('openalex', 'openalex')
            scope = dict(providers=OPENALEX_PUBLICATION_PROVIDERS if verify_publisher else (first.provider,))
            self._guard(job, **scope)
            registration = self._register(job, **scope)
            try:
                outcomes.extend(self._lookup_group(job, group, **scope))
            except (ContentChangedError, DiscoveryError, OpenAlexCredentialError, OSError) as error:
                self._guard(job, **scope)
                if isinstance(error, Cancelled):
                    raise
                outcomes.extend(self._absorb(job, target, error, **scope) for target in group)
            finally:
                registration.release()
        errors = {'failed', 'partial'}.intersection(outcomes)
        if not errors:
            return 'completed', None
        status = 'partial' if any(item in {'matched', 'empty', 'partial'} for item in outcomes) else 'failed'
        return status, 'version_identity_conflict' if identity_conflict else 'provider_incomplete'

    def _lookup_group(self, job, group, **scope):
        config = job.inputs.config
        context = (job.key[0], job.inputs.provider_context(scope['providers']), config.crossref_mailto,
                   config.workflow.provider_http, config.workflow.metadata_execution_seconds, job.caller_deadline)
        owned, joined = [], {}
        with self._lock:
            for target in group:
                batch = self._lookups.get((context, target))
                if batch is None:
                    owned.append(target)
                else:
                    batch.subscribers[job.task_id] = job
                    joined.setdefault(batch, []).append(target)
            if owned:
                owner = _LookupBatch({job.task_id: job}, job.deadline)
                self._lookups.update(((context, target), owner) for target in owned)
        outcomes, retry = [], []
        try:
            if owned:
                try:
                    outcomes.extend(self._dispatch_lookup(job, tuple(owned), owner, **scope))
                finally:
                    with self._lock:
                        for target in owned:
                            if self._lookups.get((context, target)) is owner:
                                del self._lookups[context, target]
                        owner.settled.set_result(None)
            for batch, targets in joined.items():
                values, statuses, rechecked, expired = {}, {}, None, False
                try:
                    values, expired = self._wait_lookup(job, batch.initial, **scope)
                    for target in targets:
                        value = values[target.identifier]
                        if not isinstance(value, Exception) or getattr(value, 'records', ()):
                            statuses[target] = self._absorb(job, target, value, **scope)
                    rechecked, recheck_expired = self._wait_lookup(job, batch.rechecked, **scope)
                    if rechecked is not None:
                        expired = recheck_expired
                except (Cancelled, ProviderBudgetExceeded) as error:
                    self._guard(job, **scope)
                    rechecked = {target.identifier: error for target in targets}
                    values = values or rechecked
                retry_after_settlement = []
                for target in targets:
                    value = values[target.identifier]
                    result = (rechecked or values)[target.identifier]
                    # Adapters may collapse a parent timeout into an incomplete response.
                    owner_budget = job.deadline > batch.deadline and (
                        expired or isinstance(result, ProviderBudgetExceeded))
                    if (isinstance(value, Exception) and isinstance(result, Exception)
                            and (batch.stopped.is_set() or owner_budget)):
                        statuses.pop(target, None)
                        retry_after_settlement.append(target)
                    elif target not in statuses:
                        statuses[target] = self._absorb(job, target, value, **scope)
                outcomes.extend(self._apply_recheck(job, statuses, rechecked, **scope))
                if retry_after_settlement:
                    self._wait_lookup(job, batch.settled, **scope)
                    retry.extend(retry_after_settlement)
        finally:
            with self._lock:
                for batch in joined:
                    del batch.subscribers[job.task_id]
        if retry:
            outcomes.extend(self._lookup_group(job, tuple(retry), **scope))
        return outcomes

    def _guard_lookup(self, batch, **scope):
        # Cancellation of a subscriber leaves the dispatched transport with its
        # worker until cleanup. Only another live subscriber can keep it running.
        with self._lock:
            for subscriber in batch.subscribers.values():
                if subscriber.stopped.is_set() or monotonic() >= subscriber.deadline:
                    continue
                try:
                    subscriber.inputs.verify(**scope)
                except InvalidPaperState:
                    continue
                return
            batch.stopped.set()
        raise Cancelled('Metadata lookup no longer has an authorized subscriber')

    def _dispatch_lookup(self, job, group, batch, **scope):
        def guard():
            self._guard_lookup(batch, **scope)

        try:
            with self.host.factory.open(cancel_event=batch.stopped, deadline=batch.deadline, request_guard=guard,
                    mailto=job.inputs.config.crossref_mailto, credential=job.inputs.credential,
                    limits=job.inputs.config.workflow.provider_http, **scope) as clients:
                client = clients.provider(group[0].provider)
                settlement = LookupSettlement()
                if hasattr(client, 'begin_completion'):
                    client.begin_completion()
                publisher_clients = clients if scope['providers'] == OPENALEX_PUBLICATION_PROVIDERS else None
                values = settlement.capture(client, lambda: self._lookup_values(client, group, batch.stopped,
                    publisher_clients=publisher_clients), lambda results: values.update(results))
                batch.initial.set_result((values.copy(), monotonic() >= batch.deadline))
                try:
                    statuses = {target: self._absorb(job, target, values[target.identifier], **scope) for target in group}
                finally:
                    try:
                        guard()
                        rechecked = values if settlement.settle(batch.stopped) else None
                    except BaseException as error:
                        batch.rechecked.set_exception(error)
                        raise
                    else:
                        batch.rechecked.set_result((rechecked, monotonic() >= batch.deadline))
        except BaseException as error:
            for response in (batch.initial, batch.rechecked):
                if not response.done():
                    response.set_exception(error)
            raise
        return self._apply_recheck(job, statuses, rechecked, **scope)

    def _wait_lookup(self, job, response, **scope):
        while not response.done():
            self._guard(job, **scope)
            wait((response,), timeout=min(WAIT_FOR_AUTHORITY_INTERVAL, max(0, job.deadline - monotonic())))
        self._guard(job, **scope)
        return response.result()

    def _apply_recheck(self, job, statuses, values, **scope):
        if values is not None:
            for target, previous in statuses.items():
                if previous in {'partial', 'failed'}:
                    status = self._absorb(job, target, values[target.identifier], **scope)
                    if status != 'failed' or previous != 'partial':
                        statuses[target] = status
        return statuses.values()

    @staticmethod
    def _lookup_values(client, group, stopped, *, publisher_clients=None):
        try:
            values = lookup_batch(client, group, stopped)
            if publisher_clients is not None:
                return {identifier: value if isinstance(value, Exception) else
                        tuple(conference_publication(publisher_clients, record) for record in value)
                        for identifier, value in values.items()}
            return values
        except (DiscoveryError, OSError, TypeError, ValueError, AttributeError) as error:
            return {target.identifier: error for target in group}

    @staticmethod
    def _web_identity(paper):
        doi = paper.primary_identity if paper.primary_identity and paper.primary_identity.namespace == 'doi' else next(
            (item for item in paper.target_identities if item.namespace == 'doi'), None)
        if doi is not None:
            return _paper_identity(replace(paper, primary_identity=doi), None)
        keys = {(item.namespace, item.value) for item in paper.target_identities}
        for source in paper.metadata.sources:
            if source.url and supported_preprint_uri(source.url) in keys:
                return _paper_identity(paper, source.url)
        return None

    def _web(self, job, paper, identity):
        if not self.bridge or not self.bridge.connected:
            raise DocumentMetadataFailed('Browser Session is unavailable')
        service_id, assignment, _ = paper_access_scope(paper.metadata, job.inputs.browser)
        if assignment == 'ambiguous':
            raise DocumentMetadataFailed('Paper has ambiguous Access Service assignment')
        authority = TaskAuthority.from_inputs(job.inputs, self.login, service_id, ())
        scope = dict(browser=True, service_ids=(service_id,) if service_id else (), authentication=authority.authentication)
        self._guard(job, **scope)
        owner = None
        if self.browser_lock is not None:
            scopes = (authority.service_scope,) if authority.service_scope else ()
            owner = self.browser_lock.acquire('metadata-completion', scopes=scopes, shared=True)
            if owner is None:
                raise DocumentMetadataFailed('Browser Session access is busy')
        registration = None
        try:
            registration = self._register(job, browser_owner=owner, **scope)
            access = authority.native_access()
            payload = access.payload() | dict(identity=identity, paper_id=str(paper.id),
                workspace_identity=browser_workspace_identity(job.inputs.workspace_database[0]),
                deadline_ms=int((time() + (job.deadline - monotonic())) * 1000),
                wantAbstract=not paper.metadata.abstract and paper.abstract_generation == job.token.abstract_generation
                    and (not paper.completion.automatic or paper.abstract_generation == 1),
                workflow_id=job.task_id.hex, task_id=job.task_id.hex)
            with job.inputs.dispatch(**scope), job.native_lock:
                self._guard(job, **scope)
                job.native = self.bridge.execute('extract_paper_metadata', payload)
                if not isinstance(job.native, Future):
                    job.cleanup_unconfirmed = True
                    raise RuntimeError('Native Completion requires a real transport Future')
            value = job.native.result()
            if isinstance(value, dict) and value.get('resource_closed') is False:
                job.cleanup_unconfirmed = True
                raise RuntimeError('Native Completion resource settlement is unconfirmed')
            self._guard(job, **scope)
            evidence, partial = document_metadata_evidence(value, identity=identity, record_id=str(paper.id))
            self._save(job, (evidence,), (), source_paper=paper, **scope)
            return 'partial' if partial else 'completed'
        finally:
            if isinstance(job.native, Future) and job.native.cancelled():
                job.cleanup_unconfirmed = True
            if not job.cleanup_unconfirmed:
                if owner is not None:
                    self.browser_lock.release(owner)
                if registration is not None:
                    registration.release()

    def _run(self, job, task, registration):
        deadline = monotonic() + job.inputs.config.workflow.metadata_execution_seconds
        job.deadline = min(deadline, job.caller_deadline) if job.caller_deadline is not None else deadline
        status, reason = 'failed', None
        try:
            paper = self._current(job)
            if task.operation == 'api':
                status, reason = self._api(job)
                if task.automatic:
                    paper = self._current(job)
                    if not paper.metadata.abstract and (identity := self._web_identity(paper)) is not None:
                        with self._repository(job) as repository:
                            paper = repository.advance_completion_to_web(job.token, job.task_id)
                        if paper is not None:
                            web_status = self._web(job, paper, identity)
                            if web_status == 'partial' or status != 'completed':
                                status, reason = 'partial', reason or 'document_incomplete'
            elif (identity := self._web_identity(paper)) is not None:
                status = self._web(job, paper, identity)
                if status != 'completed':
                    reason = 'document_incomplete'
            else:
                reason = 'article_entrance_unavailable'
        except (Cancelled, StaleWriteError) as error:
            status, reason = 'cancelled', job.reason or (
                'stale_authority' if isinstance(error, StaleWriteError) else 'cancelled')
        except TimeoutError:
            status, reason = 'failed', 'budget_exhausted'
        except (OSError, ValueError, RuntimeError) as error:
            status, reason = ('partial' if status in {'completed', 'partial'} else 'failed'), reason or type(error).__name__
        except Exception as error:
            _LOGGER.error('Metadata Completion failed: %s', type(error).__name__)
            status, reason = 'failed', 'application_error'
        finally:
            self._settle(job, registration, status, reason)

    def _discard(self, job, registration, reason):
        status = 'cancelled' if reason in {'closed', 'cancelled'} else 'failed'
        self._settle(job, registration, status, 'budget_exhausted' if reason == 'expired' else reason)

    def _recover_ending(self, repository, paper_id, *, expected_task_id):
        """Retry an ended task's terminal write from an explicit operation on that Paper."""
        key = repository.database_identity, repository.repository_id, paper_id
        with self._lock:
            ending = self._ended.get(key)
        if ending is None or expected_task_id not in {None, ending.task_id}:
            return
        try:
            repository.finish_completion(paper_id, ending.task_id, status=ending.status, reason=ending.reason)
        except StaleWriteError:
            # A later durable task superseded this exact ending.
            pass
        with self._lock:
            del self._ended[key]

    def _settle(self, job, registration, status, reason):
        if job.cleanup_unconfirmed:
            _LOGGER.error('Native Metadata Completion resource release could not be confirmed')
            job.settled.set()
            return
        with self.host.settings_lock:
            storage_failed = False
            if job.stopped.is_set():
                status, reason = 'cancelled', job.reason
            try:
                accepted = self.host.accepted
                if (accepted is None or accepted.workspace_database != job.inputs.workspace_database
                        or accepted.config.output_dir != job.inputs.config.output_dir):
                    raise StaleWriteError('Original Repository is no longer bound')
                with PaperRepository.open(job.inputs.config.output_dir, expected_repository_id=job.key[0],
                        expected_database_identity=job.inputs.workspace_database,
                        on_paper_commit=self.host._research_committed) as repository:
                    repository.finish_completion(job.key[1], job.task_id, status=status, reason=reason)
            except StaleWriteError:
                _LOGGER.debug('Metadata Completion no longer owns its terminal record')
            except (PaperStorageError, OSError, ContentChangedError) as error:
                key = job.inputs.workspace_database, *job.key
                with self._lock:
                    self._ended[key] = _CompletionEnding(job.task_id, status, reason)
                storage_failed = True
                _LOGGER.error('Metadata Completion could not be settled: %s', type(error).__name__)
            finally:
                with self._lock:
                    self._jobs.pop(job.key, None)
                if registration is not None:
                    registration.release()
                job.settled.set()
            if status not in {'cancelled', 'interrupted'} and not storage_failed:
                self._continue_enrichment(*job.key, job.added_targets, origin=job.inputs)
            if storage_failed and (registry := self.host.peek()) is not None:
                if (registry._identity, registry.repository_id) == (job.inputs.workspace_database, job.key[0]):
                    registry.paper_changed(job.key[1])
