"""Voorstellen voor de klant (akkoordlijst), intern: `/api/proposals`.

Een medewerker kiest kaarten uit de kolom Kans van één klant; die gaan naar In voorstel en de
taak `worker/write.py` laat Claude de teksten schrijven. Daarna kan de medewerker bewerken,
delen (openbare link, zie `public_router.py`) en een Vraag van de klant afhandelen. De regels
staan in `services/state.py`; die functies committen niet. Deze router commit, en draait bij
een fout alles terug voordat hij antwoordt. Klanten zijn team-globaal: geen eigenaarscontrole.

- `GET    ""?customer_id=`: lijst, nieuwste eerst. Een vastgelopen run wordt eerst `failed`.
- `POST   ""`: `{customer_id, card_ids}` → 201 `ProposalDetail` (`writing`, of `failed` als de
  taak niet in de wachtrij kon). 503 als Claude niet gekoppeld is, vóór elke wijziging.
- `GET    /{id}`, `PATCH /{id}` (`intro`, `reply_by`), `DELETE /{id}`.
- `POST   /{id}/rewrite`, `POST /{id}/share` (`{shared, reply_by?}`).
- `PATCH  /{id}/items/{item_id}` (teksten, ook `points`), `DELETE /{id}/items/{item_id}`.
- `PATCH  /{id}/items/{item_id}/points` (`{point_keys}`): de gekozen punten van een paginakaart.
- `POST   /{id}/items/{item_id}/rewrite`: alleen dit onderdeel opnieuw laten schrijven.
- `POST   /{id}/items/{item_id}/resolve` (`{resolution}`); bij een onderdeel met punten voor
  alle open vragen van dat onderdeel tegelijk.
- `POST   /{id}/items/{item_id}/points/{point_key}/resolve` (`{resolution}`): de vraag bij één
  punt. Na de laatste open vraag van het onderdeel verschuift de kaart (akkoordpunten → Te doen
  met die punten als scope, anders Kans).

Paginakaart (bron `site_changes`): bij het aanmaken krijgt de kaart als scope alle punten die er
dan op staan (`WorkItem.scope_keys`), zodat nieuwe punten er niet ongemerkt bij komen; een
gewijzigde keuze zet de scope gelijk aan de gekozen punten. De klant kiest per punt; een
gewijzigde keuze van punten, een bewerking of opnieuw schrijven wist die keuzes.
"""
from __future__ import annotations

import logging
import re
import secrets
import uuid
from datetime import date, datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.dependencies import require_user_id
from app.db.models import CustomerWebsite, Proposal, ProposalItem as ProposalItemRow, WorkItem
from app.db.session import get_db
from app.features.monthly_report.services.periods import today_local
from app.features.proposals.mappers import load_items, to_detail, to_summaries
from app.features.proposals.schemas import (
    ItemUpdate,
    OkResponse,
    PointsBody,
    ProposalCreate,
    ProposalDetail,
    ProposalSummary,
    ProposalUpdate,
    ResolveBody,
    ShareBody,
)
from app.features.proposals.services import state
from app.features.proposals.services.state import (
    CHOICE_AKKOORD,
    CHOICE_VRAAG,
    IMPACT_MAX,
    MAX_CARDS,
    MAX_POINTS,
    POINT_FIELD_LIMITS,
    POINT_TEXT_FIELDS,
    RESOLUTIONS,
    STATUS_ANSWERED,
    STATUS_CONCEPT,
    STATUS_FAILED,
    STATUS_SHARED,
    STATUS_WRITING,
    TEXT_MAX,
    TITLE_MAX,
    ProposalError,
)
from app.features.work_queue.mappers import user_name_map
from app.features.work_queue.services.actions import ActionError
from app.features.work_queue.services.types import (
    STATUS_KANS,
    STATUS_REMOVED,
    STATUS_TODO,
    WorkQueueConflict,
)
from app.services.anthropic import client as anthropic_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/proposals", tags=["proposals"])

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

