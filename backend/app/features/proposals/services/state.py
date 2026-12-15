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
- Punten (alleen bij een paginakaart, bron `site_changes`): het onderdeel kiest welke punten van
  de kaart erin gaan (`ProposalItem.point_keys`; leeg = de scope van de kaart, anders alle
  punten) en de kaart krijgt dezelfde scope (`WorkItem.scope_keys`). `points` is de tekst per
  gekozen punt `{key, label, current_text, proposed_text, approach}`.
- Keuze per punt: heeft een onderdeel `points` (een **paginaonderdeel**), dan kiest de klant per
  punt (`ProposalItem.point_choices`). De velden `choice`, `comment`, `chosen_at`, `resolution`,
  `resolved_by` en `resolved_at` van het onderdeel zijn dan een samenvatting (`summary_values`):
  een punt met vraag → `vraag`; anders minstens één akkoord → `akkoord`; anders `niet_akkoord`;
  zolang niet elk punt een keuze heeft → geen keuze. Zo blijven tellers, open onderdelen en
  "te laat" werken zoals bij een gewoon onderdeel. Na het versturen (of na het afhandelen van de
  laatste vraag) gaat de kaart met de akkoordpunten als scope naar Te doen (`settle_page_item`);
  zonder akkoordpunt terug naar Kans.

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
from app.features.work_queue.services.types import (
    SOURCE_SITE_CHANGES,
    STATUS_KANS,
    STATUS_TODO,
    STATUS_VOORSTEL,
)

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
# Punten per onderdeel (paginakaart): hooguit zoveel, met deze grenzen per veld.
MAX_POINTS = 20
POINT_LABEL_MAX = 150
POINT_TEXT_MAX = 1000
POINT_TEXT_FIELDS: tuple[str, ...] = ("label", "current_text", "proposed_text", "approach")
POINT_FIELD_LIMITS: dict[str, int] = {
    "label": POINT_LABEL_MAX,
    "current_text": POINT_TEXT_MAX,
    "proposed_text": POINT_TEXT_MAX,
    "approach": POINT_TEXT_MAX,
}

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


# --- punten (paginakaart) ----------------------------------------------------------


def is_page_card(card: WorkItem | None) -> bool:
    """Of de kaart een paginakaart is (bron site_changes): alleen daar kies je punten."""
    return card is not None and card.source == SOURCE_SITE_CHANGES


def card_point_keys(card: WorkItem) -> list[str]:
    """De itemsleutels op de kaart, in de volgorde van de momentopname."""
    keys = [str(item.get("key")) for item in (card.items or []) if isinstance(item, dict) and item.get("key")]
    return list(dict.fromkeys(keys))


def _key_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(str(key) for key in value if key))


def effective_point_keys(item: ProposalItem, card: WorkItem | None) -> list[str] | None:
    """De gekozen punten van een onderdeel: `point_keys`, anders de scope van de kaart, anders
    alle punten van de kaart. None als de kaart geen paginakaart is (of weg is)."""
    if not is_page_card(card):
        return None
    return _key_list(item.point_keys) or _key_list(card.scope_keys) or card_point_keys(card)


def clean_points(value: Any) -> list[dict[str, str]] | None:
    """`ProposalItem.points` als lijst dicts met de vaste velden; None als er niets staat."""
    if not isinstance(value, list):
        return None
    result: list[dict[str, str]] = []
    for point in value:
        if not isinstance(point, dict) or not point.get("key"):
            continue
        result.append({"key": str(point["key"]),
                       **{name: str(point.get(name) or "") for name in POINT_TEXT_FIELDS}})
    return result


def points_changed(item: ProposalItem, card: WorkItem | None) -> bool:
    """De keuze wijkt af van de punten waar de tekst over gaat (dan "Je keuze is gewijzigd")."""
    keys = effective_point_keys(item, card)
    points = clean_points(item.points)
    if keys is None or points is None:
        return False
    return set(keys) != {point["key"] for point in points}


# --- keuze per punt (paginaonderdeel) ----------------------------------------------

# Velden die de klant (of een wijziging van de medewerker) wist: keuze van het onderdeel en per punt.
CLEARED_CHOICE_VALUES: dict[str, Any] = {"choice": None, "comment": None, "chosen_at": None, "point_choices": None}


def item_point_keys(item: ProposalItem) -> list[str] | None:
    """De punten waarover de klant kiest (de sleutels in `points`, in volgorde); None als het
    onderdeel geen punten heeft (dan kiest de klant één keer voor het hele onderdeel)."""
    points = clean_points(item.points)
    if not points:
        return None
    return list(dict.fromkeys(point["key"] for point in points))


def is_page_item(item: ProposalItem) -> bool:
    """Of de klant bij dit onderdeel per punt kiest."""
    return item_point_keys(item) is not None


