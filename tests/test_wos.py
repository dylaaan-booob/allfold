"""WoS export, source authority and workflow page ownership with isolated fixtures."""
import os
import threading
from concurrent.futures import Future
from dataclasses import replace
from pathlib import Path

import pytest

from allfold.application.browser_runtime import BrowserTaskLock
from allfold.application.coordinators.login import ServicePreparation
from allfold.application.wos_discovery import WoSBrowserQuery
from allfold.application.workspace_tasks import WorkspaceTaskHost
from allfold.config import AccessService
from allfold.persistence.user_state import load_user_state, compare_write_user_state
from allfold.providers.wos import read_export
from electron_test_helpers import OfflineBridge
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


def wos_config(tmp_path):
    path, _, _, _ = current_library(tmp_path)
    path.write_text(path.read_text() + '\ninstitution:\n  name: Test University\n')
    state = load_user_state(path)
    wos = AccessService.create('Web of Science', 'https://www.webofscience.com/')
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
