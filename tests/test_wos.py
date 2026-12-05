"""WoS export, source authority and workflow page ownership with isolated fixtures."""
import os
import re
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from allfold.application.browser_runtime import BrowserTaskLock
from allfold.application.coordinators.login import LoginCoordinator, ServicePreparation
from allfold.application.research import ReadRequest, ResearchService, ResearchTarget
from allfold.application.research_queries import KeywordSearch
from allfold.application.wos_discovery import WoSBrowserQuery
from allfold.application.workspace_tasks import WorkspaceTaskHost
from allfold.config import AccessService
from allfold.models import ExternalIds
from allfold.persistence.paper_models import PaperMetadata
from allfold.persistence.user_state import load_user_state, compare_write_user_state
from allfold.providers.wos import build_native_query, read_export
from electron_test_helpers import OfflineBridge
from safety_config_helpers import current_library


def test_native_wos_expression_keeps_its_own_operators_inside_the_configured_scope():
    expression = 'TS=(“adaptive (nested)” NEAR/3 orga?i$*) OR TI=(feedback NOT delayed)'

    assert build_native_query(expression, ('1541-0420', '0006341x', '0006-341X'),
                              '2026-02-01', '2026-02-28') == (
        '(TS=("adaptive (nested)" NEAR/3 orga?i$*) OR TI=(feedback NOT delayed)) '
        'AND IS=(0006-341X OR 1541-0420) AND DOP=2026-02-01/2026-02-28'
    )


@pytest.mark.parametrize('expression', [
    'TS=(causal)) OR TS=(everything',
    'TS=(causal)） OR （TS=(everything)',
    'TS=("unterminated)',
    'TS=causal; TS=everything',
    'TS=causal\\',
])
def test_native_wos_rejects_expressions_that_can_escape_the_configured_scope(expression):
    with pytest.raises(ValueError):
        build_native_query(expression, ('0006-341X',))


def test_native_wos_requires_valid_scope_issns_and_calendar_dates():
    assert build_native_query('TS=causal', ('0006-341X',)) == '(TS=causal) AND IS=(0006-341X)'
    with pytest.raises(ValueError):
        build_native_query('TS=causal', ())
    with pytest.raises(ValueError):
        build_native_query('TS=causal', ('0006-3410',))
    with pytest.raises(ValueError):
        build_native_query('TS=causal', ('0006-341X',), '2026-02-30', '2026-03-01')


def record(doi='10.1234/example', ut='WOS:000123456700001', **updates):
    raw = dict(DI=doi, UT=ut, TI='Old title', SO='Provider title', SN='0006-341X', PY='2026',
               AF='Fan, Jianqing', AB='Original abstract')
    raw.update(updates)
    return {key: [value] if isinstance(value, str) else value for key, value in raw.items()}


def tagged(records, ending=True):
    lines = ['FN Clarivate Analytics Web of Science', 'VR 1.0']
    for raw in records:
        lines.append('PT J')
        for key, values in raw.items():
            for index, value in enumerate(values):
                lines.append((key + ' ' if index == 0 else '   ') + value)
        lines.append('ER')
    if ending:
        lines.append('EF')
    return '\n'.join(lines) + '\n'


def test_download_reader_rejects_unissued_and_replaced_paths(tmp_path):
    relative = 'allfold-wos/run-token/batch-token.txt'
    target = tmp_path / relative
    target.parent.mkdir(parents=True)
    target.write_text(tagged([record()]))
    content, root = read_export(str(target), relative)
    assert content.startswith('FN ') and root == tmp_path
    with pytest.raises(ValueError):
        read_export(str(target), relative.replace('batch-token', 'other-token'))
    with pytest.raises(ValueError):
        read_export(str(target), relative, tmp_path / 'different-root')
    hardlink = tmp_path / 'hardlink'
    os.link(target, hardlink)
    with pytest.raises(ValueError):
        read_export(str(target), relative)
    hardlink.unlink()
    target.unlink()
    target.symlink_to(tmp_path / 'outside')
    with pytest.raises(OSError):
        read_export(str(target), relative)


def wos_config(tmp_path, *, method='carsi'):
    path, _, _, _ = current_library(tmp_path)
    path.write_text(path.read_text() + '\ninstitution:\n  name: Test University\n')
    state = load_user_state(path)
    wos = AccessService.create('Web of Science', 'https://www.webofscience.com/', access_method=method)
    compare_write_user_state(path, replace(state.state,
        access_services=(*state.state.access_services, wos)), state.revision)
    return path


