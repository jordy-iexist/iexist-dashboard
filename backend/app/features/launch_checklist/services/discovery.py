"""Sitemap-discovery voor de nulmeting.

Anders dan `app.services.crawler` laten we URL's exact zoals ze in de sitemap
staan (trailing slash, query), zodat de inventaris geen valse redirects meldt.
"""
from __future__ import annotations

import gzip
import time
import xml.etree.ElementTree as ET
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import urldefrag, urljoin, urlparse

import httpx
from celery.exceptions import SoftTimeLimitExceeded

from app.core.url_guard import is_safe_external_url
from app.features.seo_tracker.services import extract_hostname, to_root_domain

USER_AGENT = "Mozilla/5.0 (compatible; iExistLaunchScan/1.0; +https://iexist.nl)"
# Tweede naam, als de site de verbinding verbreekt bij USER_AGENT. Sommige hosters (o.a.
# SiteGround) weigeren elke "Mozilla/5.0" die geen echte browser is. Eigen naam in plaats
# van "python-httpx": staat minder vaak op blokkadelijsten en de hoster herkent de scanner.
FALLBACK_USER_AGENT = "iExistLaunchScan/1.0 (+https://iexist.nl)"
DEFAULT_SITEMAP_PATHS = ("/sitemap.xml", "/sitemap_index.xml", "/wp-sitemap.xml")
# Meldingen voor de scans (fase 1, 4 en 5) over waar de pagina's vandaan komen.
FALLBACK_SITEMAP_WARNING = (
    "Sitemap uit het klantprofiel gebruikt (niet gevonden via robots.txt of de standaardadressen)."
)
CRAWL_WARNING = "Geen sitemap gevonden: pagina's zijn gevonden door de site te crawlen."
CRAWL_AFTER_FALLBACK_WARNING = (
    "Geen sitemap gevonden, ook niet op het adres uit het klantprofiel: "
    "pagina's zijn gevonden door de site te crawlen."
)
# Zoveel sitemap-URL's op een ander domein bewaren we als voorbeeld (de livegangcheck toont ze).
MAX_FOREIGN_SAMPLE = 10


@dataclass
class DiscoveryResult:
    urls: list[str]
    sitemaps: list[str] = field(default_factory=list)
    robots_txt: str | None = None
    robots_status: int | None = None
    skipped_due_to_limit: int = 0
    # Sitemap-URL's op een ander domein: worden niet gecrawld, wel geteld (livegang, gl_sitemap).
    foreign_total: int = 0
    foreign_sample: list[str] = field(default_factory=list)
    # <lastmod> per gevonden pagina (alleen voor URL's in `urls`): url_key(url) → ruwe
    # tekst, gestript. Pagina's zonder (lege) lastmod staan er niet in.
    lastmod: dict[str, str] = field(default_factory=dict)
    # Expliciet aangewezen sitemaps (robots.txt of een sitemapindex) die geen 200 gaven,
    # niet te parsen waren of door `max_sitemaps` niet meer zijn opgehaald. De gok-paden
    # (DEFAULT_SITEMAP_PATHS) tellen niet mee: een 404 daarop is normaal.
    failed_sitemaps: list[str] = field(default_factory=list)
    # Terugval-sitemap uit het klantprofiel (`customer_websites.sitemap_url`): alleen
    # geprobeerd als robots.txt en de standaardadressen geen sitemap opleverden.
    # `fallback_tried`: hij is opgehaald; `used_fallback`: hij leverde een sitemap op.
    fallback_tried: bool = False
    used_fallback: bool = False
    # Per opgehaalde sitemap (fase 2, S1.2 en S3.1): {url, explicit, status, bytes (na
    # uitpakken), entries (<url>/<sitemap>), kind ("index"/"urlset"/None), error, looks_xml}.
    # `error`: "html", "syntax: <melding>" of "root: <element>"; None als hij te lezen was.
    sitemap_files: list[dict[str, Any]] = field(default_factory=list)
    # Alle sitemap-URL's (ook buiten het domein) geteld per herkomst "scheme://host" (S3.2),
    # met per herkomst een paar voorbeelden.
    origins: dict[str, int] = field(default_factory=dict)
    origin_samples: dict[str, list[str]] = field(default_factory=dict)
    # URL's die in meer dan één sitemap staan (S3.3): aantal en voorbeelden {url, sitemaps}.
    multi_sitemap_total: int = 0
    multi_sitemap_sample: list[dict[str, Any]] = field(default_factory=list)


