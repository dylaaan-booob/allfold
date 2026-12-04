"""Portable scope exchange through application boundaries and isolated HTTP UI."""
from pathlib import Path

import httpx
import pytest


@pytest.fixture
def empty_openalex():
    from allfold.providers.openalex import OpenAlexClient
    with OpenAlexClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={'meta': {'count': 0}, 'results': []}))) as provider:
        yield provider

from allfold.application.research_scope import preview_research_scope, confirm_research_scope, export_research_scope
from allfold.persistence.user_state import load_user_state
from allfold.config import LibraryState, JournalConfig, AccessService
from settings_api_helpers import REGISTRY_FIXTURE, registry


def test_incremental_alias_scope_preserves_verified_pair_and_saved_state(tmp_path):
    registry(tmp_path, [
        ('Biometrics', ('0006-341X', '1541-0420'), 'Wiley', ('Old title',)),
    ])
    config = tmp_path / 'monitor.yaml'
    config.write_text('name: test\n')
    initial = LibraryState((JournalConfig(name='Annals', issn='0090-5364'),))
    from allfold.persistence.user_state import compare_write_user_state
    from allfold.persistence.user_state import ContentRevision
    compare_write_user_state(config, initial, ContentRevision(False, None))
    before = load_user_state(config)
    source = '| Journal | ISSN | eISSN |\n| --- | --- | --- |\n| Old title | 0006-341X | 1541-0420 |\n'
    plan = preview_research_scope(config, tmp_path / REGISTRY_FIXTURE, source, filename='scope.md')
    assert load_user_state(config).revision == before.revision
    assert plan.rows[0].status == 'add'
    assert len(plan.rows[0].candidates) == 1
    assert plan.rows[0].candidates[0]['aliases'] == [dict(role='alias', name='Old title')]
    confirm_research_scope(plan)
    saved = load_user_state(config).state
    assert saved.journals == (initial.journals[0], JournalConfig(name='Old title', issn='0006-341X', eissn='1541-0420'))


def test_import_skips_second_verified_carrier_and_keeps_saved_service(tmp_path):
    from settings_api_helpers import seed_library

    catalog = registry(tmp_path, [('Biometrics', ('0006-341X', '1541-0420'), None, ('Online Biometrics',))])
    config = tmp_path / 'library.yaml'
    service = AccessService.create('Saved archive')
    journal = JournalConfig(name='Biometrics', issn='0006-341X', access_service_id=service.id)
    before = seed_library(config, journal, access_services=(service,))
    exchange = '| Journal | eISSN |\n| --- | --- |\n| Online Biometrics | 1541-0420 |'
    plan = preview_research_scope(config, catalog, exchange, filename='scope.md')
    assert plan.rows[0].status == 'skip'
    assert confirm_research_scope(plan) == before


def forbid_gokb():
    def unexpected(request):
        pytest.fail(f'Unexpected GOKB request: {request.url}')
    return httpx.MockTransport(unexpected)


def stub_gokb_http(monkeypatch, handler):
    from allfold.providers import gokb
    client = gokb.create_http_client
    monkeypatch.setattr(gokb, 'create_http_client',
        lambda **options: client(**(options | {'transport': httpx.MockTransport(handler)})))


def test_portable_export_import_restores_independent_services_order_and_local_ids(tmp_path):
    from allfold.persistence.user_state import compare_write_user_state, ContentRevision
    registry(tmp_path)
    source = tmp_path / 'source.yaml'
    eb = AccessService.create('EBSCO', 'http://search.ebscohost.com/')
    wos = AccessService.create('Web of Science')
    manual = AccessService.create('Project Euclid', 'https://projecteuclid.org/', access_method='manual')
    state = LibraryState((JournalConfig(name='Biometrics', issn='0006-341X', access_service_id=eb.id),), (wos, manual, eb))
    compare_write_user_state(source, state, ContentRevision(False, None))
    exported = export_research_scope(source)
    assert 'svc_' not in exported
    target = tmp_path / 'target.yaml'
    plan = preview_research_scope(target, tmp_path / REGISTRY_FIXTURE, exported, filename='data.md', transport=forbid_gokb(), query_gokb=True)
    assert not target.exists()
    confirm_research_scope(plan)
    saved = load_user_state(target).state
    assert [(s.name,s.access_url,s.access_method) for s in saved.access_services] == [(s.name,s.access_url,s.access_method) for s in state.access_services]
    assert not ({s.id for s in saved.access_services} & {s.id for s in state.access_services})
    assert saved.journals[0].access_service_id == saved.access_services[-1].id


