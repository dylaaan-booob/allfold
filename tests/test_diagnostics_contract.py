"""Actual Node producer → Python export, using disposable evidence only."""
from __future__ import annotations

import io
import json
from pathlib import Path
import subprocess
import zipfile

import pytest

from allfold.browser_diagnostics import normalize_browser_diagnostic
from allfold.diagnostics import DiagnosticStore


def test_shared_task_event_preserves_bounded_attempt_identity_in_export(tmp_path):
    from uuid import uuid4
    store = DiagnosticStore(tmp_path / 'synthetic.yaml', root=tmp_path / 'logs')
    repository_id, paper_id = str(uuid4()), str(uuid4())
    assert store.event('task_started', dict(action='stream_paper_body', stage='attachment',
        request_id='native_1', workflow_id='body_1', task_id='attempt_1', repository_id=repository_id,
        paper_id=paper_id, attempt=3, html='PRIVATE_BODY'))
    with zipfile.ZipFile(io.BytesIO(store.export())) as archive:
        events = [json.loads(line) for line in archive.read('events.jsonl').splitlines()]
    event = next(item for item in events if item.get('task_id') == 'attempt_1')
    assert event['action'] == 'stream_paper_body' and event['stage'] == 'attachment'
    assert event['repository_id'] == repository_id
    assert event['paper_id'] == paper_id and event['attempt'] == 3
    assert 'PRIVATE_BODY' not in json.dumps(events)


def test_non_ascii_csrf_is_rejected_without_running_export_or_reset(tmp_path):
    from electron_test_helpers import OfflineBridge
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app

    config = tmp_path / 'synthetic.yaml'
    config.write_text('name: Synthetic\n')
    application = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    with TestClient(application, base_url='http://127.0.0.1') as client:
        exported = client.post('/api/diagnostics/export', json={'csrf_token': '无效'})
        reset = client.post('/settings/logs-reset', data={'csrf_token': '无效'})
    assert exported.status_code == reset.status_code == 403


def test_non_ascii_logs_reset_confirmation_preserves_both_stores(tmp_path):
    scope = "logs"
    from electron_test_helpers import OfflineBridge
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app

    config = tmp_path / 'synthetic.yaml'
    config.write_text('name: Synthetic\noutput_dir: workspace\nlog_level: INFO\n')
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    paper = workspace / 'synthetic.md'
    paper.write_text('protected synthetic Paper')
    application = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    application.state.diagnostics.begin('covers', 'protected_task', provider='crossref')
    application.state.diagnostics.finish('protected_task', 'completed')
    with TestClient(application, base_url='http://127.0.0.1') as client:
        preview = client.get('/api/ui/settings/reset-preview', params={'scope': scope}).json()
        assert preview['reset_token'], preview['reset_error']
        response = client.post(f'/settings/{scope}-reset', data={
            'csrf_token': application.state.csrf_token, 'reset_token': '无效',
        })
    assert response.status_code == 409
    assert paper.read_text() == 'protected synthetic Paper'
    assert application.state.diagnostics.history()['records'][0]['task_id'] == 'protected_task'


@pytest.mark.parametrize('override', [None, 'ERROR'])
def test_settings_reports_active_level_and_saved_changes_take_effect_after_restart(tmp_path, monkeypatch, override):
    from electron_test_helpers import OfflineBridge
    from fastapi.testclient import TestClient
    from safety_config_helpers import current_library
    from settings_api_helpers import form
    from allfold.web.app import create_app

    monkeypatch.delenv('ALLFOLD_LOG_LEVEL', raising=False)
    if override:
        monkeypatch.setenv('ALLFOLD_LOG_LEVEL', override)
    config, *_ = current_library(tmp_path)
    application = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    with TestClient(application, base_url='http://127.0.0.1') as client:
        state = client.get('/api/ui/settings').json()
        assert state['logging']['effective_level'] == ('error' if override else 'info')
        submitted = form(state)
        submitted['log_level'] = 'WARNING'
        saved = client.post('/settings/save', data=submitted).json()
        assert saved['saved']
        assert saved['values']['log_level'] == 'WARNING'
        assert saved['logging'] == {'effective_level': 'error' if override else 'info',
                                    'environment_override': bool(override), 'restart_required': True}
    restarted = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'logs')
    assert restarted.state.diagnostics.level == ('error' if override else 'warn')


