"""Local body actions through the real HTTP/host/repository boundary."""
from concurrent.futures import Future, ThreadPoolExecutor
import os
import threading
from uuid import uuid4

import pytest

from fastapi.testclient import TestClient

from allfold.persistence.paper_repository import PaperRepository
from allfold.web.app import create_app
from library_application_helpers import create_paper, read_paper
from library_helpers import research_fixture, seed_body


class LocalBridge:
    connected = True
    closing = False

    def __init__(self):
        self.calls = []
        self.outcome = 'opened'

    def execute(self, action, data, progress=None, *, verify_recovery=None):
        assert action == 'local_paper_body', 'Local reading must not acquire Session or Prepare'
        self.calls.append((action, data))
        verify_recovery()
        result = Future()
        result.set_result(dict(outcome=self.outcome))
        return result

    def finish_disconnected(self):
        pass


def saved_body(tmp_path):
    config, workspace, paper = create_paper(tmp_path)
    path = workspace / 'Documents' / 'nested' / 'retained.pdf'
    path.parent.mkdir(parents=True)
    path.write_bytes(b'normal transfer bytes')
    with PaperRepository.open(workspace) as repository:
        paper = seed_body(repository, paper.token, 'Documents/nested/retained.pdf')
    return config, workspace, paper, workspace / paper.body.relative_path


def request_for(client, paper):
    snapshot = client.get('/api/ui/workspace').json()
    projected = next(item for item in snapshot['papers'] if item['id'] == str(paper.id))
    return dict(csrf_token=snapshot['csrf_token'], repository_id=snapshot['repository_id'],
                body_generation=projected['body_generation'])


def test_excluded_shared_original_can_open_and_locate_without_network_or_prepare(tmp_path):
    config, workspace, paper, path = saved_body(tmp_path)
    from allfold.models import ExternalIds
    with PaperRepository.open(workspace) as repository:
        repository.exclude(research_fixture(repository).id, direct_ids=ExternalIds(doi=paper.primary_identity.value))
    bridge = LocalBridge()
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path/'logs')
    with TestClient(app, base_url='http://localhost') as client:
        request = request_for(client, paper)
        opened = client.post(f'/api/papers/{paper.id}/body/open', json=request)
        assert opened.status_code == 200, opened.text
        assert opened.json()['outcome'] == 'opened'
        bridge.outcome = 'locate_requested'
        located = client.post(f'/api/papers/{paper.id}/body/locate', json=request)
        assert located.status_code == 200, located.text
        assert located.json()['outcome'] == 'locate_requested'
        assert [data['action'] for _, data in bridge.calls] == ['open', 'locate']
        assert all(data['body']['relative_path'] == paper.body.relative_path for _, data in bridge.calls)
        assert path.read_bytes() == b'normal transfer bytes'
        assert read_paper(workspace, paper.id) == paper
        assert str(workspace) not in located.text and 'retained.pdf' not in located.text
        assert not app.state.workspace_tasks.active


@pytest.mark.parametrize('action,outcome', [('open', 'opened'), ('locate', 'locate_requested')])
def test_successful_shell_result_survives_projection_storage_failure(tmp_path, monkeypatch, action, outcome):
    from allfold.persistence.paper_repository import PaperStorageError
    config, workspace, paper, path = saved_body(tmp_path)
    bridge = LocalBridge()
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path/'logs')
    with TestClient(app, base_url='http://localhost') as client:
        request = request_for(client, paper)
        execute = bridge.execute
        with monkeypatch.context() as patch:
            def native(*args, **kwargs):
                bridge.outcome = outcome
                result = execute(*args, **kwargs)
                def unavailable(*args, **kwargs):
                    raise PaperStorageError('private storage failure')
                patch.setattr(PaperRepository, 'snapshot', unavailable)
                return result
            patch.setattr(bridge, 'execute', native)
            response = client.post(f'/api/papers/{paper.id}/body/{action}', json=request)
        assert response.status_code == 200 and response.json()['outcome'] == outcome
        assert response.json()['refresh_error'] and 'revision' not in response.json()
        assert 'private storage failure' not in response.text
        assert len(bridge.calls) == 1 and not app.state.workspace_tasks.active
        assert read_paper(workspace, paper.id) == paper and path.exists()


def test_successful_local_action_survives_closed_descriptor_cleanup_fault(tmp_path, monkeypatch):
    from allfold.persistence.local_body_files import CurrentBodyFile
    config, workspace, paper, path = saved_body(tmp_path)
    bridge = LocalBridge()
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path/'logs')
    close = CurrentBodyFile.__exit__
    def closed(file, *args):
        close(file, *args)
        raise OSError('controlled auxiliary close failure')
    with TestClient(app, base_url='http://localhost') as client:
        request = request_for(client, paper)
        with monkeypatch.context() as patch:
            patch.setattr(CurrentBodyFile, '__exit__', closed)
            response = client.post(f'/api/papers/{paper.id}/body/open', json=request)
        assert response.status_code == 200 and response.json()['outcome'] == 'opened'
        assert response.json()['warning'] and not app.state.workspace_tasks.active
        assert read_paper(workspace, paper.id) == paper and path.exists()


