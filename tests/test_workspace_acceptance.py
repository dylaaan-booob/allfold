"""Workspace selection and configuration acceptance through the local API."""

from contextlib import closing
import sqlite3
import unicodedata

from fastapi.testclient import TestClient
import pytest
import yaml

from allfold.application.run_commit import capture_run_workspace
from allfold.models import ExternalIds
from allfold.persistence.paper_models import PaperMetadata
from allfold.persistence.paper_repository import PaperRepository
from allfold.web.app import create_app
from allfold.web.business_state import CONTEXT_HEADER
from electron_test_helpers import OfflineBridge
from library_helpers import seed_uncollected_paper
from safety_config_helpers import current_library
from settings_api_helpers import form


def _config(tmp_path):
    state = tmp_path / 'configuration'
    state.mkdir()
    return current_library(state)[0]


def _open(config, **kwargs):
    app = create_app(config, electron_bridge=OfflineBridge(), **kwargs)
    return app, TestClient(app, base_url='http://localhost')


def _save(client, value):
    state = client.get('/api/ui/settings').json()
    return client.post('/settings/save', data=form(state) | {'output_dir': str(value)})


@pytest.mark.parametrize('existing_empty', [False, True])
def test_external_settings_switch_and_restart(tmp_path, monkeypatch, existing_empty):
    config = _config(tmp_path)
    old = config.parent / 'workspace'
    old.mkdir()
    with PaperRepository.create(old) as library:
        seed_uncollected_paper(library, old, direct_ids=ExternalIds(doi='10.5555/old'),
                               metadata=PaperMetadata(title='Original Workspace'))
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
        saved = _save(client, external)
        assert saved.json()['saved'], saved.text
        assert saved.headers[CONTEXT_HEADER] != prior.headers[CONTEXT_HEADER]
        if existing_empty:
            assert list(external.iterdir()) == []
        else:
            assert not external.exists()
        assert not client.get('/api/ui/workspace').json()['initialized']
        assert (old / 'papers.sqlite').read_bytes() == before and body.read_bytes() == b'%PDF-local'
        with capture_run_workspace(config, inputs=app.state.workspace_tasks.capture_inputs()) as run:
            assert run.config.output_dir == external
            workspace_id = str(run.workspace_id)
        assert client.get('/api/ui/workspace').json()['workspace_id'] == workspace_id

    restarted, client = _open(config)
    with client:
        assert client.get('/api/ui/workspace').json()['workspace_id'] == workspace_id
        assert restarted.state.workspace_tasks.current().workspace == external
        assert client.get('/api/ui/settings/reset-preview').json()['reset_plan']['workspace'] == str(external)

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
        assert client.post('/api/ui/run', json={'csrf_token': token}).status_code == 409
        assert app.state.workspace_tasks.accepted.config.output_dir == config.parent / 'workspace'

    restarted, client = _open(config, native_state_paths=(protected,))
    with client:
        assert restarted.state.workspace_tasks.peek() is None
        assert client.get('/api/ui/workspace').status_code == 409
    after = {p.name: p.read_bytes() for p in target.iterdir() if p.is_file()} if target.is_dir() else {}
    assert before == after
