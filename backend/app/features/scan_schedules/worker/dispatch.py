"""Celery-taak van Automatische scans: de planner (Celery beat, elk kwartier, wachtrij `default`).

Start de geplande scans die aan de beurt zijn en kijkt daarna de runs na die hij eerder startte
(zie `services/dispatcher.py`). Met SCAN_SCHEDULES_ENABLED=false doet de taak niets; de knoppen
op de schermen werken dan gewoon. Geen klantgegevens in logregels (alleen id's en aantallen).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from celery.utils.log import get_task_logger

from app.core.config import settings
from app.db.session import SessionLocal
from app.features.scan_schedules.services.dispatcher import DispatchResult, check_queued, dispatch_due
from app.worker.celery_app import celery_app

logger = get_task_logger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


@celery_app.task(
    name="app.worker.tasks.run_scan_schedules_dispatch_task",
    soft_time_limit=240,
    time_limit=300,
)
def run_scan_schedules_dispatch_task() -> dict[str, Any]:
    """Antwoord: `{"state": "disabled" | "ok" | "timeout", "queued": [...], "retrying": [...],
    "skipped": [...], "failed": [...], "completed": [...]}` (id's van planningen)."""
    result = DispatchResult()
    if not settings.scan_schedules_enabled:
        logger.info("Automatische scans: de planner staat uit (SCAN_SCHEDULES_ENABLED=false).")
        return {"state": "disabled", **result.as_dict()}
    now = _now()
    state = "ok"
    try:
        dispatch_due(SessionLocal, now, result=result)
        check_queued(SessionLocal, now, result=result)
    except SoftTimeLimitExceeded:
        logger.warning("Automatische scans: tijdslimiet van de planner bereikt.")
        state = "timeout"
    logger.info(
        "Automatische scans: %d gestart, %d opnieuw proberen, %d overgeslagen, %d mislukt, %d voltooid.",
        len(result.queued), len(result.retrying), len(result.skipped), len(result.failed), len(result.completed),
    )
    return {"state": state, **result.as_dict()}


__all__ = ["run_scan_schedules_dispatch_task"]
