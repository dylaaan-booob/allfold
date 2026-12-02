"""A8 destruction tests use disposable, synthetic Workspaces only."""
from __future__ import annotations
from electron_test_helpers import OfflineBridge

import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from uuid import UUID

import pytest
import yaml
from fastapi.testclient import TestClient

import allfold.application.workspace_reset as reset
from allfold.application import workspace_paths
from allfold.application.run_commit import capture_run_workspace
from allfold.application.workspace_reset import ResetRefused, execute_reset, preview_reset
from allfold.config import load_config
from allfold.models import ExternalIds
from allfold.persistence.paper_repository import PaperRepository
from allfold.persistence.paper_models import PaperMetadata
from allfold.web.app import create_app
from library_helpers import seed_paper


def external_configuration(tmp_path):
    config_dir = tmp_path / 'settings'
    config_dir.mkdir()
    config = config_dir / 'monitor.yaml'
    workspace = tmp_path / '科研 Workspace Café'
    config.write_text(yaml.safe_dump({
        'keyword_expression': 'causal',
        'output_dir': str(workspace),
        'from_month': '2026-01',
        'to_month': '2026-01',
    }, allow_unicode=True), encoding='utf-8')
    return config, workspace


def test_existing_external_paper_library_can_run_but_cannot_be_reset(tmp_path):
    config, workspace = external_configuration(tmp_path)
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        workspace_id = repository.workspace_id
    sentinel = workspace / 'personal.txt'
    sentinel.write_text('keep')

    with capture_run_workspace(config) as snapshot:
        assert snapshot.workspace_id == workspace_id
    with pytest.raises(ResetRefused, match='dedicated Workspace marker'):
        preview_reset(config)
    assert sentinel.read_text() == 'keep'


@pytest.mark.parametrize('exists', [False, True])
def test_explicit_run_makes_external_workspace_resettable(tmp_path, exists):
    config, workspace = external_configuration(tmp_path)
    if exists:
        workspace.mkdir()
    state = config.read_bytes()
    neighbor = tmp_path / 'neighbor.txt'
    neighbor.write_text('keep')

    with capture_run_workspace(config) as snapshot:
        first_id = snapshot.workspace_id
    (workspace / 'Documents').mkdir()
    (workspace / 'Documents' / 'later.txt').write_text('included in the deletion')
    plan = preview_reset(config)
    assert plan.workspace == workspace
    assert execute_reset(config, plan).success
    assert not workspace.exists()
    assert neighbor.read_text() == 'keep'
    assert config.read_bytes() == state

    with capture_run_workspace(config) as replacement:
        assert replacement.workspace_id != first_id
    assert preview_reset(config).workspace == workspace


def test_copied_external_workspace_does_not_gain_reset_authorization(tmp_path):
    config, workspace = external_configuration(tmp_path)
    with capture_run_workspace(config):
        pass
    copy = tmp_path / 'another-workspace'
    shutil.copytree(workspace, copy)
    saved = yaml.safe_load(config.read_text())
    saved['output_dir'] = str(copy)
    config.write_text(yaml.safe_dump(saved, allow_unicode=True))

    with pytest.raises(ResetRefused, match='dedicated Workspace marker'):
        preview_reset(config)
    assert (copy / 'papers.sqlite').is_file()
    assert (workspace / 'papers.sqlite').is_file()


def test_external_marker_replacement_after_confirmation_preserves_files(tmp_path):
    config, workspace = external_configuration(tmp_path)
    with capture_run_workspace(config):
        pass
    plan = preview_reset(config)
    marker = workspace / '.allfold-workspace'
    old_marker = tmp_path / 'old-marker'
    marker.rename(old_marker)
    shutil.copy2(old_marker, marker)

    result = execute_reset(config, plan)
    assert not result.success and not result.workspace_invalidated
    assert (workspace / 'papers.sqlite').is_file()


