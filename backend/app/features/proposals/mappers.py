"""Van rijen naar de vormen in `schemas.py` (intern en openbaar)."""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy.orm import Session, undefer

from app.db.models import CustomerWebsite, Proposal, ProposalItem as ProposalItemRow, User, WorkItem
from app.features.launch_checklist.services.scan_recovery import as_utc
from app.features.monthly_report.services.periods import today_local
from app.features.proposals.schemas import (
    ProposalCounts,
    ProposalDetail,
    ProposalItem,
    ProposalItemCard,
    ProposalPointOption,
    ProposalPointText,
    ProposalRound,
    ProposalSummary,
    PublicChoiceOut,
    PublicPointChoice,
    PublicProposal,
    PublicProposalItem,
    PublicProposalPoint,
)
from app.features.proposals.services.state import (
    CHOICES,
    RESOLUTIONS,
    STATUS_ANSWERED,
    clean_points,
    counts_of,
    effective_point_keys,
    is_overdue,
    is_page_card,
    point_choices_of,
    point_outcome,
    point_round,
    points_changed,
    round_of,
    rounds_of,
)
from app.features.work_queue.mappers import content_page_ids, display_name, item_type_key, user_name_map

# Categorie (soort van de kaart) → label voor de klant.
CATEGORY_LABELS: dict[str, str] = {
    "techniek": "Techniek",
    "content": "Inhoud van de website",
    "update": "Inhoud van de website",
    "ctr": "Titels en beschrijvingen in Google",
    "links": "Vermeldingen en links",
    "rapport": "Overig",
}
FALLBACK_CATEGORY = "rapport"

CARD_STATUSES = frozenset({"kans", "voorstel", "todo", "doing", "review", "done", "removed"})


def category_of(value: str | None) -> str:
    return value if value in CATEGORY_LABELS else FALLBACK_CATEGORY


def category_label(value: str | None) -> str:
    return CATEGORY_LABELS[category_of(value)]


def _choice(value: str | None) -> str | None:
    return value if value in CHOICES else None


def _resolution(value: str | None) -> str | None:
    return value if value in RESOLUTIONS else None


def load_items(db: Session, proposal_id: str) -> list[ProposalItemRow]:
    return (
        db.query(ProposalItemRow)
        .filter(ProposalItemRow.proposal_id == proposal_id)
        .order_by(ProposalItemRow.position, ProposalItemRow.id)
        .all()
    )


def _customer_names(db: Session, ids: set[str]) -> dict[str, str]:
    if not ids:
        return {}
    return {
        cid: name or ""
        for cid, name in db.query(CustomerWebsite.id, CustomerWebsite.name).filter(CustomerWebsite.id.in_(sorted(ids)))
    }


def _summary_fields(
    proposal: Proposal,
    customer_names: dict[str, str],
    user_names: dict[str, str],
    items: list[Any],
    today: date,
) -> dict[str, Any]:
    return {
        "id": proposal.id,
        "customer_id": proposal.customer_website_id,
        "customer_name": customer_names.get(proposal.customer_website_id, ""),
        "status": proposal.status,
        "reply_by": proposal.reply_by,
        "overdue": is_overdue(proposal, today),
        "shared_at": as_utc(proposal.shared_at),
        "submitted_at": as_utc(proposal.submitted_at),
        "created_by_name": user_names.get(proposal.created_by) if proposal.created_by else None,
        "created_at": as_utc(proposal.created_at),
        # Alleen de onderdelen van de huidige ronde tellen.
        "counts": ProposalCounts(**counts_of(
            [item for item in items if round_of(item.round) >= round_of(proposal.round)]).as_dict()),
        "round": round_of(proposal.round),
    }


def to_summaries(db: Session, proposals: list[Proposal], *, now: datetime | None = None) -> list[ProposalSummary]:
    """Lijst; tellers uit één query over de onderdelen van alle voorstellen."""
    if not proposals:
        return []
    today = today_local(now)
    ids = [proposal.id for proposal in proposals]
    items_by_proposal: dict[str, list[Any]] = {pid: [] for pid in ids}
    for row in (
        db.query(ProposalItemRow.proposal_id, ProposalItemRow.choice, ProposalItemRow.resolved_at,
                 ProposalItemRow.round)
        .filter(ProposalItemRow.proposal_id.in_(ids))
        .all()
    ):
        items_by_proposal[row.proposal_id].append(row)
    customer_names = _customer_names(db, {proposal.customer_website_id for proposal in proposals})
    user_names = user_name_map(db, {proposal.created_by for proposal in proposals})
    return [
        ProposalSummary(**_summary_fields(proposal, customer_names, user_names, items_by_proposal[proposal.id], today))
        for proposal in proposals
    ]


