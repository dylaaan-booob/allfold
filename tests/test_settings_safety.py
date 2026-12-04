"""Settings creation and multi-file compare-and-swap safety."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import FormData

import allfold.application.settings as settings_module
from allfold.application.settings import (
    ContentRevision, SettingsIssueSource, SettingsSaveOutcome, load_settings, save_settings,
)
from allfold.config import (
    AccessService, JournalConfig, load_config,
)
from allfold.web.app import create_app
from allfold.web.settings_form import (
    settings_draft_from_form, settings_form_from_draft, settings_form_from_submission,
)
from safety_config_helpers import A, B, P1, P2, current_library


def stamp(path: Path):
    info = path.stat()
    return path.read_bytes(), info.st_ino, info.st_mtime_ns


def start(tmp_path: Path):
    config, path, journal, service = current_library(tmp_path)
    return config, path, load_settings(config).draft


def missing_monitor(tmp_path: Path):
    config, path, _ = start(tmp_path)
    config.unlink()
    opened = load_settings(config)
    assert opened.draft.monitor_revision == ContentRevision(exists=False, digest=None)
    assert len(opened.issues) == 1
    assert opened.issues[0].source is SettingsIssueSource.MONITOR_CONFIG
    return config, path, replace(
        opened.draft, name="Recovered Monitor",
    )


def test_creation_race_at_exclusive_write_boundary_preserves_external_file(tmp_path: Path, monkeypatch):
    config, path, draft = missing_monitor(tmp_path)
    before_list = stamp(path)
    original_write = settings_module._write_snapshot_target
    def create_externally_before_save(target, contents, snapshot):
        if target == config:
            assert not snapshot.revision.exists
            config.write_text("name: External writer\n", encoding="utf-8")
        return original_write(target, contents, snapshot)
    monkeypatch.setattr(settings_module, "_write_snapshot_target", create_externally_before_save)

    result = save_settings(config, draft)

    assert result.outcome is SettingsSaveOutcome.REVISION_CONFLICT
    assert not result.library_written and not result.monitor_written
    assert config.read_text() == "name: External writer\n"
    assert stamp(path) == before_list


def test_corrupt_existing_monitor_is_not_replaced_by_recovered_defaults(tmp_path: Path):
    config, path, draft = missing_monitor(tmp_path)
    config.write_text("journal_registry: [\n", encoding="utf-8")
    opened = load_settings(config)
    assert opened.draft.monitor_revision.exists
    assert any(issue.source is SettingsIssueSource.MONITOR_CONFIG for issue in opened.issues)
    before_list, before_monitor = stamp(path), stamp(config)

    rejected = save_settings(config, replace(
        opened.draft, name="Repaired?",
    ))

    assert rejected.outcome is SettingsSaveOutcome.INVALID_DRAFT
    assert not rejected.library_written and not rejected.monitor_written
    assert (stamp(path), stamp(config)) == (before_list, before_monitor)


def form_data(values):
    entries = [
        ("name", values.name),
        ("output_dir", values.output_dir), ("log_level", values.log_level),
        ("monitor_revision_exists", values.monitor_revision_exists),
        ("monitor_revision_digest", values.monitor_revision_digest),
        ("library_revision_exists", values.library_revision_exists),
        ("library_revision_digest", values.library_revision_digest),
        ("institution_name", values.institution_name),
        ("institution_idp_entity_id", values.institution_idp_entity_id),
        ("institution_use_shibboleth", "1" if values.institution_use_shibboleth else ""),
    ]
    for j in values.journals:
        entries.extend((("journal_name",j.name),("journal_issn",j.issn),("journal_eissn",j.eissn),
                        ("journal_access_service_id",j.access_service_id)))
    for s in values.access_services:
        entries.extend((("service_id", s.id), ("service_name", s.name), ("service_access_url", s.access_url), ("service_access_method", s.access_method)))
    return FormData(entries)


def test_monitor_conflict_after_target_preparation_blocks_library_write(tmp_path: Path, monkeypatch):
    from allfold.persistence.user_state import read_user_state

    config, _, draft = start(tmp_path)
    original = read_user_state(config)
    draft = replace(draft, journals=())
    prepare = settings_module.prepare_settings_save
    def prepare_during_external_edit(*args, **kwargs):
        target = prepare(*args, **kwargs)
        config.write_bytes(config.read_bytes() + b"# concurrent monitor edit\n")
        return target
    monkeypatch.setattr(settings_module, "prepare_settings_save", prepare_during_external_edit)

    result = save_settings(config, draft)
    assert result.outcome is SettingsSaveOutcome.REVISION_CONFLICT
    assert not result.library_written and not result.monitor_written
    assert read_user_state(config) == original


def test_monitor_cas_conflict_reports_committed_library(tmp_path: Path, monkeypatch):
    config, path, draft = start(tmp_path)
    draft = replace(draft, name="Edited Monitor", journals=())
    original = settings_module.compare_write_user_state
    def change_monitor_after_state(config_path, state, revision):
        saved = original(config_path, state, revision)
        config.write_bytes(config.read_bytes() + b"# concurrent monitor edit\n")
        return saved
    monkeypatch.setattr(settings_module, "compare_write_user_state", change_monitor_after_state)
    result = save_settings(config, draft)
    assert result.outcome is SettingsSaveOutcome.PARTIAL_SAVE
    assert result.library_written and not result.monitor_written
    assert result.state.draft.journals == ()
    assert result.state.draft.name != "Edited Monitor"


def test_settings_rejects_a_second_verified_carrier_without_changing_the_library(tmp_path):
    from allfold.persistence.user_state import read_user_state
    from settings_api_helpers import registry

    config, _, draft = start(tmp_path)
    registry(tmp_path, [('Biometrics', ('0006-341X', '1541-0420'), None, ('Online Biometrics',))])
    before = read_user_state(config)
    duplicate = JournalConfig(name='Online Biometrics', eissn='1541-0420')
    changed = replace(draft, journals=(*draft.journals, duplicate))
    result = save_settings(config, changed)
    assert result.outcome is SettingsSaveOutcome.INVALID_DRAFT
    assert read_user_state(config) == before


@pytest.mark.parametrize('save_path', ['autosave', 'explicit'])
def test_settings_resolve_journal_before_claiming_write_admission(tmp_path, monkeypatch, save_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from allfold.persistence.safe_write import workspace_path_lock
    from electron_test_helpers import OfflineBridge
    from settings_api_helpers import form
    from test_settings_autosave import patch_body

    config, _, _ = start(tmp_path)
    entered, release = Event(), Event()

    def verify_candidate(_path, journal, *, client=None):
        entered.set()
        assert release.wait(5)
        return dict(source_id='S1', name=journal.name, identifiers=journal.identifiers, aliases=[])

    monkeypatch.setattr(settings_module, 'verified_journal_candidate', verify_candidate)
    app = create_app(config, electron_bridge=OfflineBridge())
    with TestClient(app, base_url='http://localhost') as client, ThreadPoolExecutor(max_workers=1) as pool:
        opened = client.get('/api/ui/settings').json()
        original = app.state.workspace_tasks.capture_inputs()
        if save_path == 'autosave':
            journals = [{**row, 'name': 'Resolved Journal'} for row in opened['values']['library']['journals']]
            resolving = pool.submit(client.post, '/api/ui/settings/autosave', json=patch_body(opened,
                journals=journals, institution_product_tenant_id='new-tenant'))
        else:
            draft = form(opened)
            draft.update(journal_name=['Resolved Journal'], output_dir='other')
            resolving = pool.submit(client.post, '/settings/save', data=draft)
        try:
            assert entered.wait(3)
            assert app.state.settings_write_lock.acquire(timeout=1)
            app.state.settings_write_lock.release()
            with workspace_path_lock(tmp_path / 'workspace'):
                original.verify(authentication=True)
            saved = client.post('/api/ui/settings/autosave', json=patch_body(opened, name='Concurrent edit')).json()
            assert saved['saved']
        finally:
            release.set()
        response = resolving.result(timeout=3).json()
        assert not response['saved']
        assert response['save']['outcome'] == 'REVISION_CONFLICT'
        original.verify(authentication=True)
        actual = load_settings(config).draft
        assert actual.name == 'Concurrent edit'
        assert actual.journals[0].name == opened['values']['library']['journals'][0]['name']
        assert actual.output_dir == Path('workspace') and actual.institution is None
