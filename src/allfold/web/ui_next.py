"""JSON and page adapters for the four-page frontend."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import secrets
from typing import Annotated, Literal
from uuid import UUID

from fastapi import FastAPI, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from allfold.application.decisions import apply_paper_action
from allfold.application.journal_covers import cover_details
from allfold.application.workspace import PaperStatus
from allfold.application.journal_lookup import journal_metadata
from allfold.config import ConfigurationError
from allfold.persistence.library_database import UnsafeLibraryPath
from allfold.persistence.paper_repository import InvalidPaperState, LibraryBusyError, LibraryError, LibraryMissingError, StaleWriteError
from allfold.persistence.library_models import RetryToken
from allfold.persistence.safe_write import ContentChangedError
from allfold.application.coordinators.run_coordinator import StartOutcome
from allfold.application.run_projection import preview_run_queries, project_run
from allfold.web.business_state import require_paper_context
from allfold.web.run_presentation import build_run_presentation
from allfold.web.settings_guard import accept_task_configuration


def ui_next_page() -> FileResponse:
    page = Path(__file__).parent / "static/ui_next/index.html"
    if not page.is_file():
        raise RuntimeError("UI resources are missing; run npm --prefix electron run setup")
    return FileResponse(page,
                        headers={"Cache-Control": "no-store"})


class _Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    csrf_token: str | None = None


class _Decision(_Action):
    workspace_id: UUID
    expected_status: PaperStatus | None = None


class _RetryToken(BaseModel):
    model_config = ConfigDict(extra='forbid')
    metadata_generation: StrictInt = Field(ge=1)
    operation_generation: StrictInt = Field(ge=1)


class _CollectionRetry(_Action):
    workspace_id: UUID
    attempt: StrictInt = Field(ge=1)
    token: _RetryToken


class _BodyQualification(BaseModel):
    model_config = ConfigDict(extra='forbid')
    metadata_generation: StrictInt = Field(ge=1)
    operation_generation: StrictInt = Field(ge=1)
    body_generation: StrictInt = Field(ge=1)
    attempt: StrictInt = Field(ge=0)


class _BodyDownload(_Action):
    workspace_id: UUID
    qualification: _BodyQualification | None = None


class _BodyCancel(_BodyDownload):
    task_id: str = Field(min_length=1, max_length=128)
    attempt: StrictInt = Field(ge=1)


class _LocalBody(_Action):
    workspace_id: UUID
    body_generation: StrictInt = Field(ge=1)


def _retry_failure(error):
    if isinstance(error, StaleWriteError):
        return 'stale', 'Paper 或采集 attempt 已变化；请刷新后重试。'
    if isinstance(error, InvalidPaperState):
        return 'ineligible', 'Paper 仍有未结束的工作，或尚不具备重试资格。'
    if isinstance(error, LibraryBusyError):
        return 'storage_busy', 'Paper 数据库正忙；当前写入结束后可重试。'
    if isinstance(error, LibraryError):
        return 'storage_error', 'Paper 数据库读写失败；存储恢复后可重试采集。'
    return 'access_unavailable', '采集所需的配置或访问条件不可用；请检查后重试。'


class _RunStart(_Action):
    enabled_providers: tuple[str, ...] | None = None


class _RunExpression(_Action):
    keyword_expression: str = Field(default="", max_length=20000)


class _RunCancel(_Action):
    task_id: str = Field(min_length=1, max_length=128)


def install_ui_next(app: FastAPI, csrf_token: str) -> None:
    def valid(body: _Action) -> bool:
        return secrets.compare_digest((body.csrf_token or "").encode(), csrf_token.encode())

    def response(data, status=200):
        return JSONResponse(jsonable_encoder(data), status_code=status,
                            headers={"Cache-Control": "no-store"})

    @app.get("/ui-next", include_in_schema=False)
    @app.get("/ui-next/", include_in_schema=False)
    def page():
        return ui_next_page()

    @app.get('/api/ui-next/workspace')
    def workspace_data():
        try:
            view = app.state.paper_projection.workspace()
            workspace = view.library
            journals = workspace.journals
            registry_issues = []
            try:
                metadata = journal_metadata(view.list_path, journals)
            except ConfigurationError as error:
                metadata = {}
                registry_issues.append(str(error))
            catalog = []
            for journal in journals:
                info = metadata.get(journal.key, {})
                entry = dict(key=journal.key, source_type='journal', issn=journal.issn, eissn=journal.eissn,
                    name=journal.name, group=journal.group, labels=list(journal.labels), publisher=info.get('publisher'),
                    sources=info.get('sources', []), service_id=journal.access_service_id,
                    cover=f'/settings/covers/{journal.key}/image',
                    cover_detail=cover_details(view.list_path, journal.key))
                catalog.append(entry)
            papers = list(view.papers.values())
            counts = Counter(paper['status'] for paper in papers)
            active_journals = {paper['journal_key'] or f"unmapped:{paper['conference'] or paper['journal'] or 'Unassigned'}"
                               for paper in papers if paper['status'] == PaperStatus.CANDIDATE}
            return response(dict(workspace_id=workspace.workspace_id, revision=workspace.revision, observation=view.observation,
                initialized=workspace.initialized, papers=papers, journals=catalog, groups=view.groups,
                csrf_token=csrf_token, issues=registry_issues,
                counts=dict(candidates=counts[PaperStatus.CANDIDATE], downloaded=counts[PaperStatus.DOWNLOADED],
                            trash=counts[PaperStatus.TRASH], active_journals=len(active_journals))))
        except UnsafeLibraryPath as error:
            return response(dict(message=str(error), code='workspace_identity_changed', workspace_invalidated=True), 409)
        except (ContentChangedError, LibraryBusyError) as error:
            return response({'message': str(error)}, 503)
        except (ConfigurationError, LibraryError, OSError) as error:
            return response({'message': str(error)}, 409)

    @app.get('/api/papers')
    def paper_batch(workspace_id: UUID, paper_id: Annotated[list[UUID], Query(min_length=1, max_length=64)]):
        if len(set(paper_id)) != len(paper_id):
            return response({'message': 'Duplicate Paper IDs'}, 422)
        try:
            return response(app.state.paper_projection.batch(workspace_id, tuple(paper_id)))
        except (UnsafeLibraryPath, LibraryMissingError) as error:
            return response(dict(message=str(error), code='workspace_identity_changed', workspace_invalidated=True), 409)
        except (ContentChangedError, LibraryBusyError) as error:
            return response({'message': str(error)}, 503)
        except (ConfigurationError, LibraryError, OSError) as error:
            return response({'message': str(error)}, 409)

    def paper_response(request, paper_id, workspace_id, *, status=200, **receipt):
        try:
            with app.state.settings_write_lock:
                require_paper_context(request)
                payload = app.state.paper_projection.single(paper_id, workspace_id)
        except (LibraryError, ConfigurationError, ContentChangedError, ValueError, OSError, RuntimeError):
            payload = dict(workspace_id=workspace_id,
                refresh_error='操作结果已确认，但 Paper 状态读取失败。请刷新状态，无需重复操作。')
        return response(dict(payload, **receipt), status)

    def capture_paper_inputs(request):
        with app.state.settings_write_lock:
            require_paper_context(request)
            return app.state.workspace_tasks.capture_inputs()

    @app.post('/api/ui-next/papers/{paper_id}/{action}')
    def decision(request: Request, paper_id: UUID, action: Literal['reject', 'restore', 'clear-metadata', 'unexclude'],
                 body: _Decision):
        if not valid(body):
            return response({'message': 'Invalid or missing CSRF token; refresh the page.'}, 403)
        try:
            accept_task_configuration(app)
            with app.state.settings_write_lock, app.state.reset_lock:
                require_paper_context(request)
                inputs = app.state.workspace_tasks.capture_inputs()
                config = inputs.config
                registry = app.state.workspace_tasks.current(inputs=inputs)
                result = apply_paper_action(config.output_dir, body.workspace_id, paper_id, action,
                    expected_status=body.expected_status,
                    workspace_registry=registry, cancel=False)
            result.signal_cancellation()
            return paper_response(request, paper_id, body.workspace_id, outcome=action)
        except (ConfigurationError, ContentChangedError, LibraryError, ValueError, OSError, RuntimeError) as error:
            return response({'message': str(error)}, 409)

    @app.post('/api/papers/{paper_id}/body/download')
    def body_download(request: Request, paper_id: UUID, body: _BodyDownload):
        if not valid(body):
            return response({'message':'Invalid or missing CSRF token; refresh the page.'}, 403)
        try:
            accept_task_configuration(app)
            inputs = capture_paper_inputs(request)
            result = app.state.body_downloads.start(paper_id, body.workspace_id, inputs=inputs,
                qualification=body.qualification.model_dump() if body.qualification is not None else None)
            outcome = getattr(result, 'status', 'accepted')
            return paper_response(request, paper_id, body.workspace_id, outcome=outcome, warning=getattr(result, 'warning', None),
                **({'status':409, 'message':'PDF 本地操作失败，请刷新状态后重试。'} if getattr(result, 'failed', False) else {}))
        except (StaleWriteError, InvalidPaperState, ConfigurationError, ValueError, RuntimeError):
            return response({'message':'当前 Paper 无法下载，请刷新状态后重试。'}, 409)
        except LibraryError:
            return response({'message':'Paper 数据库读写失败；存储恢复后可重新下载。'}, 409)
        except OSError:
            return response({'message':'正文文件无法创建或清理；请检查目标文件与目录权限。'}, 409)

    @app.post('/api/papers/{paper_id}/body/cancel')
    def body_cancel(request: Request, paper_id: UUID, body: _BodyCancel):
        if not valid(body):
            return response({'message':'Invalid or missing CSRF token; refresh the page.'}, 403)
        try:
            inputs = capture_paper_inputs(request)
            accepted = app.state.body_downloads.cancel(paper_id, body.workspace_id, body.task_id, body.attempt, inputs=inputs)
        except (ConfigurationError, InvalidPaperState, StaleWriteError, OSError, ValueError):
            accepted = False
        if not accepted:
            return response({'message':'下载任务已变化，请刷新状态。'}, 409)
        return paper_response(request, paper_id, body.workspace_id, outcome='cancel_requested')

    @app.post('/api/papers/{paper_id}/body/{action}')
    def local_body(request: Request, paper_id: UUID, action: Literal['open', 'locate', 'delete'], body: _LocalBody):
        if not valid(body):
            return response({'message':'Invalid or missing CSRF token; refresh the page.'}, 403)
        try:
            accept_task_configuration(app)
            inputs = capture_paper_inputs(request)
            result = app.state.local_body.perform(paper_id, body.workspace_id, inputs=inputs,
                action=action, body_generation=body.body_generation)
            return paper_response(request, paper_id, body.workspace_id, outcome=result.status, warning=result.warning,
                **({'status':409, 'message':('文件处理已结束，但正文关联未能更新；请明确重试以确认当前文件。'
                    if result.status == 'association_failure' else 'PDF 本地操作失败，原正文关联已保留。')} if result.failed else {}))
        except (StaleWriteError, InvalidPaperState, ConfigurationError, ValueError, RuntimeError):
            return response({'message':'当前 PDF 操作失败，请刷新状态后重试。', 'outcome':'local_failure'}, 409)
        except LibraryError:
            return response({'message':'Paper 数据库读写失败，正文关联未能更新。请在存储恢复后重试。', 'outcome':'association_failure'}, 409)
        except OSError:
            return response({'message':'PDF 文件操作失败，请检查文件与目录权限。', 'outcome':'file_failure'}, 409)

    @app.post('/api/papers/{paper_id}/collection/retry')
    def collection_retry(request: Request, paper_id: UUID, body: _CollectionRetry):
        if not valid(body):
            return response({'message': 'Invalid or missing CSRF token; refresh the page.'}, 403)
        try:
            accept_task_configuration(app)
            with app.state.settings_write_lock, app.state.reset_lock:
                require_paper_context(request)
                # Construct authority from the caller's captured generations, never a renewed token.
                token = RetryToken(body.workspace_id, paper_id, **body.token.model_dump())
                app.state.collection_service.retry(paper_id, workspace_id=body.workspace_id,
                    expected_token=token, expected_attempt=body.attempt)
            return paper_response(request, paper_id, body.workspace_id, outcome='accepted')
        except (LibraryError, ConfigurationError, ContentChangedError, ValueError, OSError, RuntimeError) as error:
            code, message = _retry_failure(error)
            return response({'code': code, 'message': message}, 409)

    def run_data(*, snapshot=None, start=None):
        if snapshot is None:
            snapshot = app.state.run_coordinator.snapshot()
        return dict(project_run(app.state.workspace_tasks, snapshot),
                    progress=build_run_presentation(snapshot),
                    start_outcome=start.outcome.value if start else None)

    @app.get("/api/ui-next/run")
    def run_state():
        return response(run_data())

    @app.post("/api/ui-next/run")
    def run_start(body: _RunStart):
        if not valid(body):
            return response({"message": "Invalid or missing CSRF token; refresh the page."}, 403)
        try:
            accept_task_configuration(app)
            with app.state.settings_write_lock:
                inputs = app.state.workspace_tasks.capture_inputs()
                config = inputs.config
                if body.enabled_providers is not None and body.enabled_providers != config.enabled_providers:
                    return response({"message":"Provider selection changed; save and refresh before running"},409)
                start = app.state.run_coordinator.start(inputs=inputs)
                snapshot = app.state.run_coordinator.snapshot()
            return response(run_data(snapshot=snapshot, start=start), 200 if start.outcome is StartOutcome.STARTED else 409)
        except (LibraryError, ValueError, RuntimeError, OSError) as error:
            return response({"message": str(error)}, 409)

    @app.post("/api/ui-next/run/cancel")
    def run_cancel(body: _RunCancel):
        if not valid(body):
            return response({"message":"Invalid CSRF token"},403)
        accepted = app.state.run_coordinator.cancel(body.task_id)
        return response({**run_data(), 'accepted': accepted}, 200 if accepted else 409)

    @app.post("/api/ui-next/run-expression")
    def run_expression(body: _RunExpression):
        if not valid(body):
            return response({"message": "Invalid CSRF token"}, 403)
        return response(preview_run_queries(body.keyword_expression))
