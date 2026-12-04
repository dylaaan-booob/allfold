"""Identity-only public body actions over real host, files and SQLite."""
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from types import SimpleNamespace
import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from allfold.application import body_downloads, workspace_registry, dynamic_dispatch
from allfold.models import ExternalIds
from allfold.pdf_facts import PdfDiscoveryFacts
from allfold.persistence.paper_repository import PaperRepository
from allfold.web.app import create_app
from electron_test_helpers import PendingBridge
from library_application_helpers import create_paper as create_test_paper, download_qualification
from library_helpers import research_fixture, seed_body


def create_paper(tmp_path, **metadata):
    return create_test_paper(tmp_path, **{'abstract': 'Saved Abstract', **metadata})


@pytest.mark.parametrize('mapping', [
    'unprepared', 'unassigned', 'ambiguous', 'client-close', 'provider-revoked', 'provider-invalid',
])
def test_public_download_keeps_stable_cache_after_optional_refresh_without_prepare(tmp_path, mapping):
    import httpx
    from allfold.config import AccessService, JournalConfig
    from allfold.pdf_facts import openalex_discovery_facts
    from allfold.persistence.user_state import load_user_state, compare_write_user_state
    from library_application_helpers import read_paper
    stable = 'https://repository.example.org/Body.PDF'
    fact = openalex_discovery_facts({'doi': '10.5555/decision',
        'best_oa_location': {'pdf_url': 'https://publisher.example.org/old.pdf?token=old'},
        'locations': [{'pdf_url': stable}]}, datetime.now(timezone.utc))
    config, workspace, paper = create_paper(tmp_path, discovery_facts=(
        PdfDiscoveryFacts(source='document', capability='document-pdf', status='complete',
            observed_at=datetime.now(timezone.utc), target_doi='10.5555/decision'), fact))
    with PaperRepository.open(workspace) as repository:
        paper = repository.edit_metadata(paper.token, {'journal_issns': ('0006-341X', '0090-5364')})
    first = AccessService.create('Unprepared', 'https://library.example.org')
    second = AccessService.create('Other Service', 'https://other.example.org')
    saved = load_user_state(config)
    journals = tuple(journal.model_copy(update={'access_service_id': None if mapping == 'unassigned' else first.id})
        for journal in saved.state.journals)
    if mapping == 'ambiguous':
        journals += (JournalConfig(name='Another Journal', issn='0090-5364', access_service_id=second.id),)
    compare_write_user_state(config, replace(saved.state, access_services=(first, second), journals=journals), saved.revision)
    bridge = PendingBridge()
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path/'logs')
    entered, respond, closing, close_client = (Event() for _ in range(4))
    provider_requests = []
    pdf_key = 'synthetic-wiley-key'

    def handle(request):
        if request.url.host == 'api.openalex.org':
            provider_requests.append(request)
            if mapping == 'provider-revoked':
                entered.set()
                assert respond.wait(4)
        return httpx.Response(404, json={})

    class DiscoveryTransport(httpx.MockTransport):
        def close(self):
            if mapping == 'provider-revoked':
                closing.set()
                assert close_client.wait(4)
            super().close()

    app.state.body_downloads.http_options = {
        'transport': DiscoveryTransport(handle), 'resolver': lambda *_: ('93.184.216.34',),
        'credentials': (('wiley_tdm', pdf_key),),
    }
    if mapping == 'provider-invalid':
        key_file = config.with_suffix('.openalex-secrets.json')
        key_file.write_text('malformed synthetic credential file')
        key_file.chmod(0o600)
    if mapping == 'client-close':
        from contextlib import contextmanager
        original = app.state.workspace_tasks.factory.open_pdf_discovery
        @contextmanager
        def failing_close(**options):
            try:
                with original(**options) as clients:
                    yield clients
            finally:
                raise RuntimeError('Injected client close fault after completed request')
        app.state.workspace_tasks.factory.open_pdf_discovery = failing_close
    with TestClient(app, base_url='http://localhost') as client:
        state = client.get('/api/ui/workspace').json()
        # Ambiguity can place a Paper outside its ordinary Journal section.
        projection = app.state.paper_projection.single(paper.id, paper.repository_id)['paper']['download']
        assert projection['available']
        started = client.post(f'/api/papers/{paper.id}/body/download', json=dict(csrf_token=state['csrf_token'],
            repository_id=str(paper.repository_id), qualification=download_qualification(projection)))
        assert started.status_code == 200, started.text
        host = app.state.workspace_tasks
        task = host.current()._reservations[paper.id]
        if mapping == 'provider-revoked':
            from allfold.integrations.openalex_credentials import write_credential
            try:
                assert entered.wait(2)
                access = task.access_operation
                assert access is not None
                write_credential(config, action='replace', key='synthetic-openalex-key', revision='missing')
                change = host.begin_change(providers=('openalex',))
                assert change.targets == (access,)
                with ThreadPoolExecutor(max_workers=1) as pool:
                    drained = pool.submit(host.drain_change, change)
                    try:
                        assert access.cancel_event.wait(2) and not task.cancel_event.is_set()
                        respond.set()
                        assert closing.wait(2)
                        assert not drained.done() and not task.future.done()
                        assert host.current().busy(paper.id) and not bridge.calls
                        assert host.settings_lock.acquire(timeout=1)
                        host.settings_lock.release()
                    finally:
                        respond.set()
                        close_client.set()
                    drained.result(3)
                host.publish_configuration(host.read_configuration())
                host.finish_change(change)
            finally:
                respond.set()
                close_client.set()
                if host._change is not None:
                    host.finish_change(host._change)
        assert bridge.dispatched.wait(2)
        data = bridge.calls[-1][1]
        assert data['url'] == stable and 'service_id' not in data
        (workspace/data['output']['temporary']).write_bytes(b'%PDF-stable')
        bridge.future.set_result(dict(kind='pdf', outcome='stream_complete', pdf_type=True, transfer_complete=True,
            output_file=data['output']['file'], size_bytes=11, final_url=stable))
        result = task.future.result(3)
        assert result.status == 'completed' and result.paper.body.pdf_source == 'P5'
        assert len(bridge.calls) == 1 and not app.state.workspace_tasks.active
        assert read_paper(workspace, paper.id).download.output is None
        assert (workspace/result.paper.body.relative_path).read_bytes() == b'%PDF-stable'
        if mapping == 'client-close':
            assert any(item['phase'] == 'discovery-client-cleanup' for item in task.registry.faults)
        assert len(provider_requests) == (0 if mapping == 'provider-invalid' else 1)
        assert all(pdf_key not in str(request.url) and pdf_key not in str(request.headers)
            for request in provider_requests)
        if mapping in {'provider-revoked', 'provider-invalid'}:
            observations = app.state.paper_projection.single(paper.id, paper.repository_id)['paper']['download']['source_observations']
            assert any(item['pdf_reason'] == 'provider-unavailable' for item in observations)


