"""Site-inventaris (Screaming Frog-vervanger) met async httpx over HTTP/2."""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, NamedTuple
from urllib.parse import unquote, urldefrag, urljoin, urlparse

import httpx

from app.core.config import settings
from app.core.url_guard import is_safe_external_url
from app.features.launch_checklist.services.discovery import (
    USER_AGENT,
    AsyncFallbackTransport,
    clean_url,
    is_internal,
    root_domain_of,
    url_key,
)
from app.features.launch_checklist.services.golive_extract import (
    SHOPIFY_DOMAIN,
    GoLiveSite,
    _is_shopify_allowed,
    _split_netloc,
    classify_host,
)
from app.features.launch_checklist.services.html_extract import ExtractedPage, extract_page
from app.features.launch_checklist.services.schema_validate import describe_problem, validate_blocks
from app.features.launch_checklist.services.text_metrics import text_facts

MAX_REDIRECTS = 10
MAX_BODY_BYTES = 5_000_000
BATCH_SIZE = 20
MAX_BROKEN_LINK_CHECKS = 400
BROKEN_LINK_CONCURRENCY = 4
RATE_LIMIT_BACKOFF_SECONDS = 5
# Ronde voor tegengehouden pagina's (403/429/503 of een verbroken verbinding) aan het eind
# van de inventaris: eerst even wachten, dan één pagina tegelijk met een pauze ertussen.
BLOCKED_RETRY_WAIT_SECONDS = 30
BLOCKED_RETRY_PAUSE_SECONDS = 1
# Stoppen na zoveel pogingen achter elkaar die nog tegengehouden zijn (dan ligt het niet
# aan het tempo), en in elk geval na zoveel seconden.
BLOCKED_RETRY_MAX_STREAK = 5
BLOCKED_RETRY_MAX_SECONDS = 600
# 401 doet niet mee: daar helpt opnieuw proberen niet.
BLOCKED_RETRY_STATUSES = frozenset({403, 429, 503})
# Begin van de fout bij een verbroken of geweigerde verbinding zonder HTTP-antwoord, zoals
# `fetch_page` en `golive_probes._connect_error` hem zetten.
REFUSED_ERROR_PREFIX = "Verbindingsfout"
# Statussen die op blokkade/rate-limiting wijzen, niet op een kapotte link.
_INCONCLUSIVE_STATUSES = {401, 403, 429, 503}
# Afbeeldingsronde (`_check_images`): afbeeldingen boven IMAGE_MAX_BYTES komen in
# `facts["large_images"]`. Grenzen per scan: unieke URL's, seconden en mislukte verzoeken op rij.
IMAGE_MAX_BYTES = 100 * 1024
MAX_IMAGE_CHECKS = 800
MAX_LARGE_IMAGES_PER_PAGE = 20
IMAGE_CHECK_MAX_SECONDS = 300
IMAGE_CHECK_MAX_FAILURES = 10
IMAGE_CHECK_CONCURRENCY = BROKEN_LINK_CONCURRENCY
_IMAGE_ACCEPT = "image/avif,image/webp,image/*,*/*;q=0.8"
# CDN's waar de eigen afbeeldingen van een site staan (Shopify, Lightspeed, Jetpack/WordPress.com).
# Afbeeldingen op andere hosts (badges, widgets van derden) slaan we over.
_IMAGE_CDN_HOSTS = frozenset({"cdn.shopify.com", "cdn.webshopapp.com"})
_IMAGE_CDN_SUFFIXES = (".wp.com",)
# Resource-ronde (ronde 3, in `_check_images`): scripts en stylesheets van de pagina's, met
# hetzelfde hostbeleid (eigen site + CDN-lijst hierboven), dezelfde tijdslimiet, dezelfde stop na
# mislukte verzoeken op rij en dezelfde gelijktijdigheid als de afbeeldingen. Eigen maximum:
# MAX_RESOURCE_CHECKS unieke URL's per scan (één HEAD per URL; alleen een stylesheet zonder
# Content-Length krijgt daarna nog een GET met `Range: bytes=0-0` waarvan alleen de headers
# gelezen worden). Afbeeldingen worden niet opnieuw opgevraagd: hun status komt uit de meting
# van de grootte. Een site laadt doorgaans op elke pagina dezelfde thema-bestanden, dus het
# aantal unieke URL's blijft klein (tientallen); het maximum is een vangnet.
MAX_RESOURCE_CHECKS = 200
# Stylesheets boven CSS_MAX_BYTES komen in `resources.large_css`. Gemeten zonder compressie
# (`Accept-Encoding: identity`, anders geven servers bij HEAD vaak geen Content-Length): een
# stylesheet houdt het tonen van de pagina tegen tot hij helemaal geladen en verwerkt is, en die
# verwerking groeit met de ongecomprimeerde grootte. 150 kB is gecomprimeerd ruwweg 20–30 kB;
# een thema dat een compleet framework zonder opschoning laadt (bootstrap.min.css ≈ 160 kB)
# gaat er net overheen. Geeft de server toch een gecomprimeerde lengte, dan meten we te laag
# (nooit te hoog).
CSS_MAX_BYTES = 150 * 1024
MAX_BROKEN_RESOURCES_PER_PAGE = 20
MAX_LARGE_CSS_PER_PAGE = 10
_STYLE_ACCEPT = "text/css,*/*;q=0.1"
# Linkronde (ronde 3, in `_check_broken_links`): interne links die doorverwijzen en het doel van
# een canonical naar een andere URL. Eigen maxima naast MAX_BROKEN_LINK_CHECKS: varianten van
# gecrawlde pagina's (zelfde url_key, andere schrijfwijze: http/https of een slash aan het eind)
# en canonical-doelen die niet gecrawld zijn. Eén verzoek per unieke URL.
MAX_LINK_VARIANT_CHECKS = 100
MAX_CANONICAL_CHECKS = 100
MAX_LINK_REDIRECTS = 20
# Links binnen de pagina naar een anker dat niet bestaat; mixed content.
MAX_BROKEN_ANCHORS = 10
MAX_MIXED_CONTENT = 10
MAX_FACT_URL_CHARS = 300
MAX_SCHEMA_PROBLEMS = 10
_SKIP_LINK_PREFIXES = ("#", "mailto:", "tel:", "javascript:", "data:", "sms:", "whatsapp:")
_NON_PAGE_EXTENSIONS = (
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".avif", ".ico",
    ".pdf", ".zip", ".mp4", ".mp3", ".webm", ".css", ".js", ".xml", ".json",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".woff", ".woff2",
)
# Begrenzing van de voorbeeldlijsten in `facts`.
MAX_FACT_LINKS = 10
MAX_INSECURE_FORMS = 5
MAX_DEV_REFS = 10
# Beveiligings- en indexatieheaders van de eindrespons in `facts["headers"]`.
FACT_HEADERS = (
    "strict-transport-security", "x-content-type-options", "x-frame-options",
    "content-security-policy", "referrer-policy", "x-robots-tag",
)
MAX_HEADER_CHARS = 300
_LINK_HEADER_RE = re.compile(r"<([^>]*)>([^<]*)")
_LINK_REL_RE = re.compile(r"""\brel\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s;,]+))""", re.IGNORECASE)


