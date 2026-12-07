"""De lijst gevolgde zoekwoorden: het voorstel uit het zoekwoordonderzoek en het schoonmaken.

Pure functies (op `settings` na). Het onderzoek wordt gelezen zoals het scherm Zoekwoordonderzoek
het toont (`research_mappers.snapshot_of` / `edits_of` en `research_compute.groups_out`, dezelfde
stap als `research_mappers.to_overview`), zodat vinkjes en handmatige prioriteit meetellen.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from app.core.config import settings
from app.db.models import CustomerKeywordResearch
from app.features.competitor_monitor.schemas import (
    DEFAULT_KEYWORD_COUNT,
    KEYWORD_MAX_CHARS,
    MonitorKeyword,
)
from app.features.customers.rankings import keyword_key
from app.features.keywords.research_mappers import edits_of, snapshot_of
from app.features.keywords.services import research_compute

_PRIORITY_ORDER = {"hoog": 0, "middel": 1, "laag": 2}


class TooManyKeywordsError(ValueError):
    """Meer zoekwoorden dan het maximum (na het schoonmaken)."""

    def __init__(self, count: int, maximum: int):
        super().__init__(f"{count} > {maximum}")
        self.count = count
        self.maximum = maximum


@dataclass(frozen=True)
class ResearchCandidate:
    """Een zoekwoord uit een aangevinkte, niet-merkgroep van het onderzoek."""

    keyword: str
    key: str
    group: str
    priority: str
    volume: int | None
    url: str | None = None  # rankende pagina van de klant volgens het onderzoek


def max_keywords() -> int:
    return int(settings.competitor_monitor_max_keywords)


def has_research(row: CustomerKeywordResearch | None) -> bool:
    """Heeft de klant een afgerond zoekwoordonderzoek (een opgeslagen resultaat)?"""
    return snapshot_of(row) is not None


def research_candidates(row: CustomerKeywordResearch | None) -> list[ResearchCandidate]:
    """Alle zoekwoorden uit aangevinkte groepen zonder merkgroepen (intent "merk" of geen
    prioriteit), op prioriteit hoog > middel > laag en daarbinnen volume aflopend; elk
    zoekwoord één keer (de eerste plek telt)."""
    snapshot = snapshot_of(row)
    if snapshot is None:
        return []
    candidates: list[ResearchCandidate] = []
    for group in research_compute.groups_out(snapshot, edits_of(row)):
        if not group.included or group.intent == "merk" or group.priority is None:
            continue
        for keyword in group.keywords:
            candidates.append(ResearchCandidate(
                keyword=keyword.keyword, key=keyword_key(keyword.keyword), group=group.name,
                priority=group.priority, volume=keyword.volume, url=keyword.url,
            ))
    candidates.sort(key=lambda c: (_PRIORITY_ORDER.get(c.priority, 3), c.volume is None, -(c.volume or 0), c.key))
    seen: set[str] = set()
    unique: list[ResearchCandidate] = []
    for candidate in candidates:
        if candidate.key and candidate.key not in seen:
            seen.add(candidate.key)
            unique.append(candidate)
    return unique


def suggest_from_research(
    row: CustomerKeywordResearch | None, *, limit: int = DEFAULT_KEYWORD_COUNT
) -> list[MonitorKeyword]:
    """Het voorstel: de eerste `limit` zoekwoorden van `research_candidates`, met bron "research"."""
    return [MonitorKeyword(keyword=c.keyword, source="research") for c in research_candidates(row)[:limit]]


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def clean_keywords(
    keywords: Iterable[MonitorKeyword | dict[str, Any]], *, maximum: int | None = None
) -> list[MonitorKeyword]:
    """Witruimte samenvoegen, lege en te lange (> 200 tekens) zoekwoorden eruit, dubbelen eruit op
    `keyword_key` (de eerste telt). Meer dan `maximum` (standaard
    `COMPETITOR_MONITOR_MAX_KEYWORDS`) → `TooManyKeywordsError`."""
    limit = max_keywords() if maximum is None else maximum
    cleaned: list[MonitorKeyword] = []
    seen: set[str] = set()
    for raw in keywords:
        item = raw if isinstance(raw, MonitorKeyword) else MonitorKeyword.model_validate(raw)
        text = _text(item.keyword)
        if not text or len(text) > KEYWORD_MAX_CHARS:
            continue
        key = keyword_key(text)
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(MonitorKeyword(keyword=text, source=item.source))
    if len(cleaned) > limit:
        raise TooManyKeywordsError(len(cleaned), limit)
    return cleaned


def stored_keywords(value: Any) -> list[MonitorKeyword]:
    """De opgeslagen lijst (`competitor_monitor_settings.keywords`); onleesbare items vallen weg."""
    out: list[MonitorKeyword] = []
    for raw in value if isinstance(value, list) else []:
        try:
            item = raw if isinstance(raw, MonitorKeyword) else MonitorKeyword.model_validate(raw)
        except (ValueError, TypeError):
            continue
        if _text(item.keyword):
            out.append(MonitorKeyword(keyword=_text(item.keyword), source=item.source))
    return out


__all__ = [
    "ResearchCandidate",
    "TooManyKeywordsError",
    "clean_keywords",
    "has_research",
    "max_keywords",
    "research_candidates",
    "stored_keywords",
    "suggest_from_research",
]
