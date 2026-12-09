"""Zoekwoorden: de pagina met stappen per klant.

Zelfde prefix `/api/keywords` als de andere keyword-routers, zodat de bestaande frontend-proxy
werkt. Klanten zijn team-globaal: geen eigenaarscontrole.

- `GET /customers/{cid}/steps`: altijd 200 (404 alleen bij een onbekende klant). Alleen lezen:
  schrijft niets, herstelt geen vastgelopen runs en plant geen taak in (zie `services/steps.py`).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.dependencies import require_user_id
from app.db.models import CustomerWebsite
from app.db.session import get_db
from app.features.keywords.services.steps import steps_of
from app.features.keywords.steps_schemas import StepsOverview

router = APIRouter(prefix="/api/keywords", tags=["keywords-steps"])

MESSAGES: dict[str, str] = {
    "customer": "Klant niet gevonden.",
}


@router.get("/customers/{customer_id}/steps", response_model=StepsOverview)
def get_steps(
    customer_id: str,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """De stappen van Zoekwoorden met hun stand en de volgende stap."""
    customer = db.get(CustomerWebsite, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail=MESSAGES["customer"])
    return steps_of(db, customer)
