"""Zoekwoorden › Zoekwoorddetail: één zoekwoord van één klant.

Vierde router in deze feature (zelfde prefix `/api/keywords`, zodat de bestaande frontend-proxy
werkt). Het zoekwoord staat in de query of de body, niet in het pad (de proxy laat in het pad
alleen `[A-Za-z0-9_-]` toe). Het ophalen gebeurt in de taak `worker/keyword_detail.py`; deze
router maakt de rij aan, zet hem op `pending` en plant de taak in. Klanten zijn team-globaal:
geen eigenaarscontrole.

- `GET  /customers/{cid}/keyword-details?zoekwoord=…`: altijd 200 (404 bij een onbekende klant,
  400 zonder zoekwoord); zonder rij `status: "idle"` en `data: null`. Een run zonder
  levensteken (ouder dan `STALE_RUN_AFTER`) wordt eerst `failed`.
- `POST /customers/{cid}/keyword-details/start` met `{keyword}`: 400 bij een leeg of
  ongeldig zoekwoord, 409 tijdens een run, 503 zonder Ahrefs of zonder wachtrij. Het vorige
  resultaat blijft staan tot de nieuwe run klaar is.
- `GET  /customers/{cid}/keyword-details/recent`: de laatst bekeken zoekwoorden (hooguit 20).

Bij het lezen komen erbij: de plek in Zoekwoordkansen ("kans #N") en de bestaande brief per
`keyword_key`, of status `analysis` als er nog een brief uit een lopende analyse komt (via
`_briefs()` in `opportunity_router.py`).
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.dependencies import require_user_id
from app.db.models import CustomerKeywordDetail as Row
from app.db.models import CustomerKeywordOpportunities, CustomerWebsite
from app.db.session import get_db
from app.features.customers.rankings import keyword_key
from app.features.keywords.detail_mappers import clean_keyword, country, opportunity_rank, recent, to_overview
from app.features.keywords.detail_schemas import (
    ACTIVE_DETAIL_STATUSES,
    MAX_KEYWORD_CHARS,
    RECENT_LIMIT,
    KeywordDetailOverview,
    RecentKeywordDetails,
    StartKeywordDetail,
)
from app.features.keywords.mappers import BLOCKED_MESSAGES
from app.features.keywords.opportunity_router import _briefs
from app.features.launch_checklist.services.scan_recovery import is_older_than
from app.services import ahrefs

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/keywords", tags=["keywords-detail"])

# De taak heeft een harde limiet van 10 minuten; daarna loopt er zeker niets meer.
STALE_RUN_AFTER = timedelta(minutes=15)

MESSAGES: dict[str, str] = {
    "customer": "Klant niet gevonden.",
    "empty": "Geef een zoekwoord op.",
    "too_long": f"Het zoekwoord is te lang (hooguit {MAX_KEYWORD_CHARS} tekens).",
    "comma": "Een zoekwoord met een komma kan Ahrefs niet opzoeken.",
    "running": "Dit zoekwoord wordt al opgehaald. Wacht tot dat klaar is.",
    "ahrefs": BLOCKED_MESSAGES["ahrefs_not_configured"],
    "not_queued": "Het zoekwoord kon niet worden ingepland: de takenwachtrij is niet bereikbaar. "
                  "Probeer het later opnieuw.",
    "stale": "Het ophalen van dit zoekwoord is onderbroken (bijvoorbeeld door een herstart van de server). "
             "Probeer het opnieuw.",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _require_customer(db: Session, customer_id: str) -> CustomerWebsite:
    customer = db.get(CustomerWebsite, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail=MESSAGES["customer"])
    return customer


def _valid_keyword(value: object) -> str:
    keyword = clean_keyword(value)
    if not keyword:
        raise HTTPException(status_code=400, detail=MESSAGES["empty"])
    if len(keyword) > MAX_KEYWORD_CHARS:
        raise HTTPException(status_code=400, detail=MESSAGES["too_long"])
    if "," in keyword:
        raise HTTPException(status_code=400, detail=MESSAGES["comma"])
    return keyword


def _find(db: Session, customer_id: str, key: str) -> Row | None:
    return db.query(Row).filter(Row.customer_website_id == customer_id, Row.keyword_key == key).one_or_none()


def _response(db: Session, customer: CustomerWebsite, keyword: str) -> KeywordDetailOverview:
    db.expire_all()
    key = keyword_key(keyword)
    return to_overview(
        _find(db, customer.id, key), customer, keyword=keyword,
        rank=opportunity_rank(db.get(CustomerKeywordOpportunities, customer.id), key),
        brief=_briefs(db, customer.id).get(key),
    )


def recover_stale_run(db: Session, row: Row | None, now: datetime | None = None) -> bool:
    """Zet een actieve run zonder levensteken (ouder dan `STALE_RUN_AFTER`) op `failed`."""
    if row is None or row.status not in ACTIVE_DETAIL_STATUSES:
        return False
    if not is_older_than(row.updated_at, STALE_RUN_AFTER, now=now):
        return False
    count = db.query(Row).filter(Row.id == row.id, Row.status.in_(ACTIVE_DETAIL_STATUSES)).update(
        {"status": "failed", "error": MESSAGES["stale"], "updated_at": now or _now()}, synchronize_session=False,
    )
    db.commit()
    db.refresh(row)
    return count == 1


def _create(db: Session, customer_id: str, user_id: str, keyword: str) -> bool:
    """Maak de rij aan op `pending`; False als die er (intussen) al is."""
    now = _now()
    db.add(Row(id=str(uuid.uuid4()), customer_website_id=customer_id, keyword=keyword,
               keyword_key=keyword_key(keyword), country=country(), status="pending", created_by=user_id,
               created_at=now, updated_at=now))
    try:
        db.commit()
        return True
    except IntegrityError:  # tegelijk aangemaakt: de andere aanvraag won
        db.rollback()
        return False


def _to_pending(db: Session, row_id: str, keyword: str) -> bool:
    """Atomair naar `pending` vanaf een niet-actieve status; `data` blijft staan."""
    count = db.query(Row).filter(Row.id == row_id, Row.status.notin_(ACTIVE_DETAIL_STATUSES)).update(
        {"status": "pending", "error": None, "keyword": keyword, "country": country(), "updated_at": _now()},
        synchronize_session=False,
    )
    db.commit()
    return count == 1


def _enqueue(db: Session, row_id: str) -> None:
    """Plan de taak in; lukt dat niet, dan `failed` met een melding en 503."""
    from app.worker.tasks import run_keyword_detail_task  # voorkom circulaire import

    try:
        run_keyword_detail_task.delay(row_id)
    except Exception as exc:  # noqa: BLE001 - bijv. Redis niet bereikbaar
        logger.exception("Zoekwoorddetail %s niet ingepland", row_id)
        db.query(Row).filter(Row.id == row_id).update(
            {"status": "failed", "error": MESSAGES["not_queued"], "updated_at": _now()}, synchronize_session=False,
        )
        db.commit()
        raise HTTPException(status_code=503, detail=MESSAGES["not_queued"]) from exc


# --- endpoints -------------------------------------------------------------------------------


@router.get("/customers/{customer_id}/keyword-details/recent", response_model=RecentKeywordDetails)
def recent_keyword_details(
    customer_id: str,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """De laatst bekeken zoekwoorden van deze klant, nieuwste eerst."""
    _require_customer(db, customer_id)
    rows = (
        db.query(Row)
        .filter(Row.customer_website_id == customer_id)
        .order_by(Row.updated_at.desc(), Row.id.desc())
        .limit(RECENT_LIMIT)
        .all()
    )
    return recent(rows)


@router.get("/customers/{customer_id}/keyword-details", response_model=KeywordDetailOverview)
def get_keyword_detail(
    customer_id: str,
    zoekwoord: str = Query(default=""),
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Het zoekwoorddetail; licht genoeg om tijdens een run elke paar seconden te pollen."""
    customer = _require_customer(db, customer_id)
    keyword = clean_keyword(zoekwoord)
    if not keyword:
        raise HTTPException(status_code=400, detail=MESSAGES["empty"])
    recover_stale_run(db, _find(db, customer_id, keyword_key(keyword)))
    return _response(db, customer, keyword)


@router.post("/customers/{customer_id}/keyword-details/start", response_model=KeywordDetailOverview)
def start_keyword_detail(
    customer_id: str,
    payload: StartKeywordDetail,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Start (of vernieuw) het ophalen van één zoekwoord."""
    customer = _require_customer(db, customer_id)
    keyword = _valid_keyword(payload.keyword)
    if not ahrefs.is_configured():
        raise HTTPException(status_code=503, detail=MESSAGES["ahrefs"])
    key = keyword_key(keyword)

    created = _find(db, customer_id, key) is None and _create(db, customer_id, user_id, keyword)
    row = _find(db, customer_id, key)
    if row is None:
        raise HTTPException(status_code=409, detail=MESSAGES["running"])
    if not created:
        recover_stale_run(db, row)
        if row.status in ACTIVE_DETAIL_STATUSES or not _to_pending(db, row.id, keyword):
            raise HTTPException(status_code=409, detail=MESSAGES["running"])

    _enqueue(db, row.id)
    return _response(db, customer, keyword)
