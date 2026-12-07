"""Zoekwoorden › Zoekwoordkansen per klant.

Derde router in deze feature (zelfde prefix `/api/keywords`, zodat de bestaande
frontend-proxy werkt). Het berekenen gebeurt in de taak `worker/opportunities.py`; deze router
maakt de rij aan, zet hem op `pending` en plant de taak in. Alle endpoints geven
`KeywordOpportunitiesOverview` terug. Klanten zijn team-globaal: geen eigenaarscontrole.

- `GET   /customers/{cid}/opportunities`: altijd 200 (404 alleen bij een onbekende klant). Een
  run zonder levensteken (ouder dan `STALE_RUN_AFTER`) wordt eerst `failed`.
- `POST  /customers/{cid}/opportunities/start`: geen body. 400 als starten geblokkeerd is (of
  de klant geen website-adres heeft), 409 tijdens een run, 503 zonder wachtrij.
- `PATCH /customers/{cid}/opportunities/weights`: de score-gewichten (samen 100, anders 422).
  Werkt ook zonder resultaat en tijdens een run; de score wordt bij het lezen berekend.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.dependencies import require_user_id
from app.db.models import (
    CompetitorAnalysisKeyword,
    ContentBrief,
    CustomerKeywordGap,
    CustomerKeywordOpportunities as Row,
    CustomerWebsite,
)
from app.db.session import get_db
from app.features.competitor_analysis.services.upcoming_briefs import upcoming_brief_rows
from app.features.keywords.mappers import customer_domain
from app.features.keywords.opportunity_mappers import NO_WEBSITE_MESSAGE, blocked_of, to_overview
from app.features.keywords.opportunity_schemas import (
    ACTIVE_OPPORTUNITY_STATUSES,
    BriefRef,
    KeywordOpportunitiesOverview,
    ScoreWeights,
)
from app.features.launch_checklist.services.scan_recovery import is_older_than

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/keywords", tags=["keywords-opportunities"])

# De taak heeft een harde limiet van 10 minuten; daarna loopt er zeker niets meer.
STALE_RUN_AFTER = timedelta(minutes=15)

MESSAGES: dict[str, str] = {
    "customer": "Klant niet gevonden.",
    "running": "De zoekwoordkansen worden al berekend. Wacht tot dat klaar is.",
    "not_queued": "De zoekwoordkansen konden niet worden ingepland: de takenwachtrij is niet bereikbaar. "
                  "Probeer het later opnieuw.",
    "stale": "Het berekenen van de zoekwoordkansen is onderbroken (bijvoorbeeld door een herstart van de "
             "server). Probeer het opnieuw.",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _require_customer(db: Session, customer_id: str) -> CustomerWebsite:
    customer = db.get(CustomerWebsite, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail=MESSAGES["customer"])
    return customer


def _find(db: Session, customer_id: str) -> Row | None:
    return db.get(Row, customer_id)


def _briefs(db: Session, customer_id: str) -> dict[str, BriefRef]:
    """Per `keyword_key` voor deze klant: status `analysis` als er een lopende analyse met
    `auto_brief` is waar nog een brief uit komt (nieuwste analyse; gaat vóór een oudere brief),
    anders de nieuwste content brief. Vastgelopen analyses worden eerst `failed`."""
    briefs: dict[str, BriefRef] = {}
    for upcoming in upcoming_brief_rows(db, customer_id):
        if upcoming.keyword_key and upcoming.keyword_key not in briefs:
            briefs[upcoming.keyword_key] = BriefRef(status="analysis", analysis_id=upcoming.analysis_id,
                                                    keyword_id=upcoming.keyword_id)
    rows = (
        db.query(ContentBrief.status, ContentBrief.analysis_id, ContentBrief.keyword_id,
                 CompetitorAnalysisKeyword.keyword_key)
        .join(CompetitorAnalysisKeyword, CompetitorAnalysisKeyword.id == ContentBrief.keyword_id)
        .filter(ContentBrief.customer_website_id == customer_id)
        .order_by(ContentBrief.updated_at.desc(), ContentBrief.id.desc())
        .all()
    )
    for status, analysis_id, keyword_id, key in rows:
        if key and key not in briefs:
            briefs[key] = BriefRef(status=str(status or ""), analysis_id=analysis_id, keyword_id=keyword_id)
    return briefs


def _response(db: Session, customer: CustomerWebsite) -> KeywordOpportunitiesOverview:
    db.expire_all()
    return to_overview(_find(db, customer.id), customer, gap=db.get(CustomerKeywordGap, customer.id),
                       briefs=_briefs(db, customer.id))


def recover_stale_run(db: Session, row: Row | None, now: datetime | None = None) -> bool:
    """Zet een actieve run zonder levensteken (ouder dan `STALE_RUN_AFTER`) op `failed`."""
    if row is None or row.status not in ACTIVE_OPPORTUNITY_STATUSES:
        return False
    if not is_older_than(row.updated_at, STALE_RUN_AFTER, now=now):
        return False
    count = db.query(Row).filter(
        Row.customer_website_id == row.customer_website_id, Row.status.in_(ACTIVE_OPPORTUNITY_STATUSES),
    ).update({"status": "failed", "error_message": MESSAGES["stale"], "updated_at": now or _now()},
             synchronize_session=False)
    db.commit()
    db.refresh(row)
    return count == 1


def _to_pending(db: Session, customer_id: str) -> bool:
    """Atomair naar `pending` vanaf een niet-actieve status."""
    count = db.query(Row).filter(
        Row.customer_website_id == customer_id, Row.status.notin_(ACTIVE_OPPORTUNITY_STATUSES),
    ).update({"status": "pending", "error_message": None, "updated_at": _now()}, synchronize_session=False)
    db.commit()
    return count == 1


def _enqueue(db: Session, customer_id: str) -> None:
    """Plan de taak in; lukt dat niet, dan `failed` met een melding en 503."""
    from app.worker.tasks import run_keyword_opportunities_task  # voorkom circulaire import

    try:
        run_keyword_opportunities_task.delay(customer_id)
    except Exception as exc:  # noqa: BLE001 - bijv. Redis niet bereikbaar
        logger.exception("Zoekwoordkansen van klant %s niet ingepland", customer_id)
        db.query(Row).filter(Row.customer_website_id == customer_id).update(
            {"status": "failed", "error_message": MESSAGES["not_queued"], "updated_at": _now()},
            synchronize_session=False,
        )
        db.commit()
        raise HTTPException(status_code=503, detail=MESSAGES["not_queued"]) from exc


def _create(db: Session, customer_id: str, user_id: str, *, status: str, **fields) -> bool:
    """Maak de rij aan; False als die er (intussen) al is."""
    now = _now()
    db.add(Row(customer_website_id=customer_id, status=status, created_by=user_id, created_at=now,
               updated_at=now, **fields))
    try:
        db.commit()
        return True
    except IntegrityError:  # tegelijk aangemaakt: de andere aanvraag won
        db.rollback()
        return False


# --- endpoints -------------------------------------------------------------------------------


@router.get("/customers/{customer_id}/opportunities", response_model=KeywordOpportunitiesOverview)
def get_opportunities(
    customer_id: str,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """De zoekwoordkansen; licht genoeg om tijdens een run elke paar seconden te pollen."""
    customer = _require_customer(db, customer_id)
    recover_stale_run(db, _find(db, customer_id))
    return _response(db, customer)


@router.post("/customers/{customer_id}/opportunities/start", response_model=KeywordOpportunitiesOverview)
def start_opportunities(
    customer_id: str,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Start een run; het vorige resultaat blijft zichtbaar tot de nieuwe klaar is."""
    customer = _require_customer(db, customer_id)
    blocked = blocked_of(customer)
    if blocked is not None:
        raise HTTPException(status_code=400, detail=blocked[1])
    if not customer_domain(customer):
        raise HTTPException(status_code=400, detail=NO_WEBSITE_MESSAGE)

    created = _find(db, customer_id) is None and _create(db, customer_id, user_id, status="pending")
    if not created:
        row = _find(db, customer_id)
        recover_stale_run(db, row)
        if row is None or row.status in ACTIVE_OPPORTUNITY_STATUSES or not _to_pending(db, customer_id):
            raise HTTPException(status_code=409, detail=MESSAGES["running"])

    _enqueue(db, customer_id)
    return _response(db, customer)


@router.patch("/customers/{customer_id}/opportunities/weights", response_model=KeywordOpportunitiesOverview)
def save_weights(
    customer_id: str,
    payload: ScoreWeights,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Sla de gewichten op; zonder rij wordt die aangemaakt met status `idle`."""
    customer = _require_customer(db, customer_id)
    weights = payload.model_dump(mode="json")
    if _find(db, customer_id) is None and _create(db, customer_id, user_id, status="idle", weights=weights):
        return _response(db, customer)
    # `updated_at` blijft ongemoeid: dat is het levensteken van een lopende run.
    db.query(Row).filter(Row.customer_website_id == customer_id).update(
        {"weights": weights}, synchronize_session=False,
    )
    db.commit()
    return _response(db, customer)
