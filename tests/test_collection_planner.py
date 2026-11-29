"""Production collection plans retain real document and necessary API branches."""
import pytest

from allfold.models import ExternalIds
from allfold.persistence.paper_repository import PaperMetadata, PaperRepository


def test_production_plan_has_independent_api_and_explicit_document_access(tmp_path):
    from allfold.application.collection_planner import ProductionCollectionService
    from test_integrated_run import config
    path, settings = config(tmp_path, enabled=('pubmed',))
    workspace = settings.output_dir
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        paper = repository.create_or_match(repository.workspace_id, direct_ids=ExternalIds(doi='10.5555/formal'),
            metadata=PaperMetadata(title='Base', journal='Test', publication_type='journal')).paper
    branches = ProductionCollectionService(None).plan(paper=paper, config=settings)
    assert [branch.name for branch in branches] == ['document', 'necessary-api']
    assert all(branch.run is not None for branch in branches)
    assert branches[0].service_id is None
    assert branches[1].service_id is None
    assert set(branches[1].providers) == {'pubmed', 'crossref', 'openalex', 'europe_pmc', 'arxiv', 'biorxiv', 'medrxiv'}
    assert branches[1].dynamic_providers


@pytest.mark.parametrize('saved_doi', [None, '10.5555/aaa-original'])
@pytest.mark.parametrize('positive_crossref', [False, True])
def test_run_first_collection_uses_new_verified_doi_without_replacing_saved_primary(tmp_path, saved_doi, positive_crossref):
    from concurrent.futures import Future
    from threading import Event
    from allfold.application.integrated_run import run_integrated
    from allfold.application.collection_planner import ProductionCollectionService
    from allfold.application.provider_lookup import provider_client
    from allfold.application.run_commit import capture_run_workspace
    from allfold.application.task_clients import IndependentClientFactory
    from allfold.application.workspace_tasks import WorkspaceTaskHost
    from allfold.persistence.library_models import DirectIdentity
    from integrated_run_helpers import EmptyLookup
    from test_document_metadata import envelope
    from test_integrated_run import config, evidence, client_for
    import httpx

    path, _ = config(tmp_path)
    path.write_text(path.read_text() + 'enabled_providers: [pubmed]\n')
    with capture_run_workspace(path):
        pass
    original_metadata = PaperMetadata(title='Saved title', abstract='Saved abstract',
        authors=({'name':'Saved author'},))
    with PaperRepository.open(tmp_path / 'workspace') as repository:
        original = repository.create_or_match(repository.workspace_id,
            direct_ids=ExternalIds(pmid='42', doi=saved_doi), metadata=original_metadata,
            additional_identities=(DirectIdentity('pmid', '43'),)).paper

    class Bridge:
        def __init__(self):
            self.started, self.operation, self.identities = Event(), Future(), []
        def execute(self, action, payload, *args, **kwargs):
            if action == 'release_workflow_pages':
                future = Future(); future.set_result({'released': True}); return future
            assert action == 'extract_paper_metadata'
            self.identities.append(payload['identity'])
            self.started.set()
            return self.operation
        def cancel_task(self, *_):
            pass

    bridge = Bridge()
    def response(request):
        selector = request.url.params['filter']
        rows = []
        if positive_crossref and selector.startswith('doi:'):
            rows = [{'DOI': doi, 'type': 'journal-article',
                'accepted': {'date-parts': [[2026, 9, 3 if doi == saved_doi else 4]]},
                'link': [{'URL': 'https://example.org/' + doi.rsplit('/', 1)[-1] + '.pdf', 'content-type': 'application/pdf'}]}
                for doi in (item.removeprefix('doi:') for item in selector.split(','))]
        return httpx.Response(200, json={'message': {'items': rows, 'total-results': len(rows)}})
    def factory(provider, **kwargs):
        return (provider_client(provider, transport=httpx.MockTransport(response), interval=0, **kwargs)
            if provider == 'crossref' else EmptyLookup(provider, **kwargs))
    host = WorkspaceTaskHost(path, bridge=bridge,
        factory=IndependentClientFactory(path, client_factory=factory))
    try:
        result = run_integrated(path, client_factory=client_for((evidence(),)), lookup_factory=EmptyLookup,
            workspace_tasks=host)
        assert result.facts.existing_papers == 1 and result.facts.created_papers == 0
        assert bridge.started.wait(2), 'A newly confirmed DOI must enable the first Document collection'
        assert not bridge.operation.done(), 'Run returns with the accepted Document collection still active'
        assert bridge.identities == [{'doi': saved_doi or '10.5555/formal'}]
        # API collection can still commit/close SQLite sidecars while Document
        # waits. Read through the same owner gate used by the application.
        with host.current().paper_gate(), PaperRepository.open(tmp_path / 'workspace') as repository:
            queued = repository.get(original.id)
        assert {(item.namespace, item.value) for item in queued.identities} == {
            ('pmid', '42'), ('pmid', '43'), ('doi', '10.5555/formal'),
            *((('doi', saved_doi),) if saved_doi else ())}
        assert queued.metadata.title == original.metadata.title
        assert queued.metadata.abstract == original.metadata.abstract
        assert queued.metadata.authors == original.metadata.authors
        task = host.current().admit(direct_ids=ExternalIds(pmid='42'), metadata=original_metadata,
            branches=ProductionCollectionService(host).plan(paper=queued))
        bridge.operation.set_result(envelope(abstract='Automatic replacement', dates=[{'value':'2026-10-04','precision':'day'}]))
        completed = task.future.result(3)
        assert completed.id == original.id and completed.collection_status == 'completed', completed.collection.branches
        assert completed.metadata.title == 'Saved title' and completed.metadata.authors == original.metadata.authors
        assert completed.metadata.abstract == 'Saved abstract'
        expected_dates = {'2026-10-04'} | ({'2026-09-04'} if positive_crossref else set())
        if positive_crossref and saved_doi: expected_dates.add('2026-09-03')
        assert set(completed.metadata.ordinary_dates) == expected_dates
        crossref, = (fact for fact in completed.metadata.discovery_facts if fact.source == 'crossref')
        assert crossref.target_doi == (saved_doi or '10.5555/formal')
        assert len(crossref.candidates) == int(positive_crossref)
        assert {branch.name: branch.state for branch in completed.collection.branches} == {
            'document': 'completed', 'necessary-api': 'completed'}
    finally:
        if not bridge.operation.done(): bridge.operation.set_result(envelope())
        host.shutdown(); host.join()