@pytest.mark.parametrize('oce_context', ['permitted', 'denied', 'unbound', 'unprepared', 'removed', 'ambiguous'])
def test_public_lww_empty_viewer_uses_only_its_captured_oce_capability(tmp_path, oce_context):
    import httpx
    from allfold.config import AccessService, JournalConfig
    from allfold.pdf_facts import PdfIdentifier, openalex_discovery_facts
    from allfold.persistence.user_state import load_user_state, compare_write_user_state
    from library_application_helpers import read_paper
    from test_document_metadata import envelope, pdf_clues
    from test_login import opened

    article = 'https://journals.lww.com/journal/fulltext/2026/paper.aspx'
    pdf = 'https://assets.ovid.com/Body.PDF?Signature=A%2FB&key=Keep'
    oa = 'https://repository.example.org/Body.PDF'
    fallback = oce_context in {'unprepared', 'removed', 'ambiguous'}
    fact = PdfDiscoveryFacts(source='document', capability='document-pdf', status='complete',
        observed_at=datetime.now(timezone.utc), target_doi='10.5555/decision', landing_url=article,
        platform='lww', identifiers=(PdfIdentifier(kind='an', value='22222222-222222222-22222', rule_id='R060'),))
    empty = openalex_discovery_facts({'doi': '10.5555/decision',
        'best_oa_location': {'pdf_url': oa} if fallback else None, 'locations': []},
        datetime.now(timezone.utc))
    config, workspace, paper = create_paper(tmp_path, discovery_facts=(fact, empty))
    service = AccessService.create('Prepared reader', 'https://ds.carsi.edu.cn/resource/entry', access_method='manual')
    if oce_context != 'unbound':
        saved = load_user_state(config)
        compare_write_user_state(config, replace(saved.state, access_services=(service,), journals=tuple(
            journal.model_copy(update={'access_service_id': service.id}) for journal in saved.state.journals)), saved.revision)
    if oce_context == 'ambiguous':
        other = AccessService.create('Other institution', 'https://other.example.org')
        saved = load_user_state(config)
        compare_write_user_state(config, replace(saved.state, access_services=(service, other),
            journals=(*saved.state.journals, JournalConfig(name='Other Journal', issn='0090-5364', access_service_id=other.id))), saved.revision)
        with PaperRepository.open(workspace) as repository:
            paper = repository.edit_metadata(paper.token, {'journal_issns': ('0006-341X', '0090-5364')})

    class OceBodyBridge:
        connected, closing = True, False
        def __init__(self):
            self.calls, self.first, self.body_terminal = [], Future(), Future()
            self.started, self.body_written = Event(), Event()
            self.used_oce = False

        def execute(self, action, data, progress=None, *, verify_recovery=None):
            if verify_recovery: verify_recovery()
            self.calls.append((action, data))
            result = Future()
            if action == 'visit_manual_service':
                result.set_result(opened(17))
            elif action == 'extract_paper_pdf_clues':
                assert 'wantAbstract' not in data
                if data.get('reader_access_only'):
                    result.set_result({'outcome': 'retrieved', 'reader_access': {'oce': oce_context != 'denied'}})
                else:
                    reader = data['reader']
                    assert reader['platform'] in {'lww', 'oce'}
                    self.used_oce = reader['platform'] == 'oce'
                    result.set_result(envelope() | {'pdf_clues': pdf_clues(platform=reader['platform'],
                        landing_url=reader['url'], candidates=[{'stage': 'P4', 'rule_id': 'R060', 'url': pdf}]
                        if self.used_oce else [])})
            else:
                assert action == 'stream_paper_body'
                if data['url'].startswith('https://journals.lww.com/'):
                    self.started.set()
                    return self.first
                if data['url'] == oa:
                    assert 'service_id' not in data
                    (Path(data['workspace_root'])/data['output']['temporary']).write_bytes(b'OA body')
                    result.set_result(dict(kind='pdf', outcome='stream_complete', pdf_type=True, transfer_complete=True,
                        size_bytes=7, output_file=data['output']['file'], final_url=oa))
                    return result
                assert data['url'] == pdf
                output = data['output']
                (Path(data['workspace_root'])/output['temporary']).write_bytes(b'OCE body')
                self.body_result = dict(kind='pdf', outcome='stream_complete', pdf_type=True, transfer_complete=True,
                    size_bytes=8, output_file=output['file'], final_url=pdf)
                self.body_written.set()
                return self.body_terminal
            return result

        def cancel_task(self, *_): pass
        def finish_disconnected(self): pass

    bridge = OceBodyBridge()
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path/'logs')
    def unavailable_api(request):
        assert request.url.host in {'doi.org', 'api.crossref.org'}
        return httpx.Response(404, json={})
    app.state.body_downloads.http_options = {'transport': httpx.MockTransport(unavailable_api),
        'resolver': lambda *_: ('93.184.216.34',)}
    with TestClient(app, base_url='http://localhost') as client:
        if oce_context in {'permitted', 'denied'}:
            app.state.login.start(config, manual_service_id=service.id)
            app.state.login.join()
        snapshot = client.get('/api/ui/workspace').json()
        item = {'download': app.state.paper_projection.single(paper.id, paper.repository_id)['paper']['download']}
        response = client.post(f'/api/papers/{paper.id}/body/download', json=dict(csrf_token=snapshot['csrf_token'],
            repository_id=snapshot['repository_id'], qualification=download_qualification(item['download'])))
        assert response.status_code == 200, response.text
        assert bridge.started.wait(2)
        registry = app.state.workspace_tasks.current()
        task = registry._reservations[paper.id]
        if oce_context == 'removed':
            change = app.state.workspace_tasks.begin_change(services=(service.id,))
            assert not change.targets
            app.state.workspace_tasks.drain_change(change)
            saved = load_user_state(config)
            compare_write_user_state(config, replace(saved.state, access_services=(), journals=tuple(
                journal.model_copy(update={'access_service_id': None}) for journal in saved.state.journals)), saved.revision)
            app.state.workspace_tasks.finish_change(change)
        first = next(data for action, data in bridge.calls if action == 'stream_paper_body')
        try:
            bridge.first.set_result(dict(kind='response', outcome='response', response=dict(url=first['url'],
                content_type='text/html', status=200, body='<body>Empty viewer</body>', access=None)))
            if oce_context == 'permitted':
                assert bridge.body_written.wait(2), 'The public body owner must enter its qualified OCE branch'
                assert not task.future.done() and app.state.workspace_tasks.active
                assert read_paper(workspace, paper.id).download.status == 'running'
        finally:
            if oce_context == 'permitted':
                bridge.body_terminal.set_result(bridge.body_result)
        result = task.future.result(3)
        body_calls = [(action, data) for action, data in bridge.calls if action in {'stream_paper_body', 'extract_paper_pdf_clues'}]
        readers = [data['reader']['platform'] for _, data in body_calls if 'reader' in data]
        assert readers == (['lww', 'oce'] if oce_context == 'permitted' else ['lww'])
        assert sum(bool(data.get('reader_access_only')) for _, data in body_calls) == (oce_context in {'permitted', 'denied'})
        assert all(data['workflow_id'] == task.workflow_id and data['task_id'] != task.task_id
            and data['parent_task_id'] == task.task_id for _, data in body_calls)
        for _, data in body_calls:
            bound = data.get('reader_access_only') or data.get('reader', {}).get('platform') == 'oce' or data.get('url') == pdf
            if bound:
                assert data['service_id'] == service.id
            else:
                assert 'service_id' not in data
        assert task.authority.service_id is None and task.access_operation is None and not task.authority.native_access().payload()
        saved = read_paper(workspace, paper.id)
        assert saved.metadata == paper.metadata
        projection = client.get('/api/ui/workspace').json()['papers'][0]
        if oce_context == 'permitted' or fallback:
            assert result.status == 'completed' and saved.body.pdf_source == ('P5' if fallback else 'P4') and saved.body.fallback_used
            assert (workspace/saved.body.relative_path).read_bytes() == (b'OA body' if fallback else b'OCE body')
            assert saved.download.output is None and projection['body_present'] and projection['body_acquired']
            assert projection['material']['id'] == str(saved.material.material_id)
            assert 'Signature' not in str(saved.body) and 'Signature' not in str(projection)
            if fallback:
                observations = app.state.paper_projection.single(saved.id, saved.repository_id)['paper']['download']['source_observations']
                reason = {'removed': 'service-invalidated', 'ambiguous': 'service-ambiguous'}.get(oce_context, 'service-unprepared')
                related = {item.get('service_id') for item in observations if item['pdf_reason'] == reason}
                assert related == ({service.id, other.id} if oce_context == 'ambiguous' else {service.id})
        else:
            assert saved.body is None and saved.download.status == 'failed'
            assert not projection['body_present'] and not projection['body_acquired'] and projection['material'] is None
        assert not app.state.workspace_tasks.active


