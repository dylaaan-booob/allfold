"""Multiplex independent native operations over one authenticated connection.

A lost result does not establish native settlement. Pending saves are never replayed.
"""
from __future__ import annotations

import asyncio
import hmac
import re
import threading
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass, field
from uuid import uuid4

from fastapi import WebSocket, WebSocketDisconnect

from allfold.application.browser_runtime import ElectronDisconnected
from allfold.application.history import observe
from allfold.browser_diagnostics import normalize_browser_diagnostic
from allfold.recovery_diagnostics import normalize_recovery, normalize_recovery_action
from allfold.integrations.cloudflare_solver import solve_cloudflare


_CONTROL_ACTIONS = {"diagnostics_reset", "cas_credentials", "browser_session_reset", "trash_paper_directory"}
_RESOURCE_ACTIONS = {"invalidate_access", "release_workflow_pages", "pause_authentication", "resume_authentication"}
_PAPER_ACTIONS = {"extract_paper_metadata", "extract_paper_pdf_clues", "stream_paper_body", "native_paper_body", "local_paper_body", "choose_material_file"}
_BUSINESS_ACTIONS = _RESOURCE_ACTIONS | _PAPER_ACTIONS | {"prepare_service", "search_journal_cover", "wos_query", "wos_export"}
_CONTEXT_FIELDS = ("workflow_id", "task_id", "parent_task_id", "service_id", "paper_id")
_SOCKET_ERRORS = (WebSocketDisconnect, OSError, RuntimeError)
_RECEIVE_ERRORS = (*_SOCKET_ERRORS, ValueError, TimeoutError)


@dataclass
class _Operation:
    id: str
    action: str
    result: asyncio.Future[dict]
    progress: Callable | None
    context: dict
    verify_recovery: Callable[[], None] | None
    stop: threading.Event = field(default_factory=threading.Event)
    recovery_check: asyncio.Task | None = None

    def stop_callbacks(self) -> None:
        self.stop.set()

    def envelope(self, message_type, **fields) -> dict:
        return {"type": message_type, "id": self.id, "action": self.action, **fields}


@dataclass
class _Challenge:
    page_id: int
    target_id: str
    challenge_id: str
    stop: threading.Event = field(default_factory=threading.Event)

    def matches(self, message: dict) -> bool:
        return (message.get('page_id') == self.page_id and message.get('target_id') == self.target_id
                and message.get('challenge_id') == self.challenge_id)

    def envelope(self, kind: str, data: dict) -> dict:
        return {'type': kind, 'page_id': self.page_id, 'target_id': self.target_id,
                'challenge_id': self.challenge_id, 'data': data}


