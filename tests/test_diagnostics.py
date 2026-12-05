"""Public store tests use only disposable configuration/log roots."""
import io
import json
from uuid import UUID
import zipfile

from allfold.diagnostics import DiagnosticStore


def bundle(store, task_id=None):
    with zipfile.ZipFile(io.BytesIO(store.export(task_id))) as archive:
        return {name: archive.read(name).decode() for name in archive.namelist()}


def test_pdf_source_observations_export_without_worker_file_io_or_private_data(tmp_path, monkeypatch):
    store=DiagnosticStore(tmp_path/'config.yaml',root=tmp_path/'logs')
    monkeypatch.setattr(store,'event',lambda *_args,**_kwargs: (_ for _ in ()).throw(AssertionError('No worker diagnostic file I/O')))
    identity = dict(paper_id='11111111-1111-4111-8111-111111111111', attempt=1,
                    repository_id='22222222-2222-4222-8222-222222222222', task_id='original')
    assert store.record_pdf_source(dict(identity,
        pdf_stage='P3',pdf_rule='GENERIC',pdf_reason='access-blocked',pdf_attempt=1,
        source_origin='https://publisher.example.org/',url='https://publisher.example.org/body?Signature=PRIVATE',
        cookie='PRIVATE',html='<html>PRIVATE</html>'))
    exported=bundle(store)
    assert 'pdf_source_result' in exported['events.jsonl'] and 'access-blocked' in exported['events.jsonl']
    assert 'PRIVATE' not in ''.join(exported.values())
    service_id='svc_'+'1'*32
    assert store.record_pdf_source(dict(identity,
        pdf_stage='P4',pdf_rule='R060',pdf_reason='service-unprepared',pdf_attempt=1,service_id=service_id,
        cookie='PRIVATE',url='https://publisher.example.org/body?Signature=PRIVATE'))
    for attempt in range(2, 259):
        assert store.record_pdf_source(dict(identity, pdf_stage='P5', pdf_rule='OPENALEX',
            pdf_reason='not-found', pdf_attempt=attempt))
    for paper in range(1, 66):
        assert store.record_pdf_source(dict(identity, paper_id=str(UUID(int=paper)), task_id=f'other_{paper}',
            pdf_stage='P5', pdf_rule='OPENALEX', pdf_reason='not-found', pdf_attempt=1))
    scoped=bundle(store)['events.jsonl']
    assert 'access-blocked' in scoped and 'service-unprepared' in scoped and service_id in scoped and 'PRIVATE' not in scoped
    assert 'pdf_source_result' not in bundle(DiagnosticStore(tmp_path/'config.yaml',root=tmp_path/'logs'))['events.jsonl']


def test_history_survives_restart_and_never_promotes_an_unfinished_prepare(tmp_path):
    config = tmp_path / 'monitor.yaml'
    config.write_text('name: Synthetic\n')
    root = tmp_path / 'logs'
    store = DiagnosticStore(config, root=root, runtime_id='runtime_first')
    store.begin('covers', 'run_1', provider='crossref')
    store.finish('run_1', 'partial', statistics={'retrieved': 12, 'created': 3})
    store.finish('run_1', 'completed')  # A terminal result is immutable.
    store.begin('prepare', 'save_1', workflow_id='login_1')
    restarted = DiagnosticStore(config, root=root, runtime_id='runtime_second')
    records = {record['task_id']: record for record in restarted.history()['records']}
    assert records['run_1']['outcome'] == 'partial'
    assert records['run_1']['statistics'] == {'retrieved': 12, 'created': 3}
    assert records['save_1']['outcome'] == 'interrupted'
    assert records['save_1']['details']['reason'] == 'runtime_interrupted'
    exported = bundle(restarted, 'save_1')
    assert set(exported) == {'manifest.json', 'summary.json', 'events.jsonl', 'README.md'}
    assert json.loads(exported['summary.json'])['records'][0]['outcome'] == 'interrupted'


