"""Repository paths and Research Workspace lifecycle through the local API."""

from contextlib import closing
import sqlite3
import unicodedata
from uuid import UUID

from fastapi.testclient import TestClient
import pytest
import yaml

from allfold.models import ExternalIds
from allfold.persistence.paper_models import PaperMetadata
from allfold.persistence.paper_repository import InvalidPaperState, PaperRepository, UnsafePaperDatabase
from allfold.web.app import create_app
from allfold.web.business_state import CONTEXT_HEADER
from electron_test_helpers import OfflineBridge
from safety_config_helpers import current_library
from settings_api_helpers import form, retired_repository


def _config(tmp_path):
    state = tmp_path / 'configuration'
    state.mkdir()
    return current_library(state)[0]


def _open(config, **kwargs):
    app = create_app(config, electron_bridge=OfflineBridge(), diagnostics_root=config.parent / 'diagnostics', **kwargs)
    return app, TestClient(app, base_url='http://localhost')


@pytest.fixture(autouse=True)
def _isolate_locks(tmp_path, monkeypatch):
    monkeypatch.setattr('allfold.persistence.safe_write._WORKSPACE_LOCK_BASE', tmp_path)


def _save(client, value):
    state = client.get('/api/ui/settings').json()
    return client.post('/settings/save', data=form(state) | {'output_dir': str(value)})

def _research(client, *, name=None, workspace_id=None, action=None, repository_id=None, headers=None):
    scope = client.get('/api/ui/workspace')
    values = {'csrf_token': scope.json().get('csrf_token') or client.app.state.csrf_token,
              'repository_id': repository_id if repository_id is not None else scope.json().get('repository_id')}
    if name is not None:
        values['name'] = name
    path = '/api/research/workspaces'
    if workspace_id is not None:
        path += f'/{workspace_id}/{action}'
    return client.post(path, json=values, headers=headers or {CONTEXT_HEADER: scope.headers[CONTEXT_HEADER]})


@pytest.mark.parametrize('existing_empty', [False, True])
def test_external_settings_switch_and_restart(tmp_path, monkeypatch, existing_empty):
    config = _config(tmp_path)
    old = config.parent / 'workspace'
    old.mkdir()
    with PaperRepository.create(old) as library:
        workspace = library.create_workspace('Existing topic')
        library.admit_paper(workspace.id, direct_ids=ExternalIds(doi='10.5555/old'),
                            metadata=PaperMetadata(title='Existing shared Paper'))
        original_repository_id = str(library.repository_id)
    body = old / 'Documents' / 'old.pdf'
    body.parent.mkdir(exist_ok=True)
    body.write_bytes(b'%PDF-local')
    external = tmp_path / 'Café 外部 论文'
    if existing_empty:
        external.mkdir()
    monkeypatch.chdir(tmp_path.parent)

    app, client = _open(config)
    with client:
        before = (old / 'papers.sqlite').read_bytes()
        prior = client.get('/api/ui/workspace')
        old_authority = app.state.workspace_tasks.capture_inputs()
        assert prior.json()['repository_id'] == original_repository_id
        saved = _save(client, external)
        assert saved.json()['saved'], saved.text
        assert saved.headers[CONTEXT_HEADER] != prior.headers[CONTEXT_HEADER]
        if existing_empty:
            assert list(external.iterdir()) == []
        else:
            assert not external.exists()
        assert not client.get('/api/ui/workspace').json()['initialized']
        assert (old / 'papers.sqlite').read_bytes() == before and body.read_bytes() == b'%PDF-local'
        with pytest.raises(InvalidPaperState):
            old_authority.verify()
        stale = _research(client, name='Stale topic', repository_id=original_repository_id,
                          headers={CONTEXT_HEADER: prior.headers[CONTEXT_HEADER]})
        assert stale.status_code == 409
        created = _research(client, name='New topic')
        assert created.status_code in {200, 201}, created.text
        repository_id = created.json()['repository_id']
        assert repository_id != original_repository_id
        assert client.get('/api/ui/workspace').json()['repository_id'] == repository_id

    restarted, client = _open(config)
    with client:
        assert client.get('/api/ui/workspace').json()['repository_id'] == repository_id
        assert restarted.state.workspace_tasks.current().workspace == external
        assert client.get('/api/ui/settings').json()['values']['output_dir'] == str(external)
        stale = _research(client, name='Wrong repository', repository_id=original_repository_id)
        assert stale.status_code == 409
        after = client.get('/api/research/workspaces').json()
        assert [item['name'] for item in after['workspaces']] == ['New topic']

        # On filesystems where the spelling is an alias rather than a different
        # directory, saving it keeps the original business context and binding.
        alias = external.with_name(unicodedata.normalize('NFD', external.name).lower())
        if alias.exists() and alias.samefile(external):
            before = client.get('/api/ui/workspace')
            saved = _save(client, alias)
            assert saved.json()['saved'], saved.text
            assert saved.headers[CONTEXT_HEADER] == before.headers[CONTEXT_HEADER]
            assert restarted.state.workspace_tasks.current().workspace == external