@pytest.mark.parametrize("operation", ["import", "choose"])
def test_verified_carsi_production_reuses_saved_service_and_local_url(tmp_path, operation):
    from dataclasses import replace
    from safety_config_helpers import current_library
    from allfold.application.journal_services import choose_journal_service
    from allfold.application.settings import load_settings
    from allfold.persistence.user_state import compare_write_user_state

    config, path, journal, _ = current_library(tmp_path)
    initial = load_user_state(config)
    local = AccessService.create('EBSCO', 'https://library.example.org/ebsco')
    before = compare_write_user_state(config, replace(initial.state,
        access_services=(*initial.state.access_services, local)), initial.revision)
    if operation == 'import':
        source = '| Journal | Service | Access URL | Access Method |\n| --- | --- | --- | --- |\n| Annals | EBSCO | https://untrusted.example.org/login | carsi |\n'
        plan = preview_research_scope(config, tmp_path / REGISTRY_FIXTURE, source, filename='scope.md', query_gokb=True, transport=forbid_gokb())
        assert plan.rows[0].service_status == 'verified'
        assert load_user_state(config) == before
        saved = confirm_research_scope(plan)
        selected = saved.state.journals[-1]
    else:
        saved = choose_journal_service(config, journal.key, method='carsi', name='EBSCO',
            expected_revision=before.revision, expected_monitor_revision=load_settings(config).draft.monitor_revision)
        selected = saved.state.journals[0]
    assert selected.access_service_id == local.id
    assert saved.state.access_services == before.state.access_services
    assert load_user_state(config).state.access_services[-1] == local


@pytest.mark.parametrize("operation", ["import", "choose"])
@pytest.mark.parametrize(("saved_method", "chosen_method", "name"), [
    ('manual', 'carsi', 'EBSCO'),
    ('carsi', 'manual', 'EBSCO'),
    ('manual', 'manual', 'EBSCO'),
    ('carsi', 'carsi', 'ebsco'),
])
def test_service_reuse_preserves_method_manual_url_and_exact_production_boundaries(
        tmp_path, operation, saved_method, chosen_method, name):
    from dataclasses import replace
    from safety_config_helpers import current_library
    from allfold.application.journal_services import choose_journal_service
    from allfold.application.settings import load_settings
    from allfold.persistence.user_state import compare_write_user_state

    config, path, journal, _ = current_library(tmp_path)
    initial = load_user_state(config)
    local = AccessService.create('EBSCO', 'https://library.example.org/ebsco', access_method=saved_method)
    before = compare_write_user_state(config, replace(initial.state,
        access_services=(*initial.state.access_services, local)), initial.revision)
    if operation == 'import':
        source = f'| Journal | Service | Access URL | Access Method |\n| --- | --- | --- | --- |\n| Annals | {name} | https://other.example.org/ | {chosen_method} |\n'
        plan = preview_research_scope(config, tmp_path / REGISTRY_FIXTURE, source, filename='scope.md', transport=forbid_gokb())
        assert plan.rows[0].service_status == 'invalid'
        assert plan.rows[0].journal.access_service_id is None
        assert plan.proposed.access_services == before.state.access_services
    else:
        with pytest.raises(ValueError):
            choose_journal_service(config, journal.key, method=chosen_method, name=name, url='https://other.example.org/',
                expected_revision=before.revision, expected_monitor_revision=load_settings(config).draft.monitor_revision)
    assert load_user_state(config) == before


def test_new_imported_carsi_service_uses_official_url_instead_of_imported_url(tmp_path):
    registry(tmp_path)
    source = '| Journal | Service | Access URL | Access Method |\n| --- | --- | --- | --- |\n| Annals | EBSCO | https://untrusted.example.org/login | carsi |\n'
    plan = preview_research_scope(tmp_path / 'monitor.yaml', tmp_path / REGISTRY_FIXTURE, source,
        filename='scope.md', transport=forbid_gokb())
    assert plan.rows[0].service_status == 'verified'
    assert plan.proposed.access_services[0].access_url == 'http://search.ebscohost.com/'


