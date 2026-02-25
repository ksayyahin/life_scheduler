"""Core daily scheduling logic."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Iterable
from zoneinfo import ZoneInfo

from app.models import CalendarEvent, DailyPlanResult, PlanBlock, TaskCategory, TodoTask, UnscheduledTask
from app.rules import (
    MIN_CHUNK_MINUTES,
    build_dietary_reminders,
    due_urgency_weight,
    priority_weight,
    recommend_chunk_minutes,
    slot_score,
)


@dataclass(frozen=True)
class TimeWindow:
    """Simple interval container."""

    start: datetime
    end: datetime

    @property
    def minutes(self) -> int:
        return int((self.end - self.start).total_seconds() // 60)


def _parse_clock(value: str) -> time:
    hour_str, minute_str = value.split(":", 1)
    return time(hour=int(hour_str), minute=int(minute_str))


def day_bounds(
    target_day: date,
    timezone_name: str,
    day_start: str,
    day_end: str,
) -> tuple[datetime, datetime]:
    """Return timezone-aware start and end datetimes for target day."""

    tz = ZoneInfo(timezone_name)
    start_dt = datetime.combine(target_day, _parse_clock(day_start), tzinfo=tz)
    end_dt = datetime.combine(target_day, _parse_clock(day_end), tzinfo=tz)
    return start_dt, end_dt


def merge_windows(windows: Iterable[TimeWindow]) -> list[TimeWindow]:
    """Merge overlapping windows into non-overlapping windows."""

    sorted_windows = sorted(windows, key=lambda item: item.start)
    if not sorted_windows:
        return []

    merged = [sorted_windows[0]]
    for current in sorted_windows[1:]:
        prev = merged[-1]
        if current.start <= prev.end:
            merged[-1] = TimeWindow(start=prev.start, end=max(prev.end, current.end))
        else:
            merged.append(current)
    return merged


def apply_event_buffers(
    events: list[CalendarEvent],
    day_start_dt: datetime,
    day_end_dt: datetime,
    buffer_minutes: int = 15,
) -> list[TimeWindow]:
    """Expand fixed events by buffer on both sides and clip to day bounds."""

    buffer_delta = timedelta(minutes=buffer_minutes)
    buffered: list[TimeWindow] = []
    for event in events:
        start = max(day_start_dt, event.start - buffer_delta)
        end = min(day_end_dt, event.end + buffer_delta)
        if end > start:
            buffered.append(TimeWindow(start=start, end=end))
    return merge_windows(buffered)


def compute_free_windows(
    day_start_dt: datetime,
    day_end_dt: datetime,
    busy_windows: list[TimeWindow],
) -> list[TimeWindow]:
    """Subtract busy windows from day range to produce available windows."""

    if day_end_dt <= day_start_dt:
        return []

    merged_busy = merge_windows(busy_windows)
    free: list[TimeWindow] = []
    cursor = day_start_dt

    for busy in merged_busy:
        if busy.start > cursor:
            free.append(TimeWindow(start=cursor, end=busy.start))
        cursor = max(cursor, busy.end)

    if cursor < day_end_dt:
        free.append(TimeWindow(start=cursor, end=day_end_dt))

    return [window for window in free if window.minutes >= MIN_CHUNK_MINUTES]


def _replace_window(
    windows: list[TimeWindow],
    index: int,
    consumed_start: datetime,
    consumed_end: datetime,
) -> list[TimeWindow]:
    window = windows[index]
    replacement: list[TimeWindow] = []
    if consumed_start > window.start:
        replacement.append(TimeWindow(start=window.start, end=consumed_start))
    if consumed_end < window.end:
        replacement.append(TimeWindow(start=consumed_end, end=window.end))
    return windows[:index] + replacement + windows[index + 1 :]


def _reserve_exact(windows: list[TimeWindow], start: datetime, minutes: int) -> tuple[list[TimeWindow], datetime, datetime] | None:
    end = start + timedelta(minutes=minutes)
    for idx, window in enumerate(windows):
        if window.start <= start and end <= window.end:
            return _replace_window(windows, idx, start, end), start, end
    return None


def _reserve_nearest(
    windows: list[TimeWindow],
    target: datetime,
    minutes: int,
    max_shift_minutes: int = 60,
) -> tuple[list[TimeWindow], datetime, datetime] | None:
    best_choice: tuple[int, int, datetime, datetime] | None = None

    for idx, window in enumerate(windows):
        probe = window.start
        latest_start = window.end - timedelta(minutes=minutes)
        while probe <= latest_start:
            delta = abs(int((probe - target).total_seconds() // 60))
            if delta <= max_shift_minutes:
                candidate_end = probe + timedelta(minutes=minutes)
                ordering = (delta, idx)
                if best_choice is None or ordering < (best_choice[0], best_choice[1]):
                    best_choice = (delta, idx, probe, candidate_end)
            probe += timedelta(minutes=MIN_CHUNK_MINUTES)

    if best_choice is None:
        return None

    _, idx, start, end = best_choice
    return _replace_window(windows, idx, start, end), start, end


def _rank_tasks(tasks: list[TodoTask], target_day: date) -> list[TodoTask]:
    return sorted(
        tasks,
        key=lambda task: (
            priority_weight(task.priority) + due_urgency_weight(task.due_date, target_day),
            task.duration_minutes,
        ),
        reverse=True,
    )


def build_daily_plan(
    *,
    target_day: date,
    timezone_name: str,
    fixed_events: list[CalendarEvent],
    tasks: list[TodoTask],
    day_start: str = "07:00",
    day_end: str = "22:00",
    dry_run: bool = False,
) -> DailyPlanResult:
    """Build a daily plan from fixed events and tasks."""

    day_start_dt, day_end_dt = day_bounds(target_day, timezone_name, day_start, day_end)
    busy = apply_event_buffers(fixed_events, day_start_dt, day_end_dt, buffer_minutes=15)
    free_windows = compute_free_windows(day_start_dt, day_end_dt, busy)

    scheduled: list[PlanBlock] = []
    unscheduled: list[UnscheduledTask] = []

    reminders = build_dietary_reminders(target_day, timezone_name)
    reminder_conflicts = 0
    for reminder in reminders:
        exact = _reserve_exact(free_windows, reminder.start, reminder.duration_minutes)
        if exact is not None:
            free_windows, reserved_start, reserved_end = exact
        else:
            shifted = _reserve_nearest(
                free_windows,
                reminder.start,
                reminder.duration_minutes,
                max_shift_minutes=60,
            )
            if shifted is None:
                reminder_conflicts += 1
                continue
            free_windows, reserved_start, reserved_end = shifted

        scheduled.append(
            PlanBlock(
                title=reminder.title,
                category=TaskCategory.DIETARY,
                start=reserved_start,
                end=reserved_end,
                duration_minutes=reminder.duration_minutes,
                source="synthetic",
                metadata={"synthetic": True},
            )
        )

    for task in _rank_tasks(tasks, target_day):
        remaining = task.duration_minutes
        initial_free = sum(window.minutes for window in free_windows)
        progress = False

        while remaining >= MIN_CHUNK_MINUTES:
            candidates = [
                (index, window)
                for index, window in enumerate(free_windows)
                if window.minutes >= MIN_CHUNK_MINUTES
            ]
            if not candidates:
                break

            scored_candidates = [
                (
                    slot_score(task, target_day, window.start, window.minutes),
                    index,
                    window,
                )
                for index, window in candidates
            ]
            scored_candidates.sort(key=lambda item: item[0], reverse=True)
            _, best_index, best_window = scored_candidates[0]

            chunk = recommend_chunk_minutes(task.category, remaining, best_window.minutes)
            if chunk < MIN_CHUNK_MINUTES:
                break

            block_start = best_window.start
            block_end = best_window.start + timedelta(minutes=chunk)
            free_windows = _replace_window(free_windows, best_index, block_start, block_end)
            progress = True
            remaining -= chunk

            scheduled.append(
                PlanBlock(
                    title=task.title,
                    category=task.category,
                    start=block_start,
                    end=block_end,
                    duration_minutes=chunk,
                    source="task",
                    task_id=task.id,
                    priority=task.priority,
                    metadata={
                        "list_id": task.list_id,
                        "list_name": task.list_name,
                    },
                )
            )

        if remaining > 0:
            if not progress and initial_free == 0:
                reason = "no_window"
            elif initial_free < task.duration_minutes:
                reason = "insufficient_total_time"
            else:
                reason = "constraint_conflict"
            unscheduled.append(
                UnscheduledTask(
                    task_id=task.id,
                    title=task.title,
                    category=task.category,
                    remaining_minutes=remaining,
                    reason=reason,
                )
            )

    scheduled.sort(key=lambda block: block.start)

    return DailyPlanResult(
        date=target_day,
        dry_run=dry_run,
        scheduled_blocks=scheduled,
        unscheduled_tasks=unscheduled,
        summary={
            "fixed_event_count": len(fixed_events),
            "task_count": len(tasks),
            "scheduled_block_count": len(scheduled),
            "unscheduled_count": len(unscheduled),
            "dietary_reminder_conflicts": reminder_conflicts,
        },
    )
