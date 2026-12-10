"""Fase 1-regels uit het blok On-page van de scanlijst (O-codes).

Wordt geïmporteerd door `issues.py` (na de helpers daar); importeer de regels via dat bestand.
Controles aanmelden gaat met `TYPES`, `SINCE`, `MODULE_RULES` en `MODULE_PAGE_RULES` (zie `issues.py`).
"""
from __future__ import annotations

import re
import unicodedata
from types import SimpleNamespace
from typing import Any, Iterable

from app.db.models import LaunchScanPage
from app.features.launch_checklist.services.discovery import clean_url, url_key
from app.features.launch_checklist.services.issues import (
    META_MIN,
    TITLE_MAX,
    TITLE_MIN,
    Issue,
    _is_home,
    _is_indexable_html,
    _issue,
    fact,
)
from app.features.launch_checklist.services.page_types import _last_segment, find_landing_series
from app.features.launch_checklist.services.pixel_width import description_width, title_width
from app.features.launch_checklist.services.places import _slug, detect_place

# Zoveel koppen van de kopstructuur gaan mee in de details.
OUTLINE_MAX = 12

# Pixelgrenzen in de zoekresultaten (geschat met pixel_width.py).
TITLE_PX_MIN, TITLE_PX_MAX = 200, 561
META_PX_MIN = 400
H1_MAX = 70

TYPES: dict[str, dict[str, str]] = {
    "title_multiple": {"label": "Meerdere title-tags", "category": "on-page"},
    "title_px_short": {"label": "Title smaller dan 200 pixels", "category": "on-page"},
    "title_px_long": {"label": "Title breder dan 561 pixels", "category": "on-page"},
    "title_equals_h1": {"label": "Title gelijk aan de H1", "category": "on-page"},
    "title_outside_head": {"label": "Title buiten de head", "category": "on-page"},
    "meta_px_short": {"label": "Meta description smaller dan 400 pixels", "category": "on-page"},
    "meta_multiple": {"label": "Meerdere meta descriptions", "category": "on-page"},
    "meta_outside_head": {"label": "Meta description buiten de head", "category": "on-page"},
    "h1_too_long": {"label": "H1 langer dan 70 tekens", "category": "on-page"},
    "h1_image_only": {"label": "H1 bestaat alleen uit een afbeelding", "category": "on-page"},
    "h1_no_place": {"label": "Plaatsnaam ontbreekt in de H1", "category": "on-page"},
    "og_url_mismatch": {"label": "og:url wijkt af van de canonical", "category": "on-page"},
    "twitter_card_incomplete": {"label": "X (Twitter)-card ontbreekt of is onvolledig", "category": "on-page"},
}
SINCE: dict[str, int] = {issue_type: 4 for issue_type in TYPES}
# Ronde 3.
TYPES["serp_title_mismatch"] = {"label": "Google toont een andere titel dan de title-tag", "category": "on-page"}
SINCE["serp_title_mismatch"] = 5


def _norm(text: str | None) -> str:
    """Kleine letters en enkele spaties (voor 'gelijk na normalisatie')."""
    return " ".join((text or "").split()).lower()


def _first_h1(page: LaunchScanPage) -> str:
    if not (page.h1_count or 0):
        return ""
    return str((page.h1 or [""])[0] or "").strip()


