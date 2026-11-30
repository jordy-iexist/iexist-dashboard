"""Rekenregels van Zoekwoorden › Themakaart (puur: geen database, geen netwerk).

Invoer: per domein de opgehaalde zoekwoorden (`ThemeKeyword`, klant + concurrenten) en de
indeling in thema's (`ThemeGrouping`, van Claude of de terugval). Uitvoer: `ThemeMapSnapshot`
zonder `expansion_note` (die schrijft de worker erbij), plus alle kandidaten van het
uitbreidingsvoorstel (voor "Waarom niet alles?").

Regels (drempels in `theme_schemas.py`):
- Merkzoekwoorden (`branded`) tellen nergens mee; ze worden alleen geteld.
- Per domein × thema: verkeer = som van het verkeer; aandeel = % van het niet-merkverkeer van dat
  domein; pagina's = unieke rankende URL's met positie ≤ 10 (licht genormaliseerd); zoekwoorden =
  aantal met positie ≤ 10. Zoekwoorden zonder thema vallen onder Overig (id None).
- Sterk: ≥ 5 pagina's, ≥ 10 top 10-zoekwoorden en ≥ 10% aandeel.
- Status per thema (eerste die past): sterk → geen_dienst (alleen met diensten in het profiel) →
  opkomend (≤ 1 concurrent sterk) → te_dun (klant ≥ 3 pagina's) → gap.
- Uitbreidingsvoorstel: score = 40 × dienst + 30 × grenst + 30 × waarde (zonder diensten 50 × grenst
  + 50 × waarde).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import combinations
from statistics import median

from app.features.keywords.theme_schemas import (
    ADJACENT_MIN_BOTH,
    BORDER_MIN_BOTH,
    COLORED_THEMES,
    EMERGING_MAX_STRONG,
    EXPANSION_STATUSES,
    GAP_MIN_STRONG,
    KEYWORDS_PER_DOMAIN,
    MAX_ADJACENT,
    MAX_EXPANSION,
    SCORE_ADJACENT,
    SCORE_SERVICE,
    SCORE_VALUE,
    STRONG_MIN_KEYWORDS,
    STRONG_MIN_PAGES,
    STRONG_MIN_SHARE_PCT,
    THIN_MIN_PAGES,
    TOP_POSITION,
    AdjacentPair,
    Deepest,
    DomainDistribution,
    ExpansionItem,
    Sample,
    Segment,
    Theme,
    ThemeDef,
    ThemeDetail,
    ThemeGrouping,
    ThemeKeyword,
    ThemeKpis,
    ThemeMapSnapshot,
    ThemeStatus,
)

_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*://", re.IGNORECASE)


# --- per domein -------------------------------------------------------------------------------


def normalize_url(url: str | None) -> str | None:
    """Licht normaliseren: zonder protocol, `www.` en fragment, host in kleine letters en zonder
    slash aan het eind. None bij een lege URL."""
    text = (url or "").strip()
    if not text:
        return None
    text = _SCHEME.sub("", text).split("#", 1)[0]
    host, slash, rest = text.partition("/")
    host = host.lower()
    if host.startswith("www."):
        host = host[4:]
    path = (slash + rest).rstrip("/")
    return (host + path) or None


def split_branded(rows: list[ThemeKeyword]) -> tuple[list[ThemeKeyword], int]:
    """(niet-merkzoekwoorden, aantal merkzoekwoorden)."""
    plain = [row for row in rows if not row.branded]
    return plain, len(rows) - len(plain)


@dataclass
class Cell:
    traffic: int = 0
    pages: set[str] = field(default_factory=set)
    keywords: int = 0


@dataclass
class DomainStats:
    """De cijfers van één domein per thema (id None = Overig), alleen niet-merkzoekwoorden."""

    domain: str
    total: int = 0
    cells: dict[str | None, Cell] = field(default_factory=dict)

    def cell(self, theme_id: str | None) -> Cell:
        return self.cells.get(theme_id) or Cell()

    def traffic(self, theme_id: str | None) -> int:
        return self.cell(theme_id).traffic

    def pages(self, theme_id: str | None) -> int:
        return len(self.cell(theme_id).pages)

    def keywords(self, theme_id: str | None) -> int:
        return self.cell(theme_id).keywords

    def share(self, theme_id: str | None) -> float:
        return self.traffic(theme_id) * 100.0 / self.total if self.total > 0 else 0.0

    def strong(self, theme_id: str | None) -> bool:
        return (theme_id is not None and self.pages(theme_id) >= STRONG_MIN_PAGES
                and self.keywords(theme_id) >= STRONG_MIN_KEYWORDS
                and self.share(theme_id) >= STRONG_MIN_SHARE_PCT)


def domain_stats(domain: str, rows: list[ThemeKeyword], assignment: dict[str, str],
                 theme_ids: set[str]) -> DomainStats:
    """Cijfers per thema voor één domein; `rows` zonder merkzoekwoorden."""
    stats = DomainStats(domain=domain)
    for row in rows:
        theme_id = assignment.get(row.key)
        if theme_id not in theme_ids:
            theme_id = None
        cell = stats.cells.setdefault(theme_id, Cell())
        cell.traffic += row.traffic
        stats.total += row.traffic
        if row.position is not None and row.position <= TOP_POSITION:
            cell.keywords += 1
            url = normalize_url(row.url)
            if url:
                cell.pages.add(url)
    return stats


# --- thema's en verdeling ---------------------------------------------------------------------


def order_themes(themes: list[ThemeDef], stats: list[DomainStats]) -> list[ThemeDef]:
    """Totaal verkeer over alle domeinen aflopend, dan naam en id."""
    def total(theme: ThemeDef) -> int:
        return sum(s.traffic(theme.id) for s in stats)
    return sorted(themes, key=lambda t: (-total(t), t.name.casefold(), t.id))


def largest_remainder(values: list[int], total: int = 100) -> list[int]:
    """Gehele aandelen die samen precies `total` zijn (grootste rest krijgt de rest); bij een
    som van 0 allemaal 0."""
    whole = sum(values)
    if whole <= 0:
        return [0] * len(values)
    exact = [v * total / whole for v in values]
    shares = [int(x) for x in exact]
    rest = total - sum(shares)
    order = sorted(range(len(values)), key=lambda i: (-(exact[i] - shares[i]), -values[i], i))
    for i in order[:rest]:
        shares[i] += 1
    return shares


def distribution(stats: list[DomainStats], colored: list[str], customer_domain: str) -> list[DomainDistribution]:
    """Per domein de gekleurde thema's (in kleurvolgorde) + Overig; aandelen tellen op tot 100.
    Segmenten met 0% vallen weg; zonder verkeer een lege lijst."""
    out: list[DomainDistribution] = []
    for item in stats:
        ids: list[str | None] = [*colored, None]
        values = [item.traffic(theme_id) for theme_id in colored]
        values.append(item.total - sum(values))
        shares = largest_remainder(values)
        segments = [Segment(theme_id=theme_id, share_pct=share) for theme_id, share in zip(ids, shares) if share > 0]
        out.append(DomainDistribution(domain=item.domain, is_customer=item.domain == customer_domain,
                                      total_traffic=item.total, segments=segments))
    return out


# --- status, details en KPI's -----------------------------------------------------------------


def theme_status(*, customer_strong: bool, has_services: bool, service: str | None, strong_competitors: int,
                 customer_pages: int) -> ThemeStatus:
    if customer_strong:
        return "sterk"
    if has_services and service is None:
        return "geen_dienst"
    if strong_competitors <= EMERGING_MAX_STRONG:
        return "opkomend"
    if customer_pages >= THIN_MIN_PAGES:
        return "te_dun"
    return "gap"


def deepest(theme_id: str, competitors: list[DomainStats]) -> Deepest | None:
    """De concurrent met de meeste pagina's (> 0) in het thema; bij gelijkspel de eerste."""
    best: DomainStats | None = None
    for item in competitors:
        if item.pages(theme_id) > 0 and (best is None or item.pages(theme_id) > best.pages(theme_id)):
            best = item
    return Deepest(domain=best.domain, pages=best.pages(theme_id)) if best is not None else None