@pytest.mark.parametrize('html', [
    '<body><p>CPE00001</p><p>There was a problem providing the content you requested</p></body>',
    '<body><iframe src="/_Incapsula_Resource?edet=15&incident_id=123-456">Request unsuccessful. Incapsula incident ID: 123-456</iframe></body>',
    '<html><title>Verify you are human</title><body><iframe src="https://newassets.hcaptcha.com/captcha"></iframe></body></html>',
], ids=['visible-cpe', 'imperva-shell', 'challenge'])
def test_public_access_barrier_preserves_reason_and_continues_to_later_source(tmp_path, html):
    import httpx
    from allfold.pdf_facts import PdfCandidateFact, openalex_discovery_facts
    from library_application_helpers import read_paper

    fact = PdfDiscoveryFacts(source='document', capability='document-pdf', status='complete',
        observed_at=datetime.now(timezone.utc), target_doi='10.5555/decision',
        landing_url='https://link.springer.com/article/10.5555/decision', platform='springer',
        candidates=(PdfCandidateFact(stage='P3', rule_id='GENERIC', url='https://cdn.example.org/Alternative.PDF',
            field='citation_pdf_url'),))
    fallback = openalex_discovery_facts({'doi': '10.5555/decision',
        'best_oa_location': {'pdf_url': 'https://repository.example/Fallback.PDF'}, 'locations': []},
        datetime.now(timezone.utc))
    config, workspace, paper = create_paper(tmp_path, discovery_facts=(fact, fallback))
    bridge = PendingBridge()
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path/'logs')
    app.state.body_downloads.http_options = {'transport': httpx.MockTransport(
        lambda _: pytest.fail('Saved qualified sources need no metadata request'))}
    with TestClient(app, base_url='http://localhost') as client:
        snapshot = client.get('/api/ui/workspace').json()
        item = snapshot['papers'][0]
        started = client.post(f'/api/papers/{paper.id}/body/download', json=dict(csrf_token=snapshot['csrf_token'],
            repository_id=snapshot['repository_id'], qualification=download_qualification(item['download'])))
        assert started.status_code == 200, started.text
        assert bridge.dispatched.wait(2)
        task = app.state.workspace_tasks.current()._reservations[paper.id]
        data = bridge.calls[0][1]
        bridge.future.set_result(dict(kind='response', outcome='response', response=dict(url=data['url'],
            content_type='text/html', status=200, body=html, access=None)))
        import time
        until=time.monotonic()+2
        while len(bridge.calls)<2 and not task.future.done() and time.monotonic()<until:time.sleep(.005)
        assert len(bridge.calls)==2 and bridge.calls[-1][1]['url']=='https://cdn.example.org/Alternative.PDF'
        data=bridge.calls[-1][1]
        (Path(data['workspace_root'])/data['output']['temporary']).write_bytes(b'%PDF-fixture')
        bridge.future.set_result(dict(kind='pdf',outcome='stream_complete',pdf_type=True,transfer_complete=True,
            size_bytes=12,output_file=data['output']['file'],final_url=data['url']))
        result=task.future.result(3)
        assert result.status=='completed'
        saved=read_paper(workspace,paper.id)
        assert saved.body.pdf_source=='P3' and saved.body.fallback_used and saved.metadata==paper.metadata
        assert saved.download.output is None and not app.state.workspace_tasks.active
        assert not list((workspace/'Documents').rglob('*.part'))
        projection=client.get('/api/ui/workspace').json()
        current=projection['papers'][0]
        observations=current['download']['source_observations']
        assert any(item['pdf_reason']=='access-blocked' and item['subsequent_attempted'] for item in observations)
        assert current['body_present'] and current['body_acquired'] and current['material']['available']


