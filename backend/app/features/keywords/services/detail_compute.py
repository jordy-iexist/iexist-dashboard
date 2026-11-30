"""Rekenregels van Zoekwoorden › Zoekwoorddetail, zonder AI en zonder netwerk.

- `history_points`, `yoy_pct`, `season`: de maandhistorie uit `keywords_overview`
  (`volume_monthly_history`), de verandering ten opzichte van vorig jaar en de piekmaanden met
  de maand waarin je uiterlijk publiceert.
- `kd_label`, `cpc_label`, `intents`: labels bij de cijfers.
- `metrics`: de vier KPI's uit de overview-rij (CPC van dollarcent naar euro).
- `top10`, `serp_info`, `median`: de SERP (via `client.organic_rows`, `ai_overview_sources`,
  `people_also_ask`, `ads_and_local_pack` en `pipeline.serp_facts`), de AI Overview-telling
  tegen de top 5 en de medianen zonder eigen site en vergelijkingssites.
"""
from __future__ import annotations

from statistics import median as _stat_median
from typing import Any, Iterable, Mapping

from app.features.competitor_analysis.services import pipeline
from app.features.competitor_analysis.services.comparison import MIN_MEDIAN_VALUES
from app.features.customers.rankings import host_of, keyword_key
from app.features.keywords.detail_schemas import (
    AI_TOP_N,
    HISTORY_MONTHS,
    INTENT_PRIORITY,
    MANY_ADS,
    MAX_PEAK_MONTHS,
    PEAK_FACTOR,
    PUBLISH_LEAD_MONTHS,
    TOP_N,
    AiOverviewSourceRef,
    HistoryPoint,
    Median,
    Metrics,
    Season,
    SerpInfo,
    TopResult,
)
from app.services.ahrefs import client as ahrefs

# KD-schaal van Ahrefs: bovengrens (inclusief) per label.
KD_LABELS: tuple[tuple[int, str], ...] = (
    (10, "heel makkelijk"),
    (30, "makkelijk"),
    (50, "gemiddeld"),
    (70, "moeilijk"),
)
KD_LABEL_MAX = "zeer moeilijk"


def _int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError, OverflowError):
        return None


def _float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _text(value: Any) -> str | None:
    text = " ".join(str(value).split()) if value is not None else ""
    return text or None


# --- maandhistorie ---------------------------------------------------------------------------

_DATE_KEYS = ("date", "month", "year_month", "period")
_VOLUME_KEYS = ("volume", "searches", "value", "volume_monthly")


def _month_of(item: Mapping[str, Any]) -> str | None:
    """"2025-01" uit "2025-01-01", "2025-01-01T00:00:00Z" of "2025-01"; anders None."""
    for key in _DATE_KEYS:
        text = str(item.get(key) or "").strip()
        if len(text) >= 7 and text[4] == "-" and text[:4].isdigit() and text[5:7].isdigit():
            month = int(text[5:7])
            if 1 <= month <= 12:
                return text[:7]
    year, month = _int(item.get("year")), _int(item.get("month"))
    if year and month and 1 <= month <= 12:
        return f"{year:04d}-{month:02d}"
    return None


def history_points(raw: Any) -> list[HistoryPoint]:
    """`volume_monthly_history` → maanden oud → nieuw, één per maand, hooguit de laatste 24."""
    by_month: dict[str, int | None] = {}
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, Mapping):
            continue
        month = _month_of(item)
        if month is None:
            continue
        volume = next((_int(item.get(k)) for k in _VOLUME_KEYS if item.get(k) is not None), None)
        by_month[month] = volume if volume is None or volume >= 0 else None
    months = sorted(by_month)[-HISTORY_MONTHS:]
    return [HistoryPoint(month=m, volume=by_month[m]) for m in months]