# Grenzen van het sitemapprotocol (S3.1): 50 MB onverpakt en 50.000 URL's per bestand.
SITEMAP_MAX_BYTES = 50 * 1024 * 1024
SITEMAP_MAX_ENTRIES = 50_000
MAX_ORIGIN_SAMPLES = 5
MAX_MULTI_SAMPLE = 15
# Zoveel URL's onthouden we met hun eerste sitemap (S3.3); daarboven niet meer bijgehouden.
MAX_TRACKED_SITEMAP_URLS = 200_000


def _looks_like_html(response: httpx.Response, text: str) -> bool:
    head = text.lstrip()[:200].lower()
    return "html" in response.headers.get("content-type", "").lower() or head.startswith(("<!doctype html", "<html"))


def _looks_like_xml(response: httpx.Response, text: str) -> bool:
    head = text.lstrip()[:2000]
    return (
        "xml" in response.headers.get("content-type", "").lower()
        or head.startswith("<?xml") or "<urlset" in head or "<sitemapindex" in head
    )


def crawl_warning(discovery: DiscoveryResult) -> str:
    """Melding als de sitemap(s) geen pagina's opleverden en de scan gaat crawlen."""
    return CRAWL_AFTER_FALLBACK_WARNING if discovery.fallback_tried else CRAWL_WARNING


def clean_url(raw: str, base: str | None = None) -> str | None:
    """Absolute http(s)-URL zonder fragment; verder ongewijzigd."""
    value = str(raw or "").strip()
    if not value:
        return None
    if base:
        value = urljoin(base, value)
    value, _ = urldefrag(value)
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return parsed._replace(scheme=parsed.scheme.lower(), netloc=parsed.netloc.lower()).geturl()


def url_key(url: str) -> str:
    """Vergelijkingssleutel: zonder trailing slash, fragment en default host-casing."""
    parsed = urlparse(url)
    path = parsed.path or "/"
    if len(path) > 1:
        path = path.rstrip("/")
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{parsed.netloc.lower()}{path}{query}"


def root_domain_of(url: str) -> str | None:
    try:
        return to_root_domain(extract_hostname(url))
    except ValueError:
        return None


def is_internal(url: str, root_domain: str) -> bool:
    return root_domain_of(url) == root_domain


# --- terugval op FALLBACK_USER_AGENT ----------------------------------------------

# Hosts waarvoor de terugval in dit proces al nodig bleek: die krijgen direct de tweede
# naam, zodat er per host één geweigerde poging is en niet één per client of scan.
_FALLBACK_HOSTS: set[str] = set()
# De server verbrak de verbinding zonder antwoord (HTTP/1.1: "Server disconnected without
# sending a response"; HTTP/2: stream-reset). Een time-out of een geweigerde verbinding
# (ConnectError) valt erbuiten: daar verandert een andere naam niets aan.
_FALLBACK_ERRORS = (httpx.RemoteProtocolError, httpx.ReadError)


def _host_of(url: Any) -> str:
    try:
        return (httpx.URL(str(url)).host or "").lower()
    except (httpx.InvalidURL, TypeError, ValueError):
        return ""


def uses_fallback(url: str) -> bool:
    """De scanner gebruikt voor deze host FALLBACK_USER_AGENT (de site verbrak de verbinding bij USER_AGENT)."""
    host = _host_of(url)
    return bool(host) and host in _FALLBACK_HOSTS


