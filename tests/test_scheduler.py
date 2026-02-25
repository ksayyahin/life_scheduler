from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.calendar_service import CalendarService
from app.config import Settings
from app.models import CalendarEvent, TaskCategory, TaskPriority, TodoTask
from app.scheduler import apply_event_buffers, build_daily_plan, compute_free_windows, day_bounds


def _event(start_hour: int, start_minute: int, end_hour: int, end_minute: int) -> CalendarEvent:
    tz = ZoneInfo("America/Chicago")
    return CalendarEvent(
        id="evt-1",
        calendar_id="cal-1",
        calendar_name="Primary",
        subject="Meeting",
        start=datetime(2026, 2, 25, start_hour, start_minute, tzinfo=tz),
        end=datetime(2026, 2, 25, end_hour, end_minute, tzinfo=tz),
    )


def test_busy_buffer_and_free_windows() -> None:
    target_day = date(2026, 2, 25)
    day_start, day_end = day_bounds(target_day, "America/Chicago", "07:00", "22:00")

    busy = apply_event_buffers([_event(10, 0, 11, 0)], day_start, day_end, buffer_minutes=15)
    free = compute_free_windows(day_start, day_end, busy)

    assert len(busy) == 1
    assert busy[0].start.hour == 9 and busy[0].start.minute == 45
    assert busy[0].end.hour == 11 and busy[0].end.minute == 15

    assert len(free) == 2
    assert free[0].start.hour == 7 and free[0].end.hour == 9 and free[0].end.minute == 45
    assert free[1].start.hour == 11 and free[1].start.minute == 15


def test_scheduler_splits_jobs_tasks_into_short_slots() -> None:
    task = TodoTask(
        id="task-1",
        title="Applications",
        list_id="list-jobs",
        list_name="Jobs",
        category=TaskCategory.JOBS,
        duration_minutes=90,
        priority=TaskPriority.HIGH,
    )

    result = build_daily_plan(
        target_day=date(2026, 2, 25),
        timezone_name="America/Chicago",
        fixed_events=[],
        tasks=[task],
        day_start="07:00",
        day_end="10:00",
        dry_run=True,
    )

    task_blocks = [block for block in result.scheduled_blocks if block.task_id == "task-1"]
    assert len(task_blocks) == 3
    assert sum(block.duration_minutes for block in task_blocks) == 90
    assert all(block.duration_minutes == 30 for block in task_blocks)
    assert result.unscheduled_tasks == []


def test_unscheduled_when_no_window_available() -> None:
    task = TodoTask(
        id="task-2",
        title="Deep work",
        list_id="list-acad",
        list_name="Academics",
        category=TaskCategory.ACADEMICS,
        duration_minutes=60,
        priority=TaskPriority.HIGH,
    )

    fixed = [
        _event(7, 0, 22, 0),
    ]
    result = build_daily_plan(
        target_day=date(2026, 2, 25),
        timezone_name="America/Chicago",
        fixed_events=fixed,
        tasks=[task],
        day_start="07:00",
        day_end="22:00",
        dry_run=True,
    )

    assert len(result.unscheduled_tasks) == 1
    assert result.unscheduled_tasks[0].task_id == "task-2"
    assert result.unscheduled_tasks[0].reason == "no_window"


def test_app_managed_event_filtering_logic() -> None:
    settings = Settings(GRAPH_CLIENT_ID="test-client-id")
    service = CalendarService(graph_client=None, storage=None, settings=settings)  # type: ignore[arg-type]

    managed_event = {
        "subject": "[AUTO] Study block",
        "bodyPreview": "LIFE_SCHEDULER_MANAGED_V1 source=task",
        "categories": ["LifeScheduler-Auto"],
    }
    external_event = {
        "subject": "Study block",
        "bodyPreview": "user event",
        "categories": [],
    }

    assert service.is_app_managed_event(managed_event) is True
    assert service.is_app_managed_event(external_event) is False
