"""Zoekwoorden › Zoekwoordonderzoek per klant.

Vijfde router in deze feature (zelfde prefix `/api/keywords`, zodat de bestaande
frontend-proxy werkt). Het verzamelen en groeperen gebeurt in de taak `worker/research.py`;
deze router maakt de rij aan, zet hem op `pending` en plant de taak in. Alle endpoints geven
`KeywordResearchOverview` terug. Klanten zijn team-globaal: geen eigenaarscontrole.

- `GET   /customers/{cid}/research`: altijd 200 (404 alleen bij een onbekende klant). Een run
  zonder levensteken (ouder dan `STALE_RUN_AFTER`) wordt eerst `failed`.
- `POST  /customers/{cid}/research/start`: geen body. 400 als starten geblokkeerd is (of de
  klant geen website-adres heeft), 409 tijdens een run, 503 zonder wachtrij. Wist de keuzes
  (`edits`); het vorige resultaat blijft zichtbaar tot de nieuwe run klaar is.
- `PATCH /customers/{cid}/research/edits`: vinkjes, prioriteit en verplaatsingen. Alleen
  meegegeven velden wijzigen; null = terug naar automatisch. 409 zonder resultaat, 422 bij
  een onbekende groep of een onbekend zoekwoord.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.dependencies import require_user_id
from app.db.models import (
    CustomerCompetitorOverview,
    CustomerKeywordGap,
    CustomerKeywordOpportunities,
    CustomerKeywordResearch as Row,
    CustomerWebsite,
)
from app.db.session import get_db
from app.features.keywords.mappers import customer_domain
from app.features.keywords.research_mappers import NO_WEBSITE_MESSAGE, blocked_of, edits_of, snapshot_of, to_overview
from app.features.keywords.research_schemas import (
    ACTIVE_RESEARCH_STATUSES,
    GroupEdit,
    KeywordResearchOverview,
    ResearchEdits,
    ResearchEditsPatch,
)
from app.features.launch_checklist.services.scan_recovery import is_older_than

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/keywords", tags=["keywords-research"])

# De taak heeft een harde limiet van 10 minuten; daarna loopt er zeker niets meer.
STALE_RUN_AFTER = timedelta(minutes=15)

MESSAGES: dict[str, str] = {
    "customer": "Klant niet gevonden.",
    "running": "Het zoekwoordonderzoek loopt al. Wacht tot dat klaar is.",
    "not_queued": "Het zoekwoordonderzoek kon niet worden ingepland: de takenwachtrij is niet bereikbaar. "
                  "Probeer het later opnieuw.",
    "stale": "Het zoekwoordonderzoek is onderbroken (bijvoorbeeld door een herstart van de server). "
             "Probeer het opnieuw.",
    "no_result": "Er is nog geen resultaat van het zoekwoordonderzoek om aan te passen.",
    "unknown_group": "Onbekende groep: {id}.",
    "unknown_keyword": "Onbekend zoekwoord: {key}.",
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


def _blocked(db: Session, customer: CustomerWebsite):
    return blocked_of(customer, gap=db.get(CustomerKeywordGap, customer.id),
                      opportunities=db.get(CustomerKeywordOpportunities, customer.id))


def _response(db: Session, customer: CustomerWebsite) -> KeywordResearchOverview:
    db.expire_all()
    return to_overview(_find(db, customer.id), customer, gap=db.get(CustomerKeywordGap, customer.id),
                       opportunities=db.get(CustomerKeywordOpportunities, customer.id),
                       scan=db.get(CustomerCompetitorOverview, customer.id))


def recover_stale_run(db: Session, row: Row | None, now: datetime | None = None) -> bool:
    """Zet een actieve run zonder levensteken (ouder dan `STALE_RUN_AFTER`) op `failed`."""
    if row is None or row.status not in ACTIVE_RESEARCH_STATUSES:
        return False
    if not is_older_than(row.updated_at, STALE_RUN_AFTER, now=now):
        return False
    count = db.query(Row).filter(
        Row.customer_website_id == row.customer_website_id, Row.status.in_(ACTIVE_RESEARCH_STATUSES),
    ).update({"status": "failed", "error_message": MESSAGES["stale"], "updated_at": now or _now()},
             synchronize_session=False)
    db.commit()
    db.refresh(row)
    return count == 1


def _to_pending(db: Session, customer_id: str) -> bool:
    """Atomair naar `pending` vanaf een niet-actieve status; de keuzes worden gewist."""
    count = db.query(Row).filter(
        Row.customer_website_id == customer_id, Row.status.notin_(ACTIVE_RESEARCH_STATUSES),
    ).update({"status": "pending", "error_message": None, "edits": None, "updated_at": _now()},
             synchronize_session=False)
    db.commit()
    return count == 1


def _enqueue(db: Session, customer_id: str) -> None:
    """Plan de taak in; lukt dat niet, dan `failed` met een melding en 503."""
    from app.worker.tasks import run_keyword_research_task  # voorkom circulaire import

    try:
        run_keyword_research_task.delay(customer_id)
    except Exception as exc:  # noqa: BLE001 - bijv. Redis niet bereikbaar
        logger.exception("Zoekwoordonderzoek van klant %s niet ingepland", customer_id)
        db.query(Row).filter(Row.customer_website_id == customer_id).update(
            {"status": "failed", "error_message": MESSAGES["not_queued"], "updated_at": _now()},
            synchronize_session=False,
        )
        db.commit()
        raise HTTPException(status_code=503, detail=MESSAGES["not_queued"]) from exc


def _create(db: Session, customer_id: str, user_id: str) -> bool:
    """Maak de rij aan op `pending`; False als die er (intussen) al is."""
    now = _now()
    db.add(Row(customer_website_id=customer_id, status="pending", created_by=user_id, created_at=now,
               updated_at=now))
    try:
        db.commit()
        return True
    except IntegrityError:  # tegelijk aangemaakt: de andere aanvraag won
        db.rollback()
        return False


def apply_patch(edits: ResearchEdits, patch: ResearchEditsPatch, *, group_ids: set[str],
                original: dict[str, str]) -> ResearchEdits:
    """De wijzigingen op de bestaande keuzes; gooit 422 bij een onbekende groep of zoekwoord.

    `original`: keyword_key → oorspronkelijke groep. Verplaatsen naar de oorspronkelijke groep
    (of null) haalt de verplaatsing weg; een groep zonder keuzes verdwijnt uit `groups`.
    """
    result = edits.model_copy(deep=True)
    for group_id, change in (patch.groups or {}).items():
        if group_id not in group_ids:
            raise HTTPException(status_code=422, detail=MESSAGES["unknown_group"].format(id=group_id))
        current = result.groups.get(group_id) or GroupEdit()
        for name in change.model_fields_set & {"included", "priority"}:
            setattr(current, name, getattr(change, name))
        if current.included is None and current.priority is None:
            result.groups.pop(group_id, None)
        else:
            result.groups[group_id] = current
    for key, target in (patch.moves or {}).items():
        if key not in original:
            raise HTTPException(status_code=422, detail=MESSAGES["unknown_keyword"].format(key=key))
        if target is not None and target not in group_ids:
            raise HTTPException(status_code=422, detail=MESSAGES["unknown_group"].format(id=target))
        if target is None or target == original[key]:
            result.moves.pop(key, None)
        else:
            result.moves[key] = target
    return result


# --- endpoints -------------------------------------------------------------------------------


@router.get("/customers/{customer_id}/research", response_model=KeywordResearchOverview)
def get_research(
    customer_id: str,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Het zoekwoordonderzoek; licht genoeg om tijdens een run elke paar seconden te pollen."""
    customer = _require_customer(db, customer_id)
    recover_stale_run(db, _find(db, customer_id))
    return _response(db, customer)


