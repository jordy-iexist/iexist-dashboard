"""Momentopname van de ProRankTracker-posities per klant voor het bureau-overzicht.

Een live aanroep per klant bij elk bezoek is bij twintig klanten te traag, dus de stand wordt
dagelijks om 07:00 (Celery beat) en via de knop "Posities vernieuwen" opgeslagen in
`CustomerRankSnapshot`. De rijen komen uit `organic_rows` van het klantdashboard (alleen GET,
kost geen quota) en worden op dezelfde manier geteld als `summarize`: per rij, zodat de cijfers
gelijk zijn aan het klantdashboard.

Regel "Daling": een organisch zoekwoord dat een maand geleden in de top 20 stond en nu 5 of meer
plekken lager staat, of dat een maand geleden in de top 10 stond en daar nu uit is. "NTH" (niet
in de top 100) en een lege positie tellen als 101. Een zoekwoord dat meerdere keren gevolgd wordt
(andere locatie of zoekmachine) telt voor een daling één keer: de grootste daling.

Dezelfde ronde slaat daarna per klant met state `ok` de posities per zoekwoord op voor het scherm
Posities (`features/customers/services/position_history.py`). Een fout daarbij wordt gelogd en
raakt de momentopnamen niet. `refresh_customer` doet hetzelfde voor één klant (knop op Posities).
Een klant waarvan de posities opgeslagen zijn maar die nog geen backfill-rijen heeft, wordt daarna
één keer teruggevuld uit de geschiedenis van ProRankTracker (Celery-taak, `_start_backfills`).
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import CustomerRankSnapshot, CustomerWebsite
from app.features.customers.rankings import (
    UNEXPECTED_MESSAGE,
    is_organic,
    keyword_key,
    organic_rows,
    position,
)
from app.features.customers.services.position_history import (
    local_today,
    rows_to_positions,
    store_positions,
)

logger = logging.getLogger(__name__)

# Positie voor "NTH" of leeg: net buiten de top 100.
NOT_RANKED = 101
# Een maand geleden in de top 20 ...
DROP_WATCH_LIMIT = 20
# ... en nu minstens zoveel plekken gezakt ...
DROP_MIN_PLACES = 5
# ... of uit de top 10 gevallen.
TOP10 = 10
# Gelijktijdige aanroepen naar ProRankTracker.
MAX_WORKERS = 4

# Fouten van ProRankTracker die voor het hele bureau gelden (token geweigerd of geen toegang). Ze
# komen als melding uit `organic_rows`; zie de foutteksten in services/proranktracker/client.py.
TOKEN_ERROR_MARKERS: tuple[str, ...] = ("weigert het API-token", "staat deze aanvraag niet toe")

STATES: tuple[str, ...] = ("ok", "not_configured", "not_tracked", "error")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def is_token_error(message: str | None) -> bool:
    """Of de melding van een mislukte ophaalpoging over het API-token van het bureau gaat."""
    text = str(message or "")
    return any(marker in text for marker in TOKEN_ERROR_MARKERS)


def _has_month_ago(row: dict[str, Any]) -> bool:
    value = row.get("monthagorank")
    return value is not None and str(value).strip() != ""


def _url(value: Any) -> str | None:
    text = str(value or "").strip()
    return None if not text or text.lower() in ("none", "null") else text


def snapshot_from_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Tellers en dalingen uit de zoekwoordrijen van ProRankTracker (puur, geen netwerk).

    Antwoord: `{"keywords", "top10", "top10_month_ago", "drops"}`. Alleen organische rijen tellen.
    `keywords` en `top10` tellen per rij, zoals `summarize`. `top10_month_ago` is None als geen
    enkele rij een positie van een maand geleden heeft (ook geen "NTH"). `drops` is een lijst
    `{keyword, rank, month_ago_rank, url}`, grootste daling eerst; `rank` None = niet in de top 100.
    """
    organic = [row for row in rows or [] if isinstance(row, dict) and is_organic(row)]
    top10 = sum(1 for row in organic if (position(row.get("rank")) or NOT_RANKED) <= TOP10)
    top10_month_ago = None
    if any(_has_month_ago(row) for row in organic):
        top10_month_ago = sum(
            1 for row in organic if (position(row.get("monthagorank")) or NOT_RANKED) <= TOP10
        )

    best: dict[str, tuple[int, dict[str, Any]]] = {}
    for row in organic:
        key = keyword_key(row.get("name"))
        if not key:
            continue
        month = position(row.get("monthagorank")) or NOT_RANKED
        if month > DROP_WATCH_LIMIT:
            continue
        rank = position(row.get("rank"))
        now = rank or NOT_RANKED
        drop = now - month
        if drop < DROP_MIN_PLACES and not (month <= TOP10 < now):
            continue
        current = best.get(key)
        # Grootste daling; bij gelijke daling de beste positie van een maand geleden.
        if current is None or (drop, -month) > (current[0], -current[1]["month_ago_rank"]):
            best[key] = (drop, {
                "keyword": " ".join(str(row.get("name")).split()),
                "rank": rank,
                "month_ago_rank": month,
                "url": _url(row.get("matchedurl")),
            })
    drops = sorted(
        best.values(), key=lambda item: (-item[0], item[1]["month_ago_rank"], keyword_key(item[1]["keyword"]))
    )
    return {
        "keywords": len(organic),
        "top10": top10,
        "top10_month_ago": top10_month_ago,
        "drops": [drop for _, drop in drops],
    }


