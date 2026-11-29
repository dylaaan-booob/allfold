"""Result and issue types shared by Run execution and presentation."""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from allfold.application.run_state import RunFacts
from allfold.date_range import ResolvedDateRange

class MonitorIssueSeverity(str, Enum):
    WARNING = "warning"
    ERROR = "error"


class MonitorIssueComponent(str, Enum):
    DISCOVERY = "discovery"
    CANONICALIZATION = "canonicalization"
    MATERIALIZATION = "materialization"
    SNAPSHOT = "snapshot"


@dataclass(frozen=True)
class MonitorIssue:
    severity: MonitorIssueSeverity
    component: MonitorIssueComponent
    stage: str
    message: str


class RunOutcome(str, Enum):
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    COMPLETED = "COMPLETED"
    COMPLETED_WITH_WARNINGS = "COMPLETED_WITH_WARNINGS"
    COMPLETED_WITH_ERRORS = "COMPLETED_WITH_ERRORS"


@dataclass(frozen=True)
class RunResult:
    resolved_date_range: ResolvedDateRange | None
    warnings: tuple[MonitorIssue, ...]
    errors: tuple[MonitorIssue, ...]
    outcome: RunOutcome
    facts: RunFacts
    provider: str = field(init=False, default="integrated")