@pytest.mark.parametrize('source', ['P1', 'P5'], ids=['active-p1', 'queued-p5'])
def test_public_download_reuses_exact_attempt_and_projects_durable_completion(tmp_path, monkeypatch, source):
    import httpx
    from allfold.integrations.openalex_credentials import write_credential
    from allfold.pdf_facts import openalex_discovery_facts
    from settings_api_helpers import form

    p1 = source == 'P1'
    body_url = ('https://link.springer.com/content/pdf/10.5555%2Fdecision.pdf' if p1
        else 'https://repository.example.org/stable.pdf')
    fact = PdfDiscoveryFacts(source='document', capability='document-pdf', status='complete',
        observed_at=datetime.now(timezone.utc), target_doi='10.5555/decision',
        landing_url='https://link.springer.com/article/10.5555/decision' if p1 else None,
        platform='springer' if p1 else None)
    facts = (fact,) if p1 else (fact, openalex_discovery_facts({'doi': '10.5555/decision',
        'best_oa_location': {'pdf_url': 'https://publisher.example.org/old.pdf?token=old', 'version': 'publishedVersion'},
        'locations': [{'pdf_url': body_url, 'version': 'acceptedVersion'}]}, datetime.now(timezone.utc)))
    config, workspace, paper = create_paper(tmp_path, discovery_facts=facts)
    old_key, new_key = 'synthetic-original-openalex', 'synthetic-replacement-openalex'
    if not p1:
        write_credential(config, action='replace', key=old_key, revision='missing')
    bridge = PendingBridge()
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path/'logs')
    http_requests = []

    def handle(request):
        http_requests.append(request.url.host)
        return httpx.Response(404, json={})

    app.state.body_downloads.http_options = {
        'transport': httpx.MockTransport(handle), 'resolver': lambda *_: ('93.184.216.34',),
    }
    now = [time.monotonic()]
    clock = SimpleNamespace(monotonic=lambda: now[0], time=time.time)
    for module in (body_downloads, workspace_registry, dynamic_dispatch):
        monkeypatch.setattr(module, 'time', clock)
    with TestClient(app, base_url='http://localhost') as client:
        snapshot = client.get('/api/ui/workspace').json()
        item = snapshot['papers'][0]
        assert item['download']['available']
        body = dict(csrf_token=snapshot['csrf_token'], repository_id=snapshot['repository_id'],qualification=download_qualification(item['download']))
        endpoint = f'/api/papers/{paper.id}/body/download'
        assert client.post(endpoint, json={'repository_id':snapshot['repository_id']}).status_code == 403
        assert client.post(endpoint, json={**body, 'url':'https://attacker.example/file.pdf'}).status_code == 422
        assert client.post(endpoint, json={**body, 'repository_id':str(uuid4())}).status_code == 409
        entered, release = [Event(), Event()], Event()
        registry = app.state.workspace_tasks.current()

        def hold(event):
            event.set()
            assert release.wait(3)

        for event in entered:
            registry._scheduler.submit(None, lambda event=event: hold(event))
        try:
            assert all(event.wait(2) for event in entered)
            started = client.post(endpoint, json=body)
            assert started.status_code == 200, started.text
            task = started.json()['paper']['download']
            reservation = registry._reservations[paper.id]
            duplicate = client.post(endpoint, json=body).json()['paper']['download']
            assert (duplicate['task_id'], duplicate['attempt']) == (task['task_id'], task['attempt'])
            assert task['deadline_ms'] is duplicate['deadline_ms'] is None
            assert bridge.calls == http_requests == [] and task['qualification'] is None
            if not p1:
                assert reservation.inputs.credential('openalex') == old_key
                settings = client.get('/api/ui/settings').json()
                changed = client.post('/settings/save', data=form(settings) | {
                    'openalex_key_action': 'replace', 'openalex_api_key': new_key,
                }).json()
                assert changed['saved'], changed.get('message')
                assert app.state.workspace_tasks.capture_inputs().credential('openalex') == new_key
                assert registry._reservations[paper.id] is reservation and not reservation.cancel_event.is_set()
            now[0] += 601
            assert reservation.deadline is None and not reservation.future.done()
        finally:
            release.set()
        assert bridge.dispatched.wait(2)
        duplicate = client.post(endpoint, json=body).json()['paper']['download']
        current = client.get('/api/ui/workspace').json()['papers'][0]['download']
        assert (duplicate['task_id'], duplicate['attempt']) == (task['task_id'], task['attempt'])
        assert duplicate['deadline_ms'] == current['deadline_ms']
        assert current['deadline_ms'] == pytest.approx((time.time() + 600) * 1000, abs=2000)
        assert len(bridge.calls) == 1
        assert bridge.calls[0][0] == 'stream_paper_body'
        data = bridge.calls[0][1]
        assert data['deadline_ms'] == pytest.approx(current['deadline_ms'], abs=2000)
        assert data['url'] == body_url
        bridge.progress({'received_bytes':4, 'total_bytes':0, 'url':'private-secret'})
        current = client.get('/api/ui/workspace').json()['papers'][0]
        assert current['download']['received_bytes'] == 4 and current['download']['total_bytes'] is None
        assert 'private-secret' not in str(current)
        if p1:
            change=app.state.workspace_tasks.begin_change(providers=('openalex',))
            assert change.targets==(), 'Unused OpenAlex credentials must not revoke an active P1 stream'
            app.state.workspace_tasks.drain_change(change)
            app.state.workspace_tasks.finish_change(change)
        else:
            assert 'api.openalex.org' not in http_requests
            assert any(item['pdf_stage'] == 'P5' and item['pdf_reason'] == 'provider-unavailable'
                for item in current['download']['source_observations'])
        output = data['output']
        (Path(data['workspace_root'])/output['temporary']).write_bytes(b'body')
        bridge.future.set_result(dict(kind='pdf',outcome='stream_complete',pdf_type=True,transfer_complete=True,
            size_bytes=4,output_file=output['file'],final_url=data['url']))
        assert reservation.future.result(3).status == 'completed'
        final = client.get('/api/ui/workspace').json()
        saved = final['papers'][0]
        assert saved['body_present'] and saved['download']['pdf_source'] == source
        assert saved['download']['fallback_used'] is False
        assert not saved['download']['active'] and not saved['download']['available']
        assert 'output_file' not in str(saved) and str(workspace) not in str(saved)
        assert saved['body_acquired'] and saved['material']['available']
        assert saved['material']['source_version'] == (None if p1 else 'acceptedVersion')


