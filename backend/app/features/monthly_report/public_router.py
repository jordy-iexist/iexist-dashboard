"""Maandrapport voor de klant, openbaar (zonder inloggen): `/api/monthly-report-share/{token}`.

De klant opent de link die de medewerker deelt. Alleen als het rapport gedeeld is
(`shared_at` gezet) en er een voltooide tekst is; anders, en bij een onbekend token, 404 met
"Niet gevonden." (de melding lekt niet of een token bestaat). Het antwoord is
`ClientMonthlyReport` (`mappers.to_client_view`): geen opmerkingen voor de specialist, property,
foutmeldingen, verbruik of andere interne gegevens.

- `GET /{token}`: de klantpagina. Zet bij de eerste opvraging `first_viewed_at` (één keer,
  atomair). Rate limit per token (`enforce_rate_limit`).
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.rate_limit import enforce_rate_limit
from app.db.models import CustomerWebsite, MonthlyReport as MonthlyReportRow
from app.db.session import get_db
from app.features.monthly_report.mappers import to_client_view
from app.features.monthly_report.router import creator_email
from app.features.monthly_report.schemas import ClientMonthlyReport

router = APIRouter(prefix="/api/monthly-report-share", tags=["monthly-report-share"])

TOKEN_MAX = 64
RATE_LIMIT = 120
RATE_WINDOW_SECONDS = 60

MESSAGES: dict[str, str] = {"not_found": "Niet gevonden."}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail=MESSAGES["not_found"])


@router.get("/{token}", response_model=ClientMonthlyReport)
def get_shared_report(token: str, request: Request, db: Session = Depends(get_db)):
    """De klantpagina; alleen als het rapport gedeeld is en een voltooide tekst heeft."""
    enforce_rate_limit(request, key=f"monthly-report-share:{token[:16]}", limit=RATE_LIMIT,
                       window_seconds=RATE_WINDOW_SECONDS)
    if not token or len(token) > TOKEN_MAX:
        raise _not_found()
    row = (
        db.query(MonthlyReportRow)
        .filter(MonthlyReportRow.share_token == token, MonthlyReportRow.shared_at.isnot(None))
        .first()
    )
    customer = db.get(CustomerWebsite, row.customer_website_id) if row is not None else None
    view = to_client_view(row, customer, creator_email=creator_email(db, row)) if customer is not None else None
    if view is None:
        raise _not_found()
    if row.first_viewed_at is None:
        db.query(MonthlyReportRow).filter(
            MonthlyReportRow.id == row.id, MonthlyReportRow.first_viewed_at.is_(None),
        ).update({"first_viewed_at": _now()}, synchronize_session=False)
        db.commit()
    return view
