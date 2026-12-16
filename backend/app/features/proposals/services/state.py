"""Statusregels van de voorstellen (akkoordlijst): pure functies die niet committen.

De router (en de taak die de teksten schrijft) commit, en draait bij een fout alles terug
voordat hij antwoordt.

Begrippen:
- Voorstelstatus: writing | concept | shared | answered | failed.
- Ronde (`Proposal.round`, standaard 1): na een akkoord kan het voorstel worden aangevuld
  ("Punten toevoegen"); de ronde gaat dan +1 en de vorige ronde komt in `Proposal.rounds`. Een
  onderdeel (`ProposalItem.round`) en een punt (`round` in `points`, zonder: 1) uit een eerdere
  ronde liggen vast: de klant kiest er niet meer over en hun keuzes worden nooit gewist. Een
  onderdeel uit een eerdere ronde dat nieuwe punten krijgt, gaat zelf naar de nieuwe ronde; zijn
  oude punten blijven vast. De samenvatting op het onderdeel en de tellers gaan over de punten
  van de ronde van het onderdeel (`current_point_keys`). Uitzondering: een punt met uitkomst
  niet akkoord dat nog buiten de scope van de kaart valt (`rejected_point_keys`) kan opnieuw
  worden voorgelegd; het gaat dan naar de nieuwe ronde en alleen zijn keuze wordt gewist
  (`reopen_points`). De stand van vóór de aanvulling (`item_snapshot`, `reopened`) zet het bij
  intrekken terug.
- Een onderdeel is **open** als zijn voorstel writing, concept, shared of failed is en het
  onderdeel bij de huidige ronde hoort, of als het voorstel answered is en het onderdeel keuze
  `vraag` zonder `resolved_at` heeft. Een kaart zit in hooguit één open onderdeel.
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
  zonder akkoordpunt terug naar Kans. Akkoordpunten die open AI-voorstellen zijn, komen dan op
  Goedgekeurd in Aanpassingen (`approvals.approve_accepted_points`).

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
    STATUS_DOING,
    STATUS_KANS,
    STATUS_REVIEW,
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
# Punten per onderdeel (paginakaart): geen grens op het aantal; wel deze grenzen per veld.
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


def round_of(value: Any) -> int:
    """Een ronde als getal; leeg of ongeldig = 1."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 1
    return number if number >= 1 else 1


def is_item_locked(proposal: Proposal, item: ProposalItem) -> bool:
    """Het onderdeel hoort bij een eerdere ronde: niets meer te kiezen of te bewerken."""
    return round_of(item.round) < round_of(proposal.round)


def is_item_open(proposal: Proposal, item: ProposalItem) -> bool:
    """Of een onderdeel open is (zie de module-uitleg)."""
    if proposal.status in OPEN_PROPOSAL_STATUSES:
        return not is_item_locked(proposal, item)
    return proposal.status == STATUS_ANSWERED and item.choice == CHOICE_VRAAG and item.resolved_at is None


