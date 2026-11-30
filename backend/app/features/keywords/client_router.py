"""Zoekwoorden › Zoekwoordonderzoek › Klantversie, plus de openbare link.

Zesde router in deze feature (zelfde prefix `/api/keywords`, zodat de bestaande frontend-proxy
werkt). "Klantversie maken" bouwt hier direct de bevroren kopie (teksten leeg) en plant de taak
`worker/research_client.py` in, die de teksten door Claude laat schrijven. De interne endpoints
geven `ClientVersionOut` terug; klanten zijn team-globaal (geen eigenaarscontrole).

- `GET   /customers/{cid}/research/client`: altijd 200 (404 alleen bij een onbekende klant).
  Een versie die langer dan `STALE_AFTER` zonder levensteken op `writing` staat, wordt `failed`.
- `POST  /customers/{cid}/research/client/start`: geen body. 409 als maken niet kan (met de
  reden), 503 zonder wachtrij (status `failed`). `share_token` blijft gelijk bij opnieuw maken
  en `shared_at` blijft staan.
- `PATCH /customers/{cid}/research/client/texts`: alleen bij `ready` (anders 409); 422 bij een
  onbekende groep of concurrent.
- `POST  /customers/{cid}/research/client/share`: `{shared: bool}`; alleen bij `ready`.
- Openbaar: `GET /research-share/{token}` zonder inloggen; geeft uitsluitend `ClientReport`
  en 404 als de link onbekend, niet gedeeld of niet klaar is.
"""
from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.dependencies import require_user_id
from app.db.models import (
    CustomerKeywordResearch,
    CustomerKeywordResearchClient as Row,
    CustomerWebsite,
    User,
)
from app.db.session import get_db
from app.features.keywords.client_mappers import (
    UnknownTarget,
    apply_texts,
    blocked_reason,
    build_report,
    current_groups,
    prepared_name,
    report_of,
    source_edits_of,
    to_version_out,
)
from app.features.keywords.client_schemas import ClientReport, ClientTextsPatch, ClientVersionOut, ShareBody
from app.features.launch_checklist.services.scan_recovery import is_older_than

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/keywords", tags=["keywords-research-client"])

# De taak heeft een harde limiet van 5 minuten; daarna loopt er zeker niets meer.
STALE_AFTER = timedelta(minutes=15)

