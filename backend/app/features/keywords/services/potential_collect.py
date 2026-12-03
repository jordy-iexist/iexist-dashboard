"""Ophalen voor Zoekwoorden › Omzetpotentieel: PRT, Search Console, Ahrefs, kansen en de CTR-curve.

- **PRT**: live uit ProRankTracker (`organic_rows`, korte timeout), `PRT_CACHE_SECONDS` in het
  geheugen bewaard, zodat het opslaan van een aanname of een doel niet elke keer op
  ProRankTracker wacht. Alleen een gelukte lijst (`ok`) wordt bewaard.
- **Search Console**: de laatste `GSC_DAYS` dagen, dimensies `query` en `page`
  (`search_analytics_all`), per zoekterm samengevat (gewogen gemiddelde positie, pagina met de
  meeste vertoningen, totale vertoningen). Een uur in het geheugen bewaard, net als de curve.
  Niet gekoppeld, verlopen token of een site die niet in Search Console staat zijn gewone
  toestanden met een melding.
- **CTR-curve**: `potential_ctr` bewaart die zelf een uur.
- **Ahrefs**: `organic_keywords` (positie 1–50, hooguit `AHREFS_LIMIT` rijen, 24 units per rij),
  bewaard in `customer_keyword_potential`. Alleen opgehaald als er nog niets is, de stand ouder is
  dan `AHREFS_TTL_DAYS` dagen of het domein/land is gewijzigd, en met de knop "Ahrefs vernieuwen".
  Bij een fout blijft de vorige stand staan, met een melding (een mislukte aanroep kost geen
  units). Target en land zoals bij de quick wins.
- **Kansen**: de `new_page`-kansen uit de laatste Zoekwoordkansen-run (kost niets).

Met `refresh` worden PRT, Search Console en de curve opnieuw opgehaald (de gratis bronnen);
Ahrefs niet. De Ahrefs-functies committen niet; de router is eigenaar van de transactie.
"""
from __future__ import annotations

import copy
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Callable

import httpx

from app.db.models import CustomerKeywordOpportunities, CustomerKeywordPotential
from app.features.customers import quick_wins
from app.features.customers.rankings import host_of, organic_rows
from app.features.customers.search_console_insights import STATE_MESSAGES as GSC_STATE_MESSAGES
from app.features.customers.search_console_insights import brand_matcher
from app.features.keywords.opportunity_mappers import snapshot_of
from app.features.keywords.services import potential_ctr
from app.features.launch_checklist.services.gsc_enrich import periods, resolve_property
from app.services.ahrefs import client as ahrefs
from app.services.ahrefs.client import AhrefsResult, AhrefsServiceError
from app.services.search_console import client as gsc
from app.services.search_console import sites as gsc_sites
from app.services.search_console.client import SearchConsoleServiceError

PRT_TIMEOUT_SECONDS = 10.0
PRT_CACHE_SECONDS = 600.0

GSC_DAYS = 90
GSC_PAGE_SIZE = 25_000
GSC_MAX_ROWS = 50_000
GSC_MAX_POSITION = 50
GSC_CACHE_SECONDS = 3600.0
GSC_CACHE_MAX_ITEMS = 100

AHREFS_TTL_DAYS = 30
AHREFS_LIMIT = 200
AHREFS_POSITION_MIN, AHREFS_POSITION_MAX = 1, 50

GSC_MESSAGES: dict[str, str] = {
    "not_configured": GSC_STATE_MESSAGES["not_configured"],
    "token_expired": GSC_STATE_MESSAGES["token_expired"],
    "no_property": GSC_STATE_MESSAGES["no_property"],
}
AHREFS_MESSAGES: dict[str, str] = {
    "not_configured": quick_wins.MESSAGES["not_configured"],
    "no_url": "Deze klant heeft geen website-adres, dus er kunnen geen zoekwoorden uit Ahrefs worden "
              "opgehaald.",
    "not_fetched": "Er zijn nog geen zoekwoorden uit Ahrefs opgehaald. Klik op Ahrefs vernieuwen om ze op "
                   "te halen.",
}
OPPORTUNITIES_NONE_MESSAGE = ("Er zijn nog geen Zoekwoordkansen berekend, dus er staan nog geen "
                              "nieuwe-paginakansen in de lijst.")

_lock = threading.Lock()
_prt_cache: dict[str, tuple[float, tuple[str, list[dict[str, Any]], str | None]]] = {}
_gsc_cache: OrderedDict[tuple[Any, ...], tuple[float, dict[str, Any]]] = OrderedDict()


