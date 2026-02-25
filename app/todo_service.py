"""Service layer for Microsoft To Do interactions."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.config import Settings
from app.graph_client import GraphClient
from app.models import CapturedTaskParsed, TaskCategory, TaskPriority, TodoTask
from app.storage import SQLiteStorage


REQUIRED_TODO_LISTS = ["Physical", "Dietary", "Academics", "Jobs", "Misc"]
TASK_META_MARKER = "LIFE_SCHEDULER_TASK_META_V1"


def _setting_key_for_list_name(list_name: str) -> str:
    return f"todo_list_id:{list_name.lower()}"


def _serialize_task_meta(parsed: CapturedTaskParsed) -> str:
    due_hint = parsed.due_hint or ""
    return "\n".join(
        [
            TASK_META_MARKER,
            f"duration_minutes={parsed.duration_minutes}",
            f"priority={parsed.priority.value}",
            f"category={parsed.category.value}",
            f"due_hint={due_hint}",
        ]
    )


def _parse_task_meta(content: str) -> dict[str, str]:
    meta: dict[str, str] = {}
    if TASK_META_MARKER not in content:
        return meta

    for line in content.splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        meta[key.strip()] = value.strip()
    return meta


def _priority_from_graph(raw: dict[str, Any], metadata: dict[str, str]) -> TaskPriority:
    explicit = metadata.get("priority", "").lower()
    if explicit in {"high", "medium", "low"}:
        return TaskPriority(explicit)

    importance = str(raw.get("importance", "normal")).lower()
    if importance == "high":
        return TaskPriority.HIGH
    if importance == "low":
        return TaskPriority.LOW
    return TaskPriority.MEDIUM


def _duration_from_graph(raw: dict[str, Any], metadata: dict[str, str]) -> int:
    try:
        duration = int(metadata.get("duration_minutes", ""))
        if duration > 0:
            return duration
    except ValueError:
        pass

    for token in str(raw.get("title", "")).split():
        if token.isdigit() and int(token) > 0:
            return int(token)

    return 30


def _due_date_from_graph(raw: dict[str, Any]) -> datetime | None:
    due = raw.get("dueDateTime")
    if not due:
        return None
    due_dt = str(due.get("dateTime", ""))
    if not due_dt:
        return None
    if due_dt.endswith("Z"):
        due_dt = due_dt[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(due_dt)
    except ValueError:
        return None


class TodoService:
    """Service for required To Do list management and task mapping."""

    def __init__(self, graph_client: GraphClient, storage: SQLiteStorage, settings: Settings) -> None:
        self.graph_client = graph_client
        self.storage = storage
        self.settings = settings

    def ensure_required_lists(self) -> dict[str, str]:
        """Ensure required list names exist and return name->id mapping."""

        existing = {item.get("displayName"): item for item in self.graph_client.list_todo_lists()}
        mapping: dict[str, str] = {}

        for list_name in REQUIRED_TODO_LISTS:
            item = existing.get(list_name)
            if item is None:
                item = self.graph_client.create_todo_list(list_name)
            list_id = str(item["id"])
            mapping[list_name] = list_id
            self.storage.set_setting(_setting_key_for_list_name(list_name), list_id)

        return mapping

    def get_required_list_ids(self) -> dict[str, str]:
        """Get required list IDs from storage, bootstrapping if needed."""

        mapping: dict[str, str] = {}
        for list_name in REQUIRED_TODO_LISTS:
            key = _setting_key_for_list_name(list_name)
            list_id = self.storage.get_setting(key)
            if not list_id:
                return self.ensure_required_lists()
            mapping[list_name] = list_id
        return mapping

    def fetch_incomplete_tasks(self) -> list[TodoTask]:
        """Return incomplete tasks from the five required lists."""

        list_ids = self.get_required_list_ids()
        tasks: list[TodoTask] = []

        for list_name, list_id in list_ids.items():
            category = TaskCategory(list_name)
            raw_tasks = self.graph_client.list_tasks(list_id)
            for raw in raw_tasks:
                if str(raw.get("status", "")).lower() == "completed":
                    continue

                body = raw.get("body", {}) or {}
                body_content = str(body.get("content", ""))
                metadata = _parse_task_meta(body_content)
                due_dt = _due_date_from_graph(raw)

                tasks.append(
                    TodoTask(
                        id=str(raw["id"]),
                        title=str(raw.get("title", "Untitled task")),
                        list_id=list_id,
                        list_name=list_name,
                        category=category,
                        duration_minutes=_duration_from_graph(raw, metadata),
                        priority=_priority_from_graph(raw, metadata),
                        due_date=due_dt.date() if due_dt else None,
                        raw=raw,
                    )
                )

        return tasks

    def create_task_from_capture(self, parsed: CapturedTaskParsed) -> dict[str, Any]:
        """Create a To Do task from parsed text in the mapped category list."""

        list_ids = self.get_required_list_ids()
        list_name = parsed.category.value
        list_id = list_ids[list_name]

        payload: dict[str, Any] = {
            "title": parsed.title,
            "importance": "high"
            if parsed.priority == TaskPriority.HIGH
            else "low"
            if parsed.priority == TaskPriority.LOW
            else "normal",
            "body": {
                "contentType": "text",
                "content": _serialize_task_meta(parsed),
            },
        }
        if parsed.due_date is not None:
            payload["dueDateTime"] = {
                "dateTime": f"{parsed.due_date.isoformat()}T17:00:00",
                "timeZone": self.settings.timezone,
            }

        created = self.graph_client.create_task(list_id, payload)
        self.storage.add_audit_log(
            action="create",
            entity_type="todo_task",
            entity_id=str(created.get("id", "")),
            status="success",
            details={"list_id": list_id, "list_name": list_name},
        )
        return {"task": created, "list_id": list_id, "list_name": list_name}