def test_successful_open_with_unconfirmed_native_close_preserves_occupancy(tmp_path):
    from concurrent.futures import Future

    class OpenedBridge(LocalBridge):
        def execute(self, *args, verify_recovery=None, **kwargs):
            verify_recovery()
            result = Future()
            result.set_result(dict(outcome='opened', resource_closed=False))
            return result

    config, workspace, paper, path = saved_body(tmp_path)
    app = create_app(config, electron_bridge=OpenedBridge(), diagnostics_root=tmp_path / 'logs')
    client = TestClient(app, base_url='http://localhost')
    client.__enter__()
    try:
        request = request_for(client, paper)
        opened = client.post(f'/api/papers/{paper.id}/body/open', json=request)
        assert opened.status_code == 200 and opened.json()['outcome'] == 'opened'
        assert opened.json()['warning']
        assert opened.json()['paper']['occupancy']['local'] == 'cleaning_up'
        assert client.post(f'/api/papers/{paper.id}/body/delete', json=request).status_code in {404, 422}
        assert read_paper(workspace, paper.id) == paper and path.exists()
    finally:
        with pytest.raises(RuntimeError, match='resources or state could not be settled'):
            client.__exit__(None, None, None)


@pytest.mark.parametrize('action', ['open', 'locate'])
def test_confirmed_missing_retains_acquisition_and_original_material_identity(tmp_path, action):
    config, workspace, paper, path = saved_body(tmp_path)
    path.unlink()
    bridge = LocalBridge()
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path/'logs')
    with TestClient(app, base_url='http://localhost') as client:
        request = request_for(client, paper)
        endpoint = f'/api/papers/{paper.id}'
        missing = client.post(f'{endpoint}/body/{action}', json=request)
        assert missing.status_code == 200, missing.text
        assert missing.json()['outcome'] == 'missing'
        current = missing.json()['paper']
        assert current['body_generation'] is None
        assert current['abstract_revision']
        assert client.post(f'{endpoint}/body/{action}', json=request).status_code == 409
        request.pop('body_generation')
        initial = client.post(f'{endpoint}/materials/acquire',
            json=request | {'material': {'kind': 'body', 'operation': 'download'}})
        assert initial.status_code == 409 and 'explicit repair' in initial.json()['message']
        saved = read_paper(workspace, paper.id)
        assert saved.body is None and saved.metadata == paper.metadata
        assert saved.body_acquired and not saved.material.available
        assert saved.material.material_id == paper.material.material_id
        assert saved.identities == paper.identities and saved.body_generation == paper.body_generation + 1
        assert bridge.calls == []


@pytest.mark.parametrize('unsafe', ['symlink', 'directory', 'permission'])
def test_unsafe_or_inaccessible_body_preserves_association(tmp_path, monkeypatch, unsafe):
    config, workspace, paper, path = saved_body(tmp_path)
    if unsafe == 'symlink':
        path.unlink(); path.symlink_to(workspace/'papers.sqlite')
    elif unsafe == 'directory':
        path.unlink(); path.mkdir()
    else:
        original_open = os.open
        def denied(name, *args, **kwargs):
            if name == path.name:
                raise PermissionError('private filesystem error')
            return original_open(name, *args, **kwargs)
        monkeypatch.setattr(os, 'open', denied)
    bridge = LocalBridge()
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path/'logs')
    with TestClient(app, base_url='http://localhost') as client:
        failed = client.post(f'/api/papers/{paper.id}/body/open', json=request_for(client, paper))
        assert failed.status_code == 409, failed.text
        assert read_paper(workspace, paper.id) == paper and bridge.calls == []
        assert 'private filesystem error' not in failed.text and str(path) not in failed.text
        request = request_for(client, paper)
        request.pop('body_generation')
        acquisition = client.post(f'/api/papers/{paper.id}/materials/acquire',
            json=request | {'material': {'kind': 'body', 'operation': 'download'}})
        assert acquisition.status_code == 409 and bridge.calls == []
        assert 'private filesystem error' not in acquisition.text and str(path) not in acquisition.text


def test_local_requests_reject_forged_capabilities_and_stale_generation(tmp_path):
    config, workspace, paper, path = saved_body(tmp_path)
    bridge = LocalBridge()
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path/'logs')
    with TestClient(app, base_url='http://localhost') as client:
        request = request_for(client, paper)
        endpoint = f'/api/papers/{paper.id}/body/open'
        assert client.post(endpoint, json={**request, 'csrf_token':'wrong'}).status_code == 403
        for name, value in [('path', str(path)), ('url', 'file://'+str(path)), ('headers', {'Cookie':'private'})]:
            assert client.post(endpoint, json={**request, name:value}).status_code == 422
        assert client.post(endpoint, json={**request, 'repository_id':str(uuid4())}).status_code == 409
        assert client.post(endpoint, json={**request, 'body_generation':paper.body_generation-1}).status_code == 409
        assert client.post(f'/api/papers/{uuid4()}/body/open', json=request).status_code == 409
        assert bridge.calls == []


