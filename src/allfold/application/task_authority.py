"""Captured narrow access authority, independent of foreground Run inputs."""
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from allfold.application.carsi_entry import service_entry
from allfold.providers.integrated import PROVIDERS

_EBSCO_HOSTS = {'search.ebscohost.com', 'research.ebsco.com', 'discovery.ebsco.com'}


class ServiceAccessUnavailable(ValueError):
    def __init__(self, message, diagnostic):
        super().__init__(message)
        self.diagnostic = diagnostic


@dataclass(frozen=True)
class NativeAccessBinding:
    """Captured descriptive association; verification remains with TaskAuthority."""
    scope: tuple[tuple[str, str], ...] = ()
    service_id: str | None = None
    pdf_source: str | None = None
    service_entry: dict | None = None
    access_url: str | None = None

    def payload(self):
        if self.service_id is None:
            return {}
        return dict(service_scope=dict(self.scope), service_id=self.service_id, service_entry=self.service_entry,
                    **({'access_url': self.access_url} if self.access_url else {}))


@dataclass(frozen=True)
class TaskAuthority:
    inputs: object = field(repr=False)
    service_id: str | None
    service_scope: str | None
    providers: tuple[str, ...]
    authentication: bool = False
    _entry: dict | None = field(default=None, repr=False)
    _access_url: str | None = field(default=None, repr=False)
    _login: object = field(default=None, repr=False)

    @classmethod
    def from_inputs(cls, inputs, login, service_id, providers):
        providers = tuple(sorted(set(providers)))
        if not set(providers) <= set(PROVIDERS):
            raise ValueError('Unknown Provider')
        entry, access_url, scope, authentication = None, None, None, False
        if service_id is not None:
            saved = inputs.browser
            service = next((row for row in saved.services if row.id == service_id), None)
            if service is None:
                raise ServiceAccessUnavailable('Access requires a saved Service', 'service-missing')
            authentication = service.access_method == 'carsi'
            inputs.verify(service_ids=(service_id,), providers=providers, authentication=authentication)
            if not authentication:
                access_url = service.access_url
                if not access_url:
                    raise ServiceAccessUnavailable('The saved Direct Service has no access URL', 'service-unavailable')
            entry = service_entry(service, saved.institution)
            if entry and entry.get('unavailable_reason'):
                raise ServiceAccessUnavailable(entry['unavailable_reason'], 'service-unavailable')
            scope = saved.service_scope(service_id)
        authority = cls(inputs, service_id, scope, providers, authentication, entry, access_url, login)
        authority.verify()
        return authority

    def verify(self, *, browser=False):
        self.inputs.verify(service_ids=(self.service_id,) if self.service_id is not None else (),
            providers=self.providers, browser=browser, authentication=self.authentication)

    def credential(self, name):
        if name not in self.providers:
            raise ValueError('Provider is outside the captured authority')
        return self.inputs.credential(name)

    def native_access(self):
        if self.service_id is None:
            return NativeAccessBinding()
        saved = self.inputs.browser
        entry = self._entry
        prepared = self._login.prepared_authority(saved, self.service_id) if self._login else None
        kind = getattr(prepared, 'pdf_source', None)
        direct_host = urlsplit(self._access_url).hostname if self._access_url else None
        if direct_host in _EBSCO_HOSTS or entry and _EBSCO_HOSTS.intersection(entry.get('landing_hosts', ())):
            kind = 'ebsco'
        return NativeAccessBinding(tuple(saved.scope.items()), self.service_id, kind, entry, self._access_url)
