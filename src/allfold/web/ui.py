"""JSON and page adapters for the four-page frontend."""
from __future__ import annotations

from pathlib import Path
import secrets
from typing import Annotated, Literal
from uuid import UUID

from fastapi import FastAPI, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from allfold.application.paper_deletion import Disposition, PaperDeletion
from allfold.application.research import ResearchTarget, WorkspaceName
from allfold.config import ConfigurationError
from allfold.persistence.paper_database import UnsafePaperDatabase
from allfold.persistence.paper_repository import (
    InvalidPaperState, PaperDatabaseBusy, PaperDatabaseMissing, PaperStorageError, StaleWriteError,
    WorkspaceNotFoundError,
)
from allfold.persistence.safe_write import ContentChangedError
from allfold.web.business_state import require_paper_context
from allfold.web.settings_guard import accept_task_configuration


def ui_page() -> FileResponse:
    page = Path(__file__).parent / "static/ui/index.html"
    if not page.is_file():
        raise RuntimeError("UI resources are missing; run npm --prefix electron run setup")
    return FileResponse(page,
                        headers={"Cache-Control": "no-store"})


class _Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    csrf_token: str | None = None


class _CreateWorkspace(_Action):
    repository_id: UUID | None
    name: WorkspaceName


class _WorkspaceAction(_Action):
    repository_id: UUID
    name: WorkspaceName | None = None


class _DeletionPreview(_Action):
    repository_id: UUID
    workspace_id: UUID | None = None


class _DeletionConfirmation(_Action):
    repository_id: UUID
    confirmation_token: str = Field(min_length=43, max_length=43, pattern=r'^[a-zA-Z0-9_-]+$')
    disposition: Disposition


class _BodyQualification(BaseModel):
    model_config = ConfigDict(extra='forbid')
    metadata_generation: StrictInt = Field(ge=1)
    operation_generation: StrictInt = Field(ge=1)
    body_generation: StrictInt = Field(ge=1)
    attempt: StrictInt = Field(ge=0)


class _BodyDownload(_Action):
    repository_id: UUID
    qualification: _BodyQualification | None = None


class _BodyCancel(_BodyDownload):
    task_id: str = Field(min_length=1, max_length=128)
    attempt: StrictInt = Field(ge=1)


class _LocalBody(_Action):
    repository_id: UUID
    body_generation: StrictInt = Field(ge=1)