@dataclass
class PageRecord:
    url: str
    path: str
    in_sitemap: bool
    status_code: int | None = None
    final_url: str | None = None
    redirect_chain: list[dict[str, Any]] = field(default_factory=list)
    response_time_ms: int | None = None
    content_type: str | None = None
    size_bytes: int | None = None
    http_version: str | None = None
    indexable: bool | None = None
    indexability_reason: str | None = None
    meta_robots: str | None = None
    title: str | None = None
    title_length: int | None = None
    meta_description: str | None = None
    meta_description_length: int | None = None
    h1: list[str] = field(default_factory=list)
    h1_count: int | None = None
    h2: list[str] = field(default_factory=list)
    canonical: str | None = None
    word_count: int | None = None
    main_word_count: int | None = None
    lang: str | None = None
    hreflang: list[dict[str, str]] = field(default_factory=list)
    internal_links: int | None = None
    external_links: int | None = None
    broken_links: list[dict[str, Any]] = field(default_factory=list)
    images_total: int | None = None
    images_missing_alt: int | None = None
    schema_types: list[str] = field(default_factory=list)
    open_graph: dict[str, str] = field(default_factory=dict)
    error: str | None = None
    # Ahrefs-verrijking (services/ahrefs_enrich.py).
    org_traffic: int | None = None
    refdomains: int | None = None
    ahrefs: dict[str, Any] | None = None
    final_status: int | None = None
    # Extra gegevens per pagina (kolom `facts`): de sleutels van `_page_facts` (o.a.
    # "heading_levels", "placeholder_text") voor geparste HTML, "large_images" na de
    # afbeeldingsronde, "headers"/"header_canonical"/"lastmod" voor elke HTML-eindrespons
    # (ook na een redirect). Leeg voor pagina's zonder HTML. "heading_levels" staat er
    # alleen als de HTML geparsed is. Ronde 3, alleen op geparste HTML: "broken_anchors",
    # "mixed_content", "schema" (`_page_facts`), "resources" (afbeeldingsronde),
    # "link_redirects"/"canonical_target" (linkronde) en "serp_title" (worker, `serp_titles`).
    facts: dict[str, Any] = field(default_factory=dict)
    # Niet opgeslagen: absolute afbeeldings-URL's van de pagina, voor de afbeeldingsronde.
    image_urls: list[str] = field(default_factory=list)
    # Niet opgeslagen: absolute URL's van script[src] en stylesheets, voor de resource-ronde.
    script_urls: list[str] = field(default_factory=list)
    style_urls: list[str] = field(default_factory=list)
    # Niet opgeslagen: interne linkdoelen voor crawl + broken-link-check.
    internal_targets: list[str] = field(default_factory=list)
    # Niet opgeslagen: extra signalen van een `page_hook` (bijv. de livegangscan).
    # `_record_to_row` neemt alleen kolommen van LaunchScanPage over.
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def is_html(self) -> bool:
        return "html" in (self.content_type or "").lower()


def is_refused(rec: PageRecord) -> bool:
    """Geen HTTP-antwoord: de site verbrak of weigerde de verbinding. Een time-out telt niet."""
    return rec.final_status is None and (rec.error or "").startswith(REFUSED_ERROR_PREFIX)


def is_blocked_for_retry(rec: PageRecord) -> bool:
    """Tegengehouden zoals de ronde aan het eind van `run_inventory` het telt: 403/429/503 of verbroken."""
    return rec.final_status in BLOCKED_RETRY_STATUSES or is_refused(rec)


