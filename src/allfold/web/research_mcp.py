"""Loopback Streamable HTTP binding for the application's Research Service."""

from __future__ import annotations

import hmac
import ipaddress
import secrets
from datetime import datetime, timezone
from threading import Lock
from typing import Any, Literal
from uuid import UUID

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.routing import Route

from allfold.application.research import (
    MaterialRequest, NoteUpdate, PaperTarget, ReadRequest, ResearchTarget, ScreeningRequest, WorkspaceName,
)
from allfold.integrations.research_mcp_credentials import (
    MCPStorageError, mcp_credential_path, read_mcp_authorization, write_mcp_authorization,
)
from allfold.models import MetadataLookupTarget
from allfold.persistence.paper_models import MaterialId
from allfold.application.research_queries import SearchQuery
from allfold.persistence.paper_repository import PaperStorageError
from allfold.persistence.safe_write import ContentChangedError
from allfold.web.business_state import trusted_renderer
from allfold.web.research_api import admit_research_command


class MCPAccess:
    def __init__(self, config_path, authority, publish):
        self._authorities = {authority}
        if authority.startswith('127.0.0.1:'):
            self._authorities.add('localhost:' + authority.rsplit(':', 1)[1])
        self.url = f'http://{authority}/mcp'
        self._path = mcp_credential_path(config_path)
        self._publish = publish
        self._lock = Lock()
        self._last_revision = None
        self._last_request = None

    def _read(self):
        authorization = read_mcp_authorization(self._path)
        if authorization.revision != self._last_revision:
            self._last_revision = authorization.revision
            self._last_request = None
        return authorization

    def manage(self, action):
        changed = False
        try:
            with self._lock:
                try:
                    authorization = self._read()
                except MCPStorageError as error:
                    if action == 'status':
                        return dict(enabled=False, url=self.url, last_request=None, error=str(error))
                    raise
                token = authorization.token
                if action == 'rotate' or (action == 'enable' and token is None):
                    token = secrets.token_urlsafe(32)
                elif action == 'disable':
                    token = None
                if token != authorization.token:
                    changed = True
                    write_mcp_authorization(self._path, token, previous=authorization)
                    saved = self._read()
                    if saved.token != token:
                        raise MCPStorageError('Research MCP authorization changed during save.')
                result = dict(enabled=token is not None, url=self.url, last_request=self._last_request)
                if action in {'enable', 'rotate', 'reveal'}:
                    result['token'] = token
                return result
        finally:
            if changed:
                self._publish('mcp-status')

    def check(self, scope, *, seen=False):
        headers = Headers(scope=scope)
        hosts, origins = headers.getlist('host'), headers.getlist('origin')
        client = scope.get('client')
        try:
            loopback = bool(client and ipaddress.ip_address(client[0]).is_loopback)
        except ValueError:
            loopback = False
        if (not loopback or scope['scheme'] != 'http' or len(hosts) != 1 or hosts[0] not in self._authorities
                or origins not in ([], [f'http://{hosts[0]}'])):
            return 403
        with self._lock:
            try:
                token = self._read().token
            except MCPStorageError:
                return 404
            if token is None:
                return 404
            supplied = headers.getlist('authorization')
            expected = f'Bearer {token}'
            if len(supplied) != 1 or not supplied[0].isascii() or not hmac.compare_digest(supplied[0], expected):
                return 401
            first_request = self._last_request is None
            if seen:
                self._last_request = datetime.now(timezone.utc).isoformat()
        if seen and first_request:
            self._publish('mcp-status')
        return None


class _AuthorizedMCP:
    def __init__(self, app, access):
        self.app, self.access = app, access

    async def __call__(self, scope, receive, send):
        if status := await run_in_threadpool(self.access.check, scope, seen=True):
            headers = {'Cache-Control': 'no-store'}
            if status == 401:
                headers['WWW-Authenticate'] = 'Bearer realm="Allfold"'
            response = JSONResponse({'message': 'Local MCP access refused'}, status_code=status, headers=headers)
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


class _AccessAction(BaseModel):
    model_config = ConfigDict(extra='forbid')

    csrf_token: str | None = None
    action: Literal['status', 'enable', 'disable', 'rotate', 'reveal']


