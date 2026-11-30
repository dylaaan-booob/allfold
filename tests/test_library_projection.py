"""Library and Workspace have independent accepted read projections."""
from fastapi.testclient import TestClient

from allfold.config import JournalConfig
from allfold.web.app import create_app
from electron_test_helpers import OfflineBridge
from settings_api_helpers import seed_library
from test_web_app import write_valid_config


def test_accepted_library_is_available_without_readable_papers(tmp_path):
    config, workspace = write_valid_config(tmp_path)
    workspace.mkdir()
    (workspace / 'papers.sqlite').write_bytes(b'invalid paper database')
    journal = JournalConfig(name='Biometrics', issn='0006-341X', group='Statistics')
    seed_library(config, journal, groups=('Statistics',))

    app = create_app(config, electron_bridge=OfflineBridge())
    with TestClient(app, base_url='http://localhost') as client:
        response = client.get('/api/ui/library')
        assert response.status_code == 200
        library = response.json()
        assert library['library']['journals'][0]['name'] == 'Biometrics'
        assert library['library']['groups'] == ['Statistics']
        assert library['library_revision_exists'] == '1'
        assert library['journal_metadata']['0006-341X']['publisher'] == 'Wiley'
        assert library['covers']['0006-341X']['state'] == 'Generated'
        assert client.get('/api/ui/workspace').status_code == 409


def test_workspace_exposes_only_minimal_followed_sources_even_with_no_papers(tmp_path):
    config, _ = write_valid_config(tmp_path)
    journals = (JournalConfig(name='Biometrics', issn='0006-341X'),
                JournalConfig(name='Annals', issn='0090-5364'))
    seed_library(config, *journals)

    app = create_app(config, electron_bridge=OfflineBridge())
    with TestClient(app, base_url='http://localhost') as client:
        workspace = client.get('/api/ui/workspace').json()
        assert workspace['sources'] == [{'key': '0090-5364', 'name': 'Annals'},
                                        {'key': '0006-341X', 'name': 'Biometrics'}]
        assert workspace['papers'] == []
        assert workspace['counts'] == {'candidates': 0, 'downloaded': 0, 'trash': 0}
        assert {'journals', 'groups', 'issues'}.isdisjoint(workspace)


def test_fresh_library_uses_bundled_registry_without_loading_a_markdown_seed(tmp_path):
    from pathlib import Path

    project = Path(__file__).resolve().parents[1]
    config = tmp_path / 'fresh.yaml'
    config.write_bytes((project / 'config.template.yaml').read_bytes())
    (tmp_path / 'list.md').write_text('Unrelated input left on disk')
    with TestClient(create_app(config, electron_bridge=OfflineBridge()), base_url='http://localhost') as client:
        response = client.get('/api/ui/library')
        assert response.status_code == 200
        assert response.json()['library'] == dict(journals=[], groups=[], custom_labels=[], access_services=[])
        assert response.json()['library_revision_exists'] == '1'
        results = client.get('/api/ui/library/journals/search', params={'q': '0006-341X'})
        assert results.status_code == 200
        assert any(row['origin'] == 'registry' for row in results.json()['candidates'])
        assert client.get('/api/ui/workspace').json()['initialized'] is False
    assert (tmp_path / 'list.md').read_text() == 'Unrelated input left on disk'
    assert (tmp_path / '.allfold' / 'user-data.sqlite').is_file()
    assert not (tmp_path / 'workspace').exists()