def _path_of(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path or "/"
    return f"{path}?{parsed.query}" if parsed.query else path


def _looks_like_page(url: str) -> bool:
    return not urlparse(url).path.lower().endswith(_NON_PAGE_EXTENSIONS)


def _determine_indexability(rec: PageRecord, x_robots: str) -> None:
    if rec.status_code is None:
        rec.indexable, rec.indexability_reason = False, "Niet bereikbaar"
        return
    if 300 <= rec.status_code < 400:
        rec.indexable, rec.indexability_reason = False, f"Redirect ({rec.status_code})"
        return
    if rec.status_code != 200:
        rec.indexable, rec.indexability_reason = False, f"Statuscode {rec.status_code}"
        return
    if "noindex" in x_robots.lower():
        rec.indexable, rec.indexability_reason = False, "noindex (X-Robots-Tag)"
        return
    if not rec.is_html:
        rec.indexable, rec.indexability_reason = None, "Geen HTML"
        return
    if rec.meta_robots and "noindex" in rec.meta_robots.lower():
        rec.indexable, rec.indexability_reason = False, "noindex (meta robots)"
        return
    if rec.canonical:
        canonical_abs = clean_url(rec.canonical, rec.final_url or rec.url)
        if canonical_abs and url_key(canonical_abs) != url_key(rec.final_url or rec.url):
            rec.indexable, rec.indexability_reason = False, "Canonical naar andere URL"
            return
    rec.indexable, rec.indexability_reason = True, None


def fill_from_html(rec: PageRecord, html: str, root_domain: str) -> None:
    """Zet de SEO-velden en de interne linkdoelen van geparste HTML op het record.

    De basis-URL voor links is `rec.final_url`.
    """
    page = extract_page(html)
    rec.title = page.title
    rec.title_length = len(page.title) if page.title is not None else None
    rec.meta_description = page.meta_description
    rec.meta_description_length = (
        len(page.meta_description) if page.meta_description is not None else None
    )
    rec.meta_robots = page.meta_robots
    rec.canonical = page.canonical
    rec.lang = page.lang
    rec.hreflang = page.hreflang
    rec.h1 = page.h1
    rec.h1_count = len(page.h1)
    rec.h2 = page.h2[:30]
    rec.word_count = page.word_count
    rec.main_word_count = page.main_word_count
    rec.images_total = page.images_total
    rec.images_missing_alt = page.images_missing_alt
    rec.schema_types = page.schema_types
    rec.open_graph = page.open_graph
    rec.facts["heading_levels"] = page.heading_levels
    rec.facts["placeholder_text"] = page.placeholder_text
    rec.facts.update(_page_facts(page, rec.final_url or rec.url, root_domain))
    # Uit de respons (`fetch_page`); zonder respons (los aangeroepen) leeg.
    rec.facts.setdefault("headers", {})
    rec.facts.setdefault("header_canonical", None)
    rec.facts.setdefault("lastmod", None)
    # Ronde 3: gevuld door de resource-ronde (`_check_images`) en de worker (`serp_titles`);
    # None = niet gecontroleerd / niet bekend. `link_redirects` en `canonical_target` komen
    # uit de linkronde (`_check_broken_links`).
    rec.facts.setdefault("resources", None)
    rec.facts.setdefault("serp_title", None)
    # clean_url = urljoin zonder fragment; de query blijft staan (vaak de afmeting op een CDN).
    rec.image_urls = _absolute_urls(page.image_urls, rec.final_url or rec.url)
    rec.script_urls = _absolute_urls(page.script_urls, rec.final_url or rec.url)
    rec.style_urls = _absolute_urls(page.stylesheet_urls, rec.final_url or rec.url)

    internal: list[str] = []
    external = 0
    seen: set[str] = set()
    for href in page.links:
        if href.lower().startswith(_SKIP_LINK_PREFIXES):
            continue
        absolute = clean_url(href, rec.final_url)
        if not absolute:
            continue
        if is_internal(absolute, root_domain):
            key = url_key(absolute)
            if key not in seen:
                seen.add(key)
                internal.append(absolute)
        else:
            external += 1
    rec.internal_links = len(internal)
    rec.external_links = external
    rec.internal_targets = internal


def _absolute_urls(values: list[str], base_url: str) -> list[str]:
    out: list[str] = []
    for raw in values:
        absolute = clean_url(raw, base_url)
        if absolute and absolute not in out:
            out.append(absolute)
    return out


def _page_facts(page: ExtractedPage, base_url: str, root_domain: str) -> dict[str, Any]:
    """Sleutels voor `facts` uit geparste HTML (zonder extra verzoek); zie `fill_from_html`."""
    facts: dict[str, Any] = {
        "title_count": page.title_count,
        "title_in_body": page.title_in_body,
        "meta_description_count": page.meta_description_count,
        "meta_description_in_body": page.meta_description_in_body,
        "canonical_count": page.canonical_count,
        "canonicals": page.canonicals,
        "meta_refresh": page.meta_refresh,
        "viewport": page.viewport,
        "twitter": page.twitter,
        "h1_alt_only": page.h1_alt_only,
        "h1_img_alt": page.h1_img_alt,
        "images_empty_alt": page.images_empty_alt,
        "images_long_alt_count": page.images_long_alt_count,
        "images_long_alt": page.images_long_alt,
        "images_no_dimensions": page.images_no_dimensions,
    }

    nofollow: list[str] = []
    nofollow_count = 0
    blank: list[str] = []
    blank_count = 0
    for href, rel, target in page.link_attrs:
        if href.lower().startswith(_SKIP_LINK_PREFIXES):
            continue
        absolute = clean_url(href, base_url)
        if not absolute:
            continue
        tokens = set(rel.split())
        internal = is_internal(absolute, root_domain)
        if internal and "nofollow" in tokens:
            nofollow_count += 1
            if absolute not in nofollow and len(nofollow) < MAX_FACT_LINKS:
                nofollow.append(absolute)
        if not internal and target == "_blank" and not tokens & {"noopener", "noreferrer"}:
            blank_count += 1
            if absolute not in blank and len(blank) < MAX_FACT_LINKS:
                blank.append(absolute)
    facts.update({
        "nofollow_internal_count": nofollow_count,
        "nofollow_internal": nofollow,
        "blank_no_noopener_count": blank_count,
        "blank_no_noopener": blank,
    })

    insecure: list[str] = []
    for action in page.form_actions:
        absolute = clean_url(action, base_url)
        if absolute and absolute.lower().startswith("http://") and absolute not in insecure:
            insecure.append(absolute)
    facts["insecure_forms"] = insecure[:MAX_INSECURE_FORMS]
    facts["dev_refs"] = _dev_refs(page, base_url)
    facts["broken_anchors"] = _broken_anchors(page, base_url)
    facts["mixed_content"] = _mixed_content(page, base_url)
    facts["schema"] = _schema_facts(page)

    facts.update(text_facts(page.main_text))
    meta = page.meta_facts
    facts["dates"] = {
        "published": meta.get("article:published_time") or page.jsonld_dates.get("published")
        or (page.time_datetimes[0] if page.time_datetimes else None),
        "modified": meta.get("article:modified_time") or page.jsonld_dates.get("modified"),
    }
    return facts


def _dev_refs(page: ExtractedPage, base_url: str) -> list[str]:
    """URL's in a[href], img, script[src] en link[href] naar een ontwikkel- of testomgeving.

    Zelfde herkenning als de livegangcontrole gl_staging_refs (`golive_extract.classify_host`),
    maar alleen de zekere gevallen (niveau 'error'); "mogelijk testsubdomein" (new, demo, beta)
    telt hier niet. De host van de pagina zelf telt niet mee.
    """
    site = GoLiveSite.from_base_url(base_url, settings.launch_golive_test_domain_list)
    verdicts: dict[str, bool] = {}
    refs: list[str] = []
    candidates = [("link", href) for href in page.links] + [("asset", url) for url in page.asset_urls]
    for ref_type, raw in candidates:
        if raw.lower().startswith(_SKIP_LINK_PREFIXES):
            continue
        absolute = clean_url(raw, base_url)
        if not absolute or absolute in refs:
            continue
        netloc = urlparse(absolute).netloc
        if netloc not in verdicts:
            host, _ = _split_netloc(netloc)
            own = host in site.hosts or host == site.host
            verdict = None if own else classify_host(netloc, site)
            verdicts[netloc] = verdict is not None and verdict[0] == "error"
        if not verdicts[netloc]:
            continue
        if netloc.lower().split(":")[0].endswith(f".{SHOPIFY_DOMAIN}") and _is_shopify_allowed(absolute, ref_type):
            continue
        refs.append(absolute)
        if len(refs) >= MAX_DEV_REFS:
            break
    return refs


def _broken_anchors(page: ExtractedPage, base_url: str) -> list[str]:
    """Links naar een anker op de pagina zelf ("#x", of de eigen URL + "#x") zonder doel.

    Een doel is een element met id="x" of een <a name="x">; het fragment telt zoals geschreven
    en percent-gedecodeerd. "#", "#top" (de browser springt dan naar boven) en een leeg
    fragment tellen niet, net als routes van JavaScript-routers ("#!/…", "#/…"). Ankers die pas
    door JavaScript ontstaan kent de parser niet. Het href staat er zoals geschreven.
    """
    own = url_key(base_url)
    found: list[str] = []
    for href in page.links:
        if "#" not in href or href.lower().startswith(_SKIP_LINK_PREFIXES[1:]):
            continue
        target, fragment = urldefrag(urljoin(base_url, href))
        name = unquote(fragment).strip()
        if not name or name.lower() == "top" or name.startswith(("!", "/")):
            continue
        if url_key(target) != own or fragment in page.anchor_ids or name in page.anchor_ids:
            continue
        label = href[:MAX_FACT_URL_CHARS]
        if label not in found:
            found.append(label)
            if len(found) >= MAX_BROKEN_ANCHORS:
                break
    return found


def _mixed_content(page: ExtractedPage, base_url: str) -> list[str]:
    """Op een https-pagina: ingesloten bronnen via http:// (img, script, stylesheet, iframe,
    video/audio/source). Gewone links tellen niet."""
    if not base_url.lower().startswith("https://"):
        return []
    found: list[str] = []
    for raw in page.embed_urls:
        absolute = clean_url(raw, base_url)
        if absolute and absolute.startswith("http://") and absolute[:MAX_FACT_URL_CHARS] not in found:
            found.append(absolute[:MAX_FACT_URL_CHARS])
            if len(found) >= MAX_MIXED_CONTENT:
                break
    return found


def _schema_facts(page: ExtractedPage) -> dict[str, Any]:
    """JSON-LD-validatie (`schema_validate`): aantal blokken, ongeldige JSON en de fouten.

    Alleen problemen met ernst 'error' (verplichte eigenschap ontbreekt of klopt niet); de
    aanbevolen eigenschappen ('warning') laat fase 4 zien.
    """
    result = validate_blocks(page.jsonld_blocks)
    problems = [describe_problem(p) for p in result["problems"] if p.get("severity") == "error"]
    return {
        "blocks": result["blocks"],
        "parse_errors": result["invalid_blocks"],
        "problems": problems[:MAX_SCHEMA_PROBLEMS],
    }


def _header_canonical(response: httpx.Response) -> str | None:
    """Canonical uit `Link: <url>; rel="canonical"` (meerdere Link-headers samen)."""
    raw = ", ".join(response.headers.get_list("link"))
    for match in _LINK_HEADER_RE.finditer(raw):
        rel = _LINK_REL_RE.search(match.group(2))
        if rel and "canonical" in (rel.group(1) or rel.group(2) or rel.group(3) or "").lower().split():
            return match.group(1).strip()[:MAX_HEADER_CHARS] or None
    return None


def _response_facts(response: httpx.Response) -> dict[str, Any]:
    """`headers` en `header_canonical` van de eindrespons, voor `facts`."""
    headers = {
        name: response.headers[name].strip()[:MAX_HEADER_CHARS]
        for name in FACT_HEADERS
        if name in response.headers
    }
    return {"headers": headers, "header_canonical": _header_canonical(response)}


# Wordt per pagina aangeroepen zodra de HTML geparsed is: (record, html, response).
PageHook = Callable[[PageRecord, str, httpx.Response], None]


async def fetch_page(
    client: httpx.AsyncClient,
    url: str,
    *,
    in_sitemap: bool,
    root_domain: str,
    page_hook: PageHook | None = None,
    lastmod: str | None = None,
) -> PageRecord:
    """Haal één URL op (redirects stap voor stap) en vul het record.

    `lastmod` is de <lastmod> van de URL in de sitemap; die komt samen met de headers van
    de eindrespons in `facts` als die eindrespons HTML is.
    """
    rec = PageRecord(url=url, path=_path_of(url), in_sitemap=in_sitemap)
    current = url
    started = time.perf_counter()
    response: httpx.Response | None = None

    try:
        for _ in range(MAX_REDIRECTS + 1):
            if not is_safe_external_url(current):
                rec.error = "URL wijst naar een intern of ongeldig adres."
                break
            response = await client.get(current)
            if response.is_redirect and response.headers.get("location"):
                target = clean_url(response.headers["location"], current)
                rec.redirect_chain.append(
                    {"url": current, "status": response.status_code, "location": target}
                )
                if rec.status_code is None:
                    rec.status_code = response.status_code
                if not target or target == current:
                    break
                current = target
                continue
            break
        else:
            rec.error = "Te veel redirects."
    except httpx.TimeoutException:
        rec.error = "Timeout"
    except httpx.HTTPError as exc:
        rec.error = f"{REFUSED_ERROR_PREFIX}: {exc.__class__.__name__}"

    rec.response_time_ms = int((time.perf_counter() - started) * 1000)
    if response is None:
        _determine_indexability(rec, "")
        return rec

    if rec.status_code is None:
        rec.status_code = response.status_code
    rec.final_url = str(response.url)
    rec.http_version = response.http_version
    rec.content_type = response.headers.get("content-type", "").split(";")[0].strip() or None
    rec.size_bytes = len(response.content)

    final_status = response.status_code
    rec.final_status = final_status
    if rec.redirect_chain:
        rec.redirect_chain.append({"url": rec.final_url, "status": final_status, "final": True})
    if rec.is_html:
        rec.facts.update(_response_facts(response))
        rec.facts["lastmod"] = lastmod
    if rec.is_html and final_status == 200 and not rec.redirect_chain:
        html = response.content[:MAX_BODY_BYTES].decode(
            response.encoding or "utf-8", errors="replace"
        )
        fill_from_html(rec, html, root_domain)
        if page_hook is not None:
            page_hook(rec, html, response)

    _determine_indexability(rec, response.headers.get("x-robots-tag", ""))
    return rec


def _new_client(concurrency: int, timeout_seconds: float, *, http2: bool = True) -> httpx.AsyncClient:
    # Met een eigen transport negeert httpx `http2=` en `limits=` op de client: die gaan
    # naar het binnenste transport. De wrapper doet de terugval op de tweede user-agent.
    transport = AsyncFallbackTransport(httpx.AsyncHTTPTransport(
        http2=http2,
        limits=httpx.Limits(max_connections=concurrency, max_keepalive_connections=concurrency),
    ))
    return httpx.AsyncClient(
        follow_redirects=False,
        timeout=timeout_seconds,
        headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml,*/*;q=0.8"},
        transport=transport,
    )


async def run_inventory(
    *,
    seed_urls: list[str],
    in_sitemap: bool,
    follow_links: bool,
    max_pages: int,
    concurrency: int,
    on_batch: Callable[[list[PageRecord]], bool],
    timeout_seconds: float = 20.0,
    on_progress: Callable[[], Any] | None = None,
    page_hook: PageHook | None = None,
    on_blocked_retry: Callable[[int], Any] | None = None,
    check_images: bool = False,
    on_images_unchecked: Callable[[int, str], Any] | None = None,
    lastmods: dict[str, str] | None = None,
) -> list[PageRecord]:
    """Haal alle URL's op. Met follow_links=True wordt het een BFS-crawl.

    `on_batch` krijgt elke batch resultaten en geeft False terug om te stoppen
    (bijv. als de scan geannuleerd is). `on_progress` wordt aangeroepen na elk
    verzoek in de stappen zonder batches (timeouts en tegengehouden pagina's opnieuw,
    kapotte links), als levensteken voor de scan. `page_hook` krijgt elke geparste
    HTML-pagina (zonder extra verzoek); zonder hook verandert er niets.
    `on_blocked_retry` krijgt het aantal tegengehouden pagina's vlak voordat die
    ronde begint (zie `_retry_blocked`).
    Met `check_images=True` volgt na de kapotte links de afbeeldingsronde (zie
    `_check_images`); `on_images_unchecked` krijgt daarna (aantal, reden) als er
    afbeeldingen door een grens niet gecontroleerd zijn.
    `lastmods` is {url_key: <lastmod>} uit de sitemap (`DiscoveryResult.lastmod`); de waarde
    van de opgevraagde URL komt in `facts["lastmod"]`.
    """
    if not seed_urls:
        return []
    lastmods = lastmods or {}
    root_domain = root_domain_of(seed_urls[0]) or ""
    queue: list[str] = list(seed_urls)
    queued: set[str] = {url_key(u) for u in seed_urls}
    records: list[PageRecord] = []
    sem = asyncio.Semaphore(concurrency)
    stopped = False

    async with _new_client(concurrency, timeout_seconds) as client, _new_client(
        concurrency, timeout_seconds, http2=False
    ) as h1_client:

        async def _one(url: str) -> PageRecord:
            async with sem:
                lastmod = lastmods.get(url_key(url))
                rec = await fetch_page(
                    client, url, in_sitemap=in_sitemap, root_domain=root_domain, page_hook=page_hook,
                    lastmod=lastmod)
                if rec.final_status == 429:
                    await asyncio.sleep(RATE_LIMIT_BACKOFF_SECONDS)
                    rec = await fetch_page(
                        client, url, in_sitemap=in_sitemap, root_domain=root_domain, page_hook=page_hook,
                        lastmod=lastmod)
                # Sommige bot-protecties (o.a. Shopify) weigeren HTTP/2-clients
                # met een onbekende user-agent, maar staan HTTP/1.1 wel toe.
                if rec.final_status == 403 and (rec.http_version or "").upper() == "HTTP/2":
                    retry = await fetch_page(
                        h1_client, url, in_sitemap=in_sitemap, root_domain=root_domain, page_hook=page_hook,
                        lastmod=lastmod)
                    if retry.final_status != 403:
                        return retry
                return rec

        while queue and len(records) < max_pages:
            batch = queue[: min(BATCH_SIZE, max_pages - len(records))]
            queue = queue[len(batch):]
            results = await asyncio.gather(*(_one(u) for u in batch))
            records.extend(results)

            if follow_links:
                for rec in results:
                    targets = list(rec.internal_targets)
                    if rec.redirect_chain and rec.final_url and is_internal(rec.final_url, root_domain):
                        targets.insert(0, rec.final_url)
                    for target in targets:
                        key = url_key(target)
                        if key in queued or not _looks_like_page(target):
                            continue
                        queued.add(key)
                        queue.append(target)

            if not on_batch(list(results)):
                stopped = True
                break

        # Timeouts kunnen door piekbelasting komen: één keer rustiger opnieuw.
        timed_out = [i for i, r in enumerate(records) if r.error == "Timeout"]
        if timed_out:
            retry_sem = asyncio.Semaphore(max(1, concurrency // 2))

            async def _retry(index: int) -> None:
                async with retry_sem:
                    old = records[index]
                    fresh = await fetch_page(
                        h1_client, old.url, in_sitemap=old.in_sitemap, root_domain=root_domain,
                        page_hook=page_hook, lastmod=lastmods.get(url_key(old.url)),
                    )
                    if fresh.error != "Timeout":
                        records[index] = fresh
                if on_progress is not None:
                    on_progress()

            await asyncio.gather(*(_retry(i) for i in timed_out))

        if not stopped:
            await _retry_blocked(
                h1_client, records, root_domain=root_domain, page_hook=page_hook,
                on_progress=on_progress, on_blocked_retry=on_blocked_retry, lastmods=lastmods,
            )

        await _check_broken_links(h1_client, records, on_progress)

        if check_images and not stopped:
            unchecked, reason = await _check_images(h1_client, records, root_domain, on_progress)
            if unchecked and on_images_unchecked is not None:
                on_images_unchecked(unchecked, reason)

    return records


async def _retry_blocked(
    client: httpx.AsyncClient,
    records: list[PageRecord],
    *,
    root_domain: str,
    page_hook: PageHook | None,
    on_progress: Callable[[], Any] | None,
    on_blocked_retry: Callable[[int], Any] | None,
    lastmods: dict[str, str] | None = None,
) -> None:
    """Tegengehouden pagina's één keer rustiger opnieuw ophalen (via `client`, HTTP/1.1).

    Een firewall of rate-limiter houdt de scanner soms tegen door het tempo van de
    inventaris. Eerst BLOCKED_RETRY_WAIT_SECONDS wachten, dan één pagina tegelijk met
    BLOCKED_RETRY_PAUSE_SECONDS ertussen. Een record wordt alleen vervangen als de nieuwe
    poging een HTTP-antwoord gaf dat niet meer tegengehouden is (een time-out vervangt
    een 403 dus niet). Stopt na BLOCKED_RETRY_MAX_STREAK mislukte pogingen achter elkaar
    of na BLOCKED_RETRY_MAX_SECONDS.
    """
    blocked = [i for i, r in enumerate(records) if is_blocked_for_retry(r)]
    if not blocked:
        return
    if on_blocked_retry is not None:
        on_blocked_retry(len(blocked))
    await asyncio.sleep(BLOCKED_RETRY_WAIT_SECONDS)
    deadline = time.monotonic() + BLOCKED_RETRY_MAX_SECONDS
    streak = 0
    for position, index in enumerate(blocked):
        if streak >= BLOCKED_RETRY_MAX_STREAK or time.monotonic() >= deadline:
            break
        if position:
            await asyncio.sleep(BLOCKED_RETRY_PAUSE_SECONDS)
        old = records[index]
        fresh = await fetch_page(
            client, old.url, in_sitemap=old.in_sitemap, root_domain=root_domain, page_hook=page_hook,
            lastmod=(lastmods or {}).get(url_key(old.url)),
        )
        if fresh.final_status is not None and not is_blocked_for_retry(fresh):
            records[index] = fresh
            streak = 0
        else:
            streak += 1
        if on_progress is not None:
            on_progress()


def _is_broken(status: int | None) -> bool:
    return status is not None and status >= 400 and status not in _INCONCLUSIVE_STATUSES


class _LinkOutcome(NamedTuple):
    """Uitkomst van één exacte URL in de linkronde.

    `status`: eindstatus na redirects (None = geen antwoord); `first_status`: status van het
    eerste antwoord (3xx bij een redirect); `final_url`: eind-URL, alleen bij een redirect.
    """

    status: int | None
    first_status: int | None
    final_url: str | None


def _record_outcomes(records: list[PageRecord]) -> dict[str, _LinkOutcome]:
    """Exacte URL → uitkomst voor alles wat de inventaris al opvroeg (geen extra verzoek).

    De eind-URL van een redirect telt ook als bekend (met de eindstatus, zonder redirect).
    """
    outcomes: dict[str, _LinkOutcome] = {}
    for rec in records:
        url = clean_url(rec.url)
        if not url:
            continue
        status = None if rec.error else rec.final_status
        if rec.redirect_chain and rec.final_url:
            outcomes[url] = _LinkOutcome(status, rec.status_code, rec.final_url)
            final = clean_url(rec.final_url)
            if final and final not in outcomes:
                outcomes[final] = _LinkOutcome(status, status, None)
        else:
            outcomes[url] = _LinkOutcome(status, status, None)
    return outcomes


async def _check_broken_links(
    client: httpx.AsyncClient, records: list[PageRecord], on_progress: Callable[[], Any] | None = None
) -> None:
    """Markeer interne links die naar 4xx/5xx/onbereikbare doelen wijzen (`broken_links`).

    In dezelfde ronde (ronde 3), alleen op geparste HTML-pagina's:
    - `facts["link_redirects"]`: interne links waarvan het doel doorverwijst, als
      {url, status (eerste antwoord, 3xx), final_url}. De status van gecrawlde pagina's is al
      bekend; varianten daarvan (andere schrijfwijze, zelfde url_key) worden één keer
      opgevraagd (tot MAX_LINK_VARIANT_CHECKS).
    - `facts["canonical_target"]`: als de canonical naar een andere URL wijst dan de pagina,
      {url, status (eindstatus; None = niet te bepalen), final_url (bij een redirect)}. Uit de
      gecrawlde pagina's, anders één verzoek (tot MAX_CANONICAL_CHECKS unieke doelen).
    `broken_links` blijft op url_key werken, zoals voorheen.
    """
    known: dict[str, int | None] = {}
    for rec in records:
        # Voor redirects telt de eindstatus van de keten.
        known[url_key(rec.url)] = None if rec.error else rec.final_status
    outcomes = _record_outcomes(records)

    to_check: list[str] = []
    seen: set[str] = set()
    for rec in records:
        for target in rec.internal_targets:
            key = url_key(target)
            if key in known or key in seen or not _looks_like_page(target):
                continue
            seen.add(key)
            to_check.append(target)
    to_check = to_check[:MAX_BROKEN_LINK_CHECKS]

    parsed = [rec for rec in records if "heading_levels" in rec.facts]
    queued = set(to_check)
    variants: list[str] = []
    for rec in parsed:
        for target in rec.internal_targets:
            if target in outcomes or target in queued or not _looks_like_page(target):
                continue
            if url_key(target) in known:
                queued.add(target)
                variants.append(target)
    variants = variants[:MAX_LINK_VARIANT_CHECKS]
    canonicals: list[str] = []
    for rec in parsed:
        target = _canonical_url(rec)
        if target and target not in outcomes and target not in queued:
            queued.add(target)
            canonicals.append(target)
    canonicals = canonicals[:MAX_CANONICAL_CHECKS]

    sem = asyncio.Semaphore(BROKEN_LINK_CONCURRENCY)

    async def _request(url: str) -> _LinkOutcome:
        resp = await client.head(url, follow_redirects=True)
        if resp.status_code in {405, 501}:
            resp = await client.get(url, follow_redirects=True)
        if resp.history:
            return _LinkOutcome(resp.status_code, resp.history[0].status_code, str(resp.url))
        return _LinkOutcome(resp.status_code, resp.status_code, None)

    async def _check(url: str) -> tuple[str, _LinkOutcome | None]:
        if not is_safe_external_url(url):
            return url, None
        async with sem:
            try:
                outcome = await _request(url)
                if outcome.status == 429:
                    await asyncio.sleep(RATE_LIMIT_BACKOFF_SECONDS)
                    outcome = await _request(url)
                return url, outcome
            except httpx.HTTPError:
                return url, _LinkOutcome(None, None, None)

    async def _status(url: str) -> tuple[str, _LinkOutcome | None]:
        result = await _check(url)
        if on_progress is not None:
            on_progress()
        return result

    unknown = set(to_check)
    for url, outcome in await asyncio.gather(*(_status(u) for u in to_check + variants + canonicals)):
        if outcome is not None:
            outcomes[url] = outcome
        # Alleen de onbekende doelen tellen voor `broken_links` (op url_key, zoals voorheen);
        # varianten en canonical-doelen veranderen die lijst niet.
        if url in unknown:
            known[url_key(url)] = outcome.status if outcome is not None else None

    for rec in records:
        broken: list[dict[str, Any]] = []
        for target in rec.internal_targets:
            key = url_key(target)
            if key not in known:
                continue
            status = known[key]
            if _is_broken(status):
                broken.append({"url": target, "status": status})
        rec.broken_links = broken[:50]

    for rec in parsed:
        redirects: list[dict[str, Any]] = []
        for target in rec.internal_targets:
            outcome = outcomes.get(target)
            if outcome is not None and outcome.final_url:
                redirects.append({"url": target, "status": outcome.first_status, "final_url": outcome.final_url})
                if len(redirects) >= MAX_LINK_REDIRECTS:
                    break
        rec.facts["link_redirects"] = redirects
        target = _canonical_url(rec)
        if target is None:
            rec.facts["canonical_target"] = None
        else:
            outcome = outcomes.get(target)
            rec.facts["canonical_target"] = {
                "url": target,
                "status": outcome.status if outcome is not None else None,
                "final_url": outcome.final_url if outcome is not None else None,
            }


def _canonical_url(rec: PageRecord) -> str | None:
    """Absolute canonical als die naar een andere URL wijst dan de pagina (exact vergeleken,
    dus ook http/https of een slash aan het eind); anders None."""
    if not rec.canonical:
        return None
    page_url = clean_url(rec.final_url or rec.url)
    target = clean_url(rec.canonical, rec.final_url or rec.url)
    if not target or target == page_url:
        return None
    return target


def images_unchecked_warning(count: int, reason: str) -> str:
    """Scanmelding voor afbeeldingen die door een grens van de afbeeldingsronde niet gecontroleerd zijn."""
    subject = "1 afbeelding is" if count == 1 else f"{count} afbeeldingen zijn"
    return f"{subject} niet op grootte gecontroleerd ({reason})."


def _is_own_image(url: str, root_domain: str) -> bool:
    """Afbeelding van de site zelf (ook subdomeinen) of van een CDN met eigen content."""
    if is_internal(url, root_domain):
        return True
    host = (urlparse(url).hostname or "").lower()
    return host in _IMAGE_CDN_HOSTS or host.endswith(_IMAGE_CDN_SUFFIXES)


def _int_header(value: str | None) -> int | None:
    try:
        number = int(str(value or "").strip())
    except ValueError:
        return None
    return number if number > 0 else None


def _total_from_content_range(value: str | None) -> int | None:
    """Totaal uit "bytes 0-0/12345"; None bij "*" of een onbekend formaat."""
    _, _, total = str(value or "").rpartition("/")
    return _int_header(total)


def _is_failed_image_status(status: int) -> bool:
    """Wijst op blokkade of een serverfout, niet op een ontbrekende afbeelding."""
    return status in _INCONCLUSIVE_STATUSES or status >= 500


async def _check_images(
    client: httpx.AsyncClient,
    records: list[PageRecord],
    root_domain: str,
    on_progress: Callable[[], Any] | None = None,
) -> tuple[int, str]:
    """Zet `facts["large_images"]` en `facts["resources"]` op elke geparste HTML-pagina.

    Afbeeldingen: boven IMAGE_MAX_BYTES komen ze in `large_images`. Elke unieke afbeelding wordt
    één keer opgevraagd: HEAD, en zonder Content-Length (of bij 405/501) een GET met
    `Range: bytes=0-0` waarvan alleen de headers gelezen worden. Een onbekende grootte telt
    niet als te groot.

    Resources (ronde 3): scripts (`script[src]`) en stylesheets, elk uniek één keer met HEAD
    (zie MAX_RESOURCE_CHECKS), plus de status van de afbeeldingen uit dezelfde meting. In
    `resources.broken` staat wat 4xx/5xx gaf, geen antwoord (status None) of doorverwees
    (final_url gevuld); in `resources.large_css` stylesheets boven CSS_MAX_BYTES.

    Alleen URL's op de eigen site en de CDN's uit _IMAGE_CDN_HOSTS/_IMAGE_CDN_SUFFIXES.
    Grenzen voor de hele ronde: MAX_IMAGE_CHECKS unieke afbeeldingen, MAX_RESOURCE_CHECKS unieke
    scripts/stylesheets (die gaan eerst: het zijn er weinig en ze staan op elke pagina),
    samen IMAGE_CHECK_MAX_SECONDS seconden en IMAGE_CHECK_MAX_FAILURES mislukte verzoeken op
    rij. Een pagina krijgt wat er van haar afbeeldingen/resources gemeten is; kwam geen enkele
    aan de beurt, dan blijft het None (niet gecontroleerd). Geeft (aantal niet gecontroleerde
    unieke afbeeldingen, reden) terug.
    """
    # Alleen geparste HTML ("heading_levels"); redirects naar HTML hebben wel headers in `facts`.
    pages = [rec for rec in records if "heading_levels" in rec.facts]
    to_check: list[str] = []
    seen: set[str] = set()
    for rec in pages:
        for url in rec.image_urls:
            if url in seen or not _is_own_image(url, root_domain):
                continue
            seen.add(url)
            to_check.append(url)

    reason = f"maximum van {MAX_IMAGE_CHECKS} bereikt"
    over_limit = max(0, len(to_check) - MAX_IMAGE_CHECKS)
    to_check = to_check[:MAX_IMAGE_CHECKS]

    resources: list[tuple[str, str]] = []
    for rec in pages:
        for kind, urls in (("style", rec.style_urls), ("script", rec.script_urls)):
            for url in urls:
                if url in seen or not _is_own_image(url, root_domain):
                    continue
                seen.add(url)
                resources.append((url, kind))
    resources = resources[:MAX_RESOURCE_CHECKS]

    sizes: dict[str, int | None] = {}  # alleen afbeeldingen die aan de beurt kwamen
    # Elke opgevraagde URL (afbeelding, script, stylesheet): (eindstatus of None, eind-URL bij
    # een redirect, grootte). Niet opgevraagd (grens, onveilig adres) = er niet in.
    outcomes: dict[str, tuple[int | None, str | None, int | None]] = {}
    sem = asyncio.Semaphore(IMAGE_CHECK_CONCURRENCY)
    deadline = time.monotonic() + IMAGE_CHECK_MAX_SECONDS
    state = {"streak": 0, "stop": ""}
    accept = {"image": _IMAGE_ACCEPT, "style": _STYLE_ACCEPT, "script": "*/*"}

    def _size(resp: httpx.Response, *, ranged: bool) -> int | None:
        # Een HTML-antwoord (doorverwijzing naar een pagina, zachte 404) is geen afbeelding.
        if not resp.is_success or "html" in resp.headers.get("content-type", "").lower():
            return None
        if ranged and resp.status_code == 206:
            return _total_from_content_range(resp.headers.get("content-range"))
        # Zonder Range, of Range genegeerd: Content-Length is het totaal.
        return _int_header(resp.headers.get("content-length"))

    def _final(resp: httpx.Response) -> str | None:
        return str(resp.url) if resp.history else None

    async def _request(url: str, kind: str) -> tuple[int, int | None, str | None]:
        headers = {"Accept": accept[kind]}
        if kind == "style":
            headers["Accept-Encoding"] = "identity"  # zie CSS_MAX_BYTES
        resp = await client.head(url, headers=headers, follow_redirects=True)
        if resp.status_code not in {405, 501}:
            size = _size(resp, ranged=False)
            # Van een script is alleen de status nodig; geen tweede verzoek.
            if (kind == "script" or size is not None or not resp.is_success
                    or "html" in resp.headers.get("content-type", "").lower()):
                return resp.status_code, size, _final(resp)
        # Geen bruikbare HEAD: alleen de headers van een GET op de eerste byte, zonder de body.
        async with client.stream(
            "GET", url, headers={**headers, "Range": "bytes=0-0"}, follow_redirects=True
        ) as resp:
            return resp.status_code, _size(resp, ranged=True), _final(resp)

    async def _check(url: str, kind: str) -> None:
        if not is_safe_external_url(url):
            if kind == "image":
                sizes[url] = None  # wel aan de beurt geweest, alleen niet opgevraagd
            return
        async with sem:
            if not state["stop"] and time.monotonic() >= deadline:
                state["stop"] = "tijdslimiet bereikt"
            if state["stop"]:
                return
            status: int | None
            final_url: str | None
            try:
                status, size, final_url = await _request(url, kind)
                if status == 429:
                    await asyncio.sleep(RATE_LIMIT_BACKOFF_SECONDS)
                    status, size, final_url = await _request(url, kind)
                failed = _is_failed_image_status(status)
            except httpx.HTTPError:
                status, size, final_url, failed = None, None, None, True
            outcomes[url] = (status, final_url, size)
            if kind == "image":
                sizes[url] = size
            if failed:
                state["streak"] += 1
                if state["streak"] >= IMAGE_CHECK_MAX_FAILURES and not state["stop"]:
                    state["stop"] = f"{IMAGE_CHECK_MAX_FAILURES} mislukte verzoeken op rij"
            else:
                state["streak"] = 0
        if on_progress is not None:
            on_progress()

    await asyncio.gather(*(
        [_check(u, kind) for u, kind in resources] + [_check(u, "image") for u in to_check]
    ))

    for rec in pages:
        own = [u for u in rec.image_urls if _is_own_image(u, root_domain)]
        measured = [u for u in own if u in sizes]
        if own and not measured:
            rec.facts["large_images"] = None
        else:
            large = [
                {"url": u, "bytes": sizes[u]}
                for u in measured
                if (sizes[u] or 0) > IMAGE_MAX_BYTES
            ]
            large.sort(key=lambda item: item["bytes"], reverse=True)
            rec.facts["large_images"] = large[:MAX_LARGE_IMAGES_PER_PAGE]
        rec.facts["resources"] = _resource_facts(rec, root_domain, outcomes)

    unchecked = over_limit + len([u for u in to_check if u not in sizes])
    return unchecked, state["stop"] or reason


def _resource_facts(
    rec: PageRecord, root_domain: str, outcomes: dict[str, tuple[int | None, str | None, int | None]]
) -> dict[str, Any] | None:
    """`facts["resources"]` van één pagina uit de uitkomsten van de resource-ronde.

    None als de pagina eigen scripts/stylesheets/afbeeldingen heeft maar er geen enkele
    opgevraagd is (grens bereikt); zonder eigen resources een lege controle.
    """
    own = [
        (url, kind)
        for kind, urls in (("script", rec.script_urls), ("style", rec.style_urls), ("image", rec.image_urls))
        for url in urls
        if _is_own_image(url, root_domain)
    ]
    checked = [(url, kind) for url, kind in own if url in outcomes]
    if own and not checked:
        return None
    broken: list[dict[str, Any]] = []
    large_css: list[dict[str, Any]] = []
    for url, kind in checked:
        status, final_url, size = outcomes[url]
        if status is None or status >= 400 or final_url:
            broken.append({"url": url, "kind": kind, "status": status, "final_url": final_url})
        if kind == "style" and (size or 0) > CSS_MAX_BYTES:
            large_css.append({"url": url, "bytes": size})
    large_css.sort(key=lambda item: item["bytes"], reverse=True)
    return {
        "checked": len(checked),
        "broken": broken[:MAX_BROKEN_RESOURCES_PER_PAGE],
        "large_css": large_css[:MAX_LARGE_CSS_PER_PAGE],
    }