def test_native_evidence_survives_restart_and_export_filters_exact_scope_and_workflow(tmp_path):
    config = tmp_path / 'synthetic.yaml'
    config.write_text('name: Synthetic\n')
    root = tmp_path / 'logs'
    store = DiagnosticStore(config, root=root, runtime_id='runtime_original')
    store.begin('prepare', 'batch_1', workflow_id='workflow_1')
    store.finish('batch_1', 'failed', statistics={'failed': 1})
    script = r'''
const {createLogger}=require(process.argv[1]);
const root=process.argv[2],scopeId=process.argv[3];
const logger=createLogger({root,scopeId,runtimeId:'runtime_original',level:'error',stderr(){}});
logger.log('info','task_finished',{workflow_id:'workflow_1',task_id:'batch_1',
  request_id:'native_1',action:'prepare_service',page_id:7,source_page_id:3,
  service_id:'svc_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',stage:'navigation',step:'page_load',
  code:'load_failed',net_error:'ERR_CONNECTION_RESET',status:503,outcome:'failed',parent:'uncertain',pdf:'unverified',
  host:'private.invalid',body:'PRIVATE_SENTINEL',url:'https://private.invalid/?token=PRIVATE_SENTINEL'});
logger.log('warn','task_finished',{workflow_id:'workflow_1',task_id:'batch_1',
  request_id:'imperva_request',action:'prepare_service',stage:'navigation',
  code:'site_restricted',status:200,imperva_edet:15,imperva_incident_id:'123-456'});
logger.log('info','task_finished',{workflow_id:'workflow_1',task_id:'batch_1',
  request_id:'body_request',action:'stream_paper_body',outcome:'stream_complete',
  stream_partition_cookie_count:1,stream_request_ms:3,stream_response_ms:20,stream_first_byte_ms:23,stream_closed_ms:100,
  workspace_root:'/PRIVATE_SENTINEL',output:{file:[1,2]},url:'https://private.invalid/?token=PRIVATE_SENTINEL'});
logger.log('info','task_finished',{workflow_id:'workflow_1',task_id:'batch_1',
  request_id:'local_body_request',action:'local_paper_body',outcome:'locate_requested',
  path:'/PRIVATE_SENTINEL/body.pdf',body_generation:2});
logger.log('error','task_finished',{workflow_id:'workflow_2',task_id:'batch_2',
  request_id:'unrelated_request',action:'prepare_service',outcome:'opened'});
const other=createLogger({root,scopeId:'b'.repeat(64),runtimeId:'other_runtime',stderr(){}});
other.log('error','task_finished',{workflow_id:'workflow_1',task_id:'batch_1',
  request_id:'other_scope_request',action:'prepare_service',outcome:'opened'});
'''
    module = Path(__file__).resolve().parents[1] / 'electron/src/shared/logging.cjs'
    subprocess.run(['node', '-e', script, str(module), str(root), store.scope_id], check=True)
    reopened = DiagnosticStore(config, root=root, runtime_id='runtime_restarted')
    with zipfile.ZipFile(io.BytesIO(reopened.export('batch_1'))) as bundle:
        assert {'manifest.json', 'summary.json', 'events.jsonl', 'README.md'} <= set(bundle.namelist())
        events = [json.loads(line) for line in bundle.read('events.jsonl').splitlines()]
        assert events == sorted(events, key=lambda event: event['time'])
        native = next(event for event in events if event.get('request_id') == 'native_1')
        assert {key: native[key] for key in ('page_id', 'source_page_id', 'stage', 'step',
                'code', 'net_error', 'status', 'outcome')} == {
            'page_id': 7, 'source_page_id': 3, 'stage': 'navigation', 'step': 'page_load',
            'code': 'load_failed', 'net_error': 'ERR_CONNECTION_RESET', 'status': 503,
            'outcome': 'failed',
        }
        assert 'parent' not in native and 'pdf' not in native
        assert native['service_id'] == 'svc_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        assert native['workflow_id'] == 'workflow_1'
        assert native['task_id'] == 'batch_1'
        streamed = next(event for event in events if event.get('request_id') == 'body_request')
        assert streamed['action'] == 'stream_paper_body' and streamed['outcome'] == 'stream_complete'
        assert streamed['stream_partition_cookie_count'] == 1
        assert [streamed[key] for key in ('stream_request_ms', 'stream_response_ms',
            'stream_first_byte_ms', 'stream_closed_ms')] == [3, 20, 23, 100]
        local = next(event for event in events if event.get('request_id') == 'local_body_request')
        assert local['action'] == 'local_paper_body' and local['outcome'] == 'locate_requested'
        blocked = next(event for event in events if event.get('request_id') == 'imperva_request')
        assert normalize_browser_diagnostic(blocked) == {
            'stage': 'navigation', 'code': 'site_restricted', 'status': 200,
            'imperva_edet': 15, 'imperva_incident_id': '123-456',
        }
        assert blocked['time'].endswith('Z')
        encoded = b'\n'.join(bundle.read(name) for name in bundle.namelist())
        for excluded in (b'unrelated_request', b'other_scope_request', b'PRIVATE_SENTINEL', b'private.invalid'):
            assert excluded not in encoded