def clear_cache() -> None:
    """Vergeet de bewaarde PRT-rijen, Search Console-zoektermen en curves (voor tests)."""
    with _lock:
        _prt_cache.clear()
        _gsc_cache.clear()
    potential_ctr.clear_cache()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


# --- PRT -------------------------------------------------------------------------------------


def prt_rows(base_url: str, *, refresh: bool = False) -> tuple[str, list[dict[str, Any]], str | None]:
    """`(state, rijen, melding)` zoals `organic_rows`, met een korte timeout en een korte cache."""
    key = host_of(base_url)
    if key and not refresh:
        with _lock:
            entry = _prt_cache.get(key)
        if entry is not None and entry[0] > time.monotonic():
            return copy.deepcopy(entry[1])
    with httpx.Client(timeout=PRT_TIMEOUT_SECONDS) as client:
        result = organic_rows(base_url, client=client)
    if key and result[0] == "ok":
        with _lock:
            _prt_cache[key] = (time.monotonic() + PRT_CACHE_SECONDS, copy.deepcopy(result))
    return result


# --- Search Console --------------------------------------------------------------------------


def _gsc_result(state: str, *, message: str | None = None, queries: list[dict[str, Any]] | None = None,
                site_url: str | None = None, is_brand: Callable[[str], bool] | None = None) -> dict[str, Any]:
    # `is_brand` is een functie: `copy.deepcopy` (de cache) laat die ongemoeid.
    return {"state": state, "message": message if message is not None else GSC_MESSAGES.get(state),
            "queries": queries or [], "property": site_url, "is_brand": is_brand}


def summarize_queries(
    rows: list[dict[str, Any]], *, name: Any = "", domain: Any = "",
) -> tuple[list[dict[str, Any]], Callable[[str], bool]]:
    """Rijen per (zoekterm, pagina) → (één regel per zoekterm zonder merk en met positie 1–50,
    de merkregel).

    `{query, position, impressions, url}`: positie = het met vertoningen gewogen gemiddelde
    (onafgerond; `potential_compute` rondt af), url = de pagina met de meeste vertoningen.
    Gesorteerd op vertoningen (aflopend).
    """
    per_query: dict[str, dict[str, Any]] = {}
    for row in rows:
        keys = row.get("keys") or []
        if len(keys) < 2 or not str(keys[0]).strip():
            continue
        query, page = str(keys[0]), str(keys[1])
        impressions = float(row.get("impressions") or 0)
        item = per_query.setdefault(query, {"query": query, "impressions": 0.0, "weighted": 0.0,
                                            "url": None, "best": -1.0})
        item["impressions"] += impressions
        item["weighted"] += float(row.get("position") or 0) * impressions
        if impressions > item["best"]:
            item["best"], item["url"] = impressions, page or None
    query_rows = [{"keys": [item["query"]], "impressions": item["impressions"]} for item in per_query.values()]
    is_brand, _strict = brand_matcher(name or "", domain or "", query_rows)
    out = []
    for item in per_query.values():
        if item["impressions"] <= 0 or is_brand(item["query"]):
            continue
        avg = item["weighted"] / item["impressions"]
        if not 1 <= int(avg + 0.5) <= GSC_MAX_POSITION:
            continue
        out.append({"query": item["query"], "position": round(avg, 2), "impressions": int(item["impressions"]),
                    "url": item["url"]})
    out.sort(key=lambda q: (-q["impressions"], q["query"]))
    return out, is_brand


def _gsc_failed(exc: SearchConsoleServiceError, site_url: str | None = None) -> dict[str, Any]:
    if exc.code in ("not_configured", "token_expired"):
        return _gsc_result(exc.code, site_url=site_url)
    if exc.code in ("forbidden", "not_found"):
        return _gsc_result("no_property", site_url=site_url)
    return _gsc_result("error", site_url=site_url,
                       message=f"Zoektermen niet opgehaald uit Search Console: {str(exc).rstrip('.')}.")


