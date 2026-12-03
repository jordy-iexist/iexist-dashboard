"""Ophalen voor het scherm Clusters: ProRankTracker en Search Console (geen Ahrefs).

Drie stappen, in de volgorde van de worker:
1. `collect_tracked`: de gevolgde zoekwoorden uit ProRankTracker (zoekwoord, positie, rankende
   URL en volume), één per zoekwoord (beste positie wint). Optioneel: geen PRT-koppeling, geen
   gevolgde zoekwoorden of een fout → lege lijst met een melding (de run gaat door).
2. `collect_queries`: één Search Console-aanroep (dimensies query + page) over de laatste
   `QUERY_DAYS` dagen. De ruwe rijen zijn de bron van de zoekwoordenlijst
   (`cluster_compute.merge_keywords`), de pagina's (`own_pages`) en de kannibalisatiekandidaten
   (`cannibalization_candidates`). Gooit nooit: zonder koppeling, property of bij een fout een
   `gsc_state` met melding.
3. `collect_gsc`: weekdata (dimensies date + page, filter query equals zoekwoord) over de laatste
   `GSC_WEEKS` volle weken (ma–zo), alleen voor de kannibalisatiekandidaten, parallel met één
   service per thread. Gooit nooit.

De run faalt alleen als ProRankTracker én Search Console geen zoekwoorden opleveren (dat beslist
de worker, met `no_keywords_message`). Geen databasecode: de worker bewaart het resultaat.
"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from celery.exceptions import SoftTimeLimitExceeded

from app.features.customers import rankings
from app.features.customers.quick_wins import best_prt, convert_prt
from app.features.launch_checklist.services.gsc_enrich import periods, resolve_property
from app.services.search_console import client as gsc
from app.services.search_console import sites as gsc_sites
from app.services.search_console.client import SearchConsoleServiceError

# --- Search Console ---------------------------------------------------------------------------

QUERY_DAYS = 90
# query × page over 90 dagen: ruim genoeg voor een mkb-site; daarboven valt de staart weg.
QUERY_MAX_ROWS = 25_000
GSC_WEEKS = 6
GSC_WORKERS = 4
# Rijen per zoekwoord: 42 dagen × een handvol pagina's; ruim genoeg voor één aanroep.
GSC_MAX_ROWS = 25_000

PRT_MESSAGES: dict[str, str] = {
    "not_configured": "ProRankTracker is niet gekoppeld (PRORANKTRACKER_API_X_TOKEN ontbreekt in de "
                      "backend-configuratie).",
    "not_tracked": "Er worden voor deze site geen zoekwoorden gevolgd in ProRankTracker.",
}

GSC_MESSAGES: dict[str, str] = {
    "not_configured": "Search Console is niet gekoppeld (GSC_CLIENT_ID, GSC_CLIENT_SECRET of GSC_REFRESH_TOKEN "
                      "ontbreekt), dus alleen de gevolgde zoekwoorden zijn ingedeeld en kannibalisatie is niet "
                      "te zien.",
    "no_property": "Deze site staat niet in Search Console (of het Google-account van het bureau heeft er geen "
                   "toegang toe), dus alleen de gevolgde zoekwoorden zijn ingedeeld en kannibalisatie is niet "
                   "te zien.",
    "error": "Search Console-gegevens niet opgehaald ({detail}), dus alleen de gevolgde zoekwoorden zijn "
             "ingedeeld en kannibalisatie is niet te zien.",
}

NO_KEYWORDS_MESSAGE = ("Geen zoekwoorden om in te delen: {prt} {gsc} Volg zoekwoorden in ProRankTracker of "
                       "koppel de site in Search Console.")
NO_GSC_QUERIES = "Search Console gaf geen zoektermen buiten de merknaam."


class ClusterCollectError(Exception):
    """Ophalen kan niet verder; `str(exc)` is de Nederlandse melding voor de run."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


# =============================================================================================
# 1. ProRankTracker
# =============================================================================================


def collect_tracked(base_url: str) -> tuple[list[dict[str, Any]], str | None]:
    """(gevolgde zoekwoorden, melding). Volume aflopend (zonder volume achteraan).

    Elk zoekwoord: `{"keyword", "keyword_key", "volume", "position", "ranking_url"}`; `position`
    is None buiten de top 100. Zonder PRT-data een lege lijst met de reden; gooit nooit.
    """
    state, rows, message = rankings.organic_rows(base_url)
    if state != "ok":
        return [], message or PRT_MESSAGES.get(state) or rankings.UNEXPECTED_MESSAGE
    out: list[dict[str, Any]] = []
    try:
        for key, raw in best_prt(rows).items():
            row = convert_prt(raw)
            if not row["keyword"]:
                continue
            out.append({
                "keyword": " ".join(row["keyword"].split()),
                "keyword_key": key,
                "volume": row["volume"],
                "position": row["position"],
                "ranking_url": row["url"] if row["position"] is not None else None,
            })
    except (AttributeError, KeyError, TypeError, ValueError):
        return [], rankings.UNEXPECTED_MESSAGE
    if not out:
        return [], PRT_MESSAGES["not_tracked"]
    out.sort(key=lambda r: (r["volume"] is None, -(r["volume"] or 0), r["keyword_key"]))
    return out, None


