"""HTTP bindings for the same Research Service used by local MCP."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StrictInt, model_validator

from allfold.application.research import MaterialRequest, NoteUpdate, PaperTarget, ReadRequest, ResearchTarget, ScreeningRequest
from allfold.application.workspace_paths import RepositoryIdentityChanged, RetiredWorkspace
from allfold.config import ConfigurationError
from allfold.pagination import PageLimit, PageOffset
from allfold.persistence.paper_models import MaterialId
from allfold.persistence.paper_repository import (
    PaperNotFoundError, PaperStorageError, PaperDatabaseBusy, WorkspaceNotFoundError,
)
from allfold.persistence.safe_write import CompareReadError, ContentChangedError
from allfold.web.business_state import require_paper_context, trusted_renderer
from allfold.web.settings_guard import accept_task_configuration

RESEARCH_PATH = '/api/research/workspaces'


def _query_integer(value):
    return int(value) if isinstance(value, str) and value.isascii() and value.isdecimal() else value


class _ReadQuery(ReadRequest):
    offset: Annotated[PageOffset, BeforeValidator(_query_integer)] = 0
    limit: Annotated[PageLimit, BeforeValidator(_query_integer)] | None = None


class _Write(BaseModel):
    model_config = ConfigDict(extra='forbid')

    csrf_token: str | None = None
    target: ResearchTarget


class _SaveNote(_Write):
    target: ResearchTarget | PaperTarget
    update: NoteUpdate


class _Cancel(_Write):
    search_id: UUID


class _PaperWrite(BaseModel):
    model_config = ConfigDict(extra='forbid')

    csrf_token: str | None = None
    repository_id: UUID

    def target(self, paper_id):
        return PaperTarget(repository_id=self.repository_id, paper_id=paper_id)


class _CancelPaperTask(_PaperWrite):
    task_id: UUID
    attempt: StrictInt | None = Field(default=None, ge=1)
    material_id: MaterialId | None = None


class _DesktopMaterial(MaterialRequest):
    @model_validator(mode='after')
    def validate_desktop_operation(self):
        if (self.mode == 'replace' or self.url is not None or self.handoff_id is not None
                or self.filename is not None or self.source_version is not None
                or self.kind == 'supplement' and (self.operation != 'import' or self.mode != 'initial')):
            raise ValueError('Supply a Body download or import, or a new local Supplement')
        return self


class _Acquire(_PaperWrite):
    material: _DesktopMaterial


class _Locate(_PaperWrite):
    representation: Literal['original', 'processed'] = 'original'
    result_id: UUID | None = None


def research_response(fn, *, status=200):
    try:
        data = fn()
    except (PaperNotFoundError, WorkspaceNotFoundError) as error:
        data, status = {'message': str(error)}, 404
    except (ContentChangedError, PaperDatabaseBusy) as error:
        data, status = {'message': str(error)}, 503
    except (ConfigurationError, PaperStorageError, OSError, RuntimeError, ValueError) as error:
        data, status = {'message': str(error)}, 409
    return JSONResponse(jsonable_encoder(data), status_code=status, headers={'Cache-Control': 'no-store'})


def admit_research_command(app, operation, *, check, refresh_configuration=True, allow_unusable_workspace=False,
                           resolve=None):
    """Admit a Research mutation through the host's current saved configuration."""
    if refresh_configuration:
        try:
            accept_task_configuration(app, allow_unusable_workspace=allow_unusable_workspace)
        except (RepositoryIdentityChanged, RetiredWorkspace):
            raise
        except (CompareReadError, ConfigurationError, OSError):
            raise ConfigurationError('The saved Research configuration could not be verified. Check Settings.') from None
    with app.state.settings_write_lock:
        check()
        admitted = operation()
    return resolve(admitted) if resolve is not None else admitted


def install_research_api(app, service, valid_csrf, *, authority):
    @app.get(f'{RESEARCH_PATH}/views/read')
    def read(query: Annotated[_ReadQuery, Query()]):
        return research_response(lambda: service.read(query))

    def write(request, body, fn, *, status=200, accept_configuration=True):
        if not valid_csrf(body.csrf_token):
            return JSONResponse({'message': 'Invalid or missing CSRF token.'}, status_code=403)

        return research_response(lambda: admit_research_command(app, fn,
            check=lambda: require_paper_context(request), refresh_configuration=accept_configuration), status=status)

    @app.post(f'{RESEARCH_PATH}/actions/save-note')
    def save_note(request: Request, body: _SaveNote):
        return write(request, body, lambda: service.save_note(body.target, body.update))

    @app.post(f'{RESEARCH_PATH}/actions/cancel')
    def cancel(request: Request, body: _Cancel):
        return write(request, body, lambda: service.cancel(body.target, body.search_id), accept_configuration=False)

    @app.post(f'{RESEARCH_PATH}/actions/reset-staging')
    def reset_staging(request: Request, body: _Write):
        return write(request, body, lambda: service.screen(body.target, ScreeningRequest(action='reset_staging')))

    @app.post('/api/papers/{paper_id}/tasks/cancel')
    def cancel_paper_task(request: Request, paper_id: UUID, body: _CancelPaperTask):
        return write(request, body, lambda: service.cancel_paper_task(
            body.target(paper_id), body.task_id, body.attempt, body.material_id),
                     accept_configuration=False)

    @app.post('/api/papers/{paper_id}/materials/{material_id}/locate')
    def locate(request: Request, paper_id: UUID, material_id: MaterialId, body: _Locate):
        return write(request, body, lambda: service.locate_material(
            body.target(paper_id), material_id, body.representation, body.result_id), accept_configuration=False)

    @app.post('/api/papers/{paper_id}/materials/acquire')
    def acquire(request: Request, paper_id: UUID, body: _Acquire):
        target, material = body.target(paper_id), body.material
        if material.operation == 'download':
            return write(request, body, lambda: service.acquire_material(target, material), status=202)
        if not valid_csrf(body.csrf_token) or not trusted_renderer(request, authority):
            return JSONResponse({'message': 'Untrusted renderer'}, status_code=403)

        def select_and_acquire():
            with app.state.settings_write_lock:
                require_paper_context(request)
                with service.host.research_repository(read_only=True, expected_repository_id=target.repository_id) as repository:
                    repository.get(target.paper_id)
                pending = app.state.electron_bridge.execute('choose_material_file', {})
            selected = pending.result()
            if selected.get('outcome') == 'cancelled':
                return dict(repository_id=target.repository_id, outcome='cancelled')
            identity = selected.get('identity')
            if (selected.get('outcome') != 'selected' or not isinstance(selected.get('path'), str)
                    or not isinstance(identity, list) or len(identity) != 2
                    or any(not isinstance(part, str) or not part.isascii() or not part.isdecimal()
                           or len(part) > 20 for part in identity)):
                raise RuntimeError('The native file chooser could not select a file')
            return admit_research_command(app, lambda: service.acquire_material(
                target, material, selected_path=selected['path'], selected_identity=tuple(map(int, identity))),
                check=lambda: require_paper_context(request))

        return research_response(select_and_acquire, status=202)