def theme_details(themes: list[ThemeDef], customer: DomainStats, competitors: list[DomainStats], *,
                  has_services: bool) -> list[ThemeDetail]:
    out: list[ThemeDetail] = []
    for theme in themes:
        strong = sum(1 for item in competitors if item.strong(theme.id))
        out.append(ThemeDetail(
            theme_id=theme.id, name=theme.name, service=theme.service,
            customer_pages=customer.pages(theme.id), customer_keywords=customer.keywords(theme.id),
            strong_competitors=strong, competitor_count=len(competitors),
            deepest=deepest(theme.id, competitors),
            status=theme_status(customer_strong=customer.strong(theme.id), has_services=has_services,
                                service=theme.service, strong_competitors=strong,
                                customer_pages=customer.pages(theme.id)),
        ))
    return out


def kpis(details: list[ThemeDetail], competitors: list[DomainStats], expansion: list[ExpansionItem]) -> ThemeKpis:
    return ThemeKpis(
        customer_themes=sum(1 for d in details if d.customer_pages >= 1),
        customer_strong=sum(1 for d in details if d.status == "sterk"),
        competitor_themes=sum(1 for d in details if any(c.pages(d.theme_id) >= 1 for c in competitors)),
        gaps=sum(1 for d in details if d.strong_competitors >= GAP_MIN_STRONG and d.status != "sterk"),
        fitting_expansions=sum(1 for e in expansion if e.has_service is True),
    )


