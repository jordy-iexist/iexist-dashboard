"""Rekenregels van Zoekwoorden › Content gap: kandidaten, relevante volgorde, afkappen en de
eindlijst.

Puur: geen database, geen netwerk en geen instellingen. Werkt op de top 10-lijsten per domein
(stap 1 in `gap_collect.py`), de nagevraagde posities (`PositionCheck`) en de cijfers uit
`keywords_overview` (`KeywordFacts`). De vormen staan in `features/keywords/gap_schemas.py`.

Zoekwoorden worden altijd vergeleken via `rankings.keyword_key`.
"""
from __future__ import annotations

from app.features.competitor_analysis.services.pipeline import KeywordFacts
from app.features.customers.rankings import host_of, keyword_key
from app.features.keywords.gap_schemas import (
    MIN_COMPETITORS,
    TOP10,
    UNITS_PER_GAP_KEYWORD,
    GapCandidate,
    GapGrouping,
    GapKeyword,
    GapRest,
    GapSnapshot,
    PositionCheck,
)


def max_keywords(units: int) -> int:
    """Hoeveel kandidaten met `units` uitgewerkt kunnen worden (posities + cijfers)."""
    return max(0, int(units or 0)) // UNITS_PER_GAP_KEYWORD


def candidates(
    lists: dict[str, list[str]], *, customer_domain: str, competitors: list[str]
) -> list[GapCandidate]:
    """Stap 2: zoekwoorden in minstens `MIN_COMPETITORS` lijsten van de concurrenten en niet
    in de lijst van de klant.

    Volgorde: meeste concurrenten eerst, daarna de vroegste plek in de lijsten (die staan op
    verkeer aflopend), daarna de sleutel. De getoonde tekst is de eerste schrijfwijze, in de
    volgorde van `competitors`.
    """
    customer = host_of(customer_domain)
    own = {keyword_key(k) for k in lists.get(customer, [])}
    found: dict[str, GapCandidate] = {}
    for domain in competitors:
        for index, keyword in enumerate(lists.get(domain, [])):
            key = keyword_key(keyword)
            if not key or key in own:
                continue
            item = found.get(key)
            if item is None:
                found[key] = GapCandidate(keyword=keyword.strip(), key=key, domains=[domain], first_index=index)
                continue
            if domain not in item.domains:
                item.domains.append(domain)
            item.first_index = min(item.first_index, index)
    out = [item for item in found.values() if len(item.domains) >= MIN_COMPETITORS]
    out.sort(key=lambda i: (-len(i.domains), i.first_index, i.key))
    return out


def relevant_order(
    items: list[GapCandidate], judged: dict[str, bool] | None, overrides: set[str]
) -> list[GapCandidate]:
    """De kandidaten die uitgewerkt mogen worden, in de volgorde waarin het budget ze krijgt.

    `judged`: keyword_key → relevant volgens Claude, voor de beoordeelde kandidaten; None =
    geen AI-filter (alles relevant, volgorde ongewijzigd). Eerst de relevante beoordeelde en de
    teruggezette (`overrides`, tellen altijd als relevant), in de oorspronkelijke volgorde; dan
    de niet-beoordeelde. Uitgesloten kandidaten vallen weg.
    """
    if judged is None:
        return list(items)
    first = [i for i in items if i.key in overrides or judged.get(i.key) is True]
    rest = [i for i in items if i.key not in overrides and i.key not in judged]
    return first + rest


def _in_top10(item: GapCandidate, domain: str, check: PositionCheck | None) -> bool:
    """Is nagevraagd: de navraag beslist. Anders: staat het in de lijst van het domein?"""
    if check is not None and item.key in check.checked:
        position = check.positions.get(item.key)
        return position is not None and position <= TOP10
    return domain in item.domains


def _sort_key(pair: tuple[int, GapKeyword]):
    index, keyword = pair
    return (keyword.volume is None, -(keyword.volume or 0), -keyword.competitors_count, index)


def build_snapshot(
    items: list[GapCandidate],
    *,
    limit: int,
    customer_domain: str,
    competitors: list[str],
    checks: dict[str, PositionCheck],
    facts: dict[str, KeywordFacts],
    warnings: list[str],
    relevant: list[GapCandidate] | None = None,
    grouping: GapGrouping | None = None,
) -> GapSnapshot:
    """Stap 3 tot en met de eindlijst.

    `items`: alle kandidaten; `relevant`: wat uitgewerkt mag worden, in volgorde
    (`relevant_order`; None = `items`). De eerste `limit` daarvan worden uitgewerkt. Een
    uitgewerkt zoekwoord vervalt als de klant volgens de navraag toch in de top 10 staat, of als
    na de navraag minder dan `MIN_COMPETITORS` concurrenten overblijven; zulke zoekwoorden tellen
    niet mee in `found` en staan ook niet in `others`. Een positie die niet is nagevraagd
    (overgeslagen stap) is None.

    Met `grouping` (het AI-filter): onderwerp per zoekwoord, `others` (relevant maar niet
    uitgewerkt zonder reden, uitgesloten met reden) en de "Let op". Zonder `grouping` staan de
    niet-uitgewerkte kandidaten zonder reden in `others` en is `ai_applied` False.
    """
    relevant = items if relevant is None else relevant
    assignment = grouping.assignment if grouping is not None else {}
    exclusions = grouping.exclusions if grouping is not None else {}
    topic_ids = {topic.id for topic in grouping.topics} if grouping is not None else set()
    customer = host_of(customer_domain)
    own_check = checks.get(customer)
    rows: list[GapKeyword] = []
    worked: set[str] = set()
    gone: set[str] = set()
    for item in relevant[:max(0, limit)]:
        worked.add(item.key)
        own = own_check.positions.get(item.key) if own_check is not None else None
        if own is not None and own <= TOP10:
            gone.add(item.key)
            continue
        count = sum(1 for domain in competitors if _in_top10(item, domain, checks.get(domain)))
        if count < MIN_COMPETITORS:
            gone.add(item.key)
            continue
        positions: dict[str, int | None] = {}
        for domain in competitors:
            check = checks.get(domain)
            position = check.positions.get(item.key) if check is not None else None
            positions[domain] = position if position is not None and position <= TOP10 else None
        fact = facts.get(item.key)
        topic = assignment.get(item.key)
        rows.append(GapKeyword(
            keyword=item.keyword,
            key=item.key,
            topic_id=topic if topic in topic_ids else None,
            volume=fact.volume if fact is not None else None,
            kd=fact.kd if fact is not None else None,
            intents=list(fact.intents) if fact is not None else [],
            competitors_count=count,
            positions=positions,
            own_position=own,
        ))
    others: list[GapRest] = []
    for item in items:
        reason = exclusions.get(item.key)
        if item.key in gone or (item.key in worked and reason is None):
            continue
        topic = assignment.get(item.key)
        others.append(GapRest(keyword=item.keyword, key=item.key, competitors_count=len(item.domains),
                              topic_id=topic if topic in topic_ids and reason is None else None, reason=reason))
    return GapSnapshot(
        customer_domain=customer,
        competitors=list(competitors),
        found=max(0, len(items) - len(gone)),
        keywords=sort_keywords(rows),
        warnings=list(warnings),
        ai_applied=grouping is not None,
        topics=list(grouping.topics) if grouping is not None else [],
        others=others,
        note=grouping.note if grouping is not None else None,
    )


def sort_keywords(rows: list) -> list:
    """Volume aflopend (onbekend achteraan), dan meeste concurrenten, dan de huidige volgorde."""
    return [keyword for _, keyword in sorted(enumerate(rows), key=_sort_key)]
