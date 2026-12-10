"""Browsercontrole: één pagina laden in Chromium (mobiel) en meten wat er ná JavaScript staat.

De nulmeting leest de ruwe HTML. Deze module laadt dezelfde pagina in een echte browser met een
mobiel scherm (412×823, deviceScaleFactor 2, mobiele user-agent) en levert per pagina de dict die
de taak (`worker/browser_check.py`) als `facts["rendered"]` opslaat. De regels daarop staan in
`rules_rendered.py`; dit is hun contract:

    status, final_url, error, title, h1, h1_count, canonical, meta_robots, word_count,
    internal_links, console_error_count, console_errors, failed_request_count, failed_requests,
    background_images, small_text_share, small_tap_targets, small_tap_target_count,
    tap_target_count, scroll_width, viewport_width

Kon de pagina niet geladen worden, dan is het `{"status": int | None, "error": "..."}`.

Opzet zoals ``competitor_analysis.services.google_serp.BrowserSession``: één Chromium per taak
(sync context manager, sync-API van Playwright, lui geïmporteerd zodat deze module ook laadt waar
Playwright ontbreekt), één pagina tegelijk, en geen enkele methode geeft een uitzondering door
behalve ``SoftTimeLimitExceeded``.

Wat de browsercontrole blokkeert (`blocked_request`)
    - video en audio (`media`) en ondertitels (`texttrack`): zwaar en voor de metingen niet nodig;
    - bekende analytics-, advertentie- en trackingdiensten (`BLOCKED_HOSTS`, `BLOCKED_URL_PREFIXES`):
      zo krijgt de klant geen nep-bezoeken in zijn statistieken en is de controle sneller;
    - WebSockets (chatwidgets, live-updates): worden niet verbonden;
    - service workers;
    - elk verzoek naar een host die ``is_safe_external_url`` weigert (interne adressen).
    Een geblokkeerd script of stylesheet krijgt een leeg antwoord (200), de rest een lege 204: zo
    geeft de pagina geen "Failed to load resource"-melding voor iets wat wij tegenhielden. Wat de
    controle zelf blokkeert telt niet mee in `failed_requests` en `console_errors`.
"""
from __future__ import annotations

import asyncio
import logging
import re
import socket
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from celery.exceptions import SoftTimeLimitExceeded

from app.core.url_guard import UnsafeURLError, validate_external_url
from app.features.launch_checklist.services.discovery import clean_url, is_internal, root_domain_of, url_key

logger = logging.getLogger(__name__)

# Mobiel scherm (zoals de mobiele meting van Lighthouse: een middenklasse Android-telefoon).
VIEWPORT = {"width": 412, "height": 823}
DEVICE_SCALE_FACTOR = 2
# Het merkje achteraan maakt de controle in de serverlogs van de klant herkenbaar.
_MOBILE_UA = (
    "Mozilla/5.0 (Linux; Android 11; moto g power (2022)) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/{version} Mobile Safari/537.36 iExistLaunchScan/1.0"
)
_DEFAULT_CHROME_VERSION = "130.0.0.0"

PAGE_TIMEOUT_SECONDS = 20.0  # alles per pagina: laden, wachten en meten
GOTO_TIMEOUT_MS = 15000  # `load`; daarna wordt gemeten wat er staat (als het document er is)
NETWORK_IDLE_MS = 3000  # kort wachten op netwerkrust na `load`

MAX_ITEMS = 10
MAX_H1 = 5
MAX_H1_CHARS = 200
MAX_CONSOLE_CHARS = 300
MAX_URL_CHARS = 500
MAX_LINKS = 3000

