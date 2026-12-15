"""Fase 3 › pagina › Overzicht: prestaties van één URL, live (niets wordt opgeslagen).

- Search Console met de filter `page equals <url>`: totalen over 90 dagen en de 90 dagen ervoor,
  klikken per week over 16 weken (dimensie `date`, gebundeld per week vanaf maandag) en de
  zoektermen van deze URL (top 10 op vertoningen).
- ProRankTracker: de gevolgde zoekwoorden waarvan `matchedurl` deze pagina is
  (`pipeline.same_page`), samengevoegd met de zoektermen uit Search Console op `keyword_key`.
- Het focuszoekwoord: positie uit ProRankTracker, met als terugval `customer_position` uit de
  laatste geslaagde Monitoring-run.
- Strepen in de grafiek: de dagen waarop aanpassingen voor deze URL zijn doorgevoerd
  (`SiteChange`, status doorgevoerd, op `url_key`).

De toestanden van Search Console volgen `customers/search_console_insights.py`: `ok |
not_configured | token_expired | no_property | property_inaccessible | error`. ProRankTracker en de
markeringen werken ook zonder Search Console. De antwoorden van Google en ProRankTracker worden
een uur in het geheugen bewaard (per property + URL + einddatum, en per site voor PRT).
"""
from __future__ import annotations

import copy
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from typing import Any, Callable

import httpx
from sqlalchemy.orm import Session

from app.core.dependencies import utc_now_iso
from app.db.models import CustomerWebsite, SiteChange
from app.features.competitor_analysis.services.pipeline import same_page
from app.features.customers.rankings import host_of, keyword_key, organic_rows, position
from app.features.customers.search_console_insights import STATE_MESSAGES, totals_of
from app.features.launch_checklist.services.discovery import url_key
from app.features.launch_checklist.services.gsc_enrich import periods, resolve_property
from app.services.search_console import client as gsc
from app.services.search_console import sites as gsc_sites
from app.services.search_console.client import SearchConsoleServiceError

DAYS = 90
WEEKS = 16
QUERY_ROWS = 250
TOP_QUERIES = 10
WORKERS = 4
PRT_TIMEOUT_SECONDS = 10.0
CACHE_TTL_SECONDS = 3600.0
CACHE_MAX_ITEMS = 300
DONE_STATUS = "doorgevoerd"

# --- cache ------------------------------------------------------------------------------

_cache_lock = threading.Lock()
_cache: OrderedDict[tuple[Any, ...], tuple[float, Any]] = OrderedDict()


def _cache_get(key: tuple[Any, ...]) -> Any | None:
    with _cache_lock:
        entry = _cache.get(key)
        if entry is None:
            return None
        if entry[0] <= time.monotonic():
            del _cache[key]
            return None
        _cache.move_to_end(key)
        return copy.deepcopy(entry[1])


def _cache_put(key: tuple[Any, ...], value: Any) -> None:
    with _cache_lock:
        _cache[key] = (time.monotonic() + CACHE_TTL_SECONDS, copy.deepcopy(value))
        _cache.move_to_end(key)
        while len(_cache) > CACHE_MAX_ITEMS:
            _cache.popitem(last=False)


def clear_cache() -> None:
    """Vergeet alle bewaarde antwoorden (voor tests)."""
    with _cache_lock:
        _cache.clear()


# --- pure hulpfuncties ------------------------------------------------------------------

def page_filter(url: str) -> list[dict[str, str]]:
    return [{"dimension": "page", "operator": "equals", "expression": url}]


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def weekly_clicks(rows: list[dict[str, Any]], end: date, weeks: int = WEEKS) -> list[dict[str, Any]]:
    """Klikken per week (maandag als `week`), de laatste `weeks` weken t/m `end`; lege weken = 0."""
    last = week_start(end)
    starts = [last - timedelta(weeks=i) for i in range(weeks - 1, -1, -1)]
    totals = {start: 0 for start in starts}
    for row in rows:
        keys = row.get("keys") or []
        try:
            day = date.fromisoformat(str(keys[0]))
        except (IndexError, ValueError):
            continue
        start = week_start(day)
        if start in totals:
            totals[start] += int(round(float(row.get("clicks") or 0)))
    return [{"week": start.isoformat(), "clicks": totals[start]} for start in starts]