def test_retired_run_in_mixed_history_stays_on_disk_only(tmp_path):
    config, root = tmp_path / 'config.yaml', tmp_path / 'logs'
    previous = DiagnosticStore(config, root=root, runtime_id='previous')
    assert previous.begin('login', 'unfinished_login')
    path = root / 'scopes' / previous.scope_id / 'python' / 'history.json'
    saved = json.loads(path.read_text())
    retired = dict(kind='run', task_id='old_run', private='opaque fixture history')
    saved['records'].append(retired)
    path.write_text(json.dumps(saved))

    current = DiagnosticStore(config, root=root, runtime_id='current')
    assert current.history()['records'][0]['outcome'] == 'interrupted'
    assert current.begin('covers', 'new_cover')
    assert retired in json.loads(path.read_text())['records']
    assert {record['task_id'] for record in current.history()['records']} == {'unfinished_login', 'new_cover'}
    assert 'opaque fixture history' not in ''.join(bundle(current).values())


def test_saved_preprint_history_remains_readable_and_exportable_after_restart(tmp_path):
    config, root = tmp_path / 'config.yaml', tmp_path / 'logs'
    previous = DiagnosticStore(config, root=root, runtime_id='previous')
    history = previous.root / 'scopes' / previous.scope_id / 'python' / 'history.json'
    saved = dict(scope_id=previous.scope_id, workspace_generation=0)
    # Persisted records from the retired producer, never a new execution entry.
    saved['records'] = [dict(kind='preprint', task_id=task_id, workflow_id=task_id,
        runtime_id='previous', started_at='2026-11-15T00:00:00Z', outcome=outcome,
        workspace_generation=0, statistics={}, details={'result_known': True}, private='PRIVATE')
        for task_id, outcome in [('saved_preprint', 'completed'), ('unfinished_preprint', 'running')]]
    history.write_text(json.dumps(saved))
    restarted = DiagnosticStore(config, root=root, runtime_id='current')
    assert not restarted.begin('preprint', 'new_preprint')
    records = {record['task_id']: record for record in restarted.history()['records']}
    assert records['saved_preprint']['kind'] == 'preprint'
    assert records['saved_preprint']['outcome'] == 'completed'
    assert records['unfinished_preprint']['outcome'] == 'interrupted'
    assert records['unfinished_preprint']['details']['reason'] == 'runtime_interrupted'
    for task_id in records:
        exported = bundle(restarted, task_id)
        assert json.loads(exported['summary.json'])['records'] == [records[task_id]]
        assert 'PRIVATE' not in ''.join(exported.values())


def test_export_revalidates_native_records_and_preserves_exact_associations(tmp_path):
    store = DiagnosticStore(tmp_path / 'config.yaml', root=tmp_path / 'logs', runtime_id='python_1')
    store.begin('prepare', 'paper_task', workflow_id='workflow_one')
    native = store.root / 'scopes' / store.scope_id / 'electron'
    native.mkdir(mode=0o700)
    shared = dict(time='2026-11-03T01:00:00Z', source='electron',
        runtime_id='native_1', scope_id=store.scope_id, level='error', event='task_finished',
        workflow_id='workflow_one', task_id='paper_task', page_id=17, source_page_id=9,
        parent_task_id='paper_parent', request_id='native_request',
        action='native_paper_body', stage='navigation', code='timeout', status=504,
        role='article', parent='confirmed', pdf='unverified')
    records = [dict(shared, cookie='SESSION=secret', authorization='Bearer private',
                    url='https://private.invalid/?token=secret', body='private document',
                    reason='PASSWORD=secret'),
               dict(shared, workflow_id='unrelated_workflow'),
               dict(shared, scope_id='a' * 64),
               dict(shared, event='Cookie=secret'),
               dict(shared, event=['invalid'])]
    (native / 'events.0.jsonl').write_text('\n'.join(json.dumps(x) for x in records) + '\n')
    exported = bundle(store, 'paper_task')
    assert 'secret' not in ''.join(exported.values())
    events = [json.loads(line) for line in exported['events.jsonl'].splitlines()]
    native_events = [event for event in events if event['source'] == 'electron']
    assert len(native_events) == 1
    assert native_events[0]['page_id'] == 17
    assert native_events[0]['source_page_id'] == 9
    assert native_events[0]['stage'] == 'navigation'
    assert native_events[0]['action'] == 'native_paper_body'
    assert native_events[0]['request_id'] == 'native_request'
    assert native_events[0]['parent_task_id'] == 'paper_parent'
    assert native_events[0]['role'] == 'article'
    assert 'parent' not in native_events[0] and 'pdf' not in native_events[0]
    assert json.loads(exported['manifest.json'])['integrity']['invalid_records'] == 2