def _page_url(card: WorkItem) -> str | None:
    """URL van de pagina op een paginakaart, uit het eerste item (zoals `source_link`)."""
    first = next((row for row in card.items or [] if isinstance(row, dict)), {})
    ref = first.get("ref") if isinstance(first.get("ref"), dict) else {}
    return str(ref.get("page_url") or first.get("url") or "") or None


def _card(
    db: Session,
    card: WorkItem | None,
    item: ProposalItemRow,
    user_names: dict[str, str],
    page_ids: dict[str, dict[str, str]] | None = None,
) -> ProposalItemCard | None:
    """`page_ids`: cache klant → (`url_key` → contentpagina-id), gevuld binnen één mapping."""
    if card is None or card.status not in CARD_STATUSES:
        return None
    changed = bool(item.card_fingerprint and card.fingerprint and item.card_fingerprint != card.fingerprint)
    page_id = page_url = None
    if is_page_card(card):
        cache = page_ids if page_ids is not None else {}
        customer_id = card.customer_website_id
        if customer_id not in cache:
            cache[customer_id] = content_page_ids(db, customer_id)
        page_id = cache[customer_id].get(card.group_key) if card.group_key else None
        page_url = _page_url(card)
    return ProposalItemCard(
        status=card.status,
        title=card.title or "",
        assignee_name=user_names.get(card.assignee_id) if card.assignee_id else None,
        resolved_by_source=bool(card.resolved_by_source),
        changed=changed,
        content_page_id=page_id,
        page_url=page_url,
    )


def point_type_keys(card: WorkItem | None) -> dict[str, str]:
    """Itemsleutel → c3-sleutel (`ref.type`) op een paginakaart; leeg bij een andere kaart."""
    if not is_page_card(card):
        return {}
    result: dict[str, str] = {}
    for row in card.items or []:
        if isinstance(row, dict) and row.get("key"):
            type_key = item_type_key(row)
            if type_key:
                result.setdefault(str(row["key"]), type_key)
    return result


POINT_GROUPS = frozenset({"scan", "suggestion", "section"})


def available_points(card: WorkItem | None) -> list[ProposalPointOption] | None:
    """Alle punten op een paginakaart (in de volgorde van de kaart); None bij een andere kaart."""
    if not is_page_card(card):
        return None
    options: list[ProposalPointOption] = []
    seen: set[str] = set()
    for row in card.items or []:
        if not isinstance(row, dict) or not row.get("key") or str(row["key"]) in seen:
            continue
        seen.add(str(row["key"]))
        ref = row.get("ref") if isinstance(row.get("ref"), dict) else {}
        group = ref.get("group")
        options.append(ProposalPointOption(key=str(row["key"]), label=str(row.get("title") or ""),
                                           group=group if group in POINT_GROUPS else None))
    return options


def _stamp(value: Any) -> datetime | None:
    """ISO-tijdstip uit `point_choices` (tekst) als datetime in UTC; None bij iets anders."""
    if not isinstance(value, str) or not value:
        return None
    try:
        return as_utc(datetime.fromisoformat(value))
    except ValueError:
        return None


def done_keys(db: Session, proposal: Proposal, items: list[ProposalItemRow]) -> set[str]:
    """De punten uit een eerdere ronde die Aanpassingen als doorgevoerd heeft (één keer per
    voorstel uit `content_entries`; alleen in ronde 2 en later)."""
    number = round_of(proposal.round)
    if number <= 1:
        return set()
    keys = {point["key"] for item in items for point in clean_points(item.points) or [] if point_round(point) < number}
    if not keys:
        return set()
    # Lui geïmporteerd: zwaar en alleen nodig bij een aanvulling.
    from app.features.site_changes.services.changes import DONE
    from app.features.site_changes.services.sources import content_entries

    _pages, entries = content_entries(db, proposal.customer_website_id)
    return {entry.key for entry in entries if entry.key in keys and entry.status == DONE}