def gsc_queries(customer: Any, *, today: date | None = None, refresh: bool = False) -> dict[str, Any]:
    """`{state, message, queries, property, is_brand}` voor één klant. Gooit geen Google-fouten.

    `state`: ok | not_configured | token_expired | no_property | error. `customer` heeft
    `gsc_property`, `base_url`, `name` en `domain`.
    """
    if not gsc.is_configured():
        return _gsc_result("not_configured")
    base_url = str(getattr(customer, "base_url", None) or "")
    try:
        sites = gsc_sites.cached_sites()
    except SearchConsoleServiceError as exc:
        return _gsc_failed(exc)
    site_url, _source = resolve_property(getattr(customer, "gsc_property", None), base_url, sites)
    if not site_url:
        return _gsc_result("no_property")

    start, end = periods(today, GSC_DAYS)["current"]
    key = (site_url, end.isoformat(), host_of(base_url))
    if not refresh:
        with _lock:
            entry = _gsc_cache.get(key)
            if entry is not None and entry[0] > time.monotonic():
                return copy.deepcopy(entry[1])
    try:
        rows, _truncated = gsc.search_analytics_all(site_url, start, end, dimensions=("query", "page"),
                                                    page_size=GSC_PAGE_SIZE, max_rows=GSC_MAX_ROWS)
    except SearchConsoleServiceError as exc:
        return _gsc_failed(exc, site_url)
    domain = str(getattr(customer, "domain", None) or host_of(base_url))
    queries, is_brand = summarize_queries(rows, name=getattr(customer, "name", None), domain=domain)
    result = _gsc_result("ok", queries=queries, site_url=site_url, is_brand=is_brand)
    with _lock:
        _gsc_cache[key] = (time.monotonic() + GSC_CACHE_SECONDS, copy.deepcopy(result))
        _gsc_cache.move_to_end(key)
        while len(_gsc_cache) > GSC_CACHE_MAX_ITEMS:
            _gsc_cache.popitem(last=False)
    return result


def brand_check(customer: Any, gsc_result: dict[str, Any] | None,
                ahrefs_rows: list[dict[str, Any]]) -> Callable[[str], bool]:
    """Merkherkenning voor Search Console en Ahrefs (`brand_matcher`).

    Is Search Console opgehaald, dan dezelfde regel als daar (ruim of strikt, bepaald op alle
    zoektermen met hun vertoningen); anders bepaald op de Ahrefs-rijen met het volume als gewicht.
    """
    if gsc_result and callable(gsc_result.get("is_brand")):
        return gsc_result["is_brand"]
    base_url = str(getattr(customer, "base_url", None) or "")
    domain = str(getattr(customer, "domain", None) or host_of(base_url))
    rows = [{"keys": [str(r.get("keyword") or "")], "impressions": float(r.get("volume") or 0)}
            for r in ahrefs_rows]
    is_brand, _strict = brand_matcher(getattr(customer, "name", None) or "", domain, rows)
    return is_brand


# --- Ahrefs ----------------------------------------------------------------------------------


def ahrefs_target(customer: Any) -> str:
    return quick_wins._target(customer)


def ahrefs_country() -> str:
    return quick_wins._country()


