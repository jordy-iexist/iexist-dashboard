"""Monitoring (concurrentmonitoring) per klant.

Klanten zijn team-globaal: geen eigenaarscontrole. Alle routes zijn gewone `def`'s.

- `GET  /customers/{cid}` → `MonitorOverview`: kop, laatste run, aantallen en de wijzigingen van
  de laatste 7 dagen (wekelijks/uit) of 31 dagen (maandelijks), zonder genegeerde.
- `GET  /customers/{cid}/keywords` → `KeywordsOut`: de gevolgde lijst en het zoekwoordonderzoek.
- `PUT  /customers/{cid}/settings` (body `SettingsUpdate`) → `KeywordsOut`. `keywords` is de
  volledige nieuwe lijst (schoongemaakt; 422 boven het maximum). Van "off" naar een frequentie
  met een lege lijst (en zonder `keywords`): de lijst krijgt het voorstel uit het onderzoek.
- `POST /customers/{cid}/run` ("Nu controleren") → `MonitorOverview`. 409 als er al een run loopt;
  422 zonder DataForSEO, met de frequentie op Uit of zonder zoekwoorden.
- `POST /customers/{cid}/changes/{id}/prioritize` → `ChangeOut` (kaart op de werkvoorraad).
- `POST /customers/{cid}/changes/{id}/ignore` → `ChangeOut`.

404 bij een onbekende klant of een wijziging van een andere klant.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.dependencies import require_user_id
from app.db.models import (
    CompetitorMonitorChange,
    CompetitorMonitorSettings,
    CustomerKeywordResearch,
    CustomerWebsite,
    WorkItem,
)
from app.db.session import get_db
from app.features.competitor_monitor.mappers import to_change_out
from app.features.competitor_monitor.schemas import (
    ChangeOut,
    KeywordsOut,
    MonitorOverview,
    SettingsUpdate,
)
from app.features.competitor_monitor.services import prioritize as prioritize_service
from app.features.competitor_monitor.services import runs
from app.features.competitor_monitor.services.overview import build_keywords, build_overview, frequency_of
from app.features.competitor_monitor.services.selection import (
    TooManyKeywordsError,
    clean_keywords,
    stored_keywords,
    suggest_from_research,
)
from app.features.competitor_monitor.worker.run import run_competitor_monitor_task
from app.features.keywords.mappers import customer_domain
from app.features.work_queue.services.actions import ActionError
from app.features.work_queue.services.types import ACTIVE_STATUSES
from app.services import dataforseo

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/competitor-monitor", tags=["competitor-monitor"])

MESSAGES: dict[str, str] = {
    "customer": "Klant niet gevonden.",
    "change": "Deze wijziging bestaat niet (meer).",
    "running": "Er loopt al een controle voor deze klant. Wacht tot die klaar is.",
    "not_configured": "DataForSEO is niet gekoppeld: DATAFORSEO_LOGIN of DATAFORSEO_PASSWORD ontbreekt in de "
                      "backend-configuratie.",
    "off": "Kies eerst Wekelijks of Maandelijks.",
    "no_keywords": "Kies eerst zoekwoorden om te volgen.",
    "no_website": "Deze klant heeft nog geen website-adres. Vul het adres in bij het klantprofiel.",
    "too_many": "Kies hooguit {maximum} zoekwoorden (nu {count}).",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _require_customer(db: Session, customer_id: str) -> CustomerWebsite:
    customer = db.get(CustomerWebsite, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail=MESSAGES["customer"])
    return customer


def _require_change(db: Session, customer_id: str, change_id: str) -> CompetitorMonitorChange:
    change = db.get(CompetitorMonitorChange, change_id)
    if change is None or change.customer_website_id != customer_id:
        raise HTTPException(status_code=404, detail=MESSAGES["change"])
    return change


def _overview(db: Session, customer: CustomerWebsite) -> MonitorOverview:
    db.expire_all()
    return build_overview(db, customer, now=_now())


@router.get("/customers/{customer_id}", response_model=MonitorOverview)
def get_overview(
    customer_id: str,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    return _overview(db, _require_customer(db, customer_id))


@router.get("/customers/{customer_id}/keywords", response_model=KeywordsOut)
def get_keywords(
    customer_id: str,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    return build_keywords(db, _require_customer(db, customer_id))


def _settings_row(db: Session, customer_id: str, user_id: str) -> CompetitorMonitorSettings:
    """De rij van de klant; maakt hem aan (frequentie off, lege lijst) als hij er nog niet is."""
    row = db.get(CompetitorMonitorSettings, customer_id)
    if row is not None:
        return row
    now = _now()
    db.add(CompetitorMonitorSettings(customer_website_id=customer_id, frequency="off", keywords=[],
                                     updated_by=user_id, created_at=now, updated_at=now))
    try:
        db.commit()
    except IntegrityError:  # tegelijk aangemaakt: de andere aanvraag won
        db.rollback()
    return db.get(CompetitorMonitorSettings, customer_id)


@router.put("/customers/{customer_id}/settings", response_model=KeywordsOut)
def put_settings(
    customer_id: str,
    payload: SettingsUpdate,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    customer = _require_customer(db, customer_id)
    keywords = None
    if payload.keywords is not None:
        try:
            keywords = clean_keywords(payload.keywords)
        except TooManyKeywordsError as exc:
            raise HTTPException(status_code=422, detail=MESSAGES["too_many"].format(
                maximum=exc.maximum, count=exc.count)) from None

    row = _settings_row(db, customer_id, user_id)
    previous = frequency_of(row)
    if payload.frequency is not None:
        row.frequency = payload.frequency
    if keywords is not None:
        row.keywords = [item.model_dump() for item in keywords]
    elif (payload.frequency in ("weekly", "monthly") and previous == "off"
          and not stored_keywords(row.keywords)):
        suggestion = suggest_from_research(db.get(CustomerKeywordResearch, customer_id))
        row.keywords = [item.model_dump() for item in suggestion]
    row.updated_by = user_id
    row.updated_at = _now()
    db.commit()
    db.expire_all()
    return build_keywords(db, customer)


@router.post("/customers/{customer_id}/run", response_model=MonitorOverview)
def start_run(
    customer_id: str,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """"Nu controleren": een run in de wachtrij zetten en het overzicht teruggeven."""
    customer = _require_customer(db, customer_id)
    now = _now()
    runs.recover_stale_runs(db, customer_id, now)
    if runs.active_run(db, customer_id) is not None:
        raise HTTPException(status_code=409, detail=MESSAGES["running"])
    if not dataforseo.is_configured():
        raise HTTPException(status_code=422, detail=MESSAGES["not_configured"])
    settings_row = db.get(CompetitorMonitorSettings, customer_id)
    if frequency_of(settings_row) == "off":
        raise HTTPException(status_code=422, detail=MESSAGES["off"])
    if not stored_keywords(settings_row.keywords if settings_row else None):
        raise HTTPException(status_code=422, detail=MESSAGES["no_keywords"])
    if not customer_domain(customer):
        raise HTTPException(status_code=422, detail=MESSAGES["no_website"])

    run = runs.start_run(db, customer_id, trigger="manual", user_id=user_id, now=now)
    if run is None:
        raise HTTPException(status_code=409, detail=MESSAGES["running"])
    try:
        run_competitor_monitor_task.delay(run.id)
    except Exception as exc:  # noqa: BLE001 - bijv. Redis niet bereikbaar
        logger.warning("Monitoring: run voor klant %s niet ingepland (%s).", customer_id, type(exc).__name__)
        runs.mark_not_queued(db, run)
    return _overview(db, customer)


def _open_card_exists(db: Session, card_id: str | None) -> bool:
    if not card_id:
        return False
    card = db.get(WorkItem, card_id)
    return card is not None and card.status in ACTIVE_STATUSES


@router.post("/customers/{customer_id}/changes/{change_id}/prioritize", response_model=ChangeOut)
def prioritize(
    customer_id: str,
    change_id: str,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Op de werkvoorraad zetten (bestaande kaart omhoog of een nieuwe kaart). Staat de wijziging
    al op een open kaart, dan verandert er niets."""
    _require_customer(db, customer_id)
    change = _require_change(db, customer_id, change_id)
    if change.status == "prioritized" and _open_card_exists(db, change.work_item_id):
        return to_change_out(change)
    try:
        prioritize_service.prioritize(db, change, user_id=user_id, now=_now())
        db.commit()
    except ActionError as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    db.refresh(change)
    return to_change_out(change)


@router.post("/customers/{customer_id}/changes/{change_id}/ignore", response_model=ChangeOut)
def ignore(
    customer_id: str,
    change_id: str,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    _require_customer(db, customer_id)
    change = _require_change(db, customer_id, change_id)
    change.status = "ignored"
    change.updated_by = user_id
    change.updated_at = _now()
    db.commit()
    db.refresh(change)
    return to_change_out(change)


__all__ = ["MESSAGES", "router"]
