"""Provider PDF facts retain the original Paper identity and storage restrictions."""
from datetime import datetime, timezone

import pytest

from allfold.canonicalize import canonicalize_records
from allfold.models import ExternalIds
from allfold.persistence.paper_repository import PaperMetadata, PaperRepository
from allfold.providers.discovery_evidence import normalize_openalex
from allfold.providers.integrated import SourceScope
from library_helpers import admit_test_paper, begin_test_completion, merge_test_completion, research_fixture, seed_body
from safety_config_helpers import current_library


NOW = datetime(2026, 1, 2, tzinfo=timezone.utc)


def openalex_raw(**updates):
    return dict(id='https://openalex.org/W123', doi='https://doi.org/10.5555/formal',
        title='Native hit', type='article', publication_date='2026-01-01',
        primary_location={'source': {'display_name': 'Journal', 'issn': ['0006-341X']}},
        best_oa_location={'pdf_url': 'https://repository.example/Best.PDF?version=2#page=3'},
        locations=[{'landing_page_url': 'https://repository.example/article/123',
            'pdf_url': 'https://repository.example/Best.PDF?version=2'},
            {'pdf_url': 'https://repository.example/Other.PDF'}],
        locations_count=2, **updates)


def admit_openalex_record(root, record):
    root.mkdir()
    paper, = canonicalize_records([record]).papers
    with PaperRepository.create(root) as repository:
        return admit_test_paper(repository, direct_ids=paper.external_ids,
                                metadata=PaperMetadata.from_canonical(paper, records=(record,))).paper


def test_normalized_openalex_facts_survive_repository_reopen(tmp_path):
    record = normalize_openalex(openalex_raw(), SourceScope('journal', 'Journal', issns=('0006-341X',)))
    admitted = admit_openalex_record(tmp_path / 'workspace', record)
    with PaperRepository.open(tmp_path / 'workspace') as repository:
        paper = repository.match(ExternalIds(doi='10.5555/formal'))
        assert paper.id == admitted.id
        facts, = (fact for fact in paper.metadata.discovery_facts if fact.source == 'openalex')
        assert facts.source == 'openalex' and facts.capability == 'openalex-locations'
        assert facts.status == 'complete' and facts.target_doi == '10.5555/formal'
        assert facts.target_openalex == 'W123'
        assert [item.url for item in facts.candidates] == [
            'https://repository.example/Best.PDF?version=2', 'https://repository.example/Other.PDF']
        assert facts.candidates[0].field == 'best_oa_location.pdf_url'
        assert [item.url for item in facts.links if item.kind == 'landing'] == [
            'https://repository.example/article/123']
        assert paper.body is None


def test_facts_cannot_be_attached_to_a_different_paper_or_merged_across_works(tmp_path):
    from allfold.pdf_facts import PdfDiscoveryFacts, merge_discovery_facts
    from allfold.persistence.paper_repository import IdentityConflict, PaperMetadata

    facts = PdfDiscoveryFacts(source='openalex', capability='openalex-locations', status='complete',
        observed_at=NOW, target_doi='10.5555/other', target_openalex='W123')
    with PaperRepository.create(tmp_path) as repository:
        paper = admit_test_paper(repository, direct_ids=ExternalIds(doi='10.5555/formal'),
                                 metadata=PaperMetadata(title='Paper')).paper
        saved = begin_test_completion(repository, paper)
        with pytest.raises(IdentityConflict):
            merge_test_completion(repository, saved, discovery_facts=(facts,))
        assert repository.get(saved.id) == saved
        with pytest.raises(IdentityConflict):
            admit_test_paper(repository, direct_ids=ExternalIds(doi='10.5555/new'), metadata=PaperMetadata(title='Other', discovery_facts=(facts,)))
        assert len(repository.list_papers()) == 1
    wrong_work = facts.model_copy(update={'target_openalex': 'W456'})
    with pytest.raises(ValueError, match='target'):
        merge_discovery_facts((facts,), (wrong_work,))


