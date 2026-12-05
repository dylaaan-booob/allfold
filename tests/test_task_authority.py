"""Background access captures only the Service and Provider authority it uses."""
from dataclasses import replace

import pytest

from allfold.application.task_authority import TaskAuthority
from allfold.application.browser_runtime import BrowserTaskLock
from allfold.application.coordinators.login import LoginCoordinator
from allfold.integrations.openalex_credentials import write_credential
from allfold.application.workspace_tasks import WorkspaceTaskHost
from allfold.persistence.paper_repository import InvalidPaperState
from safety_config_helpers import current_library
from allfold.persistence.user_state import load_user_state, compare_write_user_state
from test_login import login_fixture, Native, opened


def test_api_authority_ignores_unrelated_inputs_and_provider_credentials(tmp_path):
    config, *_ = current_library(tmp_path)
    host = WorkspaceTaskHost(config)
    inputs = host.capture_inputs()
    pubmed = TaskAuthority.from_inputs(inputs, None, None, ('pubmed',))
    crossref = TaskAuthority.from_inputs(inputs, None, None, ('crossref',))
    config.write_text(config.read_text().replace('causal', 'changed'))
    write_credential(config, action='replace', key='synthetic-openalex', revision='missing')
    pubmed.verify()
    crossref.verify()
    write_credential(config, provider='pubmed', action='replace', key='synthetic-pubmed', revision='missing')
    # External edits remain invisible to the running authority until accepted.
    pubmed.verify()
    change = host.begin_change(providers=('pubmed',))
    host.drain_change(change)
    host.publish_configuration(host.read_configuration())
    host.finish_change(change)
    with pytest.raises(InvalidPaperState):
        pubmed.verify()
    crossref.verify()
    assert 'synthetic-pubmed' not in repr(pubmed)


def test_business_authority_survives_page_loss_and_tracks_the_saved_target(tmp_path):
    config, services = login_fixture(tmp_path, count=2)
    native, lock = Native(), BrowserTaskLock()
    login = LoginCoordinator(native, lock)
    service, other = services[-1], services[0]
    login.start(config, service_ids=(service.id,))
    _, _, ready = native.operations.get(timeout=2)
    ready.set_result(opened(17))
    login.join()
    host = WorkspaceTaskHost(config, login=login)
    authority = TaskAuthority.from_inputs(host.capture_inputs(), login, service.id, ())
    assert authority.service_scope.endswith(':' + service.id)
    config.write_text(config.read_text().replace('causal', 'changed'))
    saved = load_user_state(config)
    compare_write_user_state(config, replace(saved.state, access_services=tuple(
        item.model_copy(update={'name': 'Unrelated renamed Service'}) if item.id == other.id else item
        for item in saved.state.access_services)), saved.revision)
    authority.verify()
    login.invalidate_pages([17])
    authority.verify()
    assert authority.native_access().payload()['service_id'] == service.id
    saved = load_user_state(config)
    compare_write_user_state(config, replace(saved.state, access_services=tuple(
        item.model_copy(update={'access_url': 'https://changed.example/'}) if item.id == service.id else item
        for item in saved.state.access_services)), saved.revision)
    authority.verify()
    change = host.begin_change(services=(service.id,))
    host.drain_change(change)
    host.publish_configuration(host.read_configuration())
    host.finish_change(change)
    with pytest.raises(InvalidPaperState):
        authority.verify()


def test_direct_service_authority_uses_the_saved_route_without_a_prior_prepare(tmp_path):
    config, services = login_fixture(tmp_path, count=2)
    login = LoginCoordinator(Native(), BrowserTaskLock())
    inputs = WorkspaceTaskHost(config).capture_inputs()
    direct = services[-1]
    binding = TaskAuthority.from_inputs(inputs, login, direct.id, ()).native_access()
    assert binding.payload()['access_url'] == direct.access_url
    assert binding.payload()['service_entry'] is None
    with pytest.raises(ValueError, match='saved'):
        TaskAuthority.from_inputs(inputs, login, 'svc_' + '0' * 32, ())


def test_native_projection_has_stable_service_identity_but_no_page_authority(tmp_path):
    config, services = login_fixture(tmp_path, count=2)
    public = TaskAuthority.from_inputs(WorkspaceTaskHost(config).capture_inputs(), None, None, ())
    assert public.native_access().payload() == {}
    native, lock = Native(), BrowserTaskLock()
    login = LoginCoordinator(native, lock)
    service = services[-1]
    login.start(config, service_ids=(service.id,))
    _, _, ready = native.operations.get(timeout=2)
    ready.set_result(opened(17))
    login.join()
    host = WorkspaceTaskHost(config, login=login)
    authority = TaskAuthority.from_inputs(host.capture_inputs(), login, service.id, ())
    payload = authority.native_access().payload()
    assert payload['service_id'] == service.id
    assert payload['service_entry'] is None
    assert set(payload['service_scope']) == {'scope_id', 'config_revision', 'user_state_revision'}
    payload['service_scope']['scope_id'] = 'changed'
    assert authority.native_access().payload()['service_scope']['scope_id'] != 'changed'
    login.invalidate_pages([17])
    authority.verify()
    assert authority.native_access().payload() == payload | {'service_scope': authority.native_access().payload()['service_scope']}