def prt_rows_for_page(rows: list[dict[str, Any]], page_url: str) -> list[dict[str, Any]]:
    """PRT-rijen waarvan `matchedurl` deze pagina is; per zoekwoord de beste positie."""
    best: dict[str, dict[str, Any]] = {}
    for row in rows:
        matched = str(row.get("matchedurl") or "").strip()
        if not matched or matched == "None" or not same_page(matched, page_url):
            continue
        key = keyword_key(row.get("name"))
        if not key:
            continue
        current = best.get(key)
        rank = position(row.get("rank"))
        if current is None or (rank is not None and (position(current.get("rank")) or 999) > rank):
            best[key] = row
    return list(best.values())


def _change(previous: Any, current: Any) -> float | None:
    """Positieverschil: positief = gestegen (vorige positie − huidige)."""
    if previous is None or current is None:
        return None
    return round(float(previous) - float(current), 1)


def merge_keywords(
    prt_rows: list[dict[str, Any]],
    queries: list[dict[str, Any]],
    queries_previous: list[dict[str, Any]],
    *,
    top: int = TOP_QUERIES,
) -> list[dict[str, Any]]:
    """Zoekwoorden van deze URL: alle PRT-zoekwoorden plus de top `top` zoektermen uit Search
    Console (op vertoningen), samengevoegd op `keyword_key`.

    Positie en verandering komen uit PRT (`monthagorank`) als het zoekwoord daar gevolgd wordt
    (`source` "prt"), anders uit Search Console (gemiddelde positie, verschil met de periode
    ervoor; `source` "gsc"). Vertoningen en klikken altijd uit Search Console.
    """
    gsc_rows = {keyword_key((r.get("keys") or [""])[0]): r for r in queries if r.get("keys")}
    gsc_prev = {keyword_key((r.get("keys") or [""])[0]): r for r in queries_previous if r.get("keys")}
    top_keys = [
        keyword_key(r["keys"][0])
        for r in sorted(queries, key=lambda r: (-float(r.get("impressions") or 0), -float(r.get("clicks") or 0)))
        if r.get("keys")
    ][:top]
    out: dict[str, dict[str, Any]] = {}
    for row in prt_rows:
        key = keyword_key(row.get("name"))
        rank, month = position(row.get("rank")), position(row.get("monthagorank"))
        gsc_row = gsc_rows.get(key)
        out[key] = {
            "keyword": " ".join(str(row.get("name") or "").split()),
            "position": float(rank) if rank is not None else None,
            "change": _change(month, rank),
            "impressions": int(round(gsc_row["impressions"])) if gsc_row else None,
            "clicks": int(round(gsc_row["clicks"])) if gsc_row else None,
            "source": "prt",
        }
    for key in top_keys:
        if key in out:
            continue
        row = gsc_rows[key]
        impressions = int(round(row["impressions"]))
        current = round(row["position"], 1) if impressions else None
        prev = gsc_prev.get(key)
        prev_position = round(prev["position"], 1) if prev and prev.get("impressions") else None
        out[key] = {
            "keyword": row["keys"][0],
            "position": current,
            "change": _change(prev_position, current),
            "impressions": impressions,
            "clicks": int(round(row["clicks"])),
            "source": "gsc",
        }
    return sorted(out.values(), key=lambda r: (-(r["impressions"] or 0), r["position"] is None,
                                                r["position"] or 0, keyword_key(r["keyword"])))


def markers_of(changes: list[Any]) -> list[dict[str, Any]]:
    """Doorgevoerde aanpassingen per dag: `{date, label}`; meerdere op één dag samengevoegd."""
    per_day: dict[str, list[str]] = {}
    for row in changes:
        moment = getattr(row, "done_at", None) or getattr(row, "updated_at", None)
        if moment is None:
            continue
        per_day.setdefault(moment.date().isoformat(), []).append(str(getattr(row, "title", "") or "Aanpassing"))
    out = []
    for day in sorted(per_day):
        titles = per_day[day]
        label = titles[0] if len(titles) == 1 else f"{len(titles)} aanpassingen doorgevoerd"
        out.append({"date": day, "label": label})
    return out


