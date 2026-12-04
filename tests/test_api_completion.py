"""Completion composes native Provider responses through the shared Search metadata writer."""

from threading import Barrier, Event
from uuid import uuid4

import httpx
import pytest

from allfold.application.research import ReadRequest
from allfold.application.research_queries import ExactSearch
from allfold.models import ExternalIds, ProviderRecordRef
from allfold.persistence.paper_models import DirectIdentity, PaperMetadata
from allfold.persistence.paper_repository import InvalidPaperState, StaleWriteError
from allfold.source_identity import PreprintPlatform
from test_metadata_completion import admit, application, finished, saved_paper, search_ended, select, target


DOI = '10.5555/formal'
ARXIV = '2201.12345'
ARXIV_FEED = f'''<feed xmlns="http://www.w3.org/2005/Atom">
    <entry><id>https://arxiv.org/abs/{ARXIV}v3</id><title>Separate preprint title</title>
      <author><name>Preprint Author</name></author><summary>Separate preprint abstract.</summary>
      <published>2022-01-02T00:00:00Z</published><updated>2022-02-02T00:00:00Z</updated>
      <category term="stat.ML"/></entry></feed>'''


def crossref(items, *, total=None, cursor=None):
    return httpx.Response(200, json={'message': {'total-results': len(items) if total is None else total,
        'items': items, 'next-cursor': cursor}})


def openalex_empty():
    return httpx.Response(200, json={'meta': {'count': 0}, 'results': []})


@pytest.mark.parametrize('doi_in_summary', [True, False])
def test_select_can_complete_a_formal_doi_through_exact_pubmed_identity(tmp_path, doi_in_summary):
    calls = []

    def respond(request):
        if request.url.host == 'api.openalex.org':
            return openalex_empty()
        if request.url.host == 'api.crossref.org':
            return crossref([])
        if 'HAS_PREPRINT:Y' in request.url.params.get('query', ''):
            return httpx.Response(200, json={'hitCount': 0, 'resultList': {'result': []}})
        operation = request.url.path.rsplit('/', 1)[-1]
        calls.append(operation)
        if operation == 'esearch.fcgi':
            assert request.url.params['term'] == '"' + DOI + '"[aid]'
            return httpx.Response(200, json={'esearchresult': {'count': '1', 'idlist': ['41']}})
        assert request.url.params['id'] == '41'
        if operation == 'esummary.fcgi':
            ids = [{'idtype': 'doi', 'value': DOI}] if doi_in_summary else []
            return httpx.Response(200, json={'result': {'uids': ['41'], '41': {
                'uid': '41', 'title': 'Formal work', 'articleids': ids}}})
        assert operation == 'efetch.fcgi'
        return httpx.Response(200, text=f'''<PubmedArticleSet><PubmedArticle><MedlineCitation>
          <PMID>41</PMID><Article><ArticleTitle>Formal work</ArticleTitle>
          <Abstract><AbstractText>Available through PubMed.</AbstractText></Abstract>
          <ELocationID EIdType="doi">{DOI}</ELocationID></Article>
          </MedlineCitation></PubmedArticle></PubmedArticleSet>''')

    with application(tmp_path, respond) as research:
        original = target(research, 'Formal DOI')
        paper = admit(research, original, ExternalIds(doi=DOI), publication_type='journal')
        selected = target(research, 'Select', original.repository_id)
        assert select(research, selected, paper_id=paper.id).status == 'selected'
        completed = finished(research, paper)
        assert completed.completion.status == 'completed'
        assert completed.metadata.abstract == 'Available through PubMed.'
        assert {(item.namespace, item.value) for item in completed.identities} == {('doi', DOI), ('pmid', '41')}
        assert calls == ['esearch.fcgi', 'esummary.fcgi', 'efetch.fcgi']
        assert {(item.capability, item.identifier, item.status)
                for item in completed.metadata.lookups if item.provider == 'pubmed'} >= {
            ('doi-confirmation', DOI, 'matched'), ('fetch', '41', 'matched')}


