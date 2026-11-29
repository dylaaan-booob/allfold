"""Safe domain patches share transaction revisions and active task exclusion."""
import pytest
from fastapi.testclient import TestClient
from allfold.web.app import create_app
from electron_test_helpers import OfflineBridge
from safety_config_helpers import current_mapping_document


def patch_body(state, **changes):
    return {'csrf_token': state['csrf_token'], 'base': {
        key: state['values'][key] for key in ('monitor_revision_exists', 'monitor_revision_digest',
        'journal_revision_exists', 'journal_revision_digest')}, 'changes': changes}


def test_autosave_patches_only_requested_fields_and_rejects_stale_revisions(tmp_path):
    config, _, _, _ = current_mapping_document(tmp_path)
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        opened = client.get('/api/ui-next/settings').json()
        saved = client.post('/api/ui-next/settings/autosave', json=patch_body(opened, name='Updated Monitor')).json()
        assert saved['saved'] and saved['values']['name'] == 'Updated Monitor'
        assert saved['values']['keyword_expression'] == 'causal'
        rejected = client.post('/api/ui-next/settings/autosave', json=patch_body(opened, log_level='DEBUG')).json()
        assert rejected['outcome'] == 'REVISION_CONFLICT'
        actual = client.get('/api/ui-next/settings').json()
        assert actual['values']['name'] == 'Updated Monitor' and actual['values']['log_level'] == 'INFO'


def test_autosave_allows_unrelated_inputs_but_defers_overlapping_service_edits(tmp_path):
    from allfold.application.browser_services import BrowserServiceSnapshot
    config, _, _, service = current_mapping_document(tmp_path, method="manual")
    app = create_app(config, electron_bridge=OfflineBridge())
    with TestClient(app, base_url='http://localhost') as client:
        opened = client.get('/api/ui-next/settings').json()
        saved_scope = BrowserServiceSnapshot.read(config)
        owner = app.state.browser_task_lock.acquire('login', scopes={saved_scope.service_scope(service.id)})
        saved = client.post('/api/ui-next/settings/autosave', json=patch_body(opened, name='After edit')).json()
        assert saved['saved'] and saved['values']['name'] == 'After edit'
        services = saved['values']['access_services']
        services[0]['access_url'] = 'https://changed.example/'
        pending = client.post('/api/ui-next/settings/autosave', json=patch_body(saved, access_services=services)).json()
        assert pending['outcome'] == 'TASK_ACTIVE' and not pending['saved']
        app.state.browser_task_lock.release(owner)
        saved = client.post('/api/ui-next/settings/autosave', json=patch_body(saved, access_services=services)).json()
        assert saved['saved'] and saved['values']['access_services'][0]['access_url'] == 'https://changed.example/'


def test_autosave_rejects_secrets_workspace_moves_and_service_removal(tmp_path):
    config, _, _, service = current_mapping_document(tmp_path)
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        opened = client.get('/api/ui-next/settings').json()
        for changes in ({'output_dir': 'other'}, {'openalex_key_action': 'clear'}, {'pubmed_key_action': 'clear'}, {'access_services': []}):
            rejected = client.post('/api/ui-next/settings/autosave', json=patch_body(opened, **changes)).json()
            assert not rejected['saved'] and rejected['outcome'] == 'INVALID_DRAFT'
        actual = client.get('/api/ui-next/settings').json()
        assert actual['values']['output_dir'] == 'workspace'
        assert actual['values']['access_services'][0]['id'] == service.id


def test_explicit_save_preserves_unrelated_browser_work(tmp_path):
    from settings_api_helpers import form
    config, _, _, _ = current_mapping_document(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge())
    with TestClient(app, base_url='http://localhost') as client:
        opened = client.get('/api/ui-next/settings').json()
        owner = app.state.browser_task_lock.acquire('prepare')
        submitted = form(opened)
        submitted['name'] = 'Unsafe change'
        rejected = client.post('/settings/save', data=submitted).json()
        assert rejected['saved']
        assert client.get('/api/ui-next/settings').json()['values']['name'] == 'Unsafe change'
        app.state.browser_task_lock.release(owner)


