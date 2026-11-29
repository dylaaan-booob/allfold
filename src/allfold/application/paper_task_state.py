"""Read-only observations of Paper work, independent of write authority."""

from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from allfold.persistence.library_models import PaperRecord


@dataclass(frozen=True)
class PaperAdmission:
    workspace_open: bool
    browser_open: bool
    changing_services: frozenset[str] = frozenset()
    authentication_changing: bool = False
    all_access_changing: bool = False


@dataclass(frozen=True)
class PaperOccupancy:
    collection: bool = False
    download: bool = False
    local: Literal['read', 'delete', 'cleaning_up'] | None = None

    @property
    def any(self):
        return self.collection or self.download or self.local is not None

    @property
    def blocks_retry(self):
        return self.collection or self.download or self.local in {'delete', 'cleaning_up'}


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
    collection_active: bool = False
    collection_cleaning_up: bool = False
    download: DownloadExecution | None = None
    ended: Literal['collection', 'body'] | None = None
    collection_warning: str | None = None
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
    opened_manual_services: frozenset[str]