MESSAGES: dict[str, str] = {
    "not_found": "Dit voorstel bestaat niet (meer).",
    "item_not_found": "Dit onderdeel bestaat niet (meer).",
    "customer": "Klant niet gevonden.",
    "no_customer": "Kies een klant.",
    "no_cards": "Kies een of meer kansen.",
    "too_many": f"Een voorstel kan hooguit {MAX_CARDS} kansen bevatten.",
    "duplicate": "Een kaart staat dubbel in de keuze.",
    "card_missing": "Een of meer kaarten bestaan niet meer. Ververs het bord.",
    "card_customer": "Alle kaarten in een voorstel moeten van dezelfde klant zijn.",
    "card_status": "Alleen kaarten in de kolom Kans kunnen in een voorstel. Ververs het bord.",
    "card_in_proposal": "Een of meer kaarten zitten al in een voorstel.",
    "not_configured": "Claude is niet gekoppeld: ANTHROPIC_API_KEY ontbreekt in de backend-configuratie.",
    "not_queued": "Het voorstel kon niet worden ingepland: de takenwachtrij is niet bereikbaar. "
                  "Laat het later opnieuw schrijven.",
    "edit_state": "Bewerken kan alleen zolang het voorstel niet gedeeld is. Zet delen eerst uit.",
    "reply_by_state": "De reactiedatum kan alleen worden gewijzigd bij een voorstel dat klaar of gedeeld is.",
    "rewrite_state": "Opnieuw schrijven kan alleen bij een voorstel dat klaar of mislukt is.",
    "share_state": "Delen kan alleen bij een voorstel dat klaar is en nog niet gedeeld.",
    "unshare_state": "Dit voorstel is niet gedeeld.",
    "share_flag": "Geef aan of het voorstel gedeeld moet worden.",
    "share_incomplete": "Elk onderdeel heeft een titel en een uitleg nodig voordat je het voorstel deelt.",
    "remove_state": "Onderdelen kunnen alleen worden verwijderd uit een voorstel dat nog niet gedeeld is.",
    "last_item": "Dit is het laatste onderdeel. Verwijder dan het hele voorstel.",
    "resolution": "Kies akkoord of niet akkoord.",
    "resolve_state": "Deze vraag is al afgehandeld, of het onderdeel wacht niet op een vraag van de klant.",
    "resolve_point_state": "Deze vraag is al afgehandeld, of de klant stelde bij dit punt geen vraag.",
    "point_not_found": "Dit punt staat niet (meer) in het onderdeel. Ververs het voorstel.",
    "date_format": "De reactiedatum moet de vorm JJJJ-MM-DD hebben, bijvoorbeeld 2026-12-18.",
    "date_past": "De reactiedatum ligt in het verleden.",
    "title_empty": "Geef het onderdeel een titel.",
    "points_card": "Punten kiezen kan alleen bij een kaart over één pagina.",
    "points_card_state": "De kaart staat niet meer In voorstel. Ververs het voorstel.",
    "points_empty": "Kies minstens één punt.",
    "points_unknown": "Een of meer punten staan niet (meer) op de kaart. Ververs het voorstel.",
    "points_too_many": f"Een onderdeel kan hooguit {MAX_POINTS} punten bevatten.",
    "points_format": "Geef de punten op als een lijst.",
    "point_missing": "Een punt staat niet (meer) in de tekst van dit onderdeel. Ververs het voorstel.",
    "point_label_empty": "Geef het punt een naam.",
    "item_rewrite_state": "Opnieuw schrijven kan alleen bij een voorstel dat klaar is en niet gedeeld.",
}

POINT_FIELD_LABELS: dict[str, str] = {
    "label": "De naam van het punt",
    "current_text": "De tekst bij Nu",
    "proposed_text": "De tekst bij Voorstel",
    "approach": "De aanpak",
}

FIELD_LABELS: dict[str, str] = {
    "intro": "De inleiding",
    "title": "De titel",
    "description": "De uitleg",
    "current_text": "De tekst bij Nu",
    "proposed_text": "De tekst bij Voorstel",
    "impact": "De verwachte impact",
}
FIELD_LIMITS: dict[str, int] = {
    "intro": TEXT_MAX,
    "title": TITLE_MAX,
    "description": TEXT_MAX,
    "current_text": TEXT_MAX,
    "proposed_text": TEXT_MAX,
    "impact": IMPACT_MAX,
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _fail(db: Session, exc: Exception) -> HTTPException:
    """Rollback en de bijbehorende HTTP-fout met een platte zin."""
    db.rollback()
    if isinstance(exc, (ProposalError, ActionError)):
        return HTTPException(status_code=exc.status_code, detail=exc.message)
    if isinstance(exc, WorkQueueConflict):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, IntegrityError):
        return HTTPException(status_code=409, detail=MESSAGES["card_in_proposal"])
    raise exc