def yoy_pct(history: list[HistoryPoint]) -> float | None:
    """Som van de laatste 12 maanden tegenover de 12 daarvoor, in procenten (1 decimaal).

    None zonder 24 maanden met een waarde, of als de 12 maanden daarvoor samen 0 zijn.
    """
    values = [p.volume for p in history[-24:]]
    if len(values) < 24 or any(v is None for v in values):
        return None
    previous, last = sum(values[:12]), sum(values[12:])
    if previous <= 0:
        return None
    return round((last - previous) / previous * 100, 1)


def _earliest(peaks: list[int]) -> int:
    """De vroegste piek in het seizoen: bij december + januari is dat december."""
    ordered = sorted(peaks)
    if len(ordered) > 1 and 12 in ordered and 1 in ordered:
        return 12
    return ordered[0]


def season(history: list[HistoryPoint]) -> Season:
    """Piekmaanden (1–12): het gemiddelde per kalendermaand minstens `PEAK_FACTOR` × het
    gemiddelde over alle maanden; hooguit `MAX_PEAK_MONTHS` (de hoogste). Publiceren uiterlijk
    `PUBLISH_LEAD_MONTHS` maanden vóór de vroegste piek."""
    per_month: dict[int, list[int]] = {}
    for point in history:
        if point.volume is None:
            continue
        per_month.setdefault(int(point.month[5:7]), []).append(point.volume)
    if len(per_month) < 2:
        return Season()
    averages = {m: sum(v) / len(v) for m, v in per_month.items()}
    overall = sum(averages.values()) / len(averages)
    if overall <= 0:
        return Season()
    peaks = [m for m, avg in averages.items() if avg >= PEAK_FACTOR * overall]
    peaks = sorted(peaks, key=lambda m: (-averages[m], m))[:MAX_PEAK_MONTHS]
    if not peaks:
        return Season()
    publish = (_earliest(peaks) - 1 - PUBLISH_LEAD_MONTHS) % 12 + 1
    return Season(peak_months=sorted(peaks), publish_by_month=publish)


# --- labels ----------------------------------------------------------------------------------


def kd_label(kd: int | None) -> str | None:
    if kd is None:
        return None
    for upper, label in KD_LABELS:
        if kd <= upper:
            return label
    return KD_LABEL_MAX


def cpc_label(ads_top: int | None) -> str | None:
    if ads_top is None:
        return None
    if ads_top >= MANY_ADS:
        return "veel adverteerders"
    if ads_top >= 1:
        return "enkele adverteerders"
    return "geen advertenties"


def intents(raw: Any) -> tuple[str | None, list[str]]:
    """(hoofdintentie, alle ware intenties) uit het Ahrefs-object `intents`."""
    if not isinstance(raw, Mapping):
        return None, []
    true = [str(name) for name, on in raw.items() if on is True]
    primary = next((name for name in INTENT_PRIORITY if name in true), None)
    return primary, true


def metrics(row: Mapping[str, Any] | None, *, ads_top: int | None, usd_eur_rate: float) -> Metrics:
    """De KPI's uit de overview-rij; zonder rij alleen de advertenties."""
    row = row or {}
    kd = _int(row.get("difficulty"))
    cents = _int(row.get("cpc"))
    history = history_points(row.get("volume_monthly_history"))
    return Metrics(
        volume=_int(row.get("volume")),
        volume_yoy_pct=yoy_pct(history),
        kd=kd,
        kd_label=kd_label(kd),
        traffic_potential=_int(row.get("traffic_potential")),
        parent_topic=_text(row.get("parent_topic")),
        cpc_eur=round(cents / 100 * usd_eur_rate, 2) if cents is not None and cents >= 0 else None,
        ads_top=ads_top,
        cpc_label=cpc_label(ads_top),
    )


def overview_row(rows: Iterable[Mapping[str, Any]], keyword: str) -> dict[str, Any] | None:
    """De overview-rij van dit zoekwoord (op `keyword_key`), anders de eerste rij."""
    rows = [dict(r) for r in rows if isinstance(r, Mapping)]
    key = keyword_key(keyword)
    return next((r for r in rows if keyword_key(r.get("keyword")) == key), rows[0] if rows else None)


# --- SERP ------------------------------------------------------------------------------------


