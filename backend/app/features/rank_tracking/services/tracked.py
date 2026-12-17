"""Gevolgde zoekwoorden van een klant (scherm Posities › Gevolgd en het venster Toevoegen).

Eén lijst per klant in `customer_tracked_keywords`, met per zoekwoord de tracker:

- **prt**: ProRankTracker meet dagelijks. De PRT-zoekwoorden komen vanzelf in de lijst
  (`sync_prt_keywords`, origin "prt") bij elke GET van de lijst en bij preview/toevoegen; daarvoor
  wordt alleen gelezen (`organic_rows`, GET). Toevoegen zet de zoekwoorden direct in PRT
  (`prt_add.push`: `POST v3/urls/{url_id}` of `POST v3/urls`, kost termen) en ze worden active
  met hun `url_term_id`, of failed met de melding van PRT. Er gaat nooit iets naar PRT zonder
  akkoord: `approve_prt_terms` moet gelijk zijn aan het aantal nieuwe zoekwoorden (bij Opnieuw
  proberen: 1), en het pakket (`user/quota`) moet genoeg vrije termen hebben. Met
  PRORANKTRACKER_ADD_TERMS_ENABLED=false (`prt_add_supported()`) gaat er niets naar PRT en krijgt
  het zoekwoord status "pending": de specialist zet het zelf in PRT en het wordt "active" zodra het
  daar opduikt.
- **dataforseo**: wekelijkse controle (zie `checks.py`), plus een eerste controle direct na toevoegen.
- **ahrefs**: maandelijkse controle met site-explorer/organic-keywords, plus een eerste controle.

Regels bij het synchroniseren met PRT:
- Een PRT-term hoort eerst bij het zoekwoord met dezelfde `prt_url_term_id` (zo blijft een mobiel
  toegevoegd zoekwoord mobiel: de rijen van PRT hebben geen apparaatveld), anders bij dezelfde
  `keyword_key`, locatie en apparaat. Een PRT-zoekwoord dat nog niet in de lijst staat komt erbij
  als active / origin "prt".
- Een pending PRT-zoekwoord wordt active zodra het in PRT staat.
- Volgde het dashboard het zoekwoord via DataForSEO of Ahrefs en staat het nu in PRT, dan gaat de
  tracker naar prt (dagelijks meten, geen kosten meer bij DataForSEO/Ahrefs).
- Een actief PRT-zoekwoord dat niet meer in PRT staat, verdwijnt uit de lijst (alleen als PRT
  gewoon antwoordde: bij een fout blijft alles staan).
- Stopte de specialist met volgen (status removed, tracker prt), dan komt het zoekwoord niet
  vanzelf terug, ook al staat de term nog in PRT. Opnieuw toevoegen kan wel.

De functies committen niet; de aanroeper (router of worker) is eigenaar van de transactie.
"""
from __future__ import annotations

import logging
import math
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import CustomerKeywordSuggestion, CustomerTrackedKeyword, CustomerWebsite
from app.features.customers.rankings import keyword_key, organic_rows
from app.services.proranktracker import client as prt
from app.services.proranktracker.client import ProRankTrackerServiceError

logger = logging.getLogger(__name__)

TRACKERS: tuple[str, ...] = ("prt", "dataforseo", "ahrefs")
DEVICES: tuple[str, ...] = ("desktop", "mobile")
LIVE_STATUSES: tuple[str, ...] = ("active", "pending", "failed")
# Hooguit zoveel zoekwoorden per keer toevoegen.
MAX_KEYWORDS_PER_REQUEST = 200
MAX_KEYWORD_CHARS = 200
# Korte grens voor de live PRT-aanroep, zodat het scherm niet lang wacht.
PRT_TIMEOUT_SECONDS = 15.0

# Gemiddeld aantal wekelijkse controles per maand (52 / 12).
CHECKS_PER_MONTH = 4.33
# Ahrefs organic-keywords met keyword, best_position en best_position_url zonder order_by: ±3 units
# per rij, minimaal 50 per aanvraag (zelfde rekenregel als Zoekwoordonderzoek/quick wins).
AHREFS_UNITS_PER_ROW = 3
AHREFS_MIN_UNITS_PER_REQUEST = 50
AHREFS_CHUNK = 150