_HANDLED = (ProposalError, ActionError, WorkQueueConflict, IntegrityError)


def _require_claude() -> None:
    if not anthropic_client.is_configured():
        raise HTTPException(status_code=503, detail=MESSAGES["not_configured"])


def _enqueue(proposal_id: str, item_ids: list[str] | None = None) -> bool:
    """Plan de taak in die de teksten schrijft (met `item_ids` alleen die onderdelen). False als
    dat niet lukt (ook als de taak nog niet bestaat)."""
    try:
        from app.features.proposals.worker.write import write_proposal_task  # lui: geen kringverwijzing

        if item_ids:
            write_proposal_task.delay(proposal_id, item_ids)
        else:
            write_proposal_task.delay(proposal_id)
    except Exception:  # noqa: BLE001 - bijv. Redis niet bereikbaar
        logger.exception("Voorstel %s niet ingepland", proposal_id)
        return False
    return True


def _enqueue_or_fail(db: Session, proposal_id: str, item_ids: list[str] | None = None) -> None:
    """Na de commit: taak inplannen; lukt dat niet, dan `failed` met een melding (bij losse
    onderdelen terug naar `concept` met de melding als waarschuwing)."""
    queued = _enqueue(proposal_id, item_ids) if item_ids else _enqueue(proposal_id)
    if queued:
        return
    if item_ids:
        done = state.abort_partial_writing(db, proposal_id, MESSAGES["not_queued"], now=_now())
    else:
        done = state.fail_writing(db, proposal_id, MESSAGES["not_queued"], now=_now())
    if done:
        db.commit()
    else:
        db.rollback()


def _get_proposal(db: Session, proposal_id: str) -> Proposal:
    proposal = db.get(Proposal, proposal_id)
    if proposal is None:
        raise HTTPException(status_code=404, detail=MESSAGES["not_found"])
    return proposal


def _get_item(db: Session, proposal: Proposal, item_id: str) -> ProposalItemRow:
    item = db.get(ProposalItemRow, item_id)
    if item is None or item.proposal_id != proposal.id:
        raise HTTPException(status_code=404, detail=MESSAGES["item_not_found"])
    return item


def _detail(db: Session, proposal_id: str) -> ProposalDetail:
    db.expire_all()
    return to_detail(db, _get_proposal(db, proposal_id))


# --- controleren --------------------------------------------------------------------


def _text(field: str, value: Any) -> str:
    """Tekstveld; null = leeg. Geen tekst of te lang → 422."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise HTTPException(status_code=422, detail=f"{FIELD_LABELS[field]} moet tekst zijn.")
    limit = FIELD_LIMITS[field]
    if len(value) > limit:
        raise HTTPException(status_code=422, detail=f"{FIELD_LABELS[field]} is te lang (hooguit {limit} tekens).")
    return value


def _reply_by(value: Any, *, today: date) -> date | None:
    """"YYYY-MM-DD" of null; een ongeldige vorm of een datum in het verleden → 422."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if not isinstance(value, str) or not _DATE_RE.match(value.strip()):
        raise HTTPException(status_code=422, detail=MESSAGES["date_format"])
    try:
        parsed = date.fromisoformat(value.strip())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=MESSAGES["date_format"]) from exc
    if parsed < today:
        raise HTTPException(status_code=422, detail=MESSAGES["date_past"])
    return parsed


def _card_ids(value: Any) -> list[str]:
    if not isinstance(value, list) or not value:
        raise HTTPException(status_code=422, detail=MESSAGES["no_cards"])
    if any(not isinstance(card_id, str) or not card_id.strip() for card_id in value):
        raise HTTPException(status_code=422, detail=MESSAGES["no_cards"])
    ids = [card_id.strip() for card_id in value]
    if len(ids) > MAX_CARDS:
        raise HTTPException(status_code=422, detail=MESSAGES["too_many"])
    if len(set(ids)) != len(ids):
        raise HTTPException(status_code=422, detail=MESSAGES["duplicate"])
    return ids


