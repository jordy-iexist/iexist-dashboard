"""Fase 3: de tekst van een AI-voorstel zelf aanpassen voordat het naar de klant gaat.

De aangepaste tekst staat in `LaunchContentSuggestion.edited_value`; `proposed_value` blijft het
origineel van de AI, want de sleutel van het punt in Aanpassingen, de werkvoorraadkaart en het
voorstel rekent daar soms mee (`site_changes.services.changes.suggestion_key`). Aanpassingen, het
schrijven van het voorstel en "Overnemen" gebruiken de aangepaste tekst via
`content_rebuild.effective_value`.

Regels (`edit_suggestion_value`):
- Alleen bij een open voorstel zonder beslissing in Aanpassingen; anders 409. Een herschreven of
  nieuwe sectie (Verbeteren) mag ook na "Overnemen" (`overgenomen`) nog, zolang er geen
  beslissing in Aanpassingen is: pas dan is ze daar een open punt.
- Ligt het punt bij de klant (voorstel gedeeld, of beantwoord met een open vraag bij dit punt),
  of schrijft Claude het voorstel nog, dan 409.
- Staat het punt in een concept-voorstel, dan krijgt het punt daar meteen de nieuwe tekst
  (`proposed_text`) en verliest het onderdeel de keuzes van de klant, zoals bij het bewerken van
  een onderdeel (`proposals/router.update_item`).

Overnemen van een sectie terugdraaien (`guard_section_status`, voor
`PATCH /suggestions/{id}`): een overgenomen sectie terug naar open of naar afgewezen geeft een 409
als Aanpassingen er al een beslissing over heeft, of als ze in een open voorstel staat.

Commit niet; de router commit.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from app.db.models import (
    LaunchContentPage,
    LaunchContentSuggestion,
    LaunchScan,
    Proposal,
    ProposalItem,
    SiteChange,
    WorkItem,
)
from app.features.launch_checklist.services.content_rebuild import effective_value
from app.features.launch_checklist.services.discovery import url_key
from app.features.launch_checklist.services.page_sections import SECTION_REWRITE_ITEM

# Hooguit zoveel tekens; ruim genoeg voor een herschreven alinea of een opzet voor nieuwe content.
VALUE_MAX = 10000

MESSAGES: dict[str, str] = {
    "decided": "Dit voorstel is al beoordeeld; pas de tekst aan in Aanpassingen.",
    "client": "Dit punt ligt bij de klant; zet delen eerst uit.",
    "writing": "Claude schrijft het voorstel met dit punt nog. Wacht tot het klaar is en pas het dan aan.",
    "too_long": f"De tekst is te lang (hooguit {VALUE_MAX} tekens).",
    "section_decided": "Deze sectie is al beoordeeld in Aanpassingen; heropen of wijs haar daar af.",
    "section_in_proposal": "Deze sectie staat in een voorstel; haal haar daar eerst uit.",
}

# Bronstatus van een sectie na "Overnemen" in Verbeteren.
SECTION_TAKEN = "overgenomen"


class SuggestionEditError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


@dataclass
class SuggestionRef:
    """Sleutel van het voorstel in Aanpassingen (zie `site_changes.services.sources`)."""

    key: str
    url_key: str


def suggestion_ref(db: Session, row: LaunchContentSuggestion) -> SuggestionRef | None:
    """De sleutel van dit voorstel, zoals Aanpassingen hem uitrekent; None zonder pagina."""
    from app.features.site_changes.services.sources import keyed_suggestions

    if row.content_page_id is None:
        return None
    scan = db.get(LaunchScan, row.scan_id)
    page = db.get(LaunchContentPage, row.content_page_id)
    if scan is None or page is None:
        return None
    ukey = url_key(page.url)
    for keyed in keyed_suggestions(db, scan, ukey, {page.id: page}):
        if keyed.row.id == row.id:
            return SuggestionRef(key=keyed.key, url_key=ukey)
    return None


def _has_decision(db: Session, row: LaunchContentSuggestion, ref: SuggestionRef) -> bool:
    """Of Aanpassingen een beslissing over dit voorstel heeft (op sleutel of voorstel-id)."""
    from app.features.site_changes.services.changes import KIND_SUGGESTION

    rows = (
        db.query(SiteChange)
        .filter(SiteChange.customer_website_id == row.customer_website_id, SiteChange.url_key == ref.url_key,
                SiteChange.source_kind == KIND_SUGGESTION)
        .all()
    )
    for change in rows:
        if change.source_key == ref.key:
            return True
        if isinstance(change.source_ref, dict) and change.source_ref.get("suggestion_id") == row.id:
            return True
    return False


@dataclass
class ProposalHold:
    """Een onderdeel van een open voorstel met dit punt; `in_points` = het punt staat in de tekst."""

    proposal: Proposal
    item: ProposalItem
    in_points: bool


def proposal_holds(db: Session, customer_id: str, key: str) -> list[ProposalHold]:
    """Onderdelen van open voorstellen met dit punt: schrijven, concept of gedeeld (punt gekozen
    of in de tekst), of beantwoord met een open vraag bij dit punt."""
    from app.features.proposals.services import state

    rows = (
        db.query(Proposal, ProposalItem)
        .join(ProposalItem, ProposalItem.proposal_id == Proposal.id)
        .filter(
            Proposal.customer_website_id == customer_id,
            Proposal.status.in_((state.STATUS_WRITING, state.STATUS_CONCEPT, state.STATUS_SHARED,
                                 state.STATUS_ANSWERED)),
        )
        .all()
    )
    holds: list[ProposalHold] = []
    for proposal, item in rows:
        in_points = key in (state.item_point_keys(item) or [])
        if proposal.status == state.STATUS_ANSWERED:
            if key in state.open_question_keys(item):
                holds.append(ProposalHold(proposal, item, in_points))
            continue
        # Aanvulling: onderdelen en punten uit een eerdere ronde liggen vast en houden niets meer vast.
        if state.is_item_locked(proposal, item) or key in state.earlier_point_keys(item):
            continue
        card = db.get(WorkItem, item.work_item_id) if item.work_item_id else None
        if in_points or key in (state.effective_point_keys(item, card) or []):
            holds.append(ProposalHold(proposal, item, in_points))
    return holds


def in_open_proposal(db: Session, customer_id: str, key: str) -> bool:
    """Of dit punt in een open voorstel staat (zie `proposal_holds`)."""
    return bool(proposal_holds(db, customer_id, key))


def _concept_items(db: Session, customer_id: str, key: str) -> list[tuple[Proposal, ProposalItem]]:
    """Onderdelen van concept-voorstellen met dit punt in de tekst. 409 als het punt bij de klant
    ligt of Claude het voorstel nog schrijft."""
    from app.features.proposals.services import state

    concept: list[tuple[Proposal, ProposalItem]] = []
    for hold in proposal_holds(db, customer_id, key):
        if hold.proposal.status in (state.STATUS_SHARED, state.STATUS_ANSWERED):
            raise SuggestionEditError(409, MESSAGES["client"])
        if hold.proposal.status == state.STATUS_WRITING:
            raise SuggestionEditError(409, MESSAGES["writing"])
        if hold.in_points:
            concept.append((hold.proposal, hold.item))
    return concept


def is_section(row: LaunchContentSuggestion) -> bool:
    return row.item_key == SECTION_REWRITE_ITEM


def guard_section_status(db: Session, row: LaunchContentSuggestion, status: str) -> None:
    """Overnemen van een sectie terugdraaien (naar open of afgewezen): 409 als Aanpassingen er al
    een beslissing over heeft of als ze in een open voorstel staat. Andere voorstellen en andere
    overgangen gaan altijd door."""
    if not is_section(row) or row.status != SECTION_TAKEN or status == SECTION_TAKEN:
        return
    ref = suggestion_ref(db, row)
    if ref is None:
        return
    if _has_decision(db, row, ref):
        raise SuggestionEditError(409, MESSAGES["section_decided"])
    if in_open_proposal(db, row.customer_website_id, ref.key):
        raise SuggestionEditError(409, MESSAGES["section_in_proposal"])


def _clean_value(value: str | None, original: str) -> str | None:
    """De aangepaste tekst, of None (terug naar het AI-voorstel) bij leeg of gelijk aan het origineel."""
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    if len(text) > VALUE_MAX:
        raise SuggestionEditError(422, MESSAGES["too_long"])
    return None if text == (original or "").strip() else text


def edit_suggestion_value(
    db: Session,
    row: LaunchContentSuggestion,
    value: str | None,
    *,
    user_id: str,
    now: datetime,
) -> LaunchContentSuggestion:
    """Zet (of wis) de aangepaste tekst van een AI-voorstel; zie de module-uitleg."""
    from app.features.proposals.services import state

    edited = _clean_value(value, row.proposed_value)
    editable = ("open", SECTION_TAKEN) if is_section(row) else ("open",)
    if row.status not in editable:
        raise SuggestionEditError(409, MESSAGES["decided"])
    ref = suggestion_ref(db, row)
    concept: list[tuple[Proposal, ProposalItem]] = []
    if ref is not None:
        if _has_decision(db, row, ref):
            raise SuggestionEditError(409, MESSAGES["decided"])
        concept = _concept_items(db, row.customer_website_id, ref.key)

    before = effective_value(row)
    row.edited_value = edited
    row.edited_by = user_id if edited is not None else None
    row.edited_at = now if edited is not None else None
    after = effective_value(row)
    if after == before or ref is None:
        db.flush()
        return row

    for proposal, item in concept:
        try:
            # Zet het voorstel vast tot de commit; alleen zolang het een concept is.
            state.guard_status(db, proposal.id, (state.STATUS_CONCEPT,), now=now, message=MESSAGES["client"])
        except state.ProposalError as exc:
            raise SuggestionEditError(exc.status_code, exc.message) from exc
        points = state.clean_points(item.points) or []
        for point in points:
            if point["key"] == ref.key:
                point["proposed_text"] = after
        item.points = points
        state.clear_choices(item, proposal.round, now=now)
        item.updated_at = now
    db.flush()
    return row
