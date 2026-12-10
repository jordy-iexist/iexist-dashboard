"""Regels op de gerenderde pagina (browsercontrole): `facts["rendered"]` naast de ruwe HTML.

De browsercontrole draait ná de nulmeting als eigen taak (`worker/browser_check.py`) en zet per
pagina `facts["rendered"]`. Zonder dat gegeven geven deze regels niets. De taak roept aan het
eind `generate_rendered_issues` aan en vervangt de actiepunten van de types in `TYPES`.

`facts["rendered"]` komt uit een mobiele browser (412×823). Ontbreekt het, staat er `error` in,
gaf de browser een fout (4xx/5xx) of kwam hij op een andere URL uit, dan beoordelen we de pagina
niet: de vergelijking met de ruwe HTML zegt dan niets. Ontbreekt één losse sleutel, dan valt
alleen de controle weg die hem nodig heeft.

Wordt geïmporteerd door `issues.py` (na de helpers daar); importeer de regels via dat bestand.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Callable, Iterable

from app.db.models import LaunchScanPage
from app.features.launch_checklist.services.discovery import clean_url, url_key
from app.features.launch_checklist.services.issues import (
    _INCONCLUSIVE_STATUSES,
    Issue,
    _is_indexable_html,
    _issue,
    fact,
    is_site_wide,
)
from app.features.launch_checklist.services.rules_content import RAW_HTML_MIN_WORDS
from app.features.launch_checklist.services.rules_techniek import MAX_EXAMPLES, _paths, _where

TYPES: dict[str, dict[str, str]] = {
    "h1_rendered_only": {"label": "H1 alleen in de gerenderde HTML, of door JavaScript aangepast", "category": "on-page"},
    "h1_multiple_rendered": {"label": "Meerdere H1's na het laden in de browser", "category": "on-page"},
    "js_only_content": {"label": "Links of content alleen via JavaScript", "category": "ai"},
    "js_changes_indexing": {"label": "Canonical of noindex alleen in de gerenderde HTML", "category": "ai"},
    "js_errors": {"label": "JavaScript-fouten of geblokkeerde resources", "category": "ai"},
    "page_js_broken": {"label": "Pagina met kapotte JavaScript", "category": "techniek"},
    "background_image_no_alt": {"label": "Achtergrondafbeelding zonder tekstalternatief", "category": "content"},
    "mobile_small_text": {"label": "Tekst te klein op mobiel", "category": "performance"},
    "mobile_tap_targets": {"label": "Tikdoelen te klein op mobiel", "category": "performance"},
    "mobile_content_width": {"label": "Inhoud breder dan het scherm op mobiel", "category": "performance"},
}
SINCE: dict[str, int] = {issue_type: 7 for issue_type in TYPES}

# A7.3: de browser ziet wezenlijk meer dan de ruwe HTML. Woorden: minstens 2× zoveel én minstens
# 150 meer; interne links: minstens 2× zoveel én minstens 10 meer. Hoog als de ruwe HTML onder
# RAW_HTML_MIN_WORDS (150, zoals C2.3) blijft.
JS_CONTENT_RATIO = 2
JS_CONTENT_MIN_EXTRA_WORDS = 150
JS_CONTENT_MIN_EXTRA_LINKS = 10
# A7.5: vanaf zoveel verschillende fouten op één pagina is het punt 'middel'.
JS_ERRORS_MANY = 5
# P8.2: Lighthouse (audit font-size) keurde een pagina af als minder dan 60% van de tekst leesbaar
# was (12 px of groter); wij melden dus boven 40% tekst onder 12 px.
SMALL_TEXT_MAX_SHARE = 0.4
# P8.3: meer dan 5 te kleine tikdoelen én meer dan 10% van alle tikdoelen op de pagina.
TAP_TARGETS_MIN = 5
TAP_TARGETS_MAX_SHARE = 0.1
# P8.4: zoveel pixels breder dan het scherm mag de pagina zijn (afronding, scrollbalk).
CONTENT_WIDTH_TOLERANCE_PX = 5
# Zo lang mag een foutmelding in de details zijn.
MESSAGE_MAX_LENGTH = 300

_WS = re.compile(r"\s+")
_DIGITS = re.compile(r"\d+")
# Chrome logt een mislukt verzoek ook als consolefout ("Failed to load resource: ..."). Die staan al
# in `failed_requests` (script: page_js_broken; xhr/font/other: js_errors; afbeeldingen en CSS:
# image_broken/css_broken in de nulmeting) en tellen hier niet nog een keer.
_RESOURCE_LOAD_ERROR = re.compile(r"^\s*failed to load resource\b", re.IGNORECASE)
# Een verzoek dat de pagina of de browser zelf afbreekt (navigatie, time-out van de controle),
# is geen fout van de site.
_ABORTED = "err_aborted"
_NOINDEX = frozenset({"noindex", "none"})
JS_ERROR_REQUEST_KINDS = frozenset({"xhr", "font", "other"})

Rendered = dict[str, Any]
Item = dict[str, Any]


# --- hulpfuncties ---------------------------------------------------------

def _rendered(p: LaunchScanPage) -> Rendered | None:
    """Bruikbare `facts["rendered"]` van een indexeerbare HTML-pagina, of None."""
    if not _is_indexable_html(p):
        return None
    data = fact(p, "rendered")
    if not isinstance(data, dict) or data.get("error"):
        return None
    status = data.get("status")
    if _is_int(status) and status >= 400:
        return None
    final = data.get("final_url")
    if isinstance(final, str) and final.strip() and url_key(final.strip()) != url_key(p.url):
        return None
    return data


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _int(data: Rendered, key: str) -> int | None:
    value = data.get(key)
    return value if _is_int(value) else None


def _number(data: Rendered, key: str) -> float | None:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _texts(value: Any) -> list[str] | None:
    """Lijst met teksten (witruimte samengevoegd); None als het geen lijst is."""
    if not isinstance(value, list):
        return None
    return [_WS.sub(" ", str(item or "")).strip() for item in value]


def _norm(text: str) -> str:
    return _WS.sub(" ", text).strip().lower()


def _short(text: str) -> str:
    text = _WS.sub(" ", str(text or "")).strip()
    return text if len(text) <= MESSAGE_MAX_LENGTH else text[: MESSAGE_MAX_LENGTH - 1] + "…"


def _robots(value: Any) -> set[str]:
    return set(re.findall(r"[a-z][a-z-]*", str(value or "").lower()))


def _canonical_key(href: Any, base: str) -> str | None:
    absolute = clean_url(str(href or ""), base)
    return url_key(absolute) if absolute else None


def _without_query(url: str) -> str:
    return url.split("#", 1)[0].split("?", 1)[0]


def _request_failed(item: Item) -> bool:
    """Mislukt verzoek: status ≥ 400 of netwerkfout. 401/403/429/503 (blokkade of drukte bij de
    controle) en afgebroken verzoeken zijn onbeslist."""
    status = item.get("status")
    if _is_int(status):
        return status >= 400 and status not in _INCONCLUSIVE_STATUSES
    if status is not None:
        return False
    return _ABORTED not in str(item.get("reason") or "").lower()


def _failed_requests(data: Rendered, kinds: frozenset[str]) -> list[Item] | None:
    """Mislukte verzoeken van deze soorten (uniek per URL zonder query); None = niet gemeten."""
    value = data.get("failed_requests")
    if not isinstance(value, list):
        return None
    out: dict[str, Item] = {}
    for item in value:
        if not isinstance(item, dict) or not str(item.get("url") or "").strip():
            continue
        if item.get("kind") not in kinds or not _request_failed(item):
            continue
        url = str(item["url"]).strip()
        out.setdefault(_without_query(url), {
            "url": url, "kind": item.get("kind"), "status": item.get("status"), "reason": item.get("reason"),
        })
    return list(out.values())


def error_key(message: str) -> str:
    """Groepeersleutel van een consolefout: regel- en kolomnummers en andere cijferreeksen weg."""
    return _DIGITS.sub("#", _norm(message))


def _split_template(
    checked: list[tuple[LaunchScanPage, dict[str, Item]]],
) -> tuple[dict[str, list[LaunchScanPage]], set[str]]:
    """(pagina's per sleutel, sleutels die zo vaak terugkomen dat ze uit het sjabloon komen).

    `checked` telt alle gecontroleerde pagina's (ook die zonder items): dat is het totaal voor de
    sjabloonregel.
    """
    on_pages: dict[str, list[LaunchScanPage]] = defaultdict(list)
    for p, items in checked:
        for key in items:
            on_pages[key].append(p)
    template = {key for key, found in on_pages.items() if is_site_wide(len(found), len(checked))}
    return on_pages, template


def _first_items(checked: list[tuple[LaunchScanPage, dict[str, Item]]], keys: Iterable[str]) -> list[Item]:
    first: dict[str, Item] = {}
    for _p, items in checked:
        for key, item in items.items():
            first.setdefault(key, item)
    return [first[key] for key in sorted(keys) if key in first]


def _site_details(
    key: str, items: list[Item], found: list[LaunchScanPage], total: int,
) -> dict[str, Any]:
    return {key: items[:MAX_EXAMPLES], "count": len(items), "page_count": len(found), "total": total,
            "pages": _paths(found)}


def _pages_of(on_pages: dict[str, list[LaunchScanPage]], keys: Iterable[str]) -> list[LaunchScanPage]:
    found: dict[Any, LaunchScanPage] = {}
    for key in sorted(keys):
        for p in on_pages[key]:
            found.setdefault(p.id, p)
    return list(found.values())


def _template_hits(
    pages: list[LaunchScanPage],
    items_of: Callable[[LaunchScanPage, Rendered], dict[str, Item] | None],
    *,
    key: str,
) -> list[tuple[LaunchScanPage | None, list[Item], dict[str, Any]]]:
    """Sjabloonregel per item (bestand, afbeelding): wat op een groot deel van de pagina's terugkomt,
    wordt één sitebreed punt voor al zulke items samen; per pagina blijft de rest over.

    `items_of(pagina, rendered)` geeft {groepeersleutel: item}, of None als de pagina niet
    gecontroleerd is. Geeft [(pagina of None voor het sitebrede punt, items, details)].
    """
    checked: list[tuple[LaunchScanPage, dict[str, Item]]] = []
    for p in pages:
        data = _rendered(p)
        items = items_of(p, data) if data is not None else None
        if items is not None:
            checked.append((p, items))
    if not checked:
        return []
    on_pages, template = _split_template(checked)
    hits: list[tuple[LaunchScanPage | None, list[Item], dict[str, Any]]] = []
    if template:
        site_items = _first_items(checked, template)
        found = _pages_of(on_pages, template)
        hits.append((None, site_items, _site_details(key, site_items, found, len(checked))))
    for p, items in checked:
        own = [item for k, item in items.items() if k not in template]
        if own:
            hits.append((p, own, {"count": len(own), key: own[:MAX_EXAMPLES]}))
    return hits


# --- on-page: H1 (O3.2, O3.8) --------------------------------------------------

def _h1_change(p: LaunchScanPage, data: Rendered) -> dict[str, Any] | None:
    """Verschil tussen de H1 in de ruwe HTML en in de browser, of None (niet te vergelijken)."""
    raw_count = p.h1_count if _is_int(p.h1_count) else None
    rendered_count = _int(data, "h1_count")
    rendered_h1 = _texts(data.get("h1"))
    if raw_count is None or rendered_count is None or rendered_h1 is None:
        return None
    raw_h1 = _texts(p.h1) or []
    return {"raw_h1": raw_h1[:MAX_EXAMPLES], "rendered_h1": rendered_h1[:MAX_EXAMPLES],
            "raw_h1_count": raw_count, "rendered_h1_count": rendered_count}


def rule_rendered_h1(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """O3.8: H1 alleen na renderen, of door JavaScript aangepast; O3.2: meerdere H1's na renderen.

    Ontbreekt de H1 in de ruwe HTML, dan blijft het punt 'H1 ontbreekt' (O3.1) staan; dit punt
    verklaart het verschil. Geen dubbele punten: heeft de ruwe HTML geen H1 en de browser meer dan
    één, dan zegt O3.8 het (met de teksten); staat de hele inhoud alleen in de gerenderde HTML
    (A7.3), dan zegt js_only_content het al; komen er H1's bij en staat de eigen H1 er nog, dan
    alleen O3.2. Is de eigen H1 vervangen én komen er H1's bij, dan beide.
    """
    for p in pages:
        data = _rendered(p)
        if data is None:
            continue
        change = _h1_change(p, data)
        if change is None:
            continue
        raw_count, rendered_count = change["raw_h1_count"], change["rendered_h1_count"]
        rendered_h1, raw_h1 = change["rendered_h1"], change["raw_h1"]
        if raw_count == 0 and rendered_count >= 1:
            if _js_only(p, data) is not None:
                continue
            shown = "; ".join(f"\"{h}\"" for h in rendered_h1[:3])
            yield _issue(
                "h1_rendered_only", "middel", page=p,
                title=f"H1 alleen na het laden van JavaScript op {p.path}",
                description=(
                    "De HTML die de server levert heeft geen H1; de browser ziet er na het uitvoeren van "
                    f"JavaScript {rendered_count}: {shown}. Google ziet de H1 pas bij het renderen, veel "
                    "andere crawlers en AI-bots helemaal niet. Het punt 'H1 ontbreekt' voor deze pagina komt "
                    "hier vandaan."
                ),
                recommendation=(
                    "Zet de H1 in de HTML die de server levert (in het thema of de paginabouwer), niet via "
                    "JavaScript." + (" Houd één H1 over en maak de rest H2/H3." if rendered_count > 1 else "")
                ),
                details={"change": "rendered_only", **change},
            )
            continue
        if raw_count >= 1 and rendered_count == 0:
            yield _issue(
                "h1_rendered_only", "middel", page=p,
                title=f"H1 verdwijnt na het laden van JavaScript op {p.path}",
                description=(
                    f"De HTML die de server levert heeft een H1 (\"{raw_h1[0] if raw_h1 else ''}\"), maar na het "
                    "uitvoeren van JavaScript is er geen H1 meer. Google beoordeelt de gerenderde pagina en "
                    "ziet dan geen H1."
                ),
                recommendation="Zoek het script dat de kop weghaalt of vervangt (slider, paginabouwer, app) en laat de H1 staan.",
                details={"change": "removed", **change},
            )
            continue
        if raw_count == 1 and rendered_count > 1:
            shown = "; ".join(f"\"{h}\"" for h in rendered_h1[:5])
            yield _issue(
                "h1_multiple_rendered", "middel", page=p,
                title=f"{rendered_count} H1's na het laden in de browser op {p.path}",
                description=(
                    f"De HTML die de server levert heeft één H1, maar na het uitvoeren van JavaScript telt de "
                    f"browser er {rendered_count}: {shown}. Dat verklaart het verschil met crawlers die "
                    "JavaScript uitvoeren (zoals Google en Screaming Frog met renderen aan), die hier meerdere "
                    "H1's melden."
                ),
                recommendation=(
                    "Zoek het script of de widget die de extra H1's toevoegt (slider, pop-up, cookiemelding) en "
                    "maak daar H2/H3 of een gewone tekst van."
                ),
                details=change,
            )
            raw_first = _norm(raw_h1[0]) if raw_h1 else ""
            if raw_first in {_norm(h) for h in rendered_h1}:
                continue  # de eigen H1 staat er nog; de extra H1's zijn het hele verhaal
        if raw_count >= 1 and rendered_count >= 1 and raw_h1 and rendered_h1:
            if _norm(raw_h1[0]) != _norm(rendered_h1[0]):
                yield _issue(
                    "h1_rendered_only", "laag", page=p,
                    title=f"H1 aangepast door JavaScript op {p.path}",
                    description=(
                        f"In de HTML van de server is de eerste H1 \"{raw_h1[0]}\"; na het uitvoeren van "
                        f"JavaScript is dat \"{rendered_h1[0]}\". Crawlers zonder JavaScript en Google zien "
                        "dan een andere kop."
                    ),
                    recommendation="Zet de bedoelde H1 direct in de HTML van de server en laat JavaScript hem niet vervangen.",
                    details={"change": "changed", **change},
                )


# --- AI-vindbaarheid (A7.3–A7.5) -----------------------------------------------

def _js_only(p: LaunchScanPage, data: Rendered) -> dict[str, Any] | None:
    """Details als de browser wezenlijk meer woorden of interne links ziet dan de ruwe HTML."""
    raw_words, rendered_words = p.word_count, _int(data, "word_count")
    raw_links, rendered_links = p.internal_links, _int(data, "internal_links")
    by: list[str] = []
    if _is_int(raw_words) and rendered_words is not None and (
        rendered_words >= JS_CONTENT_RATIO * raw_words and rendered_words - raw_words >= JS_CONTENT_MIN_EXTRA_WORDS
    ):
        by.append("words")
    if _is_int(raw_links) and rendered_links is not None and (
        rendered_links >= JS_CONTENT_RATIO * raw_links and rendered_links - raw_links >= JS_CONTENT_MIN_EXTRA_LINKS
    ):
        by.append("links")
    if not by:
        return None
    return {"by": by, "raw_words": raw_words if _is_int(raw_words) else None, "rendered_words": rendered_words,
            "raw_links": raw_links if _is_int(raw_links) else None, "rendered_links": rendered_links}


def rule_js_only_content(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """A7.3: tekst of interne links die pas na het uitvoeren van JavaScript verschijnen."""
    for p in pages:
        data = _rendered(p)
        if data is None:
            continue
        details = _js_only(p, data)
        if details is None:
            continue
        few = _is_int(p.word_count) and p.word_count < RAW_HTML_MIN_WORDS
        parts: list[str] = []
        if "words" in details["by"]:
            parts.append(f"{details['rendered_words']} woorden zichtbare tekst tegen {details['raw_words']} in de HTML")
        if "links" in details["by"]:
            parts.append(f"{details['rendered_links']} interne links tegen {details['raw_links']} in de HTML")
        if few and "words" not in details["by"]:
            # Dit punt vervangt 'Minder dan 150 woorden in de ruwe HTML' (SUPERSEDES): noem het aantal.
            parts.append(f"de HTML van de server heeft maar {p.word_count} woorden")
        change = _h1_change(p, data)
        h1_only = bool(change and change["raw_h1_count"] == 0 and change["rendered_h1_count"] >= 1)
        if h1_only:
            details = {**details, "h1_rendered_only": True, "rendered_h1": change["rendered_h1"]}
        yield _issue(
            "js_only_content", "hoog" if few else "middel", page=p,
            title=f"Content of links alleen via JavaScript op {p.path}",
            description=(
                f"Na het laden in de browser ziet de pagina er wezenlijk anders uit dan in de HTML van de server: "
                f"{' en '.join(parts)}. AI-crawlers (zoals GPTBot, ClaudeBot en PerplexityBot) en veel "
                "zoekmachine-bots voeren geen JavaScript uit en zien dus alleen de ruwe HTML; Google rendert later "
                "en niet altijd volledig."
                + (" Ook de H1 staat alleen in de gerenderde HTML (zie ook 'H1 ontbreekt')." if h1_only else "")
            ),
            recommendation=(
                "Laat de server de tekst en de links in de HTML zetten (server-side rendering of prerendering), "
                "in plaats van ze in de browser te laden. Controleer met 'Bron weergeven' of de tekst erin staat."
            ),
            details=details,
        )


def rule_js_changes_indexing(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """A7.4: noindex of canonical die pas na renderen verschijnt, of een canonical die JavaScript
    naar een andere URL laat wijzen. Eén punt per pagina; hoog als het om noindex gaat."""
    for p in pages:
        data = _rendered(p)
        if data is None:
            continue
        problems: list[str] = []
        details: dict[str, Any] = {}
        if "meta_robots" in data:
            rendered_robots = data.get("meta_robots")
            if _NOINDEX & _robots(rendered_robots) and not _NOINDEX & _robots(p.meta_robots):
                problems.append("noindex_rendered")
                details.update({"raw_meta_robots": p.meta_robots, "rendered_meta_robots": rendered_robots})
        if "canonical" in data:
            rendered_key = _canonical_key(data.get("canonical"), str(data.get("final_url") or p.url))
            raw_key = _canonical_key(p.canonical, p.url)
            problem = None
            if rendered_key and not raw_key:
                problem = "canonical_rendered_only"
            elif rendered_key and raw_key and rendered_key != raw_key:
                problem = "canonical_changed"
            if problem:
                problems.append(problem)
                details.update({"raw_canonical": p.canonical, "rendered_canonical": data.get("canonical")})
        if not problems:
            continue
        sentences = {
            "noindex_rendered": (
                "Na het uitvoeren van JavaScript staat er noindex in de meta robots "
                f"(\"{details.get('rendered_meta_robots')}\"); in de HTML van de server niet. Google volgt een "
                "noindex na het renderen en kan de pagina uit de index halen; crawlers zonder JavaScript zien hem niet."
            ),
            "canonical_rendered_only": (
                f"De canonical (\"{details.get('rendered_canonical')}\") staat alleen in de gerenderde HTML. "
                "Crawlers zonder JavaScript zien geen canonical, en Google leest hem pas bij het renderen."
            ),
            "canonical_changed": (
                f"JavaScript verandert de canonical van \"{details.get('raw_canonical')}\" in "
                f"\"{details.get('rendered_canonical')}\". Twee verschillende canonicals maken het signaal "
                "onbetrouwbaar; Google kan de pagina dan anders behandelen dan bedoeld."
            ),
        }
        titles = {
            "noindex_rendered": "Noindex pas na het laden van JavaScript",
            "canonical_rendered_only": "Canonical alleen na het laden van JavaScript",
            "canonical_changed": "Canonical aangepast door JavaScript",
        }
        yield _issue(
            "js_changes_indexing", "hoog" if "noindex_rendered" in problems else "middel", page=p,
            title=f"{titles[problems[0]]} op {p.path}",
            description=" ".join(sentences[x] for x in problems),
            recommendation=(
                "Zet de meta robots en de canonical in de HTML die de server levert en laat geen script (SEO-app, "
                "tagmanager, paginabouwer) ze aanpassen."
            ),
            details={"problems": problems, **details},
        )


def _console_errors(data: Rendered) -> tuple[dict[str, Item], int] | None:
    """({sleutel: fout}, aantal fouten zonder tekst) of None (niet gemeten)."""
    messages = data.get("console_errors")
    count = _int(data, "console_error_count")
    if not isinstance(messages, list) and count is None:
        return None
    listed = [str(m or "") for m in messages] if isinstance(messages, list) else []
    out: dict[str, Item] = {}
    for message in listed:
        if not message.strip() or _RESOURCE_LOAD_ERROR.match(message):
            continue
        out.setdefault(f"console:{error_key(message)}", {"message": _short(message)})
    unlisted = max(0, (count or 0) - len(listed))
    return out, unlisted


def rule_js_errors(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """A7.5: consolefouten en mislukte verzoeken (xhr, font, overig).

    Sjabloonregel per melding: dezelfde fout (regel- en kolomnummers en cijfers weggelaten) op een
    groot deel van de pagina's is één sitebreed punt per melding. Per pagina blijft de rest over.
    """
    checked: list[tuple[LaunchScanPage, dict[str, Item], int, int | None]] = []
    for p in pages:
        data = _rendered(p)
        if data is None:
            continue
        console = _console_errors(data)
        requests = _failed_requests(data, JS_ERROR_REQUEST_KINDS)
        if console is None and requests is None:
            continue
        items, unlisted = console if console is not None else ({}, 0)
        for item in requests or []:
            items.setdefault(f"request:{_without_query(item['url'])}", {"request": item})
        checked.append((p, items, unlisted, _int(data, "console_error_count")))
    if not checked:
        return
    on_pages, template = _split_template([(p, items) for p, items, _u, _c in checked])
    first: dict[str, Item] = {}
    for _p, items, _u, _c in checked:
        for key, item in items.items():
            first.setdefault(key, item)
    for key in sorted(template):
        found = on_pages[key]
        item = first[key]
        what = (f"consolefout \"{item['message']}\"" if "message" in item
                else f"fout bij het verzoek naar {item['request']['url']}")
        yield _issue(
            "js_errors", "laag", page=None,
            title=f"Dezelfde JavaScript-fout op {len(found)} pagina's (sjabloon)",
            description=(
                f"Op {len(found)} van de {len(checked)} pagina's geeft de browser dezelfde {what}. Dat komt "
                "waarschijnlijk uit het thema of een plugin. Een script dat vastloopt, kan inhoud, menu's of "
                "formulieren onbruikbaar maken, ook voor crawlers die JavaScript uitvoeren."
            ),
            recommendation=(
                "Laat de developer de fout in de browserconsole (F12) naspeuren en het script of de plugin herstellen "
                "of verwijderen; bij een mislukt verzoek: controleer de URL, CORS en de firewall."
            ),
            details={**item, "page_count": len(found), "total": len(checked), "pages": _paths(found)},
        )
    for p, items, unlisted, console_count in checked:
        own = [item for k, item in items.items() if k not in template]
        if not own and not unlisted:
            continue
        errors = [item["message"] for item in own if "message" in item]
        requests = [item["request"] for item in own if "request" in item]
        parts: list[str] = []
        if errors or unlisted:
            parts.append(f"{len(errors) + unlisted} consolefout(en)")
        if requests:
            parts.append(f"{len(requests)} mislukt(e) verzoek(en)")
        yield _issue(
            # Ernst op het aantal verschillende fouten met tekst (fouten zonder tekst kunnen dezelfde zijn).
            "js_errors", "middel" if len(own) >= JS_ERRORS_MANY else "laag", page=p,
            title=f"{' en '.join(parts)} op {p.path}",
            description=(
                "In de browser geeft de pagina JavaScript-fouten of mislukken verzoeken (data, lettertypen). "
                "Werkt een script niet, dan kunnen inhoud, menu's of formulieren ontbreken, ook voor Google en "
                "andere crawlers die JavaScript uitvoeren."
            ),
            recommendation=(
                "Open de pagina met de browserconsole (F12) en laat de developer de fouten herstellen; bij een "
                "mislukt verzoek: controleer de URL, CORS en de firewall."
            ),
            details={"count": len(own), "console_error_count": console_count, "errors": errors[:MAX_EXAMPLES],
                     "requests": requests[:MAX_EXAMPLES], "unlisted": unlisted},
        )


# --- techniek: kapotte scripts (T11.2) -------------------------------------------

def _broken_scripts(_p: LaunchScanPage, data: Rendered) -> dict[str, Item] | None:
    items = _failed_requests(data, frozenset({"script"}))
    if items is None:
        return None
    return {_without_query(item["url"]): {k: item[k] for k in ("url", "status", "reason")} for item in items}


def rule_page_js_broken(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """T11.2: pagina's waar een script niet laadt (status ≥ 400 of netwerkfout).

    Het bestand zelf kan in de nulmeting al het punt js_broken (T11.1) hebben; dit punt gaat over
    de pagina's die er last van hebben. Sjabloonregel per script.
    """
    for p, items, details in _template_hits(pages, _broken_scripts, key="files"):
        yield _issue(
            "page_js_broken", "hoog", page=p,
            title=f"{len(items)} script(s) laden niet {_where(p, details)}",
            description=(
                "In de browser laadt een script van de pagina niet (foutstatus of netwerkfout). Wat dat script "
                "doet (menu, formulier, slider, tracking, inhoud) werkt dan niet. Staat het bestand ook bij "
                "'JavaScript-bestand geeft een fout', dan is dit de lijst van pagina's die er last van hebben."
            ),
            recommendation=(
                "Herstel het script of haal de verwijzing weg (vaak een verwijderde plugin, een oud themabestand "
                "of een verlopen externe dienst)."
            ),
            details=details,
        )


# --- content: achtergrondafbeeldingen (C1.4) ---------------------------------------

def _background_images(_p: LaunchScanPage, data: Rendered) -> dict[str, Item] | None:
    value = data.get("background_images")
    if not isinstance(value, list):
        return None
    out: dict[str, Item] = {}
    for item in value:
        if isinstance(item, dict) and str(item.get("url") or "").strip():
            url = str(item["url"]).strip()
            out.setdefault(url, {"url": url, "selector": item.get("selector")})
    return out


def rule_background_image_no_alt(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """C1.4: achtergrondafbeeldingen (CSS) zonder tekstalternatief; sjabloonregel per afbeelding."""
    for p, items, details in _template_hits(pages, _background_images, key="images"):
        yield _issue(
            "background_image_no_alt", "laag", page=p,
            title=f"{len(items)} achtergrondafbeelding(en) zonder tekstalternatief {_where(p, details)}",
            description=(
                "Een afbeelding staat als CSS-achtergrond op de pagina en heeft geen tekstalternatief. "
                "Zoekmachines, AI-bots en schermlezers weten dan niet wat erop staat."
            ),
            recommendation=(
                "Draagt de afbeelding inhoud over, gebruik dan een gewone <img> met alt-tekst, of geef het element "
                "role=\"img\" en een aria-label. Puur decoratief: zo laten."
            ),
            details=details,
        )


# --- performance: mobiel (P8.2–P8.4) ---------------------------------------------

def rule_mobile_small_text(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """P8.2: meer dan 40% van de tekst onder 12 px; sitebreed als het op een groot deel speelt."""
    checked: list[LaunchScanPage] = []
    failing: list[tuple[LaunchScanPage, dict[str, Any]]] = []
    for p in pages:
        data = _rendered(p)
        share = _number(data, "small_text_share") if data is not None else None
        if share is None:
            continue
        checked.append(p)
        if share > SMALL_TEXT_MAX_SHARE:
            failing.append((p, {"small_text_share": round(share, 3), "max_share": SMALL_TEXT_MAX_SHARE}))
    if not failing:
        return
    description = (
        "Een groot deel van de tekst is op een telefoon kleiner dan 12 pixels; bezoekers moeten inzoomen om het "
        "te lezen. Google beoordeelt de site op de mobiele versie."
    )
    recommendation = (
        "Gebruik op mobiel minstens 16 pixels voor lopende tekst en 12 pixels voor kleine tekst (thema-instellingen "
        "voor typografie)."
    )
    rows = failing
    if is_site_wide(len(failing), len(checked)):
        yield _issue(
            "mobile_small_text", "middel", page=None,
            title=f"Tekst te klein op mobiel op {len(rows)} van de {len(checked)} pagina's",
            description=description,
            recommendation=recommendation,
            details={"page_count": len(rows), "total": len(checked), "max_share": SMALL_TEXT_MAX_SHARE,
                     "pages": [{"url": p.url, "small_text_share": d["small_text_share"]} for p, d in rows[:MAX_EXAMPLES]]},
        )
        return
    for p, details in rows:
        yield _issue(
            "mobile_small_text", "middel", page=p,
            title=f"Tekst te klein op mobiel ({round(details['small_text_share'] * 100)}% onder 12 px) op {p.path}",
            description=description,
            recommendation=recommendation,
            details=details,
        )


def _tap_targets(data: Rendered) -> tuple[int, int, list[str]] | None:
    """(te kleine tikdoelen, alle tikdoelen, voorbeelden) of None (niet gemeten).

    Het aantal komt uit `small_tap_target_count`; ontbreekt dat, dan uit de lijst.
    """
    total = _int(data, "tap_target_count")
    value = data.get("small_tap_targets")
    targets = list(dict.fromkeys(str(t).strip() for t in value if str(t or "").strip())) if isinstance(value, list) else []
    small = _int(data, "small_tap_target_count")
    if small is None and isinstance(value, list):
        small = len(targets)
    if total is None or small is None:
        return None
    return small, total, targets


def _too_many_small(small: int, total: int) -> bool:
    return small > TAP_TARGETS_MIN and small > TAP_TARGETS_MAX_SHARE * total


def rule_mobile_tap_targets(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """P8.3: meer dan 5 te kleine tikdoelen én meer dan 10% van alle tikdoelen.

    Sjabloonregel per tikdoel, over de pagina's die de drempel halen: dezelfde te kleine knoppen
    (menu, voet) op een groot deel van de gecontroleerde pagina's worden één sitebreed punt. Een
    pagina houdt een eigen punt als de te kleine tikdoelen buiten het sjabloon de drempel nog halen.
    """
    checked = 0
    failing: list[tuple[LaunchScanPage, int, int, list[str]]] = []
    for p in pages:
        data = _rendered(p)
        measured = _tap_targets(data) if data is not None else None
        if measured is None:
            continue
        checked += 1
        small, total, targets = measured
        if _too_many_small(small, total):
            failing.append((p, small, total, targets))
    if not failing:
        return
    on_pages: dict[str, list[LaunchScanPage]] = defaultdict(list)
    for p, _s, _t, targets in failing:
        for target in targets:
            on_pages[target].append(p)
    template = {t for t, found in on_pages.items() if is_site_wide(len(found), checked)}
    description = (
        "Knoppen en links zijn op een telefoon te klein of liggen te dicht op elkaar, waardoor bezoekers er "
        "gemakkelijk naast tikken."
    )
    recommendation = (
        "Maak knoppen en links op mobiel minstens 48 × 48 pixels (inclusief ruimte eromheen) en zet er minstens "
        "8 pixels tussen."
    )
    if template:
        targets = sorted(template)
        found = _pages_of(on_pages, template)
        yield _issue(
            "mobile_tap_targets", "laag", page=None,
            title=f"{len(targets)} te kleine tikdoel(en) op {len(found)} pagina's (sjabloon)",
            description=description,
            recommendation=recommendation,
            details={"targets": targets[:MAX_EXAMPLES], "count": len(targets), "page_count": len(found),
                     "total": checked, "pages": _paths(found)},
        )
    for p, small, total, targets in failing:
        own = [t for t in targets if t not in template]
        count = small - (len(targets) - len(own))
        if not _too_many_small(count, total):
            continue
        yield _issue(
            "mobile_tap_targets", "laag", page=p,
            title=f"{count} te kleine tikdoelen op mobiel op {p.path}",
            description=description,
            recommendation=recommendation,
            details={"count": count, "tap_target_count": total, "share": round(count / total, 3) if total else None,
                     "targets": own[:MAX_EXAMPLES]},
        )


def rule_mobile_content_width(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """P8.4: de pagina is breder dan het scherm (meer dan 5 px); sitebreed als het op een groot deel speelt."""
    checked: list[LaunchScanPage] = []
    failing: list[tuple[LaunchScanPage, dict[str, Any]]] = []
    for p in pages:
        data = _rendered(p)
        if data is None:
            continue
        scroll, viewport = _int(data, "scroll_width"), _int(data, "viewport_width")
        if scroll is None or viewport is None or viewport <= 0:
            continue
        checked.append(p)
        if scroll > viewport + CONTENT_WIDTH_TOLERANCE_PX:
            failing.append((p, {"scroll_width": scroll, "viewport_width": viewport}))
    if not failing:
        return
    description = (
        "De inhoud is breder dan het scherm van een telefoon; bezoekers moeten horizontaal scrollen en Google "
        "beoordeelt de pagina als niet goed bruikbaar op mobiel."
    )
    recommendation = (
        "Zoek het te brede element (tabel, afbeelding, iframe, embed of een vaste breedte in de CSS) en maak het "
        "responsive, bijv. met max-width: 100%."
    )
    rows = failing
    if is_site_wide(len(failing), len(checked)):
        yield _issue(
            "mobile_content_width", "middel", page=None,
            title=f"Inhoud breder dan het scherm op mobiel op {len(rows)} van de {len(checked)} pagina's",
            description=description,
            recommendation=recommendation,
            details={"page_count": len(rows), "total": len(checked),
                     "pages": [{"url": p.url, **d} for p, d in rows[:MAX_EXAMPLES]]},
        )
        return
    for p, details in rows:
        yield _issue(
            "mobile_content_width", "middel", page=p,
            title=f"Inhoud {details['scroll_width']} px breed op een scherm van {details['viewport_width']} px op {p.path}",
            description=description,
            recommendation=recommendation,
            details=details,
        )


# Alle regels geven niets zolang `facts["rendered"]` ontbreekt.
MODULE_RULES: list[Any] = [
    rule_rendered_h1,
    rule_js_only_content,
    rule_js_changes_indexing,
    rule_js_errors,
    rule_page_js_broken,
    rule_background_image_no_alt,
    rule_mobile_small_text,
    rule_mobile_tap_targets,
    rule_mobile_content_width,
]
# De sitemap-monitor draait geen browser.
MODULE_PAGE_RULES: list[Any] = []


def generate_rendered_issues(pages: list[Any]) -> list[dict[str, Any]]:
    """Alle actiepunten van de browsercontrole voor deze pagina's (types uit `TYPES`)."""
    ctx: dict[str, Any] = {"ai_checks": {}}
    issues: list[dict[str, Any]] = []
    for rule in MODULE_RULES:
        issues.extend(issue for issue in rule(pages, ctx) if issue.get("issue_type") in TYPES)
    return issues
