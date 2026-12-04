"""Application lifetime and Paper admission over real isolated Workspace libraries."""
from concurrent.futures import Future
import threading

import pytest

from allfold.application.workspace_tasks import WorkspaceTaskHost
from allfold.models import ExternalIds
from allfold.persistence.paper_models import DirectIdentity, PaperMetadata
from allfold.persistence.paper_repository import InvalidPaperState, PaperRepository, PaperDatabaseMissing
from body_reservation_helpers import end_body, reserve_body
from library_helpers import (
    begin_test_completion, merge_test_completion, research_fixture, seed_paper,
)
from safety_config_helpers import current_library


class ForegroundWork:
    """Controlled external work settles only after its callback returns."""

    def __init__(self, host, run, **scope):
        self.cancel_event = threading.Event()
        self.future = Future()
        # Capture the accepted configuration and exact dependencies at admission.
        self.owner = host.register_foreground(host.capture_inputs(), cancel=self.cancel_event.set,
            request_cancel=self.cancel_event.set, wait=lambda: self.future.result(5), **scope)
        threading.Thread(target=self._run, args=(run,), daemon=True).start()

    def _run(self, run):
        try:
            run(self)
        except BaseException as error:
            self.owner.release()
            self.future.set_exception(error)
        else:
            self.owner.release()
            self.future.set_result('cancelled' if self.cancel_event.is_set() else 'completed')


def library(tmp_path):
    config, _, _, _ = current_library(tmp_path)
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        paper = seed_paper(repository,
            direct_ids=ExternalIds(doi='10.5555/host'), metadata=PaperMetadata(title='Host Paper'))
    return config, workspace, paper


def test_host_binds_existing_lifetime_once_and_interrupts_old_completion(tmp_path):
    config, _, _, _ = current_library(tmp_path)
    host = WorkspaceTaskHost(config)
    try:
        assert host.initialize() is None and host.peek() is None
        workspace = tmp_path / 'workspace'
        assert not workspace.exists()
        workspace.mkdir()
        with PaperRepository.create(workspace) as repository:
            saved = seed_paper(repository, direct_ids=ExternalIds(doi='10.5555/interrupted'),
                               metadata=PaperMetadata(title='Interrupted'))
            started = begin_test_completion(repository, saved)
        with pytest.raises(PaperDatabaseMissing):
            host.current()
        with PaperRepository.open(workspace) as repository:
            assert repository.get(saved.id).completion == started.completion
        host.shutdown()
        host.join()
        host = WorkspaceTaskHost(config)
        first = host.current()
        assert first is host.current()
        with PaperRepository.open(workspace) as repository:
            paper = repository.get(saved.id)
            assert paper.completion.status == 'interrupted' and paper.completion.reason == 'application_restart'
    finally:
        host.shutdown()
        host.join()


def test_registry_and_research_mutations_publish_distinct_committed_hints(tmp_path):
    from allfold.application.paper_fields import edit_paper_fields, field_revision

    config, workspace, paper = library(tmp_path)
    changes = []
    host = WorkspaceTaskHost(config, publish_paper_changes=lambda domain, ids: changes.append((domain, tuple(ids))))
    hint = ('paper', (str(paper.id),))
    try:
        registry = host.initialize()
        reservation = reserve_body(registry, paper.id)
        # The Download attempt commits before the runtime announces occupancy.
        assert changes == [hint, hint]
        with PaperRepository.open(workspace) as repository:
            revision = repository.revision
        registry.release(reservation)
        assert changes == [hint] * 3
        with PaperRepository.open(workspace) as repository:
            assert repository.revision == revision
        end_body(reservation)
        changes.clear()
        with registry.paper_gate():
            edited = edit_paper_fields(workspace, paper.repository_id, paper.id, field_revision(paper),
                                       abstract='Saved manually', workspace_registry=registry)
        assert edited.metadata.abstract == 'Saved manually'
        assert changes == [hint]
        with host.research_repository(expected_repository_id=paper.repository_id) as repository:
            topic = research_fixture(repository)
            exclusion = repository.exclude(topic.id, direct_ids=ExternalIds(doi='10.5555/host'))
            assert repository.get(paper.id) == edited
            repository.remove_exclusion(topic.id, exclusion.id)
        assert changes == [hint, ('research-workspace', (str(topic.id),)), ('research-workspace', (str(topic.id),))]
        with host.research_repository(expected_repository_id=paper.repository_id) as repository:
            repository.admit_paper(topic.id, direct_ids=ExternalIds(doi='10.5555/host'), metadata=edited.metadata)
            repository.exclude(topic.id, direct_ids=ExternalIds(pmid='999'))
        membership_hint = ('research-workspace', (str(topic.id),))

        with registry._repository() as repository:
            started = begin_test_completion(repository, edited)
            changes.clear()
            merge_test_completion(repository, started, identities=(DirectIdentity('pmid', '999'),))
            assert set(changes) == {hint, membership_hint}
            repository.finish_completion(paper.id, started.completion.task_id, status='completed')
        with host.research_repository(read_only=True) as repository:
            assert repository.workspace_snapshot(topic.id)[2] == ()
        assert not registry.busy(paper.id)
    finally:
        host.shutdown(); host.join()


