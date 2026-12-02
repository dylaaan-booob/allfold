"""WoS export, source authority and workflow page ownership with isolated fixtures."""
import os
import threading
from concurrent.futures import Future
from dataclasses import replace
from pathlib import Path

import pytest

from allfold.application.browser_runtime import BrowserTaskLock
from allfold.application.coordinators.login import ServicePreparation
from allfold.application.wos_discovery import WoSDiscoveryStage
from allfold.config import AccessService
from allfold.persistence.user_state import load_user_state, compare_write_user_state
from allfold.providers.wos import read_export
from electron_test_helpers import OfflineBridge
from integrated_run_helpers import run_integrated
from library_helpers import seed_paper
from safety_config_helpers import current_library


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


def wos_run_config(tmp_path):
    path, _, _, _ = current_library(tmp_path)
    path.write_text(path.read_text() + '\ninstitution:\n  name: Test University\nenabled_providers: [wos]\n')
    state = load_user_state(path)
    wos = AccessService.create('Web of Science', 'https://www.webofscience.com/')
    compare_write_user_state(path, replace(state.state,
        access_services=(*state.state.access_services, wos)), state.revision)
    return path


class PreparedWoS:
    def prepared_authority(self, saved, service_id):
        assert any(service.id == service_id and service.name == 'Web of Science' for service in saved.services)
        return ServicePreparation(status='Opened', page_id=71)


def run_exported_records(path, rows):
    class Bridge(OfflineBridge):
        connected = True

        def execute(self, action, data, progress=None, *, verify_recovery=None):
            future = Future()
            if action == 'wos_query':
                value = dict(page_id=71, total=len(rows), batch_limit=len(rows))
            elif action == 'wos_export':
                Path(data['filename']).write_text(tagged(rows))
                value = dict(filename=data['filename'], page_id=71)
            else:
                assert action == 'release_workflow_pages'
                value = {'released': True}
            future.set_result(value)
            return future

    stage = WoSDiscoveryStage(PreparedWoS(), bridge=Bridge(), browser_lock=BrowserTaskLock())
    return run_integrated(path, wos_stage=stage.execute_stage, workflow_id='parent-run')


def test_conflicting_direct_identity_owners_block_capture(tmp_path):
    from allfold.models import ExternalIds
    from allfold.persistence.paper_repository import PaperRepository, PaperMetadata
    path = wos_run_config(tmp_path)
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        seed_paper(repository, direct_ids=ExternalIds(doi='10.1234/example'),
            metadata=PaperMetadata(title='DOI owner'))
        seed_paper(repository, direct_ids=ExternalIds(wos='WOS:000123456700001'),
            metadata=PaperMetadata(title='WoS owner'))
        before = repository.list_papers()

    result = run_exported_records(path, [record()])

    assert result.facts.statistics['conflicts'] == 1
    assert result.facts.created_papers == result.facts.existing_papers == 0
    with PaperRepository.open(workspace) as repository:
        assert repository.list_papers() == before


@pytest.mark.parametrize(('change_after_query', 'prepared_page'),
    [(None, 71), ('comment', 71), ('unrelated', 71),
     ('journal_display', 71), ('unused_service', 71),
     ('keyword', 71), ('date', 71), ('journal_scope', 71),
     ('access', 71), ('prepared', 71), (None, None), (None, 42)])
