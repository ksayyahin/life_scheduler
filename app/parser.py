"""Task capture parser for free-form text commands."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.models import CapturedTaskParsed, TaskCategory, TaskPriority


WEEKDAY_INDEX = {
    "monday": 0,
    "mon": 0,
    "tuesday": 1,
    "tue": 1,
    "wednesday": 2,
    "wed": 2,
    "thursday": 3,
    "thu": 3,
    "friday": 4,
    "fri": 4,
    "saturday": 5,
    "sat": 5,
    "sunday": 6,
    "sun": 6,
}

CATEGORY_LOOKUP = {item.value.lower(): item for item in TaskCategory}
PRIORITY_LOOKUP = {item.value.lower(): item for item in TaskPriority}
DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ParseError(ValueError):
    """Raised when capture text cannot be parsed."""


def _parse_due_hint(hint: str, now: datetime) -> date:
    lowered = hint.lower()
    today = now.date()

    if lowered == "today":
        return today
    if lowered == "tomorrow":
        return today + timedelta(days=1)
    if DATE_PATTERN.match(lowered):
        return date.fromisoformat(lowered)
    if lowered in WEEKDAY_INDEX:
        target = WEEKDAY_INDEX[lowered]
        delta = (target - today.weekday()) % 7
        return today + timedelta(days=delta)

    raise ParseError(
        "Could not parse due date hint. Use today, tomorrow, YYYY-MM-DD, or weekday name."
    )


def parse_capture_text(
    text: str,
    *,
    timezone_name: str = "America/Chicago",
    now: datetime | None = None,
) -> CapturedTaskParsed:
    """Parse free-form capture text into structured task fields."""

    if not text or not text.strip():
        raise ParseError(
            "Task text is empty. Example: 'Thermo homework 60 priority high today category Academics'."
        )

    normalized = " ".join(text.strip().split())
    tokens = normalized.split(" ")
    consumed: set[int] = set()

    priority = TaskPriority.MEDIUM
    category = TaskCategory.MISC
    due_hint: str | None = None
    due_date: date | None = None

    reference_now = now or datetime.now(ZoneInfo(timezone_name))

    for idx, token in enumerate(tokens):
        lowered = token.lower()

        if lowered == "priority":
            if idx + 1 >= len(tokens):
                raise ParseError("Missing priority value after 'priority'. Use high, medium, or low.")
            value = tokens[idx + 1].lower()
            if value not in PRIORITY_LOOKUP:
                raise ParseError(
                    "Invalid priority value. Use one of: high, medium, low."
                )
            priority = PRIORITY_LOOKUP[value]
            consumed.update({idx, idx + 1})
            continue

        if lowered == "category":
            if idx + 1 >= len(tokens):
                raise ParseError(
                    "Missing category value after 'category'. Use Physical, Dietary, Academics, Jobs, or Misc."
                )
            value = tokens[idx + 1].lower()
            if value not in CATEGORY_LOOKUP:
                raise ParseError(
                    "Invalid category value. Use one of: Physical, Dietary, Academics, Jobs, Misc."
                )
            category = CATEGORY_LOOKUP[value]
            consumed.update({idx, idx + 1})
            continue

        if idx in consumed:
            continue

        low_clean = lowered.strip(",")
        if low_clean in {"today", "tomorrow"} or DATE_PATTERN.match(low_clean) or low_clean in WEEKDAY_INDEX:
            due_hint = low_clean
            due_date = _parse_due_hint(low_clean, reference_now)
            consumed.add(idx)

    duration_minutes: int | None = None
    duration_index: int | None = None
    for idx, token in enumerate(tokens):
        if idx in consumed:
            continue
        if token.isdigit():
            duration_minutes = int(token)
            duration_index = idx
            break

    if duration_minutes is None or duration_minutes <= 0:
        raise ParseError(
            "Could not parse duration minutes. Include a positive integer like '60'."
        )

    consumed.add(duration_index)
    title_tokens = [token for idx, token in enumerate(tokens) if idx not in consumed]
    title = " ".join(title_tokens).strip()

    if not title:
        raise ParseError(
            "Could not parse task title. Example: 'Thermo homework 60 priority high category Academics'."
        )

    return CapturedTaskParsed(
        title=title,
        duration_minutes=duration_minutes,
        priority=priority,
        category=category,
        due_date=due_date,
        due_hint=due_hint,
    )
