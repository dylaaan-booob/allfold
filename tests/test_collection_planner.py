"""Production collection plans retain real document and necessary API branches."""
import pytest

from allfold.models import ExternalIds
from allfold.config import load_config
from allfold.persistence.paper_repository import PaperMetadata, PaperRepository
from library_helpers import admit_test_paper, seed_paper
from library_helpers import submit_test_collection
from safety_config_helpers import current_library


def test_production_plan_has_independent_api_and_explicit_document_access(tmp_path):
    from allfold.application.collection_planner import ProductionCollectionService
    path, *_ = current_library(tmp_path)
    settings = load_config(path)
    workspace = settings.output_dir
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        paper = seed_paper(repository, direct_ids=ExternalIds(doi='10.5555/formal'),
            metadata=PaperMetadata(title='Base', journal='Test', publication_type='journal'))
    branches = ProductionCollectionService(None).plan(paper=paper, config=settings)
    assert [branch.name for branch in branches] == ['document', 'necessary-api']
    assert all(branch.run is not None for branch in branches)
    assert branches[0].service_id is None
    assert branches[1].service_id is None
    assert set(branches[1].providers) == {'pubmed', 'crossref', 'openalex', 'europe_pmc', 'arxiv', 'biorxiv', 'medrxiv'}
    assert branches[1].dynamic_providers


def test_background_crossref_exact_and_reverse_keep_saved_contact_and_owned_scope(tmp_path):
    from concurrent.futures import Future
    from contextlib import contextmanager
    from dataclasses import replace
    from threading import Event
    from types import SimpleNamespace
    import httpx
    from allfold.application.browser_runtime import BrowserTaskLock
    from allfold.application.collection_planner import ProductionCollectionService
    from allfold.application.provider_lookup import provider_client
    from allfold.application.task_clients import IndependentClientFactory
    from allfold.application.workspace_tasks import WorkspaceTaskHost
    from allfold.config import AccessService
    from allfold.persistence.user_state import compare_write_user_state, load_user_state
    from allfold.web.settings_guard import accept_task_configuration
    from provider_test_helpers import EmptyLookup
    from test_document_metadata import envelope

    path, *_ = current_library(tmp_path)
    path.write_text(path.read_text() + 'crossref_mailto: collector@example.org\n')
    old_service = AccessService.create('Original Service', 'https://original.example/')
    new_service = AccessService.create('Future Service', 'https://future.example/')
    saved = load_user_state(path)
    journal = saved.state.journals[0].model_copy(update={'access_service_id': old_service.id})
    compare_write_user_state(path, replace(saved.state, journals=(journal,),
        access_services=(old_service, new_service)), saved.revision)
    storage = tmp_path / 'workspace'
    storage.mkdir()
    with PaperRepository.create(storage):
        pass
    calls, owned, closed, cancellations = [], [], [], []
    accessed = []
    reverse_started, release_reverse = Event(), Event()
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

    try:
        with PaperRepository.open(storage) as repository:
            paper = admit_test_paper(repository, direct_ids=ExternalIds(doi='10.5555/formal'),
                metadata=PaperMetadata(title='Article', journal_issns=journal.identifiers)).paper
        inputs = host.capture_inputs()
        task = host.current().submit(token=paper.token,
            branches=ProductionCollectionService(host).plan(paper=paper, config=inputs.config, browser=inputs.browser),
            inputs=inputs)
        assert reverse_started.wait(2)
        path.write_text(path.read_text().replace('collector@example.org', 'future@example.org'))
        current = load_user_state(path)
        updated = journal.model_copy(update={'access_service_id': new_service.id})
        compare_write_user_state(path, replace(current.state, journals=(updated,)), current.revision)
        accept_task_configuration(app)
        release_reverse.set()
        assert task.future.result(3).collection_status == 'completed'
        assert accessed == [old_service.id]
        assert host.capture_inputs().config.journals[0].access_service_id == new_service.id
        assert host.capture_inputs().config.crossref_mailto == 'future@example.org'
        assert len(calls) == 2 and all(request.url.params.get('mailto') == 'collector@example.org' for request in calls)
        assert {'doi:10.5555/formal', 'relation.type:is-preprint-of,relation.object:10.5555/formal'} == {
            request.url.params['filter'] for request in calls}
        assert len(owned) == 1 and owned == closed
        assert not cancellations[0].is_set()
        with pytest.raises(RuntimeError, match='closed'): owned[0].request('/late', {})
    finally:
        release_reverse.set(); host.shutdown(); host.join()


