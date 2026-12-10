"""AI-vindbaarheidschecks: robots.txt voor AI-bots, llms.txt, schema, SSR.

Daarnaast een paar sitebrede controles van Techniek en Performance die net als deze checks één
keer per site draaien (`site_checks`): bereikbaarheid, syntax en redirects van robots.txt,
http naar https, en de responstijd voor AI-crawlers. Ze worden ook actiepunten `ai_<sleutel>`.
"""
from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx
from celery.exceptions import SoftTimeLimitExceeded

from app.core.url_guard import is_safe_external_url
from app.features.launch_checklist.services import bot_access, golive_probes
from app.features.launch_checklist.services.discovery import (
    USER_AGENT,
    clean_url,
    get_with_fallback,
    root_domain_of,
    url_key,
)
from app.features.launch_checklist.services.inventory import PageRecord
from app.features.launch_checklist.services.robots_rules import parse_robots

logger = logging.getLogger(__name__)

AI_BOTS: list[tuple[str, str]] = [
    ("GPTBot", "OpenAI (training)"),
    ("OAI-SearchBot", "ChatGPT Search"),
    ("ChatGPT-User", "ChatGPT (live browsen)"),
    ("ClaudeBot", "Anthropic (training)"),
    ("Claude-SearchBot", "Claude Search"),
    ("Claude-User", "Claude (live browsen)"),
    ("PerplexityBot", "Perplexity"),
    ("Google-Extended", "Google Gemini / AI"),
    ("Applebot-Extended", "Apple Intelligence"),
    ("CCBot", "Common Crawl"),
    ("Bingbot", "Bing / Copilot"),
    ("Googlebot", "Google Search"),
]
# Bots die zoek-/antwoordverkeer opleveren; blokkeren is een echt probleem.
SEARCH_BOTS = {"OAI-SearchBot", "ChatGPT-User", "Claude-SearchBot", "Claude-User", "PerplexityBot", "Bingbot", "Googlebot"}
ORG_SCHEMA_TYPES = {"Organization", "LocalBusiness", "Corporation", "ProfessionalService", "Store", "Restaurant"}
SSR_MIN_WORDS = 150
# Zoekmachines waarvoor we per pagina de robots.txt-regels toetsen (fase 1-regel robots_blocked_in_sitemap).
PAGE_ROBOTS_BOTS = ("Googlebot", "Bingbot")
# Hoeveel geblokkeerde pagina's we bewaren (sitemap-pagina's eerst).
MAX_ROBOTS_PAGES = 200
# Gelijksoortige AI-bots (A2.2): blokkeert robots.txt er een deel van, dan is het beleid inconsistent.
BOT_GROUPS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("training", "trainingsbots", ("GPTBot", "ClaudeBot", "Google-Extended", "Applebot-Extended", "CCBot")),
    ("search", "AI-zoekbots", ("OAI-SearchBot", "Claude-SearchBot", "PerplexityBot")),
    ("user", "live-browsebots", ("ChatGPT-User", "Claude-User")),
)
# Checks die niet in de score tellen: ze kwamen er later bij, en fase 4 vergelijkt de score
# tussen scans (een nieuwe waarschuwing zou anders als achteruitgang verschijnen).
UNSCORED_CHECKS = frozenset({
    "bots_inconsistent", "llms_txt_content",
    # Ronde 3: sitebrede controles van Techniek en Performance (`site_checks`).
    "robots_unreachable", "robots_syntax", "robots_redirects", "http_redirect", "bot_response_time",
})
# T13.3: meer redirects dan dit voor robots.txt is te veel (Google volgt er hooguit vijf).
ROBOTS_MAX_REDIRECTS = 5
# T13.2: velden die zoekmachines in robots.txt kennen. content-signal zet Cloudflare er standaard
# in (beheerde robots.txt); dat is geen fout van de klant.
ROBOTS_FIELDS = frozenset({
    "user-agent", "allow", "disallow", "sitemap", "crawl-delay", "host", "clean-param", "content-signal",
})
MAX_SYNTAX_PROBLEMS = 20
# P1.2: een AI-bot wacht te lang op de eerste byte bij meer dan BOT_SLOW_TTFB_MS, of bij meer dan
# BOT_SLOW_FACTOR keer de browser (en dan minstens BOT_SLOW_MIN_EXTRA_MS langer: tussen 40 en
# 90 ms zit alleen meetruis).
BOT_SLOW_TTFB_MS = 800
BOT_SLOW_FACTOR = 2
BOT_SLOW_MIN_EXTRA_MS = 200
_MD_HEADING = re.compile(r"^#\s+\S", re.MULTILINE)
_MD_LINK = re.compile(r"\[[^\]]*\]\(\s*[^)\s]+[^)]*\)")
_BARE_URL = re.compile(r"https?://\S+")


