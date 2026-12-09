"""Rekenregels van het scherm AI-zichtbaarheid (puur, zonder netwerk of database).

Invoer is wat de worker uit ProRankTracker haalt: de snapshot van één URL
(`prt_enrich.build_snapshot`) en per prompt de records per platform
(`prt_enrich.parse_records`). Uitvoer is `data` (de vorm van `AiVisibilityData`, zonder
antwoordteksten), `answers` (per prompt de vorm van `PromptDetail`) en een regel voor `history`.

Definities (per prompt × platform, een "cel"):
- gevolgd: de status van het platform in het rapport is `shown` of `not_shown`
  (`prt_enrich.TRACKED_STATUSES`); Grok telt nooit mee. Alleen gevolgde cellen tellen.
- genoemd: het mentions-record heeft een positie onder 101 (`rank`). Een week/maand geleden:
  hetzelfde met `weekagorank`/`monthagorank` van hetzelfde record.
- geciteerd: er staat een eigen link (`is_own`) in het links-record. Een maand geleden: het
  links-record had toen een positie onder 101 (`monthagorank`).
- share of voice: het aandeel van het eigen domein in alle geciteerde domeinen, waarbij elk
  domein per cel één keer telt; de beste concurrent is het andere domein met het hoogste aandeel.
- top-concurrent per platform: het andere domein dat op dat platform in de meeste prompts
  geciteerd wordt.
- bronnen: de top 8 geciteerde domeinen met hun aandeel (zelfde telling als share of voice), plus
  altijd het eigen domein.

Merken, sentiment en onderwerpen komen uit de Claude-analyse van de antwoordteksten
(`services/analyze.py`; optioneel, zonder analyse blijft alles zoals de PRT-cijfers het geven):
- per antwoord (cel) `brands` in de volgorde van het antwoord, met `position`, `sentiment`,
  `description` en `is_client`, en `client` (`mentioned`, `sentiment`, `traits`, `position`);
  gezocht op `answer_key(platform, answer_text)`. "Genoemd" blijft overal de PRT-definitie;
  sentiment, positie tussen de merken en de concurrenten komen uit de analyse.
- concurrenten: merken samengevoegd op domein (host zonder www), anders op de genormaliseerde naam
  (`name_key`); een merk zonder domein krijgt het domein dat elders bij dezelfde naam staat. De
  klant is één rij (`is_own`). Genoemd-% = cellen met het merk / geanalyseerde cellen.
- onderwerpen: per prompt uit `analysis.topics`; zonder onderwerp "Overig".

Tijdlijn en betrouwbaarheid komen uit `trend` van het PRT-rapport: per prompt de dagelijkse
zichtbaarheid (% van de gevolgde platforms waarop de klant voorkomt), oud → nieuw. Zie `_daily`
voor hoe die waarden aan datums hangen. `history` bewaart per run een regel (`runs`) en de
doorlopende dagreeks (`daily`), zodat de grafiek langer wordt dan de ~30 dagen van PRT.
"""
from __future__ import annotations

import hashlib
import math
import statistics
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.features.customers.rankings import host_of
from app.features.customers.search_console_insights import LEGAL_FORMS, brand_terms, compact
from app.features.keywords.schemas import Raw
from app.features.launch_checklist.services.prt_enrich import (
    DETAIL_ORDER,
    PLATFORM_LABELS,
    STATE_MESSAGES,
    TRACKED_STATUSES,
)

HISTORY_LIMIT = 120
DAILY_LIMIT = 120  # dagen in de doorlopende dagreeks
TOP_DOMAINS_IN_SUMMARY = 3
SOURCES_TOP = 8  # kaart "Bronnen die AI het vaakst citeert"
SOV_TOP = 5  # domeinen per regel in `history` (plus het eigen domein)
SOV_COMPETITOR_LINES = 2  # concurrenten naast de klant in de tab Share of voice
TIMELINE_WEEKS = 12
MIN_RELIABLE_DAYS = 14  # minder dagen: geen meetmarge
MARGIN_DAYS = 28  # de spreiding komt uit de laatste 4 weken
DAYS_PER_WEEK = 7
Z_95 = 1.96
# Zo lang is `trend` als een prompt al een maand gevolgd wordt (gemeten 2026-12-03: 31 waarden).
TREND_WINDOW = 31
COMPETITORS_TOP = 8  # kaart "Concurrenten volgens AI" (plus de klant)
SUMMARY_BRANDS = 3  # merken in de regel "Genoemd: …" bij een prompt
NOTE_DOMAINS = 3  # geciteerde domeinen in de Opvallend-zin
TOPIC_OTHER = "Overig"
SENTIMENTS = ("positief", "neutraal", "negatief")
ANALYSIS_STATES = ("ok", "partial", "unavailable")
# Links naar Google zelf (bijv. de voorwaarden van Maps in AI Overviews) zijn geen concurrent.
IGNORED_DOMAINS = ("google.",)

# Instellingen van de prompts in PRT in het Nederlands; onbekend blijft zoals PRT het geeft.
LOCATION_LABELS = {
    "netherlands": "Nederland", "belgium": "België", "germany": "Duitsland", "france": "Frankrijk",
    "united kingdom": "Verenigd Koninkrijk", "united states": "Verenigde Staten",
}
LANG_LABELS = {"nl": "Nederlands", "en": "Engels", "de": "Duits", "fr": "Frans"}

try:
    _TZ: Any = ZoneInfo("Europe/Amsterdam")
except ZoneInfoNotFoundError:  # image zonder tz-database: datums in UTC
    _TZ = timezone.utc


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return None


def _pct(part: int, total: int) -> float | None:
    return round(part * 100 / total, 1) if total else None


def join_nl(items: list[str]) -> str:
    """"a", "a en b", "a, b en c"."""
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " en " + items[-1]


def short_link(url: str) -> str:
    """"https://www.klant.nl/pagina/?utm_source=x" → "klant.nl/pagina"."""
    parts = urlsplit(url if "://" in url else f"http://{url}")
    host = (parts.hostname or "").lower()
    host = host[4:] if host.startswith("www.") else host
    path = parts.path.rstrip("/")
    return f"{host}{path}" if host else url


def link_domain(url: Any) -> str | None:
    """Domein (host zonder `www.`) van een geciteerde link; None voor iets dat geen webadres is
    (Gemini geeft bijv. "NO_RESULT"). Een link zonder schema ("//host/pad") telt als https."""
    text = str(url or "").strip()
    if text.startswith("//"):
        text = f"https:{text}"
    parts = urlsplit(text)
    if parts.scheme not in ("http", "https"):
        return None
    host = host_of(text)
    return host if host and "." in host else None


def _counts(domain: str) -> bool:
    """Of een domein meetelt voor share of voice en concurrenten."""
    return not any(domain.startswith(prefix) or f".{prefix}" in domain for prefix in IGNORED_DOMAINS)


# --- merken ----------------------------------------------------------------------------------


