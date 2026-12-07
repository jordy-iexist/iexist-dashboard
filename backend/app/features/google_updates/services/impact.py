"""Klikken per klant rond een Google-update meten (Search Console).

- Meetvenster (`window_for`): van de startdatum van de update (Europe/Amsterdam) tot vandaag min
  `settings.gsc_data_lag_days`, met als plafond de einddatum + `AFTER_END_DAYS` of, zonder einde,
  `MAX_OPEN_DAYS` dagen. Vergeleken met een even lange periode die een heel aantal weken eerder
  ligt, zodat dezelfde weekdagen tegenover elkaar staan. `final` = het venster groeit niet meer.
- Niet meten (`pending_state`): aangekondigd of zonder startdatum (`not_started`), Discover
  (`not_applicable`: `search_analytics` vraagt vast type "web" op) en minder dan `MIN_DAYS`
  meetdagen (`too_early`, met de datum waarop het wel kan).
- Indelen per klant (`classify`): down | up | flat bij ±`THRESHOLD_PCT`, `low_volume` onder
  `MIN_BASELINE_CLICKS` klikken in de voorperiode, `no_baseline` zonder cijfers van vóór de update.
- Meten (`measure_update`): Search Console één keer vooraf controleren, dan per klant `_clicks`
  uit het maandrapport, `MAX_WORKERS` klanten tegelijk. Een fout bij één klant behoudt de vorige
  gemeten rij van die klant.
- De dagelijkse ronde (`measure_due`): meet zolang het venster groeit en nog één keer als het
  definitief wordt; oude, nooit gemeten updates blijven ongemeten (knop "Klikken meten").

Vorm van `GoogleUpdate.impact_window` per `impact_state`:
- `ok`: `{"current": [start, eind], "previous": [start, eind], "final": bool,
  "measurable_from": None}` (datums als "YYYY-MM-DD").
- `too_early`: `{"current": None, "previous": None, "final": False, "measurable_from": "YYYY-MM-DD"}`.
- `not_started` / `not_applicable`: ongewijzigd (meestal None; een eerder venster blijft staan).
- `not_configured` / `token_expired` / `error`: ongewijzigd, net als `impact` en
  `impact_measured_at` (de oude cijfers blijven zichtbaar).
"""
from __future__ import annotations

import logging
import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import CustomerWebsite, GoogleUpdate
from app.features.launch_checklist.services.scan_recovery import as_utc
from app.features.monthly_report.schemas import Metric
from app.features.monthly_report.services.collect import MESSAGES as GSC_MESSAGES
from app.features.monthly_report.services.collect import _clicks
from app.services.search_console import client as gsc
from app.services.search_console.client import SearchConsoleServiceError
from app.services.search_console.sites import cached_sites

logger = logging.getLogger(__name__)

try:
    _TZ: Any = ZoneInfo("Europe/Amsterdam")
except ZoneInfoNotFoundError:  # image zonder tz-database
    _TZ = timezone.utc

# Vanaf zoveel procent verschil in klikken (afgerond op 1 decimaal) is een klant gedaald of gestegen.
THRESHOLD_PCT = 10.0
# Minder klikken dan dit in de voorperiode: te weinig om een verschil te duiden (`low_volume`).
MIN_BASELINE_CLICKS = 50
# Minimaal aantal meetdagen; korter is "te vroeg".
MIN_DAYS = 3
# Het venster loopt door tot zoveel dagen na het einde van de uitrol.
AFTER_END_DAYS = 14
# Zonder einde van Google stopt het venster na 6 weken.
MAX_OPEN_DAYS = 42
# Een update waarvan het plafond langer dan zoveel dagen gepasseerd is, meet de dagelijkse ronde
# niet meer (speling voor een gemiste ronde); daarna alleen nog via de knop.
DUE_GRACE_DAYS = 7
# Zoveel klanten tegelijk naar Search Console.
MAX_WORKERS = 4