def install_research_mcp(app, service, *, authority, valid_csrf, publish):
    access = MCPAccess(app.state.config_path, authority, publish)
    sdk = FastMCP('Allfold Research',
        instructions='Read the query_guide before Search. Use research_read for Searches that return a search_id.',
        stateless_http=True, json_response=True, streamable_http_path='/mcp', log_level='WARNING')

    async def call(ctx, operation, *args, command=False, refresh_configuration=True, allow_unusable_workspace=False,
                   resolve=None):
        def authorize():
            request = ctx.request_context.request
            if request is None or access.check(request.scope) is not None:
                raise ToolError('Local MCP access was revoked')

        def invoke():
            authorize()
            try:
                if command:
                    data = admit_research_command(app, lambda: operation(*args), check=authorize,
                                                  refresh_configuration=refresh_configuration,
                                                  allow_unusable_workspace=allow_unusable_workspace, resolve=resolve)
                else:
                    data = operation(*args)
                return jsonable_encoder(data)
            except (PaperStorageError, ContentChangedError, OSError, ValueError, RuntimeError) as error:
                raise ToolError(str(error)) from error

        return await run_in_threadpool(invoke)

    @sdk.tool(structured_output=True)
    async def research_read(request: ReadRequest, ctx: Context) -> dict[str, Any]:
        """Read local Research facts and pages. Use workspace_note or paper_notes for complete Markdown and revision proofs."""
        return await call(ctx, service.read, request)

    @sdk.tool(structured_output=True)
    async def research_prepare_access(service_ids: tuple[str, ...], ctx: Context) -> dict[str, Any]:
        """Prepare explicitly selected saved Services. Follow the workflow through a research_read with scope access."""
        return await call(ctx, service.prepare_access, service_ids, command=True, allow_unusable_workspace=True)

    @sdk.tool(structured_output=True)
    async def research_search(target: ResearchTarget, query: SearchQuery, ctx: Context) -> dict[str, Any]:
        """Run a single Provider query. Concepts and aggregates return directly, and other searches return a search_id."""
        return await call(ctx, service.admit_search, target, query, command=True, resolve=service.resolve_admitted)

    @sdk.tool(structured_output=True)
    async def research_cancel(target: ResearchTarget, search_id: UUID, ctx: Context) -> dict[str, Any]:
        """Request cancellation of a Search while keeping committed results."""
        return await call(ctx, service.cancel, target, search_id, command=True, refresh_configuration=False)

    @sdk.tool(structured_output=True)
    async def research_screen(target: ResearchTarget, request: ScreeningRequest, ctx: Context) -> dict[str, Any]:
        """Select Papers, exclude records, undo an exclusion, or reset the target Staging."""
        return await call(ctx, service.screen, target, request, command=True)

    @sdk.tool(structured_output=True)
    async def research_save_note(target: ResearchTarget | PaperTarget, update: NoteUpdate, ctx: Context) -> dict[str, Any]:
        """Save Markdown at the current revision. A stale exact Base can return a candidate for explicit review and save."""
        return await call(ctx, service.save_note, target, update, command=True)

    @sdk.tool(structured_output=True)
    async def research_create_workspace(name: WorkspaceName, repository_id: UUID | None, ctx: Context) -> dict[str, Any]:
        """Create a Research Workspace. Use null repository_id for an uninitialized Repository."""
        return await call(ctx, service.create_workspace, name, repository_id, command=True)

    @sdk.tool(structured_output=True)
    async def research_complete_metadata(target: PaperTarget, operation: Literal['api', 'web'],
                                         ctx: Context, refresh: bool = False,
                                         refresh_targets: tuple[MetadataLookupTarget, ...] | None = None) -> dict[str, Any]:
        """Start Metadata Completion. For API rechecks, use refresh for all targets or select refresh_targets from a completion Read."""
        return await call(ctx, service.complete_metadata, target, operation, refresh, refresh_targets, command=True)

    @sdk.tool(structured_output=True)
    async def research_retry_completion(target: PaperTarget, task_id: UUID, ctx: Context) -> dict[str, Any]:
        """Retry the identified failed or cancelled Completion using the current Paper evidence."""
        return await call(ctx, service.retry_completion, target, task_id, command=True)

    @sdk.tool(structured_output=True)
    async def research_material_handoff(target: PaperTarget, ctx: Context) -> dict[str, Any]:
        """Reserve a local import handoff. Copy one file to the returned path with your local file tools and owner-only permissions."""
        return await call(ctx, service.material_handoff, target, command=True)

    @sdk.tool(structured_output=True)
    async def research_acquire_material(target: PaperTarget, request: MaterialRequest, ctx: Context) -> dict[str, Any]:
        """Download a Body or selected public Supplement, or import from an approved handoff.

        Repair and replacement require the observed material and original task IDs.
        """
        return await call(ctx, service.acquire_material, target, request, command=True)

    @sdk.tool(structured_output=True)
    async def research_locate_material(target: PaperTarget, material_id: MaterialId, ctx: Context,
                                       representation: Literal['original', 'processed'] = 'original',
                                       result_id: UUID | None = None) -> dict[str, Any]:
        """Locate the current original or processed Markdown group from a Paper Read for use with local file tools."""
        return await call(ctx, service.locate_material, target, material_id, representation, result_id,
                          command=True, refresh_configuration=False)

    @sdk.tool(structured_output=True)
    async def research_process_material(target: PaperTarget, material_id: MaterialId, task_id: UUID, ctx: Context) -> dict[str, Any]:
        """Retry or reprocess one current PDF using its latest observed processing task ID."""
        return await call(ctx, service.process_material, target, material_id, task_id, command=True)

    @sdk.tool(structured_output=True)
    async def research_cancel_paper_task(target: PaperTarget, task_id: UUID, ctx: Context,
                                         attempt: int | None = None, material_id: MaterialId | None = None) -> dict[str, Any]:
        """Cancel a shared Paper task. Supply an attempt for acquisition or a material ID for document processing."""
        return await call(ctx, service.cancel_paper_task, target, task_id, attempt, material_id,
                          command=True, refresh_configuration=False)

    app.router.routes.append(Route('/mcp', endpoint=_AuthorizedMCP(sdk.streamable_http_app(), access),
                                   methods=['GET', 'POST', 'DELETE']))

    @app.post('/api/ui/mcp/access')
    def manage_mcp(request: Request, body: _AccessAction):
        if not trusted_renderer(request, authority) or not valid_csrf(body.csrf_token):
            return JSONResponse({'message': 'Untrusted renderer'}, status_code=403)
        headers = {'Cache-Control': 'no-store'}
        try:
            return JSONResponse(access.manage(body.action), headers=headers)
        except MCPStorageError as error:
            return JSONResponse({'message': str(error)}, status_code=409, headers=headers)

    return sdk.session_manager
