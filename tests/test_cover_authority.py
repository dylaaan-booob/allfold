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
from safety_config_helpers import current_mapping_document


def image_data(color='red'):
    stream = io.BytesIO()
    Image.new('RGB', (12, 16), color).save(stream, 'PNG')
    return stream.getvalue()


@pytest.mark.parametrize('change', ['unrelated', 'display', 'journal', 'asset'])
def test_cover_result_survives_unrelated_edits_but_cannot_replace_changed_target(tmp_path, change):
    config, path, journal, _ = current_mapping_document(tmp_path)
    state = load_user_state(config, path)
    bridge, lock = PendingBridge(), BrowserTaskLock()
    saved_images = []
    search = JournalCoverSearch(bridge, lock, on_cover_change=saved_images.append)
    search.start(path, (journal,), journal.key, config_path=config)
    assert bridge.dispatched.wait(2)
    if change == 'unrelated':
        compare_write_user_state(config, replace(state.state, groups=(*state.state.groups, 'Other Group')), state.revision)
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
    config, path, journal, _ = current_mapping_document(tmp_path)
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
    cropped = covers.crop(path, journal.key, uploaded['sha256'], crop, config_path=config)
    assert cropped['crop'] == crop and saved == [(journal.key, cropped)]
    covers.crop(path, journal.key, uploaded['sha256'], crop, config_path=config)
    assert saved == [(journal.key, cropped)]


def test_cancel_cover_uses_its_captured_identity_and_retains_admission_until_native_settles(tmp_path):
    config, path, journal, _ = current_mapping_document(tmp_path)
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
    config, path, journal, _ = current_mapping_document(tmp_path)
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
    config, path, journal, _ = current_mapping_document(tmp_path)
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