def _fetch(base_url: str) -> tuple[str, list[dict[str, Any]], str | None]:
    """`organic_rows` voor één klant; draait in een thread en raakt de database niet."""
    try:
        return organic_rows(base_url)
    except Exception:  # organic_rows vangt de bekende fouten zelf; dit is het vangnet
        logger.exception("Bureau-overzicht: posities van %s niet opgehaald", base_url)
        return "error", [], UNEXPECTED_MESSAGE


def _values(state: str, rows: list[dict[str, Any]], message: str | None) -> dict[str, Any]:
    """De kolommen van de momentopname voor één ophaalresultaat."""
    empty = {"state": state, "message": message, "keywords": None, "top10": None,
             "top10_month_ago": None, "drops": []}
    if state != "ok":
        return empty
    try:
        data = snapshot_from_rows(rows)
    except (AttributeError, KeyError, TypeError, ValueError):  # onverwachte vorm van het antwoord
        return {**empty, "state": "error", "message": UNEXPECTED_MESSAGE}
    return {"state": "ok", "message": None, **data}


def _store(db: Session, results: dict[str, dict[str, Any]], now: datetime) -> None:
    existing = {
        snapshot.customer_website_id: snapshot
        for snapshot in db.query(CustomerRankSnapshot)
        .filter(CustomerRankSnapshot.customer_website_id.in_(list(results)))
        .all()
    } if results else {}
    for customer_id, values in results.items():
        snapshot = existing.get(customer_id)
        if snapshot is None:
            snapshot = CustomerRankSnapshot(customer_website_id=customer_id, created_at=now)
            db.add(snapshot)
        for name, value in values.items():
            setattr(snapshot, name, value)
        snapshot.fetched_at = now
        snapshot.updated_at = now
    db.commit()


def _store_snapshots(db: Session, results: dict[str, dict[str, Any]], now: datetime) -> None:
    try:
        _store(db, results, now)
    except IntegrityError:
        # Tegelijk aangemaakt door een andere ronde (taak en knop): nog één keer, nu als update.
        db.rollback()
        _store(db, results, now)


