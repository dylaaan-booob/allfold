from datetime import datetime, timezone
from dataclasses import replace

import pytest

from allfold.config import load_config, JournalConfig
from settings_api_helpers import seed_library
from allfold.models import ExternalIds, MetadataSource, ProviderWorkEvidence
from allfold.providers.integrated import DiscoveryResult
from integrated_run_helpers import EmptyLookup, run_integrated
from library_helpers import read_papers, read_paper


def config(tmp_path, enabled=('pubmed','openalex')):
    path=tmp_path/'monitor.yaml'
    path.write_text('keyword_expression: learning\noutput_dir: workspace\nfrom_month: 2026-01\nto_month: 2026-03\n')
    seed_library(path, JournalConfig(name='Test', issn='0006-341X'))
    return path,replace(load_config(path),enabled_providers=enabled)


def evidence(provider='pubmed', doi='10.5555/formal', pmid='42', title='Native hit'):
    return ProviderWorkEvidence(title=title,journal='Test',publication_type='journal',
        external_ids=ExternalIds(doi=doi,pmid=pmid),
        provenance=MetadataSource(provider=provider,record_id=pmid or doi,retrieved_at=datetime.now(timezone.utc)))


def client_for(records, *, failed=None, calls=None):
    class Client(EmptyLookup):
        def discover_many(self,scopes,*args,records_callback=None):
            if calls is not None: calls.append(self.provider)
            if self.provider==failed: raise OSError('Isolated discovery failure')
            rows=records() if callable(records) else records
            if records_callback: records_callback(rows)
            return tuple(DiscoveryResult(self.provider,source,'complete' if rows else 'empty',rows,candidates=len(rows),total=len(rows)) for source in scopes)
    return Client


def test_run_preserves_paper_without_persisting_rediscovery(tmp_path):
    from allfold.application.workspace import load_workspace
    path,_=config(tmp_path)
    path.write_text(path.read_text()+'enabled_providers: [pubmed]\n')
    rows=(evidence(),)
    factory=client_for(lambda:rows)
    assert run_integrated(path,client_factory=factory).facts.created_papers==1
    from allfold.persistence.paper_repository import PaperRepository
    saved, = read_papers(tmp_path/'workspace')
    with PaperRepository.open(tmp_path/'workspace') as repository:
        original = repository.exclude(saved.token)
    retired=tmp_path/'workspace'/'Evidence';retired.write_text('Unmanaged legacy content')
    rows=(evidence(title='Rediscovery title'),)
    result=run_integrated(path,client_factory=factory)
    assert result.facts.existing_papers==0 and result.facts.statistics['identity_targets']==0
    assert read_paper(tmp_path/'workspace', saved.id) == original
    assert retired.read_text() == 'Unmanaged legacy content'


def test_only_selected_discovery_providers_run_and_one_failure_preserves_hits(tmp_path):
    from allfold.application.integrated_run import discover_selected
    path,settings=config(tmp_path)
    calls=[]
    result=discover_selected(settings,path,client_factory=client_for((evidence(),),failed='openalex',calls=calls))
    assert sorted(calls)==['openalex','pubmed']
    assert result.status=='partial' and len(result.records)==1
    assert {r.status for r in result.providers}=={'complete','failed'}


def test_production_integrated_run_creates_doi_free_native_hit_and_preserves_saved_bytes(tmp_path):
    import httpx
    from allfold.providers.integrated import DiscoveryClient
    from allfold.application.run_summary import build_run_result_summary
    from allfold.application.run_state import read_last_run_snapshot
    from test_pubmed_discovery import article
    path,_=config(tmp_path)
    path.write_text(path.read_text()+'enabled_providers: [pubmed]\n')
    calls=[]
    def handler(request):
        calls.append(request)
        if request.url.path.endswith('esearch.fcgi'):
            return httpx.Response(200,json={'esearchresult':{'count':'1','idlist':['42'],'webenv':'fixture','querykey':'1'}})
        assert request.url.path.endswith('efetch.fcgi')
        return httpx.Response(200,text='<PubmedArticleSet>'+article('42','0006-341X')+'</PubmedArticleSet>')
    factory=lambda provider,**kwargs:DiscoveryClient(provider,transport=httpx.MockTransport(handler),interval=0,**kwargs)
    first=run_integrated(path,client_factory=factory)
    assert first.facts.created_papers==1 and first.facts.existing_papers==0
    assert build_run_result_summary(first)['coverage_status']=='complete'
    saved, = read_papers(tmp_path/'workspace'); original=saved
    calls.clear();second=run_integrated(path,client_factory=factory)
    assert second.facts.existing_papers==1 and read_paper(tmp_path/'workspace', saved.id)==original and len(calls)==2
    latest=read_last_run_snapshot(tmp_path/'workspace')
    assert latest.snapshot.schema_version==6
    assert build_run_result_summary(latest)==build_run_result_summary(second)