def test_cancel_is_exact_and_retains_occupancy_until_actual_terminal(tmp_path):
    fact = PdfDiscoveryFacts(source='document', capability='document-pdf', status='complete',
        observed_at=datetime.now(timezone.utc), target_doi='10.5555/decision',
        landing_url='https://link.springer.com/article/10.5555/decision', platform='springer')
    config, workspace, paper = create_paper(tmp_path, discovery_facts=(fact,))
    bridge = PendingBridge()
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path/'logs')
    with TestClient(app, base_url='http://localhost') as client:
        snapshot=client.get('/api/ui/workspace').json()
        request=dict(csrf_token=snapshot['csrf_token'],repository_id=snapshot['repository_id'])
        download_request=request|dict(qualification=download_qualification(snapshot['papers'][0]['download']))
        start=f'/api/papers/{paper.id}/body/download'
        cancel=f'/api/papers/{paper.id}/body/cancel'
        active=client.post(start,json=download_request).json()['paper']['download']
        assert bridge.dispatched.wait(2)
        captured=dict(task_id=active['task_id'],attempt=active['attempt'])
        old_progress=bridge.progress
        assert client.post(cancel,json=request|captured|{'task_id':'other'}).status_code==409
        assert bridge.cancels==0
        result=client.post(cancel,json=request|captured)
        assert result.status_code==200 and result.json()['paper']['download']['cleaning_up']
        assert result.json()['paper']['download']['active'] and not result.json()['paper']['download']['available']
        task=app.state.workspace_tasks.current()._reservations[paper.id]
        assert not task.future.done() and bridge.cancels==1
        assert client.post(start, json=request).status_code == 409
        assert client.post(start, json=download_request).json()['paper']['download']['task_id'] == active['task_id']
        bridge.future.set_result(dict(kind='cancelled',outcome='cancelled'))
        assert task.future.result(3).status=='cancelled'
        bridge.dispatched.clear()
        final=client.get('/api/ui/workspace').json()['papers'][0]
        assert client.post(start,json=download_request).status_code==409
        retried=client.post(start,json=request|dict(qualification=download_qualification(final['download']))).json()['paper']['download']
        assert retried['attempt']==active['attempt']+1 and retried['task_id']!=active['task_id']
        assert client.post(cancel,json=request|captured).status_code==409
        assert bridge.cancels==1
        assert bridge.dispatched.wait(2)
        current=app.state.workspace_tasks.current()._reservations[paper.id]
        old_progress({'received_bytes':999999})
        projected=client.get('/api/ui/workspace').json()['papers'][0]
        assert projected['download']['received_bytes']==0 and projected['download']['task_id']==retried['task_id']
        client.post(cancel,json=request|dict(task_id=retried['task_id'],attempt=retried['attempt']))
        bridge.future.set_result(dict(kind='cancelled',outcome='cancelled'))
        current.future.result(3)