@pytest.mark.parametrize('primary_pmid', ['42', '43'])
def test_doi_free_run_collects_saved_pmid_aliases_when_only_one_is_rediscovered(tmp_path, primary_pmid):
    import httpx
    from allfold.application.collection_planner import ProductionCollectionService
    from allfold.application.collection_runtime import TaskHandle
    from allfold.application.integrated_run import run_integrated
    from allfold.application.provider_lookup import provider_client
    from allfold.application.run_commit import capture_run_workspace
    from allfold.application.task_clients import IndependentClientFactory
    from allfold.application.workspace_tasks import WorkspaceTaskHost
    from allfold.persistence.library_models import DirectIdentity, MetadataDelta
    from integrated_run_helpers import EmptyLookup
    from test_integrated_run import config, evidence, client_for

    path, _ = config(tmp_path)
    path.write_text(path.read_text() + 'enabled_providers: [pubmed]\n')
    with capture_run_workspace(path): pass
    with PaperRepository.open(tmp_path / 'workspace') as repository:
        created = repository.create_or_match(repository.workspace_id, direct_ids=ExternalIds(pmid=primary_pmid),
            metadata=PaperMetadata(title='Saved title', publication_type='journal')).paper
        saved = repository.merge_metadata(created.token, MetadataDelta(),
            direct_ids=ExternalIds(pmid='43' if primary_pmid == '42' else '42'))
        assert saved.primary_identity == DirectIdentity('pmid', primary_pmid)
    calls = []
    def response(request):
        calls.append(request)
        if request.url.path.endswith('esummary.fcgi'):
            pmids = request.url.params['id'].split(',')
            return httpx.Response(200, json={'result': {'uids': pmids, **{pmid: {'uid': pmid,
                **({'pubdate': '2026 Sep 3'} if pmid == '43' else {})} for pmid in pmids}}})
        assert request.url.host == 'www.ebi.ac.uk'
        query = request.url.params['query']
        rows = ([{'source': 'MED', 'id': '43', 'title': 'Alias article',
            'abstractText': 'Useful alias abstract', 'firstPublicationDate': '2026-09-03'}]
            if 'EXT_ID:43' in query else [])
        return httpx.Response(200, json={'hitCount': len(rows), 'resultList': {'result': rows}})
    def factory(provider, **kwargs):
        return (provider_client(provider, interval=0, transport=httpx.MockTransport(response), **kwargs)
            if provider in {'pubmed', 'europe_pmc'} else EmptyLookup(provider, **kwargs))
    host = WorkspaceTaskHost(path, factory=IndependentClientFactory(path, client_factory=factory))
    try:
        result = run_integrated(path, client_factory=client_for((evidence(doi=None, pmid='42'),)),
            lookup_factory=EmptyLookup, workspace_tasks=host)
        assert result.facts.existing_papers == 1 and result.facts.created_papers == 0
        admission = host.current().admit(direct_ids=ExternalIds(pmid='42'), metadata=saved.metadata,
            branches=ProductionCollectionService(host).plan(paper=saved))
        completed = admission.future.result(3) if isinstance(admission, TaskHandle) else admission
        summary, = (request for request in calls if request.url.path.endswith('esummary.fcgi'))
        assert summary.url.params['id'] == '42,43'
        associations, = (request for request in calls if request.url.host == 'www.ebi.ac.uk')
        assert all('EXT_ID:' + pmid in associations.url.params['query'] for pmid in ('42', '43'))
        assert len(calls) == 2  # Each exact capability is batched and queried once.
        assert completed.id == saved.id and completed.primary_identity == DirectIdentity('pmid', primary_pmid)
        assert {DirectIdentity('pmid', '42'), DirectIdentity('pmid', '43')} <= set(completed.identities)
        assert completed.metadata.title == 'Saved title'
        assert completed.metadata.abstract == 'Useful alias abstract'
        assert completed.metadata.ordinary_dates == ('2026-09-03',)
        assert completed.collection_status == 'completed'
        assert {branch.name: branch.state for branch in completed.collection.branches} == {
            'document': 'skipped', 'necessary-api': 'completed'}
    finally:
        host.shutdown(); host.join()


