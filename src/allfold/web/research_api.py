"""HTTP bindings for the same Research Service used by local MCP."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from allfold.application.research import ContextUpdate, MaterialRequest, PaperTarget, ReadRequest, ResearchTarget, ScreeningRequest
from allfold.application.research_queries import SearchQuery, is_short_search
from allfold.config import ConfigurationError
from allfold.persistence.paper_models import MaterialId
from allfold.persistence.paper_repository import (
    PaperNotFoundError, PaperStorageError, PaperDatabaseBusy, WorkspaceNotFoundError,
)
from allfold.persistence.safe_write import ContentChangedError
from allfold.web.business_state import require_paper_context, trusted_renderer
from allfold.web.settings_guard import accept_task_configuration

RESEARCH_PATH = '/api/research/workspaces'


class _Write(BaseModel):
    model_config = ConfigDict(extra='forbid')

    csrf_token: str | None = None
    target: ResearchTarget


class _Start(_Write):
    query: SearchQuery


class _Cancel(_Write):
    search_id: UUID


class _Mutate(_Write):
    screening: ScreeningRequest | None = None
    update: ContextUpdate | None = None


class _PaperWrite(BaseModel):
    model_config = ConfigDict(extra='forbid')

    csrf_token: str | None = None
    repository_id: UUID

    def target(self, paper_id):
        return PaperTarget(repository_id=self.repository_id, paper_id=paper_id)


class _Complete(_PaperWrite):
    operation: Literal['api', 'web']


class _TaskAction(_PaperWrite):
    task_id: UUID


class _CancelPaperTask(_TaskAction):
    attempt: StrictInt | None = Field(default=None, ge=1)
    material_id: MaterialId | None = None


class _Acquire(_PaperWrite):
    material: MaterialRequest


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


def admit_research_command(app, operation, *, check, refresh_configuration=True, resolve=None):
    """Admit a Research mutation through the host's current saved configuration."""
    if refresh_configuration:
        accept_task_configuration(app)
    with app.state.settings_write_lock:
        check()
        admitted = operation()
    return resolve(admitted) if resolve is not None else admitted


def install_research_api(app, service, valid_csrf, *, authority):
    @app.get(f'{RESEARCH_PATH}/views/read')
    def read(query: Annotated[ReadRequest, Query()]):
        return research_response(lambda: service.read(query))

    def write(request, body, fn, *, status=200, accept_configuration=True, resolve=None):
        if not valid_csrf(body.csrf_token):
            return JSONResponse({'message': 'Invalid or missing CSRF token.'}, status_code=403)

        return research_response(lambda: admit_research_command(app, fn,
            check=lambda: require_paper_context(request), refresh_configuration=accept_configuration,
            resolve=resolve), status=status)

    @app.post(f'{RESEARCH_PATH}/actions/search', status_code=202)
    def search(request: Request, body: _Start):
        status = 200 if is_short_search(body.query) else 202
        return write(request, body, lambda: service.admit_search(body.target, body.query), status=status,
                     resolve=service.resolve_admitted)

    @app.post(f'{RESEARCH_PATH}/actions/cancel')
    def cancel(request: Request, body: _Cancel):
        return write(request, body, lambda: service.cancel(body.target, body.search_id), accept_configuration=False)

    @app.post(f'{RESEARCH_PATH}/actions/{{action}}')
    def change(request: Request, action: Literal['screen', 'context'], body: _Mutate):
        if action == 'screen' and body.screening is not None and body.update is None:
            return write(request, body, lambda: service.screen(body.target, body.screening))
        if action == 'context' and body.update is not None and body.screening is None:
            return write(request, body, lambda: service.update_context(body.target, body.update))
        return JSONResponse({'message': 'Supply the payload for the requested action.'}, status_code=422)

    @app.post('/api/papers/{paper_id}/completion')
    def complete(request: Request, paper_id: UUID, body: _Complete):
        return write(request, body, lambda: service.complete_metadata(body.target(paper_id), body.operation), status=202)

    @app.post('/api/papers/{paper_id}/completion/retry')
    def retry(request: Request, paper_id: UUID, body: _TaskAction):
        return write(request, body, lambda: service.retry_completion(body.target(paper_id), body.task_id), status=202)

    @app.post('/api/papers/{paper_id}/tasks/cancel')
    def cancel_paper_task(request: Request, paper_id: UUID, body: _CancelPaperTask):
        return write(request, body, lambda: service.cancel_paper_task(
            body.target(paper_id), body.task_id, body.attempt, body.material_id),
                     accept_configuration=False)

    @app.post('/api/papers/{paper_id}/materials/handoff')
    def handoff(request: Request, paper_id: UUID, body: _PaperWrite):
        return write(request, body, lambda: service.material_handoff(body.target(paper_id)))

    @app.post('/api/papers/{paper_id}/materials/{material_id}/locate')
    def locate(request: Request, paper_id: UUID, material_id: MaterialId, body: _Locate):
        return write(request, body, lambda: service.locate_material(
            body.target(paper_id), material_id, body.representation, body.result_id), accept_configuration=False)

    @app.post('/api/papers/{paper_id}/materials/{material_id}/process')
    def process(request: Request, paper_id: UUID, material_id: MaterialId, body: _TaskAction):
        return write(request, body, lambda: service.process_material(body.target(paper_id), material_id, body.task_id), status=202)

    @app.post('/api/papers/{paper_id}/materials/acquire')
    def acquire(request: Request, paper_id: UUID, body: _Acquire):
        target, material = body.target(paper_id), body.material
        if material.operation != 'import' or material.handoff_id is not None:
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
