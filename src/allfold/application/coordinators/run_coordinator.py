"""Admission, cancellation and settlement of the foreground Run."""

from __future__ import annotations

import logging
import secrets
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path

from allfold.application.history import observe, finish_run
from allfold.application.integrated_run import run_integrated, validate_selection
from allfold.application.monitor import RunResult
from allfold.application.run_commit import RunWorkspaceSnapshot, capture_run_workspace
from allfold.application.wos_discovery import WoSDiscoveryStage
from allfold.config import load_config
from allfold.persistence.paper_repository import LibraryError
from allfold.persistence.safe_write import CompareReadError, ContentChangedError
from allfold.progress import (
    PROGRESS_STAGES,
    ActivitySnapshot,
    ProgressEvent,
    ProgressStage,
    ProgressState,
)
from allfold.recovery_diagnostics import RecoverySummary, merge_recovery

LOGGER = logging.getLogger(__name__)

__all__ = [
    "CoordinatorStatus",
    "StartOutcome",
    "UnexpectedRunError",
    "StartResult",
    "CoordinatorSnapshot",
    "RunCoordinator",
]


class CoordinatorStatus(str, Enum):
    IDLE = "IDLE"
    RUNNING = "RUNNING"
    FINISHED = "FINISHED"


class StartOutcome(str, Enum):
    STARTED = "STARTED"
    ALREADY_RUNNING = "ALREADY_RUNNING"
    START_FAILED = "START_FAILED"


@dataclass(frozen=True)
class UnexpectedRunError:
    category: str
    message: str


@dataclass(frozen=True)
class StartResult:
    outcome: StartOutcome


@dataclass(frozen=True)
class CoordinatorSnapshot:
    status: CoordinatorStatus
    progress_stage: ProgressStage | None
    started_at: datetime | None
    finished_at: datetime | None
    result: RunResult | None
    unexpected_error: UnexpectedRunError | None
    provider: str | None = None
    stage_index: int | None = None
    stage_total: int = len(PROGRESS_STAGES)
    activities: tuple[ActivitySnapshot, ...] = ()
    stage_started_at: datetime | None = None
    last_activity_at: datetime | None = None
    worker_alive: bool = False
    inactivity_warning: bool = False
    task_id: str | None = None
    browser_active: bool = False
    waiting_for_user: bool = False

    @property
    def current_activity(self) -> ActivitySnapshot | None:
        return max(self.activities, key=lambda activity: activity.updated_at, default=None)


