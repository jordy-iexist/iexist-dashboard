"""Celery-taken van Posities › zoekwoorden beheren.

- `run_keyword_suggestions_task(customer_id)`: de voorstellen verzamelen en door Claude laten
  ordenen (knop Vernieuwen). Fout → staat "error" met een Nederlandse melding.
- `run_rank_tracking_dataforseo_task(customer_id, keyword_ids, tasks, posted_at)`: één controle via
  DataForSEO. Eerst posten (`checks.post_checks`), dan met een Celery-retry (countdown) de uitslagen
  ophalen tot alles binnen is of een uur verstreken is. De taak-id's gaan mee in de argumenten.
- `run_rank_tracking_dataforseo_dispatch_task()`: de wekelijkse ronde (Celery beat, standaard
  maandag 06:00). Hooguit `RANK_TRACKING_DATAFORSEO_MAX_KEYWORDS` zoekwoorden over alle klanten;
  per klant één taak, gespreid. Met RANK_TRACKING_DATAFORSEO_ENABLED=false slaat de ronde over.
- `run_rank_tracking_ahrefs_task(customer_id, keyword_ids)`: één controle via Ahrefs (eerste
  controle na toevoegen of Opnieuw), plafond `RANK_TRACKING_AHREFS_MAX_UNITS`.
- `run_rank_tracking_ahrefs_dispatch_task()`: de maandelijkse ronde (standaard de 1e om 06:00),
  alle klanten na elkaar binnen één unit-plafond.

`schedule_dataforseo_check` / `schedule_ahrefs_check` plannen een eerste controle direct na
toevoegen in. Geen sleutels of klantgegevens in logregels (alleen id's en aantallen).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from celery.utils.log import get_task_logger

from app.core.config import settings
from app.db.models import CustomerWebsite
from app.db.session import SessionLocal
from app.features.rank_tracking.services import checks, suggestions
from app.features.rank_tracking.services.tracked import read_and_sync
from app.services import dataforseo
from app.services.ahrefs import client as ahrefs
from app.services.ahrefs.client import AhrefsServiceError
from app.services.dataforseo import DataForSeoServiceError
from app.worker.celery_app import celery_app

logger = get_task_logger(__name__)

POLL_FIRST_SECONDS = 180
POLL_SECONDS = 90
MAX_WAIT = timedelta(hours=1)
SPREAD_SECONDS = 30


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse(value: Any) -> datetime | None:
    try:
        stamp = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


# --- voorstellen ------------------------------------------------------------------------------


@celery_app.task(name="app.worker.tasks.run_keyword_suggestions_task", soft_time_limit=540, time_limit=600)
def run_keyword_suggestions_task(customer_id: str) -> dict[str, Any]:
    """Antwoord: `{"state": "ok" | "error" | "skipped"}`."""
    try:
        with SessionLocal() as db:
            customer = db.get(CustomerWebsite, customer_id)
            if customer is None:
                return {"state": "skipped"}
            prt = read_and_sync(db, customer)
            suggestions.refresh(db, customer, prt)
            db.commit()
            return {"state": "ok"}
    except SoftTimeLimitExceeded:
        message = "Het verzamelen van de voorstellen duurde te lang en is afgebroken."
    except Exception:
        logger.exception("Voorstellen: klant %s mislukt door een onverwachte fout", customer_id)
        message = suggestions.MESSAGES["unexpected"]
    with SessionLocal() as db:
        suggestions.fail_run(db, customer_id, message)
        db.commit()
    return {"state": "error"}


# --- DataForSEO -------------------------------------------------------------------------------


@celery_app.task(
    bind=True,
    name="app.worker.tasks.run_rank_tracking_dataforseo_task",
    soft_time_limit=600,
    time_limit=660,
    max_retries=None,
)
def run_rank_tracking_dataforseo_task(
    self,
    customer_id: str,
    keyword_ids: list[str] | None = None,
    tasks: list[dict[str, Any]] | None = None,
    posted_at: str | None = None,
) -> dict[str, Any]:
    """Antwoord: `{"state": "done" | "skipped" | "failed", "stored": n, "failed": n}`; bij wachten
    een Celery-retry met de nog openstaande taken."""
    now = _now()
    retry_with: dict[str, Any] | None = None
    result: dict[str, Any] = {"state": "done", "stored": 0, "failed": 0}
    try:
        with SessionLocal() as db:
            customer = db.get(CustomerWebsite, customer_id)
            if customer is None:
                return {**result, "state": "skipped"}
            if tasks is None:
                rows = checks.due_rows(db, "dataforseo", customer_id=customer_id, keyword_ids=keyword_ids,
                                       limit=settings.rank_tracking_dataforseo_max_keywords)
                if not rows:
                    return {**result, "state": "skipped"}
                posted = checks.post_checks(db, customer, rows, now=now)
                db.commit()
                if posted:
                    retry_with = {"tasks": posted, "posted_at": now.isoformat(), "countdown": POLL_FIRST_SECONDS}
                result["failed"] = len(rows) - len(posted)
            else:
                started = _parse(posted_at) or now
                give_up = now - started >= MAX_WAIT
                poll = checks.poll_checks(db, customer, tasks, give_up=give_up, now=now)
                db.commit()
                result.update(stored=poll.stored, failed=poll.failed)
                if poll.pending:
                    retry_with = {"tasks": poll.pending, "posted_at": posted_at, "countdown": POLL_SECONDS}
    except DataForSeoServiceError as exc:
        logger.warning("Posities: DataForSEO-controle van klant %s mislukt (%s)", customer_id, exc.code)
        with SessionLocal() as db:
            ids = [t["id"] for t in tasks] if tasks else keyword_ids
            rows = checks.due_rows(db, "dataforseo", customer_id=customer_id, keyword_ids=ids,
                                   limit=settings.rank_tracking_dataforseo_max_keywords)
            for row in rows:
                row.status, row.last_error, row.updated_at = "failed", exc.message[:500], now
            db.commit()
        return {**result, "state": "failed"}
    except SoftTimeLimitExceeded:
        logger.warning("Posities: DataForSEO-controle van klant %s liep tegen de tijdslimiet", customer_id)
        return {**result, "state": "failed"}

    if retry_with is not None:
        countdown = retry_with.pop("countdown")
        raise self.retry(args=(customer_id, None), kwargs=retry_with, countdown=countdown, max_retries=None)
    return result


def schedule_dataforseo_check(customer_id: str, keyword_ids: list[str]) -> bool:
    """Plan een eerste controle in; False als de wachtrij niet bereikbaar is of DataForSEO ontbreekt."""
    if not keyword_ids or not dataforseo.is_configured():
        return False
    try:
        run_rank_tracking_dataforseo_task.apply_async((customer_id, list(keyword_ids)))
    except Exception as exc:  # noqa: BLE001 - bijv. Redis niet bereikbaar
        logger.warning("Posities: DataForSEO-controle van klant %s niet ingepland (%s)", customer_id,
                       type(exc).__name__)
        return False
    return True


@celery_app.task(name="app.worker.tasks.run_rank_tracking_dataforseo_dispatch_task", soft_time_limit=240,
                 time_limit=300)
def run_rank_tracking_dataforseo_dispatch_task() -> dict[str, Any]:
    """De wekelijkse ronde: `{"state": "disabled" | "not_configured" | "ok", "queued": [...],
    "keywords": n, "capped": bool}`."""
    result: dict[str, Any] = {"state": "ok", "queued": [], "keywords": 0, "capped": False}
    if not settings.rank_tracking_dataforseo_enabled:
        logger.info("Posities: de wekelijkse DataForSEO-ronde staat uit (RANK_TRACKING_DATAFORSEO_ENABLED=false).")
        return {**result, "state": "disabled"}
    if not dataforseo.is_configured():
        logger.info("Posities: de wekelijkse DataForSEO-ronde is overgeslagen: DataForSEO is niet gekoppeld.")
        return {**result, "state": "not_configured"}
    limit = settings.rank_tracking_dataforseo_max_keywords
    with SessionLocal() as db:
        rows = checks.due_rows(db, "dataforseo", limit=limit + 1)
    result["capped"] = len(rows) > limit
    rows = rows[:limit]
    by_customer: dict[str, list[str]] = {}
    for row in rows:
        by_customer.setdefault(row.customer_website_id, []).append(row.id)
    for customer_id, ids in by_customer.items():
        try:
            run_rank_tracking_dataforseo_task.apply_async(
                (customer_id, ids), countdown=SPREAD_SECONDS * len(result["queued"]))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Posities: klant %s niet ingepland (%s).", customer_id, type(exc).__name__)
            continue
        result["queued"].append(customer_id)
        result["keywords"] += len(ids)
    if result["capped"]:
        logger.warning("Posities: plafond van %d DataForSEO-zoekwoorden bereikt; de rest wacht op de "
                       "volgende ronde.", limit)
    logger.info("Posities: %d klant(en), %d zoekwoord(en) via DataForSEO ingepland.",
                len(result["queued"]), result["keywords"])
    return result


# --- Ahrefs -----------------------------------------------------------------------------------


def _ahrefs_for(db, customer_id: str, keyword_ids: list[str] | None, budget: int) -> checks.AhrefsOutcome:
    customer = db.get(CustomerWebsite, customer_id)
    if customer is None:
        return checks.AhrefsOutcome()
    rows = checks.due_rows(db, "ahrefs", customer_id=customer_id, keyword_ids=keyword_ids)
    outcome = checks.check_ahrefs(db, customer, rows, budget=budget)
    db.commit()
    return outcome


@celery_app.task(name="app.worker.tasks.run_rank_tracking_ahrefs_task", soft_time_limit=300, time_limit=360)
def run_rank_tracking_ahrefs_task(customer_id: str, keyword_ids: list[str] | None = None) -> dict[str, Any]:
    """Één controle via Ahrefs. Antwoord: `{"state", "units", "stored", "failed", "skipped"}`."""
    try:
        with SessionLocal() as db:
            outcome = _ahrefs_for(db, customer_id, keyword_ids, settings.rank_tracking_ahrefs_max_units)
    except AhrefsServiceError as exc:
        logger.warning("Posities: Ahrefs-controle van klant %s mislukt (%s)", customer_id, exc.code)
        return {"state": "failed", "units": 0, "stored": 0, "failed": 0, "skipped": 0}
    return {"state": "done", "units": outcome.units, "stored": outcome.stored, "failed": outcome.failed,
            "skipped": outcome.skipped}


def schedule_ahrefs_check(customer_id: str, keyword_ids: list[str]) -> bool:
    if not keyword_ids or not ahrefs.is_configured():
        return False
    try:
        run_rank_tracking_ahrefs_task.apply_async((customer_id, list(keyword_ids)))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Posities: Ahrefs-controle van klant %s niet ingepland (%s)", customer_id,
                       type(exc).__name__)
        return False
    return True


@celery_app.task(name="app.worker.tasks.run_rank_tracking_ahrefs_dispatch_task", soft_time_limit=1500,
                 time_limit=1600)
def run_rank_tracking_ahrefs_dispatch_task() -> dict[str, Any]:
    """De maandelijkse ronde: alle klanten na elkaar binnen `RANK_TRACKING_AHREFS_MAX_UNITS`."""
    result: dict[str, Any] = {"state": "ok", "customers": 0, "units": 0, "stored": 0, "skipped": 0}
    if not settings.rank_tracking_ahrefs_enabled:
        return {**result, "state": "disabled"}
    if not ahrefs.is_configured():
        return {**result, "state": "not_configured"}
    with SessionLocal() as db:
        customer_ids = sorted({row.customer_website_id for row in checks.due_rows(db, "ahrefs")})
    budget = settings.rank_tracking_ahrefs_max_units
    try:
        for customer_id in customer_ids:
            with SessionLocal() as db:
                outcome = _ahrefs_for(db, customer_id, None, budget - result["units"])
            result["customers"] += 1
            result["units"] += outcome.units
            result["stored"] += outcome.stored
            result["skipped"] += outcome.skipped
    except AhrefsServiceError as exc:
        logger.warning("Posities: de Ahrefs-ronde is gestopt (%s)", exc.code)
        result["state"] = "failed"
    except SoftTimeLimitExceeded:
        result["state"] = "timeout"
    if result["skipped"]:
        logger.warning("Posities: unit-plafond bereikt; %d zoekwoord(en) niet via Ahrefs gecontroleerd.",
                       result["skipped"])
    return result


__all__ = [
    "run_keyword_suggestions_task",
    "run_rank_tracking_ahrefs_dispatch_task",
    "run_rank_tracking_ahrefs_task",
    "run_rank_tracking_dataforseo_dispatch_task",
    "run_rank_tracking_dataforseo_task",
    "schedule_ahrefs_check",
    "schedule_dataforseo_check",
]