class PreparedWoS:
    def prepared_authority(self, saved, service_id):
        assert any(service.id == service_id and service.name == 'Web of Science' for service in saved.services)
        return ServicePreparation(status='Opened', page_id=71)


class ExportBridge(OfflineBridge):
    connected = True

    def __init__(self, rows, *, batch_limit=1, released=None, after_query=None):
        self.rows = rows
        self.batch_limit = batch_limit
        self.released = {'released': True} if released is None else released
        self.after_query = after_query
        self.calls = []

    def execute(self, action, data, progress=None, *, verify_recovery=None):
        self.calls.append((action, data))
        if action == 'wos_query':
            result = dict(page_id=71, total=len(self.rows), batch_limit=self.batch_limit)
            if self.after_query is not None:
                self.after_query()
        elif action == 'wos_export':
            selected = self.rows[data['first']-1:data['last']]
            Path(data['filename']).write_text(tagged(selected))
            result = dict(filename=data['filename'], page_id=71)
        else:
            assert action == 'release_workflow_pages'
            result = self.released
        future = Future()
        future.set_result(result)
        return future


def wos_arguments(host, *, workflow_id='wos-query', cancel_event=None):
    inputs = host.capture_inputs(credentials=False)
    return dict(inputs=inputs, query='TS=(causal)', workflow_id=workflow_id,
        service_id=next(service.id for service in inputs.browser.services if service.name == 'Web of Science'),
        cancel_event=cancel_event or threading.Event())


def test_wos_returns_native_evidence_and_preserves_captured_access_until_release(tmp_path):
    config = wos_config(tmp_path)
    rows = [record(doi='10.5555/outside', ut='WOS:2', SN=[], SO='Outside the Library'),
            record(doi='10.5555/inside', ut='WOS:1')]
    bridge = ExportBridge(rows, after_query=lambda: config.write_text(config.read_text() + '\n# External edit\n'))
    lock = BrowserTaskLock()
    host = WorkspaceTaskHost(config, bridge=bridge, browser_lock=lock)
    query = WoSBrowserQuery(PreparedWoS(), bridge=bridge, browser_lock=lock, workspace_tasks=host)
    arguments = wos_arguments(host)
    result = query.execute(**arguments)

    assert result.status == 'complete' and result.total == 2
    assert [item.external_ids.doi for item in result.records] == ['10.5555/outside', '10.5555/inside']
    assert result.records[0].journal == 'Outside the Library'
    expected_scope = arguments['inputs'].browser.scope
    assert [action for action, _ in bridge.calls] == ['wos_query', 'wos_export', 'wos_export', 'release_workflow_pages']
    assert all(data['service_scope'] == expected_scope and data['service_id'] == arguments['service_id']
               for _, data in bridge.calls[:-1])
    assert bridge.calls[-1][1] == {'workflow_id': 'wos-query', 'task_id': 'wos-query'}
    assert lock.owner is None
    assert not (tmp_path / 'workspace' / 'papers.sqlite').exists()

def test_wos_sends_the_saved_direct_entry_without_prior_prepare(tmp_path):
    config = wos_config(tmp_path, method='manual')
    bridge, lock = ExportBridge([record()]), BrowserTaskLock()
    host = WorkspaceTaskHost(config, bridge=bridge, browser_lock=lock)
    query = WoSBrowserQuery(LoginCoordinator(bridge, lock), bridge=bridge, browser_lock=lock, workspace_tasks=host)
    result = query.execute(**wos_arguments(host))
    assert result.status == 'complete'
    assert [action for action, _ in bridge.calls] == ['wos_query', 'wos_export', 'release_workflow_pages']
    assert bridge.calls[0][1]['access_url'] == 'https://www.webofscience.com/'
    assert bridge.calls[0][1]['service_entry'] is None


