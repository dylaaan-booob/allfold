"""Application-owned Repository lifetimes and exact Paper operations.

Only work admission and initialization bind a Paper database. Read projections copy
finite observations from the current binding when it matches the physical database.
"""
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
import stat
import threading

from allfold.application.browser_services import BrowserServiceSnapshot, service_access
from allfold.application.document_processing import DocumentProcessing
from allfold.application.journal_lookup import journal_source_ids
from allfold.application.history import observe
from allfold.application.workspace_registry import WorkspaceRegistry
from allfold.application.paper_task_state import PaperAdmission, PaperRead
from allfold.application.task_authority import TaskAuthority
from allfold.application.task_clients import IndependentClientFactory, new_provider_pacing
from allfold.application.workspace_paths import (
    RepositoryIdentityChanged, RetiredWorkspace, WorkspaceLocation, inspect_workspace_location, validate_workspace_contents,
)
from allfold.config import ConfigurationError, LoadedConfig, load_config
from allfold.integrations.openalex_credentials import CREDENTIAL_PROVIDERS, OpenAlexCredentialError, read_credential
from allfold.persistence.paper_repository import InvalidPaperState, PaperRepository, PaperStorageError, StaleWriteError
from allfold.persistence.paper_database import PaperDatabaseMissing, UnsafePaperDatabase
from allfold.persistence.safe_write import CompareReadError, ContentChangedError, read_text_exact, workspace_path_lock
from allfold.persistence.user_state import read_user_state


@dataclass(frozen=True)
class AcceptedConfiguration:
    config: LoadedConfig
    browser: BrowserServiceSnapshot
    workspace_location: WorkspaceLocation
    credentials: tuple = field(repr=False)
    unavailable_credentials: frozenset[str] = frozenset()
    workspace_database: tuple | None = None
    workspace_issue: str | None = None
    workspace_retired: bool = False

    def credential(self, provider):
        if provider in self.unavailable_credentials:
            raise OpenAlexCredentialError(f'{provider} credentials are unavailable')
        return self._known_credential(provider)[0]

    def _known_credential(self, provider):
        return next(((key, revision) for name, key, revision in self.credentials if name == provider), (None, None))

    def changes_to(self, *, workspace, services, institution, providers=()):
        previous = {item.id: service_access(item) for item in self.browser.services}
        current = {item.id: service_access(item) for item in services}
        return dict(whole=not self.workspace_location.same_directory(workspace),
                    services={key for key in previous if previous[key] != current.get(key)},
                    providers=set(providers), authentication=self.config.institution != institution)

    def changes_to_configuration(self, after):
        changes = self.changes_to(workspace=after.workspace_location, services=after.browser.services,
            institution=after.config.institution, providers=(provider for provider in CREDENTIAL_PROVIDERS
                if self._known_credential(provider)[0] != after._known_credential(provider)[0]))
        changes['whole'] |= self.config.output_dir != after.config.output_dir
        return changes


@dataclass(frozen=True)
class CapturedTaskInputs:
    _host: object = field(repr=False)
    _configuration: AcceptedConfiguration = field(repr=False)
    _epochs: tuple = field(repr=False)

    @property
    def config(self):
        return self._configuration.config

    @property
    def browser(self):
        return self._configuration.browser

    @property
    def workspace_location(self):
        return self._configuration.workspace_location

    @property
    def workspace_database(self):
        return self._configuration.workspace_database

    def credential(self, provider):
        return self._configuration.credential(provider)

    def provider_context(self, providers):
        """Identify the physical Repository lifetime and the captured Provider authority."""
        return (self.workspace_database, self._epochs[0],
                tuple((name, self._epochs[5].get(name, 0)) for name in sorted(providers)))

    def verify(self, *, service_ids=(), providers=(), browser=False, authentication=False, workspace=True):
        self._host._verify_authority(service_ids, providers, self._epochs,
            browser=browser, authentication=authentication, workspace=workspace)

    @contextmanager
    def dispatch(self, **scope):
        """Serialize verification and enqueue against the revocation decision."""
        with self._host._lock:
            self.verify(**scope)
            yield

    def papers_initialized(self, database_identity):
        self._host._record_workspace_initialization(self, database_identity[0], database_identity=database_identity)

    def paper_initialization_failed(self, directory_identity, error):
        self._host._record_workspace_initialization(self, directory_identity, issue=str(error))


