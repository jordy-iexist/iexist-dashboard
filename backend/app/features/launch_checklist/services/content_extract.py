"""Fase 3: inhoud van een pagina uit de HTML halen voor content- en onpage-checks.

Bovenop de fase-2 parser verzamelen we de zichtbare hoofdinhoud (zonder
navigatie, zijbalk en footer): tekst als eenvoudige markdown, de koppenstructuur
(H1–H4), de eerste alinea, afbeeldingen met alt-tekst en bestandsnaam, interne
links met ankertekst en signalen voor scanbaarheid, conversie en vertrouwen.

Herhaalde blokken: kaartjes van een slider, carrousel of lijstweergave (reviews, cases, berichten;
zie `REPEATED_ITEM_CLASSES`) zijn geen eigen tekst van de pagina. Een element met zo'n class is één
item; staan er minstens twee items met tekst onder hetzelfde ouderelement, dan:

- staat hun tekst in `body_text` als regels met "» " ervoor ("» ## Naam", "» - punt", "» tekst"),
  met een losse regel "»" tussen twee items. `page_sections.split_sections` maakt er één blok van
  dat niet herschreven wordt; een taalmodel leest ze als geciteerde blokken;
- tellen hun koppen niet mee in `headings` (een H1 telt altijd mee, ook in een slider);
- komt `first_paragraph` alleen uit een item als er buiten de items geen geschikte alinea is.

`word_count` telt de tekst in herhaalde blokken wél mee (zoals vóór deze herkenning): de
controles op dunne inhoud halen site-brede blokken al apart weg (`content_checks.own_word_counts`).
Signalen (reviews, blockquotes, EEAT-markers, links, afbeeldingen, CTA's) blijven ongewijzigd.
"""
from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote, urljoin, urlparse

from celery.exceptions import SoftTimeLimitExceeded

from app.features.launch_checklist.services.discovery import clean_url, is_internal, url_key
from app.features.launch_checklist.services.geo_extract import _GeoParser, all_types
from app.features.launch_checklist.services.html_extract import _WORD_RE, _clean

MAX_BODY_CHARS = 30_000
MAX_HEADINGS = 120
MAX_IMAGES = 80
MAX_LINKS = 300
FIRST_PARAGRAPH_MIN_CHARS = 60
# Voorvoegsel van regels uit een herhaald blok in `body_text`; een losse "»" scheidt twee items.
REPEATED_PREFIX = "» "
REPEATED_SEPARATOR = "»"
MIN_REPEATED_ITEMS = 2

# Classes van één item in een slider/carrousel/lijstweergave (hele class-woorden, dus
# "swiper-slide-active" telt niet als "swiper-slide"). Swiper (ook Elementor en JetEngine), Slick,
# Owl, Splide, Glide, Bootstrap, JetEngine-lijsten, Elementor Loop Grid, Elementor-testimonials en
# de WordPress-querylus.
REPEATED_ITEM_CLASSES = frozenset({
    "swiper-slide", "slick-slide", "owl-item", "splide__slide", "glide__slide", "carousel-item",
    "jet-listing-grid__item", "e-loop-item", "elementor-testimonial", "wp-block-post",
})
# Elementen zonder sluittag (tellen niet mee in de elementenstapel).
_VOID_TAGS = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source",
    "track", "wbr",
})

_HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_BLOCK_TAGS = _HEADING_TAGS | {
    "p", "li", "div", "section", "article", "main", "td", "th", "tr", "ul", "ol", "table",
    "blockquote", "br", "dt", "dd", "figure", "figcaption", "summary", "details", "form",
}
_SKIP_LINK_PREFIXES = ("#", "mailto:", "tel:", "javascript:", "data:", "sms:", "whatsapp:")
_CTA_RE = re.compile(
    r"\b(offerte|contact|afspraak|bel ons|bel direct|bel nu|aanvragen|aanvraag|bestel|koop|"
    r"in winkelwagen|inschrijven|aanmelden|demo|adviesgesprek|gratis advies|plan |reserveer|"
    r"boek |download|probeer|start nu|kennismak|terugbel)",
    re.IGNORECASE,
)


