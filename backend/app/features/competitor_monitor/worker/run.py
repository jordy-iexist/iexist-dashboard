"""Celery-taken van de concurrentmonitoring.

- `run_competitor_monitor_task(run_id)`: één run van één klant. Zet de run telkens een stap
  verder (`services/runner.advance`). Zolang DataForSEO de uitslagen nog niet klaar heeft komt
  de taak terug via een Celery-retry met countdown (hooguit ±1 uur na het posten). Een fout zet
  de run op `failed` met een Nederlandse melding.
- `run_competitor_monitor_dispatch_task()`: de wekelijkse ronde (Celery beat, standaard maandag
  06:00 Europe/Amsterdam). Kiest met `schedule.is_due` de klanten (weekly: elke maandag, monthly:
  de eerste maandag van de maand) en start per klant een run, gespreid met een countdown van
  `SPREAD_SECONDS` per klant, zodat de worker niet volloopt. Met COMPETITOR_MONITOR_ENABLED=false
  slaat de ronde over; "Nu controleren" werkt dan nog wel.

Geen sleutels of klantgegevens in logregels (alleen id's en aantallen).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from celery.utils.log import get_task_logger

from app.core.config import settings
from app.db.models import CompetitorMonitorRun, CompetitorMonitorSettings
from app.db.session import SessionLocal
from app.features.competitor_monitor.services import runner, runs
from app.features.competitor_monitor.services.schedule import is_due, python_weekday
from app.features.competitor_monitor.services.selection import stored_keywords
from app.features.monthly_report.services.periods import today_local
from app.services import dataforseo
from app.services.dataforseo import DataForSeoServiceError
from app.worker.celery_app import celery_app

logger = get_task_logger(__name__)

# Pauze tussen de starts van twee klant-runs in de wekelijkse ronde.
SPREAD_SECONDS = 120
# Per uitvoering (ook per retry): pagina's ophalen (tot ±500) en tot 30 adviezen.
SOFT_TIME_LIMIT = 3000
TIME_LIMIT = 3300

TIMEOUT_MESSAGE = "De controle duurde te lang en is afgebroken. Probeer het opnieuw met minder zoekwoorden."


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _fail(run_id: str, message: str) -> None:
    with SessionLocal() as db:
        run = db.get(CompetitorMonitorRun, run_id)
        if run is not None and run.status in runs.ACTIVE_RUN_STATUSES:
            runs.fail_run(db, run, message)


@celery_app.task(
    bind=True,
    name="app.worker.tasks.run_competitor_monitor_task",
    soft_time_limit=SOFT_TIME_LIMIT,
    time_limit=TIME_LIMIT,
    max_retries=None,
)
def run_competitor_monitor_task(self, run_id: str) -> dict[str, Any]:
    """Antwoord: `{"state": "done" | "failed" | "skipped"}`; bij wachten een Celery-retry."""
    step: runner.Step | None = None
    try:
        with SessionLocal() as db:
            run = db.get(CompetitorMonitorRun, run_id)
            if run is None or run.status not in runs.ACTIVE_RUN_STATUSES:
                return {"state": "skipped"}
            try:
                step = runner.advance(db, run)
            except runner.RunError as exc:
                db.rollback()
                runs.fail_run(db, db.get(CompetitorMonitorRun, run_id), exc.message)
                return {"state": "failed"}
            except DataForSeoServiceError as exc:
                db.rollback()
                logger.warning("Monitoring: run %s mislukt bij DataForSEO (%s)", run_id, exc.code)
                runs.fail_run(db, db.get(CompetitorMonitorRun, run_id), exc.message)
                return {"state": "failed"}
    except SoftTimeLimitExceeded:
        logger.warning("Monitoring: run %s liep tegen de tijdslimiet", run_id)
        _fail(run_id, TIMEOUT_MESSAGE)
        return {"state": "failed"}
    except Exception:
        logger.exception("Monitoring: run %s mislukt door een onverwachte fout", run_id)
        _fail(run_id, runner.MESSAGES["unexpected"])
        return {"state": "failed"}

    if step is not None and step.state == "wait":
        raise self.retry(countdown=step.countdown, max_retries=None)
    return {"state": "done"}


def due_customers(today) -> list[str]:
    """Id's van de klanten die vandaag aan de beurt zijn en zoekwoorden hebben."""
    weekday = python_weekday(settings.competitor_monitor_weekday)
    with SessionLocal() as db:
        rows = db.query(CompetitorMonitorSettings).order_by(CompetitorMonitorSettings.customer_website_id).all()
        return [
            row.customer_website_id for row in rows
            if is_due(row.frequency, today, weekday=weekday) and stored_keywords(row.keywords)
        ]


@celery_app.task(
    name="app.worker.tasks.run_competitor_monitor_dispatch_task",
    soft_time_limit=240,
    time_limit=300,
)
def run_competitor_monitor_dispatch_task() -> dict[str, Any]:
    """Start de runs van de klanten die vandaag aan de beurt zijn.

    Antwoord: `{"state": "disabled" | "not_configured" | "ok" | "timeout", "queued": [...],
    "skipped_active": [...], "not_queued": [...]}` (klant-ids).
    """
    result: dict[str, Any] = {"state": "ok", "queued": [], "skipped_active": [], "not_queued": []}
    if not settings.competitor_monitor_enabled:
        logger.info("Monitoring: de wekelijkse ronde staat uit (COMPETITOR_MONITOR_ENABLED=false).")
        return {**result, "state": "disabled"}
    if not dataforseo.is_configured():
        logger.info("Monitoring: de wekelijkse ronde is overgeslagen: DataForSEO is niet gekoppeld.")
        return {**result, "state": "not_configured"}
    now = _now()
    try:
        for customer_id in due_customers(today_local(now)):
            countdown = SPREAD_SECONDS * (len(result["queued"]))
            with SessionLocal() as db:
                run = runs.start_run(db, customer_id, trigger="scheduled", user_id=None, now=now,
                                     queued_until=now + timedelta(seconds=countdown))
                if run is None:
                    result["skipped_active"].append(customer_id)
                    continue
                try:
                    run_competitor_monitor_task.apply_async((run.id,), countdown=countdown)
                except Exception as exc:  # noqa: BLE001 - bijv. Redis niet bereikbaar
                    logger.warning("Monitoring: klant %s niet ingepland (%s).", customer_id, type(exc).__name__)
                    runs.mark_not_queued(db, run)
                    result["not_queued"].append(customer_id)
                    continue
            result["queued"].append(customer_id)
    except SoftTimeLimitExceeded:
        logger.warning("Monitoring: tijdslimiet van de ronde bereikt na %d klant(en).", len(result["queued"]))
        result["state"] = "timeout"
    logger.info("Monitoring: %d run(s) ingepland, %d overgeslagen (run actief), %d niet ingepland.",
                len(result["queued"]), len(result["skipped_active"]), len(result["not_queued"]))
    return result


__all__ = ["due_customers", "run_competitor_monitor_dispatch_task", "run_competitor_monitor_task"]
