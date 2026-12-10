"""Core Web Vitals per pagina via de Google PageSpeed Insights API (v5)."""
from __future__ import annotations

import asyncio
import re
from typing import Any, Callable

import httpx

PSI_ENDPOINT = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
MAX_ATTEMPTS = 3

# Google-drempels: (goed tot en met, slecht vanaf)
THRESHOLDS: dict[str, tuple[float, float]] = {
    "lcp": (2500, 4000),
    "cls": (0.1, 0.25),
    "inp": (200, 500),
    "tbt": (200, 600),
    "fcp": (1800, 3000),
    "ttfb": (800, 1800),
}

_FIELD_METRICS = {
    "LARGEST_CONTENTFUL_PAINT_MS": "lcp",
    "INTERACTION_TO_NEXT_PAINT": "inp",
    "CUMULATIVE_LAYOUT_SHIFT_SCORE": "cls",
    "FIRST_CONTENTFUL_PAINT_MS": "fcp",
    "EXPERIMENTAL_TIME_TO_FIRST_BYTE": "ttfb",
}
_CATEGORY_MAP = {"FAST": "good", "AVERAGE": "needs_improvement", "SLOW": "poor"}

# Niet-geslaagde Lighthouse-audits onder onze eigen sleutels (`cwv["audits"]`). Per sleutel de
# id's in volgorde van voorkeur: eerst het huidige id, dan het oude van vóór de "insights"
# (Lighthouse 12/13); de eerste die niet geslaagd is telt.
# Vastgesteld op 2026-12-10 met een echte aanroep (Lighthouse 13.7.0, category=performance).
# Niet meer in de API, ook niet met category=seo of best-practices erbij: plugins, font-size,
# tap-targets en content-width (de sleutels plugins/font_size/tap_targets/content_width komen
# dus nooit voor) en uses-responsive-images/uses-text-compression als losse audit.
AUDIT_IDS: dict[str, tuple[str, ...]] = {
    "lcp_discovery": ("lcp-discovery-insight", "prioritize-lcp-image", "lcp-lazy-loaded"),
    "unsized_images": ("unsized-images",),
    "image_delivery": ("image-delivery-insight", "uses-optimized-images", "modern-image-formats"),
    # Nu een onderdeel van image-delivery-insight (zie _split_image_delivery).
    "image_size": ("uses-responsive-images",),
    # Nu alleen voor het HTML-document zelf, in document-latency-insight (zie _text_compression).
    "text_compression": ("uses-text-compression",),
    "unminified_css": ("unminified-css",),
    "unminified_js": ("unminified-javascript",),
    "unused_css": ("unused-css-rules",),
    "unused_js": ("unused-javascript",),
    "render_blocking": ("render-blocking-insight", "render-blocking-resources"),
    "cache_ttl": ("cache-insight", "uses-long-cache-ttl"),
}
# Audits die alleen een meetwaarde zijn (staan al in `lab`): nooit in `audits_other`.
_METRIC_AUDITS = frozenset({
    "largest-contentful-paint", "cumulative-layout-shift", "total-blocking-time",
    "first-contentful-paint", "speed-index", "interactive", "max-potential-fid",
})
_DOCUMENT_LATENCY = "document-latency-insight"
_IMAGE_DELIVERY = "image-delivery-insight"
# Reden in image-delivery-insight die over de afmeting gaat ("… larger than it needs to be
# (400x366) for its displayed dimensions (100x91) …"); de rest gaat over formaat/compressie.
_IMAGE_SIZE_REASON_RE = re.compile(r"displayed dimensions|responsive", re.IGNORECASE)
# Een audit met een score telt als niet geslaagd onder deze grens (Lighthouse kleurt dan
# oranje of rood). Zonder score (informative, notApplicable, manual, error) telt hij niet.
PASS_SCORE = 0.9
_SCORED_MODES = frozenset({"binary", "numeric", "metricSavings"})
# Groepen van de performance-categorie die het rapport toont; "metrics" staat al in `lab`.
_AUDIT_GROUPS = frozenset({"insights", "diagnostics"})
MAX_AUDIT_ITEMS = 5
MAX_AUDIT_ITEM_CHARS = 200
MAX_OTHER_AUDITS = 15
# Besparing in ms: de tijdmetrieken uit `metricSavings` (CLS heeft geen eenheid).
_TIME_SAVINGS = ("LCP", "FCP", "TBT", "INP")