def test_library_and_paper_updates_and_refollow_keep_saved_paper_facts(tmp_path):
    from allfold.models import ExternalIds
    from allfold.persistence.paper_models import PaperMetadata
    from allfold.persistence.paper_repository import PaperRepository
    from library_helpers import read_paper, seed_body, seed_paper
    from settings_api_helpers import registry
    from test_cover_authority import image_data
    from test_settings_autosave import patch_body

    config, workspace = write_valid_config(tmp_path)
    registry(tmp_path, [('Biometrics', '0006-341X', '1541-0420', 'Wiley', 'SCIE', None)])
    journal = JournalConfig(name='Biometrics', issn='0006-341X', eissn='1541-0420')
    seed_library(config, journal)
    body = workspace / 'Documents/kept.pdf'
    body.parent.mkdir(parents=True)
    content = b'%PDF-isolated-fixture'
    body.write_bytes(content)
    with PaperRepository.create(workspace) as repository:
        paper = seed_paper(repository, direct_ids=ExternalIds(doi='10.5555/source-change'),
            metadata=PaperMetadata(title='Saved article', journal='Biometrics',
                                   journal_issns=('1541-0420',), abstract='Saved abstract'))
        saved_paper = seed_body(repository, paper.token, 'Documents/kept.pdf', size_bytes=len(content))

    app = create_app(config, electron_bridge=OfflineBridge())
    origin = 'http://127.0.0.1:18767'
    with TestClient(app, base_url=origin) as client, client.websocket_connect(
            'ws://127.0.0.1:18767/api/business/ws', headers={'origin': origin}) as socket:
        socket.send_json({'type': 'auth', **client.get('/api/business/bootstrap').json()})
        ready = socket.receive_json()

        def changes_before(resource):
            marker = {'domain': 'history', 'resource': resource}
            app.state.business_changes.publish(**marker)
            changes = []
            while marker not in changes:
                frame = socket.receive_json()
                assert frame['type'] == 'changed' and frame['context'] == ready['context']
                changes.extend(frame['changes'])
            return changes

        settings = client.get('/api/ui/settings?accepted=true').json()
        endpoint = '/api/ui/settings/autosave'
        view = client.get('/api/ui/workspace').json()
        assert view['papers'][0]['journal_key'] == journal.key
        settings = client.post(endpoint, json=patch_body(settings, groups=['New group'])).json()
        assert settings['saved']
        changes = changes_before('classifications')
        assert {'domain': 'library'} in changes and {'domain': 'workspace-structure'} not in changes
        assert client.get('/api/ui/library').json()['library']['groups'] == ['New group']

        cover_endpoint = f'/api/ui/library/covers/{journal.key}'
        result = client.post(cover_endpoint + '/upload', data={'csrf_token': settings['csrf_token']},
                             files={'file': ('synthetic.png', image_data(), 'image/png')})
        assert result.json()['ok']
        changes = changes_before('cover')
        assert {'domain': 'library-cover-image', 'resource': journal.key} in changes
        assert {'domain': 'workspace-structure'} not in changes
        assert client.get('/api/ui/library').json()['covers'][journal.key]['state'] == 'Uploaded'

        row, = settings['values']['library']['journals']
        for rows, expected in (([], None), ([row], journal.key)):
            settings = client.post(endpoint, json=patch_body(settings, journals=rows)).json()
            assert settings['saved']
            changes = changes_before('follow' if rows else 'unfollow')
            assert {'domain': 'library'} in changes and {'domain': 'workspace-structure'} in changes
            current = client.get('/api/ui/workspace').json()
            assert current['workspace_id'] == view['workspace_id'] and current['revision'] == view['revision']
            assert current['papers'][0] == {**view['papers'][0], 'journal_key': expected,
                                           'observation': current['papers'][0]['observation']}
            assert current['papers'][0]['status'] == 'downloaded'
            assert read_paper(workspace, paper.id) == saved_paper
            assert body.read_bytes() == content

        library_before = client.get('/api/ui/library').json()
        result = client.post(f'/api/ui/papers/{paper.id}/reject',
                             json={'csrf_token': settings['csrf_token'], 'workspace_id': view['workspace_id']})
        assert result.status_code == 200
        changes = changes_before('paper')
        assert {'domain': 'paper', 'resource': str(paper.id)} in changes
        assert {'domain': 'library'} not in changes
        assert client.get('/api/ui/library').json() == library_before