def _send_with_fallback(
    url: Any, send: Callable[[str | None], httpx.Response], *, retryable: bool = True
) -> httpx.Response:
    """`send(user_agent)` met de terugval; `user_agent` None = de gewone naam laten staan.

    Staat de host al in `_FALLBACK_HOSTS`, dan meteen de tweede naam. Anders bij een
    verbroken verbinding één nieuwe poging met de tweede naam; komt daar een HTTP-antwoord
    op, dan wordt de host onthouden.
    """
    if uses_fallback(url):
        return send(FALLBACK_USER_AGENT)
    try:
        return send(None)
    except _FALLBACK_ERRORS:
        if not retryable:
            raise
    response = send(FALLBACK_USER_AGENT)
    _FALLBACK_HOSTS.add(_host_of(url))
    return response


def _can_resend(request: httpx.Request) -> bool:
    """Alleen GET/HEAD zonder body: die gaan opnieuw weg zonder een al gelezen body."""
    return (
        request.method in {"GET", "HEAD"}
        and "transfer-encoding" not in request.headers
        and request.headers.get("content-length") in (None, "0")
    )


def _with_user_agent(request: httpx.Request, user_agent: str | None) -> httpx.Request:
    if user_agent:
        request.headers["User-Agent"] = user_agent  # vervangt de bestaande header
    return request


class FallbackTransport(httpx.BaseTransport):
    """Transport-wrapper (sync) met de terugval op FALLBACK_USER_AGENT, zie `_send_with_fallback`."""

    def __init__(self, inner: httpx.BaseTransport) -> None:
        self._inner = inner

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        return _send_with_fallback(
            request.url,
            lambda ua: self._inner.handle_request(_with_user_agent(request, ua)),
            retryable=_can_resend(request),
        )

    def close(self) -> None:
        self._inner.close()