def test_retired_native_events_are_revalidated_without_rewriting_retained_files(tmp_path):
    store = DiagnosticStore(tmp_path/'config.yaml', root=tmp_path/'logs')
    native = store.root/'scopes'/store.scope_id/'electron'
    native.mkdir(mode=0o700)
    records = [dict(time='2026-11-03T01:00:00Z', source='electron', runtime_id='old',
        scope_id=store.scope_id, level='info', event=name, parent_task_id='retained-parent')
        for name in ('translation_completed', 'parent_save_result', 'item_save_result',
                     'zotero_request_failed', 'attachment_bypass', 'attachment_failed',
                     'attachment_failure', 'attachment_http', 'attachment_inventory',
                     'attachment_request_failed', 'metadata_selected')]
    path = native/'events.0.jsonl'
    original = '\n'.join(map(json.dumps, records))+'\n'
    path.write_text(original)
    exported = bundle(store)
    assert json.loads(exported['manifest.json'])['integrity']['invalid_records'] == len(records)
    assert all(event['source'] == 'python' for event in map(json.loads, exported['events.jsonl'].splitlines()))
    assert path.read_text() == original


def test_logs_reset_is_one_use_configuration_and_file_identity_bound(tmp_path):
    import pytest
    from allfold.diagnostics import DiagnosticRefused
    config = tmp_path / 'config.yaml'
    config.write_text('name: Synthetic\n')
    store = DiagnosticStore(config, root=tmp_path / 'logs', runtime_id='runtime_one')
    store.begin('covers', 'run_one')
    plan = store.preview_reset()
    config.write_text('name: Changed\n')
    with pytest.raises(DiagnosticRefused):
        store.reset(plan)
    assert len(store.history()['records']) == 1
    plan = store.preview_reset()
    assert store.reset(plan)['success']
    assert store.history()['records'] == []
    with pytest.raises(DiagnosticRefused):
        store.reset(plan)
    store.begin('covers', 'after_reset')
    assert store.history()['records'][0]['task_id'] == 'after_reset'
    plan = store.preview_reset()
    history = store.root / 'scopes' / store.scope_id / 'python' / 'history.json'
    history.rename(history.with_name('preserved-original'))
    history.write_text('replacement private file')
    with pytest.raises(DiagnosticRefused):
        store.reset(plan)
    assert history.read_text() == 'replacement private file'


def test_logs_confirmation_survives_wait_and_remains_single_use(tmp_path, monkeypatch):
    import pytest
    from types import SimpleNamespace
    import allfold.diagnostics as diagnostics
    from allfold.diagnostics import DiagnosticRefused
    clock = [1.0]
    monkeypatch.setattr(diagnostics, 'time', SimpleNamespace(monotonic=lambda: clock[0]), raising=False)
    config = tmp_path / 'config.yaml'
    config.write_text('name: Synthetic\n')
    store = DiagnosticStore(config, root=tmp_path / 'logs')
    store.begin('covers', 'run_one')
    plan = store.preview_reset()
    clock[0] += 90 * 24 * 60 * 60
    store.validate_reset(plan)
    assert store.reset(plan)['success']
    assert store.history()['records'] == []
    with pytest.raises(DiagnosticRefused):
        store.reset(plan)


