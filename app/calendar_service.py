"""Service layer for Outlook calendar reads and Execution calendar writes."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from app.config import Settings
from app.graph_client import GraphClient
from app.models import CalendarEvent, PlanBlock
from app.scheduler import day_bounds
from app.storage import SQLiteStorage


EXECUTION_CALENDAR_SETTING_KEY = "execution_calendar_id"


def _to_graph_iso(dt: datetime) -> str:
    return dt.isoformat()


def _parse_graph_datetime(raw: dict[str, Any], default_timezone: str) -> datetime:
    value = str(raw.get("dateTime", ""))
    timezone_name = str(raw.get("timeZone") or default_timezone)

    if value.endswith("Z"):
        value = value[:-1] + "+00:00"

    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        from zoneinfo import ZoneInfo

        parsed = parsed.replace(tzinfo=ZoneInfo(timezone_name))
    return parsed


class CalendarService:
    """Calendar access and idempotent Execution calendar synchronization."""

    def __init__(self, graph_client: GraphClient, storage: SQLiteStorage, settings: Settings) -> None:
        self.graph_client = graph_client
        self.storage = storage
        self.settings = settings

    def ensure_execution_calendar_id(self) -> str:
        """Return the execution calendar ID, creating calendar if missing."""

        stored_id = self.storage.get_setting(EXECUTION_CALENDAR_SETTING_KEY)
        calendars = self.graph_client.list_calendars()

        if stored_id and any(str(item.get("id")) == stored_id for item in calendars):
            return stored_id

        for item in calendars:
            if str(item.get("name")) == self.settings.execution_calendar_name:
                calendar_id = str(item["id"])
                self.storage.set_setting(EXECUTION_CALENDAR_SETTING_KEY, calendar_id)
                return calendar_id

        created = self.graph_client.create_calendar(self.settings.execution_calendar_name)
        calendar_id = str(created["id"])
        self.storage.set_setting(EXECUTION_CALENDAR_SETTING_KEY, calendar_id)
        self.storage.add_audit_log(
            action="create",
            entity_type="calendar",
            entity_id=calendar_id,
            status="success",
            details={"name": self.settings.execution_calendar_name},
        )
        return calendar_id

    def list_fixed_events(self, target_day: date) -> list[CalendarEvent]:
        """Read fixed events from all calendars except Execution."""

        day_start_dt, day_end_dt = day_bounds(
            target_day,
            self.settings.timezone,
            self.settings.default_day_start,
            self.settings.default_day_end,
        )
        execution_calendar_id = self.ensure_execution_calendar_id()

        fixed_events: list[CalendarEvent] = []
        calendars = self.graph_client.list_calendars()
        for calendar in calendars:
            calendar_id = str(calendar["id"])
            if calendar_id == execution_calendar_id:
                continue

            calendar_name = str(calendar.get("name", ""))
            raw_events = self.graph_client.list_events_in_range(
                calendar_id=calendar_id,
                start_dt=_to_graph_iso(day_start_dt),
                end_dt=_to_graph_iso(day_end_dt),
                timezone_name=self.settings.timezone,
            )

            for raw in raw_events:
                start = _parse_graph_datetime(raw.get("start", {}), self.settings.timezone)
                end = _parse_graph_datetime(raw.get("end", {}), self.settings.timezone)
                if end <= day_start_dt or start >= day_end_dt:
                    continue

                fixed_events.append(
                    CalendarEvent(
                        id=str(raw["id"]),
                        calendar_id=calendar_id,
                        calendar_name=calendar_name,
                        subject=str(raw.get("subject", "")),
                        start=start,
                        end=end,
                        categories=[str(c) for c in raw.get("categories", [])],
                        body_preview=str(raw.get("bodyPreview", "")),
                        is_all_day=bool(raw.get("isAllDay", False)),
                    )
                )

        return fixed_events

    def _list_execution_events_for_day(self, target_day: date) -> list[dict[str, Any]]:
        day_start_dt, day_end_dt = day_bounds(
            target_day,
            self.settings.timezone,
            self.settings.default_day_start,
            self.settings.default_day_end,
        )
        execution_calendar_id = self.ensure_execution_calendar_id()
        return self.graph_client.list_events_in_range(
            calendar_id=execution_calendar_id,
            start_dt=_to_graph_iso(day_start_dt),
            end_dt=_to_graph_iso(day_end_dt),
            timezone_name=self.settings.timezone,
        )

    def is_app_managed_event(self, event: dict[str, Any]) -> bool:
        """Check if event is owned by this app using prefix + marker/category."""

        subject = str(event.get("subject", ""))
        body_preview = str(event.get("bodyPreview", ""))
        categories = {str(item) for item in event.get("categories", [])}
        has_prefix = subject.startswith(f"{self.settings.auto_event_prefix} ")
        has_marker = self.settings.app_marker in body_preview
        has_category = self.settings.app_category in categories
        return has_prefix and (has_marker or has_category)

    def _event_payload_for_block(self, block: PlanBlock) -> dict[str, Any]:
        content = (
            f"{self.settings.app_marker}\n"
            f"source={block.source}\n"
            f"category={block.category.value}\n"
            f"task_id={block.task_id or ''}"
        )
        return {
            "subject": f"{self.settings.auto_event_prefix} {block.title}",
            "start": {
                "dateTime": block.start.isoformat(),
                "timeZone": self.settings.timezone,
            },
            "end": {
                "dateTime": block.end.isoformat(),
                "timeZone": self.settings.timezone,
            },
            "body": {
                "contentType": "text",
                "content": content,
            },
            "categories": [self.settings.app_category, f"LifeScheduler-{block.category.value}"],
        }

    def sync_execution_blocks(
        self,
        target_day: date,
        blocks: list[PlanBlock],
        *,
        dry_run: bool,
    ) -> dict[str, int]:
        """Idempotently replace app-managed events in Execution for a day."""

        execution_calendar_id = self.ensure_execution_calendar_id()
        existing = self._list_execution_events_for_day(target_day)
        managed_events = [item for item in existing if self.is_app_managed_event(item)]

        deleted = 0
        created = 0

        if not dry_run:
            for event in managed_events:
                event_id = str(event["id"])
                self.graph_client.delete_event(execution_calendar_id, event_id)
                deleted += 1
                self.storage.add_audit_log(
                    action="delete",
                    entity_type="calendar_event",
                    entity_id=event_id,
                    status="success",
                    details={"calendar_id": execution_calendar_id, "plan_date": target_day.isoformat()},
                )

            for block in blocks:
                payload = self._event_payload_for_block(block)
                created_event = self.graph_client.create_event(execution_calendar_id, payload)
                created += 1
                created_id = str(created_event.get("id", ""))
                self.storage.insert_event_mapping(
                    plan_date=target_day,
                    task_id=block.task_id,
                    event_id=created_id,
                    calendar_id=execution_calendar_id,
                )
                self.storage.add_audit_log(
                    action="create",
                    entity_type="calendar_event",
                    entity_id=created_id,
                    status="success",
                    details={
                        "calendar_id": execution_calendar_id,
                        "plan_date": target_day.isoformat(),
                        "title": block.title,
                    },
                )

        return {
            "existing_execution_events": len(existing),
            "managed_events_found": len(managed_events),
            "deleted": deleted,
            "created": created,
        }
