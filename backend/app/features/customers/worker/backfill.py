"""Celery-taak: posities van één klant terugvullen uit de geschiedenis van ProRankTracker.

`backfill_positions_task(customer_id, days=365)` roept `backfill_customer` aan (alleen GET's,
kost geen quota) en commit. `schedule_backfill` plant hem in, met een Redis-markering per klant
(`SET NX`, BACKFILL_LOCK_TTL_SECONDS) zodat een tweede start in die tijd niets doet. De markering
wordt niet vrijgegeven: daarna voorkomt `has_backfill` (er zijn backfill-rijen) een nieuwe
automatische start. Geen klantgegevens in logregels (alleen id's en aantallen).
"""
from __future__ import annotations

from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from celery.utils.log import get_task_logger

from app.db.session import SessionLocal
from app.features.customers.services.position_history import BACKFILL_DAYS, backfill_customer, has_backfill
from app.worker.celery_app import celery_app

logger = get_task_logger(__name__)

LOCK_KEY = "positions:backfill:{customer_id}"
# Ruim boven de tijdslimiet van de taak; een klant zonder geschiedenis wordt hooguit twee keer per
# dag opnieuw geprobeerd.
BACKFILL_LOCK_TTL_SECONDS = 12 * 3600


@celery_app.task(name="customers.backfill_positions", soft_time_limit=600, time_limit=660)
def backfill_positions_task(customer_id: str, days: int = BACKFILL_DAYS) -> dict[str, Any]:
    """Antwoord: het resultaat van `backfill_customer` (`state`, `days`, `rows`, …)."""
    try:
        with SessionLocal() as db:
            result = backfill_customer(db, customer_id, days=days)
            db.commit()
    except SoftTimeLimitExceeded:
        logger.warning("Posities: terugvullen van klant %s liep tegen de tijdslimiet.", customer_id)
        return {"state": "timeout"}
    except Exception:
        logger.exception("Posities: terugvullen van klant %s mislukt.", customer_id)
        return {"state": "failed"}
    logger.info("Posities: klant %s teruggevuld: state %s, %s dag(en), %s rij(en).", customer_id,
                result.get("state"), result.get("days"), result.get("rows"))
    return {key: result.get(key) for key in ("state", "urls", "requests", "days", "rows", "first_date")}


def _claim(customer_id: str) -> bool:
    from app.core.redis_client import get_redis

    return bool(get_redis().set(LOCK_KEY.format(customer_id=customer_id), "1", nx=True,
                                ex=BACKFILL_LOCK_TTL_SECONDS))


def schedule_backfill(customer_id: str, *, days: int = BACKFILL_DAYS) -> bool:
    """Plan het terugvullen in; False als het al gestart is (markering) of de wachtrij niet
    bereikbaar is. Gooit nooit."""
    try:
        if not _claim(customer_id):
            return False
        backfill_positions_task.apply_async((customer_id, days))
    except Exception as exc:  # noqa: BLE001 - bijv. Redis niet bereikbaar
        logger.warning("Posities: terugvullen van klant %s niet ingepland (%s).", customer_id, type(exc).__name__)
        return False
    return True


def schedule_missing_backfills(db, customer_ids: list[str]) -> list[str]:
    """Start het terugvullen voor de klanten zonder backfill-rijen; geeft de gestarte id's."""
    started = []
    for customer_id in customer_ids:
        if not has_backfill(db, customer_id) and schedule_backfill(customer_id):
            started.append(customer_id)
    return started


__all__ = ["backfill_positions_task", "schedule_backfill", "schedule_missing_backfills"]
