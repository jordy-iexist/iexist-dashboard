"""Akkoord van de klant doorzetten naar Aanpassingen, en terugzien in fase 3.

- `approve_accepted_points`: na het versturen (of het afhandelen van de laatste vraag) zet elk
  akkoordpunt dat een open AI-voorstel is op Goedgekeurd in Aanpassingen, met de tekst die de
  klant in het voorstel zag. Actiepunten hebben geen tekst om goed te keuren; die blijven open
  en krijgen in fase 3 alleen het label.
- `client_approvals`: punt-sleutel → (voorstel, moment van akkoord), uit de beantwoorde
  voorstellen van een klant; voor het label "Akkoord klant" in fase 3.

Commit niet. `site_changes` wordt lui geïmporteerd, net als `approve_accepted_points` in
`state.settle_page_item`, zodat er geen kringverwijzing ontstaat.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.db.models import Proposal, ProposalItem
from app.features.launch_checklist.services.scan_recovery import as_utc
from app.features.monthly_report.services.periods import today_local
from app.features.proposals.services import state

logger = logging.getLogger(__name__)


def approval_note(proposal: Proposal) -> str:
    """Notitie bij een punt dat via het voorstel is goedgekeurd."""
    created = today_local(as_utc(proposal.created_at)) if proposal.created_at else None
    day = created.strftime("%d-%m-%Y") if created else ""
    return f"Akkoord klant via voorstel van {day}".rstrip()


def approve_accepted_points(
    db: Session,
    proposal: Proposal,
    item: ProposalItem,
    *,
    user_id: str,
    now: datetime,
) -> int:
    """Zet de akkoordpunten van dit onderdeel (alleen die uit de ronde van het onderdeel) die
    nog open AI-voorstellen zijn op Goedgekeurd.

    De goedgekeurde tekst is `proposed_text` van het punt in het voorstel (leeg = het voorstel
    zoals het in Aanpassingen staat). Een punt dat niet lukt wordt gelogd en overgeslagen; het
    verschuiven van de kaart mag hier niet op stuklopen. Geeft het aantal goedgekeurde punten.
    """
    from app.features.site_changes.services.changes import (
        KIND_SUGGESTION,
        OPEN,
        ChangeActionError,
        apply_action,
    )
    from app.features.site_changes.services.sources import content_entries

    keys = state.accepted_point_keys(item, current_only=True)
    if not keys:
        return 0
    _pages, entries = content_entries(db, proposal.customer_website_id)
    by_key = {entry.key: entry for entry in entries}
    texts = {point["key"]: point["proposed_text"] for point in state.clean_points(item.points) or []}
    note = approval_note(proposal)
    approved = 0
    for key in keys:
        entry = by_key.get(key)
        if entry is None or entry.kind != KIND_SUGGESTION or entry.status != OPEN:
            continue
        text = texts.get(key) or ""
        try:
            with db.begin_nested():
                apply_action(db, proposal.customer_website_id, entry, action="approve", user_id=user_id,
                             value=text if text.strip() else None, note=note)
            approved += 1
        except ChangeActionError as exc:
            logger.warning("Voorstel %s: punt %s niet goedgekeurd: %s", proposal.id, key, exc.detail)
    return approved


@dataclass
class Approval:
    proposal_id: str
    approved_at: datetime | None


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def client_approvals(db: Session, customer_id: str) -> dict[str, Approval]:
    """Punt-sleutel → akkoord van de klant, uit de beantwoorde voorstellen van deze klant, en
    uit de eerdere rondes van een voorstel dat intussen wordt aangevuld.

    Alleen punten met uitkomst akkoord tellen. `approved_at` is het moment van afhandelen bij
    een vraag, anders het moment van kiezen. Bij meer voorstellen telt het nieuwste akkoord.
    """
    rows = (
        db.query(Proposal, ProposalItem)
        .join(ProposalItem, ProposalItem.proposal_id == Proposal.id)
        .filter(
            Proposal.customer_website_id == customer_id,
            or_(Proposal.status == state.STATUS_ANSWERED, Proposal.round > 1),
        )
        .order_by(Proposal.created_at)
        .all()
    )
    result: dict[str, Approval] = {}
    for proposal, item in rows:
        choices = state.point_choices_of(item)
        keys = state.accepted_point_keys(item)
        if proposal.status != state.STATUS_ANSWERED:
            # Lopende aanvulling: alleen de punten uit de afgeronde rondes.
            earlier = {point["key"] for point in state.clean_points(item.points) or []
                       if state.point_round(point) < state.round_of(proposal.round)}
            keys = [key for key in keys if key in earlier]
        for key in keys:
            entry = choices[key]
            moment = entry["resolved_at"] if entry["choice"] == state.CHOICE_VRAAG else entry["chosen_at"]
            result[key] = Approval(proposal_id=item.proposal_id, approved_at=_parse(moment))
    return result
