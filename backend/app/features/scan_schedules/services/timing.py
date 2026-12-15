"""Wanneer een geplande scan de volgende keer draait (pure functies, geen database).

Alle tijden op de klok van Europe/Amsterdam; `next_occurrence` geeft UTC terug. Over de
overgang naar zomer- of wintertijd heen blijft het tijdstip op de klok gelijk (06:00 blijft
06:00). Een tijd die op de dag van de zomertijd niet bestaat (02:00–03:00) schuift een uur op.

- weekly: elke week op `weekday` (0 = maandag).
- biweekly: om de week op `weekday`, in de weken van `anchor_date` (die week, en dan elke
  tweede week). Zonder anker gedraagt hij zich als weekly.
- monthly: elke maand op `day_of_month` (1–28).
- quarterly: op `day_of_month` van januari, april, juli en oktober.
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    TZ: Any = ZoneInfo("Europe/Amsterdam")
except ZoneInfoNotFoundError:  # image zonder tz-database: dan op UTC
    TZ = timezone.utc

TIMEZONE_NAME = "Europe/Amsterdam"
CADENCES: tuple[str, ...] = ("weekly", "biweekly", "monthly", "quarterly")
WEEKDAY_CADENCES: frozenset[str] = frozenset({"weekly", "biweekly"})
DAY_CADENCES: frozenset[str] = frozenset({"monthly", "quarterly"})
QUARTER_MONTHS: tuple[int, ...] = (1, 4, 7, 10)
MAX_DAY_OF_MONTH = 28

_TIME_RE = re.compile(r"^([01]\d|2[0-3]):(00|15|30|45)$")


def as_utc(value: datetime | None) -> datetime | None:
    """Naïeve tijden (SQLite) tellen als UTC."""
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def is_valid_time(value: str | None) -> bool:
    """"HH:MM" met minuten 00, 15, 30 of 45."""
    return bool(_TIME_RE.match(str(value or "")))


def parse_time(value: str) -> time:
    hours, minutes = str(value).split(":", 1)
    return time(int(hours), int(minutes))


def local_date(moment: datetime) -> date:
    return as_utc(moment).astimezone(TZ).date()


def _at(day: date, clock: time) -> datetime:
    """Het moment `clock` op `day` in Europe/Amsterdam, in UTC."""
    return datetime.combine(day, clock).replace(tzinfo=TZ).astimezone(timezone.utc)


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _first_weekday_on_or_after(day: date, weekday: int) -> date:
    return day + timedelta(days=(weekday - day.weekday()) % 7)


def _add_months(year: int, month: int, delta: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


def next_occurrence(
    cadence: str,
    weekday: int | None,
    day_of_month: int | None,
    time_of_day: str,
    anchor_date: date | None,
    after: datetime,
) -> datetime:
    """Het eerste geplande moment ná `after` (strikt later), in UTC."""
    after_utc = as_utc(after)
    clock = parse_time(time_of_day)
    start = after_utc.astimezone(TZ).date()

    if cadence in WEEKDAY_CADENCES:
        if weekday is None or not 0 <= int(weekday) <= 6:
            raise ValueError("Voor dit ritme is een weekdag nodig.")
        day = _first_weekday_on_or_after(start, int(weekday))
        step = 7
        if cadence == "biweekly" and anchor_date is not None:
            step = 14
            weeks = (_monday(day) - _monday(anchor_date)).days // 7
            if weeks % 2:
                day += timedelta(days=7)
        while _at(day, clock) <= after_utc:
            day += timedelta(days=step)
        return _at(day, clock)

    if cadence in DAY_CADENCES:
        if day_of_month is None or not 1 <= int(day_of_month) <= MAX_DAY_OF_MONTH:
            raise ValueError("Voor dit ritme is een dag van de maand (1–28) nodig.")
        year, month = start.year, start.month
        if cadence == "quarterly":
            while month not in QUARTER_MONTHS:
                year, month = _add_months(year, month, -1)
        step = 3 if cadence == "quarterly" else 1
        while True:
            moment = _at(date(year, month, int(day_of_month)), clock)
            if moment > after_utc:
                return moment
            year, month = _add_months(year, month, step)

    raise ValueError(f"Onbekend ritme: {cadence}")


def biweekly_anchor(weekday: int, time_of_day: str, now: datetime) -> date:
    """Anker voor "Elke 2 weken": de datum van de eerstvolgende keer (zoals weekly)."""
    return local_date(next_occurrence("weekly", weekday, None, time_of_day, None, now))


__all__ = [
    "CADENCES",
    "DAY_CADENCES",
    "MAX_DAY_OF_MONTH",
    "TIMEZONE_NAME",
    "TZ",
    "WEEKDAY_CADENCES",
    "as_utc",
    "biweekly_anchor",
    "is_valid_time",
    "local_date",
    "next_occurrence",
    "parse_time",
]
