"""Ophalen voor Zoekwoorden › Zoekwoordkansen: rankende zoekwoorden, DR en cijfers.

Vier functies, in de volgorde van de worker:
- `collect_ranked`: Ahrefs organic-keywords op positie 6–50 met het verschil over 30 dagen
  (positie, vorige positie, URL, volume, KD);
- `collect_prt`: de gevolgde zoekwoorden uit ProRankTracker (gratis, live);
- `collect_domain_rating`: de DR van de klant als de concurrentenscan die niet heeft;
- `collect_facts`: volume, KD, CPC, traffic potential en parent topic via `keywords_overview`.

Elke Ahrefs-aanroep loopt via `collect.UnitBudget`: vooraf een schatting, achteraf de
werkelijke kosten uit de responseheader. Past een stap niet meer, dan wordt die overgeslagen en
komt een korte omschrijving in `budget.skipped`; bij een Ahrefs-fout staat de fout tussen
haakjes erachter (zie `worker/refresh.skipped_warning`). Een fout met een code uit
`FATAL_CODES` wordt doorgegooid. Geen databasecode.
"""
from __future__ import annotations

from typing import Any

from app.core.config import settings
from app.features.customers import rankings
from app.features.customers.quick_wins import best_prt, convert_prt
from app.features.keywords.opportunity_schemas import (
    COMPARE_DAYS,
    IMPROVE_MAX,
    LOST_MIN_PLACES,
    UNITS_PER_OPPORTUNITY_KEYWORD,
    UNITS_PER_RANKED_ROW,
    OpportunityFacts,
    RankedKeyword,
)
from app.features.keywords.services.collect import CHECK_CHUNK, UnitBudget, _estimate
from app.features.keywords.services.gap_collect import FATAL_CODES, _chunks, _unique
from app.services.ahrefs import client as ahrefs
from app.services.ahrefs.client import OPPORTUNITY_OVERVIEW_FIELDS, AhrefsServiceError

# Positie 1–5 kan geen kans zijn: geen snelle winst of verbeteren, en "verloren" vraagt een
# daling van minstens LOST_MIN_PLACES vanaf positie ≥ 1. Die rijen (24 units per stuk) laten
# we dus weg.
RANKED_POSITION_MIN = 1 + LOST_MIN_PLACES
RANKED_POSITION_MAX = IMPROVE_MAX
# DR via batch-analysis: één doel, minimaal 50 units per aanvraag.
DOMAIN_RATING_ESTIMATE = 50


def as_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError, OverflowError):
        return None


def _text(value: Any) -> str | None:
    text = " ".join(str(value).split()) if value is not None else ""
    return text or None


def _url(value: Any) -> str | None:
    text = _text(value)
    return None if text is None or text.lower() in ("none", "null") else text


def _position(value: Any) -> int | None:
    number = as_int(value)
    return number if number is not None and number > 0 else None


# --- Ahrefs: rankende zoekwoorden -------------------------------------------------------------


def ranked_rows(rows: list[dict[str, Any]]) -> list[RankedKeyword]:
    """organic-keywords → `RankedKeyword`, één per sleutel (beste positie wint).

    `best_position_diff` is huidige min vorige positie; de vorige positie is dus positie min
    verschil (None als het zoekwoord toen niet rankte).
    """
    best: dict[str, RankedKeyword] = {}
    for row in rows:
        keyword = _text(row.get("keyword"))
        key = rankings.keyword_key(keyword)
        position = _position(row.get("best_position"))
        if not keyword or not key or position is None:
            continue
        diff = as_int(row.get("best_position_diff"))
        previous = position - diff if diff is not None else None
        volume = as_int(row.get("volume"))
        item = RankedKeyword(
            keyword=keyword, key=key, position=position,
            previous_position=previous if previous is not None and previous > 0 else None,
            url=_url(row.get("best_position_url")),
            volume=volume if volume is not None and volume >= 0 else None,
            kd=as_int(row.get("keyword_difficulty")),
        )
        current = best.get(key)
        if current is None or position < (current.position or 999):
            best[key] = item
    return list(best.values())


def collect_ranked(target: str, *, country: str, limit: int, budget: UnitBudget) -> list[RankedKeyword]:
    """Zoekwoorden van de klant op positie 6–50 (hoogste volume eerst, `limit` rijen)."""
    if not budget.allows(_estimate(limit, UNITS_PER_RANKED_ROW)):
        budget.skipped.append("posities van de klant uit Ahrefs")
        return []
    try:
        result = ahrefs.organic_keywords(
            target, country=country, position_min=RANKED_POSITION_MIN, position_max=RANKED_POSITION_MAX,
            limit=limit, compare_days=COMPARE_DAYS,
        )
    except AhrefsServiceError as exc:
        if exc.code in FATAL_CODES:
            raise
        budget.skipped.append(f"posities van de klant uit Ahrefs ({exc})")
        return []
    budget.add(result.units)
    return ranked_rows(result.rows)