# Bronlabel van een voorstel → `origin` van het gevolgde zoekwoord.
SOURCE_ORIGINS: dict[str, str] = {
    "Search Console": "search_console",
    "Ahrefs": "ahrefs",
    "Concurrentmonitoring": "competitor_monitor",
    "Content gap": "content_gap",
    "Zoekwoordkansen": "opportunities",
    "Zoekwoordonderzoek": "research",
    "Concurrenten": "competitors",
}

WEEKDAYS_NL = ("zondag", "maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag")


class TrackingError(Exception):
    """Fout van de gebruiker (HTTP 400) met een Nederlandse melding."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


# --- locaties ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Location:
    """Een zoeklocatie: de weergavenaam en hoe ProRankTracker, DataForSEO en Ahrefs hem noemen."""

    name: str
    prt_name: str  # zoals in PRT en in de positietabel ("Netherlands")
    engine: str  # zoals in PRT ("Google.nl")
    dataforseo_code: int
    language: str
    ahrefs_country: str


LOCATIONS: dict[str, Location] = {
    "nederland": Location("Nederland", "Netherlands", "Google.nl", 2528, "nl", "nl"),
}
LOCATION_ALIASES: dict[str, str] = {"netherlands": "nederland", "nl": "nederland"}


def find_location(name: Any) -> Location | None:
    key = " ".join(str(name or "").split()).casefold()
    return LOCATIONS.get(LOCATION_ALIASES.get(key, key))


def location_label(location: Any, engine: Any = None) -> str:
    """Weergavenaam van een PRT-locatie: "Netherlands" → "Nederland"; leeg bij Google.nl ook."""
    found = find_location(location)
    if found is not None:
        return found.name
    text = " ".join(str(location or "").split())
    if not text and str(engine or "").strip().casefold() == "google.nl":
        return LOCATIONS["nederland"].name
    return text


def prt_add_supported() -> bool:
    """Of zoekwoorden direct (met akkoord) in ProRankTracker gezet worden (config-vlag)."""
    return bool(settings.proranktracker_add_terms_enabled)


def prt_device(engine: Any) -> str:
    return "mobile" if "mobile" in str(engine or "").casefold() else "desktop"


def position_engine(location: Location, device: str) -> str:
    """De `engine` van een positierij van DataForSEO of Ahrefs (zelfde schrijfwijze als PRT)."""
    return f"{location.engine} Mobile" if device == "mobile" else location.engine


# --- hulpfuncties ---------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).isoformat()


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return None


def clean_keyword(value: Any) -> str:
    return " ".join(str(value or "").split())[:MAX_KEYWORD_CHARS]


def live_rows(db: Session, customer_id: str) -> list[CustomerTrackedKeyword]:
    """Alle gevolgde zoekwoorden (niet removed), oudste eerst."""
    return (
        db.query(CustomerTrackedKeyword)
        .filter(CustomerTrackedKeyword.customer_website_id == customer_id,
                CustomerTrackedKeyword.status != "removed")
        .order_by(CustomerTrackedKeyword.created_at, CustomerTrackedKeyword.keyword_key)
        .all()
    )


def _slot(row: CustomerTrackedKeyword) -> tuple[str, str, str]:
    return row.keyword_key, row.location, row.device


# --- PRT lezen en synchroniseren -----------------------------------------------------------


@dataclass
class PrtRead:
    """Uitkomst van `organic_rows`: state ok | not_configured | not_tracked | error."""

    state: str
    rows: list[dict[str, Any]] = field(default_factory=list)
    message: str | None = None


def read_prt(customer: CustomerWebsite) -> PrtRead:
    """De organische PRT-zoekwoorden van de klant, live (alleen GET). Gooit niets."""
    try:
        with httpx.Client(timeout=PRT_TIMEOUT_SECONDS) as client:
            state, rows, message = organic_rows(customer.base_url or "", client=client)
    except Exception as exc:  # noqa: BLE001 - het scherm moet blijven werken
        logger.warning("Posities: PRT niet gelezen voor klant %s (%s)", customer.id, type(exc).__name__)
        return PrtRead("error", [], "Zoekwoorden niet opgehaald uit ProRankTracker.")
    return PrtRead(state, rows, message)


def sync_prt_keywords(
    db: Session,
    customer_id: str,
    prt_rows: list[dict[str, Any]],
    *,
    state: str = "ok",
    now: datetime | None = None,
) -> int:
    """Zet de PRT-zoekwoorden in de lijst (zie de regels bovenin); geeft het aantal wijzigingen.

    `prt_rows` zijn de organische rijen uit `organic_rows`, `state` de bijbehorende state. Alleen
    bij "ok" en "not_tracked" verandert er iets. Flusht, commit niet. Ook bedoeld voor de
    dagelijkse PRT-ronde.
    """
    if state not in ("ok", "not_tracked"):
        return 0
    now = now or _now()
    existing = {_slot(row): row for row in live_rows(db, customer_id)}
    by_term = {row.prt_url_term_id: row for row in existing.values() if row.prt_url_term_id is not None}
    matched: set[str] = set()
    changes = 0

    def _activate(row: CustomerTrackedKeyword, term_id: int | None) -> int:
        if row.tracker != "prt" or row.status != "active" or row.last_error or row.prt_url_term_id != term_id:
            row.tracker, row.status, row.last_error = "prt", "active", None
            row.prt_url_term_id = term_id
            row.updated_at = now
            return 1
        return 0

    seen: dict[tuple[str, str, str], dict[str, Any]] = {}
    for raw in prt_rows if state == "ok" else []:
        key = keyword_key(raw.get("name"))
        if not key:
            continue
        term_id = _int(raw.get("url_term_id"))
        row = by_term.get(term_id) if term_id is not None else None
        if row is not None and row.keyword_key == key and row.id not in matched:
            matched.add(row.id)
            changes += _activate(row, term_id)
            continue
        slot = (key, location_label(raw.get("location"), raw.get("engine")), prt_device(raw.get("engine")))
        seen.setdefault(slot, raw)

    stopped = {_slot(row) for row in db.query(CustomerTrackedKeyword).filter(
        CustomerTrackedKeyword.customer_website_id == customer_id,
        CustomerTrackedKeyword.status == "removed",
        CustomerTrackedKeyword.tracker == "prt",
    )}
    for slot, raw in seen.items():
        term_id = _int(raw.get("url_term_id"))
        row = existing.get(slot)
        if row is not None and row.id in matched:
            continue  # al gekoppeld via zijn url_term_id
        if row is None and slot in stopped:
            continue  # de specialist stopte met volgen; de term staat nog in PRT
        if row is None:
            db.add(CustomerTrackedKeyword(
                id=str(uuid.uuid4()), customer_website_id=customer_id, keyword=clean_keyword(raw.get("name")),
                keyword_key=slot[0], location=slot[1], device=slot[2], tracker="prt", status="active",
                origin="prt", prt_url_term_id=term_id, created_at=now, updated_at=now,
            ))
            changes += 1
            continue
        matched.add(row.id)
        changes += _activate(row, term_id)

    for row in existing.values():
        if row.tracker == "prt" and row.status == "active" and row.id not in matched:
            db.delete(row)  # niet meer in PRT; "removed" is voor stoppen door de specialist
            changes += 1
    db.flush()
    return changes


def prt_quota() -> dict[str, Any]:
    """Het PRT-pakket: `{available, total, free}` (alleen GET; bij een fout niet beschikbaar)."""
    if not prt.is_configured():
        return {"available": False, "total": None, "free": None}
    try:
        with httpx.Client(timeout=PRT_TIMEOUT_SECONDS) as client:
            data = prt.quota(client=client)
    except (ProRankTrackerServiceError, httpx.HTTPError) as exc:
        logger.info("Posities: PRT-quotum niet gelezen (%s)", getattr(exc, "code", type(exc).__name__))
        return {"available": False, "total": None, "free": None}
    total, free = _int(data.get("package_quota")), _int(data.get("remaining_terms"))
    return {"available": total is not None or free is not None, "total": total, "free": free}


# --- antwoord -------------------------------------------------------------------------------


def keyword_out(row: CustomerTrackedKeyword) -> dict[str, Any]:
    return {
        "id": row.id,
        "keyword": row.keyword,
        "location": row.location,
        "device": row.device,
        "tracker": row.tracker,
        "status": row.status,
        "origin": row.origin,
        "created_at": _iso(row.created_at),
        "approved_at": _iso(row.approved_at),
        "last_error": row.last_error,
    }


def keywords_payload(db: Session, customer_id: str, *, quota: dict[str, Any] | None = None) -> dict[str, Any]:
    """Het antwoord van GET …/positions/keywords (zonder PRT te lezen; zie `read_and_sync`)."""
    rows = live_rows(db, customer_id)
    by_tracker = {tracker: 0 for tracker in TRACKERS}
    for row in rows:
        if row.tracker in by_tracker:
            by_tracker[row.tracker] += 1
    return {
        "keywords": [keyword_out(row) for row in rows],
        "by_tracker": by_tracker,
        "pending": sum(1 for row in rows if row.status == "pending"),
        "prt_quota": quota if quota is not None else {"available": False, "total": None, "free": None},
        "prt_add_supported": prt_add_supported(),
    }


def read_and_sync(db: Session, customer: CustomerWebsite) -> PrtRead:
    """PRT live lezen en de lijst bijwerken (flush). De aanroeper commit."""
    read = read_prt(customer)
    sync_prt_keywords(db, customer.id, read.rows, state=read.state)
    return read


# --- schattingen ----------------------------------------------------------------------------


def dataforseo_eur_month(count: int) -> float:
    """Geschatte kosten per maand in euro voor `count` zoekwoorden bij een wekelijkse controle."""
    pages = math.ceil(settings.rank_tracking_dataforseo_depth / 10)
    price = settings.rank_tracking_dataforseo_price_usd * pages * settings.ahrefs_usd_eur_rate
    return round(max(0, count) * CHECKS_PER_MONTH * price, 2)


def ahrefs_units_per_check(count: int) -> int:
    """Geschatte Ahrefs-units per controle: per deel van 150 zoekwoorden max(50, n × 3)."""
    units, left = 0, max(0, count)
    while left > 0:
        chunk = min(AHREFS_CHUNK, left)
        units += max(AHREFS_MIN_UNITS_PER_REQUEST, chunk * AHREFS_UNITS_PER_ROW)
        left -= chunk
    return units


def first_check_text(tracker: str) -> str:
    if tracker == "prt":
        if prt_add_supported():
            return ("Direct in ProRankTracker gezet; de eerste positie verschijnt na de eerstvolgende meting "
                    "van ProRankTracker (Nu ophalen of morgen om 07:00).")
        return ("Zet de zoekwoorden zelf in ProRankTracker; ze worden actief zodra ze daar opduiken "
                "(dagelijks om 07:00 gemeten).")
    if tracker == "dataforseo":
        weekday = WEEKDAYS_NL[settings.rank_tracking_dataforseo_weekday % 7]
        hour = settings.rank_tracking_dataforseo_hour
        return f"Direct na toevoegen (binnen ±10 minuten), daarna elke {weekday} om {hour:02d}:00."
    return (f"Direct na toevoegen, daarna elke maand op de {settings.rank_tracking_ahrefs_day}e om "
            f"{settings.rank_tracking_ahrefs_hour:02d}:00.")


# --- plannen (preview) ----------------------------------------------------------------------


@dataclass
class Request:
    keywords: list[str]
    location: str
    device: str
    tracker: str
    suggestion_ids: list[str] = field(default_factory=list)


@dataclass
class Plan:
    new: list[str] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)
    location: Location | None = None
    # keyword_key → voorstel (voor origin en status "added").
    suggestions: dict[str, CustomerKeywordSuggestion] = field(default_factory=dict)


def _validate(request: Request) -> Location:
    if request.tracker not in TRACKERS:
        raise TrackingError("Kies ProRankTracker, DataForSEO of Ahrefs.")
    if request.device not in DEVICES:
        raise TrackingError("Kies desktop of mobiel.")
    location = find_location(request.location)
    if location is None:
        raise TrackingError(f"De locatie “{clean_keyword(request.location)}” wordt (nog) niet ondersteund.")
    if len(request.keywords) + len(request.suggestion_ids) > MAX_KEYWORDS_PER_REQUEST * 2:
        raise TrackingError(f"Voeg hooguit {MAX_KEYWORDS_PER_REQUEST} zoekwoorden per keer toe.")
    return location


def replaceable(row: CustomerTrackedKeyword, tracker: str) -> bool:
    """Telt niet als gevolgd en wordt bij toevoegen bijgewerkt: een mislukt zoekwoord, of een PRT-
    zoekwoord dat nog in afwachting is en nu via DataForSEO of Ahrefs gevolgd gaat worden."""
    return row.status == "failed" or (row.status == "pending" and row.tracker == "prt" and tracker != "prt")


def plan(db: Session, customer_id: str, request: Request) -> Plan:
    """Wat er nieuw is en wat wordt overgeslagen (empty, duplicate, already_tracked).

    Gevolgd = active of pending, behalve wat `replaceable` is: dat mag opnieuw (bijv. via
    DataForSEO) en bij toevoegen wordt die rij bijgewerkt.

    De zoekwoorden van de voorstellen (`suggestion_ids`, alleen open voorstellen van deze klant)
    komen achter de ingevoerde zoekwoorden, als ze er nog niet in staan. Vergeleken wordt op
    sleutel, locatie en apparaat, bij elke tracker.
    """
    location = _validate(request)
    result = Plan(location=location)
    keywords = list(request.keywords)
    if request.suggestion_ids:
        rows = (
            db.query(CustomerKeywordSuggestion)
            .filter(CustomerKeywordSuggestion.customer_website_id == customer_id,
                    CustomerKeywordSuggestion.id.in_(list(dict.fromkeys(request.suggestion_ids))))
            .all()
        )
        typed = {keyword_key(k) for k in keywords}
        for row in rows:
            result.suggestions.setdefault(row.keyword_key, row)
            if row.keyword_key not in typed:
                typed.add(row.keyword_key)
                keywords.append(row.keyword)

    tracked = {_slot(row) for row in live_rows(db, customer_id) if not replaceable(row, request.tracker)}
    seen: set[str] = set()
    for raw in keywords:
        keyword = clean_keyword(raw)
        key = keyword_key(keyword)
        if not key:
            result.skipped.append({"keyword": str(raw or ""), "reason": "empty"})
        elif key in seen:
            result.skipped.append({"keyword": keyword, "reason": "duplicate"})
        elif (key, location.name, request.device) in tracked:
            seen.add(key)
            result.skipped.append({"keyword": keyword, "reason": "already_tracked"})
        else:
            seen.add(key)
            result.new.append(keyword)
    if len(result.new) > MAX_KEYWORDS_PER_REQUEST:
        raise TrackingError(f"Voeg hooguit {MAX_KEYWORDS_PER_REQUEST} zoekwoorden per keer toe.")
    return result


def preview_payload(db: Session, customer_id: str, request: Request, quota: dict[str, Any]) -> dict[str, Any]:
    """Het antwoord van POST …/positions/keywords/preview (nu → wordt). Schrijft niets."""
    result = plan(db, customer_id, request)
    before = len(live_rows(db, customer_id))
    needed = len(result.new) if request.tracker == "prt" else 0
    free = quota.get("free") if quota.get("available") else None
    return {
        "new": result.new,
        "skipped": result.skipped,
        "tracker": request.tracker,
        "tracked_before": before,
        "tracked_after": before + len(result.new),
        "prt_terms_needed": needed,
        "prt_free_before": free,
        "prt_free_after": free - needed if free is not None else None,
        "estimate": {
            "dataforseo_eur_month": dataforseo_eur_month(len(result.new)),
            "ahrefs_units_per_check": ahrefs_units_per_check(len(result.new)),
        },
        "prt_add_supported": prt_add_supported(),
        "first_check": first_check_text(request.tracker),
    }


# --- toevoegen, opnieuw, stoppen --------------------------------------------------------------


@dataclass
class AddResult:
    added: list[str] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)
    failed: list[dict[str, str]] = field(default_factory=list)
    # Id's van de nieuwe rijen die direct gecontroleerd moeten worden (DataForSEO of Ahrefs).
    check_ids: list[str] = field(default_factory=list)


def _origin(suggestion: CustomerKeywordSuggestion | None) -> str:
    if suggestion is None:
        return "manual"
    for label in suggestion.sources or []:
        if label in SOURCE_ORIGINS:
            return SOURCE_ORIGINS[label]
    return "suggestion"


def _check_prt_quota(quota: dict[str, Any] | None, needed: int, *, required: bool) -> None:
    """`TrackingError` als het pakket te klein is; met `required` ook als het niet te lezen is."""
    free = (quota or {}).get("free") if (quota or {}).get("available") else None
    if free is None:
        if required:
            raise TrackingError(
                "Het ProRankTracker-pakket kon niet gecontroleerd worden; er is niets toegevoegd. Probeer het "
                "zo opnieuw."
            )
        return
    if free < needed:
        raise TrackingError(
            f"Het ProRankTracker-pakket is vol: nog {max(0, free)} termen vrij, {needed} nodig. "
            "Volg de zoekwoorden via DataForSEO of Ahrefs."
        )


def _prt_target(customer: CustomerWebsite, prt_read: PrtRead | None, location: Location):
    """Het doel in PRT (alleen GET's); `TrackingError` als het niet te bepalen is."""
    from app.features.rank_tracking.services import prt_add

    read = prt_read if prt_read is not None else read_prt(customer)
    if read.state not in ("ok", "not_tracked"):
        raise TrackingError(
            "ProRankTracker is nu niet bereikbaar; er is niets toegevoegd. Probeer het zo opnieuw."
        )
    try:
        return prt_add.resolve_target(customer, read.rows if read.state == "ok" else [], location)
    except prt_add.PrtAddError as exc:
        raise TrackingError(exc.message) from exc
    except (ProRankTrackerServiceError, httpx.HTTPError) as exc:
        logger.warning("Posities: PRT-doel niet bepaald voor klant %s (%s)", customer.id,
                       getattr(exc, "code", type(exc).__name__))
        raise TrackingError(
            "ProRankTracker is nu niet bereikbaar; er is niets toegevoegd. Probeer het zo opnieuw."
        ) from exc


def add_keywords(
    db: Session,
    customer_id: str,
    request: Request,
    *,
    approve_prt_terms: int | None,
    user_id: str,
    quota: dict[str, Any] | None = None,
    prt_read: PrtRead | None = None,
    now: datetime | None = None,
) -> AddResult:
    """Zoekwoorden toevoegen. Voorstellen worden "added". Flusht, commit niet.

    Bij tracker "prt" moet `approve_prt_terms` gelijk zijn aan het aantal nieuwe zoekwoorden
    (anders `TrackingError`, en er gebeurt niets — ook geen aanroep naar PRT). Past het niet meer
    in het PRT-pakket (`quota.free`), dan ook een `TrackingError`. Met `prt_add_supported()` gaan
    de zoekwoorden daarna direct naar PRT (`prt_add.push`; het pakket moet dan leesbaar zijn):
    per zoekwoord active (met `prt_url_term_id`), failed (in `failed`, met `last_error`) of pending.
    `prt_read` is de PRT-lezing die de aanroeper al deed (anders wordt PRT hier gelezen). Zonder
    de vlag krijgen ze status "pending" en zet de specialist ze zelf in PRT.
    """
    now = now or _now()
    result_plan = plan(db, customer_id, request)
    location = result_plan.location
    assert location is not None
    push_to_prt = request.tracker == "prt" and prt_add_supported() and bool(result_plan.new)
    target = None
    customer = None
    if request.tracker == "prt":
        if approve_prt_terms != len(result_plan.new):
            raise TrackingError(
                f"Geef akkoord voor precies {len(result_plan.new)} termen in ProRankTracker om deze "
                "zoekwoorden toe te voegen."
            )
        _check_prt_quota(quota, len(result_plan.new), required=push_to_prt)
        if push_to_prt:
            customer = db.get(CustomerWebsite, customer_id)
            if customer is None:
                raise TrackingError("Klant niet gevonden.")
            target = _prt_target(customer, prt_read, location)

    out = AddResult(skipped=list(result_plan.skipped))
    status = "active" if request.tracker != "prt" else "pending"
    failed = {_slot(row): row for row in live_rows(db, customer_id) if replaceable(row, request.tracker)}
    new_rows: list[CustomerTrackedKeyword] = []
    for keyword in result_plan.new:
        key = keyword_key(keyword)
        suggestion = result_plan.suggestions.get(key)
        row = failed.get((key, location.name, request.device))
        if row is None:
            row = CustomerTrackedKeyword(
                id=str(uuid.uuid4()), customer_website_id=customer_id, keyword_key=key, location=location.name,
                device=request.device, origin=_origin(suggestion), created_at=now,
            )
            db.add(row)
        # Een mislukt of wachtend zoekwoord wordt bijgewerkt (zelfde rij), zodat er geen dubbele ontstaat.
        row.keyword, row.tracker, row.status, row.last_error = keyword, request.tracker, status, None
        if request.tracker != "prt":
            row.approved_by, row.approved_at = None, None
        row.updated_at = now
        if request.tracker == "prt":
            row.approved_by, row.approved_at = user_id, now
            row.prt_url_term_id = None
        new_rows.append(row)
        if request.tracker != "prt":
            out.check_ids.append(row.id)

    if push_to_prt and target is not None and customer is not None:
        from app.features.rank_tracking.services import prt_add

        prt_add.push(customer, new_rows, target, location_name=location.name, device=request.device, now=now)
    for row in new_rows:
        if row.status == "failed":
            out.failed.append({"keyword": row.keyword, "error": row.last_error or "Niet toegevoegd."})
        else:
            out.added.append(row.keyword)

    skipped_keys = {keyword_key(s["keyword"]) for s in result_plan.skipped if s["reason"] == "already_tracked"}
    added_keys = {keyword_key(k) for k in out.added}
    for key, suggestion in result_plan.suggestions.items():
        if key in added_keys or key in skipped_keys:
            suggestion.status = "added"
            suggestion.updated_at = now
    db.flush()
    return out


def get_row(db: Session, customer_id: str, keyword_id: str) -> CustomerTrackedKeyword | None:
    row = db.get(CustomerTrackedKeyword, keyword_id)
    if row is None or row.customer_website_id != customer_id or row.status == "removed":
        return None
    return row


def retry(row: CustomerTrackedKeyword, *, now: datetime | None = None) -> bool:
    """Opnieuw proberen. PRT: verandert hier niets (pending: de aanroeper leest PRT opnieuw; failed
    gaat via `retry_prt`, met akkoord); DataForSEO/Ahrefs: weer active zonder fout. Geeft True als
    er een controle ingepland moet worden."""
    now = now or _now()
    if row.tracker == "prt":
        return False
    row.status, row.last_error = "active", None
    row.updated_at = now
    return True


def never_sent_to_prt(row: CustomerTrackedKeyword) -> bool:
    """PRT-zoekwoord dat "in afwachting" staat zonder dat het ooit gepost is: toegevoegd toen het
    toevoegen nog uit stond (zelf in PRT zetten). Een pending met melding (onbekende uitkomst van
    een POST) valt hier bewust buiten: die wordt niet opnieuw gepost."""
    return (row.tracker == "prt" and row.status == "pending" and row.prt_url_term_id is None
            and not row.last_error)


def needs_prt_approval(row: CustomerTrackedKeyword) -> bool:
    """Of Opnieuw proberen dit zoekwoord (opnieuw) in PRT zet en dus 1 term en akkoord vraagt:
    mislukt, of nooit verstuurd. `prt_add.push` zet een zoekwoord dat al in PRT staat zonder POST
    op active."""
    return row.tracker == "prt" and (row.status == "failed" or never_sent_to_prt(row)) and prt_add_supported()


def retry_prt(
    db: Session,
    customer: CustomerWebsite,
    row: CustomerTrackedKeyword,
    *,
    approve_prt_terms: int | None,
    user_id: str,
    quota: dict[str, Any] | None,
    prt_read: PrtRead | None = None,
    now: datetime | None = None,
) -> None:
    """Een mislukt of nooit verstuurd PRT-zoekwoord (opnieuw) in PRT zetten (1 term). Zonder `approve_prt_terms == 1`
    of zonder vrije term een `TrackingError`, zonder aanroep naar PRT. Flusht, commit niet."""
    from app.features.rank_tracking.services import prt_add

    now = now or _now()
    if approve_prt_terms != 1:
        raise TrackingError("Geef akkoord voor 1 term in ProRankTracker om het opnieuw te proberen.")
    _check_prt_quota(quota, 1, required=True)
    location = find_location(row.location) or LOCATIONS["nederland"]
    target = _prt_target(customer, prt_read, location)
    row.approved_by, row.approved_at = user_id, now
    prt_add.push(customer, [row], target, location_name=location.name, device=row.device, now=now)
    db.flush()


def remove(row: CustomerTrackedKeyword, *, now: datetime | None = None) -> None:
    """Niet meer volgen (status removed). Bij PRT blijft de term in ProRankTracker staan."""
    row.status = "removed"
    row.updated_at = now or _now()


__all__ = [
    "AddResult",
    "LOCATIONS",
    "Location",
    "PrtRead",
    "Request",
    "TrackingError",
    "add_keywords",
    "ahrefs_units_per_check",
    "dataforseo_eur_month",
    "find_location",
    "keywords_payload",
    "live_rows",
    "location_label",
    "needs_prt_approval",
    "never_sent_to_prt",
    "plan",
    "position_engine",
    "preview_payload",
    "prt_add_supported",
    "prt_quota",
    "retry_prt",
    "read_and_sync",
    "read_prt",
    "sync_prt_keywords",
]