def install_ui(app: FastAPI, csrf_token: str) -> None:
    deletion = PaperDeletion(app.state.workspace_tasks, app.state.browser_task_lock)

    def valid(body: _Action) -> bool:
        return secrets.compare_digest((body.csrf_token or "").encode(), csrf_token.encode())

    def response(data, status=200):
        return JSONResponse(jsonable_encoder(data), status_code=status,
                            headers={"Cache-Control": "no-store"})

    @app.get('/api/ui/workspace')
    def repository_data():
        try:
            view = app.state.paper_projection.repository()
            repository = view.repository
            # Paper projections already carry JSON values. Avoid re-encoding the
            # whole shared catalogue for an initial/reconnect fetch.
            return JSONResponse(dict(repository_id=str(repository.repository_id) if repository.repository_id else None,
                revision=repository.revision, association_revision=view.association_revision,
                observation=view.observation, initialized=repository.initialized, papers=list(view.papers.values()),
                sources=[dict(key=key, name=name) for key, name in view.sources], csrf_token=csrf_token),
                headers={"Cache-Control": "no-store"})
        except UnsafePaperDatabase as error:
            return response(dict(message=str(error), code='repository_identity_changed', repository_invalidated=True), 409)
        except (ContentChangedError, PaperDatabaseBusy) as error:
            return response({'message': str(error)}, 503)
        except (ConfigurationError, PaperStorageError, OSError) as error:
            return response({'message': str(error)}, 409)

    @app.get('/api/research/workspaces')
    def research_workspaces():
        host = app.state.workspace_tasks
        try:
            with host.research_repository(read_only=True) as repository:
                revision, workspaces = repository.research_snapshot()
                return response(dict(repository_id=repository.repository_id, revision=revision, workspaces=workspaces))
        except PaperDatabaseMissing as error:
            accepted, epoch = host.capture_paper_configuration()
            try:
                if accepted is not None and (accepted.workspace_database is not None or host.has_observed_database(accepted, epoch)):
                    return response({'message': str(error)}, 409)
            except ContentChangedError as error:
                return response({'message': str(error)}, 503)
            return response(dict(repository_id=None, revision=0, workspaces=[]))
        except (ContentChangedError, PaperDatabaseBusy) as error:
            return response({'message': str(error)}, 503)
        except (ConfigurationError, PaperStorageError, OSError) as error:
            return response({'message': str(error)}, 409)

    @app.get('/api/research/workspaces/{workspace_id}')
    def research_workspace(workspace_id: UUID, repository_id: UUID):
        try:
            with app.state.workspace_tasks.research_repository(read_only=True,
                                                               expected_repository_id=repository_id) as repository:
                revision, workspace, papers, exclusions = repository.workspace_snapshot(workspace_id)
                return response(dict(repository_id=repository_id, revision=revision,
                    workspace=workspace, paper_ids=papers, exclusions=exclusions))
        except WorkspaceNotFoundError as error:
            return response({'message': str(error)}, 404)
        except (ContentChangedError, PaperDatabaseBusy) as error:
            return response({'message': str(error)}, 503)
        except (ConfigurationError, PaperStorageError, OSError) as error:
            return response({'message': str(error)}, 409)

    def mutate_workspace(request, body, mutate):
        if not valid(body):
            return response({'message': 'Invalid or missing CSRF token; refresh the page.'}, 403)
        try:
            accept_task_configuration(app)
            with app.state.settings_write_lock:
                require_paper_context(request)
                return response(mutate())
        except WorkspaceNotFoundError as error:
            return response({'message': str(error)}, 404)
        except (ConfigurationError, PaperStorageError, RuntimeError, ValueError, OSError) as error:
            return response({'message': str(error)}, 409)

    @app.post('/api/research/workspaces')
    def create_workspace(request: Request, body: _CreateWorkspace):
        return mutate_workspace(request, body, lambda: app.state.research.create_workspace(body.name, body.repository_id))

    @app.post('/api/research/workspaces/{workspace_id}/{action}')
    def change_workspace(request: Request, workspace_id: UUID, action: Literal['rename', 'remove', 'restore'],
                         body: _WorkspaceAction):
        if (action == 'rename') != (body.name is not None):
            return response({'message': 'Only renaming requires a Workspace name.'}, 422)

        target = ResearchTarget(repository_id=body.repository_id, workspace_id=workspace_id)
        return mutate_workspace(request, body, lambda: app.state.research.change_workspace(target, action, body.name))

    def deletion_request(body, execute):
        if not valid(body):
            return response({'message': 'Invalid or missing CSRF token; refresh the page.'}, 403)
        try:
            accept_task_configuration(app)
            return response(execute())
        except WorkspaceNotFoundError:
            return response({'message': 'Workspace no longer exists.'}, 404)
        except (ConfigurationError, PaperStorageError, RuntimeError, ValueError, OSError) as error:
            return response({'message': str(error)}, 409)

    @app.post('/api/papers/deletion/preview')
    def preview_deletion(request: Request, body: _DeletionPreview):
        return deletion_request(body, lambda: deletion.preview(
            body.repository_id, body.workspace_id, lambda: require_paper_context(request)))

    @app.post('/api/papers/deletion/confirm')
    def confirm_deletion(request: Request, body: _DeletionConfirmation):
        return deletion_request(body, lambda: deletion.confirm(
            body.repository_id, body.confirmation_token, body.disposition, lambda: require_paper_context(request)))

    @app.get('/api/papers')
    def paper_batch(repository_id: UUID, paper_id: Annotated[list[UUID], Query(min_length=1, max_length=64)]):
        if len(set(paper_id)) != len(paper_id):
            return response({'message': 'Duplicate Paper IDs'}, 422)
        try:
            return response(app.state.paper_projection.batch(repository_id, tuple(paper_id)))
        except (UnsafePaperDatabase, PaperDatabaseMissing) as error:
            return response(dict(message=str(error), code='repository_identity_changed', repository_invalidated=True), 409)
        except (ContentChangedError, PaperDatabaseBusy) as error:
            return response({'message': str(error)}, 503)
        except (ConfigurationError, PaperStorageError, OSError) as error:
            return response({'message': str(error)}, 409)

    def paper_response(request, paper_id, repository_id, *, status=200, **receipt):
        try:
            with app.state.settings_write_lock:
                require_paper_context(request)
                payload = app.state.paper_projection.single(paper_id, repository_id)
        except (PaperStorageError, ConfigurationError, ContentChangedError, ValueError, OSError, RuntimeError):
            payload = dict(repository_id=repository_id,
                refresh_error='操作结果已确认，但 Paper 状态读取失败。请刷新状态，无需重复操作。')
        return response(dict(payload, **receipt), status)

    def capture_paper_inputs(request):
        with app.state.settings_write_lock:
            require_paper_context(request)
            return app.state.workspace_tasks.capture_inputs()

    @app.post('/api/papers/{paper_id}/body/download')
    def body_download(request: Request, paper_id: UUID, body: _BodyDownload):
        if not valid(body):
            return response({'message':'Invalid or missing CSRF token; refresh the page.'}, 403)
        try:
            accept_task_configuration(app)
            inputs = capture_paper_inputs(request)
            result = app.state.body_downloads.start(paper_id, body.repository_id, inputs=inputs,
                qualification=body.qualification.model_dump() if body.qualification is not None else None)
            outcome = getattr(result, 'status', 'accepted')
            return paper_response(request, paper_id, body.repository_id, outcome=outcome, warning=getattr(result, 'warning', None),
                **({'status':409, 'message':'PDF 本地操作失败，请刷新状态后重试。'} if getattr(result, 'failed', False) else {}))
        except (StaleWriteError, InvalidPaperState, ConfigurationError, ValueError, RuntimeError):
            return response({'message':'当前 Paper 无法下载，请刷新状态后重试。'}, 409)
        except PaperStorageError:
            return response({'message':'Paper 数据库读写失败；存储恢复后可重新下载。'}, 409)
        except OSError:
            return response({'message':'正文文件无法创建或清理；请检查目标文件与目录权限。'}, 409)

    @app.post('/api/papers/{paper_id}/body/cancel')
    def body_cancel(request: Request, paper_id: UUID, body: _BodyCancel):
        if not valid(body):
            return response({'message':'Invalid or missing CSRF token; refresh the page.'}, 403)
        try:
            inputs = capture_paper_inputs(request)
            accepted = app.state.body_downloads.cancel(paper_id, body.repository_id, body.task_id, body.attempt, inputs=inputs)
        except (ConfigurationError, InvalidPaperState, StaleWriteError, OSError, ValueError):
            accepted = False
        if not accepted:
            return response({'message':'下载任务已变化，请刷新状态。'}, 409)
        return paper_response(request, paper_id, body.repository_id, outcome='cancel_requested')

    @app.post('/api/papers/{paper_id}/body/{action}')
    def local_body(request: Request, paper_id: UUID, action: Literal['open', 'locate'], body: _LocalBody):
        if not valid(body):
            return response({'message':'Invalid or missing CSRF token; refresh the page.'}, 403)
        try:
            accept_task_configuration(app)
            inputs = capture_paper_inputs(request)
            result = app.state.local_body.perform(paper_id, body.repository_id, inputs=inputs,
                action=action, body_generation=body.body_generation)
            return paper_response(request, paper_id, body.repository_id, outcome=result.status, warning=result.warning,
                **({'status':409, 'message':('文件处理已结束，但正文关联未能更新；请明确重试以确认当前文件。'
                    if result.status == 'association_failure' else 'PDF 本地操作失败，原正文关联已保留。')} if result.failed else {}))
        except (StaleWriteError, InvalidPaperState, ConfigurationError, ValueError, RuntimeError):
            return response({'message':'当前 PDF 操作失败，请刷新状态后重试。', 'outcome':'local_failure'}, 409)
        except PaperStorageError:
            return response({'message':'Paper 数据库读写失败，正文关联未能更新。请在存储恢复后重试。', 'outcome':'association_failure'}, 409)
        except OSError:
            return response({'message':'PDF 文件操作失败，请检查文件与目录权限。', 'outcome':'file_failure'}, 409)