def test_coordinator_preserves_saved_service_scope_and_prepared_page_across_batches(
    tmp_path, monkeypatch, change_after_query, prepared_page,
):
    from allfold.application.browser_services import BrowserServiceSnapshot
    from allfold.application.coordinators.run_coordinator import RunCoordinator, StartOutcome
    from allfold.application.run_state import read_last_run_snapshot
    from allfold.diagnostics import DiagnosticStore
    from allfold.persistence.paper_repository import PaperRepository

    path = wos_run_config(tmp_path)
    saved = BrowserServiceSnapshot.read(path)
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    PaperRepository.create(workspace).close()

    class Login:
        def prepared_page(self, saved, service_id):
            assert any(service.id == service_id and service.name == "Web of Science" for service in saved.services)
            return prepared_page
        def prepared_authority(self, saved, service_id):
            return ServicePreparation(status='Opened', page_id=prepared_page) if prepared_page is not None else None


    recovery = [{'recovery_action': 'page_refresh', 'count': 1, 'outcome': 'recovered',
        'first': {'stage': 'navigation', 'code': 'load_failed', 'net_code': -100},
        'last': {'stage': 'navigation', 'page_id': 71}}]

    class Bridge(OfflineBridge):
        connected = True
        calls = []
        cleanup_dispatched = threading.Event()
        cleanup_result = Future()
        def execute(self, action, data, progress=None, **kwargs):
            self.calls.append((action, data))
            future = Future()
            if action == 'release_workflow_pages':
                self.cleanup_dispatched.set()
                return self.cleanup_result
            elif action == 'wos_query':
                if change_after_query in {'journal_display', 'unused_service', 'journal_scope', 'access'}:
                    current = load_user_state(path)
                    if change_after_query == 'unused_service':
                        state = replace(current.state, access_services=(*current.state.access_services,
                            AccessService.create('Unrelated', 'https://unrelated.example/')))
                    elif change_after_query == 'access':
                        state = replace(current.state, access_services=tuple(s.model_copy(update={
                            'access_url': 'https://changed.example/'}) if s.name == 'Web of Science' else s
                            for s in current.state.access_services))
                    else:
                        update = {'name': 'Display alias'} if change_after_query == 'journal_display' else {'issn': '0090-5364'}
                        state = replace(current.state, journals=tuple(j.model_copy(update=update) for j in current.state.journals))
                    compare_write_user_state(path, state, current.revision)
                elif change_after_query:
                    text = path.read_text()
                    if change_after_query == 'keyword':
                        text = text.replace('keyword_expression: causal', 'keyword_expression: inference')
                    elif change_after_query == 'date':
                        text = text.replace('to_month: 2026-01', 'to_month: 2026-02')
                    elif change_after_query == 'unrelated':
                        text += '\nlog_level: DEBUG\nworkflow:\n  managed_page_global_limit: 8\n'
                    else:
                        text += '\n# changed during Query\n'
                    path.write_text(text)
                result = dict(page_id=72 if change_after_query == 'prepared' else 71, total=2, batch_limit=1, recovery=recovery)
            else:
                assert action == 'wos_export'
                Path(data['filename']).write_text(tagged([record(doi=f"10.1234/{data['first']}",
                    ut=f"WOS:{data['first']}", PD='JAN')]))
                if data['first'] == 2:
                    assert data['page_id'] == 73
                result = dict(filename=data['filename'], page_id=73)
            future.set_result(result)
            return future

    bridge, lock = Bridge(), BrowserTaskLock()
    store = DiagnosticStore(path, root=tmp_path / "logs")
    stage = WoSDiscoveryStage(Login(), bridge=bridge, browser_lock=lock)
    coordinator = RunCoordinator(path, diagnostics=store, wos_stage=stage)
    monkeypatch.setattr('allfold.application.coordinators.run_coordinator.run_integrated', run_integrated)

    legacy = workspace / '.allfold' / 'last-wos-run.json'
    legacy.parent.mkdir()
    original = b'{"schema_version":4,"provider":"wos","result":{"returned_records":5}}\n'
    legacy.write_bytes(original)
    assert coordinator.start().outcome is StartOutcome.STARTED
    task_id = coordinator.snapshot().task_id
    try:
        assert bridge.cleanup_dispatched.wait(2)
        snapshot = coordinator.snapshot()
        assert snapshot.worker_alive and snapshot.browser_active and lock.owners
        assert coordinator.start().outcome is StartOutcome.ALREADY_RUNNING
    finally:
        bridge.cleanup_result.set_result({'released': True})
        coordinator.join()
    assert [action for action, _ in bridge.calls] == ['wos_query', 'wos_export', 'wos_export', 'release_workflow_pages']
    assert bridge.calls[-1][1] == {'workflow_id': task_id, 'task_id': task_id}
    query = bridge.calls[0][1]
    assert query['service_entry']['resource_name'] == 'Web of Science'
    assert [data['page_id'] for _, data in bridge.calls[1:-1]] == [
        72 if change_after_query == 'prepared' else 71, 73]
    assert all(data['service_id'] == next(s.id for s in saved.services if s.name == 'Web of Science')
               and data['service_scope'] == saved.scope for _, data in bridge.calls[:-1])
    assert len({data['task_id'] for _, data in bridge.calls}) == 1
    assert all(data['workflow_id'] == task_id for _,data in bridge.calls)
    history, = store.history()['records']
    assert history['task_id'] == task_id and history['provider'] == 'integrated'
    assert history['outcome'] == 'completed'
    assert history['details']['recovery'] == recovery
    finished = coordinator.snapshot()
    assert finished.status.value == 'FINISHED'
    assert not finished.browser_active and lock.owner is None
    assert legacy.read_bytes() == original
    latest = read_last_run_snapshot(legacy.parent.parent)
    assert latest.snapshot.facts == finished.result.facts
    facts = latest.snapshot.facts
    assert facts.statistics['returned_records'] == 2
    assert len(facts.details['batches']) == 2 and facts.details['query_finished']
    assert [(j.status, j.identifiers) for j in facts.journals] == [('observed', ())]
    assert history['details']['wos_checks']['completed_batches'] == 2
    assert history['details']['run_sources'][0]['provider'] == 'wos'


