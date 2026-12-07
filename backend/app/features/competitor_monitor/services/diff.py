"""Twee snapshots van dezelfde pagina vergelijken (pure functies).

- Content: `difflib` op de tekstblokken. Het verschil is het aandeel gewijzigde woorden
  (`change_pct`, 0–100). Vanaf
  `COMPETITOR_MONITOR_MIN_CHANGE_PCT` (standaard 5) telt het als wijziging. De verschilregels
  zijn de weggehaalde (`remove`) en toegevoegde (`add`) blokken met de dichtstbijzijnde kop
  erboven als `context`; hooguit `MAX_DIFF_LINES`, daarna `lines_truncated`.
- Title/meta: de title of de meta description is anders (witruimte genegeerd).
- Nieuwe concurrent: een URL die bij deze klant nog niet in `competitor_monitor_pages` stond.
"""
from __future__ import annotations

from datetime import datetime
from difflib import SequenceMatcher

from app.core.config import settings
from app.features.competitor_monitor.schemas import (
    MAX_DIFF_LINES,
    ChangeDetail,
    DiffLine,
    Metric,
    PageSnapshot,
)
from app.features.competitor_monitor.services.snapshot import heading_level, heading_text, is_heading_block


def min_change_pct() -> float:
    return float(settings.competitor_monitor_min_change_pct)


def _words(block: str) -> int:
    return len(heading_text(block).split())


def change_pct(before: list[str], after: list[str]) -> float:
    """Aandeel gewijzigde tekst (0–100) tussen twee lijsten tekstblokken: het grootste van
    (woorden in weggehaalde blokken, woorden in toegevoegde blokken), gedeeld door het aantal
    woorden van de langste versie. 640 woorden erbij op 1.510 → 640 / 2.150 = 30%; een alinea van
    50 woorden herschreven op 1.000 → 5%."""
    total = max(sum(_words(b) for b in before), sum(_words(b) for b in after))
    if total == 0:
        return 0.0
    matcher = SequenceMatcher(None, before, after, autojunk=False)
    removed = added = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        removed += sum(_words(b) for b in before[i1:i2])
        added += sum(_words(b) for b in after[j1:j2])
    return round(min(100.0, 100.0 * max(removed, added) / total), 1)


def _line(op: str, block: str) -> DiffLine:
    """Een toegevoegd of weggehaald blok als verschilregel (kop zonder voorvoegsel, met niveau)."""
    return DiffLine(
        op=op, text=heading_text(block), heading=is_heading_block(block), level=heading_level(block)
    )


def _heading_above(blocks: list[str], index: int) -> str | None:
    """Het dichtstbijzijnde kopblok vóór positie `index` (met voorvoegsel), of None."""
    for block in reversed(blocks[:index]):
        if is_heading_block(block):
            return block
    return None


def diff_lines(before: list[str], after: list[str], *, limit: int = MAX_DIFF_LINES) -> tuple[list[DiffLine], bool]:
    """Verschilregels in paginavolgorde: per blok wijzigingen eerst de kop erboven als context
    (alleen als die anders is dan de vorige context), dan de weggehaalde en toegevoegde blokken.
    Geeft (regels, afgekapt)."""
    lines: list[DiffLine] = []
    truncated = False
    last_context: str | None = None

    def add(line: DiffLine) -> bool:
        nonlocal truncated
        if len(lines) >= limit:
            truncated = True
            return False
        lines.append(line)
        return True

    matcher = SequenceMatcher(None, before, after, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        # Bij toevoegen of vervangen de kop erboven in de nieuwe versie, bij weghalen in de oude.
        context = _heading_above(before, i1) if tag == "delete" else _heading_above(after, j1)
        if context is not None and context != last_context:
            if not add(
                DiffLine(op="context", text=heading_text(context), heading=True, level=heading_level(context))
            ):
                break
            last_context = context
        stop = False
        for block in before[i1:i2]:
            if not add(_line("remove", block)):
                stop = True
                break
        if stop:
            break
        for block in after[j1:j2]:
            if not add(_line("add", block)):
                stop = True
                break
            if is_heading_block(block):
                last_context = block
        if stop:
            break
    return lines, truncated


def content_change(
    before: PageSnapshot,
    after: PageSnapshot,
    *,
    compared_at: datetime | None,
    min_pct: float | None = None,
) -> ChangeDetail | None:
    """De inhoudswijziging, of None onder de drempel."""
    threshold = min_change_pct() if min_pct is None else min_pct
    pct = change_pct(before.blocks, after.blocks)
    if pct <= 0 or pct < threshold:
        return None
    lines, truncated = diff_lines(before.blocks, after.blocks)
    return ChangeDetail(
        compared_at=compared_at,
        lines=lines,
        lines_truncated=truncated,
        words=Metric(before=before.words, after=after.words),
        h2=Metric(before=len(before.h2), after=len(after.h2)),
        faq=Metric(before=before.faq_count, after=after.faq_count),
        change_pct=pct,
    )


def _norm(value: str | None) -> str:
    return " ".join((value or "").split())


def title_meta_change(
    before: PageSnapshot, after: PageSnapshot, *, compared_at: datetime | None
) -> ChangeDetail | None:
    """Title en/of meta description gewijzigd (alleen wat wijzigde wordt gevuld), anders None."""
    title_changed = _norm(before.title) != _norm(after.title)
    meta_changed = _norm(before.meta_description) != _norm(after.meta_description)
    if not title_changed and not meta_changed:
        return None
    detail = ChangeDetail(compared_at=compared_at)
    if title_changed:
        detail.title_before = _norm(before.title) or None
        detail.title_after = _norm(after.title) or None
    if meta_changed:
        detail.meta_before = _norm(before.meta_description) or None
        detail.meta_after = _norm(after.meta_description) or None
    return detail


def new_competitor_detail(*, known_domain: bool, opportunity: bool) -> ChangeDetail:
    return ChangeDetail(compared_at=None, known_domain=known_domain, opportunity=opportunity)


def added_sections(detail: ChangeDetail) -> list[str]:
    """Toegevoegde koppen uit de verschilregels (voor de samenvatting)."""
    return [line.text for line in detail.lines if line.op == "add" and line.heading]


__all__ = [
    "added_sections",
    "change_pct",
    "content_change",
    "diff_lines",
    "min_change_pct",
    "new_competitor_detail",
    "title_meta_change",
]
