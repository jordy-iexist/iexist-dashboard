"""Ophalen en samenvoegen voor Zoekwoorden › Zoekwoordonderzoek.

In de volgorde van de worker:
- `collect_gsc`: zoektermen met pagina uit Search Console (laatste 28 dagen, positie ≤ 30,
  de 100 met de meeste vertoningen; merkzoektermen apart via `brand_matcher`). Gooit nooit:
  staat de klant niet in Search Console, dan een toestand met melding.
- `collect_seeds`: zoekwoordideeën per dienst uit het klantprofiel via Ahrefs matching-terms
  (hoogstens 15 per dienst, bij een lokale klant ook 5 met de plaats erbij), samen hoogstens
  `cap` units.
- `merge`: de vier bronnen samengevoegd op `keyword_key` (content gap, Zoekwoordkansen met
  varianten, Search Console, diensten-ideeën).
- `collect_customer_positions`: posities van de klant (≤ 50) mét de rankende pagina bij Ahrefs,
  voor zoekwoorden waarvan de positie nog niet bekend is; de concurrenten gaan via
  `gap_collect.collect_positions` (top 10).
- `facts_todo` / `apply_facts`: welke zoekwoorden volume, KD en intentie missen (eerst de
  meeste vertoningen); ophalen gaat via `gap_collect.collect_facts`.
- `finalize`: de eindvorm per zoekwoord (positie Ahrefs → Kansen/PRT → Search Console, beste
  concurrent, bronnen) met de groep erbij.

Elke Ahrefs-aanroep loopt via `collect.UnitBudget`: vooraf een schatting, achteraf de
werkelijke kosten uit de responseheader. Past een stap niet meer, dan wordt die overgeslagen en
komt een korte omschrijving in `budget.skipped`; bij een Ahrefs-fout staat de fout tussen
haakjes erachter (zie `worker/refresh.skipped_warning`). Een fout met een code uit
`FATAL_CODES` wordt doorgegooid. Geen databasecode.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.features.customers import rankings
from app.features.customers.search_console_insights import STATE_MESSAGES as GSC_STATE_MESSAGES
from app.features.customers.search_console_insights import brand_matcher
from app.features.keywords.gap_schemas import GapSnapshot, PositionCheck
from app.features.keywords.opportunity_schemas import OpportunitySnapshot
from app.features.keywords.research_schemas import (
    GSC_BRAND_LIMIT,
    GSC_DAYS,
    GSC_LIMIT,
    GSC_MAX_POSITION,
    GSC_MAX_ROWS,
    MAX_POSITION,
    SEED_LIMIT,
    SEED_LOCAL_LIMIT,
    SOURCE_ORDER,
    TOP10,
    UNITS_PER_MATCHING_TERM_ROW,
    BestCompetitor,
    CollectedKeyword,
    ResearchKeyword,
)
from app.features.keywords.services.collect import UnitBudget, _estimate
from app.features.keywords.services.gap_collect import FATAL_CODES, _chunks, _unique
from app.features.keywords.services.opportunity_collect import as_int
from app.features.launch_checklist.services.gsc_enrich import periods, resolve_property
from app.services.ahrefs import client as ahrefs
from app.services.ahrefs.client import TOP10_KEYWORD_URL_FIELDS, AhrefsServiceError
from app.services.search_console import client as gsc
from app.services.search_console import sites as gsc_sites
from app.services.search_console.client import SearchConsoleServiceError

# organic-keywords met keyword, best_position en best_position_url zonder order_by: ±3 units
# per teruggegeven rij (zie TOP10_KEYWORD_URL_FIELDS in de Ahrefs-client).
UNITS_PER_CUSTOMER_ROW = 3

GSC_ERROR_MESSAGE = "Search Console gaf een fout ({detail}); de zoektermen uit Search Console ontbreken."


def _text(value: Any) -> str | None:
    text = " ".join(str(value).split()) if value is not None else ""
    return text or None


def _url(value: Any) -> str | None:
    text = _text(value)
    return None if text is None or text.lower() in ("none", "null") else text


def _position(value: Any) -> int | None:
    number = as_int(value)
    return number if number is not None and number > 0 else None


def _intents(raw: Any) -> list[str]:
    if isinstance(raw, dict):
        return [str(name) for name, on in raw.items() if on is True]
    if isinstance(raw, list):
        return [str(name) for name in raw if isinstance(name, str) and name]
    return []


# --- Search Console ---------------------------------------------------------------------------


@dataclass
class GscQuery:
    keyword: str
    key: str
    impressions: int
    position: float
    url: str | None
    brand: bool = False


@dataclass
class GscCollect:
    """`state`: ok | not_configured | no_property | error. `message` voor de waarschuwing."""

    state: str
    message: str | None = None
    queries: list[GscQuery] = field(default_factory=list)
    site_url: str | None = None

    @property
    def available(self) -> bool:
        """De klant staat in Search Console (ook als het ophalen deze keer mislukte)."""
        return self.state in ("ok", "error")


def gsc_queries(rows: list[dict[str, Any]], *, name: Any, domain: Any) -> list[GscQuery]:
    """query+page-rijen → één zoekterm per `keyword_key`.

    Per zoekterm: de vertoningen opgeteld, de positie gewogen op vertoningen en de pagina met
    de meeste vertoningen. Daarna alleen positie ≤ 30; merkzoektermen (via `brand_matcher`
    over de zoektermen) apart. De 100 gewone zoektermen en de 20 merkzoektermen met de
    meeste vertoningen.
    """
    grouped: dict[str, dict[str, Any]] = {}
    for row in rows:
        keys = row.get("keys") or []
        keyword = _text(keys[0]) if keys else None
        key = rankings.keyword_key(keyword)
        if not keyword or not key:
            continue
        impressions = float(row.get("impressions") or 0)
        position = float(row.get("position") or 0)
        page = _url(keys[1]) if len(keys) > 1 else None
        entry = grouped.setdefault(key, {"keyword": keyword, "impressions": 0.0, "weighted": 0.0,
                                         "best": None, "page": None, "page_impressions": -1.0})
        entry["impressions"] += impressions
        entry["weighted"] += position * impressions
        if position > 0 and (entry["best"] is None or position < entry["best"]):
            entry["best"] = position
        if page and impressions > entry["page_impressions"]:
            entry["page"], entry["page_impressions"] = page, impressions
    query_rows = [{"keys": [e["keyword"]], "impressions": e["impressions"]} for e in grouped.values()]
    is_brand, _strict = brand_matcher(name, domain, query_rows)

    plain: list[GscQuery] = []
    brand: list[GscQuery] = []
    for key, entry in grouped.items():
        total = entry["impressions"]
        position = entry["weighted"] / total if total > 0 else entry["best"]
        if position is None or position <= 0 or position > GSC_MAX_POSITION:
            continue
        query = GscQuery(keyword=entry["keyword"], key=key, impressions=int(round(total)),
                         position=round(position, 1), url=entry["page"])
        if is_brand(entry["keyword"]):
            query.brand = True
            brand.append(query)
        else:
            plain.append(query)
    order = lambda q: (-q.impressions, q.position, q.key)  # noqa: E731
    return sorted(plain, key=order)[:GSC_LIMIT] + sorted(brand, key=order)[:GSC_BRAND_LIMIT]


def collect_gsc(
    *, name: Any, domain: str, base_url: str, gsc_property: str | None, today: date | None = None
) -> GscCollect:
    """Zoektermen van de laatste 28 dagen; gooit nooit (zie `GscCollect.state`)."""
    if not gsc.is_configured():
        return GscCollect("not_configured", GSC_STATE_MESSAGES["not_configured"])
    manual = (gsc_property or "").strip()
    site_url = manual or None
    if not site_url:
        try:
            sites = gsc_sites.cached_sites()
        except SearchConsoleServiceError as exc:
            return GscCollect("error", GSC_ERROR_MESSAGE.format(detail=exc))
        site_url, _source = resolve_property(None, base_url, sites)
        if not site_url:
            return GscCollect("no_property", GSC_STATE_MESSAGES["no_property"])
    start, end = periods(today, GSC_DAYS)["current"]
    try:
        rows, _truncated = gsc.search_analytics_all(site_url, start, end, dimensions=("query", "page"),
                                                    page_size=GSC_MAX_ROWS, max_rows=GSC_MAX_ROWS)
    except SearchConsoleServiceError as exc:
        if exc.code in ("forbidden", "not_found"):
            return GscCollect("no_property", GSC_STATE_MESSAGES["no_property"], site_url=site_url)
        return GscCollect("error", GSC_ERROR_MESSAGE.format(detail=exc), site_url=site_url)
    return GscCollect("ok", None, gsc_queries(rows, name=name, domain=domain), site_url=site_url)


# --- diensten: zoekwoordideeën uit matching-terms --------------------------------------------

_NATIONAL = ("nederland", "landelijk", "heel ", "belgië", "belgie", "benelux", "europa", "internationaal",
             "wereldwijd", "online")
_SEPARATORS = re.compile(r"[,;/()+&|]|\s+(?:en|of|tot|t/m)\s+", re.IGNORECASE)
_FILLER = re.compile(r"\b(?:regio|provincie|gemeente|omgeving|rondom|rond|in|de|het|straal|km|e\.o\.?)(?=\s|$)|\d+",
                     re.IGNORECASE)


def local_place(service_area: str) -> str | None:
    """De (eerste) plaats uit het werkgebied, of None als de klant landelijk of onbekend is.

    "Utrecht en omgeving" → "Utrecht", "Regio Amersfoort" → "Amersfoort", "30 km rond Zeist" →
    "Zeist", "Heel Nederland" → None.
    """
    text = " ".join(str(service_area or "").split())
    if not text or any(word in f"{text.casefold()} " for word in _NATIONAL):
        return None
    for part in _SEPARATORS.split(text):
        place = " ".join(_FILLER.sub(" ", part or "").split()).strip(" .-")
        if 2 <= len(place) <= 40 and any(ch.isalpha() for ch in place):
            return place
    return None


def seed_terms(services: list[str], service_area: str) -> list[tuple[str, str, int]]:
    """(dienst, zoekterm, limiet) per aanvraag: elke dienst, en bij een lokale klant ook de
    dienst met de plaats erbij (niet als de dienstnaam de plaats al bevat)."""
    place = local_place(service_area)
    terms: list[tuple[str, str, int]] = []
    for name in dict.fromkeys(s.strip() for s in services if s and s.strip()):
        terms.append((name, name, SEED_LIMIT))
        if place and place.casefold() not in name.casefold():
            terms.append((name, f"{name} {place}", SEED_LOCAL_LIMIT))
    return terms


@dataclass
class SeedTerm:
    keyword: str
    key: str
    volume: int | None = None
    kd: int | None = None
    intents: list[str] = field(default_factory=list)
    parent_topic: str | None = None


def term_rows(rows: list[dict[str, Any]]) -> list[SeedTerm]:
    """matching-terms → `SeedTerm`, één per sleutel (eerste wint)."""
    out: dict[str, SeedTerm] = {}
    for row in rows:
        keyword = _text(row.get("keyword"))
        key = rankings.keyword_key(keyword)
        if not keyword or not key or key in out:
            continue
        volume = as_int(row.get("volume"))
        out[key] = SeedTerm(keyword=keyword, key=key, volume=volume if volume is not None and volume >= 0 else None,
                            kd=as_int(row.get("difficulty")), intents=_intents(row.get("intents")),
                            parent_topic=_text(row.get("parent_topic")))
    return list(out.values())


def collect_seeds(
    services: list[str], *, service_area: str, country: str, budget: UnitBudget, cap: int
) -> list[SeedTerm]:
    """Ideeën per dienst, samen hoogstens `cap` units (en binnen het budget).

    Past een aanvraag niet meer, dan stoppen we en komen de overige diensten in
    `budget.skipped`. Een mislukte aanvraag slaat alleen die dienst over.
    """
    terms = seed_terms(services, service_area)
    found: list[SeedTerm] = []
    spent = 0
    for index, (name, term, limit) in enumerate(terms):
        estimate = _estimate(limit, UNITS_PER_MATCHING_TERM_ROW)
        if spent + estimate > cap or not budget.allows(estimate):
            left = len({n for n, _, _ in terms[index:]})
            budget.skipped.append(f"zoekwoordideeën voor {left} van {len(set(n for n, _, _ in terms))} diensten")
            break
        try:
            result = ahrefs.matching_terms([term], country=country, limit=limit)
        except AhrefsServiceError as exc:
            if exc.code in FATAL_CODES:
                raise
            budget.skipped.append(f"zoekwoordideeën voor de dienst {term} ({exc})")
            continue
        budget.add(result.units)
        spent += max(0, int(result.units or 0))
        found.extend(term_rows(result.rows)[:limit])
    return found


# --- samenvoegen -------------------------------------------------------------------------------


def _add_source(item: CollectedKeyword, source: str) -> None:
    if source not in item.sources:
        item.sources.append(source)  # type: ignore[arg-type]


def _get(items: dict[str, CollectedKeyword], keyword: str | None) -> CollectedKeyword | None:
    text = _text(keyword)
    key = rankings.keyword_key(text)
    if not text or not key:
        return None
    item = items.get(key)
    if item is None:
        item = items[key] = CollectedKeyword(keyword=text, key=key)
    return item


def _fill(item: CollectedKeyword, *, volume=None, kd=None, intents=None, parent_topic=None) -> None:
    """Vul ontbrekende cijfers aan; wat er al staat (eerdere bron) blijft staan."""
    if item.volume is None and volume is not None:
        item.volume = volume
    if item.kd is None and kd is not None:
        item.kd = kd
    if not item.intents and intents:
        item.intents = list(intents)
    if item.parent_topic is None and parent_topic:
        item.parent_topic = parent_topic


def merge(
    *,
    gap: GapSnapshot | None,
    opportunities: OpportunitySnapshot | None,
    gsc: list[GscQuery],
    seeds: list[SeedTerm],
) -> dict[str, CollectedKeyword]:
    """Alle bronnen op `keyword_key`, in de volgorde gap → kansen → Search Console → diensten.

    De getoonde tekst is de eerste schrijfwijze. De content gap levert de concurrentposities
    (≤ 10) en de positie van de klant (die is daar al nagevraagd).
    """
    items: dict[str, CollectedKeyword] = {}
    if gap is not None:
        for row in gap.keywords:
            item = _get(items, row.keyword)
            if item is None:
                continue
            _add_source(item, "gap")
            _fill(item, volume=row.volume, kd=row.kd, intents=row.intents)
            if item.ahrefs_position is None:
                item.ahrefs_position = row.own_position
            item.customer_checked = True
            for domain in gap.competitors:
                position = row.positions.get(domain)
                if position is not None and 0 < position <= TOP10:
                    item.competitor_positions[domain] = position
                if domain not in item.competitors_checked:
                    item.competitors_checked.append(domain)
    if opportunities is not None:
        for opportunity in opportunities.opportunities:
            item = _get(items, opportunity.keyword)
            if item is not None:
                _add_source(item, "opportunity")
                _fill(item, volume=opportunity.volume, kd=opportunity.kd, parent_topic=opportunity.parent_topic)
                if item.tracked_position is None and opportunity.position is not None:
                    item.tracked_position, item.tracked_url = opportunity.position, opportunity.url
            for variant in opportunity.variants:
                child = _get(items, variant.keyword)
                if child is None:
                    continue
                _add_source(child, "opportunity")
                # Een variant hoort op dezelfde pagina als de kans: zelfde parent topic.
                _fill(child, volume=variant.volume, parent_topic=opportunity.parent_topic)
    for query in gsc:
        item = _get(items, query.keyword)
        if item is None:
            continue
        _add_source(item, "gsc")
        item.impressions = max(item.impressions, query.impressions)
        if item.gsc_position is None:
            item.gsc_position, item.gsc_url = query.position, query.url
        item.brand = item.brand or query.brand
    for seed in seeds:
        item = _get(items, seed.keyword)
        if item is None:
            continue
        _add_source(item, "seed")
        _fill(item, volume=seed.volume, kd=seed.kd, intents=seed.intents, parent_topic=seed.parent_topic)
    return items


# --- aanvullen: posities en cijfers ------------------------------------------------------------


@dataclass
class CustomerCheck:
    checked: set[str] = field(default_factory=set)
    positions: dict[str, tuple[int, str | None]] = field(default_factory=dict)


def collect_customer_positions(
    domain: str, keywords: list[str], *, country: str, budget: UnitBudget
) -> CustomerCheck:
    """Beste positie (≤ 50) en rankende pagina van de klant per zoekwoord, in delen.

    Een deel dat niet in het budget past of mislukt wordt overgeslagen, de rest niet:
    `checked` zegt wat echt is nagevraagd.
    """
    check = CustomerCheck()
    todo = _unique(keywords)
    chunks = _chunks(todo)
    for index, chunk in enumerate(chunks):
        if not budget.allows(_estimate(len(chunk), UNITS_PER_CUSTOMER_ROW)):
            left = sum(len(c) for c in chunks[index:])
            budget.skipped.append(f"posities van {left} van {len(todo)} zoekwoorden bij {domain}")
            break
        try:
            result = ahrefs.top10_keywords(domain, country=country, limit=len(chunk), keywords=chunk,
                                           max_position=MAX_POSITION, fields=TOP10_KEYWORD_URL_FIELDS)
        except AhrefsServiceError as exc:
            if exc.code in FATAL_CODES:
                raise
            budget.skipped.append(f"posities van {len(chunk)} zoekwoorden bij {domain} ({exc})")
            continue
        budget.add(result.units)
        check.checked.update(rankings.keyword_key(k) for k in chunk)
        for row in result.rows:
            key = rankings.keyword_key(row.get("keyword"))
            position = _position(row.get("best_position"))
            if not key or position is None:
                continue
            best = check.positions.get(key)
            if best is None or position < best[0]:
                check.positions[key] = (position, _url(row.get("best_position_url")))
    return check


def customer_todo(items: dict[str, CollectedKeyword]) -> list[str]:
    """Zoekwoorden (geen merk) zonder bekende Ahrefs- of kansenpositie en nog niet nagevraagd;
    eerst de meeste vertoningen, dan het hoogste volume."""
    todo = [i for i in items.values()
            if not i.brand and not i.customer_checked and i.tracked_position is None]
    todo.sort(key=lambda i: (-i.impressions, -(i.volume or 0), i.key))
    return [i.keyword for i in todo]


def apply_customer_check(items: dict[str, CollectedKeyword], check: CustomerCheck) -> None:
    for key in check.checked:
        item = items.get(key)
        if item is None:
            continue
        item.customer_checked = True
        found = check.positions.get(key)
        if found is not None:
            item.ahrefs_position, item.ahrefs_url = found


def competitor_todo(items: dict[str, CollectedKeyword], domain: str) -> list[str]:
    """Zoekwoorden (geen merk) die nog niet bij dit domein zijn nagevraagd (de gap-posities
    worden hergebruikt); eerst het hoogste volume."""
    todo = [i for i in items.values() if not i.brand and domain not in i.competitors_checked]
    todo.sort(key=lambda i: (-(i.volume or 0), -i.impressions, i.key))
    return [i.keyword for i in todo]


def apply_competitor_check(items: dict[str, CollectedKeyword], domain: str, check: PositionCheck) -> None:
    for key in check.checked:
        item = items.get(key)
        if item is None:
            continue
        if domain not in item.competitors_checked:
            item.competitors_checked.append(domain)
        position = check.positions.get(key)
        if position is not None and position <= TOP10:
            item.competitor_positions[domain] = position


def facts_todo(items: dict[str, CollectedKeyword]) -> list[str]:
    """Zoekwoorden (geen merk) zonder volume: eerst de meeste vertoningen, dan de beste positie
    in Search Console. Zoekwoorden met volume maar zonder intentie (uit Kansen) vragen we niet
    opnieuw: dat kost 31 units per stuk voor alleen de intentie."""
    todo = [i for i in items.values() if not i.brand and i.volume is None]
    todo.sort(key=lambda i: (-i.impressions, i.gsc_position or 999.0, i.key))
    return [i.keyword for i in todo]


def apply_facts(items: dict[str, CollectedKeyword], facts: dict[str, Any]) -> None:
    """`KeywordFacts` per sleutel invullen waar nog niets stond."""
    for key, fact in facts.items():
        item = items.get(key)
        if item is not None:
            _fill(item, volume=fact.volume, kd=fact.kd, intents=fact.intents)


# --- afronden ----------------------------------------------------------------------------------


def choose_position(item: CollectedKeyword) -> tuple[int | None, str | None]:
    """Positie van de klant (≤ 50) met pagina: eerst Ahrefs, dan Kansen/PRT, dan Search Console
    (afgerond; alleen bij genoeg vertoningen voor het zoekvolume). Zonder pagina bij die bron de eerstvolgende bekende pagina."""
    gsc_position = int(round(item.gsc_position)) if item.gsc_position is not None else None
    # Een gemiddelde uit een handvol lokale vertoningen is geen positie (zie `gsc_position_credible`).
    if gsc_position is not None and not rankings.gsc_position_credible(item.impressions, item.volume, GSC_DAYS):
        gsc_position = None
    options = [
        (item.ahrefs_position, item.ahrefs_url),
        (item.tracked_position, item.tracked_url),
        (max(1, gsc_position) if gsc_position is not None else None, item.gsc_url),
    ]
    urls = [url for _, url in options if url]
    for position, url in options:
        if position is not None and 0 < position <= MAX_POSITION:
            return position, url or (urls[0] if urls else None)
    return None, None


def best_competitor(item: CollectedKeyword, competitors: list[str]) -> BestCompetitor | None:
    """De concurrent uit de top 5 met de laagste positie (≤ 10); bij gelijkspel de eerste in de
    volgorde van de concurrentenscan."""
    best: tuple[int, int, str] | None = None
    for index, domain in enumerate(competitors):
        position = item.competitor_positions.get(domain)
        if position is None or not 0 < position <= TOP10:
            continue
        if best is None or (position, index) < (best[0], best[1]):
            best = (position, index, domain)
    return BestCompetitor(domain=best[2], position=best[0]) if best else None


def finalize(
    items: dict[str, CollectedKeyword], *, competitors: list[str], assignment: dict[str, str]
) -> list[ResearchKeyword]:
    """De eindvorm per zoekwoord; zoekwoorden zonder groep vallen af. Volume aflopend."""
    out: list[ResearchKeyword] = []
    for item in items.values():
        group_id = assignment.get(item.key)
        if not group_id:
            continue
        position, url = choose_position(item)
        out.append(ResearchKeyword(
            key=item.key,
            keyword=item.keyword,
            volume=item.volume,
            kd=item.kd,
            intents=list(item.intents),
            parent_topic=item.parent_topic,
            position=position,
            url=url,
            best_competitor=best_competitor(item, competitors),
            sources=[s for s in SOURCE_ORDER if s in item.sources],  # type: ignore[misc]
            group_id=group_id,
        ))
    out.sort(key=lambda k: (k.volume is None, -(k.volume or 0), k.key))
    return out
