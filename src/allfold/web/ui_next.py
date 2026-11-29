"""JSON and page adapters for the four-page frontend."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
import secrets
from typing import Literal
from uuid import UUID

from fastapi import FastAPI
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from allfold.application.decisions import apply_paper_action
from allfold.application.journal_covers import cover_details
from allfold.application.workspace import PaperStatus, journal_for_paper
from allfold.application.journal_lookup import journal_metadata
from allfold.config import ConfigurationError
from allfold.persistence.paper_repository import InvalidPaperState, LibraryBusyError, LibraryError, StaleWriteError
from allfold.persistence.library_models import RetryToken
from allfold.persistence.safe_write import ContentChangedError
from allfold.application.coordinators.run_coordinator import StartOutcome
from allfold.application.run_projection import preview_run_queries, project_run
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
            journals, services = workspace.journals, view.services
            registry_issues = []
            try:
                metadata = journal_metadata(view.list_path, journals)
            except ConfigurationError as error:
                metadata = {}
                registry_issues.append(str(error))
            service_by_id = {service.id: service for service in services}
            records, subjects = {}, defaultdict(list)
            for name in view.groups:
                subjects[(name, False)] = []
            for journal in journals:
                info = metadata.get(journal.key, {})
                service = service_by_id.get(journal.access_service_id)
                entry = dict(key=journal.key, source_type='journal', issn=journal.issn, eissn=journal.eissn,
                    name=journal.name, group=journal.group, labels=list(journal.labels), publisher=info.get('publisher'),
                    sources=info.get('sources', []), service=service.name if service else None,
                    service_id=service.id if service else None, cover=f'/settings/covers/{journal.key}/image',
                    cover_detail=cover_details(view.list_path, journal.key), papers=[])
                records[journal.key] = entry
                subjects[(journal.group, False)].append(entry)
            downloaded, trash = [], []
            for paper in workspace.papers:
                if paper.status is None:
                    continue
                journal = journal_for_paper(paper, journals)
                source_name = paper.conference or paper.journal or 'Unassigned'
                key = journal.key if journal else f'unmapped:{source_name}'
                if key not in records:
                    records[key] = dict(key=key, issn=None, eissn=None, name=source_name, source_type='unmapped',
                        group=None, labels=[], publisher=None, service=None, service_id=None, cover=None, papers=[])
                    subjects[(None, True)].append(records[key])
                entry = records[key]
                item = view.papers[paper.paper_id]
                if paper.status is PaperStatus.CANDIDATE:
                    entry['papers'].append(item)
                else:
                    target = trash if paper.status is PaperStatus.TRASH else downloaded
                    target.append(dict(paper=item, journal={name: value for name, value in entry.items() if name != 'papers'}))
            groups = [dict(name='Unmapped sources' if unmapped else name if name is not None else 'Ungrouped / virtual',
                           journals=[entry for entry in entries if entry['papers']])
                      for (name, unmapped), entries in subjects.items() if any(entry['papers'] for entry in entries)]
            catalog = [{name: value for name, value in entry.items() if name != 'papers'}
                       for entry in records.values()]
            return response(dict(workspace_id=workspace.workspace_id, revision=workspace.revision,
                initialized=workspace.initialized, subjects=groups, csrf_token=csrf_token,
                counts=dict(candidates=len(workspace.inbox), downloaded=len(downloaded), trash=len(trash),
                            active_journals=sum(len(group['journals']) for group in groups)),
                downloaded=dict(papers=downloaded, journals=catalog, services=[service.model_dump() for service in services],
                                titles={str(paper.paper_id): paper.title or paper.identity_label for paper in workspace.papers}),
                trash=dict(papers=trash), issues=registry_issues))
        except (ConfigurationError, ContentChangedError, LibraryError, OSError) as error:
            return response({'message': str(error)}, 409)

    @app.post('/api/ui-next/papers/{paper_id}/{action}')
    def decision(paper_id: UUID, action: Literal['reject', 'restore', 'clear-metadata', 'unexclude'], body: _Decision):
        if not valid(body):
            return response({'message': 'Invalid or missing CSRF token; refresh the page.'}, 403)
        try:
            accept_task_configuration(app)
            with app.state.settings_write_lock, app.state.reset_lock:
                inputs = app.state.workspace_tasks.capture_inputs()
                config = inputs.config
                registry = app.state.workspace_tasks.current(inputs=inputs)
                result = apply_paper_action(config.output_dir, body.workspace_id, paper_id, action,
                    expected_status=body.expected_status,
                    workspace_registry=registry, cancel=False)
            result.signal_cancellation()
            return response(app.state.paper_projection.single(paper_id, body.workspace_id))
        except (ConfigurationError, ContentChangedError, LibraryError, ValueError, OSError, RuntimeError) as error:
            return response({'message': str(error)}, 409)

    def body_response(paper_id, workspace_id, *, status=200, **extra):
        try:
            payload = app.state.paper_projection.single(paper_id, workspace_id)
        except (LibraryError, ConfigurationError, ValueError, OSError, RuntimeError):
            if 'outcome' not in extra:
                raise
            return response(dict(workspace_id=workspace_id, **extra,
                refresh_error='操作结果已确认，但 Workspace 状态刷新失败。请刷新状态，无需重复操作。'), status)
        return response(dict(payload, **extra), status)

    @app.post('/api/papers/{paper_id}/body/download')
    def body_download(paper_id: UUID, body: _BodyDownload):
        if not valid(body):
            return response({'message':'Invalid or missing CSRF token; refresh the page.'}, 403)
        try:
            accept_task_configuration(app)
            result = app.state.body_downloads.start(paper_id, body.workspace_id,
                qualification=body.qualification.model_dump() if body.qualification is not None else None)
            outcome = getattr(result, 'status', 'accepted')
            return body_response(paper_id, body.workspace_id, outcome=outcome, warning=getattr(result, 'warning', None),
                **({'status':409, 'message':'PDF 本地操作失败，请刷新状态后重试。'} if getattr(result, 'failed', False) else {}))
        except (StaleWriteError, InvalidPaperState, ConfigurationError, ValueError, RuntimeError):
            return response({'message':'当前 Paper 无法下载，请刷新状态后重试。'}, 409)
        except LibraryError:
            return response({'message':'Paper 数据库读写失败；存储恢复后可重新下载。'}, 409)
        except OSError:
            return response({'message':'正文文件无法创建或清理；请检查目标文件与目录权限。'}, 409)

    @app.post('/api/papers/{paper_id}/body/cancel')
    def body_cancel(paper_id: UUID, body: _BodyCancel):
        if not valid(body):
            return response({'message':'Invalid or missing CSRF token; refresh the page.'}, 403)
        if not app.state.body_downloads.cancel(paper_id, body.workspace_id, body.task_id, body.attempt):
            return response({'message':'下载任务已变化，请刷新状态。'}, 409)
        try:
            return body_response(paper_id, body.workspace_id)
        except (LibraryError, ConfigurationError, ValueError, OSError, RuntimeError):
            return response({'message':'Workspace 状态已变化，请刷新。'}, 409)

    @app.post('/api/papers/{paper_id}/body/{action}')
    def local_body(paper_id: UUID, action: Literal['open', 'locate', 'delete'], body: _LocalBody):
        if not valid(body):
            return response({'message':'Invalid or missing CSRF token; refresh the page.'}, 403)
        try:
            accept_task_configuration(app)
            result = app.state.local_body.perform(paper_id, body.workspace_id,
                action=action, body_generation=body.body_generation)
            return body_response(paper_id, body.workspace_id, outcome=result.status, warning=result.warning,
                **({'status':409, 'message':('文件处理已结束，但正文关联未能更新；请明确重试以确认当前文件。'
                    if result.status == 'association_failure' else 'PDF 本地操作失败，原正文关联已保留。')} if result.failed else {}))
        except (StaleWriteError, InvalidPaperState, ConfigurationError, ValueError, RuntimeError):
            return response({'message':'当前 PDF 操作失败，请刷新状态后重试。', 'outcome':'local_failure'}, 409)
        except LibraryError:
            return response({'message':'Paper 数据库读写失败，正文关联未能更新。请在存储恢复后重试。', 'outcome':'association_failure'}, 409)
        except OSError:
            return response({'message':'PDF 文件操作失败，请检查文件与目录权限。', 'outcome':'file_failure'}, 409)

    @app.post('/api/papers/{paper_id}/collection/retry')
    def collection_retry(paper_id: UUID, body: _CollectionRetry):
        if not valid(body):
            return response({'message': 'Invalid or missing CSRF token; refresh the page.'}, 403)
        try:
            accept_task_configuration(app)
            with app.state.settings_write_lock, app.state.reset_lock:
                # Construct authority from the caller's captured generations, never a renewed token.
                token = RetryToken(body.workspace_id, paper_id, **body.token.model_dump())
                app.state.collection_service.retry(paper_id, workspace_id=body.workspace_id,
                    expected_token=token, expected_attempt=body.attempt)
                return response(app.state.paper_projection.single(paper_id, body.workspace_id))
        except (LibraryError, ConfigurationError, ContentChangedError, ValueError, OSError, RuntimeError) as error:
            code, message = _retry_failure(error)
            return response({'code': code, 'message': message}, 409)

    def run_data(*, snapshot=None, start=None):
        if snapshot is None:
            snapshot = app.state.run_coordinator.snapshot()
        return dict(project_run(app.state.workspace_tasks, snapshot),
                    progress=build_run_presentation(snapshot, now=datetime.now(timezone.utc)),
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
