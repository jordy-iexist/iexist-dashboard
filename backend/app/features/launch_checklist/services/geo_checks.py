"""Automatische evaluatie van de fase-2 GEO/SEO-checklist.

`evaluate_checklist` werkt alleen op opgeslagen data (verrijkte fase-1 pagina's,
fase-1 ai_checks en de `extras` die de worker éénmalig ophaalt), zodat we de
checklist zonder nieuwe fetches kunnen herberekenen (bijv. na een
paginatype-correctie).
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Callable, Iterable
from urllib.parse import parse_qsl, urlencode, urlparse

import httpx
from celery.exceptions import SoftTimeLimitExceeded

from app.core.url_guard import is_safe_external_url
from app.db.models import LaunchScanPage
from app.features.launch_checklist.services.discovery import (
    SITEMAP_MAX_BYTES,
    SITEMAP_MAX_ENTRIES,
    USER_AGENT,
    DiscoveryResult,
    discover_from_sitemaps,
    get_with_fallback,
    root_domain_of,
    url_key,
)
from app.features.launch_checklist.services.geo_checklist import ITEMS, PROFILE_PLATFORMS
from app.features.launch_checklist.services.geo_extract import all_types, platform_of, types_of
from app.features.launch_checklist.services.link_graph import GraphNode, GraphResult, build_link_graph
from app.features.launch_checklist.services.issues import (
    PAGE_WEIGHT_POOR_BYTES,
    PAGE_WEIGHT_WARN_BYTES,
    THIN_CONTENT_WORDS,
    THIN_MAIN_WORDS,
    _is_indexable_html,
    _is_ok_html,
    final_status,
    is_valuable,
    redirect_hops,
    robots_blocked_in_sitemap,
    thin_content_check,
)
from app.features.launch_checklist.services.page_types import PAGE_TYPES, is_pagination

MAX_EVIDENCE_URLS = 15
ORG_TYPES = {
    "Organization", "LocalBusiness", "Corporation", "ProfessionalService", "Store", "Restaurant",
    "LegalService", "MedicalBusiness", "HomeAndConstructionBusiness", "AutomotiveBusiness",
    "FinancialService", "RealEstateAgent", "HealthAndBeautyBusiness", "Dentist", "Physician",
    "LodgingBusiness", "FoodEstablishment", "SportsActivityLocation", "EducationalOrganization",
    "NGO", "OnlineStore", "OnlineBusiness", "EmploymentAgency", "TravelAgency", "Electrician",
    "Plumber", "RoofingContractor", "GeneralContractor", "HVACBusiness", "Locksmith",
    "MovingCompany", "InsuranceAgency", "AccountingService", "Attorney", "Notary",
}
ARTICLE_TYPES = {"BlogPosting", "Article", "NewsArticle", "TechArticle", "Report"}
PRODUCT_TYPES = {"Product", "ProductGroup", "IndividualProduct"}
EXCLUDED_THIN_TYPES = {"contact", "juridisch", "archief"}


def is_org_type(t: str) -> bool:
    return t in ORG_TYPES or (t != "Service" and t.endswith(("Business", "Store", "Organization", "Service")))


def is_home_page(p: LaunchScanPage) -> bool:
    """Homepage = pad '/' (ook als het domein naar www of https doorverwijst)."""
    for candidate in (p.final_url, p.url):
        if not candidate:
            continue
        parsed = urlparse(candidate)
        if parsed.path in ("", "/") and not parsed.query:
            return True
    return False


def _host(url: str | None) -> str:
    host = (urlparse(url or "").hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def find_home(pages: list[LaunchScanPage], base_url: str | None = None) -> LaunchScanPage | None:
    """Homepage van de scan.

    `base_url`: adres van de scan. Een pagina op die host gaat voor, zodat een extra URL
    met pad '/' op een subdomein (bijv. app.klant.nl uit Ahrefs) niet de homepage wordt.
    www en zonder www gelden als dezelfde host.
    """
    homes = [p for p in pages if is_home_page(p)]
    scan_host = _host(base_url)

    def other_host(p: LaunchScanPage) -> bool:
        return bool(scan_host) and scan_host not in {_host(p.url), _host(p.final_url)}

    homes.sort(key=lambda p: (other_host(p), not _is_ok_html(p), bool(p.redirect_chain)))
    return homes[0] if homes else None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _r(status: str, message: str, evidence: list[Any] | None = None, details: Any = None) -> dict[str, Any]:
    return {"status": status, "message": message, "evidence": evidence or [], "details": details}


def _urls(pages: Iterable[LaunchScanPage]) -> list[str]:
    return [p.url for p in pages][:MAX_EVIDENCE_URLS]


def _sig(p: LaunchScanPage) -> dict[str, Any]:
    return p.signals or {}


def _thin_words(p: LaunchScanPage) -> str:
    _, words, measure = thin_content_check(p)
    return f"{words} w hoofdinhoud" if measure == "main" else f"{words} w totaal"


def _value_note(p: LaunchScanPage) -> str:
    parts = []
    if getattr(p, "org_traffic", None):
        parts.append(f"{p.org_traffic} bezoeken/maand")
    if getattr(p, "refdomains", None):
        parts.append(f"{p.refdomains} verwijzende domeinen")
    return ", ".join(parts)


def _orphans_result(orphans: list[LaunchScanPage]) -> dict[str, Any]:
    """K8.1/K8.2: weespagina's; die met verkeer of backlinks volgens Ahrefs (`is_valuable`, zelfde
    grens als de prioriteitsverhoging van fase 1-actiepunten) eerst en als fout."""
    if not orphans:
        return _r("ok", "Geen verweesde pagina's gevonden.")
    valuable = [p for p in orphans if is_valuable(p)]
    rest = [p for p in orphans if not is_valuable(p)]
    message = f"{len(orphans)} pagina's staan in de sitemap maar krijgen geen enkele interne link."
    if valuable:
        message = (
            f"{len(valuable)} weespagina('s) met verkeer of backlinks volgens Ahrefs. " + message
        )
    evidence = [f"{p.url} ({_value_note(p)})" for p in valuable] + [p.url for p in rest]
    status = "error" if valuable or len(orphans) >= 10 else "warning"
    return _r(status, message, evidence[:MAX_EVIDENCE_URLS],
              {"pages": len(orphans), "valuable": len(valuable),
               "valuable_urls": [p.url for p in valuable[:MAX_EVIDENCE_URLS]]})


# --- extras (worker haalt dit één keer op) ---------------------------------

def _get(url: str) -> httpx.Response | None:
    if not is_safe_external_url(url):
        return None
    try:
        return get_with_fallback(
            httpx.get, url, follow_redirects=True, timeout=15.0, headers={"User-Agent": USER_AGENT}
        )
    except httpx.HTTPError:
        return None


def check_sitemap_index(origin: str) -> dict[str, Any]:
    return check_sitemap_url(f"{origin}/sitemap_index.xml")


def check_sitemap_url(url: str) -> dict[str, Any]:
    """Bereikbaarheid en grove inhoud van één XML-sitemap (sitemap_index.xml of die uit het klantprofiel)."""
    resp = _get(url)
    if resp is None:
        return {"url": url, "status": None}
    body = resp.text[:500_000] if resp.status_code == 200 else ""
    content_type = resp.headers.get("content-type", "")
    is_xml = "xml" in content_type.lower() or body.lstrip().startswith("<?xml") or "<urlset" in body or "<sitemapindex" in body
    return {
        "url": url,
        "final_url": str(resp.url),
        "status": resp.status_code,
        "is_xml": bool(is_xml),
        "child_sitemaps": body.count("<sitemap>") + body.count("<sitemap "),
        "urls": body.count("<url>"),
    }


def check_html_sitemap(origin: str, linked: str | None) -> dict[str, Any]:
    candidates = [linked] if linked else []
    candidates += [f"{origin}/sitemap/", f"{origin}/html-sitemap/", f"{origin}/sitemap.html"]
    tried: list[dict[str, Any]] = []
    for url in candidates:
        resp = _get(url)
        if resp is None:
            tried.append({"url": url, "status": None})
            continue
        is_html = "html" in resp.headers.get("content-type", "").lower()
        tried.append({"url": url, "status": resp.status_code})
        if resp.status_code == 200 and is_html and url_key(str(resp.url)) != url_key(origin + "/"):
            links = resp.text.lower().count("<a ")
            return {"found": True, "url": str(resp.url), "linked": url == linked, "links": links, "tried": tried}
    return {"found": False, "tried": tried}


MAX_AUDIT_FILES = 60
MAX_AUDIT_ORIGINS = 30


def sitemap_audit_of(discovery: DiscoveryResult) -> dict[str, Any]:
    """Kengetallen van de sitemaps voor S1.2, S3.1–S3.3 (geen URL-lijst: past in `extras`)."""
    top = sorted(discovery.origins.items(), key=lambda kv: -kv[1])[:MAX_AUDIT_ORIGINS]
    return {
        "files": discovery.sitemap_files[:MAX_AUDIT_FILES],
        "origins": dict(top),
        "origin_samples": {origin: discovery.origin_samples.get(origin, []) for origin, _ in top},
        "multi_total": discovery.multi_sitemap_total,
        "multi_sample": discovery.multi_sitemap_sample,
    }


def audit_sitemaps(base_url: str, fallback_sitemap_url: str | None = None) -> dict[str, Any] | None:
    """Sitemaps opnieuw doorlopen (zelfde route als de nulmeting); None als dat misgaat."""
    try:
        discovery = discover_from_sitemaps(base_url, max_urls=0, fallback_sitemap_url=fallback_sitemap_url)
    except SoftTimeLimitExceeded:
        raise
    except Exception:  # de rest van de checklist kan zonder
        return None
    return sitemap_audit_of(discovery)


TRUST_LINK_KINDS = ("terms", "privacy", "contact")


def link_status(url: str, get: Callable[..., httpx.Response] | None = None) -> dict[str, Any]:
    """Status van één gelinkte pagina (E4/E5), redirects gevolgd. `get`: voor tests."""
    if not is_safe_external_url(url):
        return {"url": url, "status": None, "error": "adres niet toegestaan"}
    try:
        resp = get_with_fallback(
            get or httpx.get, url, follow_redirects=True, timeout=15.0, headers={"User-Agent": USER_AGENT}
        )
    except httpx.HTTPError as exc:
        return {"url": url, "status": None, "error": (str(exc) or type(exc).__name__)[:200]}
    return {"url": url, "status": resp.status_code, "final_url": str(resp.url), "redirected": bool(resp.history)}


def check_trust_links(
    pages: list[LaunchScanPage], get: Callable[..., httpx.Response] | None = None
) -> dict[str, dict[str, Any]]:
    """E4.1/E4.2/E5.1: status van de gelinkte voorwaarden-, privacy- en contactpagina.

    Staat de pagina al in de scan, dan leest de evaluatie de status daar; anders hier één
    verzoek per pagina. Resultaat per soort (terms/privacy/contact).
    """
    fetched = [p for p in pages if _is_ok_html(p) and p.signals is not None]
    by_key = _pages_by_key(pages)
    out: dict[str, dict[str, Any]] = {}
    for kind in TRUST_LINK_KINDS:
        link = _first_link(fetched, kind)
        if link and url_key(link) not in by_key:
            out[kind] = link_status(link, get)
    return out


def detect_webshop(pages: list[LaunchScanPage]) -> dict[str, Any]:
    plugins: Counter[str] = Counter()
    product_pages = 0
    product_schema = 0
    for p in pages:
        sig = _sig(p)
        plugins.update(sig.get("plugins") or [])
        if p.page_type in {"product", "categorie"}:
            product_pages += 1
        if all_types(p.jsonld or []) & PRODUCT_TYPES:
            product_schema += 1
    reasons: list[str] = []
    for name in ("woocommerce", "shopify", "lightspeed", "magento"):
        if plugins.get(name):
            reasons.append(f"{name} gedetecteerd")
    if product_pages >= 3:
        reasons.append(f"{product_pages} product-/categoriepagina's")
    if product_schema >= 3:
        reasons.append(f"{product_schema} pagina's met Product-schema")
    return {"detected": bool(reasons), "reasons": reasons, "plugins": sorted(plugins)}


# --- sitemaps (S1.2, S3.1–S3.3, S3.5) ----------------------------------------

_SITEMAP_KEYS = ("sitemap_syntax", "sitemap_size", "sitemap_scope", "sitemap_duplicates")
_TAG_AUTHOR_RE = re.compile(r"/(tag|tags|author|auteur)/")


def _origin_of(url: str | None) -> str:
    parsed = urlparse(url or "")
    return f"{parsed.scheme}://{(parsed.netloc or '').lower()}"


def _sitemap_error_text(error: str) -> str:
    if error == "html":
        return "HTML in plaats van XML"
    if error.startswith("syntax:"):
        return f"syntaxfout ({error[len('syntax:'):].strip()})"
    if error.startswith("root:"):
        return f"verkeerd root-element <{error[len('root:'):].strip()}> (verwacht urlset of sitemapindex)"
    return error


def _scope_reason(origin: str, site_origin: str) -> str | None:
    """Waarom een sitemap-URL buiten de site valt; None als hij erbinnen valt."""
    o, s = urlparse(origin), urlparse(site_origin)
    if root_domain_of(origin) != root_domain_of(site_origin):
        return "ander domein"
    if (o.hostname or "") != (s.hostname or ""):
        return "ander subdomein"
    if o.scheme != s.scheme:
        return "ander protocol"
    return None


def _sitemap_audit_results(audit: dict[str, Any] | None, site_origin: str) -> dict[str, dict[str, Any]]:
    """S1.2, S3.1, S3.2 en S3.3 uit `extras["sitemap_audit"]` (fase 2 haalt de sitemaps zelf op)."""
    if not isinstance(audit, dict):
        return {key: _r("unknown", "Niet gecontroleerd: de sitemaps zijn bij deze scan niet doorgelopen. Draai fase 2 opnieuw.")
                for key in _SITEMAP_KEYS}
    out: dict[str, dict[str, Any]] = {}
    files = [f for f in audit.get("files") or [] if isinstance(f, dict)]
    answered = [f for f in files if f.get("status") == 200]
    parsed = [f for f in answered if f.get("kind")]

    # S1.2: alleen aangewezen sitemaps (robots.txt, sitemapindex, klantprofiel) of iets dat op XML
    # lijkt; een gok-adres als /sitemap.xml dat de homepage teruggeeft, is geen sitemap.
    broken = [f for f in answered if f.get("error") and (f.get("explicit") or f.get("looks_xml"))]
    if broken:
        rows = [{"url": f.get("url"), "error": _sitemap_error_text(str(f["error"]))} for f in broken]
        out["sitemap_syntax"] = _r("error", f"{len(broken)} sitemap(s) niet te lezen als XML-sitemap.",
                                   [f"{r['url']}: {r['error']}" for r in rows][:MAX_EVIDENCE_URLS],
                                   {"sitemaps": rows[:MAX_EVIDENCE_URLS]})
    elif not parsed:
        out["sitemap_syntax"] = _r("nvt", "Geen sitemap gevonden om te controleren.")
    else:
        out["sitemap_syntax"] = _r("ok", f"Alle {len(parsed)} sitemap(s) zijn geldige XML met urlset of sitemapindex.")

    # S3.1
    too_big = [f for f in parsed if (f.get("bytes") or 0) > SITEMAP_MAX_BYTES or (f.get("entries") or 0) > SITEMAP_MAX_ENTRIES]
    if too_big:
        rows = [{"url": f.get("url"), "bytes": f.get("bytes"), "entries": f.get("entries")} for f in too_big]
        out["sitemap_size"] = _r("error", f"{len(too_big)} sitemap(s) groter dan 50 MB of met meer dan 50.000 URL's.",
                                 [f"{r['url']} ({r['entries']} URL's, {round((r['bytes'] or 0) / 1024 / 1024, 1)} MB)" for r in rows][:MAX_EVIDENCE_URLS],
                                 {"sitemaps": rows[:MAX_EVIDENCE_URLS]})
    elif not parsed:
        out["sitemap_size"] = _r("nvt", "Geen sitemap gevonden om te controleren.")
    else:
        largest = max(parsed, key=lambda f: f.get("entries") or 0)
        out["sitemap_size"] = _r("ok", f"Alle {len(parsed)} sitemap(s) blijven onder 50 MB en 50.000 URL's "
                                       f"(grootste: {largest.get('entries') or 0} URL's).")

    # S3.2
    origins = {o: n for o, n in (audit.get("origins") or {}).items() if isinstance(n, int)}
    samples = audit.get("origin_samples") or {}
    outside = []
    for origin, count in sorted(origins.items(), key=lambda kv: -kv[1]):
        reason = _scope_reason(origin, site_origin)
        if reason:
            outside.append({"origin": origin, "reason": reason, "count": count, "examples": (samples.get(origin) or [])[:5]})
    if not origins:
        out["sitemap_scope"] = _r("nvt", "Geen URL's in de sitemap gevonden.")
    elif not outside:
        out["sitemap_scope"] = _r("ok", f"Alle sitemap-URL's staan op {site_origin}.")
    else:
        total = sum(o["count"] for o in outside)
        summary = ", ".join(f"{o['count']}× {o['reason']} ({o['origin']})" for o in outside[:5])
        out["sitemap_scope"] = _r("error" if total > 10 else "warning",
                                  f"{total} sitemap-URL('s) staan buiten {site_origin}: {summary}.",
                                  [u for o in outside for u in o["examples"]][:MAX_EVIDENCE_URLS],
                                  {"outside": total, "site": site_origin, "origins": outside[:10]})

    # S3.3
    multi_total = audit.get("multi_total") or 0
    multi_sample = [m for m in audit.get("multi_sample") or [] if isinstance(m, dict)]
    if not parsed:
        out["sitemap_duplicates"] = _r("nvt", "Geen sitemap gevonden om te controleren.")
    elif multi_total:
        out["sitemap_duplicates"] = _r("warning", f"{multi_total} pagina('s) staan in meer dan één sitemap.",
                                       [f"{m.get('url')} (in {len(m.get('sitemaps') or [])} sitemaps)" for m in multi_sample][:MAX_EVIDENCE_URLS],
                                       {"pages": multi_total, "examples": multi_sample[:MAX_EVIDENCE_URLS]})
    else:
        out["sitemap_duplicates"] = _r("ok", "Geen pagina's die in meer dan één sitemap staan.")
    return out


def _not_for_sitemap(p: LaunchScanPage) -> bool:
    """Pagina's die niet in de sitemap horen (K2.1/K2.2): parameter-URL, tag-/auteursarchief, paginatie."""
    return "?" in p.url or bool(_TAG_AUTHOR_RE.search((p.path or "").lower())) or is_pagination(p.url)


