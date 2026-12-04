"""Cover final-save eligibility belongs to its Journal and managed assets."""
import base64
import io
from dataclasses import replace
from PIL import Image
import pytest

from allfold.application.browser_runtime import BrowserTaskLock
from allfold.application.coordinators.journal_covers import JournalCoverSearch
from allfold.application.journal_covers import CoverConflict, cover_details, upload_cover
from allfold.persistence.user_state import load_user_state, compare_write_user_state
from electron_test_helpers import PendingBridge
from safety_config_helpers import current_library


def image_data(color='red'):
    stream = io.BytesIO()
    Image.new('RGB', (12, 16), color).save(stream, 'PNG')
    return stream.getvalue()


@pytest.mark.parametrize('change', ['unrelated', 'display', 'journal', 'asset'])
def test_cover_result_survives_unrelated_edits_but_cannot_replace_changed_target(tmp_path, change):
    config, _, journal, _ = current_library(tmp_path)
    path = tmp_path / "journal-assets"
    state = load_user_state(config)
    bridge, lock = PendingBridge(), BrowserTaskLock()
    saved_images = []
    search = JournalCoverSearch(bridge, lock, on_cover_change=saved_images.append)
    search.start(path, (journal,), journal.key, config_path=config)
    assert bridge.dispatched.wait(2)
    if change == 'unrelated':
        compare_write_user_state(config, replace(state.state, platform_categories=(('arxiv', ('math.ST',)),)), state.revision)
    elif change == 'display':
        compare_write_user_state(config, replace(state.state,
            journals=(journal.model_copy(update={'name': 'Journal alias', 'access_service_id': None}),)), state.revision)
    elif change == 'journal':
        changed_id = '0090-5364' if journal.eissn != '0090-5364' else '1541-0420'
        compare_write_user_state(config, replace(state.state,
            journals=(journal.model_copy(update={'eissn': changed_id}),)), state.revision)
    else:
        upload_cover(path, journal.key, image_data('blue'), config_path=config)
    existing = cover_details(path, journal.key)
    bridge.future.set_result({'source_url': 'https://publisher.example/cover.png',
        'image_base64': base64.b64encode(image_data()).decode()})
    search.join()
    assert search.state()['phase'] == ('Completed' if change in {'unrelated', 'display'} else 'Failed')
    assert saved_images == ([journal.key] if change in {'unrelated', 'display'} else [])
    if change in {'journal', 'asset'}:
        assert cover_details(path, journal.key) == existing


def test_upload_and_crop_notify_after_the_saved_cover_changes(tmp_path):
    config, _, journal, _ = current_library(tmp_path)
    path = tmp_path / "journal-assets"
    covers = None
    writing, saved = [], []

    def cover_changed(journal_key):
        saved.append((journal_key, cover_details(path, journal_key)))

    covers = JournalCoverSearch(on_change=lambda: writing.append(covers.state()['busy']),
                                on_cover_change=cover_changed)
    with pytest.raises(ValueError):
        covers.upload(path, journal.key, b'not an image', config_path=config)
    assert writing == [True, False] and not saved
    assert covers.upload(path, journal.key, image_data(), config_path=config) == 'Uploaded'
    key, uploaded = saved.pop()
    assert key == journal.key and uploaded['state'] == 'Uploaded'
    crop = {'x': 0.0, 'y': 0.0, 'size': 0.5}
    with pytest.raises(CoverConflict):
        covers.crop(path, journal.key, 'old-digest', crop, config_path=config)
    assert not saved
    cropped = covers.crop(path, journal.key, uploaded['revision'], crop, config_path=config)
    assert cropped['crop'] == crop and saved == [(journal.key, cropped)]
    covers.crop(path, journal.key, cropped['revision'], crop, config_path=config)
    assert saved == [(journal.key, cropped)]