@pytest.mark.parametrize('broken_reverse', [False, True])
def test_first_public_survives_independent_provider_failure_but_requires_relation_proof(tmp_path, broken_reverse):
    def respond(request):
        if request.url.path == '/api/query':
            assert request.url.params['id_list'] == ARXIV
            return httpx.Response(200, text=ARXIV_FEED)
        if request.url.host == 'api.openalex.org':
            return httpx.Response(403)
        filters = request.url.params['filter']
        if filters.startswith('relation.type:'):
            if broken_reverse and request.url.params['cursor'] == '*':
                return crossref([{'DOI': '10.48550/arxiv.' + ARXIV, 'type': 'posted-content', 'relation': {
                    'is-preprint-of': [{'id-type': 'doi', 'id': DOI}]}}], total=2, cursor='partial')
            return httpx.Response(403) if broken_reverse else crossref([])
        assert filters == 'doi:' + DOI
        return crossref([{'DOI': DOI, 'title': ['Provider title'], 'type': 'journal-article',
            'container-title': ['Verified Journal'], 'author': [{'given': 'A.', 'family': 'Researcher'}],
            'abstract': '<jats:p>Formal abstract.</jats:p>', 'published-print': {'date-parts': [[2024, 4, 7]]},
            'accepted': {'date-parts': [[2024, 1]]}, 'reference': [{'DOI': '10.5555/reference'}]}])

    with application(tmp_path, respond) as research:
        workspace = target(research, 'Proof')
        paper = admit(research, workspace, ExternalIds(doi=DOI), publication_type='journal',
            preprint_relations=(ProviderRecordRef(provider='arxiv', record_id=ARXIV, relation='preprint'),))
        research.completion.start(workspace.repository_id, paper.id, 'api')
        result = finished(research, paper)

        assert result.completion.status == 'partial'
        assert result.metadata.first_public_at == (None if broken_reverse else '2022-01-02')
        assert any(item.first_version and item.version_family == 'arxiv:' + ARXIV for item in result.metadata.preprint_evidence)
        assert result.metadata.ordinary_dates == ('2024-01', '2024-04-07')
        assert result.metadata.abstract == 'Formal abstract.'
        assert result.metadata.title == 'Saved title'
        assert result.metadata.journal == 'Verified Journal'
        assert [item.name for item in result.metadata.authors] == ['A. Researcher']
        assert [(item.provider, item.record_id) for item in result.metadata.references] == [('doi', '10.5555/reference')]
        assert {(item.namespace, item.value) for item in result.identities} == {('doi', DOI)}
        assert not research.read(ReadRequest(scope='search_history', **workspace.model_dump()))['items']
        assert not research.read(ReadRequest(scope='staging', **workspace.model_dump()))['items']


def test_exact_openalex_doi_response_satisfies_its_direct_work_capability(tmp_path):
    filters = []

    def respond(request):
        if request.url.host != 'api.openalex.org':
            assert request.url.host == 'api.crossref.org'
            return crossref([])
        filters.append(request.url.params['filter'])
        return httpx.Response(200, json={'meta': {'count': 1}, 'results': [{
            'id': 'https://openalex.org/W41', 'doi': 'https://doi.org/' + DOI,
            'title': 'An exact Work', 'type': 'article',
            'abstract_inverted_index': {'Already': [0], 'here.': [1]},
            'authorships': [], 'best_oa_location': None, 'locations': [{'doi': '10.1101/associated-location'}],
        }]})

    with application(tmp_path, respond) as research:
        workspace = target(research, 'Exact Work capability')
        paper = admit(research, workspace, ExternalIds(doi=DOI), publication_type='journal')
        research.completion.start(workspace.repository_id, paper.id, 'api')
        result = finished(research, paper)
        assert result.completion.status == 'completed'
        assert result.metadata.abstract == 'Already here.'
        assert filters == ['doi:https://doi.org/' + DOI]
        assert not result.metadata.preprint_relations
        assert any(ref.record_id == '10.1101/associated-location' for ref in result.metadata.associations)
        assert {(item.namespace, item.identifier, item.status) for item in result.metadata.lookups
                if (item.provider, item.capability) == ('openalex', 'work')} == {
            ('doi', DOI, 'matched'), ('openalex', 'W41', 'matched')}