def _missing_from_sitemap(
    ok_html: list[LaunchScanPage], indexable: list[LaunchScanPage], site_origin: str, discovery_source: str | None,
) -> dict[str, Any]:
    """S3.5: indexeerbare pagina's in de scan die niet in de sitemap staan.

    De nulmeting volgt bij een sitemap geen links; pagina's buiten de sitemap komen dan alleen
    uit Ahrefs. Zonder sitemap (gecrawld) is er niets om mee te vergelijken.
    """
    if discovery_source != "sitemap":
        return _r("nvt", "Pagina's zijn gevonden door te crawlen; er is geen sitemap om mee te vergelijken.")
    if all(p.in_sitemap for p in ok_html):
        return _r("info", "De scan bevat alleen pagina's uit de sitemap (geen extra pagina's uit Ahrefs); "
                          "ontbrekende pagina's zijn zo niet te vinden.")
    site_host = _host(site_origin)
    missing = [p for p in indexable if not p.in_sitemap and _host(p.final_url or p.url) == site_host
               and not _not_for_sitemap(p)]
    if not missing:
        return _r("ok", "Alle indexeerbare pagina's in de scan staan in de sitemap.")
    valuable = [p for p in missing if is_valuable(p)]
    rest = [p for p in missing if not is_valuable(p)]
    evidence = [f"{p.url} ({_value_note(p)})" for p in valuable] + [p.url for p in rest]
    return _r("warning", f"{len(missing)} indexeerbare pagina('s) staan niet in de sitemap"
                         + (f", waarvan {len(valuable)} met verkeer of backlinks volgens Ahrefs." if valuable else "."),
              evidence[:MAX_EVIDENCE_URLS],
              {"pages": len(missing), "valuable": len(valuable), "urls": [p.url for p in (valuable + rest)[:50]]})