def test_openalex_capability_empty_partial_and_best_first_candidates():
    from datetime import timedelta
    from allfold.pdf_facts import merge_discovery_facts, openalex_discovery_facts

    empty = openalex_discovery_facts(dict(id='https://openalex.org/W123', doi='10.5555/formal',
        best_oa_location=None, locations=[]), NOW)
    assert empty.status == 'complete' and empty.candidates == ()
    partial = openalex_discovery_facts(dict(id='https://openalex.org/W123', doi='10.5555/formal'), NOW)
    assert partial.status == 'partial' and partial.candidates == ()
    raw = openalex_raw()
    raw['locations'] = [{'pdf_url': 'https://foo.content.openalex.org/Hidden.PDF'},
        {'pdf_url': 'http://127.0.0.1/Local.PDF'}, {'pdf_url': 'https://user:secret@example.org/a.pdf'},
        *({'pdf_url': f'https://repository.example/{index}.PDF'} for index in range(8))]
    raw['locations_count'] = len(raw['locations'])
    first = openalex_discovery_facts(raw, NOW)
    assert [item.url for item in first.candidates] == [
        'https://repository.example/Best.PDF?version=2',
        *(f'https://repository.example/{index}.PDF' for index in range(8))]
    raw['best_oa_location'] = {'pdf_url': 'https://repository.example/NewBest.PDF'}
    second = openalex_discovery_facts(raw, NOW + timedelta(seconds=1))
    merged, = merge_discovery_facts((first,), (second,))
    assert len(merged.candidates) == 10
    assert merged.candidates[0].url == 'https://repository.example/NewBest.PDF'
    retained, = merge_discovery_facts((first,), (empty, partial))
    assert retained.status == 'complete' and retained.candidates == first.candidates


@pytest.mark.parametrize('preferred_is_new', [False, True])
def test_sqlite_fact_merge_keeps_normalized_candidates_beyond_64_kib(tmp_path, preferred_is_new):
    from datetime import timedelta
    from allfold.pdf_facts import PdfCandidateFact, PdfDiscoveryFacts
    def snapshot(prefix, count, status, observed):
        return PdfDiscoveryFacts(source='document', capability='document-pdf', status=status,
            observed_at=observed, target_doi='10.5555/formal',
            candidates=tuple(PdfCandidateFact(stage='P3', rule_id='GENERIC',
                url='https://publisher.example/'+prefix+str(i)+'/'+'A'*3000+'.pdf') for i in range(count)))
    first = snapshot('old', 10, 'partial' if preferred_is_new else 'complete', NOW)
    second = snapshot('new', 12, 'complete' if preferred_is_new else 'partial', NOW + timedelta(seconds=1))
    preferred, other = (second, first) if preferred_is_new else (first, second)
    second = second.model_copy(update={'candidates': (*second.candidates, first.candidates[0])})
    assert len(first.model_dump_json().encode()) < 65536 and len(second.model_dump_json().encode()) < 65536
    with PaperRepository.create(tmp_path) as repository:
        paper = admit_test_paper(repository, direct_ids=ExternalIds(doi='10.5555/formal'),
            metadata=PaperMetadata(title='Paper', discovery_facts=(first,))).paper
        saved = merge_test_completion(repository, begin_test_completion(repository, paper),
            abstract='Independent abstract.', ordinary_dates=('2026-01-02',), discovery_facts=(second,))
    with PaperRepository.open(tmp_path) as repository:
        reopened = repository.get(saved.id)
        facts, = reopened.metadata.discovery_facts
        assert reopened.metadata.abstract == 'Independent abstract.' and reopened.metadata.ordinary_dates == ('2026-01-02',)
        assert facts.candidates == (*preferred.candidates, *other.candidates)
        assert facts.status == 'complete' and 'overflow' not in facts.diagnostics
        assert len(facts.model_dump_json().encode()) > 65536


def test_independent_connections_preserve_fields_and_accept_facts_after_body_acquisition(tmp_path):
    from allfold.pdf_facts import PdfCandidateFact, PdfDiscoveryFacts

    facts = PdfDiscoveryFacts(source='document', capability='document-pdf', status='complete', observed_at=NOW,
        target_doi='10.5555/formal', landing_url='https://publisher.example/article',
        candidates=(PdfCandidateFact(stage='P3', rule_id='META', url='https://publisher.example/Article.PDF'),))
    with PaperRepository.create(tmp_path) as owner:
        identity = ExternalIds(doi='10.5555/formal')
        paper = admit_test_paper(owner, direct_ids=identity, metadata=PaperMetadata(title='Article')).paper
        original = begin_test_completion(owner, paper)
        with PaperRepository.open(tmp_path) as independent:
            independent.fill_missing_abstract(paper.token, 'Human abstract')
            merge_test_completion(independent, original, ordinary_dates=('2026-01-02',), abstract='Late API abstract')
        saved = merge_test_completion(owner, original, discovery_facts=(facts,))
        assert merge_test_completion(owner, original, discovery_facts=(facts,)) == saved
        assert saved.metadata.abstract == 'Human abstract'
        assert saved.metadata.title == 'Article' and saved.metadata.ordinary_dates == ('2026-01-02',)
        assert saved.metadata.discovery_facts == (facts,)
        with PaperRepository.open(tmp_path) as independent:
            topic = research_fixture(independent)
            independent.exclude(topic.id, direct_ids=identity)
            acquired = seed_body(independent, saved.token, 'Documents/existing.pdf')
            missing = independent.mark_body_missing(acquired.token, acquired.body)
        settled = merge_test_completion(owner, original, ordinary_dates=('2026-01-03',))
        assert settled.metadata.ordinary_dates == ('2026-01-02', '2026-01-03')
        assert settled.metadata.abstract == 'Human abstract'
        assert settled.material == missing.material
        assert missing.body_acquired and missing.material.material_id == acquired.material.material_id
        assert missing.metadata.discovery_facts == (facts,)
    with PaperRepository.open(tmp_path) as reopened:
        assert reopened.get(original.id) == settled