def answer_key(platform: str, text: str) -> str:
    """Sleutel van één antwoord in de analysecache: sha256 van platform + regeleinde + tekst."""
    return hashlib.sha256(f"{platform}\n{text}".encode("utf-8")).hexdigest()


def name_key(name: Any) -> str:
    """Merknaam om samen te voegen: compact zonder rechtsvorm ("Rank Meester B.V." → "rankmeester");
    een naam die een domein is telt als het domeinlabel ("rankmeester.nl" → "rankmeester")."""
    host = brand_domain(name)
    if host:
        return compact(host.split(".")[0])
    words = str(name or "").split()
    return compact(" ".join(w for w in words if compact(w) not in LEGAL_FORMS)) or compact(name)


def brand_domain(value: Any) -> str | None:
    """Domein (host zonder www, kleine letters) van een merk: uit een webadres of een kale host
    ("rankmeester.nl"); None voor iets dat geen domein is (een naam met spaties, zonder punt)."""
    text = str(value or "").strip().lower()
    if not text or " " in text:
        return None
    host = link_domain(text if "://" in text or text.startswith("//") else f"https://{text}")
    if not host or not any(ch.isalpha() for ch in host.rsplit(".", 1)[-1]):
        return None
    return host


def is_client_brand(name: Any, domain: Any, *, brand: str, own_domain: str) -> bool:
    """Of een genoemd merk de klant is: het eigen domein, of de naam is de klantnaam of het
    domeinlabel (zonder rechtsvorm, zoals `search_console_insights.brand_terms`)."""
    if own_domain and brand_domain(domain) == own_domain:
        return True
    terms, domain_term = brand_terms(brand, own_domain)
    key = name_key(name)
    return bool(key) and (key in terms or key == domain_term or brand_domain(name) == own_domain)


def google_top10_domains(raw: Any, own_domain: str = "") -> set[str] | None:
    """Domeinen die in Google in de top 10 staan voor de zoekwoorden van de klant, uit `raw` van
    het concurrentenoverzicht (Zoekwoorden › Concurrenten, `keywords/schemas.Raw`): domeinen met
    top 10-zoekwoorden (`top10`), de domeinen in de steekproef-SERP's (`serps`) en het eigen domein
    als een gevolgd zoekwoord in ProRankTracker op 1–10 staat. None zonder (geldig) overzicht."""
    if not isinstance(raw, dict) or not raw:
        return None
    try:
        parsed = Raw.model_validate(raw)
    except ValueError:
        return None
    if not parsed.top10 and not parsed.serps and parsed.prt is None:
        return None
    domains = {d for d, top in parsed.top10.items() if top.keywords}
    domains |= {hit.domain for hits in (parsed.serps or {}).values() for hit in hits if hit.position <= 10}
    out = {d for d in (brand_domain(x) for x in domains) if d}
    if own_domain and parsed.prt and any(row.rank is not None and row.rank <= 10 for row in parsed.prt.rows):
        out.add(own_domain)
    return out


def quota_of(raw: Any) -> dict[str, int] | None:
    """`user/quota` van ProRankTracker → `{package_quota, active_terms, remaining_terms}`."""
    raw = _dict(raw)
    values = {key: _int(raw.get(key)) for key in ("package_quota", "active_terms", "remaining_terms")}
    if all(v is None for v in values.values()):
        return None
    return {key: value or 0 for key, value in values.items()}


# --- cellen ----------------------------------------------------------------------------------


@dataclass
class _Cell:
    platform: str
    tracked: bool
    rank: int | None = None
    rank_yesterday: int | None = None
    rank_week_ago: int | None = None
    rank_month_ago: int | None = None
    # Of er gisteren / een week / een maand geleden gemeten is; zonder meting valt er niets te vergelijken.
    measured_yesterday: bool = False
    measured_week_ago: bool = False
    measured_month_ago: bool = False
    cited: bool = False
    cited_month_ago: bool = False
    cited_measured_month_ago: bool = False
    domains: list[str] = field(default_factory=list)  # uniek, in de volgorde van de links
    own_links: list[str] = field(default_factory=list)
    detail: dict[str, Any] = field(default_factory=dict)
    # Resultaat van de Claude-analyse van dit antwoord (`brands`, `client`); None = niet geanalyseerd.
    analysis: dict[str, Any] | None = None

    @property
    def mentioned(self) -> bool:
        return self.rank is not None

    @property
    def client(self) -> dict[str, Any]:
        """`client` uit de analyse (leeg zonder analyse)."""
        return _dict((self.analysis or {}).get("client"))

    @property
    def brands(self) -> list[dict[str, Any]]:
        return [b for b in (self.analysis or {}).get("brands") or [] if isinstance(b, dict) and b.get("name")]

    @property
    def client_mentioned(self) -> bool:
        return bool(self.client.get("mentioned"))

    @property
    def client_sentiment(self) -> str | None:
        value = self.client.get("sentiment")
        return value if self.client_mentioned and value in SENTIMENTS else None

    @property
    def client_position(self) -> int | None:
        return _int(self.client.get("position")) if self.client_mentioned else None


def _cell(platform: str, tracked: bool, detail: dict[str, Any] | None) -> _Cell:
    detail = _dict(detail)
    mentions, links = _dict(detail.get("mentions")), _dict(detail.get("links"))
    items = [item for item in links.get("items") or [] if isinstance(item, dict) and link_domain(item.get("url"))]
    domains: list[str] = []
    for item in items:
        domain = link_domain(item.get("url"))
        if domain and _counts(domain) and domain not in domains:
            domains.append(domain)
    own = [str(item["url"]) for item in items if item.get("is_own")]
    return _Cell(
        platform=platform,
        tracked=tracked,
        rank=_int(mentions.get("rank")),
        rank_yesterday=_int(mentions.get("rank_yesterday")),
        rank_week_ago=_int(mentions.get("rank_week_ago")),
        rank_month_ago=_int(mentions.get("rank_month_ago")),
        measured_yesterday=bool(mentions.get("measured_yesterday", False)),
        measured_week_ago=bool(mentions.get("measured_week_ago", False)),
        measured_month_ago=bool(mentions.get("measured_month_ago", False)),
        cited=bool(own),
        cited_month_ago=_int(links.get("rank_month_ago")) is not None,
        cited_measured_month_ago=bool(links.get("measured_month_ago", False)),
        domains=domains,
        own_links=own,
        detail=detail,
    )


def _cells(
    prompt: dict[str, Any], details: list[dict[str, Any]] | None, cache: dict[str, Any] | None = None,
) -> list[_Cell]:
    """Eén cel per platform in `DETAIL_ORDER`; `cache` is `analysis.answers` (hash → resultaat)."""
    by_platform = {str(d.get("platform")): d for d in details or [] if isinstance(d, dict)}
    statuses = _dict(prompt.get("platforms"))
    cells = [
        _cell(p, str(_dict(statuses.get(p)).get("status") or "") in TRACKED_STATUSES, by_platform.get(p))
        for p in DETAIL_ORDER
    ]
    for cell in cells:
        text = cell.detail.get("answer_text")
        if cache and cell.tracked and text:
            result = cache.get(answer_key(cell.platform, str(text)))
            cell.analysis = result if isinstance(result, dict) else None
    return cells


