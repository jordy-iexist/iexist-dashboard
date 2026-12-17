"""Scherm Posities: schatting uit Search Console voor de gevolgde zoekwoorden van één klant.

Sinds 2026-12-16 zien de trackers niet verder dan plek 30 (`position_history.depth_on`). Voor een
zoekwoord zonder gemeten positie ("30+") toont het scherm de gemiddelde positie uit Search Console
als schatting. Dit leest alleen; er wordt niets opgeslagen of gestart.

Opzet (zelfde als `from_search_console` in `rank_tracking/services/suggestions.py`):
- één Search Console-aanroep per klant: zoektermen (`query`) van de laatste SEARCH_CONSOLE_DAYS
  dagen, tot QUERY_MAX_ROWS rijen;
- gekoppeld op `keyword_key` aan de zoekwoorden uit `CustomerKeywordPosition` (per zoekwoord,
  locatie en zoekmachine de laatste rij; daar komt ook het volume vandaan). Vallen meerdere
  zoektermen op dezelfde sleutel, dan tellen vertoningen en klikken op en weegt de positie naar
  vertoningen;
- per zoekwoord (alleen met vertoningen): gemiddeld slechter dan DEPTH_LIMIT → opnemen (past bij
  "30+"); 30 of beter → alleen als `gsc_position_credible` het toelaat (anders is het een lokaal of
  gepersonaliseerd gemiddelde); anders weglaten.

Het antwoord heeft altijd een `state` zoals de Search Console-inzichten (ok, not_configured,
token_expired, no_property, property_inaccessible, error) met de bestaande melding; zonder koppeling
of property is dat geen fout maar een lege `keywords`. De opgehaalde zoektermen worden een uur
bewaard in de cache van `search_console_insights` (eigen sleutel, alleen bij succes).
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from app.db.models import CustomerKeywordPosition
from app.features.customers.rankings import gsc_position_credible, keyword_key
from app.features.customers.search_console_insights import STATE_MESSAGES, _cache_get, _cache_put
from app.features.customers.services.position_history import DEPTH_LIMIT, row_key
from app.features.launch_checklist.services.gsc_enrich import periods, resolve_property
from app.services.search_console import client as gsc
from app.services.search_console import sites as gsc_sites
from app.services.search_console.client import SearchConsoleServiceError

logger = logging.getLogger(__name__)

SEARCH_CONSOLE_DAYS = 28
# Plafond aan zoektermen per klant (één pagina van de API).
QUERY_MAX_ROWS = 25_000
CACHE_PREFIX = "positions_gsc"


def _result(state: str, message: str | None = None) -> dict[str, Any]:
    return {
        "state": state,
        "message": message or STATE_MESSAGES.get(state),
        "days": SEARCH_CONSOLE_DAYS,
        "keywords": {},
    }


def _failed(exc: SearchConsoleServiceError) -> dict[str, Any]:
    if exc.code in ("not_configured", "token_expired"):
        return _result(exc.code)
    return _result("error", str(exc))


def aggregate_queries(rows: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Zoektermen per `keyword_key`: `{sleutel: {impressions, clicks, position}}`.

    Dubbele sleutels: vertoningen en klikken opgeteld, positie gewogen naar vertoningen. Rijen
    zonder vertoningen vallen af.
    """
    totals: dict[str, list[float]] = {}  # sleutel → [vertoningen, klikken, positie × vertoningen]
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        text = row.get("query") or next(iter(row.get("keys") or []), None)
        key = keyword_key(text)
        impressions = float(row.get("impressions") or 0)
        position = float(row.get("position") or 0)
        if not key or impressions <= 0 or position <= 0:
            continue
        entry = totals.setdefault(key, [0.0, 0.0, 0.0])
        entry[0] += impressions
        entry[1] += float(row.get("clicks") or 0)
        entry[2] += position * impressions
    return {
        key: {"impressions": impressions, "clicks": clicks, "position": weighted / impressions}
        for key, (impressions, clicks, weighted) in totals.items()
    }


def _tracked_keywords(db: Session, customer_id: str) -> list[CustomerKeywordPosition]:
    """Per (keyword_key, locatie, zoekmachine) de laatste rij van de klant."""
    model = CustomerKeywordPosition
    latest = (
        db.query(model.keyword_key, model.location, model.engine, func.max(model.date).label("last_date"))
        .filter(model.customer_website_id == customer_id)
        .group_by(model.keyword_key, model.location, model.engine)
        .subquery()
    )
    return (
        db.query(model)
        .join(latest, and_(
            model.keyword_key == latest.c.keyword_key,
            model.location == latest.c.location,
            model.engine == latest.c.engine,
            model.date == latest.c.last_date,
        ))
        .filter(model.customer_website_id == customer_id)
        .all()
    )