def test_recovery_events_and_summary_survive_cross_runtime_export(tmp_path):
    from allfold.recovery_diagnostics import normalize_recovery

    config = tmp_path / 'fixture.yaml'
    config.write_text('name: Fixture\n')
    root = tmp_path / 'logs'
    store = DiagnosticStore(config, root=root, runtime_id='fixture')
    store.begin('login', 'workflow')
    module = Path(__file__).resolve().parents[1] / 'electron/src/shared'
    script = r'''
const {initializeLogging,log,withLogContext}=require(process.argv[1]+'/logging.cjs');
const {invocationRecovery}=require(process.argv[1]+'/recovery-summary.cjs');
initializeLogging({root:process.argv[2],scopeId:process.argv[3],runtimeId:'fixture',level:'error',stderr(){}});
const recovery=invocationRecovery();
withLogContext({workflow_id:'workflow',task_id:'prepare',request_id:'native',action:'prepare_service'},()=>{
  log('info','page_load_recovery',{page_id:7,attempt:1,generation:1});
  const details={recovery_action:'resource_reentry',stage:'preparation',attempt:7,attempt_limit:12};
  recovery.record('recovery_scheduled',{...details,code:'load_failed',net_code:-100,
    net_error:'ERR_CONNECTION_CLOSED',source_page_id:7,failure_kind:'transport',dispatch_outcome:'confirmed',
    wait_ms:300,remaining_ms:4000,url:'https://PRIVATE_SENTINEL'});
  recovery.record('recovery_succeeded',{...details,source_page_id:7,page_id:9});
  log('info','recovery_scheduled',{...details,recovery_action:'PRIVATE_SENTINEL'});
});
process.stdout.write(JSON.stringify(recovery.summary()));
'''
    native = subprocess.check_output(['node', '-e', script, str(module), str(root), store.scope_id])
    recovery = normalize_recovery(json.loads(native))
    assert recovery == [{
        'recovery_action': 'resource_reentry', 'count': 1, 'outcome': 'recovered',
        'first': {'stage': 'preparation', 'code': 'load_failed', 'net_code': -100,
                  'net_error': 'ERR_CONNECTION_CLOSED', 'source_page_id': 7,
                  'failure_kind': 'transport', 'dispatch_outcome': 'confirmed',
                  'attempt': 7, 'attempt_limit': 12, 'wait_ms': 300, 'remaining_ms': 4000},
        'last': {'stage': 'preparation', 'attempt': 7, 'attempt_limit': 12, 'source_page_id': 7, 'page_id': 9},
    }]
    assert store.finish('workflow', 'opened', details={'results': [{
        'service_id': 'svc_' + 'a' * 32, 'outcome': 'opened', 'recovery': recovery,
    }]})
    assert not store.finish('workflow', 'failed')
    reopened = DiagnosticStore(config, root=root, runtime_id='reopened')
    assert reopened.history()['records'][0]['details']['results'][0]['recovery'] == recovery
    with zipfile.ZipFile(io.BytesIO(reopened.export('workflow'))) as bundle:
        events = [json.loads(line) for line in bundle.read('events.jsonl').splitlines()]
        native_events = [event for event in events if event.get('request_id') == 'native']
        assert [event['event'] for event in native_events] == [
            'page_load_recovery', 'recovery_scheduled', 'recovery_succeeded',
        ]
        assert native_events[1]['wait_ms'] == 300 and native_events[1]['attempt_limit'] == 12
        assert native_events[2]['page_id'] == 9
        assert json.loads(bundle.read('manifest.json'))['integrity']['invalid_records'] == 0
        assert b'PRIVATE_SENTINEL' not in bundle.read('events.jsonl')

    from allfold.diagnostics import validate_event
    assert validate_event({**native_events[1], 'recovery_action': {'url': 'https://PRIVATE_SENTINEL'}}) is None
    assert validate_event({**native_events[1], 'event': 'recovery_exhausted'}) is None
    assert 'wait_ms' not in validate_event({**native_events[1], 'wait_ms': True, 'body': 'PRIVATE_SENTINEL'})