# --- per prompt ------------------------------------------------------------------------------


def _badge(cells: list[_Cell]) -> dict[str, Any]:
    ranks = [c.rank for c in cells if c.tracked and c.rank is not None]
    if ranks:
        return {"kind": "mentioned", "rank": min(ranks)}
    if any(c.tracked and c.cited for c in cells):
        return {"kind": "cited", "rank": None}
    return {"kind": "not_mentioned", "rank": None}


def _own_link(cells: list[_Cell]) -> str | None:
    counts = Counter(short_link(url) for c in cells if c.tracked for url in c.own_links)
    if not counts:
        return None
    return sorted(counts.items(), key=lambda kv: (-kv[1], len(kv[0]), kv[0]))[0][0]


def _summary(cells: list[_Cell], own_domain: str, named: list[str] | None = None) -> str:
    """Korte regel: welke platforms de klant noemen (en met welke eigen link), anders de merken die
    AI wél noemt (`named`, uit de analyse) of de top 3 geciteerde andere domeinen."""
    tracked = [c for c in cells if c.tracked]
    if not tracked:
        return "Op geen enkel platform gevolgd."
    mentioned = [PLATFORM_LABELS[c.platform] for c in tracked if c.mentioned]
    cited = [PLATFORM_LABELS[c.platform] for c in tracked if c.cited]
    link = _own_link(tracked)
    if mentioned:
        text = f"Genoemd door {join_nl(mentioned)}"
        return f"{text} · eigen link: {link}" if link else f"{text}, zonder eigen link."
    if cited:
        return f"Niet genoemd, wel geciteerd door {join_nl(cited)} · eigen link: {link}"
    if named:
        return f"Genoemd: {join_nl(named)}"
    counts = Counter(d for c in tracked for d in c.domains if d != own_domain)
    top = [d for d, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_DOMAINS_IN_SUMMARY]]
    if not top:
        return "Niet genoemd; er worden geen bronnen geciteerd."
    return f"Niet genoemd; AI citeert vooral {join_nl(top)}."


def _traits(cell: _Cell) -> list[str]:
    if not cell.client_mentioned:
        return []
    return [str(t).strip() for t in cell.client.get("traits") or [] if isinstance(t, str) and t.strip()]


def _answer_platform(cell: _Cell) -> dict[str, Any]:
    detail = cell.detail
    mentions, links = _dict(detail.get("mentions")), _dict(detail.get("links"))
    sentences = [
        str(item.get("sentence") or "").strip() for item in mentions.get("items") or [] if isinstance(item, dict)
    ]
    return {
        "platform": cell.platform,
        "label": PLATFORM_LABELS[cell.platform],
        "tracked": cell.tracked,
        "mentioned": cell.mentioned,
        "cited": cell.cited,
        "rank": cell.rank,
        "rank_yesterday": cell.rank_yesterday,
        "rank_week_ago": cell.rank_week_ago,
        "rank_month_ago": cell.rank_month_ago,
        "measured_yesterday": cell.measured_yesterday,
        "measured_week_ago": cell.measured_week_ago,
        "measured_month_ago": cell.measured_month_ago,
        # Uit de analyse: hoe AI over de klant schrijft en de plek tussen de genoemde merken.
        "analyzed": cell.analysis is not None,
        "sentiment": cell.client_sentiment,
        "traits": _traits(cell),
        "position": cell.client_position,
        "brands_count": len(cell.brands) if cell.analysis is not None else None,
        "answer_text": detail.get("answer_text") or None,
        "mention_sentences": [s for s in sentences if s],
        "links": [
            {
                "url": str(item.get("url")),
                "title": item.get("title") or None,
                "rank": _int(item.get("rank")),
                "kind": item.get("kind") if item.get("kind") in ("link", "citation") else None,
                "is_own": bool(item.get("is_own")),
            }
            for item in links.get("items") or [] if isinstance(item, dict) and link_domain(item.get("url"))
        ],
    }


# --- totalen ---------------------------------------------------------------------------------


def _share_of_voice(cells: list[_Cell], own_domain: str) -> dict[str, Any]:
    counts = Counter(d for c in cells for d in c.domains)
    total = sum(counts.values())
    if not total:
        return {"value": None, "best_competitor": None}
    others = sorted(((d, n) for d, n in counts.items() if d != own_domain), key=lambda kv: (-kv[1], kv[0]))
    best = {"domain": others[0][0], "value": _pct(others[0][1], total)} if others else None
    return {"value": _pct(counts.get(own_domain, 0), total), "best_competitor": best}


def _delta(
    cells: list[_Cell],
    measured: Callable[[_Cell], bool],
    now: Callable[[_Cell], bool],
    then: Callable[[_Cell], bool],
) -> int | None:
    """Aantal nu min aantal toen, alleen over de cellen waarvan er toen een meting was.
    None als geen enkele cel toen gemeten is (de prompts worden nog niet lang genoeg gevolgd)."""
    compared = [c for c in cells if measured(c)]
    if not compared:
        return None
    return sum(1 for c in compared if now(c)) - sum(1 for c in compared if then(c))


def _platform_row(platform: str, cells: list[_Cell], own_domain: str) -> dict[str, Any]:
    mentioned = sum(1 for c in cells if c.mentioned)
    competitors = Counter(d for c in cells for d in c.domains if d != own_domain)
    top = sorted(competitors.items(), key=lambda kv: (-kv[1], kv[0]))
    return {
        "key": platform,
        "label": PLATFORM_LABELS[platform],
        "mentioned": mentioned,
        "cited": sum(1 for c in cells if c.cited),
        "total": len(cells),
        "top_competitor": {"domain": top[0][0], "count": top[0][1]} if top else None,
        "trend_week": _delta(cells, lambda c: c.measured_week_ago, lambda c: c.mentioned,
                             lambda c: c.rank_week_ago is not None),
    }