@dataclass
class ContentExtract:
    title: str | None = None
    meta_description: str | None = None
    headings: list[dict[str, Any]] = field(default_factory=list)
    body_text: str = ""
    first_paragraph: str | None = None
    word_count: int = 0
    images: list[dict[str, Any]] = field(default_factory=list)
    links: list[dict[str, Any]] = field(default_factory=list)
    signals: dict[str, Any] = field(default_factory=dict)


Item = tuple[int, int]  # (id van het ouderelement, id van het item-element)


def _is_repeated_item(classes: str) -> bool:
    return any(token in REPEATED_ITEM_CLASSES for token in classes.lower().split())


class _ContentParser(_GeoParser):
    def __init__(self) -> None:
        super().__init__()
        # Wat paginachrome is (en `in_content`) houdt de basisparser in html_extract bij.
        # Blokken: (soort, tekst, item of None); `item` = binnen een herhaald element.
        self.blocks: list[tuple[str, str, Item | None]] = []
        # Open elementen (tag, id); een sluittag sluit ook wat er nog open stond binnen dat element.
        self._stack: list[tuple[str, int]] = []
        self._serial = 0
        self._item: Item | None = None
        self._item_depth = 0  # plek van het item-element in `_stack`
        self._kind = "p"
        self._buf: list[str] = []
        self.raw_images: list[dict[str, Any]] = []
        self.raw_links: list[dict[str, Any]] = []
        self._a: dict[str, Any] | None = None
        self.counts = {
            "lists": 0, "list_items": 0, "tables": 0, "forms": 0, "buttons": 0,
            "videos": 0, "blockquotes": 0, "strong": 0, "tel_links": 0, "mailto_links": 0,
        }
        self.cta_texts: list[str] = []
        self._button: list[str] | None = None

    def _flush(self) -> None:
        text = _clean("".join(self._buf))
        self._buf = []
        if text:
            # Een H1 hoort altijd bij de pagina, ook in een slider (hero).
            item = None if self._kind == "h1" else self._item
            self.blocks.append((self._kind, text, item))

    # --- elementenstapel (herhaalde items) -------------------------------------------------------
    def _pop_to(self, index: int) -> None:
        """Sluit de elementen vanaf `index`; verlaat het item als dat erbij zit."""
        if self._item is not None and index <= self._item_depth:
            self._flush()
            self._item = None
        del self._stack[index:]

    def _push(self, tag: str, a: dict[str, str]) -> None:
        if tag in _VOID_TAGS:
            return
        # Impliciet sluiten zoals een browser: een nieuwe <li> sluit de open <li> in dezelfde lijst,
        # een nieuwe <p> een open <p>.
        if tag == "li":
            for index in range(len(self._stack) - 1, -1, -1):
                name = self._stack[index][0]
                if name in {"ul", "ol"}:
                    break
                if name == "li":
                    self._pop_to(index)
                    break
        elif tag == "p" and self._stack and self._stack[-1][0] == "p":
            self._pop_to(len(self._stack) - 1)
        self._serial += 1
        if self._item is None and tag not in _HEADING_TAGS and _is_repeated_item(a.get("class", "")):
            self._flush()
            parent = self._stack[-1][1] if self._stack else 0
            self._item = (parent, self._serial)
            self._item_depth = len(self._stack)
        self._stack.append((tag, self._serial))

    def _pop(self, tag: str) -> None:
        for index in range(len(self._stack) - 1, -1, -1):
            if self._stack[index][0] == tag:
                self._pop_to(index)
                return

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        depth = len(self._stack)
        super().handle_startendtag(tag, attrs)
        if len(self._stack) > depth:  # <div/>: direct weer dicht
            self._pop_to(depth)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        super().handle_starttag(tag, attrs)
        tag = tag.lower()
        a = {k.lower(): (v or "") for k, v in attrs}

        if tag in _BLOCK_TAGS:
            self._flush()
            if tag in _HEADING_TAGS:
                self._kind = tag
            elif tag == "li":
                self._kind = "li"
            else:
                self._kind = "p"
        self._push(tag, a)

        if tag == "img":
            self.raw_images.append({**a, "_in_content": self.in_content, "_has_alt": "alt" in a})
            if self._a is not None and a.get("alt"):
                self._a["fallback"].append(a["alt"])
        elif tag == "a":
            href = a.get("href", "").strip()
            if href:
                self._a = {
                    "href": href, "parts": [], "in_content": self.in_content,
                    "fallback": [a.get("aria-label", ""), a.get("title", "")],
                    "button": bool(re.search(r"\b(btn|button|cta)\b", a.get("class", ""), re.IGNORECASE)),
                }
                low = href.lower()
                if low.startswith("tel:"):
                    self.counts["tel_links"] += 1
                elif low.startswith("mailto:"):
                    self.counts["mailto_links"] += 1
        elif tag == "button":
            self._button = []

        if not self.in_content:
            return
        if tag in {"ul", "ol"}:
            self.counts["lists"] += 1
        elif tag == "li":
            self.counts["list_items"] += 1
        elif tag == "table":
            self.counts["tables"] += 1
        elif tag == "form":
            self.counts["forms"] += 1
        elif tag == "button":
            self.counts["buttons"] += 1
        elif tag in {"video", "iframe"}:
            src = a.get("src", "").lower()
            if tag == "video" or any(h in src for h in ("youtube", "vimeo", "wistia")):
                self.counts["videos"] += 1
        elif tag == "blockquote":
            self.counts["blockquotes"] += 1
        elif tag in {"strong", "b"}:
            self.counts["strong"] += 1

    def handle_endtag(self, tag: str) -> None:
        super().handle_endtag(tag)
        tag = tag.lower()
        if tag in _BLOCK_TAGS:
            self._flush()
            self._kind = "p"
        if tag not in _VOID_TAGS:
            self._pop(tag)
        if tag == "a" and self._a is not None:
            text = _clean("".join(self._a["parts"])) or _clean(" ".join(self._a["fallback"]))
            self.raw_links.append({
                "href": self._a["href"], "text": text[:200], "in_content": self._a["in_content"],
            })
            if self._a["in_content"] and (self._a["button"] or _CTA_RE.search(text)) and text:
                self.cta_texts.append(text[:80])
            self._a = None
        elif tag == "button" and self._button is not None:
            text = _clean("".join(self._button))
            if text and not self._chrome and _CTA_RE.search(text):
                self.cta_texts.append(text[:80])
            self._button = None

    def handle_data(self, data: str) -> None:
        super().handle_data(data)
        if self._a is not None:
            self._a["parts"].append(data)
        if self._button is not None:
            self._button.append(data)
        if self.in_content:
            self._buf.append(data)


