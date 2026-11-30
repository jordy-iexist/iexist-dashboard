"""Ophalen voor Zoekwoorden › Themakaart: per domein de zoekwoorden met het meeste verkeer.

Per domein (klant + de vijf uit de concurrentenscan) één aanroep van organic-keywords via
`top10_keywords` met `THEME_KEYWORD_FIELDS`, zonder positiegrens en zonder order_by (de
standaardvolgorde is verkeer aflopend), `KEYWORDS_PER_DOMAIN` rijen.

Elke aanroep loopt via `collect.UnitBudget`: vooraf een schatting, achteraf de werkelijke kosten
uit de responseheader. Past een domein niet meer of geeft Ahrefs een fout, dan geeft
`collect_domain` None en komt een korte omschrijving in `budget.skipped`; een fout met een code
uit `FATAL_CODES` wordt doorgegooid. Geen databasecode.
"""
from __future__ import annotations

from typing import Any

from app.features.customers import rankings
from app.features.keywords.services.collect import UnitBudget, _estimate
from app.features.keywords.services.gap_collect import FATAL_CODES
from app.features.keywords.services.opportunity_collect import _position, _text, _url, as_int
from app.features.keywords.theme_schemas import KEYWORDS_PER_DOMAIN, UNITS_PER_THEME_ROW, ThemeKeyword
from app.services.ahrefs import client as ahrefs
from app.services.ahrefs.client import THEME_KEYWORD_FIELDS, AhrefsServiceError


def domain_estimate() -> int:
    """Geschatte units voor één domein (minimaal `UNITS_MIN_PER_REQUEST`)."""
    return _estimate(KEYWORDS_PER_DOMAIN, UNITS_PER_THEME_ROW)


def _branded(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes")
    return value is True or (isinstance(value, (int, float)) and value == 1)


def keyword_rows(rows: list[dict[str, Any]]) -> list[ThemeKeyword]:
    """organic-keywords → `ThemeKeyword`, één per sleutel (beste positie wint, hoogste verkeer
    blijft), in de volgorde van Ahrefs. Rijen zonder zoekwoord vallen af."""
    out: dict[str, ThemeKeyword] = {}
    for row in rows:
        keyword = _text(row.get("keyword"))
        key = rankings.keyword_key(keyword)
        if not keyword or not key:
            continue
        traffic = as_int(row.get("sum_traffic"))
        item = ThemeKeyword(
            keyword=keyword, key=key, position=_position(row.get("best_position")),
            url=_url(row.get("best_position_url")),
            traffic=traffic if traffic is not None and traffic > 0 else 0,
            branded=_branded(row.get("is_branded")),
        )
        current = out.get(key)
        if current is None:
            out[key] = item
            continue
        better = item.position is not None and (current.position is None or item.position < current.position)
        winner = item if better else current
        out[key] = winner.model_copy(update={"traffic": max(item.traffic, current.traffic),
                                             "branded": item.branded or current.branded})
    return list(out.values())


def collect_domain(domain: str, *, country: str, budget: UnitBudget) -> list[ThemeKeyword] | None:
    """De zoekwoorden met het meeste verkeer van één domein; None als het niet past of mislukt
    (een lege lijst = Ahrefs kent geen verkeer voor dit domein)."""
    if not budget.allows(domain_estimate()):
        budget.skipped.append(f"zoekwoorden van {domain}")
        return None
    try:
        result = ahrefs.top10_keywords(domain, country=country, limit=KEYWORDS_PER_DOMAIN, max_position=None,
                                       fields=THEME_KEYWORD_FIELDS)
    except AhrefsServiceError as exc:
        if exc.code in FATAL_CODES:
            raise
        budget.skipped.append(f"zoekwoorden van {domain} ({exc})")
        return None
    budget.add(result.units)
    return keyword_rows(result.rows)