def focus_position(
    keyword: str | None,
    prt_rows: list[dict[str, Any]],
    monitor: tuple[int | None, datetime | None, bool] | None,
    *,
    checked_at: str | None,
) -> dict[str, Any]:
    """Positie van het focuszoekwoord: PRT (alle rijen van de site), anders Monitoring.

    `monitor` = (positie, moment van de run, zoekwoord stond in de run) of None.
    """
    result: dict[str, Any] = {"keyword": keyword, "position": None, "previous": None, "source": None,
                              "checked_at": None}
    key = keyword_key(keyword)
    if not key:
        return result
    best: dict[str, Any] | None = None
    for row in prt_rows:
        if keyword_key(row.get("name")) != key:
            continue
        rank = position(row.get("rank"))
        if best is None or (rank is not None and (position(best.get("rank")) or 999) > rank):
            best = row
    if best is not None:
        result.update(position=position(best.get("rank")), previous=position(best.get("monthagorank")),
                      source="prt", checked_at=checked_at)
        return result
    if monitor is not None and monitor[2]:
        moment = monitor[1]
        result.update(position=monitor[0], source="monitoring",
                      checked_at=moment.isoformat() if moment is not None else None)
    return result


# --- ophalen ----------------------------------------------------------------------------

def _prt_rows(base_url: str) -> tuple[str, list[dict[str, Any]], str | None]:
    key = ("prt", host_of(base_url))
    cached = _cache_get(key)
    if cached is not None:
        return cached
    with httpx.Client(timeout=PRT_TIMEOUT_SECONDS) as client:
        result = organic_rows(base_url, client=client)
    if result[0] in ("ok", "not_tracked"):
        _cache_put(key, result)
    return result


def _fetch_gsc(site_url: str, url: str, spans: dict[str, tuple[date, date]]) -> dict[str, Any]:
    """Alle Search Console-aanroepen voor één URL, parallel (één service per thread)."""
    local = threading.local()
    current, previous = spans["current"], spans["previous"]
    weeks_start = week_start(current[1]) - timedelta(weeks=WEEKS - 1)
    filters = page_filter(url)

    def service() -> Any:
        if getattr(local, "service", None) is None:
            local.service = gsc.get_service()
        return local.service

    jobs: dict[str, Callable[[], Any]] = {
        "totals": lambda: gsc.search_analytics(site_url, *current, dimension_filters=filters, service=service()),
        "totals_previous": lambda: gsc.search_analytics(site_url, *previous, dimension_filters=filters,
                                                        service=service()),
        "daily": lambda: gsc.search_analytics(site_url, weeks_start, current[1], dimensions=("date",),
                                              row_limit=WEEKS * 7 + 7, dimension_filters=filters,
                                              service=service()),
        "queries": lambda: gsc.search_analytics(site_url, *current, dimensions=("query",), row_limit=QUERY_ROWS,
                                                dimension_filters=filters, service=service()),
        "queries_previous": lambda: gsc.search_analytics(site_url, *previous, dimensions=("query",),
                                                         row_limit=QUERY_ROWS, dimension_filters=filters,
                                                         service=service()),
    }

    def run(job: Callable[[], Any]) -> Any:
        try:
            return job()
        except SearchConsoleServiceError as exc:
            return exc

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = {name: pool.submit(run, job) for name, job in jobs.items()}
        return {name: future.result() for name, future in futures.items()}


def _state(state: str, message: str | None = None) -> dict[str, Any]:
    return {"state": state, "message": message or STATE_MESSAGES.get(state)}


def _failed(exc: SearchConsoleServiceError) -> dict[str, Any]:
    if exc.code in ("not_configured", "token_expired"):
        return _state(exc.code)
    return _state("error", str(exc))


