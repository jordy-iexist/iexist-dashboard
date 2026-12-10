"""Site-inventaris (Screaming Frog-vervanger) met async httpx over HTTP/2."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import urlparse

import httpx

from app.core.url_guard import is_safe_external_url
from app.features.launch_checklist.services.discovery import (
    USER_AGENT,
    AsyncFallbackTransport,
    clean_url,
    is_internal,
    root_domain_of,
    url_key,
)
from app.features.launch_checklist.services.html_extract import extract_page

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
_SKIP_LINK_PREFIXES = ("#", "mailto:", "tel:", "javascript:", "data:", "sms:", "whatsapp:")
_NON_PAGE_EXTENSIONS = (
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".avif", ".ico",
    ".pdf", ".zip", ".mp4", ".mp3", ".webm", ".css", ".js", ".xml", ".json",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".woff", ".woff2",
)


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


# Wordt per pagina aangeroepen zodra de HTML geparsed is: (record, html, response).
PageHook = Callable[[PageRecord, str, httpx.Response], None]


async def fetch_page(
    client: httpx.AsyncClient,
    url: str,
    *,
    in_sitemap: bool,
    root_domain: str,
    page_hook: PageHook | None = None,
) -> PageRecord:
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
) -> list[PageRecord]:
    """Haal alle URL's op. Met follow_links=True wordt het een BFS-crawl.

    `on_batch` krijgt elke batch resultaten en geeft False terug om te stoppen
    (bijv. als de scan geannuleerd is). `on_progress` wordt aangeroepen na elk
    verzoek in de stappen zonder batches (timeouts en tegengehouden pagina's opnieuw,
    kapotte links), als levensteken voor de scan. `page_hook` krijgt elke geparste
    HTML-pagina (zonder extra verzoek); zonder hook verandert er niets.
    `on_blocked_retry` krijgt het aantal tegengehouden pagina's vlak voordat die
    ronde begint (zie `_retry_blocked`).
    """
    if not seed_urls:
        return []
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
                rec = await fetch_page(
                    client, url, in_sitemap=in_sitemap, root_domain=root_domain, page_hook=page_hook)
                if rec.final_status == 429:
                    await asyncio.sleep(RATE_LIMIT_BACKOFF_SECONDS)
                    rec = await fetch_page(
                        client, url, in_sitemap=in_sitemap, root_domain=root_domain, page_hook=page_hook)
                # Sommige bot-protecties (o.a. Shopify) weigeren HTTP/2-clients
                # met een onbekende user-agent, maar staan HTTP/1.1 wel toe.
                if rec.final_status == 403 and (rec.http_version or "").upper() == "HTTP/2":
                    retry = await fetch_page(
                        h1_client, url, in_sitemap=in_sitemap, root_domain=root_domain, page_hook=page_hook)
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
                        page_hook=page_hook,
                    )
                    if fresh.error != "Timeout":
                        records[index] = fresh
                if on_progress is not None:
                    on_progress()

            await asyncio.gather(*(_retry(i) for i in timed_out))

        if not stopped:
            await _retry_blocked(
                h1_client, records, root_domain=root_domain, page_hook=page_hook,
                on_progress=on_progress, on_blocked_retry=on_blocked_retry,
            )

        await _check_broken_links(h1_client, records, on_progress)

    return records


async def _retry_blocked(
    client: httpx.AsyncClient,
    records: list[PageRecord],
    *,
    root_domain: str,
    page_hook: PageHook | None,
    on_progress: Callable[[], Any] | None,
    on_blocked_retry: Callable[[int], Any] | None,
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


async def _check_broken_links(
    client: httpx.AsyncClient, records: list[PageRecord], on_progress: Callable[[], Any] | None = None
) -> None:
    """Markeer interne links die naar 4xx/5xx/onbereikbare doelen wijzen."""
    known: dict[str, int | None] = {}
    for rec in records:
        # Voor redirects telt de eindstatus van de keten.
        known[url_key(rec.url)] = None if rec.error else rec.final_status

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

    sem = asyncio.Semaphore(BROKEN_LINK_CONCURRENCY)

    async def _request(url: str) -> int:
        resp = await client.head(url, follow_redirects=True)
        if resp.status_code in {405, 501}:
            resp = await client.get(url, follow_redirects=True)
        return resp.status_code

    async def _check(url: str) -> tuple[str, int | None]:
        if not is_safe_external_url(url):
            return url, None
        async with sem:
            try:
                status = await _request(url)
                if status == 429:
                    await asyncio.sleep(RATE_LIMIT_BACKOFF_SECONDS)
                    status = await _request(url)
                return url, status
            except httpx.HTTPError:
                return url, None

    async def _status(url: str) -> tuple[str, int | None]:
        result = await _check(url)
        if on_progress is not None:
            on_progress()
        return result

    for url, status in await asyncio.gather(*(_status(u) for u in to_check)):
        known[url_key(url)] = status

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