def test_source_facts_cancellation_refuses_a_late_result_and_explicit_retry_keeps_good_facts(tmp_path):
    from allfold.pdf_facts import PdfDiscoveryFacts
    from allfold.persistence.paper_repository import StaleWriteError

    good = PdfDiscoveryFacts(source='document', capability='document-pdf', status='complete', observed_at=NOW,
        target_doi='10.5555/formal')
    with PaperRepository.create(tmp_path) as owner:
        paper = admit_test_paper(owner, direct_ids=ExternalIds(doi='10.5555/formal'),
                                 metadata=PaperMetadata(title='Article')).paper
        captured = begin_test_completion(owner, paper, 'web')
        merge_test_completion(owner, captured, discovery_facts=(good,))
        with PaperRepository.open(tmp_path) as independent:
            independent.request_completion_cancel(paper.id, captured.completion.task_id)
        with pytest.raises(StaleWriteError):
            merge_test_completion(owner, captured, discovery_facts=(good.model_copy(update={'status': 'partial'}),))
        owner.finish_completion(paper.id, captured.completion.task_id, status='cancelled')
        retry = begin_test_completion(owner, paper, 'web')
        assert retry.metadata.discovery_facts == (good,) and retry.completion.task_id != captured.completion.task_id
        with pytest.raises(StaleWriteError):
            merge_test_completion(owner, captured, discovery_facts=(good,))



def test_signed_source_links_become_refresh_facts_and_never_enter_workspace_projection(tmp_path):
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge

    raw = openalex_raw()
    signed = 'https://repository.example/Case.PDF?X-Amz-Signature=secret123&version=2'
    raw['best_oa_location'] = {'pdf_url': signed, 'landing_page_url': 'https://repository.example/article/123'}
    raw['locations'] = [{'pdf_url': signed, 'landing_page_url': 'https://repository.example/article/123'}]
    raw['locations_count'] = 1
    normalized = normalize_openalex(raw, SourceScope('journal', 'Journal'))
    path, _, _, _ = current_library(tmp_path)
    admit_openalex_record(tmp_path / 'workspace', normalized)
    with PaperRepository.open(tmp_path / 'workspace') as repository:
        saved = repository.match(ExternalIds(doi='10.5555/formal'))
        facts, = (fact for fact in saved.metadata.discovery_facts if fact.source == 'openalex')
        candidate, = facts.candidates
        assert candidate.url is None and candidate.refresh.kind == 'openalex-work'
        assert candidate.refresh.landing_url == 'https://repository.example/article/123'
        assert signed == raw['best_oa_location']['pdf_url']
        assert 'secret123' not in saved.metadata.model_dump_json()
        assert saved.body is None
    with TestClient(create_app(path, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs'),
            base_url='http://localhost') as client:
        response = client.get('/api/ui/workspace')
        assert response.status_code == 200
        assert 'secret123' not in response.text and 'discovery_facts' not in response.text


def test_separate_search_and_completion_connections_preserve_source_facts_and_dates(tmp_path):
    from allfold.pdf_facts import PdfDiscoveryFacts
    from allfold.persistence.paper_models import SearchCandidate

    identity = ExternalIds(doi='10.5555/formal')
    with PaperRepository.create(tmp_path) as repository:
        paper = admit_test_paper(repository, direct_ids=identity, metadata=PaperMetadata(title='Article')).paper
        captured = begin_test_completion(repository, paper, 'web')
        workspace = research_fixture(repository)
        search = repository.start_search(workspace.id, {'provider': 'crossref'})
        with PaperRepository.open(tmp_path) as independent:
            independent.save_search_batch(workspace.id, search, (SearchCandidate(identity,
                PaperMetadata(title='Provider title', ordinary_dates=('2026-01-02',), abstract='API abstract')),),
                retrieved_count=1)
        saved = merge_test_completion(repository, captured, discovery_facts=(PdfDiscoveryFacts(source='document',
            capability='document-pdf', status='complete', observed_at=NOW, target_doi='10.5555/formal'),))
        assert len(saved.metadata.discovery_facts) == 1
        assert saved.metadata.ordinary_dates == ('2026-01-02',) and saved.metadata.abstract == 'API abstract'
        assert saved.metadata.title == 'Article' and saved.body is None