class AsyncFallbackTransport(httpx.AsyncBaseTransport):
    """Transport-wrapper (async) met hetzelfde gedrag als FallbackTransport."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self._inner = inner

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if uses_fallback(request.url):
            return await self._inner.handle_async_request(_with_user_agent(request, FALLBACK_USER_AGENT))
        try:
            return await self._inner.handle_async_request(request)
        except _FALLBACK_ERRORS:
            if not _can_resend(request):
                raise
        response = await self._inner.handle_async_request(_with_user_agent(request, FALLBACK_USER_AGENT))
        _FALLBACK_HOSTS.add(_host_of(request.url))
        return response

    async def aclose(self) -> None:
        await self._inner.aclose()


def new_sync_client(
    timeout: float,
    follow_redirects: bool,
    headers: dict[str, str] | None = None,
    *,
    transport: httpx.BaseTransport | None = None,
) -> httpx.Client:
    """httpx.Client met USER_AGENT en de terugval. `transport`: het binnenste transport (tests)."""
    return httpx.Client(
        follow_redirects=follow_redirects,
        timeout=timeout,
        headers={"User-Agent": USER_AGENT, **(headers or {})},
        transport=FallbackTransport(transport or httpx.HTTPTransport()),
    )


def get_with_fallback(get: Callable[..., httpx.Response], url: str, **kwargs: Any) -> httpx.Response:
    """`get(url, **kwargs)` (zoals `httpx.get` of `client.get`) met de terugval op FALLBACK_USER_AGENT."""
    headers = dict(kwargs.pop("headers", None) or {})

    def send(user_agent: str | None) -> httpx.Response:
        return get(url, headers={**headers, "User-Agent": user_agent} if user_agent else headers, **kwargs)

    return _send_with_fallback(url, send)


_SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"


def _is_plain_loc(tag: str) -> bool:
    """<loc> zonder namespace of in de standaard sitemap-namespace."""
    return tag == "loc" or tag == f"{{{_SITEMAP_NS}}}loc" or (
        tag.endswith("}loc") and "image" not in tag and "video" not in tag and "news" not in tag
    )


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _is_plain_lastmod(tag: str) -> bool:
    """<lastmod> zonder namespace of in de standaard sitemap-namespace (niet uit extensies)."""
    if "}" not in tag:
        return tag == "lastmod"
    return tag == f"{{{_SITEMAP_NS}}}lastmod"


def _fetch(client: httpx.Client, url: str) -> httpx.Response | None:
    if not is_safe_external_url(url):
        return None
    try:
        response = get_with_fallback(client.get, url)
        if response.status_code == 429:
            time.sleep(5)
            response = get_with_fallback(client.get, url)
        return response
    except SoftTimeLimitExceeded:  # time-out van de taak: niet als 'niet bereikbaar' behandelen
        raise
    except Exception:
        return None


def _decode_sitemap(response: httpx.Response) -> str:
    content = response.content
    if content[:2] == b"\x1f\x8b":  # gzip (sitemap.xml.gz)
        try:
            content = gzip.decompress(content)
        except OSError:
            return ""
    return content.decode(response.encoding or "utf-8", errors="replace")


def parse_robots_sitemaps(robots_txt: str, base_url: str) -> list[str]:
    found: list[str] = []
    for line in robots_txt.splitlines():
        key, _, value = line.partition(":")
        if key.strip().lower() == "sitemap" and value.strip():
            cleaned = clean_url(value.strip(), base_url)
            if cleaned and cleaned not in found:
                found.append(cleaned)
    return found


def discover_from_sitemaps(
    base_url: str,
    *,
    max_urls: int,
    timeout_seconds: float = 20.0,
    max_sitemaps: int = 50,
    on_progress: Callable[[], Any] | None = None,
    fallback_sitemap_url: str | None = None,
) -> DiscoveryResult:
    """`on_progress` wordt na elke opgehaalde sitemap aangeroepen (levensteken voor de scan).

    `fallback_sitemap_url` (uit het klantprofiel) wordt alleen geprobeerd als robots.txt en
    de standaardadressen samen geen sitemap opleverden. Hij telt dan als expliciet
    aangewezen: een fout komt in `failed_sitemaps`, een sitemapindex wordt doorlopen.
    """
    origin = f"{urlparse(base_url).scheme}://{urlparse(base_url).netloc}"
    root_domain = root_domain_of(base_url)
    result = DiscoveryResult(urls=[])

    # Gewone client; de terugval op FALLBACK_USER_AGENT zit per verzoek in `_fetch`.
    with httpx.Client(
        follow_redirects=True,
        timeout=timeout_seconds,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        robots = _fetch(client, f"{origin}/robots.txt")
        if robots is not None:
            result.robots_status = robots.status_code
            if robots.status_code == 200 and "html" not in robots.headers.get("content-type", ""):
                result.robots_txt = robots.text[:200_000]

        candidates = parse_robots_sitemaps(result.robots_txt or "", origin)
        # Sitemaps die expliciet zijn aangewezen; alleen die tellen als mislukt (failed_sitemaps).
        explicit: set[str] = set(candidates)
        if not candidates:
            candidates = [f"{origin}{p}" for p in DEFAULT_SITEMAP_PATHS]

        queue: deque[str] = deque(candidates)
        visited: set[str] = set()
        seen_keys: set[str] = set()
        # url_key → eerste sitemap waarin hij stond (S3.3); begrensd door MAX_TRACKED_SITEMAP_URLS.
        first_sitemap: dict[str, str] = {}
        multi_keys: set[str] = set()

        def failed(url: str) -> None:
            if url in explicit and url not in result.failed_sitemaps:
                result.failed_sitemaps.append(url)

        def note_file(url: str, **values: Any) -> dict[str, Any]:
            entry = {"url": url, "explicit": url in explicit, "status": None, "bytes": None,
                     "entries": None, "kind": None, "error": None, "looks_xml": False, **values}
            result.sitemap_files.append(entry)
            return entry

        def note_url(page_url: str, sitemap_url: str) -> None:
            parsed = urlparse(page_url)
            origin = f"{parsed.scheme}://{parsed.netloc}"
            result.origins[origin] = result.origins.get(origin, 0) + 1
            samples = result.origin_samples.setdefault(origin, [])
            if len(samples) < MAX_ORIGIN_SAMPLES and page_url not in samples:
                samples.append(page_url)
            key = url_key(page_url)
            first = first_sitemap.get(key)
            if first is None:
                if len(first_sitemap) < MAX_TRACKED_SITEMAP_URLS:
                    first_sitemap[key] = sitemap_url
            elif first != sitemap_url and key not in multi_keys:
                multi_keys.add(key)
                result.multi_sitemap_total += 1
                if len(result.multi_sitemap_sample) < MAX_MULTI_SAMPLE:
                    result.multi_sitemap_sample.append({"url": page_url, "sitemaps": [first, sitemap_url]})
            elif first != sitemap_url:
                for sample in result.multi_sitemap_sample:
                    if url_key(sample["url"]) == key and sitemap_url not in sample["sitemaps"]:
                        sample["sitemaps"].append(sitemap_url)

        found = {"total": 0}

        def walk() -> None:
            while queue and len(visited) < max_sitemaps:
                sitemap_url = queue.popleft()
                if sitemap_url in visited:
                    continue
                visited.add(sitemap_url)

                response = _fetch(client, sitemap_url)
                if on_progress is not None:
                    on_progress()
                if response is None or response.status_code != 200:
                    note_file(sitemap_url, status=response.status_code if response is not None else None)
                    failed(sitemap_url)
                    continue
                text = _decode_sitemap(response)
                file = note_file(sitemap_url, status=200, bytes=len(text.encode("utf-8", errors="replace")),
                                 looks_xml=_looks_like_xml(response, text))
                if _looks_like_html(response, text) and not file["looks_xml"]:
                    file["error"] = "html"
                    failed(sitemap_url)
                    continue
                try:
                    root = ET.fromstring(text)
                except ET.ParseError as exc:
                    file["error"] = f"syntax: {exc}"[:200]
                    failed(sitemap_url)
                    continue

                root_tag = _local_name(root.tag)
                if root_tag == "sitemapindex":
                    file["kind"] = "index"
                    file["entries"] = sum(1 for node in root if _local_name(node.tag) == "sitemap")
                    result.sitemaps.append(sitemap_url)
                    for sitemap_node in root:
                        loc = next((c for c in sitemap_node if _is_plain_loc(c.tag)), None)
                        if loc is not None and loc.text:
                            child = clean_url(loc.text)
                            if child:
                                explicit.add(child)
                            if child and child not in visited:
                                queue.append(child)
                    continue
                if root_tag != "urlset":
                    file["error"] = f"root: {root_tag}"[:200]
                    failed(sitemap_url)
                    continue

                file["kind"] = "urlset"
                file["entries"] = 0
                result.sitemaps.append(sitemap_url)
                for url_node in root:
                    if _local_name(url_node.tag) != "url":
                        continue
                    file["entries"] += 1
                    # Alleen de directe <loc>; <image:loc>/<video:loc> negeren.
                    loc = next(
                        (c for c in url_node if _is_plain_loc(c.tag)),
                        None,
                    )
                    if loc is None or not loc.text:
                        continue
                    page_url = clean_url(loc.text)
                    if not page_url:
                        continue
                    note_url(page_url, sitemap_url)
                    if root_domain and not is_internal(page_url, root_domain):
                        result.foreign_total += 1
                        if len(result.foreign_sample) < MAX_FOREIGN_SAMPLE:
                            result.foreign_sample.append(page_url)
                        continue
                    key = url_key(page_url)
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    found["total"] += 1
                    if len(result.urls) < max_urls:
                        result.urls.append(page_url)
                        lastmod = next(
                            (c for c in url_node if _is_plain_lastmod(c.tag)),
                            None,
                        )
                        if lastmod is not None and lastmod.text and lastmod.text.strip():
                            result.lastmod[key] = lastmod.text.strip()

        walk()

        # Niets gevonden via robots.txt of de standaardadressen: de sitemap uit het klantprofiel.
        fallback = clean_url(fallback_sitemap_url or "")
        if fallback and not result.sitemaps:
            result.fallback_tried = True
            explicit.add(fallback)
            visited.discard(fallback)  # stond hij al tussen de standaardadressen: opnieuw proberen
            queue.append(fallback)
            walk()
            result.used_fallback = bool(result.sitemaps)

        # Door max_sitemaps niet meer opgehaald: de URL's daarin ontbreken in het resultaat.
        for sitemap_url in queue:
            if sitemap_url not in visited:
                failed(sitemap_url)

    result.skipped_due_to_limit = max(0, found["total"] - len(result.urls))
    return result