def test_bounded_history_rotation_and_native_failure_remain_visible_after_restart(tmp_path):
    store = DiagnosticStore(tmp_path / 'config.yaml', root=tmp_path / 'logs', runtime_id='first',
                            max_file_bytes=1024, max_files=5, max_history_bytes=2048)
    for index in range(20):
        task = f'run_{index}'
        store.begin('covers', task)
        store.finish(task, 'completed', details={'results': [
            {'paper_id': '12345678-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'outcome': 'confirmed',
             'pdf_outcome': 'unverified', 'reason': 'pdf_unverified',
             'diagnostic': {'stage': 'navigation', 'code': 'timeout'},
             'title': 'private research title'}]})
    store.native_status({'available': False, 'incomplete': True, 'write_failures': 2,
                         'cookie': 'secret'})
    current = store.history()
    retained = len(current['records'])
    assert 0 < retained < 20 and current['records'][0]['task_id'] == 'run_19'
    assert current['integrity']['native']['incomplete']
    assert current['records'][0]['details']['results'][0]['outcome'] == 'confirmed'
    assert 'pdf_outcome' not in current['records'][0]['details']['results'][0]
    restarted = DiagnosticStore(tmp_path / 'config.yaml', root=tmp_path / 'logs', runtime_id='second',
                                max_file_bytes=1024, max_files=5, max_history_bytes=2048)
    data = bundle(restarted)
    manifest = json.loads(data['manifest.json'])
    assert manifest['integrity']['rotated_files'] > 0
    assert manifest['integrity']['evicted_history'] == 20 - retained
    assert 'private research title' not in ''.join(data.values())
    files = list((store.root / 'scopes' / store.scope_id / 'python').glob('events*'))
    assert len(files) == 5
    assert all(path.stat().st_size <= 1024 for path in files)


def test_symlinks_and_replaced_roots_never_redirect_writes_or_deletion(tmp_path):
    import pytest
    from allfold.diagnostics import DiagnosticRefused
    outside = tmp_path / 'outside'
    outside.mkdir()
    store = DiagnosticStore(tmp_path / 'config.yaml', root=tmp_path / 'logs', runtime_id='runtime')
    current = store.root / 'scopes' / store.scope_id / 'python' / 'events.jsonl'
    original = current.read_bytes()
    private = outside / 'private.txt'
    private.write_bytes(original)
    current.unlink()
    current.symlink_to(private)
    assert not store.event('workflow_finished', {'task_id': 'safe', 'outcome': 'completed'})
    assert private.read_bytes() == original
    with pytest.raises((DiagnosticRefused, OSError)):
        store.preview_reset()
    assert store.history()['integrity']['write_failed']
    store.root.rename(tmp_path / 'original-logs')
    store.root.symlink_to(outside, target_is_directory=True)
    assert not store.event('app_started')
    assert private.read_bytes() == original


def test_disk_write_failure_keeps_business_outcome_and_safe_memory_warning(tmp_path, monkeypatch, capsys):
    import allfold.diagnostics as diagnostics
    store = DiagnosticStore(tmp_path / 'config.yaml', root=tmp_path / 'logs', runtime_id='runtime')
    store.begin('prepare', 'save')
    def full(*args, **kwargs):
        raise OSError('disk full with PRIVATE_TOKEN')
    monkeypatch.setattr(diagnostics.os, 'replace', full)
    assert not store.finish('save', 'confirmed', details={'pdf_outcome': 'unverified'})
    history = store.history()
    assert history['records'][0]['outcome'] == 'confirmed'
    assert history['integrity']['write_failed']
    assert 'PRIVATE_TOKEN' not in capsys.readouterr().err
    assert json.loads(bundle(store)['manifest.json'])['integrity']['write_failed']