def test_production_run_preserves_parent_service_fairness_while_other_documents_wait(tmp_path):
    from concurrent.futures import Future
    from dataclasses import replace
    from threading import Event
    from allfold.application.browser_runtime import BrowserTaskLock
    from allfold.application.coordinators.login import ServicePreparation
    from allfold.application.integrated_run import run_integrated
    from allfold.application.run_commit import capture_run_workspace
    from allfold.application.task_clients import IndependentClientFactory
    from allfold.application.workspace_tasks import WorkspaceTaskHost
    from allfold.config import AccessService, JournalConfig
    from allfold.persistence.user_state import load_user_state, compare_write_user_state
    from integrated_run_helpers import EmptyLookup
    from test_document_metadata import envelope
    from test_integrated_run import config, evidence, client_for

    path, _ = config(tmp_path)
    path.write_text(path.read_text() + 'enabled_providers: [pubmed]\n')
    services = (AccessService.create('Service A', 'https://a.example.org'),
        AccessService.create('Service B', 'https://b.example.org'))
    saved = load_user_state(path)
    compare_write_user_state(path, replace(saved.state, access_services=services, journals=tuple(
        JournalConfig(name=name, issn=issn, access_service_id=service.id)
        for name, issn, service in zip(('A', 'B'), ('0006-341X', '0090-5364'), services))), saved.revision)
    rows = tuple(evidence(doi=f'10.5555/{name}', pmid=str(42 + index)).model_copy(update={
        'monitor_journal_issns': (('0006-341X' if index < 2 else '0090-5364'),)}) for index, name in enumerate(('a1', 'a2', 'b')))
    with capture_run_workspace(path):
        pass

    class Login:
        def prepared_authority(self, _, service_id):
            index = next(index for index, service in enumerate(services) if service.id == service_id)
            return ServicePreparation(status='Opened', page_id=71 + index)
    class Bridge:
        def __init__(self):
            self.started = {row.external_ids.doi: Event() for row in rows}
            self.operations = {doi: Future() for doi in self.started}
            self.bindings = {}
        def execute(self, action, payload, *args, **kwargs):
            if action == 'release_workflow_pages':
                future = Future(); future.set_result({'released': True}); return future
            assert action == 'extract_paper_metadata'
            doi = payload['identity']['doi']
            self.bindings[doi] = payload['service_id']
            self.started[doi].set()
            return self.operations[doi]
        def cancel_task(self, *_):
            pass
    bridge = Bridge()
    host = WorkspaceTaskHost(path, bridge=bridge, login=Login(), browser_lock=BrowserTaskLock(),
        factory=IndependentClientFactory(path, client_factory=EmptyLookup))
    try:
        first = run_integrated(path, client_factory=client_for(rows[:2]), lookup_factory=EmptyLookup, workspace_tasks=host)
        assert first.facts.created_papers == 2
        started = all(bridge.started[row.external_ids.doi].wait(2) for row in rows[:2])
        with PaperRepository.open(tmp_path / 'workspace') as repository:
            first_papers = repository.list_papers()
        assert started, [(paper.metadata.journal_issns, paper.collection) for paper in first_papers]
        second = run_integrated(path, client_factory=client_for(rows[2:]), lookup_factory=EmptyLookup, workspace_tasks=host)
        assert second.facts.created_papers == 1
        assert bridge.started['10.5555/b'].wait(2), 'Service B must use the remaining parent and leaf capacity'
        assert bridge.bindings == {'10.5555/a1': services[0].id, '10.5555/a2': services[0].id,
            '10.5555/b': services[1].id}
        assert not any(future.done() for future in bridge.operations.values())
    finally:
        for future in bridge.operations.values(): future.set_result(envelope())
        host.shutdown(); host.join()


def test_background_crossref_exact_and_reverse_keep_saved_contact_and_owned_scope(tmp_path):
    from concurrent.futures import Future
    from contextlib import contextmanager
    from dataclasses import replace
    from threading import Event
    from types import SimpleNamespace
    import httpx
    from allfold.application.browser_runtime import BrowserTaskLock
    from allfold.application.collection_planner import ProductionCollectionService
    from allfold.application.integrated_run import run_integrated
    from allfold.application.provider_lookup import provider_client
    from allfold.application.run_commit import capture_run_workspace
    from allfold.application.task_clients import IndependentClientFactory
    from allfold.application.workspace_tasks import WorkspaceTaskHost
    from allfold.config import AccessService
    from allfold.persistence.user_state import compare_write_user_state, load_user_state
    from allfold.web.settings_guard import accept_task_configuration
    from integrated_run_helpers import EmptyLookup
    from test_document_metadata import envelope
    from test_integrated_run import config, evidence, client_for

    path, _ = config(tmp_path)
    path.write_text(path.read_text() + 'enabled_providers: [pubmed]\ncrossref_mailto: collector@example.org\n')
    old_service = AccessService.create('Original Service', 'https://original.example/')
    new_service = AccessService.create('Future Service', 'https://future.example/')
    saved = load_user_state(path)
    journal = saved.state.journals[0].model_copy(update={'access_service_id': old_service.id})
    compare_write_user_state(path, replace(saved.state, journals=(journal,),
        access_services=(old_service, new_service)), saved.revision)
    with capture_run_workspace(path): pass
    calls, owned, closed, cancellations = [], [], [], []
    accessed = []
    foreground_cancel, reverse_started, release_reverse = Event(), Event(), Event()
    def respond(request):
        calls.append(request)
        if 'relation.type:' in request.url.params.get('filter', ''):
            reverse_started.set(); assert release_reverse.wait(3)
        return httpx.Response(200, json={'message': {'items': [], 'total-results': 0}})
    @contextmanager
    def factory(provider, **kwargs):
        if provider != 'crossref':
            with EmptyLookup(provider, **kwargs) as client: yield client
            return
        with provider_client(provider, interval=0, transport=httpx.MockTransport(respond), **kwargs) as client:
            owned.append(client)
            cancellations.append(kwargs['cancel_event'])
            yield client
        closed.append(client)
    class Bridge:
        def execute(self, action, payload, *args, **kwargs):
            if action == 'extract_paper_metadata':
                accessed.append(payload['service_id'])
            future = Future(); future.set_result({'released': True} if action == 'release_workflow_pages' else envelope()); return future
        def cancel_task(self, *_): pass
    bridge, browser_lock = Bridge(), BrowserTaskLock()
    host = WorkspaceTaskHost(path, bridge=bridge, browser_lock=browser_lock,
        factory=IndependentClientFactory(path, client_factory=factory))
    app = SimpleNamespace(state=SimpleNamespace(workspace_tasks=host, settings_write_lock=host.settings_lock,
        electron_bridge=bridge, browser_task_lock=browser_lock, config_path=path))

    def discovery_records():
        # A successful save while the parent is still retrieving results must
        # leave both the old Journal allocation and contact on its handoff.
        path.write_text(path.read_text().replace('collector@example.org', 'future@example.org'))
        current = load_user_state(path)
        updated = journal.model_copy(update={'access_service_id': new_service.id})
        compare_write_user_state(path, replace(current.state, journals=(updated,)), current.revision)
        accept_task_configuration(app)
        return (evidence().model_copy(update={'monitor_journal_issns': journal.identifiers}),)

    try:
        result = run_integrated(path, client_factory=client_for(discovery_records), lookup_factory=EmptyLookup,
            cancel_event=foreground_cancel, workspace_tasks=host)
        assert result.facts.created_papers == 1 and reverse_started.wait(2)
        with PaperRepository.open(tmp_path / 'workspace') as repository: paper, = repository.list_papers()
        task = host.current().admit(direct_ids=ExternalIds(doi='10.5555/formal'), metadata=paper.metadata,
            branches=ProductionCollectionService(host).plan(paper=paper))
        # Its captured guard/cancellation survive foreground closure and unrelated input changes.
        foreground_cancel.set()
        path.write_text(path.read_text().replace('keyword_expression: learning', 'keyword_expression: changed'))
        release_reverse.set()
        assert task.future.result(3).collection_status == 'completed'
        assert accessed == [old_service.id]
        assert host.capture_inputs().config.journals[0].access_service_id == new_service.id
        assert host.capture_inputs().config.crossref_mailto == 'future@example.org'
        assert len(calls) == 2 and all(request.url.params.get('mailto') == 'collector@example.org' for request in calls)
        assert {'doi:10.5555/formal', 'relation.type:is-preprint-of,relation.object:10.5555/formal'} == {
            request.url.params['filter'] for request in calls}
        assert len(owned) == 1 and owned == closed
        assert cancellations[0] is not foreground_cancel and not cancellations[0].is_set()
        with pytest.raises(RuntimeError, match='closed'): owned[0].request('/late', {})
    finally:
        release_reverse.set(); host.shutdown(); host.join()


