from contextlib import contextmanager
from threading import RLock
from time import monotonic, sleep

import httpx

from allfold.application.body_downloads import BodyDownloadService
from allfold.application.browser_runtime import BrowserTaskLock
from allfold.application.metadata_completion import MetadataCompletionService
from allfold.application.provider_lookup import provider_client
from allfold.application.research import ReadRequest, RecordRef, ResearchService, ResearchTarget, ScreeningRequest
from allfold.application.research_queries import ExactSearch
from allfold.application.task_clients import IndependentClientFactory
from allfold.application.workspace_tasks import WorkspaceTaskHost
from allfold.persistence.paper_models import PaperMetadata
from electron_test_helpers import OfflineBridge
from test_web_app import write_valid_config


@contextmanager
def application(tmp_path, respond, bridge=None, *, config=None):
    if config is None:
        config, _ = write_valid_config(tmp_path)
    bridge = bridge or OfflineBridge()
    factory = IndependentClientFactory(config, client_factory=lambda provider, **kwargs: provider_client(
        provider, **kwargs, interval=0, transport=httpx.MockTransport(respond)))
    settings_lock = RLock()
    browser_lock = BrowserTaskLock(admission_lock=settings_lock)
    host = WorkspaceTaskHost(config, factory=factory, bridge=bridge, browser_lock=browser_lock, settings_lock=settings_lock)
    host.initialize()
    research = ResearchService(host, bridge=bridge, login=None, browser_lock=browser_lock, publish=lambda *_: None,
                               materials=BodyDownloadService(host))
    research.completion = MetadataCompletionService(host, bridge=bridge, login=None, browser_lock=browser_lock)
    try:
        yield research
    finally:
        host.shutdown()
        host.join()


def settled(read):
    deadline = monotonic() + 4
    while monotonic() < deadline:
        if result := read():
            return result
        sleep(0.005)
    raise AssertionError('Task did not settle')


def target(research, name, repository_id=None):
    created = research.create_workspace(name, repository_id)
    return ResearchTarget(repository_id=created['repository_id'], workspace_id=created['workspace'].id)


def select(research, workspace, **record):
    return research.screen(workspace, ScreeningRequest(action='select', records=(RecordRef(**record),)))['items'][0]


def admit(research, workspace, direct_ids, **fields):
    with research.host.research_repository(expected_repository_id=workspace.repository_id) as repository:
        return repository.admit_paper(workspace.workspace_id, direct_ids=direct_ids,
                                      metadata=PaperMetadata(title='Saved title', **fields)).paper


def saved_paper(research, paper):
    with research.host.research_repository(read_only=True, expected_repository_id=paper.repository_id) as repository:
        return repository.get(paper.id)


def finished(research, paper):
    def read():
        result = saved_paper(research, paper)
        return result if result.completion and not result.completion.active else None
    return settled(read)


def empty_europe_pmc_preprints(request):
    assert request.url.path.endswith('/search') and 'HAS_PREPRINT:Y' in request.url.params['query']
    return httpx.Response(200, json={'hitCount': 0, 'resultList': {'result': []}})


def search_ended(research, workspace, query):
    search = research.admit_search(workspace, query)

    def history():
        result = research.read(ReadRequest(scope='search', **workspace.model_dump(), search_id=search['search_id']))['search']
        return result if result['ended_at'] else None

    return settled(history)


def test_select_reuses_full_pubmed_fetch_and_never_restarts_on_another_membership(tmp_path):
    seen = []

    def respond(request):
        if request.url.host == 'www.ebi.ac.uk':
            return empty_europe_pmc_preprints(request)
        seen.append(request.url.path)
        assert request.url.path.endswith('/efetch.fcgi')
        return httpx.Response(200, text='''<PubmedArticleSet><PubmedArticle><MedlineCitation>
              <PMID>41</PMID><Article><ArticleTitle>Metadata from native Search</ArticleTitle>
              <Abstract><AbstractText>Verified abstract.</AbstractText></Abstract></Article>
              </MedlineCitation></PubmedArticle></PubmedArticleSet>''')

    with application(tmp_path, respond) as research:
        workspace = target(research, 'First')
        search_ended(research, workspace, ExactSearch(query_type='exact', provider='pubmed', namespace='pmid', identifiers=('41',)))
        [staging] = research.read(ReadRequest(scope='staging', **workspace.model_dump()))['items']
        result = select(research, workspace, staging_id=staging.staging_id)
        assert result.status == 'selected'
        def completion():
            task = research.completion.read(workspace.repository_id, result.paper_id)
            return task if task and not task.active else None
        task = settled(completion)
        assert task.status == 'completed' and task.operation == 'api'
        other = target(research, 'Second', workspace.repository_id)
        assert select(research, other, paper_id=result.paper_id).status == 'selected'
        assert completion().task_id == task.task_id
        assert seen == ['/entrez/eutils/efetch.fcgi']
        assert not research.read(ReadRequest(scope='search_history', **other.model_dump()))['items']


def test_metadata_default_budget_starts_with_worker_and_explicit_deadline_includes_queue(tmp_path):
    from threading import Event

    entered, release = Event(), Event()
    seen = []

    def respond(request):
        seen.append(str(request.url))
        if not entered.is_set():
            entered.set()
            assert release.wait(3)
        if 'api.crossref.org' in str(request.url):
            return httpx.Response(404)
        return httpx.Response(200, json={'hitCount': 0, 'resultList': {'result': []}, 'meta': {'count': 0}, 'results': []})

    config, _ = write_valid_config(tmp_path)
    config.write_text(config.read_text() + """
workflow:
  scheduler_limit: 1
  scheduler_group_limit: 1
  metadata_execution_seconds: 0.3
""")
    with application(tmp_path, respond, config=config) as research:
        workspace = target(research, 'Queue')
        first = admit(research, workspace, {'doi': '10.5555/queue-first'})
        second = admit(research, workspace, {'doi': '10.5555/queue-second'})
        explicit = admit(research, workspace, {'doi': '10.5555/queue-explicit'})
        try:
            completion = research.completion
            completion.start(workspace.repository_id, first.id, 'api')
            assert entered.wait(2)
            completion.start(workspace.repository_id, second.id, 'api')
            completion.start(workspace.repository_id, explicit.id, 'api', caller_deadline=monotonic() + 0.02)
            assert finished(research, explicit).completion.reason == 'budget_exhausted'
            sleep(0.33)
            assert completion.read(workspace.repository_id, second.id).active
            assert len(seen) == 1
        finally:
            release.set()
        assert finished(research, first).completion.reason == 'budget_exhausted'
        assert finished(research, second).completion.reason != 'budget_exhausted'
        assert any('queue-second' in path for path in seen)
        assert all('queue-explicit' not in path for path in seen)
