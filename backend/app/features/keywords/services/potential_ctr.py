"""De CTR-curve van Zoekwoorden › Omzetpotentieel: eigen Search Console-data of de standaard.

Eigen curve: de laatste `DAYS` dagen uit Search Console, dimensie `query`, zonder
merkzoektermen (`brand_matcher`). Per afgeronde positie 1–20 met minstens `MIN_IMPRESSIONS`
vertoningen: de eigen CTR gemengd met de standaardwaarde (`EXPECTED_CTR`) naar het aantal
vertoningen, `(klikken + PRIOR × standaard) ÷ (vertoningen + PRIOR)`. Zo telt veel eigen data
zwaar, maar trekt één positie zonder klikken de curve nooit naar 0. Een positie met minder
vertoningen krijgt de standaardwaarde. Daarna wordt de curve dalend gemaakt (nooit hoger dan de
positie ervoor), zodat stijgen nooit minder bezoek geeft.

Terugval op de standaardcurve (met `reason` en een Nederlandse `message`, nooit een fout):
`chosen` (zelf gekozen in de aannames), `not_configured`, `token_expired`, `no_property`
(de site staat niet in Search Console: een gewone toestand), `error` en `no_data` (geen
enkele positie met genoeg vertoningen). Een gelukte curve (ook `no_data`) wordt een uur in het
geheugen bewaard, net als bij de Search Console-inzichten.
"""
from __future__ import annotations

import copy
import threading
import time
from collections import OrderedDict
from datetime import date
from typing import Any, Iterable, Mapping

from app.features.customers.rankings import host_of
from app.features.customers.search_console_insights import EXPECTED_CTR, STATE_MESSAGES, brand_matcher
from app.features.launch_checklist.services.gsc_enrich import periods, resolve_property
from app.services.search_console import client as gsc
from app.services.search_console import sites as gsc_sites
from app.services.search_console.client import SearchConsoleServiceError

DAYS = 90
QUERY_ROWS = 5_000
MIN_IMPRESSIONS = 500
PRIOR_IMPRESSIONS = 500  # gewicht van de standaardcurve, in vertoningen
POSITIONS = 20

CACHE_TTL_SECONDS = 3600.0
CACHE_MAX_ITEMS = 200

STANDARD_SUFFIX = " Daarom geldt de standaardcurve."
REASON_MESSAGES: dict[str, str] = {
    "chosen": "In de aannames is de standaardcurve gekozen.",
    "not_configured": STATE_MESSAGES["not_configured"] + STANDARD_SUFFIX,
    "token_expired": STATE_MESSAGES["token_expired"] + STANDARD_SUFFIX,
    "no_property": "Deze site staat niet in Search Console (of het Google-account van het bureau heeft er "
                   "geen toegang toe)." + STANDARD_SUFFIX,
    "no_data": f"Te weinig vertoningen in Search Console (geen positie met minstens {MIN_IMPRESSIONS} "
               f"vertoningen in {DAYS} dagen, zonder merkzoektermen)." + STANDARD_SUFFIX,
}


def standard_curve() -> list[float]:
    return [float(value) for value in EXPECTED_CTR[:POSITIONS]]


def property_label(site_url: str | None) -> str | None:
    """"sc-domain:klant.nl" → "klant.nl"; "https://www.klant.nl/" → "klant.nl"."""
    text = str(site_url or "").strip()
    if not text:
        return None
    if text.startswith("sc-domain:"):
        return text[len("sc-domain:"):] or None
    return host_of(text) or text


def _bucket(value: float) -> int:
    """Afgeronde positie (half naar boven: 2,5 → 3)."""
    return int(value + 0.5)


def curve_from_rows(
    rows: Iterable[Mapping[str, Any]], *, is_brand=lambda _query: False,
) -> tuple[list[float], int]:
    """(curve van 20 waarden, aantal posities uit eigen data) uit Search Console-rijen per query."""
    clicks = [0.0] * POSITIONS
    impressions = [0.0] * POSITIONS
    for row in rows:
        keys = row.get("keys") or []
        if not keys or is_brand(str(keys[0])):
            continue
        pos = _bucket(float(row.get("position") or 0))
        if pos < 1 or pos > POSITIONS:
            continue
        clicks[pos - 1] += float(row.get("clicks") or 0)
        impressions[pos - 1] += float(row.get("impressions") or 0)

    standard = standard_curve()
    curve: list[float] = []
    own = 0
    for index in range(POSITIONS):
        if impressions[index] >= MIN_IMPRESSIONS:
            value = (clicks[index] + PRIOR_IMPRESSIONS * standard[index]) / (impressions[index] + PRIOR_IMPRESSIONS)
            own += 1
        else:
            value = standard[index]
        if curve and value > curve[-1]:
            value = curve[-1]
        curve.append(round(value, 6))
    return curve, own


