"""Posities & klikken voor het maandrapport (`schemas.Positions` en `clicks_trend`).

Bron van de posities, per rapport:
1. ProRankTracker, als `periods.prt_window_open` geldt (PRT kent alleen "nu"): per zoekwoord
   (`rankings.keyword_key`) de beste `rank` en `monthagorank`, de URL uit `matchedurl` van de
   beste rij en het hoogste `localmonthlysearches`. Top 100.
2. Anders (of als PRT binnen het venster niets oplevert) Monitoring: de geslaagde
   `CompetitorMonitorRun`s die in de maand begonnen (`month_bounds_utc`). De laatste run is de
   eindstand; de vergelijking is de eerste run van de maand, of bij één run de laatste geslaagde
   run daarvóór. Alleen zoekwoorden die in beide runs voorkomen krijgen een vergelijking.
   Monitoring ziet alleen de top 10: `position = None` betekent "niet in de top 10".
3. Geen van beide: `out_of_window` (buiten het venster) of de toestand van PRT, met een uitleg.

Klikken per zoekwoord komen altijd uit Search Console (`dimensions=("query",)`) over de periode
van de maand en de vergelijkingsperiode (`periods.gsc_spans`), gekoppeld op `keyword_key`.
`clicks_trend` is één aanroep per dag over 6 maanden, per maand opgeteld; een maand zonder rijen
is onbekend (None), geen 0.

Gooit geen fouten van ProRankTracker of Search Console; onverwachte fouten vangt `collect` af.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import CompetitorMonitorRun, CustomerWebsite
from app.features.competitor_monitor.services.history import stored_serps
from app.features.customers import rankings
from app.features.launch_checklist.services.scan_recovery import as_utc
from app.features.monthly_report.schemas import (
    MAX_KEYWORD_ROWS,
    KeywordRow,
    MonthPoint,
    PositionCounts,
    Positions,
)
from app.features.monthly_report.services.gsc_source import gsc_failed
from app.features.monthly_report.services.periods import (
    first_day,
    gsc_spans,
    last_day,
    month_bounds_utc,
    prt_window_open,
    shift_month,
    today_local,
)
from app.services.search_console import client as gsc
from app.services.search_console.client import SearchConsoleServiceError

logger = logging.getLogger(__name__)

PRT_MAX_POSITION = 100
MONITOR_MAX_POSITION = 10
TREND_MONTHS = 6
QUERY_ROW_LIMIT = 5000
# Ruim genoeg voor 6 maanden aan dagen.
TREND_ROW_LIMIT = 500
# PRT-waarden die "toen niet gemeten" betekenen (anders dan "NTH": niet in de top 100).
_NOT_MEASURED = {"", "nodata", "none", "null", "-"}

MESSAGES: dict[str, str] = {
    "out_of_window": "ProRankTracker toont alleen de stand van nu en het rapport is later dan 7 dagen na de "
                     "maand gemaakt; Monitoring had in deze maand geen geslaagde controle.",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _measured(raw: Any) -> bool:
    return raw is not None and str(raw).strip().lower() not in _NOT_MEASURED


def _status(position: int | None, previous: int | None, compared: bool) -> str:
    if not compared:
        return "unknown"
    if position is not None and previous is not None:
        return "up" if position < previous else "down" if position > previous else "same"
    if position is not None:
        return "new"
    if previous is not None:
        return "lost"
    return "same"


def _row(keyword: str, position: int | None, previous: int | None, compared: bool, **extra: Any) -> KeywordRow:
    return KeywordRow(keyword=keyword, position=position, previous=previous,
                      status=_status(position, previous, compared), **extra)


def counts_of(rows: list[KeywordRow]) -> PositionCounts:
    return PositionCounts(
        top3=sum(1 for r in rows if r.position is not None and r.position <= 3),
        top10=sum(1 for r in rows if r.position is not None and r.position <= 10),
        improved=sum(1 for r in rows if r.status == "up"),
        declined=sum(1 for r in rows if r.status == "down"),
        new=sum(1 for r in rows if r.status == "new"),
        lost=sum(1 for r in rows if r.status == "lost"),
    )


# --- ProRankTracker --------------------------------------------------------------------------


def prt_keywords(rows: list[dict[str, Any]]) -> list[KeywordRow]:
    """Eén rij per zoekwoord (puur): beste positie nu en een maand eerder, URL van de beste rij,
    hoogste volume. Zonder enig `monthagorank`-veld geen vergelijking."""
    by_key: dict[str, dict[str, Any]] = {}
    for raw in rows:
        key = rankings.keyword_key(raw.get("name"))
        if not key:
            continue
        item = by_key.setdefault(key, {"keyword": " ".join(str(raw.get("name")).split()), "position": None,
                                       "previous": None, "compared": False, "url": None, "volume": None})
        rank = rankings.position(raw.get("rank"))
        if rank is not None and (item["position"] is None or rank < item["position"]):
            item["position"] = rank
            item["url"] = str(raw.get("matchedurl") or "").strip() or None
        month_ago = rankings.position(raw.get("monthagorank"))
        if month_ago is not None and (item["previous"] is None or month_ago < item["previous"]):
            item["previous"] = month_ago
        if _measured(raw.get("monthagorank")):
            item["compared"] = True
        volume = rankings._int(raw.get("localmonthlysearches"))
        if volume is not None and volume >= 0 and (item["volume"] is None or volume > item["volume"]):
            item["volume"] = volume
    return [
        _row(i["keyword"], i["position"], i["previous"], i["compared"], url=i["url"], volume=i["volume"])
        for i in by_key.values()
    ]


def _from_prt(base_url: str, client: httpx.Client | None, now: datetime) -> Positions:
    state, rows, message = rankings.organic_rows(base_url, client=client)
    if state != "ok":
        state = state if state in ("not_configured", "not_tracked") else "error"
        return Positions(state=state, message=message or rankings.STATE_MESSAGES.get(state))
    keywords = prt_keywords(rows)
    return Positions(state="ok", source="prt", max_position=PRT_MAX_POSITION, captured_at=now,
                     total=len(keywords), keywords=keywords)


# --- Monitoring ------------------------------------------------------------------------------


def monitor_keywords(current: Any, previous: Any | None) -> list[KeywordRow]:
    """Rijen uit `run.keywords` van de eindstand en (optioneel) de vergelijkingsrun (puur)."""
    before = {rankings.keyword_key(s.keyword): s for s in stored_serps(previous)} if previous is not None else {}
    out: list[KeywordRow] = []
    seen: set[str] = set()
    for serp in stored_serps(current):
        key = rankings.keyword_key(serp.keyword)
        if not key or key in seen:
            continue
        seen.add(key)
        old = before.get(key)
        position = serp.customer_position if serp.customer_position and serp.customer_position > 0 else None
        prev = old.customer_position if old is not None and old.customer_position and old.customer_position > 0 else None
        out.append(_row(serp.keyword.strip(), position, prev, old is not None, url=serp.customer_url or None))
    return out


def _monitor_runs(db: Session, customer_id: str, month: str) -> tuple[Any, Any] | None:
    """(eindrun, vergelijkingsrun of None); None als er in de maand geen geslaagde run begon."""
    start, end = month_bounds_utc(month)
    base = db.query(CompetitorMonitorRun).filter(
        CompetitorMonitorRun.customer_website_id == customer_id, CompetitorMonitorRun.status == "done",
    )
    runs = (
        base.filter(CompetitorMonitorRun.started_at >= start, CompetitorMonitorRun.started_at < end)
        .order_by(CompetitorMonitorRun.started_at.asc(), CompetitorMonitorRun.id.asc())
        .all()
    )
    if not runs:
        return None
    if len(runs) >= 2:
        return runs[-1], runs[0]
    before = (
        base.filter(CompetitorMonitorRun.started_at < start)
        .order_by(CompetitorMonitorRun.started_at.desc(), CompetitorMonitorRun.id.desc())
        .first()
    )
    return runs[-1], before


def _from_monitor(db: Session, customer_id: str, month: str) -> Positions | None:
    found = _monitor_runs(db, customer_id, month)
    if found is None:
        return None
    last, compare = found
    keywords = monitor_keywords(last.keywords, compare.keywords if compare is not None else None)
    captured = as_utc(last.finished_at) or as_utc(last.started_at)
    compared_to = today_local(as_utc(compare.started_at)).isoformat() if compare is not None else None
    return Positions(state="ok", source="monitor", max_position=MONITOR_MAX_POSITION, captured_at=captured,
                     compared_to=compared_to, total=len(keywords), keywords=keywords)


# --- Search Console --------------------------------------------------------------------------


def _by_query(rows: list[dict[str, Any]]) -> dict[str, tuple[float, float]]:
    out: dict[str, tuple[float, float]] = {}
    for row in rows:
        keys = row.get("keys") or []
        key = rankings.keyword_key(keys[0]) if keys else ""
        if not key:
            continue
        clicks, impressions = out.get(key, (0.0, 0.0))
        out[key] = (clicks + float(row.get("clicks") or 0), impressions + float(row.get("impressions") or 0))
    return out


def _lookup(table: dict[str, tuple[float, float]] | None, key: str, complete: bool, index: int) -> int | None:
    """Waarde uit de tabel; ontbreekt het zoekwoord, dan 0 als alle rijen binnen zijn, anders onbekend."""
    if table is None:
        return None
    if key in table:
        return int(round(table[key][index]))
    return 0 if complete else None


def attach_clicks(positions: Positions, site_url: str, spans: dict[str, Any]) -> Positions:
    """Klikken en vertoningen per zoekwoord erbij; `clicks_state` geeft aan of dat lukte."""
    try:
        current_rows = gsc.search_analytics(site_url, *spans["current"], dimensions=("query",),
                                            row_limit=QUERY_ROW_LIMIT)
    except SearchConsoleServiceError as exc:
        return positions.model_copy(update={"clicks_state": gsc_failed(exc).state})
    current = _by_query(current_rows)
    current_complete = len(current_rows) < QUERY_ROW_LIMIT
    previous: dict[str, tuple[float, float]] | None = None
    previous_complete = False
    try:
        previous_rows = gsc.search_analytics(site_url, *spans["previous"], dimensions=("query",),
                                             row_limit=QUERY_ROW_LIMIT)
        # Geen rijen over de vorige periode = onbekend (zoals bij de tegel), geen 0.
        if previous_rows:
            previous = _by_query(previous_rows)
            previous_complete = len(previous_rows) < QUERY_ROW_LIMIT
    except SearchConsoleServiceError as exc:
        logger.info("Maandrapport: klikken per zoekwoord van de vorige periode niet opgehaald (%s)", exc.code)
    keywords = []
    for row in positions.keywords:
        key = rankings.keyword_key(row.keyword)
        keywords.append(row.model_copy(update={
            "clicks": _lookup(current, key, current_complete, 0),
            "impressions": _lookup(current, key, current_complete, 1),
            "clicks_previous": _lookup(previous, key, previous_complete, 0),
        }))
    return positions.model_copy(update={"keywords": keywords, "clicks_state": "ok"})


def clicks_trend(site_url: str | None, month: str, today: date) -> list[MonthPoint]:
    """`TREND_MONTHS` maanden t/m `month` (oud → nieuw), uit één aanroep per dag.

    Zonder property een lege lijst. Zonder dagen of bij een fout van Search Console: alle
    maanden None. Een maand zonder rijen of na de laatste dag met cijfers is None.
    """
    if not site_url:
        return []
    months = [shift_month(month, offset) for offset in range(-(TREND_MONTHS - 1), 1)]
    points = {m: [None, None] for m in months}
    start = first_day(months[0])
    end = min(last_day(month), today - timedelta(days=settings.gsc_data_lag_days))
    if end >= start:
        try:
            rows = gsc.search_analytics(site_url, start, end, dimensions=("date",), row_limit=TREND_ROW_LIMIT)
        except SearchConsoleServiceError as exc:
            logger.info("Maandrapport: klikken per maand niet opgehaald (%s)", exc.code)
            rows = []
        for row in rows:
            keys = row.get("keys") or []
            key = str(keys[0])[:7] if keys else ""
            if key not in points:
                continue
            clicks, impressions = points[key]
            points[key] = [(clicks or 0) + float(row.get("clicks") or 0),
                           (impressions or 0) + float(row.get("impressions") or 0)]
    return [
        MonthPoint(month=m, clicks=int(round(c)) if c is not None else None,
                   impressions=int(round(i)) if i is not None else None)
        for m, (c, i) in points.items()
    ]


# --- alles samen -----------------------------------------------------------------------------


def _finish(positions: Positions) -> tuple[Positions, int | None]:
    """Tellers over alle zoekwoorden; daarna hooguit `MAX_KEYWORD_ROWS` rijen in vaste volgorde.

    Tweede waarde: het aantal zoekwoorden dat bij de vergelijking in de top 10 stond (voor de
    tegel), over alle zoekwoorden; None zonder vergelijking.
    """
    # Eerst de zoekwoorden die nu of bij de vergelijking gevonden zijn: anders staat de tabel
    # (en de grens van MAX_KEYWORD_ROWS) vol met "niet in de top 100" (iExist: 20 van de 21).
    rows = sorted(positions.keywords, key=lambda r: (
        r.position is None and r.previous is None,
        -(r.volume if r.volume is not None else -1),
        -(r.clicks if r.clicks is not None else -1),
        rankings.keyword_key(r.keyword),
    ))
    compared = [r for r in rows if r.status != "unknown"]
    previous_top10 = sum(1 for r in compared if r.previous is not None and r.previous <= 10) if compared else None
    finished = positions.model_copy(update={"counts": counts_of(rows), "total": len(rows),
                                            "keywords": rows[:MAX_KEYWORD_ROWS]})
    return finished, previous_top10


def collect_positions(
    db: Session,
    customer: CustomerWebsite,
    month: str,
    today: date,
    *,
    client: httpx.Client | None = None,
    now: datetime | None = None,
    site_url: str | None = None,
    site_state: str | None = None,
) -> tuple[Positions, int | None]:
    """`(posities, top 10 bij de vergelijking)` van `month` met klikken per zoekwoord (zie de
    module-docstring en `_finish`).

    `site_url`/`site_state`: de Search Console-property (`gsc_source.gsc_property`) of de
    toestand als die er niet is.
    """
    now = now or _now()
    prt_result: Positions | None = None
    if prt_window_open(month, today):
        prt_result = _from_prt(str(customer.base_url or ""), client, now)
    positions = prt_result if prt_result is not None and prt_result.state == "ok" else None
    if positions is None:
        positions = _from_monitor(db, customer.id, month)
    if positions is None:
        if prt_result is not None:
            return prt_result, None
        return Positions(state="out_of_window", message=MESSAGES["out_of_window"]), None

    spans = gsc_spans(month, today, settings.gsc_data_lag_days)
    if not positions.keywords:
        pass  # niets om klikken bij te zoeken
    elif site_url is None:
        positions = positions.model_copy(update={"clicks_state": site_state or "no_property"})
    elif spans is None:
        positions = positions.model_copy(update={"clicks_state": "no_data"})
    else:
        try:
            positions = attach_clicks(positions, site_url, spans)
        except Exception:  # noqa: BLE001 - de posities blijven staan zonder klikken
            logger.exception("Maandrapport: klikken per zoekwoord onverwacht mislukt")
            positions = positions.model_copy(update={"clicks_state": "error"})
    return _finish(positions)


__all__ = [
    "MESSAGES",
    "attach_clicks",
    "clicks_trend",
    "collect_positions",
    "counts_of",
    "monitor_keywords",
    "prt_keywords",
]