def test_direct_native_preprint_gains_its_own_fields_and_versions(tmp_path):
    def respond(request):
        assert request.url.host == 'export.arxiv.org'
        return httpx.Response(200, text=ARXIV_FEED)

    with application(tmp_path, respond) as research:
        workspace = target(research, 'A preprint')
        paper = admit(research, workspace, ExternalIds(arxiv=ARXIV), publication_type='preprint',
                      source_identity=PreprintPlatform(platform='arxiv'))
        research.completion.start(workspace.repository_id, paper.id, 'api')
        result = finished(research, paper)
        assert result.completion.status == 'completed'
        assert result.metadata.title == 'Saved title'
        assert result.metadata.abstract == 'Separate preprint abstract.'
        assert result.metadata.first_public_at == '2022-01-02'
        assert any(source.version == 'v3' and source.url == f'https://arxiv.org/abs/{ARXIV}v3'
                   for source in result.metadata.sources)
        assert [item.name for item in result.metadata.authors] == ['Preprint Author']
        assert not result.metadata.ordinary_dates


def test_native_source_owns_publication_family_even_without_a_bibliographic_type(tmp_path):
    def respond(request):
        if request.url.host == 'export.arxiv.org':
            return httpx.Response(200, text=ARXIV_FEED)
        assert request.url.params['filter'] == 'doi:10.48550/arxiv.' + ARXIV
        return crossref([{'DOI': '10.48550/arxiv.' + ARXIV, 'type': 'journal-article',
                          'abstract': 'Different publication.', 'container-title': ['Journal']}])

    with application(tmp_path, respond) as research:
        workspace = target(research, 'Platform identity')
        paper = admit(research, workspace, ExternalIds(doi='10.48550/arxiv.' + ARXIV),
                      source_identity=PreprintPlatform(platform='arxiv'))
        research.completion.start(workspace.repository_id, paper.id, 'api')
        result = finished(research, paper)
        assert result.completion.status == 'partial'
        assert result.metadata.publication_type == 'preprint'
        assert result.metadata.abstract == 'Separate preprint abstract.'
        assert result.metadata.journal is None


@pytest.mark.parametrize('conflicting_native', [False, True])
def test_native_first_public_is_durable_before_an_independent_work_lookup_settles(tmp_path, conflicting_native):
    entered, release = Event(), Event()

    def respond(request):
        if request.url.host == 'export.arxiv.org':
            return httpx.Response(200, text=ARXIV_FEED)
        assert request.url.params['filter'] == 'openalex:W41'
        entered.set()
        assert release.wait(3)
        if not conflicting_native:
            return httpx.Response(403)
        return httpx.Response(200, json={'meta': {'count': 1}, 'results': [{
            'id': 'https://openalex.org/W41', 'title': 'Another paper', 'type': 'preprint',
            'primary_location': {'landing_page_url': 'https://arxiv.org/abs/2310.11111'},
        }]})

    with application(tmp_path, respond) as research:
        workspace = target(research, 'Native proof and independent Work')
        paper = admit(research, workspace, ExternalIds(arxiv=ARXIV, openalex='W41'),
                      publication_type='preprint', source_identity=PreprintPlatform(platform='arxiv'))
        research.completion.start(workspace.repository_id, paper.id, 'api')
        try:
            assert entered.wait(2)
            current = saved_paper(research, paper)
            assert current.completion.active
            assert current.metadata.first_public_at == '2022-01-02'
        finally:
            release.set()
        result = finished(research, paper)
        assert result.metadata.first_public_at == '2022-01-02'
        assert result.completion.status == 'partial'
        assert {item.value for item in result.identities if item.namespace == 'arxiv'} == {ARXIV}