class ElectronBridge:
    def __init__(self, token: str, authority: str, *, cdp_url: str = "", diagnostics=None):
        self.diagnostics = diagnostics
        self._token = token
        self._authority = authority
        self._cdp_url = cdp_url
        self._socket: WebSocket | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._pending: dict[str, _Operation] = {}
        self._challenges: dict[str, _Challenge] = {}
        self._send_lock = asyncio.Lock()
        self.closing = False
        self._native_drained = threading.Event()
        self.shutdown = None
        self.solver_drained = None
        self.access_pages_closed = None
        self.connection_changed: Callable[[], None] | None = None
        self.page_limits = None
        self.workflow_timing = None

    @property
    def connected(self) -> bool:
        return self._socket is not None and not self.closing

    @property
    def can_settle_resources(self) -> bool:
        """The current socket still carries cleanup during orderly shutdown."""
        return self._socket is not None

    @property
    def disconnected_and_drained(self) -> bool:
        return self._socket is None and self._native_drained.is_set()

    def _mark_closing(self):
        was_connected = self.connected
        self.closing = True
        if was_connected and self.connection_changed is not None:
            self.connection_changed()

    async def _send(self, socket: WebSocket, message: dict) -> None:
        async with self._send_lock:
            await socket.send_json(message)

    async def connect(self, socket: WebSocket) -> None:
        if (self._socket is not None or self._pending or self.closing
                or socket.headers.get("host") != self._authority
                or socket.headers.get("origin") is not None):
            await socket.close(code=1008)
            return
        await socket.accept()
        drain = None
        workers: set[asyncio.Task] = set()

        def start_worker(coroutine):
            task = asyncio.create_task(coroutine)
            workers.add(task)
            task.add_done_callback(workers.discard)
            return task

        try:
            hello = await asyncio.wait_for(socket.receive_json(), timeout=5)
            token = hello.get("token") if isinstance(hello, dict) else None
            if not isinstance(token, str) or not hmac.compare_digest(token, self._token):
                await socket.close(code=1008)
                return
            if self._socket is not None or self._pending or self.closing:
                await socket.close(code=1008)
                return
            self._socket, self._loop = socket, asyncio.get_running_loop()
            if self.connection_changed is not None:
                self.connection_changed()
            observe(self.diagnostics, "native_status", hello.get("diagnostics_status"))
            limits = self.page_limits() if self.page_limits else None
            await self._send(socket, {"type": "ready", "log_level": getattr(self.diagnostics, "level", "info"),
                **({'page_limits': limits} if limits is not None else {}),
                **({'workflow_timing': self.workflow_timing} if self.workflow_timing else {})})
            while True:
                message = await socket.receive_json()
                if not isinstance(message, dict):
                    raise ValueError("Invalid Electron message")
                kind = message.get("type")
                if kind == 'diagnostics_status':
                    status = message.get('status')
                    if set(message) != {'type', 'status'} or not isinstance(status, dict):
                        raise ValueError('Invalid Electron diagnostics status')
                    observe(self.diagnostics, 'native_status', status)
                    continue
                if kind == 'access_pages_closed':
                    pages = message.get('page_ids')
                    if (set(message) != {'type', 'page_ids'} or not isinstance(pages, list)
                            or not 1 <= len(pages) <= 256
                            or any(type(page) is not int or page <= 0 for page in pages)
                            or len(pages) != len(set(pages))):
                        raise ValueError('Invalid access Page closure')
                    if self.access_pages_closed:
                        self.access_pages_closed(pages)
                    continue
                if kind == "shutdown":
                    if not self.closing:
                        self._mark_closing()
                        for pending in self._pending.values():
                            pending.stop_callbacks()
                        for challenge in self._challenges.values():
                            challenge.stop.set()
                        drain = asyncio.create_task(self._drain(socket, workers))
                    continue
                if kind in {'solve_cloudflare', 'cancel_cloudflare'}:
                    challenge_id = message.get('challenge_id')
                    if kind == 'cancel_cloudflare':
                        challenge = self._challenges.get(challenge_id) if isinstance(challenge_id, str) else None
                        if challenge is not None and challenge.matches(message):
                            challenge.stop.set()
                        continue
                    page_id, target_id = message.get('page_id'), message.get('target_id')
                    if (set(message) != {'type', 'page_id', 'target_id', 'challenge_id'}
                            or type(page_id) is not int or page_id <= 0
                            or not isinstance(target_id, str) or not re.fullmatch(r'[A-Fa-f0-9]{32}', target_id)
                            or not isinstance(challenge_id, str) or not re.fullmatch(r'[a-f0-9]{32}', challenge_id)
                            or challenge_id in self._challenges
                            or any(item.page_id == page_id or item.target_id == target_id for item in self._challenges.values())):
                        raise ValueError('Invalid challenge request')
                    if not self.closing:
                        challenge = _Challenge(page_id, target_id, challenge_id)
                        self._challenges[challenge_id] = challenge
                        start_worker(self._solve_cloudflare(socket, challenge))
                    continue
                request_id = message.get('id')
                pending = self._pending.get(request_id) if isinstance(request_id, str) else None
                if pending is None or message.get("action") != pending.action or pending.result.done():
                    raise ValueError("Stale Electron result")
                data = message.get("data")
                if not isinstance(data, dict):
                    raise ValueError("Invalid Electron data")
                if kind == "verify_recovery_authority":
                    check_id = message.get("check_id")
                    if (pending.action != "local_paper_body" or data != {}
                            or not isinstance(check_id, str) or not re.fullmatch(r"[a-f0-9]{32}", check_id)):
                        raise ValueError("Invalid recovery authority request")
                    if not pending.stop.is_set():
                        if pending.recovery_check and not pending.recovery_check.done():
                            await self._callback(socket, pending, pending.stop, pending.envelope(
                                "verify_recovery_authority_result", check_id=check_id, data={"allowed": False}))
                        else:
                            pending.recovery_check = start_worker(self._verify_recovery(socket, pending, check_id))
                elif kind == "progress":
                    if pending.progress:
                        if "recovery_action" in data:
                            data = {**data, "recovery_action": normalize_recovery_action(data["recovery_action"])}
                        pending.progress(data)
                elif kind == "result":
                    if 'recovery' in data:
                        data = {**data, 'recovery': normalize_recovery(data['recovery'])}
                    # Main already records these terminal outcomes. Repeating
                    # synchronous diagnostics on the receive loop would keep
                    # the completed native Future and its Paper occupied.
                    if pending.action not in _PAPER_ACTIONS:
                        self._observe_result(pending, data)
                    if pending.action == 'release_workflow_pages' and type(data.get('released')) is not bool:
                        # Keep the captured Future pending for the existing
                        # disconnect drain when Main cannot confirm loan release.
                        raise ValueError("WoS page release was not confirmed")
                    pending.stop_callbacks()
                    pending.result.set_result(data)
                else:
                    raise ValueError("Unexpected Electron message")
        except _RECEIVE_ERRORS:
            pass
        finally:
            owned_connection = self._socket is socket
            if owned_connection:
                self._mark_closing()
                self._socket = None
                for challenge in self._challenges.values():
                    challenge.stop.set()
                for pending in self._pending.values():
                    pending.stop_callbacks()
                    if pending.result.done():
                        continue
                    if pending.action not in _CONTROL_ACTIONS:
                        observe(self.diagnostics, "event", "bridge_disconnected", {
                            **pending.context, "code": "bridge_disconnected", "outcome": "uncertain"})
                    if pending.progress:
                        pending.progress({"message": "Electron disconnected; waiting for native resource release, no replay"})
                if any(not pending.result.done() and pending.action not in _CONTROL_ACTIONS
                       for pending in self._pending.values()):
                    observe(self.diagnostics, "native_status", {"available": False, "incomplete": True})
                if self._native_drained.is_set():
                    self.finish_disconnected()
            try:
                await socket.close()
            except _SOCKET_ERRORS:
                pass
            if workers:
                await asyncio.gather(*workers)
            if owned_connection and self.solver_drained is not None:
                self.solver_drained()
            if drain is not None:
                # Uvicorn waits for this socket handler before lifespan teardown.
                # Leave pending native results for teardown to mark uncertain once
                # Main has finished its escaped saves and stopped this process.
                if drain.cancel():
                    await asyncio.gather(drain, return_exceptions=True)
                else:
                    await drain

    def _observe_result(self, pending: _Operation, data: dict) -> None:
        if pending.action in _CONTROL_ACTIONS:
            return
        observe(self.diagnostics, "native_status", data.get("diagnostics_status"))
        diagnostic = normalize_browser_diagnostic(data.get("diagnostic")) or {}
        outcome = data.get("outcome")
        if outcome is None:
            outcome = ("failed" if diagnostic else "retrieved" if data.get("image_base64")
                       else "downloaded" if data.get("filename") else "queried" if type(data.get("total")) is int
                       else "no_result")
        observe(self.diagnostics, "event", "task_finished", {**pending.context, **diagnostic, "outcome": outcome})

    async def _callback(self, socket, pending: _Operation, stop: threading.Event, message: dict) -> None:
        try:
            async with self._send_lock:
                if (not stop.is_set() and not pending.stop.is_set() and self._socket is socket
                        and self._pending.get(pending.id) is pending and not pending.result.done()):
                    await socket.send_json(message)
        except _SOCKET_ERRORS:
            pass

    async def _verify_recovery(self, socket, pending: _Operation, check_id: str) -> None:
        allowed = False
        try:
            if pending.verify_recovery is not None and not pending.stop.is_set():
                await asyncio.to_thread(pending.verify_recovery)
                allowed = True
        except Exception:
            pass
        pending.recovery_check = None
        await self._callback(socket, pending, pending.stop, pending.envelope(
            "verify_recovery_authority_result", check_id=check_id, data={"allowed": allowed}))

    async def _challenge_send(self, socket, challenge: _Challenge, kind: str, data: dict) -> None:
        try:
            async with self._send_lock:
                if (self._socket is socket and (not self.closing or kind == 'solve_cloudflare_result')
                        and self._challenges.get(challenge.challenge_id) is challenge
                        and (kind == 'solve_cloudflare_result' or not challenge.stop.is_set())):
                    await socket.send_json(challenge.envelope(kind, data))
        except _SOCKET_ERRORS:
            challenge.stop.set()

    async def _solve_cloudflare(self, socket, challenge: _Challenge) -> None:
        async def progress(data):
            await self._challenge_send(socket, challenge, 'cloudflare_progress', data)

        # Pydoll is asynchronous: a waiting tab consumes no global executor slot.
        worker = asyncio.create_task(solve_cloudflare(self._cdp_url,
            challenge.stop, target_id=challenge.target_id, progress=progress))
        try:
            try:
                data = await asyncio.shield(worker)
            except asyncio.CancelledError:
                challenge.stop.set()
                await worker  # Cancellation is not resource settlement; await the actual CDP cleanup.
                raise
            if challenge.stop.is_set():
                data = {'outcome': 'not_executed', 'reason': 'canceled'}
            await self._challenge_send(socket, challenge, 'solve_cloudflare_result', data)
        finally:
            self._challenges.pop(challenge.challenge_id, None)

    def native_drained(self):
        """Main's disconnected drain confirms that no issued native write is still active."""
        def confirm():
            self._mark_closing()
            self._native_drained.set()
            self.finish_disconnected()

        if self._loop is not None:
            self._loop.call_soon_threadsafe(confirm)

    def finish_disconnected(self):
        """Release pending results once the native owner confirms settlement."""
        if self._socket is None:
            self._native_drained.set()
            for pending in self._pending.values():
                if not pending.result.done():
                    pending.result.set_exception(ElectronDisconnected(
                        "Electron disconnected; operation result is unconfirmed"))

    def wait_for_native_drain(self):
        """A detached Workflow Page can outlive its last request Future."""
        self._native_drained.wait()

    async def _drain(self, socket: WebSocket, workers: set[asyncio.Task]):
        if self.shutdown:
            await self.shutdown()
        if workers:
            await asyncio.gather(*workers)
        try:
            await self._send(socket, {"type": "shutdown_ready"})
        except _SOCKET_ERRORS:
            pass

    async def _execute(self, action: str, data: dict, progress: Callable | None, verify_recovery: Callable | None,
                       dispatch_ack: Future | None = None) -> dict:
        if action not in _CONTROL_ACTIONS | _BUSINESS_ACTIONS:
            raise ValueError('Unsupported native operation')
        if verify_recovery is not None and action != 'local_paper_body':
            raise ValueError('Only a local body operation can verify its file association')
        if action in {'extract_paper_metadata', 'extract_paper_pdf_clues'} and (
                not isinstance(data, dict) or action == 'extract_paper_metadata' and type(data.get('wantAbstract')) is not bool
                or action == 'extract_paper_pdf_clues' and 'wantAbstract' in data
                or 'reader_access_only' in data and (action != 'extract_paper_pdf_clues' or data['reader_access_only'] is not True)
                or type(data.get('deadline_ms')) is not int or data['deadline_ms'] <= 0):
            raise ValueError('Invalid native extraction parameters')
        socket = self._socket
        # Normal exit closes execution admission first. Captured owners still
        # need this same authenticated receive loop to settle their resources.
        if socket is None or self.closing and action not in _RESOURCE_ACTIONS:
            raise ElectronDisconnected("Electron runtime is unavailable")
        request_id = uuid4().hex
        result = asyncio.get_running_loop().create_future()
        context = {key: data[key] for key in _CONTEXT_FIELDS if key in data}
        scope = data.get("service_scope")
        if isinstance(scope, dict):
            context.update({key: scope[key] for key in ("config_revision", "user_state_revision") if key in scope})
        context.update(request_id=request_id, action=action)
        pending = self._pending[request_id] = _Operation(request_id, action, result, progress, context, verify_recovery)
        if action not in _CONTROL_ACTIONS:
            data = {**data, "log_level": getattr(self.diagnostics, "level", "info")}
            observe(self.diagnostics, "event", "task_started", context)
        try:
            try:
                await self._send(socket, pending.envelope("execute", data=data))
                if dispatch_ack is not None:
                    dispatch_ack.set_result(None)
            except _SOCKET_ERRORS:
                # Dispatch may have reached Main. Trigger controlled teardown and
                # leave this request pending until native writes have drained.
                try:
                    await socket.close()
                except _SOCKET_ERRORS:
                    pass
            return await result
        finally:
            pending.stop_callbacks()
            if pending.recovery_check is not None:
                # Its read may still use the Coordinator's held Workspace descriptor.
                await pending.recovery_check
            self._pending.pop(request_id, None)

    def execute(self, action: str, data: dict, progress: Callable | None = None, *,
                verify_recovery: Callable[[], None] | None = None) -> Future[dict]:
        """Register from a business worker; await the result outside its stop mutex."""
        if self._loop is None:
            raise ElectronDisconnected("Electron has not connected")
        dispatch_ack = Future() if action in {'stream_paper_body', 'native_paper_body'} else None
        future = asyncio.run_coroutine_threadsafe(self._execute(action, data, progress, verify_recovery, dispatch_ack),
                                                 self._loop)
        if dispatch_ack is not None:
            future.dispatch_ack = dispatch_ack
        return future

    async def _cancel(self, workflow_id: str | None, task_id: str | None) -> bool:
        pending = [operation for operation in self._pending.values() if not operation.result.done()
                   and (workflow_id is None or operation.context.get("workflow_id") == workflow_id)
                   and (task_id is None or operation.context.get("task_id") == task_id)]
        for operation in pending:
            operation.stop_callbacks()
        socket = self._socket
        if socket is None:
            return False
        sent = False
        for operation in pending:
            if operation.result.done():
                continue
            try:
                await self._send(socket, operation.envelope("cancel"))
                sent = True
            except _SOCKET_ERRORS:
                break
        return sent

    def _schedule_cancel(self, workflow_id: str, task_id: str | None = None) -> Future[bool] | None:
        if self._loop is not None:
            return asyncio.run_coroutine_threadsafe(self._cancel(workflow_id, task_id), self._loop)
        return None

    def cancel_workflow(self, workflow_id: str) -> Future[bool] | None:
        return self._schedule_cancel(workflow_id)

    def cancel_task(self, workflow_id: str, task_id: str) -> Future[bool] | None:
        return self._schedule_cancel(workflow_id, task_id)

    def refresh_page_limits(self, limits: dict[str, int]) -> Future[None] | None:
        async def refresh():
            async with self._send_lock:
                # Settlement runs outside the settings lock. Recheck the accepted
                # pair at the ordered write so an older effect cannot undo a newer one.
                if self.connected and self.page_limits() == limits:
                    await self._socket.send_json({'type': 'page_limits', 'page_limits': limits})
        if self._loop is not None:
            return asyncio.run_coroutine_threadsafe(refresh(), self._loop)
        return None