def test_operation_lock_spelling_does_not_prove_an_external_workspace_is_empty(tmp_path):
    from allfold.config import ConfigurationError

    config, workspace = external_configuration(tmp_path)
    workspace.mkdir()
    (workspace / '.allfold-operation.lock').touch()
    with pytest.raises(ConfigurationError, match='not empty'):
        capture_run_workspace(config)
    assert [entry.name for entry in workspace.iterdir()] == ['.allfold-operation.lock']
    with pytest.raises(ResetRefused, match='dedicated Workspace marker'):
        preview_reset(config)


@pytest.mark.parametrize('fault', ['corrupt', 'unsupported', 'uninitialized'])
@pytest.mark.parametrize('external', [False, True])
def test_current_dedicated_workspace_resets_without_opening_its_paper_database(
    tmp_path, monkeypatch, external, fault,
):
    config, workspace = external_configuration(tmp_path)
    if not external:
        monkeypatch.setattr(workspace_paths, 'PROJECT_ROOT', tmp_path)
    with capture_run_workspace(config):
        pass
    database = workspace / 'papers.sqlite'
    if fault == 'corrupt':
        database.write_bytes(b'corrupt')
    elif fault == 'unsupported':
        with sqlite3.connect(database) as connection:
            connection.execute('PRAGMA user_version = 99')
    else:
        database.unlink()
    (workspace / 'experiment.txt').write_text('delete along with the library')
    original_configuration = config.read_bytes()
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=tmp_path / 'diagnostics')

    with TestClient(app, base_url='http://localhost') as client:
        preview = client.get('/api/ui/settings/reset-preview').json()
        assert preview['reset_plan']['workspace'] == str(workspace)
        response = client.post('/settings/workspace-reset', data={
            'csrf_token': app.state.csrf_token, 'reset_token': preview['reset_token'],
        })
        assert response.status_code == 200, response.text
        assert not workspace.exists()
        assert config.read_bytes() == original_configuration


@pytest.fixture
def dedicated(tmp_path: Path):
    config = tmp_path / "monitor.yaml"
    config.write_text(
        "name: Synthetic Monitor\nkeyword_expression: causal\n"
        "output_dir: workspace\nfrom_month: 2026-01\nto_month: 2026-01\nlog_level: INFO\n", encoding="utf-8",
    )
    (tmp_path / "list.md").write_text(
        '# Venues\n\n## Journals\n\n| Journal | ISSN | eISSN | Access Service ID | Group | Labels |\n| --- | --- | --- | --- | --- | --- |\n| Biometrics | 0006-341X |  |  |  |  |\n\n## Groups\n\n| Group |\n| --- |\n\n## Custom Labels\n\n| Label |\n| --- |\n\n## Access Services\n\n| Service ID | Service | Access URL | Access Method |\n| --- | --- | --- | --- |\n', encoding="utf-8",
    )
    workspace = tmp_path / "workspace"
    with capture_run_workspace(config, load_config(config, read_only=True)), PaperRepository.open(workspace) as repository:
        paper = seed_paper(repository, direct_ids=ExternalIds(doi='10.5555/synthetic'),
            metadata=PaperMetadata(title='Synthetic Research', abstract='Abstract'))
        repository.exclude(paper.token)
    (workspace / ".obsidian").mkdir()
    (workspace / ".obsidian" / "app.json").write_text('{"personal":true}', encoding="utf-8")
    (workspace / "monitor.yaml").write_text("protected local configuration", encoding="utf-8")
    (workspace / "list.md").write_text("protected list", encoding="utf-8")
    return config, workspace


@pytest.mark.parametrize('name', ['/', str(Path.home()), str(Path.cwd()), '/tmp', '/Users', '/Library', '.'])
def test_dangerous_target_refuses_before_delete(tmp_path, name):
    config = tmp_path / 'monitor.yaml'
    config.write_text(f'keyword_expression: causal\noutput_dir: {name}\n')
    with pytest.raises(ResetRefused): preview_reset(config)


