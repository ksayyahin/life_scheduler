from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request

router = APIRouter(tags=["ops"])

STARTED_AT_UTC = datetime.now(timezone.utc)
LOCK_FILE = Path("runtime") / "planner_run.lock"


@router.get("/health")
def health(request: Request, deep: bool = False) -> dict[str, Any]:
    app = request.app

    payload: dict[str, Any] = {
        "status": "ok",
        "service": "life_scheduler",
        "time_utc": datetime.now(timezone.utc).isoformat(),
        "started_at_utc": STARTED_AT_UTC.isoformat(),
        "uptime_seconds": int((datetime.now(timezone.utc) - STARTED_AT_UTC).total_seconds()),
        "api_ready": True,
        "planner_lock_present": LOCK_FILE.exists(),
        "checks": {
            "config_loaded": True,
        },
    }

    if deep:
        deep_checks: dict[str, Any] = {}

        # Optional hooks if your app has them
        # Keep deep health lightweight and safe
        try:
            graph_client = getattr(app.state, "graph_client", None)
            deep_checks["graph_client_present"] = graph_client is not None
        except Exception as exc:
            deep_checks["graph_client_present"] = False
            deep_checks["graph_client_error"] = str(exc)

        try:
            execution_calendar_id = getattr(app.state, "execution_calendar_id", None)
            deep_checks["execution_calendar_cached"] = bool(execution_calendar_id)
        except Exception as exc:
            deep_checks["execution_calendar_cached"] = False
            deep_checks["execution_calendar_error"] = str(exc)

        try:
            todo_list_map = getattr(app.state, "todo_list_map", None)
            deep_checks["todo_lists_cached"] = bool(todo_list_map)
            deep_checks["todo_list_count"] = len(todo_list_map or {})
        except Exception as exc:
            deep_checks["todo_lists_cached"] = False
            deep_checks["todo_lists_error"] = str(exc)

        payload["checks"].update(deep_checks)

    return payload