@router.post("/customers/{customer_id}/research/start", response_model=KeywordResearchOverview)
def start_research(
    customer_id: str,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Start een run en wis de keuzes; het vorige resultaat blijft zichtbaar tot de nieuwe klaar is."""
    customer = _require_customer(db, customer_id)
    blocked = _blocked(db, customer)
    if blocked is not None:
        raise HTTPException(status_code=400, detail=blocked[1])
    if not customer_domain(customer):
        raise HTTPException(status_code=400, detail=NO_WEBSITE_MESSAGE)

    created = _find(db, customer_id) is None and _create(db, customer_id, user_id)
    if not created:
        row = _find(db, customer_id)
        recover_stale_run(db, row)
        if row is None or row.status in ACTIVE_RESEARCH_STATUSES or not _to_pending(db, customer_id):
            raise HTTPException(status_code=409, detail=MESSAGES["running"])

    _enqueue(db, customer_id)
    return _response(db, customer)


@router.patch("/customers/{customer_id}/research/edits", response_model=KeywordResearchOverview)
def save_edits(
    customer_id: str,
    payload: ResearchEditsPatch,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Sla vinkjes, prioriteit en verplaatsingen op (alleen met een resultaat)."""
    customer = _require_customer(db, customer_id)
    row = _find(db, customer_id)
    snapshot = snapshot_of(row)
    if row is None or snapshot is None:
        raise HTTPException(status_code=409, detail=MESSAGES["no_result"])
    edits = apply_patch(
        edits_of(row), payload,
        group_ids={group.id for group in snapshot.groups},
        original={keyword.key: keyword.group_id for keyword in snapshot.keywords},
    )
    # `updated_at` blijft ongemoeid: dat is het levensteken van een lopende run.
    db.query(Row).filter(Row.customer_website_id == customer_id).update(
        {"edits": edits.model_dump(mode="json", exclude_none=True)}, synchronize_session=False,
    )
    db.commit()
    return _response(db, customer)