# --- paginatie (K7.1) ---------------------------------------------------------

_SERIES_PATH_RE = re.compile(r"^(.*?)/page/(\d+)/?$", re.IGNORECASE)
# Alleen page/paged: ?p=123 is in WordPress een bericht-ID, geen paginanummer.
_SERIES_PARAMS = {"page", "paged"}


def pagination_parts(url: str) -> tuple[str, int] | None:
    """(url_key van pagina 1, paginanummer) voor /…/page/N/ en ?page=N / ?paged=N; anders None."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    match = _SERIES_PATH_RE.match(parsed.path or "")
    if match:
        return url_key(parsed._replace(path=(match.group(1) or "") + "/", fragment="").geturl()), int(match.group(2))
    pairs = parse_qsl(parsed.query, keep_blank_values=True)
    for i, (name, value) in enumerate(pairs):
        if name.lower() in _SERIES_PARAMS and value.isdigit():
            rest = pairs[:i] + pairs[i + 1:]
            return url_key(parsed._replace(query=urlencode(rest), fragment="").geturl()), int(value)
    return None


def _pages_by_key(pages: list[LaunchScanPage]) -> dict[str, tuple[LaunchScanPage, bool]]:
    """url_key → (pagina, gevonden via de eindbestemming?). De opgevraagde URL gaat voor."""
    out: dict[str, tuple[LaunchScanPage, bool]] = {}
    for p in pages:
        out.setdefault(url_key(p.url), (p, False))
    for p in pages:
        if p.final_url:
            out.setdefault(url_key(p.final_url), (p, True))
    return out


def _pagination_result(
    pages: list[LaunchScanPage], ok_html: list[LaunchScanPage], fetched: list[LaunchScanPage],
) -> dict[str, Any]:
    paginated = [p for p in ok_html if is_pagination(p.url)]
    linked_pagination = sorted({link for p in fetched for link in (p.outlinks or []) if is_pagination(link)})
    scanned_pagination = [p for p in pages if is_pagination(p.url)]
    if not scanned_pagination and not linked_pagination:
        return _r("nvt", "Geen paginatie-URL's gevonden.")

    # Fouten: gescande paginatie-URL's met 4xx/5xx of zonder antwoord, en gelinkte die de
    # linkcontrole van fase 1 als kapot meldde.
    broken: list[dict[str, Any]] = []
    seen: set[str] = set()
    for p in scanned_pagination:
        status = final_status(p)
        if (status or 0) >= 400 or p.status_code is None:
            broken.append({"url": p.url, "status": status})
            seen.add(url_key(p.url))
    for p in pages:
        for link in p.broken_links or []:
            if isinstance(link, dict) and link.get("url") and is_pagination(link["url"]) and url_key(link["url"]) not in seen:
                seen.add(url_key(link["url"]))
                broken.append({"url": link["url"], "status": link.get("status")})

    # Reeksen: elke opgehaalde pagina k waarna nog een hoger nummer bekend is, moet naar k+1 linken.
    # Zo vallen zowel 'pagina 2 niet bereikbaar' (k = 1) als een gat in de reeks op.
    series: dict[str, dict[int, str]] = defaultdict(dict)
    for url in [p.url for p in pages] + linked_pagination:
        parts = pagination_parts(url)
        if parts:
            series[parts[0]].setdefault(parts[1], url)
    by_key = _pages_by_key(pages)
    missing_links: list[dict[str, Any]] = []
    for base, numbers in series.items():
        top = max(numbers)
        if top < 2:
            continue
        for k in sorted(set(numbers) | {1}):
            if k >= top:
                continue
            hit = by_key.get(base if k == 1 else url_key(numbers[k]))
            p = hit[0] if hit else None
            if p is None or p.signals is None or p.outlinks is None or not _is_ok_html(p):
                continue
            linked = {pagination_parts(link) for link in p.outlinks}
            if (base, k + 1) not in linked:
                missing_links.append({"url": p.url, "next_page": k + 1})

    bad_pag = [p for p in paginated if p.indexability_reason == "Canonical naar andere URL"]
    problems: list[str] = []
    evidence: list[str] = []
    if broken:
        problems.append(f"{len(broken)} paginatie-URL('s) geven een fout")
        evidence += [f"fout: {b['url']} (status {b['status'] or 'onbereikbaar'})" for b in broken]
    if missing_links:
        problems.append(f"{len(missing_links)} paginatiepagina('s) linken niet naar de volgende pagina "
                        "(volgende pagina niet bereikbaar of gat in de reeks)")
        evidence += [f"geen link naar pagina {m['next_page']}: {m['url']}" for m in missing_links]
    if bad_pag:
        problems.append(f"{len(bad_pag)} paginatiepagina's hebben een canonical naar een andere URL (meestal pagina 1); "
                        "gebruik een canonical naar zichzelf")
        evidence += [f"canonical elders: {p.url}" for p in bad_pag]
    if problems:
        details: dict[str, Any] = {}
        if broken:
            details["broken"] = broken[:MAX_EVIDENCE_URLS]
        if missing_links:
            details["missing_links"] = missing_links[:MAX_EVIDENCE_URLS]
        if bad_pag:
            details["canonical_elsewhere"] = len(bad_pag)
        return _r("error" if broken else "warning", "; ".join(problems) + ".", evidence[:MAX_EVIDENCE_URLS], details)
    if paginated:
        noindex_pag = [p for p in paginated if "noindex" in (p.indexability_reason or "")]
        msg = f"{len(paginated)} paginatiepagina's gecontroleerd; canonicals verwijzen naar zichzelf en de reeksen zijn doorlopend gelinkt."
        if noindex_pag:
            msg += f" {len(noindex_pag)} staan op noindex (bewuste keuze?)."
        return _r("ok", msg, _urls(paginated))
    return _r("info", f"{len(linked_pagination)} paginatie-URL's gelinkt, maar niet gescand (niet in sitemap). Controleer canonical en indexatie handmatig.",
              linked_pagination[:MAX_EVIDENCE_URLS])


# --- interne links (K10–K13) ----------------------------------------------------

UNCRAWLABLE_KIND_LABELS = {
    "no_href": "<a> zonder href",
    "javascript": 'href="javascript:…"',
    "hash_onclick": 'href="#" met onclick',
    "onclick_element": "klikbaar element zonder <a>",
}


def _nofollow_list(p: LaunchScanPage) -> list[str] | None:
    value = _sig(p).get("nofollow_outlinks")
    return value if isinstance(value, list) else None


def _page_graph(pages: list[LaunchScanPage], home: LaunchScanPage | None) -> GraphResult:
    """Linkgraaf uit de opgeslagen outlinks, met nofollow per link en de indexeerbaarheid van de bron."""
    return build_link_graph(
        [GraphNode(p.id, p.url, p.final_url, p.outlinks if p.signals is not None else None,
                   nofollow=_nofollow_list(p), indexable=_is_indexable_html(p))
         for p in pages],
        home.id if home is not None else None,
    )


def _uncrawlable_result(fetched: list[LaunchScanPage]) -> dict[str, Any]:
    """K13.1: pagina's met interne links die een crawler niet kan volgen."""
    if not any("uncrawlable_links_count" in _sig(p) for p in fetched):
        return _r("unknown", "Niet-crawlbare links zijn bij deze scan niet vastgelegd. Draai fase 2 opnieuw.")
    hits = [p for p in fetched if (_sig(p).get("uncrawlable_links_count") or 0) > 0]
    if not hits:
        return _r("ok", "Alle interne links zijn gewone <a href>-links.")
    total = sum(_sig(p)["uncrawlable_links_count"] for p in hits)
    examples: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for p in hits:
        for link in _sig(p).get("uncrawlable_links") or []:
            if not isinstance(link, dict):
                continue
            marker = (str(link.get("kind")), str(link.get("snippet")))
            if marker in seen or len(examples) >= 10:
                continue
            seen.add(marker)
            examples.append({"url": p.url, "kind": UNCRAWLABLE_KIND_LABELS.get(link.get("kind"), link.get("kind")),
                             "tag": link.get("tag"), "target": link.get("target"), "snippet": link.get("snippet")})
    hits.sort(key=lambda p: -_sig(p)["uncrawlable_links_count"])
    return _r("warning", f"{len(hits)} pagina's hebben samen {total} interne link(s) die crawlers niet kunnen volgen "
                         "(JavaScript, onclick of <a> zonder href).",
              [f"{p.url} ({_sig(p)['uncrawlable_links_count']}×)" for p in hits][:MAX_EVIDENCE_URLS],
              {"pages": len(hits), "links": total, "examples": examples})