def test_direct_preprint_pmid_and_related_work_are_necessary_purposes(tmp_path):
    from allfold.application.necessary_metadata import NecessaryRequest, necessary_requests
    from allfold.application.collection_planner import ProductionCollectionService
    from allfold.models import MetadataSource, ProviderRecordRef, ProviderWorkEvidence
    from datetime import datetime, timezone
    path, *_ = current_library(tmp_path)
    settings = load_config(path)
    row = ProviderWorkEvidence(provenance=MetadataSource(provider='pubmed', record_id='42',
        retrieved_at=datetime.now(timezone.utc)), external_ids=ExternalIds(pmid='42'), publication_type='preprint',
        related_ids=(ProviderRecordRef(provider='openalex', record_id='W123'),))
    assert NecessaryRequest('pubmed', 'pmid', '42', 'fetch-preprint') in necessary_requests((row,),
        root_ids={('pmid', '42')}, providers=('pubmed',))
    plan = ProductionCollectionService(None).plan(metadata=PaperMetadata(title='Preprint', publication_type='preprint'),
        identities={('pmid', '42')}, records=(row,), config=settings)
    assert 'openalex' in plan[1].providers


def test_journal_name_does_not_grant_service_and_ambiguous_issn_keeps_base(tmp_path):
    from dataclasses import replace
    from allfold.application.collection_planner import ProductionCollectionService
    from allfold.config import JournalConfig
    path, *_ = current_library(tmp_path)
    settings = load_config(path)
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
    from provider_test_helpers import EmptyLookup
    path, *_ = current_library(tmp_path)
    settings = load_config(path)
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
        task=submit_test_collection(registry, direct_ids=ExternalIds(doi='10.5555/formal'),metadata=metadata,branches=branches)
        settled=task.future.result(3)
        assert settled.metadata.title == 'Readable base' and settled.collection_status == 'failed'
        assert {branch.name:branch.state for branch in settled.collection.branches} == {
            'document':'failed','necessary-api':'completed'}
    finally:
        registry.shutdown();registry.join();factory.close()


def test_public_retry_service_checks_exact_attempt_and_only_pending_api_access(tmp_path):
    from concurrent.futures import Future
    import httpx
    from allfold.application.browser_runtime import BrowserTaskLock
    from allfold.application.collection_planner import ProductionCollectionService
    from allfold.application.coordinators.login import ServicePreparation
    from allfold.application.provider_lookup import provider_client
    from allfold.application.task_clients import IndependentClientFactory
    from allfold.application.workspace_tasks import WorkspaceTaskHost
    from allfold.persistence.paper_repository import StaleWriteError
    from safety_config_helpers import current_library
    from test_document_metadata import envelope
    from provider_test_helpers import EmptyLookup
    path,_,_,_=current_library(tmp_path)
    storage = tmp_path / 'workspace'
    storage.mkdir()
    with PaperRepository.create(storage):
        pass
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
        task=submit_test_collection(registry, direct_ids=ExternalIds(doi='10.5555/formal'),metadata=metadata,
            branches=service.plan(metadata=metadata,identities={('doi','10.5555/formal')}))
        failed=task.future.result(3)
        assert failed.collection_status=='failed'
        assert {branch.name:branch.state for branch in failed.collection.branches} == {
            'document':'completed','necessary-api':'failed'}
        login.available=False;capture_count=login.captures
        with pytest.raises(StaleWriteError):
            service.retry(failed.id,repository_id=failed.repository_id,expected_token=failed.token,expected_attempt=2)
        with PaperRepository.open(tmp_path/'workspace') as repository:
            assert repository.get(failed.id)==failed
        fail_api[0]=False
        retried=service.retry(failed.id,repository_id=failed.repository_id,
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

    path, *_ = current_library(tmp_path)
    settings = load_config(path)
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
        task = submit_test_collection(registry, direct_ids=ExternalIds(doi='10.5555/formal'), metadata=metadata, branches=(plan[1],))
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

    path, *_ = current_library(tmp_path)
    settings = load_config(path)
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
        task = submit_test_collection(host.current(), direct_ids=ExternalIds(doi='10.5555/formal', pmid='42'),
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