def test_ordinary_run_allows_autosave_before_worker_settles(tmp_path, monkeypatch):
    import threading
    import allfold.application.coordinators.run_coordinator as run_module
    entered, release = threading.Event(), threading.Event()
    def isolated_run(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return None
    monkeypatch.setattr(run_module, 'run_integrated', isolated_run)
    config, _, _, _ = current_mapping_document(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge())
    with TestClient(app, base_url='http://localhost') as client:
        opened = client.get('/api/ui-next/settings').json()
        try:
            started = client.post('/api/ui-next/run', json={'csrf_token': opened['csrf_token']})
            assert started.status_code == 200 and entered.wait(2)
            assert app.state.browser_task_lock.owner is None
            saved = client.post('/api/ui-next/settings/autosave', json=patch_body(opened, name='Later')).json()
            assert saved['saved']
            assert client.get('/api/ui-next/settings').json()['values']['name'] == 'Later'
        finally:
            release.set()


@pytest.mark.parametrize('save_path', ['autosave', 'explicit'])
def test_ordinary_save_allows_foreground_started_after_preflight(tmp_path, monkeypatch, save_path):
    import json
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from allfold.providers import integrated
    from allfold.web import settings_guard
    from http_test_helpers import http_server, isolate_proxy_environment
    from settings_api_helpers import form

    isolate_proxy_environment(monkeypatch)
    config, _, _, _ = current_mapping_document(tmp_path)
    config.write_text(config.read_text() + 'enabled_providers: [openalex]\n')
    preflight, resume_save, requesting, finish_request = (Event() for _ in range(4))
    drain = settings_guard.drain_settings_effects

    def pause_after_preflight(app, effects):
        assert not effects.get('change')
        preflight.set()
        assert resume_save.wait(5)
        drain(app, effects)

    monkeypatch.setattr(settings_guard, 'drain_settings_effects', pause_after_preflight)

    def response(request):
        requesting.set()
        assert finish_request.wait(5)
        assert request.path.startswith('/works?')
        body = {'results': [], 'meta': {'count': 0}}
        return 200, {'Content-Type': 'application/json'}, json.dumps(body).encode()

    with http_server(response) as origin:
        monkeypatch.setitem(integrated.BASE_URLS, 'openalex', origin.url)
        app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
        with TestClient(app, base_url='http://localhost') as client:
            opened = client.get('/api/ui-next/settings').json()

            def save():
                if save_path == 'autosave':
                    return client.post('/api/ui-next/settings/autosave',
                        json=patch_body(opened, keyword_expression='inference')).json()
                submitted = form(opened)
                submitted['keyword_expression'] = 'inference'
                return client.post('/settings/save', data=submitted).json()

            with ThreadPoolExecutor(max_workers=1) as pool:
                saving = pool.submit(save)
                try:
                    assert preflight.wait(2)
                    started = client.post('/api/ui-next/run', json={'csrf_token': opened['csrf_token']})
                    assert started.status_code == 200, started.text
                    assert requesting.wait(2)
                    resume_save.set()
                    saved = saving.result(timeout=2)
                    assert saved['saved']
                    assert client.get('/api/ui-next/settings').json()['values']['keyword_expression'] == 'inference'
                    active = client.get('/api/ui-next/run').json()
                    assert active['snapshot']['inputs']['keyword_expression'] != 'inference'
                    assert active['next_run']['inputs']['keyword_expression'] == 'inference'
                    assert active['current_result'] is None
                    assert active['latest_result']['availability'] == 'not_found'

                finally:
                    resume_save.set()
                    finish_request.set()
                    app.state.run_coordinator.join()
            actual = client.get('/api/ui-next/run').json()
            assert actual['current_result']['outcome'] == 'COMPLETED'
            assert actual['latest_result'] == actual['current_result']
            assert origin.requests
            assert client.get('/api/ui-next/settings').json()['values']['keyword_expression'] == 'inference'


@pytest.mark.parametrize('resume_confirmed', [True, False])
def test_credentials_settle_without_canceling_unrelated_browser_work(tmp_path, resume_confirmed):
    from concurrent.futures import Future
    class CredentialsBridge(OfflineBridge):
        connected = True
        def __init__(self):
            self.calls = []
        def execute(self, action, data):
            self.calls.append((action, data))
            result = Future()
            if action == 'resume_authentication':
                result.set_result({'ok': resume_confirmed})
            else:
                result.set_result({'ok': True, 'configured': True, 'username': 'fixture', 'revision': 'new'})
            return result
    config, _, _, _ = current_mapping_document(tmp_path)
    bridge = CredentialsBridge()
    app = create_app(config, electron_bridge=bridge)
    with TestClient(app, base_url='http://localhost') as client:
        opened = client.get('/api/ui-next/settings').json()
        body = {'csrf_token': opened['csrf_token'], 'operation': 'save', 'username': 'fixture',
                'password': 'synthetic-only', 'expected_revision': 'missing'}
        owner = app.state.browser_task_lock.acquire('covers')
        try:
            saved = client.post('/api/ui-next/settings/credentials', json=body).json()
            assert {key: saved[key] for key in ('ok', 'configured', 'username', 'revision')} == {
                'ok': True, 'configured': True, 'username': 'fixture', 'revision': 'new'}
            assert ('message' not in saved) is resume_confirmed
            assert bridge.calls[0][0] == 'cas_credentials'
            assert app.state.browser_task_lock.owners == (owner,)
        finally:
            app.state.browser_task_lock.release(owner)
        actual = client.get('/api/ui-next/settings').json()
        assert actual['values']['monitor_revision_digest'] == opened['values']['monitor_revision_digest']
        assert 'synthetic-only' not in str(actual)


def test_active_browser_owner_can_settle_while_configuration_admission_is_held():
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from allfold.application.browser_runtime import BrowserTaskLock
    admission = threading.RLock()
    browser = BrowserTaskLock(admission_lock=admission)
    owner = browser.acquire('covers')
    with ThreadPoolExecutor(max_workers=1) as executor:
        with admission:
            finished = executor.submit(browser.release, owner)
            assert finished.result(timeout=1) is None
    assert browser.owner is None


def test_access_save_waits_old_context_cleanup_without_holding_settings_lock(tmp_path):
    import threading
    from concurrent.futures import Future, ThreadPoolExecutor
    from dataclasses import replace
    from allfold.application.browser_services import BrowserServiceSnapshot
    from allfold.persistence.user_state import load_user_state, compare_write_user_state
    from allfold.config import AccessService
    class Native(OfflineBridge):
        connected = True
        def __init__(self):
            self.pending = Future()
            self.invalidating = threading.Event()
        def execute(self, action, data, progress=None, **kwargs):
            if action == 'invalidate_access':
                self.invalidation = data
                self.invalidating.set()
                return self.pending
            assert action == 'visit_manual_service'
            done = Future()
            done.set_result({'outcome': 'Opened', 'target_page_id': 17})
            return done
    config, _, _, service = current_mapping_document(tmp_path)
    initial = load_user_state(config)
    manual = AccessService.create('Manual', 'https://publisher.example/', access_method='manual')
    compare_write_user_state(config, replace(initial.state, access_services=(*initial.state.access_services, manual)), initial.revision)
    bridge = Native()
    app = create_app(config, electron_bridge=bridge)
    with TestClient(app, base_url='http://localhost') as client:
        app.state.login.start(config, manual_service_id=manual.id)
        app.state.login.join()
        old = BrowserServiceSnapshot.read(config)
        opened = client.get('/api/ui-next/settings').json()
        rows = opened['values']['access_services']
        rows[-1]['access_url'] = 'https://replacement.example/'
        with ThreadPoolExecutor(max_workers=1) as pool:
            saving = pool.submit(client.post, '/api/ui-next/settings/autosave',
                json=patch_body(opened, access_services=rows))
            try:
                assert bridge.invalidating.wait(2)
                assert app.state.settings_write_lock.acquire(blocking=False)
                app.state.settings_write_lock.release()
                assert bridge.invalidation == {'scope_id': old.scope_id, 'service_ids': [manual.id]}
                with pytest.raises(ValueError, match='Browser workflow'):
                    app.state.login.start(config, manual_service_id=manual.id)
                assert app.state.login.prepared_authority(BrowserServiceSnapshot.read(config), manual.id) is None
            finally:
                bridge.pending.set_result({'closed': 1})
            assert saving.result(timeout=2).json()['saved']
        assert not app.state.browser_task_lock.owners


def test_reload_accepts_external_service_edit_only_after_login_settles(tmp_path):
    from concurrent.futures import Future, ThreadPoolExecutor
    from dataclasses import replace
    from threading import Event
    from allfold.persistence.user_state import compare_write_user_state, read_user_state

    class Native(OfflineBridge):
        connected = True

        def __init__(self):
            self.visits = []
            self.first = Future()
            self.dispatched, self.cancelled = Event(), Event()

        def execute(self, action, data, progress=None, **kwargs):
            if action == 'invalidate_access':
                result = Future()
                result.set_result({'closed': 0})
                return result
            assert action == 'visit_manual_service'
            self.visits.append(data['access_url'])
            if len(self.visits) == 1:
                self.dispatched.set()
                return self.first
            result = Future()
            result.set_result({'outcome': 'Opened', 'target_page_id': 18})
            return result

        def cancel_task(self, workflow_id, task_id):
            self.cancelled.set()

    config, _, _, service = current_mapping_document(tmp_path, method='manual')
    bridge = Native()
    app = create_app(config, electron_bridge=bridge)
    with TestClient(app, base_url='http://localhost') as client:
        settings = client.get('/api/ui-next/settings').json()
        request = {'csrf_token': settings['csrf_token'], 'service_id': service.id}
        assert client.post('/api/login/start', json=request).status_code == 200
        assert bridge.dispatched.wait(2)
        current = read_user_state(config)
        replacement = service.model_copy(update={'access_url': 'https://replacement.example/'})
        compare_write_user_state(config, replace(current.state, access_services=(replacement,)), current.revision)
        assert client.get('/api/ui-next/settings').json()['values']['access_services'][0]['access_url'] == replacement.access_url
        assert not bridge.cancelled.is_set()

        from settings_api_helpers import form
        confirm = form(settings) | {'reload_step': 'confirm', 'reload_word': 'RELOAD'}
        with ThreadPoolExecutor(max_workers=1) as pool:
            reloading = pool.submit(client.post, '/settings/reload', data=confirm)
            try:
                assert bridge.cancelled.wait(2)
                assert not reloading.done() and bridge.visits == [service.access_url]
            finally:
                bridge.first.set_result({'outcome': 'Canceled'})
            assert reloading.result(timeout=3).json()['saved']
        app.state.login.join()
        assert client.post('/api/login/start', json=request).status_code == 200
        app.state.login.join()
        assert bridge.visits == [service.access_url, replacement.access_url]
        assert not (tmp_path / 'workspace' / 'papers.sqlite').exists()


def test_invalid_external_configuration_and_stale_cas_preflight_do_not_revoke(tmp_path):
    from concurrent.futures import Future
    from allfold.integrations.openalex_credentials import write_credential
    from settings_api_helpers import form

    class StaleCredentials(OfflineBridge):
        connected = True

        def execute(self, action, data):
            assert action == 'cas_credentials' and data['validate_only'] is True
            result = Future()
            result.set_result({'ok': False, 'error': 'cas_credentials_conflict'})
            return result

    config, _, _, _ = current_mapping_document(tmp_path)
    contents = config.read_text()
    app = create_app(config, electron_bridge=StaleCredentials())
    host = app.state.workspace_tasks
    with TestClient(app, base_url='http://localhost') as client:
        opened = client.get('/api/ui-next/settings').json()
        captured = host.capture_inputs()
        config.write_text('invalid: [')
        reload = form(opened) | {'reload_step': 'confirm', 'reload_word': 'RELOAD'}
        assert not client.post('/settings/reload', data=reload).json()['saved']
        captured.verify(providers=('openalex',), authentication=True)
        config.write_text(contents)
        write_credential(config, action='replace', key='fixture-new-key', revision='missing')
        response = client.post('/api/ui-next/settings/credentials', json={
            'csrf_token': opened['csrf_token'], 'operation': 'clear', 'username': '',
            'password': '', 'expected_revision': 'stale',
        })
        assert response.json()['error'] == 'cas_credentials_conflict'
        captured.verify(providers=('openalex',), authentication=True)
        assert client.post('/settings/reload', data=reload).json()['saved']
        from allfold.persistence.paper_repository import InvalidPaperState
        with pytest.raises(InvalidPaperState):
            captured.verify(providers=('openalex',))
        assert host.capture_inputs().credential('openalex') == 'fixture-new-key'


@pytest.mark.parametrize(('field', 'value'), [
    ('institution_use_shibboleth', True),
    ('institution_product_tenant_id', 'fixture-tenant'),
    ('institution_gale_location_id', 'fixture-location'),
    ('institution_resource_url', 'https://institution.example/entry'),
])
def test_institution_entry_settings_revoke_authentication_with_the_same_school(tmp_path, field, value):
    from allfold.persistence.paper_repository import InvalidPaperState

    config, _, _, _ = current_mapping_document(tmp_path)
    config.write_text(config.read_text() + '\ninstitution:\n  name: Fixture University\n')
    app = create_app(config, electron_bridge=OfflineBridge())
    host = app.state.workspace_tasks
    with TestClient(app, base_url='http://localhost') as client:
        opened = client.get('/api/ui-next/settings').json()
        original = host.capture_inputs()
        saved = client.post('/api/ui-next/settings/autosave', json=patch_body(opened, **{field: value})).json()
        assert saved['saved'] and saved['values'][field] == value
        with pytest.raises(InvalidPaperState):
            original.verify(authentication=True)
        original.verify(providers=('openalex',))
        host.capture_inputs().verify(authentication=True)


def test_invalid_access_draft_and_external_workspace_target_do_not_revoke(tmp_path):
    from settings_api_helpers import form

    config, _, _, service = current_mapping_document(tmp_path, method='manual')
    app = create_app(config, electron_bridge=OfflineBridge())
    host = app.state.workspace_tasks
    with TestClient(app, base_url='http://localhost') as client:
        opened = client.get('/api/ui-next/settings').json()
        captured = host.capture_inputs()
        access = [dict(row, access_url='') for row in opened['values']['access_services']]
        invalid = client.post('/api/ui-next/settings/autosave', json=patch_body(opened, access_services=access))
        assert invalid.json()['outcome'] == 'INVALID_DRAFT'
        captured.verify(service_ids=(service.id,))

        (tmp_path / 'not-a-workspace').write_text('fixture')
        config.write_text(config.read_text().replace('output_dir: workspace', 'output_dir: not-a-workspace'))
        confirm = form(opened) | {'reload_step': 'confirm', 'reload_word': 'RELOAD'}
        refused = client.post('/settings/reload', data=confirm)
        assert not refused.json()['saved']
        captured.verify()
        assert host.capture_inputs().config.output_dir == tmp_path / 'workspace'


def test_reload_rejects_service_and_key_from_different_reads(tmp_path, monkeypatch):
    from dataclasses import replace
    from allfold.application import workspace_tasks
    from allfold.integrations.openalex_credentials import write_credential
    from allfold.persistence.user_state import compare_write_user_state, read_user_state
    from settings_api_helpers import form

    config, _, _, service = current_mapping_document(tmp_path, method='manual')
    app = create_app(config, electron_bridge=OfflineBridge())
    host = app.state.workspace_tasks
    with TestClient(app, base_url='http://localhost') as client:
        opened = client.get('/api/ui-next/settings').json()
        confirm = form(opened) | {'reload_step': 'confirm', 'reload_word': 'RELOAD'}
        previous = host.capture_inputs()
        replacement = service.model_copy(update={'access_url': 'https://new.example/'})
        read = workspace_tasks.read_credential

        def replace_then_read(path, *, provider):
            monkeypatch.setattr(workspace_tasks, 'read_credential', read)
            current = read_user_state(path)
            compare_write_user_state(path, replace(current.state, access_services=(replacement,)), current.revision)
            write_credential(path, action='replace', key='fixture-new-key', revision='missing')
            return read(path, provider=provider)

        monkeypatch.setattr(workspace_tasks, 'read_credential', replace_then_read)
        assert not client.post('/settings/reload', data=confirm).json()['saved']
        previous.verify(service_ids=(service.id,), providers=('openalex',))
        still_accepted = host.capture_inputs()
        assert still_accepted.browser.services == (service,) and still_accepted.credential('openalex') is None
        assert client.post('/settings/reload', data=confirm).json()['saved']
        new = host.capture_inputs()
        assert new.browser.services == (replacement,) and new.credential('openalex') == 'fixture-new-key'