@dataclass(eq=False)
class _LocalOperation:
    host: object
    registry: object
    paper: object
    epochs: tuple
    native_future: object = None
    cleanup_ended: bool = False
    cleanup_failed: bool = False

    @property
    def paper_id(self):
        return self.paper.id

    @property
    def token(self):
        return self.paper.token

    def cancel_native(self):
        # A cancel signal only prevents future shell work. This owner remains
        # visible until the native Future and Python descriptors actually settle.
        if self.native_future is not None and not self.native_future.done():
            self.host.bridge.cancel_task('local-body', self.task_id)

    def guard(self):
        self.host._verify_authority((), (), self.epochs)
        with self.registry.paper_gate(), self.registry._repository() as repository:
            if self.registry.stopped or self not in self.registry._local_operations.get(self.paper_id, ()):
                raise StaleWriteError('Local body lifetime changed')
            current = repository.get(self.paper.id)
            if (current.body_generation != self.paper.body_generation
                    or current.body is None or not current.material.same_original(self.paper.material)):
                raise StaleWriteError('Original body association changed')
            return current


@dataclass(eq=False)
class WorkspaceChange:
    registry: object
    whole: bool
    services: frozenset = frozenset()
    providers: frozenset = frozenset()
    all_access: bool = False
    browser: bool = False
    authentication: bool = False
    previous_epochs: tuple = field(default=(), repr=False)
    targets: tuple = ()
    foreground: tuple = ()
    drained: bool = False
    idle_only: bool = False

    @property
    def blocks_workspace(self):
        return self.whole or self.idle_only


@dataclass(eq=False)
class _ForegroundOperation:
    host: object
    cancel: object
    wait: object
    service_ids: frozenset
    providers: frozenset
    browser: bool
    authentication: bool
    workspace: bool
    browser_owner: object = field(repr=False, default=None)
    request_cancel: object = field(repr=False, default=None)

    def release(self):
        with self.host._lock:
            self.host._foreground.discard(self)

    def affected_by(self, change):
        return (change.whole and self.workspace or change.browser and self.browser
                or change.authentication and self.authentication
                or change.all_access and self.service_ids
                or not self.service_ids.isdisjoint(change.services)
                or not self.providers.isdisjoint(change.providers))

    def wait_released(self):
        try:
            self.wait()
        except Exception:
            with self.host._lock:
                if self in self.host._foreground:
                    raise
        with self.host._lock:
            if self in self.host._foreground:
                raise RuntimeError('Foreground task resources could not be settled')


