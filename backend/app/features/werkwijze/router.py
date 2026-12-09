"""Werkwijze: de 6 fases per klant met de stand van elke stap en de volgende stap.

Klanten zijn team-globaal: geen eigenaarscontrole.

- `GET /api/werkwijze/customers/{cid}`: altijd 200 (404 alleen bij een onbekende klant). Alleen
  lezen: schrijft niets, herstelt geen vastgelopen runs en plant geen taak in (zie
  `services/phases.py`).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.dependencies import require_user_id
from app.db.models import CustomerWebsite
from app.db.session import get_db
from app.features.werkwijze.schemas import WorkflowOverview
from app.features.werkwijze.services.phases import phases_of

router = APIRouter(prefix="/api/werkwijze", tags=["werkwijze"])

MESSAGES: dict[str, str] = {
    "customer": "Klant niet gevonden.",
}


@router.get("/customers/{customer_id}", response_model=WorkflowOverview)
def get_workflow(
    customer_id: str,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """De fases van Werkwijze met de stand per stap en de volgende stap."""
    customer = db.get(CustomerWebsite, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail=MESSAGES["customer"])
    return phases_of(db, customer)