def _configured_project_workspace(dedicated, monkeypatch, relative):
    config, original = dedicated
    project = config.parent
    monkeypatch.setattr(workspace_paths, 'PROJECT_ROOT', project)
    workspace = project / relative
    if workspace != original:
        held = project / 'fixture-workspace'
        original.rename(held)
        workspace.parent.mkdir(parents=True, exist_ok=True)
        held.rename(workspace)
        config.write_text(config.read_text().replace('output_dir: workspace', f'output_dir: {relative}'))
    return config, workspace


@pytest.mark.parametrize('relative', ['workspace', 'workspace/biology', 'Workspace-A', 'tmp/acceptance/Workspace-A', 'libraries/biology'])
def test_custom_configured_workspace_inside_project_can_reset(dedicated, monkeypatch, relative):
    config, workspace = _configured_project_workspace(dedicated, monkeypatch, relative)
    original_config = config.read_bytes()
    original_seed = (config.parent / 'list.md').read_bytes()
    neighbor = config.parent / 'other-library'
    neighbor.mkdir()
    (neighbor / 'keep.txt').write_text('unrelated data')

    plan = preview_reset(config)
    assert plan.workspace == workspace
    assert execute_reset(config, plan).success
    assert not workspace.exists()
    assert config.read_bytes() == original_config
    assert (config.parent / 'list.md').read_bytes() == original_seed
    assert (neighbor / 'keep.txt').read_text() == 'unrelated data'


@pytest.mark.parametrize('relative', [
    'src', 'src/nested', 'tests', 'electron', 'frontend', 'docs', 'tools',
    '.allfold', 'resources', 'examples', 'journal-lists', 'journal-assets', '.github', '.work', '.venv',
    'node_modules', 'SRC/nested', 'JOURNAL-ASSETS/nested', '.ALLFOLD/nested',
])
def test_project_source_and_shared_data_are_not_reset_targets(dedicated, monkeypatch, relative):
    config, workspace = _configured_project_workspace(dedicated, monkeypatch, relative)
    with pytest.raises(ResetRefused):
        preview_reset(config)
    assert (workspace / 'papers.sqlite').is_file()


@pytest.mark.parametrize('relative', ['custom', 'custom/journal-assets', 'custom/registry'])
def test_active_journal_inputs_and_assets_are_not_reset_targets(dedicated, monkeypatch, relative):
    config, workspace = _configured_project_workspace(dedicated, monkeypatch, relative)
    journal = config.parent / 'custom/registry/journal-registry.sqlite'
    journal.parent.mkdir(exist_ok=True, parents=True)
    journal.write_bytes(b'isolated registry')
    config.write_text(config.read_text() + 'journal_registry: custom/registry/journal-registry.sqlite\n'
                      'cover_assets_dir: custom/journal-assets\n')
    with pytest.raises(ResetRefused):
        preview_reset(config)
    assert (workspace / 'papers.sqlite').is_file()
    assert journal.is_file()


def test_public_root_replaced_immediately_before_rmtree_is_preserved(dedicated, monkeypatch):
    config, workspace = dedicated
    plan = preview_reset(config)
    held = config.parent / 'original'
    original = reset.shutil.rmtree
    def replace(*args, **kwargs):
        if workspace.exists():
            workspace.rename(held)
        workspace.mkdir()
        (workspace / 'private.txt').write_text('replacement user directory')
        return original(*args, **kwargs)
    replace.avoids_symlink_attacks = True
    monkeypatch.setattr(reset.shutil, 'rmtree', replace)
    with (workspace / 'papers.sqlite').open('rb') as confirmed_paper:
        result = execute_reset(config, plan)
        assert os.fstat(confirmed_paper.fileno()).st_nlink == 0
    assert (workspace / 'private.txt').read_text() == 'replacement user directory'
    assert not result.success
    if held.exists(): assert (held / 'papers.sqlite').exists()


