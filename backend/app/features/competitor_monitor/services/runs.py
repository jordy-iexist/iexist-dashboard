"""Runs van de concurrentmonitoring klaarzetten, afsluiten en herstellen.

Gedeeld door de knop "Nu controleren" (`router.py`) en de wekelijkse ronde (`worker/run.py`).
Een run heeft een levensteken (`updated_at`): de worker werkt het bij elke stap en elke
pollpoging bij. Een actieve run zonder levensteken sinds `STALE_RUN_AFTER` (bijv. na een herstart
van de worker) wordt bij het lezen `failed`, zodat hij niet eeuwig "loopt".
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.db.models import CompetitorMonitorRun as Run
from app.db.models import CompetitorMonitorSettings
from app.features.competitor_monitor.schemas import RunStats
from app.features.launch_checklist.services.scan_recovery import is_older_than

ACTIVE_RUN_STATUSES: tuple[str, ...] = ("queued", "serps", "pages")
# De worker pollt elke paar minuten en werkt bij het ophalen van pagina's het levensteken om
# de 20 pagina's bij; een half uur stilte (ruim, want een poging kan achter andere taken in de
# wachtrij staan) betekent dat er niets meer loopt. Een run die in de
# wachtrij staat (gespreid gestart door de wekelijkse ronde) krijgt de tijd tot zijn countdown
# plus deze marge (zie `queued_until` bij `start_run`).
STALE_RUN_AFTER = timedelta(minutes=30)

STALE_MESSAGE = ("De controle is onderbroken (bijvoorbeeld door een herstart van de server). "
                 "Probeer het opnieuw met \"Nu controleren\".")
NOT_QUEUED_MESSAGE = ("De controle kon niet worden ingepland: de takenwachtrij is niet bereikbaar. "
                      "Probeer het later opnieuw.")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def active_run(db: Session, customer_id: str) -> Run | None:
    return (
        db.query(Run)
        .filter(Run.customer_website_id == customer_id, Run.status.in_(ACTIVE_RUN_STATUSES))
        .order_by(Run.started_at.desc())
        .first()
    )


def last_run(db: Session, customer_id: str) -> Run | None:
    return (
        db.query(Run)
        .filter(Run.customer_website_id == customer_id)
        .order_by(Run.started_at.desc(), Run.id.desc())
        .first()
    )


def latest_done_run(db: Session, customer_id: str) -> Run | None:
    """De laatste geslaagde run (status `done`) van de klant, op `started_at`."""
    return (
        db.query(Run)
        .filter(Run.customer_website_id == customer_id, Run.status == "done")
        .order_by(Run.started_at.desc(), Run.id.desc())
        .first()
    )


def recover_stale_runs(db: Session, customer_id: str, now: datetime | None = None) -> int:
    """Zet actieve runs van de klant zonder levensteken op `failed`. Geeft het aantal terug."""
    now = now or _now()
    count = 0
    for run in db.query(Run).filter(Run.customer_website_id == customer_id,
                                    Run.status.in_(ACTIVE_RUN_STATUSES)).all():
        if is_older_than(run.updated_at, STALE_RUN_AFTER, now=now):
            run.status = "failed"
            run.error = STALE_MESSAGE
            run.finished_at = now
            run.updated_at = now
            count += 1
    if count:
        db.commit()
    return count


def start_run(
    db: Session,
    customer_id: str,
    *,
    trigger: str,
    user_id: str | None,
    now: datetime | None = None,
    queued_until: datetime | None = None,
) -> Run | None:
    """Maak een run aan met status `queued`; None als er al een actieve run is (die geen
    levensteken meer gaf wordt eerst `failed`). Commit.

    `queued_until`: bij een gespreide start het moment waarop de taak begint; het levensteken
    staat dan op dat moment, zodat de run in de wachtrij niet als vastgelopen geldt.
    """
    now = now or _now()
    recover_stale_runs(db, customer_id, now)
    # Op PostgreSQL voorkomt de rijvergrendeling dat twee starts tegelijk elk een run aanmaken.
    db.query(CompetitorMonitorSettings).filter(
        CompetitorMonitorSettings.customer_website_id == customer_id
    ).with_for_update().first()
    if active_run(db, customer_id) is not None:
        db.rollback()
        return None
    run = Run(
        id=str(uuid.uuid4()),
        customer_website_id=customer_id,
        status="queued",
        trigger=trigger,
        keywords=[],
        serp_tasks=None,
        stats=RunStats().model_dump(),
        error=None,
        created_by=user_id,
        started_at=now,
        updated_at=max(now, queued_until) if queued_until is not None else now,
    )
    db.add(run)
    db.commit()
    return run


def fail_run(db: Session, run: Run, message: str, now: datetime | None = None) -> None:
    """Run op `failed` met een Nederlandse melding. Commit."""
    now = now or _now()
    run.status = "failed"
    run.error = message[:1000]
    run.finished_at = now
    run.updated_at = now
    db.commit()


def mark_not_queued(db: Session, run: Run) -> None:
    fail_run(db, run, NOT_QUEUED_MESSAGE)


__all__ = [
    "ACTIVE_RUN_STATUSES",
    "STALE_MESSAGE",
    "STALE_RUN_AFTER",
    "active_run",
    "fail_run",
    "last_run",
    "latest_done_run",
    "mark_not_queued",
    "recover_stale_runs",
    "start_run",
]
