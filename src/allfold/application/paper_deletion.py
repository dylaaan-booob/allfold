"""Preview and execute confirmed Workspace and unreferenced Paper deletion."""
from concurrent.futures import CancelledError
from dataclasses import dataclass, field
import secrets
from typing import Literal
from uuid import UUID

from allfold.persistence.paper_database import UnsafePaperDatabase
from allfold.persistence.paper_deletion_files import ManagedPaperDeletionFiles, PaperDirectory
from allfold.persistence.paper_models import ResearchWorkspace
from allfold.persistence.paper_repository import InvalidPaperState, PaperStorageError, StaleWriteError, WorkspaceNotFoundError


Disposition = Literal['trash', 'permanent']


@dataclass(frozen=True)
class _Preview:
    token: str = field(repr=False)
    repository_id: UUID
    database_identity: tuple
    workspace: ResearchWorkspace | None
    papers: dict[UUID, PaperDirectory | None]


class PaperDeletion:
    def __init__(self, host, browser_lock, *, on_workspace_deleted):
        self.host = host
        self.browser_lock = browser_lock
        self._on_workspace_deleted = on_workspace_deleted
        self._preview = None

    def preview(self, repository_id, workspace_id, verify_context):
        with self.host.settings_lock:
            verify_context()
            with self.host.research_repository(read_only=True, expected_repository_id=repository_id) as repository:
                workspace, paper_ids = repository.deletion_targets(workspace_id)
                database_identity = repository.database_identity
                files = ManagedPaperDeletionFiles(repository.workspace, database_identity[0])
        estimated_bytes = unavailable = 0
        papers = {}
        for paper_id in paper_ids:
            try:
                papers[paper_id], size = files.estimate(paper_id)
                estimated_bytes += size
            except (OSError, UnsafePaperDatabase, RecursionError):
                papers[paper_id] = None
                unavailable += 1
        token = secrets.token_urlsafe(32)
        with self.host.settings_lock:
            verify_context()
            self._preview = _Preview(token, repository_id, database_identity, workspace, papers)
        return dict(repository_id=repository_id, workspace=workspace, confirmation_token=token,
                    paper_count=len(papers), estimated_bytes=estimated_bytes, unavailable_directories=unavailable)

    def confirm(self, repository_id, token, disposition: Disposition, verify_context):
        owner = change = None
        deleted_workspace = None
        try:
            with self.host.settings_lock:
                verify_context()
                preview = self._preview
                if (preview is None or preview.repository_id != repository_id
                        or not secrets.compare_digest(preview.token, token)):
                    raise StaleWriteError('Deletion confirmation is no longer current. Review deletion again.')
                self._preview = None
                owner = self.browser_lock.acquire('paper-deletion')
                if owner is None:
                    raise InvalidPaperState('A Browser workflow still owns resources. Wait before reviewing deletion again.')
                change = self.host.begin_change(require_idle=True)
            self.host.drain_change(change)
            with self.host.idle_repository(change, repository_id=repository_id,
                                           database_identity=preview.database_identity) as repository:
                self._confirm_targets(repository, preview)
                deleted_workspace = preview.workspace
                return self._dispose_papers(repository, preview, disposition, change.registry)
        finally:
            with self.host.settings_lock:
                if deleted_workspace is not None:
                    self._on_workspace_deleted(preview.database_identity, repository_id, deleted_workspace.id)
                if change is not None:
                    self.host.finish_change(change)
                if owner is not None:
                    self.browser_lock.release(owner)

    @staticmethod
    def _confirm_targets(repository, preview):
        paper_ids = tuple(preview.papers)
        if preview.workspace is None:
            if repository.deletion_targets(None)[1] != paper_ids:
                raise StaleWriteError('Unreferenced Papers changed. Review deletion again.')
        else:
            try:
                repository.delete_removed_workspace(preview.workspace, paper_ids)
            except WorkspaceNotFoundError as error:
                raise StaleWriteError('Workspace changed. Review deletion again.') from error

    def _dispose_papers(self, repository, preview, disposition, registry):
        files = ManagedPaperDeletionFiles(repository.workspace, repository.database_identity[0])
        def move_to_trash(paper_id, root, directories):
            self._trash(repository.repository_id, paper_id, root, directories)

        trash = move_to_trash if disposition == 'trash' else None
        deleted, failures = [], []
        for paper_id, target in preview.papers.items():
            try:
                repository.require_unreferenced_paper(paper_id)
                if target is None:
                    raise UnsafePaperDatabase('The Paper directory could not be checked. Check access and review again.')
                files.dispose(paper_id, target, trash=trash)
                repository.delete_unreferenced_paper(paper_id)
                if registry is not None:
                    registry.forget_paper(paper_id)
                deleted.append(paper_id)
            except (UnsafePaperDatabase, _TrashFailure, InvalidPaperState) as error:
                failures.append(dict(paper_id=paper_id, message=str(error)))
            except (OSError, RecursionError):
                failures.append(dict(paper_id=paper_id, message='The Paper directory could not be disposed of.'))
            except PaperStorageError:
                failures.append(dict(paper_id=paper_id, message='The Paper record could not be deleted.'))
        return dict(repository_id=repository.repository_id, workspace_deleted=preview.workspace is not None,
                    deleted_paper_ids=deleted, failures=failures)

    def _trash(self, repository_id, paper_id, root, directories):
        bridge = self.host.bridge
        try:
            if bridge is None or not bridge.connected:
                raise _TrashFailure('The system Trash requires the connected desktop application.')
            result = bridge.execute('trash_paper_directory', dict(workspace_root=str(root), repository_id=str(repository_id),
                paper_id=str(paper_id), directories=directories)).result()
            if not isinstance(result, dict) or result.get('ok') is not True:
                raise _TrashFailure('The system Trash could not accept the Paper directory.')
        except (OSError, RuntimeError, ValueError, CancelledError) as error:
            raise _TrashFailure('The system Trash could not accept the Paper directory.') from error


class _TrashFailure(Exception):
    pass