def open_item_clause() -> Any:
    """SQL-voorwaarde voor een open onderdeel; vraagt om een join van `ProposalItem` met `Proposal`."""
    return or_(
        and_(Proposal.status.in_(OPEN_PROPOSAL_STATUSES), ProposalItem.round >= Proposal.round),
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


def latest_items_by_card(db: Session, card_ids: Iterable[str]) -> dict[str, tuple[Proposal, ProposalItem]]:
    """Kaart-id → (voorstel, onderdeel) van het nieuwste voorstel waar de kaart in zit, in elke
    status (ook beantwoord). Eén query; voor de snelkoppeling op het bord (`last_proposal`)."""
    wanted = sorted({card_id for card_id in card_ids if card_id})
    if not wanted:
        return {}
    rows = (
        db.query(Proposal, ProposalItem)
        .join(ProposalItem, ProposalItem.proposal_id == Proposal.id)
        .filter(ProposalItem.work_item_id.in_(wanted))
        .order_by(Proposal.created_at, Proposal.id)
        .all()
    )
    # Oplopend gesorteerd: het nieuwste voorstel overschrijft de oudere.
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


def extension_number(proposal: Proposal) -> int:
    """Het nummer van de aanvulling in de huidige ronde, gelijk aan het rondenummer zoals in het
    dashboard ("Aanvulling 2" = ronde 2); 0 in ronde 1."""
    number = round_of(proposal.round)
    return number if number > 1 else 0


def _round_sent_on(proposal: Proposal, fallback: datetime | None = None) -> str:
    """Korte datum waarop de huidige ronde naar de klant ging (`shared_at`), anders het
    versturen door de klant (`submitted_at`) of `fallback`."""
    return short_date(proposal.shared_at or proposal.submitted_at or fallback)


def note_line_rejected(proposal: Proposal, name: str, comment: str | None, *, now: datetime | None = None) -> str:
    """Notitieregel bij Niet akkoord van de klant. In ronde 2 en later noemt hij de aanvulling
    en de datum waarop die ronde naar de klant ging (niet de aanmaakdatum van het voorstel)."""
    number = extension_number(proposal)
    if number > 0:
        head = f"Klant niet akkoord op aanvulling {number} ({_round_sent_on(proposal, now)}, {one_line(name)})"
    else:
        head = f"Klant niet akkoord (voorstel {short_date(proposal.created_at)}, {one_line(name)})"
    text = one_line(comment)
    return f"{head}: {text}" if text else f"{head}."


def note_line_resolved_rejected(proposal: Proposal, user_name: str, *, now: datetime | None = None) -> str:
    """Notitieregel bij Niet akkoord na contact over een Vraag (in ronde 2 en later met de
    aanvulling en de datum waarop die ronde naar de klant ging)."""
    number = extension_number(proposal)
    if number > 0:
        return (f"Niet akkoord na contact over aanvulling {number} ({_round_sent_on(proposal, now)}, "
                f"vastgelegd door {user_name}).")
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


def clean_points(value: Any) -> list[dict[str, Any]] | None:
    """`ProposalItem.points` als lijst dicts met de vaste velden; None als er niets staat. `round`
    blijft staan als het punt uit ronde 2 of later komt (zonder: ronde 1)."""
    if not isinstance(value, list):
        return None
    result: list[dict[str, Any]] = []
    for point in value:
        if not isinstance(point, dict) or not point.get("key"):
            continue
        cleaned: dict[str, Any] = {"key": str(point["key"]),
                                   **{name: str(point.get(name) or "") for name in POINT_TEXT_FIELDS}}
        if round_of(point.get("round")) > 1:
            cleaned["round"] = round_of(point.get("round"))
        result.append(cleaned)
    return result


def point_round(point: dict[str, Any]) -> int:
    """De ronde van een punt in `points` (zonder veld: 1)."""
    return round_of(point.get("round"))


def with_round(points: Iterable[dict[str, Any]], number: int) -> list[dict[str, Any]]:
    """De punten met `round` erop (ronde 1 blijft zonder veld)."""
    result: list[dict[str, Any]] = []
    for point in points:
        cleaned = {key: value for key, value in point.items() if key != "round"}
        if number > 1:
            cleaned["round"] = number
        result.append(cleaned)
    return result


def earlier_point_keys(item: ProposalItem) -> list[str]:
    """De punten uit een eerdere ronde dan die van het onderdeel (vast, in volgorde)."""
    number = round_of(item.round)
    keys = [point["key"] for point in clean_points(item.points) or [] if point_round(point) < number]
    return list(dict.fromkeys(keys))


def current_point_keys(item: ProposalItem) -> list[str]:
    """De punten in `points` uit de ronde van het onderdeel: daarover kiest de klant nu (in volgorde)."""
    number = round_of(item.round)
    keys = [point["key"] for point in clean_points(item.points) or [] if point_round(point) >= number]
    return list(dict.fromkeys(keys))


def keys_to_write(item: ProposalItem, card: WorkItem | None) -> list[str] | None:
    """De punten die Claude voor dit onderdeel schrijft: de gekozen punten zonder die uit een
    eerdere ronde. None als de kaart geen paginakaart is."""
    keys = effective_point_keys(item, card)
    if keys is None:
        return None
    earlier = set(earlier_point_keys(item))
    return [key for key in keys if key not in earlier]


def pending_keys(item: ProposalItem) -> list[str]:
    """De punten van de ronde van het onderdeel, ook als Claude ze nog niet schreef (in
    `point_keys`, nog niet in `points`)."""
    earlier = set(earlier_point_keys(item))
    keys = [*current_point_keys(item), *(key for key in _key_list(item.point_keys) if key not in earlier)]
    return list(dict.fromkeys(keys))


def points_changed(item: ProposalItem, card: WorkItem | None) -> bool:
    """De keuze wijkt af van de punten waar de tekst over gaat (dan "Je keuze is gewijzigd")."""
    keys = effective_point_keys(item, card)
    points = clean_points(item.points)
    if keys is None or points is None:
        return False
    return set(keys) != {point["key"] for point in points}


# --- keuze per punt (paginaonderdeel) ----------------------------------------------

# Velden die de klant (of een wijziging van de medewerker) wist: keuze van het onderdeel en per punt.
# Alleen voor een onderdeel zonder punten uit een eerdere ronde; gebruik anders `clear_choices`.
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


def accepted_point_keys(item: ProposalItem, *, current_only: bool = False) -> list[str]:
    """De punten met uitkomst akkoord, in de volgorde van `points`; met `current_only` alleen die
    uit de ronde van het onderdeel."""
    choices = point_choices_of(item)
    keys = current_point_keys(item) if current_only else item_point_keys(item) or []
    return [key for key in keys if point_outcome(choices.get(key)) == CHOICE_AKKOORD]


def open_question_keys(item: ProposalItem) -> list[str]:
    """De punten met een vraag die nog niet is afgehandeld."""
    return [key for key, entry in point_choices_of(item).items()
            if entry["choice"] == CHOICE_VRAAG and entry["resolution"] is None]


def points_comment(item: ProposalItem, choices: dict[str, dict[str, Any]] | None = None,
                   *, separator: str = "\n") -> str | None:
    """De opmerkingen per punt van de ronde van het onderdeel als één tekst ("Titel in Google:
    Waarom?"); None zonder opmerking."""
    choices = point_choices_of(item) if choices is None else choices
    labels = {point["key"]: one_line(point["label"]) for point in clean_points(item.points) or []}
    parts = [f"{labels.get(key) or 'Punt'}: {entry['comment'].strip()}"
             for key in current_point_keys(item)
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
    `point_choices` plus de samenvatting op het onderdeel (over de punten van de ronde van het
    onderdeel). Wijzigt het onderdeel niet."""
    point_keys = current_point_keys(item)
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
    accepted = any(point_outcome(choices.get(key)) == CHOICE_AKKOORD for key in current_point_keys(item))
    item.resolution = CHOICE_AKKOORD if accepted else CHOICE_NIET_AKKOORD
    item.resolved_by = user_id
    item.resolved_at = now
    return True


def clear_choices(item: ProposalItem, proposal_round: int, *, now: datetime | None = None) -> bool:
    """Wist de keuze van de klant (bij een bewerking, een andere keuze van punten of opnieuw
    schrijven): de samenvatting en de keuzes over de punten van de ronde van het onderdeel.
    Keuzes over punten uit een eerdere ronde blijven staan, en een onderdeel uit een eerdere
    ronde blijft helemaal ongemoeid (False). Wijzigt het onderdeel, commit niet."""
    if round_of(item.round) < round_of(proposal_round):
        return False
    earlier = set(earlier_point_keys(item))
    raw = item.point_choices if isinstance(item.point_choices, dict) else {}
    kept = {key: value for key, value in raw.items() if key in earlier}
    item.choice = None
    item.comment = None
    item.chosen_at = None
    item.point_choices = kept or None
    if now is not None:
        item.updated_at = now
    return True


# Een paginakaart in deze kolommen loopt al (Te doen, Bezig, Controle): een aanvulling vult de
# scope aan en de kaart blijft staan.
RUNNING_CARD_STATUSES: tuple[str, ...] = (STATUS_TODO, STATUS_DOING, STATUS_REVIEW)


def settle_page_item(
    db: Session,
    item: ProposalItem,
    rejected_note: str | None,
    *,
    user_id: str,
    now: datetime,
) -> bool:
    """De kaart van een paginaonderdeel uit het voorstel, als elk punt van de ronde van het
    onderdeel een uitkomst heeft. Doet niets (False) zolang er een open vraag is.

    - Kaart In voorstel: met akkoordpunten naar Te doen met precies die punten als scope (de rest
      komt na Klaar terug als kans), anders naar Kans met `rejected_note`.
    - Aanvulling (het onderdeel heeft punten uit een eerdere ronde) en de kaart loopt al (Te
      doen, Bezig, Controle): de akkoordpunten komen erbij in de scope, de kaart blijft in haar
      kolom, en bij niet-akkoordpunten komt `rejected_note` in de notitie (die punten blijven
      buiten de scope en komen na Klaar terug als kans).
    - Kaart op Klaar, verwijderd of weg: alleen goedkeuren; de sync maakt er zelf een kaart van.

    Akkoordpunten van deze ronde die open AI-voorstellen zijn, komen op Goedgekeurd in
    Aanpassingen met de tekst uit het voorstel (`approvals.approve_accepted_points`), ook als de
    kaart zelf niet (meer) In voorstel staat: de klant heeft akkoord gegeven."""
    keys = current_point_keys(item)
    choices = point_choices_of(item)
    if not keys or any(point_outcome(choices.get(key)) is None for key in keys):
        return False
    accepted = accepted_point_keys(item, current_only=True)
    if accepted:
        # Lui geïmporteerd: `approvals` importeert deze module.
        from app.features.proposals.services.approvals import approve_accepted_points

        proposal = db.get(Proposal, item.proposal_id)
        if proposal is not None:
            approve_accepted_points(db, proposal, item, user_id=user_id, now=now)
    if earlier_point_keys(item) and _extend_running_card(db, item.work_item_id, keys, accepted, rejected_note,
                                                         now=now):
        return True
    if accepted:
        return move_from_proposal(db, item.work_item_id, STATUS_TODO, None, user_id=user_id, now=now,
                                  scope_keys=accepted)
    return move_from_proposal(db, item.work_item_id, STATUS_KANS, rejected_note, user_id=user_id, now=now)


def _extend_running_card(
    db: Session,
    card_id: str | None,
    keys: list[str],
    accepted: list[str],
    rejected_note: str | None,
    *,
    now: datetime,
) -> bool:
    """Tweede werkwijze van `settle_page_item`: de kaart loopt al. False als de kaart ontbreekt
    of niet in een van de `RUNNING_CARD_STATUSES` staat (dan beslist de aanroeper)."""
    if not card_id:
        return False
    card = (
        db.query(WorkItem)
        .filter(WorkItem.id == card_id)
        .populate_existing()
        .with_for_update()
        .first()
    )
    if card is None or card.status not in RUNNING_CARD_STATUSES:
        return False
    rejected = [key for key in keys if key not in set(accepted)]
    scope = _key_list(card.scope_keys)
    if accepted:
        if scope:
            card.scope_keys = list(dict.fromkeys([*scope, *accepted]))
        else:
            # Zonder scope telt de hele kaart; de niet-akkoordpunten vallen erbuiten.
            card.scope_keys = [key for key in card_point_keys(card) if key not in set(rejected)] or None
    elif not scope and rejected:
        card.scope_keys = [key for key in card_point_keys(card) if key not in set(rejected)] or None
    if rejected and rejected_note:
        card.note = append_note(card.note, rejected_note)
    card.updated_at = now
    db.flush()
    return True


# --- rondes (voorstel aanvullen) --------------------------------------------------

# Velden van een onderdeel die bij een aanvulling opnieuw beginnen (en bij intrekken terugkomen).
ITEM_ROUND_FIELDS: tuple[str, ...] = ("choice", "comment", "chosen_at", "resolution", "resolved_by", "resolved_at")


def _iso(value: Any) -> str | None:
    if isinstance(value, datetime):
        return as_utc(value).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return None


def _parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return as_utc(datetime.fromisoformat(value))
    except ValueError:
        return None


def _parse_date(value: Any) -> date | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def rounds_of(proposal: Proposal) -> list[dict[str, Any]]:
    """De afgeronde eerdere rondes (oudste eerst), als dicts met `round`, `shared_at`,
    `submitted_at` (datetime of None) en `submitted_name`."""
    raw = proposal.rounds if isinstance(proposal.rounds, list) else []
    result: list[dict[str, Any]] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        name = entry.get("submitted_name")
        result.append({
            "round": round_of(entry.get("round")),
            "shared_at": _parse_datetime(entry.get("shared_at")),
            "submitted_at": _parse_datetime(entry.get("submitted_at")),
            "submitted_name": name if isinstance(name, str) and name else None,
        })
    return sorted(result, key=lambda entry: entry["round"])


def rejected_point_keys(item: ProposalItem, card: WorkItem | None) -> list[str]:
    """Punten in het onderdeel met eind-uitkomst niet akkoord (na keuze, of na afhandeling van
    een vraag) die nog op de kaart staan en buiten de scope van de kaart vallen: die kunnen in
    een aanvulling opnieuw aan de klant worden voorgelegd. Zonder scope telt de hele kaart
    (dan valt er niets buiten); leeg als de kaart geen paginakaart is."""
    if not is_page_card(card):
        return []
    scope = set(_key_list(card.scope_keys))
    if not scope:
        return []
    on_card = set(card_point_keys(card))
    choices = point_choices_of(item)
    return [key for key in item_point_keys(item) or []
            if point_outcome(choices.get(key)) == CHOICE_NIET_AKKOORD and key in on_card and key not in scope]


def item_snapshot(item: ProposalItem, reopen_keys: Iterable[str] = ()) -> dict[str, Any]:
    """De stand van een onderdeel vóór een aanvulling (voor intrekken). `reopen_keys`: punten
    die opnieuw worden voorgelegd; van die punten bewaart de stand ook de tekst, de ronde, de
    plek in `points` en de keuze van de klant (`reopened`), zodat intrekken ze exact terugzet."""
    snapshot: dict[str, Any] = {"round": round_of(item.round), "point_keys": _key_list(item.point_keys) or None}
    for name in ITEM_ROUND_FIELDS:
        value = getattr(item, name)
        snapshot[name] = _iso(value) if isinstance(value, (datetime, date)) else value
    wanted = set(reopen_keys)
    if wanted:
        raw = item.point_choices if isinstance(item.point_choices, dict) else {}
        snapshot["reopened"] = [
            {"index": index, "point": point, "choice": raw.get(point["key"])}
            for index, point in enumerate(clean_points(item.points) or []) if point["key"] in wanted
        ]
    return snapshot


def reopen_points(item: ProposalItem, keys: Iterable[str], number: int, *, now: datetime) -> None:
    """Eerder afgewezen punten opnieuw voorleggen in ronde `number`: het punt gaat naar die ronde
    (Claude schrijft het opnieuw, `keys_to_write`) en alleen de keuze van dat punt wordt gewist.
    De tekst blijft staan tot Claude hem vervangt. Wijzigt het onderdeel, commit niet."""
    wanted = set(keys)
    if not wanted:
        return
    item.points = [
        {**{name: value for name, value in point.items() if name != "round"},
         **({"round": number} if number > 1 else {})} if point["key"] in wanted else point
        for point in clean_points(item.points) or []
    ] or None
    raw = item.point_choices if isinstance(item.point_choices, dict) else {}
    item.point_choices = {key: value for key, value in raw.items() if key not in wanted} or None
    item.updated_at = now


def _restore_reopened(
    points: list[dict[str, Any]], choices: dict[str, Any], reopened: Any,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Zet opnieuw voorgelegde punten terug (tekst, ronde, plek en keuze van vóór de aanvulling)."""
    entries = sorted(
        (entry for entry in (reopened if isinstance(reopened, list) else [])
         if isinstance(entry, dict) and isinstance(entry.get("point"), dict) and entry["point"].get("key")),
        key=lambda entry: int(entry.get("index") or 0),
    )
    result = list(points)
    restored_choices = dict(choices)
    for entry in entries:
        point = (clean_points([entry["point"]]) or [None])[0]
        if point is None:
            continue
        result = [existing for existing in result if existing["key"] != point["key"]]
        result.insert(min(int(entry.get("index") or 0), len(result)), point)
        if isinstance(entry.get("choice"), dict):
            restored_choices[point["key"]] = entry["choice"]
        else:
            restored_choices.pop(point["key"], None)
    return result, restored_choices


def round_entry(proposal: Proposal, snapshots: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """De huidige ronde als regel voor `Proposal.rounds`, met de stand van de aangevulde onderdelen."""
    return {
        "round": round_of(proposal.round),
        "shared_at": _iso(proposal.shared_at),
        "submitted_at": _iso(proposal.submitted_at),
        "submitted_name": proposal.submitted_name,
        "reply_by": _iso(proposal.reply_by),
        "items": snapshots,
    }


def start_item_round(item: ProposalItem, number: int, keys: list[str], card: WorkItem | None, *, now: datetime) -> None:
    """Een onderdeel krijgt nieuwe punten in ronde `number`: `point_keys` = de punten die er al
    in zaten plus `keys`, en de samenvatting begint opnieuw. Eerdere keuzes per punt blijven."""
    current = effective_point_keys(item, card) or []
    in_points = item_point_keys(item) or []
    item.point_keys = list(dict.fromkeys([*in_points, *current, *keys]))
    item.round = number
    for name in ITEM_ROUND_FIELDS:
        setattr(item, name, None)
    item.updated_at = now


def restore_item(item: ProposalItem, snapshot: dict[str, Any] | None, *, now: datetime) -> None:
    """Een aangevuld onderdeel terug naar de stand vóór de aanvulling: de punten van de laatste
    ronde (en hun keuzes) eruit, `point_keys`, de ronde en de samenvatting terug. Opnieuw
    voorgelegde punten (`reopened` in de stand) komen terug met hun oude tekst, ronde en keuze."""
    snapshot = snapshot if isinstance(snapshot, dict) else {}
    earlier = [point for point in clean_points(item.points) or [] if point_round(point) < round_of(item.round)]
    keep = {point["key"] for point in earlier}
    raw = item.point_choices if isinstance(item.point_choices, dict) else {}
    choices = {key: value for key, value in raw.items() if key in keep}
    earlier, choices = _restore_reopened(earlier, choices, snapshot.get("reopened"))
    item.points = earlier or None
    item.point_choices = choices or None
    if snapshot:
        item.point_keys = _key_list(snapshot.get("point_keys")) or None
        item.round = round_of(snapshot.get("round"))
    else:
        item.point_keys = [point["key"] for point in earlier] or None
        item.round = max([point_round(point) for point in earlier] or [1])
    for name in ITEM_ROUND_FIELDS:
        value = snapshot.get(name)
        if name in ("chosen_at", "resolved_at"):
            value = _parse_datetime(value)
        setattr(item, name, value)
    item.updated_at = now


def previous_round_values(proposal: Proposal) -> tuple[dict[str, Any], dict[str, Any]]:
    """(kolomwaarden van het voorstel na intrekken, de stand van de aangevulde onderdelen)."""
    raw = [entry for entry in (proposal.rounds if isinstance(proposal.rounds, list) else []) if isinstance(entry, dict)]
    last = raw[-1] if raw else {}
    name = last.get("submitted_name")
    values = {
        "round": max(round_of(proposal.round) - 1, 1),
        "rounds": raw[:-1] or None,
        "status": STATUS_ANSWERED,
        "shared_at": _parse_datetime(last.get("shared_at")),
        "submitted_at": _parse_datetime(last.get("submitted_at")),
        "submitted_name": name if isinstance(name, str) and name else None,
        "reply_by": _parse_date(last.get("reply_by")),
        "warning": None,
        "error_message": None,
    }
    snapshots = last.get("items") if isinstance(last.get("items"), dict) else {}
    return values, snapshots


def is_extension_item(item: ProposalItem) -> bool:
    """Een onderdeel dat in een aanvulling nieuwe punten kreeg (ronde 2 of later, met punten uit
    een eerdere ronde)."""
    return round_of(item.round) > 1 and bool(earlier_point_keys(item))


def extension_pending_keys(proposal: Proposal, item: ProposalItem) -> list[str]:
    """De punten van een open aanvulling (`is_item_open` en `is_extension_item`) waarover de klant
    nog beslist, of waarvan de uitkomst nog niet op de kaart staat; anders leeg."""
    if not is_item_open(proposal, item) or not is_extension_item(item):
        return []
    return pending_keys(item)


def pending_scope_keys(db: Session, card_ids: Iterable[str]) -> dict[str, set[str]]:
    """Kaart-id → de punten in een lopende aanvulling (open onderdeel in ronde 2 of later), voor
    de sync: zolang de klant daarover beslist, rondt de kaart niet vanzelf af."""
    wanted = sorted({card_id for card_id in card_ids if card_id})
    if not wanted:
        return {}
    rows = (
        db.query(ProposalItem)
        .join(Proposal, Proposal.id == ProposalItem.proposal_id)
        .filter(ProposalItem.work_item_id.in_(wanted), Proposal.round > 1, open_item_clause())
        .all()
    )
    result: dict[str, set[str]] = {}
    for item in rows:
        if is_extension_item(item):
            result.setdefault(item.work_item_id, set()).update(pending_keys(item))
    return result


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
    worden overgeslagen. Keuzes van de klant worden gewist (`clear_choices`). Met `only_ids` (één
    onderdeel opnieuw schrijven, of een aanvulling) blijven de inleiding en de andere onderdelen
    (ook hun keuzes) staan. In ronde 2 en later geldt dat altijd: alleen onderdelen van de
    huidige ronde, en de inleiding blijft. Heeft een onderdeel punten uit een eerdere ronde, dan
    blijven die (en titel, uitleg en impact) staan en komen de nieuwe punten erachter, met de
    ronde van het onderdeel. Commit niet.
    """
    proposal_round = round_of(db.query(Proposal.round).filter(Proposal.id == proposal_id).scalar())
    values: dict[str, Any] = {
        "status": STATUS_CONCEPT,
        "warning": warning,
        "error_message": None,
        "ai_usage": ai_usage,
        "model": model,
        "updated_at": now,
    }
    if only_ids is None and proposal_round == 1:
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
        item_round = round_of(item.round)
        if item_round < proposal_round:
            continue
        fields = items.get(item.id) or {}
        earlier = [point for point in clean_points(item.points) or [] if point_round(point) < item_round]
        if not earlier:
            for name in ITEM_TEXT_FIELDS:
                if name in fields and fields[name] is not None:
                    setattr(item, name, str(fields[name]))
        if fields.get("points") is not None:
            earlier_keys = {point["key"] for point in earlier}
            written = [point for point in clean_points(fields["points"]) or [] if point["key"] not in earlier_keys]
            item.points = [*earlier, *with_round(written, item_round)]
        clear_choices(item, proposal_round, now=now)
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
