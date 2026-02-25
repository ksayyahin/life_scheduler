"""FastAPI entrypoint for life_scheduler."""

from __future__ import annotations

from datetime import date, datetime
from functools import lru_cache
from zoneinfo import ZoneInfo

from fastapi import Body, Depends, FastAPI, HTTPException

from app.calendar_service import CalendarService
from app.config import Settings, get_settings
from app.graph_auth import GraphAuthenticator
from app.graph_client import GraphClient, GraphAPIError
from app.logging_setup import get_logger, install_request_logging, setup_logging
from app.models import (
    AuditLogEntry,
    CapturedTaskInput,
    DailyPlanResult,
    LogDayRequest,
    PlanRequest,
    RebuildRequest,
    TaskCaptureResponse,
)
from app.parser import ParseError, parse_capture_text
from app.scheduler import build_daily_plan
from app.storage import SQLiteStorage
from app.todo_service import TodoService


@lru_cache(maxsize=1)
def get_storage() -> SQLiteStorage:
    settings = get_settings()
    storage = SQLiteStorage(settings.sqlite_path)
    storage.initialize()
    return storage


@lru_cache(maxsize=1)
def get_graph_authenticator() -> GraphAuthenticator:
    return GraphAuthenticator(get_settings())


@lru_cache(maxsize=1)
def get_graph_client() -> GraphClient:
    return GraphClient(get_graph_authenticator())


def get_todo_service(
    graph_client: GraphClient = Depends(get_graph_client),
    storage: SQLiteStorage = Depends(get_storage),
    settings: Settings = Depends(get_settings),
) -> TodoService:
    return TodoService(graph_client=graph_client, storage=storage, settings=settings)


def get_calendar_service(
    graph_client: GraphClient = Depends(get_graph_client),
    storage: SQLiteStorage = Depends(get_storage),
    settings: Settings = Depends(get_settings),
) -> CalendarService:
    return CalendarService(graph_client=graph_client, storage=storage, settings=settings)


def _today_in_timezone(settings: Settings) -> date:
    return datetime.now(ZoneInfo(settings.timezone)).date()


def _build_plan_for_day(
    target_day: date,
    dry_run: bool,
    *,
    settings: Settings,
    todo_service: TodoService,
    calendar_service: CalendarService,
    storage: SQLiteStorage,
) -> DailyPlanResult:
    fixed_events = calendar_service.list_fixed_events(target_day)
    tasks = todo_service.fetch_incomplete_tasks()

    plan = build_daily_plan(
        target_day=target_day,
        timezone_name=settings.timezone,
        fixed_events=fixed_events,
        tasks=tasks,
        day_start=settings.default_day_start,
        day_end=settings.default_day_end,
        dry_run=dry_run,
    )

    sync_stats = calendar_service.sync_execution_blocks(
        target_day,
        plan.scheduled_blocks,
        dry_run=dry_run,
    )
    plan.summary.update(sync_stats)

    storage.save_plan_snapshot(
        target_day=target_day,
        dry_run=dry_run,
        scheduled_blocks=plan.scheduled_blocks,
        unscheduled_tasks=plan.unscheduled_tasks,
    )
    storage.add_audit_log(
        action="build",
        entity_type="plan",
        entity_id=target_day.isoformat(),
        status="success",
        details={
            "dry_run": dry_run,
            "scheduled": len(plan.scheduled_blocks),
            "unscheduled": len(plan.unscheduled_tasks),
        },
    )

    return plan


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(settings.log_level)

    app = FastAPI(title="life_scheduler", version="1.0.0")
    install_request_logging(app)
    logger = get_logger("life_scheduler.api")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/task/capture", response_model=TaskCaptureResponse)
    def capture_task(
        payload: CapturedTaskInput,
        todo_service: TodoService = Depends(get_todo_service),
        settings: Settings = Depends(get_settings),
    ) -> TaskCaptureResponse:
        try:
            parsed = parse_capture_text(payload.text, timezone_name=settings.timezone)
        except ParseError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        result = todo_service.create_task_from_capture(parsed)
        logger.info(
            "task_captured",
            extra={
                "list_name": result["list_name"],
                "duration_minutes": parsed.duration_minutes,
                "priority": parsed.priority.value,
            },
        )
        return TaskCaptureResponse(
            parsed=parsed,
            created_task_id=str(result["task"]["id"]),
            list_id=result["list_id"],
            list_name=result["list_name"],
        )

    @app.post("/plan/today", response_model=DailyPlanResult)
    def plan_today(
        payload: PlanRequest = Body(default=PlanRequest()),
        settings: Settings = Depends(get_settings),
        todo_service: TodoService = Depends(get_todo_service),
        calendar_service: CalendarService = Depends(get_calendar_service),
        storage: SQLiteStorage = Depends(get_storage),
    ) -> DailyPlanResult:
        target_day = _today_in_timezone(settings)
        try:
            return _build_plan_for_day(
                target_day=target_day,
                dry_run=payload.dry_run,
                settings=settings,
                todo_service=todo_service,
                calendar_service=calendar_service,
                storage=storage,
            )
        except GraphAPIError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/plan/rebuild", response_model=DailyPlanResult)
    def plan_rebuild(
        payload: RebuildRequest,
        settings: Settings = Depends(get_settings),
        todo_service: TodoService = Depends(get_todo_service),
        calendar_service: CalendarService = Depends(get_calendar_service),
        storage: SQLiteStorage = Depends(get_storage),
    ) -> DailyPlanResult:
        try:
            return _build_plan_for_day(
                target_day=payload.date,
                dry_run=payload.dry_run,
                settings=settings,
                todo_service=todo_service,
                calendar_service=calendar_service,
                storage=storage,
            )
        except GraphAPIError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.get("/plan/today")
    def get_plan_today(
        settings: Settings = Depends(get_settings),
        storage: SQLiteStorage = Depends(get_storage),
    ) -> dict[str, object]:
        target_day = _today_in_timezone(settings)
        snapshot = storage.get_latest_plan_snapshot(target_day)
        if snapshot is None:
            raise HTTPException(status_code=404, detail="No plan snapshot found for today")
        return snapshot

    @app.post("/log/day", response_model=list[AuditLogEntry])
    def log_day(
        payload: LogDayRequest | None = Body(default=None),
        settings: Settings = Depends(get_settings),
        storage: SQLiteStorage = Depends(get_storage),
    ) -> list[AuditLogEntry]:
        target_day = payload.date if payload and payload.date else _today_in_timezone(settings)
        return storage.get_audit_logs_by_day(target_day)

    return app


app = create_app()
