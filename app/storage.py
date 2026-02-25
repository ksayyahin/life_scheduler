"""SQLite storage for settings, mappings, snapshots, and audit logs."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.models import AuditLogEntry, PlanBlock, UnscheduledTask


class SQLiteStorage:
    """Small SQLite helper around app metadata and logs."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def initialize(self) -> None:
        """Initialize all required tables."""

        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS event_mappings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    plan_date TEXT NOT NULL,
                    task_id TEXT,
                    event_id TEXT NOT NULL,
                    calendar_id TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    action TEXT NOT NULL,
                    entity_type TEXT NOT NULL,
                    entity_id TEXT,
                    status TEXT NOT NULL,
                    details_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS plan_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    plan_date TEXT NOT NULL,
                    generated_at TEXT NOT NULL,
                    dry_run INTEGER NOT NULL,
                    scheduled_json TEXT NOT NULL,
                    unscheduled_json TEXT NOT NULL
                );
                """
            )

    def set_setting(self, key: str, value: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value=excluded.value,
                    updated_at=excluded.updated_at
                """,
                (key, value, now),
            )

    def get_setting(self, key: str) -> str | None:
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else None

    def get_settings_by_prefix(self, prefix: str) -> dict[str, str]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT key, value FROM settings WHERE key LIKE ?", (f"{prefix}%",)
            ).fetchall()
        return {str(row["key"]): str(row["value"]) for row in rows}

    def insert_event_mapping(self, plan_date: date, task_id: str | None, event_id: str, calendar_id: str) -> None:
        created_at = datetime.now(timezone.utc).isoformat()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO event_mappings (plan_date, task_id, event_id, calendar_id, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (plan_date.isoformat(), task_id, event_id, calendar_id, created_at),
            )

    def add_audit_log(
        self,
        action: str,
        entity_type: str,
        entity_id: str | None,
        status: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        details = details or {}
        timestamp = datetime.now(timezone.utc).isoformat()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO audit_logs (timestamp, action, entity_type, entity_id, status, details_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (timestamp, action, entity_type, entity_id, status, json.dumps(details)),
            )

    def get_audit_logs_by_day(self, target_day: date) -> list[AuditLogEntry]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT timestamp, action, entity_type, entity_id, status, details_json
                FROM audit_logs
                WHERE timestamp >= ? AND timestamp < ?
                ORDER BY timestamp ASC
                """,
                (
                    f"{target_day.isoformat()}T00:00:00",
                    f"{target_day.isoformat()}T23:59:59.999999",
                ),
            ).fetchall()

        entries: list[AuditLogEntry] = []
        for row in rows:
            entries.append(
                AuditLogEntry(
                    timestamp=datetime.fromisoformat(str(row["timestamp"])),
                    action=str(row["action"]),
                    entity_type=str(row["entity_type"]),
                    entity_id=str(row["entity_id"]) if row["entity_id"] is not None else None,
                    status=str(row["status"]),
                    details=json.loads(str(row["details_json"])),
                )
            )
        return entries

    def save_plan_snapshot(
        self,
        target_day: date,
        dry_run: bool,
        scheduled_blocks: list[PlanBlock],
        unscheduled_tasks: list[UnscheduledTask],
    ) -> None:
        generated_at = datetime.now(timezone.utc).isoformat()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO plan_snapshots (plan_date, generated_at, dry_run, scheduled_json, unscheduled_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    target_day.isoformat(),
                    generated_at,
                    1 if dry_run else 0,
                    json.dumps([block.model_dump(mode="json") for block in scheduled_blocks]),
                    json.dumps([task.model_dump(mode="json") for task in unscheduled_tasks]),
                ),
            )

    def get_latest_plan_snapshot(self, target_day: date) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT plan_date, generated_at, dry_run, scheduled_json, unscheduled_json
                FROM plan_snapshots
                WHERE plan_date = ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (target_day.isoformat(),),
            ).fetchone()

        if not row:
            return None

        return {
            "plan_date": str(row["plan_date"]),
            "generated_at": str(row["generated_at"]),
            "dry_run": bool(row["dry_run"]),
            "scheduled": json.loads(str(row["scheduled_json"])),
            "unscheduled": json.loads(str(row["unscheduled_json"])),
        }