def test_wos_applies_limit_to_native_ranges_and_streams_raw_counts(tmp_path):
    config = wos_config(tmp_path)
    repeated = record(doi='10.5555/repeated', ut='WOS:1')
    rows = [repeated, record(doi='bad', ut='bad', invalid_tag='Malformed record field'), repeated,
            record(doi='10.5555/outside-limit', ut='WOS:4')]
    bridge, lock = ExportBridge(rows, batch_limit=2), BrowserTaskLock()
    host = WorkspaceTaskHost(config, bridge=bridge, browser_lock=lock)
    query = WoSBrowserQuery(PreparedWoS(), bridge=bridge, browser_lock=lock, workspace_tasks=host)
    batches = []

    def receive(records, retrieved, total):
        # A caller can commit each batch before the next export begins.
        assert bridge.calls[-1][0] == 'wos_export'
        assert len([call for call in bridge.calls if call[0] == 'wos_export']) == len(batches) + 1
        batches.append(([item.external_ids.doi for item in records], retrieved, total))

    result = query.execute(**wos_arguments(host), limit=3, records_callback=receive)

    exports = [data for action, data in bridge.calls if action == 'wos_export']
    assert [(batch['first'], batch['last']) for batch in exports] == [(1, 2), (3, 3)]
    for batch in exports:
        suffix = Path(batch['filename']).relative_to(batch['download_root']).as_posix()
        assert re.fullmatch(r'allfold-wos/[a-f0-9]+/[a-f0-9]+\.txt', suffix)
        assert not Path(batch['filename']).exists()
    assert batches == [(['10.5555/repeated'], 2, 4), (['10.5555/repeated'], 1, 4)]
    assert result.records == () and result.retrieved == 3 and result.total == 4
    assert result.status == 'partial' and result.reason == 'caller_limit'
    assert any('record_2_unusable' in limitation for limitation in result.limitations)
    assert any('duplicate_UT_in_query' in limitation for limitation in result.limitations)
    assert bridge.calls[-1][0] == 'release_workflow_pages' and lock.owner is None


def test_wos_reports_bad_export_rows_without_delivering_unverified_evidence(tmp_path):
    config = wos_config(tmp_path)
    rows = [record(doi='10.5555/followed', ut='WOS:1', SN=[], EI='1541-0420'),
            record(doi='10.5555/outside-scope', ut='WOS:2'),
            record(doi='10.5555/broken-batch', ut='WOS:3', EI='1541-0420'),
            record(doi='10.5555/missing', ut='WOS:4', EI='1541-0420')]

    class MalformedSecondBatch(ExportBridge):
        def execute(self, action, data, progress=None, *, verify_recovery=None):
            future = super().execute(action, data, progress=progress, verify_recovery=verify_recovery)
            if action == 'wos_export' and data['first'] == 3:
                Path(data['filename']).write_text(tagged(rows[2:3], ending=False))
            return future

    bridge, lock = MalformedSecondBatch(rows, batch_limit=2), BrowserTaskLock()
    host = WorkspaceTaskHost(config, bridge=bridge, browser_lock=lock)
    query = WoSBrowserQuery(PreparedWoS(), bridge=bridge, browser_lock=lock, workspace_tasks=host)
    batches = []
    result = query.execute(**wos_arguments(host), scope_issns=('1541-0420',),
                           records_callback=lambda *batch: batches.append(batch))

    good, bad = batches
    assert [item.external_ids.doi for item in good[0]] == ['10.5555/followed']
    assert good[1:] == (2, 4) and bad == ((), 1, 4)
    assert result.status == 'partial' and result.reason == 'export_failed'
    assert result.retrieved == 3 and result.total == 4
    assert any('outside_scope_issns' in issue for issue in result.limitations)
    assert any('missing_EF' in issue for issue in result.limitations)
    assert bridge.calls[-1][0] == 'release_workflow_pages' and lock.owner is None