@pytest.mark.parametrize('kind', ['file', 'symlink', 'traversal', 'nonempty', 'foreign_wal', 'native'])
def test_unsafe_path_refused_at_save_reload_task_and_startup(tmp_path, kind):
    config = _config(tmp_path)
    target = tmp_path / 'external target'
    protected = tmp_path / 'native profile'
    protected.mkdir()
    if kind == 'file':
        target.write_bytes(b'sentinel')
    elif kind == 'symlink':
        target.symlink_to(protected, target_is_directory=True)
    elif kind == 'traversal':
        target.mkdir()
        target = target / '..' / 'absent'
    elif kind in ('nonempty', 'foreign_wal'):
        target.mkdir()
        if kind == 'nonempty':
            (target / 'ordinary.txt').write_bytes(b'Keep me')
        else:
            with closing(sqlite3.connect(target / 'papers.sqlite')) as database:
                assert database.execute('PRAGMA journal_mode=WAL').fetchone() == ('wal',)
                database.execute('CREATE TABLE ordinary (value)')
    else:
        target = protected / 'cache'
        target.mkdir()

    before = {p.name: p.read_bytes() for p in target.iterdir() if p.is_file()} if target.is_dir() else {}
    original = config.read_bytes()
    app, client = _open(config, native_state_paths=(protected,))
    with client:
        refused = _save(client, target)
        assert not refused.json()['saved'], refused.text
        assert config.read_bytes() == original
        assert app.state.workspace_tasks.accepted.config.output_dir == config.parent / 'workspace'
        raw = yaml.safe_load(original)
        raw['output_dir'] = str(target)
        config.write_text(yaml.safe_dump(raw, allow_unicode=True))
        token = app.state.csrf_token
        assert not client.post('/settings/reload', data={
            'csrf_token': token, 'reload_step': 'confirm', 'reload_word': 'RELOAD'}).json()['saved']
        assert _research(client, name='Unsafe path must refuse admission').status_code == 409
        assert app.state.workspace_tasks.accepted.config.output_dir == config.parent / 'workspace'

    restarted, client = _open(config, native_state_paths=(protected,))
    with client:
        assert restarted.state.workspace_tasks.peek() is None
        assert client.get('/api/ui/workspace').status_code == 409
    after = {p.name: p.read_bytes() for p in target.iterdir() if p.is_file()} if target.is_dir() else {}
    assert before == after


def test_explicit_save_repairs_an_external_file_edit_without_adopting_it(tmp_path):
    config = _config(tmp_path)
    file = tmp_path / 'ordinary file'
    file.write_bytes(b'Keep me')
    app, client = _open(config)
    with client:
        raw = yaml.safe_load(config.read_text())
        raw['output_dir'] = str(file)
        config.write_text(yaml.safe_dump(raw))
        new = tmp_path / 'New dedicated Workspace'
        assert _save(client, new).json()['saved']
        assert app.state.workspace_tasks.accepted.config.output_dir == new
        assert not new.exists()
        assert file.read_bytes() == b'Keep me'