def test_direct_preprint_pmid_and_related_work_are_necessary_purposes(tmp_path):
    from allfold.application.necessary_metadata import NecessaryRequest, necessary_requests
    from allfold.application.collection_planner import ProductionCollectionService
    from allfold.models import MetadataSource, ProviderRecordRef, ProviderWorkEvidence
    from datetime import datetime, timezone
    from test_integrated_run import config
    _, settings = config(tmp_path)
    row = ProviderWorkEvidence(provenance=MetadataSource(provider='pubmed', record_id='42',
        retrieved_at=datetime.now(timezone.utc)), external_ids=ExternalIds(pmid='42'), publication_type='preprint',
        related_ids=(ProviderRecordRef(provider='openalex', record_id='W123'),))
    assert NecessaryRequest('pubmed', 'pmid', '42', 'fetch-preprint') in necessary_requests((row,),
        root_ids={('pmid', '42')}, providers=('pubmed',))
    plan = ProductionCollectionService(None).plan(metadata=PaperMetadata(title='Preprint', publication_type='preprint'),
        identities={('pmid', '42')}, records=(row,), config=settings)
    assert 'openalex' in plan[1].providers


@pytest.mark.parametrize('next_provider', ['pubmed', 'wos'])
def test_http_run_hands_off_real_branches_and_next_run_cancel_preserves_them(tmp_path, monkeypatch, next_provider):
    from concurrent.futures import Future
    from threading import Event
    import httpx
    from fastapi.testclient import TestClient
    from allfold.application.collection_runtime import WorkspaceRegistry
    from allfold.providers.integrated import DiscoveryClient
    from allfold.web.app import create_app
    from allfold.application.run_state import read_last_run_snapshot
    from test_document_metadata import envelope
    from test_pubmed_discovery import article
    from test_integrated_run import config

    path, _ = config(tmp_path, enabled=('pubmed',))
    path.write_text(path.read_text() + 'enabled_providers: [pubmed]\nfrom_month: 2026-10\nto_month: 2026-10\n')
    if next_provider == 'wos':
        from dataclasses import replace
        from allfold.config import AccessService
        from allfold.persistence.user_state import load_user_state, compare_write_user_state
        saved=load_user_state(path)
        compare_write_user_state(path,replace(saved.state,access_services=(AccessService.create(
            'Web of Science','https://www.webofscience.com/'),)),saved.revision)
    api_started, release_api, second_search, release_second = (Event() for _ in range(4))
    first_handoff = Future()
    register_collection = WorkspaceRegistry.register

    def capture_handoff(registry, handle):
        registered = register_collection(registry, handle)
        if not first_handoff.done():
            first_handoff.set_result(registered)
        return registered

    monkeypatch.setattr(WorkspaceRegistry, 'register', capture_handoff)
    search_count, calls, closed = [], [], []
    def transport(request):
        calls.append(request)
        if request.url.path.endswith('esearch.fcgi'):
            search_count.append(request)
            if len(search_count) == 2:
                second_search.set()
                assert release_second.wait(5)
            return httpx.Response(200, json={'esearchresult': {'count':'1', 'idlist':['42'], 'webenv':'fixture', 'querykey':'1'}})
        if request.url.path.endswith('efetch.fcgi'):
            return httpx.Response(200, text='<PubmedArticleSet>' + article('42','0006-341X','10.5555/formal') + '</PubmedArticleSet>')
        if request.url.host == 'api.openalex.org':
            return httpx.Response(200, json={'results':[], 'meta':{'count':0}})
        if request.url.host == 'api.crossref.org':
            api_started.set()
            assert release_api.wait(5)
            items = [] if 'relation.type:' in request.url.params.get('filter','') else [{'DOI':'10.5555/formal',
                'type':'journal-article', 'accepted':{'date-parts':[[2026,9,13]]}}]
            return httpx.Response(200,json={'message':{'items':items,'total-results':len(items)}})
        if request.url.host == 'www.ebi.ac.uk':
            return httpx.Response(200,json={'hitCount':0,'resultList':{'result':[]}})
        raise AssertionError(str(request.url))
    original_init, original_exit = DiscoveryClient.__init__, DiscoveryClient.__exit__
    def init(self, provider, **kwargs):
        original_init(self, provider, transport=httpx.MockTransport(transport), interval=0, **kwargs)
    def exit_client(self, *args):
        original_exit(self,*args)
        closed.append((self.provider, self))
    monkeypatch.setattr(DiscoveryClient,'__init__',init)
    monkeypatch.setattr(DiscoveryClient,'__exit__',exit_client)
    class Bridge:
        connected, closing = True, False
        def __init__(self):
            self.entered, self.future, self.cancels = Event(), Future(), []
            self.export, self.actions = Future(), []
        def execute(self, action, payload, *args, **kwargs):
            self.actions.append(action)
            if action == 'wos_query':
                done=Future();done.set_result(dict(page_id=71,total=1,batch_limit=1));return done
            if action == 'wos_export':
                second_search.set()
                return self.export
            if action == 'release_workflow_pages':
                done=Future();done.set_result({'released':True});return done
            assert action == 'extract_paper_metadata'
            self.entered.set()
            return self.future
        def cancel_task(self,*target): self.cancels.append(target)
        def cancel_workflow(self,*target): self.cancels.append(target)
        def finish_disconnected(self): pass
    bridge=Bridge()
    app=create_app(path,electron_bridge=bridge)
    if next_provider == 'wos':
        from allfold.application.coordinators.login import ServicePreparation
        monkeypatch.setattr(app.state.login,'prepared_authority',lambda *_: ServicePreparation(status='Opened', page_id=71))
    from contextlib import ExitStack
    def release_blocked():
        release_api.set();release_second.set()
        if not bridge.future.done(): bridge.future.set_result(envelope())
        if not bridge.export.done(): bridge.export.set_result({})
    try:
        with TestClient(app,base_url='http://localhost') as client, ExitStack() as exits:
            exits.callback(release_blocked)
            csrf=client.get('/api/ui-next/settings').json()['csrf_token']
            assert client.post('/api/ui-next/run',json={'csrf_token':csrf}).status_code == 200
            assert bridge.entered.wait(3) and api_started.wait(3)
            app.state.run_coordinator.join()
            first=client.get('/api/ui-next/run').json()
            assert first['snapshot']['status'] == 'FINISHED'
            assert first['current_result']['created_papers'] == 1
            assert any(provider == 'pubmed' for provider,_ in closed)
            projection=client.get('/api/ui-next/workspace').json()
            papers=[paper for subject in projection['subjects'] for journal in subject['journals'] for paper in journal['papers']]
            assert len(papers) == 1
            paper=papers[0]
            assert paper['title'] == 'Native causal title'
            assert paper['collection']['status'] in {'queued','running'}
            base_id=paper['id']
            collection = first_handoff.result(timeout=3)
            assert str(collection.paper_id) == base_id
            assert collection.source_run_id == first['snapshot']['task_id']
            first_snapshot=read_last_run_snapshot(tmp_path/'workspace')
            if next_provider == 'wos':
                path.write_text(path.read_text().replace('enabled_providers: [pubmed]','enabled_providers: [wos]'))
            assert client.post('/api/ui-next/run',json={'csrf_token':csrf}).status_code == 200
            assert second_search.wait(3)
            second_id=app.state.run_coordinator.snapshot().task_id
            assert client.post('/api/ui-next/run',json={'csrf_token':csrf}).status_code == 409
            assert client.post('/api/ui-next/run/cancel',json={'csrf_token':csrf,'task_id':second_id}).status_code == 200
            assert bridge.cancels == ([(second_id,)] if next_provider == 'wos' else [])
            if next_provider == 'wos':
                assert {'wos_query','wos_export'} <= set(bridge.actions)
                bridge.export.set_result({})
            release_second.set()
            app.state.run_coordinator.join()
            assert client.get('/api/ui-next/run').json()['snapshot']['status'] == 'FINISHED'
            assert read_last_run_snapshot(tmp_path/'workspace') == first_snapshot
            assert not bridge.future.done()
            release_api.set()
            bridge.future.set_result(envelope(abstract='Late DOM abstract',
                dates=[{'value': '2026-10-04', 'precision': 'day'}]))
            finished = collection.future.result(timeout=5)
            assert finished.collection_status == 'completed'
            late=client.get('/api/ui-next/workspace').json()['subjects'][0]['journals'][0]['papers'][0]
            assert late['id'] == base_id and late['abstract'] == 'METHODS: Study abstract'
            assert late['collection']['status'] == 'completed'
            assert late['collection']['attempt'] == paper['collection']['attempt']
            assert not late['occupancy']['collection']
            assert {'2026-09-13','2026-10-04'} <= set(late['ordinary_dates'])
            assert read_last_run_snapshot(tmp_path/'workspace') == first_snapshot
            assert not any(request.url.path.endswith('esummary.fcgi') for request in calls)
            assert sum(request.url.path.endswith('efetch.fcgi') for request in calls) == 1
    finally:
        release_api.set();release_second.set()
        if not bridge.future.done(): bridge.future.set_result(envelope())
        if not bridge.export.done(): bridge.export.set_result({})
        app.state.workspace_tasks.shutdown();app.state.workspace_tasks.join()