def test_partial_article_fetch_keeps_positive_fields_and_retries_the_incomplete_capability(tmp_path):
    batches = []

    def respond(request):
        if 'HAS_PREPRINT:Y' in request.url.params.get('query', ''):
            return httpx.Response(200, json={'hitCount': 0, 'resultList': {'result': []}})
        assert request.url.path.endswith('/efetch.fcgi')
        batches.append(request.url.params['id'])
        ids = ['41'] if len(batches) == 1 else ['41', '42']
        articles = ''.join(f'''<PubmedArticle><MedlineCitation><PMID>{value}</PMID><Article>
          <ArticleTitle>Work {value}</ArticleTitle><Abstract><AbstractText>An observed abstract.</AbstractText></Abstract>
          </Article></MedlineCitation></PubmedArticle>''' for value in ids)
        return httpx.Response(200, text='<PubmedArticleSet>' + articles + '</PubmedArticleSet>')

    with application(tmp_path, respond) as research:
        workspace = target(research, 'Incomplete EFetch')
        with research.host.research_repository(expected_repository_id=workspace.repository_id) as repository:
            paper = repository.admit_paper(workspace.workspace_id, direct_ids=ExternalIds(pmid='41'),
                metadata=PaperMetadata(title='Formal work', publication_type='journal'),
                additional_identities=(DirectIdentity('pmid', '42'),)).paper
        research.completion.start(workspace.repository_id, paper.id, 'api')
        partial = finished(research, paper)
        assert partial.metadata.abstract == 'An observed abstract.'
        assert partial.completion.status == 'partial'
        assert [(item.identifier, item.status) for item in partial.metadata.lookups if item.capability == 'fetch'] == [
            ('41', 'partial'), ('42', 'failed')]
        research.completion.retry(workspace.repository_id, paper.id, partial.completion.task_id)
        assert finished(research, paper).completion.status == 'completed'
        assert batches == ['41,42', '41,42']


def test_definitive_empty_search_capability_reuses_only_its_exact_target(tmp_path):
    requests = []

    def respond(request):
        requests.append(request.url)
        if request.url.host == 'api.openalex.org':
            return openalex_empty()
        return crossref([])

    with application(tmp_path, respond) as research:
        workspace = target(research, 'Reuse')
        for value in (DOI, '10.5555/another'):
            search_ended(research, workspace, ExactSearch(query_type='exact', provider='crossref',
                namespace='doi', identifiers=(value,)))
        paper = admit(research, workspace, ExternalIds(doi=DOI), publication_type='journal',
                      abstract='Saved abstract.')
        other = target(research, 'Other Workspace', workspace.repository_id)
        assert select(research, other, paper_id=paper.id).status == 'selected'
        first = finished(research, paper)
        assert first.completion.status == 'completed'
        assert [(item.identifier, item.status) for item in first.metadata.lookups if item.capability == 'exact'] == [(DOI, 'empty')]

        with pytest.raises(InvalidPaperState):
            research.completion.retry(workspace.repository_id, paper.id, first.completion.task_id)
        task = research.completion.start(workspace.repository_id, paper.id, 'api')
        assert task.task_id != first.completion.task_id
        second = finished(research, paper)
        assert second.completion.status == 'completed'
        assert [request.params.get('filter') for request in requests] == [
            'doi:' + DOI, 'doi:10.5555/another', 'relation.type:is-preprint-of,relation.object:' + DOI,
            'doi:https://doi.org/' + DOI,
        ]


def test_exact_cancel_occupies_paper_until_provider_transport_releases(tmp_path):
    received, release = Event(), Event()

    def respond(request):
        if 'HAS_PREPRINT:Y' in request.url.params.get('query', ''):
            return httpx.Response(200, json={'hitCount': 0, 'resultList': {'result': []}})
        assert request.url.path.endswith('/efetch.fcgi')
        received.set()
        assert release.wait(4)
        return httpx.Response(200, text='''<PubmedArticleSet><PubmedArticle><MedlineCitation>
          <PMID>41</PMID><Article><ArticleTitle>Late result</ArticleTitle><Abstract><AbstractText>
          Late abstract.</AbstractText></Abstract></Article></MedlineCitation></PubmedArticle></PubmedArticleSet>''')

    with application(tmp_path, respond) as research:
        workspace = target(research, 'Cancellation')
        paper = admit(research, workspace, ExternalIds(pmid='41'), publication_type='journal')
        completion = research.completion
        # The shared Paper can be completed with no Research Workspace membership.
        with research.host.research_repository(expected_repository_id=workspace.repository_id) as repository:
            repository.remove_membership(workspace.workspace_id, paper.id)
            repository.remove_workspace(workspace.workspace_id)
        task = completion.start(workspace.repository_id, paper.id, 'api')
        try:
            assert received.wait(2)
            stopped = completion.cancel(workspace.repository_id, paper.id, task.task_id)
            assert stopped.cancel_requested and stopped.active
            with pytest.raises(InvalidPaperState):
                completion.start(workspace.repository_id, paper.id, 'web')
        finally:
            release.set()
        result = finished(research, paper)
        assert result.completion.status == 'cancelled'
        assert result.metadata.abstract is None
        with pytest.raises(StaleWriteError):
            completion.cancel(workspace.repository_id, paper.id, uuid4())


