"""Statusregels van de voorstellen (akkoordlijst): pure functies die niet committen.

De router (en de taak die de teksten schrijft) commit, en draait bij een fout alles terug
voordat hij antwoordt.

Begrippen:
- Voorstelstatus: writing | concept | shared | answered | failed.
- Een onderdeel is **open** als zijn voorstel writing, concept, shared of failed is, of
  answered met keuze `vraag` zonder `resolved_at`. Een kaart zit in hooguit één open onderdeel.
- Een kaart verschuift uit een voorstel alleen via `move_from_proposal`, en alleen als hij op
  dat moment nog In voorstel staat. Dat is altijd "open → open" (`actions.update_card`): de
  bron wordt niet aangeroepen en het terugzetten vanaf Klaar (`_reopen`) wordt nooit geraakt.

Deze module importeert uit `work_queue` alleen `cards` en `types` bovenaan (`actions` lui), zodat
`work_queue` hem zelf kan importeren zonder kringverwijzing.

Fouten: `ProposalError` met een HTTP-status (404, 409, 422) en een platte Nederlandse zin.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.db.models import Proposal, ProposalItem, WorkItem
from app.features.launch_checklist.services.scan_recovery import as_utc, is_older_than
from app.features.monthly_report.services.periods import today_local
from app.features.work_queue.services.cards import position_between
from app.features.work_queue.services.types import STATUS_KANS, STATUS_TODO, STATUS_VOORSTEL

# --- begrippen ----------------------------------------------------------------------

STATUS_WRITING = "writing"
STATUS_CONCEPT = "concept"
STATUS_SHARED = "shared"
STATUS_ANSWERED = "answered"
STATUS_FAILED = "failed"
PROPOSAL_STATUSES: tuple[str, ...] = (
    STATUS_WRITING, STATUS_CONCEPT, STATUS_SHARED, STATUS_ANSWERED, STATUS_FAILED,
)
# In deze statussen zijn alle onderdelen open.
OPEN_PROPOSAL_STATUSES: tuple[str, ...] = (STATUS_WRITING, STATUS_CONCEPT, STATUS_SHARED, STATUS_FAILED)

CHOICE_AKKOORD = "akkoord"
CHOICE_NIET_AKKOORD = "niet_akkoord"
CHOICE_VRAAG = "vraag"
CHOICES: tuple[str, ...] = (CHOICE_AKKOORD, CHOICE_NIET_AKKOORD, CHOICE_VRAAG)
RESOLUTIONS: tuple[str, ...] = (CHOICE_AKKOORD, CHOICE_NIET_AKKOORD)

MAX_CARDS = 20
# Grenzen (tekens).
TITLE_MAX = 200
TEXT_MAX = 2000
IMPACT_MAX = 500
NAME_MAX = 120

# Werkdagen tussen delen en de standaard reactiedatum.
DEFAULT_REPLY_WORKDAYS = 7
# De taak heeft een harde limiet van een paar minuten; daarna loopt er zeker niets meer.
STALE_WRITING_AFTER = timedelta(minutes=15)

MONTH_SHORT: tuple[str, ...] = (
    "jan", "feb", "mrt", "apr", "mei", "jun", "jul", "aug", "sep", "okt", "nov", "dec",
)

MESSAGES: dict[str, str] = {
    "stale": "Het schrijven van het voorstel is onderbroken (bijvoorbeeld door een herstart van de "
             "server). Laat het opnieuw schrijven.",
    "claim": "Een of meer kaarten staan niet meer in Kans of zitten al in een voorstel. Ververs het bord.",
}


class ProposalError(Exception):
    """Ongeldig verzoek of verkeerde stand (404, 409 of 422) met een platte Nederlandse zin."""

    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def is_item_open(proposal_status: str, item: ProposalItem) -> bool:
    """Of een onderdeel open is (zie de module-uitleg)."""
    if proposal_status in OPEN_PROPOSAL_STATUSES:
        return True
    return proposal_status == STATUS_ANSWERED and item.choice == CHOICE_VRAAG and item.resolved_at is None


def open_item_clause() -> Any:
    """SQL-voorwaarde voor een open onderdeel; vraagt om een join van `ProposalItem` met `Proposal`."""
    return or_(
        Proposal.status.in_(OPEN_PROPOSAL_STATUSES),
        and_(
            Proposal.status == STATUS_ANSWERED,
            ProposalItem.choice == CHOICE_VRAAG,
            ProposalItem.resolved_at.is_(None),
        ),
    )


def cards_in_open_items(db: Session, card_ids: Iterable[str]) -> set[str]:
    """Welke van deze kaart-ids in een open onderdeel zitten."""
    wanted = sorted({card_id for card_id in card_ids if card_id})
    if not wanted:
        return set()
    rows = (
        db.query(ProposalItem.work_item_id)
        .join(Proposal, Proposal.id == ProposalItem.proposal_id)
        .filter(ProposalItem.work_item_id.in_(wanted), open_item_clause())
        .all()
    )
    return {row[0] for row in rows}


def open_items_by_card(db: Session, card_ids: Iterable[str]) -> dict[str, tuple[Proposal, ProposalItem]]:
    """Kaart-id → (voorstel, open onderdeel), voor de kaarten die in een open onderdeel zitten.
    Eén query; bedoeld voor het bord (veld `proposal` per kaart)."""
    wanted = sorted({card_id for card_id in card_ids if card_id})
    if not wanted:
        return {}
    rows = (
        db.query(Proposal, ProposalItem)
        .join(ProposalItem, ProposalItem.proposal_id == Proposal.id)
        .filter(ProposalItem.work_item_id.in_(wanted), open_item_clause())
        .order_by(Proposal.created_at)
        .all()
    )
    # Hooguit één per kaart; bij een onverwacht dubbele telt het nieuwste voorstel.
    return {item.work_item_id: (proposal, item) for proposal, item in rows}


# --- tellers ------------------------------------------------------------------------


@dataclass
class Counts:
    total: int = 0
    akkoord: int = 0
    niet_akkoord: int = 0
    vraag: int = 0
    pending: int = 0
    open_questions: int = 0

    def as_dict(self) -> dict[str, int]:
        return dict(self.__dict__)


def counts_of(items: Iterable[Any]) -> Counts:
    """Tellers over onderdelen (alles met `choice` en `resolved_at`)."""
    counts = Counts()
    for item in items:
        counts.total += 1
        if item.choice == CHOICE_AKKOORD:
            counts.akkoord += 1
        elif item.choice == CHOICE_NIET_AKKOORD:
            counts.niet_akkoord += 1
        elif item.choice == CHOICE_VRAAG:
            counts.vraag += 1
            if item.resolved_at is None:
                counts.open_questions += 1
        else:
            counts.pending += 1
    return counts


def is_overdue(proposal: Proposal, today: date | None = None) -> bool:
    """Gedeeld en de reactiedatum ligt vóór vandaag (Europe/Amsterdam)."""
    if proposal.status != STATUS_SHARED or proposal.reply_by is None:
        return False
    return proposal.reply_by < (today or today_local())


# --- datums -------------------------------------------------------------------------


def add_workdays(start: date, workdays: int) -> date:
    """`start` plus een aantal werkdagen; zaterdag en zondag tellen niet mee."""
    current = start
    remaining = workdays
    while remaining > 0:
        current += timedelta(days=1)
        if current.weekday() < 5:
            remaining -= 1
    return current


def default_reply_by(now: datetime | None = None) -> date:
    """Standaard reactiedatum: vandaag (Europe/Amsterdam) plus 7 werkdagen."""
    return add_workdays(today_local(now), DEFAULT_REPLY_WORKDAYS)


def short_date(value: datetime | date | None) -> str:
    """Korte Nederlandse datum, bijvoorbeeld "9 dec" (tijdstippen in Europe/Amsterdam)."""
    if value is None:
        return ""
    day = today_local(as_utc(value)) if isinstance(value, datetime) else value
    return f"{day.day} {MONTH_SHORT[day.month - 1]}"


def one_line(value: Any) -> str:
    """Tekst op één regel, zonder dubbele spaties."""
    return " ".join(str(value or "").split())


def note_line_rejected(proposal: Proposal, name: str, comment: str | None) -> str:
    """Notitieregel bij Niet akkoord van de klant."""
    head = f"Klant niet akkoord (voorstel {short_date(proposal.created_at)}, {one_line(name)})"
    text = one_line(comment)
    return f"{head}: {text}" if text else f"{head}."


def note_line_resolved_rejected(proposal: Proposal, user_name: str) -> str:
    """Notitieregel bij Niet akkoord na contact over een Vraag."""
    return f"Niet akkoord na contact (voorstel {short_date(proposal.created_at)}, vastgelegd door {user_name})."


# --- kaarten claimen en verplaatsen -------------------------------------------------


def claim_cards(db: Session, customer_id: str, card_ids: list[str], *, now: datetime) -> list[WorkItem]:
    """Zet de kaarten met één voorwaardelijke update van Kans naar In voorstel (zelfde klant).

    Worden er minder rijen geraakt dan gevraagd (kaart weg, andere klant, niet meer in Kans of
    net door een ander geclaimd), dan `ProposalError(409)`; de aanroeper draait terug. Daarna
    krijgt elke kaart, in de volgorde van `card_ids`, een plek onderaan de kolom In voorstel.
    `active_key` blijft ongemoeid: kans en voorstel zijn allebei open.
    """
    ids = list(dict.fromkeys(card_ids))
    count = (
        db.query(WorkItem)
        .filter(
            WorkItem.id.in_(ids),
            WorkItem.customer_website_id == customer_id,
            WorkItem.status == STATUS_KANS,
        )
        .update({"status": STATUS_VOORSTEL, "updated_at": now}, synchronize_session=False)
    )
    if count != len(ids):
        raise ProposalError(409, MESSAGES["claim"])
    cards = {
        card.id: card
        for card in db.query(WorkItem).filter(WorkItem.id.in_(ids)).populate_existing().all()
    }
    ordered = [cards[card_id] for card_id in ids]
    for card in ordered:
        card.position = position_between(db, STATUS_VOORSTEL, None, None, exclude_id=card.id)
        card.updated_at = now
        db.flush()
    return ordered


def append_note(existing: str | None, line: str) -> str:
    """Regel achter de bestaande notitie: bestaande tekst, lege regel, nieuwe regel."""
    current = (existing or "").rstrip()
    return f"{current}\n\n{line}" if current else line


def move_from_proposal(
    db: Session,
    card_id: str | None,
    target: str,
    note_line: str | None,
    *,
    user_id: str,
    now: datetime,
) -> bool:
    """De enige weg waarlangs een kaart uit een voorstel verschuift.

    Doet niets (False) als de kaart ontbreekt of niet (meer) In voorstel staat. Anders komt
    `note_line` achter de notitie en gaat de kaart naar `target` (Kans of Te doen) via
    `actions.update_card`: open → open, zonder bron en zonder terugzetten vanaf Klaar.
    """
    if target not in (STATUS_KANS, STATUS_TODO):
        raise ValueError(f"Geen doel voor een kaart uit een voorstel: {target}")
    if not card_id:
        return False
    card = (
        db.query(WorkItem)
        .filter(WorkItem.id == card_id)
        .populate_existing()
        .with_for_update()
        .first()
    )
    if card is None or card.status != STATUS_VOORSTEL:
        return False
    # Lui geïmporteerd: `work_queue` gebruikt deze module zelf (bord, kaart verwijderen).
    from app.features.work_queue.services.actions import CardChanges, update_card

    if note_line:
        card.note = append_note(card.note, note_line)
    update_card(db, card, CardChanges(fields={"status"}, status=target), user_id=user_id, now=now)
    return True


# --- schrijven (door de taak) -------------------------------------------------------


def recover_stale_writing(db: Session, proposal: Proposal | None, *, now: datetime) -> bool:
    """Zet een voorstel dat langer dan `STALE_WRITING_AFTER` zonder levensteken op `writing`
    staat op `failed`, met een melding. True als dat gebeurd is; commit niet."""
    if proposal is None or proposal.status != STATUS_WRITING:
        return False
    if not is_older_than(proposal.updated_at, STALE_WRITING_AFTER, now=now):
        return False
    count = (
        db.query(Proposal)
        .filter(Proposal.id == proposal.id, Proposal.status == STATUS_WRITING)
        .update(
            {"status": STATUS_FAILED, "error_message": MESSAGES["stale"], "updated_at": now},
            synchronize_session=False,
        )
    )
    if count == 1:
        proposal.status = STATUS_FAILED
        proposal.error_message = MESSAGES["stale"]
        proposal.updated_at = now
    return count == 1


def touch_writing(db: Session, proposal_id: str, *, now: datetime) -> bool:
    """Levensteken van de taak: `updated_at` = nu, alleen zolang het voorstel `writing` is.
    False als het voorstel intussen weg is of een andere status heeft (dan stoppen)."""
    count = (
        db.query(Proposal)
        .filter(Proposal.id == proposal_id, Proposal.status == STATUS_WRITING)
        .update({"updated_at": now}, synchronize_session=False)
    )
    return count == 1


ITEM_TEXT_FIELDS: tuple[str, ...] = ("title", "description", "current_text", "proposed_text", "impact")


def finish_writing(
    db: Session,
    proposal_id: str,
    *,
    now: datetime,
    intro: str,
    items: dict[str, dict[str, str]],
    warning: str | None = None,
    ai_usage: Any = None,
    model: str | None = None,
) -> bool:
    """Schrijft het resultaat weg en zet het voorstel op `concept`, alleen als het nog
    `writing` is (één voorwaardelijke update, rowcount 1). False = niets weggeschreven (het
    voorstel is intussen weg, mislukt verklaard of opnieuw gestart).

    `items` is onderdeel-id → velden uit `ITEM_TEXT_FIELDS` (ontbrekende velden blijven staan,
    onbekende onderdelen worden overgeslagen). Keuzes van de klant worden gewist. Commit niet.
    """
    count = (
        db.query(Proposal)
        .filter(Proposal.id == proposal_id, Proposal.status == STATUS_WRITING)
        .update(
            {
                "status": STATUS_CONCEPT,
                "intro": intro or "",
                "warning": warning,
                "error_message": None,
                "ai_usage": ai_usage,
                "model": model,
                "updated_at": now,
            },
            synchronize_session=False,
        )
    )
    if count != 1:
        return False
    for item in db.query(ProposalItem).filter(ProposalItem.proposal_id == proposal_id).all():
        fields = items.get(item.id) or {}
        for name in ITEM_TEXT_FIELDS:
            if name in fields and fields[name] is not None:
                setattr(item, name, str(fields[name]))
        item.choice = None
        item.comment = None
        item.chosen_at = None
        item.updated_at = now
    db.flush()
    return True


def fail_writing(db: Session, proposal_id: str, message: str, *, now: datetime) -> bool:
    """Zet het voorstel op `failed` met `error_message`, alleen als het nog `writing` is."""
    count = (
        db.query(Proposal)
        .filter(Proposal.id == proposal_id, Proposal.status == STATUS_WRITING)
        .update(
            {"status": STATUS_FAILED, "error_message": message, "updated_at": now},
            synchronize_session=False,
        )
    )
    return count == 1


# --- voorwaardelijke statuswissels --------------------------------------------------


def guard_status(db: Session, proposal_id: str, allowed: Iterable[str], *, now: datetime, message: str) -> None:
    """Werkt `updated_at` bij als het voorstel een van de `allowed` statussen heeft (één
    voorwaardelijke update, die in Postgres de rij vastzet tot de commit); anders 409."""
    count = (
        db.query(Proposal)
        .filter(Proposal.id == proposal_id, Proposal.status.in_(tuple(allowed)))
        .update({"updated_at": now}, synchronize_session=False)
    )
    if count != 1:
        raise ProposalError(409, message)


def set_status(
    db: Session,
    proposal_id: str,
    allowed: Iterable[str],
    values: dict[str, Any],
    *,
    now: datetime,
    message: str,
) -> None:
    """Voorwaardelijke statuswissel: alleen vanaf een van de `allowed` statussen; anders 409."""
    count = (
        db.query(Proposal)
        .filter(Proposal.id == proposal_id, Proposal.status.in_(tuple(allowed)))
        .update({**values, "updated_at": now}, synchronize_session=False)
    )
    if count != 1:
        raise ProposalError(409, message)


def proposal_ids_for_token(token: str) -> Any:
    """Subquery: id van het gedeelde voorstel bij dit token (alleen status `shared`)."""
    return select(Proposal.id).where(Proposal.share_token == token, Proposal.status == STATUS_SHARED)