def convert_ahrefs(raw_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ahrefs-rijen → `{keyword, position, volume, url}` (positie 1–50), in de volgorde van Ahrefs."""
    out = []
    for raw in raw_rows:
        keyword = quick_wins._text(raw.get("keyword"))
        rank = quick_wins._int(raw.get("best_position"))
        if keyword is None or rank is None or not AHREFS_POSITION_MIN <= rank <= AHREFS_POSITION_MAX:
            continue
        volume = quick_wins._int(raw.get("volume"))
        out.append({"keyword": keyword, "position": rank,
                    "volume": volume if volume is not None and volume >= 0 else None,
                    "url": quick_wins._text(raw.get("best_position_url"))})
    return out


def _matches(row: CustomerKeywordPotential | None, target: str, country: str) -> bool:
    return row is not None and row.ahrefs_target == target and (row.ahrefs_country or "") == country


def ahrefs_blocked(customer: Any) -> str | None:
    if not ahrefs.is_configured():
        return "not_configured"
    if not ahrefs_target(customer):
        return "no_url"
    return None


def ahrefs_needs_fetch(row: CustomerKeywordPotential | None, customer: Any, *, now: datetime | None = None) -> bool:
    """Ophalen nodig: nog niets opgehaald, ouder dan 30 dagen of een ander domein/land."""
    if ahrefs_blocked(customer) is not None:
        return False
    if not _matches(row, ahrefs_target(customer), ahrefs_country()) or row.ahrefs_fetched_at is None:
        return True
    return (now or _now()) - _aware(row.ahrefs_fetched_at) >= timedelta(days=AHREFS_TTL_DAYS)


def fetch_ahrefs(target: str, country: str) -> AhrefsResult | AhrefsServiceError:
    """Eén aanroep naar Ahrefs; een fout komt terug in plaats van te worden gegooid (draait in een thread)."""
    try:
        return ahrefs.organic_keywords(target, country=country or None, position_min=AHREFS_POSITION_MIN,
                                       position_max=AHREFS_POSITION_MAX, limit=AHREFS_LIMIT)
    except AhrefsServiceError as exc:
        return exc


def ahrefs_fields(row: CustomerKeywordPotential | None, target: str, country: str,
                  result: AhrefsResult | AhrefsServiceError, *, now: datetime | None = None) -> dict[str, Any]:
    """De kolommen om op te slaan na een ophaling.

    Gelukt: de nieuwe stand. Mislukt met een eerdere stand van hetzelfde domein: alleen de fout
    (de rijen blijven). Mislukt zonder bruikbare stand: lege rijen zonder `ahrefs_fetched_at`,
    zodat een volgend bezoek het opnieuw probeert.
    """
    now = now or _now()
    if isinstance(result, AhrefsServiceError):
        if _matches(row, target, country) and row.ahrefs_fetched_at is not None:
            return {"ahrefs_error": str(result)}
        return {"ahrefs_target": target, "ahrefs_country": country, "ahrefs_rows": [], "ahrefs_units": 0,
                "ahrefs_fetched_at": None, "ahrefs_error": str(result)}
    return {"ahrefs_target": target, "ahrefs_country": country, "ahrefs_rows": convert_ahrefs(result.rows),
            "ahrefs_units": int(result.units or 0), "ahrefs_fetched_at": now, "ahrefs_error": None}


def ahrefs_state(row: CustomerKeywordPotential | None, customer: Any) -> tuple[str, str | None, list[dict[str, Any]]]:
    """`(state, melding, rijen)` van de bewaarde stand: ok | not_configured | not_fetched | error."""
    blocked = ahrefs_blocked(customer)
    if blocked == "not_configured":
        return "not_configured", AHREFS_MESSAGES["not_configured"], []
    if blocked == "no_url":
        return "error", AHREFS_MESSAGES["no_url"], []
    if not _matches(row, ahrefs_target(customer), ahrefs_country()):
        return "not_fetched", AHREFS_MESSAGES["not_fetched"], []
    rows = row.ahrefs_rows if isinstance(row.ahrefs_rows, list) else []
    if row.ahrefs_fetched_at is None:
        if row.ahrefs_error:
            return "error", f"Zoekwoorden niet opgehaald uit Ahrefs: {row.ahrefs_error}", []
        return "not_fetched", AHREFS_MESSAGES["not_fetched"], []
    message = quick_wins._stale_message(row.ahrefs_error) if row.ahrefs_error else None
    return "ok", message, [r for r in rows if isinstance(r, dict)]


# --- kansen ----------------------------------------------------------------------------------


def new_page_opportunities(record: CustomerKeywordOpportunities | None) -> tuple[str, list[dict[str, Any]]]:
    """`(state, kansen)`: de `new_page`-kansen `{key, keyword, volume}` uit de laatste run; "none"
    als er nog geen run is."""
    snapshot = snapshot_of(record)
    if snapshot is None:
        return "none", []
    return "ok", [{"key": item.key, "keyword": item.keyword, "volume": item.volume}
                  for item in snapshot.opportunities if item.type == "new_page"]


# --- samen -----------------------------------------------------------------------------------


def collect(
    customer: Any,
    ctr_mode: str,
    *,
    refresh: bool = False,
    ahrefs_fetch: tuple[str, str] | None = None,
) -> dict[str, Any]:
    """PRT, Search Console, de curve en (met `ahrefs_fetch = (target, land)`) Ahrefs, parallel.

    `{"prt": (state, rijen, melding), "gsc": {...}, "curve": {...}, "ahrefs": AhrefsResult |
    AhrefsServiceError | None}`. De klantvelden worden vooraf gekopieerd: een ORM-object hoort
    niet in een andere thread.
    """
    snapshot = SimpleNamespace(
        base_url=str(customer.base_url or ""), gsc_property=customer.gsc_property,
        name=customer.name, domain=getattr(customer, "domain", None),
    )
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {
            "prt": pool.submit(prt_rows, snapshot.base_url, refresh=refresh),
            "gsc": pool.submit(gsc_queries, snapshot, refresh=refresh),
            "curve": pool.submit(potential_ctr.own_curve, snapshot, ctr_mode, refresh=refresh),
        }
        if ahrefs_fetch is not None:
            futures["ahrefs"] = pool.submit(fetch_ahrefs, *ahrefs_fetch)
        result = {name: future.result() for name, future in futures.items()}
    result.setdefault("ahrefs", None)
    return result
