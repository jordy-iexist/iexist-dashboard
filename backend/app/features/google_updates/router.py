"""Google-updates: de ranking-updates van Google en de klikken van onze klanten eromheen.

`GET /overview` en `GET /status` lezen alleen de database. `POST /refresh` haalt de feed van Google
nu op en vat daarna hooguit `REFRESH_SUMMARY_LIMIT` updates samen; `POST /{id}/measure` meet de
klikken van alle klanten rond één update (±30 seconden, synchroon). Alle routes zijn gewone
`def`'s, zodat FastAPI ze in een thread draait en de event loop vrij blijft.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.dependencies import require_user_id
from app.db.models import GoogleUpdate
from app.db.session import get_db
from app.features.google_updates.schemas import GoogleUpdatesOverview, GoogleUpdatesStatus
from app.features.google_updates.services.feed import sync_feed
from app.features.google_updates.services.impact import measure_update
from app.features.google_updates.services.overview import UnknownUpdateError, build_overview, build_status
from app.features.google_updates.services.summary import summarize_pending
from app.features.monthly_report.services.periods import today_local
from app.services.google_search_status import GoogleSearchStatusError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/google-updates", tags=["google-updates"])

NOT_FOUND = "Deze update bestaat niet (meer)."
# Na "Nu ophalen" hooguit zoveel samenvattingen in hetzelfde verzoek; de rest doet de dagelijkse taak.
REFRESH_SUMMARY_LIMIT = 2


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _overview(db: Session, update_id: str | None) -> GoogleUpdatesOverview:
    try:
        return build_overview(db, update_id=update_id, now=_now())
    except UnknownUpdateError:
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None


# Eerst de vaste paden, daarna `/{update_id}/...`.

@router.get("/overview", response_model=GoogleUpdatesOverview)
def get_overview(
    update: str | None = Query(default=None),
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    return _overview(db, (update or "").strip() or None)


@router.get("/status", response_model=GoogleUpdatesStatus)
def get_status(
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    return build_status(db, now=_now())


@router.post("/refresh", response_model=GoogleUpdatesOverview)
def refresh(
    update: str | None = Query(default=None),
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """De feed nu ophalen, nieuwe of gewijzigde updates samenvatten en het overzicht teruggeven."""
    now = _now()
    try:
        sync_feed(db, now=now)
    except GoogleSearchStatusError as exc:
        raise HTTPException(status_code=502, detail=exc.message) from None
    try:
        summarize_pending(db, now=now, limit=REFRESH_SUMMARY_LIMIT)
    except Exception:  # noqa: BLE001 - de feed is binnen; de samenvatting volgt dan in de dagelijkse taak
        logger.exception("Google-updates: samenvatten na 'Nu ophalen' mislukt")
        db.rollback()
    update_id = (update or "").strip() or None
    if update_id is not None and db.get(GoogleUpdate, update_id) is None:
        update_id = None
    return _overview(db, update_id)


@router.post("/{update_id}/measure", response_model=GoogleUpdatesOverview)
def measure(
    update_id: str,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Klikken van alle klanten rond deze update nu meten (synchroon) en het overzicht met deze update."""
    update = db.get(GoogleUpdate, update_id)
    if update is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    now = _now()
    measure_update(db, update, today=today_local(now), now=now)
    return _overview(db, update_id)
