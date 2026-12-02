"""Ophalen voor het scherm Clusters: ProRankTracker, Ahrefs-SERP's en Search Console.

Drie stappen, in de volgorde van de worker:
1. `collect_tracked`: de gevolgde zoekwoorden uit ProRankTracker (zoekwoord, positie, rankende
   URL en volume), één per zoekwoord (beste positie wint). Geen PRT-koppeling of geen gevolgde
   zoekwoorden → `ClusterCollectError` met een Nederlandse melding (de run faalt dan).
2. `collect_serps`: per zoekwoord de top 10 organische URL's via `serp_overview` (smalle
   selectie `position,url,type`). Volume aflopend, zodat bij het plafond de belangrijkste
   zoekwoorden een SERP hebben. Elke aanroep loopt via `UnitBudget`: vooraf een schatting
   (`serp_estimate`), achteraf de werkelijke kosten uit de responseheader. SERP's uit de vorige
   run die jonger zijn dan `SERP_REUSE_DAYS` worden hergebruikt (0 units). Past een zoekwoord
   niet meer of geeft Ahrefs een fout, dan komt het in de lijst overgeslagen zoekwoorden; een
   fout met een code uit `FATAL_CODES` wordt een `ClusterCollectError`.
3. `collect_gsc`: per zoekwoord één Search Console-aanroep (dimensies date + page, filter query
   equals zoekwoord) over de laatste `GSC_WEEKS` volle weken (ma–zo), parallel met één service
   per thread. Gooit nooit: zonder koppeling, zonder property of bij een fout geeft het een
   `gsc_state` met melding en loopt de rest van de run door.

Geen databasecode: de worker bewaart het resultaat.
"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded

from app.features.customers import rankings
from app.features.customers.quick_wins import best_prt, convert_prt
from app.features.keywords.schemas import UNITS_MIN_PER_REQUEST
from app.features.keywords.services.collect import UnitBudget
from app.features.keywords.services.gap_collect import FATAL_CODES
from app.features.launch_checklist.services.gsc_enrich import resolve_property
from app.services.ahrefs import client as ahrefs
from app.services.ahrefs.client import SERP_EXTRA_POSITIONS, AhrefsServiceError
from app.services.search_console import client as gsc
from app.services.search_console import sites as gsc_sites
from app.services.search_console.client import SearchConsoleServiceError

# --- SERP's ---------------------------------------------------------------------------------

SERP_TOP_N = 10
# `organic_rows` heeft position, url en type nodig; meer velden kosten alleen meer units.
SERP_SELECT = ("position", "url", "type")
# Verwacht aantal rijen bij top_positions = 10 + SERP_EXTRA_POSITIONS (organisch, sitelinks,
# features); drie velden van 1 unit per rij. Samen ±90 units per zoekwoord.
SERP_ROWS_ESTIMATE = 30
UNITS_PER_SERP_ROW = 3
# SERP's uit de vorige run die jonger zijn dan dit worden hergebruikt.
SERP_REUSE_DAYS = 30

# --- Search Console ---------------------------------------------------------------------------

GSC_WEEKS = 6
GSC_WORKERS = 4
# Rijen per zoekwoord: 42 dagen × een handvol pagina's; ruim genoeg voor één aanroep.
GSC_MAX_ROWS = 25_000

PRT_MESSAGES: dict[str, str] = {
    "not_configured": "ProRankTracker is niet gekoppeld: PRORANKTRACKER_API_X_TOKEN ontbreekt in de "
                      "backend-configuratie. Clusters zijn gebaseerd op de gevolgde zoekwoorden.",
    "not_tracked": "Er worden voor deze site geen zoekwoorden gevolgd in ProRankTracker. Voeg de site en "
                   "zoekwoorden toe in ProRankTracker om clusters te maken.",
}
AHREFS_FATAL_MESSAGE = "SERP's niet opgehaald bij Ahrefs: {detail}"

GSC_MESSAGES: dict[str, str] = {
    "not_configured": "Search Console is niet gekoppeld (GSC_CLIENT_ID, GSC_CLIENT_SECRET of GSC_REFRESH_TOKEN "
                      "ontbreekt), dus kannibalisatie is niet te zien. Clusters en 'Verkeerde pagina' werken "
                      "wel.",
    "no_property": "Deze site staat niet in Search Console (of het Google-account van het bureau heeft er geen "
                   "toegang toe), dus kannibalisatie is niet te zien. Clusters en 'Verkeerde pagina' werken wel.",
    "error": "Search Console-gegevens niet opgehaald ({detail}), dus kannibalisatie is niet te zien. Clusters "
             "en 'Verkeerde pagina' werken wel.",
}


class ClusterCollectError(Exception):
    """Ophalen kan niet verder; `str(exc)` is de Nederlandse melding voor de run."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


# =============================================================================================
# 1. ProRankTracker
# =============================================================================================