@pytest.mark.parametrize('failed_provider',['openalex','pubmed'])
def test_discovery_exceptions_share_category_but_retain_provider_and_source(tmp_path,failed_provider):
    from allfold.application.run_summary import build_run_result_summary
    from allfold.application.monitor import MonitorIssueComponent
    path,_=config(tmp_path)
    result=run_integrated(path,client_factory=client_for((evidence(),),failed=failed_provider))
    issue,=result.errors
    assert issue.component is MonitorIssueComponent.DISCOVERY
    assert failed_provider in issue.message and 'Test' in issue.message
    summary=build_run_result_summary(result)
    assert summary['status']=='incomplete' and summary['coverage_status']=='partial' and summary['created_papers']==1
    assert summary['issues'][0]['category']=='discovery'


def test_constructor_failure_isolated_and_all_failed_is_never_complete(tmp_path):
    from allfold.application.run_summary import build_run_result_summary
    path,_=config(tmp_path)
    class Client(client_for(())):
        def __init__(self,provider,**kwargs):
            if provider=='openalex': raise ValueError('Credential configuration unavailable')
            super().__init__(provider,**kwargs)
    result=run_integrated(path,client_factory=Client)
    assert result.facts.details['discovery_status']=='partial'
    path.write_text(path.read_text()+'enabled_providers: [openalex]\n')
    failed=run_integrated(path,client_factory=Client)
    assert build_run_result_summary(failed)['status']=='failed'


def test_repeated_run_creates_separate_doi_with_only_a_version_relation(tmp_path):
    path,_=config(tmp_path);path.write_text(path.read_text()+'enabled_providers: [pubmed]\n')
    formal=evidence().model_copy(update={'related_dois':('10.5555/preprint',)})
    rows=(formal,);factory=client_for(lambda:rows)
    assert run_integrated(path,client_factory=factory).facts.created_papers==1
    saved, = read_papers(tmp_path/'workspace'); before=saved
    rows=(formal,evidence(doi='10.5555/preprint',pmid='43'))
    result=run_integrated(path,client_factory=factory)
    assert result.facts.created_papers==1 and result.facts.existing_papers==1 and read_paper(tmp_path/'workspace', saved.id)==before


def test_provider_response_after_cancel_never_materializes(tmp_path):
    from threading import Event
    path,_=config(tmp_path);path.write_text(path.read_text()+'enabled_providers: [pubmed]\n')
    cancel=Event()
    def rows(): cancel.set();return (evidence(),)
    result=run_integrated(path,client_factory=client_for(rows),cancel_event=cancel)
    assert result.outcome.value=='CANCELLED' and not read_papers(tmp_path/'workspace')