def _image_src(attrs: dict[str, Any]) -> str:
    src = str(attrs.get("src") or "").strip()
    if not src or src.startswith("data:"):
        for key in ("data-src", "data-lazy-src", "data-original"):
            if attrs.get(key):
                return str(attrs[key]).strip()
        srcset = str(attrs.get("srcset") or attrs.get("data-srcset") or "").strip()
        if srcset:
            return srcset.split(",")[0].strip().split(" ")[0]
    return src


def _int(value: Any) -> int | None:
    try:
        return int(str(value).strip().rstrip("px"))
    except (TypeError, ValueError):
        return None


def _repeated_items(blocks: list[tuple[str, str, Item | None]]) -> set[Item]:
    """Items met tekst die met minstens `MIN_REPEATED_ITEMS` onder hetzelfde ouderelement staan."""
    per_parent: dict[int, set[Item]] = {}
    for _kind, _text, item in blocks:
        if item is not None:
            per_parent.setdefault(item[0], set()).add(item)
    return {item for items in per_parent.values() if len(items) >= MIN_REPEATED_ITEMS for item in items}


def _markdown(blocks: list[tuple[str, str, Item | None]]) -> str:
    lines: list[str] = []
    size = 0
    previous: Item | None = None
    for kind, text, item in blocks:
        if kind in _HEADING_TAGS:
            line = f"{'#' * int(kind[1])} {text}"
        elif kind == "li":
            line = f"- {text}"
        else:
            line = text
        if item is not None:
            if previous is not None and item != previous:
                lines.append(REPEATED_SEPARATOR)
                size += len(REPEATED_SEPARATOR) + 1
            line = REPEATED_PREFIX + line
        previous = item
        if size + len(line) > MAX_BODY_CHARS:
            lines.append("…(ingekort)")
            break
        lines.append(line)
        size += len(line) + 1
    return "\n".join(lines)


