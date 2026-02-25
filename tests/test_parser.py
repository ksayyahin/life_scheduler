from datetime import datetime

import pytest

from app.models import TaskCategory, TaskPriority
from app.parser import ParseError, parse_capture_text


def test_parse_capture_happy_path() -> None:
    parsed = parse_capture_text(
        "Thermo homework 60 priority high today category Academics",
        timezone_name="America/Chicago",
        now=datetime(2026, 2, 25, 9, 0, 0),
    )

    assert parsed.title == "Thermo homework"
    assert parsed.duration_minutes == 60
    assert parsed.priority == TaskPriority.HIGH
    assert parsed.category == TaskCategory.ACADEMICS
    assert parsed.due_date.isoformat() == "2026-02-25"


def test_parse_category_defaults_to_misc() -> None:
    parsed = parse_capture_text(
        "Buy socks 30 priority low tomorrow",
        timezone_name="America/Chicago",
        now=datetime(2026, 2, 25, 9, 0, 0),
    )

    assert parsed.category == TaskCategory.MISC
    assert parsed.priority == TaskPriority.LOW
    assert parsed.due_date.isoformat() == "2026-02-26"


def test_parse_weekday_hint() -> None:
    parsed = parse_capture_text(
        "Job applications 45 friday category Jobs",
        timezone_name="America/Chicago",
        now=datetime(2026, 2, 25, 9, 0, 0),
    )

    assert parsed.due_date.isoformat() == "2026-02-27"


def test_parse_missing_duration_raises_error() -> None:
    with pytest.raises(ParseError) as exc:
        parse_capture_text("Thermo homework priority high category Academics")

    assert "duration" in str(exc.value).lower()


def test_parse_invalid_priority_raises_error() -> None:
    with pytest.raises(ParseError) as exc:
        parse_capture_text("Thermo homework 60 priority urgent category Academics")

    assert "priority" in str(exc.value).lower()
