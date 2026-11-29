"""Pure presentation helpers for the Local Web run panel."""

from __future__ import annotations

from datetime import timedelta

from allfold.progress import ActivityKind, ActivitySnapshot, DEFAULT_INACTIVITY_SECONDS, ProgressStage
from allfold.application.coordinators.run_coordinator import (
    CoordinatorSnapshot,
    CoordinatorStatus,
)

_STAGE_LABELS = {
    ProgressStage.CHECKING_MONITOR: "Checking monitor",
    ProgressStage.DISCOVERING_PAPERS: "Discovering papers",
    ProgressStage.RESOLVING_IDENTITIES: "Confirming Paper identities",
    ProgressStage.PREPARING_PAPERS: "Preparing papers",
    ProgressStage.UPDATING_WORKSPACE: "Capturing papers",
}

_SOURCE_LABELS = {
    "application": "Application",
    "crossref": "Crossref",
    "pubmed": "PubMed",
    "openalex": "OpenAlex",
    "openalex_work": "OpenAlex Work",
    "integrated": "Run",
    "wos": "Web of Science",
    "europe_pmc": "Europe PMC",
    "arxiv": "arXiv",
    "biorxiv": "bioRxiv",
    "medrxiv": "medRxiv",
    "workspace": "Workspace",
}

_UNIT_LABELS = {
    "doi": ("DOI", "DOI"),
    "issn": ("ISSN", "ISSNs"),
    "file": ("file", "files"),
    "journal": ("journal", "journals"),
    "paper": ("paper", "papers"),
    "work": ("work", "works"),
    "request": ("request", "requests"),
}


def _source_label(source: str | None) -> str | None:
    if source is None:
        return None
    return _SOURCE_LABELS.get(source, source.replace("_", " ").title())


def _unit_label(unit: str | None, value: int) -> str | None:
    if unit is None:
        return None
    singular, plural = _UNIT_LABELS.get(
        unit,
        (unit.replace("_", " "), f"{unit.replace('_', ' ')}s"),
    )
    return singular if value == 1 else plural


def _activity_counter(activity: ActivitySnapshot) -> tuple[str | None, bool]:
    current = activity.current
    total = activity.total
    if current is None or current < 0:
        return None, False
    if total is not None and total >= 0 and current <= total:
        unit = _unit_label(activity.unit, total)
        text = f"{current} / {total}" + (f" {unit}" if unit else "")
        return text, total > 0
    unit = _unit_label(activity.unit, current)
    text = f"{current}" + (f" {unit}" if unit else "") + " processed"
    return text, False


def _announcement(
    snapshot: CoordinatorSnapshot,
    *,
    stage_label: str | None,
    activities: tuple[ActivitySnapshot, ...],
) -> str:
    if snapshot.status is CoordinatorStatus.IDLE:
        return "Monitor ready."
    if snapshot.status is CoordinatorStatus.FINISHED:
        if not snapshot.resources_released:
            return "Run finished. Waiting for resource release."
        return "Run finished."
    if snapshot.cancel_requested:
        return "Stopping Run. Waiting for active work to settle."
    if not snapshot.worker_alive:
        return "Run stopped. The monitor worker is no longer active."

    message_parts = ["Run in progress."]
    if stage_label is not None and snapshot.stage_index is not None:
        message_parts.append(f"Stage {snapshot.stage_index} of {snapshot.stage_total}: {stage_label}.")
    else:
        message_parts.append("Starting.")

    for activity in activities:
        source = _source_label(activity.source)
        if source is not None:
            message_parts.append(f"{source}.")
        if activity.kind is ActivityKind.RETRYING:
            message_parts.append("Retrying.")
        elif activity.kind is ActivityKind.WAITING:
            message_parts.append("Waiting.")
        message_parts.append(f"{activity.label}.")
        if activity.source == "wos" and activity.detail:
            message_parts.append(f"{activity.detail}.")

    return " ".join(message_parts)


def _activity_presentation(activity: ActivitySnapshot) -> dict[str, object]:
    activity_counter, activity_determinate = _activity_counter(activity)
    activity_source = _source_label(activity.source)
    activity_state = (
        activity.kind.value.title()
        if activity.kind is not ActivityKind.WORKING
        else None
    )

    return {
        "activity": activity,
        "activity_source": activity_source,
        "activity_state": activity_state,
        "activity_counter": activity_counter,
        "activity_determinate": activity_determinate,
    }


def build_run_presentation(snapshot: CoordinatorSnapshot) -> dict[str, object]:
    """Derive display-only fields without mutating coordinator state."""

    stage_label = (
        _STAGE_LABELS[snapshot.progress_stage]
        if snapshot.progress_stage is not None
        else None
    )
    last_activity = snapshot.last_activity_at or snapshot.started_at
    inactivity_deadline = None
    if (snapshot.status is CoordinatorStatus.RUNNING and snapshot.worker_alive
            and not snapshot.cancel_requested and last_activity is not None):
        inactivity_deadline = last_activity + timedelta(seconds=DEFAULT_INACTIVITY_SECONDS)
    return {
        "stage": snapshot.progress_stage,
        "stage_index": snapshot.stage_index,
        "stage_total": snapshot.stage_total,
        "stage_label": stage_label,
        "inactivity_deadline_at": inactivity_deadline,
        "activities": tuple(_activity_presentation(activity) for activity in snapshot.activities),
        "announcement_message": _announcement(snapshot, stage_label=stage_label, activities=snapshot.activities),
    }