def _check(key: str, label: str, status: str, message: str, details: Any = None) -> dict[str, Any]:
    return {"key": key, "label": label, "status": status, "message": message, "details": details}


def _fetch_text(url: str) -> tuple[int | None, str, str]:
    """(status, content-type, tekst); status None = niet opgehaald (netwerkfout)."""
    if not is_safe_external_url(url):
        return None, "", ""
    try:
        resp = get_with_fallback(
            httpx.get, url, follow_redirects=True, timeout=15.0, headers={"User-Agent": USER_AGENT}
        )
    except httpx.HTTPError:
        return None, "", ""
    return resp.status_code, resp.headers.get("content-type", ""), resp.text[:100_000]


def robots_blocked_pages(robots_txt: str | None, records: list[PageRecord]) -> dict[str, Any] | None:
    """Pagina's die Googlebot of Bingbot volgens robots.txt niet mag ophalen.

    Gebruikt de matcher van Google (langste regel wint, `*` en `$`), niet
    RobotFileParser. Alleen geblokkeerde pagina's, sitemap-pagina's eerst, met
    het totaal erbij. None zonder (opgehaalde) robots.txt: dan is er niets te toetsen.
    """
    if robots_txt is None:
        return None
    rules = parse_robots(robots_txt)
    blocked: list[dict[str, Any]] = []
    for record in sorted(records, key=lambda r: not r.in_sitemap):
        decisions = [(bot, *rules.check(bot, record.url)) for bot in PAGE_ROBOTS_BOTS]
        denied = [(bot, line) for bot, allowed, line in decisions if not allowed]
        if denied:
            blocked.append({
                "url": record.url,
                "blocked_for": [bot for bot, _ in denied],
                "rule": denied[0][1],
            })
    return {"total": len(blocked), "pages": blocked[:MAX_ROBOTS_PAGES]}


def bots_consistency_check(bots: list[dict[str, Any]]) -> dict[str, Any]:
    """A2.2: krijgen gelijksoortige AI-bots dezelfde toegang (bv. GPTBot dicht maar ClaudeBot open)?"""
    allowed = {b["bot"]: b["allowed"] for b in bots}
    mixed: list[dict[str, Any]] = []
    for group, label, members in BOT_GROUPS:
        known = [bot for bot in members if bot in allowed]
        blocked = [bot for bot in known if not allowed[bot]]
        if blocked and len(blocked) < len(known):
            mixed.append({"group": group, "label": label, "blocked": blocked,
                          "allowed": [bot for bot in known if allowed[bot]]})
    if not mixed:
        return _check(
            "bots_inconsistent", "Beleid voor AI-bots", "ok",
            "Gelijksoortige AI-bots krijgen dezelfde toegang in robots.txt.",
        )
    parts = [f"{row['label']}: {', '.join(row['blocked'])} geblokkeerd, {', '.join(row['allowed'])} toegelaten"
             for row in mixed]
    return _check(
        "bots_inconsistent", "Beleid voor AI-bots", "warning",
        f"robots.txt behandelt gelijksoortige AI-bots verschillend ({'; '.join(parts)}).",
        {"groups": mixed},
    )


def llms_txt_content_check(body: str) -> dict[str, Any]:
    """A4.2: heeft llms.txt een Markdown-kop (`# Naam`) en minstens één link?"""
    has_heading = bool(_MD_HEADING.search(body))
    link_count = len(_MD_LINK.findall(body)) or len(_BARE_URL.findall(body))
    details = {"has_heading": has_heading, "link_count": link_count}
    problems = []
    if not has_heading:
        problems.append("geen Markdown-kop (# Naam)")
    if not link_count:
        problems.append("geen enkele link")
    if problems:
        return _check(
            "llms_txt_content", "Inhoud van llms.txt", "warning",
            f"llms.txt heeft {' en '.join(problems)}; AI-assistenten halen er zo weinig uit.",
            details,
        )
    return _check(
        "llms_txt_content", "Inhoud van llms.txt", "ok",
        f"llms.txt heeft een kop en {link_count} link(s).", details,
    )