def test_retired_registry_and_replaced_database_cannot_emit_current_paper_hints(tmp_path):
    config, workspace, paper = library(tmp_path)
    changes = []
    host = WorkspaceTaskHost(config, publish_paper_changes=lambda domain, ids: changes.extend(ids))
    try:
        old = host.initialize()
        change = host.begin_change(whole=True)
        host.drain_change(change)
        host.finish_change(change)
        current = host.current()
        assert current is not old
        old.paper_changed(paper.id)
        assert not changes
        (workspace / 'papers.sqlite').rename(workspace / 'retired.sqlite')
        with PaperRepository.create(workspace):
            pass
        current.paper_changed(paper.id)
        assert not changes
    finally:
        host.shutdown(); host.join()



def test_actual_application_drain_waits_client_and_native_terminal_before_factory_close(tmp_path):
    import asyncio
    import httpx
    from allfold.web.app import create_app
    from allfold.web.electron_server import drain_application
    from electron_test_helpers import PendingBridge
    config, workspace, paper = library(tmp_path)
    cleanup, release, factory_closed = threading.Event(), threading.Event(), threading.Event()
    async def scenario():
        bridge = PendingBridge()
        app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path / 'logs')
        host = app.state.workspace_tasks
        actual_close = host.factory.close
        def close():
            factory_closed.set()
            actual_close()
        host.factory.close = close
        registry = host.current()
        def branch(context):
            with host.research_repository() as repository:
                repository.edit_metadata(paper.token, {'abstract': 'Committed before shutdown'})
            bridge.execute('controlled_fixture', {}).result()
            cleanup.set()
            assert release.wait(4)
        task = ForegroundWork(host, branch, providers=('crossref',), browser=True)
        draining = None
        try:
            assert await asyncio.to_thread(bridge.dispatched.wait, 2)
            draining = asyncio.create_task(drain_application(app))
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://localhost') as client:
                assert (await client.get('/api/electron/health')).status_code == 200
                assert not factory_closed.is_set() and not draining.done()
                with pytest.raises(InvalidPaperState):
                    end_body(reserve_body(registry, paper.id))
                bridge.future.set_result({'done': True})
                assert await asyncio.to_thread(cleanup.wait, 2)
                assert not draining.done() and not factory_closed.is_set()
                release.set()
                await asyncio.wait_for(draining, 3)
                await drain_application(app)
            assert factory_closed.is_set()
            assert task.future.result() == 'cancelled'
            with PaperRepository.open(workspace) as repository:
                assert repository.get(paper.id).metadata.abstract == 'Committed before shutdown'
        finally:
            release.set()
            if bridge.future is not None and not bridge.future.done():
                bridge.future.set_result({})
            if draining is not None:
                await draining
            else:
                await drain_application(app)
    asyncio.run(scenario())