def match_keywords(
    tracked: list[CustomerKeywordPosition], queries: dict[str, dict[str, float]], days: int = SEARCH_CONSOLE_DAYS
) -> dict[str, dict[str, Any]]:
    """De schatting per gevolgd zoekwoord (sleutel = `row_key`), volgens de regels bovenin."""
    out: dict[str, dict[str, Any]] = {}
    for row in tracked:
        found = queries.get(row.keyword_key)
        if not found or found["impressions"] <= 0:
            continue
        position = round(found["position"], 1)
        impressions = int(round(found["impressions"]))
        if position <= DEPTH_LIMIT and not gsc_position_credible(impressions, row.volume, days):
            continue
        out[row_key(row.keyword_key, row.location or "", row.engine or "")] = {
            "position": position,
            "impressions": impressions,
            "clicks": int(round(found["clicks"])),
        }
    return out


def _fetch_queries(site_url: str, start: date, end: date) -> dict[str, dict[str, float]]:
    rows, truncated = gsc.search_analytics_all(
        site_url, start, end, dimensions=("query",), page_size=QUERY_MAX_ROWS, max_rows=QUERY_MAX_ROWS,
    )
    if truncated:
        logger.info("Posities/Search Console: %s heeft meer dan %d zoektermen; afgekapt", site_url, QUERY_MAX_ROWS)
    return aggregate_queries(rows)


def _queries_for(customer: Any, start: date, end: date) -> dict[str, Any]:
    """`{"state", "message", "queries"}`: de zoektermen van de property van de klant (met cache).

    Bij "geen toegang" of "niet gevonden" één keer opnieuw met een verse lijst properties, zoals
    `customer_insights`.
    """
    base_url = str(customer.base_url or "")
    try:
        sites = gsc_sites.cached_sites()
    except SearchConsoleServiceError as exc:
        return _failed(exc)
    site_url, source = resolve_property(customer.gsc_property, base_url, sites)
    if not site_url:
        return _result("no_property")

    retried = False
    while True:
        key = (CACHE_PREFIX, site_url, start.isoformat(), end.isoformat())
        cached = _cache_get(key)
        if cached is not None:
            return cached
        try:
            queries = _fetch_queries(site_url, start, end)
        except SearchConsoleServiceError as exc:
            if exc.code not in ("forbidden", "not_found") or retried:
                return _failed(exc)
            retried = True
            try:
                sites = gsc_sites.cached_sites(refresh=True)
            except SearchConsoleServiceError:
                return _failed(exc)
            if source == "manual":
                if site_url not in {site["site_url"] for site in sites}:
                    return _result("property_inaccessible")
                return _failed(exc)
            new_url, new_source = resolve_property(None, base_url, sites)
            if not new_url:
                return _result("no_property")
            if new_url == site_url:
                return _failed(exc)
            site_url, source = new_url, new_source
            continue
        result = {**_result("ok"), "queries": queries}
        _cache_put(key, result)
        return result


def positions_search_console(db: Session, customer: Any, *, today: date | None = None) -> dict[str, Any]:
    """Het antwoord van `GET /api/customers/{id}/positions/search-console`.

    `customer` is een `CustomerWebsite` (gebruikt: `id`, `gsc_property`, `base_url`). Gooit geen
    fouten van Google: `{"state", "message", "days", "keywords"}`.
    """
    if not gsc.is_configured():
        return _result("not_configured")
    start, end = periods(today, SEARCH_CONSOLE_DAYS)["current"]
    try:
        fetched = _queries_for(customer, start, end)
    except Exception as exc:  # noqa: BLE001 — het scherm moet blijven werken
        logger.exception("Posities/Search Console: klant %s mislukt", getattr(customer, "id", None))
        return _result("error", f"Search Console niet opgehaald: {exc}")
    if fetched["state"] != "ok":
        return _result(fetched["state"], fetched.get("message"))
    result = _result("ok")
    result["keywords"] = match_keywords(_tracked_keywords(db, str(customer.id)), fetched["queries"])
    return result


__all__ = [
    "QUERY_MAX_ROWS",
    "SEARCH_CONSOLE_DAYS",
    "aggregate_queries",
    "match_keywords",
    "positions_search_console",
]