BLOCKED_RESOURCE_TYPES = frozenset({"media", "texttrack"})
# Host of een subdomein ervan.
BLOCKED_HOSTS: tuple[str, ...] = (
    # Google: analytics, Tag Manager, advertenties
    "google-analytics.com",
    "analytics.google.com",
    "googletagmanager.com",
    "googleadservices.com",
    "googlesyndication.com",
    "doubleclick.net",
    "adservice.google.com",
    # Meta, Microsoft, LinkedIn, TikTok, Pinterest, X, Snap
    "connect.facebook.net",
    "bat.bing.com",
    "clarity.ms",
    "snap.licdn.com",
    "px.ads.linkedin.com",
    "analytics.tiktok.com",
    "ct.pinterest.com",
    "static.ads-twitter.com",
    "analytics.twitter.com",
    "sc-static.net",
    # Heatmaps, sessie-opnames en bezoekersherkenning
    "hotjar.com",
    "hotjar.io",
    "mouseflow.com",
    "crazyegg.com",
    "fullstory.com",
    "smartlook.com",
    "luckyorange.com",
    "leadinfo.net",
    "leadfeeder.com",
    "lfeeder.com",
    "albacross.com",
    "hs-analytics.net",
    "hs-banner.com",
    # Analytics-diensten
    "plausible.io",
    "stats.wp.com",
    "cdn.segment.com",
    "api.segment.io",
    "cdn.mxpnl.com",
    "api-js.mixpanel.com",
    "matomo.cloud",
    "cloudflareinsights.com",
    "siteimproveanalytics.com",
    "sitestat.com",
    "adform.net",
    "criteo.com",
    "criteo.net",
    "taboola.com",
    "outbrain.com",
)
# Pixels op een host die verder ook gewone inhoud levert (een ingesloten Facebook-post wel).
BLOCKED_URL_PREFIXES: tuple[str, ...] = (
    "www.facebook.com/tr",
    "facebook.com/tr",
    "www.google.com/pagead/",
    "www.google.nl/pagead/",
    "www.google.com/ads/",
)

_KINDS = {"script": "script", "stylesheet": "stylesheet", "image": "image", "font": "font",
          "xhr": "xhr", "fetch": "xhr"}
_NET_ERROR_RE = re.compile(r"net::(ERR_[A-Z0-9_]+)")
# Mislukkingen die geen fout van de site zijn: door de pagina zelf afgebroken, of door ons geblokkeerd.
_IGNORED_FAILURES = ("ERR_ABORTED", "ERR_BLOCKED_BY_CLIENT")

MSG_BROWSER = "De browser kon niet starten."
MSG_UNSAFE = "Adres niet toegestaan (intern of onbekend adres)."
MSG_UNSAFE_REDIRECT = "De pagina stuurt door naar een adres dat niet is toegestaan (intern of onbekend adres)."
MSG_NO_RESPONSE = "Geen antwoord van de server."
MSG_NAVIGATED = "De pagina navigeerde weg tijdens het meten."
_NAV_ERRORS = {
    "ERR_NAME_NOT_RESOLVED": "Domeinnaam niet gevonden.",
    "ERR_CONNECTION_REFUSED": "De server weigerde de verbinding.",
    "ERR_CONNECTION_RESET": "De server verbrak de verbinding.",
    "ERR_CONNECTION_CLOSED": "De server verbrak de verbinding.",
    "ERR_EMPTY_RESPONSE": "De server gaf een leeg antwoord.",
    "ERR_TIMED_OUT": "De server reageerde niet op tijd.",
    "ERR_CONNECTION_TIMED_OUT": "De server reageerde niet op tijd.",
    "ERR_TOO_MANY_REDIRECTS": "Te veel doorverwijzingen.",
    "ERR_BLOCKED_BY_CLIENT": MSG_UNSAFE,
    "ERR_ABORTED": "Het laden werd afgebroken (bijvoorbeeld een download in plaats van een pagina).",
}


def mobile_user_agent(chrome_version: str | None = None) -> str:
    return _MOBILE_UA.format(version=chrome_version or _DEFAULT_CHROME_VERSION)