class RunCoordinator:
    """Coordinate one transient production run without persisting run state."""

    def __init__(self, config_path: Path, *, run_slot=None, diagnostics=None, pacing_state=None,
                 workspace_tasks=None, collection_service=None, wos_stage: WoSDiscoveryStage | None = None) -> None:
        self.diagnostics = diagnostics
        self.workspace_tasks, self.collection_service = workspace_tasks, collection_service
        self._wos_stage = wos_stage
        self._uses_browser = False
        self._task_id = None
        self._config_path = config_path
        self.pacing_state = pacing_state if pacing_state is not None else {}
        self._run_slot = run_slot or threading.Lock()
        self._slot_owned = False
        self._lock = threading.Lock()
        self._status = CoordinatorStatus.IDLE
        self._progress_state = ProgressState()
        self._started_at: datetime | None = None
        self._finished_at: datetime | None = None
        self._result: RunResult | None = None
        self._unexpected_error: UnexpectedRunError | None = None
        self._worker: threading.Thread | None = None
        self._cancel_event = threading.Event()
        self._closed = False

    def start(self, *, inputs=None) -> StartResult:
        """Start a production run on a dedicated worker if none is active."""

        with self._lock:
            if self._closed:
                return StartResult(StartOutcome.START_FAILED)
            if self._status is CoordinatorStatus.RUNNING:
                return StartResult(StartOutcome.ALREADY_RUNNING)

            if not self._run_slot.acquire(blocking=False):
                return StartResult(StartOutcome.ALREADY_RUNNING)
            self._slot_owned = True
            self._task_id = secrets.token_hex(16)
            observe(self.diagnostics, "begin", "run", self._task_id, provider="integrated")
            self._status = CoordinatorStatus.RUNNING
            self._progress_state = ProgressState()
            self._started_at = datetime.now(timezone.utc)
            self._finished_at = None
            self._result = None
            self._unexpected_error = None
            self._cancel_event = threading.Event()
            try:
                if inputs is None and self.workspace_tasks is not None:
                    inputs = self.workspace_tasks.capture_inputs()
                config = inputs.config if inputs is not None else load_config(self._config_path)
                validate_selection(config)
                if inputs is not None:
                    inputs.verify(browser='wos' in config.enabled_providers)
                workspace = capture_run_workspace(self._config_path, config, inputs=inputs)
            except (LibraryError, ValueError, CompareReadError, ContentChangedError, OSError) as error:
                self._status = CoordinatorStatus.FINISHED
                self._finished_at = datetime.now(timezone.utc)
                self._unexpected_error = UnexpectedRunError(category=type(error).__name__,message=str(error))
                self._release_slot()
                observe(self.diagnostics, "finish", self._task_id, "failed", details={"reason":"workspace_changed"})
                return StartResult(StartOutcome.START_FAILED)
            self._uses_browser = workspace.wos_access is not None and self._wos_stage is not None
            task_id, cancel = self._task_id, self._cancel_event
            lifecycle = None

            def run():
                try:
                    self._run_worker(task_id, workspace, cancel)
                finally:
                    if lifecycle is not None:
                        lifecycle.release()

            worker = threading.Thread(target=run, name="allfold-run")
            self._worker = worker
            try:
                if self.workspace_tasks is not None:
                    lifecycle = self.workspace_tasks.register_foreground(inputs,
                        cancel=lambda: self.cancel(task_id), wait=worker.join, browser=self._uses_browser)
                # 在线程启动成功前保持锁，避免暴露 RUNNING + 尚未启动 worker 的瞬时状态。
                worker.start()
            except Exception as error:
                if lifecycle is not None:
                    lifecycle.release()
                workspace.close()
                self._status = CoordinatorStatus.FINISHED
                self._finished_at = datetime.now(timezone.utc)
                self._result = None
                self._unexpected_error = UnexpectedRunError(
                    category=type(error).__name__,
                    message="The monitor worker could not be started.",
                )
                self._release_slot()
                observe(self.diagnostics, "finish", self._task_id, "failed", details={"reason":"failed"})
                start_error = error
            else:
                start_error = None

        if start_error is not None:
            LOGGER.error(
                "Failed to start monitor worker",
                exc_info=(
                    type(start_error),
                    start_error,
                    start_error.__traceback__,
                ),
            )
            return StartResult(StartOutcome.START_FAILED)

        return StartResult(StartOutcome.STARTED)

    def cancel(self, task_id: str) -> bool:
        with self._lock:
            if self._status is not CoordinatorStatus.RUNNING or self._task_id != task_id:
                return False
            self._cancel_event.set()
            stage = self._wos_stage if self._uses_browser else None
        if stage is not None:
            stage.cancel(task_id)
        return True

    def prepare_browser_reset(self) -> tuple[str, threading.Thread] | None:
        """Latch cancellation before the reset reservation can obstruct the native stage."""
        with self._lock:
            if self._status is not CoordinatorStatus.RUNNING or not self._uses_browser:
                return None
            assert self._task_id is not None and self._worker is not None
            self._cancel_event.set()
            return self._task_id, self._worker

    def shutdown(self):
        with self._lock:
            self._closed = True
            target = self._task_id
        if target is not None:
            self.cancel(target)

    def join(self):
        worker = self._worker
        if worker is not None and worker is not threading.current_thread():
            worker.join()

    def _release_slot(self):
        if self._slot_owned:
            self._slot_owned = False
            self._run_slot.release()

    def snapshot(self) -> CoordinatorSnapshot:
        """Copy current transient state under the coordinator lock."""

        now = datetime.now(timezone.utc)
        with self._lock:
            worker_alive = (
                self._status is CoordinatorStatus.RUNNING
                and self._worker is not None
                and self._worker.is_alive()
            )
            progress = self._progress_state.snapshot(
                at=now,
                active=self._status is CoordinatorStatus.RUNNING and worker_alive,
            )
            browser_active, waiting_for_user = (self._wos_stage.activity(self._task_id)
                if self._uses_browser and self._status is CoordinatorStatus.RUNNING else (False, False))
            return CoordinatorSnapshot(
                task_id=self._task_id,
                browser_active=browser_active,
                waiting_for_user=waiting_for_user,
                provider="integrated" if self._task_id is not None else None,
                status=self._status,
                progress_stage=progress.progress_stage,
                started_at=self._started_at,
                finished_at=self._finished_at,
                result=self._result,
                unexpected_error=self._unexpected_error,
                stage_index=progress.stage_index,
                stage_total=progress.stage_total,
                activities=progress.activities,
                stage_started_at=progress.stage_started_at,
                last_activity_at=progress.last_activity_at,
                worker_alive=worker_alive,
                inactivity_warning=progress.inactivity_warning,
            )

    def _update_progress(self, event: ProgressEvent) -> None:
        with self._lock:
            if self._status is CoordinatorStatus.RUNNING:
                self._progress_state.apply(
                    event,
                    at=datetime.now(timezone.utc),
                )

    def _run_worker(self, task_id: str, workspace: RunWorkspaceSnapshot, cancel_event: threading.Event) -> None:
        result: RunResult | None = None
        unexpected_error: UnexpectedRunError | None = None
        recovery = RecoverySummary()
        stage = self._wos_stage if workspace.wos_access is not None else None

        def observe_recovery(event, details):
            recovery.record(event, details)
            observe(self.diagnostics, 'event', event, {**details, 'task_id': task_id, 'workflow_id': task_id})

        try:
            with workspace:
                result = run_integrated(self._config_path, progress_callback=self._update_progress,
                    workspace_snapshot=workspace, cancel_event=cancel_event,
                    wos_stage=stage.execute_stage if stage is not None else None, workflow_id=task_id,
                    recovery_observer=observe_recovery, pacing_state=self.pacing_state,
                    workspace_tasks=self.workspace_tasks, collection_service=self.collection_service)
        except BaseException as error:
            LOGGER.exception("Unexpected exception during monitor run")
            unexpected_error = UnexpectedRunError(
                category=type(error).__name__,
                message="The monitor run stopped because of an unexpected internal error.",
            )
        finally:
            diagnostic, native_recovery = stage.take_observations(task_id) if stage is not None else (None, None)
            with self._lock:
                self._result = result if unexpected_error is None else None
                self._unexpected_error = unexpected_error
                self._finished_at = datetime.now(timezone.utc)
                self._status = CoordinatorStatus.FINISHED
                self._release_slot()
                finish_run(self.diagnostics, task_id, self._result, diagnostic=diagnostic,
                           recovery=merge_recovery(recovery.snapshot(), native_recovery))