# --- vertrouwen (E4.1, E4.2, E5.1) ------------------------------------------------

def _link_target(link: str, by_key: dict[str, tuple[LaunchScanPage, bool]], checked: Any) -> dict[str, Any] | None:
    """Status van de pagina achter een link: uit de scan, anders uit `extras["trust_links"]`; None = onbekend."""
    hit = by_key.get(url_key(link))
    if hit:
        p, via_final = hit
        return {"url": link, "status": final_status(p), "redirected": bool(p.redirect_chain) and not via_final,
                "final_url": p.final_url or p.url}
    if isinstance(checked, dict) and checked.get("url") and url_key(checked["url"]) == url_key(link):
        return checked
    return None


def _link_problem(target: dict[str, Any] | None, label: str) -> tuple[str, str] | None:
    """(status, melding) als de gelinkte pagina kapot is of doorverwijst; None bij 200 of onbekend."""
    if target is None:
        return None
    status = target.get("status")
    if status is None or status >= 400:
        shown = f"status {status}" if status else "niet bereikbaar"
        return "error", f"De link naar {label} wijst naar een kapotte pagina ({shown})."
    if target.get("redirected"):
        return "warning", (f"De link naar {label} wijst naar een redirect (naar {target.get('final_url')}); "
                           "link direct naar de pagina zelf.")
    if status != 200:
        return "warning", f"De pagina met {label} geeft status {status} in plaats van 200."
    return None


def _link_details(target: dict[str, Any] | None) -> dict[str, Any] | None:
    if target is None:
        return None
    details = {"url": target.get("url"), "status": target.get("status")}
    if target.get("redirected"):
        details["final_url"] = target.get("final_url")
    return details


# --- evaluatie -------------------------------------------------------------

def _org_nodes(pages: list[LaunchScanPage]) -> list[tuple[LaunchScanPage, dict[str, Any]]]:
    out = []
    for p in pages:
        for node in p.jsonld or []:
            if isinstance(node, dict) and any(is_org_type(t) for t in types_of(node)):
                out.append((p, node))
    return out


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _address_text(value: Any) -> str | None:
    for v in _as_list(value):
        if isinstance(v, str) and v.strip():
            return v.strip()
        if isinstance(v, dict):
            parts = [v.get("streetAddress"), v.get("postalCode"), v.get("addressLocality"), v.get("addressCountry")]
            parts = [p if isinstance(p, str) else (p.get("name") if isinstance(p, dict) else None) for p in parts]
            text = ", ".join(str(p) for p in parts if p)
            if text:
                return text
    return None


def _org_nap(node: dict[str, Any]) -> dict[str, Any]:
    identifiers = []
    for ident in _as_list(node.get("identifier")):
        if isinstance(ident, dict):
            identifiers.append(f"{ident.get('name') or ident.get('propertyID') or 'id'}: {ident.get('value')}")
        elif ident:
            identifiers.append(str(ident))
    opening = node.get("openingHours") or node.get("openingHoursSpecification")
    location = node.get("location")
    address = node.get("address") or (location.get("address") if isinstance(location, dict) else None)
    return {
        "type": ", ".join(types_of(node)),
        "name": node.get("name") or node.get("legalName"),
        "address": _address_text(address),
        "telephone": node.get("telephone") or next(
            (cp.get("telephone") for cp in _as_list(node.get("contactPoint")) if isinstance(cp, dict) and cp.get("telephone")),
            None,
        ),
        "email": node.get("email") or next(
            (cp.get("email") for cp in _as_list(node.get("contactPoint")) if isinstance(cp, dict) and cp.get("email")),
            None,
        ),
        "kvk_or_id": ", ".join(identifiers) or node.get("taxID") or None,
        "vat": node.get("vatID"),
        "opening_hours": bool(opening),
        "logo": bool(node.get("logo")),
        "same_as": [s for s in _as_list(node.get("sameAs")) if isinstance(s, str)],
    }


def _coverage_result(
    pages: list[LaunchScanPage], expected: set[str], label_pages: str, label_schema: str,
) -> dict[str, Any]:
    if not pages:
        return _r("nvt", f"Geen {label_pages} gevonden.")
    missing = [p for p in pages if not (all_types(p.jsonld or []) & expected)]
    have = len(pages) - len(missing)
    pct = round(100 * have / len(pages))
    details = {"pages": len(pages), "with_schema": have, "coverage": pct}
    if not missing:
        return _r("ok", f"Alle {len(pages)} {label_pages} hebben {label_schema}.", details=details)
    status = "warning" if pct >= 50 else "error"
    return _r(status, f"{len(missing)} van de {len(pages)} {label_pages} missen {label_schema} ({pct}% dekking).",
              _urls(missing), details)


def _walk_nodes(value: Any, depth: int = 0) -> Iterable[dict[str, Any]]:
    """Alle JSON-LD-nodes, ook geneste (bijv. WebPage.mainEntity → Service)."""
    if depth > 8:
        return
    if isinstance(value, list):
        for v in value:
            yield from _walk_nodes(v, depth + 1)
    elif isinstance(value, dict):
        if types_of(value):
            yield value
        for v in value.values():
            if isinstance(v, (dict, list)):
                yield from _walk_nodes(v, depth + 1)


def _node_key(node: dict[str, Any]) -> str:
    return json.dumps(node, sort_keys=True, default=str)


def _local_service_result(pages: list[LaunchScanPage], home: LaunchScanPage | None) -> dict[str, Any]:
    """Landingspagina's: Service (of een paginaspecifieke LocalBusiness) met areaServed."""
    if not pages:
        return _r("nvt", "Geen landingspagina's gevonden.")
    # Een sitebrede Organization/LocalBusiness (ook op de homepage) zegt niets over deze plaats.
    site_wide = {_node_key(n) for n in _walk_nodes(home.jsonld or [])} if home is not None else set()
    ok, no_area, missing = [], [], []
    for p in pages:
        nodes = list(_walk_nodes(p.jsonld or []))
        services = [n for n in nodes if "Service" in types_of(n)]
        local_orgs = [n for n in nodes if any(is_org_type(t) for t in types_of(n)) and _node_key(n) not in site_wide]
        if any(n.get("areaServed") for n in services + local_orgs):
            ok.append(p)
        elif services:
            no_area.append(p)
        else:
            missing.append(p)
    total = len(pages)
    pct = round(100 * len(ok) / total)
    details = {"pages": total, "with_area_served": len(ok), "service_without_area": len(no_area),
               "without_service": len(missing), "coverage": pct}
    if not no_area and not missing:
        return _r("ok", f"Alle {total} landingspagina's hebben Service-schema met areaServed.", details=details)
    if not missing:
        return _r("warning", f"{len(no_area)} van de {total} landingspagina's hebben Service-schema maar geen areaServed.",
                  _urls(no_area), details)
    status = "warning" if pct >= 50 else "error"
    message = f"{len(missing)} van de {total} landingspagina's missen Service-schema met areaServed ({pct}% dekking)."
    if no_area:
        message += f" Nog {len(no_area)} hebben Service zonder areaServed."
    return _r(status, message, _urls(missing + no_area), details)