def _host_matches(host: str, suffixes: tuple[str, ...]) -> bool:
    return any(host == s or host.endswith("." + s) for s in suffixes)


def blocked_request(url: str, resource_type: str | None) -> bool:
    """Of de browsercontrole dit verzoek zelf tegenhoudt (zie de moduledocstring)."""
    if (resource_type or "") in BLOCKED_RESOURCE_TYPES:
        return True
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").lower()
    if _host_matches(host, BLOCKED_HOSTS):
        return True
    host_path = f"{host}{parsed.path or '/'}"
    return any(host_path.startswith(prefix) for prefix in BLOCKED_URL_PREFIXES)


def request_kind(resource_type: str | None) -> str:
    """script / stylesheet / image / font / xhr / other."""
    return _KINDS.get(resource_type or "", "other")


def navigation_error(message: str) -> str:
    """Leesbare reden uit een Playwright-fout bij het laden van het document."""
    match = _NET_ERROR_RE.search(message or "")
    if match is None:
        return "Laden mislukt."
    code = match.group(1)
    if code.startswith("ERR_CERT") or code.startswith("ERR_SSL"):
        return f"Certificaat- of SSL-fout ({code})."
    return _NAV_ERRORS.get(code, f"Laden mislukt ({code}).")


def failure_result(status: int | None, error: str) -> dict[str, Any]:
    """`facts["rendered"]` van een pagina die niet geladen kon worden."""
    return {"status": status, "error": error}