def test_main_ui_errors_have_recent_evidence_without_task_associations(tmp_path):
    from allfold.diagnostics import validate_event

    root = tmp_path / 'logs'
    store = DiagnosticStore(tmp_path / 'fixture.yaml', root=root, runtime_id='ui_fixture')
    store.begin('login', 'login_task', workflow_id='login_workflow')
    script = r"""
const {initializeLogging,withLogContext}=require('./electron/src/shared/logging.cjs');
const {fixture,ErrorEvent,origin}=require('./electron/tests/ui-diagnostics.fixture.cjs');
initializeLogging({root:process.argv[1],scopeId:process.argv[2],runtimeId:'ui_fixture'});
const {renderer}=fixture();
const page=renderer({workspaceNavigation:{current:()=>'library'},
  allfoldAppearance:{current:{palette:'custom',resolvedMode:'dark',reducedMotion:true}}});
withLogContext({workflow_id:'login_workflow',task_id:'login_task',request_id:'native_request'},()=>{
  const error=new TypeError('PRIVATE_SENTINEL title, token and configuration path');
  error.stack='PRIVATE_SENTINEL\n    at fail ('+origin+'/static/ui/workspace.js:19:8)';
  page.emit('error',new ErrorEvent({error}));
  page.emit('unhandledrejection',{reason:{message:'PRIVATE_SENTINEL',url:'https://private.test'}});
  page.window.allfoldUIDiagnostics.introFailure(error);
});
"""
    completed = subprocess.run(['node', '-e', script, str(root), store.scope_id], check=True,
        cwd=Path(__file__).resolve().parents[1], capture_output=True)
    assert b'PRIVATE_SENTINEL' not in completed.stderr and b'private.test' not in completed.stderr
    assert store.finish('login_task', 'opened')

    with zipfile.ZipFile(io.BytesIO(store.export())) as recent:
        events = [json.loads(line) for line in recent.read('events.jsonl').splitlines()]
        faults = [e for e in events if e['event'] == 'ui_exception']
        assert len(faults) == 3
        assert {e['ui_category'] for e in faults} == {'runtime', 'unhandled_rejection', 'intro_failure'}
        runtime = next(e for e in faults if e['ui_category'] == 'runtime')
        assert runtime == dict(time=runtime['time'], level='error', source='electron',
            event='ui_exception', code='ui_exception', runtime_id='ui_fixture', scope_id=store.scope_id,
            ui_category='runtime', ui_error_type='TypeError', ui_script='workspace.js', ui_line=19, ui_column=8,
            ui_view='library', ui_layout='array', ui_palette='custom', ui_mode='dark', ui_reduced_motion=True,
            ui_viewport_width=1280, ui_viewport_height=720)
        assert all(not {'workflow_id', 'task_id', 'request_id'} & e.keys() for e in faults)
        assert json.loads(recent.read('summary.json'))['key_errors'] == [{'code': 'ui_exception'}] * 3
        assert json.loads(recent.read('manifest.json'))['integrity']['invalid_records'] == 0
        for forged in [dict(ui_script='/private/workspace.js'), dict(workflow_id='login_workflow'),
                       dict(source='python'), dict(level='info'), dict(code='failed'), dict(ui_line=True),
                       dict(ui_viewport_width=99999), dict(ui_palette='private palette'), dict(ui_mode='x' * 200)]:
            assert validate_event({**runtime, **forged}) is None
        assert all(b'PRIVATE_SENTINEL' not in recent.read(name) and b'private.test' not in recent.read(name)
                   for name in recent.namelist())
    with zipfile.ZipFile(io.BytesIO(store.export('login_task'))) as task:
        assert b'ui_exception' not in task.read('events.jsonl')
        assert json.loads(task.read('summary.json'))['key_errors'] == []
    assert [r['task_id'] for r in store.history()['records']] == ['login_task']