def test_journal_name_does_not_grant_service_and_ambiguous_issn_keeps_base(tmp_path):
    from dataclasses import replace
    from allfold.application.collection_planner import ProductionCollectionService
    from allfold.config import JournalConfig
    from test_integrated_run import config
    _, settings=config(tmp_path)
    settings=replace(settings,journals=(JournalConfig(name='Test',issn='0006-341X',access_service_id='svc_'+'a'*32),))
    planner=ProductionCollectionService(None)
    unbound=planner.plan(metadata=PaperMetadata(title='Name only',journal='Test'),
        identities={('doi','10.5555/formal')},config=settings)
    assert unbound[0].service_id is None
    settings=replace(settings,journals=(*settings.journals,
        JournalConfig(name='Other',issn='0006-341X',access_service_id='svc_'+'b'*32)))
    branches=planner.plan(metadata=PaperMetadata(title='Base',journal='Test',journal_issns=('0006-341X',)),
        identities={('doi','10.5555/formal')},config=settings)
    assert branches[0].skip_reason is None and branches[0].run is not None


def test_ambiguous_service_fails_document_without_losing_base_or_api(tmp_path):
    from dataclasses import replace
    from allfold.application.collection_planner import ProductionCollectionService
    from allfold.application.collection_runtime import WorkspaceRegistry
    from allfold.application.task_clients import IndependentClientFactory
    from allfold.config import JournalConfig
    from integrated_run_helpers import EmptyLookup
    from test_integrated_run import config
    path,settings=config(tmp_path)
    settings=replace(settings,journals=tuple(JournalConfig(name=name,issn='0006-341X',access_service_id='svc_'+token*32)
        for name,token in (('First','a'),('Second','b'))))
    metadata=PaperMetadata(title='Readable base',journal_issns=('0006-341X',))
    branches=ProductionCollectionService(None).plan(metadata=metadata,
        identities={('doi','10.5555/formal')},config=settings)
    workspace=tmp_path/'workspace';workspace.mkdir()
    with PaperRepository.create(workspace): pass
    factory=IndependentClientFactory(path,client_factory=EmptyLookup)
    from allfold.application.workspace_tasks import WorkspaceTaskHost
    host=WorkspaceTaskHost(path,factory=factory)
    registry=host.current()
    try:
        task=registry.submit(direct_ids=ExternalIds(doi='10.5555/formal'),metadata=metadata,branches=branches)
        settled=task.future.result(3)
        assert settled.metadata.title == 'Readable base' and settled.collection_status == 'failed'
        assert {branch.name:branch.state for branch in settled.collection.branches} == {
            'document':'failed','necessary-api':'completed'}
    finally:
        registry.shutdown();registry.join();factory.close()


