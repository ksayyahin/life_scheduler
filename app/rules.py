"""Scheduling rules, scoring, and default chunking policies."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from app.models import TaskCategory, TaskPriority, TodoTask


MIN_CHUNK_MINUTES = 15


@dataclass(frozen=True)
class DietaryReminder:
    """Represents a synthetic dietary reminder block."""

    title: str
    start: datetime
    duration_minutes: int = 15


def priority_weight(priority: TaskPriority) -> int:
    """Higher value means stronger preference to schedule sooner."""

    return {
        TaskPriority.HIGH: 100,
        TaskPriority.MEDIUM: 60,
        TaskPriority.LOW: 30,
    }[priority]


def due_urgency_weight(due_date: date | None, target_day: date) -> int:
    """Compute urgency bonus based on due date proximity."""

    if due_date is None:
        return 0

    delta = (due_date - target_day).days
    if delta < 0:
        return 120
    if delta == 0:
        return 90
    if delta == 1:
        return 60
    if delta <= 3:
        return 30
    return 10


def _hour_bucket(dt: datetime) -> int:
    return dt.hour


def category_time_preference(category: TaskCategory, start: datetime) -> float:
    """Return a multiplier for category vs. start time preferences."""

    hour = _hour_bucket(start)

    if category == TaskCategory.ACADEMICS:
        if 7 <= hour <= 11:
            return 1.4
        if 12 <= hour <= 15:
            return 1.1
        return 0.8

    if category == TaskCategory.PHYSICAL:
        if 16 <= hour <= 21:
            return 1.4
        if 12 <= hour <= 15:
            return 1.1
        return 0.7

    if category == TaskCategory.JOBS:
        if 9 <= hour <= 17:
            return 1.2
        return 1.0

    if category == TaskCategory.MISC:
        if 18 <= hour <= 22:
            return 1.3
        return 0.9

    if category == TaskCategory.DIETARY:
        if 7 <= hour <= 9 or hour == 19:
            return 1.4
        return 1.0

    return 1.0


def recommend_chunk_minutes(category: TaskCategory, remaining: int, slot_minutes: int) -> int:
    """Return preferred chunk size bounded by remaining and slot capacity."""

    if category == TaskCategory.JOBS:
        preferred = 30
    elif category == TaskCategory.ACADEMICS:
        preferred = 60
    elif category == TaskCategory.PHYSICAL:
        preferred = 45
    elif category == TaskCategory.MISC:
        preferred = 30
    else:
        preferred = 15

    chunk = min(preferred, remaining, slot_minutes)
    chunk = (chunk // MIN_CHUNK_MINUTES) * MIN_CHUNK_MINUTES
    return max(chunk, 0)


def slot_score(task: TodoTask, target_day: date, slot_start: datetime, slot_minutes: int) -> float:
    """Composite score for placing a task in a specific slot."""

    base = priority_weight(task.priority) + due_urgency_weight(task.due_date, target_day)
    time_pref = category_time_preference(task.category, slot_start)
    fit_bonus = 20 if slot_minutes >= task.duration_minutes else 10
    if task.category == TaskCategory.JOBS and slot_minutes <= 45:
        fit_bonus += 10
    return (base + fit_bonus) * time_pref


def build_dietary_reminders(target_day: date, timezone_name: str) -> list[DietaryReminder]:
    """Create required synthetic reminders for dietary planning."""

    tz = ZoneInfo(timezone_name)
    morning = datetime.combine(target_day, time(hour=8, minute=0), tzinfo=tz)
    evening = datetime.combine(target_day, time(hour=19, minute=0), tzinfo=tz)
    return [
        DietaryReminder(title="Protein plan", start=morning),
        DietaryReminder(title="Protein check", start=evening),
    ]
