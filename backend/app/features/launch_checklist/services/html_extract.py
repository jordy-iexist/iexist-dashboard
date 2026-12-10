"""SEO-gegevens uit HTML halen met de stdlib-parser (geen extra dependencies)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded

_SKIP_TEXT_TAGS = {"script", "style", "noscript", "template", "svg", "head"}
# Paginachrome (menu, kop, voet, zijbalk). Fase 3 gebruikt dezelfde afbakening voor
# de hoofdinhoud; fase 1 telt er de woorden in de hoofdinhoud mee.
_CHROME_TAGS = {"nav", "aside", "header", "footer"}
_MAIN_TAGS = {"main", "article"}
_SKIP_LINK_RE = re.compile(r"skip-link|skip-to|screen-reader-text|sr-only|visually-hidden", re.IGNORECASE)
_WORD_RE = re.compile(r"[\wÀ-ÿ'-]+", re.UNICODE)
_WS_RE = re.compile(r"\s+")
_META_FACT_RE = re.compile(r"^(article:published_time|article:modified_time|author|twitter:(label|data)[1-4])$")
MAX_TIME_DATETIMES = 10
_HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
MAX_HEADING_LEVELS = 60
# Opvultekst uit een thema of paginabouwer die op de live site is blijven staan.
_PLACEHOLDER_RE = re.compile(r"\blorem\s+ipsum\b", re.IGNORECASE)
MAX_PLACEHOLDER_CHARS = 160
# Lazy-load-attributen gaan voor src: daar staat vaak een data:-placeholder of een mini-versie.
_IMAGE_SRC_ATTRS = ("data-src", "data-lazy-src", "data-original", "src")
MAX_IMAGE_URLS = 60
# Hoofdtekst (alleen in het geheugen, voor hash/simhash/leesbaarheid in `text_metrics`).
MAX_TEXT_CHARS = 60_000
# Scheiding tussen stukken tekst: blokelementen worden een regel (telt als zinsgrens),
# inline-elementen niets (een woord kan over <b>/<span> lopen), de rest een spatie.
_BLOCK_TAGS = frozenset({
    "address", "article", "aside", "blockquote", "button", "caption", "dd", "details", "div", "dl", "dt",
    "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header",
    "hr", "li", "main", "nav", "ol", "option", "p", "pre", "section", "summary", "table", "td", "th",
    "tr", "ul",
})
_INLINE_TAGS = frozenset({
    "a", "abbr", "b", "bdi", "bdo", "cite", "code", "data", "dfn", "em", "font", "i", "kbd", "label",
    "mark", "q", "s", "samp", "small", "span", "strong", "sub", "sup", "time", "u", "var", "wbr",
})
MAX_CANONICALS = 5
LONG_ALT_CHARS = 100
MAX_ALT_EXAMPLE_CHARS = 160
MAX_LONG_ALT_EXAMPLES = 5
# Ruwe gegevens voor de controles die een absolute URL nodig hebben (inventory.fill_from_html).
MAX_LINK_ATTRS = 500
MAX_FORM_ACTIONS = 20
MAX_ASSET_URLS = 300
MAX_META_REFRESH_CHARS = 200
# Ronde 3: ids/ankers voor links binnen de pagina, ingesloten bronnen (mixed content en de
# resource-ronde in inventory) en de ruwe JSON-LD-blokken (schema_validate). Niet opgeslagen.
MAX_ANCHOR_IDS = 2000
MAX_EMBED_URLS = 300
MAX_SCRIPT_URLS = 100
MAX_STYLESHEET_URLS = 100
MAX_JSONLD_BLOCKS = 30
# Tags waarvan `src` ingesloten wordt (mixed content); <img> en <script> lopen via eigen code.
_EMBED_SRC_TAGS = frozenset({"iframe", "video", "audio", "source"})
_REFRESH_URL_RE = re.compile(r"url\s*=", re.IGNORECASE)
_TWITTER_KEYS = frozenset({"twitter:card", "twitter:title", "twitter:description", "twitter:image"})
# Stand van de <head>: nog niets gezien (telt als head: de tag mag ontbreken), in de head, erna.
_HEAD_BEFORE, _HEAD_IN, _HEAD_AFTER = 0, 1, 2


@dataclass
class ExtractedPage:
    title: str | None = None
    meta_description: str | None = None
    meta_robots: str | None = None
    canonical: str | None = None
    lang: str | None = None
    hreflang: list[dict[str, str]] = field(default_factory=list)
    h1: list[str] = field(default_factory=list)
    h2: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    images_total: int = 0
    images_missing_alt: int = 0
    schema_types: list[str] = field(default_factory=list)
    open_graph: dict[str, str] = field(default_factory=dict)
    # Alle woorden in de body (ruwe HTML); de SSR-checks rekenen hiermee.
    word_count: int = 0
    # Woorden buiten nav/header/footer/aside; None als de pagina geen van die
    # elementen heeft (geen herkenbare structuur, dan is het totaal het enige eerlijke getal).
    main_word_count: int | None = None
    # Publicatiegegevens uit <meta> ("article:published_time", "article:modified_time", "author",
    # "twitter:labelN"/"twitter:dataN"); eerste waarde per sleutel.
    meta_facts: dict[str, str] = field(default_factory=dict)
    # Waarden van <time datetime="…"> in de pagina (uniek, begrensd).
    time_datetimes: list[str] = field(default_factory=list)
    # Niveaus van de koppen (1–6) in paginavolgorde, begrensd. Een H1 telt altijd mee; H2–H6
    # alleen buiten menu/kop/voet/zijbalk, zodat een H3 in het menu vóór de H1 niet meetelt.
    heading_levels: list[int] = field(default_factory=list)
    # Fragment rond de eerste "lorem ipsum" in zichtbare tekst (niet in script/style e.d.); None = niets.
    placeholder_text: str | None = None
    # Afbeeldingsadressen zoals ze in de HTML staan (lazy-load-attribuut vóór src, uniek,
    # zonder data:-URL's en zonder srcset/<source>), begrensd.
    image_urls: list[str] = field(default_factory=list)
    # <title>-tags buiten <svg>; `title_in_body`: er staat er een na de <head>.
    title_count: int = 0
    title_in_body: bool = False
    meta_description_count: int = 0
    meta_description_in_body: bool = False
    canonical_count: int = 0
    # Verschillende canonical-href's zoals geschreven, begrensd.
    canonicals: list[str] = field(default_factory=list)
    # `content` van <meta http-equiv="refresh"> als er een URL in staat.
    meta_refresh: str | None = None
    viewport: str | None = None
    # twitter:card/title/description/image (via name of property); eerste waarde per sleutel.
    twitter: dict[str, str] = field(default_factory=dict)
    # De eerste H1 heeft geen tekst maar wel een afbeelding met alt-tekst (die alt staat erbij).
    h1_alt_only: bool = False
    h1_img_alt: str | None = None
    images_empty_alt: int = 0
    images_long_alt_count: int = 0
    images_long_alt: list[str] = field(default_factory=list)
    # <img> zonder width of height (afbeeldingen met alleen een data:-bron tellen niet).
    images_no_dimensions: int = 0
    # Ruw, nog niet absoluut: (href, rel in kleine letters, target in kleine letters) van
    # <a>'s met nofollow of target; actions van formulieren; src/href van img, script en link.
    link_attrs: list[tuple[str, str, str]] = field(default_factory=list)
    form_actions: list[str] = field(default_factory=list)
    asset_urls: list[str] = field(default_factory=list)
    # datePublished/dateModified uit JSON-LD (ook in @graph) als "published"/"modified".
    jsonld_dates: dict[str, str] = field(default_factory=dict)
    # Zichtbare tekst buiten menu/kop/voet/zijbalk (zonder die structuur: alle zichtbare tekst),
    # begrensd op MAX_TEXT_CHARS. Wordt niet opgeslagen.
    main_text: str = ""
    # Ronde 3, ruw en niet opgeslagen (zie inventory._page_facts en de resource-ronde):
    # - `anchor_ids`: waarden van id="…" op elk element en name="…" op <a> (doelen van "#x");
    # - `embed_urls`: src/href zoals geschreven van img[src], script[src], stylesheets,
    #   iframe/video/audio/source[src] (voor mixed content; uniek, begrensd);
    # - `script_urls` / `stylesheet_urls`: script[src] en <link rel="stylesheet" href> (uniek);
    # - `jsonld_blocks`: de inhoud van elk <script type="application/ld+json">, onbewerkt.
    anchor_ids: set[str] = field(default_factory=set)
    embed_urls: list[str] = field(default_factory=list)
    script_urls: list[str] = field(default_factory=list)
    stylesheet_urls: list[str] = field(default_factory=list)
    jsonld_blocks: list[str] = field(default_factory=list)


def _clean(value: str | None) -> str:
    return _WS_RE.sub(" ", str(value or "")).strip()


def _add_unique(values: list[str], value: str, limit: int) -> None:
    """`value` achteraan toevoegen als hij gevuld, nieuw en geen data:-URL is (tot `limit`)."""
    if value and not value.lower().startswith("data:") and value not in values and len(values) < limit:
        values.append(value)


def _collect_schema_types(node: Any, out: list[str]) -> None:
    if isinstance(node, list):
        for item in node:
            _collect_schema_types(item, out)
        return
    if not isinstance(node, dict):
        return
    raw_type = node.get("@type")
    if isinstance(raw_type, str):
        out.append(raw_type)
    elif isinstance(raw_type, list):
        out.extend(str(t) for t in raw_type if isinstance(t, str))
    graph = node.get("@graph")
    if graph is not None:
        _collect_schema_types(graph, out)


def _collect_jsonld_dates(node: Any, out: dict[str, str], depth: int = 0) -> None:
    """Eerste datePublished/dateModified op het hoogste niveau of in @graph (geen reviews e.d. dieper)."""
    if isinstance(node, list):
        for item in node:
            _collect_jsonld_dates(item, out, depth)
        return
    if not isinstance(node, dict):
        return
    for key, name in (("datePublished", "published"), ("dateModified", "modified")):
        value = node.get(key)
        if name not in out and isinstance(value, str) and value.strip():
            out[name] = value.strip()[:60]
    graph = node.get("@graph")
    if graph is not None and depth < 3:
        _collect_jsonld_dates(graph, out, depth + 1)


class _SeoParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.page = ExtractedPage()
        self._in_title = False
        self._title_parts: list[str] = []
        self._heading: str | None = None
        self._heading_parts: list[str] = []
        self._skip_depth = 0
        self._in_jsonld = False
        self._jsonld_parts: list[str] = []
        self._words = 0
        self._main_words = 0
        self._chrome: list[str] = []
        self._main_depth = 0
        self._saw_chrome = False
        self._head_state = _HEAD_BEFORE
        self._svg_depth = 0
        # Tekst als stukken (join in `result`), met het aantal tekens tot nu toe.
        self._body_text_parts: list[str] = []
        self._body_text_chars = 0
        self._main_text_parts: list[str] = []
        self._main_text_chars = 0
        # Alt-tekst van de eerste afbeelding met alt in de eerste H1 (zolang die open is).
        self._first_h1_alt: str | None = None
        self._asset_seen: set[str] = set()

    @property
    def in_content(self) -> bool:
        """Tekst buiten paginachrome en buiten script/style e.d."""
        return not self._chrome and self._skip_depth == 0

    def _track_chrome_start(self, tag: str, a: dict[str, str]) -> None:
        if tag in _MAIN_TAGS:
            self._main_depth += 1
        if tag in _CHROME_TAGS:
            # <header>/<footer> binnen <main>/<article> horen bij de inhoud.
            always = tag in {"nav", "aside"}
            if self._chrome or always or self._main_depth == 0:
                self._chrome.append(tag)
                self._saw_chrome = True
        elif a.get("role", "").lower() == "navigation" and tag in {"div", "ul", "section"}:
            self._chrome.append(tag)
            self._saw_chrome = True
        elif tag == "a" and _SKIP_LINK_RE.search(a.get("class", "")):
            self._chrome.append(tag)  # "Ga naar de inhoud"; zegt niets over de paginastructuur

    def _track_chrome_end(self, tag: str) -> None:
        if tag in _MAIN_TAGS:
            self._main_depth = max(0, self._main_depth - 1)
        if self._chrome and self._chrome[-1] == tag:
            self._chrome.pop()

    # --- tags -----------------------------------------------------------
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        a = {k.lower(): (v or "") for k, v in attrs}
        self._collect_tag_facts(tag, a)

        if tag == "html" and a.get("lang"):
            self.page.lang = a["lang"].strip()
        elif tag == "title" and self.page.title is None:
            self._in_title = True
        elif tag == "meta":
            self._handle_meta(a)
        elif tag == "link":
            rel = a.get("rel", "").lower().split()
            href = a.get("href", "").strip()
            if "canonical" in rel and href and self.page.canonical is None:
                self.page.canonical = href
            if "alternate" in rel and a.get("hreflang") and href:
                self.page.hreflang.append({"lang": a["hreflang"], "href": href})
        elif tag in _HEADING_TAGS:
            if tag in {"h1", "h2"}:
                self._heading = tag
                self._heading_parts = []
            # `_chrome` hoort hier nog bij de omliggende elementen (de kop zelf is geen chrome).
            if (tag == "h1" or not self._chrome) and len(self.page.heading_levels) < MAX_HEADING_LEVELS:
                self.page.heading_levels.append(int(tag[1]))
        elif tag == "a":
            href = a.get("href", "").strip()
            if href:
                self.page.links.append(href)
        elif tag == "img":
            self.page.images_total += 1
            if "alt" not in a:
                # alt="" is bewust decoratief; alleen ontbrekend attribuut telt.
                self.page.images_missing_alt += 1
            self._add_image_url(a)
        elif tag == "time":
            value = _clean(a.get("datetime"))
            if value and value not in self.page.time_datetimes and len(self.page.time_datetimes) < MAX_TIME_DATETIMES:
                self.page.time_datetimes.append(value[:60])
        elif tag == "script":
            if "ld+json" in a.get("type", "").lower():
                self._in_jsonld = True
                self._jsonld_parts = []

        if tag in _SKIP_TEXT_TAGS:
            self._skip_depth += 1
        self._track_chrome_start(tag, a)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag.lower() in _SKIP_TEXT_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
        if tag.lower() == "svg":
            self._svg_depth = max(0, self._svg_depth - 1)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "head" and self._head_state != _HEAD_AFTER:
            self._head_state = _HEAD_AFTER
        elif tag == "svg":
            self._svg_depth = max(0, self._svg_depth - 1)
        if tag in _BLOCK_TAGS:
            self._add_text("\n")
        elif tag not in _INLINE_TAGS:
            self._add_text(" ")

        if tag == "title" and self._in_title:
            self._in_title = False
            self.page.title = _clean("".join(self._title_parts))
        elif tag in {"h1", "h2"} and self._heading == tag:
            text = _clean("".join(self._heading_parts))
            if tag == "h1" and not self.page.h1:
                # De eerste H1: alleen een afbeelding met alt-tekst, geen tekst.
                alt = self._first_h1_alt
                self.page.h1_alt_only = not text and bool(alt)
                self.page.h1_img_alt = alt if self.page.h1_alt_only else None
                self._first_h1_alt = None
            (self.page.h1 if tag == "h1" else self.page.h2).append(text)
            self._heading = None
        elif tag == "script" and self._in_jsonld:
            self._in_jsonld = False
            raw = "".join(self._jsonld_parts)
            if len(self.page.jsonld_blocks) < MAX_JSONLD_BLOCKS:
                self.page.jsonld_blocks.append(raw)
            self._parse_jsonld(raw)

        if tag in _SKIP_TEXT_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
        self._track_chrome_end(tag)

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_parts.append(data)
        if self._in_jsonld:
            self._jsonld_parts.append(data)
        if self._heading:
            self._heading_parts.append(data)
        if self._skip_depth == 0:
            if self.page.placeholder_text is None:
                self._find_placeholder(data)
            words = len(_WORD_RE.findall(data))
            self._words += words
            if not self._chrome:
                self._main_words += words
            # Regelovergangen in de bron zijn witruimte; "\n" is de grens tussen blokelementen.
            self._add_text(data.replace("\r", " ").replace("\n", " "))

    # --- helpers --------------------------------------------------------
    def _add_text(self, text: str) -> None:
        """Zichtbare tekst (of een scheiding) bewaren: alle tekst en de tekst buiten paginachrome."""
        if self._skip_depth:
            return
        if self._body_text_chars < MAX_TEXT_CHARS:
            self._body_text_parts.append(text)
            self._body_text_chars += len(text)
        if not self._chrome and self._main_text_chars < MAX_TEXT_CHARS:
            self._main_text_parts.append(text)
            self._main_text_chars += len(text)

    def _collect_tag_facts(self, tag: str, a: dict[str, str]) -> None:
        """Tellingen en ruwe gegevens per tag voor de controles in `facts` (zie inventory)."""
        page = self.page
        if tag in _BLOCK_TAGS:
            self._add_text("\n")
        elif tag not in _INLINE_TAGS:
            self._add_text(" ")
        self._collect_round3_facts(tag, a)

        if tag == "head":
            if self._head_state == _HEAD_BEFORE:
                self._head_state = _HEAD_IN
        elif tag == "body":
            self._head_state = _HEAD_AFTER
        elif tag == "svg":
            self._svg_depth += 1
        elif tag == "title":
            if self._svg_depth == 0:
                page.title_count += 1
                if self._head_state == _HEAD_AFTER:
                    page.title_in_body = True
        elif tag == "meta":
            self._collect_meta_facts(a)
        elif tag == "link":
            rel = a.get("rel", "").lower().split()
            href = a.get("href", "").strip()
            if "canonical" in rel:
                page.canonical_count += 1
                if href and href not in page.canonicals and len(page.canonicals) < MAX_CANONICALS:
                    page.canonicals.append(href)
            self._add_asset(href)
        elif tag == "script":
            self._add_asset(a.get("src", "").strip())
        elif tag == "img":
            self._collect_image_facts(a)
        elif tag == "a":
            rel = a.get("rel", "").lower()
            target = a.get("target", "").strip().lower()
            href = a.get("href", "").strip()
            if href and ("nofollow" in rel or target) and len(page.link_attrs) < MAX_LINK_ATTRS:
                page.link_attrs.append((href, rel, target))
        elif tag == "form":
            action = a.get("action", "").strip()
            if action and len(page.form_actions) < MAX_FORM_ACTIONS:
                page.form_actions.append(action)

    def _collect_round3_facts(self, tag: str, a: dict[str, str]) -> None:
        """Ankerdoelen, ingesloten bronnen, scripts en stylesheets (ronde 3)."""
        page = self.page
        for value in (a.get("id", ""), a.get("name", "") if tag == "a" else ""):
            value = value.strip()
            if value and len(page.anchor_ids) < MAX_ANCHOR_IDS:
                page.anchor_ids.add(value)
        src = a.get("src", "").strip()
        if tag == "link" and "stylesheet" in a.get("rel", "").lower().split():
            href = a.get("href", "").strip()
            _add_unique(page.stylesheet_urls, href, MAX_STYLESHEET_URLS)
            _add_unique(page.embed_urls, href, MAX_EMBED_URLS)
        elif tag == "script":
            _add_unique(page.script_urls, src, MAX_SCRIPT_URLS)
            _add_unique(page.embed_urls, src, MAX_EMBED_URLS)
        elif tag == "img" or tag in _EMBED_SRC_TAGS:
            _add_unique(page.embed_urls, src, MAX_EMBED_URLS)

    def _collect_meta_facts(self, a: dict[str, str]) -> None:
        page = self.page
        name = a.get("name", "").lower()
        prop = a.get("property", "").lower()
        content = _clean(a.get("content"))
        if name == "description":
            page.meta_description_count += 1
            if self._head_state == _HEAD_AFTER:
                page.meta_description_in_body = True
        elif name == "viewport" and page.viewport is None:
            page.viewport = content
        if (
            page.meta_refresh is None
            and a.get("http-equiv", "").strip().lower() == "refresh"
            and _REFRESH_URL_RE.search(content)
        ):
            page.meta_refresh = content[:MAX_META_REFRESH_CHARS]
        for key in (name, prop):
            if key in _TWITTER_KEYS and content:
                page.twitter.setdefault(key, content[:300])

    def _collect_image_facts(self, a: dict[str, str]) -> None:
        page = self.page
        if "alt" in a:
            alt = _clean(a["alt"])
            if not alt:
                page.images_empty_alt += 1
            elif len(alt) > LONG_ALT_CHARS:
                page.images_long_alt_count += 1
                example = alt[:MAX_ALT_EXAMPLE_CHARS]
                if example not in page.images_long_alt and len(page.images_long_alt) < MAX_LONG_ALT_EXAMPLES:
                    page.images_long_alt.append(example)
            if alt and self._heading == "h1" and not page.h1 and self._first_h1_alt is None:
                self._first_h1_alt = alt[:MAX_ALT_EXAMPLE_CHARS]
        sources = [a.get(attr, "").strip() for attr in _IMAGE_SRC_ATTRS]
        sources = [s for s in sources if s and not s.lower().startswith("data:")]
        if sources and (not a.get("width", "").strip() or not a.get("height", "").strip()):
            page.images_no_dimensions += 1
        for src in sources:
            self._add_asset(src)

    def _add_asset(self, url: str) -> None:
        if not url or url in self._asset_seen or len(self.page.asset_urls) >= MAX_ASSET_URLS:
            return
        self._asset_seen.add(url)
        self.page.asset_urls.append(url)

    def _add_image_url(self, a: dict[str, str]) -> None:
        if len(self.page.image_urls) >= MAX_IMAGE_URLS:
            return
        for attr in _IMAGE_SRC_ATTRS:
            value = a.get(attr, "").strip()
            if not value or value.lower().startswith("data:"):
                continue
            if value not in self.page.image_urls:
                self.page.image_urls.append(value)
            return

    def _find_placeholder(self, data: str) -> None:
        match = _PLACEHOLDER_RE.search(data)
        if not match:
            return
        start = max(0, match.start() - 60)
        fragment = _clean(data[start:match.end() + MAX_PLACEHOLDER_CHARS])
        self.page.placeholder_text = fragment[:MAX_PLACEHOLDER_CHARS]

    def _handle_meta(self, a: dict[str, str]) -> None:
        name = a.get("name", "").lower()
        prop = a.get("property", "").lower()
        content = _clean(a.get("content"))
        if name == "description" and self.page.meta_description is None:
            self.page.meta_description = content
        elif name in {"robots", "googlebot"} and content:
            existing = self.page.meta_robots
            self.page.meta_robots = f"{existing}, {content}" if existing else content
        if prop.startswith("og:") and content:
            self.page.open_graph.setdefault(prop, content)
        # Rank Math/Yoast zetten article:* als property, twitter:* en author als name (soms andersom).
        for key in (prop, name):
            if key and content and _META_FACT_RE.match(key):
                self.page.meta_facts.setdefault(key, content[:300])

    def _parse_jsonld(self, raw: str) -> None:
        raw = raw.strip()
        if not raw:
            return
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            return
        found: list[str] = []
        _collect_schema_types(data, found)
        for t in found:
            if t not in self.page.schema_types:
                self.page.schema_types.append(t)
        _collect_jsonld_dates(data, self.page.jsonld_dates)

    def result(self) -> ExtractedPage:
        if self._in_title and self.page.title is None:
            self.page.title = _clean("".join(self._title_parts))
        self.page.word_count = self._words
        self.page.main_word_count = self._main_words if self._saw_chrome else None
        parts = self._main_text_parts if self._saw_chrome else self._body_text_parts
        self.page.main_text = "".join(parts)[:MAX_TEXT_CHARS]
        return self.page


def extract_page(html: str) -> ExtractedPage:
    parser = _SeoParser()
    try:
        parser.feed(html)
        parser.close()
    except SoftTimeLimitExceeded:  # time-out van de taak, geen kapotte HTML
        raise
    except Exception:  # kapotte HTML: neem wat we hebben
        pass
    return parser.result()