MESSAGES: dict[str, str] = {
    "customer": "Klant niet gevonden.",
    "not_found": "Niet gevonden.",
    "not_queued": "De klantversie kon niet worden ingepland: de takenwachtrij is niet bereikbaar. "
                  "Probeer het later opnieuw.",
    "stale": "Het schrijven van de klantversie is onderbroken (bijvoorbeeld door een herstart van de server). "
             "Maak de klantversie opnieuw.",
    "not_ready": "De klantversie is nog niet klaar.",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _require_customer(db: Session, customer_id: str) -> CustomerWebsite:
    customer = db.get(CustomerWebsite, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail=MESSAGES["customer"])
    return customer


def recover_stale_version(db: Session, row: Row | None, now: datetime | None = None) -> bool:
    """Zet een versie die zonder levensteken (ouder dan `STALE_AFTER`) op `writing` staat op `failed`."""
    if row is None or row.status != "writing":
        return False
    if not is_older_than(row.updated_at, STALE_AFTER, now=now):
        return False
    count = db.query(Row).filter(
        Row.customer_website_id == row.customer_website_id, Row.status == "writing",
    ).update({"status": "failed", "error_message": MESSAGES["stale"], "updated_at": now or _now()},
             synchronize_session=False)
    db.commit()
    db.refresh(row)
    return count == 1


def _response(db: Session, customer_id: str) -> ClientVersionOut:
    db.expire_all()
    row = db.get(Row, customer_id)
    research = db.get(CustomerKeywordResearch, customer_id)
    snapshot, groups = current_groups(research)
    return to_version_out(row, research, blocked=blocked_reason(row, snapshot, groups))


def _user_name(db: Session, user_id: str) -> str | None:
    user = db.get(User, user_id)
    return prepared_name(user.email) if user is not None else None


def _enqueue(db: Session, customer_id: str) -> None:
    """Plan de taak in; lukt dat niet, dan `failed` met een melding en 503."""
    from app.worker.tasks import write_research_client_texts_task  # voorkom circulaire import

    try:
        write_research_client_texts_task.delay(customer_id)
    except Exception as exc:  # noqa: BLE001 - bijv. Redis niet bereikbaar
        logger.exception("Klantversie van klant %s niet ingepland", customer_id)
        db.query(Row).filter(Row.customer_website_id == customer_id).update(
            {"status": "failed", "error_message": MESSAGES["not_queued"], "updated_at": _now()},
            synchronize_session=False,
        )
        db.commit()
        raise HTTPException(status_code=503, detail=MESSAGES["not_queued"]) from exc


def _ready_row(db: Session, customer_id: str) -> Row:
    row = db.get(Row, customer_id)
    if row is None or row.status != "ready" or report_of(row) is None:
        raise HTTPException(status_code=409, detail=MESSAGES["not_ready"])
    return row


# --- endpoints -------------------------------------------------------------------------------


@router.get("/customers/{customer_id}/research/client", response_model=ClientVersionOut)
def get_client_version(
    customer_id: str,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """De klantversie; licht genoeg om tijdens het schrijven elke paar seconden te pollen."""
    _require_customer(db, customer_id)
    recover_stale_version(db, db.get(Row, customer_id))
    return _response(db, customer_id)


@router.post("/customers/{customer_id}/research/client/start", response_model=ClientVersionOut)
def start_client_version(
    customer_id: str,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Maak de bevroren kopie (teksten leeg) en plan het schrijven van de teksten in."""
    customer = _require_customer(db, customer_id)
    row = db.get(Row, customer_id)
    recover_stale_version(db, row)
    research = db.get(CustomerKeywordResearch, customer_id)
    snapshot, groups = current_groups(research)
    blocked = blocked_reason(row, snapshot, groups)
    if blocked is not None:
        raise HTTPException(status_code=409, detail=blocked)

    now = _now()
    report = build_report(snapshot, groups, customer, positions_measured_at=research.completed_at,
                          prepared_by=_user_name(db, user_id), prepared_at=now)
    fields = {
        "status": "writing", "error_message": None, "warning": None,
        "content": report.model_dump(mode="json"), "source_completed_at": research.completed_at,
        "source_edits": source_edits_of(research), "ai_usage": None, "prepared_by": user_id,
        "created_at": now, "updated_at": now,
    }
    if row is None:
        db.add(Row(customer_website_id=customer_id, share_token=secrets.token_urlsafe(32), **fields))
        try:
            db.commit()
        except IntegrityError as exc:  # tegelijk aangemaakt: de andere aanvraag won
            db.rollback()
            raise HTTPException(status_code=409, detail=blocked_reason(db.get(Row, customer_id), snapshot, groups)
                                or MESSAGES["not_ready"]) from exc
    else:
        if not row.share_token:
            fields["share_token"] = secrets.token_urlsafe(32)
        # Atomair: alleen vanaf een status die niet `writing` is.
        count = db.query(Row).filter(Row.customer_website_id == customer_id, Row.status != "writing").update(
            fields, synchronize_session=False)
        db.commit()
        if count != 1:
            raise HTTPException(status_code=409, detail=blocked_reason(db.get(Row, customer_id), snapshot, groups)
                                or MESSAGES["not_ready"])

    _enqueue(db, customer_id)
    return _response(db, customer_id)


@router.patch("/customers/{customer_id}/research/client/texts", response_model=ClientVersionOut)
def save_client_texts(
    customer_id: str,
    payload: ClientTextsPatch,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Sla aangepaste teksten op (alleen bij `ready`)."""
    _require_customer(db, customer_id)
    row = _ready_row(db, customer_id)
    try:
        report = apply_texts(report_of(row), payload)
    except UnknownTarget as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    count = db.query(Row).filter(Row.customer_website_id == customer_id, Row.status == "ready").update(
        {"content": report.model_dump(mode="json"), "updated_at": _now()}, synchronize_session=False)
    db.commit()
    if count != 1:
        raise HTTPException(status_code=409, detail=MESSAGES["not_ready"])
    return _response(db, customer_id)


@router.post("/customers/{customer_id}/research/client/share", response_model=ClientVersionOut)
def share_client_version(
    customer_id: str,
    payload: ShareBody,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Delen aan (`shared_at` = nu, als dat nog niet gezet is) of uit (null)."""
    _require_customer(db, customer_id)
    row = _ready_row(db, customer_id)
    shared_at = (row.shared_at or _now()) if payload.shared else None
    count = db.query(Row).filter(Row.customer_website_id == customer_id, Row.status == "ready").update(
        {"shared_at": shared_at}, synchronize_session=False)
    db.commit()
    if count != 1:
        raise HTTPException(status_code=409, detail=MESSAGES["not_ready"])
    return _response(db, customer_id)


@router.get("/research-share/{token}", response_model=ClientReport)
def get_shared_research(token: str, db: Session = Depends(get_db)):
    """Openbaar, zonder inloggen: alleen de klantversie zelf, en alleen als die gedeeld en klaar is."""
    row = db.query(Row).filter(Row.share_token == token).first() if token else None
    report = report_of(row)
    if row is None or row.shared_at is None or row.status != "ready" or report is None:
        raise HTTPException(status_code=404, detail=MESSAGES["not_found"])
    return report