def _mean(values: list[int] | list[float]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


def _most(counts: Counter[str]) -> str | None:
    """Het vaakste sentiment; bij gelijke stand in de volgorde van `SENTIMENTS`."""
    found = [s for s in SENTIMENTS if counts.get(s)]
    return max(found, key=lambda s: (counts[s], -SENTIMENTS.index(s))) if found else None


def _sentiment_kpi(cells: list[_Cell]) -> dict[str, Any] | None:
    """Aandeel positief onder de cellen waarin de klant volgens de analyse genoemd is."""
    counts = Counter(c.client_sentiment for c in cells if c.client_sentiment)
    total = sum(counts.values())
    if not total:
        return None
    return {"value": _pct(counts["positief"], total), "label": _most(counts), "count": total}


def _avg_position(cells: list[_Cell]) -> dict[str, Any]:
    """De positie van de klant tussen de merken volgens de analyse (waar genoemd); zonder analyse
    de PRT-mention-rank (die is vrijwel altijd 1: de klant is daar het enige gezochte merk)."""
    analyzed = [c for c in cells if c.analysis is not None]
    if analyzed:
        positions = [c.client_position for c in analyzed if c.client_position is not None]
        return {"value": _mean(positions), "source": "analysis"}
    return {"value": _mean([c.rank for c in cells if c.rank is not None]), "source": "prt"}


def _kpis(cells: list[_Cell], own_domain: str) -> dict[str, Any]:
    total = len(cells)
    mentioned = sum(1 for c in cells if c.mentioned)
    cited = sum(1 for c in cells if c.cited)
    return {
        "share_of_voice": _share_of_voice(cells, own_domain),
        "mentioned": {
            "count": mentioned, "total": total,
            "delta_month": _delta(cells, lambda c: c.measured_month_ago, lambda c: c.mentioned,
                                  lambda c: c.rank_month_ago is not None),
        },
        "cited": {
            "count": cited, "total": total,
            "delta_month": _delta(cells, lambda c: c.cited_measured_month_ago, lambda c: c.cited,
                                  lambda c: c.cited_month_ago),
        },
        "avg_position": _avg_position(cells),
        "sentiment": _sentiment_kpi(cells),
    }


# --- bronnen ---------------------------------------------------------------------------------


def _sources(rows: list[list[_Cell]], own_domain: str) -> list[dict[str, Any]]:
    """De top `SOURCES_TOP` geciteerde domeinen over alle gevolgde cellen, plus altijd het eigen
    domein (ook met 0%). `share` telt zoals share of voice (elk domein één keer per cel, van alle
    citaties); `prompts` is in hoeveel prompts het domein geciteerd wordt. Leeg als er niets
    geciteerd wordt."""
    counts: Counter[str] = Counter()
    prompts: Counter[str] = Counter()
    for cells in rows:
        seen: set[str] = set()
        for cell in cells:
            if cell.tracked:
                counts.update(cell.domains)
                seen.update(cell.domains)
        prompts.update(seen)
    total = sum(counts.values())
    if not total:
        return []
    top = [d for d, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:SOURCES_TOP]]
    if own_domain and own_domain not in top:
        top.append(own_domain)
    return [
        {"domain": d, "share": _pct(counts.get(d, 0), total), "prompts": prompts.get(d, 0), "is_own": d == own_domain}
        for d in top
    ]


# --- concurrenten en onderwerpen (uit de analyse) --------------------------------------------

OWN_KEY = "__klant__"


class _BrandIndex:
    """Samenvoegsleutels van de merken uit de analyse: het domein, anders `naam:<name_key>`; de
    klant is altijd `OWN_KEY`. Een merk zonder domein krijgt het domein dat in andere antwoorden
    het vaakst bij dezelfde naam staat. `name(key)` is de vaakst gebruikte schrijfwijze."""

    def __init__(self, cells: list[_Cell], *, brand: str, own_domain: str):
        self.brand, self.own_domain = brand, own_domain
        by_name: dict[str, Counter[str]] = {}
        for cell in cells:
            for item in cell.brands:
                domain = self._domain(item)
                if domain and domain != own_domain and not self._is_own(item):
                    by_name.setdefault(name_key(item.get("name")), Counter())[domain] += 1
        self.name_domain = {
            key: sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
            for key, counts in by_name.items() if key
        }
        self.names: dict[str, Counter[str]] = {}
        for cell in cells:
            for key, item in self.cell_keys(cell):
                self.names.setdefault(key, Counter())[" ".join(str(item.get("name")).split())] += 1

    @staticmethod
    def _domain(item: dict[str, Any]) -> str | None:
        return brand_domain(item.get("domain")) or brand_domain(item.get("name"))

    def _is_own(self, item: dict[str, Any]) -> bool:
        return bool(item.get("is_client")) or is_client_brand(item.get("name"), item.get("domain"), brand=self.brand,
                                                              own_domain=self.own_domain)

    def key(self, item: dict[str, Any]) -> str | None:
        if self._is_own(item):
            return OWN_KEY
        domain = self._domain(item) or self.name_domain.get(name_key(item.get("name")))
        if domain:
            return OWN_KEY if domain == self.own_domain else domain
        key = name_key(item.get("name"))
        return f"naam:{key}" if key else None

    def cell_keys(self, cell: _Cell) -> list[tuple[str, dict[str, Any]]]:
        """(sleutel, merk) per genoemd merk in de cel, elk merk één keer, in de volgorde van het antwoord."""
        out: list[tuple[str, dict[str, Any]]] = []
        seen: set[str] = set()
        for item in cell.brands:
            key = self.key(item)
            if key and key not in seen:
                seen.add(key)
                out.append((key, item))
        return out

    def name(self, key: str) -> str:
        if key == OWN_KEY:
            return self.brand or self.own_domain
        counts = self.names.get(key)
        return counts.most_common(1)[0][0] if counts else key.removeprefix("naam:")

    def domain(self, key: str) -> str | None:
        if key == OWN_KEY:
            return self.own_domain or None
        return None if key.startswith("naam:") else key


def _top_texts(counts: Counter[str], originals: dict[str, str], limit: int) -> list[str]:
    """De vaakste teksten; bij gelijke stand de eerst geziene (de beste plek in de volgorde van de cellen)."""
    ordered = sorted(counts.items(), key=lambda kv: -kv[1])
    return [originals[key] for key, _ in ordered[:limit]]


@dataclass
class _BrandStats:
    cells: list[_Cell] = field(default_factory=list)
    positions: list[int] = field(default_factory=list)
    sentiments: Counter[str] = field(default_factory=Counter)
    descriptions: Counter[str] = field(default_factory=Counter)
    originals: dict[str, str] = field(default_factory=dict)

    def describe(self, text: Any) -> None:
        value = " ".join(str(text or "").split()).strip(" .")
        if value:
            self.descriptions[value.casefold()] += 1
            self.originals.setdefault(value.casefold(), value)


def _order(row: dict[str, Any]) -> tuple[Any, ...]:
    position = row["avg_position"] if row["avg_position"] is not None else math.inf
    return (-row["mentioned"], position, row["name"].casefold())


