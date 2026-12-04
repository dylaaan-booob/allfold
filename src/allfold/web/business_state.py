"""Bounded invalidations for the trusted renderer, independent of native work."""

from __future__ import annotations

import asyncio
import hmac
import json
import re
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from uuid import uuid4

from anyio import CancelScope
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

from allfold.persistence.paper_repository import StaleWriteError
from allfold.persistence.safe_write import ContentChangedError

CONTEXT_HEADER = "X-Allfold-State-Context"
_DOMAINS = {
    "login", "library", "library-cover-search", "library-cover-image", "settings", "history",
    "browser-services", "credentials", "workspace-structure", "paper", "paper-availability", "research-workspace",
    "research-search", "mcp-status",
}
_STATE_PATHS = {
    "/api/login/state", "/api/ui/settings",
    "/api/history", "/api/ui/browser-services", "/api/ui/workspace",
}
_RESOURCE = re.compile(r"[a-zA-Z0-9_-]{1,96}\Z")
_AUTH_TIMEOUT = 3
_SEND_TIMEOUT = 5
_MAX_AUTH_BYTES = 256
_MAX_SUBSCRIBERS = 16
_SOCKET_ERRORS = (WebSocketDisconnect, OSError, RuntimeError, TimeoutError)


@dataclass(eq=False)
class _Subscriber:
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    stopped: asyncio.Event = field(default_factory=asyncio.Event)
    done: asyncio.Event = field(default_factory=asyncio.Event)
    pending: set[tuple[str, str | None]] = field(default_factory=set)
    authenticated: bool = False
    resync: str | None = None


class BusinessChanges:
    """Collect lightweight hints from any thread without waiting for a client."""

    def __init__(self, *, capacity: int = 64):
        self._capacity = capacity
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._subscribers: set[_Subscriber] = set()
        self._scheduled = False
        self._closed = True
        self._stream = uuid4().hex
        self._context = self._sequence = 0

    def start(self) -> None:
        with self._lock:
            self._loop = asyncio.get_running_loop()
            self._closed = False

    @property
    def context_stamp(self) -> str:
        with self._lock:
            return f"{self._stream}.{self._context}"

    def publish(self, domain: str, resource: str | None = None) -> None:
        self.publish_resources(domain, (resource,))

    def publish_resources(self, domain: str, resources: Iterable[str | None]) -> None:
        if domain not in _DOMAINS:
            return
        batch = set()
        for resource in resources:
            # An unrepresentable resource still invalidates the view.
            key = resource if isinstance(resource, str) and _RESOURCE.fullmatch(resource) else None
            batch.add((domain, key))
            if len(batch) > self._capacity:
                break
        if not batch:
            return
        with self._lock:
            if self._closed:
                return
            self._sequence += 1
            for subscriber in self._subscribers:
                if subscriber.authenticated and subscriber.resync != "overflow":
                    subscriber.pending.update(batch)
                    if len(subscriber.pending) > self._capacity:
                        subscriber.pending.clear()
                        subscriber.resync = "overflow"
            self._schedule_wake()

    def advance_context(self) -> None:
        with self._lock:
            self._context += 1
            self._sequence += 1
            for subscriber in self._subscribers:
                if subscriber.authenticated:
                    subscriber.pending.clear()
                    subscriber.resync = "context"
            self._schedule_wake()

    def _schedule_wake(self) -> None:
        # At most one loop callback is outstanding, even when producers outpace
        # the loop. Only the loop touches asyncio Events.
        if not self._scheduled and not self._closed and self._subscribers:
            self._scheduled = True
            try:
                self._loop.call_soon_threadsafe(self._wake_subscribers)
            except RuntimeError:
                self._scheduled = False

    def _wake_subscribers(self) -> None:
        with self._lock:
            self._scheduled = False
            for subscriber in self._subscribers:
                if subscriber.pending or subscriber.resync:
                    subscriber.wake.set()

    def stop(self) -> tuple[_Subscriber, ...]:
        with self._lock:
            self._closed = True
            subscribers = tuple(self._subscribers)
            for subscriber in subscribers:
                subscriber.pending.clear()
                subscriber.stopped.set()
        return subscribers

    async def close(self) -> None:
        subscribers = self.stop()
        await asyncio.gather(*(subscriber.done.wait() for subscriber in subscribers))

    def _message(self, kind: str) -> dict:
        return {"type": kind, "stream": self._stream, "context": self._context, "sequence": self._sequence}

    async def _send_changes(self, socket: WebSocket, subscriber: _Subscriber, ready: dict) -> int:
        await asyncio.wait_for(socket.send_json(ready), _SEND_TIMEOUT)
        while True:
            await subscriber.wake.wait()
            with self._lock:
                if self._closed:
                    return 1001
                subscriber.wake.clear()
                if not subscriber.pending and not subscriber.resync:
                    continue
                frame = self._message("resync" if subscriber.resync else "changed")
                if subscriber.resync:
                    frame["reason"] = subscriber.resync
                pending, subscriber.pending = subscriber.pending, set()
                subscriber.resync = None
            if pending:
                frame["changes"] = [
                    {"domain": domain, **({"resource": resource} if resource is not None else {})}
                    for domain, resource in sorted(pending, key=lambda pair: (pair[0], pair[1] or ""))
                ]
            await asyncio.wait_for(socket.send_json(frame), _SEND_TIMEOUT)

    async def connect(self, socket: WebSocket, token: str) -> None:
        with self._lock:
            subscriber = None
            if not self._closed and len(self._subscribers) < _MAX_SUBSCRIBERS:
                subscriber = _Subscriber()
                self._subscribers.add(subscriber)
        if subscriber is None:
            await socket.close(code=1013)
            return

        code = 1008
        tasks = []
        try:
            await asyncio.wait_for(socket.accept(), _SEND_TIMEOUT)
            frame_task = asyncio.create_task(socket.receive())
            stop_task = asyncio.create_task(subscriber.stopped.wait())
            tasks = [frame_task, stop_task]
            done, _ = await asyncio.wait(tasks, timeout=_AUTH_TIMEOUT, return_when=asyncio.FIRST_COMPLETED)
            if stop_task in done:
                code = 1001
                return
            if frame_task not in done:
                return
            frame = frame_task.result()
            if frame["type"] == "websocket.disconnect":
                code = None
                return
            raw = frame.get("text")
            if not isinstance(raw, str) or len(raw) > _MAX_AUTH_BYTES or not raw.isascii():
                return
            value = json.loads(raw)
            if (not isinstance(value, dict) or set(value) != {"type", "token"} or value["type"] != "auth"
                    or not isinstance(value["token"], str) or not value["token"].isascii()
                    or not hmac.compare_digest(value["token"], token)):
                return
            with self._lock:
                if self._closed:
                    code = 1001
                    return
                subscriber.authenticated = True
                ready = self._message("ready")
            receiver = asyncio.create_task(socket.receive())
            sender = asyncio.create_task(self._send_changes(socket, subscriber, ready))
            tasks = [receiver, sender, stop_task]
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            if stop_task in done:
                code = 1001
            elif receiver in done:
                code = None if receiver.cancelled() or receiver.result()["type"] == "websocket.disconnect" else 1008
            else:
                code = sender.result()
        except ValueError:
            pass
        except _SOCKET_ERRORS:
            code = 1011 if subscriber.authenticated else 1008
        finally:
            for task in tasks:
                task.cancel()
            try:
                with CancelScope(shield=True):
                    await asyncio.gather(*tasks, return_exceptions=True)
                    if code is not None:
                        await asyncio.wait_for(socket.close(code=code), _SEND_TIMEOUT)
            except _SOCKET_ERRORS:
                pass
            finally:
                with self._lock:
                    self._subscribers.discard(subscriber)
                subscriber.done.set()


