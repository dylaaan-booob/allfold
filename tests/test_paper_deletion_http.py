from concurrent.futures import ThreadPoolExecutor
import shutil
from uuid import UUID

from fastapi.testclient import TestClient
import pytest

from allfold.models import ExternalIds
from allfold.persistence.paper_models import LiteratureRef, PaperMetadata, SearchCandidate
from allfold.persistence.paper_repository import PaperRepository
from allfold.web.app import create_app
from allfold.web.business_state import CONTEXT_HEADER
from electron_test_helpers import OfflineBridge, PendingBridge
from library_helpers import seed_body
from test_web_app import write_valid_config


WORKSPACES = '/api/research/workspaces'
DELETION = '/api/papers/deletion'


def connect(app):
    return TestClient(app, base_url='http://localhost')


def bind(client, app):
    snapshot = client.get(WORKSPACES)
    client.headers[CONTEXT_HEADER] = snapshot.headers[CONTEXT_HEADER]
    return dict(repository_id=snapshot.json()['repository_id'], csrf_token=app.state.csrf_token)


def add_paper(repository, workspace, tag):
    return repository.admit_paper(workspace.id, direct_ids=ExternalIds(doi=f'10.5555/{tag}'),
                                  metadata=PaperMetadata(title=tag, abstract='Fixture abstract')).paper


def review(client, request, *, workspace_id=None):
    response = client.post(f'{DELETION}/preview', json=request | dict(workspace_id=workspace_id))
    assert response.status_code == 200, response.text
    return response.json()


def confirm(client, request, plan, disposition='permanent'):
    return client.post(f'{DELETION}/confirm', json=request | {
        'confirmation_token': plan['confirmation_token'], 'disposition': disposition,
    })


def paper_directory(path, paper, contents=b'fixture'):
    directory = path / 'Documents' / str(paper.id)
    nested = directory / 'body' / 'processed'
    nested.mkdir(parents=True)
    (nested / 'leftover.md').write_bytes(contents)
    return directory


@pytest.mark.parametrize('action', ['preview', 'confirm'])
def test_deletion_requires_current_renderer_context(tmp_path, action):
    config, path = write_valid_config(tmp_path)
    path.mkdir()
    with PaperRepository.create(path) as repository:
        workspace = repository.create_workspace('Methods')
        paper = add_paper(repository, workspace, 'unreferenced')
        repository.remove_membership(workspace.id, paper.id)

    app = create_app(config, electron_bridge=OfflineBridge())
    with connect(app) as client:
        request = bind(client, app)
        if action == 'confirm':
            plan = review(client, request)
            request |= dict(confirmation_token=plan['confirmation_token'], disposition='permanent')
        url = f'{DELETION}/{action}'
        context = client.headers.pop(CONTEXT_HEADER)
        missing = client.post(url, json=request)
        assert missing.status_code == 409 and missing.headers[CONTEXT_HEADER] == context
        client.headers[CONTEXT_HEADER] = context
        assert client.post(url, json=request).status_code == 200


