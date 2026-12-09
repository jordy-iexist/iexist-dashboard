"""Voorstel voor de klant, openbaar (zonder inloggen): `/api/proposal-share/{token}`.

De klant opent de link die de medewerker zelf mailt, kiest per onderdeel (keuze per klik
bewaard) en verstuurt. Alleen bij status `shared` (keuzes, versturen) of `answered`
(alleen-lezen). Foutmeldingen lekken niets: een onbekend token, een niet-gedeeld voorstel en
een onderdeel van een ander voorstel geven alle drie "Niet gevonden.". De antwoorden bevatten
geen kaart-ids, e-mailadressen, verbruik of andere interne gegevens.

- `GET  /{token}`: `PublicProposal`, zonder bijwerkingen.
- `PUT  /{token}/items/{item_id}`: `{choice, comment}` → `{id, choice, comment, chosen_at}`;
  409 als het voorstel al verstuurd is.
- `POST /{token}/submit`: `{name}` → `PublicProposal` (`state: "submitted"`). Eerst atomair
  `shared → answered`, dan de controle op volledigheid (anders terugdraaien en 422), dan de
  kaarten verplaatsen. Al verstuurd → 200 met dezelfde weergave, zonder tweede verplaatsing.

De schrijvende verzoeken hebben een rate limit per token (`enforce_rate_limit`).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.rate_limit import enforce_rate_limit
from app.db.models import Proposal, ProposalItem as ProposalItemRow
from app.db.session import get_db
from app.features.proposals.mappers import load_items, to_public
from app.features.proposals.schemas import (
    PublicChoiceBody,
    PublicChoiceOut,
    PublicProposal,
    PublicSubmitBody,
)
from app.features.proposals.services import state
from app.features.proposals.services.state import (
    CHOICE_AKKOORD,
    CHOICE_NIET_AKKOORD,
    CHOICE_VRAAG,
    CHOICES,
    NAME_MAX,
    STATUS_ANSWERED,
    STATUS_SHARED,
    TEXT_MAX,
)
from app.features.work_queue.services.types import STATUS_KANS, STATUS_TODO

router = APIRouter(prefix="/api/proposal-share", tags=["proposal-share"])

TOKEN_MAX = 64
RATE_LIMIT = 120
RATE_WINDOW_SECONDS = 60

MESSAGES: dict[str, str] = {
    "not_found": "Niet gevonden.",
    "submitted": "Dit voorstel is al verstuurd.",
    "choice": "Kies akkoord, niet akkoord of vraag.",
    "comment_type": "De opmerking moet tekst zijn.",
    "comment_long": f"De opmerking is te lang (hooguit {TEXT_MAX} tekens).",
    "name_empty": "Vul een naam in.",
    "name_long": f"De naam is te lang (hooguit {NAME_MAX} tekens).",
    "incomplete": "Kies bij elk onderdeel akkoord, niet akkoord of vraag voordat je verstuurt.",
    "question_comment": "Bij een vraag hoort een opmerking. Vul die in bij elk onderdeel met een vraag.",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail=MESSAGES["not_found"])


def _find(db: Session, token: str, *, lock: bool = False) -> Proposal | None:
    """Voorstel bij dit token, alleen als het gedeeld of beantwoord is.

    Met `lock` wacht de aanroep op een versturen dat op hetzelfde moment loopt, zodat een
    keuze nooit nog wordt opgeslagen nadat de kaarten al verplaatst zijn."""
    if not token or len(token) > TOKEN_MAX:
        return None
    query = (
        db.query(Proposal)
        .filter(Proposal.share_token == token, Proposal.status.in_((STATUS_SHARED, STATUS_ANSWERED)))
        .populate_existing()
    )
    if lock:
        query = query.with_for_update()
    return query.first()


def _limit(request: Request, token: str) -> None:
    enforce_rate_limit(request, key=f"proposal-share:{token[:16]}", limit=RATE_LIMIT,
                       window_seconds=RATE_WINDOW_SECONDS)


def _comment(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise HTTPException(status_code=422, detail=MESSAGES["comment_type"])
    text = value.strip()
    if len(text) > TEXT_MAX:
        raise HTTPException(status_code=422, detail=MESSAGES["comment_long"])
    return text or None


def _name(value: Any) -> str:
    name = state.one_line(value) if isinstance(value, str) else ""
    if not name:
        raise HTTPException(status_code=422, detail=MESSAGES["name_empty"])
    if len(name) > NAME_MAX:
        raise HTTPException(status_code=422, detail=MESSAGES["name_long"])
    return name


@router.get("/{token}", response_model=PublicProposal)
def get_shared_proposal(token: str, db: Session = Depends(get_db)):
    """De klantpagina; geen bijwerkingen."""
    proposal = _find(db, token)
    if proposal is None:
        raise _not_found()
    return to_public(db, proposal)


@router.put("/{token}/items/{item_id}", response_model=PublicChoiceOut)
def save_choice(
    token: str,
    item_id: str,
    payload: PublicChoiceBody,
    request: Request,
    db: Session = Depends(get_db),
):
    """Keuze en opmerking bij één onderdeel; `choice: null` wist de keuze."""
    _limit(request, token)
    proposal = _find(db, token, lock=True)
    if proposal is None:
        raise _not_found()
    if proposal.status == STATUS_ANSWERED:
        raise HTTPException(status_code=409, detail=MESSAGES["submitted"])
    item = db.get(ProposalItemRow, item_id)
    if item is None or item.proposal_id != proposal.id:
        raise _not_found()
    if payload.choice is not None and payload.choice not in CHOICES:
        raise HTTPException(status_code=422, detail=MESSAGES["choice"])
    comment = _comment(payload.comment)

    now = _now()
    count = (
        db.query(ProposalItemRow)
        .filter(ProposalItemRow.id == item.id, ProposalItemRow.proposal_id.in_(state.proposal_ids_for_token(token)))
        .update(
            {
                "choice": payload.choice,
                "comment": comment,
                "chosen_at": now if payload.choice is not None else None,
                "updated_at": now,
            },
            synchronize_session=False,
        )
    )
    if count != 1:
        db.rollback()
        current = _find(db, token)
        if current is not None and current.status == STATUS_ANSWERED:
            raise HTTPException(status_code=409, detail=MESSAGES["submitted"])
        raise _not_found()
    db.commit()
    db.refresh(item)
    return PublicChoiceOut(id=item.id, choice=item.choice, comment=item.comment, chosen_at=item.chosen_at)


@router.post("/{token}/submit", response_model=PublicProposal)
def submit_proposal(
    token: str,
    payload: PublicSubmitBody,
    request: Request,
    db: Session = Depends(get_db),
):
    """Versturen: akkoord → Te doen, niet akkoord → Kans met de opmerking in de notitie, vraag
    → blijft In voorstel. Een kaart die niet meer In voorstel staat blijft ongemoeid."""
    _limit(request, token)
    proposal = _find(db, token)
    if proposal is None:
        raise _not_found()
    if proposal.status == STATUS_ANSWERED:
        return to_public(db, proposal)
    name = _name(payload.name)

    now = _now()
    try:
        count = (
            db.query(Proposal)
            .filter(Proposal.id == proposal.id, Proposal.status == STATUS_SHARED)
            .update(
                {"status": STATUS_ANSWERED, "submitted_at": now, "submitted_name": name, "updated_at": now},
                synchronize_session=False,
            )
        )
        if count != 1:
            db.rollback()
            current = _find(db, token)
            if current is not None and current.status == STATUS_ANSWERED:
                return to_public(db, current)
            raise _not_found()

        items = load_items(db, proposal.id)
        if any(item.choice not in CHOICES for item in items):
            db.rollback()
            raise HTTPException(status_code=422, detail=MESSAGES["incomplete"])
        if any(item.choice == CHOICE_VRAAG and not (item.comment or "").strip() for item in items):
            db.rollback()
            raise HTTPException(status_code=422, detail=MESSAGES["question_comment"])

        # De klant heeft geen gebruiker; de maker van het voorstel staat erbij (alleen nodig
        # voor afronden en terugzetten, wat hier nooit gebeurt).
        actor = proposal.created_by
        for item in items:
            if item.choice == CHOICE_AKKOORD:
                state.move_from_proposal(db, item.work_item_id, STATUS_TODO, None, user_id=actor, now=now)
            elif item.choice == CHOICE_NIET_AKKOORD:
                state.move_from_proposal(
                    db, item.work_item_id, STATUS_KANS, state.note_line_rejected(proposal, name, item.comment),
                    user_id=actor, now=now,
                )
        db.commit()
    except HTTPException:
        raise
    except Exception:
        db.rollback()
        raise

    current = _find(db, token)
    if current is None:
        raise _not_found()
    return to_public(db, current)
