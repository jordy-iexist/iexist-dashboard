"""Scherm Posities: positiegeschiedenis per zoekwoord van één klant.

`GET /api/customers/{id}/positions?days=30|90|365` leest alleen de opgeslagen rijen
(`CustomerKeywordPosition`, gevuld door de dagelijkse ronde van 07:00). `POST …/positions/refresh`
haalt eerst de posities van die ene klant opnieuw op uit ProRankTracker (alleen GET) en geeft
daarna hetzelfde antwoord met `days = 30`. `POST …/positions/backfill` start het terugvullen uit
de PRT-geschiedenis (Celery-taak; gebeurt ook automatisch één keer na de eerste ophaalronde). De
regels staan in `services/position_history.py`.

`GET …/positions/search-console` geeft per gevolgd zoekwoord de gemiddelde positie uit Search
Console (laatste 28 dagen) als schatting voor zoekwoorden zonder gemeten positie ("30+": sinds
2026-12-16 zien de trackers niet verder dan plek 30). Alleen lezen, start niets; regels in
`services/position_gsc.py`.
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.dependencies import require_user_id
from app.db.models import CustomerWebsite
from app.db.session import get_db
from app.features.agency_overview.services.rank_snapshots import refresh_customer
from app.features.customers.positions_schemas import (
    BackfillResponse,
    PositionsResponse,
    PositionsSearchConsoleResponse,
)
from app.features.customers.services.position_gsc import positions_search_console
from app.features.customers.services.position_history import PERIODS, positions_payload

router = APIRouter(tags=["customers"])


def _customer_or_404(db: Session, customer_id: str) -> CustomerWebsite:
    website = db.query(CustomerWebsite).filter(CustomerWebsite.id == customer_id).first()
    if not website:
        raise HTTPException(status_code=404, detail="Klant niet gevonden.")
    return website


@router.get("/api/customers/{customer_id}/positions", response_model=PositionsResponse)
def get_positions(
    customer_id: str,
    days: int = Query(30),
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Opgeslagen posities van de klant over 30, 90 of 365 dagen; haalt niets op."""
    _customer_or_404(db, customer_id)
    if days not in PERIODS:
        raise HTTPException(status_code=422, detail="Kies een periode van 30, 90 of 365 dagen.")
    return PositionsResponse(**positions_payload(db, customer_id, days=days))


@router.get(
    "/api/customers/{customer_id}/positions/search-console", response_model=PositionsSearchConsoleResponse
)
def get_positions_search_console(
    customer_id: str,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Gemiddelde positie uit Search Console (28 dagen) per gevolgd zoekwoord. Alleen lezen.
    Zonder koppeling of property, of bij een fout van Google: HTTP 200 met een `state`."""
    website = _customer_or_404(db, customer_id)
    return PositionsSearchConsoleResponse(**positions_search_console(db, website))


@router.post("/api/customers/{customer_id}/positions/refresh", response_model=PositionsResponse)
def refresh_positions(
    customer_id: str,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Haalt de posities van deze klant nu op uit ProRankTracker en slaat ze op (ook de
    momentopname van het bureau-overzicht). Synchrone functie: draait in de threadpool.
    Fouten van ProRankTracker geven HTTP 200: zonder opgeslagen rijen met de state uit de
    momentopname, met rijen als `state = "ok"` met de foutmelding in `message`."""
    _customer_or_404(db, customer_id)
    result = refresh_customer(db, customer_id)
    payload = positions_payload(db, customer_id, days=30)
    if payload["state"] == "ok" and result["state"] == "error":
        # Er is geschiedenis, maar deze ophaalpoging mislukte: laat dat wel zien.
        payload["message"] = result["message"]
    return PositionsResponse(**payload)


@router.post("/api/customers/{customer_id}/positions/backfill", response_model=BackfillResponse)
def backfill_positions(
    customer_id: str,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Start het terugvullen van een jaar posities uit ProRankTracker (alleen GET's, kost geen
    quota). `started` is false als het al loopt of kortgeleden gestart is, of als de wachtrij niet
    bereikbaar is."""
    from app.features.customers.worker.backfill import schedule_backfill

    _customer_or_404(db, customer_id)
    started = schedule_backfill(customer_id)
    return BackfillResponse(
        started=started,
        message=None if started else "Het terugvullen loopt al of is kortgeleden gestart.",
    )