# --- aangrenzende thema's ---------------------------------------------------------------------


def strong_sets(themes: list[ThemeDef], competitors: list[DomainStats]) -> dict[str, set[str]]:
    """Per thema de concurrenten die er sterk in zijn."""
    return {theme.id: {c.domain for c in competitors if c.strong(theme.id)} for theme in themes}


def all_pairs(themes: list[ThemeDef], strong: dict[str, set[str]], total: int) -> list[AdjacentPair]:
    """Alle paren met minstens `ADJACENT_MIN_BOTH` concurrenten sterk in beide, `both` aflopend.

    A is het thema met de meeste sterke concurrenten (bij gelijkspel het grootste thema), zodat
    de zin "x van y concurrenten die sterk zijn in A, zijn ook sterk in B" klopt.
    """
    index = {theme.id: i for i, theme in enumerate(themes)}
    pairs: list[AdjacentPair] = []
    for first, second in combinations(themes, 2):
        both = len(strong[first.id] & strong[second.id])
        if both < ADJACENT_MIN_BOTH:
            continue
        a, b = (first, second) if len(strong[first.id]) >= len(strong[second.id]) else (second, first)
        pairs.append(AdjacentPair(a_theme_id=a.id, a_name=a.name, b_theme_id=b.id, b_name=b.name, both=both,
                                  strong_in_a=len(strong[a.id]), total=total))
    pairs.sort(key=lambda p: (-p.both, -p.strong_in_a, index[p.a_theme_id], index[p.b_theme_id]))
    return pairs


def borders(theme_id: str, customer_strong: set[str], strong: dict[str, set[str]]) -> bool:
    """Vormt het thema met een sterk thema van de klant een paar met ≥ `BORDER_MIN_BOTH`?"""
    return any(other != theme_id and len(strong[theme_id] & strong[other]) >= BORDER_MIN_BOTH
               for other in customer_strong)


# --- uitbreidingsvoorstel ---------------------------------------------------------------------


def value_levels(values: list[int]) -> list[int]:
    """€/€€/€€€ op tercielen van de rangorde (gelijke waarden gelijk niveau); 0 = altijd 1."""
    n = len(values)
    out: list[int] = []
    for value in values:
        if value <= 0:
            out.append(1)
            continue
        lower = sum(1 for other in values if other < value)
        rank = lower / (n - 1) if n > 1 else 1.0
        out.append(1 if rank < 1 / 3 else 2 if rank < 2 / 3 else 3)
    return out


def _round_half_up(value: float) -> int:
    return int(value + 0.5)


def pages_suggested(theme_id: str, customer: DomainStats, competitors: list[DomainStats]) -> int:
    """Mediaan pagina's van de sterke concurrenten (zonder sterke: van de concurrenten met
    pagina's) min de pagina's van de klant; minimaal 1."""
    pages = [c.pages(theme_id) for c in competitors if c.strong(theme_id)]
    if not pages:
        pages = [c.pages(theme_id) for c in competitors if c.pages(theme_id) > 0]
    target = _round_half_up(median(pages)) if pages else 0
    return max(1, target - customer.pages(theme_id))


