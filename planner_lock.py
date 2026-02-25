from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


class PlannerRunLockedError(Exception):
    pass


@dataclass
class PlannerLockConfig:
    path: Path = Path("runtime") / "planner_run.lock"
    stale_after_seconds: int = 60 * 30  # 30 min


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def planner_run_lock(config: PlannerLockConfig | None = None):
    cfg = config or PlannerLockConfig()
    cfg.path.parent.mkdir(parents=True, exist_ok=True)

    acquired = False

    while True:
        try:
            fd = os.open(str(cfg.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(json.dumps({
                    "created_at_utc": _now_utc_iso(),
                    "pid": os.getpid(),
                    "hostname": os.environ.get("COMPUTERNAME", ""),
                }, indent=2))
            acquired = True
            break
        except FileExistsError:
            try:
                age = time.time() - cfg.path.stat().st_mtime
            except FileNotFoundError:
                continue

            if age > cfg.stale_after_seconds:
                try:
                    cfg.path.unlink(missing_ok=True)
                    continue
                except Exception:
                    pass

            raise PlannerRunLockedError(
                f"Planner run already in progress (lock file: {cfg.path})"
            )

    try:
        yield
    finally:
        if acquired:
            try:
                cfg.path.unlink(missing_ok=True)
            except Exception:
                # Do not crash response on cleanup failure
                pass