def test_http_import_confirm_binds_the_preview_without_querying_gokb_again(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from safety_config_helpers import current_library
    from settings_api_helpers import form
    config, legacy, _, _ = current_library(tmp_path)
    from test_resource_resolver import gokb_transport, title
    gokb = gokb_transport(titles=[title(identifier='0090-5364')])
    requests = []
    def handler(request):
        requests.append(request.url.params['componentType'])
        return gokb.handle_request(request)
    stub_gokb_http(monkeypatch, handler)

    original_legacy = legacy.read_bytes()
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        state = client.get('/api/ui/settings').json()
        source = b'- Annals\n- Biometrics\n'
        before = load_user_state(config)
        preview = client.post('/api/ui/library/import/preview', data=form(state) | {'query_gokb': 'yes'},
            files={'markdown_file':('scope.md', source)}).json()
        assert preview['import_plan'], preview['message']
        assert [r['status'] for r in preview['import_plan']['rows']] == ['add','skip']
        assert preview['import_plan']['rows'][0]['resolution']['status'] == 'unique'
        assert requests == ['JournalInstance', 'TitleInstancePackagePlatform', 'Platform']
        assert load_user_state(config).revision == before.revision
        confirmation = form(state) | dict(markdown_import_payload=preview['import_payload'], markdown_import_filename='scope.md', markdown_import_proof=preview['import_proof'], confirm_full_import='yes')
        tampered = client.post('/api/ui/library/import/confirm', data=confirmation | {'import_choices':'{"0":{"skip":true}}'}).json()
        assert not tampered['saved']
        assert load_user_state(config).revision == before.revision
        saved = client.post('/api/ui/library/import/confirm', data=confirmation).json()
        assert saved['saved'], saved['message']
        assert [j['name'] for j in saved['values']['library']['journals']] == ['Biometrics','Annals']
        assert saved['values']['library']['journals'][0]['access_service_id'] == state['values']['library']['journals'][0]['access_service_id']
        assigned = next(service for service in saved['values']['library']['access_services']
                        if service['id'] == saved['values']['library']['journals'][1]['access_service_id'])
        assert assigned['name'] == 'Springer Link'
        assert requests == ['JournalInstance', 'TitleInstancePackagePlatform', 'Platform']
        assert not client.post('/api/ui/library/import/confirm', data=confirmation).json()['saved']
        assert client.post('/settings/export-ai-mapping-pack', data=form(saved)).status_code == 404
        exported = client.post('/api/ui/library/export', data=form(saved))
        assert exported.status_code == 200 and 'svc_' not in exported.text
    assert legacy.read_bytes() == original_legacy


def test_ambiguous_and_substring_names_require_choice_and_corrected_identifiers_are_verified(tmp_path, empty_openalex):
    registry(tmp_path, [
        ('Annals', ('0090-5364',), 'IMS', ()),
        ('Annals', ('1932-6157',), 'IMS', ()),
        ('Biometrics', ('0006-341X',), 'Wiley', ()),
    ])
    config = tmp_path/'target.yaml'
    source = '# Research Scope\n\n- Annals\n- Biom\n- Unknown title\n'
    first = preview_research_scope(config, tmp_path / REGISTRY_FIXTURE, source, filename='scope.md', client=empty_openalex)
    assert [r.status for r in first.rows] == ['unresolved','unresolved','unresolved']
    assert not (tmp_path/'.allfold').exists()
    corrected = preview_research_scope(config, tmp_path / REGISTRY_FIXTURE, source, filename='scope.md', choices={
        '0': {'candidate': {'source_id': 'S1', 'identifier': '0090-5364'}},
        '1': {'journal':'Biometrics','issn':'0006-341X'},
        '2': {'journal':'Biometrics','issn':'0006-3411'},
    })
    assert [r.status for r in corrected.rows] == ['add','add','unresolved']
    confirm_research_scope(corrected)
    assert [j.key for j in load_user_state(config).state.journals] == ['0090-5364','0006-341X']


@pytest.mark.parametrize(('chosen', 'expected'), [
    ({'source_id': 'S1', 'identifier': '1541-0420'}, '1541-0420'),
    ({'source_id': 'S2', 'identifier': '0090-5364'}, '0090-5364'),
    ({'source_id': 'S1', 'identifier': '0006-341X'}, None),
    ({'source_id': 'S1', 'identifier': '0090-5364'}, None),
])
def test_shared_name_and_number_require_a_distinguishable_selected_range(tmp_path, chosen, expected):
    path = registry(tmp_path, [
        ('Biometrics', ('0006-341X', '1541-0420'), 'Wiley', ()),
        ('Biometrics', ('0006-341X', '0090-5364'), 'Other Publisher', ()),
    ])
    config = tmp_path / 'target.yaml'
    first = preview_research_scope(config, path, '- Biometrics', filename='scope.md')
    assert first.rows[0].status == 'unresolved'
    assert len(first.rows[0].candidates) == 2
    assert not (tmp_path / '.allfold').exists()
    plan = preview_research_scope(config, path, '- Biometrics', filename='scope.md',
                                  choices={'0': {'candidate': chosen}})
    assert plan.rows[0].status == ('add' if expected else 'unresolved')
    confirm_research_scope(plan)
    assert load_user_state(config).state.journals == ((JournalConfig(name='Biometrics', issn=expected),) if expected else ())


def test_invalid_supplied_service_and_remote_failure_do_not_block_identified_journal(tmp_path):
    import httpx
    registry(tmp_path)
    def offline(request):
        raise httpx.ConnectError('offline', request=request)
    source = '| Journal | ISSN | Service | Access Method |\n| --- | --- | --- | --- |\n| Biometrics | 0006-341X | Definitely invented | carsi |\n| Annals | 0090-5364 | Library | manual |\n'
    config = tmp_path/'target.yaml'
    plan = preview_research_scope(config, tmp_path / REGISTRY_FIXTURE, source, filename='scope.md', query_gokb=True, transport=httpx.MockTransport(offline))
    assert [r.status for r in plan.rows] == ['add','add']
    assert [r.service_status for r in plan.rows] == ['invalid','invalid']
    assert all(r.resolution.status == 'unavailable' for r in plan.rows)
    confirm_research_scope(plan)
    assert not load_user_state(config).state.access_services
    assert all(j.access_service_id is None for j in load_user_state(config).state.journals)


def test_explicit_import_service_choices_take_precedence_over_gokb(tmp_path):
    registry(tmp_path)
    source = ('| Journal | ISSN | Service |\n| --- | --- | --- |\n'
              '| Annals | 0090-5364 | EBSCO |\n| Biometrics | 0006-341X | EBSCO |\n')
    plan = preview_research_scope(tmp_path / 'target.yaml', tmp_path / REGISTRY_FIXTURE, source, filename='scope.md',
        choices={'0': {'unresolved': True}, '1': {'service': 'Invented Service', 'access method': 'carsi'}},
        query_gokb=True, transport=forbid_gokb())
    assert [row.service_status for row in plan.rows] == ['unresolved', 'invalid']
    assert all(row.status == 'add' and row.journal.access_service_id is None for row in plan.rows)


def test_http_discovery_and_carsi_save_are_separate_and_preserve_scope(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from safety_config_helpers import current_library
    from settings_api_helpers import form
    from test_resource_resolver import gokb_transport, title

    config, _, journal, original_service = current_library(tmp_path)
    other_config = tmp_path / 'other.yaml'
    other_config.write_bytes(config.read_bytes())
    untouched = load_user_state(other_config)
    gokb = gokb_transport(titles=[title(identifier=journal.key)])
    calls, offline = [], False
    def handler(request):
        calls.append(request.url.params['componentType'])
        if offline:
            raise httpx.ConnectError('fixture offline', request=request)
        return gokb.handle_request(request)
    stub_gokb_http(monkeypatch, handler)

    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        state = client.get('/api/ui/settings').json()
        base = '/api/ui/library/journals/' + journal.key
        catalog = client.post('/api/ui/library/catalog', data={'csrf_token': state['csrf_token']}).json()
        assert any(row['production'] == 'EBSCO' for row in catalog['resources'])
        assert calls == []
        evidence = client.post(base + '/resolve', data={'csrf_token': state['csrf_token']}).json()
        assert evidence['status'] == 'unique'
        assert evidence['candidates'][0]['evidence'][0]['tipp_uuids'] == ['tipp-0']
        candidate = evidence['unique_candidate']['resource']
        assert load_user_state(config).state.journals[0].access_service_id == original_service.id
        assert client.post(base + '/service', data=form(state) | {
            'selection_method': 'unresolved', 'csrf_token': 'wrong'}).status_code == 403
        assert client.post(base + '/service', data=form(state) | {
            'selection_method': 'carsi', 'selection_name': 'Invented Service'}).status_code == 409
        selected = client.post(base + '/service', data=form(state) | {
            'selection_method': 'carsi', 'selection_name': candidate['production'],
            'selection_url': 'https://untrusted.example/login'}).json()
        assert selected.get('saved'), selected
        saved = load_user_state(config).state
        assigned = next(s for s in saved.access_services if s.id == saved.journals[0].access_service_id)
        assert assigned.name == 'Springer Link'
        assert assigned.access_url == next(row['url'].strip() for row in catalog['resources'] if row['production'] == assigned.name)
        assert calls == ['JournalInstance', 'TitleInstancePackagePlatform', 'Platform']

        # A stale Settings form cannot replace the explicit choice.
        assert client.post(base + '/service', data=form(state) | {'selection_method': 'unresolved'}).status_code == 409
        unresolved = client.post(base + '/service', data=form(selected) | {'selection_method': 'unresolved'}).json()
        assert unresolved['saved'] and not unresolved['values']['library']['journals'][0]['access_service_id']
        offline = True
        failed = client.post(base + '/resolve', data={'csrf_token': state['csrf_token']}).json()
        assert failed['status'] == 'unavailable' and failed['error'] and failed['unique_candidate'] is None
        chosen = client.post(base + '/service', data=form(unresolved) | {
            'selection_method': 'carsi', 'selection_name': 'EBSCO'}).json()
        assert chosen['saved']
        assert calls == ['JournalInstance', 'TitleInstancePackagePlatform', 'Platform', 'JournalInstance']
        assert client.post(base + '/service', data=form(chosen) | {
            'selection_method': 'manual', 'selection_name': 'Library', 'selection_url': 'http://127.0.0.1/'}).status_code == 409
        manual = client.post(base + '/service', data=form(chosen) | {
            'selection_method': 'manual', 'selection_name': 'Euclid', 'selection_url': 'https://projecteuclid.org/'}).json()
        assert manual['saved']
    assert load_user_state(other_config) == untouched


def test_http_import_rejects_concurrent_state_and_yaml_edits(tmp_path):
    from dataclasses import replace
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from safety_config_helpers import current_library
    from settings_api_helpers import form
    from allfold.persistence.user_state import compare_write_user_state
    config, _, _, _ = current_library(tmp_path)
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        state = client.get('/api/ui/settings').json()
        preview = client.post('/api/ui/library/import/preview', data=form(state), files={'markdown_file':('scope.md',b'- Annals\n')}).json()
        data = form(state) | dict(markdown_import_payload=preview['import_payload'],markdown_import_filename='scope.md',markdown_import_proof=preview['import_proof'],confirm_full_import='yes')
        snapshot = load_user_state(config)
        edited = replace(snapshot.state, platform_categories=(('arxiv', ('math.ST',)),))
        compare_write_user_state(config,edited,snapshot.revision)
        assert not client.post('/api/ui/library/import/confirm',data=data).json()['saved']
        state = client.get('/api/ui/settings').json()
        preview = client.post('/api/ui/library/import/preview', data=form(state), files={'markdown_file':('scope.md',b'- Annals\n')}).json()
        data = form(state) | dict(markdown_import_payload=preview['import_payload'],markdown_import_filename='scope.md',markdown_import_proof=preview['import_proof'],confirm_full_import='yes')
        config.write_bytes(config.read_bytes()+b'# concurrent edit\n')
        assert not client.post('/api/ui/library/import/confirm',data=data).json()['saved']
        assert [j.name for j in load_user_state(config).state.journals] == ['Biometrics']


def test_legacy_import_remints_foreign_ids_and_skips_existing_fields(tmp_path):
    from safety_config_helpers import current_library
    config, path, existing, old_service = current_library(tmp_path)
    old = load_user_state(config)
    foreign = AccessService(id=old_service.id, name='EBSCO', access_url='https://search.ebscohost.com/')
    source = f"""## Journals

| Journal | ISSN | eISSN | Access Service ID | Group | Labels |
| --- | --- | --- | --- | --- | --- |
| Biometrics | 0006-341X | | {foreign.id} | Changed | New |
| Annals | 0090-5364 | | {foreign.id} | Changed | New |

## Access Services

| Service ID | Service | Access URL | Access Method |
| --- | --- | --- | --- |
| {foreign.id} | EBSCO | https://search.ebscohost.com/ | carsi |
"""
    plan = preview_research_scope(config, tmp_path / REGISTRY_FIXTURE, source, filename='legacy.md',transport=forbid_gokb())
    assert [r.status for r in plan.rows] == ['skip','add']
    confirm_research_scope(plan)
    saved = load_user_state(config).state
    assert saved.journals[0] == existing
    assert saved.access_services[0] == old_service
    assert saved.journals[1].access_service_id != foreign.id
    assert next(s for s in saved.access_services if s.id==saved.journals[1].access_service_id).name == 'EBSCO'


def test_settings_uses_catalog_url_and_preserves_its_service_mapping_across_school_changes(tmp_path):
    from dataclasses import replace
    from safety_config_helpers import current_library
    from allfold.application.settings import load_settings, save_settings, SettingsSaveOutcome
    from allfold.config import InstitutionConfig

    config, _, journal, service = current_library(tmp_path)
    draft = load_settings(config).draft
    # An unchanged saved Service can still be kept after leaving the catalog.
    saved = save_settings(config, replace(draft, name='Updated monitor'))
    assert saved.outcome == SettingsSaveOutcome.SAVED
    draft = saved.state.draft
    changed_url = replace(draft, access_services=(service.model_copy(update={
        'access_url': 'https://untrusted.example/login'}),))
    assert save_settings(config, changed_url).outcome == SettingsSaveOutcome.INVALID_DRAFT
    assert load_user_state(config).state.access_services == (service,)
    invalid = replace(draft, access_services=(service.model_copy(update={'name': 'ebsco'}),))
    assert save_settings(config, invalid).outcome == SettingsSaveOutcome.INVALID_DRAFT
    valid = replace(draft, access_services=(service.model_copy(update={
        'name': 'EBSCO', 'access_url': 'https://untrusted.example/login'}),))
    result = save_settings(config, valid)
    assert result.outcome == SettingsSaveOutcome.SAVED
    assert result.state.draft.access_services[0].name == 'EBSCO'
    assert result.state.draft.access_services[0].access_url == 'http://search.ebscohost.com/'
    assert result.state.draft.access_services[0].id == service.id
    stored = load_user_state(config)
    assert stored.state.journals[0].access_service_id == journal.access_service_id

    changed_school = replace(result.state.draft, institution=InstitutionConfig(
        name='Other University', idp_entity_id='https://other-school.example/idp', use_shibboleth=True))
    assert save_settings(config, changed_school).outcome == SettingsSaveOutcome.SAVED
    assert load_user_state(config) == stored


def test_existing_identity_skips_before_metadata_lookup_and_cross_journal_overlap_is_conflict(tmp_path):
    from safety_config_helpers import current_library
    from allfold.persistence.user_state import compare_write_user_state
    from dataclasses import replace
    config,path,journal,_ = current_library(tmp_path)
    initial=load_user_state(config)
    compare_write_user_state(config,replace(initial.state,journals=(journal,JournalConfig(name='Annals',issn='0090-5364'))),initial.revision)
    source='| Journal | ISSN | eISSN |\n| --- | --- | --- |\n| Altered imported name | 0006-341X | |\n| Conflicting identity | 0006-341X | 0090-5364 |\n'
    plan=preview_research_scope(config, tmp_path / REGISTRY_FIXTURE, source, filename='scope.md')
    assert [r.status for r in plan.rows] == ['skip','conflict']
    assert plan.proposed == load_user_state(config).state


def test_openalex_fallback_verifies_both_identifiers_without_guessing_media(tmp_path):
    from allfold.providers.openalex import OpenAlexClient
    registry(tmp_path)
    def handle(request):
        assert request.url.params['filter'] == 'type:journal,issn:1234-5679'
        source = {'id': 'https://openalex.org/S1', 'type': 'journal', 'display_name': 'Remote Journal',
                  'issn': ['1234-5679', '2345-6787'], 'issn_l': '1234-5679'}
        return httpx.Response(200, json={'meta': {'count': 1}, 'results': [source]})
    with OpenAlexClient(transport=httpx.MockTransport(handle)) as provider:
        plan=preview_research_scope(tmp_path/'new.yaml',tmp_path / REGISTRY_FIXTURE,'| Name | ISSN | eISSN |\n| --- | --- | --- |\n| Remote Journal | 1234-5679 | 2345-6787 |\n',filename='scope.md',client=provider)
    assert plan.rows[0].status == 'add'
    assert plan.rows[0].journal.identifiers == ('1234-5679','2345-6787')


@pytest.mark.parametrize('heading', ['# Conferences', '## Conferences', '### CONFERENCES'])
def test_unknown_legacy_section_is_ignored_without_changing_input_or_scope(tmp_path, heading):
    from safety_config_helpers import current_library
    config, legacy, *_ = current_library(tmp_path)
    original = legacy.read_bytes()
    saved = load_user_state(config)
    text = export_research_scope(config) + f'\n{heading}\n\n- Retired series\n\n| Bad | Legacy | Table |\n| invalid |\n'
    preview = preview_research_scope(config, tmp_path / REGISTRY_FIXTURE, text, filename='legacy.md')
    assert preview.proposed == saved.state
    assert all(row.status == 'skip' for row in preview.rows)
    confirmed = confirm_research_scope(preview)
    assert confirmed.revision == saved.revision
    assert legacy.read_bytes() == original
    assert '## Conferences' not in export_research_scope(config)


def test_local_range_conflict_never_resolves_from_a_remote_vote(tmp_path):
    class Offline:
        def search_sources_by_issns(self, value):
            pytest.fail(f'unexpected remote vote on {value}')
    path = registry(tmp_path)
    contents = ('| Journal | ISSN | eISSN |\n| --- | --- | --- |\n'
                '| Annals | 1234-5679 | 0090-5364 |\n| Annals | 1234-5679 | |\n')
    plan = preview_research_scope(tmp_path / 'target.yaml', path, contents, filename='scope.md', client=Offline())
    assert [row.status for row in plan.rows] == ['unresolved', 'unresolved']
    assert not plan.proposed.journals


@pytest.mark.parametrize(('name', 'issn', 'eissn', 'choice', 'status', 'saved'), [
    ('Ganhanqu Yanjiu', '', '', None, 'add', ('1001-4675', None)),
    ('Acta Gymnica', '', '', None, 'unresolved', None),
    ('Acta Gymnica', '', '', ('S4210190085','2336-4912'), 'add', ('2336-4912',None)),
    ('Acta Universitatis Palackianae Olomucensis. Gymnica', '1212-1185', '1213-8312', None, 'unresolved', None),
    ('Surgery', '', '', None, 'unresolved', None),
    ('Surgery', '', '', ('S4210173306','0039-6060'), 'add', ('0039-6060',None)),
    ('', '0749-2227', '', None, 'unresolved', None),
    ('Journal of law and politics', '0749-2227', '', None, 'add', ('0749-2227',None)),
    ('Biometrics', '', '1541-0420', None, 'add', (None,'1541-0420')),
    ('Biometrics', '0006-341X', '1541-0420', None, 'add', ('0006-341X','1541-0420')),
])
def test_snapshot_identity_cases_round_trip_only_the_confirmed_scope(tmp_path, name, issn, eissn, choice, status, saved):
    catalog = Path(__file__).resolve().parents[1] / 'resources/journal-registry.sqlite'
    config = tmp_path / 'library.yaml'
    text = f'| Journal | ISSN | eISSN |\n| --- | --- | --- |\n| {name} | {issn} | {eissn} |\n'
    choices = {'0': {'candidate': dict(zip(('source_id','identifier'), choice))}} if choice else None
    plan = preview_research_scope(config, catalog, text, filename='scope.md', choices=choices, client=object())
    assert plan.rows[0].status == status, plan.rows[0].messages
    assert not (tmp_path / '.allfold').exists()
    confirm_research_scope(plan)
    journals = load_user_state(config).state.journals
    if saved:
        journal, = journals
        assert (journal.name, journal.issn, journal.eissn, journal.key) == (name, *saved, saved[0] or saved[1])
        assert f'| {name} | {saved[0] or ""} | {saved[1] or ""} |' in export_research_scope(config)
    else:
        assert journals == ()


def test_preview_counts_exact_sources_including_unnumbered_beyond_display_limit(tmp_path):
    from allfold.application.journal_lookup import search_journals
    name = 'Jurnal Pengabdian Kepada Masyarakat'
    catalog = Path(__file__).resolve().parents[1] / 'resources/journal-registry.sqlite'
    assert len(search_journals(catalog, name, client=object())) == 50
    plan = preview_research_scope(tmp_path/'library.yaml', catalog, f'- {name}', filename='scope.md', client=object())
    row, = plan.rows
    assert row.status == 'unresolved' and len(row.candidates) == 109
    mixed = registry(tmp_path, [('Shared title', (), None, ()), ('Shared title', ('0006-341X',), 'Press', ())])
    plan = preview_research_scope(tmp_path/'library.yaml', mixed, '- Shared title', filename='scope.md', client=object())
    assert plan.rows[0].status == 'unresolved' and len(plan.rows[0].candidates) == 2
    assert sum(bool(c['identifiers']) for c in plan.rows[0].candidates) == 1


def test_substring_requires_user_selection_and_preserves_the_selected_full_title(tmp_path):
    catalog = registry(tmp_path)
    text = '- Biom'
    config = tmp_path / 'library.yaml'
    first = preview_research_scope(config, catalog, text, filename='scope.md')
    assert first.rows[0].status == 'unresolved'
    candidate, = first.rows[0].candidates
    plan = preview_research_scope(config, catalog, text, filename='scope.md', choices={
        '0': {'candidate': {'source_id': candidate['source_id'], 'identifier': '0006-341X'}}})
    assert plan.rows[0].status == 'add'
    confirm_research_scope(plan)
    assert load_user_state(config).state.journals == (JournalConfig(name='Biometrics', issn='0006-341X'),)


def test_live_name_choice_and_add_require_distinguishable_saved_identifiers(tmp_path):
    from allfold.application.journal_lookup import search_journals, verify_journal
    from allfold.config import ConfigurationError
    from allfold.providers.openalex import OpenAlexClient

    path = registry(tmp_path)
    name = 'Single visible result'
    shared, precise = '1234-5679', '0378-5955'
    visible = {'id': 'https://openalex.org/S987', 'display_name': name, 'type': 'journal',
               'issn': [shared, precise], 'host_organization': 'https://openalex.org/I7',
               'host_organization_name': 'University repository'}
    hidden = {**visible, 'id': 'https://openalex.org/S988', 'display_name': 'Another title',
              'alternate_titles': [name], 'issn': [shared]}
    calls = []

    def live(request):
        params = request.url.params
        if 'search' in params:
            calls.append(('name', params['search']))
            return httpx.Response(200, json={'meta': {'count': 120}, 'results': [visible]})
        assert request.url.path == '/sources'
        assert params['filter'].startswith('type:journal,issn:')
        numbers = params['filter'].removeprefix('type:journal,issn:').split('|')
        calls.append(('issn', tuple(numbers)))
        results = [source for source in (visible, hidden) if set(numbers).intersection(source['issn'])]
        return httpx.Response(200, json={'meta': {'count': len(results)}, 'results': results})

    args = (tmp_path / 'library.yaml', path, f'- {name}')
    def select(number):
        return {'0': {'candidate': {'source_id': 'S987', 'identifier': number}}}

    with OpenAlexClient(transport=httpx.MockTransport(live)) as provider:
        first = preview_research_scope(*args, filename='scope.md', client=provider)
        assert first.rows[0].status == 'unresolved' and first.rows[0].candidates[0]['publisher'] is None
        assert calls == [('name', name)]

        ambiguous = preview_research_scope(*args, filename='scope.md', choices=select(shared), client=provider)
        assert ambiguous.rows[0].status == 'unresolved'
        plan = preview_research_scope(*args, filename='scope.md', choices=select(precise), client=provider)
        assert plan.rows[0].status == 'add'
        assert confirm_research_scope(plan).state.journals == (JournalConfig(name=name, issn=precise, openalex_source_id='S987'),)

        calls.clear()
        result, = search_journals(path, name, client=provider)
        assert result['add_options'] == [{'name': name, 'identifier': precise}]
        assert calls == [('name', name), ('issn', (shared, precise))]
        with pytest.raises(ConfigurationError, match='ambiguous'):
            verify_journal(path, JournalConfig(name=name, issn=shared), client=provider)
        assert verify_journal(path, JournalConfig(name=name, issn=precise), client=provider).key == precise
        assert verify_journal(path, JournalConfig(name=name, issn=shared, eissn=precise), client=provider).eissn == precise


def test_incomplete_live_issn_evidence_never_verifies_a_visible_source(tmp_path):
    from allfold.application.journal_lookup import search_journals
    from allfold.providers.openalex import OpenAlexClient

    catalog = registry(tmp_path)
    label, number = 'One visible Source', '1234-5679'
    source = {'id': 'S1000', 'display_name': label, 'type': 'journal', 'issn': [number]}
    def live(request):
        if 'search' in request.url.params:
            return httpx.Response(200, json={'meta': {'count': 120}, 'results': [source]})
        assert request.url.params['filter'] == f'type:journal,issn:{number}'
        assert request.url.params['per_page'] == '100' and 'page' not in request.url.params
        results = [source] + [{**source, 'id': f'S{i}', 'display_name': f'Other {i}'} for i in range(1, 100)]
        return httpx.Response(200, json={'meta': {'count': 101}, 'results': results})

    args = (tmp_path / 'scope.yaml', catalog, f'- {label}')
    with OpenAlexClient(transport=httpx.MockTransport(live)) as provider:
        first = preview_research_scope(*args, filename='scope.md', client=provider)
        assert first.rows[0].status == 'unresolved'
        assert first.rows[0].candidates[0]['identifiers'] == [number]
        assert search_journals(catalog, label, client=provider)[0]['add_options'] == []
        assert search_journals(catalog, number, client=provider)[0]['add_options'] == []
        selected = preview_research_scope(*args, filename='scope.md', client=provider,
            choices={'0': {'candidate': {'source_id': 'S1000', 'identifier': number}}})
        assert selected.rows[0].status == 'unresolved' and not selected.proposed.journals
        assert 'Too many' in selected.rows[0].messages[0]
