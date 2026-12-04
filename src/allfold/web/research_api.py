"""HTTP bindings for the same Research Service used by local MCP."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from allfold.application.research import ContextUpdate, ReadRequest, ResearchTarget, ScreeningRequest
from allfold.application.research_queries import SearchQuery, is_short_search
from allfold.config import ConfigurationError
from allfold.persistence.paper_repository import (
    PaperNotFoundError, PaperStorageError, PaperDatabaseBusy, WorkspaceNotFoundError,
)
from allfold.persistence.safe_write import ContentChangedError
from allfold.web.business_state import require_paper_context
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


def install_research_api(app, service, valid_csrf):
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