def _check_cards(db: Session, customer_id: str, ids: list[str]) -> None:
    """Duidelijke 409 vooraf; de voorwaardelijke update in `claim_cards` is de echte bewaker."""
    cards = {card.id: card for card in db.query(WorkItem).filter(WorkItem.id.in_(ids)).all()}
    if any(card_id not in cards or cards[card_id].status == STATUS_REMOVED for card_id in ids):
        raise HTTPException(status_code=409, detail=MESSAGES["card_missing"])
    if any(card.customer_website_id != customer_id for card in cards.values()):
        raise HTTPException(status_code=409, detail=MESSAGES["card_customer"])
    if any(card.status != STATUS_KANS for card in cards.values()):
        raise HTTPException(status_code=409, detail=MESSAGES["card_status"])
    if state.cards_in_open_items(db, ids):
        raise HTTPException(status_code=409, detail=MESSAGES["card_in_proposal"])


def _point_text(field: str, value: Any) -> str:
    """Tekstveld van een punt; null = leeg. Geen tekst of te lang → 422."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise HTTPException(status_code=422, detail=f"{POINT_FIELD_LABELS[field]} moet tekst zijn.")
    limit = POINT_FIELD_LIMITS[field]
    if len(value) > limit:
        raise HTTPException(status_code=422,
                            detail=f"{POINT_FIELD_LABELS[field]} is te lang (hooguit {limit} tekens).")
    return value


def _point_updates(item: ProposalItemRow, value: Any) -> list[dict[str, str]]:
    """Nieuwe `points` na het bewerken: alleen bestaande sleutels, alleen meegestuurde velden."""
    if not isinstance(value, list):
        raise HTTPException(status_code=422, detail=MESSAGES["points_format"])
    current = state.clean_points(item.points) or []
    by_key = {point["key"]: dict(point) for point in current}
    for change in value:
        if not isinstance(change, dict) or not isinstance(change.get("key"), str):
            raise HTTPException(status_code=422, detail=MESSAGES["points_format"])
        point = by_key.get(change["key"])
        if point is None:
            raise HTTPException(status_code=422, detail=MESSAGES["point_missing"])
        for field in POINT_TEXT_FIELDS:
            if field not in change:
                continue
            if field == "label":
                if change[field] is None:
                    continue
                label = " ".join(_point_text("label", change[field]).split())
                if not label:
                    raise HTTPException(status_code=422, detail=MESSAGES["point_label_empty"])
                point["label"] = label
            else:
                point[field] = _point_text(field, change[field])
    return [by_key[point["key"]] for point in current]


def _point_keys(value: Any, card: WorkItem) -> list[str]:
    """Gekozen punten: een lijst van minstens één itemsleutel die op de kaart staat."""
    if not isinstance(value, list) or any(not isinstance(key, str) or not key.strip() for key in value):
        raise HTTPException(status_code=422, detail=MESSAGES["points_format"])
    keys = list(dict.fromkeys(key.strip() for key in value))
    if not keys:
        raise HTTPException(status_code=422, detail=MESSAGES["points_empty"])
    if len(keys) > MAX_POINTS:
        raise HTTPException(status_code=422, detail=MESSAGES["points_too_many"])
    on_card = set(state.card_point_keys(card))
    if any(key not in on_card for key in keys):
        raise HTTPException(status_code=422, detail=MESSAGES["points_unknown"])
    return keys


# --- lijst en aanmaken --------------------------------------------------------------


@router.get("", response_model=list[ProposalSummary])
def list_proposals(
    customer_id: str | None = Query(default=None, max_length=64),
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    query = db.query(Proposal)
    if customer_id:
        query = query.filter(Proposal.customer_website_id == customer_id)
    proposals = query.order_by(Proposal.created_at.desc(), Proposal.id).all()
    now = _now()
    if any([state.recover_stale_writing(db, proposal, now=now) for proposal in proposals]):
        db.commit()
    return to_summaries(db, proposals, now=now)


@router.post("", response_model=ProposalDetail, status_code=201)
def create_proposal(
    payload: ProposalCreate,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Kaarten naar In voorstel, één onderdeel per kaart (in de volgorde van `card_ids`), en de
    taak in de wachtrij."""
    _require_claude()
    customer_id = payload.customer_id
    if not isinstance(customer_id, str) or not customer_id.strip():
        raise HTTPException(status_code=422, detail=MESSAGES["no_customer"])
    customer_id = customer_id.strip()
    ids = _card_ids(payload.card_ids)
    if db.get(CustomerWebsite, customer_id) is None:
        raise HTTPException(status_code=404, detail=MESSAGES["customer"])
    _check_cards(db, customer_id, ids)

    now = _now()
    proposal_id = str(uuid.uuid4())
    try:
        cards = state.claim_cards(db, customer_id, ids, now=now)
        for card in cards:
            # Paginakaart: de punten van nu vormen de scope; nieuwe punten komen er niet vanzelf bij.
            if state.is_page_card(card):
                card.scope_keys = state.card_point_keys(card) or None
        db.add(Proposal(
            id=proposal_id, customer_website_id=customer_id, status=STATUS_WRITING, intro="",
            share_token=secrets.token_urlsafe(32), created_by=user_id, created_at=now, updated_at=now,
        ))
        db.flush()
        for position, card in enumerate(cards, start=1):
            db.add(ProposalItemRow(
                id=str(uuid.uuid4()), proposal_id=proposal_id, work_item_id=card.id, position=position,
                category=card.kind, title=(card.title or "")[:TITLE_MAX], card_fingerprint=card.fingerprint,
                created_at=now, updated_at=now,
            ))
        db.flush()
        db.commit()
    except _HANDLED as exc:
        raise _fail(db, exc) from exc

    _enqueue_or_fail(db, proposal_id)
    return _detail(db, proposal_id)