def search_console_part(customer: Any, url: str, *, today: date | None = None) -> dict[str, Any]:
    """`{state, message, totals, weekly, queries, queries_previous}` voor één URL."""
    spans = periods(today, DAYS)
    empty = {"totals": None, "weekly": [], "queries": [], "queries_previous": []}
    if not gsc.is_configured():
        return {**_state("not_configured"), **empty}
    base_url = str(customer.base_url or "")
    try:
        sites = gsc_sites.cached_sites()
    except SearchConsoleServiceError as exc:
        return {**_failed(exc), **empty}
    site_url, source = resolve_property(customer.gsc_property, base_url, sites)
    if not site_url:
        return {**_state("no_property"), **empty}

    retried = False
    while True:
        key = ("gsc", site_url, url, spans["current"][1].isoformat())
        cached = _cache_get(key)
        if cached is not None:
            return cached
        data = _fetch_gsc(site_url, url, spans)
        totals = data["totals"]
        if not isinstance(totals, SearchConsoleServiceError):
            break
        if totals.code not in ("forbidden", "not_found") or retried:
            return {**_failed(totals), **empty}
        retried = True
        try:
            sites = gsc_sites.cached_sites(refresh=True)
        except SearchConsoleServiceError:
            return {**_failed(totals), **empty}
        if source == "manual":
            if site_url not in {site["site_url"] for site in sites}:
                return {**_state("property_inaccessible"), **empty}
            return {**_failed(totals), **empty}
        new_url, new_source = resolve_property(None, base_url, sites)
        if not new_url:
            return {**_state("no_property"), **empty}
        if new_url == site_url:
            return {**_failed(totals), **empty}
        site_url, source = new_url, new_source

    previous = data["totals_previous"]
    totals_out = totals_of(totals)
    totals_out["prev"] = None if isinstance(previous, Exception) else totals_of(previous)
    complete = all(not isinstance(data[name], Exception) for name in data)
    result = {
        **_state("ok"),
        "totals": totals_out,
        "weekly": [] if isinstance(data["daily"], Exception) else weekly_clicks(data["daily"], spans["current"][1]),
        "queries": [] if isinstance(data["queries"], Exception) else data["queries"],
        "queries_previous": [] if isinstance(data["queries_previous"], Exception) else data["queries_previous"],
    }
    if complete:
        _cache_put(key, result)
    return result


def _monitor_position(db: Session, customer_id: str, keyword: str | None) -> tuple[int | None, datetime | None, bool] | None:
    from app.features.competitor_monitor.services import history, runs

    key = keyword_key(keyword)
    if not key:
        return None
    run = runs.latest_done_run(db, customer_id)
    if run is None:
        return None
    for serp in history.stored_serps(run.keywords):
        if keyword_key(serp.keyword) == key:
            return serp.customer_position, run.finished_at or run.started_at, True
    return None


def done_changes(db: Session, customer_id: str, page_url: str) -> list[SiteChange]:
    return (
        db.query(SiteChange)
        .filter(SiteChange.customer_website_id == customer_id, SiteChange.url_key == url_key(page_url),
                SiteChange.status == DONE_STATUS)
        .all()
    )


def page_performance(
    db: Session, customer: CustomerWebsite, page_url: str, focus_keyword: str | None, *, today: date | None = None
) -> dict[str, Any]:
    """Het antwoord van `GET /content-pages/{id}/performance` (zie `PagePerformanceResponse`)."""
    with ThreadPoolExecutor(max_workers=2) as pool:
        gsc_future = pool.submit(search_console_part, customer, page_url, today=today)
        prt_future = pool.submit(_prt_rows, str(customer.base_url or ""))
        gsc_part = gsc_future.result()
        prt_state, prt_rows, prt_message = prt_future.result()

    page_rows = prt_rows_for_page(prt_rows, page_url) if prt_state == "ok" else []
    keywords = merge_keywords(page_rows, gsc_part["queries"], gsc_part["queries_previous"])
    monitor = _monitor_position(db, customer.id, focus_keyword)
    focus = focus_position(focus_keyword, prt_rows if prt_state == "ok" else [], monitor,
                           checked_at=utc_now_iso())
    return {
        "state": gsc_part["state"],
        "message": gsc_part["message"],
        "prt_state": prt_state,
        "prt_message": prt_message,
        "totals": gsc_part["totals"],
        "weekly": gsc_part["weekly"],
        "markers": markers_of(done_changes(db, customer.id, page_url)),
        "keywords": keywords,
        "focus": focus,
    }


__all__ = [
    "clear_cache",
    "focus_position",
    "markers_of",
    "merge_keywords",
    "page_performance",
    "prt_rows_for_page",
    "search_console_part",
    "weekly_clicks",
]