def _text_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def point_choices_of(item: ProposalItem) -> dict[str, dict[str, Any]]:
    """Keuzes per punt, alleen voor punten in `points` en met een geldige keuze (nieuwe dicts).
    Velden: `choice`, `comment`, `chosen_at`, `resolution` (alleen bij een vraag), `resolved_at`."""
    raw = item.point_choices if isinstance(item.point_choices, dict) else {}
    result: dict[str, dict[str, Any]] = {}
    for key in item_point_keys(item) or []:
        entry = raw.get(key)
        if not isinstance(entry, dict) or entry.get("choice") not in CHOICES:
            continue
        choice = entry["choice"]
        resolution = entry.get("resolution") if choice == CHOICE_VRAAG else None
        resolution = resolution if resolution in RESOLUTIONS else None
        result[key] = {
            "choice": choice,
            "comment": _text_or_none(entry.get("comment")),
            "chosen_at": _text_or_none(entry.get("chosen_at")),
            "resolution": resolution,
            "resolved_at": _text_or_none(entry.get("resolved_at")) if resolution else None,
        }
    return result


def point_outcome(entry: dict[str, Any] | None) -> str | None:
    """akkoord of niet_akkoord na keuze (en afhandeling van een vraag); None = nog niet bekend."""
    if entry is None:
        return None
    if entry["choice"] == CHOICE_VRAAG:
        return entry["resolution"]
    return entry["choice"]


def accepted_point_keys(item: ProposalItem) -> list[str]:
    """De punten met uitkomst akkoord, in de volgorde van `points`."""
    choices = point_choices_of(item)
    return [key for key in item_point_keys(item) or [] if point_outcome(choices.get(key)) == CHOICE_AKKOORD]


def open_question_keys(item: ProposalItem) -> list[str]:
    """De punten met een vraag die nog niet is afgehandeld."""
    return [key for key, entry in point_choices_of(item).items()
            if entry["choice"] == CHOICE_VRAAG and entry["resolution"] is None]


def points_comment(item: ProposalItem, choices: dict[str, dict[str, Any]] | None = None,
                   *, separator: str = "\n") -> str | None:
    """De opmerkingen per punt als één tekst ("Titel in Google: Waarom?"); None zonder opmerking."""
    choices = point_choices_of(item) if choices is None else choices
    labels = {point["key"]: one_line(point["label"]) for point in clean_points(item.points) or []}
    parts = [f"{labels.get(key) or 'Punt'}: {entry['comment'].strip()}"
             for key in item_point_keys(item) or []
             if (entry := choices.get(key)) and entry.get("comment")]
    return separator.join(parts) or None


def summary_choice(keys: list[str], choices: dict[str, dict[str, Any]]) -> str | None:
    """De keuze van het onderdeel uit de keuzes per punt (zie de module-uitleg)."""
    picked = [choices[key]["choice"] for key in keys if key in choices]
    if not keys or len(picked) < len(keys):
        return None
    if CHOICE_VRAAG in picked:
        return CHOICE_VRAAG
    return CHOICE_AKKOORD if CHOICE_AKKOORD in picked else CHOICE_NIET_AKKOORD


def point_choice_values(
    item: ProposalItem,
    keys: Iterable[str],
    choice: str | None,
    comment: str | None,
    *,
    now: datetime,
) -> dict[str, Any]:
    """Kolomwaarden na een keuze van de klant voor deze punten (`choice` None wist de keuze):
    `point_choices` plus de samenvatting op het onderdeel. Wijzigt het onderdeel niet."""
    point_keys = item_point_keys(item) or []
    choices = point_choices_of(item)
    for key in keys:
        if choice is None:
            choices.pop(key, None)
        else:
            choices[key] = {"choice": choice, "comment": comment, "chosen_at": now.isoformat(),
                            "resolution": None, "resolved_at": None}
    summary = summary_choice(point_keys, choices)
    return {
        "point_choices": choices or None,
        "choice": summary,
        "comment": points_comment(item, choices),
        "chosen_at": now if summary is not None else None,
    }


def resolve_points(
    item: ProposalItem,
    keys: Iterable[str],
    resolution: str,
    *,
    user_id: str,
    now: datetime,
) -> bool:
    """Legt de afhandeling van deze open vragen vast (alleen punten met een vraag zonder
    afhandeling tellen). True als daarmee alle vragen van het onderdeel zijn afgehandeld; dan
    staan ook `resolution` (akkoord als er minstens één punt akkoord is), `resolved_by` en
    `resolved_at` van het onderdeel. Wijzigt het onderdeel, commit niet."""
    choices = point_choices_of(item)
    for key in keys:
        entry = choices.get(key)
        if entry is not None and entry["choice"] == CHOICE_VRAAG and entry["resolution"] is None:
            entry["resolution"] = resolution
            entry["resolved_at"] = now.isoformat()
    item.point_choices = choices or None
    if any(entry["choice"] == CHOICE_VRAAG and entry["resolution"] is None for entry in choices.values()):
        return False
    accepted = any(point_outcome(entry) == CHOICE_AKKOORD for entry in choices.values())
    item.resolution = CHOICE_AKKOORD if accepted else CHOICE_NIET_AKKOORD
    item.resolved_by = user_id
    item.resolved_at = now
    return True


