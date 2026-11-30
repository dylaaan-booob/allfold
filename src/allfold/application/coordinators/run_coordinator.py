"""Admission, cancellation and settlement of the foreground Run."""

from __future__ import annotations

import logging
import threading
from contextlib import nullcontext
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path

from allfold.application.coordinators.foreground import ForegroundExecution
from allfold.application.history import observe, finish_run
from allfold.application.integrated_run import run_integrated, validate_selection
from allfold.application.monitor import RunResult
from allfold.application.run_commit import RunWorkspaceSnapshot, capture_run_workspace
from allfold.application.run_inputs import RunInputs
from allfold.application.wos_discovery import WoSDiscoveryStage
from allfold.config import load_config
from allfold.persistence.paper_repository import PaperStorageError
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
    inputs: RunInputs | None = None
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
    cancel_requested: bool = False
    resources_released: bool = True

    @property
    def current_activity(self) -> ActivitySnapshot | None:
        return max(self.activities, key=lambda activity: activity.updated_at, default=None)


class RunCoordinator:
    """Coordinate one transient production run without persisting run state."""

    def __init__(self, config_path: Path, *, run_slot=None, diagnostics=None, pacing_state=None,
                 workspace_tasks=None, collection_service=None, wos_stage: WoSDiscoveryStage | None = None,
                 on_change=None) -> None:
        self.diagnostics = diagnostics
        self.workspace_tasks, self.collection_service = workspace_tasks, collection_service
        self._wos_stage = wos_stage
        self._uses_browser = False
        self._config_path = config_path
        self.pacing_state = pacing_state if pacing_state is not None else {}
        self._run_slot = run_slot or threading.Lock()
        self._lock = threading.RLock()
        self._execution = ForegroundExecution(self._lock, on_change=on_change)
        self._hidden_task_id = None
        self._progress_state = ProgressState()
        self._result: RunResult | None = None
        self._unexpected_error: UnexpectedRunError | None = None
        self._inputs: RunInputs | None = None

    def start(self, *, inputs=None) -> StartResult:
        """Start a production run on a dedicated worker if none is active."""
        admission = self.workspace_tasks.settings_lock if self.workspace_tasks is not None else nullcontext()
        with admission, self._lock:
            if self._execution.closed:
                return StartResult(StartOutcome.START_FAILED)
            if self._execution.occupied or not self._run_slot.acquire(blocking=False):
                return StartResult(StartOutcome.ALREADY_RUNNING)
            task = self._execution.begin(cancel_native=self._cancel_native, release_resources=self._release_slot)
            observe(self.diagnostics, "begin", "run", task.task_id, provider="integrated")
            self._progress_state = ProgressState()
            self._result = None
            self._unexpected_error = None
            self._inputs = None
            self._uses_browser = False
            try:
                if inputs is None and self.workspace_tasks is not None:
                    inputs = self.workspace_tasks.capture_inputs()
                config = inputs.config if inputs is not None else load_config(self._config_path)
                self._inputs = RunInputs.from_config(config)
                validate_selection(config)
                if inputs is not None:
                    inputs.verify(browser='wos' in config.enabled_providers)
                workspace = capture_run_workspace(self._config_path, config, inputs=inputs)
            except Exception as error:
                known = isinstance(error, (PaperStorageError, ValueError, CompareReadError, ContentChangedError, OSError))
                self._unexpected_error = UnexpectedRunError(type(error).__name__,
                    str(error) if known else "The monitor could not be prepared.")
                self._execution.finish(task)
                observe(self.diagnostics, "finish", task.task_id, "failed", details={"reason":"failed"})
                if not known:
                    LOGGER.exception("Failed to prepare monitor worker")
                return StartResult(StartOutcome.START_FAILED)

            self._uses_browser = workspace.wos_access is not None and self._wos_stage is not None
            try:
                self._execution.launch(task, lambda: self._run_worker(task, workspace),
                    name='allfold-run', host=self.workspace_tasks, inputs=inputs,
                    browser=self._uses_browser, rollback=workspace.close,
                    on_finished=lambda result: self._record_completion(task.task_id, result))
            except Exception as error:
                self._unexpected_error = UnexpectedRunError(type(error).__name__,
                    "The monitor worker could not be started.")
                self._execution.changed()
                observe(self.diagnostics, "finish", task.task_id, "failed", details={"reason":"failed"})
                LOGGER.exception("Failed to start monitor worker")
                return StartResult(StartOutcome.START_FAILED)

        return StartResult(StartOutcome.STARTED)

    def cancel(self, task_id: str) -> bool:
        return self._execution.cancel(task_id)

    def _cancel_native(self, task_id):
        # The native stage checks the exact parent. This can run after release.
        if self._wos_stage is not None:
            self._wos_stage.cancel(task_id)

    def shutdown(self):
        self._execution.shutdown()

    def join(self):
        self._execution.join()

    def clear_released(self):
        """Hide the previous Workspace's finished Run after context invalidation."""
        with self._lock:
            task = self._execution.snapshot()
            if task is None or not task.resources_released or task.task_id == self._hidden_task_id:
                return
            self._hidden_task_id = task.task_id
            self._progress_state = ProgressState()
            self._result = self._unexpected_error = self._inputs = None

    def _release_slot(self, task):
        if self._uses_browser and self._wos_stage.has_unreleased_resources(task.task_id):
            return False
        self._run_slot.release()
        return True

    def snapshot(self) -> CoordinatorSnapshot:
        """Copy current transient state under the coordinator lock."""
        now = datetime.now(timezone.utc)
        with self._lock:
            task = self._execution.snapshot()
            if task is not None and task.task_id == self._hidden_task_id:
                task = None
            status = (CoordinatorStatus.IDLE if task is None else
                      CoordinatorStatus.FINISHED if task.finished_at is not None else CoordinatorStatus.RUNNING)
            worker_alive = bool(task and task.worker_alive)
            progress = self._progress_state.snapshot(at=now,
                active=status is CoordinatorStatus.RUNNING and worker_alive)
            browser_active, waiting_for_user = (self._wos_stage.activity(task.task_id)
                if task is not None and self._uses_browser and not task.resources_released else (False, False))
            return CoordinatorSnapshot(
                task_id=task.task_id if task else None,
                browser_active=browser_active,
                waiting_for_user=waiting_for_user,
                inputs=self._inputs,
                status=status,
                progress_stage=progress.progress_stage,
                started_at=task.started_at if task else None,
                finished_at=task.finished_at if task else None,
                result=deepcopy(self._result) if status is CoordinatorStatus.FINISHED else None,
                unexpected_error=self._unexpected_error,
                stage_index=progress.stage_index,
                stage_total=progress.stage_total,
                activities=progress.activities,
                stage_started_at=progress.stage_started_at,
                last_activity_at=progress.last_activity_at,
                worker_alive=worker_alive,
                inactivity_warning=progress.inactivity_warning,
                cancel_requested=bool(task and task.cancel_requested),
                resources_released=task is None or task.resources_released,
            )

    def _update_progress(self, task, event: ProgressEvent) -> None:
        with self._lock:
            current = self._execution.snapshot()
            if (current.task_id == task.task_id and current.finished_at is None and not current.cancel_requested
                    and self._progress_state.apply(event, at=datetime.now(timezone.utc))):
                self._execution.changed()

    def _run_worker(self, task, workspace: RunWorkspaceSnapshot):
        task_id, cancel_event = task.task_id, task.stop
        result: RunResult | None = None
        unexpected_error: UnexpectedRunError | None = None
        failure = None
        recovery = RecoverySummary()
        stage = self._wos_stage if workspace.wos_access is not None else None

        def observe_recovery(event, details):
            recovery.record(event, details)
            observe(self.diagnostics, 'event', event, {**details, 'task_id': task_id, 'workflow_id': task_id})

        try:
            with workspace:
                result = run_integrated(self._config_path, progress_callback=lambda event: self._update_progress(task, event),
                    workspace_snapshot=workspace, cancel_event=cancel_event,
                    wos_stage=stage.execute_stage if stage is not None else None, workflow_id=task_id,
                    recovery_observer=observe_recovery, pacing_state=self.pacing_state,
                    workspace_tasks=self.workspace_tasks, collection_service=self.collection_service,
                    on_result_saved=self._execution.changed)
        except BaseException as error:
            failure = (type(error), error, error.__traceback__)
            unexpected_error = UnexpectedRunError(
                category=type(error).__name__,
                message="The monitor run stopped because of an unexpected internal error.",
            )
        finally:
            with self._lock:
                self._result = result if unexpected_error is None else None
                self._unexpected_error = unexpected_error
        diagnostic, native_recovery = stage.take_observations(task_id) if stage is not None else (None, None)
        return self._result, diagnostic, merge_recovery(recovery.snapshot(), native_recovery), failure

    def _record_completion(self, task_id, completion):
        result, diagnostic, recovery, failure = completion
        if failure is not None:
            LOGGER.error("Unexpected exception during monitor run", exc_info=failure)
        finish_run(self.diagnostics, task_id, result, diagnostic=diagnostic, recovery=recovery)