def _competitors(
    cells: list[_Cell], index: _BrandIndex, *, brand: str, own_domain: str, google: set[str] | None,
) -> tuple[list[dict[str, Any]], str | None]:
    """(`competitors`, `competitors_note`): de `COMPETITORS_TOP` vaakst genoemde merken plus de
    klant, en de Opvallend-zin. Leeg zonder analyse."""
    analyzed = [c for c in cells if c.analysis is not None]
    if not analyzed:
        return [], None
    stats: dict[str, _BrandStats] = {OWN_KEY: _BrandStats()}
    for cell in analyzed:
        for key, item in index.cell_keys(cell):
            stat = stats.setdefault(key, _BrandStats())
            stat.describe(item.get("description"))
            if key == OWN_KEY:
                continue  # telling, positie en sentiment van de klant komen uit `client`
            stat.cells.append(cell)
            position = _int(item.get("position"))
            if position is not None:
                stat.positions.append(position)
            if item.get("sentiment") in SENTIMENTS:
                stat.sentiments[item["sentiment"]] += 1
        if cell.client_mentioned:
            own = stats[OWN_KEY]
            own.cells.append(cell)
            if cell.client_position is not None:
                own.positions.append(cell.client_position)
            if cell.client_sentiment:
                own.sentiments[cell.client_sentiment] += 1

    rows: dict[str, dict[str, Any]] = {}
    for key, stat in stats.items():
        domain = index.domain(key)
        rows[key] = {
            "name": index.name(key),
            "domain": domain,
            "is_own": key == OWN_KEY,
            "mentioned": len(stat.cells),
            "mentioned_pct": _pct(len(stat.cells), len(analyzed)),
            "avg_position": _mean(stat.positions),
            "sentiment": _most(stat.sentiments),
            "descriptions": _top_texts(stat.descriptions, stat.originals, 2),
            "in_google_top10": None if google is None or not domain else domain in google,
        }
    others = sorted((k for k, r in rows.items() if k != OWN_KEY and r["mentioned"]), key=lambda k: _order(rows[k]))
    shown = sorted([rows[k] for k in others[:COMPETITORS_TOP]] + [rows[OWN_KEY]], key=_order)
    return shown, _note(others, rows, stats, brand)


def _note(others: list[str], rows: dict[str, dict[str, Any]], stats: dict[str, _BrandStats], brand: str) -> str | None:
    """Opvallend: het vaakst genoemde merk dat niet in de Google top 10 staat, met de domeinen die
    AI in die antwoorden citeert. None als er zo'n merk niet is (of het overzicht ontbreekt)."""
    key = next((k for k in others if rows[k]["in_google_top10"] is False), None)
    if key is None:
        return None
    row = rows[key]
    cited = Counter(d for cell in stats[key].cells for d in cell.domains)
    top = [d for d, _ in sorted(cited.items(), key=lambda kv: (-kv[1], kv[0]))[:NOTE_DOMAINS]]
    pct = f"{round(row['mentioned_pct'] or 0)}%"
    text = (f"{row['name']} wordt in {pct} van de AI-antwoorden genoemd, maar staat niet in de Google top 10 "
            f"voor de zoekwoorden van {brand or 'de klant'}")
    return f"{text}; in die antwoorden citeert AI vooral {join_nl(top)}." if top else f"{text}."


def _named_brands(cells: list[_Cell], index: _BrandIndex) -> list[str]:
    """De merken (zonder de klant) die AI in deze cellen het vaakst noemt, hooguit `SUMMARY_BRANDS`."""
    counts: Counter[str] = Counter()
    first: dict[str, int] = {}
    for cell in cells:
        for key, item in index.cell_keys(cell):
            if key != OWN_KEY:
                counts[key] += 1
                first[key] = min(first.get(key, 999), _int(item.get("position")) or 999)
    ordered = sorted(counts, key=lambda k: (-counts[k], first[k], index.name(k).casefold()))
    return [index.name(k) for k in ordered[:SUMMARY_BRANDS]]


def _topics(rows: list[tuple[dict[str, Any], list[_Cell]]], topics: dict[str, Any], index: _BrandIndex) -> list[dict[str, Any]]:
    """Per onderwerp: aantal vragen, zichtbaarheid van de klant (% genoemde cellen, zoals PRT),
    gemiddelde positie en sentiment van de klant en het vaakst genoemde merk (de klant telt mee).
    Leeg als geen enkele prompt een onderwerp heeft. "Overig" staat onderaan."""
    if not topics:
        return []
    groups: dict[str, list[list[_Cell]]] = {}
    for prompt, cells in rows:
        tracked = [c for c in cells if c.tracked]
        if tracked:
            topic = " ".join(str(topics.get(str(_int(prompt.get("prompt_id")))) or "").split()) or TOPIC_OTHER
            groups.setdefault(topic, []).append(tracked)
    out = []
    for topic, per_prompt in groups.items():
        cells = [c for tracked in per_prompt for c in tracked]
        analyzed = [c for c in cells if c.analysis is not None]
        counts: Counter[str] = Counter()
        for cell in analyzed:
            keys = {key for key, _ in index.cell_keys(cell)}
            if cell.client_mentioned:
                keys.add(OWN_KEY)
            counts.update(keys)
        strongest = sorted(counts.items(), key=lambda kv: (-kv[1], index.name(kv[0]).casefold()))
        out.append({
            "topic": topic,
            "prompts": len(per_prompt),
            "visibility": _pct(sum(1 for c in cells if c.mentioned), len(cells)),
            "avg_position": _mean([c.client_position for c in analyzed if c.client_position is not None]),
            "sentiment": _most(Counter(c.client_sentiment for c in analyzed if c.client_sentiment)),
            "strongest_brand": index.name(strongest[0][0]) if strongest else None,
            "strongest_is_own": bool(strongest) and strongest[0][0] == OWN_KEY,
        })
    return sorted(out, key=lambda t: (t["topic"] == TOPIC_OTHER, -t["prompts"], t["topic"].casefold()))


# --- dagreeks --------------------------------------------------------------------------------


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def hours_ago(records: Any) -> list[float]:
    """`last_updated_hours_ago` van de PRT-records van één prompt (hoe oud de laatste meting is)."""
    values = (_number(r.get("last_updated_hours_ago")) for r in records or [] if isinstance(r, dict))
    return [v for v in values if v is not None and v >= 0]