def test_initialization_cannot_follow_a_replaced_parent(tmp_path):
    config = _config(tmp_path)
    parent = tmp_path / 'parent'
    parent.mkdir()
    raw = yaml.safe_load(config.read_text())
    workspace = parent / 'missing'
    raw['output_dir'] = str(workspace)
    config.write_text(yaml.safe_dump(raw))
    app, client = _open(config)
    with client:
        before = app.state.workspace_tasks.accepted
        parent.rename(parent.with_name('retired'))
        parent.mkdir()
        response = _research(client, name='Refused')
        assert response.status_code == 409
        assert app.state.workspace_tasks.accepted is before
        assert not workspace.exists()


def test_protected_native_directory_rejects_os_equivalent_spelling(tmp_path):
    config = _config(tmp_path)
    native = tmp_path / 'native-\u1c89'
    native.mkdir()
    alias = tmp_path / 'native-\u1c8a'
    if not alias.exists() or not alias.samefile(native):
        pytest.skip('Filesystem does not alias these Unicode spellings')
    app, client = _open(config, native_state_paths=(native,))
    with client:
        for target in (alias, alias / 'missing'):
            assert not _save(client, target).json()['saved']
        assert app.state.workspace_tasks.accepted.config.output_dir == config.parent / 'workspace'
        assert not list(native.iterdir())


def test_failed_initialization_preserves_files_and_allows_selecting_a_safe_location(tmp_path, monkeypatch):
    config = _config(tmp_path)
    workspace = tmp_path / 'Repository with a failed initialization'
    app, client = _open(config)

    def fail(*_args, **_kwargs):
        raise OSError('fixture database creation failed')

    with client:
        assert _save(client, workspace).json()['saved']
        with monkeypatch.context() as fault:
            fault.setattr(PaperRepository, 'create', fail)
            response = _research(client, name='Cannot complete')
            assert response.status_code == 409
        assert workspace.is_dir()
        assert not (workspace / 'papers.sqlite').exists()
        assert client.post('/settings/workspace-reset', data={'csrf_token': app.state.csrf_token}).status_code == 404

        new = tmp_path / 'New safe Repository'
        assert _save(client, new).json()['saved']
        assert _research(client, name='Created in new Repository').status_code in {200, 201}
        assert (new / 'papers.sqlite').is_file()
        assert workspace.is_dir()


def test_explicit_rebuild_keeps_the_path_and_other_files(tmp_path):
    config = _config(tmp_path)
    root = config.parent / 'workspace'
    retired_id, original = retired_repository(root)
    unrelated = root / 'Documents' / f'{UUID(int=1)}.pdf'
    unrelated.write_bytes(b'Independent file, even though the name looks managed')
    sibling = root / 'personal.txt'
    sibling.write_text('Other work')
    yaml_before = config.read_bytes()
    app, client = _open(config)
    with client:
        blocked = client.get('/api/ui/workspace')
        assert blocked.status_code == 409 and original.exists()
        assert client.get('/api/ui/settings').json()['repository_rebuildable']
        preview = client.get('/api/ui/settings/repository-rebuild').json()
        assert preview['path'] == str(root) and preview['repository_id'] == retired_id
        assert preview['original_count'] == 1 and original.exists()
        submitted = {'csrf_token': app.state.csrf_token, 'rebuild_token': preview['rebuild_token']}
        assert client.post('/api/ui/settings/repository-rebuild', json={**submitted, 'csrf_token': 'invalid'}).status_code == 403

        host = app.state.workspace_tasks
        old_inputs = host.capture_inputs(credentials=False)
        events = []
        def cancel():
            events.append('cancel')
        def wait():
            assert original.exists()  # Storage changes begin after actual release.
            events.append('release')
            owner.release()
        owner = host.register_foreground(old_inputs, cancel=cancel, wait=wait)
        rebuilt = client.post('/api/ui/settings/repository-rebuild', json=submitted)
        assert rebuilt.status_code == 200, rebuilt.text
        assert events == ['cancel', 'release']
        assert rebuilt.headers[CONTEXT_HEADER] != blocked.headers[CONTEXT_HEADER]
        assert rebuilt.json()['repository_id'] != retired_id
        after = client.get('/api/ui/workspace').json()
        assert after['repository_id'] == rebuilt.json()['repository_id']
        assert not client.get('/api/research/workspaces').json()['workspaces']
        assert client.post('/api/ui/settings/repository-rebuild', json=submitted).status_code == 409
        with pytest.raises(InvalidPaperState):
            old_inputs.verify()
    assert config.read_bytes() == yaml_before
    assert not original.exists()
    assert unrelated.read_bytes().startswith(b'Independent file') and sibling.read_text() == 'Other work'
    assert not list(root.glob('.rebuild-*'))


