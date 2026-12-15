"""Celery-taak: wekelijkse meting van de AI-zichtbaarheid van alle gevolgde klanten.

Celery beat start op `ai_visibility_weekly_weekday` om `ai_visibility_weekly_hour`
(Europe/Amsterdam) `run_ai_visibility_weekly_task`. Die haalt één keer het overzicht uit
ProRankTracker op (`visibility_report()`, alleen GET) en zet per klant waarvan de site daarin
staat (`prt_enrich.resolve_url`) en waarvoor de schakelaar per klant aan staat
(`customer_websites.ai_visibility_weekly_enabled`) een gewone vernieuwing klaar: rij aanmaken
of op `pending` zetten (`services/runs.start_run`, dezelfde atomaire stap als de knop
Vernieuwen) en
`run_ai_visibility_task.delay`. Klanten met een lopende run worden overgeslagen. Een rij die
deze taak aanmaakt krijgt `created_by` = `runs.SYSTEM_USER`.

Elke klant is een eigen taak: een fout bij de ene raakt de andere niet. Geen sleutels of
klantgegevens in logregels (alleen id's en aantallen).
"""
from __future__ import annotations

from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from celery.utils.log import get_task_logger

from app.core.config import settings
from app.db.models import CustomerWebsite
from app.db.session import SessionLocal
from app.features.ai_visibility.services import runs
from app.features.ai_visibility.worker.refresh import run_ai_visibility_task
from app.features.launch_checklist.services import prt_enrich
from app.services.proranktracker import client as prt
from app.services.proranktracker.client import ProRankTrackerServiceError
from app.worker.celery_app import celery_app

logger = get_task_logger(__name__)


def _result(state: str, **fields: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"state": state, "queued": [], "skipped_active": [], "not_queued": []}
    out.update(fields)
    return out


def _tracked_urls() -> list[dict[str, Any]]:
    """De getrackte URL's uit het AI-zichtbaarheidsoverzicht van ProRankTracker."""
    overview = prt.visibility_report()
    return [u for u in (overview.get("urls") or []) if isinstance(u, dict)]


def _tracked_customers(urls: list[dict[str, Any]]) -> list[str]:
    """Id's van de klanten (op naam) waarvan de site in de AI-tracking staat. Klanten waarvoor
    de wekelijkse meting uit staat (`ai_visibility_weekly_enabled`) vallen af."""
    with SessionLocal() as db:
        customers = (
            db.query(CustomerWebsite.id, CustomerWebsite.base_url)
            .filter(CustomerWebsite.ai_visibility_weekly_enabled.is_(True))
            .order_by(CustomerWebsite.name.asc())
            .all()
        )
    return [cid for cid, base_url in customers if prt_enrich.resolve_url(str(base_url or ""), urls) is not None]


@celery_app.task(
    name="app.worker.tasks.run_ai_visibility_weekly_task",
    soft_time_limit=240,
    time_limit=300,
)
def run_ai_visibility_weekly_task() -> dict[str, Any]:
    """Zet voor elke gevolgde klant een vernieuwing van de AI-zichtbaarheid klaar.

    Antwoord: `{"state": "disabled" | "not_configured" | "prt_error" | "timeout" | "ok",
    "queued": [...], "skipped_active": [...], "not_queued": [...]}` (klant-ids).
    """
    if not settings.ai_visibility_weekly_enabled:
        logger.info("Wekelijkse AI-zichtbaarheid staat uit (AI_VISIBILITY_WEEKLY_ENABLED=false).")
        return _result("disabled")
    if not prt.is_configured():
        logger.info("Wekelijkse AI-zichtbaarheid overgeslagen: ProRankTracker is niet gekoppeld.")
        return _result("not_configured")
    try:
        urls = _tracked_urls()
    except ProRankTrackerServiceError as exc:
        logger.warning("Wekelijkse AI-zichtbaarheid: overzicht van ProRankTracker niet opgehaald (%s).", exc.code)
        return _result("prt_error")
    except (AttributeError, TypeError, ValueError) as exc:  # onverwachte vorm van het antwoord
        logger.warning("Wekelijkse AI-zichtbaarheid: onverwacht antwoord van ProRankTracker (%s).",
                       type(exc).__name__)
        return _result("prt_error")

    result = _result("ok")
    try:
        for customer_id in _tracked_customers(urls):
            with SessionLocal() as db:
                if not runs.start_run(db, customer_id, runs.SYSTEM_USER):
                    result["skipped_active"].append(customer_id)
                    continue
                try:
                    run_ai_visibility_task.delay(customer_id)
                except Exception as exc:  # noqa: BLE001 - bijv. Redis niet bereikbaar
                    logger.warning("Wekelijkse AI-zichtbaarheid: klant %s niet ingepland (%s).",
                                   customer_id, type(exc).__name__)
                    runs.mark_not_queued(db, customer_id)
                    result["not_queued"].append(customer_id)
                    continue
            result["queued"].append(customer_id)
    except SoftTimeLimitExceeded:
        logger.warning("Wekelijkse AI-zichtbaarheid: tijdslimiet bereikt na %d klant(en).", len(result["queued"]))
        result["state"] = "timeout"

    logger.info(
        "Wekelijkse AI-zichtbaarheid: %d klant(en) ingepland, %d overgeslagen (run actief), %d niet ingepland.",
        len(result["queued"]), len(result["skipped_active"]), len(result["not_queued"]),
    )
    return result


__all__ = ["run_ai_visibility_weekly_task"]