def rate(metric: str, value: float | None) -> str | None:
    if value is None or metric not in THRESHOLDS:
        return None
    good, poor = THRESHOLDS[metric]
    if value <= good:
        return "good"
    if value > poor:
        return "poor"
    return "needs_improvement"


def _worst(ratings: list[str | None]) -> str | None:
    present = [r for r in ratings if r]
    if not present:
        return None
    for level in ("poor", "needs_improvement", "good"):
        if level in present:
            return level
    return None


def _audit_value(audits: dict[str, Any], key: str) -> float | None:
    value = (audits.get(key) or {}).get("numericValue")
    return float(value) if isinstance(value, (int, float)) else None


def _failed(audit: dict[str, Any] | None) -> bool:
    if not isinstance(audit, dict) or audit.get("scoreDisplayMode") not in _SCORED_MODES:
        return False
    score = audit.get("score")
    return isinstance(score, (int, float)) and score < PASS_SCORE


def _int_or_none(value: Any) -> int | None:
    return int(round(value)) if isinstance(value, (int, float)) else None


def _savings_ms(audit: dict[str, Any]) -> int | None:
    details = audit.get("details") or {}
    if isinstance(details.get("overallSavingsMs"), (int, float)):
        return _int_or_none(details["overallSavingsMs"])
    savings = audit.get("metricSavings") or {}
    values = [savings[k] for k in _TIME_SAVINGS if isinstance(savings.get(k), (int, float))]
    return _int_or_none(max(values)) if values else None


def _savings_bytes(audit: dict[str, Any]) -> int | None:
    details = audit.get("details") or {}
    if isinstance(details.get("overallSavingsBytes"), (int, float)):
        return _int_or_none(details["overallSavingsBytes"])
    debug = details.get("debugData") or {}
    if isinstance(debug, dict) and isinstance(debug.get("wastedBytes"), (int, float)):
        return _int_or_none(debug["wastedBytes"])
    if audit.get("numericUnit") == "byte":
        return _int_or_none(audit.get("numericValue"))
    return None


def _item_label(item: Any) -> str | None:
    """URL van een tabelregel, anders een omschrijving van het knooppunt."""
    if not isinstance(item, dict):
        return None
    if isinstance(item.get("url"), str) and item["url"]:
        return item["url"]
    for node in ((item,) if item.get("type") == "node" else ()) + (item.get("node"), item.get("source")):
        if isinstance(node, dict):
            for field in ("url", "selector", "nodeLabel", "snippet"):
                if isinstance(node.get(field), str) and node[field]:
                    return node[field]
    return None


def _audit_items(details: Any, out: list[str] | None = None) -> list[str]:
    """De betrokken URL's/knooppunten (uniek, max MAX_AUDIT_ITEMS), ook uit geneste tabellen."""
    out = [] if out is None else out
    items = (details or {}).get("items") if isinstance(details, dict) else None
    if not isinstance(items, list):
        return out
    for item in items:
        if len(out) >= MAX_AUDIT_ITEMS:
            break
        if isinstance(item, dict) and item.get("type") in {"table", "list", "opportunity"}:
            _audit_items(item, out)
            continue
        label = _item_label(item)
        if label:
            label = label[:MAX_AUDIT_ITEM_CHARS]
            if label not in out:
                out.append(label)
    return out[:MAX_AUDIT_ITEMS]


def _audit_entry(audit: dict[str, Any], *, items: list[str] | None = None,
                 savings_bytes: int | None = None, title: str | None = None) -> dict[str, Any]:
    return {
        "id": audit.get("id"),
        "title": title or audit.get("title") or audit.get("id"),
        "display": audit.get("displayValue") or None,
        "savings_ms": _savings_ms(audit),
        "savings_bytes": savings_bytes if savings_bytes is not None else _savings_bytes(audit),
        "items": items if items is not None else _audit_items(audit.get("details")),
    }


