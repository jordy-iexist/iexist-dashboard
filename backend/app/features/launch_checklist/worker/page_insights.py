"""Celery-taken van fase 3 › pagina (wachtrij `default`).

- `run_page_insights_task(insight_id)`: de vergelijking met de top 10 (`services/page_insights`).
  Zolang DataForSEO de uitslag nog niet klaar heeft, komt de taak terug via een Celery-retry met
  countdown (hooguit ±1 uur na het posten), zoals de Monitoring.
- `run_page_rewrite_task(insight_id, run_id)`: secties herschrijven of een nieuwe sectie
  schrijven (`services/page_rewrite`), één Claude-aanroep per sectie, achter elkaar.

Een fout zet de stand op `failed` met een Nederlandse melding. Geen sleutels of klantgegevens in
logregels (alleen id's).
"""
from __future__ import annotations

from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from celery.utils.log import get_task_logger

from app.db.models import LaunchPageInsight
from app.db.session import SessionLocal
from app.features.competitor_monitor.services.snapshot import fetch_snapshot
from app.features.launch_checklist.services import page_insights, page_rewrite
from app.services.dataforseo import DataForSeoServiceError
from app.worker.celery_app import celery_app

logger = get_task_logger(__name__)

INSIGHTS_TASK = "app.worker.tasks.run_page_insights_task"
REWRITE_TASK = "app.worker.tasks.run_page_rewrite_task"
# Per uitvoering (ook per retry): tien pagina's lezen en één Claude-aanroep.
INSIGHTS_SOFT_LIMIT = 900
INSIGHTS_LIMIT = 960
# Tot ±15 secties met elk één Claude-aanroep.
REWRITE_SOFT_LIMIT = 1800
REWRITE_LIMIT = 1900


def _fail_insight(insight_id: str, message: str) -> None:
    with SessionLocal() as db:
        row = db.get(LaunchPageInsight, insight_id)
        if row is not None and page_insights.is_active(row):
            page_insights.fail(db, row, message)


@celery_app.task(
    bind=True,
    name=INSIGHTS_TASK,
    soft_time_limit=INSIGHTS_SOFT_LIMIT,
    time_limit=INSIGHTS_LIMIT,
    max_retries=None,
)
def run_page_insights_task(self, insight_id: str) -> dict[str, Any]:
    """Antwoord: `{"state": "done" | "failed" | "skipped"}`; bij wachten een Celery-retry."""
    step = None
    try:
        with SessionLocal() as db:
            row = db.get(LaunchPageInsight, insight_id)
            if row is None or not page_insights.is_active(row):
                return {"state": "skipped"}
            try:
                step = page_insights.advance(db, row, homepage_fetch=fetch_snapshot)
            except page_insights.InsightError as exc:
                db.rollback()
                page_insights.fail(db, db.get(LaunchPageInsight, insight_id), exc.message)
                return {"state": "failed"}
            except DataForSeoServiceError as exc:
                db.rollback()
                logger.warning("Pagina-vergelijking %s mislukt bij DataForSEO (%s)", insight_id, exc.code)
                page_insights.fail(db, db.get(LaunchPageInsight, insight_id), exc.message)
                return {"state": "failed"}
    except SoftTimeLimitExceeded:
        logger.warning("Pagina-vergelijking %s liep tegen de tijdslimiet", insight_id)
        _fail_insight(insight_id, page_insights.MESSAGES["timeout"])
        return {"state": "failed"}
    except Exception:
        logger.exception("Pagina-vergelijking %s mislukt door een onverwachte fout", insight_id)
        _fail_insight(insight_id, page_insights.MESSAGES["unexpected"])
        return {"state": "failed"}

    if step is not None and step.state == "wait":
        raise self.retry(countdown=step.countdown, max_retries=None)
    return {"state": "done"}


def _fail_rewrite(insight_id: str, run_id: str, message: str) -> None:
    with SessionLocal() as db:
        row = db.get(LaunchPageInsight, insight_id)
        state = page_rewrite.state_of(row)
        if row is not None and state.get("run_id") == run_id and state.get("status") in page_rewrite.ACTIVE:
            page_rewrite._save(db, row, status="failed", error=message, current_key=None)


@celery_app.task(
    name=REWRITE_TASK,
    soft_time_limit=REWRITE_SOFT_LIMIT,
    time_limit=REWRITE_LIMIT,
)
def run_page_rewrite_task(insight_id: str, run_id: str) -> dict[str, Any]:
    """Antwoord: `{"state": "done" | "failed" | "skipped"}`."""
    try:
        with SessionLocal() as db:
            return page_rewrite.run(db, insight_id, run_id)
    except SoftTimeLimitExceeded:
        logger.warning("Herschrijven %s liep tegen de tijdslimiet", insight_id)
        _fail_rewrite(insight_id, run_id, page_rewrite.MESSAGES["timeout"])
        return {"state": "failed"}
    except Exception:
        logger.exception("Herschrijven %s mislukt door een onverwachte fout", insight_id)
        _fail_rewrite(insight_id, run_id, "Het herschrijven is mislukt door een onverwachte fout.")
        return {"state": "failed"}


__all__ = ["run_page_insights_task", "run_page_rewrite_task"]