def test_replaced_regular_log_file_is_not_overwritten_by_stale_writer(tmp_path):
    store = DiagnosticStore(tmp_path / 'config.yaml', root=tmp_path / 'logs', runtime_id='runtime')
    current = store.root / 'scopes' / store.scope_id / 'python' / 'events.jsonl'
    current.rename(current.with_name('saved-events'))
    current.write_text('replacement private file')
    assert not store.event('app_started')
    assert current.read_text() == 'replacement private file'


def test_concurrent_recording_and_reset_keep_other_configuration_and_exported_files(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    root = tmp_path / 'logs'
    first = DiagnosticStore(tmp_path / 'one.yaml', root=root, runtime_id='one')
    second = DiagnosticStore(tmp_path / 'two.yaml', root=root, runtime_id='two')
    second.begin('prepare', 'other_save')
    second.finish('other_save', 'uncertain')
    def work(index):
        first.begin('covers', f'run_{index}')
        first.finish(f'run_{index}', 'completed')
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(work, range(30)))
    assert len(first.history()['records']) == 30
    exported = tmp_path / 'downloaded.zip'
    exported.write_bytes(first.export())
    assert first.reset(first.preview_reset())['success']
    assert len(second.history()['records']) == 1
    assert json.loads(bundle(second)['summary.json'])['records'][0]['outcome'] == 'uncertain'
    assert zipfile.is_zipfile(exported)


def test_effective_level_filters_optional_details_but_keeps_business_results(tmp_path, monkeypatch):
    monkeypatch.setenv('ALLFOLD_LOG_LEVEL', 'error')
    store = DiagnosticStore(tmp_path / 'config.yaml', root=tmp_path / 'logs', runtime_id='one', level='debug')
    assert store.level == 'error'
    store.set_level('debug')
    store.event('translator_http', {'status': 200}, level='info')
    store.begin('covers', 'run_one')
    store.finish('run_one', 'completed')
    data = bundle(store)
    events = [json.loads(line) for line in data['events.jsonl'].splitlines()]
    assert 'translator_http' not in {event['event'] for event in events}
    assert 'workflow_finished' in {event['event'] for event in events}
    assert store.history()['records'][0]['outcome'] == 'completed'


def test_export_keeps_all_retained_dates_and_explicit_workflow_selection(tmp_path, monkeypatch):
    import allfold.diagnostics as diagnostics

    clock = ['2020-01-01T00:00:00.000Z']
    monkeypatch.setattr(diagnostics, '_now', lambda: clock[0])
    config, root = tmp_path / 'config.yaml', tmp_path / 'logs'
    store = DiagnosticStore(config, root=root, runtime_id='old_runtime')
    store.begin('covers', 'old_task')
    store.finish('old_task', 'completed')
    clock[0] = '2026-10-27T09:59:59.999Z'
    store.begin('covers', 'before_boundary')
    store.finish('before_boundary', 'completed')
    clock[0] = '2026-10-27T10:00:00.000Z'
    store.begin('covers', 'at_boundary')
    store.finish('at_boundary', 'completed')
    clock[0] = '2026-11-03T09:00:00.000Z'
    restarted = DiagnosticStore(config, root=root, runtime_id='current_runtime')
    restarted.begin('covers', 'recent_task')
    restarted.finish('recent_task', 'partial')
    clock[0] = '2026-11-03T10:00:00.001Z'
    restarted.begin('covers', 'future_task')
    restarted.finish('future_task', 'completed')
    export_times = []
    def export_time():
        export_times.append(True)
        return '2026-11-03T10:00:00.000Z'
    monkeypatch.setattr(diagnostics, '_now', export_time)

    recent = bundle(restarted)
    assert len(export_times) == 1
    manifest = json.loads(recent['manifest.json'])
    assert manifest['exported_at'] == '2026-11-03T10:00:00.000Z'
    assert manifest['time_range'] == {'from': '2020-01-01T00:00:00.000Z', 'to': '2026-11-03T10:00:00.001Z'}
    expected = {'old_task', 'before_boundary', 'at_boundary', 'recent_task', 'future_task'}
    records = json.loads(recent['summary.json'])['records']
    assert {record['task_id'] for record in records} == expected
    events = [json.loads(line) for line in recent['events.jsonl'].splitlines()]
    assert {event['task_id'] for event in events if 'task_id' in event} == expected
    assert manifest['retained_runtime_ids'] == ['current_runtime', 'old_runtime']

    explicit = bundle(restarted, 'old_task')
    assert {record['task_id'] for record in json.loads(explicit['summary.json'])['records']} == {'old_task'}
    assert any(event['runtime_id'] == 'old_runtime' for event in
               (json.loads(line) for line in explicit['events.jsonl'].splitlines()))
    assert json.loads(explicit['manifest.json'])['collection'] == 'workflow'


