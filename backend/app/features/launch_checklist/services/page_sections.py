"""Fase 3 › pagina › Verbeteren: de tekst van een pagina in secties knippen.

`split_sections(body_text)` knipt de opgeslagen hoofdtekst (eenvoudige markdown uit
`content_extract`: `# H1`, `## H2`, `- lijst`, alinea's) op regels die met `## ` beginnen:

- `intro`: de H1 (als kop) en de tekst tot de eerste H2; weggelaten als er geen tekst is;
- `h2`: elke H2 met de tekst eronder (H3's en lijsten horen bij de sectie);
- `whole`: zonder H2's één sectie "Hele tekst" met de hele tekst;
- `block`: herhaalde blokken (reviews, cases, sliders). `content_extract` zet die regels met "» "
  ervoor in de tekst (een losse "»" scheidt twee items); ze knippen dus nooit een sectie. Heeft een
  sectie zulke regels, dan komen ze eruit en volgt direct na die sectie één `block`-sectie met
  dezelfde kop, de regels zonder "» " (items gescheiden door een lege regel) en `items` = het
  aantal items. Staat er buiten de blokken niets in de sectie, dan vervalt de sectie zelf en blijft
  alleen het blok over. Blokken worden nooit herschreven (`page_rewrite.plan_rewrite`).

Elke sectie heeft een stabiele `key`: "intro", "whole" of "<volgnummer>-<slug van de kop>"
(volgnummer vanaf 1 per H2); een blok heeft de sleutel van zijn sectie plus "-blok". Zolang de
pagina niet opnieuw gescand is, blijft de tekst gelijk en dus ook de sleutel; pagina's zonder
herhaalde blokken houden dezelfde sleutels als vóór de blokken. Een nieuwe sectie (onderwerp uit
de vergelijking) heeft de sleutel "new-<slug van het onderwerp>".

Puur: geen database, geen netwerk.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# Voorstellen voor een herschreven of nieuwe sectie (LaunchContentSuggestion).
SECTION_REWRITE_ITEM = "c3_section_rewrite"
SECTION_REWRITE_AGENT = "section_rewrite"
SECTION_REWRITE_LABEL = "Sectie herschrijven"

INTRO_KEY = "intro"
WHOLE_KEY = "whole"
NEW_PREFIX = "new-"
WHOLE_HEADING = "Hele tekst"
INTRO_HEADING = "Intro"
BLOCK_KIND = "block"
BLOCK_SUFFIX = "-blok"
# Zoals `content_extract.REPEATED_PREFIX` / `REPEATED_SEPARATOR` (hier los om geen HTML-parser te importeren).
REPEATED_PREFIX = "» "
REPEATED_SEPARATOR = "»"
MAX_SLUG_CHARS = 40

_WORD_RE = re.compile(r"[\wÀ-ÿ'-]+", re.UNICODE)
_SLUG_RE = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class Section:
    key: str
    kind: str  # intro | h2 | whole | block
    heading: str
    text: str
    words: int
    items: int = 0  # alleen bij `block`: het aantal herhaalde items

    @property
    def markdown(self) -> str:
        """De sectie zoals hij op de pagina staat (kop + tekst), voor `current_value`."""
        if self.kind == "h2":
            return f"## {self.heading}\n\n{self.text}".strip()
        if self.kind == "intro" and self.heading != INTRO_HEADING:
            return f"# {self.heading}\n\n{self.text}".strip()
        return self.text.strip()


def count_words(text: str | None) -> int:
    return len(_WORD_RE.findall(text or ""))


def slugify(text: str | None) -> str:
    """Kleine letters, alleen a-z en cijfers met streepjes: "Wat kost SEO?" → "wat-kost-seo"."""
    normalized = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii")
    slug = _SLUG_RE.sub("-", normalized.lower()).strip("-")
    return slug[:MAX_SLUG_CHARS].strip("-") or "sectie"


def new_section_key(topic: str) -> str:
    return f"{NEW_PREFIX}{slugify(topic)}"


def _clean(lines: list[str]) -> str:
    return "\n".join(lines).strip()


def is_repeated_line(line: str) -> bool:
    """Regel uit een herhaald blok (reviews, cases, sliders) in de tekst uit `content_extract`."""
    return line == REPEATED_SEPARATOR or line.startswith(REPEATED_PREFIX)


def _split_repeated(lines: list[str]) -> tuple[list[str], str, int]:
    """(eigen regels, tekst van de herhaalde blokken, aantal items)."""
    own: list[str] = []
    block: list[str] = []
    items = 0
    in_item = False
    for line in lines:
        if line.startswith(REPEATED_PREFIX):
            if not in_item:
                items += 1
                if block:
                    block.append("")
            in_item = True
            block.append(line[len(REPEATED_PREFIX):])
        else:
            in_item = False
            if line != REPEATED_SEPARATOR:
                own.append(line)
    return own, _clean(block), items


def _with_block(section: Section, lines: list[str]) -> list[Section]:
    """De sectie met daarna het blok met herhaalde regels (als die er zijn)."""
    own, block, items = _split_repeated(lines)
    if not items:
        return [section]
    text = _clean(own)
    out: list[Section] = []
    if text:
        out.append(Section(key=section.key, kind=section.kind, heading=section.heading, text=text,
                           words=count_words(text)))
    out.append(Section(key=f"{section.key}{BLOCK_SUFFIX}", kind=BLOCK_KIND, heading=section.heading,
                       text=block, words=count_words(block), items=items))
    return out


def split_sections(body_text: str | None) -> list[Section]:
    """De secties van een pagina in documentvolgorde (zie bovenaan). Lege tekst = geen secties."""
    text = (body_text or "").replace("\r\n", "\n").strip()
    if not text:
        return []
    lines = text.split("\n")
    starts = [i for i, line in enumerate(lines) if line.startswith("## ")]
    if not starts:
        whole = Section(key=WHOLE_KEY, kind="whole", heading=WHOLE_HEADING, text=text, words=count_words(text))
        return _with_block(whole, lines)

    sections: list[Section] = []
    intro_lines = lines[:starts[0]]
    heading = INTRO_HEADING
    body: list[str] = []
    for line in intro_lines:
        if heading == INTRO_HEADING and line.startswith("# "):
            heading = line[2:].strip() or INTRO_HEADING
            continue
        body.append(line)
    intro_text = _clean(body)
    if intro_text:
        intro = Section(key=INTRO_KEY, kind="intro", heading=heading, text=intro_text,
                        words=count_words(intro_text))
        sections.extend(_with_block(intro, body))

    used: set[str] = set()
    for index, start in enumerate(starts, start=1):
        end = starts[index] if index < len(starts) else len(lines)
        title = lines[start][3:].strip()
        section_lines = lines[start + 1:end]
        section_text = _clean(section_lines)
        key = f"{index}-{slugify(title)}"
        while key in used:  # kan niet door het volgnummer, maar voor de zekerheid
            key += "-x"
        used.add(key)
        section = Section(key=key, kind="h2", heading=title, text=section_text, words=count_words(section_text))
        sections.extend(_with_block(section, section_lines))
    return sections


def first_paragraph(body_text: str | None, min_chars: int = 60) -> str | None:
    """Eerste alinea na de H1 (zoals `content_extract`), uit de markdown van een pagina. Een alinea
    uit een herhaald blok ("» ") alleen als er geen andere is."""
    lines = [line.strip() for line in (body_text or "").split("\n")]
    seen_h1 = not any(line.startswith("# ") for line in lines)
    fallback: str | None = None
    for line in lines:
        if line.startswith("# "):
            seen_h1 = True
            continue
        repeated = line.startswith(REPEATED_PREFIX)
        if repeated:
            line = line[len(REPEATED_PREFIX):].strip()
        if not seen_h1 or not line or line.startswith(("#", "- ", "…", REPEATED_SEPARATOR)):
            continue
        if len(line) >= min_chars:
            if not repeated:
                return line[:1500]
            fallback = fallback or line[:1500]
    return fallback


__all__ = [
    "BLOCK_KIND",
    "BLOCK_SUFFIX",
    "INTRO_KEY",
    "NEW_PREFIX",
    "SECTION_REWRITE_AGENT",
    "SECTION_REWRITE_ITEM",
    "SECTION_REWRITE_LABEL",
    "WHOLE_KEY",
    "Section",
    "count_words",
    "first_paragraph",
    "is_repeated_line",
    "new_section_key",
    "slugify",
    "split_sections",
]