def test_terminal_storage_failure_is_idle_and_explicit_download_recovers_exact_attempt(tmp_path, monkeypatch):
    from allfold.persistence.paper_repository import PaperStorageError
    fact = PdfDiscoveryFacts(source='document', capability='document-pdf', status='complete',
        observed_at=datetime.now(timezone.utc), target_doi='10.5555/decision',
        landing_url='https://link.springer.com/article/10.5555/decision', platform='springer')
    config, workspace, paper = create_paper(tmp_path, discovery_facts=(fact,))
    bridge = PendingBridge()
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path/'logs')
    with TestClient(app, base_url='http://localhost') as client:
        snapshot = client.get('/api/ui/workspace').json()
        request = dict(csrf_token=snapshot['csrf_token'], repository_id=snapshot['repository_id'])
        item = snapshot['papers'][0]
        endpoint = f'/api/papers/{paper.id}/body/download'
        assert client.post(endpoint, json=request | dict(qualification=download_qualification(item['download']))).status_code == 200
        assert bridge.dispatched.wait(2)
        registry = app.state.workspace_tasks.current()
        old = registry._reservations[paper.id]
        with monkeypatch.context() as patch:
            def failed_write(*args, **kwargs):
                raise PaperStorageError('controlled private terminal store error')
            patch.setattr(PaperRepository, 'finish_download', failed_write)
            bridge.future.set_result(dict(kind='local_failure', outcome='local_failure'))
            with pytest.raises(PaperStorageError):
                old.future.result(3)
            assert not registry.active
            with PaperRepository.open(workspace) as repository:
                before = repository.revision
                assert repository.get(paper.id).download.active
            projected = client.get('/api/ui/workspace').json()['papers'][0]
            assert projected['download']['status'] == 'failed' and projected['download']['reason'] == 'storage-error'
            assert projected['download']['available'] and not projected['download']['active'] and not projected['occupancy']['download']
            assert 'private' not in str(projected)
            with PaperRepository.open(workspace) as repository:
                assert repository.revision == before
            retry = request | dict(qualification=download_qualification(projected['download']))
            denied = client.post(endpoint, json=retry)
            assert denied.status_code == 409 and '数据库' in denied.json()['message']
            assert len(bridge.calls) == 1
        bridge.dispatched.clear()
        accepted = client.post(endpoint, json=retry)
        assert accepted.status_code == 200, accepted.text
        assert bridge.dispatched.wait(2)
        current = registry._reservations[paper.id]
        assert current.download_token.attempt == old.download_token.attempt + 1
        assert not app.state.body_downloads.cancel(paper.id, paper.repository_id, old.task_id, old.download_token.attempt)
        data = bridge.calls[-1][1]
        assert data['output']['temporary'] != bridge.calls[0][1]['output']['temporary']
        (workspace/data['output']['temporary']).write_bytes(b'body')
        bridge.future.set_result(dict(kind='pdf', outcome='stream_complete', pdf_type=True, transfer_complete=True,
            output_file=data['output']['file'], size_bytes=4, final_url=data['url']))
        assert current.future.result(3).status == 'completed' and not registry.active


