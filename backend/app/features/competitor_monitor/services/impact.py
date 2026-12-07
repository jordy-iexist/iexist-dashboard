"""Impact van een wijziging (pure functie, regel uit het plan).

"Boven de klant": de pagina staat voor een zoekwoord hoger dan de klant, of de klant staat
buiten de top 10 (dan telt elke pagina in de top 10 als boven de klant).

- hoog: de pagina staat in de top 3, of staat boven de klant met een tekstwijziging van
  minstens 25%, of is een nieuwe concurrent in de top 5;
- middel: overige wijzigingen op pagina's die boven de klant staan, en title-wijzigingen in de
  top 10;
- laag: de rest.
"""
from __future__ import annotations

from collections.abc import Iterable

from app.features.competitor_monitor.schemas import ChangeKeyword

TOP3 = 3
TOP5 = 5
BIG_CHANGE_PCT = 25.0
IMPACT_RANK = {"hoog": 0, "middel": 1, "laag": 2}


def is_above_customer(keyword: ChangeKeyword) -> bool:
    return keyword.customer_position is None or keyword.position < keyword.customer_position


def impact_of(kind: str, keywords: Iterable[ChangeKeyword], *, change_pct: float | None = None) -> str:
    rows = list(keywords)
    if not rows:
        return "laag"
    best = min(row.position for row in rows)
    above = any(is_above_customer(row) for row in rows)
    if best <= TOP3:
        return "hoog"
    if kind == "content" and above and (change_pct or 0) >= BIG_CHANGE_PCT:
        return "hoog"
    if kind == "new_competitor" and best <= TOP5:
        return "hoog"
    if above or kind == "title_meta":
        return "middel"
    return "laag"


__all__ = ["BIG_CHANGE_PCT", "IMPACT_RANK", "impact_of", "is_above_customer"]