def test_base_does_not_seal_first_public_before_reverse_and_new_native_family(tmp_path):
    from concurrent.futures import Future
    from threading import Event
    import httpx
    from allfold.application.collection_planner import ProductionCollectionService
    from allfold.application.integrated_run import run_integrated
    from allfold.application.provider_lookup import provider_client
    from allfold.application.task_clients import IndependentClientFactory
    from allfold.application.workspace_tasks import WorkspaceTaskHost
    from allfold.application.run_commit import capture_run_workspace
    from allfold.models import EvidenceDate, EvidenceDateKind, ProviderRecordRef
    from integrated_run_helpers import EmptyLookup
    from test_integrated_run import config, evidence, client_for
    from test_document_metadata import envelope
    path,_=config(tmp_path)
    path.write_text(path.read_text()+'enabled_providers: [pubmed]\n')
    formal=evidence().model_copy(update={
        'related_ids':(ProviderRecordRef(provider='arxiv',record_id='2201.12345',relation='preprint'),),
        'dates':(EvidenceDate(kind=EvidenceDateKind.PREPRINT,year=2022,month=1,day=2,
            provider='arxiv',record_id='2201.12345',publication_type='preprint',first_version=True),)})
    reversed_started,release_reverse,native_started,release_native=(Event() for _ in range(4))
    def response(request):
        if request.url.path.startswith('/details/'):
            native_started.set();assert release_native.wait(5)
            return httpx.Response(200,json={'messages':[{'status':'ok'}],'collection':[{
                'doi':'10.64898/earlier','server':'medrxiv','published':'10.5555/formal','version':'1','date':'2019-01-02'}]})
        if 'relation.type:' in request.url.params.get('filter',''):
            reversed_started.set();assert release_reverse.wait(5)
            rows=[{'DOI':'10.64898/earlier','type':'posted-content','publisher':'medrxiv',
                'relation':{'is-preprint-of':[{'id-type':'doi','id':'10.5555/formal'}]}}]
        elif request.url.params.get('filter') == 'doi:10.5555/formal':
            rows=[{'DOI':'10.5555/formal','type':'journal-article'}]
        else:
            rows=[{'DOI':'10.64898/earlier','type':'posted-content','publisher':'medrxiv'}]
        return httpx.Response(200,json={'message':{'items':rows,'total-results':len(rows)}})
    def factory(provider,**kwargs):
        if provider in {'crossref','medrxiv'}:
            return provider_client(provider,transport=httpx.MockTransport(response),interval=0,**kwargs)
        return EmptyLookup(provider,**kwargs)
    class Bridge:
        def execute(self,action,*args,**kwargs):
            future=Future();future.set_result({'released':True} if action=='release_workflow_pages' else envelope());return future
        def cancel_task(self,*args): pass
    with capture_run_workspace(path): pass
    clients=IndependentClientFactory(path,client_factory=factory)
    host=WorkspaceTaskHost(path,factory=clients,bridge=Bridge())
    try:
        result=run_integrated(path,client_factory=client_for((formal,)),lookup_factory=EmptyLookup,workspace_tasks=host)
        assert result.facts.created_papers == 1 and reversed_started.wait(3)
        with PaperRepository.open(tmp_path/'workspace') as repository:
            base,=repository.list_papers()
        assert base.metadata.first_public_at is None and base.metadata.preprint_evidence
        release_reverse.set();assert native_started.wait(3)
        with PaperRepository.open(tmp_path/'workspace') as repository:
            assert repository.get(base.id).metadata.first_public_at is None
        captured=host.current().admit(direct_ids=ExternalIds(doi='10.5555/formal'),metadata=base.metadata,
            branches=ProductionCollectionService(host).plan(paper=base))
        release_native.set()
        completed=captured.future.result(5)
        assert completed.collection_status == 'completed'
        assert completed.id == base.id and completed.metadata.first_public_at == '2019-01-02'
    finally:
        release_reverse.set();release_native.set();host.shutdown();host.join()