def test_workspace_exclusion_preserves_local_access_to_shared_original(tmp_path, monkeypatch):
    from electron_test_helpers import OfflineBridge

    config, workspace, paper = create_paper(tmp_path)
    doi = ExternalIds(doi=paper.primary_identity.value)
    local = workspace / 'Documents' / 'retained.pdf'
    local.parent.mkdir()
    local.write_bytes(b'%PDF-retained')
    with PaperRepository.open(workspace) as repository:
        first = research_fixture(repository)
        second = repository.create_workspace('Other study')
        repository.admit_paper(second.id, direct_ids=doi, metadata=paper.metadata)
        paper = seed_body(repository, paper.token, 'Documents/retained.pdf')
        repository.exclude(first.id, direct_ids=doi)
        repository.delete_workspace(second.id)
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    seen = []
    app.state.body_downloads.local_body = lambda captured, *, action, inputs: seen.append(
        (captured, action, inputs.config.output_dir))

    def refuse_discovery(_):
        pytest.fail('The current original needs no discovery or access capture')

    monkeypatch.setattr(body_downloads, 'saved_pdf_target', refuse_discovery)
    with TestClient(app, base_url='http://localhost') as client:
        snapshot = client.get('/api/ui/workspace').json()
        request = dict(csrf_token=snapshot['csrf_token'], repository_id=snapshot['repository_id'])
        for old_action in ('reject', 'restore', 'clear-metadata', 'unexclude'):
            assert client.post(f'/api/ui/papers/{paper.id}/{old_action}', json=request).status_code == 404
        download = snapshot['papers'][0]['download']
        response = client.post(f'/api/papers/{paper.id}/body/download',
                               json=request | dict(qualification=download_qualification(download)))
        assert response.status_code == 200, response.text
        assert not seen and response.json()['outcome'] == 'existing'
        item = response.json()['paper']
        assert item['body_present'] and item['body_acquired'] and not app.state.workspace_tasks.active
        assert item['material']['id'] == str(paper.material.material_id)
        with PaperRepository.open(workspace) as repository:
            assert repository.workspace_snapshot(first.id)[2] == ()
            assert repository.workspace_snapshot(second.id)[2] == (paper.id,)
            assert repository.get(paper.id) == paper


def test_public_download_refuses_preprint_without_a_verified_platform_entrance(tmp_path):
    import httpx
    from allfold.persistence.paper_models import PaperMetadata
    from library_helpers import seed_paper
    from test_web_app import write_valid_config

    config, workspace = write_valid_config(tmp_path)
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        paper = seed_paper(repository, direct_ids=ExternalIds(doi='10.5555/preprint'),
            metadata=PaperMetadata(title='Saved preprint', abstract='Saved Abstract', publication_type='preprint'))
        before = repository.snapshot(paper_id=paper.id)
    bridge = PendingBridge()
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path / 'logs')
    requests = []

    def respond(request):
        requests.append(request.url)
        return httpx.Response(404)

    app.state.body_downloads.http_options = {
        'transport': httpx.MockTransport(respond), 'resolver': lambda *_: ('93.184.216.34',),
    }
    with TestClient(app, base_url='http://localhost') as client:
        snapshot = client.get('/api/ui/workspace').json()
        download = snapshot['papers'][0]['download']
        assert download['unavailable_reason'] == 'unsupported-content-type' and download['qualification'] is None
        response = client.post(f'/api/papers/{paper.id}/body/download', json=dict(
            csrf_token=snapshot['csrf_token'], repository_id=snapshot['repository_id'],
            qualification=dict(body_downloads.body_generations(paper), attempt=0)))
        assert response.status_code == 409 and not app.state.workspace_tasks.active
        explicit = client.post(f'/api/papers/{paper.id}/materials/acquire', json=dict(
            csrf_token=snapshot['csrf_token'], repository_id=snapshot['repository_id'],
            material={'kind': 'body', 'operation': 'download'}))
        assert explicit.status_code == 409 and not app.state.workspace_tasks.active
        assert not bridge.calls and not requests
        with PaperRepository.open(workspace, read_only=True) as repository:
            assert repository.snapshot(paper_id=paper.id) == before


def test_confirmed_missing_original_refuses_stale_download_and_preserves_metadata_freeze(tmp_path):
    from electron_test_helpers import OfflineBridge

    config, workspace, paper = create_paper(tmp_path)
    bridge = OfflineBridge()
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path / 'logs')
    with TestClient(app, base_url='http://localhost') as client:
        before = client.get('/api/ui/workspace').json()
        request = dict(csrf_token=before['csrf_token'], repository_id=before['repository_id'])
        endpoint = f'/api/papers/{paper.id}'
        fields = client.get(f'{endpoint}/fields', params={'repository_id': request['repository_id']})
        assert fields.status_code == 200
        revision = fields.json()['revision']

        file = workspace / 'Documents' / 'shared.pdf'
        file.parent.mkdir()
        file.write_bytes(b'%PDF-fixture')
        with PaperRepository.open(workspace) as repository:
            saved = seed_body(repository, paper.token, 'Documents/shared.pdf', source_version='Version of Record')
        saved_view = client.get('/api/ui/workspace').json()['papers'][0]
        download = request | dict(qualification=download_qualification(saved_view['download']))
        (workspace / saved.body.relative_path).unlink()

        checked = client.post(f'{endpoint}/body/open', json=request | dict(body_generation=saved.body_generation))
        assert checked.status_code == 200 and checked.json()['outcome'] == 'missing'
        current = checked.json()['paper']
        assert current['body_acquired'] and not current['body_present']
        assert current['material'] == saved_view['material'] | {'available': False}
        assert client.post(f'{endpoint}/body/download', json=download).status_code == 409
        written = client.post(f'{endpoint}/abstract/input',
                              json=request | dict(revision=revision, abstract='Should remain frozen'))
        assert written.status_code == 409 and not app.state.workspace_tasks.active
        with PaperRepository.open(workspace) as repository:
            missing = repository.get(paper.id)
            assert missing.body_acquired and missing.body is None
            assert missing.material.material_id == saved.material.material_id and missing.metadata == saved.metadata


