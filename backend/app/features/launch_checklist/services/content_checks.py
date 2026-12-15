"""Fase 3: regelgebaseerde content- en onpage-checks.

Alles hier is puur: het leest alleen de opgeslagen pagina-inhoud
(`LaunchContentPage`-achtige objecten) en kan dus opnieuw draaien zonder de site
op te halen. Twee niveaus:

- `evaluate_pages`  → per pagina een resultaat per checklistpunt (`page.checks`).
- `aggregate_items` → per checklistpunt één status voor de hele site, waarbij
  openstaande AI-voorstellen meetellen.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any, Iterable
from urllib.parse import urlparse

from app.features.launch_checklist.services.content_checklist import (
    GAP_ITEM_KEYS,
    ITEMS,
    PAGE_ITEM_KEYS,
)
from app.features.launch_checklist.services.discovery import url_key
from app.features.launch_checklist.services.issues import is_template_share
from app.features.launch_checklist.services.places import detect_place  # noqa: F401 (her-export)
from app.features.launch_checklist.services.pixel_width import (
    DESCRIPTION_MAX_CHARS,
    DESCRIPTION_MAX_PX,
    TITLE_MAX_CHARS,
    TITLE_MAX_PX,
    description_width,
    title_width,
)

TITLE_MIN_CHARS = 30
DESCRIPTION_MIN_CHARS = 70
THIN_WORDS = 300
SCANNABLE_MIN_WORDS = 400
FIRST_PARAGRAPH_MAX_WORDS = 90
H2_MAX_CHARS = 70
MAX_EVIDENCE_URLS = 25
MAX_LINK_DETAILS = 30
# Een regel uit `body_text` die letterlijk op zoveel pagina's van zoveel paginatypes staat,
# is een site-breed blok (reviews, projecten) en telt niet als eigen tekst van de pagina.
SITE_BLOCK_MIN_PAGES = 5
SITE_BLOCK_MIN_TYPES = 3
REDIRECTS_KEY = "c3_redirects_404"
META_FIXED_KEY = "c3_meta_fixed"

# Paginatypes (fase 2) waarop inhoudelijke punten van toepassing zijn.
CONTENT_TYPES = {"home", "dienst", "landing", "product", "categorie", "blog", "over_ons", "overig"}
APPLIES: dict[str, set[str]] = {
    "c3_keywords": CONTENT_TYPES,
    "c3_headings": CONTENT_TYPES | {"contact", "overzicht", "vacature"},
    "c3_scannable": {"dienst", "landing", "product", "categorie", "blog", "overig"},
    "c3_answer_first": {"dienst", "landing", "product", "categorie", "blog", "overig"},
    "c3_faq": {"dienst", "landing", "product", "categorie"},
    "c3_eeat": {"home", "dienst", "landing", "product", "over_ons", "blog"},
    "c3_conversion": {"home", "dienst", "landing", "product", "categorie", "blog"},
    "c3_internal_links": {"home", "dienst", "landing", "product", "categorie", "blog", "overig"},
}
# Fase-1 issue-types die `c3_meta_fixed` opnieuw controleert.
F1_META_TYPES = (
    "title_missing", "title_too_long", "title_too_short", "title_duplicate",
    "meta_missing", "meta_too_long", "meta_too_short", "meta_duplicate",
)

_WORD_RE = re.compile(r"[\wÀ-ÿ'-]+", re.UNICODE)
_WS_RE = re.compile(r"\s+")
_GENERIC_ANCHORS = {
    "klik hier", "hier", "lees meer", "lees verder", "meer info", "meer informatie", "meer lezen",
    "bekijk", "bekijk meer", "meer", "link", "read more", "click here", "verder lezen",
    "ontdek meer", "meer weten", "klik", "deze pagina", "deze link", "info",
}
_GENERIC_FILENAME_RE = re.compile(
    r"^(img|dsc|dscn|dscf|image|afbeelding|foto|photo|pic|picture|screenshot|schermafbeelding|"
    r"schermopname|untitled|naamloos|whatsapp[-_ ]?image|pxl|mvimg|shutterstock|istock|"
    r"adobestock|pexels|unsplash|depositphotos|design|canva|banner|header|slide)[-_ ]?[\d\-_ ()]*$",
    re.IGNORECASE,
)
# Markdown-voorvoegsel van een regel, ook in een herhaald blok ("» ## Naam", zie content_extract).
_MARKDOWN_PREFIX_RE = re.compile(r"^(?:» )?(?:#+ |- )?")
_TRUNCATED_LINE = "…(ingekort)"
_SITE_WIDE_NOTE = "woorden in blokken die op veel pagina's terugkomen, zoals reviews, niet meegeteld"
_REGION_RE = re.compile(r"\b(regio|omgeving|werkgebied|omstreken|omliggende)\b", re.IGNORECASE)
_FAQ_PATH_RE = re.compile(r"faq|veelgestelde|veel-gestelde", re.IGNORECASE)
_CASES_PATH_RE = re.compile(r"case|project|referentie|portfolio|klantverhal|ervaring", re.IGNORECASE)

Check = dict[str, Any]


def _c(status: str, message: str, details: Any = None) -> Check:
    return {"status": status, "message": message, "details": details}


def _r(status: str, message: str, evidence: list[Any] | None = None, details: Any = None) -> Check:
    return {"status": status, "message": message, "evidence": evidence or [], "details": details}


def _words(text: str | None) -> int:
    return len(_WORD_RE.findall(text or ""))


def _norm(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _body_lines(page: Any) -> list[str]:
    """Blokregels van `body_text` (één blok per regel), zonder lege regels en afkapregel."""
    lines = (line.strip() for line in (page.body_text or "").splitlines())
    return [line for line in lines if line and line != _TRUNCATED_LINE]


def site_wide_blocks(pages: list[Any]) -> set[str]:
    """Regels die letterlijk op minstens `SITE_BLOCK_MIN_PAGES` pagina's van minstens
    `SITE_BLOCK_MIN_TYPES` paginatypes staan (reviewsliders, projectenblokken)."""
    if len(pages) < SITE_BLOCK_MIN_PAGES:
        return set()
    page_counts: Counter[str] = Counter()
    types: dict[str, set[str]] = defaultdict(set)
    for page in pages:
        page_type = page.page_type or "overig"
        for line in set(_body_lines(page)):
            page_counts[line] += 1
            types[line].add(page_type)
    return {
        line for line, count in page_counts.items()
        if count >= SITE_BLOCK_MIN_PAGES and len(types[line]) >= SITE_BLOCK_MIN_TYPES
    }


def own_word_counts(pages: list[Any]) -> dict[str, tuple[int, int]]:
    """Per pagina-id (eigen woorden, woorden in site-brede blokken)."""
    blocks = site_wide_blocks(pages)
    out: dict[str, tuple[int, int]] = {}
    for page in pages:
        total = page.word_count or 0
        site_wide = sum(
            _words(_MARKDOWN_PREFIX_RE.sub("", line)) for line in _body_lines(page) if line in blocks
        ) if blocks else 0
        out[page.id] = (max(0, total - site_wide), site_wide)
    return out


def _site_wide_details(own: int, site_wide: int) -> dict[str, int] | None:
    return {"own_words": own, "site_wide_words": site_wide} if site_wide else None


def is_bad(check: Check | None) -> bool:
    return bool(check) and check.get("status") in {"error", "warning"}


def generic_filename(filename: str) -> bool:
    stem = filename.rsplit(".", 1)[0]
    if not stem:
        return True
    if _GENERIC_FILENAME_RE.match(stem):
        return True
    letters = sum(ch.isalpha() for ch in stem)
    if letters < 3:
        return True
    return bool(re.fullmatch(r"[a-f0-9\-_]{16,}", stem, re.IGNORECASE))


def images_needing_work(page: Any) -> list[dict[str, Any]]:
    """Inhoudsafbeeldingen zonder alt-attribuut of met nietszeggende bestandsnaam."""
    out: list[dict[str, Any]] = []
    for image in page.images or []:
        if not image.get("in_content"):
            continue
        missing_alt = image.get("alt") is None
        bad_name = generic_filename(image.get("filename") or "")
        if missing_alt or bad_name:
            out.append({**image, "missing_alt": missing_alt, "generic_filename": bad_name})
    return out


# --- per pagina --------------------------------------------------------------

def _meta_title(page: Any, duplicates: set[str]) -> Check:
    title = (page.title or "").strip()
    if not title:
        return _c("error", "Meta titel ontbreekt.")
    length, width = len(title), title_width(title)
    details = {"length": length, "pixels": width}
    problems: list[str] = []
    if length > TITLE_MAX_CHARS or width > TITLE_MAX_PX:
        problems.append(f"te lang ({length} tekens, ±{width} px; maximaal {TITLE_MAX_CHARS} tekens en {TITLE_MAX_PX} px)")
    elif length < TITLE_MIN_CHARS:
        problems.append(f"kort ({length} tekens)")
    if _norm(title) in duplicates:
        problems.append("komt op meerdere pagina's voor")
    if problems:
        return _c("warning", "Meta titel " + " en ".join(problems) + ".", details)
    return _c("ok", f"Meta titel in orde ({length} tekens, ±{width} px).", details)


def _meta_description(page: Any, duplicates: set[str]) -> Check:
    text = (page.meta_description or "").strip()
    if not text:
        return _c("error", "Meta description ontbreekt.")
    length, width = len(text), description_width(text)
    details = {"length": length, "pixels": width}
    problems: list[str] = []
    if length > DESCRIPTION_MAX_CHARS or width > DESCRIPTION_MAX_PX:
        problems.append(
            f"te lang ({length} tekens, ±{width} px; maximaal {DESCRIPTION_MAX_CHARS} tekens en {DESCRIPTION_MAX_PX} px)")
    elif length < DESCRIPTION_MIN_CHARS:
        problems.append(f"kort ({length} tekens)")
    if _norm(text) in duplicates:
        problems.append("komt op meerdere pagina's voor")
    if problems:
        return _c("warning", "Meta description " + " en ".join(problems) + ".", details)
    return _c("ok", f"Meta description in orde ({length} tekens, ±{width} px).", details)


def first_h2(page: Any) -> str:
    """Genormaliseerde tekst van de eerste H2 in de inhoud ("" = geen H2)."""
    return next((_norm(h.get("text")) for h in page.headings or [] if h.get("level") == 2), "")


def duplicate_first_h2(pages: list[Any]) -> set[str]:
    """Eerste H2's die op 2 of meer pagina's staan (F6.3).

    Sjabloonregel: een H2 die op meer dan max(10, 30%) van de pagina's de eerste H2 is,
    hoort bij het thema (bijv. "Wat klanten zeggen") en telt niet als dubbele kop per pagina.
    """
    counts = Counter(h for h in (first_h2(p) for p in pages) if h)
    return {h for h, n in counts.items() if n > 1 and not is_template_share(n, len(pages))}


def _headings(
    page: Any, own_words: int | None = None, duplicate_h2: set[str] | frozenset[str] = frozenset(),
    *, thin_noted: bool | None = None,
) -> Check:
    """`own_words`: eigen tekst zonder site-brede blokken (standaard `page.word_count`).
    `duplicate_h2`: eerste H2's die op meerdere pagina's staan (`duplicate_first_h2`).
    `thin_noted`: krijgt de pagina al de melding 'weinig eigen tekst' (c3_keywords)? Standaard:
    minder dan THIN_WORDS woorden.
    """
    headings = page.headings or []
    h1_count = sum(1 for h in headings if h.get("level") == 1)
    if h1_count == 0:
        return _c("error", "Geen H1 in de inhoud.")
    problems: list[str] = []
    if h1_count > 1:
        problems.append(f"{h1_count} H1-koppen")
    previous = 0
    skips = 0
    for h in headings:
        level = int(h.get("level") or 0)
        if previous and level > previous + 1:
            skips += 1
        previous = level
    if skips:
        problems.append(f"{skips}× een kopniveau overgeslagen")
    words = (page.word_count or 0) if own_words is None else own_words
    if thin_noted is None:
        thin_noted = words < THIN_WORDS
    h2s = [_WS_RE.sub(" ", str(h.get("text") or "")).strip() for h in headings if h.get("level") == 2]
    details: dict[str, Any] = {}
    # F6.2: geen H2. Dunne pagina's krijgen al de melding 'weinig eigen tekst'.
    if not h2s and not thin_noted:
        problems.append("geen tussenkoppen (H2)")
    # F6.3: dezelfde eerste H2 als op andere pagina's (sjabloonkoppen tellen niet).
    first = first_h2(page)
    if first and first in duplicate_h2:
        problems.append("eerste H2 staat ook op andere pagina's")
        details["duplicate_h2"] = h2s[0]
    # F6.7: H2 langer dan H2_MAX_CHARS tekens.
    long_h2 = [h for h in h2s if len(h) > H2_MAX_CHARS]
    if long_h2:
        problems.append(f"{len(long_h2)} H2('s) langer dan {H2_MAX_CHARS} tekens")
        details["long_h2"] = long_h2[:10]
    if problems:
        return _c("warning", "Koppenstructuur: " + ", ".join(problems) + ".", details or None)
    return _c("unknown", "Koppenstructuur technisch in orde; duidelijkheid beoordeelt de AI-analyse.")


def _scannable(page: Any, own_words: int | None = None, site_wide: int = 0) -> Check:
    """`own_words`/`site_wide`: eigen tekst en woorden in site-brede blokken."""
    signals = page.signals or {}
    words = (page.word_count or 0) if own_words is None else own_words
    details = _site_wide_details(words, site_wide)
    if words < SCANNABLE_MIN_WORDS:
        if site_wide:
            return _c("ok", f"Korte pagina ({words} woorden eigen tekst; {site_wide} {_SITE_WIDE_NOTE}).", details)
        return _c("ok", f"Korte pagina ({words} woorden).")
    if not signals.get("lists") and not signals.get("tables"):
        if site_wide:
            return _c("warning",
                      f"{words} woorden eigen tekst zonder lijsten of tabellen ({site_wide} {_SITE_WIDE_NOTE}).",
                      details)
        return _c("warning", f"{words} woorden zonder lijsten of tabellen.")
    return _c("unknown", "Lijsten/tabellen aanwezig; of het genoeg is beoordeelt de AI-analyse.", details)


def _answer_first(page: Any) -> Check:
    first = page.first_paragraph
    if not first:
        return _c("warning", "Geen duidelijke eerste alinea gevonden onder de H1.")
    words = _words(first)
    if words > FIRST_PARAGRAPH_MAX_WORDS:
        return _c("warning", f"Eerste alinea is lang ({words} woorden); het antwoord staat waarschijnlijk niet direct bovenaan.")
    return _c("unknown", "Of de eerste alinea direct antwoord geeft, beoordeelt de AI-analyse.")


def _keywords(page: Any, own_words: int | None = None, site_wide: int = 0) -> Check:
    """`own_words`/`site_wide`: eigen tekst en woorden in site-brede blokken."""
    words = (page.word_count or 0) if own_words is None else own_words
    details = _site_wide_details(words, site_wide)
    if words < THIN_WORDS:
        if site_wide:
            return _c("warning", f"Weinig eigen tekst ({words} woorden; {site_wide} {_SITE_WIDE_NOTE}).", details)
        return _c("warning", f"Weinig tekst ({words} woorden).")
    return _c("unknown", "Zoekwoord, intentie en leesbaarheid beoordeelt de AI-analyse.", details)


def _faq(page: Any) -> Check:
    signals = page.signals or {}
    has_faq = (
        signals.get("has_faq_schema")
        or (signals.get("question_headings") or 0) >= 2
        or (signals.get("details_count") or 0) >= 2
    )
    if not has_faq:
        return _c("warning", "Geen FAQ op deze pagina gevonden.")
    return _c("unknown", "FAQ aanwezig; kwaliteit beoordeelt de AI-analyse.")


def _eeat(page: Any) -> Check:
    signals = page.signals or {}
    has_images = bool(signals.get("content_images"))
    has_reviews = bool(
        signals.get("rating_markers") or signals.get("has_review_schema") or signals.get("blockquotes"))
    details = {"content_images": has_images, "reviews": has_reviews,
               "author": bool(signals.get("author_markers"))}
    # Alleen een probleem als er geen enkel bewijs staat; de rest weegt de AI-analyse.
    if not has_images and not has_reviews:
        return _c("warning", "Geen foto's en geen reviews of klantuitspraken in de inhoud gevonden.", details)
    if (page.page_type or "") == "blog" and not details["author"]:
        return _c("warning", "Geen zichtbare auteur bij dit blog gevonden.", details)
    missing = [label for label, present in (("foto's", has_images), ("reviews", has_reviews)) if not present]
    suffix = f" (niet gevonden: {', '.join(missing)})" if missing else ""
    return _c("unknown", f"Vertrouwenssignalen beoordeelt de AI-analyse{suffix}.", details)


def _conversion(page: Any) -> Check:
    signals = page.signals or {}
    has_cta = (
        signals.get("cta_texts") or signals.get("forms")
        or signals.get("tel_links") or signals.get("mailto_links")
    )
    if not has_cta:
        return _c("warning", "Geen call-to-action, formulier of contactlink in de inhoud gevonden.")
    return _c("unknown", "Call-to-action aanwezig; het conversiepad beoordeelt de AI-analyse.",
              {"cta_texts": signals.get("cta_texts") or []})


def _internal_links(page: Any, inlinks: int, links_to_service: bool) -> Check:
    content_links = [l for l in (page.links or []) if l.get("in_content")]
    generic = [l for l in content_links if _norm(l.get("text")) in _GENERIC_ANCHORS]
    # F12.2: links zonder ankertekst. De extractie neemt de alt-tekst van een afbeelding in de link
    # (en aria-label/title) als tekst, dus een afbeeldingslink met alt telt hier niet mee.
    empty = [l for l in content_links if not _norm(l.get("text"))]
    problems: list[str] = []
    page_type = page.page_type or ""
    if generic:
        problems.append(f"{len(generic)} link(s) met nietszeggende linktekst")
    if empty:
        problems.append(f"{len(empty)} link(s) zonder ankertekst")
    if page_type == "blog" and not links_to_service:
        problems.append("geen link naar een dienst- of productpagina")
    details = {
        "generic": [{"url": l["url"], "text": l.get("text") or ""} for l in generic[:15]],
        "content_inlinks": inlinks,
        "links_without_text": len(empty),
        "without_text": [{"url": l["url"], "text": ""} for l in empty[:15]],
    }
    if problems:
        return _c("warning", "Interne links: " + ", ".join(problems) + ".", details)
    hint = " Geen links vanuit de lopende tekst van andere pagina's." if inlinks == 0 else ""
    return _c("unknown", f"Linkkansen beoordeelt de AI-analyse.{hint}", details)


def _images(page: Any) -> Check:
    content_images = [i for i in (page.images or []) if i.get("in_content")]
    if not content_images:
        return _c("ok", "Geen afbeeldingen in de inhoud.")
    todo = images_needing_work(page)
    missing = sum(1 for i in todo if i["missing_alt"])
    generic = sum(1 for i in todo if i["generic_filename"])
    if not todo:
        return _c("ok", f"Alle {len(content_images)} afbeeldingen hebben een alt-attribuut en een beschrijvende bestandsnaam.")
    parts: list[str] = []
    if missing:
        parts.append(f"{missing} zonder alt-tekst")
    if generic:
        parts.append(f"{generic} met nietszeggende bestandsnaam")
    details = {"images": [
        {"src": i["src"], "filename": i["filename"], "alt": i.get("alt"),
         "missing_alt": i["missing_alt"], "generic_filename": i["generic_filename"]}
        for i in todo[:20]
    ]}
    return _c("error" if missing else "warning",
              f"Afbeeldingen: {', '.join(parts)} (van {len(content_images)}).", details)


def _local(page: Any, place: str | None) -> Check:
    if not place:
        return _c("nvt", "Geen locatiepagina.")
    needle = place.lower()
    h1 = " ".join((page.signals or {}).get("h1") or []).lower()
    body = (page.body_text or "").lower()
    missing: list[str] = []
    if needle not in (page.title or "").lower():
        missing.append("meta titel")
    if needle not in h1:
        missing.append("H1")
    if needle not in (page.meta_description or "").lower():
        missing.append("meta description")
    if needle not in (page.first_paragraph or "").lower():
        missing.append("eerste alinea")
    mentions = body.count(needle)
    details = {"place": place, "mentions": mentions, "region_words": bool(_REGION_RE.search(body))}
    if mentions < 3:
        missing.append(f"lopende tekst (slechts {mentions}× genoemd)")
    # Regio/werkgebied is een kans, geen fout: dat weegt de AI-analyse.
    region = "" if details["region_words"] else " Regio/werkgebied wordt niet genoemd."
    if missing:
        return _c("warning",
                  f"Locatiepagina {place}: plaatsnaam ontbreekt in " + ", ".join(missing) + "." + region, details)
    return _c("unknown",
              f"Locatiepagina {place}: basissignalen aanwezig; verdieping beoordeelt de AI-analyse.{region}", details)


def _redirects(page: Any, link_status: dict[str, dict[str, Any]] | None) -> Check:
    if link_status is None:
        return _c("unknown", "Links zijn niet gecontroleerd.")
    # Per doel-URL alle <a>-tags die ernaar wijzen (ankertekst, href zoals in de HTML, plek).
    entries: dict[str, dict[str, Any]] = {}
    broken_keys: set[str] = set()
    for link in page.links or []:
        key = url_key(link["url"])
        info = link_status.get(key)
        if not info or not (info.get("broken") or info.get("redirect")):
            continue
        entry = entries.get(key)
        if entry is None:
            entry = entries[key] = {
                "url": link["url"], "text": link.get("text") or "", "status": info.get("status"),
                "anchors": [],
            }
            if info.get("final_url"):
                entry["final_url"] = info["final_url"]  # bij een 404 via een redirect: waar hij eindigt
                entry["final_status"] = info.get("final_status")
            if info.get("broken"):
                broken_keys.add(key)
        anchor = {
            "text": link.get("text") or "",
            "href": link.get("href") or link["url"],
            "in_content": bool(link.get("in_content", True)),
        }
        if anchor not in entry["anchors"]:
            entry["anchors"].append(anchor)

    def ordered(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        # Links in de lopende tekst eerst; menu/footer-links staan op elke pagina.
        for row in rows:
            row["anchors"].sort(key=lambda a: not a["in_content"])
            row["in_content"] = any(a["in_content"] for a in row["anchors"])
            row["text"] = row["anchors"][0]["text"] if row["anchors"] else row["text"]
        return sorted(rows, key=lambda r: not r["in_content"])

    broken = ordered([e for k, e in entries.items() if k in broken_keys])
    redirects = ordered([e for k, e in entries.items() if k not in broken_keys])
    details = {
        "broken": broken[:MAX_LINK_DETAILS], "redirects": redirects[:MAX_LINK_DETAILS],
        "broken_total": len(broken), "redirects_total": len(redirects),
    }

    def counted(rows: list[dict[str, Any]], label: str) -> str:
        chrome = sum(1 for r in rows if not r["in_content"])
        return f"{len(rows)} {label}" + (f" ({chrome} in menu/footer)" if chrome else "")

    if broken:
        return _c("error", counted(broken, "link(s) naar een 404/foutpagina")
                  + (f" en {counted(redirects, 'naar een redirect')}." if redirects else "."), details)
    if redirects:
        return _c("warning", counted(redirects, "link(s) naar een redirect") + ".", details)
    return _c("ok", "Geen links naar 404's of redirects.")


def evaluate_pages(
    pages: list[Any], link_status: dict[str, dict[str, Any]] | None = None
) -> dict[str, dict[str, Check]]:
    """Regelresultaat per pagina en checklistpunt: {page_id: {item_key: check}}."""
    titles = Counter(_norm(p.title) for p in pages if (p.title or "").strip())
    descriptions = Counter(_norm(p.meta_description) for p in pages if (p.meta_description or "").strip())
    dup_titles = {t for t, n in titles.items() if n > 1}
    dup_descriptions = {d for d, n in descriptions.items() if n > 1}
    dup_h2 = duplicate_first_h2(pages)

    by_key = {url_key(p.url): p for p in pages}
    service_keys = {k for k, p in by_key.items() if (p.page_type or "") in {"dienst", "landing", "product"}}
    inlinks: dict[str, set[str]] = defaultdict(set)
    links_to_service: set[str] = set()
    for page in pages:
        own = url_key(page.url)
        for link in page.links or []:
            if not link.get("in_content"):
                continue
            target = url_key(link["url"])
            if target == own:
                continue
            inlinks[target].add(own)
            if target in service_keys:
                links_to_service.add(own)

    word_counts = own_word_counts(pages)
    out: dict[str, dict[str, Check]] = {}
    for page in pages:
        page_type = page.page_type or "overig"
        own = url_key(page.url)
        own_words, site_wide = word_counts[page.id]
        results: dict[str, Check] = {
            "c3_meta_title": _meta_title(page, dup_titles),
            "c3_meta_description": _meta_description(page, dup_descriptions),
            "c3_images": _images(page),
            "c3_local": _local(page, detect_place(page)),
            REDIRECTS_KEY: _redirects(page, link_status),
        }
        rules = {
            "c3_keywords": lambda: _keywords(page, own_words, site_wide),
            "c3_headings": lambda: _headings(
                page, own_words, dup_h2,
                thin_noted=page_type in APPLIES["c3_keywords"] and own_words < THIN_WORDS),
            "c3_scannable": lambda: _scannable(page, own_words, site_wide),
            "c3_answer_first": lambda: _answer_first(page),
            "c3_faq": lambda: _faq(page),
            "c3_eeat": lambda: _eeat(page),
            "c3_conversion": lambda: _conversion(page),
            "c3_internal_links": lambda: _internal_links(page, len(inlinks.get(own, ())), own in links_to_service),
        }
        for key, rule in rules.items():
            if page_type in APPLIES[key]:
                results[key] = rule()
            else:
                results[key] = _c("nvt", "Niet van toepassing op dit paginatype.")
        out[page.id] = results
    return out


def problem_count(checks: dict[str, Check]) -> int:
    return sum(1 for c in checks.values() if is_bad(c))


# --- siteniveau ----------------------------------------------------------------

def recheck_meta(f1_issues: Iterable[tuple[str, str | None]], pages: list[Any]) -> Check:
    """Zijn de titel-/meta-problemen uit fase 1 inmiddels opgelost?"""
    by_key = {url_key(p.url): p for p in pages}
    titles = Counter(_norm(p.title) for p in pages if (p.title or "").strip())
    descriptions = Counter(_norm(p.meta_description) for p in pages if (p.meta_description or "").strip())
    total = 0
    remaining: list[str] = []
    for issue_type, url in f1_issues:
        if issue_type not in F1_META_TYPES or not url:
            continue
        page = by_key.get(url_key(url))
        if page is None:
            continue  # pagina bestaat niet meer of is niet opgehaald
        total += 1
        title = (page.title or "").strip()
        meta = (page.meta_description or "").strip()
        still = {
            "title_missing": not title,
            "title_too_long": len(title) > TITLE_MAX_CHARS,
            "title_too_short": bool(title) and len(title) < TITLE_MIN_CHARS,
            "title_duplicate": bool(title) and titles[_norm(title)] > 1,
            "meta_missing": not meta,
            "meta_too_long": len(meta) > DESCRIPTION_MAX_CHARS,
            "meta_too_short": bool(meta) and len(meta) < DESCRIPTION_MIN_CHARS,
            "meta_duplicate": bool(meta) and descriptions[_norm(meta)] > 1,
        }[issue_type]
        if still:
            remaining.append(f"{url} ({issue_type})")
    if total == 0:
        return _r("ok", "Fase 1 vond geen titel- of meta-problemen op de inhoudspagina's.")
    solved = total - len(remaining)
    if remaining:
        return _r("error" if solved == 0 else "warning",
                  f"{solved} van {total} titel-/meta-problemen uit fase 1 opgelost; {len(remaining)} staan nog open.",
                  remaining[:MAX_EVIDENCE_URLS], {"total": total, "remaining": len(remaining)})
    return _r("ok", f"Alle {total} titel-/meta-problemen uit fase 1 zijn opgelost.", details={"total": total})


def _gap_rule(key: str, pages: list[Any]) -> Check | None:
    """Wat de regels al weten over ontbrekende content (zonder AI)."""
    types = Counter((p.page_type or "overig") for p in pages)
    if key == "c3_blogs" and not types.get("blog"):
        return _r("warning", "Geen blogpagina's gevonden.")
    if key == "c3_other_content":
        missing: list[str] = []
        paths = [urlparse(p.url).path for p in pages]
        if not any(_FAQ_PATH_RE.search(path) for path in paths):
            missing.append("FAQ-pagina")
        if not any(_CASES_PATH_RE.search(path) for path in paths):
            missing.append("cases/projecten")
        if not types.get("over_ons"):
            missing.append("over ons-pagina")
        if missing:
            return _r("warning", "Niet gevonden: " + ", ".join(missing) + ".")
    if key == "c3_landing_pages":
        places = sorted({pl for pl in (detect_place(p) for p in pages) if pl})
        if not types.get("dienst") and not types.get("landing"):
            return _r("warning", "Geen dienstpagina's gevonden.")
        if not places and not types.get("landing"):
            return _r("info", f"{types.get('dienst', 0)} dienstpagina's, geen locatiepagina's gevonden.")
    return None


def aggregate_items(
    pages: list[Any],
    page_checks: dict[str, dict[str, Check]],
    *,
    open_suggestions: dict[tuple[str | None, str], int],
    meta_fixed: Check,
    gap_analyzed: bool,
) -> dict[str, Check]:
    """Status per checklistpunt voor de hele site.

    `open_suggestions`: (content_page_id of None, item_key) → aantal open voorstellen.
    """
    out: dict[str, Check] = {META_FIXED_KEY: meta_fixed}
    analysed = {p.id for p in pages if p.analysis_status == "done"}

    for key in [REDIRECTS_KEY, *PAGE_ITEM_KEYS]:
        item = ITEMS[key]
        applicable = [p for p in pages if page_checks.get(p.id, {}).get(key, {}).get("status") != "nvt"]
        if not applicable:
            out[key] = _r("nvt", "Geen pagina's waarop dit punt van toepassing is.")
            continue
        rule_bad = [p for p in applicable if is_bad(page_checks[p.id].get(key))]
        errors = [p for p in rule_bad if page_checks[p.id][key]["status"] == "error"]
        with_suggestions = [p for p in applicable if open_suggestions.get((p.id, key))]
        bad_ids = {p.id for p in rule_bad} | {p.id for p in with_suggestions}
        analysed_here = [p for p in applicable if p.id in analysed]
        details = {
            "pages": len(applicable),
            "with_problems": len(bad_ids),
            "analysed": len(analysed_here),
            "with_suggestions": len(with_suggestions),
        }
        if bad_ids:
            evidence = [p.url for p in applicable if p.id in bad_ids][:MAX_EVIDENCE_URLS]
            message = f"{len(bad_ids)} van {len(applicable)} pagina's met verbeterpunten"
            if with_suggestions:
                message += f" ({len(with_suggestions)} met open AI-voorstellen)"
            out[key] = _r("error" if errors else "warning", message + ".", evidence, details)
        elif item.mode == "hybrid" and not analysed_here:
            out[key] = _r("unknown", "Geen problemen uit de regelcontrole; AI-analyse nog niet gedraaid.",
                          details=details)
        else:
            suffix = f"; {len(analysed_here)} door AI beoordeeld" if item.mode == "hybrid" else ""
            out[key] = _r("ok", f"Geen verbeterpunten op {len(applicable)} pagina's{suffix}.", details=details)

    for key in GAP_ITEM_KEYS:
        count = open_suggestions.get((None, key), 0)
        rule = _gap_rule(key, pages)
        if count:
            out[key] = _r("warning", f"{count} open voorstel(len) voor nieuwe content.", details={"suggestions": count})
        elif rule is not None and rule["status"] == "warning":
            out[key] = rule
        elif not gap_analyzed:
            out[key] = _r("unknown", (rule or {}).get("message") or "Contentgap-analyse nog niet gedraaid.")
        else:
            out[key] = _r("ok", "Geen open voorstellen voor nieuwe content.")
    return out