def test_complete_foreground_capabilities_reuse_first_public_without_requests(tmp_path):
    from allfold.application.collection_planner import ProductionCollectionService
    from allfold.application.necessary_metadata import NecessaryRequest, VerifiedResponse
    from allfold.canonicalize import completion_metadata
    from allfold.models import EvidenceDate, EvidenceDateKind, ProviderRecordRef
    from test_necessary_metadata import record, execute
    from test_integrated_run import config
    formal=record(title='Formal',journal='Test',related_ids=(ProviderRecordRef(
        provider='arxiv',record_id='2201.12345',relation='preprint'),))
    import httpx
    from allfold.providers.supplemental import SupplementalClient
    atom='<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/2201.12345v3</id><published>2022-01-02T00:00:00Z</published></entry></feed>'
    with SupplementalClient('arxiv',interval=0,transport=httpx.MockTransport(lambda _:httpx.Response(200,text=atom))) as parser:
        native_records=parser.lookup('arxiv','2201.12345')
    records=(formal,*native_records)
    exact=VerifiedResponse(NecessaryRequest('crossref','doi','10.5555/formal','exact'),(formal,))
    reverse=VerifiedResponse(NecessaryRequest('crossref','doi','10.5555/formal','reverse'),())
    native=VerifiedResponse(NecessaryRequest('arxiv','arxiv','2201.12345','native'),native_records)
    roots={('doi','10.5555/formal')}
    planner=ProductionCollectionService(None)
    canonical=completion_metadata(records)
    partial=planner.base_metadata(canonical,identities=roots,records=records,facts=(exact,
        VerifiedResponse(native.request,native_records,complete=False)))
    assert partial.first_public_at is None
    complete=planner.base_metadata(canonical,identities=roots,records=records,facts=(exact,reverse,native))
    assert complete.first_public_at == '2022-01-02'
    _,settings=config(tmp_path)
    api=planner.plan(metadata=complete,identities=roots,records=records,facts=(exact,reverse,native),config=settings)[1]
    saved,clients=execute(tmp_path,api,metadata=complete,
        transport=lambda _: pytest.fail('Complete foreground capability was requested twice'))
    assert saved.metadata.first_public_at == '2022-01-02' and saved.collection_status == 'completed'
    assert clients == []


def test_public_retry_service_checks_exact_attempt_and_only_pending_api_access(tmp_path):
    from concurrent.futures import Future
    import httpx
    from allfold.application.browser_runtime import BrowserTaskLock
    from allfold.application.collection_planner import ProductionCollectionService
    from allfold.application.coordinators.login import ServicePreparation
    from allfold.application.provider_lookup import provider_client
    from allfold.application.run_commit import capture_run_workspace
    from allfold.application.task_clients import IndependentClientFactory
    from allfold.application.workspace_tasks import WorkspaceTaskHost
    from allfold.persistence.paper_repository import StaleWriteError
    from safety_config_helpers import current_mapping_document
    from test_document_metadata import envelope
    from integrated_run_helpers import EmptyLookup
    path,_,_,_=current_mapping_document(tmp_path)
    with capture_run_workspace(path): pass
    fail_api=[True]
    def response(request):
        return httpx.Response(400) if fail_api[0] else httpx.Response(200,json={'message':{'items':[],'total-results':0}})
    def factory(provider,**kwargs):
        return (provider_client(provider,transport=httpx.MockTransport(response),interval=0,**kwargs)
            if provider=='crossref' else EmptyLookup(provider,**kwargs))
    class Login:
        available=True
        captures=0
        def prepared_authority(self,*args):
            self.captures+=1
            return ServicePreparation(status='Opened', page_id=71) if self.available else None
    class Bridge:
        document_calls=0
        def execute(self,action,*args,**kwargs):
            future=Future()
            if action!='release_workflow_pages': self.document_calls+=1
            future.set_result({'released':True} if action=='release_workflow_pages' else envelope())
            return future
        def cancel_task(self,*args): pass
    login,bridge=Login(),Bridge()
    host=WorkspaceTaskHost(path,login=login,bridge=bridge,browser_lock=BrowserTaskLock(),
        factory=IndependentClientFactory(path,client_factory=factory))
    service=ProductionCollectionService(host)
    metadata=PaperMetadata(title='Base',journal_issns=('0006-341X',))
    try:
        registry=host.current()
        task=registry.submit(direct_ids=ExternalIds(doi='10.5555/formal'),metadata=metadata,
            branches=service.plan(metadata=metadata,identities={('doi','10.5555/formal')}))
        failed=task.future.result(3)
        assert failed.collection_status=='failed'
        assert {branch.name:branch.state for branch in failed.collection.branches} == {
            'document':'completed','necessary-api':'failed'}
        login.available=False;capture_count=login.captures
        with pytest.raises(StaleWriteError):
            service.retry(failed.id,workspace_id=failed.workspace_id,expected_token=failed.token,expected_attempt=2)
        with PaperRepository.open(tmp_path/'workspace') as repository:
            assert repository.get(failed.id)==failed
        fail_api[0]=False
        retried=service.retry(failed.id,workspace_id=failed.workspace_id,
            expected_token=failed.token,expected_attempt=1).future.result(3)
        assert retried.collection_status=='completed' and retried.collection.attempt==2
        assert bridge.document_calls==1 and login.captures==capture_count
    finally:
        host.shutdown();host.join()