def test_recent_export_preserves_historical_room_ui_event(tmp_path, monkeypatch):
    monkeypatch.setattr('allfold.diagnostics._now', lambda: '2026-12-01T00:00:00.000Z')
    store = DiagnosticStore(tmp_path / 'fixture.yaml', root=tmp_path / 'logs')
    event = dict(time='2026-11-30T12:00:00.000Z', source='electron',
        runtime_id='previous_startup', scope_id=store.scope_id, level='error', event='ui_exception',
        code='ui_exception', ui_category='runtime', ui_error_type='TypeError',
        ui_view='library', ui_layout='room', ui_script='library-room.js', ui_line=32)
    native = store.root / 'scopes' / store.scope_id / 'electron'
    native.mkdir(parents=True, exist_ok=True)
    historical = dict(event, schema_version=1, private_extension='PRIVATE_RETIRED_PAYLOAD')
    misattributed = dict(historical, workflow_id='forged_workflow')
    invalid = dict(historical, ui_script='/private/workspace.js')
    (native / 'events.0.jsonl').write_text(
        ''.join(json.dumps(record) + '\n' for record in (historical, misattributed, invalid)))
    with zipfile.ZipFile(io.BytesIO(store.export())) as recent:
        events = [json.loads(line) for line in recent.read('events.jsonl').splitlines()]
        assert [value for value in events if value['event'] == 'ui_exception'] == [event]
        assert json.loads(recent.read('manifest.json'))['integrity']['invalid_records'] == 2
        assert all(b'PRIVATE_RETIRED_PAYLOAD' not in recent.read(name) for name in recent.namelist())


def test_crowded_recent_summary_retains_all_errors_and_the_ui_fault(tmp_path):
    store = DiagnosticStore(tmp_path / 'fixture.yaml', root=tmp_path / 'logs')
    store.begin('login', 'login_task')
    script = r"""
const {createLogger}=require('./electron/src/shared/logging.cjs');
const logger=createLogger({root:process.argv[1],scopeId:process.argv[2],runtimeId:'summary_fixture',stderr(){}});
for(let status=400;status<500;status++)logger.log('error','task_finished',{
  task_id:'login_task',request_id:'request_'+status,action:'prepare_service',code:'http_error',status,
});
logger.logUIException({ui_category:'runtime',ui_error_type:'TypeError'});
"""
    subprocess.run(['node', '-e', script, str(tmp_path / 'logs'), store.scope_id],
                   cwd=Path(__file__).resolve().parents[1], check=True)
    store.finish('login_task', 'opened')
    with zipfile.ZipFile(io.BytesIO(store.export())) as recent:
        events = [json.loads(line) for line in recent.read('events.jsonl').splitlines()]
        assert sum(e['level'] == 'error' for e in events) == 101
        errors = json.loads(recent.read('summary.json'))['key_errors']
        assert len(errors) == 101
        assert [e['status'] for e in errors[:-1]] == list(range(400, 500))
        assert errors[-1] == {'code': 'ui_exception'}
    with zipfile.ZipFile(io.BytesIO(store.export('login_task'))) as task:
        errors = json.loads(task.read('summary.json'))['key_errors']
        assert [e['status'] for e in errors] == list(range(400, 500))