def test_wos_cancels_a_later_batch_and_keeps_earlier_delivery_until_native_settlement(tmp_path):
    class PendingSecondExport(ExportBridge):
        pending = Future()
        started = threading.Event()
        cancelled = threading.Event()

        def execute(self, action, data, progress=None, *, verify_recovery=None):
            if action == 'wos_export' and data['first'] == 2:
                self.calls.append((action, data))
                self.started.set()
                return self.pending
            return super().execute(action, data, progress=progress, verify_recovery=verify_recovery)

        def cancel_workflow(self, workflow_id):
            assert workflow_id == 'wos-query'
            self.cancelled.set()

    config = wos_config(tmp_path)
    bridge = PendingSecondExport([record(), record(doi='10.5555/unfinished', ut='WOS:2')])
    lock = BrowserTaskLock()
    host = WorkspaceTaskHost(config, bridge=bridge, browser_lock=lock)
    query = WoSBrowserQuery(PreparedWoS(), bridge=bridge, browser_lock=lock, workspace_tasks=host)
    cancel, batches = threading.Event(), []
    with ThreadPoolExecutor(max_workers=1) as pool:
        work = pool.submit(query.execute, **wos_arguments(host, cancel_event=cancel),
                           records_callback=lambda *batch: batches.append(batch))
        try:
            assert bridge.started.wait(3)
            assert len(batches) == 1 and batches[0][1:] == (1, 2)
            cancel.set()
            assert bridge.cancelled.wait(3)
            assert not work.done() and lock.owner is not None
            assert bridge.calls[-1][0] == 'wos_export'
        finally:
            bridge.pending.set_result({'diagnostic': {'stage': 'wos_download', 'code': 'download_cancelled'}})
        result = work.result(timeout=3)

    assert result.status == result.reason == 'cancelled' and result.retrieved == 1
    assert len(batches) == 1 and batches[0][0][0].external_ids.doi == '10.1234/example'
    assert bridge.calls[-1][0] == 'release_workflow_pages' and lock.owner is None


def test_wos_uses_one_optional_deadline_across_native_calls_and_keeps_completed_batches(tmp_path, monkeypatch):
    clock = SimpleNamespace(now=100)
    monkeypatch.setattr('allfold.application.wos_discovery.time', SimpleNamespace(
        monotonic=lambda: clock.now, time=lambda: 1700000000 + clock.now - 100))
    config = wos_config(tmp_path)
    bridge, lock = ExportBridge([record(), record(doi='10.5555/after-deadline', ut='WOS:2')]), BrowserTaskLock()
    host = WorkspaceTaskHost(config, bridge=bridge, browser_lock=lock)
    query = WoSBrowserQuery(PreparedWoS(), bridge=bridge, browser_lock=lock, workspace_tasks=host)
    batches = []

    def receive(*batch):
        batches.append(batch)
        clock.now = 102

    result = query.execute(**wos_arguments(host), deadline=101, records_callback=receive)

    assert result.status == 'partial' and result.reason == 'timeout' and result.retrieved == 1
    assert len(batches) == 1 and batches[0][1:] == (1, 2)
    assert [action for action, _ in bridge.calls] == ['wos_query', 'wos_export', 'release_workflow_pages']
    assert [data['deadline_ms'] for _, data in bridge.calls[:-1]] == [1700000001000] * 2
    assert lock.owner is None


@pytest.mark.parametrize('title', ['Other title', ''])
def test_wos_quarantines_conflicting_ut_across_batches(tmp_path, title):
    config = wos_config(tmp_path)
    bridge = ExportBridge([record(doi='10.5555/first', ut='WOS:1'),
                           record(doi='10.5555/other', ut='WOS:1', TI=title)])
    lock = BrowserTaskLock()
    host = WorkspaceTaskHost(config, bridge=bridge, browser_lock=lock)
    query = WoSBrowserQuery(PreparedWoS(), bridge=bridge, browser_lock=lock, workspace_tasks=host)
    result = query.execute(**wos_arguments(host))
    assert result.status == 'failed'
    assert result.records == ()
    assert any('conflicting incoming WoS records' in warning for warning in result.limitations)
    assert lock.owner is None


def test_wos_reports_missing_bibliography_in_a_qualified_record(tmp_path):
    config = wos_config(tmp_path)
    bridge, lock = ExportBridge([record(TI=[])]), BrowserTaskLock()
    host = WorkspaceTaskHost(config, bridge=bridge, browser_lock=lock)
    query = WoSBrowserQuery(PreparedWoS(), bridge=bridge, browser_lock=lock, workspace_tasks=host)
    result = query.execute(**wos_arguments(host))
    assert result.status == 'partial'
    assert result.records[0].external_ids.doi == '10.1234/example'
    assert 'record_1_missing_title' in result.limitations