def test_cover_http_resources_share_the_accepted_asset_root(tmp_path):
    from hashlib import sha256

    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge

    config, _, journal, _ = current_library(tmp_path)
    path = tmp_path / "journal-assets"
    other_assets = tmp_path / 'other' / path.name
    other_assets.parent.mkdir()
    upload_cover(path, journal.key, image_data('red'), config_path=config)
    upload_cover(other_assets, journal.key, image_data('blue'), config_path=config)
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        config.write_text(config.read_text().replace(f'cover_assets_dir: {path.name}',
                                                     f'cover_assets_dir: other/{path.name}'))
        assert 'cover_assets_dir: other/' in config.read_text()
        route = f'/api/ui/library/covers/{journal.key}'
        original = client.get(route + '/detail').json()['cover']
        assert original == cover_details(path, journal.key)
        image = client.get(route + '/image')
        assert image.status_code == 200 and sha256(image.content).hexdigest() == original['sha256']
        token = client.get('/api/ui/settings?accepted=true').json()['csrf_token']
        assert client.post(route + '/crop', data={'csrf_token': token, 'cover_revision': original['revision'],
                                                  'x': 0, 'y': 0, 'size': .5}).json()['ok']
        assert client.post(route + '/upload', data={'csrf_token': token},
                           files={'file': ('synthetic.png', image_data('green'), 'image/png')}).json()['ok']
        assert client.get(route + '/detail').json()['cover'] == cover_details(path, journal.key)
        assert cover_details(other_assets, journal.key)['sha256'] != cover_details(path, journal.key)['sha256']


@pytest.mark.parametrize('image_fault', ['missing', 'damaged', 'symlink', 'hardlink'])
def test_library_reads_one_manifest_and_checks_each_cover(tmp_path, image_fault):
    import os
    from unittest.mock import patch

    from fastapi.testclient import TestClient
    from allfold.application.journal_covers import save_crop
    from allfold.config import JournalConfig
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from safety_config_helpers import monitor
    from settings_api_helpers import registry, seed_library

    config = monitor(tmp_path)
    registry(tmp_path)
    saved = JournalConfig(name='Biometrics', issn='0006-341X')
    broken = JournalConfig(name='Annals', issn='0090-5364')
    absent = JournalConfig(name='Applied Statistics', issn='1932-6157')
    seed_library(config, saved, broken, absent)
    assets = tmp_path / 'journal-assets'
    for journal in (saved, broken):
        upload_cover(assets, journal.key, image_data(), config_path=config)
    crop = {'x': 1, 'y': 2, 'size': 4}
    original = save_crop(assets, saved.key, cover_details(assets, saved.key)['revision'], crop,
                         config_path=config)
    image, = (assets / 'covers').glob(f'{broken.key}-*')
    if image_fault == 'missing':
        image.unlink()
    elif image_fault == 'damaged':
        image.write_bytes(b'changed')
    elif image_fault == 'symlink':
        target = image.rename(tmp_path / 'external.jpg')
        image.symlink_to(target)
    else:
        os.link(image, tmp_path / 'second-link.jpg')

    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        def snapshot():
            with patch('os.open', wraps=os.open) as opened:
                response = client.get('/api/ui/library')
            assert response.status_code == 200
            assert sum(call.args[0] == 'manifest.json' for call in opened.call_args_list) == 1
            return response.json()['covers']

        covers = snapshot()
        assert covers == {
            saved.key: original,
            broken.key: {'state': 'Generated', 'message': 'Saved image is missing or damaged.', 'has_record': True},
            absent.key: {'state': 'Generated', 'message': '', 'has_record': False},
        }
        upload_cover(assets, saved.key, image_data('blue'), config_path=config)
        updated = snapshot()[saved.key]
        assert updated == client.get(f'/api/ui/library/covers/{saved.key}/detail').json()['cover']
        assert updated['state'] == 'Uploaded' and updated['crop'] is None
        assert updated['sha256'] != original['sha256'] and updated['revision'] != original['revision']