def evaluate_checklist(
    *,
    base_url: str,
    pages: list[LaunchScanPage],
    ai_checks: dict[str, Any] | None,
    extras: dict[str, Any],
    is_webshop: bool,
    discovery_source: str | None,
) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}

    ok_html = [p for p in pages if _is_ok_html(p)]
    fetched = [p for p in ok_html if p.signals is not None]
    indexable = [p for p in ok_html if p.indexable is True]
    by_type: dict[str, list[LaunchScanPage]] = defaultdict(list)
    for p in indexable:
        by_type[p.page_type or "overig"].append(p)
    home = find_home(ok_html, base_url)
    ai_by_key = {c.get("key"): c for c in (ai_checks or {}).get("checks", [])}

    # ---------------- Sitemaps ----------------
    sm = extras.get("sitemap_index") or {}
    if sm.get("status") == 200 and sm.get("is_xml"):
        msg = f"{sm.get('url')} is bereikbaar"
        if sm.get("child_sitemaps"):
            msg += f" en bevat {sm['child_sitemaps']} sub-sitemaps."
        elif sm.get("urls"):
            msg += f" ({sm['urls']} URL's)."
        else:
            msg += ", maar bevat geen sub-sitemaps of URL's."
        out["sitemap_xml"] = _r("ok" if (sm.get("child_sitemaps") or sm.get("urls")) else "warning", msg, [sm.get("url")], sm)
    else:
        others = ((ai_by_key.get("sitemap") or {}).get("details") or {}).get("sitemaps") or []
        # Laatste stap: de sitemap-URL uit het klantprofiel (alleen opgehaald als hij is ingevuld).
        profile_sm = extras.get("profile_sitemap") or {}
        if others:
            out["sitemap_xml"] = _r("warning", f"/sitemap_index.xml niet bereikbaar (status {sm.get('status')}), wel een andere sitemap gevonden.", others[:5], sm)
        elif profile_sm.get("status") == 200 and profile_sm.get("is_xml"):
            out["sitemap_xml"] = _r("warning", f"/sitemap_index.xml niet bereikbaar (status {sm.get('status')}), wel de sitemap uit het klantprofiel.", [profile_sm.get("url")], {**sm, "profile_sitemap": profile_sm})
        else:
            out["sitemap_xml"] = _r("error", f"Geen bereikbare XML-sitemap gevonden (/sitemap_index.xml gaf status {sm.get('status')}).", details=sm)

    hs = extras.get("html_sitemap") or {}
    if hs.get("found"):
        out["sitemap_html"] = _r("ok", f"HTML-sitemap gevonden ({hs.get('links', 0)} links)" + (", gelinkt vanaf de site." if hs.get("linked") else ", maar niet gelinkt vanaf de site."), [hs.get("url")], hs)
    else:
        out["sitemap_html"] = _r("warning", "Geen HTML-sitemappagina gevonden voor bezoekers.", details=hs)

    site_origin = _origin_of((home.final_url or home.url) if home is not None else base_url)
    out.update(_sitemap_audit_results(extras.get("sitemap_audit"), site_origin))
    out["sitemap_missing_pages"] = _missing_from_sitemap(ok_html, indexable, site_origin, discovery_source)

    # ---------------- Schema ----------------
    if not fetched:
        for key in [k for k, i in ITEMS.items() if i.section == "schema"]:
            out[key] = _r("unknown", "Geen pagina's opgehaald; schema kon niet worden gecontroleerd.")
    else:
        org = _org_nodes(fetched)
        org_pages = {p.id for p, _ in org}
        home_org = [n for p, n in org if home is not None and p.id == home.id]
        pct = round(100 * len(org_pages) / len(fetched))
        if home_org:
            out["schema_organization"] = _r("ok", f"Homepage heeft Organization/LocalBusiness-schema ({pct}% van de pagina's).", details={"coverage": pct})
        elif org:
            out["schema_organization"] = _r("warning", f"Organization-schema staat niet op de homepage, wel op {len(org_pages)} pagina's.", _urls(p for p, _ in org), {"coverage": pct})
        else:
            out["schema_organization"] = _r("error", "Geen Organization- of LocalBusiness-schema gevonden op de site.")

        primary = (home_org or [n for _, n in org] or [None])[0]
        if primary is None:
            out["schema_org_nap"] = _r("error", "Geen Organization-markup, dus ook geen NAP-gegevens in schema.")
        else:
            nap = _org_nap(primary)
            core_missing = [label for field, label in (("name", "naam"), ("address", "adres"), ("telephone", "telefoon")) if not nap.get(field)]
            extra_missing = [label for field, label in (("kvk_or_id", "KvK/identifier"), ("opening_hours", "openingstijden")) if not nap.get(field)]
            evidence = [f"{k}: {v}" for k, v in nap.items() if k != "same_as" and v not in (None, "", False)]
            if core_missing:
                out["schema_org_nap"] = _r("error" if len(core_missing) == 3 else "warning",
                                           f"Organization-markup mist: {', '.join(core_missing + extra_missing)}.", evidence, nap)
            elif extra_missing:
                out["schema_org_nap"] = _r("warning", f"Naam, adres en telefoon aanwezig; mist nog: {', '.join(extra_missing)}.", evidence, nap)
            else:
                out["schema_org_nap"] = _r("ok", "Naam, adres, telefoon, KvK/identifier en openingstijden staan in de markup.", evidence, nap)

        content_pages = [p for p in fetched if p.indexable is True and p.page_type not in {"home", "archief"}]
        with_bc = [p for p in content_pages if "BreadcrumbList" in all_types(p.jsonld or [])]
        if not content_pages:
            out["schema_breadcrumb"] = _r("nvt", "Geen subpagina's om te controleren.")
        else:
            bc_pct = round(100 * len(with_bc) / len(content_pages))
            missing = [p for p in content_pages if p not in with_bc]
            out["schema_breadcrumb"] = _r("ok" if bc_pct >= 90 else "warning" if bc_pct >= 40 else "error",
                                          f"{bc_pct}% van de subpagina's heeft BreadcrumbList.", _urls(missing), {"coverage": bc_pct})

        def typed(*types: str) -> list[LaunchScanPage]:
            return [p for p in fetched if p.indexable is True and p.page_type in types]

        out["schema_service"] = _coverage_result(typed("dienst"), {"Service"}, "dienstpagina's", "Service-schema")
        out["schema_service_local"] = _local_service_result(typed("landing"), home)
        out["schema_product"] = _coverage_result(typed("product"), PRODUCT_TYPES, "productpagina's", "Product-schema")
        out["schema_article"] = _coverage_result(typed("blog"), ARTICLE_TYPES, "blogpagina's", "BlogPosting/Article-schema")
        person_pages = typed("blog", "over_ons")
        if not person_pages:
            out["schema_person"] = _r("nvt", "Geen blog- of over-ons-pagina's gevonden.")
        else:
            with_person = [p for p in person_pages if "Person" in all_types(p.jsonld or [])]
            if with_person:
                out["schema_person"] = _r("ok" if len(with_person) * 2 >= len(person_pages) else "warning",
                                          f"{len(with_person)} van de {len(person_pages)} blog-/over-ons-pagina's hebben Person-schema.",
                                          _urls(p for p in person_pages if p not in with_person))
            else:
                out["schema_person"] = _r("warning", "Geen Person-schema gevonden op blogs of over ons (auteur/teamleden).", _urls(person_pages))
        faq_pages = [p for p in fetched if p.indexable is True and (_sig(p).get("faq") or "FAQPage" in all_types(p.jsonld or []))]
        out["schema_faq"] = _coverage_result(faq_pages, {"FAQPage"}, "pagina's met FAQ", "FAQPage-schema")
        out["schema_jobposting"] = _coverage_result(typed("vacature"), {"JobPosting"}, "vacaturepagina's", "JobPosting-schema")
        if is_webshop:
            brand_pages = typed("product")
            if not brand_pages:
                out["schema_brand"] = _r("nvt", "Geen productpagina's gevonden.")
            else:
                no_brand = [p for p in brand_pages if "Brand" not in all_types(p.jsonld or [])
                            and not any(isinstance(n, dict) and n.get("brand") for n in (p.jsonld or []))]
                have = len(brand_pages) - len(no_brand)
                out["schema_brand"] = _r("ok" if not no_brand else "warning" if have else "error",
                                         f"{have} van de {len(brand_pages)} productpagina's hebben een Brand.", _urls(no_brand))
            out["schema_itemlist"] = _coverage_result(typed("categorie"), {"ItemList", "OfferCatalog"}, "categoriepagina's", "ItemList-schema")
            rating_pages = [p for p in fetched if p.indexable is True and _sig(p).get("reviews")]
            out["schema_rating"] = _coverage_result(rating_pages, {"AggregateRating"}, "pagina's met beoordelingen", "AggregateRating-schema")
        else:
            for key in ("schema_brand", "schema_itemlist", "schema_rating"):
                out[key] = _r("nvt", "Geen webshop.")

    # ---------------- Entiteit ----------------
    org_nodes = _org_nodes(fetched)
    same_as: dict[str, list[str]] = defaultdict(list)
    for _, node in org_nodes:
        for link in _org_nap(node)["same_as"]:
            platform = platform_of(link) or "other"
            if link not in same_as[platform]:
                same_as[platform].append(link)
    site_profiles: dict[str, list[str]] = defaultdict(list)
    for p in fetched:
        for platform, links in (_sig(p).get("profiles") or {}).items():
            for link in links:
                if link not in site_profiles[platform] and len(site_profiles[platform]) < 5:
                    site_profiles[platform].append(link)

    for key, label in PROFILE_PLATFORMS:
        in_schema = same_as.get(key) or []
        on_site = site_profiles.get(key) or []
        if not fetched:
            out[f"sameas_{key}"] = _r("unknown", "Geen pagina's opgehaald.")
        elif in_schema:
            out[f"sameas_{key}"] = _r("ok", f"{label} staat in sameAs.", in_schema)
        elif on_site:
            out[f"sameas_{key}"] = _r("error" if org_nodes else "warning",
                                      f"De site linkt naar {label}, maar het profiel staat niet in sameAs.", on_site)
        else:
            # Geen spoor van een profiel: waarschijnlijk heeft de klant er geen. 'info' houdt het
            # punt open in de checklist, maar maakt er geen actiepunt van.
            out[f"sameas_{key}"] = _r("info", f"Geen {label}-profiel gevonden in sameAs of op de site. Zet op n.v.t. als de klant dit profiel niet heeft.")
    other_links = same_as.get("other") or []
    out["sameas_other"] = (
        _r("ok", f"{len(other_links)} overige profielen in sameAs.", other_links)
        if other_links else
        _r("info", "Geen overige profielen in sameAs (bijv. KvK, Trustpilot, branchegidsen). Alleen nodig wanneer relevant.",
           site_profiles.get("other") or [])
    )

    # Gevonden NAP op de site (niet vergeleken: het team beoordeelt).
    site_nap = _site_nap(fetched, home)
    nap_evidence = [f"{k}: {', '.join(v)}" for k, v in site_nap.items() if v and k != "sources"]
    for key, label in PROFILE_PLATFORMS:
        links = (same_as.get(key) or []) + [link for link in (site_profiles.get(key) or []) if link not in (same_as.get(key) or [])]
        out[f"nap_{key}"] = _r("info", f"Controleer of naam, adres en telefoon op {label} gelijk zijn aan de site.",
                               links[:5] + nap_evidence, {"profiles": links[:5], "site_nap": site_nap})
    gmb_links = (same_as.get("gmb") or []) + (site_profiles.get("gmb") or [])
    out["gmb_claimed"] = _r("info", "Controleer in Google Bedrijfsprofiel of het profiel geclaimd en geverifieerd is.", gmb_links[:5] + nap_evidence)
    bing_links = (same_as.get("bing_places") or []) + (site_profiles.get("bing_places") or [])
    out["bing_places_claimed"] = _r("info", "Controleer in Bing Places of de vermelding geclaimd en geverifieerd is.", bing_links[:5] + nap_evidence)
    out["directories_consistent"] = _r("info", "Vergelijk de NAP-gegevens hieronder met bedrijvengidsen (o.a. Telefoonboek, Goudengids, branchevermeldingen).", nap_evidence)

    about_pages = by_type.get("over_ons") or []
    about_link = _first_link(fetched, "about")
    if about_pages:
        out["about_page"] = _r("ok", f"Over ons-pagina gevonden ({len(about_pages)}).", _urls(about_pages))
    elif about_link:
        out["about_page"] = _r("ok", "Over ons-pagina gelinkt vanaf de site.", [about_link])
    elif fetched:
        out["about_page"] = _r("error", "Geen over ons-pagina gevonden.")
    else:
        out["about_page"] = _r("unknown", "Geen pagina's opgehaald.")

    out["trust_kvk"] = _found_signal(site_nap, "kvk", "KvK-nummer", fetched, schema_hint=bool(any(_org_nap(n)["kvk_or_id"] for _, n in org_nodes)))
    out["trust_btw"] = _found_signal(site_nap, "btw", "BTW-nummer", fetched, schema_hint=bool(any(_org_nap(n)["vat"] for _, n in org_nodes)))
    # E4.1/E4.2/E5.1: de gelinkte pagina moet status 200 geven (uit de scan of `extras["trust_links"]`).
    pages_by_key = _pages_by_key(pages)
    checked_links = extras.get("trust_links") or {}
    for key, kind, label, path_needles in (
        ("trust_terms", "terms", "algemene voorwaarden", ("voorwaarden", "terms")),
        ("trust_privacy", "privacy", "privacyverklaring", ("privacy",)),
    ):
        link = _first_link(fetched, kind)
        legal = [p for p in by_type.get("juridisch", []) if any(n in p.path.lower() for n in path_needles)]
        target = _link_target(link, pages_by_key, checked_links.get(kind)) if link else None
        problem = _link_problem(target, label)
        if problem:
            out[key] = _r(problem[0], problem[1], [link], _link_details(target))
        elif link or legal:
            out[key] = _r("ok", f"Link naar {label} gevonden" + (" (pagina geeft status 200)." if target else "."),
                          [link] if link else _urls(legal), _link_details(target))
        elif fetched:
            out[key] = _r("error" if kind == "privacy" else "warning", f"Geen {label} gevonden op de site.")
        else:
            out[key] = _r("unknown", "Geen pagina's opgehaald.")
    linked_contact = _first_link(fetched, "contact")
    contact_link = linked_contact or next((p.url for p in by_type.get("contact", [])), None)
    contact_target = (_link_target(linked_contact, pages_by_key, checked_links.get("contact"))
                      if linked_contact else None)
    contact_problem = _link_problem(contact_target, "de contactpagina")
    has_phone_or_mail = bool(site_nap.get("telefoon") or site_nap.get("e-mail"))
    if contact_problem:
        out["trust_contact"] = _r(contact_problem[0], contact_problem[1], [contact_link] + nap_evidence,
                                  _link_details(contact_target))
    elif contact_link and has_phone_or_mail:
        out["trust_contact"] = _r("ok", "Contactpagina en telefoon/e-mail gevonden.", [contact_link] + nap_evidence)
    elif contact_link or has_phone_or_mail:
        out["trust_contact"] = _r("warning", "Contactgegevens maar deels gevonden" + (" (geen telefoon of e-mail in de HTML)." if contact_link else " (geen contactpagina)."),
                                  ([contact_link] if contact_link else []) + nap_evidence)
    elif fetched:
        out["trust_contact"] = _r("error", "Geen contactpagina of contactgegevens gevonden.")
    else:
        out["trust_contact"] = _r("unknown", "Geen pagina's opgehaald.")

    persons_with_image = []
    for p in fetched:
        for node in _walk_nodes(p.jsonld or []):
            if "Person" in types_of(node) and node.get("image") and (node.get("description") or node.get("jobTitle")):
                persons_with_image.append(p)
                break
    author_blocks = [p for p in fetched if (_sig(p).get("author_markers") or 0) > 0 and (_sig(p).get("author_images") or 0) > 0]
    if persons_with_image:
        out["authors_bio"] = _r("ok", f"Person-markup met foto en bio gevonden op {len(persons_with_image)} pagina's. Controleer of alle auteurs/teamleden erin staan.", _urls(persons_with_image))
    elif author_blocks:
        out["authors_bio"] = _r("warning", f"Auteur-/teamblokken met afbeelding gevonden op {len(author_blocks)} pagina's; controleer handmatig of er een bio bij staat.", _urls(author_blocks))
    else:
        out["authors_bio"] = _r("warning", "Geen auteurs of teamleden met bio en foto herkend. Controleer handmatig.")

    # ---------------- Crawl ----------------
    no_canonical = [p for p in indexable if not p.canonical]
    canon_elsewhere = [p for p in ok_html if p.indexability_reason == "Canonical naar andere URL"]
    if not indexable:
        out["canonicals"] = _r("unknown", "Geen indexeerbare pagina's.")
    elif not no_canonical and not canon_elsewhere:
        out["canonicals"] = _r("ok", f"Alle {len(indexable)} indexeerbare pagina's hebben een canonical.")
    else:
        parts = []
        if no_canonical:
            parts.append(f"{len(no_canonical)} pagina's zonder canonical")
        if canon_elsewhere:
            parts.append(f"{len(canon_elsewhere)} pagina's met canonical naar een andere URL")
        status = "error" if len(no_canonical) > 0.2 * len(indexable) else "warning"
        out["canonicals"] = _r(status, "; ".join(parts) + ".", _urls(no_canonical + canon_elsewhere),
                               {"missing": len(no_canonical), "elsewhere": len(canon_elsewhere)})

    sitemap_pages = [p for p in pages if p.in_sitemap]
    if not sitemap_pages:
        for key in ("sitemap_exclusions", "sitemap_parameter_urls", "sitemap_archive_urls", "sitemap_expired_jobs"):
            out[key] = _r("unknown", "Geen sitemap-URL's in de scan (pagina's zijn gecrawld).")
    else:
        now = _now()
        # K2.1–K2.3: elk een eigen punt (en actiepunt) met de URL's in de details.
        parameter_urls = [p for p in sitemap_pages if "?" in p.url]
        archives = [p for p in sitemap_pages if _TAG_AUTHOR_RE.search((p.path or "").lower())]
        paginated_in_sitemap = [p for p in sitemap_pages if is_pagination(p.url) and p not in archives]
        expired = [p for p in sitemap_pages if _expired_job(p, now)]
        for key, label, none_label, members, extra in (
            ("sitemap_parameter_urls", "parameter-URL('s)", "parameter-URL's", parameter_urls, {}),
            ("sitemap_archive_urls", "tag-, auteurs- of paginatie-URL('s)", "tag-, auteurs- of paginatie-URL's",
             archives + paginated_in_sitemap, {"archives": len(archives), "pagination": len(paginated_in_sitemap)}),
            ("sitemap_expired_jobs", "verlopen vacature(s)", "verlopen vacatures", expired, {}),
        ):
            if not members:
                out[key] = _r("ok", f"Geen {none_label} in de sitemap.")
                continue
            out[key] = _r("error" if len(members) > 10 else "warning",
                          f"De sitemap bevat {len(members)} {label}.", _urls(members),
                          {"pages": len(members), **{k: v for k, v in extra.items() if v},
                           "urls": [p.url for p in members[:50]]})

        # K2.4: noindex, canonical elders, redirect/fout en robots.txt (fase 1 heeft hier actiepunten voor).
        groups: dict[str, list[LaunchScanPage]] = {
            "noindex": [p for p in sitemap_pages if "noindex" in (p.indexability_reason or "")],
            "canonical elders": [p for p in sitemap_pages if p.indexability_reason == "Canonical naar andere URL"],
            "redirect/fout": [p for p in sitemap_pages if p.redirect_chain or (final_status(p) or 0) >= 400 or p.status_code is None],
            # Zelfde selectie als het fase 1-actiepunt robots_blocked_in_sitemap.
            "geblokkeerd door robots.txt": [p for p, _ in robots_blocked_in_sitemap(pages, ai_checks)],
        }
        bad = {k: v for k, v in groups.items() if v}
        if not bad:
            out["sitemap_exclusions"] = _r("ok", f"De sitemap ({len(sitemap_pages)} URL's) bevat geen noindex-, redirect- of foutpagina's.")
        else:
            summary = ", ".join(f"{len(v)}× {k}" for k, v in bad.items())
            evidence = [f"{k}: {p.url}" for k, v in bad.items() for p in v[:5]]
            out["sitemap_exclusions"] = _r("error" if sum(len(v) for v in bad.values()) > 10 else "warning",
                                           f"Sitemap bevat URL's die eruit horen: {summary}.", evidence[:MAX_EVIDENCE_URLS],
                                           {k: len(v) for k, v in bad.items()})

    chains = [p for p in pages if redirect_hops(p) > 1]
    errors_4xx = [p for p in pages if (final_status(p) or 0) >= 400]
    if not chains and not errors_4xx:
        out["redirects_404"] = _r("ok", "Geen redirectketens of 4xx/5xx-pagina's gevonden.")
    else:
        parts = []
        if errors_4xx:
            parts.append(f"{len(errors_4xx)} pagina's met 4xx/5xx")
        if chains:
            parts.append(f"{len(chains)} redirectketens")
        out["redirects_404"] = _r("error" if errors_4xx else "warning", "; ".join(parts) + ".", _urls(errors_4xx + chains))

    broken = [p for p in pages if p.broken_links]
    total_broken = sum(len(p.broken_links or []) for p in broken)
    out["internal_404_links"] = (
        _r("error", f"{total_broken} kapotte interne links op {len(broken)} pagina's.", _urls(broken))
        if broken else _r("ok", "Geen interne links naar 404's gevonden.")
    )

    measured = [p for p in pages if p.cwv_status]
    # Paginagewicht uit PageSpeed (zelfde grenzen als het fase 1-actiepunt cwv_page_weight).
    weights = {p.id: ((p.cwv or {}).get("lab") or {}).get("total_byte_weight") for p in pages}
    heavy = [p for p in pages if isinstance(weights[p.id], (int, float)) and weights[p.id] > PAGE_WEIGHT_WARN_BYTES]
    too_heavy = [p for p in heavy if weights[p.id] > PAGE_WEIGHT_POOR_BYTES]
    if not measured:
        out["core_web_vitals"] = _r("unknown", "Core Web Vitals zijn in fase 1 niet gemeten (PageSpeed-key ontbreekt of geen pagina's).")
    else:
        counts = Counter(p.cwv_status for p in measured)
        msg = f"{len(measured)} pagina's gemeten: {counts.get('good', 0)} goed, {counts.get('needs_improvement', 0)} verbeteren, {counts.get('poor', 0)} slecht."
        status = "error" if counts.get("poor") else "warning" if counts.get("needs_improvement") else "ok"
        details: dict[str, Any] = dict(counts)
        if heavy:
            msg += f" {len(heavy)} pagina('s) te zwaar (meer dan {PAGE_WEIGHT_WARN_BYTES // 1024} KiB)."
            status = "error" if too_heavy or status == "error" else "warning"
            details["te_zwaar"] = len(heavy)
        flagged = [p for p in measured if p.cwv_status != "good"]
        flagged += [p for p in heavy if p not in flagged]
        out["core_web_vitals"] = _r(status, msg, _urls(flagged), details)

    has_graph = any(p.click_depth is not None for p in pages)
    targets = [p for p in indexable if p.page_type in {"dienst", "product", "categorie"}]
    scope = "dienst-/productpagina's"
    if not targets:
        targets = [p for p in indexable if p.page_type not in {"archief", "juridisch"}]
        scope = "indexeerbare pagina's"
    if not has_graph:
        out["click_depth"] = _r("unknown", "Linkgraaf niet beschikbaar (homepage niet opgehaald).")
    elif not targets:
        out["click_depth"] = _r("nvt", "Geen pagina's om te controleren.")
    else:
        deep = [p for p in targets if p.click_depth is not None and p.click_depth > 3]
        unreachable = [p for p in targets if p.click_depth is None]
        if not deep and not unreachable:
            out["click_depth"] = _r("ok", f"Alle {len(targets)} {scope} zijn binnen 3 klikken bereikbaar.")
        else:
            parts = []
            if deep:
                parts.append(f"{len(deep)} dieper dan 3 klikken")
            if unreachable:
                parts.append(f"{len(unreachable)} niet via interne links bereikbaar vanaf de homepage")
            out["click_depth"] = _r("error" if unreachable else "warning", f"Van de {len(targets)} {scope}: " + "; ".join(parts) + ".",
                                    [f"{p.url} (diepte {p.click_depth if p.click_depth is not None else '∞'})" for p in (deep + unreachable)][:MAX_EVIDENCE_URLS])

    out["pagination"] = _pagination_result(pages, ok_html, fetched)

    # K10–K12 tellen linkende pagina's uit de opgeslagen outlinks. Nofollow per link staat er
    # pas sinds ronde 4 in (`signals["nofollow_outlinks"]`); zonder die gegevens telt K10 alle
    # links (zoals voorheen) en is K11 niet te beoordelen.
    nofollow_known = any(_nofollow_list(p) is not None for p in fetched)
    link_keys = ("orphan_pages", "single_inlink", "nofollow_inlinks", "nonindexable_inlinks")
    if not has_graph:
        for key in link_keys:
            out[key] = _r("unknown", "Linkgraaf niet beschikbaar.")
    elif discovery_source != "sitemap":
        out["orphan_pages"] = _r("nvt", "Pagina's zijn gevonden door te crawlen, dus elke pagina heeft per definitie een interne link.")
        for key in link_keys[1:]:
            out[key] = _r("nvt", "Pagina's zijn gevonden door te crawlen; het aantal interne links per pagina is dan niet volledig.")
    else:
        orphans = [p for p in indexable if p.in_sitemap and (p.inlinks or 0) == 0
                   and not is_home_page(p) and p.page_type != "archief"]
        out["orphan_pages"] = _orphans_result(orphans)
        graph = _page_graph(pages, home)
        candidates = [p for p in indexable if not is_home_page(p)]
        if nofollow_known:
            single = [p for p in candidates if graph.dofollow_inlinks.get(p.id) == 1]
            label = "dofollow interne link"
        else:
            single = [p for p in candidates if p.inlinks == 1]
            label = "interne link (nofollow niet vastgelegd in deze scan: alle links geteld)"
        out["single_inlink"] = (
            _r("warning", f"{len(single)} pagina's krijgen maar één {label}.", _urls(single),
               {"pages": len(single), "nofollow_known": nofollow_known})
            if single else _r("ok", f"Geen pagina's met maar één {label}.")
        )
        if nofollow_known:
            nofollow_only = [p for p in candidates if graph.inlinks.get(p.id, 0) > 0 and graph.dofollow_inlinks.get(p.id, 0) == 0]
            out["nofollow_inlinks"] = (
                _r("warning", f"{len(nofollow_only)} pagina's krijgen alleen interne links met rel=\"nofollow\".",
                   [f"{p.url} ({graph.inlinks[p.id]} nofollow-link(s))" for p in nofollow_only][:MAX_EVIDENCE_URLS],
                   {"pages": len(nofollow_only), "urls": [p.url for p in nofollow_only[:50]]})
                if nofollow_only else _r("ok", "Geen pagina's met alleen nofollow interne links.")
            )
        else:
            out["nofollow_inlinks"] = _r("unknown", "Nofollow per link is bij deze scan niet vastgelegd. Draai fase 2 opnieuw.")
        from_nonindexable = [p for p in candidates
                             if graph.inlinks.get(p.id, 0) > 0 and graph.indexable_inlinks.get(p.id, 0) == 0]
        out["nonindexable_inlinks"] = (
            _r("warning", f"{len(from_nonindexable)} pagina's krijgen alleen links vanaf niet-indexeerbare pagina's "
                          "(noindex, canonical elders of foutpagina).",
               [f"{p.url} ({graph.inlinks[p.id]} linkende pagina('s))" for p in from_nonindexable][:MAX_EVIDENCE_URLS],
               {"pages": len(from_nonindexable), "urls": [p.url for p in from_nonindexable[:50]]})
            if from_nonindexable else _r("ok", "Geen pagina's die alleen links van niet-indexeerbare pagina's krijgen.")
        )

    out["uncrawlable_links"] = _uncrawlable_result(fetched)

    thin = [p for p in indexable if thin_content_check(p)[0] and p.page_type not in EXCLUDED_THIN_TYPES
            and not is_home_page(p)]
    hashes: dict[str, list[LaunchScanPage]] = defaultdict(list)
    for p in indexable:
        h = _sig(p).get("text_hash")
        if h:
            hashes[h].append(p)
    dup_groups = [g for g in hashes.values() if len(g) > 1]
    titles: dict[str, list[LaunchScanPage]] = defaultdict(list)
    for p in indexable:
        if p.title:
            titles[p.title.strip().lower()].append(p)
    dup_titles = [g for g in titles.values() if len(g) > 1]
    if not thin and not dup_groups and not dup_titles:
        out["thin_duplicate"] = _r("ok", "Geen dunne of dubbele pagina's gevonden.")
    else:
        parts = []
        if thin:
            parts.append(
                f"{len(thin)} dunne pagina's (< {THIN_MAIN_WORDS} woorden in de hoofdinhoud, of "
                f"< {THIN_CONTENT_WORDS} in de hele HTML als menu en inhoud niet te onderscheiden zijn)"
            )
        if dup_groups:
            parts.append(f"{sum(len(g) for g in dup_groups)} pagina's met identieke content in {len(dup_groups)} groepen")
        if dup_titles:
            parts.append(f"{len(dup_titles)} dubbele titles")
        evidence = [f"dun: {p.url} ({_thin_words(p)})" for p in thin[:6]]
        evidence += [f"dubbel: {' = '.join(p.url for p in g[:3])}" for g in dup_groups[:5]]
        evidence += [f"zelfde title: {' = '.join(p.url for p in g[:3])}" for g in dup_titles[:4]]
        out["thin_duplicate"] = _r("warning", "; ".join(parts) + ".", evidence)

    # ---------------- AI-bots ----------------
    def from_ai(key: str, check_key: str, fallback: str) -> None:
        check = ai_by_key.get(check_key)
        if not check:
            out[key] = _r("unknown", fallback)
            return
        out[key] = _r(check.get("status") or "unknown", check.get("message") or "", details=check.get("details"))

    from_ai("robots_txt", "robots_txt", "robots.txt niet gecontroleerd in fase 1.")
    from_ai("ai_access_robots", "ai_bots_blocked", "AI-bottoegang niet gecontroleerd in fase 1.")
    if "ai_access_robots" in out:
        bots = (ai_checks or {}).get("bots") or []
        if (out["ai_access_robots"]["details"] or {}).get("fetched") is False:
            # robots.txt niet opgehaald: 'toegestaan' per bot zou een niet-gecontroleerde aanname zijn.
            out["ai_access_robots"]["evidence"] = [f"{b['bot']}: niet gecontroleerd" for b in bots]
        else:
            out["ai_access_robots"]["evidence"] = [f"{b['bot']}: {'toegestaan' if b.get('allowed') else 'GEBLOKKEERD'}" for b in bots]
    from_ai("llms_txt", "llms_txt", "llms.txt niet gecontroleerd in fase 1.")
    if out["llms_txt"]["status"] == "warning":
        out["llms_txt"]["message"] += " (Lage prioriteit.)"

    ba = extras.get("bot_access") or {}
    if not ba:
        out["ai_access_cdn"] = _r("unknown", "Bot-toegangstest niet uitgevoerd.")
    elif not ba.get("baseline_ok"):
        out["ai_access_cdn"] = _r("unknown", "Ook een gewone browser kreeg geen 200; de scanner zelf wordt geblokkeerd.", details=ba)
    else:
        blocked = [b for b in ba.get("bots", []) if b.get("blocked")]
        blocked_search = [b for b in blocked if b.get("search_bot")]
        cdn = f" ({ba['cdn']})" if ba.get("cdn") else ""
        evidence = [f"{b['bot']}: {'GEBLOKKEERD' if b.get('blocked') else 'ok'} {list((b.get('statuses') or {}).values())}" for b in ba.get("bots", [])]
        if blocked_search:
            out["ai_access_cdn"] = _r("error", f"CDN/hosting{cdn} blokkeert AI-zoekbots: {', '.join(b['bot'] for b in blocked_search)}.", evidence, ba)
        elif blocked:
            out["ai_access_cdn"] = _r("warning", f"CDN/hosting{cdn} blokkeert trainingsbots: {', '.join(b['bot'] for b in blocked)}. Zoekbots komen erdoor.", evidence, ba)
        else:
            out["ai_access_cdn"] = _r("ok", f"Geen user-agent-blokkade gevonden{cdn}. Let op: IP-blokkades zijn zo niet te zien.", evidence, ba)

    # B3: de homepage komt uit de fase 1-check (actiepunt ai_ssr_content); de subpagina's (B3.1)
    # hebben een eigen punt.
    ssr = ai_by_key.get("ssr_content")
    if ssr and ssr.get("status") != "ok":
        out["ssr_content"] = _r("warning", ssr.get("message") or "Homepage heeft weinig tekst in de server-HTML.",
                                details=ssr.get("details"))
    elif ssr:
        out["ssr_content"] = _r("ok", ssr.get("message") or "Content van de homepage staat in de server-HTML.")
    elif fetched:
        out["ssr_content"] = _r("ok", "Content staat in de server-HTML.")
    else:
        out["ssr_content"] = _r("unknown", "Niet gecontroleerd.")

    low_text = [p for p in indexable if (p.word_count or 0) < 150 and p.page_type in {"dienst", "product", "blog", "over_ons"}]
    hidden_heavy = [p for p in fetched if (_sig(p).get("hidden_blocks") or 0) >= 8 and not is_home_page(p)]
    # Accordions/tabs zijn alleen een probleem als de tekst er niet in de HTML staat.
    hidden_thin = [p for p in hidden_heavy if (p.word_count or 0) < THIN_CONTENT_WORDS and p not in low_text]
    problems = []
    if low_text:
        problems.append(f"{len(low_text)} dienst-, product-, blog- of over-ons-pagina's hebben < 150 woorden in de ruwe HTML.")
    if hidden_thin:
        problems.append(f"{len(hidden_thin)} pagina's hebben veel klik-om-te-openen-blokken én weinig tekst in de HTML; content wordt mogelijk pas na een klik geladen.")
    if problems:
        out["ssr_subpages"] = _r("warning", " ".join(problems),
                                 [f"{p.url} ({p.word_count or 0} woorden)" for p in low_text + hidden_thin][:MAX_EVIDENCE_URLS],
                                 {"pages": len(low_text) + len(hidden_thin), "few_words": len(low_text),
                                  "behind_click": len(hidden_thin)})
    elif indexable or fetched:
        msg = "Dienst-, product-, blog- en over-ons-pagina's hebben genoeg tekst in de server-HTML."
        if hidden_heavy:
            msg += f" {len(hidden_heavy)} pagina's gebruiken accordions/tabs; de tekst staat wel in de HTML."
        out["ssr_subpages"] = _r("ok", msg, _urls(hidden_heavy))
    else:
        out["ssr_subpages"] = _r("unknown", "Niet gecontroleerd.")

    out["bing_webmaster"] = _r("info", "Controleer in Bing Webmaster Tools of de site geverifieerd is en de sitemap is ingediend (of importeer vanuit Google Search Console).")
    plugins = sorted({pl for p in fetched for pl in (_sig(p).get("plugins") or [])})
    hints = [pl for pl in plugins if pl in {"rank_math", "yoast", "indexnow"}]
    if "indexnow" in plugins:
        out["indexnow"] = _r("info", "IndexNow-sporen gevonden in de HTML; controleer of het actief is.", plugins)
    elif hints:
        out["indexnow"] = _r("info", f"Plugin met IndexNow-ondersteuning gevonden ({', '.join(hints)}); controleer of IndexNow aan staat (Rank Math: standaard, Yoast: Premium/Cloudflare).", plugins)
    else:
        out["indexnow"] = _r("info", "IndexNow is van buitenaf niet te detecteren; controleer handmatig (plugin, CDN of Bing Webmaster Tools).", plugins)

    # Ontbrekende keys afvangen
    for key in ITEMS:
        out.setdefault(key, _r("unknown", "Niet gecontroleerd."))
    return out