def test_wos_conflicts_do_not_spread_through_a_doi_bearing_records_reported_pmid(tmp_path):
    config = wos_config(tmp_path)
    rows = [record(doi='10.5555/first', ut='WOS:1', PM='41'),
            record(doi='10.5555/conflict', ut='WOS:1', PM='42', TI=[]),
            record(doi='10.5555/independent', ut='WOS:2', PM='42')]
    bridge, lock = ExportBridge(rows, batch_limit=3), BrowserTaskLock()
    host = WorkspaceTaskHost(config, bridge=bridge, browser_lock=lock)
    query = WoSBrowserQuery(PreparedWoS(), bridge=bridge, browser_lock=lock, workspace_tasks=host)
    result = query.execute(**wos_arguments(host))
    assert result.status == 'partial'
    kept, = result.records
    assert kept.external_ids.doi == '10.5555/independent'
    assert kept.external_ids.model_dump()['pmid'] == '42'


def research_search_fixture(tmp_path, rows, *, batch_limit=2):
    config = wos_config(tmp_path)
    bridge, lock = ExportBridge(rows, batch_limit=batch_limit), BrowserTaskLock()
    host = WorkspaceTaskHost(config, bridge=bridge, browser_lock=lock)
    service = ResearchService(host, login=PreparedWoS(), bridge=bridge, browser_lock=lock, publish=lambda *_: None)
    created = service.create_workspace('Research', None)
    target = ResearchTarget(repository_id=created['repository_id'], workspace_id=created['workspace'].id)
    return host, service, target


def run_research_search(host, service, target):
    query = KeywordSearch(query_type='keyword', provider='wos', expression='TS=(causal)',
                         service_id=wos_arguments(host)['service_id'])
    search_id = service.admit_search(target, query)['search_id']
    request = ReadRequest(scope='current_results', search_id=search_id, **target.model_dump())
    deadline = time.monotonic() + 5
    while True:
        observed = service.read(request)
        if observed['search']['ended_at']:
            break
        assert time.monotonic() < deadline, observed['search']
        time.sleep(.01)
    return observed


def test_research_search_saves_records_with_optional_wos_accessions_in_one_batch(tmp_path):
    mixed_ut = 'wos:a1999aa01234567'
    numeric = record(doi=[], ut='WOS:000000000000042')
    rows = [
        numeric,
        record(doi='10.5555/mixed', ut=mixed_ut),
        record(doi=[], ut='WOS:A2000BB01234567'),
        record(doi='10.5555/no-ut', ut=[]),
        record(doi='10.5555/bad-ut', ut='WOS:INVALID'),
        record(doi=[], ut=[], PM='101'),
        record(doi=[], ut='WOS:INVALID', PM='202'),
        record(doi=[], ut='WOS:INVALID'),
        record(doi=[], ut=mixed_ut.upper()),
        numeric,
        record(doi=[], ut='WOS:000000000000043'),
    ]
    host, service, target = research_search_fixture(tmp_path, rows, batch_limit=len(rows))
    observed = run_research_search(host, service, target)

    search = observed['search']
    assert search['matched_count'] == search['retrieved_count'] == 11
    assert search['identified_count'] == search['new_count'] == 8
    assert search['reason'] == 'partial_evidence'
    assert 'record_8_unusable' in search['issue']
    assert 'duplicate_UT_in_query' in search['issue']
    items = observed['items']
    assert all(item.state == 'staging' for item in items)
    assert [(item.identity.namespace, item.identity.value) for item in items] == [
        ('wos', 'WOS:000000000000042'),
        ('doi', '10.5555/mixed'),
        ('wos', 'WOS:A2000BB01234567'),
        ('doi', '10.5555/no-ut'),
        ('doi', '10.5555/bad-ut'),
        ('pmid', '101'),
        ('pmid', '202'),
        ('wos', 'WOS:000000000000043'),
    ]
    mixed = service.read(ReadRequest(scope='paper', staging_id=items[1].staging_id, **target.model_dump()))['paper']
    assert {(item.namespace, item.value) for item in mixed['identities']} == {
        ('doi', '10.5555/mixed'), ('wos', 'WOS:A1999AA01234567'),
    }


def test_research_search_matches_only_direct_wos_identifiers(tmp_path):
    rows = [record(doi='10.5555/unrelated', ut='WOS:1', PM='41'),
            record(doi=[], ut='WOS:2', PM='42')]
    host, service, target = research_search_fixture(tmp_path, rows)
    with host.research_repository(expected_repository_id=target.repository_id) as repository:
        unrelated = repository.admit_paper(target.workspace_id, direct_ids=ExternalIds(pmid='41'),
                                          metadata=PaperMetadata(title='Different Paper')).paper
        doi_free = repository.admit_paper(target.workspace_id, direct_ids=ExternalIds(pmid='42'),
                                        metadata=PaperMetadata(title='DOI-free Paper')).paper
    observed = run_research_search(host, service, target)
    staged, formal = observed['items']
    assert staged.state == 'staging' and staged.identity.value == '10.5555/unrelated'
    assert formal.state == 'formal' and formal.paper_id == doi_free.id
    with host.research_repository(read_only=True, expected_repository_id=target.repository_id) as repository:
        assert repository.get(unrelated.id) == unrelated
        assert repository.match_id(ExternalIds(wos='WOS:2')) == doi_free.id


