"""Shared transient runtime progress and activity state."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum

class ActivityKind(str, Enum):
    WORKING = "WORKING"
    WAITING = "WAITING"
    RETRYING = "RETRYING"


@dataclass(frozen=True)
class ActivityUpdate:
    kind: ActivityKind
    operation: str
    label: str
    source: str | None = None
    detail: str | None = None
    current: int | None = None
    total: int | None = None
    unit: str | None = None


@dataclass(frozen=True)
class ProgressEvent:
    activity: ActivityUpdate


ProgressCallback = Callable[[ProgressEvent], None]