# =============================================================================================
# 2. Search Console: zoektermen met pagina (90 dagen)
# =============================================================================================


@dataclass
class QueryResult:
    """`state`: ok | no_property | not_configured | error. `rows`: `{"query", "page",
    "impressions", "clicks", "position"}` (ruw, ook merkzoektermen)."""

    state: str
    message: str | None = None
    property: str | None = None
    rows: list[dict[str, Any]] = field(default_factory=list)
    truncated: bool = False


def _message(state: str, detail: Any = None) -> str:
    return GSC_MESSAGES[state].format(detail=detail or "onbekende fout")


def _site_url(customer: Any) -> tuple[str | None, str | None, Any]:
    """(property, None, None) of (None, foutstatus, detail); gooit `SearchConsoleServiceError` niet door."""
    try:
        sites = gsc_sites.cached_sites()
    except SearchConsoleServiceError as exc:
        return None, ("not_configured" if exc.code == "not_configured" else "error"), exc
    site_url, _source = resolve_property(getattr(customer, "gsc_property", None),
                                         str(getattr(customer, "base_url", "") or ""), sites)
    return (site_url, None, None) if site_url else (None, "no_property", None)


def page_url(value: Any) -> str:
    """De pagina zonder querystring en #-deel: Search Console geeft soms "/epe/?nocache=1" los van
    "/epe/", maar het is dezelfde pagina."""
    text = str(value or "").strip()
    parts = urlsplit(text)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", "")) if parts.netloc else text.split("?")[0].split("#")[0]