def test_crop_requires_the_current_cover_record_and_asset_directory(tmp_path):
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge
    from settings_api_helpers import form

    config, _, journal, _ = current_library(tmp_path)
    original = tmp_path / 'journal-assets'
    replacement = tmp_path / 'other-assets'
    image = image_data()
    for directory in (original, replacement):
        upload_cover(directory, journal.key, image, config_path=config)

    route = f'/api/ui/library/covers/{journal.key}'
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        settings = client.get('/api/ui/settings?accepted=true').json()

        def crop(revision, size):
            return client.post(route + '/crop', data={'csrf_token': settings['csrf_token'],
                'cover_revision': revision, 'x': 0, 'y': 0, 'size': size})

        initial = client.get(route + '/detail').json()['cover']
        assert crop(initial['revision'], 5).json()['ok']
        current = client.get(route + '/detail').json()['cover']
        assert current['sha256'] == initial['sha256']
        assert crop(initial['revision'], 6).status_code == 409
        assert cover_details(original, journal.key)['crop']['size'] == 5

        replacement_before = cover_details(replacement, journal.key)
        assert replacement_before['sha256'] == current['sha256']
        config.write_text(config.read_text().replace('cover_assets_dir: journal-assets', 'cover_assets_dir: other-assets'))
        assert client.post('/settings/reload', data=form(settings) |
                           {'reload_step': 'confirm', 'reload_word': 'RELOAD'}).json()['saved']
        assert crop(current['revision'], 6).status_code == 409
        assert cover_details(replacement, journal.key) == replacement_before
        assert crop(replacement_before['revision'], 6).json()['ok']
        assert cover_details(replacement, journal.key)['crop']['size'] == 6