@pytest.mark.parametrize('substitution', ['configuration', 'database', 'original', 'unknown-schema', 'sqlite-sidecar'])
def test_rebuild_refuses_a_target_changed_since_preview(tmp_path, substitution):
    config = _config(tmp_path)
    root = config.parent / 'workspace'
    _, original = retired_repository(root)
    app, client = _open(config)
    with client:
        proof = client.get('/api/ui/settings/repository-rebuild').json()['rebuild_token']
        path = root / 'papers.sqlite'
        if substitution == 'configuration':
            config.write_text(config.read_text() + '\n# YAML edited during review\n')
        elif substitution == 'database':
            old = path.with_suffix('.old')
            path.rename(old)
            path.write_bytes(old.read_bytes())
        elif substitution == 'original':
            original.rename(original.with_suffix('.moved'))
            original.write_bytes(b'Unrelated replacement')
        elif substitution == 'unknown-schema':
            with closing(sqlite3.connect(path)) as database, database:
                database.execute('CREATE VIEW foreign_structure AS SELECT 1')
        else:
            path.with_name('papers.sqlite-wal').write_bytes(b'Unqualified sidecar')
        before, material_before = path.read_bytes(), original.read_bytes()
        refused = client.post('/api/ui/settings/repository-rebuild',
            json={'csrf_token': app.state.csrf_token, 'rebuild_token': proof})
        assert refused.status_code == 409
        assert path.read_bytes() == before and original.read_bytes() == material_before
        assert not list(root.glob('.rebuild-*'))


@pytest.mark.parametrize('damage', ['ownership', 'unknown-schema', 'broken-reference', 'corruption'])
def test_rebuild_is_unavailable_for_unverified_retired_data(tmp_path, damage):
    config = _config(tmp_path)
    root = config.parent / 'workspace'
    _, original = retired_repository(root)
    path = root / 'papers.sqlite'
    if damage == 'corruption':
        path.write_bytes(b'Invalid SQLite')
    else:
        statement = {
            'ownership': 'PRAGMA application_id = 0',
            'unknown-schema': 'CREATE VIEW foreign_structure AS SELECT 1',
            'broken-reference': 'DELETE FROM paper_core',
        }[damage]
        with closing(sqlite3.connect(path)) as database, database:
            database.execute(statement)
    before = path.read_bytes()
    app, client = _open(config)
    with client:
        assert not client.get('/api/ui/settings').json()['repository_rebuildable']
        assert client.get('/api/ui/workspace').status_code == 409
        assert client.get('/api/ui/settings/repository-rebuild').status_code == 409
        assert client.post('/api/ui/settings/repository-rebuild',
            json={'csrf_token': app.state.csrf_token, 'rebuild_token': 'unapproved'}).status_code == 409
    assert path.read_bytes() == before and original.exists()


def test_rebuild_creation_failure_keeps_retired_repository(tmp_path, monkeypatch):
    from allfold.persistence.paper_database import PaperDatabase

    config = _config(tmp_path)
    root = config.parent / 'workspace'
    _, original = retired_repository(root)
    app, client = _open(config)
    with client:
        token = client.get('/api/ui/settings/repository-rebuild').json()['rebuild_token']
        path = root / 'papers.sqlite'
        before = path.read_bytes()
        def fail(*args, **kwargs):
            raise OSError('fixture rebuild creation failed')
        monkeypatch.setattr(PaperDatabase, '_initialize_schema', fail)
        refused = client.post('/api/ui/settings/repository-rebuild',
            json={'csrf_token': app.state.csrf_token, 'rebuild_token': token})
        assert refused.status_code == 409
        assert path.read_bytes() == before and original.exists()
        assert not list(root.glob('.rebuild-*'))