def _split_image_delivery(audit: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """image-delivery-insight → `image_delivery` (formaat/compressie) en `image_size` (groter
    geladen dan getoond), op de reden per afbeelding. Een regel zonder herkende reden telt als
    `image_delivery`."""
    groups: dict[str, tuple[list[str], int]] = {}
    for item in (audit.get("details") or {}).get("items") or []:
        if not isinstance(item, dict):
            continue
        label = _item_label(item)
        reasons = ((item.get("subItems") or {}).get("items") or []) or [{}]
        for reason in reasons:
            text = str((reason or {}).get("reason") or "")
            key = "image_size" if _IMAGE_SIZE_REASON_RE.search(text) else "image_delivery"
            urls, wasted = groups.get(key, ([], 0))
            if label and label[:MAX_AUDIT_ITEM_CHARS] not in urls and len(urls) < MAX_AUDIT_ITEMS:
                urls.append(label[:MAX_AUDIT_ITEM_CHARS])
            amount = (reason or {}).get("wastedBytes")
            if amount is None and len(reasons) == 1:
                amount = item.get("wastedBytes")
            groups[key] = (urls, wasted + (amount if isinstance(amount, (int, float)) else 0))
    if not groups:
        return {"image_delivery": _audit_entry(audit)}
    return {
        key: _audit_entry(audit, items=urls, savings_bytes=_int_or_none(wasted) or None)
        for key, (urls, wasted) in groups.items()
    }


def _text_compression(audit: dict[str, Any], page_url: str | None) -> dict[str, Any] | None:
    """document-latency-insight: alleen het onderdeel "Applies text compression" (het HTML-document)."""
    checks = (audit.get("details") or {}).get("items")
    check = checks.get("usesCompression") if isinstance(checks, dict) else None
    if not isinstance(check, dict) or check.get("value") is not False:
        return None
    debug = (audit.get("details") or {}).get("debugData") or {}
    return {
        "id": audit.get("id"),
        "title": check.get("label") or audit.get("title"),
        "display": None,
        "savings_ms": None,
        "savings_bytes": _int_or_none(debug.get("wastedBytes")) or None,
        "items": [page_url[:MAX_AUDIT_ITEM_CHARS]] if page_url else [],
    }


def parse_audits(lighthouse: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """(`audits`, `audits_other`): de niet-geslaagde audits onder onze sleutels (AUDIT_IDS) en de
    overige niet-geslaagde performance-audits (zonder meetwaarden en zonder wat al een sleutel heeft).
    """
    audits = lighthouse.get("audits") or {}
    found: dict[str, Any] = {}
    used: set[str] = set()
    for key, ids in AUDIT_IDS.items():
        for audit_id in ids:
            audit = audits.get(audit_id)
            if not _failed(audit):
                continue
            used.add(audit_id)
            if audit_id == _IMAGE_DELIVERY:
                for sub_key, entry in _split_image_delivery(audit).items():
                    found.setdefault(sub_key, entry)
            else:
                found.setdefault(key, _audit_entry(audit))
            break
    latency = audits.get(_DOCUMENT_LATENCY)
    if isinstance(latency, dict) and "text_compression" not in found:
        entry = _text_compression(latency, lighthouse.get("finalDisplayedUrl") or lighthouse.get("finalUrl"))
        if entry is not None:
            found["text_compression"] = entry
            used.add(_DOCUMENT_LATENCY)

    mapped = {audit_id for ids in AUDIT_IDS.values() for audit_id in ids} | used
    refs = ((lighthouse.get("categories") or {}).get("performance") or {}).get("auditRefs")
    if isinstance(refs, list) and refs:
        candidates = [r.get("id") for r in refs if isinstance(r, dict) and r.get("group") in _AUDIT_GROUPS]
    else:
        candidates = list(audits)
    other: list[dict[str, Any]] = []
    for audit_id in candidates:
        if audit_id in mapped or audit_id in _METRIC_AUDITS or not _failed(audits.get(audit_id)):
            continue
        other.append({"id": audit_id, "title": audits[audit_id].get("title") or audit_id})
        if len(other) >= MAX_OTHER_AUDITS:
            break
    return found, other


def parse_psi_response(payload: dict[str, Any]) -> dict[str, Any]:
    lighthouse = payload.get("lighthouseResult") or {}
    audits = lighthouse.get("audits") or {}
    perf_score = ((lighthouse.get("categories") or {}).get("performance") or {}).get("score")

    lab = {
        "lcp": _audit_value(audits, "largest-contentful-paint"),
        "cls": _audit_value(audits, "cumulative-layout-shift"),
        "tbt": _audit_value(audits, "total-blocking-time"),
        "fcp": _audit_value(audits, "first-contentful-paint"),
        "si": _audit_value(audits, "speed-index"),
        "ttfb": _audit_value(audits, "server-response-time"),
        # Totale overdrachtsgrootte in bytes (regel cwv_page_weight in issues.py).
        "total_byte_weight": _audit_value(audits, "total-byte-weight"),
        "performance_score": round(perf_score * 100) if isinstance(perf_score, (int, float)) else None,
    }
    lab_status = _worst([rate("lcp", lab["lcp"]), rate("cls", lab["cls"]), rate("tbt", lab["tbt"])])

    field: dict[str, Any] | None = None
    experience = payload.get("loadingExperience") or {}
    metrics = experience.get("metrics") or {}
    if metrics:
        field = {"origin_fallback": bool(experience.get("origin_fallback"))}
        for api_key, short in _FIELD_METRICS.items():
            metric = metrics.get(api_key)
            if not metric:
                continue
            value = metric.get("percentile")
            if short == "cls" and isinstance(value, (int, float)):
                value = value / 100  # API levert CLS x100
            field[short] = {
                "value": value,
                "rating": _CATEGORY_MAP.get(str(metric.get("category") or "").upper()),
            }
        field["overall"] = _CATEGORY_MAP.get(str(experience.get("overall_category") or "").upper())

    # Velddata van de pagina zelf (geen origin-fallback) is leidend, anders lab.
    if field and not field["origin_fallback"] and field.get("overall"):
        status, source = field["overall"], "field"
    else:
        status, source = lab_status, "lab"

    found, other = parse_audits(lighthouse)
    return {
        "lab": lab, "field": field, "status": status, "source": source, "strategy": "mobile",
        "audits": found, "audits_other": other,
    }


async def _measure_one(
    client: httpx.AsyncClient, url: str, api_key: str
) -> tuple[dict[str, Any] | None, str | None]:
    params = {"url": url, "strategy": "mobile", "category": "performance", "key": api_key}
    last_error = "Onbekende fout"
    for attempt in range(MAX_ATTEMPTS):
        try:
            response = await client.get(PSI_ENDPOINT, params=params)
        except httpx.HTTPError as exc:
            last_error = f"PSI niet bereikbaar: {exc.__class__.__name__}"
            await asyncio.sleep(2 * (attempt + 1))
            continue
        if response.status_code == 200:
            return parse_psi_response(response.json()), None
        try:
            message = (response.json().get("error") or {}).get("message") or response.text[:200]
        except ValueError:
            message = response.text[:200]
        last_error = f"PSI {response.status_code}: {message}"
        if response.status_code in {429, 500, 502, 503, 504}:
            await asyncio.sleep(5 * (attempt + 1))
            continue
        break  # 400 (bijv. pagina niet laadbaar) heeft geen zin om te herhalen
    return None, last_error


async def measure_vitals(
    urls: list[str],
    *,
    api_key: str,
    concurrency: int,
    on_result: Callable[[str, dict[str, Any] | None, str | None], bool],
) -> None:
    """Meet elke URL; `on_result` geeft False terug om te stoppen."""
    sem = asyncio.Semaphore(concurrency)
    stop = asyncio.Event()

    async with httpx.AsyncClient(timeout=120.0) as client:

        async def _one(url: str) -> None:
            if stop.is_set():
                return
            async with sem:
                if stop.is_set():
                    return
                data, error = await _measure_one(client, url, api_key)
                if not on_result(url, data, error):
                    stop.set()

        await asyncio.gather(*(_one(u) for u in urls))
