"""Release calendar with read compatibility for the former four-digit years."""
from datetime import date, datetime, timedelta, timezone
import re

TAIPEI = timezone(timedelta(hours=8))


def version_key(value: str) -> tuple[date, bool, int]:
    """Order the new names after historic releases on the same day."""
    if not isinstance(value, str):
        raise ValueError("Invalid firmware version")
    if value == "2026.12.28.1":
        year, month, day, revision = map(int, value.split("."))
        return date(year, month, day), False, revision
    if not re.fullmatch(r"(?:20)?[0-9]{2}\.[1-9][0-9]?\.[1-9][0-9]?(?:\.[1-9][0-9]*)?", value):
        raise ValueError("Invalid firmware version")
    year, month, day, *revision = map(int, value.split("."))
    return date(2000 + year % 100, month, day), True, revision[0] if revision else 0


def bump(previous: str, day: date | None = None) -> str:
    old, modern, revision = version_key(previous)
    day = day or old
    if not old <= day <= date(2099, 12, 31):
        raise ValueError("Invalid firmware release date")
    if modern and day == old and revision >= 999:
        raise ValueError("Daily firmware revision limit reached")
    year = f"{day.year % 100:02}"
    base = f"{year}.{day.month}.{day.day}"
    return f"{base}.{revision + 1}" if modern and day == old else base


def source_day(timestamp: int) -> date:
    return datetime.fromtimestamp(timestamp, TAIPEI).date()
