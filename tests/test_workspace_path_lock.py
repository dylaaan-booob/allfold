import os
import subprocess
import sys
from pathlib import Path

import pytest

from allfold.persistence import safe_write
from allfold.persistence.safe_write import (
    ContentChangedError, WorkspaceBusyError, workspace_lock_key, workspace_operation_lock,
    workspace_path_lock, workspace_path_locks,
)


@pytest.fixture(autouse=True)
def isolated_lock_directory(tmp_path, monkeypatch):
    # The fixtures do not use the live application's per-user lock directory.
    monkeypatch.setattr(safe_write, '_WORKSPACE_LOCK_BASE', tmp_path.resolve())


def lock_in_child(root, path, *, create=False):
    check = subprocess.run([sys.executable, '-c', """
import sys
from pathlib import Path
from allfold.persistence import safe_write

safe_write._WORKSPACE_LOCK_BASE = Path(sys.argv[1])
path = Path(sys.argv[2])
lock = (safe_write.workspace_operation_lock(path, create=True) if sys.argv[3] == 'create'
        else safe_write.workspace_path_lock(path))
try:
    with lock:
        print('owned')
except safe_write.WorkspaceBusyError:
    print('busy')
""", str(root), str(path), 'create' if create else 'read'], check=True, capture_output=True,
        text=True, timeout=10)
    return check.stdout.strip()


def test_equivalent_spellings_contend_during_creation_and_detachment(tmp_path):
    root = tmp_path.resolve()
    workspace = root / 'Café 论文' / 'Workspace'
    alias = root / 'CAFE\u0301 论文' / 'workspace'
    with workspace_path_lock(workspace):
        with pytest.raises(WorkspaceBusyError), workspace_path_lock(alias):
            pass
        workspace.mkdir(parents=True)
        if alias.exists():
            assert alias.samefile(workspace)
        assert lock_in_child(root, alias) == 'busy'
        workspace.rename(root / 'detached')
        assert not alias.exists()
        with pytest.raises(WorkspaceBusyError), workspace_path_lock(alias):
            pass
    with workspace_path_lock(alias):
        pass


def test_filesystem_case_alias_missing_from_python_casefold_uses_one_physical_lock(tmp_path):
    root = tmp_path.resolve()
    workspace = root / '\ua7cb Research'
    alias = root / '\u0264 Research'
    workspace.mkdir()
    if not alias.exists() or not alias.samefile(workspace) or workspace_lock_key(workspace) == workspace_lock_key(alias):
        pytest.skip('Local filesystem has no equivalent spelling beyond Python case folding in this fixture')

    with workspace_path_lock(workspace):
        assert lock_in_child(root, alias) == 'busy'
    with workspace_path_locks((workspace, alias)):
        assert lock_in_child(root, alias) == 'busy'


def test_managed_creation_and_detachment_guard_the_missing_name_across_processes(tmp_path):
    root = tmp_path.resolve()
    workspace = root / '\ua7cb Research' / 'Workspace'
    alias = root / '\u0264 Research' / 'Workspace'

    def prepare(_directory):
        # The root exists for the first time and had no physical lock at entry.
        assert lock_in_child(root, alias, create=True) == 'busy'

    with workspace_operation_lock(workspace, create=True, require_absent=True, prepare_directory=prepare):
        pass
    with workspace_path_lock(workspace, namespace_change=True):
        workspace.rename(root / 'detached')
        assert not alias.exists()
        assert lock_in_child(root, alias, create=True) == 'busy'
        assert not alias.exists()
    assert lock_in_child(root, alias, create=True) == 'owned'


def test_distinct_existing_workspaces_can_hold_ordinary_locks_concurrently(tmp_path):
    root = tmp_path.resolve()
    first = root / 'first'
    second = root / 'second'
    first.mkdir()
    second.mkdir()
    with workspace_operation_lock(first):
        assert lock_in_child(root, second) == 'owned'


def test_managed_creation_can_proceed_in_unrelated_parent_directories(tmp_path):
    root = tmp_path.resolve()
    first = root / 'first'
    second = root / 'second'
    first.mkdir()
    second.mkdir()
    with workspace_operation_lock(first / 'new', create=True, require_absent=True):
        assert lock_in_child(root, second / 'new', create=True) == 'owned'


def test_workspace_lock_refuses_to_remove_traversal_from_the_requested_path(tmp_path):
    nominal = tmp_path.resolve() / 'workspace'
    with pytest.raises(ValueError, match='traversal'), workspace_path_lock(nominal / '..' / 'other'):
        pass


def test_root_spelling_cannot_create_a_second_lock(tmp_path):
    workspace = tmp_path.resolve() / 'workspace'
    alternate_root = Path('/' + str(workspace))
    with workspace_path_lock(workspace):
        with pytest.raises(WorkspaceBusyError), workspace_path_lock(alternate_root):
            pass


def test_absent_workspace_is_created_exclusively_and_prepared_before_its_internal_lock(tmp_path):
    workspace = tmp_path.resolve() / 'new' / 'workspace'
    prepared = []

    def prepare(directory):
        assert os.listdir(directory) == []
        prepared.append(os.fstat(directory).st_ino)

    with workspace_operation_lock(workspace, create=True, require_absent=True,
                                  prepare_directory=prepare) as lock:
        assert prepared == [lock.identity[1]]
        assert (workspace / '.allfold-operation.lock').is_file()

    replacement = tmp_path.resolve() / 'replacement'
    workspace.rename(replacement)
    workspace.mkdir()
    with pytest.raises(ContentChangedError), workspace_operation_lock(
        workspace, create=True, require_absent=True, prepare_directory=prepare,
    ):
        pass
    assert list(workspace.iterdir()) == []
    assert prepared == [lock.identity[1]]


def test_creation_does_not_revive_a_removed_workspace_bound_to_an_inode(tmp_path):
    workspace = tmp_path.resolve() / 'workspace'
    workspace.mkdir()
    original = workspace.stat()
    workspace.rmdir()

    with pytest.raises(FileNotFoundError), workspace_operation_lock(
        workspace, create=True, expected_identity=(original.st_dev, original.st_ino),
    ):
        pass
    assert not workspace.exists()


def test_creation_refuses_a_substituted_ancestor_of_an_absent_workspace(tmp_path):
    root = tmp_path.resolve() / 'parent'
    root.mkdir()
    parent = root.stat()
    workspace = root / 'new' / 'workspace'
    expected_ancestor = ((parent.st_dev, parent.st_ino), ('new', 'workspace'))
    root.rename(root.with_name('original'))
    root.mkdir()

    with pytest.raises(ContentChangedError, match='parent directory changed'), workspace_operation_lock(
        workspace, create=True, require_absent=True, expected_ancestor=expected_ancestor,
    ):
        pass
    assert list(root.iterdir()) == []