# --- cache -----------------------------------------------------------------------------------

_cache_lock = threading.Lock()
_cache: OrderedDict[tuple[Any, ...], tuple[float, dict[str, Any]]] = OrderedDict()


def _cache_get(key: tuple[Any, ...]) -> dict[str, Any] | None:
    with _cache_lock:
        entry = _cache.get(key)
        if entry is None:
            return None
        if entry[0] <= time.monotonic():
            del _cache[key]
            return None
        _cache.move_to_end(key)
        return copy.deepcopy(entry[1])


def _cache_put(key: tuple[Any, ...], value: dict[str, Any]) -> None:
    with _cache_lock:
        _cache[key] = (time.monotonic() + CACHE_TTL_SECONDS, copy.deepcopy(value))
        _cache.move_to_end(key)
        while len(_cache) > CACHE_MAX_ITEMS:
            _cache.popitem(last=False)


def clear_cache() -> None:
    """Vergeet alle bewaarde curves (voor tests)."""
    with _cache_lock:
        _cache.clear()


# --- ophalen ---------------------------------------------------------------------------------


def _result(mode: str, source: str, curve: list[float], *, own_positions: int = 0,
            site_url: str | None = None, reason: str | None = None, message: str | None = None) -> dict[str, Any]:
    return {
        "source": source,
        "mode": mode,
        "values": curve,
        "own_positions": own_positions,
        "min_impressions": MIN_IMPRESSIONS,
        "days": DAYS,
        "property": site_url,
        "property_label": property_label(site_url),
        "reason": reason,
        "message": message if message is not None else (REASON_MESSAGES.get(reason) if reason else None),
    }


def _standard(mode: str, reason: str, *, site_url: str | None = None, message: str | None = None) -> dict[str, Any]:
    return _result(mode, "standard", standard_curve(), site_url=site_url, reason=reason, message=message)


def _failed(mode: str, exc: SearchConsoleServiceError, site_url: str | None = None) -> dict[str, Any]:
    if exc.code in ("not_configured", "token_expired"):
        return _standard(mode, exc.code, site_url=site_url)
    if exc.code in ("forbidden", "not_found"):
        return _standard(mode, "no_property", site_url=site_url)
    return _standard(mode, "error", site_url=site_url,
                     message=f"{str(exc).rstrip('.')}.{STANDARD_SUFFIX}")


def own_curve(customer: Any, mode: str = "own", *, today: date | None = None,
              refresh: bool = False) -> dict[str, Any]:
    """De curve voor één klant als dict in de vorm van `CurveInfo`. Gooit geen Google-fouten.

    `customer` heeft `gsc_property`, `base_url`, `name` en `domain` (een `CustomerWebsite` of
    iets met dezelfde velden). `mode = "standard"` slaat Search Console helemaal over.
    """
    if mode == "standard":
        return _standard(mode, "chosen")
    if not gsc.is_configured():
        return _standard(mode, "not_configured")
    base_url = str(getattr(customer, "base_url", None) or "")
    try:
        sites = gsc_sites.cached_sites()
    except SearchConsoleServiceError as exc:
        return _failed(mode, exc)
    site_url, _source = resolve_property(getattr(customer, "gsc_property", None), base_url, sites)
    if not site_url:
        return _standard(mode, "no_property")

    start, end = periods(today, DAYS)["current"]
    key = (site_url, end.isoformat(), host_of(base_url))
    if not refresh:
        cached = _cache_get(key)
        if cached is not None:
            return cached
    try:
        service = gsc.get_service()
        query_rows = gsc.search_analytics(site_url, start, end, dimensions=("query",), row_limit=QUERY_ROWS,
                                          service=service)
    except SearchConsoleServiceError as exc:
        return _failed(mode, exc, site_url)

    domain = str(getattr(customer, "domain", None) or host_of(base_url))
    is_brand, _strict = brand_matcher(getattr(customer, "name", None) or "", domain, query_rows)
    curve, own = curve_from_rows(query_rows, is_brand=is_brand)
    if own == 0:
        result = _standard(mode, "no_data", site_url=site_url)
    else:
        result = _result(mode, "own", curve, own_positions=own, site_url=site_url)
    _cache_put(key, result)
    return result
