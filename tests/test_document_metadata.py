"""Fixed native DTO, shared Web Completion and captured Browser authority."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import json
import sqlite3
from time import time
from uuid import uuid4

import httpx
import pytest

from allfold.application.document_metadata import validate_document_metadata
from allfold.application.paper_projection import PaperProjection
from allfold.application.research import ReadRequest
from allfold.models import ExternalIds
from allfold.persistence.paper_database import DATABASE_NAME, PaperDatabase
from allfold.persistence.paper_repository import InvalidPaperState, StaleWriteError
from allfold.source_identity import SerialSource
from electron_test_helpers import PendingBridge
from safety_config_helpers import current_library
from test_metadata_completion import admit, application, finished, saved_paper, select, settled, target


DOI = '10.5555/formal'
ABSTRACT = 'Background\nA short result.'


def pdf_clues(**changes):
    return dict(status='complete', landing_url='https://www.nature.com/articles/one',
        observed_at='2026-11-13T01:02:03.000Z', platform='nature', content_type='journal-article',
        identifiers=[], candidates=[], diagnostics=[]) | changes


def envelope(*, abstract=ABSTRACT, dates=None, diagnostics=()):
    partial = {'abstract_candidate_failed', 'abstract_budget_exceeded', 'date_scan_failed'}
    return {'outcome': 'retrieved', 'metadata_status': 'partial' if partial.intersection(diagnostics) else 'complete',
        'pdf_clues': pdf_clues(), 'metadata': {'dates': dates if dates is not None else [
            {'value': '2020-05-02', 'precision': 'day'}], 'abstract': abstract},
        'extraction_diagnostics': list(diagnostics), 'diagnostics_status': {'available': False, 'incomplete': True}}


def no_provider(request):
    raise AssertionError(f'Explicit Web Completion must not call a Provider: {request.url.host}')


@contextmanager
def web_completion(tmp_path, **fields):
    bridge = PendingBridge()
    with application(tmp_path, no_provider, bridge) as research:
        workspace = target(research, 'Document')
        paper = admit(research, workspace, ExternalIds(doi=DOI), publication_type='journal', **fields)
        ticket = research.completion.start(workspace.repository_id, paper.id, 'web')
        try:
            assert bridge.dispatched.wait(2)
            yield research, workspace, paper, ticket, bridge
        finally:
            if bridge.future and not bridge.future.done():
                bridge.future.set_result(envelope())


def test_real_native_contract_preserves_detached_dates_pdf_and_shared_membership(tmp_path):
    with web_completion(tmp_path) as (research, workspace, paper, ticket, bridge):
        action, payload = bridge.calls[0]
        assert action == 'extract_paper_metadata'
        assert payload['identity'] == {'doi': DOI}
        assert payload['paper_id'] == str(paper.id)
        assert len(payload['workspace_identity']) == 64 and payload['wantAbstract'] is True
        assert 0 < payload['deadline_ms'] - int(time() * 1000) <= 600000
        assert payload['workflow_id'] == payload['task_id'] == ticket.task_id.hex
        assert not set(payload) & {'service_scope', 'service_id', 'service_entry'}
        with pytest.raises(InvalidPaperState):
            research.completion.start(workspace.repository_id, paper.id, 'api')
        with research.host.research_repository(expected_repository_id=workspace.repository_id) as repository:
            repository.exclude(workspace.workspace_id, direct_ids=ExternalIds(doi=DOI))
            assert repository.workspace_snapshot(workspace.workspace_id)[2] == ()

        native = envelope()
        native['pdf_clues'] = pdf_clues(candidates=[{'stage': 'P3', 'rule_id': 'R037',
            'field': 'citation_pdf_url', 'url': 'https://cdn.example/Paper.PDF?signature=temporary'}])
        bridge.future.set_result(native)
        result = finished(research, paper)
        assert result.completion.status == 'completed'
        assert result.metadata.abstract == ABSTRACT
        assert result.metadata.ordinary_dates == ('2020-05-02',)
        fact, = result.metadata.discovery_facts
        assert fact.target_doi == DOI and fact.status == 'complete'
        assert fact.candidates[0].url is None and fact.candidates[0].refresh.landing_url == fact.landing_url
        assert [action for action, _ in bridge.calls] == ['extract_paper_metadata']


@pytest.mark.parametrize('failed', ['metadata', 'pdf', 'partial-metadata'])
def test_independent_scanner_results_survive_partial_completion(tmp_path, failed):
    with web_completion(tmp_path) as (research, _, paper, _, bridge):
        value = envelope()
        if failed == 'metadata':
            value.update(metadata=None, metadata_status='failed', extraction_diagnostics=['metadata_extraction_failed'])
            value['pdf_clues'] = pdf_clues(candidates=[{
                'stage': 'P4', 'rule_id': 'R037', 'url': 'https://cdn.example/main.pdf'}])
        elif failed == 'pdf':
            value['pdf_clues'] = pdf_clues(status='failed', diagnostics=['pdf_parse_failed'])
        else:
            value = envelope(abstract=None, diagnostics=('abstract_candidate_failed',))

        bridge.future.set_result(value)
        result = finished(research, paper)
        assert result.completion.status == 'partial'
        if failed == 'metadata':
            assert result.metadata.abstract is None and not result.metadata.ordinary_dates
            assert result.metadata.discovery_facts[0].candidates[0].url == 'https://cdn.example/main.pdf'
        elif failed == 'pdf':
            assert result.metadata.abstract == ABSTRACT
            assert result.metadata.discovery_facts[0].status == 'failed'
        else:
            assert result.metadata.abstract is None
            assert result.metadata.ordinary_dates == ('2020-05-02',)


@pytest.mark.parametrize('bad', [
    {'diagnostic': {'code': 'document_changed'}},
    envelope(dates=[{'value': '2020-02-30', 'precision': 'day'}]),
    envelope(dates=[{'value': '２０２０-０５-０２', 'precision': 'day'}]),
    envelope(dates=[{'value': '2020-05', 'precision': 'month'}, {'value': '2020-05-02', 'precision': 'day'}]),
    envelope(abstract='x' * 65537),
    envelope(abstract='😀' * 32769),
    envelope(abstract='Unsafe\x00text'),
    envelope(diagnostics=('untrusted-detail',)),
    envelope() | {'pdf_clues': pdf_clues(status='failed')},
    envelope() | {'pdf_clues': pdf_clues(diagnostics=['raw page error'])},
    envelope() | {'pdf_clues': pdf_clues(candidates=[
        {'stage': 'P4', 'rule_id': 'R037', 'url': 'https://cdn.example/main.pdf', 'body': 'secret'}])},
])
def test_invalid_native_completion_never_commits_any_fields(tmp_path, bad):
    with web_completion(tmp_path) as (research, _, paper, _, bridge):
        bridge.future.set_result(bad)
        result = finished(research, paper)
        assert result.completion.status == 'failed'
        assert result.metadata.abstract is None and not result.metadata.ordinary_dates and not result.metadata.discovery_facts


def test_manually_entered_abstract_survives_an_active_and_a_later_completion(tmp_path):
    with web_completion(tmp_path) as (research, workspace, paper, first, bridge):
        with research.host.research_repository(expected_repository_id=workspace.repository_id) as repository:
            repository.fill_missing_abstract(paper.token, 'Reader supplied abstract.')

        bridge.future.set_result(envelope())
        result = finished(research, paper)
        assert result.completion.status == 'completed'
        assert result.metadata.abstract == 'Reader supplied abstract.'
        assert result.metadata.ordinary_dates == ('2020-05-02',)

        bridge.dispatched.clear()
        second = research.completion.start(workspace.repository_id, paper.id, 'web')
        assert second.task_id != first.task_id
        assert bridge.dispatched.wait(2)
        assert not bridge.calls[-1][1]['wantAbstract']
        bridge.future.set_result(envelope(abstract='Late explicit candidate.'))
        assert finished(research, paper).metadata.abstract == 'Reader supplied abstract.'


def test_retry_recovers_exact_terminal_state_after_a_busy_repository(tmp_path, monkeypatch):
    with web_completion(tmp_path) as (research, workspace, paper, ticket, bridge):
        database = research.host.accepted.config.output_dir / DATABASE_NAME
        connect = PaperDatabase._connect

        def connect_with_short_busy_wait(repository, uri, _timeout):
            connect(repository, uri, timeout=0.05)

        # Hold a real SQLite write lock and observe its failure without relying
        # on the production busy timeout to fit the fixture's wait.
        monkeypatch.setattr(PaperDatabase, '_connect', connect_with_short_busy_wait)
        with closing(sqlite3.connect(database)) as writer:
            writer.execute('BEGIN IMMEDIATE')
            bridge.future.set_result({'diagnostic': {'code': 'document_changed'}})
            assert settled(lambda: not research.host.active)
            with research.host.research_repository(read_only=True, expected_repository_id=workspace.repository_id) as repository:
                assert repository.read_completion(paper.id).active
            observed = research.read(ReadRequest(scope='completion', repository_id=workspace.repository_id,
                paper_id=paper.id))['completion']
            assert (observed.task_id, observed.status, observed.reason) == (ticket.task_id, 'failed', 'storage_error')
            projection = PaperProjection(research.host, completion=research.completion)
            completion = projection.single(paper.id, workspace.repository_id)['paper']['completion']
            assert completion['status'] == 'failed' and not completion['active']
            writer.rollback()

        with pytest.raises(StaleWriteError):
            research.completion.retry(workspace.repository_id, paper.id, uuid4())
        assert research.completion.read(workspace.repository_id, paper.id).task_id == ticket.task_id
        bridge.dispatched.clear()
        retry = research.completion.retry(workspace.repository_id, paper.id, ticket.task_id)
        assert retry.task_id != ticket.task_id
        assert bridge.dispatched.wait(2)
        bridge.future.set_result(envelope())
        result = finished(research, paper)
        assert result.completion.status == 'completed'
        assert result.metadata.abstract == ABSTRACT


@pytest.mark.parametrize('method', ['carsi', 'manual'])
def test_service_revocation_waits_for_actual_native_cleanup_and_rejects_late_result(tmp_path, method):
    config, _, journal, service = current_library(tmp_path, method=method)
    bridge = PendingBridge()
    with application(tmp_path, no_provider, bridge, config=config) as research:
        workspace = target(research, 'Scoped document')
        paper = admit(research, workspace, ExternalIds(doi=DOI), publication_type='journal',
            journal=journal.name, journal_issns=(journal.issn,))
        research.completion.start(workspace.repository_id, paper.id, 'web')
        try:
            assert bridge.dispatched.wait(2)
            _, payload = bridge.calls[0]
            assert payload['service_id'] == service.id
            if method == 'manual':
                assert payload['access_url'] == service.access_url and payload['service_entry'] is None
            else:
                assert 'access_url' not in payload and payload['service_entry']['resource_name'] == service.name
            change = research.host.begin_change(services=(service.id,))
            try:
                with ThreadPoolExecutor(max_workers=1) as pool:
                    drained = pool.submit(research.host.drain_change, change)
                    try:
                        assert settled(lambda: bridge.cancelled_tasks) == [(payload['workflow_id'], payload['task_id'])]
                        assert not drained.done() and saved_paper(research, paper).completion.active
                    finally:
                        bridge.future.set_result(envelope())
                    drained.result(3)
            finally:
                research.host.finish_change(change)
        finally:
            if bridge.future and not bridge.future.done():
                bridge.future.set_result(envelope())
        result = finished(research, paper)
        assert (result.completion.status, result.completion.reason) == ('cancelled', 'authority_revoked')
        assert result.metadata.abstract is None and not result.metadata.ordinary_dates


def test_conflicting_source_uses_public_web_completion_and_survives_workspace_remove(tmp_path):
    config, _, journal, _ = current_library(tmp_path)
    bridge = PendingBridge()
    with application(tmp_path, no_provider, bridge, config=config) as research:
        workspace = target(research, 'Scoped document')
        paper = admit(research, workspace, ExternalIds(doi=DOI), publication_type='journal', source_type='journal',
            source_identity=SerialSource(issn=journal.issn, openalex_source_id='S44'))
        research.completion.start(workspace.repository_id, paper.id, 'web')
        try:
            assert bridge.dispatched.wait(2)
            _, payload = bridge.calls[0]
            assert not set(payload) & {'service_scope', 'service_id', 'service_entry'}
            research.change_workspace(workspace, 'remove', None)
            assert not bridge.cancelled_tasks
        finally:
            if bridge.future and not bridge.future.done():
                bridge.future.set_result(envelope())
        result = finished(research, paper)
        assert result.completion.status == 'completed' and result.metadata.abstract == ABSTRACT


def test_partial_api_falls_back_to_web_and_retry_replans_failed_api_work(tmp_path):
    bridge = PendingBridge()
    doi_calls = []

    def respond(request):
        if request.url.host == 'api.openalex.org':
            return httpx.Response(200, json={'meta': {'count': 0}, 'results': []})
        if request.url.path.endswith('/esearch.fcgi'):
            return httpx.Response(200, json={'esearchresult': {'count': '0', 'idlist': []}})
        filters = request.url.params['filter']
        if filters == 'doi:' + DOI:
            doi_calls.append(filters)
            if len(doi_calls) == 1:
                return httpx.Response(403)
            return httpx.Response(200, json={'message': {'total-results': 1, 'items': [
                {'DOI': DOI, 'type': 'journal-article', 'abstract': 'Verified API abstract.'}]}})
        return httpx.Response(200, json={'message': {'total-results': 0, 'items': []}})

    with application(tmp_path, respond, bridge) as research:
        other = target(research, 'First')
        paper = admit(research, other, ExternalIds(doi=DOI), publication_type='journal')
        workspace = target(research, 'Selected', other.repository_id)
        assert select(research, workspace, paper_id=paper.id).status == 'selected'
        try:
            assert bridge.dispatched.wait(2)
            assert saved_paper(research, paper).completion.operation == 'web'
            bridge.future.set_result(envelope(abstract=None))
            result = finished(research, paper)
            assert result.completion.status == 'partial'
            assert result.metadata.ordinary_dates == ('2020-05-02',)
            assert any(item.provider == 'pubmed' and item.capability == 'doi-confirmation' and item.status == 'empty'
                       for item in result.metadata.lookups)

            research.completion.retry(workspace.repository_id, paper.id, result.completion.task_id)
            retried = finished(research, paper)
            assert retried.completion.status == 'completed' and retried.completion.operation == 'api'
            assert retried.metadata.abstract == 'Verified API abstract.'
            assert len(doi_calls) == 2 and len(bridge.calls) == 1
        finally:
            if bridge.future and not bridge.future.done():
                bridge.future.set_result(envelope())


def test_pdf_persistence_keeps_all_normalized_candidates_from_a_safe_native_payload():
    value = envelope(abstract='Observed abstract.')
    value['pdf_clues']['candidates'] = [{'stage': 'P3', 'rule_id': 'GENERIC', 'field': 'citation_pdf_url',
        'url': f'https://cdn.example.org/body-{index}.pdf'} for index in range(400)]
    assert len(json.dumps(value['pdf_clues']).encode()) < 65536
    result = validate_document_metadata(value, target_doi=DOI)
    assert result.abstract == 'Observed abstract.' and result.dates and not result.partial
    assert result.facts.status == 'complete' and 'overflow' not in result.facts.diagnostics
    assert len(result.facts.candidates) == 400 and len(result.facts.model_dump_json().encode()) > 65536


def test_snapshot_dates_have_no_old_count_veto_and_keep_native_annotations():
    dates = [{'value': f'{year}-01-02', 'precision': 'day'} for year in range(1700, 2000)]
    value = envelope(dates=dates)
    value['recovery'] = {'attempts': 1}
    result = validate_document_metadata(value)
    assert len(result.dates) == 300 and result.abstract == ABSTRACT
    assert result.recovery == value['recovery'] and result.diagnostics_status == value['diagnostics_status']


def test_pdf_only_validator_keeps_transient_current_candidate_and_durable_refresh_separate():
    from allfold.application.document_metadata import validate_document_pdf_clues
    value = envelope()
    del value['metadata']
    del value['metadata_status']
    del value['extraction_diagnostics']
    value['pdf_clues'] = pdf_clues(candidates=[{'stage': 'P2', 'rule_id': 'R060',
        'url': 'https://cdn.example/Case.PDF?signature=A%2FB&key=2', 'reader_kind': 'lww',
        'referer': 'https://journals.lww.com/journal/_layouts/15/oaks.journals/downloadpdf.aspx?an=12345678-123456789-12345'}])
    result = validate_document_pdf_clues(value, target_doi='10.5555/formal')
    assert result.current_candidates[0].url == 'https://cdn.example/Case.PDF?signature=A%2FB&key=2'
    assert result.current_candidates[0].referer.endswith('?an=12345678-123456789-12345')
    assert result.facts.candidates[0].url is None
    assert result.facts.candidates[0].refresh.kind == 'document-pdf'


def test_form_is_persisted_as_refresh_action_without_mechanical_get_url():
    from allfold.application.document_metadata import validate_document_pdf_clues
    value = envelope()
    value['pdf_clues'] = pdf_clues(candidates=[{'stage': 'P4', 'rule_id': 'R059',
        'url': 'https://www.microbiologyresearch.org/content/one/pdf', 'action': 'refresh_form'}])
    result = validate_document_pdf_clues(value)
    candidate, = result.facts.candidates
    assert candidate.url is None and candidate.action == 'refresh_form'
    assert candidate.refresh.kind == 'document-pdf'
    assert result.current_candidates[0].url == 'https://www.microbiologyresearch.org/content/one/pdf'


def test_reader_navigation_keeps_signed_url_and_access_progress_out_of_durable_facts():
    from allfold.application.document_metadata import validate_document_pdf_clues
    value = envelope()
    value['pdf_clues'] = pdf_clues()
    value['reader_result'] = {'url': 'https://cdn.example/Case.PDF?Signature=A%2Fb&Expires=2',
        'referer': 'https://reader.example/current?token=CuR%2Brent', 'context_changed': True, 'context_key': 'a'*64}
    result = validate_document_pdf_clues(value)
    assert result.reader_result.url == value['reader_result']['url']
    assert result.reader_result.referer == value['reader_result']['referer']
    assert result.reader_result.context_changed
    assert result.reader_result.context_key == 'a'*64
    assert not result.current_candidates and not result.facts.candidates


@pytest.mark.parametrize('change', [
    {'url': 'http://127.0.0.1/private.pdf'},
    {'url': 'ftp://cdn.example/main.pdf'},
    {'referer': 'https://user:password@reader.example/'},
    {'context_changed': 1},
    {'context_key': 'raw Cookie'},
    {'cookie': 'private'},
])
def test_invalid_reader_context_preserves_independent_current_pdf(change):
    from allfold.application.document_metadata import validate_document_pdf_clues
    value = envelope()
    body = 'https://cdn.example/main.pdf?token=' + 'x' * 9000
    value['pdf_clues'] = pdf_clues(landing_url='https://publisher.example/article?q=' + 'q' * 9000,
        candidates=[{'stage': 'P4', 'rule_id': 'R037', 'url': body, 'referer': 'https://reader.example/article?q=' + 'r' * 9000}])
    value['reader_result'] = {'url': 'https://cdn.example/main.pdf',
        'referer': None, 'context_changed': False, 'context_key': 'a'*64, **change}
    result = validate_document_pdf_clues(value)
    assert result.reader_result is None
    assert result.current_candidates[0].url == body
    assert result.current_candidates[0].referer == value['pdf_clues']['candidates'][0]['referer']
    assert 'invalid-url' in result.facts.diagnostics