# --- één voorstel -------------------------------------------------------------------


@router.get("/{proposal_id}", response_model=ProposalDetail)
def get_proposal(
    proposal_id: str,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Het voorstel; licht genoeg om tijdens het schrijven te pollen."""
    proposal = _get_proposal(db, proposal_id)
    if state.recover_stale_writing(db, proposal, now=_now()):
        db.commit()
    return _detail(db, proposal_id)


@router.patch("/{proposal_id}", response_model=ProposalDetail)
def update_proposal(
    proposal_id: str,
    payload: ProposalUpdate,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """`intro` alleen bij `concept`; `reply_by` bij `concept` of `shared`."""
    proposal = _get_proposal(db, proposal_id)
    fields = payload.model_fields_set & {"intro", "reply_by"}
    if not fields:
        return _detail(db, proposal_id)
    if "intro" in fields:
        allowed, message = (STATUS_CONCEPT,), MESSAGES["edit_state"]
    else:
        allowed, message = (STATUS_CONCEPT, STATUS_SHARED), MESSAGES["reply_by_state"]
    if proposal.status not in allowed:
        raise HTTPException(status_code=409, detail=message)

    values: dict[str, Any] = {}
    if "intro" in fields:
        values["intro"] = _text("intro", payload.intro)
    if "reply_by" in fields:
        values["reply_by"] = _reply_by(payload.reply_by, today=today_local())
    try:
        state.set_status(db, proposal_id, allowed, values, now=_now(), message=message)
        db.commit()
    except _HANDLED as exc:
        raise _fail(db, exc) from exc
    return _detail(db, proposal_id)


@router.delete("/{proposal_id}", response_model=OkResponse)
def delete_proposal(
    proposal_id: str,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Kan in elke status. Kaarten van open onderdelen die nog In voorstel staan gaan terug
    naar Kans (zonder notitieregel); de rest blijft staan."""
    proposal = _get_proposal(db, proposal_id)
    now = _now()
    try:
        items = load_items(db, proposal_id)
        for item in items:
            if state.is_item_open(proposal.status, item):
                state.move_from_proposal(db, item.work_item_id, STATUS_KANS, None, user_id=user_id, now=now)
        db.query(ProposalItemRow).filter(ProposalItemRow.proposal_id == proposal_id).delete(
            synchronize_session=False)
        db.query(Proposal).filter(Proposal.id == proposal_id).delete(synchronize_session=False)
        db.commit()
    except _HANDLED as exc:
        raise _fail(db, exc) from exc
    return OkResponse()


@router.post("/{proposal_id}/rewrite", response_model=ProposalDetail)
def rewrite_proposal(
    proposal_id: str,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Terug naar `writing`: keuzes gewist, de taak overschrijft alle teksten."""
    _get_proposal(db, proposal_id)
    _require_claude()
    now = _now()
    try:
        state.set_status(
            db, proposal_id, (STATUS_CONCEPT, STATUS_FAILED),
            {"status": STATUS_WRITING, "error_message": None, "warning": None},
            now=now, message=MESSAGES["rewrite_state"],
        )
        db.query(ProposalItemRow).filter(ProposalItemRow.proposal_id == proposal_id).update(
            {**state.CLEARED_CHOICE_VALUES, "updated_at": now}, synchronize_session=False)
        db.commit()
    except _HANDLED as exc:
        raise _fail(db, exc) from exc
    _enqueue_or_fail(db, proposal_id)
    return _detail(db, proposal_id)


@router.post("/{proposal_id}/share", response_model=ProposalDetail)
def share_proposal(
    proposal_id: str,
    payload: ShareBody,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Delen aan (alleen bij `concept`; lege `reply_by` = vandaag + 7 werkdagen) of uit
    (`shared` → `concept`)."""
    proposal = _get_proposal(db, proposal_id)
    if not isinstance(payload.shared, bool):
        raise HTTPException(status_code=422, detail=MESSAGES["share_flag"])
    now = _now()

    if not payload.shared:
        try:
            state.set_status(db, proposal_id, (STATUS_SHARED,), {"status": STATUS_CONCEPT, "shared_at": None},
                             now=now, message=MESSAGES["unshare_state"])
            db.commit()
        except _HANDLED as exc:
            raise _fail(db, exc) from exc
        return _detail(db, proposal_id)

    if proposal.status != STATUS_CONCEPT:
        raise HTTPException(status_code=409, detail=MESSAGES["share_state"])
    reply_by = _reply_by(payload.reply_by, today=today_local(now)) or state.default_reply_by(now)
    items = load_items(db, proposal_id)
    if not items or any(not (item.title or "").strip() or not (item.description or "").strip() for item in items):
        raise HTTPException(status_code=422, detail=MESSAGES["share_incomplete"])
    try:
        state.set_status(db, proposal_id, (STATUS_CONCEPT,),
                         {"status": STATUS_SHARED, "shared_at": now, "reply_by": reply_by},
                         now=now, message=MESSAGES["share_state"])
        db.commit()
    except _HANDLED as exc:
        raise _fail(db, exc) from exc
    return _detail(db, proposal_id)


# --- onderdelen ---------------------------------------------------------------------


@router.patch("/{proposal_id}/items/{item_id}", response_model=ProposalDetail)
def update_item(
    proposal_id: str,
    item_id: str,
    payload: ItemUpdate,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Teksten van een onderdeel; alleen bij `concept`. Het onderdeel verliest de keuze van
    de klant. `points`: de teksten van punten die al in `points` staan (zie `ItemUpdate`)."""
    proposal = _get_proposal(db, proposal_id)
    item = _get_item(db, proposal, item_id)
    if proposal.status != STATUS_CONCEPT:
        raise HTTPException(status_code=409, detail=MESSAGES["edit_state"])
    new_points = _point_updates(item, payload.points) if "points" in payload.model_fields_set else None

    values: dict[str, str] = {}
    for field in state.ITEM_TEXT_FIELDS:
        if field not in payload.model_fields_set:
            continue
        raw = getattr(payload, field)
        if field == "title":
            if raw is None:
                continue
            title = " ".join(_text("title", raw).split())
            if not title:
                raise HTTPException(status_code=422, detail=MESSAGES["title_empty"])
            values["title"] = title
        else:
            values[field] = _text(field, raw)

    now = _now()
    try:
        state.guard_status(db, proposal_id, (STATUS_CONCEPT,), now=now, message=MESSAGES["edit_state"])
        for field, value in values.items():
            setattr(item, field, value)
        if new_points is not None:
            item.points = new_points
        item.choice = None
        item.comment = None
        item.chosen_at = None
        item.point_choices = None
        item.updated_at = now
        db.flush()
        db.commit()
    except _HANDLED as exc:
        raise _fail(db, exc) from exc
    return _detail(db, proposal_id)


@router.patch("/{proposal_id}/items/{item_id}/points", response_model=ProposalDetail)
def update_item_points(
    proposal_id: str,
    item_id: str,
    payload: PointsBody,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """De gekozen punten van een onderdeel met een paginakaart; alleen bij `concept`. De kaart
    krijgt dezelfde scope en het onderdeel verliest de keuze van de klant. De teksten blijven
    staan tot "opnieuw schrijven" (`points_changed` in het antwoord)."""
    proposal = _get_proposal(db, proposal_id)
    item = _get_item(db, proposal, item_id)
    if proposal.status != STATUS_CONCEPT:
        raise HTTPException(status_code=409, detail=MESSAGES["edit_state"])
    card = db.get(WorkItem, item.work_item_id) if item.work_item_id else None
    if not state.is_page_card(card):
        raise HTTPException(status_code=422, detail=MESSAGES["points_card"])
    if card.status != state.STATUS_VOORSTEL:
        raise HTTPException(status_code=409, detail=MESSAGES["points_card_state"])
    keys = _point_keys(payload.point_keys, card)

    now = _now()
    try:
        state.guard_status(db, proposal_id, (STATUS_CONCEPT,), now=now, message=MESSAGES["edit_state"])
        item.point_keys = keys
        item.choice = None
        item.comment = None
        item.chosen_at = None
        item.point_choices = None
        item.updated_at = now
        card.scope_keys = list(keys)
        card.updated_at = now
        db.flush()
        db.commit()
    except _HANDLED as exc:
        raise _fail(db, exc) from exc
    return _detail(db, proposal_id)


@router.post("/{proposal_id}/items/{item_id}/rewrite", response_model=ProposalDetail)
def rewrite_item(
    proposal_id: str,
    item_id: str,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Alleen dit onderdeel opnieuw laten schrijven (bijv. na een gewijzigde keuze van punten):
    het voorstel gaat naar `writing`, de taak overschrijft alleen de teksten van dit onderdeel.
    De inleiding en de andere onderdelen blijven staan. Alleen bij `concept`."""
    proposal = _get_proposal(db, proposal_id)
    item = _get_item(db, proposal, item_id)
    _require_claude()
    now = _now()
    try:
        state.set_status(
            db, proposal_id, (STATUS_CONCEPT,),
            {"status": STATUS_WRITING, "error_message": None},
            now=now, message=MESSAGES["item_rewrite_state"],
        )
        db.query(ProposalItemRow).filter(ProposalItemRow.id == item.id).update(
            {**state.CLEARED_CHOICE_VALUES, "updated_at": now}, synchronize_session=False)
        db.commit()
    except _HANDLED as exc:
        raise _fail(db, exc) from exc
    _enqueue_or_fail(db, proposal_id, [item.id])
    return _detail(db, proposal_id)


@router.delete("/{proposal_id}/items/{item_id}", response_model=ProposalDetail)
def delete_item(
    proposal_id: str,
    item_id: str,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Onderdeel eruit (bij `concept` of `failed`, niet het laatste). Staat de kaart nog In
    voorstel, dan gaat hij terug naar Kans; anders blijft hij staan."""
    proposal = _get_proposal(db, proposal_id)
    item = _get_item(db, proposal, item_id)
    if proposal.status not in (STATUS_CONCEPT, STATUS_FAILED):
        raise HTTPException(status_code=409, detail=MESSAGES["remove_state"])
    if db.query(ProposalItemRow).filter(ProposalItemRow.proposal_id == proposal_id).count() <= 1:
        raise HTTPException(status_code=409, detail=MESSAGES["last_item"])
    now = _now()
    try:
        state.guard_status(db, proposal_id, (STATUS_CONCEPT, STATUS_FAILED), now=now,
                           message=MESSAGES["remove_state"])
        state.move_from_proposal(db, item.work_item_id, STATUS_KANS, None, user_id=user_id, now=now)
        db.query(ProposalItemRow).filter(ProposalItemRow.id == item.id).delete(synchronize_session=False)
        db.commit()
    except _HANDLED as exc:
        raise _fail(db, exc) from exc
    return _detail(db, proposal_id)


@router.post("/{proposal_id}/items/{item_id}/resolve", response_model=ProposalDetail)
def resolve_item(
    proposal_id: str,
    item_id: str,
    payload: ResolveBody,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Vraag afhandelen na contact: akkoord → Te doen, niet akkoord → Kans met een
    notitieregel. De keuze `vraag` van de klant blijft staan. Bij een onderdeel met punten gaat
    het om alle open vragen van het onderdeel (zie `_resolve_points`)."""
    if payload.resolution not in RESOLUTIONS:
        raise HTTPException(status_code=422, detail=MESSAGES["resolution"])
    proposal = _get_proposal(db, proposal_id)
    item = _get_item(db, proposal, item_id)
    if state.is_page_item(item):
        return _resolve_points(db, proposal, item, None, payload.resolution, user_id)
    now = _now()
    try:
        count = (
            db.query(ProposalItemRow)
            .filter(
                ProposalItemRow.id == item.id,
                ProposalItemRow.choice == CHOICE_VRAAG,
                ProposalItemRow.resolved_at.is_(None),
                ProposalItemRow.proposal_id.in_(
                    select(Proposal.id).where(Proposal.id == proposal_id, Proposal.status == STATUS_ANSWERED)
                ),
            )
            .update(
                {"resolution": payload.resolution, "resolved_by": user_id, "resolved_at": now, "updated_at": now},
                synchronize_session=False,
            )
        )
        if count != 1:
            raise ProposalError(409, MESSAGES["resolve_state"])
        if payload.resolution == CHOICE_AKKOORD:
            state.move_from_proposal(db, item.work_item_id, STATUS_TODO, None, user_id=user_id, now=now)
        else:
            user_name = user_name_map(db, {user_id}).get(user_id) or "onbekend"
            state.move_from_proposal(
                db, item.work_item_id, STATUS_KANS, state.note_line_resolved_rejected(proposal, user_name),
                user_id=user_id, now=now,
            )
        db.query(Proposal).filter(Proposal.id == proposal_id).update({"updated_at": now}, synchronize_session=False)
        db.commit()
    except _HANDLED as exc:
        raise _fail(db, exc) from exc
    return _detail(db, proposal_id)


@router.post("/{proposal_id}/items/{item_id}/points/{point_key}/resolve", response_model=ProposalDetail)
def resolve_point(
    proposal_id: str,
    item_id: str,
    point_key: str,
    payload: ResolveBody,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Vraag bij één punt afhandelen na contact. Zolang het onderdeel nog een open vraag heeft
    blijft de kaart In voorstel; na de laatste gaat hij met de akkoordpunten als scope naar Te
    doen, of zonder akkoordpunt naar Kans met een notitieregel."""
    if payload.resolution not in RESOLUTIONS:
        raise HTTPException(status_code=422, detail=MESSAGES["resolution"])
    proposal = _get_proposal(db, proposal_id)
    item = _get_item(db, proposal, item_id)
    if point_key not in (state.item_point_keys(item) or []):
        raise HTTPException(status_code=404, detail=MESSAGES["point_not_found"])
    return _resolve_points(db, proposal, item, point_key, payload.resolution, user_id)


def _resolve_points(
    db: Session,
    proposal: Proposal,
    item: ProposalItemRow,
    point_key: str | None,
    resolution: str,
    user_id: str,
) -> ProposalDetail:
    """Open vraag bij één punt (`point_key`) of bij alle punten (None) van een onderdeel met
    punten afhandelen; na de laatste open vraag de kaart verschuiven (`state.settle_page_item`)."""
    now = _now()
    try:
        # Zet het voorstel vast tot de commit; alleen bij een beantwoord voorstel.
        state.guard_status(db, proposal.id, (STATUS_ANSWERED,), now=now, message=MESSAGES["resolve_state"])
        row = (
            db.query(ProposalItemRow)
            .filter(ProposalItemRow.id == item.id)
            .populate_existing()
            .with_for_update()
            .first()
        )
        if row is None:
            raise ProposalError(404, MESSAGES["item_not_found"])
        open_keys = state.open_question_keys(row)
        if row.resolved_at is not None or not open_keys:
            raise ProposalError(409, MESSAGES["resolve_state"] if point_key is None else MESSAGES["resolve_point_state"])
        if point_key is not None and point_key not in open_keys:
            raise ProposalError(409, MESSAGES["resolve_point_state"])
        done = state.resolve_points(row, open_keys if point_key is None else [point_key], resolution,
                                    user_id=user_id, now=now)
        row.updated_at = now
        db.flush()
        if done:
            user_name = user_name_map(db, {user_id}).get(user_id) or "onbekend"
            state.settle_page_item(db, row, state.note_line_resolved_rejected(proposal, user_name),
                                   user_id=user_id, now=now)
        db.commit()
    except _HANDLED as exc:
        raise _fail(db, exc) from exc
    return _detail(db, proposal.id)