def _query_rows(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in raw:
        keys = row.get("keys") or []
        if len(keys) < 2 or not keys[0] or not keys[1]:
            continue
        out.append({"query": str(keys[0]), "page": page_url(keys[1]), "impressions": float(row.get("impressions") or 0),
                    "clicks": float(row.get("clicks") or 0), "position": float(row.get("position") or 0)})
    return out


def query_period(today: date | None = None) -> tuple[date, date]:
    """De laatste `QUERY_DAYS` dagen met Search Console-data (rekening houdend met de vertraging)."""
    return periods(today, QUERY_DAYS)["current"]


def collect_queries(customer: Any, today: date | None = None) -> QueryResult:
    """Zoekterm × pagina over de laatste `QUERY_DAYS` dagen. `customer` is een `CustomerWebsite`
    (gebruikt: `gsc_property`, `base_url`). Gooit nooit (behalve de soft time limit van Celery)."""
    if not gsc.is_configured():
        return QueryResult(state="not_configured", message=_message("not_configured"))
    try:
        site_url, failure, detail = _site_url(customer)
        if failure:
            return QueryResult(state=failure, message=_message(failure, detail))
        start, end = query_period(today)
        try:
            raw, truncated = gsc.search_analytics_all(site_url, start, end, dimensions=("query", "page"),
                                                      max_rows=QUERY_MAX_ROWS)
        except SearchConsoleServiceError as exc:
            if exc.code in ("forbidden", "not_found"):
                return QueryResult(state="no_property", message=_message("no_property"), property=site_url)
            return QueryResult(state="error", message=_message("error", exc), property=site_url)
    except SoftTimeLimitExceeded:
        raise
    except Exception as exc:  # noqa: BLE001 - Search Console mag de run nooit laten falen
        return QueryResult(state="error", message=_message("error", type(exc).__name__))
    return QueryResult(state="ok", property=site_url, rows=_query_rows(raw), truncated=truncated)


def no_keywords_message(prt_message: str | None, queries: QueryResult) -> str:
    """De melding als ProRankTracker én Search Console geen zoekwoorden opleveren."""
    prt = prt_message or PRT_MESSAGES["not_tracked"]
    gsc_text = queries.message if queries.state != "ok" and queries.message else NO_GSC_QUERIES
    return NO_KEYWORDS_MESSAGE.format(prt=prt, gsc=gsc_text)


# =============================================================================================
# 3. Search Console: weekdata voor de kannibalisatiekandidaten
# =============================================================================================


def gsc_weeks(today: date | None = None) -> list[dict[str, str]]:
    """De laatste `GSC_WEEKS` volle weken (ma–zo), oud → nieuw, eindigend met de laatste volle
    zondag vóór vandaag. Per week `{"key": "2026-W40", "label": "wk 40", "start", "end"}`."""
    today = today or _now().date()
    last_sunday = today - timedelta(days=today.weekday() + 1)
    first_monday = last_sunday - timedelta(days=7 * GSC_WEEKS - 1)
    weeks: list[dict[str, str]] = []
    for index in range(GSC_WEEKS):
        start = first_monday + timedelta(days=7 * index)
        year, week, _ = start.isocalendar()
        weeks.append({"key": f"{year}-W{week:02d}", "label": f"wk {week}", "start": start.isoformat(),
                      "end": (start + timedelta(days=6)).isoformat()})
    return weeks


@dataclass
class GscResult:
    """`state`: ok | no_property | not_configured | error. `rows`: keyword_key → rijen
    `{"date", "page", "impressions", "clicks", "position"}`. `failed`: zoekwoorden waarvan de
    aanroep mislukte terwijl de rest lukte."""

    state: str
    message: str | None = None
    property: str | None = None
    rows: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    failed: list[str] = field(default_factory=list)


def _state(state: str, detail: Any = None) -> GscResult:
    return GscResult(state=state, message=_message(state, detail))


def _query_filter(keyword_key: str) -> list[dict[str, str]]:
    return [{"dimension": "query", "operator": "equals", "expression": keyword_key}]


def _rows(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in raw:
        keys = row.get("keys") or []
        if len(keys) < 2 or not keys[1]:
            continue
        out.append({"date": keys[0], "page": page_url(keys[1]), "impressions": float(row.get("impressions") or 0),
                    "clicks": float(row.get("clicks") or 0), "position": float(row.get("position") or 0)})
    return out


def _fetch_keywords(site_url: str, keys: list[str], start: date, end: date) -> dict[str, Any]:
    """Per keyword_key de rijen of de `SearchConsoleServiceError`; na een fatale fout worden de
    resterende aanroepen overgeslagen (None). Eén Search Console-service per thread."""
    local = threading.local()
    stop = threading.Event()

    def service() -> Any:
        if getattr(local, "service", None) is None:
            local.service = gsc.get_service()
        return local.service

    def run(key: str) -> Any:
        if stop.is_set():
            return None
        try:
            rows, _truncated = gsc.search_analytics_all(
                site_url, start, end, dimensions=("date", "page"), max_rows=GSC_MAX_ROWS,
                dimension_filters=_query_filter(key), service=service(),
            )
        except SearchConsoleServiceError as exc:
            if exc.code in gsc.FATAL_CODES:
                stop.set()
            return exc
        return _rows(rows)

    with ThreadPoolExecutor(max_workers=max(1, min(GSC_WORKERS, len(keys)))) as pool:
        futures = {key: pool.submit(run, key) for key in keys}
        return {key: future.result() for key, future in futures.items()}


def collect_gsc(customer: Any, keywords: list[dict[str, Any]], weeks: list[dict[str, str]]) -> GscResult:
    """De weekdata per zoekwoord (`keywords`: dicts met `keyword` en `keyword_key`, in de worker
    de kannibalisatiekandidaten). `customer` is een `CustomerWebsite` (gebruikt: `gsc_property`,
    `base_url`). Gooit nooit (behalve de soft time limit van Celery)."""
    if not gsc.is_configured():
        return _state("not_configured")
    if not keywords or not weeks:
        return GscResult(state="ok")
    try:
        site_url, failure, detail = _site_url(customer)
        if failure:
            return _state(failure, detail)
        start, end = date.fromisoformat(weeks[0]["start"]), date.fromisoformat(weeks[-1]["end"])
        fetched = _fetch_keywords(site_url, [k["keyword_key"] for k in keywords], start, end)
    except SoftTimeLimitExceeded:
        raise
    except Exception as exc:  # noqa: BLE001 - Search Console mag de run nooit laten falen
        return _state("error", type(exc).__name__)

    result = GscResult(state="ok", property=site_url)
    errors: list[SearchConsoleServiceError] = []
    for item in keywords:
        value = fetched.get(item["keyword_key"])
        if isinstance(value, list):
            result.rows[item["keyword_key"]] = value
        else:
            result.failed.append(item["keyword"])
            if isinstance(value, SearchConsoleServiceError):
                errors.append(value)
    fatal = next((e for e in errors if e.code in gsc.FATAL_CODES), None)
    if fatal is not None or (errors and not result.rows):
        failed = _state("error", fatal or errors[0])
        failed.property = site_url
        return failed
    return result


__all__ = [
    "GSC_WEEKS", "QUERY_DAYS", "ClusterCollectError", "GscResult", "QueryResult", "collect_gsc", "collect_queries",
    "collect_tracked", "gsc_weeks", "no_keywords_message", "query_period",
]
