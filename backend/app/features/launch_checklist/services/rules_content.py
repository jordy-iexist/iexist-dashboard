"""Fase 1-regels uit het blok Content van de scanlijst (C-codes).

Wordt geïmporteerd door `issues.py` (na de helpers daar); importeer de regels via dat bestand.
Controles aanmelden gaat met `TYPES`, `SINCE`, `MODULE_RULES` en `MODULE_PAGE_RULES` (zie `issues.py`).
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Iterable

from app.db.models import LaunchScanPage
from app.features.launch_checklist.services.issues import (
    Issue,
    _is_home,
    _is_indexable_html,
    _issue,
    fact,
    is_template_share,
)

TYPES: dict[str, dict[str, str]] = {
    "images_empty_alt": {"label": "Afbeeldingen met lege alt-tekst", "category": "content"},
    "images_long_alt": {"label": "Alt-tekst langer dan 100 tekens", "category": "content"},
    "images_no_dimensions": {"label": "Afbeeldingen zonder breedte en hoogte", "category": "content"},
    "raw_html_few_words": {"label": "Minder dan 150 woorden in de ruwe HTML", "category": "content"},
    "duplicate_content": {"label": "Exact dezelfde tekst op meerdere pagina's", "category": "content"},
    "near_duplicate_content": {"label": "Bijna dezelfde tekst als een andere pagina", "category": "content"},
    "soft_404": {"label": "Pagina lijkt een foutpagina (soft 404)", "category": "content"},
    "hard_to_read": {"label": "Tekst is moeilijk leesbaar", "category": "content"},
    "very_hard_to_read": {"label": "Tekst is zeer moeilijk leesbaar", "category": "content"},
}
SINCE: dict[str, int] = {issue_type: 4 for issue_type in TYPES}
# Ronde 3.
TYPES["image_wrong_size"] = {"label": "Afbeelding groter geladen dan getoond", "category": "content"}
SINCE["image_wrong_size"] = 5

# Grenzen voor de prioriteit (de afbeeldingsronde meldt alles boven 100 KiB).
IMAGE_VERY_LARGE_BYTES = 500 * 1024
IMAGE_MANY = 5
MAX_IMAGE_DETAILS = 20
MAX_TEMPLATE_PAGES = 20


def _kb(size: int) -> str:
    return f"{round(size / 1024)} kB"


def rule_placeholder_text(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """C4.1: "lorem ipsum" in de zichtbare tekst."""
    for p in pages:
        if not _is_indexable_html(p):
            continue
        snippet = fact(p, "placeholder_text")
        if not isinstance(snippet, str) or not snippet.strip():
            continue
        yield _issue(
            "placeholder_text", "middel", page=p,
            title=f"Lorem ipsum op {p.path}",
            description=f"Op de pagina staat nog opvultekst: \"{snippet.strip()}\".",
            recommendation="Vervang de opvultekst door echte tekst, of haal het blok weg uit de pagina of het sjabloon.",
            details={"snippet": snippet.strip()},
        )


def large_images(page: LaunchScanPage) -> list[dict[str, Any]] | None:
    """Te grote afbeeldingen van de pagina ([{url, bytes}], uniek, grootste eerst); None = niet gecontroleerd."""
    raw = fact(page, "large_images")
    if not isinstance(raw, list):
        return None
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for row in raw:
        if not isinstance(row, dict) or not row.get("url") or row["url"] in seen:
            continue
        seen.add(row["url"])
        out.append({"url": row["url"], "bytes": int(row.get("bytes") or 0)})
    out.sort(key=lambda r: -r["bytes"])
    return out


def _page_issue(p: LaunchScanPage, images: list[dict[str, Any]]) -> Issue:
    count = len(images)
    biggest = images[0]["bytes"]
    severity = "middel" if count >= IMAGE_MANY or biggest > IMAGE_VERY_LARGE_BYTES else "laag"
    return _issue(
        "image_too_large", severity, page=p,
        title=f"{count} afbeelding(en) groter dan 100 kB op {p.path}",
        description=(
            f"De grootste is {_kb(biggest)}. Grote afbeeldingen maken de pagina traag, vooral op mobiel."
        ),
        recommendation=(
            "Verklein de afbeeldingen tot de afmeting waarop ze getoond worden en sla ze op als WebP of AVIF "
            "(bijv. met een plugin als ShortPixel of Imagify)."
        ),
        details={"images": images[:MAX_IMAGE_DETAILS], "count": count},
    )


def rule_image_too_large(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """C1.7: afbeeldingen boven 100 kB.

    Sjabloonregel: staat dezelfde afbeelding op meer dan max(10, 30%) van de
    gecontroleerde pagina's (logo, footerbeeld), dan één sitebreed punt voor die
    afbeelding en telt hij niet mee in de punten per pagina.
    """
    checked: list[tuple[LaunchScanPage, list[dict[str, Any]]]] = []
    for p in pages:
        if not _is_indexable_html(p):
            continue
        images = large_images(p)
        if images is not None:
            checked.append((p, images))
    if not checked:
        return

    on_pages: dict[str, list[LaunchScanPage]] = defaultdict(list)
    sizes: dict[str, int] = {}
    for p, images in checked:
        for image in images:
            on_pages[image["url"]].append(p)
            sizes[image["url"]] = max(sizes.get(image["url"], 0), image["bytes"])
    template = {url for url, found in on_pages.items() if is_template_share(len(found), len(checked))}

    for url in sorted(template, key=lambda u: -sizes[u]):
        found = on_pages[url]
        size = sizes[url]
        yield _issue(
            "image_too_large", "middel" if size > IMAGE_VERY_LARGE_BYTES else "laag", page=None,
            title=f"Afbeelding van {_kb(size)} op {len(found)} pagina's",
            description=(
                f"Dezelfde afbeelding ({url}) staat op {len(found)} van de {len(checked)} pagina's, "
                "waarschijnlijk in het sjabloon (logo, kop of voet). Eén keer verkleinen helpt de hele site."
            ),
            recommendation="Verklein de afbeelding tot de afmeting waarop hij getoond wordt en sla hem op als WebP of AVIF.",
            details={"image": url, "bytes": size, "page_count": len(found),
                     "pages": [p.url for p in found[:MAX_TEMPLATE_PAGES]]},
        )

    for p, images in checked:
        own = [image for image in images if image["url"] not in template]
        if own:
            yield _page_issue(p, own)


def rule_image_too_large_page(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """C1.7 per losse pagina (sitemap-monitor): zonder sjabloonregel."""
    for p in pages:
        if not _is_indexable_html(p):
            continue
        images = large_images(p)
        if images:
            yield _page_issue(p, images)


# --- ronde 2 ----------------------------------------------------------------

EMPTY_ALT_MIN = 3
LONG_ALT_MAX = 100
NO_DIMENSIONS_MANY = 10
RAW_HTML_MIN_WORDS = 150
MAX_DUPLICATES = 20
NEAR_DUPLICATE_DISTANCE = 3
MAX_NEAR_DUPLICATES = 5
SOFT_404_MAX_WORDS = 200
# Flesch-Douma: 0–100, hoger = makkelijker; 60–70 is gewone schrijftaal.
FLESCH_HARD, FLESCH_VERY_HARD = 50, 30
# Op een paar zinnen zegt de score weinig.
READABILITY_MIN_SENTENCES = 5

_SOFT_404_RE = re.compile(
    r"niet\s+gevonden|pagina\s+bestaat\s+niet|\b404\b|not\s+found|\boeps\b", re.IGNORECASE
)


def rule_image_alt(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """C1.2 en C1.3: veel afbeeldingen met lege alt, en alt-teksten boven 100 tekens."""
    for p in pages:
        if not _is_indexable_html(p):
            continue
        empty = fact(p, "images_empty_alt")
        total = p.images_total or 0
        # alt="" is juist goed voor decoratieve afbeeldingen; alleen melden als het de meerderheid is.
        if isinstance(empty, int) and empty >= EMPTY_ALT_MIN and 2 * empty > total:
            yield _issue(
                "images_empty_alt", "laag", page=p,
                title=f"{empty} afbeelding(en) met lege alt-tekst op {p.path}",
                description=(
                    f"{empty} van de {total} afbeeldingen hebben alt=\"\". Dat is juist voor decoratieve "
                    "afbeeldingen (lijnen, achtergronden, iconen naast tekst), maar bij zoveel afbeeldingen "
                    "zitten er waarschijnlijk inhoudelijke tussen die nu onzichtbaar zijn voor zoekmachines "
                    "en schermlezers."
                ),
                recommendation="Geef de inhoudelijke afbeeldingen (producten, projecten, mensen) een beschrijvende alt-tekst; laat alt=\"\" alleen op decoratieve.",
                details={"empty": empty, "total": total},
            )
        long_count = fact(p, "images_long_alt_count")
        if isinstance(long_count, int) and long_count > 0:
            raw = fact(p, "images_long_alt", [])
            alts = [a for a in raw if isinstance(a, str)] if isinstance(raw, list) else []
            yield _issue(
                "images_long_alt", "laag", page=p,
                title=f"{long_count} alt-tekst(en) langer dan {LONG_ALT_MAX} tekens op {p.path}",
                description=(
                    f"{long_count} afbeelding(en) hebben een alt-tekst van meer dan {LONG_ALT_MAX} tekens. "
                    "Schermlezers lezen die helemaal voor, en lange alt-teksten lijken al snel op zoekwoordstapeling."
                ),
                recommendation=f"Beschrijf in maximaal {LONG_ALT_MAX} tekens wat er op de afbeelding staat.",
                details={"count": long_count, "alts": alts[:MAX_IMAGE_DETAILS]},
            )


def _no_dimensions_page_issue(p: LaunchScanPage, count: int) -> Issue:
    return _issue(
        "images_no_dimensions", "middel" if count >= NO_DIMENSIONS_MANY else "laag", page=p,
        title=f"{count} afbeelding(en) zonder breedte en hoogte op {p.path}",
        description=(
            f"{count} afbeelding(en) hebben geen width- en height-attribuut. De browser weet dan niet "
            "hoeveel ruimte hij moet vrijhouden, zodat de pagina verspringt tijdens het laden (CLS)."
        ),
        recommendation="Geef elke <img> width en height mee (WordPress doet dat zelf bij afbeeldingen uit de mediabibliotheek).",
        details={"count": count, "total": p.images_total or 0},
    )


def _no_dimensions(p: LaunchScanPage) -> int | None:
    count = fact(p, "images_no_dimensions")
    return count if isinstance(count, int) else None


def rule_images_no_dimensions(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """C1.6: afbeeldingen zonder width/height.

    Sjabloonregel: ontbreken ze op een groot deel van de gecontroleerde pagina's, dan zit
    het in het thema of een paginabouwer: één sitebreed punt in plaats van een punt per pagina.
    """
    checked = [(p, n) for p in pages if _is_indexable_html(p) and (n := _no_dimensions(p)) is not None]
    affected = [(p, n) for p, n in checked if n > 0]
    if not affected:
        return
    if is_template_share(len(affected), len(checked)):
        most = max(n for _, n in affected)
        yield _issue(
            "images_no_dimensions", "middel" if most >= NO_DIMENSIONS_MANY else "laag", page=None,
            title=f"Afbeeldingen zonder breedte en hoogte op {len(affected)} van de {len(checked)} pagina's",
            description=(
                f"Op {len(affected)} van de {len(checked)} gecontroleerde pagina's staan afbeeldingen zonder "
                "width- en height-attribuut, waarschijnlijk door het thema of de paginabouwer. De pagina's "
                "verspringen dan tijdens het laden (CLS)."
            ),
            recommendation="Laat het thema of de paginabouwer width en height op elke <img> zetten; één aanpassing helpt de hele site.",
            details={"page_count": len(affected), "max_per_page": most,
                     "pages": [p.url for p, _ in affected[:MAX_TEMPLATE_PAGES]]},
        )
        return
    for p, n in affected:
        yield _no_dimensions_page_issue(p, n)


def rule_images_no_dimensions_page(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """C1.6 per losse pagina (sitemap-monitor): zonder sjabloonregel."""
    for p in pages:
        if not _is_indexable_html(p):
            continue
        n = _no_dimensions(p)
        if n:
            yield _no_dimensions_page_issue(p, n)


def rule_raw_html_words(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """C2.3: minder dan 150 woorden in de ruwe HTML (de homepage heeft de AI-check ai_ssr_content)."""
    for p in pages:
        if not _is_indexable_html(p) or _is_home(p) or p.word_count is None:
            continue
        if p.word_count < RAW_HTML_MIN_WORDS:
            yield _issue(
                "raw_html_few_words", "middel", page=p,
                title=f"Minder dan {RAW_HTML_MIN_WORDS} woorden in de ruwe HTML ({p.word_count}) op {p.path}",
                description=(
                    f"De HTML die de server levert bevat {p.word_count} woorden. Wordt de tekst pas met "
                    "JavaScript geladen, dan zien veel crawlers en AI-bots (die geen JavaScript uitvoeren) "
                    "een bijna lege pagina."
                ),
                recommendation="Controleer of de tekst server-side in de HTML staat; is de pagina echt zo kort, breid de inhoud dan uit.",
                details={"word_count": p.word_count},
            )


def _text_hash(p: LaunchScanPage) -> str | None:
    value = fact(p, "text_hash")
    return value if isinstance(value, str) and value else None


def _simhash(p: LaunchScanPage) -> int | None:
    value = fact(p, "simhash")
    if not isinstance(value, str):
        return None
    try:
        return int(value, 16) & 0xFFFFFFFFFFFFFFFF
    except ValueError:
        return None


def rule_duplicate_content(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """C3.1 en C3.2: exact dezelfde tekst, en bijna dezelfde tekst (simhash).

    Een pagina met een exact duplicaat krijgt geen punt 'bijna dezelfde tekst'.
    Bijna-duplicaten: Hamming-afstand ≤ 3 op de 64-bit simhash. Volgens het duivenhokprincipe
    delen twee hashes met hooguit 3 verschillende bits minstens één van de vier blokken van
    16 bits; alleen paren met een gedeeld blok worden vergeleken.
    """
    indexable = [p for p in pages if _is_indexable_html(p)]

    groups: dict[str, list[LaunchScanPage]] = defaultdict(list)
    for p in indexable:
        h = _text_hash(p)
        if h:
            groups[h].append(p)
    exact: set[int] = set()
    for group in groups.values():
        if len(group) < 2:
            continue
        for p in group:
            exact.add(id(p))
            others = [o.url for o in group if o is not p]
            yield _issue(
                "duplicate_content", "middel", page=p,
                title=f"Exact dezelfde tekst als {len(others)} andere pagina('s): {p.path}",
                description=(
                    f"De hoofdtekst van deze pagina staat letterlijk ook op {len(others)} andere pagina('s). "
                    "Zoekmachines tonen dan maar één versie en kiezen zelf welke."
                ),
                recommendation=(
                    "Schrijf per pagina een eigen tekst, voeg de pagina's samen met een 301-redirect, "
                    "of zet een canonical naar de hoofdversie."
                ),
                details={"duplicate_count": len(others), "duplicates": others[:MAX_DUPLICATES]},
            )

    hashed = [(p, h) for p in indexable if (h := _simhash(p)) is not None]
    if len(hashed) < 2:
        return
    buckets: dict[tuple[int, int], list[int]] = defaultdict(list)
    for i, (_p, h) in enumerate(hashed):
        for block in range(4):
            buckets[(block, (h >> (16 * block)) & 0xFFFF)].append(i)
    neighbours: dict[int, dict[int, int]] = defaultdict(dict)
    for members in buckets.values():
        if len(members) < 2:
            continue
        for a_pos, a in enumerate(members):
            ha = hashed[a][1]
            for b in members[a_pos + 1:]:
                if b in neighbours[a]:
                    continue
                distance = (ha ^ hashed[b][1]).bit_count()
                if distance <= NEAR_DUPLICATE_DISTANCE:
                    neighbours[a][b] = distance
                    neighbours[b][a] = distance

    for i, (p, _h) in enumerate(hashed):
        if id(p) in exact or not neighbours.get(i):
            continue
        p_hash = _text_hash(p)
        near = sorted(
            ((d, hashed[j][0].url) for j, d in neighbours[i].items()
             if not (p_hash and _text_hash(hashed[j][0]) == p_hash)),
        )
        if not near:
            continue
        yield _issue(
            "near_duplicate_content", "laag", page=p,
            title=f"Bijna dezelfde tekst als {len(near)} andere pagina('s): {p.path}",
            description=(
                f"De hoofdtekst lijkt sterk op die van {len(near)} andere pagina('s); vaak verschilt alleen "
                "een naam of plaats. Zoekmachines zien zulke pagina's als dubbel en tonen er maar één."
            ),
            recommendation=(
                "Maak de tekst per pagina echt eigen (lokale voorbeelden, projecten, vragen en prijzen), "
                "of voeg de pagina's samen."
            ),
            details={"similar_count": len(near),
                     "similar": [{"url": url, "distance": d} for d, url in near[:MAX_NEAR_DUPLICATES]]},
        )


def rule_soft_404(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """C3.4: status 200, maar title of H1 klinkt als een foutpagina en er staat weinig op."""
    for p in pages:
        if not _is_indexable_html(p):
            continue
        h1 = str((p.h1 or [""])[0] or "") if (p.h1_count or 0) else ""
        match = next((m for m in (_SOFT_404_RE.search(t) for t in (p.title or "", h1)) if m), None)
        if match is None:
            continue
        main = getattr(p, "main_word_count", None)
        words = main if main is not None else p.word_count
        if words is None or words >= SOFT_404_MAX_WORDS:
            continue
        yield _issue(
            "soft_404", "middel", page=p,
            title=f"Pagina lijkt een foutpagina (soft 404): {p.path}",
            description=(
                f"De server geeft statuscode 200, maar de pagina lijkt een foutmelding (\"{match.group(0)}\") "
                f"met weinig inhoud ({words} woorden). Zoekmachines verspillen er crawltijd aan en kunnen "
                "hem als 'soft 404' markeren."
            ),
            recommendation=(
                "Laat de server een echte 404 (of 410) geven als de pagina niet bestaat, of zet een 301-redirect "
                "naar de best passende pagina."
            ),
            details={"title": p.title, "h1": h1 or None, "match": match.group(0), "word_count": words},
        )


_FLESCH_EXPLAINED = (
    "De Flesch-Douma-score loopt van 0 tot 100: hoe hoger, hoe makkelijker; 60–70 is gewone schrijftaal."
)


def rule_readability(pages: list[LaunchScanPage], _: dict[str, Any]) -> Iterable[Issue]:
    """C5.1 en C5.2: leesbaarheid van de hoofdtekst (Flesch-Douma), alleen Nederlandse pagina's."""
    for p in pages:
        if not _is_indexable_html(p):
            continue
        lang = (p.lang or "").strip().lower()
        if lang and not lang.startswith("nl"):
            continue
        score = fact(p, "flesch")
        if not isinstance(score, (int, float)) or isinstance(score, bool):
            continue
        sentences = fact(p, "sentences")
        if isinstance(sentences, int) and sentences < READABILITY_MIN_SENTENCES:
            continue
        shown = f"{score:.0f}"
        details = {"flesch": round(float(score), 1), "sentences": sentences}
        if score < FLESCH_VERY_HARD:
            yield _issue(
                "very_hard_to_read", "laag", page=p,
                title=f"Tekst is zeer moeilijk leesbaar (score {shown}) op {p.path}",
                description=f"De hoofdtekst scoort {shown} op leesbaarheid; dat is academisch niveau. {_FLESCH_EXPLAINED}",
                recommendation="Schrijf kortere zinnen en gebruik kortere, gewone woorden; splits lange alinea's op.",
                details=details,
            )
        elif score < FLESCH_HARD:
            yield _issue(
                "hard_to_read", "laag", page=p,
                title=f"Tekst is moeilijk leesbaar (score {shown}) op {p.path}",
                description=f"De hoofdtekst scoort {shown} op leesbaarheid. {_FLESCH_EXPLAINED}",
                recommendation="Schrijf kortere zinnen en vervang vaktaal door gewone woorden waar het kan.",
                details=details,
            )