@pytest.mark.parametrize('linked', ['workspace', 'ancestor'])
def test_target_and_ancestor_links_never_delete_external_files(tmp_path, linked):
    config = tmp_path / 'monitor.yaml'
    outside = tmp_path / 'external'; outside.mkdir()
    (outside / 'workspace').mkdir()
    (outside / 'workspace' / 'private.txt').write_text('untouched')
    target = tmp_path / 'workspace'
    target.symlink_to(outside / 'workspace' if linked == 'workspace' else outside, target_is_directory=True)
    value = 'workspace' if linked == 'workspace' else 'workspace/workspace'
    config.write_text(f'keyword_expression: causal\noutput_dir: {value}\n')
    with pytest.raises(ResetRefused): preview_reset(config)
    assert (outside / 'workspace' / 'private.txt').read_text() == 'untouched'


def test_links_inside_workspace_are_removed_without_following(dedicated):
    config, workspace = dedicated
    outside = config.parent / 'external'; outside.mkdir()
    (outside / 'private.txt').write_text('untouched')
    (workspace / 'directory-link').symlink_to(outside, target_is_directory=True)
    (workspace / 'file-link').symlink_to(outside / 'private.txt')
    (workspace / 'broken-link').symlink_to(outside / 'missing')
    assert execute_reset(config, preview_reset(config)).success
    assert (outside / 'private.txt').read_text() == 'untouched'


@pytest.mark.parametrize('change', ['config', 'directory', 'symlink'])
def test_stale_confirmation_does_not_delete_another_target(dedicated, change):
    config, workspace = dedicated
    plan = preview_reset(config)
    outside = config.parent / 'other'; outside.mkdir()
    (outside / 'private.txt').write_text('untouched')
    if change == 'config':
        config.write_text(config.read_text().replace('output_dir: workspace', 'output_dir: other'))
    else:
        workspace.rename(config.parent / 'original')
        if change == 'directory':
            workspace.mkdir(); (workspace / 'replacement').write_text('untouched')
        else: workspace.symlink_to(outside, target_is_directory=True)
    result = execute_reset(config, plan)
    assert not result.success
    assert not result.workspace_invalidated
    assert (outside / 'private.txt').read_text() == 'untouched'
    if change == 'directory': assert (workspace / 'replacement').read_text() == 'untouched'


def test_partial_delete_error_is_failure_without_retry(dedicated, monkeypatch):
    config, workspace = dedicated
    plan = preview_reset(config)
    removed = workspace / 'remove-me'; removed.write_text('included')
    calls = []
    def fail(name, *, dir_fd):
        calls.append(name)
        captured = next(config.parent.glob('.allfold-reset-*/workspace'))
        (captured / 'remove-me').unlink()
        raise OSError('synthetic deletion failure')
    monkeypatch.setattr(reset.shutil, 'rmtree', fail)
    fail.avoids_symlink_attacks = True
    result = execute_reset(config, plan)
    assert not result.success and calls == ['workspace']
    assert result.workspace_invalidated
    captured = next(config.parent.glob('.allfold-reset-*/workspace'))
    assert not (captured / 'remove-me').exists() and (captured / 'papers.sqlite').exists()
    assert not workspace.exists() and str(captured.parent) in result.message
    assert 'permanently deleted' in result.message and 'no recovery or automatic retry' in result.message


def test_unsafe_external_lock_reports_failure_without_deletion(dedicated, monkeypatch):
    from allfold.persistence.safe_write import CompareReadError
    config, workspace = dedicated
    def refuse(_path):
        raise CompareReadError('Workspace path lock is not a safe empty regular file')
    monkeypatch.setattr(reset, 'workspace_path_lock', refuse)
    result = execute_reset(config, preview_reset(config))
    assert not result.success and 'Workspace path lock' in result.message
    assert (workspace / 'papers.sqlite').exists()


def reset_data(client):
    state = client.get('/api/ui/settings').json()
    preview = client.get('/api/ui/settings/reset-preview').json()
    return {'csrf_token': state['csrf_token'], 'reset_token': preview['reset_token'],
            'reset_word': 'RESET'}