def top10(
    result: ahrefs.AhrefsResult,
    *,
    customer_root: str | None,
    words: Mapping[str, int | None] | None = None,
) -> list[TopResult]:
    """De top 10 organische resultaten met paginatype (`gids` erkend), verkeer en woorden.

    `words` is per URL zoals in de SERP (`count_words`); ontbreekt een URL, dan None.
    Vergelijkingssites (`vergelijker`) zijn `is_aggregator`.
    """
    words = words or {}
    out: list[TopResult] = []
    for row in ahrefs.organic_rows(result, TOP_N):
        url = str(row.get("url") or "").strip()
        page_type = pipeline.page_type_from_ahrefs(row.get("page_type"), guides=True) \
            if row.get("page_type") else None
        out.append(TopResult(
            position=int(row["organic_position"]),
            url=url,
            domain=host_of(url) or url,
            title=_text(row.get("title")),
            domain_rating=_float(row.get("domain_rating")),
            url_rating=_float(row.get("url_rating")),
            refdomains=_int(row.get("refdomains")),
            words=words.get(url),
            page_type=page_type,
            traffic=_int(row.get("traffic")),
            is_own=pipeline.on_customer_site(url, customer_root),
            is_aggregator=page_type == "vergelijker",
        ))
    return out


def cites_top(results: list[TopResult], sources: Iterable[str], *, top_n: int = AI_TOP_N) -> int:
    """Hoeveel van de eerste `top_n` resultaten de AI Overview citeert (genormaliseerde URL's)."""
    cited = {pipeline.loose_key(url) for url in sources if url}
    return sum(1 for r in results[:top_n] if r.url and pipeline.loose_key(r.url) in cited)


def serp_info(
    result: ahrefs.AhrefsResult,
    facts: pipeline.SerpFacts,
    results: list[TopResult],
    *,
    customer_root: str | None,
    overview_features: Iterable[str] = (),
) -> SerpInfo:
    """Wat Google toont: AI Overview (en wie hij citeert), vragen, advertenties en local pack.

    De SERP-rijen zijn leidend; de `serp_features` uit de overview vullen aan (bijv. een
    advertentie of local pack die buiten de opgevraagde posities viel).
    """
    features = {str(f) for f in overview_features or []}
    ads, local_pack = ahrefs.ads_and_local_pack(result)
    if ads == 0 and ahrefs.PAID_TOP_TYPE in features:
        ads = 1
    local_pack = local_pack or bool(ahrefs.LOCAL_PACK_TYPES & features)
    sources = [s for s in facts.ai_overview.sources if s.url]
    has_ai = bool(sources) or "ai_overview" in features or "ai_overview" in ahrefs.serp_features(result)
    return SerpInfo(
        date=facts.serp_date,
        ai_overview=has_ai,
        ai_overview_sources=[AiOverviewSourceRef(domain=s.domain or host_of(s.url), url=s.url) for s in sources],
        ai_overview_cites_top5=cites_top(results, [s.url for s in sources]),
        own_cited=any(pipeline.on_customer_site(s.url, customer_root) for s in sources),
        paa_questions=list(facts.paa.questions),
        ads_top=ads,
        local_pack=local_pack,
    )


def _median(values: list[float]) -> float | None:
    if len(values) < MIN_MEDIAN_VALUES:
        return None
    return round(float(_stat_median(values)), 1)


def median(results: list[TopResult]) -> Median:
    """Medianen over de top 10 zonder eigen site en zonder vergelijkingssites; per cijfer pas
    vanaf `MIN_MEDIAN_VALUES` waarden (anders None)."""
    rows = [r for r in results if not r.is_own and not r.is_aggregator]

    def values(name: str) -> list[float]:
        return [float(getattr(r, name)) for r in rows if getattr(r, name) is not None]

    return Median(
        domain_rating=_median(values("domain_rating")),
        url_rating=_median(values("url_rating")),
        refdomains=_median(values("refdomains")),
        words=_median(values("words")),
        count=len(rows),
    )
