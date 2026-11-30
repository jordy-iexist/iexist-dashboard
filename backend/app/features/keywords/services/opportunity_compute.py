"""Rekenregels van Zoekwoorden › Zoekwoordkansen: indelen, afkappen en samenvoegen.

Puur: geen database, geen netwerk en geen instellingen. Werkt op de content gap
(`GapKeyword`), de rankende zoekwoorden uit Ahrefs en ProRankTracker (`RankedKeyword`) en de
cijfers uit `keywords_overview` (`OpportunityFacts`). De vormen staan in
`features/keywords/opportunity_schemas.py`; de score in `opportunity_score.py`.

Zoekwoorden worden altijd vergeleken via `rankings.keyword_key`.
"""
from __future__ import annotations

from app.features.customers.rankings import keyword_key
from app.features.keywords.gap_schemas import GapKeyword
from app.features.keywords.opportunity_schemas import (
    IMPROVE_MAX,
    IMPROVE_MIN,
    LOCAL_SERVICE,
    LOST_MIN_PLACES,
    LOST_WATCH_LIMIT,
    NOT_RANKED,
    QUICK_WIN_MAX,
    QUICK_WIN_MIN,
    TYPE_WEIGHTS,
    UNITS_PER_OPPORTUNITY_KEYWORD,
    Candidate,
    MergeMethod,
    OpportunityFacts,
    OpportunityItem,
    OpportunityType,
    RankedKeyword,
    Variant,
)
from app.features.keywords.schemas import UNITS_MIN_PER_REQUEST, TopicAssignment

SOURCE_ORDER = ("gap", "ahrefs", "prt")
TYPE_ORDER = ("lost", "quick_win", "improve", "new_page")


def _sources(values) -> list[str]:
    present = set(values)
    return [source for source in SOURCE_ORDER if source in present]


# --- indelen ----------------------------------------------------------------------------------


def classify(
    position: int | None, previous_position: int | None, url: str | None, *, in_gap: bool
) -> OpportunityType | None:
    """Het type van een kans; None = geen kans (bijv. positie 1–10 zonder verlies).

    Volgorde: verloren (vorige positie ≤ 20 en minstens `LOST_MIN_PLACES` gedaald; niet meer
    in de top 100 telt als 101) → snelle winst (11–20) → verbeteren (21–50 met een rankende
    pagina, of een gap-zoekwoord waarop de klant binnen de 50 rankt) → nieuwe pagina (een
    gap-zoekwoord zonder eigen positie binnen de 50).
    """
    now = position if position is not None else NOT_RANKED
    if previous_position is not None and previous_position <= LOST_WATCH_LIMIT \
            and now - previous_position >= LOST_MIN_PLACES:
        return "lost"
    if position is not None and QUICK_WIN_MIN <= position <= QUICK_WIN_MAX:
        return "quick_win"
    if position is not None and IMPROVE_MIN <= position <= IMPROVE_MAX and (url or in_gap):
        return "improve"
    if in_gap and (position is None or position > IMPROVE_MAX):
        return "new_page"
    return None


def candidates(
    gap: list[GapKeyword], ahrefs_rows: list[RankedKeyword], prt_rows: list[RankedKeyword]
) -> list[Candidate]:
    """Alle bronnen samengevoegd op `keyword_key` en ingedeeld; wat geen kans is valt af.

    PRT is leidend voor positie, vorige positie en URL (dagelijks gemeten, net als bij de quick
    wins), ook als PRT het zoekwoord buiten de top 100 meet. Het volume komt uit PRT als die er
    is, anders uit Ahrefs of de gap; de KD uit Ahrefs of de gap. De getoonde tekst is de eerste
    schrijfwijze (Ahrefs, dan PRT, dan de gap). Volgorde: die van binnenkomst.
    """
    merged: dict[str, dict] = {}

    for row in ahrefs_rows:
        if row.key and row.key not in merged:
            merged[row.key] = {**row.model_dump(), "sources": ["ahrefs"]}

    for row in prt_rows:
        if not row.key:
            continue
        current = merged.get(row.key)
        if current is None:
            merged[row.key] = {**row.model_dump(), "sources": ["prt"]}
            continue
        current.update(
            position=row.position,
            previous_position=row.previous_position,
            url=row.url,
            volume=row.volume if row.volume is not None else current["volume"],
        )
        current["sources"].append("prt")

    for item in gap:
        key = keyword_key(item.keyword)
        if not key:
            continue
        current = merged.get(key)
        if current is None:
            merged[key] = {
                "keyword": item.keyword.strip(), "key": key, "position": item.own_position,
                "previous_position": None, "url": None, "volume": item.volume, "kd": item.kd,
                "sources": ["gap"],
            }
            continue
        if current["volume"] is None:
            current["volume"] = item.volume
        if current["kd"] is None:
            current["kd"] = item.kd
        current["sources"].append("gap")

    out: list[Candidate] = []
    for entry in merged.values():
        kind = classify(entry["position"], entry["previous_position"], entry["url"],
                        in_gap="gap" in entry["sources"])
        if kind is None:
            continue
        out.append(Candidate(
            keyword=entry["keyword"], key=entry["key"], type=kind, position=entry["position"],
            previous_position=entry["previous_position"], url=entry["url"], volume=entry["volume"],
            kd=entry["kd"], sources=_sources(entry["sources"]),
        ))
    return out


# --- afkappen ---------------------------------------------------------------------------------