def extract_content(html: str, page_url: str, root_domain: str) -> ContentExtract:
    parser = _ContentParser()
    try:
        parser.feed(html)
        parser.close()
    except SoftTimeLimitExceeded:  # time-out van de taak, geen kapotte HTML
        raise
    except Exception:  # kapotte HTML: neem wat we hebben
        pass
    parser._flush()
    page = parser.result()
    repeated = _repeated_items(parser.blocks)
    blocks = [(kind, text, item if item in repeated else None) for kind, text, item in parser.blocks]

    headings = [
        {"level": int(kind[1]), "text": text[:300]}
        for kind, text, item in blocks
        if kind in {"h1", "h2", "h3", "h4"} and item is None
    ][:MAX_HEADINGS]

    # Eerste alinea na de H1; een alinea uit een herhaald blok alleen als er geen andere is.
    first_paragraph: str | None = None
    fallback: str | None = None
    seen_h1 = not any(kind == "h1" for kind, _, _ in blocks)
    for kind, text, item in blocks:
        if kind == "h1":
            seen_h1 = True
        elif kind == "p" and seen_h1 and len(text) >= FIRST_PARAGRAPH_MIN_CHARS:
            if item is None:
                first_paragraph = text[:1500]
                break
            fallback = fallback or text[:1500]
    first_paragraph = first_paragraph or fallback

    images: list[dict[str, Any]] = []
    for raw in parser.raw_images:
        src = _image_src(raw)
        if not src or src.startswith("data:"):
            continue
        width, height = _int(raw.get("width")), _int(raw.get("height"))
        if (width is not None and width <= 2) or (height is not None and height <= 2):
            continue  # trackingpixels
        absolute = urljoin(page_url, src)
        filename = unquote(posixpath.basename(urlparse(absolute).path))
        images.append({
            "src": absolute,
            "alt": raw.get("alt") if raw["_has_alt"] else None,
            "filename": filename,
            "width": width,
            "height": height,
            "in_content": bool(raw["_in_content"]),
        })
        if len(images) >= MAX_IMAGES:
            break

    links: list[dict[str, Any]] = []
    seen: set[tuple[str, str, bool]] = set()
    external = 0
    for raw in parser.raw_links:
        href = raw["href"]
        if href.lower().startswith(_SKIP_LINK_PREFIXES):
            continue
        absolute = clean_url(href, page_url)
        if not absolute:
            continue
        if not is_internal(absolute, root_domain):
            external += 1
            continue
        # Dezelfde link in de tekst én in menu/footer apart houden: de plek is nodig om hem te vinden.
        key = (url_key(absolute), raw["text"].lower(), bool(raw["in_content"]))
        if key in seen or len(links) >= MAX_LINKS:
            continue
        seen.add(key)
        links.append({
            "url": absolute, "href": href, "text": raw["text"], "in_content": bool(raw["in_content"]),
        })

    schema_types = sorted(all_types(parser.jsonld_nodes))
    # Inclusief herhaalde blokken (zie bovenaan).
    content_words = sum(len(_WORD_RE.findall(text)) for _, text, _ in blocks)
    signals = {
        **parser.counts,
        "cta_texts": list(dict.fromkeys(parser.cta_texts))[:15],
        "question_headings": parser.question_headings,
        "details_count": parser.details_count,
        "rating_markers": parser.rating_markers,
        "author_markers": parser.author_markers,
        "schema_types": schema_types,
        "has_faq_schema": "FAQPage" in schema_types,
        "has_review_schema": bool({"Review", "AggregateRating"} & set(schema_types)),
        "external_links": external,
        "content_images": sum(1 for i in images if i["in_content"]),
        "h1": page.h1[:5],
    }

    return ContentExtract(
        title=page.title or None,
        meta_description=page.meta_description or None,
        headings=headings,
        body_text=_markdown(blocks),
        first_paragraph=first_paragraph,
        word_count=content_words,
        images=images,
        links=links,
        signals=signals,
    )