def test_rebuild_revokes_a_previously_open_writer_on_the_same_inode(tmp_path):
    config = _config(tmp_path)
    root = config.parent / 'workspace'
    retired_id, _ = retired_repository(root)
    physical_identity = tuple((info.st_dev, info.st_ino) for info in
                              (root.stat(), (root / 'papers.sqlite').stat()))
    app, client = _open(config)
    with PaperRepository.open(root, expected_repository_id=UUID(retired_id),
                              expected_database_identity=physical_identity) as stale, client:
        token = client.get('/api/ui/settings/repository-rebuild').json()['rebuild_token']
        rebuilt = client.post('/api/ui/settings/repository-rebuild',
            json={'csrf_token': app.state.csrf_token, 'rebuild_token': token})
        assert rebuilt.status_code == 200, rebuilt.text
        assert (root / 'papers.sqlite').stat().st_ino == physical_identity[1][1]
        with pytest.raises(UnsafePaperDatabase, match='Repository identity changed'):
            stale.create_workspace('Stale writer')
        assert not client.get('/api/research/workspaces').json()['workspaces']


def test_research_lifecycle_has_explicit_targets_and_preserves_global_state(tmp_path):
    config = _config(tmp_path)
    root = config.parent / 'workspace'
    yaml_before = config.read_bytes()
    _, client = _open(config)
    with client:
        context = client.get('/api/ui/workspace').headers[CONTEXT_HEADER]
        assert client.get('/api/research/workspaces').json()['workspaces'] == []
        services_before = client.get('/api/ui/browser-services').json()
        library_before = client.get('/api/ui/library').json()['library']
        assert client.get('/api/ui/settings').json()['values']['output_dir'] == 'workspace'
        assert client.get('/api/login/state').is_success
        assert not root.exists()

        a = _research(client, name='Topic A').json()
        b = _research(client, name='Topic B').json()
        a_id, b_id = a['workspace']['id'], b['workspace']['id']
        repository_id = a['repository_id']
        assert b['repository_id'] == repository_id and a_id != b_id

        ids = ExternalIds(doi='10.5555/lifecycle')
        metadata = PaperMetadata(title='Shared fixture Paper')
        with PaperRepository.open(root) as repository:
            paper = repository.admit_paper(UUID(a_id), direct_ids=ids, metadata=metadata).paper
            assert repository.admit_paper(UUID(b_id), direct_ids=ids, metadata=metadata).paper.id == paper.id

        def assert_members(workspace_id):
            path = f'/api/research/workspaces/{workspace_id}'
            details = client.get(path, params={'repository_id': repository_id}).json()
            assert details['paper_ids'] == [str(paper.id)]

        assert_members(a_id)
        assert_members(b_id)
        assert _research(client, workspace_id=a_id, action='rename', name='Renamed A').json()['workspace']['id'] == a_id
        assert _research(client, workspace_id=a_id, action='delete').json()['workspace']['deleted_at']
        assert _research(client, workspace_id=b_id, action='delete').json()['workspace']['deleted_at']
        assert client.get('/api/ui/workspace').headers[CONTEXT_HEADER] == context
        assert client.get('/api/ui/workspace').json()['papers'][0]['id'] == str(paper.id)
        assert client.get('/api/ui/library').json()['library'] == library_before
        assert client.get('/api/ui/browser-services').json() == services_before

    _, client = _open(config)
    with client:
        listing = client.get('/api/research/workspaces').json()
        assert listing['repository_id'] == repository_id
        assert all(item['deleted_at'] for item in listing['workspaces'])
        restored = _research(client, workspace_id=a_id, action='restore').json()
        assert restored['workspace'] == {'id': a_id, 'name': 'Renamed A', 'deleted_at': None}
        assert_members(a_id)
        assert config.read_bytes() == yaml_before
