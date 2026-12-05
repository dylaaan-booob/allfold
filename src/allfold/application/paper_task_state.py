"""Read-only observations of Paper work, independent of write authority."""

from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from allfold.persistence.paper_models import PaperRecord


def body_source_payload(observations, *, include_origin=False):
    records = []
    following = -1
    for value in reversed(observations):
        item = dict(value)
        if not include_origin:
            item.pop('source_origin', None)
        number = item['pdf_attempt']
        item['subsequent_attempted'] = following > number
        following = max(following, number)
        records.append(item)
    records.reverse()
    return records


@dataclass(frozen=True)
class PaperAdmission:
    workspace_open: bool
    browser_open: bool


@dataclass(frozen=True)
class PaperOccupancy:
    download: bool = False
    local: Literal['read', 'cleaning_up'] | None = None

    @property
    def any(self):
        return self.download or self.local is not None


@dataclass(frozen=True)
class DownloadExecution:
    task_id: str
    cleaning_up: bool
    cancel_available: bool
    deadline_ms: int | None
    received_bytes: int
    total_bytes: int | None
    progress_sequence: int


@dataclass(frozen=True)
class PaperTaskState:
    occupancy: PaperOccupancy = field(default_factory=PaperOccupancy)
    download: DownloadExecution | None = None
    ended: Literal['body'] | None = None
    download_warning: str | None = None
    source_observations: tuple[tuple[tuple[str, str | bool | int], ...], ...] = ()


@dataclass(frozen=True)
class PaperRead:
    revision: int
    observation: int
    papers: tuple[PaperRecord, ...]
    admission: PaperAdmission
    connected: bool
    states: dict[UUID, PaperTaskState]
