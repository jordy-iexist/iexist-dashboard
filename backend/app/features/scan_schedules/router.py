"""Automatische scans per klant: `/api/scan-schedules`.

- `GET /customers/{cid}`: hoofdschakelaar, alle 8 planbare scans (altijd in dezelfde volgorde;
  zonder rij uit met de standaardwaarden) en de drie vaste rondes (stand per klant).
- `PUT /customers/{cid}` `{enabled}`: hoofdschakelaar. Bij aanzetten rekenen de ingeschakelde
  scans hun volgende moment opnieuw vanaf nu.
- `PUT /customers/{cid}/{scan_type}` `{enabled, cadence, weekday, day_of_month, time_of_day}`:
  één scan. 400 bij een ongeldige combinatie of bij aanzetten terwijl de scan niet kan.
- `PUT /customers/{cid}/fixed/{key}` `{value}`: één vaste ronde. `sitemap_monitor` en
  `ai_visibility`: "on" | "off"; `competitor_monitor`: "weekly" | "monthly" | "off". 400 bij een
  ongeldige waarde of bij aanzetten terwijl de ronde niet beschikbaar is; uitzetten mag altijd.
  Staat los van de hoofdschakelaar.
Alle endpoints geven `ScheduleOverview` terug; 404 bij een onbekende klant, soort scan of ronde.
Klanten zijn team-globaal: geen eigenaarscontrole.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.dependencies import require_user_id
from app.db.models import CustomerWebsite
from app.db.session import get_db
from app.features.scan_schedules.mappers import to_overview
from app.features.scan_schedules.schemas import FixedUpdate, MasterSwitchUpdate, ScheduleOverview, ScheduleUpdate
from app.features.scan_schedules.services.fixed import FIXED_REGISTRY, set_fixed
from app.features.scan_schedules.services.registry import REGISTRY
from app.features.scan_schedules.services.schedules import ScheduleError, set_master_switch, update_schedule

router = APIRouter(prefix="/api/scan-schedules", tags=["scan-schedules"])

MESSAGES: dict[str, str] = {
    "customer": "Klant niet gevonden.",
    "scan_type": "Onbekende soort scan.",
    "fixed": "Onbekende vaste ronde.",
}


def _require_customer(db: Session, customer_id: str) -> CustomerWebsite:
    customer = db.get(CustomerWebsite, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail=MESSAGES["customer"])
    return customer


@router.get("/customers/{customer_id}", response_model=ScheduleOverview)
def get_schedules(
    customer_id: str,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    return to_overview(db, _require_customer(db, customer_id))


@router.put("/customers/{customer_id}", response_model=ScheduleOverview)
def set_master(
    customer_id: str,
    body: MasterSwitchUpdate,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    customer = _require_customer(db, customer_id)
    set_master_switch(db, customer, body.enabled)
    db.refresh(customer)
    return to_overview(db, customer)


@router.put("/customers/{customer_id}/fixed/{key}", response_model=ScheduleOverview)
def put_fixed(
    customer_id: str,
    key: str,
    body: FixedUpdate,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    customer = _require_customer(db, customer_id)
    spec = FIXED_REGISTRY.get(key)
    if spec is None:
        raise HTTPException(status_code=404, detail=MESSAGES["fixed"])
    try:
        set_fixed(db, customer, spec, body.value, user_id)
    except ScheduleError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=exc.message) from exc
    db.refresh(customer)
    return to_overview(db, customer)


@router.put("/customers/{customer_id}/{scan_type}", response_model=ScheduleOverview)
def put_schedule(
    customer_id: str,
    scan_type: str,
    body: ScheduleUpdate,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    customer = _require_customer(db, customer_id)
    spec = REGISTRY.get(scan_type)
    if spec is None:
        raise HTTPException(status_code=404, detail=MESSAGES["scan_type"])
    try:
        update_schedule(
            db, customer, spec, enabled=body.enabled, cadence=body.cadence, weekday=body.weekday,
            day_of_month=body.day_of_month, time_of_day=body.time_of_day, user_id=user_id,
        )
    except ScheduleError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=exc.message) from exc
    return to_overview(db, customer)