def test_removed_workspace_deletes_only_its_final_memberships_and_complete_directories(tmp_path):
    config, path = write_valid_config(tmp_path)
    path.mkdir()
    with PaperRepository.create(path) as repository:
        workspace = repository.create_workspace('Methods')
        retained_by_removed = repository.create_workspace('Evidence')
        retained_by_active = repository.create_workspace('Active')
        exclusive = add_paper(repository, workspace, 'exclusive')
        shared = add_paper(repository, workspace, 'shared')
        active = add_paper(repository, workspace, 'active')
        add_paper(repository, retained_by_removed, 'shared')
        add_paper(repository, retained_by_active, 'active')
        orphan = add_paper(repository, workspace, 'preexisting-orphan')
        repository.remove_membership(workspace.id, orphan.id)
        repository.remove_workspace(retained_by_removed.id)
        exclusive_path = paper_directory(path, exclusive, b'only for this workspace')
        (path / 'fixture.pdf').write_bytes(b'%PDF-jan')
        seed_body(repository, exclusive.token, 'fixture.pdf')
    shared_path = paper_directory(path, shared)
    active_path = paper_directory(path, active)
    orphan_path = paper_directory(path, orphan)
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'keep').write_bytes(b'external')
    (exclusive_path / 'outside').symlink_to(outside, target_is_directory=True)
    downloads = path / 'Documents' / '.downloads'
    downloads.mkdir()
    (downloads / 'keep').write_bytes(b'shared staging')

    app = create_app(config, electron_bridge=OfflineBridge())
    with connect(app) as client:
        request = bind(client, app)
        assert client.post(f'{DELETION}/preview',
                           json=request | dict(workspace_id=str(workspace.id))).status_code == 409
        read_notes = f'{WORKSPACES}/views/read'
        repo = dict(repository_id=request['repository_id'])
        workspace_target = repo | dict(workspace_id=str(workspace.id))
        saved_notes = {}
        for owner, text in ((workspace_target, 'Workspace note'),
                            (repo | dict(paper_id=str(exclusive.id)), 'Exclusive note'),
                            (repo | dict(paper_id=str(shared.id)), 'Retained note')):
            saved = client.post(f'{WORKSPACES}/actions/save-note', json={
                'csrf_token': request['csrf_token'], 'target': owner, 'update': {'revision': 0, 'markdown': text},
            })
            assert saved.status_code == 200
            saved_notes[text] = saved.json()['note']
        assert client.post(f'{WORKSPACES}/{workspace.id}/remove', json=request).status_code == 200
        assert client.get(read_notes, params={'scope': 'workspace_note', **workspace_target}).json()['note'] == saved_notes['Workspace note']
        plan = review(client, request, workspace_id=str(workspace.id))
        assert plan['workspace']['name'] == 'Methods'
        assert plan['paper_count'] == 1
        assert plan['estimated_bytes'] == 31
        assert client.post(f'{WORKSPACES}/{workspace.id}/delete', json=request).status_code == 422

        receipt = confirm(client, request, plan)
        assert receipt.status_code == 200, receipt.text
        assert receipt.json()['deleted_paper_ids'] == [str(exclusive.id)]
        assert receipt.json()['workspace_deleted'] is True
        assert receipt.json()['failures'] == []
        assert confirm(client, request, plan).status_code == 409
        assert client.get(f'{WORKSPACES}/{workspace.id}',
                          params={'repository_id': request['repository_id']}).status_code == 404
        batch = client.get('/api/papers', params={
            'repository_id': request['repository_id'],
            'paper_id': [str(paper.id) for paper in (exclusive, shared, active, orphan)],
        }).json()
        assert batch['missing'] == [str(exclusive.id)]
        assert client.get(read_notes, params={'scope': 'workspace_note', **workspace_target}).status_code == 404
        notes = client.get(read_notes, params={'scope': 'paper_notes', **repo,
                          'paper_ids': [str(exclusive.id), str(shared.id)]}).json()['items']
        assert notes == [{'paper_id': str(exclusive.id), 'note': None},
                         {'paper_id': str(shared.id), 'note': saved_notes['Retained note']}]
        assert not exclusive_path.exists()
        assert shared_path.is_dir() and active_path.is_dir() and orphan_path.is_dir()
        assert (outside / 'keep').read_bytes() == b'external'
        assert (downloads / 'keep').read_bytes() == b'shared staging'
        assert review(client, request)['paper_count'] == 1


def test_trash_failure_fences_writers_and_preserves_paper_for_later_cleanup(tmp_path):
    config, path = write_valid_config(tmp_path)
    path.mkdir()
    with PaperRepository.create(path) as repository:
        workspace = repository.create_workspace('To be removed')
        active = repository.create_workspace('Keep researching')
        paper = add_paper(repository, workspace, 'remember')
        repository.remove_workspace(workspace.id)
    directory = paper_directory(path, paper)

    bridge = PendingBridge()
    app = create_app(config, electron_bridge=bridge)
    with connect(app) as client, ThreadPoolExecutor(max_workers=1) as executor:
        request = bind(client, app)
        owner = app.state.workspace_tasks.register_foreground(
            app.state.workspace_tasks.capture_inputs(credentials=False), cancel=lambda: None, wait=lambda: None)
        try:
            plan = review(client, request, workspace_id=str(workspace.id))
            assert confirm(client, request, plan, disposition='trash').status_code == 409
            assert directory.is_dir() and not bridge.calls
        finally:
            owner.release()

        plan = review(client, request, workspace_id=str(workspace.id))
        pending = executor.submit(confirm, client, request, plan, 'trash')
        try:
            assert bridge.dispatched.wait(3)
            assert bridge.calls[-1][0] == 'trash_paper_directory'
            assert bridge.calls[-1][1]['paper_id'] == str(paper.id)
            assert client.post(f'{WORKSPACES}/{active.id}/rename', json=request | dict(name='Blocked')).status_code == 409
            note_write = client.post(f'{WORKSPACES}/actions/save-note', json={
                'csrf_token': request['csrf_token'],
                'target': {'repository_id': request['repository_id'], 'workspace_id': str(active.id)},
                'update': {'revision': 0, 'markdown': 'Blocked note'},
            })
            assert note_write.status_code == 409
            # The user-facing maintenance gate is closed, while file I/O owns no SQLite transaction.
            with PaperRepository.open(path, timeout=0) as probe:
                probe.validate()
        finally:
            if bridge.future is not None and not bridge.future.done():
                bridge.future.set_result({'ok': False})
        response = pending.result(timeout=3)
        assert response.status_code == 200
        receipt = response.json()
        assert receipt['workspace_deleted'] and receipt['deleted_paper_ids'] == []
        assert receipt['failures'][0]['paper_id'] == str(paper.id)
        assert (directory / 'body' / 'processed' / 'leftover.md').read_bytes() == b'fixture'
        assert client.post(f'{WORKSPACES}/{active.id}/rename', json=request | dict(name='Available')).status_code == 200

        plan = review(client, request)
        assert plan['paper_count'] == 1
        assert confirm(client, request, plan).json()['deleted_paper_ids'] == [str(paper.id)]
        assert not directory.exists()