def _clip(value: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _int(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _str_or_none(value: Any, limit: int = MAX_URL_CHARS) -> str | None:
    text = _clip(value, limit) if value is not None else ""
    return text or None


def count_internal_links(hrefs: Any, page_url: str) -> int:
    """Verschillende interne links, op dezelfde manier geteld als de crawl (`inventory`)."""
    root = root_domain_of(page_url)
    if not root or not isinstance(hrefs, list):
        return 0
    seen: set[str] = set()
    for href in hrefs:
        if not isinstance(href, str) or href.lower().startswith(
            ("#", "mailto:", "tel:", "javascript:", "data:", "sms:", "whatsapp:")
        ):
            continue
        absolute = clean_url(href, page_url)
        if absolute and is_internal(absolute, root):
            seen.add(url_key(absolute))
    return len(seen)


def summarize(
    raw: Any,
    *,
    status: int | None,
    final_url: str | None,
    console_errors: list[str],
    console_error_count: int,
    failed_requests: list[dict[str, Any]],
    failed_request_count: int,
) -> dict[str, Any]:
    """`facts["rendered"]` uit het resultaat van `MEASURE_JS` en wat de pagina-events verzamelden.

    Zuiver: begrenst lijsten en tekstlengtes en zet ontbrekende of rare waarden om naar het contract.
    """
    raw = raw if isinstance(raw, dict) else {}
    h1 = [_clip(t, MAX_H1_CHARS) for t in raw.get("h1") or [] if isinstance(t, str) and t.strip()][:MAX_H1]
    backgrounds = [
        {"url": _clip(b.get("url"), MAX_URL_CHARS), "selector": _clip(b.get("selector"), 200)}
        for b in raw.get("background_images") or []
        if isinstance(b, dict) and b.get("url")
    ][:MAX_ITEMS]
    taps = [_clip(t, 120) for t in raw.get("small_tap_targets") or [] if isinstance(t, str) and t.strip()][:MAX_ITEMS]
    total_chars = _int(raw.get("text_chars"))
    small_chars = min(_int(raw.get("small_text_chars")), total_chars)
    failed = [
        {
            "url": _clip(r.get("url"), MAX_URL_CHARS),
            "kind": r.get("kind") if r.get("kind") in {*_KINDS.values(), "other"} else "other",
            "status": r.get("status") if isinstance(r.get("status"), int) else None,
            "reason": _str_or_none(r.get("reason"), 200),
        }
        for r in failed_requests
        if isinstance(r, dict) and r.get("url")
    ][:MAX_ITEMS]
    errors = [_clip(e, MAX_CONSOLE_CHARS) for e in console_errors if isinstance(e, str) and e.strip()][:MAX_ITEMS]
    page_url = final_url or ""
    return {
        "status": status,
        "final_url": final_url,
        "error": None,
        "title": _str_or_none(raw.get("title"), 500),
        "h1": h1,
        "h1_count": _int(raw.get("h1_count")),
        "canonical": _str_or_none(raw.get("canonical")),
        "meta_robots": _str_or_none(raw.get("meta_robots"), 200),
        "word_count": _int(raw.get("word_count")),
        "internal_links": count_internal_links(raw.get("links"), page_url) if page_url else 0,
        "console_error_count": max(_int(console_error_count), len(errors)),
        "console_errors": errors,
        "failed_request_count": max(_int(failed_request_count), len(failed)),
        "failed_requests": failed,
        "background_images": backgrounds,
        "small_text_share": round(small_chars / total_chars, 3) if total_chars else 0.0,
        "small_tap_targets": taps,
        "small_tap_target_count": max(_int(raw.get("small_tap_target_count")), len(taps)),
        "tap_target_count": _int(raw.get("tap_target_count")),
        "scroll_width": _int(raw.get("scroll_width")),
        "viewport_width": VIEWPORT["width"],
    }


# Alle DOM-metingen in één `page.evaluate`. Lussen zijn begrensd, zodat een enorme pagina de
# tijd per pagina niet opeet. Woorden: zelfde tekens als `html_extract._WORD_RE`.
MEASURE_JS = r"""
(opts) => {
  const MAX = opts.maxItems;
  const body = document.body;
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    if (!el || !el.getBoundingClientRect) return false;
    if (el.checkVisibility && !el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const describe = (el) => {
    const parts = [];
    let node = el;
    for (let depth = 0; node && node.nodeType === 1 && depth < 3; depth++) {
      const tag = node.tagName.toLowerCase();
      if (node.id) { parts.unshift(tag + '#' + CSS.escape(node.id)); break; }
      const classes = Array.from(node.classList || []).slice(0, 2).map((c) => '.' + CSS.escape(c)).join('');
      parts.unshift(tag + classes);
      node = node.parentElement;
    }
    return parts.join(' > ').slice(0, 200);
  };

  // Koppen
  const h1Els = Array.from(document.querySelectorAll('h1'));
  const h1 = [];
  for (const el of h1Els) {
    if (h1.length >= opts.maxH1) break;
    if (!visible(el)) continue;
    const t = clean(el.innerText);
    if (t) h1.push(t.slice(0, opts.maxH1Chars));
  }

  // Canonical en robots na renderen
  let canonical = null;
  const link = document.querySelector('link[rel~="canonical" i][href]');
  if (link) {
    const href = link.getAttribute('href');
    try { canonical = new URL(href, document.baseURI).href; } catch (e) { canonical = href; }
  }
  const robots = Array.from(document.querySelectorAll('meta[name="robots" i]'))
    .map((m) => clean(m.getAttribute('content'))).filter(Boolean);

  // Zichtbare tekst
  const text = body ? (body.innerText || '') : '';
  const wordCount = (text.match(/[\p{L}\p{N}_'-]+/gu) || []).length;

  // Links (geteld in Python, zoals de crawl)
  const links = [];
  for (const a of document.querySelectorAll('a[href]')) {
    if (links.length >= opts.maxLinks) break;
    links.push(a.getAttribute('href'));
  }

  // C1.4: grote CSS-achtergrondafbeelding zonder tekst of label
  const backgrounds = [];
  const seenBg = new Set();
  const all = body ? body.getElementsByTagName('*') : [];
  const elLimit = Math.min(all.length, 15000);
  for (let i = 0; i < elLimit && backgrounds.length < MAX; i++) {
    const el = all[i];
    const bg = getComputedStyle(el).backgroundImage;
    if (!bg || bg === 'none' || bg.indexOf('url(') === -1) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 200 || r.height < 100) continue;
    if (!visible(el)) continue;
    if (clean(el.innerText)) continue;
    if (el.getAttribute('aria-label') || el.getAttribute('aria-labelledby') || el.getAttribute('title')) continue;
    if (el.querySelector('img[alt]:not([alt=""]), [role="img" i][aria-label]')) continue;
    const m = bg.match(/url\(\s*(['"]?)(.*?)\1\s*\)/);
    const src = m ? m[2] : '';
    if (!src || src.startsWith('data:') || seenBg.has(src)) continue;
    seenBg.add(src);
    let abs = src;
    try { abs = new URL(src, document.baseURI).href; } catch (e) {}
    backgrounds.push({url: abs, selector: describe(el)});
  }

  // P8.2: tekens met een lettergrootte onder 12 px
  let textChars = 0, smallChars = 0;
  if (body) {
    const sizes = new Map();
    const walker = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
    let node, n = 0;
    while ((node = walker.nextNode()) && n++ < 50000) {
      const parent = node.parentElement;
      if (!parent) continue;
      const tag = parent.tagName;
      if (tag === 'SCRIPT' || tag === 'STYLE' || tag === 'NOSCRIPT' || tag === 'TEMPLATE') continue;
      const len = node.nodeValue.replace(/\s+/g, '').length;
      if (!len) continue;
      let size = sizes.get(parent);
      if (size === undefined) {
        size = visible(parent) ? (parseFloat(getComputedStyle(parent).fontSize) || 0) : -1;
        sizes.set(parent, size);
      }
      if (size < 0) continue;
      textChars += len;
      if (size < 12) smallChars += len;
    }
  }

  // P8.3: klikbare elementen kleiner dan 24×24 CSS-px. Een inline link in een zin telt niet:
  // er staat in hetzelfde blok genoeg tekst buiten links en knoppen.
  const sentenceBlocks = new Map();
  const inSentence = (el) => {
    if (el.tagName !== 'A' || getComputedStyle(el).display !== 'inline') return false;
    let block = el.parentElement;
    while (block && block !== body && getComputedStyle(block).display.startsWith('inline')) block = block.parentElement;
    if (!block) return false;
    if (sentenceBlocks.has(block)) return sentenceBlocks.get(block);
    let outside = 0, k = 0;
    const w = document.createTreeWalker(block, NodeFilter.SHOW_TEXT);
    let t;
    while ((t = w.nextNode()) && k++ < 2000 && outside < 20) {
      const p = t.parentElement;
      if (p && p.closest('a, button')) continue;
      outside += t.nodeValue.replace(/\s+/g, '').length;
    }
    const result = outside >= 20;
    sentenceBlocks.set(block, result);
    return result;
  };
  const pageWidth = document.documentElement.scrollWidth;
  const small = [];
  const seenTap = new Set();
  let smallCount = 0, tapCount = 0;
  const targets = document.querySelectorAll('a[href], button, input:not([type="hidden" i]), [role="button" i]');
  for (let i = 0; i < targets.length && i < 5000; i++) {
    const el = targets[i];
    if (!visible(el)) continue;
    const r = el.getBoundingClientRect();
    if (r.width <= 1 || r.height <= 1) continue;  // visueel verborgen (sr-only)
    if (r.right <= 0 || r.left >= pageWidth) continue;  // buiten beeld geschoven (skiplink)
    if (inSentence(el)) continue;
    tapCount++;
    if (r.width >= 24 && r.height >= 24) continue;
    smallCount++;
    if (small.length >= MAX) continue;
    const type = (el.getAttribute('type') || '').toLowerCase();
    const label = clean(
      el.getAttribute('aria-label') || el.innerText || el.getAttribute('title')
      || (['submit', 'button', 'reset'].includes(type) ? el.value : '') || el.getAttribute('placeholder')
    ).slice(0, 80) || describe(el);
    if (!seenTap.has(label)) { seenTap.add(label); small.push(label); }
  }

  return {
    title: document.title || null,
    h1: h1,
    h1_count: h1Els.length,
    canonical: canonical,
    meta_robots: robots.length ? robots.join(', ') : null,
    word_count: wordCount,
    links: links,
    background_images: backgrounds,
    text_chars: textChars,
    small_text_chars: smallChars,
    small_tap_targets: small,
    small_tap_target_count: smallCount,
    tap_target_count: tapCount,
    scroll_width: pageWidth,
  };
}
"""


class _Deadline:
    """Resterende tijd in milliseconden; nooit 0, want 0 betekent bij Playwright 'geen limiet'."""

    def __init__(self, seconds: float) -> None:
        self._end = time.monotonic() + max(1.0, float(seconds))

    def left_ms(self, cap: float | None = None) -> float:
        left = max(1.0, (self._end - time.monotonic()) * 1000)
        return min(left, cap) if cap is not None else left

    def expired(self, margin_ms: float = 300) -> bool:
        return (self._end - time.monotonic()) * 1000 < margin_ms


@dataclass
class _Collector:
    """Wat de events van één pagina opleveren: console-fouten en mislukte verzoeken."""

    main_frame: Any = None
    active: bool = True
    blocked: set[str] = field(default_factory=set)
    document_response: Any = None
    console_errors: list[str] = field(default_factory=list)
    console_error_count: int = 0
    failed_requests: list[dict[str, Any]] = field(default_factory=list)
    failed_urls: set[str] = field(default_factory=set)

    def _is_document(self, request: Any) -> bool:
        try:
            return bool(request.is_navigation_request()) and request.frame == self.main_frame
        except Exception:
            return False

    def add_console_error(self, text: str) -> None:
        if not self.active or not text or "ERR_BLOCKED_BY_CLIENT" in text:
            return
        self.console_error_count += 1
        if len(self.console_errors) < MAX_ITEMS:
            self.console_errors.append(_clip(text, MAX_CONSOLE_CHARS))

    def on_console(self, message: Any) -> None:
        try:
            if message.type != "error":
                return
            location = message.location or {}
            if location.get("url") in self.blocked:
                return
            self.add_console_error(message.text)
        except Exception:
            pass

    def on_page_error(self, error: Any) -> None:
        try:
            name = getattr(error, "name", None)
            message = getattr(error, "message", None) or str(error)
            self.add_console_error(f"{name}: {message}" if name and not message.startswith(name) else message)
        except Exception:
            pass

    def add_failed(self, url: str, kind: str, status: int | None, reason: str | None) -> None:
        if not self.active or not url or url in self.blocked or url in self.failed_urls:
            return
        self.failed_urls.add(url)
        if len(self.failed_requests) < MAX_ITEMS:
            self.failed_requests.append({"url": url, "kind": kind, "status": status, "reason": reason})

    def on_request_failed(self, request: Any) -> None:
        try:
            if self._is_document(request):
                return
            failure = str(request.failure or "")
            if any(code in failure for code in _IGNORED_FAILURES):
                return
            self.add_failed(request.url, request_kind(request.resource_type), None, failure or None)
        except Exception:
            pass

    def on_response(self, response: Any) -> None:
        try:
            request = response.request
            if self._is_document(request):
                self.document_response = response
                return
            if response.status >= 400:
                self.add_failed(
                    response.url, request_kind(request.resource_type), response.status,
                    response.status_text or None,
                )
        except Exception:
            pass


class RenderSession:
    """Eén Chromium (mobiel) voor een stuk van de browsercontrole (sync context manager).

    Geen enkele methode geeft een uitzondering (behalve ``SoftTimeLimitExceeded``). Start de
    browser niet, dan staat de reden in ``start_error`` en geeft ``render`` een foutresultaat.
    """

    def __init__(self, *, timeout: float = PAGE_TIMEOUT_SECONDS) -> None:
        self.timeout = timeout
        self._playwright: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._collector: _Collector | None = None
        self._host_verdict: dict[str, str] = {}
        self.start_error: str | None = None

    @property
    def available(self) -> bool:
        return self._context is not None

    def __enter__(self) -> "RenderSession":
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            self.start_error = "Sync Playwright kan niet binnen een lopende event loop starten."
            logger.warning(self.start_error)
            return self
        try:
            from playwright.sync_api import sync_playwright

            self._playwright = sync_playwright().start()
            # --disable-dev-shm-usage: werkt ook als /dev/shm in de container klein is.
            self._browser = self._playwright.chromium.launch(headless=True, args=["--disable-dev-shm-usage"])
            self._context = self._browser.new_context(
                viewport=VIEWPORT,
                screen=VIEWPORT,
                device_scale_factor=DEVICE_SCALE_FACTOR,
                is_mobile=True,
                has_touch=True,
                user_agent=mobile_user_agent(getattr(self._browser, "version", None)),
                locale="nl-NL",
                timezone_id="Europe/Amsterdam",
                java_script_enabled=True,
                service_workers="block",
            )
            self._context.route("**/*", self._route)
            # WebSockets niet verbinden: de handler roept connect_to_server niet aan.
            self._context.route_web_socket(re.compile(r".*"), lambda ws: None)
        except SoftTimeLimitExceeded:
            self.close()
            raise
        except Exception as exc:
            self.close()
            self.start_error = f"{MSG_BROWSER[:-1]} ({type(exc).__name__})."
            logger.warning("Browser voor de browsercontrole start niet: %s", exc)
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def close(self) -> None:
        for closer in (
            getattr(self._context, "close", None),
            getattr(self._browser, "close", None),
            getattr(self._playwright, "stop", None),
        ):
            if closer is None:
                continue
            try:
                closer()
            except Exception:
                pass
        self._context = self._browser = self._playwright = None

    # --- verzoeken --------------------------------------------------------

    def _verdict(self, url: str) -> str:
        """"ok", "unresolved" (host bestaat niet: een echte fout van de site) of "unsafe"."""
        try:
            parsed = urlparse(url)
        except ValueError:
            return "unsafe"
        if parsed.scheme not in {"http", "https"}:
            return "ok" if parsed.scheme in {"data", "blob"} else "unsafe"
        host = (parsed.hostname or "").lower()
        if host not in self._host_verdict:
            try:
                validate_external_url(f"{parsed.scheme}://{host}/")
                verdict = "ok"
            except UnsafeURLError as exc:
                verdict = "unresolved" if isinstance(exc.__cause__, socket.gaierror) else "unsafe"
            self._host_verdict[host] = verdict if host else "unsafe"
        return self._host_verdict[host]

    def _route(self, route: Any) -> None:
        collector = self._collector
        try:
            request = route.request
            url, resource_type = request.url, request.resource_type
            if blocked_request(url, resource_type):
                if collector is not None:
                    collector.blocked.add(url)
                if resource_type in {"script", "stylesheet"}:
                    content_type = "application/javascript" if resource_type == "script" else "text/css"
                    route.fulfill(status=200, content_type=content_type, body="")
                else:
                    route.fulfill(status=204, body="")
                return
            verdict = self._verdict(url)
            if verdict == "ok":
                route.continue_()
            elif verdict == "unresolved":
                route.abort("namenotresolved")
            else:
                if collector is not None:
                    collector.blocked.add(url)
                route.abort("blockedbyclient")
        except Exception:
            try:
                route.abort()
            except Exception:
                pass

    # --- één pagina --------------------------------------------------------

    def render(self, url: str) -> dict[str, Any]:
        """`facts["rendered"]` voor één pagina; altijd binnen ongeveer ``timeout`` seconden."""
        if self._context is None:
            return failure_result(None, self.start_error or MSG_BROWSER)
        verdict = self._verdict(url) if url else "unsafe"
        if verdict != "ok":
            return failure_result(None, _NAV_ERRORS["ERR_NAME_NOT_RESOLVED"] if verdict == "unresolved" else MSG_UNSAFE)
        page = None
        collector = _Collector()
        try:
            page = self._context.new_page()
            collector.main_frame = page.main_frame
            self._collector = collector
            page.on("console", collector.on_console)
            page.on("pageerror", collector.on_page_error)
            page.on("requestfailed", collector.on_request_failed)
            page.on("response", collector.on_response)
            return self._render(page, url, collector)
        except SoftTimeLimitExceeded:
            raise
        except Exception as exc:
            logger.info("Browsercontrole van %s mislukt: %s", url, exc)
            return failure_result(None, f"Laden mislukt ({type(exc).__name__}).")
        finally:
            collector.active = False
            self._collector = None
            if page is not None:
                try:
                    page.close()
                except Exception:
                    pass

    def _render(self, page: Any, url: str, collector: _Collector) -> dict[str, Any]:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

        deadline = _Deadline(self.timeout)
        try:
            response = page.goto(url, wait_until="load", timeout=deadline.left_ms(GOTO_TIMEOUT_MS))
        except PlaywrightTimeoutError:
            # `load` kwam niet (vaak een trage externe dienst); staat het document er, dan meten we.
            response = collector.document_response
            if response is None:
                return failure_result(None, f"De pagina laadde niet binnen {GOTO_TIMEOUT_MS // 1000} seconden.")
        except PlaywrightError as exc:
            return failure_result(None, navigation_error(str(exc)))
        if response is None:
            return failure_result(None, MSG_NO_RESPONSE)

        status = response.status
        # Playwright laat redirect-stappen niet langs de route-handler gaan: achteraf controleren.
        request = response.request
        while request is not None:
            if self._verdict(request.url) != "ok":
                return failure_result(status, MSG_UNSAFE_REDIRECT)
            request = request.redirected_from
        if self._verdict(page.url) != "ok":
            return failure_result(status, MSG_UNSAFE_REDIRECT)
        if status >= 400:
            return failure_result(status, f"De server gaf status {status}.")

        if not deadline.expired():
            try:
                page.wait_for_load_state("networkidle", timeout=deadline.left_ms(NETWORK_IDLE_MS))
            except Exception:
                pass

        options = {"maxItems": MAX_ITEMS, "maxH1": MAX_H1, "maxH1Chars": MAX_H1_CHARS, "maxLinks": MAX_LINKS}
        raw = None
        for attempt in range(2):
            try:
                raw = page.evaluate(MEASURE_JS, options)
                break
            except SoftTimeLimitExceeded:
                raise
            except PlaywrightError as exc:
                # Een doorverwijzing via JavaScript vernietigt de context; één keer opnieuw na het laden.
                if attempt or "context was destroyed" not in str(exc).lower() or deadline.expired():
                    return failure_result(status, MSG_NAVIGATED)
                try:
                    page.wait_for_load_state("load", timeout=deadline.left_ms(NETWORK_IDLE_MS))
                except Exception:
                    pass
        collector.active = False
        return summarize(
            raw,
            status=status,
            final_url=page.url,
            console_errors=collector.console_errors,
            console_error_count=collector.console_error_count,
            failed_requests=collector.failed_requests,
            failed_request_count=len(collector.failed_urls),
        )


__all__ = [
    "BLOCKED_HOSTS",
    "BLOCKED_RESOURCE_TYPES",
    "BLOCKED_URL_PREFIXES",
    "RenderSession",
    "blocked_request",
    "failure_result",
    "summarize",
]