def preliminary_order(items: list[Candidate]) -> list[Candidate]:
    """Voorlopige volgorde vóór het afkappen: volume × typegewicht aflopend (zonder volume
    achteraan), daarna het type (verloren eerst) en de sleutel."""
    def sort_key(item: Candidate):
        weight = TYPE_WEIGHTS.get(item.type, 0.0)
        return (-(item.volume or 0) * weight, TYPE_ORDER.index(item.type), item.key)

    return sorted(items, key=sort_key)


def max_keywords(units: int) -> int:
    """Hoeveel kandidaten met `units` cijfers kunnen krijgen (elke aanvraag minstens 50 units)."""
    units = max(0, int(units or 0))
    count = units // UNITS_PER_OPPORTUNITY_KEYWORD
    while count > 0 and max(UNITS_MIN_PER_REQUEST, count * UNITS_PER_OPPORTUNITY_KEYWORD) > units:
        count -= 1
    return count


# --- cijfers ----------------------------------------------------------------------------------


def enrich(items: list[Candidate], facts: dict[str, OpportunityFacts]) -> list[OpportunityItem]:
    """Kandidaten + cijfers → kansen. Volume en KD uit Ahrefs keywords_overview als die er
    zijn, anders uit de bronnen; CPC, traffic potential en parent topic alleen uit de cijfers."""
    out: list[OpportunityItem] = []
    for item in items:
        fact = facts.get(item.key) or OpportunityFacts()
        parent = " ".join(str(fact.parent_topic or "").split()) or None
        out.append(OpportunityItem(
            key=item.key, keyword=item.keyword, type=item.type, position=item.position,
            previous_position=item.previous_position, url=item.url,
            volume=fact.volume if fact.volume is not None else item.volume,
            kd=fact.kd if fact.kd is not None else item.kd,
            cpc_eur=fact.cpc_eur, traffic_potential=fact.traffic_potential, parent_topic=parent,
            sources=list(item.sources),
        ))
    return out


# --- samenvoegen ------------------------------------------------------------------------------


def _main_order(item: OpportunityItem):
    """Hoofdkans: een bestaande pagina eerst, daarna de hoogste traffic potential (anders volume)."""
    return (item.url is None, -(item.traffic_potential or 0), -(item.volume or 0), item.key)


def _combine(group: list[OpportunityItem], method: MergeMethod) -> OpportunityItem:
    main, *rest = sorted(group, key=_main_order)
    variants = list(main.variants)
    seen = {main.key, *(keyword_key(v.keyword) for v in variants)}
    for other in rest:
        for variant in [Variant(keyword=other.keyword, volume=other.volume), *other.variants]:
            key = keyword_key(variant.keyword)
            if key and key not in seen:
                seen.add(key)
                variants.append(variant)
    sources = _sources(source for item in group for source in item.sources)
    return main.model_copy(update={"variants": variants, "merged_by": method, "sources": sources})


def _merge(items: list[OpportunityItem], group_of: dict[str, str], method: MergeMethod) -> list[OpportunityItem]:
    """Kansen met dezelfde groep (via `group_of[key]`) worden één kans op de plek van de eerste."""
    groups: dict[str, list[OpportunityItem]] = {}
    for item in items:
        group = group_of.get(item.key)
        if group:
            groups.setdefault(group, []).append(item)
    out: list[OpportunityItem] = []
    done: set[str] = set()
    for item in items:
        group = group_of.get(item.key)
        members = groups.get(group) if group else None
        if not members or len(members) < 2:
            out.append(item)
            continue
        if group in done:
            continue
        done.add(group)
        out.append(_combine(members, method))
    return out


def merge_parent_topics(items: list[OpportunityItem]) -> list[OpportunityItem]:
    """Kansen met hetzelfde Ahrefs parent topic worden één kans (`merged_by="parent_topic"`)."""
    group_of = {item.key: keyword_key(item.parent_topic) for item in items if item.parent_topic}
    return _merge(items, group_of, "parent_topic")


def singles(items: list[OpportunityItem]) -> list[OpportunityItem]:
    """De losse kansen (nog niet samengevoegd): de invoer voor Claude."""
    return [item for item in items if item.merged_by is None and not item.variants]


def merge_groups(items: list[OpportunityItem], groups: dict[str, int]) -> list[OpportunityItem]:
    """Groepnummers van Claude (`key` → nummer, 0 = alleen) toepassen (`merged_by="ai"`).
    Kansen die niet in `groups` staan blijven ongemoeid."""
    group_of = {key: f"ai-{number}" for key, number in groups.items() if number and number > 0}
    return _merge(items, group_of, "ai")


def apply_services(items: list[OpportunityItem], assignment: TopicAssignment | None) -> list[OpportunityItem]:
    """De dienst per kans: de eerste dienst waar Claude het hoofdzoekwoord indeelde, anders
    `LOCAL_SERVICE` als het lokaal is, anders None."""
    if assignment is None:
        return list(items)
    service_of: dict[str, str] = {}
    for service, keywords in assignment.services.items():
        for keyword in keywords:
            service_of.setdefault(keyword_key(keyword), service)
    local = {keyword_key(keyword) for keyword in assignment.local}
    out: list[OpportunityItem] = []
    for item in items:
        service = service_of.get(item.key) or (LOCAL_SERVICE if item.key in local else None)
        out.append(item.model_copy(update={"service": service}))
    return out