def test_diagnostics_reopen_keeps_login_and_drops_retired_monitor_observations(tmp_path):
    config, root = tmp_path / 'config.yaml', tmp_path / 'logs'
    store = DiagnosticStore(config, root=root, runtime_id='previous')
    assert store.begin('prepare', 'retained_service')
    assert store.finish('retained_service', 'opened')
    history_path = root / 'scopes' / store.scope_id / 'python' / 'history.json'
    payload = json.loads(history_path.read_text())
    old = {**payload['records'][0], 'kind': 'run', 'task_id': 'retired-search',
           'details': {'run_sources': [{'provider': 'PRIVATE_LEGACY_INPUT'}]}}
    payload['records'].append(old)
    history_path.write_text(json.dumps(payload))

    reopened = DiagnosticStore(config, root=root, runtime_id='current')
    record, = reopened.history()['records']
    assert record['task_id'] == 'retained_service' and record['outcome'] == 'opened'
    assert not reopened.begin('run', 'new-monitor-run')
    exported = bundle(reopened)
    assert 'retired-search' not in exported['summary.json']
    assert 'PRIVATE_LEGACY_INPUT' not in ''.join(exported.values())


def test_history_reopens_more_than_200_records_and_keeps_per_service_results(tmp_path):
    config, root = tmp_path / 'config.yaml', tmp_path / 'logs'
    store = DiagnosticStore(config, root=root, runtime_id='current')
    for index in range(205):
        assert store.begin('covers', f'cover_{index}')
    assert store.begin('login', 'login')
    results = [dict(outcome='opened', service_id=f'svc_{index:032x}') for index in range(105)]
    assert store.finish('login', 'completed', details={'results': results})
    reopened = DiagnosticStore(config, root=root, runtime_id='current')
    records = reopened.history()['records']
    assert records[0]['details']['results'] == results
    assert len(records) == 206 and records[-1]['task_id'] == 'cover_0'


def test_recent_export_keeps_more_than_the_former_aggregate_byte_limit(tmp_path):
    size = 2 * 1024 * 1024
    store = DiagnosticStore(tmp_path / 'config.yaml', root=tmp_path / 'logs', max_file_bytes=size, max_files=5)
    native = store.root / 'scopes' / store.scope_id / 'electron'
    native.mkdir(mode=0o700)
    for file in range(5):
        record = dict(time='2020-01-01T00:00:00.000Z', source='electron', runtime_id=f'fixture_{file}',
                      level='info', event='app_started', scope_id=store.scope_id)
        line = json.dumps(record, separators=(',', ':')) + '\n'
        count = ((size - len(line)) // len(line)) if file == 0 else (800 * 1024 // len(line))
        (native / f'events.{file}.jsonl').write_text(line * count)
    exported = bundle(store)['events.jsonl']
    assert len(exported.encode()) > 4 * 1024 * 1024
    assert 'fixture_4' in exported