def test_replaced_download_facts_keep_original_resource_occupancy_without_inheriting_progress(tmp_path):
    fact = PdfDiscoveryFacts(source='document', capability='document-pdf', status='complete',
        observed_at=datetime.now(timezone.utc), target_doi='10.5555/decision',
        landing_url='https://link.springer.com/article/10.5555/decision', platform='springer')
    config, workspace, paper = create_paper(tmp_path, discovery_facts=(fact,))
    bridge = PendingBridge()
    app = create_app(config, electron_bridge=bridge, diagnostics_root=tmp_path / 'logs')
    with TestClient(app, base_url='http://localhost') as client:
        def projected():
            state = client.get('/api/ui/workspace').json()
            return state['papers'][0]

        endpoint = f'/api/papers/{paper.id}/body/download'
        request = dict(csrf_token=app.state.csrf_token, repository_id=str(paper.repository_id),
                       qualification=download_qualification(projected()['download']))
        assert client.post(endpoint, json=request).status_code == 200
        assert bridge.dispatched.wait(2)
        try:
            bridge.progress({'received_bytes': 2048})
            original = projected()
            copy = app.state.paper_projection.single(paper.id, paper.repository_id)['paper']
            copy['download']['received_bytes'] = 99
            copy['occupancy']['download'] = False
            assert projected()['download']['received_bytes'] == original['download']['received_bytes'] == 2048
            with PaperRepository.open(workspace) as repository:
                old = repository.get(paper.id).download.token
                repository.finish_download(old, status='failed')
            ending = projected()
            assert ending['download']['status'] == 'failed'
            assert ending['download']['active'] and ending['download']['cleaning_up']
            with PaperRepository.open(workspace) as repository:
                new = repository.begin_download(paper.token, lifecycle_id=uuid4())
            replacement = projected()
            assert replacement['occupancy']['download'] and replacement['occupancy']['local'] is None
            assert replacement['download']['attempt'] == new.attempt
            assert replacement['download']['task_id'] is None and replacement['download']['received_bytes'] == 0
            assert not replacement['download']['active'] and not replacement['download']['available']
            assert client.post(endpoint, json=request).status_code == 409
        finally:
            bridge.future.set_result(dict(kind='local_failure', outcome='local_failure'))
        registry = app.state.workspace_tasks.peek()
        registry.shutdown()
        registry.join()
        assert not projected()['occupancy']['download']


@pytest.mark.parametrize('cancel_while_reading', [False, True])
def test_public_missing_input_api_shares_the_original_download_lifetime(tmp_path, cancel_while_reading):
    import httpx
    config,workspace,paper=create_paper(tmp_path)
    api_requests=[]
    entered, respond, closing, close_client = (Event() for _ in range(4))

    def api(request):
        api_requests.append(str(request.url))
        assert str(request.url)=='https://doi.org/api/handles/10.5555/decision'
        if cancel_while_reading:
            entered.set()
            assert respond.wait(4)
        return httpx.Response(200,json={'values':[{'type':'URL','data':{'value':'https://link.springer.com/article/10.5555/Decision'}}]})

    class DiscoveryTransport(httpx.MockTransport):
        def close(self):
            if cancel_while_reading:
                closing.set()
                assert close_client.wait(4)
            super().close()

    bridge=PendingBridge()
    app=create_app(config,electron_bridge=bridge,diagnostics_root=tmp_path/'logs')
    app.state.body_downloads.http_options={'transport':DiscoveryTransport(api),'resolver':lambda *_:('93.184.216.34',)}
    with TestClient(app,base_url='http://localhost') as client:
        snapshot=client.get('/api/ui/workspace').json()
        item=snapshot['papers'][0]
        request = dict(csrf_token=snapshot['csrf_token'], repository_id=snapshot['repository_id'])
        response=client.post(f'/api/papers/{paper.id}/body/download',
            json=request | dict(qualification=download_qualification(item['download'])))
        assert response.status_code==200,response.text
        task=app.state.workspace_tasks.current()._reservations[paper.id]
        if cancel_while_reading:
            try:
                assert entered.wait(2)
                cancel = client.post(f'/api/papers/{paper.id}/body/cancel',
                    json=request | dict(task_id=task.task_id, attempt=task.download_token.attempt))
                assert cancel.status_code == 200
                respond.set()
                assert closing.wait(2)
                assert task.registry.busy(paper.id) and not task.future.done() and not task.future.cancel()
                assert not bridge.calls
            finally:
                respond.set()
                close_client.set()
            assert task.future.result(3).status == 'cancelled'
            final = client.get('/api/ui/workspace').json()['papers'][0]
            assert not (final['occupancy']['download'] or final['download']['active'] or final['body_present'])
            assert final['download']['status'] == 'cancelled'
            return
        assert bridge.dispatched.wait(2)
        data=bridge.calls[-1][1]
        assert api_requests==['https://doi.org/api/handles/10.5555/decision']
        assert len(bridge.calls)==1 and bridge.calls[0][0]=='stream_paper_body'
        assert data['url']=='https://link.springer.com/content/pdf/10.5555%2Fdecision.pdf'
        output=data['output'];(Path(data['workspace_root'])/output['temporary']).write_bytes(b'body')
        bridge.future.set_result(dict(kind='pdf',outcome='stream_complete',pdf_type=True,transfer_complete=True,
            size_bytes=4,output_file=output['file'],final_url=data['url']))
        assert task.future.result(3).status=='completed'
        final=client.get('/api/ui/workspace').json()['papers'][0]
        assert final['download']['pdf_source']=='P2' and final['download']['fallback_used'] is False