@pytest.mark.parametrize('edit', ['comment', 'journal_display', 'keyword', 'access', 'read_interleave'])
def test_wos_retains_captured_scope_across_unaccepted_edits(tmp_path, monkeypatch, edit):
    from allfold.application.run_commit import capture_run_workspace
    from allfold.persistence.safe_write import ContentChangedError

    path = wos_run_config(tmp_path)
    wos = next(s for s in load_user_state(path).state.access_services if s.name == 'Web of Science')

    class Bridge(OfflineBridge):
        connected = True
        calls = []
        def execute(self, action, data, progress=None, **kwargs):
            self.calls.append((action, data))
            future = Future()
            future.set_result(dict(page_id=71, total=0, batch_limit=0) if action == 'wos_query' else {'released': True})
            return future
    bridge = Bridge()
    stage = WoSDiscoveryStage(PreparedWoS(), bridge=bridge, browser_lock=BrowserTaskLock())
    if edit == 'read_interleave':
        from allfold.application import run_commit
        original_load = run_commit.load_config
        edited = False
        def read_then_edit(config_path):
            nonlocal edited
            loaded = original_load(config_path)
            if not edited:
                edited = True
                current = load_user_state(config_path)
                compare_write_user_state(config_path, replace(current.state,
                    groups=(*current.state.groups, 'Unrelated group')), current.revision)
            return loaded
        # Schedule an actual independent DB edit between the two admission reads.
        monkeypatch.setattr(run_commit, 'load_config', read_then_edit)
        with pytest.raises(ContentChangedError, match='User state changed'):
            capture_run_workspace(path)
    with capture_run_workspace(path) as snapshot:
        if edit == 'read_interleave':
            assert snapshot.config.user_state_revision == load_user_state(path).revision.digest
        if edit in {'journal_display', 'access'}:
            saved = load_user_state(path)
            update = replace(saved.state, journals=tuple(j.model_copy(update={'name': 'Display alias'}) for j in saved.state.journals)) if edit == 'journal_display' else replace(saved.state,
                access_services=tuple(s.model_copy(update={'access_url': 'https://changed.example/'}) if s.id == wos.id else s
                    for s in saved.state.access_services))
            compare_write_user_state(path, update, saved.revision)
        elif edit != 'read_interleave':
            path.write_text(path.read_text().replace('keyword_expression: causal', 'keyword_expression: inference')
                if edit == 'keyword' else path.read_text() + '\n# changed before parent native stage\n')
        assert stage.execute_stage(snapshot, cancel_event=threading.Event(), workflow_id='parent-run').status == 'empty'
        assert bridge.calls[0][1]['service_scope'] == snapshot.wos_access.scope
        assert [action for action, _ in bridge.calls] == ['wos_query', 'release_workflow_pages']


@pytest.mark.parametrize('cleanup', [{'released': False}, {'ok': False}])
def test_wos_maintenance_requires_a_confirmed_page_loan_terminal(tmp_path, cleanup):
    from allfold.application.run_commit import capture_run_workspace
    from allfold.application.workspace_tasks import WorkspaceTaskHost

    class Bridge(OfflineBridge):
        connected = True

        def execute(self, action, data, progress=None):
            result = Future()
            result.set_result({'page_id': 71, 'total': 0, 'batch_limit': 0}
                              if action == 'wos_query' else cleanup)
            return result

    path = wos_run_config(tmp_path)
    bridge, lock = Bridge(), BrowserTaskLock()
    host = WorkspaceTaskHost(path, bridge=bridge, browser_lock=lock)
    stage = WoSDiscoveryStage(PreparedWoS(), bridge=bridge, browser_lock=lock, workspace_tasks=host)
    inputs = host.capture_inputs()
    with capture_run_workspace(path, inputs=inputs) as snapshot:
        result = stage.execute_stage(snapshot, cancel_event=threading.Event(), workflow_id='parent-run')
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


@pytest.mark.parametrize('include_match', [False, True])
def test_unattributed_export_limits_coverage_and_preserves_matched_papers(tmp_path, include_match):
    from library_helpers import read_papers

    path = wos_run_config(tmp_path)
    rows = [record(doi='10.5555/unresolved', ut='WOS:2', SN=[], SO='Biometrics')]
    if include_match:
        rows.append(record(doi='10.5555/eligible', ut='WOS:1'))
    run = run_exported_records(path, rows)
    assert run.facts.details['discovery_status'] == ('partial' if include_match else 'failed')
    assert run.facts.statistics['unmatched_journal_records'] == 1
    assert any('journal' in issue.message for issue in run.facts.issues)
    papers = read_papers(tmp_path / 'workspace')
    assert len(papers) == int(include_match)
    if include_match:
        assert ('doi', '10.5555/eligible') in {(i.namespace, i.value) for i in papers[0].identities}