def require_paper_context(request: Request) -> None:
    """Validate the request's captured context under the settings admission lock."""
    if request.state.paper_context != request.app.state.business_changes.context_stamp:
        raise StaleWriteError('Repository context changed')


def require_library_context(request: Request) -> None:
    """Validate the captured renderer context at Library write admission."""
    if request.state.library_context != request.app.state.business_changes.context_stamp:
        raise ContentChangedError('Library context changed')


def trusted_renderer(request: Request, authority: str) -> bool:
    return (request.scope["scheme"] == "http" and request.headers.getlist("host") == [authority]
            and request.headers.getlist("origin") in ([], [f"http://{authority}"])
            and request.headers.getlist("sec-fetch-site") in ([], ["same-origin"]))


def install_business_state(app: FastAPI, changes: BusinessChanges, *, authority: str, token: str) -> None:
    origin = f"http://{authority}"

    @app.get("/api/business/bootstrap")
    def business_bootstrap(request: Request):
        trusted = trusted_renderer(request, authority)
        return JSONResponse({"token": token} if trusted else {"message": "Untrusted renderer"},
                            status_code=200 if trusted else 403, headers={"Cache-Control": "no-store"})

    @app.websocket("/api/business/ws")
    async def business_socket(socket: WebSocket):
        if (socket.scope["scheme"] != "ws" or socket.headers.getlist("host") != [authority]
                or socket.headers.getlist("origin") != [origin]):
            await socket.close(code=1008)
            return
        await changes.connect(socket, token)

    @app.middleware("http")
    async def business_read_context(request: Request, call_next):
        path = request.url.path
        paper_path = path == "/api/papers" or path.startswith("/api/papers/")
        research_path = path == "/api/research/workspaces" or path.startswith("/api/research/workspaces/")
        deletion_path = path in ("/api/papers/deletion/preview", "/api/papers/deletion/confirm")
        repository_request = paper_path or research_path or path == "/api/ui/workspace"
        library_request = path == "/api/ui/library" or path.startswith("/api/ui/library/")
        guarded = repository_request or library_request
        if guarded or request.method == "GET" and path in _STATE_PATHS:
            stamp = changes.context_stamp
            expected = request.headers.get(CONTEXT_HEADER) if guarded else None
            message = "Library context changed" if library_request else "Repository context changed"
            must_supply_context = request.method == "POST" and (research_path or deletion_path)
            if (must_supply_context or expected is not None) and expected != stamp:
                return _context_conflict(message, stamp)
            if paper_path or research_path:
                request.state.paper_context = stamp
            if library_request:
                request.state.library_context = stamp
            response = await call_next(request)
            if guarded and request.method == "GET" and (current := changes.context_stamp) != stamp:
                return _context_conflict(message, current)
            response.headers[CONTEXT_HEADER] = stamp
            return response
        return await call_next(request)


def _context_conflict(message: str, stamp: str) -> JSONResponse:
    return JSONResponse({"message": message}, status_code=409,
                        headers={"Cache-Control": "no-store", CONTEXT_HEADER: stamp})