def test_stale_confirmation_and_replaced_directory_grant_no_new_deletion_authority(tmp_path):
    config, path = write_valid_config(tmp_path)
    path.mkdir()
    with PaperRepository.create(path) as repository:
        workspace = repository.create_workspace('Methods')
        first = add_paper(repository, workspace, 'first')
        later = add_paper(repository, workspace, 'later')
        repository.remove_membership(workspace.id, first.id)
    directory = paper_directory(path, first)
    outside = tmp_path / 'hold'

    app = create_app(config, electron_bridge=OfflineBridge())
    with connect(app) as client:
        request = bind(client, app)
        plan = review(client, request)
        with PaperRepository.open(path) as repository:
            repository.remove_membership(workspace.id, later.id)
        assert confirm(client, request, plan).status_code == 409

        plan = review(client, request)
        directory.rename(outside)
        directory.symlink_to(outside, target_is_directory=True)
        response = confirm(client, request, plan).json()
        assert response['deleted_paper_ids'] == [str(later.id)]
        assert response['failures'][0]['paper_id'] == str(first.id)
        assert (outside / 'body' / 'processed' / 'leftover.md').read_bytes() == b'fixture'
        assert directory.is_symlink()
        assert review(client, request)['unavailable_directories'] == 1
        directory.unlink()
        outside.rename(directory)
        plan = review(client, request)
        shutil.rmtree(directory)
        assert confirm(client, request, plan).json()['deleted_paper_ids'] == [str(first.id)]


def test_directory_replaced_during_disposal_move_returns_to_original_path(tmp_path, monkeypatch):
    from allfold.persistence import paper_deletion_files

    config, path = write_valid_config(tmp_path)
    path.mkdir()
    with PaperRepository.create(path) as repository:
        workspace = repository.create_workspace('Methods')
        paper = add_paper(repository, workspace, 'replaced-during-move')
        repository.remove_membership(workspace.id, paper.id)
    directory = paper_directory(path, paper, b'original files')
    held = tmp_path / 'held'
    replacement = tmp_path / 'replacement'
    replacement.mkdir()
    (replacement / 'keep.txt').write_bytes(b'replacement files')
    move = paper_deletion_files._move_exclusive

    def replace_before_move(source, destination, source_directory, destination_directory):
        if source == directory.name:
            directory.rename(held)
            replacement.rename(directory)
        return move(source, destination, source_directory, destination_directory)

    app = create_app(config, electron_bridge=OfflineBridge())
    with connect(app) as client:
        request = bind(client, app)
        plan = review(client, request)
        monkeypatch.setattr(paper_deletion_files, '_move_exclusive', replace_before_move)
        result = confirm(client, request, plan).json()
        assert result['deleted_paper_ids'] == []
        assert result['failures'][0]['paper_id'] == str(paper.id)
        assert (held / 'body' / 'processed' / 'leftover.md').read_bytes() == b'original files'
        assert (directory / 'keep.txt').read_bytes() == b'replacement files'
        preview = review(client, request)
        assert preview['paper_count'] == 1 and preview['unavailable_directories'] == 0


