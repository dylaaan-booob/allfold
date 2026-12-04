"""The configuration-scoped Library can preview and convert an older SQLite row."""
import json
import sqlite3

import pytest

from allfold.config import AccessService
from allfold.persistence.safe_write import ContentChangedError
from allfold.persistence.user_state import (
    USER_SCOPES_SCHEMA, UserStateError, compare_write_user_state, load_user_state, user_state_path,
)


def test_conversion_reports_retired_mappings_before_commit_and_preserves_active_configuration(tmp_path):
    path = tmp_path / 'allfold.yaml'
    svc = AccessService.create('Saved portal', 'https://example.org/', access_method='manual')
    database = user_state_path(path)
    database.parent.mkdir()
    legacy = {
        'journals': [{'name': 'Configured journal', 'issn': '0006-341X',
                      'group': 'Local group', 'labels': ['Old label']}],
        'groups': ['Local group'],
        'custom_labels': ['Old label'],
        'access_services': [svc.model_dump(mode='json')],
        'unfollowed_journals': [{'name': 'Removed journal', 'issn': '0090-5364'}],
        'detached_source_access': {'0006-341X': svc.id, '0090-5364': svc.id},
        'source_preferences': [
            {'identity': {'kind': 'platform', 'platform': 'arxiv'}, 'name': 'arXiv',
             'source_type': 'preprint', 'followed': False, 'categories': ['math.ST']},
            {'identity': {'kind': 'openalex', 'source_id': 'S101'}, 'name': 'Proceedings',
             'source_type': 'conference', 'followed': True},
        ],
    }
    raw = json.dumps(legacy)
    with sqlite3.connect(database) as connection:
        connection.execute('CREATE TABLE user_scopes ' + USER_SCOPES_SCHEMA)
        connection.execute('INSERT INTO user_scopes VALUES (?, 7, ?)', (str(path.resolve()), raw))

    preview = load_user_state(path)
    assert preview.retired_access == (('0090-5364', 'Saved portal'),)
    assert preview.state.journals[0].access_service_id == svc.id
    assert [journal.key for journal in preview.state.journals] == ['0006-341X']
    assert preview.state.platform_categories == (('arxiv', ('math.ST',)),)
    assert str(preview.state.sources[0].identity.source_id) == 'S101'
    with sqlite3.connect(database) as connection:
        assert connection.execute('SELECT revision, payload FROM user_scopes').fetchone() == (7, raw)

    with pytest.raises(UserStateError, match='review'):
        compare_write_user_state(path, preview.state, preview.revision)
    from fastapi.testclient import TestClient
    from allfold.web.app import create_app
    from electron_test_helpers import OfflineBridge

    path.write_text('name: Conversion fixture\n')
    with TestClient(create_app(path, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        url = '/api/ui/library/sources'
        directory = client.get(url).json()
        assert directory['retired_access'] == [['0090-5364', 'Saved portal']]
        assert directory['revision'] == preview.revision.digest
        assert next(row for row in directory['items'] if row['key'] == 'issn:0006-341X')['service_id'] == svc.id
        command = {'base_revision': directory['revision'], 'csrf_token': directory['csrf_token']}
        assert client.post(url + '/convert', json=command | {'csrf_token': 'invalid'}).status_code == 403
        assert client.post(url + '/convert', json=command | {'base_revision': 'stale'}).status_code == 409
        assert client.post(url + '/convert', json=command).status_code == 200
        assert client.get(url).json()['retired_access'] == []
    saved = load_user_state(path)
    assert saved.state == preview.state and not saved.retired_access
    assert load_user_state(path) == saved
    with pytest.raises(ContentChangedError):
        compare_write_user_state(path, preview.state, preview.revision, confirm_conversion=True)
    with sqlite3.connect(database) as connection:
        revision, payload = connection.execute('SELECT revision, payload FROM user_scopes').fetchone()
    assert revision == 8
    assert set(json.loads(payload)) == {'journals', 'access_services', 'sources', 'platform_categories'}


@pytest.mark.parametrize('archive', [
    {'name': 'Removed journal', 'issn': '0090-5364'},
    ['Removed journal'],
    [{'name': 'Removed journal'}],
], ids=['not-a-list', 'not-a-row', 'missing-issn'])
def test_invalid_archived_journals_block_library_conversion(tmp_path, archive):
    path = tmp_path / 'allfold.yaml'
    database = user_state_path(path)
    database.parent.mkdir()
    raw = json.dumps({'journals': [], 'groups': [], 'custom_labels': [], 'access_services': [],
                      'unfollowed_journals': archive})
    with sqlite3.connect(database) as connection:
        connection.execute('CREATE TABLE user_scopes ' + USER_SCOPES_SCHEMA)
        connection.execute('INSERT INTO user_scopes VALUES (?, 7, ?)', (str(path.resolve()), raw))

    with pytest.raises(UserStateError, match='Unable to read user state'):
        load_user_state(path)

    with sqlite3.connect(database) as connection:
        assert connection.execute('SELECT revision, payload FROM user_scopes').fetchone() == (7, raw)