def collect_tracked(base_url: str) -> list[dict[str, Any]]:
    """De gevolgde zoekwoorden, één per zoekwoord, volume aflopend (zonder volume achteraan).

    Elk zoekwoord: `{"keyword", "keyword_key", "volume", "position", "ranking_url"}`; `position`
    is None buiten de top 100. Gooit `ClusterCollectError` zonder PRT-data.
    """
    state, rows, message = rankings.organic_rows(base_url)
    if state != "ok":
        raise ClusterCollectError(message or PRT_MESSAGES.get(state) or rankings.UNEXPECTED_MESSAGE)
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
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise ClusterCollectError(rankings.UNEXPECTED_MESSAGE) from exc
    if not out:
        raise ClusterCollectError(PRT_MESSAGES["not_tracked"])
    out.sort(key=lambda r: (r["volume"] is None, -(r["volume"] or 0), r["keyword_key"]))
    return out


# =============================================================================================
# 2. SERP's
# =============================================================================================


def serp_estimate() -> int:
    """Geschatte units voor één SERP (minimaal `UNITS_MIN_PER_REQUEST`)."""
    return max(UNITS_MIN_PER_REQUEST, SERP_ROWS_ESTIMATE * UNITS_PER_SERP_ROW)


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def reusable_serp(entry: Any, now: datetime) -> dict[str, Any] | None:
    """Een SERP uit de vorige run als hij jonger is dan `SERP_REUSE_DAYS`, anders None."""
    if not isinstance(entry, dict) or not isinstance(entry.get("urls"), list):
        return None
    fetched = _parse_time(entry.get("fetched_at"))
    if fetched is None or now - fetched >= timedelta(days=SERP_REUSE_DAYS) or fetched > now + timedelta(days=1):
        return None
    return {"urls": [str(u) for u in entry["urls"] if u], "fetched_at": entry["fetched_at"]}


@dataclass
class SerpResult:
    """`serps`: keyword_key → `{"keyword", "urls", "fetched_at"}` (top 10 organische URL's).
    `skipped`: zoekwoorden zonder SERP (plafond of Ahrefs-fout). `reused`: aantal hergebruikt."""

    serps: dict[str, dict[str, Any]] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)
    reused: int = 0


def collect_serps(
    keywords: list[dict[str, Any]],
    *,
    country: str,
    budget: UnitBudget,
    previous: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> SerpResult:
    """De top 10 per zoekwoord, in de volgorde van `keywords` (volume aflopend).

    `previous`: de `serps` uit de ruwe data van de vorige run. Gooit `ClusterCollectError` bij
    een fout uit `FATAL_CODES` (sleutel ontbreekt of geweigerd).
    """
    now = now or _now()
    previous = previous if isinstance(previous, dict) else {}
    result = SerpResult()
    estimate = serp_estimate()
    for item in keywords:
        key, keyword = item["keyword_key"], item["keyword"]
        reused = reusable_serp(previous.get(key), now)
        if reused is not None:
            result.serps[key] = {"keyword": keyword, **reused}
            result.reused += 1
            continue
        if not budget.allows(estimate):
            result.skipped.append(keyword)
            continue
        try:
            response = ahrefs.serp_overview(keyword, country=country,
                                            top_positions=SERP_TOP_N + SERP_EXTRA_POSITIONS, fields=SERP_SELECT)
        except AhrefsServiceError as exc:
            if exc.code in FATAL_CODES:
                raise ClusterCollectError(AHREFS_FATAL_MESSAGE.format(detail=exc)) from exc
            result.skipped.append(keyword)
            continue
        budget.add(response.units)
        urls = [str(row.get("url")).strip() for row in ahrefs.organic_rows(response, SERP_TOP_N)]
        result.serps[key] = {"keyword": keyword, "urls": urls, "fetched_at": now.isoformat()}
    if result.skipped:
        budget.skipped.append(f"SERP's van {len(result.skipped)} van {len(keywords)} zoekwoorden")
    return result


# =============================================================================================
# 3. Search Console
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
    return GscResult(state=state, message=GSC_MESSAGES[state].format(detail=detail or "onbekende fout"))


def _query_filter(keyword_key: str) -> list[dict[str, str]]:
    return [{"dimension": "query", "operator": "equals", "expression": keyword_key}]


def _rows(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in raw:
        keys = row.get("keys") or []
        if len(keys) < 2 or not keys[1]:
            continue
        out.append({"date": keys[0], "page": keys[1], "impressions": float(row.get("impressions") or 0),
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
    """De weekdata per zoekwoord. `customer` is een `CustomerWebsite` (gebruikt: `gsc_property`,
    `base_url`). Gooit nooit (behalve de soft time limit van Celery)."""
    if not gsc.is_configured():
        return _state("not_configured")
    if not keywords or not weeks:
        return GscResult(state="ok")
    try:
        try:
            sites = gsc_sites.cached_sites()
        except SearchConsoleServiceError as exc:
            if exc.code == "not_configured":
                return _state("not_configured")
            return _state("error", exc)
        site_url, _source = resolve_property(getattr(customer, "gsc_property", None),
                                             str(getattr(customer, "base_url", "") or ""), sites)
        if not site_url:
            return _state("no_property")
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
    "GSC_WEEKS", "SERP_REUSE_DAYS", "SERP_SELECT", "SERP_TOP_N", "ClusterCollectError", "GscResult", "SerpResult",
    "collect_gsc", "collect_serps", "collect_tracked", "gsc_weeks", "reusable_serp", "serp_estimate",
]
