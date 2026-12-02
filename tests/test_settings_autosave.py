"""Safe domain patches share transaction revisions and active task exclusion."""
import pytest
from fastapi.testclient import TestClient
from allfold.web.app import create_app
from electron_test_helpers import OfflineBridge
from safety_config_helpers import current_library


def patch_body(state, **changes):
    library = {key: changes.pop(key) for key in ('journals', 'access_services', 'groups', 'custom_labels')
               if key in changes}
    if library:
        changes['library'] = library
    return {'csrf_token': state['csrf_token'], 'base': {
        key: state['values'][key] for key in ('monitor_revision_exists', 'monitor_revision_digest',
        'library_revision_exists', 'library_revision_digest')}, 'changes': changes}


def test_autosave_patches_only_requested_fields_and_rejects_stale_revisions(tmp_path):
    config, _, _, _ = current_library(tmp_path)
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        opened = client.get('/api/ui/settings').json()
        saved = client.post('/api/ui/settings/autosave', json=patch_body(opened, name='Updated Monitor')).json()
        assert saved['saved'] and saved['values']['name'] == 'Updated Monitor'
        assert saved['values']['keyword_expression'] == 'causal'
        rejected = client.post('/api/ui/settings/autosave', json=patch_body(opened, log_level='DEBUG')).json()
        assert rejected['outcome'] == 'REVISION_CONFLICT'
        actual = client.get('/api/ui/settings').json()
        assert actual['values']['name'] == 'Updated Monitor' and actual['values']['log_level'] == 'INFO'


def test_autosave_updates_only_supplied_library_collections(tmp_path):
    config, _, journal, service = current_library(tmp_path)
    endpoint = '/api/ui/settings/autosave'
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        opened = client.get('/api/ui/settings').json()
        original = opened['values']['library']
        saved = client.post(endpoint, json=patch_body(opened, custom_labels=['Independent Label'])).json()
        assert saved['saved']
        row, = original['journals']
        edited = row | {'group': 'New group'}
        stale = client.post(endpoint, json=patch_body(opened, journals=[edited], groups=['New group'])).json()
        assert stale['outcome'] == 'REVISION_CONFLICT'
        applied = client.post(endpoint, json=patch_body(saved, journals=[edited], groups=['New group'])).json()
        assert applied['saved']
        assert applied['values']['library'] == original | {
            'journals': [edited], 'groups': ['New group'], 'custom_labels': ['Independent Label']}
        accepted = client.get('/api/ui/library').json()['library']
        assert accepted['journals'][0]['issn'] == journal.issn
        assert accepted['access_services'][0]['id'] == service.id
        assert accepted['custom_labels'] == ['Independent Label']


def test_journal_move_saves_group_and_order_together_across_restart(tmp_path):
    from allfold.config import JournalConfig
    from settings_api_helpers import seed_library

    config, _, biometrics, service = current_library(tmp_path)
    annals = JournalConfig(name='Annals', issn='0090-5364')
    applied = JournalConfig(name='Annals of Applied Statistics', issn='1932-6157',
                            access_service_id=service.id, labels=('Read',))
    seed_library(config, biometrics, annals, applied, groups=('Statistics',),
                 custom_labels=('Read',), access_services=(service,))
    endpoint = '/api/ui/settings/autosave'
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        opened = client.get('/api/ui/settings').json()
        original = opened['values']['library']
        first, middle, last = original['journals']
        moved = [last | {'group': first['group']}, first, middle]
        saved = client.post(endpoint, json=patch_body(opened, journals=moved)).json()
        assert saved['saved']
        stale = client.post(endpoint, json=patch_body(opened, journals=original['journals'])).json()
        assert not stale['saved'] and stale['outcome'] == 'REVISION_CONFLICT'

    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        assert client.get('/api/ui/library').json()['library'] == original | {'journals': moved}