def test_settings_ordinary_inputs_preserve_work_and_service_change_drains_only_affected(tmp_path):
    from concurrent.futures import Future, ThreadPoolExecutor
    from dataclasses import replace
    from fastapi.testclient import TestClient
    from allfold.config import AccessService
    from allfold.persistence.user_state import compare_write_user_state, load_user_state
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from test_settings_autosave import patch_body
    config, workspace, paper = library(tmp_path)
    state = load_user_state(config)
    first = state.state.access_services[0].model_copy(update={'access_method': 'manual'})
    other = AccessService.create('Other', 'https://other.example/', access_method='manual')
    compare_write_user_state(config, replace(state.state, access_services=(first, other)), state.revision)
    class Native(OfflineBridge):
        connected = True
        def execute(self, action, data, *args, **kwargs):
            done = Future()
            if action == 'invalidate_access':
                done.set_result({'closed': 1})
            else:
                done.set_result({'outcome': 'Opened', 'target_page_id': 17 if data.get('service_id') == first.id else 18})
            return done
    app = create_app(config, electron_bridge=Native(), diagnostics_root=tmp_path / 'logs')
    release, finish_other = threading.Event(), threading.Event()
    with TestClient(app, base_url='http://localhost') as client:
        for service in (first, other):
            app.state.login.start(config, manual_service_id=service.id)
            app.state.login.join()
        registry = app.state.workspace_tasks.current()
        def affected(context):
            context.cancel_event.wait(5)
            assert release.wait(5)
        def unrelated(context):
            assert finish_other.wait(5)
        host = app.state.workspace_tasks
        task = ForegroundWork(host, affected, service_ids=(first.id,))
        other_task = ForegroundWork(host, unrelated, service_ids=(other.id,))
        try:
            opened = client.get('/api/ui/settings').json()
            ordinary = client.post('/api/ui/settings/autosave', json=patch_body(opened,
                crossref_mailto='test-contact@example.org')).json()
            assert ordinary['saved'] and not task.cancel_event.is_set() and not other_task.cancel_event.is_set(), {key: ordinary.get(key) for key in ('outcome', 'message', 'issues')}
            rows = ordinary['values']['library']['access_services']
            rows[0]['access_url'] = 'https://replacement.example/'
            with ThreadPoolExecutor(max_workers=1) as pool:
                saving = pool.submit(client.post, '/api/ui/settings/autosave',
                    json=patch_body(ordinary, access_services=rows))
                assert task.cancel_event.wait(2)
                assert not saving.done() and not other_task.cancel_event.is_set()
                assert app.state.settings_write_lock.acquire(timeout=1)
                app.state.settings_write_lock.release()
                with pytest.raises(InvalidPaperState):
                    ForegroundWork(host, lambda _: pytest.fail('Maintenance renewed authority'), service_ids=(first.id,))
                release.set()
                assert saving.result(timeout=3).json()['saved']
            assert task.future.result(timeout=2) == 'cancelled'
            assert not other_task.future.done() and not other_task.cancel_event.is_set()
        finally:
            release.set(); finish_other.set()


@pytest.mark.parametrize('late_revision', [False, True])
def test_repository_path_change_drains_old_connections_before_save_and_rebinds_actual_path(tmp_path, late_revision):
    from concurrent.futures import ThreadPoolExecutor
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from allfold.config import load_config
    from electron_test_helpers import OfflineBridge
    from settings_api_helpers import form
    config, workspace, paper = library(tmp_path)
    other = tmp_path / 'other'
    other.mkdir()
    with PaperRepository.create(other) as repository:
        target_id = repository.repository_id
    entered, cleanup, release = threading.Event(), threading.Event(), threading.Event()
    def branch(context):
        entered.set()
        context.cancel_event.wait(5)
        cleanup.set()
        assert release.wait(5)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    with TestClient(app, base_url='http://localhost') as client:
        registry = app.state.workspace_tasks.current()
        task = ForegroundWork(app.state.workspace_tasks, branch)
        assert entered.wait(2)
        opened = client.get('/api/ui/settings').json()
        submitted = form(opened)
        submitted['output_dir'] = 'other'
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                saving = pool.submit(client.post, '/settings/save', data=submitted)
                assert cleanup.wait(2)
                assert registry.stopped and not saving.done()
                assert load_config(config).output_dir == workspace
                assert app.state.settings_write_lock.acquire(timeout=1)
                app.state.settings_write_lock.release()
                denied = client.post('/api/research/workspaces',
                    headers={'X-Allfold-State-Context': app.state.business_changes.context_stamp}, json={
                    'csrf_token': app.state.csrf_token, 'repository_id': str(paper.repository_id), 'name': 'Blocked'})
                assert denied.status_code == 409, denied.text
                if late_revision:
                    config.write_text(config.read_text() + '\n# external edit in the drain window\n')
                release.set()
                saved = saving.result(timeout=3)
                assert saved.json()['saved'] is not late_revision, saved.text
                if late_revision:
                    assert saved.json()['save']['outcome'] == 'REVISION_CONFLICT'
            current = app.state.workspace_tasks.current()
            assert current is not registry
            assert current.repository_id == (paper.repository_id if late_revision else target_id)
            assert registry.stopped and task.future.result() == 'cancelled'
            with PaperRepository.open(workspace) as repository:
                assert repository.get(paper.id).metadata.title == 'Host Paper'
        finally:
            release.set()