def _parse_iso(value: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def measured_day(fetched_at: str, measured_hours_ago: float | None = None) -> date:
    """De dag (Europe/Amsterdam) van de laatste PRT-meting: het ophaalmoment min de leeftijd van
    de records. Zonder leeftijd de dag van het ophalen."""
    moment = _parse_iso(fetched_at) or datetime.now(timezone.utc)
    if measured_hours_ago:
        moment -= timedelta(hours=measured_hours_ago)
    return moment.astimezone(_TZ).date()


def _daily(prompts: list[dict[str, Any]], last_day: date, tracked_month_ago: bool) -> list[dict[str, Any]]:
    """Gemiddelde `trend`-waarde per dag over de gevolgde prompts, als `{date, value}` (oud → nieuw).

    Wat de PRT-data laat zien (gemeten 2026-12-03, 4 sites, 68 prompts):
    - De laatste waarde is de meting van de dag van de records: bij 37 van de 39 prompts die nu
      zichtbaar zijn is hij gelijk aan de huidige `visibility`, en `last_updated_hours_ago` was
      6–10 uur om 11:04 (de meting van die nacht). De dag rekenen we daarom terug vanaf het
      ophaalmoment min die leeftijd (`measured_day`); meestal vandaag, vóór de nachtelijke meting
      gisteren.
    - Dagen met 0% laat PRT weg: er staat nergens een 0 in `trend`, iexist.nl (al weken 0%) heeft
      een lege lijst, en prompts met nu 0% hebben wél oudere waarden. Alleen een prompt met een
      volledige lijst (zo lang als de langste, het venster) is dus per dag uit te lijnen.

    Daarom: een volledige lijst telt per dag mee; een kortere lijst (dagen met 0% weggevallen, op
    onbekende plekken) telt elke dag mee met zijn gemiddelde over het venster (som / venster), en
    een lege lijst met 0. Het niveau klopt zo, alleen de dag-tot-dag-spreiding van die kortere
    prompts valt weg. Wordt geen enkele prompt elke dag gezien, dan is het venster 31 dagen als
    de prompts al een maand gevolgd worden.
    """
    trends = [[n for n in (_number(v) for v in p.get("trend") or []) if n is not None] for p in prompts]
    if not trends:
        return []
    window = max(len(t) for t in trends) or (TREND_WINDOW if tracked_month_ago else 0)
    if not window:
        return []
    totals = [0.0] * window
    for trend in trends:
        if len(trend) >= window:
            for index, value in enumerate(trend[-window:]):
                totals[index] += value
        else:
            average = sum(trend) / window
            totals = [total + average for total in totals]
    return [
        {"date": (last_day - timedelta(days=window - 1 - index)).isoformat(), "value": round(total / len(trends), 1)}
        for index, total in enumerate(totals)
    ]


def _clean_daily(rows: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        value = _number(row.get("value"))
        try:
            day = date.fromisoformat(str(row.get("date")))
        except ValueError:
            continue
        if value is not None:
            out.append({"date": day.isoformat(), "value": value})
    return out


def merge_daily(old: Any, new: Any, limit: int = DAILY_LIMIT) -> list[dict[str, Any]]:
    """Twee dagreeksen samenvoegen per datum (de nieuwe wint). Oud → nieuw, hooguit `limit` dagen."""
    by_date = {row["date"]: row for row in _clean_daily(old)}
    by_date.update({row["date"]: row for row in _clean_daily(new)})
    return [by_date[d] for d in sorted(by_date)][-limit:]


# --- tijdlijn en betrouwbaarheid -------------------------------------------------------------


def _week_of(day: date) -> tuple[str, str]:
    """("2026-W49", "wk 49") volgens ISO-weken."""
    year, week, _ = day.isocalendar()
    return f"{year}-W{week:02d}", f"wk {week}"


def _by_week(days: list[date]) -> dict[str, list[int]]:
    """Per ISO-week (in volgorde) de indexen van de dagen."""
    weeks: dict[str, list[int]] = {}
    for index, day in enumerate(days):
        weeks.setdefault(_week_of(day)[0], []).append(index)
    return weeks


def _recent(daily: list[dict[str, Any]]) -> list[float]:
    """De dagwaarden van de laatste `MARGIN_DAYS` dagen (gerekend vanaf de laatste meting)."""
    if not daily:
        return []
    last = date.fromisoformat(daily[-1]["date"])
    return [row["value"] for row in daily if (last - date.fromisoformat(row["date"])).days < MARGIN_DAYS]


def _spread(daily: list[dict[str, Any]]) -> float | None:
    """Standaardafwijking van de dagwaarden in de laatste `MARGIN_DAYS` dagen; None als daarin
    minder dan `MIN_RELIABLE_DAYS` dagen gemeten zijn."""
    recent = _recent(daily)
    return statistics.stdev(recent) if len(recent) >= MIN_RELIABLE_DAYS else None


def _margin(spread: float, days: int = DAYS_PER_WEEK) -> float:
    """95%-marge van een gemiddelde over `days` dagen, in procentpunten."""
    return Z_95 * spread / math.sqrt(days)


def _mentioned_weeks(daily: list[dict[str, Any]], spread: float | None) -> list[dict[str, Any]]:
    """Per ISO-week (hooguit `TIMELINE_WEEKS`) het gemiddelde van de dagwaarden, met de band
    ± de 95%-marge van dat weekgemiddelde (breder bij een week met minder gemeten dagen)."""
    days = [date.fromisoformat(row["date"]) for row in daily]
    out: list[dict[str, Any]] = []
    for week, indexes in list(_by_week(days).items())[-TIMELINE_WEEKS:]:
        value = sum(daily[i]["value"] for i in indexes) / len(indexes)
        margin = _margin(spread, len(indexes)) if spread is not None else None
        out.append({
            "week": week,
            "label": _week_of(days[indexes[0]])[1],
            "days": len(indexes),
            "value": round(value, 1),
            "low": round(max(0.0, value - margin), 1) if margin is not None else None,
            "high": round(min(100.0, value + margin), 1) if margin is not None else None,
        })
    return out


def _runs_with(history: Any, entry: dict[str, Any] | None) -> list[dict[str, Any]]:
    rows = history_runs(history)
    if entry is not None:
        rows = [r for r in rows if r.get("date") != entry["date"]] + [entry]
    return sorted(rows, key=lambda r: str(r.get("date")))


def _run_share(run: dict[str, Any], domain: str, own_domain: str) -> float | None:
    """Aandeel van `domain` in één regel van `history`. Oudere regels hebben geen `sov`; daar is
    alleen het aandeel van de klant bekend (`share_of_voice`)."""
    sov = run.get("sov")
    if isinstance(sov, dict):
        return _number(sov.get(domain))
    return _number(run.get("share_of_voice")) if domain == own_domain else None


def _sov_timeline(
    runs: list[dict[str, Any]], sources: list[dict[str, Any]], own_domain: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(`sov_lines`, `sov_weeks`): de klant en de `SOV_COMPETITOR_LINES` sterkste concurrenten
    uit de laatste meting, per ISO-week de laatste regel van die week (hooguit `TIMELINE_WEEKS`)."""
    if not sources:
        return [], []
    competitors = [s for s in sources if not s["is_own"]][:SOV_COMPETITOR_LINES]
    own = next((s for s in sources if s["is_own"]), None)
    lines = [{"domain": own_domain, "is_own": True, "latest": own["share"] if own else None}] if own_domain else []
    lines += [{"domain": s["domain"], "is_own": False, "latest": s["share"]} for s in competitors]
    last_per_week: dict[str, dict[str, Any]] = {}
    for run in runs:
        try:
            day = date.fromisoformat(str(run.get("date")))
        except ValueError:
            continue
        last_per_week[_week_of(day)[0]] = run  # runs staan oud → nieuw: de laatste wint
    weeks = []
    for week, run in list(last_per_week.items())[-TIMELINE_WEEKS:]:
        day = date.fromisoformat(str(run["date"]))
        weeks.append({
            "week": week,
            "label": _week_of(day)[1],
            "date": day.isoformat(),
            "values": [_run_share(run, line["domain"], own_domain) for line in lines],
        })
    return lines, weeks


def _fmt_points(value: float, signed: bool = False) -> str:
    """1.6 → "1,6"; met `signed` 0.4 → "+0,4" en -0.4 → "−0,4"."""
    text = f"{abs(value):.1f}".replace(".", ",")
    if not signed or text == "0,0":
        return text
    return f"{'+' if value > 0 else '−'}{text}"


def _mean_between(daily: list[dict[str, Any]], start: date, end: date) -> float | None:
    """Gemiddelde van de dagwaarden met start ≤ datum ≤ end."""
    values = [row["value"] for row in daily if start <= date.fromisoformat(row["date"]) <= end]
    return sum(values) / len(values) if values else None


# Openbaar voor het maandrapport (genoemd-% per week).
mean_between = _mean_between


def _verdict(diff: float, margin: float) -> str:
    """`margin` is de marge van één weekgemiddelde; het verschil van twee onafhankelijke
    weekgemiddelden heeft een marge van √2 × die marge."""
    if abs(diff) <= margin * math.sqrt(2):
        return "valt binnen de marge: geen echte verandering"
    return f"valt buiten de marge: een echte {'stijging' if diff > 0 else 'daling'}"


def _reading(daily: list[dict[str, Any]], margin: float) -> str:
    """De leeszin: vorige week en de hele periode (eerste vs laatste 7 dagen van de tijdlijn)."""
    last = date.fromisoformat(daily[-1]["date"])
    week = timedelta(days=DAYS_PER_WEEK)
    now = _mean_between(daily, last - week + timedelta(days=1), last)
    before = _mean_between(daily, last - 2 * week + timedelta(days=1), last - week)
    parts: list[str] = []
    if now is not None and before is not None:
        diff = round(now - before, 1)
        parts.append(f"{_fmt_points(diff, signed=True)} punt t.o.v. vorige week {_verdict(diff, margin)}.")
    # De tijdlijn begint bij de eerste getoonde week.
    first_week_start = last - timedelta(days=last.weekday()) - timedelta(weeks=TIMELINE_WEEKS - 1)
    first = max(date.fromisoformat(daily[0]["date"]), first_week_start)
    if now is not None and (last - first).days + 1 >= 3 * DAYS_PER_WEEK:
        start = _mean_between(daily, first, first + week - timedelta(days=1))
        if start is not None:
            diff = round(now - start, 1)
            parts.append(f"Sinds {_week_of(first)[1]}: {_fmt_points(diff, signed=True)} punt, dat "
                         f"{_verdict(diff, margin)}.")
    return " ".join(parts) or "Nog geen vergelijking met vorige week mogelijk."


def _settings(prompts: list[dict[str, Any]]) -> str | None:
    """"Nederland · Nederlands" uit `location` en `lang` van de prompts (uniek, in volgorde)."""
    seen: list[str] = []
    for prompt in prompts:
        location = str(prompt.get("location") or "").strip()
        lang = str(prompt.get("lang") or "").strip()
        parts = [LOCATION_LABELS.get(location.lower(), location), LANG_LABELS.get(lang.lower(), lang)]
        text = " · ".join(part for part in parts if part)
        if text and text not in seen:
            seen.append(text)
    return ", ".join(seen) or None


def _reliability(
    daily: list[dict[str, Any]], spread: float | None, prompts: list[dict[str, Any]], platforms: int, cells: int,
) -> tuple[dict[str, Any] | None, str | None]:
    """(`reliability`, `reliability_message`): steekproef, meetmarge, instellingen en leeszin; bij
    minder dan `MIN_RELIABLE_DAYS` dagen gegevens None met een melding."""
    if spread is None:
        days = len(_recent(daily))
        needed = f"Nog te weinig gegevens voor een meetmarge: daarvoor zijn {MIN_RELIABLE_DAYS} dagen metingen nodig"
        if not days:
            return None, (f"{needed}. ProRankTracker heeft nog geen dagcijfers: dagen waarop de klant op geen enkel "
                          "platform genoemd wordt, geeft PRT niet door.")
        counted = f"er {'is' if days == 1 else 'zijn'} {days} {'dag' if days == 1 else 'dagen'} gemeten"
        return None, f"{needed} en {counted}."
    margin = round(_margin(spread), 1)
    return {
        "days": len(daily),
        "sample": {"prompts": len(prompts), "platforms": platforms, "cells": cells,
                   "per_week": cells * DAYS_PER_WEEK},
        "margin": margin,
        "settings": _settings(prompts),
        "reading": _reading(daily, margin),
    }, None


# --- ingangen --------------------------------------------------------------------------------


def empty_data(
    state: str, message: str | None = None, *, brand: str = "", own_domain: str = "",
    quota: dict[str, int] | None = None, url: str | None = None, fetched_at: str | None = None,
) -> dict[str, Any]:
    """`data` zonder cijfers (not_configured, not_tracked of error)."""
    return {
        "state": state,
        "message": message or STATE_MESSAGES.get(state),
        "fetched_at": fetched_at or _now_iso(),
        "url": url,
        "brand": brand,
        "own_domain": own_domain,
        "quota": quota,
        "platforms_tracked": [],
        "kpis": None,
        "platforms": [],
        "prompts": [],
        "sources": [],
        "daily": [],
        "timeline": None,
        "reliability": None,
        "reliability_message": None,
        "competitors": [],
        "competitors_note": None,
        "topics": [],
        "analysis_state": None,
        "analysis_message": None,
        # Advies (AI): gevuld door de taak (`services/advice.py`), niet door `build_data`.
        "advice": None,
        "advice_state": None,
        "advice_message": None,
    }


def build_data(
    snapshot: dict[str, Any], details: dict[int, list[dict[str, Any]]], *, brand: str, own_domain: str,
    quota: dict[str, int] | None = None, fetched_at: str | None = None, history: Any = None,
    measured_hours_ago: float | None = None, analysis: Any = None, google_top10: set[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """(`data`, `answers`) uit de snapshot (`build_snapshot`) en de records per prompt
    (`prompt_id` → `parse_records`). `answers` is `{"<prompt_id>": PromptDetail}`.

    `history` is de opgeslagen `history` van de klant (oude lijstvorm mag ook): de dagreeks
    daaruit wordt aangevuld met `trend` van deze meting, en de regels geven de tab Share of voice.
    `measured_hours_ago` is de leeftijd van de PRT-records (`hours_ago`), voor de datum van de
    laatste trendwaarde (`measured_day`).

    `analysis` is de opgeslagen Claude-analyse (`services/analyze.py`: `answers`, `topics`, `state`,
    `message`); zonder analyse zijn concurrenten en onderwerpen leeg en komen positie en de regel bij
    een prompt uit PRT. `google_top10` (`google_top10_domains`) zijn de domeinen in de Google top 10;
    None = onbekend."""
    fetched_at = fetched_at or _now_iso()
    analysis = _dict(analysis)
    cache = _dict(analysis.get("answers"))
    prompts: list[dict[str, Any]] = []
    answers: dict[str, Any] = {}
    all_cells: list[_Cell] = []
    per_platform: dict[str, list[_Cell]] = {p: [] for p in DETAIL_ORDER}
    rows: list[tuple[dict[str, Any], list[_Cell]]] = []

    for prompt in snapshot.get("prompts") or []:
        prompt_id = _int(_dict(prompt).get("prompt_id"))
        if prompt_id is None:
            continue
        cells = _cells(prompt, details.get(prompt_id), cache)
        rows.append((prompt, cells))
        for cell in cells:
            if cell.tracked:
                all_cells.append(cell)
                per_platform[cell.platform].append(cell)
        answers[str(prompt_id)] = {
            "prompt_id": prompt_id,
            "prompt": str(prompt.get("prompt") or ""),
            "fetched_at": fetched_at,
            "platforms": [_answer_platform(c) for c in cells if c.tracked],
        }

    tracked_platforms = [p for p in DETAIL_ORDER if per_platform[p]]
    tracked_prompts = [prompt for prompt, cells in rows if any(c.tracked for c in cells)]
    index = _BrandIndex(all_cells, brand=brand, own_domain=own_domain)
    for prompt, cells in rows:
        by_key = {c.platform: c for c in cells}
        analyzed = [c for c in cells if c.tracked and c.analysis is not None]
        prompts.append({
            "prompt_id": _int(prompt.get("prompt_id")),
            "prompt": str(prompt.get("prompt") or ""),
            "location": prompt.get("location") or None,
            "lang": prompt.get("lang") or None,
            "badge": _badge(cells),
            "summary": _summary(cells, own_domain, _named_brands(analyzed, index) if analyzed else None),
            "platforms": [
                {
                    "key": p,
                    "tracked": by_key[p].tracked,
                    "mentioned": by_key[p].tracked and by_key[p].mentioned,
                    "cited": by_key[p].tracked and by_key[p].cited,
                    "rank": by_key[p].rank if by_key[p].tracked else None,
                }
                for p in tracked_platforms
            ],
        })

    data = empty_data("ok", brand=brand, own_domain=own_domain, quota=quota, url=snapshot.get("url"),
                      fetched_at=fetched_at)
    data.update(
        message=None,
        platforms_tracked=[{"key": p, "label": PLATFORM_LABELS[p]} for p in tracked_platforms],
        kpis=_kpis(all_cells, own_domain),
        platforms=[_platform_row(p, per_platform[p], own_domain) for p in tracked_platforms],
        prompts=prompts,
    )

    sources = _sources([cells for _, cells in rows], own_domain)
    last_day = measured_day(fetched_at, measured_hours_ago)
    month_ago = any(c.measured_month_ago for c in all_cells)
    daily = merge_daily(history_daily(history), _daily(tracked_prompts, last_day, month_ago))
    spread = _spread(daily)
    runs = _runs_with(history, history_entry({**data, "sources": sources}))
    sov_lines, sov_weeks = _sov_timeline(runs, sources, own_domain)
    reliability, reliability_message = _reliability(daily, spread, tracked_prompts, len(tracked_platforms),
                                                    len(all_cells))
    data.update(
        sources=sources,
        daily=daily,
        timeline={
            "mentioned_weeks": _mentioned_weeks(daily, spread),
            "sov_lines": sov_lines,
            "sov_weeks": sov_weeks,
        },
        reliability=reliability,
        reliability_message=reliability_message,
    )
    competitors, note = _competitors(all_cells, index, brand=brand, own_domain=own_domain, google=google_top10)
    state = analysis.get("state") if analysis.get("state") in ANALYSIS_STATES else None
    data.update(
        competitors=competitors,
        competitors_note=note,
        topics=_topics(rows, _dict(analysis.get("topics")), index),
        analysis_state=state,
        analysis_message=(str(analysis.get("message") or "") or None) if state else None,
    )
    return data, answers


def history_entry(data: dict[str, Any]) -> dict[str, Any] | None:
    """Kleine regel voor `history` (alleen bij state ok), met `sov`: het aandeel van de top 5
    geciteerde domeinen plus het eigen domein (alleen als `data` bronnen heeft)."""
    if not isinstance(data, dict) or data.get("state") != "ok" or not isinstance(data.get("kpis"), dict):
        return None
    kpis = data["kpis"]
    fetched_at = str(data.get("fetched_at") or _now_iso())
    entry: dict[str, Any] = {
        "date": fetched_at[:10],
        "fetched_at": fetched_at,
        "prompts": len(data.get("prompts") or []),
        "mentioned": kpis["mentioned"]["count"],
        "cited": kpis["cited"]["count"],
        "total": kpis["mentioned"]["total"],
        "share_of_voice": kpis["share_of_voice"]["value"],
        "avg_position": kpis["avg_position"]["value"],
        "platforms": {
            row["key"]: {"mentioned": row["mentioned"], "cited": row["cited"], "total": row["total"]}
            for row in data.get("platforms") or []
        },
    }
    sources = [s for s in data.get("sources") or [] if isinstance(s, dict) and s.get("domain")]
    if sources:
        # Aandeel van de top 5 geciteerde domeinen plus het eigen domein (voor de tab Share of voice).
        entry["sov"] = {s["domain"]: s["share"] for s in sources[:SOV_TOP] if s.get("share") is not None}
        own = next((s for s in sources if s.get("is_own")), None)
        if own is not None and own.get("share") is not None:
            entry["sov"][own["domain"]] = own["share"]
    return entry


def history_runs(history: Any) -> list[dict[str, Any]]:
    """De regels per run uit `history`: `{"runs": [...], "daily": [...]}`, of de oude vorm (een lijst)."""
    rows = history.get("runs") if isinstance(history, dict) else history
    return [r for r in rows if isinstance(r, dict) and r.get("date")] if isinstance(rows, list) else []


def history_daily(history: Any) -> list[dict[str, Any]]:
    """De doorlopende dagreeks uit `history` (leeg bij de oude lijstvorm)."""
    return _clean_daily(history.get("daily")) if isinstance(history, dict) else []


def merge_history(
    history: Any, entry: dict[str, Any] | None, daily: Any = None, limit: int = HISTORY_LIMIT,
) -> dict[str, list[dict[str, Any]]]:
    """Nieuwe `history`: `runs` met `entry` erbij (een regel van dezelfde dag wordt vervangen; oud →
    nieuw, hooguit `limit`) en `daily` samengevoegd met `daily` (`merge_daily`). Leest ook de oude
    vorm (alleen een lijst met regels)."""
    rows = _runs_with(history, entry)
    return {"runs": rows[-limit:], "daily": merge_daily(history_daily(history), daily)}
