"""Independent, execution-owned Provider clients over application-owned pacing.

The runtime supplies captured authority, cancellation and one absolute deadline.
Each attempt owns its own captured inputs, connections and request caches.
"""
from contextlib import ExitStack, contextmanager
from pathlib import Path
from threading import Condition, Lock

from allfold.application.provider_lookup import provider_client
from allfold.integrations.openalex_credentials import CREDENTIAL_PROVIDERS, read_credential
from allfold.providers.integrated import PROVIDERS, RESEARCH_ONLY_PROVIDERS


def new_provider_pacing():
    """Create the pacing state shared by this application's Provider clients."""
    return {'lock': Lock()}


class AttemptClients:
    """Use and close in the worker context that owns this attempt.

    Clients may be reused within that context, including their existing adapter
    caches, but are never inherited by another attempt. Repository ownership stays
    with the worker, outside this HTTP-only boundary.
    """

    def __init__(self, factory, *, cancel_event, request_guard, deadline,
                 mailto, progress_callback, recovery_observer, providers, credential, limits):
        self.cancel_event, self.deadline = cancel_event, deadline
        self.request_cache = {}
        self._factory, self._guard = factory, request_guard
        self._mailto, self._progress, self._observer = mailto, progress_callback, recovery_observer
        self._stack, self._clients = ExitStack(), {}
        self._closed = False
        self._providers = frozenset(PROVIDERS if providers is None else providers)
        if not self._providers <= set(PROVIDERS + RESEARCH_ONLY_PROVIDERS):
            raise ValueError('Unknown declared Provider')
        self._credential = credential
        self._limits = limits
        request_guard()

    def provider(self, name):
        if self._closed:
            raise RuntimeError('Attempt clients are closed')
        if name not in self._providers:
            raise ValueError('Provider was not declared for this attempt')
        self._guard()
        if name not in self._clients:
            client = self._factory.client_factory(name,
                api_key=self._credential(name) if name in CREDENTIAL_PROVIDERS else None, mailto=self._mailto,
                cancel_event=self.cancel_event, pacing_state=self._factory.pacing_state,
                deadline=self.deadline, progress_callback=self._progress, **({'limits': self._limits} if self._limits is not None else {}))
            client.request_guard = self._guard
            if self._observer is not None:
                client.recovery_observer = self._observer
            self._clients[name] = self._stack.enter_context(client)
        return self._clients[name]

    def close(self):
        if not self._closed:
            self._closed = True
            self._stack.close()


class IndependentClientFactory:
    """Application-owned admission; contexts own their clients through real close."""

    def __init__(self, config_path, *, pacing_state=None, client_factory=provider_client):
        self.config_path = Path(config_path)
        self.pacing_state = pacing_state if pacing_state is not None else new_provider_pacing()
        self.client_factory = client_factory
        self._condition = Condition()
        self._active = 0
        self._closed = False

    @contextmanager
    def open(self, *, cancel_event, request_guard, deadline, mailto='',
             progress_callback=None, recovery_observer=None, providers=None, credential=None, limits=None):
        with self._condition:
            if self._closed:
                raise RuntimeError('Independent client factory is closed')
            self._active += 1
        try:
            if credential is None:
                keys = {name: read_credential(self.config_path, provider=name)[0]
                    for name in CREDENTIAL_PROVIDERS if providers is None or name in providers}
                credential = keys.get
            clients = AttemptClients(self, cancel_event=cancel_event, request_guard=request_guard,
                deadline=deadline, mailto=mailto, progress_callback=progress_callback,
                recovery_observer=recovery_observer, providers=providers, credential=credential, limits=limits)
            try:
                yield clients
            finally:
                clients.close()
        finally:
            with self._condition:
                self._active -= 1
                self._condition.notify_all()

    def close(self):
        """Stop admission and wait after the runtime has cancelled/drained work."""
        with self._condition:
            self._closed = True
            self._condition.wait_for(lambda: self._active == 0)

    @contextmanager
    def open_pdf_discovery(self, *, cancel_event, request_guard, deadline, http_options=None, openalex_key=None, limits=None):
        """Own PDF/API readers using the task's captured credentials."""
        from allfold.pdf_http import PdfHttpClient
        from allfold.providers.openalex import OpenAlexClient
        with self._condition:
            if self._closed:
                raise RuntimeError('Independent client factory is closed')
            self._active += 1
        try:
            request_guard()
            options = {'limits': limits} | (http_options or {})
            # These capabilities belong to the PDF reader, not ProviderReadClient.
            pdf_options = {name: options.pop(name) for name in ('resolver', 'credentials')
                           if name in options}
            with ExitStack() as resources:
                http = resources.enter_context(PdfHttpClient(guard=request_guard, cancel_event=cancel_event,
                    deadline=deadline, pacing_state=self.pacing_state, **pdf_options, **options))
                factory = self
                class LazyOpenAlex:
                    client = None
                    def get_work_by_doi(self, doi):
                        request_guard()
                        if self.client is None:
                            self.client = resources.enter_context(OpenAlexClient(api_key=openalex_key, guard=request_guard,
                                cancel_event=cancel_event, deadline=deadline, pacing_state=factory.pacing_state,
                                request_url_guard=http.openalex_request_guard, **options))
                        return self.client.get_work_by_doi(doi)
                openalex = LazyOpenAlex()
                yield http, openalex
        finally:
            with self._condition:
                self._active -= 1
                self._condition.notify_all()