def test_invalid_stale_and_unapproved_settings_do_not_revoke_registry_work(tmp_path):
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from settings_api_helpers import form
    from test_settings_autosave import patch_body
    config, workspace, paper = library(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    with TestClient(app, base_url='http://localhost') as client:
        registry = app.state.workspace_tasks.current()
        task = ForegroundWork(app.state.workspace_tasks, lambda context: context.cancel_event.wait(5))
        opened = client.get('/api/ui/settings').json()
        invalid = form(opened); invalid.update(output_dir='other', keyword_expression='a b')
        assert not client.post('/settings/save', data=invalid).json()['saved']
        assert not task.cancel_event.is_set() and not registry.stopped
        stale_key = form(opened)
        stale_key.update(pubmed_key_action='clear', pubmed_key_revision='stale-credential-revision')
        assert not client.post('/settings/save', data=stale_key).json()['saved']
        assert not task.cancel_event.is_set() and not registry.stopped
        saved = client.post('/api/ui/settings/autosave', json=patch_body(opened, name='Changed')).json()
        stale = form(opened); stale['output_dir'] = 'other'
        assert not client.post('/settings/save', data=stale).json()['saved']
        assert not task.cancel_event.is_set() and not registry.stopped
        removal = form(saved)
        for key in ('service_id', 'service_name', 'service_access_url', 'service_access_method'):
            removal.pop(key)
        removal['journal_access_service_id'] = ['']
        preview = client.post('/settings/save', data=removal).json()
        assert not preview['saved'] and preview['deletion_plan']['services']
        assert not task.cancel_event.is_set() and not registry.stopped


def test_carsi_credentials_do_not_stop_unrelated_api_work(tmp_path):
    from concurrent.futures import Future
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    config, workspace, paper = library(tmp_path)
    entered, finish = threading.Event(), threading.Event()
    class Native(OfflineBridge):
        connected = True
        def execute(self, action, data, *args, **kwargs):
            assert action in {'cas_credentials', 'pause_authentication', 'resume_authentication'}
            done = Future(); done.set_result({'ok': True})
            return done
    app = create_app(config, electron_bridge=Native(), diagnostics_root=tmp_path / 'logs')
    with TestClient(app, base_url='http://localhost') as client:
        def branch(context):
            entered.set()
            assert finish.wait(5)
        registry = app.state.workspace_tasks.current()
        task = ForegroundWork(app.state.workspace_tasks, branch, providers=('crossref',))
        assert entered.wait(2)
        try:
            result = client.post('/api/ui/settings/credentials', json={
                'csrf_token': app.state.csrf_token, 'operation': 'save',
                'username': 'fixture', 'password': 'synthetic', 'expected_revision': 'missing'})
            assert result.status_code == 200 and result.json() == {'ok': True}, result.text
            assert not task.cancel_event.is_set() and not task.future.done()
        finally:
            finish.set()


def test_logs_reset_refuses_active_api_work_and_native_wait_releases_configuration_locks(tmp_path):
    from concurrent.futures import Future, ThreadPoolExecutor
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    config, workspace, paper = library(tmp_path)
    class Native(OfflineBridge):
        connected = True
        def __init__(self):
            self.resetting = threading.Event()
            self.result = Future()
        def execute(self, action, data, *args, **kwargs):
            assert action == 'diagnostics_reset'
            if data['operation'] == 'preview':
                done = Future(); done.set_result({'scope_id': data['scope_id'], 'available': True, 'token': 'native'})
                return done
            self.scope_id = data['scope_id']
            self.resetting.set()
            return self.result
    native = Native()
    app = create_app(config, electron_bridge=native, diagnostics_root=tmp_path / 'logs')
    with TestClient(app, base_url='http://localhost') as client:
        registry = app.state.workspace_tasks.current()
        finish = threading.Event()
        task = ForegroundWork(app.state.workspace_tasks, lambda _: finish.wait(5), providers=('crossref',))
        preview = client.get('/api/ui/settings/reset-preview?scope=logs').json()
        result = client.post('/settings/logs-reset', data={
            'csrf_token': app.state.csrf_token, 'reset_token': preview['reset_token']})
        assert result.status_code == 409 and not native.resetting.is_set()
        finish.set()
        assert task.future.result(timeout=2) == 'completed'
        preview = client.get('/api/ui/settings/reset-preview?scope=logs').json()
        with ThreadPoolExecutor(max_workers=1) as pool:
            resetting = pool.submit(client.post, '/settings/logs-reset', data={
                'csrf_token': app.state.csrf_token, 'reset_token': preview['reset_token']})
            try:
                assert native.resetting.wait(2)
                for lock in (app.state.settings_write_lock, app.state.reset_lock):
                    assert lock.acquire(blocking=False)
                    lock.release()
            finally:
                native.result.set_result({'scope_id': native.scope_id, 'success': True})
            assert resetting.result(timeout=3).status_code == 200
        with PaperRepository.open(workspace) as repository:
            assert repository.get(paper.id).metadata.title == 'Host Paper'


def test_partial_output_save_rebinds_fresh_lifetime_to_actual_old_path(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import allfold.application.settings as settings
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from settings_api_helpers import form
    config, workspace, paper = library(tmp_path)
    actual_write = settings.compare_write_user_state
    def concurrent_monitor(config_path, state, revision):
        saved = actual_write(config_path, state, revision)
        config.write_bytes(config.read_bytes() + b'# external revision after UserState write\n')
        return saved
    monkeypatch.setattr(settings, 'compare_write_user_state', concurrent_monitor)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    with TestClient(app, base_url='http://localhost') as client:
        original = app.state.workspace_tasks.current()
        running = ForegroundWork(app.state.workspace_tasks, lambda context: context.cancel_event.wait(5))
        opened = client.get('/api/ui/settings').json()
        submitted = form(opened)
        submitted['output_dir'] = 'requested-but-not-saved'
        from allfold.config import AccessService
        service = AccessService.create('Fixture portal', 'https://example.org/', access_method='manual')
        for field, value in (('service_id', service.id), ('service_name', service.name),
                             ('service_access_url', service.access_url), ('service_access_method', service.access_method)):
            submitted[field].append(value)
        result = client.post('/settings/save', data=submitted).json()
        assert result['save']['outcome'] == 'PARTIAL_SAVE' and not result['saved']
        assert result['values']['output_dir'] == 'requested-but-not-saved'
        current = app.state.workspace_tasks.current()
        assert current is not original and current.workspace == workspace
        assert current.repository_id == original.repository_id and current.lifecycle_id != original.lifecycle_id
        assert original.stopped and running.future.result() == 'cancelled'


def test_provider_key_change_drains_only_declared_provider_attempts(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from settings_api_helpers import form
    config, workspace, paper = library(tmp_path)
    pubmed_started, crossref_started = threading.Event(), threading.Event()
    release, finish_other = threading.Event(), threading.Event()
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    with TestClient(app, base_url='http://localhost') as client:
        registry = app.state.workspace_tasks.current()
        def pubmed(context):
            pubmed_started.set()
            context.cancel_event.wait(5)
            assert release.wait(5)
        def crossref(context):
            crossref_started.set()
            assert finish_other.wait(5)
        host = app.state.workspace_tasks
        affected = ForegroundWork(host, pubmed, providers=('pubmed',))
        other = ForegroundWork(host, crossref, providers=('crossref',))
        assert pubmed_started.wait(2) and crossref_started.wait(2)
        opened = client.get('/api/ui/settings').json()
        submitted = form(opened)
        submitted['pubmed_key_action'] = 'clear'
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                saving = pool.submit(client.post, '/settings/save', data=submitted)
                assert affected.cancel_event.wait(2)
                assert not saving.done() and not other.cancel_event.is_set()
                release.set()
                saved = saving.result(timeout=3)
                assert saved.json()['saved'], saved.text
            assert affected.future.result(timeout=2) == 'cancelled'
            assert not other.cancel_event.is_set() and not other.future.done()
        finally:
            release.set(); finish_other.set()



def test_workspace_get_does_not_initialize_or_interrupt_a_late_appearing_library(tmp_path):
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    config, _, _, _ = current_library(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        paper = seed_paper(repository, direct_ids=ExternalIds(doi='10.5555/late-library'),
                           metadata=PaperMetadata(title='Late library'))
        before = begin_test_completion(repository, paper)
    with TestClient(app, base_url='http://localhost') as client:
        for _ in range(2):
            assert client.get('/api/ui/workspace').json()['papers'] == []
            assert app.state.workspace_tasks.peek() is None
        with pytest.raises(PaperDatabaseMissing):
            app.state.workspace_tasks.current()
        with PaperRepository.open(workspace) as repository:
            assert repository.get(paper.id) == before


def test_library_changes_invalidate_access_by_issn_without_changing_repository_structure(tmp_path):
    from dataclasses import replace
    from allfold.persistence.user_state import compare_write_user_state, load_user_state

    config, _, _, _ = current_library(tmp_path)
    changes = []
    host = WorkspaceTaskHost(config, publish_change=lambda domain, resource=None: changes.append((domain, resource)))
    try:
        host.initialize()
        changes.clear()
        saved = load_user_state(config)
        journal = saved.state.journals[0]
        renamed = journal.model_copy(update={"name":"Another label"})
        saved = compare_write_user_state(config, replace(saved.state, journals=(renamed,)), saved.revision)
        host.publish_configuration(host.read_configuration())
        assert ("library", None) in changes
        assert ("paper-availability", None) not in changes
        assert all(domain != "workspace-structure" for domain, _ in changes)

        changes.clear()
        aliased = renamed.model_copy(update={"eissn":"0090-5364"})
        compare_write_user_state(config, replace(saved.state, journals=(aliased,)), saved.revision)
        host.publish_configuration(host.read_configuration())
        assert ("paper-availability", None) in changes
        assert all(domain != "workspace-structure" for domain, _ in changes)
    finally:
        host.shutdown()
        host.join()


def test_state_reads_keep_the_accepted_workspace_until_an_explicit_boundary(tmp_path, monkeypatch):
    from library_application_helpers import create_paper
    from electron_test_helpers import OfflineBridge
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app

    config, workspace, paper = create_paper(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    host = app.state.workspace_tasks
    accepted = host.accepted
    other = tmp_path / 'different'
    other.mkdir()
    with PaperRepository.create(other) as repository:
        seed_paper(repository, direct_ids=ExternalIds(pmid='42'),
            metadata=PaperMetadata(title='Different Workspace'))
        other_id = repository.repository_id
    before = PaperRepository.open(workspace, read_only=True)
    with before:
        original = before.snapshot()

    def unexpected(*args, **kwargs):
        pytest.fail('A state read called the execution admission path')

    monkeypatch.setattr(host, 'capture_inputs', unexpected)
    monkeypatch.setattr(host, 'current', unexpected)
    monkeypatch.setattr(host, 'read_configuration', unexpected)
    contents = config.read_text().replace('output_dir: workspace', 'output_dir: different')
    config.write_text(contents.replace('keyword_expression: causal', 'keyword_expression: inference'))
    with TestClient(app, base_url='http://localhost') as client:
        view = client.get('/api/ui/workspace').json()
        assert view['repository_id'] == str(paper.repository_id) != str(other_id)
        assert client.get('/api/login/state').status_code == 200
        assert client.get('/api/ui/library/covers/search').status_code == 200
        assert client.get('/api/research/workspaces').json()['repository_id'] == view['repository_id']
        assert host.accepted is accepted
        with PaperRepository.open(workspace, read_only=True) as repository:
            assert repository.snapshot() == original