def rule_h1_not_first(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """O3.5: de pagina heeft een H1, maar de eerste kop in de inhoud is een lagere kop.

    `heading_levels` telt H2–H6 alleen buiten menu, kop en voet; ontbreekt de lijst
    (oudere scan), dan slaan we de pagina over.
    """
    for p in pages:
        if not _is_indexable_html(p) or (p.h1_count or 0) < 1:
            continue
        levels = fact(p, "heading_levels")
        if not isinstance(levels, list) or not levels or levels[0] == 1:
            continue
        first = levels[0]
        yield _issue(
            "h1_not_first", "laag", page=p,
            title=f"H1 staat niet bovenaan in de kopstructuur op {p.path}",
            description=(
                f"De eerste kop in de inhoud is een H{first}; de H1 komt pas daarna. Zoekmachines en "
                "AI-systemen lezen de koppen als inhoudsopgave van de pagina."
            ),
            recommendation=f"Maak de H1 de eerste kop van de pagina, of maak van de H{first} erboven gewone tekst.",
            details={"first_heading": first, "outline": levels[:OUTLINE_MAX]},
        )


def rule_title_tags(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """O1.5–O1.9: meerdere titles, pixelbreedte, title gelijk aan de H1, title buiten de head.

    De pixelregels vullen de tekenregels uit `rule_onpage` aan: gaat 'title te kort' of
    'title te lang' al af, dan geen tweede punt voor hetzelfde probleem. Staat er een
    tweede title in de body, dan is dat één punt ('meerdere title-tags').
    """
    for p in pages:
        if not _is_indexable_html(p):
            continue
        count = fact(p, "title_count")
        in_body = fact(p, "title_in_body") is True
        if isinstance(count, int) and count > 1:
            yield _issue(
                "title_multiple", "middel", page=p,
                title=f"{count} title-tags op {p.path}",
                description=(
                    f"De pagina heeft {count} <title>-tags"
                    + (", waarvan minstens één buiten de <head>." if in_body else ".")
                    + " Zoekmachines kiezen er dan zelf één, en dat is niet altijd de bedoelde."
                ),
                recommendation="Houd één <title> in de <head> over; zoek in het thema of de plugins waar de tweede vandaan komt.",
                details={"count": count, "in_body": in_body},
            )
        elif in_body:
            yield _issue(
                "title_outside_head", "middel", page=p,
                title=f"Title buiten de head op {p.path}",
                description=(
                    "De <title> staat in de <body> in plaats van in de <head>. Zoekmachines kunnen hem dan "
                    "negeren en zelf een titel kiezen."
                ),
                recommendation="Zet de <title> in de <head>; vaak plaatst een plugin of los stuk HTML hem verkeerd.",
                details={"title": p.title},
            )

        if not p.title:
            continue
        length = p.title_length or 0
        if TITLE_MIN <= length <= TITLE_MAX:
            width = title_width(p.title)
            if width < TITLE_PX_MIN:
                yield _issue(
                    "title_px_short", "laag", page=p,
                    title=f"Title smaller dan {TITLE_PX_MIN} pixels ({width} px) op {p.path}",
                    description=(
                        f"\"{p.title}\" is in de zoekresultaten ongeveer {width} pixels breed. Met smalle "
                        "letters benut de title de ruimte niet, ook al is het aantal tekens goed."
                    ),
                    recommendation="Maak de title beschrijvender, bijvoorbeeld met de plaats, een voordeel of de merknaam.",
                    details={"title": p.title, "length": length, "width_px": width},
                )
            elif width > TITLE_PX_MAX:
                yield _issue(
                    "title_px_long", "laag", page=p,
                    title=f"Title breder dan {TITLE_PX_MAX} pixels ({width} px) op {p.path}",
                    description=(
                        f"\"{p.title}\" is in de zoekresultaten ongeveer {width} pixels breed. Met brede "
                        "letters en hoofdletters wordt hij afgekapt, ook al is het aantal tekens goed."
                    ),
                    recommendation="Kort de title in of gebruik minder hoofdletters; zet het belangrijkste zoekwoord vooraan.",
                    details={"title": p.title, "length": length, "width_px": width},
                )

        h1 = _first_h1(p)
        if h1 and _norm(p.title) == _norm(h1):
            yield _issue(
                "title_equals_h1", "laag", page=p,
                title=f"Title gelijk aan de H1 op {p.path}",
                description=(
                    f"De title en de H1 zijn allebei \"{p.title}\". Twee verschillende formuleringen geven "
                    "zoekmachines meer context en meer kans op verwante zoekwoorden."
                ),
                recommendation="Schrijf de title voor de zoekresultaten (zoekwoord + reden om te klikken) en de H1 voor de bezoeker op de pagina.",
                details={"title": p.title, "h1": h1},
            )


def rule_meta_tags(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """O2.3, O2.6 en O2.7: smalle meta description, meerdere meta descriptions, buiten de head."""
    for p in pages:
        if not _is_indexable_html(p):
            continue
        count = fact(p, "meta_description_count")
        in_body = fact(p, "meta_description_in_body") is True
        if isinstance(count, int) and count > 1:
            yield _issue(
                "meta_multiple", "middel", page=p,
                title=f"{count} meta descriptions op {p.path}",
                description=(
                    f"De pagina heeft {count} meta descriptions"
                    + (", waarvan minstens één buiten de <head>." if in_body else ".")
                    + " Vaak zetten het thema en een SEO-plugin er allebei een; zoekmachines kiezen dan zelf."
                ),
                recommendation="Laat één bron (meestal het SEO-plugin) de meta description zetten en haal de andere weg.",
                details={"count": count, "in_body": in_body},
            )
        elif in_body:
            yield _issue(
                "meta_outside_head", "middel", page=p,
                title=f"Meta description buiten de head op {p.path}",
                description=(
                    "De meta description staat in de <body> in plaats van in de <head>; zoekmachines "
                    "lezen hem daar niet."
                ),
                recommendation="Zet de meta description in de <head>; vaak plaatst een plugin of los stuk HTML hem verkeerd.",
                details={"meta_description": p.meta_description},
            )

        if p.meta_description and (p.meta_description_length or 0) >= META_MIN:
            width = description_width(p.meta_description)
            if width < META_PX_MIN:
                yield _issue(
                    "meta_px_short", "laag", page=p,
                    title=f"Meta description smaller dan {META_PX_MIN} pixels ({width} px) op {p.path}",
                    description=(
                        f"De meta description is in de zoekresultaten ongeveer {width} pixels breed en "
                        "benut de beschikbare ruimte niet."
                    ),
                    recommendation="Breid de meta description uit met een voordeel en een reden om te klikken.",
                    details={"meta_description": p.meta_description,
                             "length": p.meta_description_length, "width_px": width},
                )


def rule_h1_text(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """O3.4 en O3.6: H1 te lang, of een H1 die alleen uit een afbeelding bestaat.

    Een H1 met alleen een afbeelding heeft lege tekst; die pagina krijgt daarom alleen
    'H1 bestaat alleen uit een afbeelding' en geen andere punten over de H1-tekst.
    """
    for p in pages:
        if not _is_indexable_html(p) or not (p.h1_count or 0):
            continue
        if fact(p, "h1_alt_only") is True:
            alt = fact(p, "h1_img_alt")
            yield _issue(
                "h1_image_only", "laag", page=p,
                title=f"H1 bestaat alleen uit een afbeelding op {p.path}",
                description=(
                    "De H1 bevat geen tekst, alleen een afbeelding (vaak het logo)"
                    + (f" met alt-tekst \"{alt}\"." if alt else ".")
                    + " Zoekmachines lezen de alt-tekst wel, maar een tekstkop beschrijft het onderwerp beter."
                ),
                recommendation="Maak van de H1 een tekstkop die het onderwerp van de pagina beschrijft; haal het logo uit de H1.",
                details={"alt": alt},
            )
            continue
        h1 = _first_h1(p)
        if len(h1) > H1_MAX:
            yield _issue(
                "h1_too_long", "laag", page=p,
                title=f"H1 te lang ({len(h1)} tekens) op {p.path}",
                description=f"De H1 \"{h1}\" is langer dan {H1_MAX} tekens; een korte kop is duidelijker voor bezoeker en zoekmachine.",
                recommendation=f"Kort de H1 in tot maximaal {H1_MAX} tekens; verplaats de rest naar een intro of subkop.",
                details={"h1": h1, "length": len(h1)},
            )


def _place_key(text: str) -> str:
    """'Wijk bij Duurstede' / 'wijk-bij-duurstede' / 'Den-Haag' → '-wijk-bij-duurstede-' (zonder accenten)."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c))
    return f"-{_slug(plain)}-"


def landing_places(pages: list[LaunchScanPage]) -> list[tuple[LaunchScanPage, str]]:
    """[(pagina, plaats-slug uit de URL)] voor pagina's in een reeks landingspagina's.

    `find_landing_series` geeft alleen de pagina's; de plaats is het deel van het laatste
    URL-segment na de gemeenschappelijke stam (/seo-bureau-<plaats>/).
    """
    # `detect_place` leest page_type en signals; niet elk pagina-object heeft die velden.
    views = [
        SimpleNamespace(url=p.url, title=p.title, h1=p.h1, page_type=getattr(p, "page_type", None),
                        signals=getattr(p, "signals", None), page=p)
        for p in pages
    ]
    series = find_landing_series(views)
    stems: set[tuple[str, str]] = set()
    for v in series:
        place = detect_place(v)
        if not place:
            continue
        parent, segment = _last_segment(v.url)
        suffix = f"-{_slug(place)}"
        if segment.endswith(suffix) and len(segment) > len(suffix):
            stems.add((parent, segment[: -len(suffix)]))
    out: list[tuple[LaunchScanPage, str]] = []
    for v in series:
        parent, segment = _last_segment(v.url)
        matching = [stem for stem_parent, stem in stems if stem_parent == parent and segment.startswith(stem + "-")]
        if matching:
            out.append((v.page, segment[len(max(matching, key=len)) + 1:]))
    return out


def rule_h1_no_place(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """O3.9: in een reeks landingspagina's (/dienst-<plaats>/) staat de plaats niet in de H1."""
    candidates = [
        p for p in pages
        if _is_indexable_html(p) and _first_h1(p) and fact(p, "h1_alt_only") is not True
    ]
    for p, place in landing_places(candidates):
        h1 = _first_h1(p)
        if _place_key(place) in _place_key(h1):
            continue
        name = place.replace("-", " ")
        yield _issue(
            "h1_no_place", "laag", page=p,
            title=f"Plaatsnaam ontbreekt in de H1 op {p.path}",
            description=(
                f"De pagina hoort bij een reeks landingspagina's per plaats en de URL noemt \"{name}\", "
                f"maar de H1 \"{h1}\" niet. Zonder plaats in de H1 lijkt de pagina op de andere uit de reeks."
            ),
            recommendation=f"Neem de plaatsnaam (\"{name}\") op in de H1, net als op de andere pagina's uit de reeks.",
            details={"place": place, "h1": h1},
        )


def rule_og_url(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """O4.2: og:url en canonical zijn allebei gevuld, maar wijzen naar verschillende URL's."""
    for p in pages:
        if not _is_indexable_html(p):
            continue
        base = p.final_url or p.url
        og_url = clean_url(str((p.open_graph or {}).get("og:url") or ""), base)
        canonical = clean_url(p.canonical or "", base)
        if not og_url or not canonical or url_key(og_url) == url_key(canonical):
            continue
        yield _issue(
            "og_url_mismatch", "laag", page=p,
            title=f"og:url wijkt af van de canonical op {p.path}",
            description=(
                f"og:url wijst naar {og_url}, de canonical naar {canonical}. Bij delen op social media "
                "worden likes en shares dan aan een andere URL gekoppeld."
            ),
            recommendation="Laat og:url dezelfde URL gebruiken als de canonical (in het SEO-plugin gaat dat meestal vanzelf).",
            details={"og_url": og_url, "canonical": canonical},
        )


def _twitter_gaps(page: LaunchScanPage) -> list[str] | None:
    """Ontbrekende X-cardtags van de pagina; None = niet gecontroleerd (geen gegevens)."""
    twitter = fact(page, "twitter")
    if not isinstance(twitter, dict):
        return None
    og = page.open_graph or {}

    def has(source: dict[str, Any], tag: str) -> bool:
        return bool(str(source.get(tag) or "").strip())

    gaps = []
    if not has(twitter, "twitter:card"):
        gaps.append("twitter:card")
    # X valt voor titel en afbeelding terug op Open Graph.
    if not has(twitter, "twitter:title") and not has(og, "og:title"):
        gaps.append("twitter:title")
    if not has(twitter, "twitter:image") and not has(og, "og:image"):
        gaps.append("twitter:image")
    return gaps


def rule_twitter_card(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """O4.3: X (Twitter)-card ontbreekt of is onvolledig; één sitebreed punt (zoals Open Graph)."""
    checked: list[tuple[LaunchScanPage, list[str]]] = []
    for p in pages:
        if not _is_indexable_html(p):
            continue
        gaps = _twitter_gaps(p)
        if gaps is not None:
            checked.append((p, gaps))
    incomplete = [(p, gaps) for p, gaps in checked if gaps]
    if not incomplete:
        return
    missing = {tag: sum(1 for _, gaps in incomplete if tag in gaps)
               for tag in ("twitter:card", "twitter:title", "twitter:image")}
    home_lacks = any(_is_home(p) for p, _ in incomplete)
    severity = "middel" if home_lacks or 2 * len(incomplete) >= len(checked) else "laag"
    parts = [f"{n}× geen {tag}" for tag, n in missing.items() if n]
    yield _issue(
        "twitter_card_incomplete", severity, page=None,
        title=f"X (Twitter)-card ontbreekt of is onvolledig op {len(incomplete)} pagina('s)",
        description=(
            f"Van de {len(checked)} gecontroleerde pagina's: {', '.join(parts)}"
            " (titel en afbeelding tellen ook mee als og:title of og:image er is; daar valt X op terug)."
            + (" Ook de homepage heeft geen volledige card." if home_lacks else "")
            + " Bij delen op X verschijnt dan een kale link zonder titel of afbeelding."
        ),
        recommendation=(
            "Laat het SEO-plugin of thema op elke pagina twitter:card (bijv. summary_large_image) zetten, "
            "met og:title en og:image of de twitter:-varianten."
        ),
        details={
            "total": len(checked),
            "missing": missing,
            "urls": [p.url for p, _ in incomplete[:50]],
        },
    )


# --- ronde 3: titel in de zoekresultaten -------------------------------------

# Scheidingstekens vóór een merknaam-achtervoegsel ("Dakdekker Utrecht | Bedrijf").
BRAND_SEPARATORS = (" | ", " - ", " – ", " · ")
_ELLIPSES = ("...", "…")
_NON_WORD = re.compile(r"[\W_]+")


def _title_key(text: str) -> str:
    """Vergelijkingssleutel: kleine letters, zonder leestekens, enkele spaties."""
    return " ".join(_NON_WORD.sub(" ", (text or "").casefold()).split())


def strip_brand(title: str) -> str:
    """Title zonder het deel na het laatste scheidingsteken (meestal de merknaam)."""
    text = (title or "").strip()
    cut = max(text.rfind(sep) for sep in BRAND_SEPARATORS)
    return text[:cut].strip() if cut > 0 else text


def _contains(a: str, b: str) -> bool:
    """Staat de ene sleutel als hele woorden in de andere?"""
    return bool(a and b) and (f" {a} " in f" {b} " or f" {b} " in f" {a} ")


def is_serp_title_rewrite(serp_title: str, title: str) -> bool:
    """Wijkt de titel in Google wezenlijk af van de title-tag?

    Niet bij verschillen in hoofdletters, leestekens of witruimte; niet als de ene de andere bevat
    nadat een merknaam-achtervoegsel is weggehaald (Google voegt de merknaam vaak zelf toe of laat
    hem weg); niet als Google de title alleen heeft afgekapt ("…" en de rest is het begin van de title).
    """
    serp, own = (serp_title or "").strip(), (title or "").strip()
    if not serp or not own or _title_key(serp) == _title_key(own):
        return False
    if _contains(_title_key(strip_brand(serp)), _title_key(strip_brand(own))):
        return False
    for ellipsis in _ELLIPSES:
        if serp.endswith(ellipsis):
            rest = _title_key(serp[: -len(ellipsis)])
            if rest and _title_key(own).startswith(rest):
                return False
    return True


def rule_serp_title(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """O1.11: Google toont de pagina met een andere titel dan de title-tag (`facts["serp_title"]`)."""
    for p in pages:
        if not _is_indexable_html(p) or not p.title:
            continue
        serp = fact(p, "serp_title")
        if not isinstance(serp, dict):
            continue
        shown = str(serp.get("title") or "").strip()
        if not is_serp_title_rewrite(shown, p.title):
            continue
        keyword = serp.get("keyword")
        yield _issue(
            "serp_title_mismatch", "laag", page=p,
            title=f"Google toont een andere titel dan de title-tag op {p.path}",
            description=(
                "In de zoekresultaten" + (f" (zoekwoord \"{keyword}\")" if keyword else "")
                + f" staat \"{shown}\", terwijl de title-tag \"{p.title}\" is. Google herschrijft de title "
                "als hij te lang is, niet goed bij de inhoud van de pagina past of vol zoekwoorden staat. "
                "De titel in de zoekresultaten is dan niet meer in eigen hand."
            ),
            recommendation=(
                "Schrijf een title die de pagina in maximaal ±60 tekens beschrijft, met het belangrijkste "
                "zoekwoord één keer vooraan en de merknaam achteraan; laat hem aansluiten op de H1. Kijk "
                "naar de titel die Google kiest: die laat zien wat Google als onderwerp ziet."
            ),
            details={"title": p.title, "serp_title": shown, "source": serp.get("source"), "keyword": keyword},
        )


MODULE_RULES = [
    rule_title_tags,
    rule_meta_tags,
    rule_h1_text,
    rule_h1_no_place,
    rule_og_url,
    rule_twitter_card,
    rule_serp_title,
]
# Zonder rule_h1_no_place: een reeks landingspagina's is niet te zien aan één pagina.
MODULE_PAGE_RULES = [
    rule_title_tags,
    rule_meta_tags,
    rule_h1_text,
    rule_og_url,
    rule_twitter_card,
    rule_serp_title,
]