def test_necessary_branch_discovers_later_native_provider_without_unrelated_credentials(tmp_path):
    import httpx
    from allfold.application.collection_planner import ProductionCollectionService
    from allfold.application.provider_lookup import provider_client
    from allfold.application.task_clients import IndependentClientFactory
    from allfold.application.workspace_tasks import WorkspaceTaskHost
    from test_integrated_run import config

    path, settings = config(tmp_path)
    settings.output_dir.mkdir()
    with PaperRepository.create(settings.output_dir):
        pass
    calls = []
    def respond(request):
        calls.append((request.url.host, request.url.path))
        if request.url.host == 'www.ebi.ac.uk':
            return httpx.Response(200, json={'hitCount': 0, 'resultList': {'result': []}})
        if request.url.path.startswith('/details/'):
            return httpx.Response(200, json={'messages': [{'status': 'ok'}], 'collection': [{
                'doi': '10.64898/earlier', 'server': 'medrxiv', 'published': '10.5555/formal',
                'version': '1', 'date': '2019-01-02'}]})
        selector = request.url.params.get('filter', '')
        if 'relation.type:' in selector:
            rows = [{'DOI': '10.64898/earlier', 'type': 'posted-content', 'publisher': 'medrxiv',
                'relation': {'is-preprint-of': [{'id-type': 'doi', 'id': '10.5555/formal'}]}}]
        elif selector == 'doi:10.5555/formal':
            rows = [{'DOI': '10.5555/formal', 'type': 'journal-article',
                'abstract': 'Verified formal abstract.', 'accepted': {'date-parts': [[2026, 1, 2]]}}]
        else:
            rows = [{'DOI': '10.64898/earlier', 'type': 'posted-content', 'publisher': 'medrxiv'}]
        return httpx.Response(200, json={'message': {'items': rows, 'total-results': len(rows)}})
    def clients(provider, **kwargs):
        assert provider in {'crossref', 'europe_pmc', 'medrxiv'}
        return provider_client(provider, transport=httpx.MockTransport(respond), interval=0, **kwargs)
    host = WorkspaceTaskHost(path, factory=IndependentClientFactory(path, client_factory=clients))
    metadata = PaperMetadata(title='Formal', publication_type='journal')
    plan = ProductionCollectionService(host).plan(metadata=metadata, identities={('doi', '10.5555/formal')}, config=settings)
    try:
        registry = host.current()
        path.with_suffix('.pubmed-secrets.json').write_text('invalid unrelated credentials')
        task = registry.submit(direct_ids=ExternalIds(doi='10.5555/formal'), metadata=metadata, branches=(plan[1],))
        result = task.future.result(3)
        assert result.collection_status == 'completed', result.collection.branches
        assert result.metadata.abstract == 'Verified formal abstract.'
        assert result.metadata.ordinary_dates == ('2026-01-02',)
        assert result.metadata.first_public_at == '2019-01-02'
        assert any(host == 'api.biorxiv.org' and path.startswith('/details/medrxiv/') for host, path in calls)
        assert len(calls) == 5
    finally:
        host.shutdown(); host.join()


@pytest.mark.parametrize('used_before_change', [False, True])
def test_necessary_provider_change_is_local_to_original_provider_subwork(tmp_path, used_before_change):
    from dataclasses import replace
    import httpx
    from allfold.application.necessary_metadata import NecessaryRequest, necessary_metadata_branch
    from allfold.application.provider_lookup import provider_client
    from allfold.application.task_clients import IndependentClientFactory
    from allfold.application.workspace_tasks import WorkspaceTaskHost
    from allfold.integrations.openalex_credentials import read_credential, write_credential
    from test_integrated_run import config

    path, settings = config(tmp_path)
    settings.output_dir.mkdir()
    with PaperRepository.create(settings.output_dir):
        pass
    write_credential(path, provider='pubmed', action='replace', key='original-key', revision='missing')
    calls = []
    def respond(request):
        calls.append(request)
        if request.url.host == 'eutils.ncbi.nlm.nih.gov':
            return httpx.Response(200, json={'result': {'uids': ['42'], '42': {'uid': '42', 'pubdate': '2026 Feb 3'}}})
        return httpx.Response(200, json={'message': {'total-results': 1, 'items': [{
            'DOI': '10.5555/formal', 'type': 'journal-article', 'abstract': 'Independent Crossref evidence.',
            'accepted': {'date-parts': [[2026, 1, 2]]}}]}})
    def clients(provider, **kwargs):
        return provider_client(provider, transport=httpx.MockTransport(respond), interval=0, **kwargs)
    host = WorkspaceTaskHost(path, factory=IndependentClientFactory(path, client_factory=clients))
    branch = necessary_metadata_branch(providers=('crossref', 'pubmed'), discover_relations=False,
        required=(NecessaryRequest('crossref', 'doi', '10.5555/formal', 'exact'),
                  NecessaryRequest('pubmed', 'pmid', '42', 'summary')))
    def run(context):
        if used_before_change:
            with context.provider_operation('pubmed') as (client, _cancel):
                client.request('/initial', {})
        change = host.begin_change(providers=('pubmed',))
        try:
            host.drain_change(change)
            revision = read_credential(path, provider='pubmed')[1]
            write_credential(path, provider='pubmed', action='replace', key='new-key', revision=revision)
            host.publish_configuration(host.read_configuration())
        finally:
            host.finish_change(change)
        # Returning to the original value cannot reauthorize this attempt.
        change = host.begin_change(providers=('pubmed',))
        try:
            host.drain_change(change)
            revision = read_credential(path, provider='pubmed')[1]
            write_credential(path, provider='pubmed', action='replace', key='original-key', revision=revision)
            host.publish_configuration(host.read_configuration())
        finally:
            host.finish_change(change)
        assert not context.cancel_event.is_set()
        branch.run(context)
    try:
        task = host.current().submit(direct_ids=ExternalIds(doi='10.5555/formal', pmid='42'),
            metadata=PaperMetadata(title='Formal', publication_type='journal'), branches=(replace(branch, run=run),))
        result = task.future.result(3)
        assert not task.cancel_event.is_set()
        assert result.collection_status == 'failed'
        assert result.collection.branches[0].reason == 'NecessaryLookupFailed'
        assert result.metadata.abstract == 'Independent Crossref evidence.'
        assert '2026-01-02' in result.metadata.ordinary_dates
        pubmed = [request for request in calls if request.url.host == 'eutils.ncbi.nlm.nih.gov']
        assert len(pubmed) == int(used_before_change)
        if used_before_change:
            assert b'api_key=original-key' in pubmed[0].content
        assert '2026-02-03' not in result.metadata.ordinary_dates
    finally:
        host.shutdown(); host.join()