def _point_texts(
    item: ProposalItemRow,
    options: list[ProposalPointOption] | None,
    proposal_round: int = 1,
    done: set[str] | None = None,
    type_keys: dict[str, str] | None = None,
) -> list[ProposalPointText] | None:
    points = clean_points(item.points)
    if points is None:
        return None
    groups = {option.key: option.group for option in options or []}
    choices = point_choices_of(item)
    result: list[ProposalPointText] = []
    for point in points:
        entry = choices.get(point["key"]) or {}
        number = point_round(point)
        locked = number < proposal_round
        result.append(ProposalPointText(
            **{name: value for name, value in point.items() if name != "round"},
            round=number,
            locked=locked,
            done=locked and point["key"] in (done or set()),
            group=groups.get(point["key"]),
            type_key=(type_keys or {}).get(point["key"]),
            choice=entry.get("choice"),
            comment=entry.get("comment"),
            chosen_at=_stamp(entry.get("chosen_at")),
            resolution=entry.get("resolution"),
            resolved_at=_stamp(entry.get("resolved_at")),
        ))
    return result


def to_item(
    db: Session,
    item: ProposalItemRow,
    card: WorkItem | None,
    user_names: dict[str, str],
    proposal_round: int = 1,
    done: set[str] | None = None,
    page_ids: dict[str, dict[str, str]] | None = None,
) -> ProposalItem:
    options = available_points(card)
    locked = round_of(item.round) < proposal_round
    return ProposalItem(
        id=item.id,
        position=int(item.position or 0),
        work_item_id=item.work_item_id,
        category=category_of(item.category),
        category_label=category_label(item.category),
        title=item.title or "",
        description=item.description or "",
        current_text=item.current_text or "",
        proposed_text=item.proposed_text or "",
        impact=item.impact or "",
        choice=_choice(item.choice),
        comment=item.comment,
        chosen_at=as_utc(item.chosen_at),
        resolution=_resolution(item.resolution),
        resolved_by_name=user_names.get(item.resolved_by) if item.resolved_by else None,
        resolved_at=as_utc(item.resolved_at),
        card=_card(db, card, item, user_names, page_ids),
        available_points=options,
        point_keys=effective_point_keys(item, card),
        points=_point_texts(item, options, proposal_round, done, point_type_keys(card)),
        points_changed=points_changed(item, card),
        round=round_of(item.round),
        locked=locked,
        done=item_done(item, card, locked),
    )


def item_done(item: ProposalItemRow, card: WorkItem | None, locked: bool) -> bool:
    """Eerder onderdeel zonder punten waarvan de kaart op Klaar staat."""
    return locked and not clean_points(item.points) and card is not None and card.status == "done"


def to_rounds(proposal: Proposal) -> list[ProposalRound]:
    return [ProposalRound(**entry) for entry in rounds_of(proposal)]


def to_detail(db: Session, proposal: Proposal, *, now: datetime | None = None) -> ProposalDetail:
    items = load_items(db, proposal.id)
    card_ids = sorted({item.work_item_id for item in items if item.work_item_id})
    cards = (
        {card.id: card
         for card in db.query(WorkItem).options(undefer(WorkItem.items)).filter(WorkItem.id.in_(card_ids)).all()}
        if card_ids
        else {}
    )
    user_names = user_name_map(
        db,
        {proposal.created_by}
        | {item.resolved_by for item in items}
        | {card.assignee_id for card in cards.values()},
    )
    customer_names = _customer_names(db, {proposal.customer_website_id})
    customer = db.get(CustomerWebsite, proposal.customer_website_id)
    form = customer.form_of_address if customer is not None else None
    done = done_keys(db, proposal, items)
    page_ids: dict[str, dict[str, str]] = {}
    return ProposalDetail(
        **_summary_fields(proposal, customer_names, user_names, items, today_local(now)),
        intro=proposal.intro or "",
        share_token=proposal.share_token,
        submitted_name=proposal.submitted_name,
        error_message=proposal.error_message,
        warning=proposal.warning,
        updated_at=as_utc(proposal.updated_at) or datetime.now(timezone.utc),
        form_of_address=form if form in ("je", "u") else "je",
        items=[to_item(db, item, cards.get(item.work_item_id) if item.work_item_id else None, user_names,
                       round_of(proposal.round), done, page_ids)
               for item in items],
        rounds=to_rounds(proposal),
    )