@pytest.mark.parametrize('cleanup_fails', [False, True])
def test_reset_receipt_and_subscription_retire_the_actual_workspace(dedicated, monkeypatch, cleanup_fails):
    config, workspace = dedicated
    authority = '127.0.0.1:18767'
    origin = 'http://' + authority
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=config.parent / 'diagnostics')

    def fail_after_detachment(name, *, dir_fd):
        assert name == 'workspace' and not workspace.exists()
        raise OSError('synthetic cleanup failure')

    fail_after_detachment.avoids_symlink_attacks = True
    with TestClient(app, base_url=origin) as client:
        token = client.get('/api/business/bootstrap').json()['token']
        with client.websocket_connect('ws://' + authority + '/api/business/ws', headers={'origin': origin}) as socket:
            socket.send_json({'type': 'auth', 'token': token})
            ready = socket.receive_json()
            previous = client.get('/api/ui/workspace')
            assert previous.json()['workspace_id']
            with monkeypatch.context() as patch:
                if cleanup_fails:
                    patch.setattr(reset.shutil, 'rmtree', fail_after_detachment)
                response = client.post('/settings/workspace-reset', data=reset_data(client))
            assert response.status_code == (409 if cleanup_fails else 200)
            assert response.json()['reset_result']['workspace_invalidated']
            context = ready['context'] + 1
            stamp = f"{ready['stream']}.{context}"
            assert response.headers['x-allfold-state-context'] == stamp
            frame = socket.receive_json()
            while frame['context'] < context:
                frame = socket.receive_json()
            assert (frame['type'], frame['reason']) == ('resync', 'context')
            view = client.get('/api/ui/workspace')
            assert view.headers['x-allfold-state-context'] == stamp
            assert view.json()['workspace_id'] is None and not view.json()['initialized']
            assert not workspace.exists()


def test_external_lock_remains_exclusive_after_workspace_is_deleted(dedicated):
    from allfold.application.integrated_run import run_integrated
    from allfold.application.settings import load_settings, save_settings, SettingsSaveOutcome
    from allfold.persistence.safe_write import ContentChangedError
    from allfold.application.coordinators.run_coordinator import RunCoordinator, StartOutcome
    config, workspace = dedicated
    program = """from pathlib import Path
import sys
import allfold.application.workspace_reset as reset
config=Path(sys.argv[1]); plan=reset.preview_reset(config)
original=reset.shutil.rmtree
def hold(*args, **kwargs):
    original(*args, **kwargs)
    print('TREE_DELETED_LOCK_HELD', flush=True)
    sys.stdin.readline()
hold.avoids_symlink_attacks=True
reset.shutil.rmtree=hold
print(reset.execute_reset(config,plan).success, flush=True)
"""
    child = subprocess.Popen([sys.executable, '-c', program, str(config)],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == 'TREE_DELETED_LOCK_HELD'
        assert not workspace.exists()
        with pytest.raises(ContentChangedError): run_integrated(config)
        assert RunCoordinator(config).start().outcome is StartOutcome.START_FAILED
        assert save_settings(config, load_settings(config).draft).outcome is SettingsSaveOutcome.WRITE_FAILED
        assert not execute_reset(config, preview_reset(config)).success
        assert not workspace.exists()
    finally:
        out,_=child.communicate(input='\n',timeout=10)
    assert child.returncode==0 and out.strip()=='True'


@pytest.mark.parametrize('owner', ['commit'])
def test_other_process_commit_blocks_reset(dedicated, owner):
    config, workspace = dedicated
    program = """from pathlib import Path
import sys
from allfold.persistence.safe_write import workspace_operation_lock
config=Path(sys.argv[1]); workspace=Path(sys.argv[2])
if sys.argv[3]=='commit':
 from allfold.application.run_commit import capture_run_workspace, commit_run_workspace
 with capture_run_workspace(config) as snapshot:
  with commit_run_workspace(snapshot):
   print('OWNED',flush=True);sys.stdin.readline()
"""
    child=subprocess.Popen([sys.executable,'-c',program,str(config),str(workspace),owner],
                           stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
    try:
        assert child.stdout.readline().strip()=='OWNED'
        assert not execute_reset(config,preview_reset(config)).success
        assert (workspace/'papers.sqlite').exists()
    finally:
        child.communicate(input='\n',timeout=10)
    assert child.returncode==0
