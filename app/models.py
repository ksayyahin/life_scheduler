"""Domain and API models for life_scheduler."""

from __future__ import annotations

from datetime import date as dt_date, datetime as dt_datetime, time as dt_time
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class TaskCategory(str, Enum):
    PHYSICAL = "Physical"
    DIETARY = "Dietary"
    ACADEMICS = "Academics"
    JOBS = "Jobs"
    MISC = "Misc"


class TaskPriority(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class CapturedTaskInput(BaseModel):
    """Raw text input for task capture."""

    text: str = Field(min_length=3)


class CapturedTaskParsed(BaseModel):
    """Parsed task attributes extracted from free text."""

    title: str
    duration_minutes: int = Field(gt=0)
    priority: TaskPriority = TaskPriority.MEDIUM
    category: TaskCategory = TaskCategory.MISC
    due_date: dt_date | None = None
    due_hint: str | None = None


class TodoTask(BaseModel):
    """Task model normalized from Microsoft To Do."""

    id: str
    title: str
    list_id: str
    list_name: str
    category: TaskCategory
    duration_minutes: int = Field(default=30, gt=0)
    priority: TaskPriority = TaskPriority.MEDIUM
    due_date: dt_date | None = None
    raw: dict[str, Any] = Field(default_factory=dict)


class CalendarEvent(BaseModel):
    """Calendar event normalized from Microsoft Graph."""

    id: str
    calendar_id: str
    calendar_name: str
    subject: str
    start: dt_datetime
    end: dt_datetime
    categories: list[str] = Field(default_factory=list)
    body_preview: str = ""
    is_all_day: bool = False


class PlanBlock(BaseModel):
    """A scheduled execution block."""

    title: str
    category: TaskCategory
    start: dt_datetime
    end: dt_datetime
    duration_minutes: int = Field(gt=0)
    source: str = Field(default="task")
    task_id: str | None = None
    priority: TaskPriority | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class UnscheduledTask(BaseModel):
    """Task that could not be scheduled."""

    task_id: str
    title: str
    category: TaskCategory
    remaining_minutes: int = Field(gt=0)
    reason: str


class DailyPlanResult(BaseModel):
    """Scheduler result for a target day."""

    date: dt_date
    dry_run: bool = False
    scheduled_blocks: list[PlanBlock] = Field(default_factory=list)
    unscheduled_tasks: list[UnscheduledTask] = Field(default_factory=list)
    summary: dict[str, Any] = Field(default_factory=dict)


class PlanRequest(BaseModel):
    """Plan request for current day."""

    dry_run: bool = False


class RebuildRequest(BaseModel):
    """Plan request for a specific date."""

    date: dt_date
    dry_run: bool = False


class LogDayRequest(BaseModel):
    """Day selection for audit-log query."""

    date: dt_date | None = None


class AuditLogEntry(BaseModel):
    """Audit log record."""

    timestamp: dt_datetime
    action: str
    entity_type: str
    entity_id: str | None = None
    status: str
    details: dict[str, Any] = Field(default_factory=dict)


class TaskCaptureResponse(BaseModel):
    """Result returned after capturing a task."""

    parsed: CapturedTaskParsed
    created_task_id: str
    list_id: str
    list_name: str