def _store_history(db: Session, rows_by_customer: dict[str, list[dict[str, Any]]], now: datetime) -> int:
    """Slaat de posities per zoekwoord op voor het scherm Posities. Commit; gooit nooit.

    Elke klant krijgt een eigen savepoint: een fout bij één klant wordt gelogd en de andere
    klanten (en de al opgeslagen momentopnamen) blijven staan. Antwoord: het aantal klanten
    waarvoor het lukte.
    """
    day = local_today(now)
    stored = 0
    for customer_id, rows in rows_by_customer.items():
        try:
            with db.begin_nested():
                store_positions(db, customer_id, rows_to_positions(rows), day, tracker="prt", source="daily")
            stored += 1
        except Exception:
            logger.exception("Posities: geschiedenis van klant %s niet opgeslagen", customer_id)
        # Ook de lijst met gevolgde zoekwoorden bijwerken (nieuw in PRT → gevolgd, "in afwachting"
        # → actief). Eigen savepoint: een fout hier laat de posities hierboven staan.
        try:
            from app.features.rank_tracking.services.tracked import sync_prt_keywords

            with db.begin_nested():
                sync_prt_keywords(db, customer_id, rows, state="ok", now=now)
        except Exception:
            logger.exception("Posities: gevolgde zoekwoorden van klant %s niet bijgewerkt", customer_id)
    try:
        db.commit()
    except Exception:
        logger.exception("Posities: geschiedenis niet opgeslagen")
        db.rollback()
        return stored
    _start_backfills(db, list(rows_by_customer))
    return stored


def _start_backfills(db: Session, customer_ids: list[str]) -> None:
    """Start het terugvullen voor klanten zonder backfill-rijen (één keer; zie
    customers/worker/backfill.py). Gooit nooit."""
    if not customer_ids:
        return
    try:
        from app.features.customers.worker.backfill import schedule_missing_backfills

        started = schedule_missing_backfills(db, customer_ids)
        if started:
            logger.info("Posities: terugvullen gestart voor %d klant(en).", len(started))
    except Exception:
        logger.exception("Posities: terugvullen niet gestart")


def refresh_customer(db: Session, customer_id: str, *, now: datetime | None = None) -> dict[str, Any]:
    """Haalt de posities van één klant op: momentopname + positiegeschiedenis. Commit.

    Voor de knop "Vernieuwen" op het scherm Posities. Antwoord: `{"state", "message"}` zoals in
    de momentopname; een onbekende klant geeft `state = "error"`.
    """
    now = now or _now()
    customer = db.query(CustomerWebsite.id, CustomerWebsite.base_url).filter(
        CustomerWebsite.id == customer_id
    ).first()
    if customer is None:
        return {"state": "error", "message": "Klant niet gevonden."}
    state, rows, message = _fetch(str(customer.base_url or ""))
    values = _values(state, rows, message)
    _store_snapshots(db, {customer_id: values}, now)
    if state == "ok" and values["state"] == "ok":
        _store_history(db, {customer_id: rows}, now)
    return {"state": values["state"], "message": values["message"]}


def refresh_all(db: Session, *, now: datetime | None = None) -> dict[str, int]:
    """Haalt de posities van alle klanten op en slaat per klant de momentopname op. Commit.

    Alleen de aanroepen naar ProRankTracker lopen parallel (MAX_WORKERS threads); de database
    wordt daarna in deze sessie bijgewerkt. Een fout bij één klant wordt `state = "error"` voor
    die klant en stopt de rest niet. Antwoord: het aantal klanten per state.
    """
    now = now or _now()
    customers = db.query(CustomerWebsite.id, CustomerWebsite.base_url).all()
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        fetched = list(pool.map(_fetch, [str(base_url or "") for _id, base_url in customers]))
    results = {
        customer_id: _values(*result) for (customer_id, _base_url), result in zip(customers, fetched)
    }
    _store_snapshots(db, results, now)
    _store_history(db, {
        customer_id: rows
        for (customer_id, _base_url), (state, rows, _message) in zip(customers, fetched)
        if state == "ok" and results[customer_id]["state"] == "ok"
    }, now)
    counts = {state: 0 for state in STATES}
    for values in results.values():
        counts[values["state"]] = counts.get(values["state"], 0) + 1
    return counts


__all__ = [
    "DROP_MIN_PLACES",
    "DROP_WATCH_LIMIT",
    "NOT_RANKED",
    "is_token_error",
    "refresh_all",
    "refresh_customer",
    "snapshot_from_rows",
]