# --- ProRankTracker ---------------------------------------------------------------------------


def prt_rows(rows: list[dict[str, Any]]) -> list[RankedKeyword]:
    """PRT-rijen → `RankedKeyword`, één per zoekwoord (beste positie wint); vorige positie is
    `monthagorank`."""
    out: list[RankedKeyword] = []
    for raw in best_prt(rows).values():
        row = convert_prt(raw)
        keyword = _text(row["keyword"])
        key = rankings.keyword_key(keyword)
        if not keyword or not key:
            continue
        out.append(RankedKeyword(
            keyword=keyword, key=key, position=row["position"],
            previous_position=rankings.position(raw.get("monthagorank")),
            url=row["url"], volume=row["volume"],
        ))
    return out


def collect_prt(base_url: str) -> tuple[str, list[RankedKeyword], str | None]:
    """`(state, rijen, melding)` zoals `rankings.organic_rows`; gooit nooit."""
    state, rows, message = rankings.organic_rows(base_url)
    if state != "ok":
        return state, [], message
    try:
        return "ok", prt_rows(rows), None
    except (AttributeError, KeyError, TypeError, ValueError):
        return "error", [], rankings.UNEXPECTED_MESSAGE


# --- Ahrefs: DR -------------------------------------------------------------------------------


def collect_domain_rating(target: str, *, country: str, budget: UnitBudget) -> int | None:
    """DR van de klant via batch-analysis; None als het niet past of mislukt."""
    if not budget.allows(DOMAIN_RATING_ESTIMATE):
        budget.skipped.append("Domain Rating van de klant")
        return None
    try:
        result = ahrefs.domain_overview(target, country=country)
    except AhrefsServiceError as exc:
        if exc.code in FATAL_CODES:
            raise
        budget.skipped.append(f"Domain Rating van de klant ({exc})")
        return None
    budget.add(result.units)
    value = result.data.get("domain_rating")
    try:
        return int(round(float(value))) if value is not None and not isinstance(value, bool) else None
    except (TypeError, ValueError, OverflowError):
        return None


# --- Ahrefs: cijfers per zoekwoord ------------------------------------------------------------


def overview_facts(rows: list[dict[str, Any]], *, usd_eur_rate: float) -> dict[str, OpportunityFacts]:
    """keywords_overview → per `keyword_key` de cijfers; CPC van dollarcent naar euro."""
    facts: dict[str, OpportunityFacts] = {}
    for row in rows:
        key = rankings.keyword_key(row.get("keyword"))
        if not key or key in facts:
            continue
        cents = as_int(row.get("cpc"))
        facts[key] = OpportunityFacts(
            volume=as_int(row.get("volume")),
            kd=as_int(row.get("difficulty")),
            cpc_eur=round(cents / 100 * usd_eur_rate, 2) if cents is not None and cents >= 0 else None,
            traffic_potential=as_int(row.get("traffic_potential")),
            parent_topic=_text(row.get("parent_topic")),
        )
    return facts


def collect_facts(keywords: list[str], *, country: str, budget: UnitBudget) -> dict[str, OpportunityFacts]:
    """Cijfers per `keyword_key`, in delen van `CHECK_CHUNK`.

    De aanroeper kapt de lijst vooraf af op wat het budget toelaat; een deel dat toch niet past
    of mislukt wordt overgeslagen (en komt in `budget.skipped`), de rest niet.
    """
    facts: dict[str, OpportunityFacts] = {}
    for chunk in _chunks(_unique(keywords), CHECK_CHUNK):
        if not budget.allows(_estimate(len(chunk), UNITS_PER_OPPORTUNITY_KEYWORD)):
            budget.skipped.append(f"cijfers (CPC, traffic potential) van {len(chunk)} zoekwoorden")
            continue
        try:
            result = ahrefs.keywords_overview(chunk, country=country, fields=OPPORTUNITY_OVERVIEW_FIELDS)
        except AhrefsServiceError as exc:
            if exc.code in FATAL_CODES:
                raise
            budget.skipped.append(f"cijfers (CPC, traffic potential) van {len(chunk)} zoekwoorden ({exc})")
            continue
        budget.add(result.units)
        facts.update(overview_facts(result.rows, usd_eur_rate=settings.ahrefs_usd_eur_rate))
    return facts