# --- sitebrede controles van Techniek en Performance (ronde 3) ----------------------

def follow_redirects(client: httpx.Client, url: str, *, max_redirects: int = ROBOTS_MAX_REDIRECTS) -> dict[str, Any]:
    """Volg redirects met de hand (client zonder follow_redirects), tot één stap voorbij `max_redirects`.

    Stopt bij een lus (een URL komt terug). Hooguit `max_redirects + 2` verzoeken.
    Geeft {chain: [{url, status, location}], final_url, status, content_type, error, loop, too_many}.
    """
    result: dict[str, Any] = {"chain": [], "final_url": None, "status": None, "content_type": None,
                              "error": None, "loop": False, "too_many": False}
    current, seen = url, {url}
    while True:
        if not is_safe_external_url(current):
            result["error"] = "URL wijst naar een intern of ongeldig adres."
            return result
        try:
            response = client.get(current)
        except SoftTimeLimitExceeded:
            raise
        except httpx.HTTPError as exc:
            result["error"] = exc.__class__.__name__
            return result
        location = response.headers.get("location")
        target = clean_url(location, current) if response.is_redirect and location else None
        if target is None:
            result["final_url"] = str(response.url)
            result["status"] = response.status_code
            result["content_type"] = response.headers.get("content-type", "").split(";")[0].strip() or None
            return result
        result["chain"].append({"url": current, "status": response.status_code, "location": target})
        if target in seen:
            result["loop"] = True
            return result
        if len(result["chain"]) > max_redirects:
            result["too_many"] = True
            return result
        seen.add(target)
        current = target


def robots_unreachable_check(robots_status: int | None, probe: dict[str, Any] | None) -> dict[str, Any] | None:
    """T13.1: robots.txt geeft een serverfout of geen antwoord. Een 404 is `robots_txt` (ontbreekt).

    Status uit de discovery van de scan; had die geen antwoord, dan die van de eigen proef. Komt
    het door te veel redirects of een lus, dan zegt `robots_redirects` dat al (geen check hier).
    """
    probe = probe or {}
    if probe.get("loop") or probe.get("too_many"):
        return None
    status = robots_status if robots_status is not None else probe.get("status")
    label = "robots.txt bereikbaar"
    consequence = (
        " Google behandelt robots.txt dan als 'alles verboden' en kan het crawlen van de hele site "
        "stilleggen tot robots.txt weer werkt; duurt het lang, dan vallen pagina's uit de index."
    )
    if status is None:
        return _check(
            "robots_unreachable", label, "error",
            "robots.txt gaf geen antwoord (time-out of verbroken verbinding)." + consequence,
            {"status": None, "error": probe.get("error")},
        )
    # Google behandelt 429 (te veel verzoeken) als een serverfout.
    if status >= 500 or status == 429:
        return _check(
            "robots_unreachable", label, "error",
            f"robots.txt geeft een serverfout (status {status})." + consequence,
            {"status": status},
        )
    return _check("robots_unreachable", label, "ok", f"robots.txt antwoordt (status {status}).", {"status": status})


def robots_syntax_problems(robots_txt: str) -> list[dict[str, Any]]:
    """Regels in robots.txt die geen geldige richtlijn zijn: [{line, text, problem}]."""
    problems: list[dict[str, Any]] = []
    seen_user_agent = False
    for number, raw in enumerate(robots_txt.splitlines(), start=1):
        line = raw.split("#", 1)[0].strip().lstrip("﻿")
        if not line:
            continue
        if ":" not in line:
            problems.append({"line": number, "text": raw.strip()[:200], "problem": "geen dubbele punt"})
            continue
        field = line.split(":", 1)[0].strip().lower()
        if field not in ROBOTS_FIELDS:
            problems.append({"line": number, "text": raw.strip()[:200], "problem": f"onbekend veld '{field}'"})
        elif field == "user-agent":
            seen_user_agent = True
        elif field in {"allow", "disallow"} and not seen_user_agent:
            problems.append({"line": number, "text": raw.strip()[:200],
                             "problem": f"{field.capitalize()} vóór de eerste User-agent"})
    return problems