# --- ronde 3 ----------------------------------------------------------------

def _image_wrong_size(severity: str, **kw: Any) -> Issue:
    return _issue("image_wrong_size", severity, **kw)


def rule_image_wrong_size(pages: list[LaunchScanPage], ctx: dict[str, Any]) -> Iterable[Issue]:
    """C1.5: afbeeldingen groter geladen dan getoond (PageSpeed-audit `image_size`).

    Werkt zoals de andere PageSpeed-regels (sitebreed punt of punt per pagina, ondergrens voor de
    besparing); de afhandeling staat in rules_performance. Pas hier importeren: issues.py laadt dit
    bestand vóór rules_performance.
    """
    from app.features.launch_checklist.services.rules_performance import (
        PSI_IMAGE_MIN_BYTES,
        PSI_MIN_MS,
        PsiCheck,
        psi_audit_issues,
    )

    check = PsiCheck(
        _image_wrong_size, ("image_size",), "Afbeelding groter geladen dan getoond",
        "Afbeeldingen worden in een grotere afmeting geladen dan waarop ze op mobiel getoond worden; de "
        "bezoeker downloadt pixels die hij niet ziet.",
        "Lever afbeeldingen in meerdere formaten met srcset en sizes (WordPress doet dat bij afbeeldingen "
        "uit de mediabibliotheek), of verklein ze tot de grootste getoonde afmeting.",
        min_ms=PSI_MIN_MS, min_bytes=PSI_IMAGE_MIN_BYTES,
    )
    yield from psi_audit_issues(pages, check)


MODULE_RULES = [
    rule_image_alt,
    rule_images_no_dimensions,
    rule_raw_html_words,
    rule_duplicate_content,
    rule_soft_404,
    rule_readability,
    rule_image_wrong_size,
]
# Zonder rule_duplicate_content: duplicaten zijn niet te zien aan één pagina; zonder
# rule_image_wrong_size: de sitemap-monitor meet geen PageSpeed.
MODULE_PAGE_RULES = [
    rule_image_alt,
    rule_images_no_dimensions_page,
    rule_raw_html_words,
    rule_soft_404,
    rule_readability,
]