@pytest.mark.parametrize('accept_at', ['reload', 'task'])
def test_settings_subscription_reflects_only_saved_and_accepted_configuration(tmp_path, accept_at):
    from settings_api_helpers import form

    config, _, _, service = current_library(tmp_path)
    origin = 'http://127.0.0.1:18767'
    websocket = 'ws://127.0.0.1:18767/api/business/ws'
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url=origin) as client:
        authorization = {'type': 'auth', **client.get('/api/business/bootstrap').json()}
        with client.websocket_connect(websocket, headers={'origin': origin}) as socket:
            socket.send_json(authorization)
            initial = socket.receive_json()
            def observe_configuration_change():
                observed = set()
                while observed != {'run', 'settings'}:
                    event = socket.receive_json()
                    changes = {change['domain'] for change in event['changes']}
                    assert changes <= {'run', 'settings'}
                    observed |= changes
                    assert event['context'] == initial['context']
                return event['sequence']

            snapshot = '/api/ui/settings?accepted=true'
            opened = client.get(snapshot).json()
            saved = client.post('/api/ui/settings/autosave', json=patch_body(opened, name='Ordinary edit')).json()
            assert saved['saved']
            sequence = observe_configuration_change()
            assert client.get(snapshot).json()['values']['name'] == 'Ordinary edit'

            config.write_text(config.read_text().replace('Ordinary edit', 'External edit'))
            assert client.get(snapshot).json()['values']['name'] == 'Ordinary edit'
            with client.websocket_connect(websocket, headers={'origin': origin}) as second:
                second.send_json(authorization)
                assert second.receive_json()['sequence'] == sequence

            if accept_at == 'reload':
                request = form(saved) | {'reload_step': 'confirm', 'reload_word': 'RELOAD'}
                assert client.post('/settings/reload', data=request).json()['saved']
            else:
                response = client.post('/api/login/start', json={'csrf_token': saved['csrf_token'], 'service_id': service.id})
                assert response.status_code == 409  # The native bridge is offline.
            observe_configuration_change()
            assert client.get(snapshot).json()['values']['name'] == 'External edit'


def test_partial_save_publishes_the_committed_settings_and_structure(tmp_path, monkeypatch):
    import allfold.application.settings as settings
    from settings_api_helpers import form

    config, _, _, _ = current_library(tmp_path)
    original_write = settings.compare_write_user_state

    def change_monitor_after_user_state_commit(*args, **kwargs):
        saved = original_write(*args, **kwargs)
        config.write_text(config.read_text() + '# concurrent external revision\n')
        return saved

    monkeypatch.setattr(settings, 'compare_write_user_state', change_monitor_after_user_state_commit)
    origin = 'http://127.0.0.1:18767'
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url=origin) as client:
        token = client.get('/api/business/bootstrap').json()['token']
        with client.websocket_connect('ws://127.0.0.1:18767/api/business/ws', headers={'origin': origin}) as socket:
            socket.send_json({'type': 'auth', 'token': token})
            ready = socket.receive_json()
            endpoint = '/api/ui/settings?accepted=true'
            opened = client.get(endpoint).json()
            groups = [*opened['values']['library']['groups'], 'New group']
            request = form(opened) | {'name': 'Uncommitted monitor', 'settings_group': groups}
            saved = client.post('/settings/save', data=request).json()
            assert saved['save']['outcome'] == 'PARTIAL_SAVE'
            required = {'settings', 'library'}
            while required:
                event = socket.receive_json()
                assert event['context'] == ready['context']
                required -= {change['domain'] for change in event['changes']}
            actual = client.get(endpoint).json()['values']
            assert actual['name'] == opened['values']['name']
            assert actual['library']['groups'] == groups