def test_provider_summary_search_does_not_suppress_article_fetch(tmp_path):
    calls = []

    def respond(request):
        path = request.url.path
        calls.append(path)
        if path.endswith('/esearch.fcgi'):
            assert request.url.params['term'] == '"' + DOI + '"[aid]'
            return httpx.Response(200, json={'esearchresult': {'count': '1', 'idlist': ['41']}})
        if path.endswith('/esummary.fcgi'):
            return httpx.Response(200, json={'result': {'uids': ['41'], '41': {'uid': '41',
                'title': 'Already staged via summary', 'articleids': [{'idtype': 'doi', 'value': DOI}]}}})
        if path.endswith('/efetch.fcgi'):
            return httpx.Response(200, text='''<PubmedArticleSet><PubmedArticle><MedlineCitation>
              <PMID>41</PMID><Article><ArticleTitle>Same formal article</ArticleTitle>
              <Abstract><AbstractText>Only the full fetch supplies this abstract.</AbstractText></Abstract>
              <ELocationID EIdType="doi">10.5555/formal</ELocationID></Article>
              </MedlineCitation></PubmedArticle></PubmedArticleSet>''')
        if request.url.host == 'api.openalex.org':
            return openalex_empty()
        if 'HAS_PREPRINT:Y' in request.url.params.get('query', ''):
            return httpx.Response(200, json={'hitCount': 0, 'resultList': {'result': []}})
        return crossref([])

    with application(tmp_path, respond) as research:
        workspace = target(research, 'Summary and then full')
        search_ended(research, workspace, ExactSearch(query_type='exact', provider='pubmed',
            namespace='doi', identifiers=(DOI,)))
        [row] = research.read(ReadRequest(scope='staging', **workspace.model_dump()))['items']
        result = select(research, workspace, staging_id=row.staging_id)
        with research.host.research_repository(read_only=True, expected_repository_id=workspace.repository_id) as repository:
            paper = repository.get(result.paper_id)
        completed = finished(research, paper)
        assert completed.completion.status == 'completed'
        assert completed.metadata.abstract == 'Only the full fetch supplies this abstract.'
        assert sorted(item.capability for item in completed.metadata.lookups if item.provider == 'pubmed') == [
            'doi-confirmation', 'fetch', 'summary']
        assert sum(path.endswith('/efetch.fcgi') for path in calls) == 1


def test_execution_budget_can_discard_an_owner_that_has_not_dispatched(tmp_path):
    entered, release = Barrier(3), Event()
    calls = []

    def respond(request):
        if 'HAS_PREPRINT:Y' in request.url.params.get('query', ''):
            return httpx.Response(200, json={'hitCount': 0, 'resultList': {'result': []}})
        value = request.url.params['id']
        calls.append(value)
        assert value in {'41', '42'}
        entered.wait(3)
        assert release.wait(4)
        return httpx.Response(200, text=f'''<PubmedArticleSet><PubmedArticle><MedlineCitation>
            <PMID>{value}</PMID><Article><ArticleTitle>Paper {value}</ArticleTitle>
            </Article></MedlineCitation></PubmedArticle></PubmedArticleSet>''')

    with application(tmp_path, respond) as research:
        workspace = target(research, 'Bounded execution')
        papers = [admit(research, workspace, ExternalIds(pmid=value), publication_type='journal')
                  for value in ('41', '42', '43')]
        for paper in papers[:2]:
            research.completion.start(workspace.repository_id, paper.id, 'api')
        try:
            entered.wait(3)
            waiting = research.completion.start(workspace.repository_id, papers[2].id, 'api')
            research.completion.cancel(workspace.repository_id, papers[2].id, waiting.task_id)
            result = finished(research, papers[2])
            assert result.completion.status == 'cancelled'
            assert sorted(calls) == ['41', '42']
        finally:
            release.set()
