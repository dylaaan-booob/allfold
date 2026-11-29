"""One foreground execution per owner, registered with the existing task Host."""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import Event, Thread, current_thread
from uuid import uuid4


LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class ExecutionSnapshot:
    task_id: str
    started_at: datetime
    finished_at: datetime | None
    cancel_requested: bool
    resources_released: bool
    worker_alive: bool


@dataclass(eq=False)
class _Execution:
    task_id: str
    cancel_native: object
    release_resources: object
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    stop: Event = field(default_factory=Event)
    settled: Event = field(default_factory=Event)
    finished_at: datetime | None = None
    released: bool = False
    notified: bool = False
    worker: Thread | None = None
    registration: object = None

    def join(self):
        worker = self.worker
        if worker is not None and worker is not current_thread():
            worker.join()


class ForegroundExecution:
    """Compose a coordinator's mutex and its own resource-release decision."""

    def __init__(self, mutex, *, on_change=None):
        self._mutex = mutex
        self._current = None
        self._on_change = on_change
        self.closed = False

    def changed(self):
        """Mark the owner snapshot dirty without taking an application lock."""
        if self._on_change is not None:
            self._on_change()

    def _request_cancel(self, task):
        # The Host also calls this while holding its own lock. Do not enter the
        # coordinator mutex here: release takes those locks in the reverse order.
        if not task.stop.is_set():
            task.stop.set()
            self.changed()

    @property
    def occupied(self):
        with self._mutex:
            return self._current is not None and not self._current.released

    def begin(self, *, cancel_native=None, release_resources=None):
        with self._mutex:
            if self.closed or self.occupied:
                raise ValueError('Foreground task admission is closed or occupied')
            task = self._current = _Execution(uuid4().hex, cancel_native, release_resources)
            return task

    def launch(self, task, work, *, name, host, inputs, rollback=None, on_finished=None, **scope):
        """Caller publishes initial business state and holds admission until launch."""
        def execute():
            try:
                result = work()
            finally:
                self.finish(task)
            if on_finished is not None:
                try:
                    on_finished(result)
                except Exception:
                    LOGGER.exception('Could not record foreground task completion')

        try:
            worker = Thread(target=execute, name=name)
            if host is not None:
                task.registration = host.register_foreground(inputs, **scope,
                    request_cancel=lambda: self._request_cancel(task),
                    cancel=lambda: self.cancel(task.task_id), wait=task.settled.wait)
            task.worker = worker
            worker.start()
        except BaseException:
            task.worker = None
            try:
                if rollback is not None:
                    rollback()
            finally:
                self.finish(task)
            raise
        self.changed()

    def finish(self, task):
        with self._mutex:
            if task.finished_at is not None:
                return
            task.finished_at = datetime.now(timezone.utc)
            self.changed()
        try:
            if task.release_resources is not None and not task.release_resources(task):
                return
            with self._mutex:
                if task.registration is not None:
                    task.registration.release()
                    task.registration = None
                task.cancel_native = task.release_resources = None
                task.released = True
                self.changed()
        finally:
            task.settled.set()

    def cancel(self, task_id):
        with self._mutex:
            task = self._current
            if task is None or task.task_id != task_id or task.finished_at is not None:
                return False
            self._request_cancel(task)
            notify = None if task.notified else task.cancel_native
            task.notified = True
        if notify is not None:
            try:
                notify(task.task_id)
            except Exception:
                LOGGER.exception('Could not send foreground task cancellation')
        return True

    def shutdown(self):
        with self._mutex:
            self.closed = True
            task = self._current
        if task is not None:
            self.cancel(task.task_id)

    def join(self):
        with self._mutex:
            task = self._current
        if task is not None:
            task.join()

    def snapshot(self):
        with self._mutex:
            task = self._current
            if task is not None:
                return ExecutionSnapshot(task.task_id, task.started_at, task.finished_at,
                    task.stop.is_set(), task.released, bool(task.worker and task.worker.is_alive()))
