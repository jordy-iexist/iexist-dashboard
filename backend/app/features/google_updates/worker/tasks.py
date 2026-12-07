"""Celery-taak: de dagelijkse ronde van Google-updates.

Celery beat start `refresh_google_updates_task` elke dag om 06:30 (Europe/Amsterdam). In deze
volgorde, elk met een eigen sessie en foutafhandeling zodat een mislukte stap de volgende niet
tegenhoudt:

1. de feed van Google ophalen (`sync_feed`);
2. hooguit `SUMMARY_LIMIT` nieuwe of gewijzigde updates samenvatten (`summarize_pending`);
3. de klikken meten van de updates die aan de beurt zijn (`measure_due`).

Met GOOGLE_UPDATES_ENABLED=false slaat de taak over; de knoppen op het scherm werken dan nog wel.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable

from celery.exceptions import SoftTimeLimitExceeded
from celery.utils.log import get_task_logger

from app.core.config import settings
from app.db.session import SessionLocal
from app.features.google_updates.services.feed import sync_feed
from app.features.google_updates.services.impact import measure_due
from app.features.google_updates.services.summary import summarize_pending
from app.features.monthly_report.services.periods import today_local
from app.services.google_search_status import GoogleSearchStatusError
from app.worker.celery_app import celery_app

logger = get_task_logger(__name__)

# Samenvattingen per ronde (elk één Claude-aanroep van hooguit enkele minuten).
SUMMARY_LIMIT = 5
# Ruim genoeg voor 5 samenvattingen en het meten van een paar updates (±30 s per update bij ±60 klanten).
SOFT_TIME_LIMIT = 1800
TIME_LIMIT = 1900


def _feed(now: datetime) -> dict[str, Any]:
    with SessionLocal() as db:
        try:
            return sync_feed(db, now=now)
        except GoogleSearchStatusError as exc:
            logger.warning("Google-updates: feed niet opgehaald (%s): %s", exc.code, exc.message)
            return {"state": "failed", "code": exc.code, "message": exc.message}


def _summaries(now: datetime) -> dict[str, Any]:
    with SessionLocal() as db:
        return summarize_pending(db, now=now, limit=SUMMARY_LIMIT)


def _impact(now: datetime) -> dict[str, Any]:
    with SessionLocal() as db:
        return {"state": "ok", **measure_due(db, today=today_local(now), now=now)}


def _step(name: str, run: Callable[[datetime], dict[str, Any]], now: datetime) -> dict[str, Any]:
    """Eén stap; een onverwachte fout wordt gelogd en `{"state": "failed"}`.
    `SoftTimeLimitExceeded` gaat door naar de taak."""
    try:
        return run(now)
    except SoftTimeLimitExceeded:
        raise
    except Exception:
        logger.exception("Google-updates: stap '%s' mislukt.", name)
        return {"state": "failed"}


@celery_app.task(
    name="google_updates.refresh",
    soft_time_limit=SOFT_TIME_LIMIT,
    time_limit=TIME_LIMIT,
)
def refresh_google_updates_task() -> dict[str, Any]:
    """Antwoord: `{"state": "disabled"}`, of `{"state": "ok" | "timeout", "feed", "summaries",
    "impact"}` met per stap het resultaat (None = niet aan toegekomen door de tijdslimiet)."""
    if not settings.google_updates_enabled:
        logger.info("Google-updates: de dagelijkse ronde staat uit (GOOGLE_UPDATES_ENABLED=false).")
        return {"state": "disabled"}
    now = datetime.now(timezone.utc)
    result: dict[str, Any] = {"state": "ok", "feed": None, "summaries": None, "impact": None}
    try:
        result["feed"] = _step("feed", _feed, now)
        result["summaries"] = _step("samenvatten", _summaries, now)
        result["impact"] = _step("meten", _impact, now)
    except SoftTimeLimitExceeded:
        logger.warning("Google-updates: de dagelijkse ronde liep tegen de tijdslimiet.")
        result["state"] = "timeout"
        return result
    logger.info("Google-updates: dagelijkse ronde klaar %s.", result)
    return result


__all__ = ["refresh_google_updates_task"]