def settle_page_item(
    db: Session,
    item: ProposalItem,
    rejected_note: str | None,
    *,
    user_id: str,
    now: datetime,
) -> bool:
    """De kaart van een paginaonderdeel uit het voorstel, als elk punt een uitkomst heeft: met
    akkoordpunten naar Te doen met precies die punten als scope (de rest komt na Klaar terug als
    kans), anders naar Kans met `rejected_note`. Doet niets (False) zolang er een open vraag is
    of de kaart niet meer In voorstel staat."""
    keys = item_point_keys(item) or []
    choices = point_choices_of(item)
    if not keys or any(point_outcome(choices.get(key)) is None for key in keys):
        return False
    accepted = accepted_point_keys(item)
    if accepted:
        return move_from_proposal(db, item.work_item_id, STATUS_TODO, None, user_id=user_id, now=now,
                                  scope_keys=accepted)
    return move_from_proposal(db, item.work_item_id, STATUS_KANS, rejected_note, user_id=user_id, now=now)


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
    scope_keys: list[str] | None = None,
) -> bool:
    """De enige weg waarlangs een kaart uit een voorstel verschuift.

    Doet niets (False) als de kaart ontbreekt of niet (meer) In voorstel staat. Anders komt
    `note_line` achter de notitie en gaat de kaart naar `target` (Kans of Te doen) via
    `actions.update_card`: open → open, zonder bron en zonder terugzetten vanaf Klaar. Naar Kans
    wist `update_card` de scope van de kaart (alle punten zijn weer een kans); naar Te doen
    blijft de scope staan (alleen de gekozen punten), of wordt hij `scope_keys` als die is
    meegegeven (de punten waarmee de klant akkoord ging).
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
    if scope_keys and target == STATUS_TODO:
        card.scope_keys = list(scope_keys)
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
    items: dict[str, dict[str, Any]],
    warning: str | None = None,
    ai_usage: Any = None,
    model: str | None = None,
    only_ids: Iterable[str] | None = None,
) -> bool:
    """Schrijft het resultaat weg en zet het voorstel op `concept`, alleen als het nog
    `writing` is (één voorwaardelijke update, rowcount 1). False = niets weggeschreven (het
    voorstel is intussen weg, mislukt verklaard of opnieuw gestart).

    `items` is onderdeel-id → velden uit `ITEM_TEXT_FIELDS` plus eventueel `points` (lijst per
    punt, alleen bij een paginakaart); ontbrekende velden blijven staan, onbekende onderdelen
    worden overgeslagen. Keuzes van de klant worden gewist. Met `only_ids` (één onderdeel
    opnieuw schrijven) blijven de inleiding en de andere onderdelen (ook hun keuzes) staan.
    Commit niet.
    """
    values: dict[str, Any] = {
        "status": STATUS_CONCEPT,
        "warning": warning,
        "error_message": None,
        "ai_usage": ai_usage,
        "model": model,
        "updated_at": now,
    }
    if only_ids is None:
        values["intro"] = intro or ""
    count = (
        db.query(Proposal)
        .filter(Proposal.id == proposal_id, Proposal.status == STATUS_WRITING)
        .update(values, synchronize_session=False)
    )
    if count != 1:
        return False
    query = db.query(ProposalItem).filter(ProposalItem.proposal_id == proposal_id)
    if only_ids is not None:
        query = query.filter(ProposalItem.id.in_(sorted(set(only_ids))))
    for item in query.all():
        fields = items.get(item.id) or {}
        for name in ITEM_TEXT_FIELDS:
            if name in fields and fields[name] is not None:
                setattr(item, name, str(fields[name]))
        if fields.get("points") is not None:
            item.points = clean_points(fields["points"])
        item.choice = None
        item.comment = None
        item.chosen_at = None
        item.point_choices = None
        item.updated_at = now
    db.flush()
    return True


def abort_partial_writing(db: Session, proposal_id: str, message: str, *, now: datetime) -> bool:
    """Opnieuw schrijven van losse onderdelen mislukt: terug naar `concept` (de bestaande
    teksten blijven staan) met de melding bovenaan de waarschuwing; alleen als het voorstel nog
    `writing` is. Commit niet."""
    proposal = db.query(Proposal).filter(Proposal.id == proposal_id).populate_existing().first()
    if proposal is None or proposal.status != STATUS_WRITING:
        return False
    warning = "\n".join(part for part in (message, proposal.warning or "") if part) or None
    count = (
        db.query(Proposal)
        .filter(Proposal.id == proposal_id, Proposal.status == STATUS_WRITING)
        .update({"status": STATUS_CONCEPT, "warning": warning, "updated_at": now}, synchronize_session=False)
    )
    return count == 1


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