def test_unreferenced_deletion_preserves_staging_exclusions_and_history_facts(tmp_path):
    config, path = write_valid_config(tmp_path)
    path.mkdir()
    with PaperRepository.create(path) as repository:
        owner = repository.create_workspace('Source')
        review_workspace = repository.create_workspace('History')
        excluded = repository.create_workspace('Excluded')
        paper = add_paper(repository, owner, 'remains-research-fact')
        doi = ExternalIds(doi='10.5555/remains-research-fact')
        query = {'provider': 'pubmed', 'query': 'fixture'}
        search = repository.start_search(review_workspace.id, query)
        repository.save_search_batch(review_workspace.id, search, (
            SearchCandidate(doi, PaperMetadata(title='Staging evidence')),
        ), retrieved_count=6, matched_count=18)
        history = repository.finish_search(review_workspace.id, search, reason='exhausted')
        staged, = repository.list_staging(review_workspace.id)
        assert staged.paper_id == paper.id
        (decision,) = repository.exclude_batch(excluded.id, (LiteratureRef(paper_id=paper.id),))
        assert decision.status == 'excluded'
        repository.remove_membership(owner.id, paper.id)

    app = create_app(config, electron_bridge=OfflineBridge())
    with connect(app) as client:
        request = bind(client, app)
        assert confirm(client, request, review(client, request)).json()['deleted_paper_ids'] == [str(paper.id)]
    with PaperRepository.open(path) as repository:
        assert repository.get_search_history(review_workspace.id, search) == history
        (result,) = repository.list_search_results(review_workspace.id, search)
        assert result.state == 'staging' and result.staging_id == staged.staging_id
        (remaining,) = repository.list_staging(review_workspace.id)
        assert remaining.paper_id is None and remaining.title == 'Staging evidence'
        assert repository.workspace_snapshot(excluded.id)[3][0].id == decision.exclusion_id
        (selected,) = repository.select_batch(review_workspace.id, (LiteratureRef(staging_id=staged.staging_id),))
        assert selected.status == 'selected' and selected.paper_id != paper.id


def test_preview_cannot_authorize_a_replacement_database_with_the_same_repository_uuid(tmp_path):
    config, path = write_valid_config(tmp_path)
    path.mkdir()
    with PaperRepository.create(path) as repository:
        workspace = repository.create_workspace('Methods')
        paper = add_paper(repository, workspace, 'same-uuid')
        repository.remove_membership(workspace.id, paper.id)
    directory = paper_directory(path, paper)
    app = create_app(config, electron_bridge=OfflineBridge())
    with connect(app) as client:
        request = bind(client, app)
        plan = review(client, request)
        database = path / 'papers.sqlite'
        replacement = tmp_path / 'replacement.sqlite'
        shutil.copyfile(database, replacement)
        replacement.replace(database)
        assert confirm(client, request, plan).status_code == 409
        assert directory.is_dir()
        with PaperRepository.open(path) as repository:
            assert str(repository.get(paper.id).repository_id) == request['repository_id']


@pytest.mark.parametrize('replace_public', [False, True], ids=['confirmed', 'require-fresh-preview'])
def test_unreferenced_deletion_can_finish_after_interrupted_disposal_and_body_repair(tmp_path, replace_public):
    config, path = write_valid_config(tmp_path)
    path.mkdir()
    with PaperRepository.create(path) as repository:
        workspace = repository.create_workspace('Methods')
        paper = add_paper(repository, workspace, 'repair-after-disposal')
        repository.remove_membership(workspace.id, paper.id)

    old_bytes, new_bytes = b'interrupted disposal', b'repaired body files'
    directory = paper_directory(path, paper, old_bytes)
    identity = directory.stat()
    disposal = directory.parent / '.paper-deletion'
    disposal.mkdir(mode=0o700)
    slot = disposal / directory.name
    slot.mkdir(mode=0o700)
    staged = slot / f'{directory.name}.{identity.st_dev}-{identity.st_ino}'
    directory.rename(staged)
    assert paper_directory(path, paper, new_bytes) == directory

    app = create_app(config, electron_bridge=OfflineBridge())
    with connect(app) as client:
        request = bind(client, app)
        plan = review(client, request)
        assert plan['paper_count'] == 1 and plan['unavailable_directories'] == 0
        assert plan['estimated_bytes'] == len(old_bytes) + len(new_bytes)
        if replace_public:
            kept = tmp_path / 'kept'
            directory.rename(kept)
            paper_directory(path, paper, b'new generation')
            rejected = confirm(client, request, plan).json()
            assert rejected['deleted_paper_ids'] == [] and rejected['failures'][0]['paper_id'] == str(paper.id)
            assert (staged / 'body' / 'processed' / 'leftover.md').read_bytes() == old_bytes
            assert (kept / 'body' / 'processed' / 'leftover.md').read_bytes() == new_bytes
            plan = review(client, request)
        result = confirm(client, request, plan).json()
        assert result['deleted_paper_ids'] == [str(paper.id)] and result['failures'] == []
        assert not directory.exists() and not slot.exists()
        assert review(client, request)['paper_count'] == 0
