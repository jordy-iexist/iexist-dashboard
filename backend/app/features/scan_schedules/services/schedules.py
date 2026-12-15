"""Planningen per klant lezen en opslaan (hoofdschakelaar en per scan).

- Geen rij = uit, met de standaardwaarden uit het register.
- `next_run_at` staat alleen gevuld als de scan aan staat. Zet je de hoofdschakelaar aan, dan
  wordt hij voor alle ingeschakelde scans opnieuw gerekend vanaf nu (geen inhaalrace).
- Uitzetten van een scan wist `next_run_at` en `retry_until`.
De functies hier committen (ze worden alleen door de router aangeroepen).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.db.models import CustomerWebsite, ScanSchedule
from app.features.scan_schedules.services.registry import REGISTRY, ScanSpec
from app.features.scan_schedules.services.timing import (
    CADENCES,
    DAY_CADENCES,
    MAX_DAY_OF_MONTH,
    WEEKDAY_CADENCES,
    biweekly_anchor,
    is_valid_time,
    next_occurrence,
)

MESSAGES: dict[str, str] = {
    "cadence": "Kies een ritme: wekelijks, elke 2 weken, maandelijks of elk kwartaal.",
    "cadence_not_allowed": "Dit ritme kan niet voor deze scan. Het maandrapport kan alleen maandelijks.",
    "weekday": "Kies voor dit ritme een weekdag (maandag t/m zondag).",
    "day_of_month": f"Kies voor dit ritme een dag van de maand (1 t/m {MAX_DAY_OF_MONTH}).",
    "time": "Kies een tijdstip als UU:MM, in stappen van een kwartier (bijv. 06:00 of 06:15).",
    "unavailable": "Deze scan kan nog niet automatisch draaien: {reason}.",
}


class ScheduleError(Exception):
    """Ongeldige planning; `message` is de melding voor de gebruiker (400)."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def _now() -> datetime:
    return datetime.now(timezone.utc)


def rows_by_type(db: Session, customer_id: str) -> dict[str, ScanSchedule]:
    rows = db.query(ScanSchedule).filter(ScanSchedule.customer_website_id == customer_id).all()
    return {row.scan_type: row for row in rows}


def next_run(row: ScanSchedule, after: datetime) -> datetime:
    """Het eerste geplande moment van deze planning ná `after`."""
    return next_occurrence(row.cadence, row.weekday, row.day_of_month, row.time_of_day, row.anchor_date, after)


def validate(spec: ScanSpec, cadence: str, weekday: int | None, day_of_month: int | None,
             time_of_day: str) -> tuple[int | None, int | None]:
    """Controleer ritme, dag en tijd; geeft (weekday, day_of_month) zoals ze worden opgeslagen."""
    if cadence not in CADENCES:
        raise ScheduleError(MESSAGES["cadence"])
    if cadence not in spec.allowed_cadences:
        raise ScheduleError(MESSAGES["cadence_not_allowed"])
    if not is_valid_time(time_of_day):
        raise ScheduleError(MESSAGES["time"])
    if cadence in WEEKDAY_CADENCES:
        if weekday is None or not 0 <= weekday <= 6:
            raise ScheduleError(MESSAGES["weekday"])
        return weekday, None
    if cadence in DAY_CADENCES:
        if day_of_month is None or not 1 <= day_of_month <= MAX_DAY_OF_MONTH:
            raise ScheduleError(MESSAGES["day_of_month"])
        return None, day_of_month
    raise ScheduleError(MESSAGES["cadence"])  # pragma: no cover - CADENCES dekt alles


def update_schedule(
    db: Session,
    customer: CustomerWebsite,
    spec: ScanSpec,
    *,
    enabled: bool,
    cadence: str,
    weekday: int | None,
    day_of_month: int | None,
    time_of_day: str,
    user_id: str,
    now: datetime | None = None,
) -> ScanSchedule:
    """Sla één planning op. `ScheduleError` bij een ongeldige combinatie, of bij aanzetten
    terwijl de scan (nog) niet kan."""
    now = now or _now()
    weekday, day_of_month = validate(spec, cadence, weekday, day_of_month, time_of_day)
    if enabled:
        reason = spec.availability(db, customer)
        if reason:
            raise ScheduleError(MESSAGES["unavailable"].format(reason=reason))

    row = rows_by_type(db, customer.id).get(spec.key)
    if row is None:
        row = ScanSchedule(id=str(uuid.uuid4()), customer_website_id=customer.id, scan_type=spec.key,
                           enabled=False, created_at=now)
        db.add(row)
    timing_changed = (
        not row.enabled
        or row.cadence != cadence
        or row.weekday != weekday
        or row.day_of_month != day_of_month
        or row.time_of_day != time_of_day
        or row.next_run_at is None
    )
    if cadence == "biweekly" and (row.cadence != "biweekly" or row.weekday != weekday or row.anchor_date is None):
        row.anchor_date = biweekly_anchor(weekday, time_of_day, now)
    elif cadence != "biweekly":
        row.anchor_date = None

    row.cadence = cadence
    row.weekday = weekday
    row.day_of_month = day_of_month
    row.time_of_day = time_of_day
    row.enabled = enabled
    row.updated_by = user_id
    row.updated_at = now
    if not enabled:
        row.next_run_at = None
        row.retry_until = None
    elif timing_changed:
        row.next_run_at = next_run(row, now)
        row.retry_until = None
    db.commit()
    return row


def set_master_switch(db: Session, customer: CustomerWebsite, enabled: bool, now: datetime | None = None) -> None:
    """Hoofdschakelaar. Bij aanzetten (van uit naar aan) rekenen alle ingeschakelde scans hun
    volgende moment opnieuw vanaf nu, zodat gemiste momenten niet allemaal tegelijk draaien."""
    now = now or _now()
    was_enabled = bool(customer.auto_scans_enabled)
    customer.auto_scans_enabled = enabled
    if enabled and not was_enabled:
        for row in rows_by_type(db, customer.id).values():
            if row.enabled:
                row.next_run_at = next_run(row, now)
                row.retry_until = None
                row.updated_at = now
    db.commit()


__all__ = [
    "MESSAGES",
    "ScheduleError",
    "next_run",
    "rows_by_type",
    "set_master_switch",
    "update_schedule",
    "validate",
]