# Toestanden waarin een rij een echte meting bevat; die blijft staan als de nieuwe meting faalt.
MEASURED_ROW_STATES = frozenset({"down", "up", "flat", "low_volume", "no_baseline"})
# Fouten waarbij Search Console voor het hele bureau niet werkt: de ronde stopt met aanroepen.
BUREAU_FAILURES = frozenset({"not_configured", "token_expired"})


@dataclass(frozen=True)
class Window:
    """Meetvenster: huidige periode en de even lange voorperiode (beide inclusief)."""

    current_start: date
    current_end: date
    previous_start: date
    previous_end: date
    days: int
    final: bool

    def as_json(self) -> dict[str, Any]:
        """De vorm van `GoogleUpdate.impact_window` na een geslaagde meting."""
        return {
            "current": [self.current_start.isoformat(), self.current_end.isoformat()],
            "previous": [self.previous_start.isoformat(), self.previous_end.isoformat()],
            "final": self.final,
            "measurable_from": None,
        }


@dataclass(frozen=True)
class _Site:
    """Losse waarden van een klant voor de threads: `_clicks` leest alleen `base_url` en
    `gsc_property`. Geen ORM-object, dus geen lazy load of sessie die tussen threads gedeeld wordt."""

    id: str
    name: str
    base_url: str
    gsc_property: str | None


# --- venster (puur) ------------------------------------------------------------------------

def _local_date(value: datetime | None) -> date | None:
    value = as_utc(value)
    return value.astimezone(_TZ).date() if value is not None else None


def _bounds(update: GoogleUpdate) -> tuple[date, date] | None:
    """(startdatum, plafond) in Amsterdam, of None zonder startdatum."""
    start = _local_date(update.started_at)
    if start is None:
        return None
    end = _local_date(update.ended_at)
    ceiling = end + timedelta(days=AFTER_END_DAYS) if end is not None else start + timedelta(days=MAX_OPEN_DAYS - 1)
    return start, ceiling


def _last_data_day(today: date) -> date:
    """De laatste dag waarvoor Search Console cijfers heeft."""
    return today - timedelta(days=settings.gsc_data_lag_days)


def window_for(update: GoogleUpdate, today: date) -> Window | None:
    """Het meetvenster op `today` (Amsterdam), of None zonder startdatum of bij minder dan
    `MIN_DAYS` meetdagen. Kijkt niet naar `status` of `kind`; dat doet `pending_state`."""
    bounds = _bounds(update)
    if bounds is None:
        return None
    start, ceiling = bounds
    end = min(_last_data_day(today), ceiling)
    days = (end - start).days + 1
    if days < MIN_DAYS:
        return None
    # Een heel aantal weken terug: dezelfde weekdagen staan tegenover elkaar.
    shift = timedelta(days=math.ceil(days / 7) * 7)
    return Window(
        current_start=start,
        current_end=end,
        previous_start=start - shift,
        previous_end=end - shift,
        days=days,
        final=end == ceiling,
    )


def pending_state(update: GoogleUpdate, today: date) -> tuple[str, date | None] | None:
    """Waarom er (nog) niet gemeten wordt: `(impact_state, meetbaar vanaf)`, of None als de
    update meetbaar is. "meetbaar vanaf" is alleen gevuld bij `too_early`."""
    if update.status == "announced" or update.started_at is None:
        return "not_started", None
    if update.kind == "discover":
        # Discover zit niet in de webcijfers: `search_analytics` vraagt vast type "web" op.
        return "not_applicable", None
    if window_for(update, today) is None:
        start = _local_date(update.started_at)
        return "too_early", start + timedelta(days=MIN_DAYS - 1 + settings.gsc_data_lag_days)
    return None


def classify(clicks: int | None, before: int | None) -> tuple[str, float | None]:
    """(rij-toestand, verschil in procenten). Geen klikken (`None`) telt als 0, zoals `totals_of`
    een periode zonder rijen telt; zonder voorperiode is er niets te vergelijken."""
    if before is None:
        return "no_baseline", None
    if before < MIN_BASELINE_CLICKS:
        return "low_volume", None
    delta_pct = round(((clicks or 0) - before) / before * 100, 1)
    if delta_pct <= -THRESHOLD_PCT:
        return "down", delta_pct
    if delta_pct >= THRESHOLD_PCT:
        return "up", delta_pct
    return "flat", delta_pct