class PendingLocalBridge(LocalBridge):
    def __init__(self):
        super().__init__()
        self.started, self.future = threading.Event(), Future()
        self.cancelled = threading.Event()

    def execute(self, action, data, progress=None, *, verify_recovery=None):
        assert action == 'local_paper_body'
        self.calls.append((action, data))
        self.guard = verify_recovery
        self.started.set()
        return self.future

    def cancel_task(self, workflow_id, task_id):
        assert workflow_id == 'local-body' and task_id == self.calls[-1][1]['task_id']
        self.cancelled.set()


@pytest.mark.parametrize('terminal', ['cancelled-future', 'unclosed'])
def test_unconfirmed_local_terminal_retains_the_original_occupancy(tmp_path, terminal):
    from concurrent.futures import CancelledError
    config, workspace, paper, _ = saved_body(tmp_path)
    bridge = PendingLocalBridge()
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path/'logs')
    client = TestClient(app, base_url='http://localhost')
    client.__enter__()
    try:
        registry = app.state.workspace_tasks.current()
        with ThreadPoolExecutor() as threads:
            pending = threads.submit(client.post, f'/api/papers/{paper.id}/body/open', json=request_for(client, paper))
            assert bridge.started.wait(2)
            if terminal == 'cancelled-future':
                bridge.future.cancel()
                with pytest.raises(CancelledError): pending.result(3)
            else:
                bridge.future.set_result(dict(outcome='local_failure', resource_closed=False))
                assert pending.result(3).status_code == 409
            assert read_paper(workspace, paper.id) == paper
            assert app.state.workspace_tasks.active and registry.busy(paper.id)
    finally:
        # Assert shutdown separately so its expected error cannot hide a failed
        # occupancy assertion above.
        with pytest.raises(RuntimeError, match='resources or state could not be settled'):
            client.__exit__(None, None, None)


def test_old_missing_native_result_cannot_clear_a_new_body(tmp_path):
    config, workspace, paper, path = saved_body(tmp_path)
    bridge = PendingLocalBridge()
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path/'logs')
    with TestClient(app, base_url='http://localhost') as client, ThreadPoolExecutor() as threads:
        request = request_for(client, paper)
        pending = threads.submit(client.post, f'/api/papers/{paper.id}/body/open', json=request)
        assert bridge.started.wait(2)
        path.unlink()
        path.write_bytes(b'new current body')
        with PaperRepository.open(workspace) as repository:
            missing = repository.mark_body_missing(paper.token, paper.body)
            replacement = seed_body(repository, missing.token, paper.body.relative_path)
        bridge.future.set_result(dict(outcome='missing', resource_closed=True))
        assert pending.result(3).status_code == 409
        assert replacement.material.material_id == paper.material.material_id
        assert read_paper(workspace, paper.id) == replacement and not path.exists()
        assert (workspace / replacement.body.relative_path).read_bytes() == b'new current body'


def test_local_native_terminal_is_host_visible_and_drain_waits_outside_settings_lock(tmp_path):
    config, workspace, paper, path = saved_body(tmp_path)
    bridge = PendingLocalBridge()
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path/'logs')
    with TestClient(app, base_url='http://localhost') as client, ThreadPoolExecutor() as threads:
        pending = threads.submit(client.post, f'/api/papers/{paper.id}/body/open', json=request_for(client, paper))
        assert bridge.started.wait(2)
        host = app.state.workspace_tasks
        assert host.active and host.peek().busy(paper.id, paper.repository_id)
        # A separate HTTP thread can acquire both locks while shell awaits.
        def locks_available():
            with app.state.settings_write_lock, app.state.reset_lock:
                return True
        assert threads.submit(locks_available).result(2)
        change = host.begin_change(whole=True)
        draining = threads.submit(host.drain_change, change)
        try:
            assert bridge.cancelled.wait(2)
            assert not draining.done() and not bridge.future.done() and host.active
        finally:
            bridge.future.set_result(dict(outcome='opened', resource_closed=True))
        opened = pending.result(3)
        assert opened.status_code == 200 and opened.json()['outcome'] == 'opened'
        draining.result(3)
        assert not host.active and path.read_bytes() == b'normal transfer bytes'
        host.finish_change(change)


def test_shell_failure_preserves_association_and_reports_failure(tmp_path):
    config, workspace, paper, path = saved_body(tmp_path)
    bridge = LocalBridge(); bridge.outcome = 'local_failure'
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path/'logs')
    with TestClient(app, base_url='http://localhost') as client:
        failed = client.post(f'/api/papers/{paper.id}/body/open', json=request_for(client, paper))
        assert failed.status_code == 409, failed.text
        assert failed.json()['outcome'] == 'local_failure'
        assert read_paper(workspace, paper.id) == paper and path.exists()