class WorkspaceTaskHost:
    def __init__(self, config_path, *, browser_lock=None, bridge=None, diagnostics=None,
                 login=None, factory=None, pacing_state=None, authority_capture=None, settings_lock=None,
                 publish_change=None, publish_paper_changes=None, protected_paths=()):
        self.config_path = Path(config_path).resolve()
        self.browser_lock, self.bridge, self.diagnostics, self.login = browser_lock, bridge, diagnostics, login
        self.pacing_state = pacing_state if pacing_state is not None else new_provider_pacing()
        self.factory = factory or IndependentClientFactory(self.config_path, pacing_state=self.pacing_state)
        self.authority_capture = authority_capture
        self._publish_change = publish_change
        self._publish_paper_changes = publish_paper_changes
        self.settings_lock = settings_lock if settings_lock is not None else threading.RLock()
        self.protected_paths = protected_paths
        self._lock = threading.RLock()
        self._registry = None
        self._registry_binding = None
        self._unbound_paper_gate = threading.Lock()
        self._paper_observation = 0
        self._paper_read_identity = None
        self._accepted = None
        self._scheduler_limits = None
        self.configuration_error = None
        self._paper_configuration = None
        self._foreground = set()
        self.document_processing = DocumentProcessing(self)
        self._change = None
        self._closed = False
        self._epoch = self._access_epoch = self._browser_epoch = self._authentication_epoch = 0
        self._service_epochs, self._provider_epochs = {}, {}
        self._publish_authority()

    def initialize(self):
        """Normalize an existing Paper database once at application lifetime startup."""
        try:
            with self.settings_lock:
                self._initialize_configuration()
                return self.current()
        except (ConfigurationError, CompareReadError, ContentChangedError, PaperStorageError, OSError, ValueError) as error:
            # Invalid configuration or Paper database remains an ordinary visible read
            # error. Missing Paper databases are still initialized explicitly by Workspace Create.
            if self._accepted is None:
                self.configuration_error = str(error)
            return None

    def peek(self):
        with self._lock:
            return self._registry

    @property
    def changing(self):
        with self._lock:
            return self._change is not None

    @property
    def active(self):
        registry = self.peek()
        with self._lock:
            foreground = bool(self._foreground)
        return foreground or bool(registry and registry.active)

    @property
    def browser_owner_ids(self):
        registry = self.peek()
        with self._lock:
            foreground = frozenset(owner.browser_owner.id for owner in self._foreground
                                   if owner.browser_owner is not None)
        return foreground | (registry.browser_owner_ids if registry else frozenset())

    @property
    def accepted(self):
        return self._accepted

    def read_browser_services(self):
        accepted = self._accepted
        if accepted is not None:
            return accepted.browser
        return BrowserServiceSnapshot.read(self.config_path, config=load_config(self.config_path, read_only=True))

    def admission_open(self, *, browser=False, workspace=True):
        with self._lock:
            change = self._change
            return not self._closed and not (change and (workspace and change.blocks_workspace
                                                         or browser and (change.browser or change.idle_only)))

    def _read_credentials(self, allow_unavailable):
        captured, unavailable = [], set()
        for provider in CREDENTIAL_PROVIDERS:
            try:
                key, revision = read_credential(self.config_path, provider=provider)
            except OpenAlexCredentialError:
                if not allow_unavailable:
                    raise
                # Keep the last accepted identity for later comparison and
                # keep unreadable keys unavailable to new task contexts.
                key, revision = self._accepted._known_credential(provider) if self._accepted is not None else (None, None)
                unavailable.add(provider)
            captured.append((provider, key, revision))
        return tuple(captured), frozenset(unavailable)

    def inspect_workspace(self, config, *, path=None):
        return inspect_workspace_location(self.config_path, config.output_dir if path is None else path,
            registry=config.journal_registry, covers=config.cover_assets_dir, protected_paths=self.protected_paths)

    def read_configuration(self, *, allow_unavailable_credentials=False, allow_unusable_workspace=False):
        if not stat.S_ISREG(self.config_path.lstat().st_mode) or any(
                parent.is_symlink() for parent in self.config_path.parents):
            raise ConfigurationError('Task configuration must be a regular file without symlinks')
        contents = read_text_exact(self.config_path)
        config = load_config(self.config_path, contents=contents, read_only=True)
        location = self.inspect_workspace(config)
        workspace_issue, workspace_retired = None, False
        try:
            database = validate_workspace_contents(location)
        except ConfigurationError as error:
            if not allow_unusable_workspace:
                raise
            database, workspace_issue = None, str(error)
            workspace_retired = isinstance(error, RetiredWorkspace)
        before = self._accepted
        if before is not None:
            same = before.workspace_location.same_directory(location)
            if location.path in (before.workspace_location.path, before.config.output_dir) and not same:
                raise RepositoryIdentityChanged('Saved Workspace directory was replaced', field='output_dir')
            if same:
                if database != before.workspace_database and before.workspace_issue is None and workspace_issue is None:
                    raise RepositoryIdentityChanged('Saved Workspace Paper database was replaced', field='output_dir')
                # Keep established task paths for different spellings of the
                # same physical directory.
                if (location.path != before.config.output_dir
                        and self.inspect_workspace(config, path=before.config.output_dir).same_directory(location)):
                    config = replace(config, output_dir=before.config.output_dir)
        browser = BrowserServiceSnapshot.read(self.config_path, config=config, contents=contents)
        browser = replace(browser, journal_source_ids=journal_source_ids(config.journal_registry, browser.journals))
        credentials, unavailable = self._read_credentials(allow_unavailable_credentials)
        if (contents != read_text_exact(self.config_path)
                or browser.revision != read_user_state(self.config_path, allow_missing=True).revision
                or self.inspect_workspace(config, path=location.path) != location
                or (credentials, unavailable) != self._read_credentials(allow_unavailable_credentials)):
            raise ContentChangedError('Saved configuration changed while capturing task inputs')
        return AcceptedConfiguration(config, browser, location, credentials, unavailable, database,
                                     workspace_issue, workspace_retired)

    def publish_configuration(self, accepted, *, defer_workspace=False):
        # A switched path cannot become visible to Paper reads under the
        # previous renderer context, while the old path remains readable.
        with self._lock:
            before = self._accepted
            self._accepted = accepted
            if self._scheduler_limits is None:
                workflow = accepted.config.workflow
                self._scheduler_limits = (workflow.scheduler_limit, workflow.scheduler_group_limit)
            self.configuration_error = None
            if not defer_workspace:
                # A subsequent ordinary save cannot expose a pending switch.
                if self._paper_configuration is before:
                    self._paper_configuration = accepted
                if self._publish_change is not None and before != accepted:
                    self._configuration_changed(before, accepted)

    def publish_workspace_context(self, advance_context):
        with self._lock:
            self._paper_configuration = self._accepted
            advance_context()

    def _paper_read_epoch(self):
        change = self._change
        return change.previous_epochs[0] if change and change.whole else self._epoch

    def capture_paper_configuration(self):
        with self.settings_lock, self._lock:
            return self._paper_configuration, self._paper_read_epoch()

    def _require_paper_configuration(self, accepted, epoch):
        if self._paper_configuration is not accepted or self._paper_read_epoch() != epoch:
            raise ContentChangedError('Workspace settings changed while reading Paper state')

    def _configuration_changed(self, before, actual):
        self._publish_change('settings')
        journals = actual.browser.journals
        previous_journals = before.browser.journals if before is not None else ()
        if (before is None or before.browser.revision != actual.browser.revision
                or before.browser.journal_source_ids != actual.browser.journal_source_ids
                or before.config.journal_registry != actual.config.journal_registry):
            self._publish_change('library')
        if before is not None and before.config.cover_assets_dir != actual.config.cover_assets_dir:
            self._publish_change('library-cover-image')
        services_changed = before is None or before.browser.services != actual.browser.services
        login_changed = services_changed or before.browser.institution != actual.browser.institution
        if services_changed:
            self._publish_change('browser-services')
        if login_changed:
            self._publish_change('login')
        def assignments(items):
            return {(identifier, journal.access_service_id) for journal in items for identifier in journal.identifiers}

        if login_changed or assignments(journals) != assignments(previous_journals):
            self._publish_change('paper-availability')

    def _record_workspace_initialization(self, inputs, directory_identity, *, database_identity=None, issue=None):
        with self._lock:
            try:
                inputs.verify()
                accepted = self._accepted
                if (accepted is not None and accepted.config.output_dir == inputs.config.output_dir
                        and accepted.workspace_database is None):
                    location = self.inspect_workspace(accepted.config, path=accepted.workspace_location.path)
                    if (location.identity != directory_identity or database_identity is not None
                            and database_identity != WorkspaceRegistry.path_identity(inputs.config.output_dir)):
                        return
                    updated = replace(accepted, workspace_location=location, workspace_database=database_identity,
                                      workspace_issue=issue)
                    self._accepted = updated
                    if self._paper_configuration is accepted:
                        self._paper_configuration = updated
                    if self._publish_change is not None:
                        if issue is None:
                            self._publish_change('workspace-structure', 'papers-initialized')
                        else:
                            self._publish_change('workspace-structure')
            except Exception:
                # The status notification cannot change the initialization result.
                pass

    def _registry_changes(self, binding, registry, domain, ids):
        with self._lock:
            if self._registry_binding is not binding or self._closed or self._publish_paper_changes is None:
                return
            if self._paper_configuration is None or self._paper_configuration.config.output_dir.absolute() != registry.workspace:
                return
            if registry.database_is_current():
                self._publish_paper_changes(domain, map(str, ids))

    def _initialize_configuration(self):
        if self._accepted is None:
            actual = self.read_configuration(allow_unavailable_credentials=True, allow_unusable_workspace=True)
            self.publish_configuration(actual)

    def capture_inputs(self, *, credentials=True):
        # After bootstrap, captures require only immutable in-memory values.
        # Publish/access is serialized at the independent admission boundary.
        with self._lock:
            if self._accepted is not None:
                epochs = self._change.previous_epochs if self._change else self._authority_state[1]
                configuration = self._accepted if credentials else replace(self._accepted,
                    credentials=(), unavailable_credentials=frozenset())
                return CapturedTaskInputs(self, configuration, epochs)
        with self.settings_lock:
            self._initialize_configuration()
            return self.capture_inputs(credentials=credentials)

    def current(self, *, inputs=None):
        with self.settings_lock:
            inputs = inputs or self.capture_inputs()
            inputs.verify()
            configuration = self._accepted
            workspace = inputs.config.output_dir
            if configuration.workspace_issue is not None:
                raise UnsafePaperDatabase(configuration.workspace_issue)
            if configuration.workspace_database is None:
                raise PaperDatabaseMissing('Paper database is missing; creation must be explicit')
            with self._lock:
                if self._closed or self._change is not None and self._change.blocks_workspace:
                    raise InvalidPaperState('Repository task admission is closed for maintenance')
                registry = self._registry
                if registry is None:
                    binding = self._registry_binding = object()
                    observed = self._paper_read_identity
                    expected = (observed[1:] if observed is not None and observed[0] == self._epoch
                                else (None, configuration.workspace_database))
                    try:
                        with workspace_path_lock(workspace):
                            if not configuration.workspace_location.same_directory(
                                    self.inspect_workspace(configuration.config)):
                                raise UnsafePaperDatabase('Workspace directory was replaced before binding')
                            registry = WorkspaceRegistry(workspace, factory=self.factory,
                                browser_lock=self.browser_lock, bridge=self.bridge, diagnostics=self.diagnostics,
                                authority_capture=self._capture_authority, inputs_capture=self.capture_inputs,
                                expected_database=expected,
                                limit=self._scheduler_limits[0], group_limit=self._scheduler_limits[1],
                                on_original_associated=self.document_processing.original_associated,
                                on_resources_changed=lambda source, domain, ids: self._registry_changes(binding, source, domain, ids))
                            # The new gate is still private. Publish this binding
                            # only after its initial recovery has succeeded.
                            self.document_processing.bind(registry, inputs)
                            self._registry = registry
                    except BaseException:
                        self._registry_binding = None
                        raise
            # Never wait on an existing Paper gate while holding the host mutex.
            if registry.workspace != workspace or registry.stopped:
                raise InvalidPaperState('Repository lifetime changed; a fresh binding is required')
            return registry

    @contextmanager
    def research_repository(self, inputs=None, *, initialize=False, read_only=False, expected_repository_id=None):
        """Open an explicitly qualified Repository for a short research operation."""
        if initialize and read_only:
            raise ValueError("A read cannot initialize the Repository")
        with self.settings_lock:
            if not read_only:
                inputs = inputs or self.capture_inputs(credentials=False)
                inputs.verify()
            with self._lock:
                configuration = self._paper_configuration if read_only else self._accepted
                epoch = self._paper_read_epoch() if read_only else self._epoch
            if configuration is None:
                raise PaperDatabaseMissing("Repository configuration is unavailable")
            if configuration.workspace_issue is not None:
                raise UnsafePaperDatabase(configuration.workspace_issue)
            database_identity = configuration.workspace_database
            if database_identity is None and initialize:
                if expected_repository_id is not None:
                    raise StaleWriteError("The original Repository is missing")
                from allfold.application.repository_storage import initialize_repository
                database_identity = initialize_repository(inputs)
            if database_identity is None:
                raise PaperDatabaseMissing("The Repository database has not been initialized")
            with self._lock:
                observed = self._paper_read_identity
                registry = self._registry
                known_id = (registry.repository_id if registry is not None and registry._identity == database_identity
                            else observed[1] if observed is not None and observed[0] == epoch
                                and observed[2] == database_identity else None)
            if expected_repository_id is not None and known_id is not None and expected_repository_id != known_id:
                raise StaleWriteError("Different Repository identity")

            with PaperRepository.open(configuration.config.output_dir, read_only=read_only,
                                      expected_database_identity=database_identity,
                                      expected_repository_id=expected_repository_id or known_id,
                                      on_paper_commit=self._research_committed) as repository:
                with self._lock:
                    identity = (epoch, repository.repository_id, database_identity)
                    observed = self._paper_read_identity
                    if observed is not None and observed[0] == epoch and observed != identity:
                        raise UnsafePaperDatabase("Observed Repository was replaced")
                    self._paper_read_identity = identity
                yield repository

    def _research_committed(self, commit):
        if self._publish_paper_changes is None:
            return
        if commit.paper_ids:
            self._publish_paper_changes('paper', map(str, commit.paper_ids))
        if commit.workspace_ids:
            self._publish_paper_changes('research-workspace', map(str, commit.workspace_ids))

    @contextmanager
    def idle_repository(self, change, *, repository_id, database_identity):
        """Let only the current idle maintenance owner write outside settings admission."""
        with self.settings_lock, self._lock:
            if self._closed or self._change is not change or not change.idle_only:
                raise InvalidPaperState('Idle Workspace maintenance authority is unavailable')
            accepted = self._accepted
            if (accepted is None or accepted.workspace_issue is not None
                    or accepted.workspace_database != database_identity):
                raise StaleWriteError('Repository changed. Review deletion again.')
            workspace = accepted.config.output_dir
        with workspace_path_lock(workspace), PaperRepository.open(
                workspace, expected_database_identity=database_identity,
                expected_repository_id=repository_id, on_paper_commit=self._research_committed) as repository:
            yield repository

    def settle_search(self, inputs, repository_id, workspace_id, search_id, **facts):
        """Settle only an admitted History row, even after batch authority closes."""
        with self.settings_lock:
            accepted = self._accepted
            if (accepted is None or accepted.workspace_database != inputs.workspace_database
                    or accepted.config.output_dir != inputs.config.output_dir):
                raise StaleWriteError('Original Repository is no longer bound')
            with PaperRepository.open(inputs.config.output_dir, expected_repository_id=repository_id,
                    expected_database_identity=inputs.workspace_database, on_paper_commit=self._research_committed) as repository:
                return repository.finish_search(workspace_id, search_id, **facts)

    def _publish_authority(self):
        # Readers check one atomically published state without taking the
        # settings, Paper or Host locks. Dictionaries are never mutated in it.
        epochs = (self._epoch, self._access_epoch, self._browser_epoch, self._authentication_epoch,
                  self._service_epochs.copy(), self._provider_epochs.copy())
        self._authority_state = (self._closed, epochs, self._change)

    def _verify_authority(self, service_ids, providers, captured, *, browser=False,
                          authentication=False, workspace=True):
        closed, epochs, change = self._authority_state
        if (closed or workspace and epochs[0] != captured[0]
                or service_ids and epochs[1] != captured[1]
                or browser and epochs[2] != captured[2]
                or authentication and epochs[3] != captured[3]
                or any(epochs[4].get(key, 0) != captured[4].get(key, 0) for key in service_ids)
                or any(epochs[5].get(key, 0) != captured[5].get(key, 0) for key in providers)
                or change is not None and (change.blocks_workspace and workspace
                    or (change.browser or change.idle_only) and browser
                    or change.authentication and authentication or change.all_access and service_ids
                    or not change.services.isdisjoint(service_ids) or not change.providers.isdisjoint(providers))):
            raise InvalidPaperState('Captured Workspace/Service/Provider authority was revoked')

    def _capture_authority(self, service_id, providers, inputs=None):
        inputs = inputs or self.capture_inputs()
        if self.authority_capture is not None:
            inputs.verify(service_ids=(service_id,) if service_id else (), providers=providers)
            return self.authority_capture(service_id, providers)
        return TaskAuthority.from_inputs(inputs, self.login, service_id, providers)

    def register_foreground(self, inputs, *, cancel, wait, service_ids=(), providers=(),
                            browser=False, authentication=False, workspace=True, browser_owner=None,
                            request_cancel=None):
        owner = _ForegroundOperation(self, cancel, wait, frozenset(service_ids),
            frozenset(providers), browser, authentication, workspace, browser_owner, request_cancel)
        with self._lock:
            inputs.verify(service_ids=owner.service_ids, providers=owner.providers, browser=browser,
                          authentication=authentication, workspace=workspace)
            self._foreground.add(owner)
        return owner

    def read_papers(self, accepted, epoch, repository, *, paper_id=None, paper_ids=None):
        """Capture saved facts and live observations from one Paper database lifetime."""
        config = accepted.config
        read = (partial(repository.snapshot, paper_id=paper_id, include_versions=True) if paper_ids is None
                else partial(repository.snapshot_many, paper_ids, include_versions=True))
        revision, papers = read()
        registry = self.peek()
        with registry.paper_gate() if registry else self._unbound_paper_gate:
            # The optimistic snapshot avoids loading every Paper under
            # the gate. A Retry or any intervening commit requires fresh
            # facts before matching its exact attempt to live operations.
            if repository.revision != revision:
                revision, papers = read()
            snapshot = None
            if registry is not None and registry.workspace == config.output_dir and registry.repository_id == repository.repository_id:
                snapshot = registry.paper_states(repository.database_identity, papers)
            with self._lock:
                self._require_paper_configuration(accepted, epoch)
                if self._registry is not registry:
                    raise ContentChangedError('Workspace task state changed while reading Paper state')
                identity = (epoch, repository.repository_id, repository.database_identity)
                known = self._paper_read_identity
                if known is not None and known[0] == epoch and known != identity:
                    raise UnsafePaperDatabase('Observed Workspace database was replaced')
                admission = PaperAdmission(self.admission_open(), self.admission_open(browser=True))
                states = {}
                if registry is not None:
                    if snapshot is None:
                        raise UnsafePaperDatabase('Workspace database changed while reading Paper state')
                    stopped, states = snapshot
                    if stopped:
                        admission = PaperAdmission(False, False)
                connected = bool(self.bridge and self.bridge.connected)
                self._paper_read_identity = identity
                self._paper_observation += 1
                return PaperRead(revision, self._paper_observation, papers, admission, connected, states)

    def has_observed_database(self, accepted, epoch):
        with self._lock:
            self._require_paper_configuration(accepted, epoch)
            return ((self._registry is not None and self._registry.workspace == accepted.config.output_dir) or
                    (self._paper_read_identity is not None and self._paper_read_identity[0] == epoch))

    @contextmanager
    def local_operation(self, paper, *, inputs=None):
        """Host-visible synchronous work; no Session authority or executor.

        Only the short admission uses settings/Paper locks. Native terminal and
        filesystem work run outside them; maintenance sees this original owner.
        """
        with self.settings_lock:
            inputs = inputs if inputs is not None else self.capture_inputs()
            registry = self.current(inputs=inputs)
            with registry.paper_gate():
                epochs = inputs._epochs
                self._verify_authority((), (), epochs)
                if paper.repository_id != registry.repository_id or registry.stopped:
                    raise StaleWriteError('Local body belongs to another lifetime')
                owner = _LocalOperation(self, registry, paper, epochs)
                owners = registry._local_operations.setdefault(paper.id, set())
                owners.add(owner)
                try:
                    owner.guard()
                except BaseException:
                    owners.remove(owner)
                    if not owners:
                        del registry._local_operations[paper.id]
                    raise
                registry.paper_changed(paper.id)
        try:
            yield owner
        finally:
            with registry.paper_gate():
                owner.cleanup_ended = True
                if owner.cleanup_failed or owner.native_future is not None and (not owner.native_future.done() or owner.native_future.cancelled()):
                    registry._fault(owner, 'local-body-native-cleanup', RuntimeError('Native terminal is unconfirmed'))
                else:
                    owners.remove(owner)
                    if not owners:
                        del registry._local_operations[paper.id]
                    registry.paper_changed(paper.id)
                registry._settled_condition.notify_all()
            registry.resume_formal_body(paper.id)

    def begin_change(self, *, whole=False, services=(), providers=(), all_access=False, browser=False,
                     authentication=False, require_idle=False):
        """Short settings → Paper → host decision; no cancellation callbacks."""
        with self.settings_lock:
            registry = self.peek()
            with registry.paper_gate() if registry else nullcontext():
                with self._lock:
                    if self._closed or self._change is not None:
                        raise InvalidPaperState('Workspace maintenance is already in progress')
                    if require_idle and (self._foreground or registry is not None and registry.active):
                        raise InvalidPaperState('A workflow is active; idle Workspace maintenance refused.')
                    change = WorkspaceChange(registry, whole, frozenset(services), frozenset(providers),
                                             all_access, browser, authentication, self._authority_state[1],
                                             idle_only=require_idle)
                    self._change = change
                    if whole:
                        self._epoch += 1
                    if all_access:
                        self._access_epoch += 1
                    if browser:
                        self._browser_epoch += 1
                    if authentication:
                        self._authentication_epoch += 1
                    for service in change.services:
                        self._service_epochs[service] = self._service_epochs.get(service, 0) + 1
                    for provider in change.providers:
                        self._provider_epochs[provider] = self._provider_epochs.get(provider, 0) + 1
                    change.foreground = tuple(owner for owner in self._foreground if owner.affected_by(change))
                    # Latch whole-execution stops before a revoked admission can
                    # turn cancellation into an unrelated source failure.
                    for owner in change.foreground:
                        if owner.request_cancel is not None:
                            owner.request_cancel()
                    self._publish_authority()
                    self._maintenance_changed()
                if registry is not None:
                    if whole:
                        registry.close_admission()
                    else:
                        change.targets = registry.prepare_cancel_services(change.services,
                            all_access=all_access, providers=change.providers, browser=browser,
                            authentication=authentication)
                return change

    @staticmethod
    def drain_change(change):
        for owner in change.foreground:
            owner.cancel()
        registry = change.registry
        if registry is not None:
            if change.whole:
                registry.shutdown()
                registry.join()
            else:
                registry.signal_cancel_targets(change.targets)
                for target in change.targets:
                    try:
                        target.future.result()
                    except Exception:
                        # Storage/auxiliary faults have already been recorded.
                        # Only a still-owned resource can obstruct maintenance.
                        pass
                    if registry._target_owned(target):
                        raise RuntimeError('Affected Paper resources could not be settled')
            if change.whole and registry.active:
                raise RuntimeError('Workspace task resources or state could not be settled')
        for owner in change.foreground:
            owner.wait_released()
        change.drained = True

    def finish_change(self, change, *, notify=True):
        """Rebind the actual saved path, including failed/partial saves."""
        with self._lock:
            if self._change is not change:
                raise InvalidPaperState('Cannot finish another Workspace maintenance boundary')
            if change.whole and change.drained:
                if change.registry is not None:
                    observe(self.diagnostics, 'clear_pdf_sources', str(change.registry.repository_id))
                self._registry = None
                self._registry_binding = None
            self._change = None
            self._publish_authority()
            if notify:
                self._maintenance_changed()

    def _maintenance_changed(self):
        if self._publish_change is not None:
            for domain in ('settings', 'login', 'library-cover-search', 'paper-availability'):
                self._publish_change(domain)

    def close_admission(self):
        with self.settings_lock:
            registry = self.peek()
            with registry.paper_gate() if registry else nullcontext():
                with self._lock:
                    self._closed = True
                    for owner in self._foreground:
                        if owner.request_cancel is not None:
                            owner.request_cancel()
                    self._publish_authority()
                if registry is not None:
                    registry.close_admission()

    def shutdown(self):
        self.close_admission()
        with self._lock:
            registry = self._registry
            foreground = tuple(self._foreground)
        for owner in foreground:
            owner.cancel()
        if registry is not None:
            registry.shutdown()

    def join(self):
        with self._lock:
            registry = self._registry
            foreground = tuple(self._foreground)
        if registry is not None:
            registry.join()
        for owner in foreground:
            owner.wait_released()
        self.document_processing.close()
        if registry is not None and registry.active:
            raise RuntimeError('Workspace task resources or state could not be settled')
        if self.browser_lock is not None:
            self.browser_lock.wait_for_idle()
        self.factory.close()
