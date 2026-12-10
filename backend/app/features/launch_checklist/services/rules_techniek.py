"""Fase 1-regels uit het blok Techniek van de scanlijst (T-codes).

Wordt geïmporteerd door `issues.py` (na de helpers daar); importeer de regels via dat bestand.
Controles aanmelden gaat met `TYPES`, `SINCE`, `MODULE_RULES` en `MODULE_PAGE_RULES` (zie `issues.py`).

De meeste regels lezen `page.facts` (via `fact`). Ontbreekt een sleutel (scan van vóór
ronde 2 of 3, of een pagina zonder HTML), dan slaat de regel de pagina over.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Callable, Iterable
from urllib.parse import parse_qsl, unquote, urlparse

from app.db.models import LaunchScanPage
from app.features.launch_checklist.services.discovery import clean_url, root_domain_of, url_key
from app.features.launch_checklist.services.issues import (
    _INCONCLUSIVE_STATUSES,
    Issue,
    _canonical_elsewhere,
    _hreflang_entries,
    _is_indexable_html,
    _is_ok_html,
    _issue,
    _page_keys,
    fact,
    final_status,
    is_noindex,
    is_noindex_with_traffic,
    is_redirect_loop,
    is_site_wide,
    is_template_share,
    is_valid_hreflang,
    redirect_hops,
    robots_directives,
)

TYPES: dict[str, dict[str, str]] = {
    "fetch_timeout": {"label": "Pagina geeft time-out", "category": "techniek"},
    "dev_host": {"label": "Verwijzing naar een test- of ontwikkelomgeving", "category": "techniek"},
    "redirect_loop": {"label": "Redirectloop", "category": "techniek"},
    "redirect_temporary": {"label": "Tijdelijke redirect (302/307)", "category": "techniek"},
    "meta_refresh": {"label": "Meta refresh-redirect", "category": "techniek"},
    "redirect_with_traffic": {"label": "Redirect van een pagina met organisch verkeer", "category": "techniek"},
    "redirect_to_broken": {"label": "Redirect naar een kapotte pagina", "category": "techniek"},
    "canonical_multiple": {"label": "Meerdere of tegenstrijdige canonicals", "category": "techniek"},
    "canonical_protocol": {"label": "Canonical met ander protocol (http/https)", "category": "techniek"},
    "no_outlinks": {"label": "Pagina zonder uitgaande links", "category": "techniek"},
    "internal_nofollow": {"label": "Interne links met nofollow", "category": "techniek"},
    "lang_invalid": {"label": "lang-attribuut is ongeldig", "category": "techniek"},
    "lang_hreflang_mismatch": {"label": "lang-attribuut komt niet overeen met hreflang", "category": "techniek"},
    "hreflang_no_self": {"label": "hreflang zonder verwijzing naar de pagina zelf", "category": "techniek"},
    "hreflang_conflict": {
        "label": "Meerdere pagina's voor dezelfde taal, of één pagina voor meerdere talen", "category": "techniek",
    },
    "hreflang_no_x_default": {"label": "x-default ontbreekt in hreflang", "category": "techniek"},
    "header_hsts_missing": {"label": "HSTS-header ontbreekt", "category": "techniek"},
    "header_xcto_missing": {"label": "X-Content-Type-Options-header ontbreekt", "category": "techniek"},
    "header_xfo_missing": {"label": "X-Frame-Options-header ontbreekt", "category": "techniek"},
    "header_csp_missing": {"label": "Content-Security-Policy-header ontbreekt", "category": "techniek"},
    "header_referrer_policy": {"label": "Referrer-Policy ontbreekt of is zwak", "category": "techniek"},
    "unsafe_blank_links": {"label": "Externe links in een nieuw tabblad zonder noopener", "category": "techniek"},
    "insecure_form": {"label": "Formulier verstuurt via HTTP", "category": "techniek"},
    "noindex_page": {"label": "Noindex-pagina", "category": "techniek"},
    "noindex_with_traffic": {"label": "Noindex-pagina krijgt organisch verkeer", "category": "techniek"},
    "nofollow_page": {"label": "Nofollow-pagina", "category": "techniek"},
    "noindex_nofollow": {"label": "Noindex en nofollow tegelijk", "category": "techniek"},
    "url_double_slash": {"label": "Dubbele slash in de URL", "category": "techniek"},
    "url_many_params": {"label": "Meer dan drie parameters in de URL", "category": "techniek"},
    "url_characters": {
        "label": "Hoofdletters, underscores, spaties of bijzondere tekens in de URL", "category": "techniek",
    },
    "url_too_long": {"label": "URL langer dan 115 tekens", "category": "techniek"},
    "url_search_tracking": {"label": "Interne zoekpagina of tracking-parameter in de URL", "category": "techniek"},
}
SINCE: dict[str, int] = {issue_type: 4 for issue_type in TYPES}

# Ronde 3 (regelset 5). broken_links_5xx staat in issues.py: die komt uit `rule_links_and_speed`.
TYPES_ROUND_3: dict[str, dict[str, str]] = {
    "canonical_target_broken": {"label": "Canonical wijst naar 4xx, 5xx of redirect", "category": "techniek"},
    "canonical_target_not_canonical": {"label": "Canonical wijst naar een niet-canonieke pagina", "category": "techniek"},
    "links_to_redirect": {"label": "Interne link naar een redirect", "category": "techniek"},
    "hreflang_not_crawled": {"label": "Hreflang-groep niet volledig gecrawld", "category": "techniek"},
    "broken_anchor": {"label": "Link naar een anker dat niet bestaat", "category": "techniek"},
    "js_broken": {"label": "JavaScript-bestand geeft een fout", "category": "techniek"},
    "css_broken": {"label": "CSS-bestand kapot, redirect of te groot", "category": "techniek"},
    "image_broken": {"label": "Afbeelding kapot of redirect", "category": "techniek"},
    "mixed_content": {"label": "Resource via HTTP op een HTTPS-pagina", "category": "techniek"},
}
TYPES.update(TYPES_ROUND_3)
SINCE.update({issue_type: 5 for issue_type in TYPES_ROUND_3})

# Zoveel voorbeelden (pagina's, links, URL's) gaan mee in de details.
MAX_EXAMPLES = 20
URL_MAX_LENGTH = 115
URL_MAX_PARAMS = 3
# Interne zoekpagina's en tracking-parameters (T16.5).
TRACKING_PARAMS = frozenset({"gclid", "fbclid"})
TRACKING_PREFIXES = ("utm_",)
SEARCH_PARAMS = frozenset({"s"})
_SEARCH_PATH = re.compile(r"/search(?:/|$)", re.IGNORECASE)
# Toegestaan in een pad zonder melding (T16.3): kleine letters, cijfers, - . / ~
_URL_SAFE_PATH = re.compile(r"[a-z0-9\-./~]")
TEMPORARY_REDIRECTS = frozenset({302, 307})
WEAK_REFERRER_POLICIES = frozenset({"unsafe-url", "no-referrer-when-downgrade"})


# --- hulpfuncties ---------------------------------------------------------

def _paths(pages: list[LaunchScanPage]) -> list[str]:
    return [p.url for p in pages[:MAX_EXAMPLES]]


def _str_list(value: Any) -> list[str] | None:
    """Lijst met unieke, niet-lege teksten; None als het geen lijst is (niet gecontroleerd)."""
    if not isinstance(value, list):
        return None
    out: list[str] = []
    for item in value:
        text = str(item or "").strip()
        if text and text not in out:
            out.append(text)
    return out


def _split_template(
    checked: list[tuple[LaunchScanPage, list[str]]],
) -> tuple[dict[str, list[LaunchScanPage]], set[str]]:
    """(pagina's per waarde, waarden die zo vaak terugkomen dat ze uit het sjabloon komen)."""
    on_pages: dict[str, list[LaunchScanPage]] = defaultdict(list)
    for p, values in checked:
        for value in values:
            on_pages[value].append(p)
    template = {value for value, found in on_pages.items() if is_site_wide(len(found), len(checked))}
    return on_pages, template


def _canonical_target(href: str, base: str) -> tuple[str, str] | None:
    """(protocol, url_key) van een canonical, voor het vergelijken van doelen."""
    absolute = clean_url(href, base)
    if not absolute:
        return None
    return urlparse(absolute).scheme.lower(), url_key(absolute)


# --- bereikbaarheid en redirects -------------------------------------------
# fetch_timeout en redirect_to_broken zitten in `rule_status` (issues.py): die vervangen
# daar fetch_error en status_4xx/status_5xx.

def _host(ref: str) -> str:
    parsed = urlparse(ref if "//" in ref else f"//{ref}")
    return (parsed.hostname or ref).lower()


def rule_dev_host(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """T1.4: links of bestanden van een test- of ontwikkelomgeving (`facts["dev_refs"]`).

    Sjabloonregel per host: staat dezelfde host op veel pagina's, dan één sitebreed punt.
    """
    checked: list[tuple[LaunchScanPage, list[str]]] = []
    refs_by_host: dict[str, list[str]] = defaultdict(list)
    for p in pages:
        refs = _str_list(fact(p, "dev_refs")) if _is_ok_html(p) else None
        if refs is None:
            continue
        hosts: list[str] = []
        for ref in refs:
            host = _host(ref)
            if host not in hosts:
                hosts.append(host)
            if ref not in refs_by_host[host]:
                refs_by_host[host].append(ref)
        checked.append((p, hosts))
    if not checked:
        return
    on_pages, template = _split_template(checked)
    recommendation = (
        "Vervang de verwijzingen door de live-URL's (zoek-en-vervang in de database, bijv. met Better Search "
        "Replace) en controleer thema- en plugininstellingen op het oude adres."
    )
    for host in sorted(template):
        found = on_pages[host]
        yield _issue(
            "dev_host", "middel", page=None,
            title=f"Verwijzing naar testomgeving {host} op {len(found)} pagina's",
            description=(
                f"Op {len(found)} van de {len(checked)} pagina's staan links of bestanden van {host}, "
                "waarschijnlijk in het sjabloon. Die werken voor bezoekers niet of tonen een oude versie."
            ),
            recommendation=recommendation,
            details={"host": host, "refs": refs_by_host[host][:MAX_EXAMPLES], "page_count": len(found),
                     "pages": _paths(found)},
        )
    for p, hosts in checked:
        own = [host for host in hosts if host not in template]
        if not own:
            continue
        refs = [ref for ref in _str_list(fact(p, "dev_refs")) or [] if _host(ref) in own]
        yield _issue(
            "dev_host", "middel", page=p,
            title=f"Verwijzing naar testomgeving ({', '.join(own)}) op {p.path}",
            description=(
                f"De pagina linkt naar of laadt bestanden van {', '.join(own)}: een test- of ontwikkelomgeving. "
                "Die werkt voor bezoekers niet of toont een oude versie."
            ),
            recommendation=recommendation,
            details={"hosts": own, "refs": refs[:MAX_EXAMPLES]},
        )


def rule_redirect_details(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """T3.2 redirectlus, T12.1 tijdelijke redirect en T12.3 redirect met organisch verkeer.

    Een lus wint van de andere twee (en van redirect_chain, zie `rule_redirects`). Eindigt de
    keten op een fout, dan is dat redirect_to_broken (`rule_status`) en geen redirect_with_traffic.
    """
    for p in pages:
        hops = [h for h in (p.redirect_chain or []) if isinstance(h, dict) and not h.get("final")]
        loop = is_redirect_loop(p)
        if not hops and not loop:
            continue
        if loop:
            yield _issue(
                "redirect_loop", "hoog", page=p,
                title=f"Redirectloop op {p.path}",
                description=(
                    "De URL stuurt door in een kringetje (of via zoveel stappen dat de crawler is gestopt). "
                    "Bezoekers en zoekmachines komen nooit op een pagina uit."
                ),
                recommendation="Laat de redirect in één stap naar de juiste eind-URL wijzen en haal de tegenstrijdige regel weg.",
                details={"chain": p.redirect_chain, "error": p.error},
            )
            continue
        temporary = [{"url": h.get("url"), "status": h.get("status")} for h in hops
                     if h.get("status") in TEMPORARY_REDIRECTS]
        if temporary:
            statuses = "/".join(sorted({str(h["status"]) for h in temporary}))
            yield _issue(
                "redirect_temporary", "laag", page=p,
                title=f"Tijdelijke redirect ({statuses}) op {p.path}",
                description=(
                    f"De URL verwijst tijdelijk ({statuses}) door naar {p.final_url}. Zoekmachines houden dan de "
                    "oude URL in de index en geven de linkwaarde niet volledig door."
                ),
                recommendation="Maak er een permanente redirect (301 of 308) van als de verhuizing blijvend is.",
                details={"redirects": temporary, "final_url": p.final_url},
            )
        status = final_status(p)
        traffic = getattr(p, "org_traffic", None) or 0
        if traffic > 0 and status is not None and status < 400:
            yield _issue(
                "redirect_with_traffic", "middel", page=p,
                title=f"Redirect van een pagina met organisch verkeer: {p.path}",
                description=(
                    f"Volgens Ahrefs trok deze URL circa {traffic} organische bezoeken per maand, maar hij "
                    f"verwijst nu door naar {p.final_url}. Past de doelpagina niet goed, dan zakt dat verkeer weg."
                ),
                recommendation=(
                    "Controleer of de doelpagina dezelfde zoekvraag beantwoordt, en laat interne links "
                    "direct naar de eind-URL wijzen."
                ),
                details={"org_traffic": traffic, "final_url": p.final_url, "hops": redirect_hops(p)},
            )


def rule_meta_refresh(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """T12.2: <meta http-equiv="refresh"> met een URL (`facts["meta_refresh"]`)."""
    for p in pages:
        if not _is_ok_html(p):
            continue
        value = fact(p, "meta_refresh")
        if not isinstance(value, str) or not value.strip():
            continue
        yield _issue(
            "meta_refresh", "middel", page=p,
            title=f"Meta refresh-redirect op {p.path}",
            description=(
                f"De pagina stuurt bezoekers door met een meta refresh (\"{value.strip()}\"). Zoekmachines zien "
                "dat niet altijd als redirect, en bezoekers zien eerst even de oude pagina."
            ),
            recommendation="Vervang de meta refresh door een 301-redirect op de server.",
            details={"meta_refresh": value.strip()},
        )


# --- canonical, links, taal --------------------------------------------------

def rule_canonical_conflicts(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """T5.4 meerdere of tegenstrijdige canonicals en T5.5 canonical met ander protocol.

    T5.5 is meestal een instelling (site-adres op http): op een groot deel van de site één
    sitebreed punt.
    """
    protocol: list[tuple[LaunchScanPage, str]] = []
    with_canonical = 0
    for p in pages:
        if not _is_ok_html(p):
            continue
        base = p.final_url or p.url
        canonicals = _str_list(fact(p, "canonicals")) or []
        count = fact(p, "canonical_count", 0)
        header = fact(p, "header_canonical")
        header = header.strip() if isinstance(header, str) and header.strip() else None
        targets = {t for t in (_canonical_target(c, base) for c in canonicals) if t}
        tag_target = _canonical_target(p.canonical, base) if p.canonical else None
        header_target = _canonical_target(header, base) if header else None
        reasons: list[str] = []
        if isinstance(count, int) and count > 1 and len(targets) > 1:
            reasons.append(f"{count} canonical-tags met verschillende URL's")
        if header_target and tag_target and header_target != tag_target:
            reasons.append("de canonical in de HTTP-header wijst ergens anders heen dan de tag")
        if reasons:
            yield _issue(
                "canonical_multiple", "middel", page=p,
                title=f"Meerdere of tegenstrijdige canonicals op {p.path}",
                description=(
                    f"De pagina heeft {' en '.join(reasons)}. Google negeert tegenstrijdige canonicals en kiest "
                    "dan zelf een hoofdversie."
                ),
                recommendation=(
                    "Laat maar één bron een canonical zetten (meestal het SEO-plugin) en schakel de andere "
                    "(thema, tweede plugin, server-header) uit."
                ),
                details={"canonical_count": count, "canonicals": canonicals[:MAX_EXAMPLES],
                         "canonical": p.canonical, "header_canonical": header},
            )
        if tag_target is None:
            continue
        with_canonical += 1
        own_scheme = urlparse(base).scheme.lower()
        if tag_target[1] == url_key(base) and tag_target[0] != own_scheme:
            protocol.append((p, clean_url(p.canonical, base) or p.canonical))

    description = (
        "De canonical wijst naar dezelfde pagina, maar met {other} in plaats van {own}. Zoekmachines zien "
        "dat als een andere URL en krijgen tegenstrijdige signalen."
    )
    recommendation = (
        "Zet het site-adres (WordPress: Instellingen > Algemeen) en het SEO-plugin op https, zodat de "
        "canonical hetzelfde protocol heeft als de pagina."
    )
    if is_template_share(len(protocol), with_canonical):
        p0, canonical0 = protocol[0]
        yield _issue(
            "canonical_protocol", "middel", page=None,
            title=f"Canonical met ander protocol op {len(protocol)} van de {with_canonical} pagina's",
            description=description.format(other=urlparse(canonical0).scheme,
                                           own=urlparse(p0.final_url or p0.url).scheme),
            recommendation=recommendation,
            details={"page_count": len(protocol), "total": with_canonical,
                     "pages": [p.url for p, _ in protocol[:MAX_EXAMPLES]]},
        )
        return
    for p, canonical in protocol:
        yield _issue(
            "canonical_protocol", "middel", page=p,
            title=f"Canonical met ander protocol op {p.path}",
            description=description.format(other=urlparse(canonical).scheme,
                                           own=urlparse(p.final_url or p.url).scheme),
            recommendation=recommendation,
            details={"canonical": canonical, "page_url": p.final_url or p.url},
        )


def rule_no_outlinks(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """T6.4: indexeerbare pagina zonder interne en externe links."""
    for p in pages:
        if not _is_indexable_html(p):
            continue
        internal = getattr(p, "internal_links", None)
        external = getattr(p, "external_links", None)
        if internal is None or external is None or internal or external:
            continue
        yield _issue(
            "no_outlinks", "laag", page=p,
            title=f"Pagina zonder uitgaande links: {p.path}",
            description=(
                "In de HTML van de pagina staan geen links naar andere pagina's. Zoekmachines kunnen vanaf hier "
                "niet verder, en als de links pas met JavaScript verschijnen, zien veel crawlers ze niet."
            ),
            recommendation="Zorg dat menu en inhoud gewone <a href>-links in de HTML hebben en link naar verwante pagina's.",
            details={"internal_links": internal, "external_links": external},
        )


def _template_link_hits(
    pages: list[LaunchScanPage], *, count_key: str | None, list_key: str,
) -> tuple[dict[str, Any] | None, list[tuple[LaunchScanPage, int, list[str]]]]:
    """Links/formulieren per pagina met sjabloonregel per URL.

    `facts[count_key]` is het aantal op de pagina, `facts[list_key]` de (begrensde) lijst. Een URL die
    op een groot deel van de pagina's staat (menu, voet), wordt één sitebreed punt; per pagina blijft
    over wat niet uit het sjabloon komt. Geeft (details van het sitebrede punt of None,
    [(pagina, aantal, eigen URL's)]).
    """
    checked: list[tuple[LaunchScanPage, list[str]]] = []
    counts: dict[Any, int] = {}
    for p in pages:
        if not _is_ok_html(p):
            continue
        values = _str_list(fact(p, list_key))
        count = fact(p, count_key) if count_key else None
        if values is None and not isinstance(count, int):
            continue
        values = values or []
        counts[p.id] = count if isinstance(count, int) else len(values)
        checked.append((p, values))
    if not checked:
        return None, []
    on_pages, template = _split_template(checked)
    site: dict[str, Any] | None = None
    if template:
        found = {p.id: p for value in template for p in on_pages[value]}
        values = sorted(template)
        site = {"links": values[:MAX_EXAMPLES], "link_count": len(values), "page_count": len(found),
                "total": len(checked), "pages": _paths(list(found.values()))}
    per_page: list[tuple[LaunchScanPage, int, list[str]]] = []
    for p, values in checked:
        own = [value for value in values if value not in template]
        count = counts[p.id] - (len(values) - len(own))
        if count > 0:
            per_page.append((p, count, own))
    return site, per_page


def rule_internal_nofollow(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """T6.5: interne links met rel="nofollow" (`facts["nofollow_internal"]`)."""
    site, per_page = _template_link_hits(pages, count_key="nofollow_internal_count", list_key="nofollow_internal")
    description = (
        "Interne links met rel=\"nofollow\" geven geen linkwaarde door aan je eigen pagina's, en "
        "zoekmachines volgen ze mogelijk niet."
    )
    recommendation = "Haal rel=\"nofollow\" weg bij links naar je eigen pagina's (vaak een thema- of menu-instelling)."
    if site:
        yield _issue(
            "internal_nofollow", "laag", page=None,
            title=f"{site['link_count']} interne link(s) met nofollow op {site['page_count']} pagina's (sjabloon)",
            description=description, recommendation=recommendation, details=site,
        )
    for p, count, own in per_page:
        yield _issue(
            "internal_nofollow", "laag", page=p,
            title=f"{count} interne link(s) met nofollow op {p.path}",
            description=description, recommendation=recommendation,
            details={"count": count, "links": own[:MAX_EXAMPLES]},
        )


def _language(code: str) -> str:
    return code.strip().lower().replace("_", "-").split("-")[0]


def _valid_lang(value: str) -> bool:
    return value.strip().lower() != "x-default" and is_valid_hreflang(value)


def rule_lang_invalid(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """T9.2: lang-attribuut gevuld maar geen geldige taalcode; sitebreed zoals lang_missing."""
    invalid = [p for p in pages if _is_indexable_html(p) and (p.lang or "").strip() and not _valid_lang(p.lang)]
    if not invalid:
        return
    values = sorted({p.lang.strip() for p in invalid})
    yield _issue(
        "lang_invalid", "laag", page=None,
        title=f"Ongeldig lang-attribuut op {len(invalid)} pagina('s)",
        description=(
            f"Het <html>-element heeft een lang-attribuut dat geen geldige taalcode is "
            f"({', '.join(values[:5])}). Browsers, schermlezers en zoekmachines herkennen de taal dan niet."
        ),
        recommendation="Gebruik een geldige code met een koppelteken, bijv. <html lang=\"nl\"> of <html lang=\"nl-NL\">.",
        details={"values": values[:10], "urls": [p.url for p in invalid[:50]]},
    )


def rule_lang_hreflang_mismatch(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """T9.3: de taal van `lang` wijkt af van de hreflang die naar de pagina zelf wijst."""
    for p in pages:
        if not _is_ok_html(p) or not p.hreflang or not (p.lang or "").strip() or not _valid_lang(p.lang):
            continue
        own = _page_keys(p)
        self_codes = [
            code for code, _href, absolute in _hreflang_entries(p)
            if absolute and url_key(absolute) in own and _valid_lang(code)
        ]
        if not self_codes or _language(p.lang) in {_language(code) for code in self_codes}:
            continue
        yield _issue(
            "lang_hreflang_mismatch", "laag", page=p,
            title=f"lang-attribuut ({p.lang}) komt niet overeen met hreflang op {p.path}",
            description=(
                f"Het <html>-element zegt dat de pagina in het '{p.lang}' is, maar de hreflang naar deze "
                f"pagina noemt {', '.join(self_codes)}. Zoekmachines krijgen zo tegenstrijdige signalen over de taal."
            ),
            recommendation="Zorg dat het lang-attribuut en de hreflang naar de pagina zelf dezelfde taal aangeven.",
            details={"lang": p.lang, "hreflang": self_codes},
        )


# --- beveiliging ------------------------------------------------------------

def _header(headers: dict[str, Any], name: str) -> str:
    return str(headers.get(name) or "").strip()


def _referrer_problem(headers: dict[str, Any]) -> str | None:
    """None = in orde; anders de zwakke waarde, of "" als de header ontbreekt."""
    value = _header(headers, "referrer-policy").lower()
    if not value:
        return ""
    # Bij meerdere waarden (terugval voor oude browsers) geldt de laatste die de browser kent.
    effective = [v.strip() for v in value.split(",") if v.strip()][-1]
    return effective if effective in WEAK_REFERRER_POLICIES else None


# (type, ernst, label in de tekst, alleen https?, probleem(headers) -> None of waarde, beschrijving, advies)
_HEADER_CHECKS: tuple[tuple[str, str, str, bool, Callable[[dict[str, Any]], str | None], str, str], ...] = (
    ("header_hsts_missing", "middel", "Strict-Transport-Security (HSTS)", True,
        lambda h: None if _header(h, "strict-transport-security") else "",
        "Zonder HSTS kan een browser de eerste keer nog via http verbinden; daar kan verkeer onderschept worden.",
        "Zet de header Strict-Transport-Security: max-age=31536000 (via hosting, Cloudflare of een beveiligingsplugin).",
    ),
    ("header_xcto_missing", "laag", "X-Content-Type-Options", False,
        lambda h: None if _header(h, "x-content-type-options") else "",
        "Zonder X-Content-Type-Options: nosniff kan een browser bestanden als ander type uitvoeren dan bedoeld.",
        "Zet de header X-Content-Type-Options: nosniff op de server of via een beveiligingsplugin.",
    ),
    ("header_xfo_missing", "laag", "X-Frame-Options", False,
        lambda h: None if _header(h, "x-frame-options") or "frame-ancestors" in _header(h, "content-security-policy").lower() else "",
        "Zonder X-Frame-Options (of frame-ancestors in de CSP) kan een andere site de pagina in een frame tonen (clickjacking).",
        "Zet de header X-Frame-Options: SAMEORIGIN, of frame-ancestors 'self' in de Content-Security-Policy.",
    ),
    ("header_csp_missing", "laag", "Content-Security-Policy", False,
        lambda h: None if _header(h, "content-security-policy") else "",
        "Zonder Content-Security-Policy bepaalt de site niet welke scripts en bronnen mogen laden; dat beperkt de schade van ingevoegde scripts niet.",
        "Stel een Content-Security-Policy op (begin eventueel met Content-Security-Policy-Report-Only om te testen).",
    ),
    ("header_referrer_policy", "laag", "Referrer-Policy", False,
        _referrer_problem,
        "Zonder (of met een zwakke) Referrer-Policy kan het volledige adres van de pagina naar andere sites lekken.",
        "Zet de header Referrer-Policy: strict-origin-when-cross-origin.",
    ),
)


def rule_security_headers(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """T14.1–T14.5: beveiligingsheaders (`facts["headers"]`, kleine letters).

    Alleen pagina's waarvan de headers bekend zijn. Ontbreekt een header op een groot deel van de
    site (of op alle pagina's), dan is het een serverinstelling: één sitebreed punt.
    """
    checked = [p for p in pages if _is_ok_html(p) and isinstance(fact(p, "headers"), dict)]
    if not checked:
        return
    for issue_type, severity, label, https_only, problem_of, description, recommendation in _HEADER_CHECKS:
        relevant = [p for p in checked if not https_only or (p.final_url or p.url).lower().startswith("https://")]
        hits = [(p, value) for p in relevant if (value := problem_of(fact(p, "headers"))) is not None]
        if not hits:
            continue
        weak = sorted({value for _, value in hits if value})
        what = f"{label} ontbreekt of is zwak ({', '.join(weak)})" if weak else f"{label} ontbreekt"
        if is_site_wide(len(hits), len(relevant)):
            yield _issue(
                issue_type, severity, page=None,
                title=f"{what} op {len(hits)} van de {len(relevant)} pagina's",
                description=description,
                recommendation=recommendation,
                details={"header": label, "values": weak, "page_count": len(hits), "total": len(relevant),
                         "pages": [p.url for p, _ in hits[:MAX_EXAMPLES]]},
            )
            continue
        for p, value in hits:
            yield _issue(
                issue_type, severity, page=p,
                title=f"{label} {'is zwak (' + value + ')' if value else 'ontbreekt'} op {p.path}",
                description=description,
                recommendation=recommendation,
                details={"header": label, "value": value or None},
            )


def rule_unsafe_blank_links(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """T14.7: externe links met target="_blank" zonder rel="noopener"/"noreferrer"."""
    site, per_page = _template_link_hits(pages, count_key="blank_no_noopener_count", list_key="blank_no_noopener")
    description = (
        "Externe links openen in een nieuw tabblad (target=\"_blank\") zonder rel=\"noopener\". De geopende "
        "site kan dan in theorie dit tabblad omleiden. Moderne browsers vangen dit zelf af, vandaar de lage prioriteit."
    )
    recommendation = "Voeg rel=\"noopener\" (of \"noopener noreferrer\") toe aan links met target=\"_blank\"."
    if site:
        yield _issue(
            "unsafe_blank_links", "laag", page=None,
            title=f"{site['link_count']} externe link(s) in nieuw tabblad zonder noopener op {site['page_count']} pagina's (sjabloon)",
            description=description, recommendation=recommendation, details=site,
        )
    for p, count, own in per_page:
        yield _issue(
            "unsafe_blank_links", "laag", page=p,
            title=f"{count} externe link(s) in nieuw tabblad zonder noopener op {p.path}",
            description=description, recommendation=recommendation,
            details={"count": count, "links": own[:MAX_EXAMPLES]},
        )


def rule_insecure_form(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """T14.8: formulier dat via http verstuurt (`facts["insecure_forms"]`: de action-URL's).

    Een formulier zonder of met relatieve action op een http-pagina verstuurt ook via http; de
    data-kant zet die (absoluut gemaakt) in dezelfde lijst.
    """
    site, per_page = _template_link_hits(pages, count_key=None, list_key="insecure_forms")
    description = (
        "Een formulier verstuurt de ingevulde gegevens via http, onversleuteld. Browsers waarschuwen "
        "bezoekers daarvoor, en de gegevens kunnen onderweg meegelezen worden."
    )
    recommendation = "Laat het formulier naar een https-adres versturen (action-URL aanpassen, site volledig op https)."
    if site:
        yield _issue(
            "insecure_form", "hoog", page=None,
            title=f"Formulier verstuurt via HTTP op {site['page_count']} pagina's (sjabloon)",
            description=description, recommendation=recommendation, details=site,
        )
    for p, count, own in per_page:
        yield _issue(
            "insecure_form", "hoog", page=p,
            title=f"{count} formulier(en) versturen via HTTP op {p.path}",
            description=description, recommendation=recommendation,
            details={"count": count, "links": own[:MAX_EXAMPLES]},
        )


# --- indexeerbaarheid --------------------------------------------------------

def rule_robots_meta(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """T15.1–T15.3 en T15.5: noindex en nofollow via meta robots of X-Robots-Tag.

    Volgorde (één punt per pagina voor de noindex): met organisch verkeer wint
    noindex_with_traffic; noindex + nofollow is noindex_nofollow; anders noindex_page, maar
    alleen buiten de sitemap (in de sitemap is het noindex_in_sitemap).
    """
    for p in pages:
        if not _is_ok_html(p):
            continue
        directives = robots_directives(p)
        noindex = is_noindex(p)
        nofollow = bool({"nofollow", "none"} & directives)
        if not noindex and not nofollow:
            continue
        source = p.indexability_reason or "meta robots of X-Robots-Tag"
        if is_noindex_with_traffic(p):
            traffic = getattr(p, "org_traffic", None) or 0
            yield _issue(
                "noindex_with_traffic", "hoog", page=p,
                title=f"Noindex-pagina krijgt organisch verkeer: {p.path}",
                description=(
                    f"De pagina heeft noindex, maar trok volgens Ahrefs circa {traffic} organische bezoeken per "
                    "maand. Na de volgende crawl valt de pagina uit Google en verdwijnt dat verkeer."
                ),
                recommendation="Controleer of de noindex bewust is; zo niet, haal hem direct weg (SEO-plugin of thema).",
                details={"org_traffic": traffic, "nofollow": nofollow, "reason": source},
            )
        elif noindex and nofollow:
            yield _issue(
                "noindex_nofollow", "laag", page=p,
                title=f"Noindex en nofollow op {p.path}",
                description=(
                    "De pagina staat op noindex én nofollow: hij komt niet in Google en de links erop worden niet "
                    "gevolgd, dus ook de pagina's waar hij naar linkt krijgen hier geen waarde van."
                ),
                recommendation="Is de pagina bewust uitgesloten, gebruik dan alleen noindex (\"noindex, follow\").",
                details={"directives": sorted(directives), "in_sitemap": bool(p.in_sitemap)},
            )
        elif noindex and not p.in_sitemap:
            yield _issue(
                "noindex_page", "laag", page=p,
                title=f"Noindex-pagina: {p.path}",
                description=f"De pagina komt niet in Google ({source}).",
                recommendation="Controleer of dit bewust is (bedankpagina, account); zo niet, haal de noindex weg.",
                details={"reason": source},
            )
        elif nofollow and not noindex:
            yield _issue(
                "nofollow_page", "laag", page=p,
                title=f"Nofollow-pagina: {p.path}",
                description=(
                    "De pagina staat op nofollow: zoekmachines volgen de links erop niet, dus de pagina's "
                    "waar hij naar linkt krijgen hier geen waarde van."
                ),
                recommendation="Haal nofollow weg uit meta robots of de X-Robots-Tag-header, tenzij het bewust is.",
                details={"directives": sorted(directives)},
            )


# --- URL-structuur -----------------------------------------------------------

def _character_problems(path: str) -> list[str]:
    problems: list[str] = []
    if any(c.isupper() for c in path):
        problems.append("hoofdletters")
    if "_" in path:
        problems.append("underscores")
    if " " in path:
        problems.append("spaties")
    if any(not _URL_SAFE_PATH.match(c) for c in path.lower() if c not in "_ "):
        problems.append("bijzondere tekens")
    return problems


def rule_url_structure(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """T16.1–T16.5: URL-structuur, alleen op indexeerbare HTML-pagina's.

    Een zoek- of trackingparameter (T16.5) wint van 'te veel parameters' (T16.2).
    """
    for p in pages:
        if not _is_indexable_html(p):
            continue
        parsed = urlparse(p.url)
        path = unquote(parsed.path or "/")
        params = parse_qsl(parsed.query, keep_blank_values=True)
        if "//" in parsed.path:
            yield _issue(
                "url_double_slash", "laag", page=p,
                title=f"Dubbele slash in de URL: {p.path}",
                description="Het pad van de URL bevat een dubbele slash (//). Dat is vaak een fout in een link of het sjabloon en geeft dubbele URL's.",
                recommendation="Herstel de links die de dubbele slash maken en zet een 301-redirect naar de URL met één slash.",
                details={"path": parsed.path},
            )
        tracking = [key for key, _ in params
                    if key.lower() in TRACKING_PARAMS or key.lower().startswith(TRACKING_PREFIXES) or key in SEARCH_PARAMS]
        search_path = bool(_SEARCH_PATH.search(parsed.path or ""))
        if tracking or search_path:
            yield _issue(
                "url_search_tracking", "laag", page=p,
                title=f"Interne zoekpagina of tracking-parameter in de URL: {p.path}",
                description=(
                    "Deze URL is een interne zoekpagina of heeft een trackingparameter, en is toch indexeerbaar. "
                    "Zo komen dubbele of lege pagina's in de index."
                ),
                recommendation=(
                    "Zet zoekpagina's op noindex, laat URL's met trackingparameters een canonical naar de schone "
                    "URL hebben, en gebruik geen utm-parameters in interne links."
                ),
                details={"params": tracking, "search_path": search_path},
            )
        elif len(params) > URL_MAX_PARAMS:
            yield _issue(
                "url_many_params", "laag", page=p,
                title=f"{len(params)} parameters in de URL: {p.path}",
                description=f"De URL heeft {len(params)} parameters. Zulke URL's (filters, sortering) geven veel varianten van dezelfde pagina.",
                recommendation="Geef filter- en sorteervarianten een canonical naar de basispagina of sluit ze uit van indexering.",
                details={"params": len(params), "keys": [key for key, _ in params][:MAX_EXAMPLES]},
            )
        problems = _character_problems(path)
        if problems:
            yield _issue(
                "url_characters", "laag", page=p,
                title=f"{', '.join(problems).capitalize()} in de URL: {p.path}",
                description=(
                    f"Het pad bevat {', '.join(problems)}. Zulke URL's zijn lastig te delen, worden soms anders "
                    "geschreven (dubbele URL's) en lezen slechter in de zoekresultaten."
                ),
                recommendation="Gebruik kleine letters, cijfers en koppeltekens in URL's; zet een 301-redirect van de oude URL.",
                details={"path": path, "problems": problems},
            )
        if len(p.url) > URL_MAX_LENGTH:
            yield _issue(
                "url_too_long", "laag", page=p,
                title=f"URL van {len(p.url)} tekens: {p.path}",
                description=f"De URL is {len(p.url)} tekens lang (richtlijn: hooguit {URL_MAX_LENGTH}). Lange URL's worden afgekapt in de zoekresultaten en zijn lastig te delen.",
                recommendation="Kort de slug in tot de kern van het onderwerp en zet een 301-redirect van de oude URL.",
                details={"length": len(p.url), "max": URL_MAX_LENGTH},
            )


# --- ronde 3: doelen van canonical, links en hreflang; resources -------------------

_SEVERITY_RANK = {"laag": 0, "middel": 1, "hoog": 2}


def _worst(items: list[dict[str, Any]], severity_of: Callable[[dict[str, Any]], str]) -> str:
    return max((severity_of(item) for item in items), key=_SEVERITY_RANK.__getitem__)


def _url_items(value: Any) -> list[dict[str, Any]] | None:
    """Lijst met dicts met een "url" (teksten worden {"url": tekst}), uniek per url.

    None als het geen lijst is: dan is de pagina niet gecontroleerd.
    """
    if not isinstance(value, list):
        return None
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in value:
        if isinstance(item, str):
            item = {"url": item}
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        if url and url not in seen:
            seen.add(url)
            out.append({**item, "url": url})
    return out


TemplateHit = tuple[LaunchScanPage | None, list[dict[str, Any]], dict[str, Any]]


def _template_items(
    pages: list[LaunchScanPage],
    items_of: Callable[[LaunchScanPage], list[dict[str, Any]] | None],
    *,
    key: str,
    plain: bool,
) -> list[TemplateHit]:
    """Items per URL (link, bestand, anker) met de sjabloonregel per URL.

    `items_of(pagina)` geeft de gevonden items (dicts met "url"), of None als de pagina niet
    gecontroleerd is. Een URL die op een groot deel van de pagina's terugkomt (menu, voet, thema),
    wordt één sitebreed punt voor alle zulke URL's samen; per pagina blijft over wat niet uit het
    sjabloon komt. Geeft [(pagina of None voor het sitebrede punt, items, details)];
    `plain`: in de details alleen de URL's.
    """
    checked: list[tuple[LaunchScanPage, list[dict[str, Any]]]] = []
    for p in pages:
        items = items_of(p) if _is_ok_html(p) else None
        if items is not None:
            checked.append((p, items))
    if not checked:
        return []
    on_pages, template = _split_template([(p, [item["url"] for item in items]) for p, items in checked])

    def shown(items: list[dict[str, Any]]) -> list[Any]:
        return [item["url"] if plain else item for item in items[:MAX_EXAMPLES]]

    hits: list[TemplateHit] = []
    if template:
        first: dict[str, dict[str, Any]] = {}
        for _p, items in checked:
            for item in items:
                if item["url"] in template:
                    first.setdefault(item["url"], item)
        site_items = [first[url] for url in sorted(template)]
        found = {p.id: p for url in template for p in on_pages[url]}
        hits.append((None, site_items, {
            key: shown(site_items), "count": len(site_items), "page_count": len(found),
            "total": len(checked), "pages": _paths(list(found.values())),
        }))
    for p, items in checked:
        own = [item for item in items if item["url"] not in template]
        if own:
            hits.append((p, own, {"count": len(own), key: shown(own)}))
    return hits


def _where(p: LaunchScanPage | None, details: dict[str, Any]) -> str:
    return f"op {details['page_count']} pagina's (sjabloon)" if p is None else f"op {p.path}"


def _canonical_target_problem(
    canonical: str, checked: Any, target: LaunchScanPage | None,
) -> dict[str, Any] | None:
    """Kapot of doorverwijzend doel van de canonical (T5.2), of None.

    Eerst `facts["canonical_target"]` (de crawl vraagt het doel op; `status` is de eindstatus na
    redirects, `final_url` alleen gevuld als het doel doorverwijst, status None = niet te bepalen);
    geeft die geen uitsluitsel, dan de gecrawlde doelpagina. Statussen die op een blokkade van de
    scanner wijzen (401/403/429/503), tellen niet.
    """
    if isinstance(checked, dict) and isinstance(checked.get("status"), int):
        status = checked["status"]
        final = str(checked.get("final_url") or "").strip() or None
        if status in _INCONCLUSIVE_STATUSES:
            return None
        if status >= 400:
            return {"severity": "hoog", "status": status, "final_url": final, "source": "check"}
        if final and final != str(checked.get("url") or canonical):
            return {"severity": "middel", "status": status, "final_url": final, "source": "check"}
        return None  # het doel antwoordt gewoon
    if target is None:
        return None
    status = final_status(target)
    if status is None or status in _INCONCLUSIVE_STATUSES:
        return None
    if status >= 400:
        return {"severity": "hoog", "status": status, "final_url": None, "source": "crawl"}
    if redirect_hops(target):
        return {"severity": "middel", "status": target.status_code, "final_url": target.final_url, "source": "crawl"}
    return None


def rule_canonical_target(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """T5.2 canonical naar 4xx, 5xx of redirect; T5.3 canonical naar een niet-canonieke pagina.

    Pagina's waarvan de canonical naar een andere URL wijst, plus een canonical naar een andere
    schrijfwijze van de pagina zelf (slash aan het eind) die volgens `facts["canonical_target"]`
    doorverwijst of kapot is. Een ander protocol is canonical_protocol (T5.5), niet dit punt.
    T5.3 kan alleen als het doel gecrawld is: het doel staat op noindex of heeft zelf een canonical
    naar weer een andere URL. Beide winnen van canonical_mismatch op dezelfde pagina (`SUPERSEDES`).
    """
    by_key: dict[str, LaunchScanPage] = {}
    for p in pages:
        by_key.setdefault(url_key(p.url), p)
    for p in pages:
        if not _is_ok_html(p) or not (p.canonical or "").strip():
            continue
        canonical = clean_url(p.canonical, p.final_url or p.url) or p.canonical
        checked = fact(p, "canonical_target")
        if _canonical_elsewhere(p):
            target = by_key.get(url_key(canonical))
        elif isinstance(checked, dict) and canonical != (p.final_url or p.url) \
                and urlparse(canonical).scheme == urlparse(p.final_url or p.url).scheme:
            target = None  # variant van de pagina zelf: alleen de opvraging van de crawl telt
        else:
            continue
        problem = _canonical_target_problem(canonical, checked, target)
        if problem:
            status, final = problem["status"], problem["final_url"]
            broken = problem["severity"] == "hoog"
            state = f"geeft statuscode {status}" if broken else f"verwijst door naar {final}"
            yield _issue(
                "canonical_target_broken", problem["severity"], page=p,
                title=f"Canonical wijst naar een {'kapotte pagina' if broken else 'redirect'} op {p.path}",
                description=(
                    f"De canonical verwijst naar {canonical}, maar die URL {state}. Google negeert een "
                    "canonical naar een kapotte of doorverwijzende pagina en kiest dan zelf een hoofdversie."
                ),
                recommendation=(
                    "Laat de canonical naar de werkende eind-URL wijzen (meestal de pagina zelf), via het "
                    "SEO-plugin of het thema."
                ),
                details={"canonical": canonical, "status": status, "final_url": final, "source": problem["source"]},
            )
            continue
        if target is None or not _is_ok_html(target):
            continue
        if is_noindex(target):
            reason, what = "noindex", "staat zelf op noindex"
        elif _canonical_elsewhere(target):
            reason, what = "canonical", f"heeft zelf een canonical naar {target.canonical}"
        else:
            continue
        yield _issue(
            "canonical_target_not_canonical", "middel", page=p,
            title=f"Canonical wijst naar een niet-canonieke pagina op {p.path}",
            description=(
                f"De canonical verwijst naar {canonical}, maar die pagina {what}. Zoekmachines krijgen zo "
                "tegenstrijdige signalen over welke URL de hoofdversie is."
            ),
            recommendation="Laat de canonical direct naar de echte hoofdversie wijzen: een indexeerbare pagina met een canonical naar zichzelf.",
            details={"canonical": canonical, "reason": reason, "target_canonical": target.canonical},
        )


def _link_redirects(p: LaunchScanPage) -> list[dict[str, Any]] | None:
    """`facts["link_redirects"]` zonder links die al bij de kapotte links staan (redirect naar een fout)."""
    items = _url_items(fact(p, "link_redirects"))
    if items is None:
        return None
    broken = {url_key(str(link.get("url"))) for link in p.broken_links or [] if isinstance(link, dict) and link.get("url")}
    return [item for item in items if url_key(item["url"]) not in broken]


def rule_links_to_redirect(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """T6.3: interne links waarvan het doel doorverwijst (`facts["link_redirects"]`)."""
    for p, items, details in _template_items(pages, _link_redirects, key="links", plain=False):
        yield _issue(
            "links_to_redirect", "laag", page=p,
            title=f"{len(items)} interne link(s) naar een redirect {_where(p, details)}",
            description=(
                "Interne links wijzen naar een URL die doorverwijst. Elke klik kost dan een extra stap, en "
                "zoekmachines besteden crawltijd aan de redirect."
            ),
            recommendation="Laat de links direct naar de eind-URL wijzen (menu, voet en tekst).",
            details=details,
        )


def rule_broken_anchor(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """T16.6: links binnen de pagina naar een #anker dat niet bestaat (`facts["broken_anchors"]`)."""
    items_of = lambda p: _url_items(fact(p, "broken_anchors"))  # noqa: E731
    for p, items, details in _template_items(pages, items_of, key="anchors", plain=True):
        yield _issue(
            "broken_anchor", "laag", page=p,
            title=f"{len(items)} link(s) naar een niet-bestaand anker {_where(p, details)}",
            description=(
                "Een link verwijst naar een plek op de pagina (#anker) die niet bestaat. Bezoekers springen dan "
                "nergens heen."
            ),
            recommendation="Geef het doel het juiste id (bijv. id=\"contact\"), of pas de link aan.",
            details=details,
        )


def rule_mixed_content(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """T11.5: bestanden via http:// op een https-pagina (`facts["mixed_content"]`)."""
    items_of = lambda p: _url_items(fact(p, "mixed_content"))  # noqa: E731
    for p, items, details in _template_items(pages, items_of, key="resources", plain=True):
        yield _issue(
            "mixed_content", "hoog", page=p,
            title=f"{len(items)} bestand(en) via HTTP {_where(p, details)}",
            description=(
                "De pagina is https, maar laadt bestanden (afbeeldingen, scripts, stylesheets) via http. Browsers "
                "blokkeren die of tonen de pagina als niet veilig."
            ),
            recommendation="Laad alle bestanden via https (zoek-en-vervang http:// naar https:// in database en thema).",
            details=details,
        )


# --- resources (T11) ----------------------------------------------------------

def _resource_state(item: dict[str, Any]) -> str | None:
    """"kapot", "redirect" of None (niets te melden) voor een item uit `resources.broken`.

    `status` is de eindstatus na redirects; None = netwerkfout. 401/403/429/503 zijn onbeslist
    (blokkade of drukte bij de scanner): overslaan. `final_url` gevuld met een eindstatus onder
    400 = redirect.
    """
    status = item.get("status")
    final = str(item.get("final_url") or "").strip()
    if status is None:
        return "kapot"
    if not isinstance(status, int) or status in _INCONCLUSIVE_STATUSES:
        return None
    if status >= 400:
        return "kapot"
    if final and final != item.get("url"):
        return "redirect"
    return None


def _broken_resources(p: LaunchScanPage, kind: str) -> list[dict[str, Any]] | None:
    resources = fact(p, "resources")
    if not isinstance(resources, dict):
        return None
    out: list[dict[str, Any]] = []
    for item in _url_items(resources.get("broken")) or []:
        if item.get("kind") != kind:
            continue
        state = _resource_state(item)
        if state:
            out.append({"url": item["url"], "status": item.get("status"), "final_url": item.get("final_url"),
                        "problem": state})
    return out


def _css_items(p: LaunchScanPage) -> list[dict[str, Any]] | None:
    resources = fact(p, "resources")
    items = _broken_resources(p, "style")
    if items is None:
        return None
    by_url = {item["url"]: item for item in items}
    for large in _url_items(resources.get("large_css")) or []:
        if large["url"] in by_url:
            by_url[large["url"]]["bytes"] = large.get("bytes")
            continue
        by_url[large["url"]] = {"url": large["url"], "bytes": large.get("bytes"), "problem": "te groot"}
    return list(by_url.values())


_RESOURCE_SEVERITY = {
    "css_broken": {"kapot": "hoog", "redirect": "laag", "te groot": "laag"},
    "image_broken": {"kapot": "middel", "redirect": "laag"},
}


def _js_items(p: LaunchScanPage) -> list[dict[str, Any]] | None:
    items = _broken_resources(p, "script")
    return None if items is None else [item for item in items if item["problem"] == "kapot"]


def rule_resources(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """T11.1 JavaScript, T11.3 CSS en T11.4 afbeeldingen met een fout of redirect (`facts["resources"]`).

    Sjabloonregel per bestand: hetzelfde kapotte script op veel pagina's is één sitebreed punt.
    De ernst is die van het ergste bestand in het punt.
    """
    for p, items, details in _template_items(pages, _js_items, key="files", plain=False):
        yield _issue(
            "js_broken", "hoog", page=p,
            title=f"{len(items)} JavaScript-bestand(en) met een fout {_where(p, details)}",
            description=(
                "Een script dat de pagina laadt, geeft een fout of is niet bereikbaar. Wat dat script doet "
                "(menu, formulier, slider, tracking) werkt dan niet."
            ),
            recommendation="Herstel of verwijder de verwijzing naar het script (vaak een verwijderde plugin of een oud themabestand).",
            details=details,
        )
    css = _RESOURCE_SEVERITY["css_broken"]
    for p, items, details in _template_items(pages, _css_items, key="files", plain=False):
        yield _issue(
            "css_broken", _worst(items, lambda item: css[item["problem"]]), page=p,
            title=f"{len(items)} CSS-bestand(en) kapot, doorverwezen of te groot {_where(p, details)}",
            description=(
                "Een stylesheet van de pagina is kapot, verwijst door of is erg groot. Een kapotte stylesheet "
                "breekt de opmaak; een redirect of een groot bestand vertraagt het tonen van de pagina."
            ),
            recommendation=(
                "Herstel kapotte verwijzingen, laat verwijzingen direct naar de eind-URL wijzen en verklein grote "
                "stylesheets (ongebruikte CSS weg, minificeren, per pagina laden)."
            ),
            details=details,
        )
    image = _RESOURCE_SEVERITY["image_broken"]
    image_items = lambda p: _broken_resources(p, "image")  # noqa: E731
    for p, items, details in _template_items(pages, image_items, key="files", plain=False):
        yield _issue(
            "image_broken", _worst(items, lambda item: image[item["problem"]]), page=p,
            title=f"{len(items)} afbeelding(en) kapot of doorverwezen {_where(p, details)}",
            description=(
                "Een afbeelding op de pagina geeft een fout of verwijst door. Een kapotte afbeelding toont een "
                "leeg vlak; een redirect kost een extra verzoek."
            ),
            recommendation="Vervang of verwijder kapotte afbeeldingen en laat verwijzingen direct naar de eind-URL wijzen.",
            details=details,
        )


# --- hreflang (T10.7) ---------------------------------------------------------

def rule_hreflang_not_crawled(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """T10.7: hreflang-doelen op het eigen domein die niet gecrawld zijn.

    Zonder die pagina's is de terugverwijzing (T10.3) en de status van het doel (T10.4) niet te
    controleren. Eén sitebreed punt; alleen in de hele scan (één losse pagina zegt hier niets).
    """
    sources = [p for p in pages if _is_ok_html(p) and p.hreflang]
    if not sources:
        return
    crawled: set[str] = set()
    for p in pages:
        crawled |= _page_keys(p)
    own_domains = {root_domain_of(p.url) for p in pages if p.url} - {None}
    missing: dict[str, list[str]] = {}
    for p in sources:
        for _code, _href, absolute in _hreflang_entries(p):
            if not absolute or url_key(absolute) in crawled or root_domain_of(absolute) not in own_domains:
                continue
            found_on = missing.setdefault(url_key(absolute), [absolute])
            if p.url not in found_on[1:]:
                found_on.append(p.url)
    if not missing:
        return
    urls = [found[0] for found in missing.values()]
    source_pages = sorted({url for found in missing.values() for url in found[1:]})
    yield _issue(
        "hreflang_not_crawled", "laag", page=None,
        title=f"{len(urls)} taalversie(s) uit hreflang niet gecrawld",
        description=(
            f"De hreflang-tags noemen {len(urls)} URL('s) op het eigen domein die niet in de scan zitten "
            "(niet in de sitemap en niet gevonden via links, of buiten de limiet van de scan). Daarvan is niet "
            "gecontroleerd of ze werken en terugverwijzen."
        ),
        recommendation="Zet alle taalversies in de sitemap, of controleer de genoemde URL's met de hand.",
        details={"count": len(urls), "urls": urls[:MAX_EXAMPLES], "page_count": len(source_pages),
                 "pages": source_pages[:MAX_EXAMPLES]},
    )


MODULE_RULES: list[Any] = [
    rule_dev_host,
    rule_redirect_details,
    rule_meta_refresh,
    rule_canonical_conflicts,
    rule_no_outlinks,
    rule_internal_nofollow,
    rule_lang_invalid,
    rule_lang_hreflang_mismatch,
    rule_security_headers,
    rule_unsafe_blank_links,
    rule_insecure_form,
    rule_robots_meta,
    rule_url_structure,
    rule_canonical_target,
    rule_links_to_redirect,
    rule_broken_anchor,
    rule_mixed_content,
    rule_resources,
    rule_hreflang_not_crawled,
]
# Regels die alleen over de hele scan iets zeggen: met één pagina is elk hreflang-doel 'niet gecrawld'.
SITE_ONLY_RULES: tuple[Any, ...] = (rule_hreflang_not_crawled,)
# De andere regels kunnen één losse pagina beoordelen: de sjabloonregels geven met één pagina
# vanzelf een punt per pagina.
MODULE_PAGE_RULES: list[Any] = [rule for rule in MODULE_RULES if rule not in SITE_ONLY_RULES]


def rule_canonical_missing(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """T5.1: indexeerbare HTML-pagina zonder canonical.

    Mist de canonical op een groot deel van de site (sjabloonregel), dan staat hij uit in het
    thema of de SEO-plugin: één sitebreed punt in plaats van een punt per pagina.
    """
    indexable = [p for p in pages if _is_indexable_html(p)]
    missing = [p for p in indexable if not (p.canonical or "").strip()]
    description = (
        "De pagina heeft geen canonical-tag. Zoekmachines kiezen dan zelf welke variant van de URL "
        "(met of zonder parameters, slash of www) de hoofdversie is."
    )
    recommendation = "Laat het SEO-plugin of thema op elke pagina een canonical naar de pagina zelf zetten."
    if is_template_share(len(missing), len(indexable)):
        yield _issue(
            "canonical_missing", "laag", page=None,
            title=f"Canonical ontbreekt op {len(missing)} van de {len(indexable)} pagina's",
            description=(
                f"Op {len(missing)} van de {len(indexable)} indexeerbare pagina's ontbreekt de canonical-tag. "
                "Zoekmachines kiezen dan zelf welke variant van de URL (met of zonder parameters, slash of "
                "www) de hoofdversie is."
            ),
            recommendation=recommendation,
            details={"page_count": len(missing), "pages": [p.url for p in missing[:20]]},
        )
        return
    for p in missing:
        yield _issue(
            "canonical_missing", "laag", page=p,
            title=f"Canonical ontbreekt op {p.path}",
            description=description,
            recommendation=recommendation,
        )