def _walk_nodes(value: Any, depth: int = 0) -> Iterable[dict[str, Any]]:
    if depth > 6:
        return
    if isinstance(value, list):
        for v in value:
            yield from _walk_nodes(v, depth + 1)
    elif isinstance(value, dict):
        yield value
        for v in value.values():
            if isinstance(v, (dict, list)):
                yield from _walk_nodes(v, depth + 1)


def _expired_job(p: LaunchScanPage, now: datetime) -> bool:
    for node in _walk_nodes(p.jsonld or []):
        if "JobPosting" in types_of(node) and isinstance(node.get("validThrough"), str):
            try:
                valid = datetime.fromisoformat(node["validThrough"].replace("Z", "+00:00"))
            except ValueError:
                continue
            if valid.tzinfo is None:
                valid = valid.replace(tzinfo=timezone.utc)
            if valid < now:
                return True
    return False


def _first_link(pages: list[LaunchScanPage], kind: str) -> str | None:
    for p in pages:
        link = (_sig(p).get("links") or {}).get(kind)
        if link:
            return link
    return None


def _site_nap(pages: list[LaunchScanPage], home: LaunchScanPage | None) -> dict[str, list[str]]:
    """Verzamel wat de site zelf aan NAP-/bedrijfsgegevens toont (home + contact eerst)."""
    priority = sorted(
        pages,
        key=lambda p: (p is not home, p.page_type not in {"contact", "over_ons"}, len(p.path)),
    )
    found: dict[str, list[str]] = {"telefoon": [], "e-mail": [], "adres": [], "kvk": [], "btw": [], "sources": []}
    mapping = {"phones": "telefoon", "emails": "e-mail", "addresses": "adres", "kvk": "kvk", "btw": "btw"}
    for p in priority[:60]:
        sig = _sig(p)
        hit = False
        for src, dest in mapping.items():
            for value in sig.get(src) or []:
                if value not in found[dest] and len(found[dest]) < 4:
                    found[dest].append(value)
                    hit = True
        if hit and len(found["sources"]) < 5:
            found["sources"].append(p.url)
    return found


def _found_signal(site_nap: dict[str, list[str]], key: str, label: str, fetched: list[LaunchScanPage], *, schema_hint: bool) -> dict[str, Any]:
    values = site_nap.get(key) or []
    if values:
        return _r("ok", f"{label} zichtbaar op de site: {', '.join(values)}.", values + (site_nap.get("sources") or [])[:3])
    if not fetched:
        return _r("unknown", "Geen pagina's opgehaald.")
    if schema_hint:
        return _r("warning", f"{label} staat wel in de schema-markup, maar is niet zichtbaar in de tekst van de site.")
    return _r("error" if key == "kvk" else "warning", f"Geen {label} gevonden in de tekst van de site.")


def page_type_counts(pages: list[LaunchScanPage]) -> dict[str, int]:
    counts = Counter((p.page_type or "overig") for p in pages if _is_indexable_html(p))
    return {k: counts.get(k, 0) for k in PAGE_TYPES if counts.get(k)}