def test_saved_workspace_switch_advances_context_before_new_library_exists(tmp_path):
    from allfold.persistence.paper_repository import PaperRepository
    from settings_api_helpers import form

    config, _, _, _ = current_library(tmp_path)
    initial_path = tmp_path / 'workspace'
    initial_path.mkdir()
    with PaperRepository.create(initial_path) as repository:
        initial_workspace = str(repository.workspace_id)
    target = tmp_path / 'new-workspace'
    origin = 'http://127.0.0.1:18767'
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url=origin) as client:
        token = client.get('/api/business/bootstrap').json()['token']
        with client.websocket_connect('ws://127.0.0.1:18767/api/business/ws', headers={'origin': origin}) as socket:
            socket.send_json({'type': 'auth', 'token': token})
            ready = socket.receive_json()
            assert client.get('/api/ui/workspace').json()['workspace_id'] == initial_workspace
            library = client.get('/api/ui/library')
            old_context = library.headers['x-allfold-state-context']
            cover = '/api/ui/library/covers/0006-341X'
            assert client.get(cover + '/detail', headers={'x-allfold-state-context': old_context}).status_code == 200
            baseline = client.get('/api/ui/settings?accepted=true').json()
            result = client.post('/settings/save', data=form(baseline) | {'output_dir': target.name})
            assert result.json()['saved']
            context = ready['context'] + 1
            assert result.headers['x-allfold-state-context'] == f'{ready["stream"]}.{context}'
            event = socket.receive_json()
            while event['context'] < context:
                event = socket.receive_json()
            assert event['type'] == 'resync' and event['reason'] == 'context'
            current = client.get('/api/ui/workspace').json()
            assert current['workspace_id'] is None and not current['initialized']
            stale = {'x-allfold-state-context': old_context}
            assert client.get('/api/ui/library', headers=stale).status_code == 409
            assert client.get(cover + '/detail', headers=stale).status_code == 409
            assert client.post(cover + '/upload', headers=stale, data={'csrf_token': library.json()['csrf_token']}).status_code == 409
            with client.websocket_connect('ws://127.0.0.1:18767/api/business/ws', headers={'origin': origin}) as second:
                second.send_json({'type': 'auth', 'token': token})
                reconnected = second.receive_json()
                assert reconnected['context'] == context
                fresh = client.get('/api/ui/library', headers={'x-allfold-state-context': f'{ready["stream"]}.{context}'})
                assert fresh.json()['library'] == library.json()['library']
            assert not target.exists()
            assert initial_path.is_dir()