def _looks_like_html(text: str) -> bool:
    head = text.lstrip()[:500].lower()
    return head.startswith(("<!doctype html", "<html")) or "<head" in head or "<body" in head


def robots_syntax_check(
    robots_txt: str | None, robots_status: int | None, probe: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """T13.2: syntaxfouten in robots.txt, of een HTML-pagina in plaats van tekst.

    De discovery bewaart robots.txt alleen als tekst (status 200, geen HTML); status 200 zonder
    tekst betekent dus dat er HTML terugkwam. Zonder robots.txt geen check.
    """
    label = "Syntax van robots.txt"
    probe_html = (probe or {}).get("status") == 200 and "html" in ((probe or {}).get("content_type") or "")
    if (robots_txt is None and robots_status == 200) or (robots_txt is not None and _looks_like_html(robots_txt)) \
            or (robots_txt is None and robots_status is None and probe_html):
        return _check(
            "robots_syntax", label, "warning",
            "robots.txt geeft een HTML-pagina in plaats van platte tekst. Zoekmachines kunnen de regels dan "
            "niet lezen.",
            {"html": True, "problems": [], "count": 0},
        )
    if robots_txt is None:
        return None
    problems = robots_syntax_problems(robots_txt)
    if not problems:
        return _check("robots_syntax", label, "ok", "Alle regels in robots.txt zijn geldige richtlijnen.",
                      {"html": False, "problems": [], "count": 0})
    lines = ", ".join(str(p["line"]) for p in problems[:10]) + (" …" if len(problems) > 10 else "")
    return _check(
        "robots_syntax", label, "warning",
        f"robots.txt heeft {len(problems)} regel(s) die geen geldige richtlijn zijn (regel {lines}). "
        "Zoekmachines slaan die regels over, waardoor een blokkade of toestemming niet werkt zoals bedoeld.",
        {"html": False, "problems": problems[:MAX_SYNTAX_PROBLEMS], "count": len(problems)},
    )


def robots_redirects_check(probe: dict[str, Any] | None, origin: str) -> dict[str, Any] | None:
    """T13.3: robots.txt met te veel redirects of een lus (error), of naar een ander domein (warning)."""
    if not probe or (probe.get("error") and not probe.get("chain")):
        return None
    label = "Redirects van robots.txt"
    chain = probe.get("chain") or []
    details = {"hops": len(chain), "chain": chain, "final_url": probe.get("final_url")}
    if probe.get("loop"):
        return _check("robots_redirects", label, "error",
                      "robots.txt verwijst door in een kringetje (redirectloop); zoekmachines kunnen hem niet lezen.",
                      details)
    if probe.get("too_many"):
        return _check(
            "robots_redirects", label, "error",
            f"robots.txt gaat via meer dan {ROBOTS_MAX_REDIRECTS} redirects. Google volgt er hooguit "
            f"{ROBOTS_MAX_REDIRECTS} en behandelt robots.txt daarna als niet gevonden.",
            details,
        )
    final = probe.get("final_url")
    if chain and final and root_domain_of(final) != root_domain_of(origin):
        return _check(
            "robots_redirects", label, "warning",
            f"robots.txt verwijst door naar een ander domein ({final}). Zoekmachines gebruiken dan de regels "
            "van dat domein; controleer of dat de bedoeling is.",
            details,
        )
    message = f"robots.txt gaat via {len(chain)} redirect(s)." if chain else "robots.txt verwijst niet door."
    return _check("robots_redirects", label, "ok", message, details)


def http_redirect_check(result: dict[str, Any] | None, host: str) -> dict[str, Any] | None:
    """T14.6: verwijst http://<host>/ door naar https? `result` uit `golive_probes.follow`."""
    if not result:
        return None
    label = "HTTP naar HTTPS"
    chain = result.get("chain") or []
    details = {"url": f"http://{host}/", "chain": chain, "final_url": result.get("final_url"),
               "final_status": result.get("final_status"), "error": result.get("error")}
    to_https = any(str(hop.get("location") or "").startswith("https://") for hop in chain)
    if to_https:
        return _check("http_redirect", label, "ok", f"http://{host}/ verwijst door naar https.", details)
    if chain:
        return _check(
            "http_redirect", label, "error",
            f"http://{host}/ verwijst door naar {result.get('final_url') or chain[-1].get('location')}, niet naar "
            "https. Bezoekers en zoekmachines blijven op een onbeveiligde verbinding.",
            details,
        )
    if result.get("final_status") is not None:
        return _check(
            "http_redirect", label, "error",
            f"http://{host}/ geeft status {result['final_status']} zonder redirect naar https. De site is zo "
            "ook onbeveiligd bereikbaar, en zoekmachines zien twee versies.",
            details,
        )
    return _check(
        "http_redirect", label, "warning",
        f"http://{host}/ gaf geen antwoord ({result.get('error') or 'onbekende fout'}). Wie het adres zonder "
        "https intypt, krijgt dan een foutmelding in plaats van de site.",
        details,
    )


def bot_response_time_check(measurement: dict[str, Any] | None) -> dict[str, Any] | None:
    """P1.2: wachten AI-crawlers veel langer op de eerste byte dan een browser?

    `measurement` uit `bot_access.measure_response_times`. Zonder browsermeting of zonder één
    bot met een tijd: geen check (dan is er niets te vergelijken).
    """
    if not measurement:
        return None
    browser = measurement.get("browser_ms")
    timed = [b for b in measurement.get("bots") or [] if isinstance(b.get("ttfb_ms"), (int, float))]
    if not isinstance(browser, (int, float)) or not timed:
        return None
    slow = [
        b for b in timed
        if b["ttfb_ms"] > BOT_SLOW_TTFB_MS
        or (b["ttfb_ms"] > BOT_SLOW_FACTOR * browser and b["ttfb_ms"] - browser >= BOT_SLOW_MIN_EXTRA_MS)
    ]
    label = "Responstijd voor AI-crawlers"
    details = {"url": measurement.get("url"), "browser_ms": browser, "bots": measurement.get("bots") or [],
               "slow": [b["bot"] for b in slow]}
    if not slow:
        worst = max(b["ttfb_ms"] for b in timed)
        return _check("bot_response_time", label, "ok",
                      f"AI-crawlers krijgen de homepage snel (hooguit {worst} ms tot de eerste byte, browser "
                      f"{browser} ms).", details)
    parts = ", ".join(f"{b['bot']} {b['ttfb_ms']} ms" for b in slow)
    return _check(
        "bot_response_time", label, "warning",
        f"AI-crawlers wachten lang op de homepage ({parts}; een browser {browser} ms). Trage crawlers halen "
        f"minder pagina's op en geven het soms op; doel: hooguit {BOT_SLOW_TTFB_MS} ms tot de eerste byte.",
        details,
    )


def _guarded(name: str, run: Any) -> Any:
    """Een proef die mislukt, mag de scan niet laten vallen: dan geen check."""
    try:
        return run()
    except SoftTimeLimitExceeded:
        raise
    except Exception as exc:  # noqa: BLE001 - proeven zijn een verrijking
        logger.warning("Sitebrede proef %s mislukt: %s", name, exc)
        return None


def site_checks(
    base_url: str,
    *,
    robots_txt: str | None,
    robots_status: int | None,
    home_url: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> list[dict[str, Any]]:
    """Sitebrede controles van Techniek (T13.1–T13.3, T14.6) en Performance (P1.2).

    Hooguit een stuk of vijftien verzoeken: robots.txt met de redirects stap voor stap (≤ 7),
    http://<host>/ (meestal 2) en de responstijd van de homepage (5). `transport`: voor tests.
    """
    parsed = urlparse(base_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    host = (parsed.hostname or "").lower()
    with golive_probes.new_client(transport) as client:
        probe = _guarded("robots.txt", lambda: follow_redirects(client, f"{origin}/robots.txt"))
        http = _guarded("http", lambda: golive_probes.follow(client, f"http://{host}/")) if host else None
    timing = _guarded(
        "responstijd", lambda: bot_access.measure_response_times(home_url or f"{origin}/", transport=transport)
    )
    checks = [
        robots_unreachable_check(robots_status, probe),
        robots_syntax_check(robots_txt, robots_status, probe),
        robots_redirects_check(probe, origin),
        http_redirect_check(http, host) if host else None,
        bot_response_time_check(timing),
    ]
    return [check for check in checks if check is not None]


def _home_url(origin: str, records: list[PageRecord]) -> str:
    """Eind-URL van de homepage uit de crawl (zonder redirect te meten), anders <origin>/."""
    for record in records:
        if url_key(record.url) == url_key(origin + "/") and record.final_status == 200 and record.final_url:
            return record.final_url
    return origin + "/"


def run_ai_checks(
    *,
    base_url: str,
    robots_txt: str | None,
    robots_status: int | None,
    sitemaps: list[str],
    records: list[PageRecord],
) -> dict[str, Any]:
    parsed = urlparse(base_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    checks: list[dict[str, Any]] = []

    # robots.txt
    # Zonder statuscode is robots.txt niet opgehaald (netwerkfout of time-out): dan
    # weten we niet of hij ontbreekt. De statussen blijven gelijk aan 'ontbreekt',
    # want fase 4 vergelijkt de score tussen scans; alleen de meldingen verschillen.
    robots_unreachable = robots_txt is None and robots_status is None
    bots: list[dict[str, Any]] = []
    if robots_txt is None:
        if robots_unreachable:
            checks.append(_check(
                "robots_txt", "robots.txt", "warning",
                "robots.txt kon niet worden opgehaald (geen antwoord van de server); "
                "niet gecontroleerd of hij aanwezig is.",
                {"fetched": False},
            ))
        else:
            checks.append(_check(
                "robots_txt", "robots.txt", "warning",
                "Geen robots.txt gevonden" + (f" (status {robots_status})." if robots_status else "."),
            ))
        bots = [{"bot": b, "label": label, "allowed": True} for b, label in AI_BOTS]
    else:
        rp = RobotFileParser()
        rp.parse(robots_txt.splitlines())
        for bot, label in AI_BOTS:
            bots.append({"bot": bot, "label": label, "allowed": rp.can_fetch(bot, f"{origin}/")})
        checks.append(_check("robots_txt", "robots.txt", "ok", "robots.txt is aanwezig."))

    # Per pagina, los van de checks en de score (fase 4 vergelijkt die tussen scans).
    robots_pages = robots_blocked_pages(robots_txt, records)

    blocked = [b for b in bots if not b["allowed"]]
    blocked_search = [b["bot"] for b in blocked if b["bot"] in SEARCH_BOTS]
    if blocked_search:
        checks.append(_check(
            "ai_bots_blocked", "AI-zoekbots", "error",
            f"robots.txt blokkeert zoek-/antwoordbots: {', '.join(blocked_search)}.",
            {"blocked": blocked_search},
        ))
    elif blocked:
        checks.append(_check(
            "ai_bots_blocked", "AI-zoekbots", "warning",
            f"Alleen trainingsbots geblokkeerd: {', '.join(b['bot'] for b in blocked)}. Zoekbots hebben toegang.",
            {"blocked": [b["bot"] for b in blocked]},
        ))
    elif robots_unreachable:
        checks.append(_check(
            "ai_bots_blocked", "AI-zoekbots", "ok",
            "robots.txt kon niet worden opgehaald, dus de toegang van AI-bots is niet gecontroleerd.",
            {"fetched": False},
        ))
    else:
        checks.append(_check("ai_bots_blocked", "AI-zoekbots", "ok", "Alle AI-bots hebben toegang tot de homepage."))
    if robots_txt is not None:
        checks.append(bots_consistency_check(bots))

    # Sitemap
    declared = bool(robots_txt and "sitemap:" in robots_txt.lower())
    if not sitemaps:
        checks.append(_check("sitemap", "XML-sitemap", "error", "Geen bruikbare XML-sitemap gevonden."))
    elif not declared:
        checks.append(_check(
            "sitemap", "XML-sitemap", "warning",
            "Sitemap gevonden; robots.txt kon niet worden opgehaald, dus niet gecontroleerd of de sitemap "
            "daarin vermeld staat." if robots_unreachable else
            "Sitemap gevonden, maar niet vermeld in robots.txt.",
            {"sitemaps": sitemaps[:10]},
        ))
    else:
        checks.append(_check("sitemap", "XML-sitemap", "ok", "Sitemap staat in robots.txt.", {"sitemaps": sitemaps[:10]}))

    # llms.txt
    status, content_type, body = _fetch_text(f"{origin}/llms.txt")
    if status == 200 and "html" not in content_type.lower() and body.strip():
        checks.append(_check("llms_txt", "llms.txt", "ok", "llms.txt is aanwezig.", {"preview": body[:500]}))
        checks.append(llms_txt_content_check(body))
    elif status is None:
        # Netwerkfout: niet bekend of llms.txt ontbreekt. Status gelijk aan 'ontbreekt' (zie robots.txt).
        checks.append(_check(
            "llms_txt", "llms.txt", "warning",
            "/llms.txt kon niet worden opgehaald (geen antwoord van de server); niet gecontroleerd of hij aanwezig is.",
            {"fetched": False},
        ))
    else:
        checks.append(_check(
            "llms_txt", "llms.txt", "warning",
            "Geen llms.txt gevonden. Hiermee geef je AI-assistenten een samenvatting van de belangrijkste pagina's.",
        ))

    # Sitebrede controles van Techniek en Performance (tellen niet mee in de score).
    checks.extend(site_checks(
        base_url, robots_txt=robots_txt, robots_status=robots_status, home_url=_home_url(origin, records),
    ))

    # Schema / structured data
    html_pages = [r for r in records if r.is_html and r.final_status == 200 and not r.redirect_chain]
    if not html_pages:
        checks.append(_check(
            "page_access", "Pagina's bereikbaar", "error",
            "Geen enkele HTML-pagina kon worden opgehaald; schema- en contentchecks zijn overgeslagen.",
        ))
        return _finish(checks, bots, robots_pages)
    with_schema = [r for r in html_pages if r.schema_types]
    coverage = round(100 * len(with_schema) / len(html_pages)) if html_pages else 0
    all_types: dict[str, int] = {}
    for r in with_schema:
        for t in r.schema_types:
            all_types[t] = all_types.get(t, 0) + 1
    schema_status = "ok" if coverage >= 80 else "warning" if coverage >= 30 else "error"
    checks.append(_check(
        "schema_coverage", "Structured data", schema_status,
        f"{coverage}% van de pagina's heeft JSON-LD structured data.",
        {"coverage": coverage, "types": dict(sorted(all_types.items(), key=lambda kv: -kv[1])[:15])},
    ))

    home = next(
        (r for r in html_pages if url_key(r.final_url or r.url) == url_key(origin + "/")),
        html_pages[0],
    )
    if home is not None:
        home_types = set(home.schema_types)
        if home_types & ORG_SCHEMA_TYPES:
            checks.append(_check("org_schema", "Organisatie-schema", "ok", "Homepage bevat Organization/LocalBusiness-schema."))
        else:
            checks.append(_check(
                "org_schema", "Organisatie-schema", "warning",
                "Homepage mist Organization/LocalBusiness-schema (belangrijk voor entiteitsherkenning door AI).",
            ))
        if "WebSite" not in home_types:
            checks.append(_check("website_schema", "WebSite-schema", "warning", "Homepage mist WebSite-schema."))
        else:
            checks.append(_check("website_schema", "WebSite-schema", "ok", "WebSite-schema aanwezig."))

        words = home.word_count or 0
        if home.is_html and home.final_status == 200 and words < SSR_MIN_WORDS:
            checks.append(_check(
                "ssr_content", "Content zonder JavaScript", "warning",
                f"De homepage heeft maar {words} woorden in de ruwe HTML. Content wordt mogelijk pas met JavaScript geladen, en veel AI-crawlers voeren geen JS uit.",
                {"word_count": words},
            ))
        else:
            checks.append(_check(
                "ssr_content", "Content zonder JavaScript", "ok",
                f"Homepage heeft {words} woorden in de server-HTML.", {"word_count": words},
            ))

    return _finish(checks, bots, robots_pages)


def _finish(
    checks: list[dict[str, Any]], bots: list[dict[str, Any]], robots_pages: dict[str, Any] | None = None
) -> dict[str, Any]:
    score_map = {"ok": 1.0, "warning": 0.5, "error": 0.0}
    scored = [c for c in checks if c["key"] not in UNSCORED_CHECKS]
    score = round(100 * sum(score_map[c["status"]] for c in scored) / len(scored)) if scored else 0
    result: dict[str, Any] = {"score": score, "checks": checks, "bots": bots}
    if robots_pages is not None:
        result["robots_pages"] = robots_pages
    return result