# --- openbaar -----------------------------------------------------------------------


def prepared_by(email: str | None) -> str | None:
    """Deel van het e-mailadres vóór de @, met hoofdletter."""
    name = display_name(email)
    return name[:1].upper() + name[1:] if name else None


def _item_outcome(item: ProposalItemRow) -> str | None:
    if item.choice == "vraag":
        return _resolution(item.resolution)
    return item.choice if item.choice in RESOLUTIONS else None


def to_public_item(
    item: ProposalItemRow,
    proposal_round: int = 1,
    card_status: str | None = None,
    done: set[str] | None = None,
) -> PublicProposalItem:
    locked = round_of(item.round) < proposal_round
    return PublicProposalItem(
        id=item.id,
        position=int(item.position or 0),
        category=category_of(item.category),
        category_label=category_label(item.category),
        title=item.title or "",
        description=item.description or "",
        current_text=item.current_text or "",
        proposed_text=item.proposed_text or "",
        impact=item.impact or "",
        choice=_choice(item.choice),
        comment=item.comment,
        points=_public_points(item, proposal_round, done),
        outcome=_item_outcome(item),
        round=round_of(item.round),
        locked=locked,
        done=locked and not clean_points(item.points) and card_status == "done",
    )


def _public_points(
    item: ProposalItemRow, proposal_round: int = 1, done: set[str] | None = None,
) -> list[PublicProposalPoint] | None:
    points = clean_points(item.points)
    if not points:
        return None
    choices = point_choices_of(item)
    result: list[PublicProposalPoint] = []
    for point in points:
        entry = choices.get(point["key"])
        number = point_round(point)
        locked = number < proposal_round
        result.append(PublicProposalPoint(
            key=point["key"], label=point["label"], current_text=point["current_text"],
            proposed_text=point["proposed_text"], approach=point["approach"],
            choice=(entry or {}).get("choice"), comment=(entry or {}).get("comment"),
            outcome=point_outcome(entry), round=number, locked=locked,
            done=locked and point["key"] in (done or set()),
        ))
    return result


def to_public_choice(item: ProposalItemRow) -> PublicChoiceOut:
    """Antwoord na het opslaan van een keuze (onderdeel of punt)."""
    points = clean_points(item.points)
    choices = point_choices_of(item) if points else {}
    return PublicChoiceOut(
        id=item.id,
        choice=_choice(item.choice),
        comment=item.comment,
        chosen_at=as_utc(item.chosen_at),
        points=[PublicPointChoice(key=point["key"], choice=(choices.get(point["key"]) or {}).get("choice"),
                                  comment=(choices.get(point["key"]) or {}).get("comment"))
                for point in points] if points else None,
    )


def to_public(db: Session, proposal: Proposal) -> PublicProposal:
    customer = db.get(CustomerWebsite, proposal.customer_website_id)
    user = db.get(User, proposal.created_by) if proposal.created_by else None
    form = customer.form_of_address if customer is not None else None
    items = load_items(db, proposal.id)
    number = round_of(proposal.round)
    card_ids = sorted({item.work_item_id for item in items if item.work_item_id}) if number > 1 else []
    statuses = dict(db.query(WorkItem.id, WorkItem.status).filter(WorkItem.id.in_(card_ids)).all()) if card_ids else {}
    done = done_keys(db, proposal, items)
    return PublicProposal(
        customer_name=(customer.name or "") if customer is not None else "",
        form_of_address=form if form in ("je", "u") else "je",
        prepared_by=prepared_by(user.email if user is not None else None),
        created_on=today_local(as_utc(proposal.created_at)),
        reply_by=proposal.reply_by,
        intro=proposal.intro or "",
        state="submitted" if proposal.status == STATUS_ANSWERED else "open",
        submitted_at=as_utc(proposal.submitted_at),
        submitted_name=proposal.submitted_name,
        items=[to_public_item(item, number, statuses.get(item.work_item_id), done) for item in items],
        round=number,
        rounds=to_rounds(proposal),
    )
