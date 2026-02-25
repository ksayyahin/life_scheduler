from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.models import TaskCategory, TaskPriority, TodoTask
from app.rules import (
    build_dietary_reminders,
    category_time_preference,
    due_urgency_weight,
    priority_weight,
    recommend_chunk_minutes,
    slot_score,
)


def test_priority_weight_order() -> None:
    assert priority_weight(TaskPriority.HIGH) > priority_weight(TaskPriority.MEDIUM)
    assert priority_weight(TaskPriority.MEDIUM) > priority_weight(TaskPriority.LOW)


def test_due_urgency_weight_today_vs_future() -> None:
    target = date(2026, 2, 25)
    assert due_urgency_weight(date(2026, 2, 25), target) > due_urgency_weight(
        date(2026, 2, 28), target
    )


def test_jobs_prefers_short_chunks() -> None:
    assert recommend_chunk_minutes(TaskCategory.JOBS, remaining=90, slot_minutes=90) == 30


def test_academics_prefers_morning() -> None:
    tz = ZoneInfo("America/Chicago")
    morning = datetime(2026, 2, 25, 9, 0, tzinfo=tz)
    evening = datetime(2026, 2, 25, 20, 0, tzinfo=tz)
    assert category_time_preference(TaskCategory.ACADEMICS, morning) > category_time_preference(
        TaskCategory.ACADEMICS, evening
    )


def test_dietary_reminders_insert_morning_and_seven_pm() -> None:
    reminders = build_dietary_reminders(date(2026, 2, 25), "America/Chicago")

    assert len(reminders) == 2
    assert reminders[0].start.hour == 8
    assert reminders[1].start.hour == 19


def test_slot_score_accounts_for_category_and_fit() -> None:
    tz = ZoneInfo("America/Chicago")
    task = TodoTask(
        id="1",
        title="Study",
        list_id="l1",
        list_name="Academics",
        category=TaskCategory.ACADEMICS,
        duration_minutes=60,
        priority=TaskPriority.HIGH,
        due_date=date(2026, 2, 25),
    )
    morning = datetime(2026, 2, 25, 8, 0, tzinfo=tz)
    evening = datetime(2026, 2, 25, 20, 0, tzinfo=tz)

    assert slot_score(task, date(2026, 2, 25), morning, 90) > slot_score(
        task, date(2026, 2, 25), evening, 90
    )