def expansion_candidates(themes: list[ThemeDef], details: list[ThemeDetail], customer: DomainStats,
                         competitors: list[DomainStats], strong: dict[str, set[str]], *,
                         has_services: bool) -> list[ExpansionItem]:
    """Alle kandidaten (te_dun, gap, opkomend, geen_dienst), score aflopend."""
    index = {theme.id: i for i, theme in enumerate(themes)}
    by_id = {theme.id: theme for theme in themes}
    customer_strong = {d.theme_id for d in details if d.status == "sterk"}
    picked = [d for d in details if d.status in EXPANSION_STATUSES]
    traffic = {d.theme_id: sum(c.traffic(d.theme_id) for c in competitors) for d in picked}
    top = max(traffic.values(), default=0)
    levels = value_levels([traffic[d.theme_id] for d in picked])
    out: list[ExpansionItem] = []
    for detail, level in zip(picked, levels):
        has_service = (by_id[detail.theme_id].service is not None) if has_services else None
        adjacent = borders(detail.theme_id, customer_strong, strong)
        value = traffic[detail.theme_id] / top if top > 0 else 0.0
        if has_services:
            score = SCORE_SERVICE * bool(has_service) + SCORE_ADJACENT * adjacent + SCORE_VALUE * value
        else:
            scale = 100 / (SCORE_ADJACENT + SCORE_VALUE)
            score = (SCORE_ADJACENT * adjacent + SCORE_VALUE * value) * scale
        out.append(ExpansionItem(
            theme_id=detail.theme_id, name=detail.name,
            pages_suggested=pages_suggested(detail.theme_id, customer, competitors),
            has_service=has_service, adjacent=adjacent, value_level=level,
            score=max(0, min(100, _round_half_up(score))), status=detail.status,
        ))
    out.sort(key=lambda e: (-e.score, -traffic[e.theme_id], index[e.theme_id]))
    return out


# --- alles samen ------------------------------------------------------------------------------


def build_snapshot(
    customer_domain: str,
    competitors: list[str],
    domains: dict[str, list[ThemeKeyword]],
    grouping: ThemeGrouping,
    *,
    has_services: bool,
    ai_used: bool,
) -> tuple[ThemeMapSnapshot, list[ExpansionItem]]:
    """De themakaart (zonder `expansion_note`) en alle kandidaten van het uitbreidingsvoorstel.

    `domains` bevat de klant en de concurrenten waarvan het ophalen lukte; `competitors` geeft de
    volgorde (scanvolgorde) en wordt beperkt tot wat in `domains` staat.
    """
    included = [c for c in competitors if c in domains and c != customer_domain]
    theme_ids = {theme.id for theme in grouping.themes}
    branded_total = 0
    stats: list[DomainStats] = []
    for domain in [customer_domain, *included]:
        plain, branded = split_branded(domains.get(domain) or [])
        branded_total += branded
        stats.append(domain_stats(domain, plain, grouping.assignment, theme_ids))
    customer, rivals = stats[0], stats[1:]

    themes = order_themes(list(grouping.themes), stats)
    colored = [theme.id for theme in themes[:COLORED_THEMES]]
    details = theme_details(themes, customer, rivals, has_services=has_services)
    strong = strong_sets(themes, rivals)
    candidates = expansion_candidates(themes, details, customer, rivals, strong, has_services=has_services)
    expansion = candidates[:MAX_EXPANSION]

    snapshot = ThemeMapSnapshot(
        customer_domain=customer_domain,
        competitors=included,
        has_profile_services=has_services,
        themes=[Theme(id=t.id, name=t.name, service=t.service,
                      color_index=colored.index(t.id) if t.id in colored else None) for t in themes],
        distribution=distribution(stats, colored, customer_domain),
        details=details,
        kpis=kpis(details, rivals, expansion),
        adjacent=all_pairs(themes, strong, len(rivals))[:MAX_ADJACENT],
        expansion=expansion,
        expansion_note=None,
        sample=Sample(keywords_per_domain=KEYWORDS_PER_DOMAIN, branded_excluded=branded_total, ai_used=ai_used),
    )
    return snapshot, candidates