def test_cover_reports_durability_failure_and_notifies_the_visible_replacement(tmp_path, monkeypatch):
    import os
    import stat

    config, _, journal, _ = current_library(tmp_path)
    path = tmp_path / "journal-assets"
    upload_cover(path, journal.key, image_data(), config_path=config)
    uploaded = cover_details(path, journal.key)
    saved = []
    covers = JournalCoverSearch(on_cover_change=lambda key: saved.append(cover_details(path, key)))
    crop = {'x': 0.0, 'y': 0.0, 'size': 0.5}
    fsync = os.fsync

    def fail_directory_sync(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError('synthetic durability error')
        return fsync(fd)

    monkeypatch.setattr(os, 'fsync', fail_directory_sync)
    with pytest.raises(OSError, match='durability error'):
        covers.crop(path, journal.key, uploaded['revision'], crop, config_path=config)
    assert len(saved) == 1 and saved[0]['crop'] == crop
    assert not covers.state()['busy']


def test_cancel_cover_uses_its_captured_identity_and_retains_admission_until_native_settles(tmp_path):
    config, _, journal, _ = current_library(tmp_path)
    path = tmp_path / "journal-assets"
    bridge, lock = PendingBridge(), BrowserTaskLock()
    search = JournalCoverSearch(bridge, lock)
    current = search.start(path, (journal,), journal.key, config_path=config)
    assert bridge.dispatched.wait(2)
    assert not search.cancel('old')
    assert search.cancel(current['request_id'])
    assert search.cancel(current['request_id'])
    assert lock.owner and search.state()['busy'] and not search.state()['resources_released']
    late_progress = bridge.progress
    bridge.future.set_result({})
    search.join()
    assert bridge.cancelled_tasks == [(current['request_id'], current['request_id'])]
    assert search.state()['phase'] == 'Cancelled' and lock.owner is None
    bridge.dispatched.clear()
    replacement = search.start(path, (journal,), journal.key, config_path=config)
    try:
        assert bridge.dispatched.wait(2)
        assert not search.cancel(current['request_id'])
        late_progress({'waiting_for_user': True})
        assert search.state()['request_id'] == replacement['request_id']
        assert not search.state()['waiting_for_user']
    finally:
        bridge.future.set_result({})
        search.join()


def test_cover_terminal_without_resource_confirmation_keeps_its_owner(tmp_path):
    config, _, journal, _ = current_library(tmp_path)
    path = tmp_path / "journal-assets"
    bridge, lock = PendingBridge(), BrowserTaskLock()
    search = JournalCoverSearch(bridge, lock)
    search.start(path, (journal,), journal.key, config_path=config)
    assert bridge.dispatched.wait(2)
    bridge.future.set_result({'resource_closed': False})
    search.join()
    state = search.state()
    assert state['phase'] == 'Failed' and state['finished_at'] is not None
    assert state['busy'] and not state['resources_released'] and lock.owner is not None
    with pytest.raises(ValueError, match='busy'):
        search.start(path, (journal,), journal.key, config_path=config)


@pytest.mark.parametrize('during_search', ['missing', 'restored', 'replaced', 'symlink'])
def test_cover_search_repairs_a_missing_saved_image_only_while_it_remains_missing(tmp_path, during_search):
    config, _, journal, _ = current_library(tmp_path)
    path = tmp_path / "journal-assets"
    upload_cover(path, journal.key, image_data('blue'), config_path=config)
    asset, = (tmp_path / 'journal-assets' / 'covers').iterdir()
    original = asset.read_bytes()
    asset.unlink()
    assert cover_details(path, journal.key)['state'] == 'Generated'
    bridge, lock = PendingBridge(), BrowserTaskLock()
    search = JournalCoverSearch(bridge, lock)
    search.start(path, (journal,), journal.key, config_path=config)
    assert bridge.dispatched.wait(2)
    if during_search == 'restored':
        asset.write_bytes(original)
    elif during_search == 'replaced':
        asset.write_bytes(image_data('green'))
    elif during_search == 'symlink':
        other = tmp_path / 'unrelated-image.jpg'
        other.write_bytes(original)
        asset.symlink_to(other)
    bridge.future.set_result({'source_url': 'https://publisher.example/cover.png',
        'image_base64': base64.b64encode(image_data()).decode()})
    search.join()
    assert not lock.owners
    if during_search == 'missing':
        assert search.state()['phase'] == 'Completed'
        assert cover_details(path, journal.key)['state'] == 'Downloaded'
    else:
        assert search.state()['phase'] == 'Failed'
        if during_search == 'restored':
            assert asset.read_bytes() == original
        elif during_search == 'replaced':
            assert asset.read_bytes() == image_data('green')
        else:
            assert asset.is_symlink() and other.read_bytes() == original


@pytest.mark.parametrize('changed', ['assets', 'workspace'])
def test_late_cover_search_uses_its_captured_asset_location_on_configuration_change(tmp_path, changed):
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from settings_api_helpers import form

    config, _, journal, _ = current_library(tmp_path)
    original = tmp_path / 'journal-assets'
    replacement = tmp_path / 'new-assets'
    bridge = PendingBridge()
    app = create_app(config, electron_bridge=bridge)
    origin = 'http://127.0.0.1:18767'
    with TestClient(app, base_url=origin) as client, client.websocket_connect(
            'ws://127.0.0.1:18767/api/business/ws', headers={'origin': origin}) as socket:
        socket.send_json({'type': 'auth', **client.get('/api/business/bootstrap').json()})
        ready = socket.receive_json()
        opened = client.get('/api/ui/settings?accepted=true').json()
        search = '/api/ui/library/covers/search'
        started = client.post(search, data={'csrf_token': opened['csrf_token'], 'journal_key': journal.key})
        assert started.status_code == 200 and bridge.dispatched.wait(2)
        try:
            if changed == 'assets':
                config.write_text(config.read_text().replace('cover_assets_dir: journal-assets', 'cover_assets_dir: new-assets'))
                saved = client.post('/settings/reload', data=form(opened) | {'reload_step': 'confirm', 'reload_word': 'RELOAD'})
                assert saved.json()['saved']
                marker = {'domain': 'history', 'resource': 'asset-root-accepted'}
                app.state.business_changes.publish(**marker)
                changes = []
                while marker not in changes:
                    event = socket.receive_json()
                    assert event['context'] == ready['context']
                    changes.extend(event['changes'])
                assert {'domain': 'library-cover-image'} in changes
                assert {'domain': 'workspace-structure'} not in changes
            else:
                saved = client.post('/settings/save', data=form(opened) | {'output_dir': 'new-workspace'})
                assert saved.json()['saved']
                assert app.state.workspace_tasks.accepted.config.output_dir == tmp_path / 'new-workspace'
        finally:
            bridge.future.set_result({'source_url': 'https://publisher.example/cover.png',
                                      'image_base64': base64.b64encode(image_data()).decode()})
            app.state.journal_cover_search.join()
        state = client.get(search).json()
        assert state['resources_released']
        if changed == 'assets':
            assert state['phase'] == 'Cancelled'
            assert not original.exists() and not replacement.exists()
        else:
            assert state['phase'] == 'Completed'
            assert cover_details(original, journal.key)['state'] == 'Downloaded'