# --- meten ---------------------------------------------------------------------------------

def _set_state(update: GoogleUpdate, state: str, message: str | None, now: datetime) -> None:
    """Alleen de toestand bijwerken; `impact`, `impact_window` en `impact_measured_at` blijven."""
    if update.impact_state != state or update.impact_message != message:
        update.impact_state = state
        update.impact_message = message
        update.updated_at = now


def _check_search_console() -> tuple[str, str] | None:
    """(impact_state, melding) als Search Console voor het hele bureau niet werkt, anders None."""
    if not gsc.is_configured():
        return "not_configured", GSC_MESSAGES["not_configured"]
    try:
        cached_sites()
    except SearchConsoleServiceError as exc:
        if exc.code in BUREAU_FAILURES:
            return exc.code, GSC_MESSAGES[exc.code]
        logger.warning("Google-updates: Search Console-properties niet opgehaald (%s): %s", exc.code, exc)
        return "error", str(exc)[:500]
    return None


def _fetch(site: _Site, spans: dict[str, Any]) -> Metric:
    """`_clicks` voor één klant; een onverwachte fout wordt een `error`-metric (breekt de ronde niet)."""
    try:
        return _clicks(site, spans)  # type: ignore[arg-type]  # leest alleen base_url en gsc_property
    except Exception:  # noqa: BLE001 - één klant mag de ronde nooit laten mislukken
        logger.exception("Google-updates: klikken voor klant %s onverwacht mislukt", site.id)
        return Metric(state="error", message=GSC_MESSAGES["unexpected"])


def _row(site: _Site, metric: Metric, previous_row: dict[str, Any] | None) -> dict[str, Any]:
    row: dict[str, Any] = {"customer_id": site.id, "customer_name": site.name, "state": "error",
                           "clicks": None, "clicks_before": None, "delta_pct": None, "note": None}
    if metric.state == "ok":
        state, delta_pct = classify(metric.value, metric.previous)
        row.update(state=state, clicks=metric.value, clicks_before=metric.previous, delta_pct=delta_pct)
        return row
    if metric.state in ("no_property", "property_inaccessible"):
        row["state"] = metric.state
        return row
    # error, en not_configured / token_expired midden in de ronde: de vorige meting blijft staan.
    if previous_row is not None and previous_row.get("state") in MEASURED_ROW_STATES:
        return {**previous_row, "customer_name": site.name}
    row["note"] = metric.message or GSC_MESSAGES["unexpected"]
    return row


_GROUP = {"down": 0, "up": 1, "flat": 2}


def _sort_key(row: dict[str, Any]) -> tuple:
    group = _GROUP.get(row["state"], 3)
    delta = row.get("delta_pct") or 0.0
    # Dalers: grootste daling eerst; stijgers: grootste stijging eerst; de rest op naam.
    order = delta if group == 0 else -delta if group == 1 else 0.0
    return group, order, str(row.get("customer_name") or "").casefold(), row["customer_id"]


