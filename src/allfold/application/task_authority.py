"""Captured narrow access authority, independent of foreground Run inputs."""
from dataclasses import dataclass, field

from allfold.application.carsi_entry import service_entry
from allfold.providers.integrated import PROVIDERS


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

    def payload(self):
        if self.service_id is None:
            return {}
        return dict(service_scope=dict(self.scope), service_id=self.service_id, service_entry=self.service_entry)


@dataclass(frozen=True)
class TaskAuthority:
    inputs: object = field(repr=False)
    service_id: str | None
    service_scope: str | None
    providers: tuple[str, ...]
    authentication: bool = False
    _entry: dict | None = field(default=None, repr=False)
    _login: object = field(default=None, repr=False)

    @classmethod
    def from_inputs(cls, inputs, login, service_id, providers):
        providers = tuple(sorted(set(providers)))
        if not set(providers) <= set(PROVIDERS):
            raise ValueError('Unknown collection Provider')
        entry, scope, authentication = None, None, False
        if service_id is not None:
            saved = inputs.browser
            service = next((row for row in saved.services if row.id == service_id), None)
            if service is None:
                raise ServiceAccessUnavailable('Collection Service must be a saved Service', 'service-missing')
            authentication = service.access_method == 'carsi'
            inputs.verify(service_ids=(service_id,), providers=providers, authentication=authentication)
            if service.access_method == 'manual' and (not login or login.prepared_authority(saved, service_id) is None):
                raise ServiceAccessUnavailable('Open the Manual Service with Visit', 'service-unprepared')
            entry = service_entry(service, saved.institution)
            if entry and entry.get('unavailable_reason'):
                raise ServiceAccessUnavailable(entry['unavailable_reason'], 'service-unavailable')
            scope = saved.service_scope(service_id)
        authority = cls(inputs, service_id, scope, providers, authentication, entry, login)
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
        if not self.authentication and prepared and prepared.page_id is None:
            kind = None
        if entry and set(entry.get('landing_hosts', ())) & {'search.ebscohost.com', 'research.ebsco.com', 'discovery.ebsco.com'}:
            kind = 'ebsco'
        return NativeAccessBinding(tuple(saved.scope.items()), self.service_id,
            kind, entry)
