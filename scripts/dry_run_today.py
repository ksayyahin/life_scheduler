"""Build today's execution plan in dry-run mode without Graph event writes."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from app.calendar_service import CalendarService
from app.config import get_settings
from app.graph_auth import GraphAuthenticator
from app.graph_client import GraphClient
from app.scheduler import build_daily_plan
from app.storage import SQLiteStorage
from app.todo_service import TodoService


def main() -> None:
    settings = get_settings()
    storage = SQLiteStorage(settings.sqlite_path)
    storage.initialize()

    graph = GraphClient(GraphAuthenticator(settings))
    todo_service = TodoService(graph_client=graph, storage=storage, settings=settings)
    calendar_service = CalendarService(graph_client=graph, storage=storage, settings=settings)

    today = datetime.now(ZoneInfo(settings.timezone)).date()
    fixed_events = calendar_service.list_fixed_events(today)
    tasks = todo_service.fetch_incomplete_tasks()
    plan = build_daily_plan(
        target_day=today,
        timezone_name=settings.timezone,
        fixed_events=fixed_events,
        tasks=tasks,
        day_start=settings.default_day_start,
        day_end=settings.default_day_end,
        dry_run=True,
    )

    sync_stats = calendar_service.sync_execution_blocks(today, plan.scheduled_blocks, dry_run=True)
    plan.summary.update(sync_stats)
    storage.save_plan_snapshot(today, True, plan.scheduled_blocks, plan.unscheduled_tasks)

    print(f"Date: {today.isoformat()} (dry-run)")
    print(f"Scheduled blocks: {len(plan.scheduled_blocks)}")
    print(f"Unscheduled tasks: {len(plan.unscheduled_tasks)}")

    if plan.unscheduled_tasks:
        print("Unscheduled:")
        for item in plan.unscheduled_tasks:
            print(f"- {item.title} ({item.remaining_minutes}m): {item.reason}")

    print(f"Managed events found in Execution: {sync_stats['managed_events_found']}")


if __name__ == "__main__":
    main()