def measure_update(db: Session, update: GoogleUpdate, *, today: date, now: datetime) -> str:
    """Meet de klikken van alle klanten rond `update` en slaat het resultaat op. Commit.

    Antwoord: de nieuwe `impact_state`. Is er een `pending_state`, dan alleen die toestand (bij
    `too_early` ook `impact_window` met `measurable_from`), zonder aanroepen naar Google. Werkt
    Search Console voor het bureau niet, dan `not_configured`, `token_expired` of `error` en
    blijven de oude cijfers staan. Zie de moduledocstring voor de vorm van `impact_window`.
    """
    pending = pending_state(update, today)
    if pending is not None:
        state, measurable_from = pending
        _set_state(update, state, None, now)
        if state == "too_early":
            update.impact_window = {"current": None, "previous": None, "final": False,
                                    "measurable_from": measurable_from.isoformat()}
        db.commit()
        return state

    window = window_for(update, today)
    assert window is not None  # pending_state is None, dus meetbaar

    failure = _check_search_console()
    if failure is not None:
        _set_state(update, *failure, now)
        db.commit()
        return failure[0]

    sites = [
        _Site(id=cid, name=name or "", base_url=str(base_url or ""), gsc_property=gsc_property)
        for cid, name, base_url, gsc_property in db.query(
            CustomerWebsite.id, CustomerWebsite.name, CustomerWebsite.base_url, CustomerWebsite.gsc_property
        ).all()
    ]
    spans = {
        "current": (window.current_start, window.current_end),
        "previous": (window.previous_start, window.previous_end),
    }
    previous_rows = {
        row.get("customer_id"): row
        for row in (update.impact if isinstance(update.impact, list) else [])
        if isinstance(row, dict)
    }
    # Alleen losse waarden (`_Site`, `spans`) gaan de threads in; de sessie blijft in deze thread.
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        metrics = list(pool.map(lambda site: _fetch(site, spans), sites))

    rows = [_row(site, metric, previous_rows.get(site.id)) for site, metric in zip(sites, metrics)]
    rows.sort(key=_sort_key)

    update.impact = rows
    update.impact_window = window.as_json()
    update.impact_measured_at = now
    update.impact_state = "ok"
    update.impact_message = None
    update.updated_at = now
    db.commit()
    return "ok"


def _is_due(update: GoogleUpdate, today: date) -> bool:
    """Meetbare update die de dagelijkse ronde (nog) meet: het opgeslagen venster is niet
    definitief en het plafond is hooguit `DUE_GRACE_DAYS` dagen gepasseerd."""
    stored = update.impact_window if isinstance(update.impact_window, dict) else {}
    if update.impact_state == "ok" and stored.get("final") is True:
        return False
    bounds = _bounds(update)
    if bounds is None:
        return False
    return (_last_data_day(today) - bounds[1]).days <= DUE_GRACE_DAYS


def measure_due(db: Session, *, today: date, now: datetime) -> dict[str, int]:
    """De dagelijkse ronde: werkt de toestand van niet-meetbare updates bij en meet de updates
    die aan de beurt zijn (`_is_due`). Commit per update.

    Antwoord: `{"measured", "pending", "skipped", "failed"}`. Levert een meting
    `not_configured` of `token_expired` op, dan krijgen de overige updates die aan de beurt zijn
    die toestand zonder aanroepen naar Google (en tellen als `failed`).
    """
    counts = {"measured": 0, "pending": 0, "skipped": 0, "failed": 0}
    blocked: tuple[str, str | None] | None = None
    updates = db.query(GoogleUpdate).order_by(GoogleUpdate.started_at, GoogleUpdate.id).all()
    for update in updates:
        update_id = update.id  # na een rollback is het object verlopen
        try:
            if pending_state(update, today) is not None:
                measure_update(db, update, today=today, now=now)
                counts["pending"] += 1
                continue
            if not _is_due(update, today):
                counts["skipped"] += 1
                continue
            if blocked is not None:
                _set_state(update, *blocked, now)
                db.commit()
                counts["failed"] += 1
                continue
            state = measure_update(db, update, today=today, now=now)
        except SoftTimeLimitExceeded:
            # De tijdslimiet van de taak is geen fout van één update: de ronde moet stoppen.
            db.rollback()
            raise
        except Exception:  # noqa: BLE001 - één update mag de ronde niet stoppen
            db.rollback()
            logger.exception("Google-updates: meten van update %s mislukt", update_id)
            counts["failed"] += 1
            continue
        if state == "ok":
            counts["measured"] += 1
        else:
            counts["failed"] += 1
            if state in BUREAU_FAILURES:
                blocked = (state, update.impact_message)
    return counts


__all__ = [
    "AFTER_END_DAYS",
    "DUE_GRACE_DAYS",
    "MAX_OPEN_DAYS",
    "MIN_BASELINE_CLICKS",
    "MIN_DAYS",
    "THRESHOLD_PCT",
    "Window",
    "classify",
    "measure_due",
    "measure_update",
    "pending_state",
    "window_for",
]