def test_delayed_save_receipt_keeps_the_context_that_produced_its_state(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    import allfold.web.app as web_app
    from settings_api_helpers import form

    config, _, _, _ = current_library(tmp_path)
    original = web_app.run_in_threadpool
    receipt_built, release_receipt = Event(), Event()

    async def delay_first_save(func, *args, **kwargs):
        response = await original(func, *args, **kwargs)
        if func.__name__ == 'save_submitted_settings' and not receipt_built.is_set():
            receipt_built.set()
            assert await original(release_receipt.wait, 5)
        return response

    monkeypatch.setattr(web_app, 'run_in_threadpool', delay_first_save)
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        endpoint = '/api/ui/settings?accepted=true'
        before = client.get(endpoint)
        with ThreadPoolExecutor(max_workers=1) as pool:
            old_save = pool.submit(client.post, '/settings/save', data=form(before.json()) | {'name': 'First Save'})
            try:
                assert receipt_built.wait(5)
                current = client.get(endpoint)
                switched = client.post('/settings/save', data=form(current.json()) | {'output_dir': 'new-workspace'})
                assert switched.json()['saved']
            finally:
                release_receipt.set()
            receipt = old_save.result(timeout=5)
        assert receipt.json()['saved'] and receipt.json()['values']['name'] == 'First Save'
        assert receipt.headers['x-allfold-state-context'] == before.headers['x-allfold-state-context']
        assert switched.headers['x-allfold-state-context'] == client.get(endpoint).headers['x-allfold-state-context']
        assert switched.headers['x-allfold-state-context'] != receipt.headers['x-allfold-state-context']


def test_read_only_settings_recovery_leaves_first_user_state_write_to_save(tmp_path):
    from allfold.persistence.user_state import user_state_path
    from settings_api_helpers import form

    config = tmp_path / "monitor.yaml"
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        endpoint = '/api/ui/settings?accepted=true'
        opened = client.get(endpoint).json()
        assert any(issue['source'] == 'monitor_config' for issue in opened['issues'])
        assert not config.exists() and not user_state_path(config).exists()
        patched = form(opened) | {'name': 'Recovered', 'keyword_expression': 'causal',
                                  'from_month': '2026-01', 'to_month': '2026-01'}
        saved = client.post('/settings/save', data=patched).json()
        assert saved['saved'] and saved['values']['library_revision_exists'] == '1'
        assert config.exists() and user_state_path(config).exists()
        assert client.get(endpoint).json()['values']['name'] == 'Recovered'
        assert not (tmp_path / 'workspace').exists()


def test_autosave_allows_unrelated_inputs_but_defers_overlapping_service_edits(tmp_path):
    from allfold.application.browser_services import BrowserServiceSnapshot
    config, _, _, service = current_library(tmp_path, method="manual")
    app = create_app(config, electron_bridge=OfflineBridge())
    with TestClient(app, base_url='http://localhost') as client:
        opened = client.get('/api/ui/settings').json()
        saved_scope = BrowserServiceSnapshot.read(config)
        owner = app.state.browser_task_lock.acquire('login', scopes={saved_scope.service_scope(service.id)})
        saved = client.post('/api/ui/settings/autosave', json=patch_body(opened, name='After edit')).json()
        assert saved['saved'] and saved['values']['name'] == 'After edit'
        services = saved['values']['library']['access_services']
        services[0]['access_url'] = 'https://changed.example/'
        pending = client.post('/api/ui/settings/autosave', json=patch_body(saved, access_services=services)).json()
        assert pending['outcome'] == 'TASK_ACTIVE' and not pending['saved']
        app.state.browser_task_lock.release(owner)
        saved = client.post('/api/ui/settings/autosave', json=patch_body(saved, access_services=services)).json()
        assert saved['saved'] and saved['values']['library']['access_services'][0]['access_url'] == 'https://changed.example/'


def test_autosave_rejects_secrets_workspace_moves_and_service_removal(tmp_path):
    config, _, _, service = current_library(tmp_path)
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        opened = client.get('/api/ui/settings').json()
        for changes in ({'output_dir': 'other'}, {'openalex_key_action': 'clear'}, {'pubmed_key_action': 'clear'}, {'access_services': []}):
            rejected = client.post('/api/ui/settings/autosave', json=patch_body(opened, **changes)).json()
            assert not rejected['saved'] and rejected['outcome'] == 'INVALID_DRAFT'
        actual = client.get('/api/ui/settings').json()
        assert actual['values']['output_dir'] == 'workspace'
        assert actual['values']['library']['access_services'][0]['id'] == service.id


def test_explicit_save_preserves_unrelated_browser_work(tmp_path):
    from settings_api_helpers import form
    config, _, _, _ = current_library(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge())
    with TestClient(app, base_url='http://localhost') as client:
        opened = client.get('/api/ui/settings').json()
        owner = app.state.browser_task_lock.acquire('prepare')
        submitted = form(opened)
        submitted['name'] = 'Unsafe change'
        rejected = client.post('/settings/save', data=submitted).json()
        assert rejected['saved']
        assert client.get('/api/ui/settings').json()['values']['name'] == 'Unsafe change'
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
    config, _, _, _ = current_library(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge())
    with TestClient(app, base_url='http://localhost') as client:
        opened = client.get('/api/ui/settings').json()
        try:
            started = client.post('/api/ui/run', json={'csrf_token': opened['csrf_token']})
            assert started.status_code == 200 and entered.wait(2)
            assert app.state.browser_task_lock.owner is None
            saved = client.post('/api/ui/settings/autosave', json=patch_body(opened, name='Later')).json()
            assert saved['saved']
            assert client.get('/api/ui/settings').json()['values']['name'] == 'Later'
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
    config, _, _, _ = current_library(tmp_path)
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
            opened = client.get('/api/ui/settings').json()

            def save():
                if save_path == 'autosave':
                    return client.post('/api/ui/settings/autosave',
                        json=patch_body(opened, keyword_expression='inference')).json()
                submitted = form(opened)
                submitted['keyword_expression'] = 'inference'
                return client.post('/settings/save', data=submitted).json()

            with ThreadPoolExecutor(max_workers=1) as pool:
                saving = pool.submit(save)
                try:
                    assert preflight.wait(2)
                    started = client.post('/api/ui/run', json={'csrf_token': opened['csrf_token']})
                    assert started.status_code == 200, started.text
                    assert requesting.wait(2)
                    resume_save.set()
                    saved = saving.result(timeout=2)
                    assert saved['saved']
                    assert client.get('/api/ui/settings').json()['values']['keyword_expression'] == 'inference'
                    active = client.get('/api/ui/run').json()
                    assert active['snapshot']['inputs']['keyword_expression'] != 'inference'
                    assert active['next_run']['inputs']['keyword_expression'] == 'inference'
                    assert active['current_result'] is None
                    assert active['latest_result']['availability'] == 'not_found'

                finally:
                    resume_save.set()
                    finish_request.set()
                    app.state.run_coordinator.join()
            actual = client.get('/api/ui/run').json()
            assert actual['current_result']['outcome'] == 'COMPLETED'
            assert actual['latest_result'] == actual['current_result']
            assert origin.requests
            assert client.get('/api/ui/settings').json()['values']['keyword_expression'] == 'inference'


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
    config, _, _, _ = current_library(tmp_path)
    bridge = CredentialsBridge()
    app = create_app(config, electron_bridge=bridge)
    with TestClient(app, base_url='http://localhost') as client:
        opened = client.get('/api/ui/settings').json()
        body = {'csrf_token': opened['csrf_token'], 'operation': 'save', 'username': 'fixture',
                'password': 'synthetic-only', 'expected_revision': 'missing'}
        owner = app.state.browser_task_lock.acquire('covers')
        try:
            saved = client.post('/api/ui/settings/credentials', json=body).json()
            assert {key: saved[key] for key in ('ok', 'configured', 'username', 'revision')} == {
                'ok': True, 'configured': True, 'username': 'fixture', 'revision': 'new'}
            assert ('message' not in saved) is resume_confirmed
            assert bridge.calls[0][0] == 'cas_credentials'
            assert app.state.browser_task_lock.owners == (owner,)
        finally:
            app.state.browser_task_lock.release(owner)
        actual = client.get('/api/ui/settings').json()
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
    config, _, _, service = current_library(tmp_path)
    initial = load_user_state(config)
    manual = AccessService.create('Manual', 'https://publisher.example/', access_method='manual')
    compare_write_user_state(config, replace(initial.state, access_services=(*initial.state.access_services, manual)), initial.revision)
    bridge = Native()
    app = create_app(config, electron_bridge=bridge)
    with TestClient(app, base_url='http://localhost') as client:
        app.state.login.start(config, manual_service_id=manual.id)
        app.state.login.join()
        old = BrowserServiceSnapshot.read(config)
        opened = client.get('/api/ui/settings').json()
        rows = opened['values']['library']['access_services']
        rows[-1]['access_url'] = 'https://replacement.example/'
        with ThreadPoolExecutor(max_workers=1) as pool:
            saving = pool.submit(client.post, '/api/ui/settings/autosave',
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

    config, _, _, service = current_library(tmp_path, method='manual')
    bridge = Native()
    app = create_app(config, electron_bridge=bridge)
    with TestClient(app, base_url='http://localhost') as client:
        settings = client.get('/api/ui/settings').json()
        request = {'csrf_token': settings['csrf_token'], 'service_id': service.id}
        assert client.post('/api/login/start', json=request).status_code == 200
        assert bridge.dispatched.wait(2)
        current = read_user_state(config)
        replacement = service.model_copy(update={'access_url': 'https://replacement.example/'})
        compare_write_user_state(config, replace(current.state, access_services=(replacement,)), current.revision)
        assert client.get('/api/ui/settings').json()['values']['library']['access_services'][0]['access_url'] == replacement.access_url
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

    config, _, _, _ = current_library(tmp_path)
    contents = config.read_text()
    app = create_app(config, electron_bridge=StaleCredentials())
    host = app.state.workspace_tasks
    with TestClient(app, base_url='http://localhost') as client:
        opened = client.get('/api/ui/settings').json()
        captured = host.capture_inputs()
        config.write_text('invalid: [')
        reload = form(opened) | {'reload_step': 'confirm', 'reload_word': 'RELOAD'}
        assert not client.post('/settings/reload', data=reload).json()['saved']
        captured.verify(providers=('openalex',), authentication=True)
        config.write_text(contents)
        write_credential(config, action='replace', key='fixture-new-key', revision='missing')
        response = client.post('/api/ui/settings/credentials', json={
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

    config, _, _, _ = current_library(tmp_path)
    config.write_text(config.read_text() + '\ninstitution:\n  name: Fixture University\n')
    app = create_app(config, electron_bridge=OfflineBridge())
    host = app.state.workspace_tasks
    with TestClient(app, base_url='http://localhost') as client:
        opened = client.get('/api/ui/settings').json()
        original = host.capture_inputs()
        saved = client.post('/api/ui/settings/autosave', json=patch_body(opened, **{field: value})).json()
        assert saved['saved'] and saved['values'][field] == value
        with pytest.raises(InvalidPaperState):
            original.verify(authentication=True)
        original.verify(providers=('openalex',))
        host.capture_inputs().verify(authentication=True)


def test_invalid_access_draft_and_external_workspace_target_do_not_revoke(tmp_path):
    from settings_api_helpers import form

    config, _, _, service = current_library(tmp_path, method='manual')
    app = create_app(config, electron_bridge=OfflineBridge())
    host = app.state.workspace_tasks
    with TestClient(app, base_url='http://localhost') as client:
        opened = client.get('/api/ui/settings').json()
        captured = host.capture_inputs()
        access = [dict(row, access_url='') for row in opened['values']['library']['access_services']]
        invalid = client.post('/api/ui/settings/autosave', json=patch_body(opened, access_services=access))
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

    config, _, _, service = current_library(tmp_path, method='manual')
    app = create_app(config, electron_bridge=OfflineBridge())
    host = app.state.workspace_tasks
    with TestClient(app, base_url='http://localhost') as client:
        opened = client.get('/api/ui/settings').json()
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


def test_config_temp_fsync_failure_preserves_yaml_and_accepted_state(tmp_path, monkeypatch):
    import errno
    import os

    config, *_ = current_library(tmp_path)
    before = config.read_bytes()
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path/'logs')
    def temp_files():
        return tuple(config.parent.glob(f'.{config.name}.*.tmp'))
    failed = []
    real_fsync = os.fsync

    def fail_config_sync(fd):
        descriptor = os.fstat(fd)
        for candidate in temp_files():
            if os.path.samestat(descriptor, candidate.stat()):
                failed.append(candidate)
                raise OSError(errno.ENOSPC, 'config temp fsync')
        return real_fsync(fd)

    with TestClient(app, base_url='http://localhost') as client:
        original = client.get('/api/ui/settings').json()
        with monkeypatch.context() as fault:
            fault.setattr(os, 'fsync', fail_config_sync)
            response = client.post('/api/ui/settings/autosave', json=patch_body(original, name='Unsaved name'))
        assert response.status_code == 200 and len(failed) == 1
        receipt = response.json()
        assert receipt['outcome'] == 'WRITE_FAILED' and receipt['saved'] is False
        assert receipt['save']['monitor_written'] is False
        assert config.read_bytes() == before and not temp_files()
        saved = client.get('/api/ui/settings').json()['values']
        assert saved['monitor_revision_digest'] == original['values']['monitor_revision_digest']
        assert saved['name'] == app.state.workspace_tasks.accepted.config.name == original['values']['name']