def test_saved_provider_selection_reaches_request_coordinator_and_retired_entries_reject(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from allfold.application.monitor import RunResult,RunOutcome
    from allfold.application.run_state import RunFacts
    path,_=config(tmp_path);path.write_text(path.read_text()+'enabled_providers: [pubmed]\n')
    observed=[]
    def monitor(config_path,**kwargs):
        observed.append((config_path,kwargs))
        return RunResult(None,(),(),RunOutcome.COMPLETED,facts=RunFacts(created_papers=0,existing_papers=0,details={'discovery_status':'empty'}))
    monkeypatch.setattr('allfold.application.coordinators.run_coordinator.run_integrated',monitor)
    app=create_app(path,electron_bridge=OfflineBridge())
    with TestClient(app,base_url='http://localhost') as client:
        csrf=client.get('/api/ui/settings').json()['csrf_token']
        before = client.get('/api/ui/run').json()
        assert 'providers' not in before and 'result' not in before['snapshot']
        assert before['latest_result']['availability'] == 'not_found'
        assert before['current_result'] is None
        assert before['next_run']['inputs']['enabled_providers'] == ['pubmed']
        for old in ('openalex','crossref','pubmed','wos'):
            assert client.post('/api/ui/run',json={'csrf_token':csrf,'provider':old}).status_code==422
        assert client.post('/api/ui/run',json={'csrf_token':csrf,'enabled_providers':['openalex']}).status_code==409
        assert client.post('/api/ui/run',json={'csrf_token':csrf,'provider':'integrated'}).status_code==422
        assert client.post('/api/ui/run',json={'csrf_token':csrf,'enabled_providers':['pubmed']}).status_code==200
        app.state.run_coordinator.join()
        assert observed[0][1]['workspace_snapshot'].config.enabled_providers==('pubmed',)
        assert observed[0][1]['workspace_snapshot'] is not None and observed[0][1]['cancel_event'] is not None


def test_journal_run_uses_only_selected_executable_roles(tmp_path):
    from allfold.application.integrated_run import discover_selected,validate_selection
    path,settings=config(tmp_path);settings=replace(settings,enabled_providers=('openalex',))
    calls=[]
    result=discover_selected(settings,path,client_factory=client_for((),calls=calls))
    assert result.status=='empty' and calls==['openalex']
    assert all(r.source.kind=='journal' for r in result.providers)
    with pytest.raises(ValueError): validate_selection(replace(settings,enabled_providers=('europe_pmc',)))


@pytest.mark.parametrize('failure', ['save', 'start', 'worker'])
def test_run_failure_keeps_its_current_result_separate_from_saved_run(tmp_path, monkeypatch, failure):
    from fastapi.testclient import TestClient
    from allfold.application import run_state
    from allfold.application.coordinators import foreground, run_coordinator
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge

    path, _ = config(tmp_path)
    path.write_text(path.read_text() + 'enabled_providers: [pubmed]\n')
    scan = lambda path, **kwargs: run_integrated(path, client_factory=client_for(()), **kwargs)
    monkeypatch.setattr(run_coordinator, 'run_integrated', scan)
    app = create_app(path, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    with TestClient(app, base_url='http://localhost') as client:
        request = {'csrf_token': app.state.csrf_token}
        assert client.post('/api/ui/run', json=request).status_code == 200
        app.state.run_coordinator.join()
        saved = client.get('/api/ui/run').json()['latest_result']
        history = run_state.last_run_snapshot_path(tmp_path / 'workspace')
        original = history.read_bytes()

        def fail(*args, **kwargs):
            if failure == 'save':
                raise run_state.LastRunSnapshotWriteError(history, 'synthetic write error')
            raise RuntimeError('synthetic worker error')

        with monkeypatch.context() as patch:
            if failure == 'save':
                patch.setattr(run_state, 'write_last_run_snapshot', fail)
            elif failure == 'start':
                patch.setattr(foreground, 'Thread', lambda **_: type('UnstartedWorker', (), {'start': fail})())
            else:
                patch.setattr(run_coordinator, 'run_integrated', fail)
            started = client.post('/api/ui/run', json=request)
            assert started.status_code == (409 if failure == 'start' else 200)
            app.state.run_coordinator.join()

        state = client.get('/api/ui/run').json()
        assert state['snapshot']['status'] == 'FINISHED' and state['snapshot']['resources_released']
        assert state['latest_result'] == saved and history.read_bytes() == original
        current = state['current_result']
        if failure == 'save':
            assert current['status'] == 'completed_with_notices'
            assert any(issue['category'] == 'snapshot_write' for issue in current['issues'])
        else:
            assert current['status'] == 'failed'
            assert current['issues'][0]['category'] == 'runtime'
            if failure == 'start':
                assert 'could not be started' in started.json()['current_result']['issues'][0]['message']
        assert state['next_run']['available']
        assert client.post('/api/ui/run', json=request).status_code == 200
        app.state.run_coordinator.join()


def test_snapshot_failure_reports_actual_created_papers(tmp_path):
    from allfold.application.run_summary import build_run_result_summary
    from allfold.persistence.paper_repository import PaperRepository

    path,_=config(tmp_path);path.write_text(path.read_text()+'enabled_providers: [pubmed]\n')
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    PaperRepository.create(workspace).close()
    (workspace / '.allfold' / 'last-integrated-run.json').mkdir(parents=True)
    result=run_integrated(path,client_factory=client_for((evidence(),)))
    assert result.facts.created_papers==1 and any(issue.stage=='snapshot_write' for issue in result.warnings)
    summary=build_run_result_summary(result)
    assert summary['created_papers']==1 and summary['status']=='completed_with_notices'


@pytest.mark.parametrize('edit', ['unrelated', 'keyword', 'date', 'sources'])
def test_api_run_uses_captured_inputs_during_response(tmp_path, edit, monkeypatch):
    import httpx
    from allfold.providers.integrated import DiscoveryClient
    from test_pubmed_discovery import article

    path, _ = config(tmp_path)
    path.write_text(path.read_text() + 'enabled_providers: [pubmed]\n')
    requests = []
    def handler(request):
        requests.append(request.url.path)
        if request.url.path.endswith('esearch.fcgi'):
            text = path.read_text()
            if edit == 'keyword':
                text = text.replace('keyword_expression: learning', 'keyword_expression: inference')
            elif edit == 'date':
                text = text.replace('to_month: 2026-03', 'to_month: 2026-04')
            elif edit == 'sources':
                text = text.replace('enabled_providers: [pubmed]', 'enabled_providers: [openalex]')
            else:
                text += '\n# changed during native response\nlog_level: DEBUG\nworkflow:\n  managed_page_global_limit: 8\n'
            path.write_text(text)
            def forbidden(*_args, **_kwargs):
                pytest.fail('Normal Run execution reread invocation inputs')
            for target in ('allfold.application.workspace_tasks.load_config',
                    'allfold.application.workspace_tasks.read_credential',
                    'allfold.application.integrated_run.read_credential',
                    'allfold.application.browser_services.read_user_state'):
                monkeypatch.setattr(target, forbidden)
            return httpx.Response(200, json={'esearchresult': {'count': '1', 'idlist': ['42'],
                'webenv': 'fixture', 'querykey': '1'}})
        return httpx.Response(200, text='<PubmedArticleSet>' + article('42', '0006-341X') + '</PubmedArticleSet>')
    factory = lambda provider, **kwargs: DiscoveryClient(provider,
        transport=httpx.MockTransport(handler), interval=0, **kwargs)
    result = run_integrated(path, client_factory=factory)
    assert result.facts.created_papers == 1
    assert len(requests) == 2
