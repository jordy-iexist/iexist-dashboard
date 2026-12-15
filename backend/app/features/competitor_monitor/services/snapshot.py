"""Van een opgehaalde pagina naar een `PageSnapshot` (pure functies op het ophalen na).

Ophalen en uitlezen gaat via de concurrentieanalyse (`pipeline.fetch_and_extract`, SSRF-veilig):
die geeft de on-page-kenmerken (`page_facts.onpage_from_extract`, met `has_faq`) en de
paginatekst als markdown (`extract_content().body_text`: "## kop", "- lijstitem", alinea's).
De tekstblokken zijn die regels in paginavolgorde; H2 en H3 worden "H2  tekst" / "H3  tekst".
Regels uit herhaalde blokken ("» ", reviews/cases/sliders) worden gewone tekst zonder "» ": hun
koppen zijn geen koppen van de pagina (ook niet in `onpage.headings`).
"""
from __future__ import annotations

import re

from app.features.competitor_analysis.schemas import OnPage
from app.features.competitor_analysis.services.pipeline import FetchOutcome, fetch_and_extract
from app.features.competitor_monitor.schemas import PageSnapshot

# Hooguit zoveel tekstblokken per pagina, en zoveel tekens per blok.
MAX_BLOCKS = 400
MAX_BLOCK_CHARS = 500
HEADING_PREFIX = {2: "H2  ", 3: "H3  "}

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_TRUNCATED = "…(ingekort)"
_REPEATED = "»"  # `content_extract.REPEATED_SEPARATOR`; regels in een herhaald blok beginnen met "» "


def is_heading_block(block: str) -> bool:
    return block.startswith(("H2  ", "H3  "))


def heading_text(block: str) -> str:
    return block[4:] if is_heading_block(block) else block


def heading_level(block: str) -> int | None:
    """Kopniveau (2 of 3) van een kopblok, anders None."""
    return int(block[1]) if is_heading_block(block) else None


def blocks_from_text(text: str, *, limit: int = MAX_BLOCKS) -> list[str]:
    """Regels van de paginatekst → tekstblokken (koppen H2/H3 met voorvoegsel, de rest als tekst)."""
    blocks: list[str] = []
    for raw in (text or "").splitlines():
        line = " ".join(raw.split())
        if not line or line == _TRUNCATED or line == _REPEATED:
            continue
        repeated = line.startswith(_REPEATED + " ")
        if repeated:
            line = line[len(_REPEATED) + 1:]
        match = _HEADING_RE.match(line)
        if match and repeated:
            line = match.group(2).strip()
        elif match:
            level = len(match.group(1))
            body = match.group(2).strip()
            if not body:
                continue
            line = f"{HEADING_PREFIX[level]}{body}" if level in HEADING_PREFIX else body
        elif line.startswith("- "):
            line = line[2:].strip()
        if not line:
            continue
        blocks.append(line[:MAX_BLOCK_CHARS])
        if len(blocks) >= limit:
            break
    return blocks


def faq_count(onpage: OnPage) -> int:
    """Aantal FAQ-vragen: koppen die een vraag zijn; minstens 1 als de pagina een FAQ-blok heeft
    (bijvoorbeeld alleen uitklapblokken), 0 zonder FAQ."""
    if not onpage.has_faq:
        return 0
    questions = sum(1 for heading in onpage.headings if heading.level >= 2 and heading.text.strip().endswith("?"))
    return max(1, questions)


def snapshot_from_outcome(outcome: FetchOutcome) -> PageSnapshot | None:
    """`PageSnapshot` van een geslaagd opgehaalde pagina; None als ophalen mislukte."""
    if outcome.status != "ok" or outcome.onpage is None:
        return None
    onpage = outcome.onpage
    return PageSnapshot(
        title=onpage.title,
        meta_description=onpage.meta_description,
        h1=onpage.h1,
        h2=[heading.text for heading in onpage.headings if heading.level == 2],
        words=int(onpage.word_count or 0),
        faq_count=faq_count(onpage),
        blocks=blocks_from_text(outcome.text),
    )


def fetch_snapshot(url: str) -> tuple[PageSnapshot | None, str | None]:
    """Haal één pagina op: (snapshot, None) of (None, korte foutmelding). Gooit nooit (behalve
    een time-out van de taak)."""
    outcome = fetch_and_extract(url)
    snapshot = snapshot_from_outcome(outcome)
    if snapshot is None:
        return None, outcome.error or "Niet opgehaald."
    return snapshot, None


__all__ = [
    "MAX_BLOCKS",
    "blocks_from_text",
    "faq_count",
    "fetch_snapshot",
    "heading_text",
    "is_heading_block",
    "snapshot_from_outcome",
]