def test_titleless_search_hit_merges_evidence_only_when_direct_identity_requalifies_a_title(tmp_path):
    from allfold.persistence.paper_models import SearchCandidate

    rows = [record(doi='10.5555/formal', ut='WOS:1', TI=[], DE='new keyword', PD='OCT 11'),
            record(doi='10.5555/staged', ut='WOS:2', TI=[], DE='staged keyword'),
            record(doi='10.5555/unknown', ut='WOS:3', TI=[], DE='unknown keyword')]
    host, service, target = research_search_fixture(tmp_path, rows)
    with host.research_repository(expected_repository_id=target.repository_id) as repository:
        saved = repository.admit_paper(target.workspace_id, direct_ids=ExternalIds(doi='10.5555/formal'),
                                      metadata=PaperMetadata(title='Saved Formal Title')).paper
        previous_search = repository.start_search(target.workspace_id, {'provider': 'wos'})
        repository.save_search_batch(target.workspace_id, previous_search, (
            SearchCandidate(ExternalIds(doi='10.5555/staged'), PaperMetadata(title='Saved Staging Title')),
        ), retrieved_count=1)
        repository.finish_search(target.workspace_id, previous_search)

    observed = run_research_search(host, service, target)

    formal, staged, unknown = observed['items']
    assert formal.paper_id == saved.id and staged.staging_id is not None
    assert unknown.state == 'unavailable' and unknown.title is None
    assert observed['search']['new_count'] == 0
    with host.research_repository(read_only=True, expected_repository_id=target.repository_id) as repository:
        updated = repository.get(saved.id).metadata
        assert updated.title == 'Saved Formal Title'
        assert updated.abstract == 'Original abstract' and updated.author_keywords == ('new keyword',)
        assert updated.ordinary_dates == ('2026-10-11',)
        stage = repository.get_literature(target.workspace_id, staging_id=staged.staging_id).metadata
        assert stage.title == 'Saved Staging Title'
        assert stage.author_keywords == ('staged keyword',)


def test_wos_application_owner_survives_repository_maintenance(tmp_path):
    config = wos_config(tmp_path)
    bridge, lock = ExportBridge([record()]), BrowserTaskLock()
    host = WorkspaceTaskHost(config, bridge=bridge, browser_lock=lock)
    changes = []
    bridge.after_query = lambda: changes.append(host.begin_change(whole=True))
    query = WoSBrowserQuery(PreparedWoS(), bridge=bridge, browser_lock=lock, workspace_tasks=host)
    try:
        result = query.execute(**wos_arguments(host))
        assert result.status == 'complete' and result.records[0].external_ids.doi == '10.1234/example'
        assert [action for action, _ in bridge.calls] == ['wos_query', 'wos_export', 'release_workflow_pages']
    finally:
        host.finish_change(changes[0])


@pytest.mark.parametrize('cleanup', [{'released': False}, {'ok': False}])
def test_wos_maintenance_requires_a_confirmed_page_loan_terminal(tmp_path, cleanup):
    config = wos_config(tmp_path)
    bridge, lock = ExportBridge([], released=cleanup), BrowserTaskLock()
    host = WorkspaceTaskHost(config, bridge=bridge, browser_lock=lock)
    query = WoSBrowserQuery(PreparedWoS(), bridge=bridge, browser_lock=lock, workspace_tasks=host)
    result = query.execute(**wos_arguments(host))
    change = host.begin_change(browser=True)
    try:
        if 'released' in cleanup:
            assert result.status == 'empty' and lock.owner is None
            host.drain_change(change)
        else:
            assert result.status == 'cancelled' and lock.owner is not None
            with pytest.raises(RuntimeError, match='resources could not be settled'):
                host.drain_change(change)
    finally:
        host.finish_change(change)
