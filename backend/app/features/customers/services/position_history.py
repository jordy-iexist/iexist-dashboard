"""Positiegeschiedenis per zoekwoord (scherm Posities): opslaan en uitrekenen.

Elke dag (07:00, samen met de momentopname van het bureau-overzicht) en via de knop
"Vernieuwen" worden de organische ProRankTracker-rijen van een klant als één rij per zoekwoord,
locatie, zoekmachine en dag opgeslagen in `CustomerKeywordPosition`. DataForSEO en Ahrefs
schrijven met `store_positions` in dezelfde tabel (`tracker`), zodat één reeks per zoekwoord
ontstaat ongeacht de bron.

Regels:
- De dag is de datum in Europe/Amsterdam (`local_today`).
- `source` daily/check overschrijft een bestaande rij van dezelfde dag; `backfill` (terugvullen
  uit ProRankTracker) overschrijft nooit iets.
- Dubbele zoekwoorden (zelfde `keyword_key`, locatie en zoekmachine) worden één rij met de beste
  positie.
- Meetdiepte per dag (`depth_on`): vóór 2026-12-16 keek een meting tot plek 100, vanaf die dag tot
  plek 30 (Google toont zonder inloggen sindsdien nog maar 30 resultaten; trackers zien 31–100 niet
  meer). Een lege positie betekent "slechter dan de diepte van die dag". Een getal boven de 30 dat
  ProRankTracker nog wel doorgeeft, blijft gewoon staan.
- Delta's zijn oud − nieuw (positief = gestegen); zie `_delta` voor een lege kant (ondergrens of
  niet te zeggen).

Terugvullen (`backfill_customer`, Celery-taak `customers.backfill_positions`): uit
`GET urls/history/{url_id}?from=&to=` (officiële PRT-docs; vastgesteld 2026-12-17: per term
`rankhistory[{checked, rank, rank_status, title, matched_url}]`, één item per dag, jaren terug,
geen paginering; "niet in de top 100" = `rank 501` / `rank_status "not_ranked"`). Per term en dag
een rij met `source = "backfill"`, met dezelfde sleutel, locatie en zoekmachine als de dagelijkse
rijen (de termvelden zijn dezelfde als in `reports/overview`), zodat ze op dezelfde reeks vallen.
Bestaande dagen blijven staan. Een klant zonder backfill-rijen wordt na de dagelijkse ronde of
Vernieuwen één keer automatisch teruggevuld (zie `rank_snapshots`). Tot de eigen reeks lang genoeg
is, vallen de delta's terug op de waarden van een week en een maand geleden die ProRankTracker
meegeeft (`delta_source = "prt"`).
"""
from __future__ import annotations

import logging
import time
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

import httpx

from app.db.models import CustomerKeywordPosition, CustomerRankSnapshot, CustomerWebsite, GoogleUpdate
from app.features.customers.rankings import (
    MAX_POSITION,
    STATE_MESSAGES,
    is_organic,
    keyword_key,
    organic_rows,
    position,
)
from app.services.proranktracker import client as prt

logger = logging.getLogger(__name__)

TIMEZONE = ZoneInfo("Europe/Amsterdam")
TRACKERS: tuple[str, ...] = ("prt", "dataforseo", "ahrefs")
SOURCES: tuple[str, ...] = ("daily", "backfill", "check")
# Rangorde bij ontdubbelen: een lege positie is slechter dan elke gemeten positie.
NOT_RANKED = 101
# Sinds deze dag toont Google zonder inloggen nog maar DEPTH_LIMIT resultaten; daarvóór keken de
# metingen tot MAX_POSITION (top 100).
DEPTH_LIMIT_SINCE = date(2026, 12, 16)
DEPTH_LIMIT = 30
# Rijen per INSERT-statement.
CHUNK_SIZE = 500


@dataclass(frozen=True)
class PositionRow:
    keyword: str                 # weergave; de sleutel is keyword_key(keyword)
    position: int | None         # None = niet gevonden binnen de meetdiepte (zie depth_on)
    location: str = ""
    engine: str = ""
    url: str | None = None
    volume: int | None = None
    prt_url_term_id: int | None = None
    week_ago_position: int | None = None
    month_ago_position: int | None = None


def local_today(now: datetime | None = None) -> date:
    """De datum van vandaag (of van `now`) in Europe/Amsterdam."""
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(TIMEZONE).date()


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return None


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _url(value: Any) -> str | None:
    text = str(value or "").strip()
    return None if not text or text.lower() in ("none", "null") else text


def depth_on(day: date) -> int:
    """Tot welke plek een meting op `day` keek: 30 vanaf DEPTH_LIMIT_SINCE, daarvóór 100."""
    return DEPTH_LIMIT if day >= DEPTH_LIMIT_SINCE else MAX_POSITION


def _rank_key(value: int | None) -> int:
    return value if value is not None else NOT_RANKED


def _better(new: PositionRow, current: PositionRow | None) -> bool:
    """Of `new` een betere positie heeft dan `current` (bij gelijk: hoogste volume)."""
    if current is None:
        return True
    a, b = _rank_key(new.position), _rank_key(current.position)
    if a != b:
        return a < b
    return (new.volume or 0) > (current.volume or 0)


def _dedupe(rows: Iterable[PositionRow]) -> dict[tuple[str, str, str], PositionRow]:
    best: dict[tuple[str, str, str], PositionRow] = {}
    for row in rows:
        key = keyword_key(row.keyword)
        if not key:
            continue
        ident = (key, _text(row.location), _text(row.engine))
        if _better(row, best.get(ident)):
            best[ident] = row
    return best


def rows_to_positions(prt_rows: list[dict[str, Any]]) -> list[PositionRow]:
    """De organische ProRankTracker-rijen als `PositionRow` (AI-termen vallen af).

    "NTH" of een lege positie wordt `None`. Een zoekwoord dat met dezelfde locatie en zoekmachine
    meerdere keren voorkomt, wordt één rij met de beste positie.
    """
    rows: list[PositionRow] = []
    for raw in prt_rows or []:
        if not isinstance(raw, dict) or not is_organic(raw):
            continue
        keyword = _text(raw.get("name"))
        if not keyword:
            continue
        rows.append(PositionRow(
            keyword=keyword,
            position=position(raw.get("rank")),
            location=_text(raw.get("location")),
            engine=_text(raw.get("engine")),
            url=_url(raw.get("matchedurl")),
            volume=_int(raw.get("localmonthlysearches")),
            prt_url_term_id=_int(raw.get("url_term_id")),
            week_ago_position=position(raw.get("weekagorank")),
            month_ago_position=position(raw.get("monthagorank")),
        ))
    return list(_dedupe(rows).values())


def _insert(db: Session):
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        return postgresql.insert
    if dialect == "sqlite":
        return sqlite.insert
    raise RuntimeError(f"store_positions ondersteunt {dialect} niet")


def store_positions(
    db: Session,
    customer_id: str,
    rows: list[PositionRow],
    day: date,
    *,
    tracker: str = "prt",
    source: str = "daily",
) -> int:
    """Slaat de posities van één klant op één dag op (upsert). Flusht; de aanroeper commit.

    `tracker`: prt | dataforseo | ahrefs; `source`: daily | backfill | check. Bij daily en check
    wordt een bestaande rij van die dag bijgewerkt, bij backfill blijft een bestaande rij staan.
    Antwoord: het aantal aangeboden rijen na ontdubbelen.
    """
    if tracker not in TRACKERS:
        raise ValueError(f"Onbekende tracker: {tracker}")
    if source not in SOURCES:
        raise ValueError(f"Onbekende bron: {source}")
    unique = _dedupe(rows)
    if not unique:
        return 0
    db.flush()
    insert = _insert(db)
    now = datetime.now(timezone.utc)
    values = [
        {
            "id": str(uuid.uuid4()),
            "customer_website_id": customer_id,
            "date": day,
            "keyword_key": key,
            "keyword": _text(row.keyword),
            "location": location,
            "engine": engine,
            "tracker": tracker,
            "prt_url_term_id": row.prt_url_term_id,
            "position": row.position,
            "url": _url(row.url),
            "volume": row.volume,
            "week_ago_position": row.week_ago_position,
            "month_ago_position": row.month_ago_position,
            "source": source,
            "created_at": now,
            "updated_at": now,
        }
        for (key, location, engine), row in unique.items()
    ]
    conflict = ["customer_website_id", "keyword_key", "location", "engine", "date"]
    table = CustomerKeywordPosition.__table__
    for start in range(0, len(values), CHUNK_SIZE):
        stmt = insert(table).values(values[start:start + CHUNK_SIZE])
        if source == "backfill":
            stmt = stmt.on_conflict_do_nothing(index_elements=conflict)
        else:
            excluded = stmt.excluded
            stmt = stmt.on_conflict_do_update(
                index_elements=conflict,
                set_={
                    name: getattr(excluded, name)
                    for name in (
                        "keyword", "tracker", "prt_url_term_id", "position", "url", "volume",
                        "week_ago_position", "month_ago_position", "source", "updated_at",
                    )
                },
            )
        db.execute(stmt)
    db.flush()
    return len(values)


# --- terugvullen uit ProRankTracker ---------------------------------------------------------

BACKFILL_DAYS = 365
# Dagen per aanvraag naar urls/history (een jaar in één keer werkt ook, maar houdt de antwoorden
# klein bij sites met veel termen).
BACKFILL_BLOCK_DAYS = 90
# Pauze tussen aanvragen: ruim onder de limiet van 200 per minuut.
BACKFILL_PAUSE_SECONDS = 0.5
BACKFILL_TIMEOUT_SECONDS = 120.0


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def history_to_positions(terms: list[dict[str, Any]], *, first: date | None = None,
                         last: date | None = None) -> dict[date, list[PositionRow]]:
    """De termen uit `urls/history` als `PositionRow`'s per dag (alleen organische termen).

    Locatie en zoekmachine zoals `rows_to_positions` (zelfde reeks als de dagelijkse rijen);
    `rank_status = "not_ranked"`, 501, "NTH" of leeg wordt `None`. Het volume is het huidige
    volume van de term; de waarden van een week/maand geleden blijven leeg. Alleen dagen tussen
    `first` en `last` (beide inclusief, als gegeven).
    """
    by_day: dict[date, list[PositionRow]] = {}
    for term in terms or []:
        if not isinstance(term, dict) or not is_organic(term):
            continue
        keyword = _text(term.get("name"))
        if not keyword:
            continue
        base = {
            "keyword": keyword,
            "location": _text(term.get("location")),
            "engine": _text(term.get("engine")),
            "volume": _int(term.get("localmonthlysearches")),
            "prt_url_term_id": _int(term.get("url_term_id")),
        }
        for item in term.get("rankhistory") or []:
            if not isinstance(item, dict):
                continue
            day = _day(item.get("checked"))
            if day is None or (first is not None and day < first) or (last is not None and day > last):
                continue
            ranked = str(item.get("rank_status") or "").strip().lower() != "not_ranked"
            by_day.setdefault(day, []).append(PositionRow(
                position=position(item.get("rank")) if ranked else None,
                url=_url(item.get("matched_url")),
                **base,
            ))
    return by_day


def has_backfill(db: Session, customer_id: str) -> bool:
    """Of de klant al rijen uit het terugvullen heeft (de markering voor één keer automatisch)."""
    return db.query(CustomerKeywordPosition.id).filter(
        CustomerKeywordPosition.customer_website_id == customer_id,
        CustomerKeywordPosition.source == "backfill",
    ).first() is not None


def backfill_customer(
    db: Session,
    customer_id: str,
    days: int = BACKFILL_DAYS,
    *,
    today: date | None = None,
    client: httpx.Client | None = None,
    pause: float = BACKFILL_PAUSE_SECONDS,
) -> dict[str, Any]:
    """Vult de posities van de afgelopen `days` dagen aan uit ProRankTracker (alleen GET's).

    Per PRT-URL van de klant (de `url_id`'s van de organische rijen) in blokken van
    BACKFILL_BLOCK_DAYS dagen; elke dag via `store_positions(..., source="backfill")`, dus een
    bestaande rij (dagelijks of controle) blijft staan. Flusht, commit niet. Antwoord:
    `{"state", "message", "urls", "requests", "days", "rows", "first_date"}`; state is ok,
    not_configured, not_tracked of error (geen rijen opgeslagen bij een fout).
    """
    result: dict[str, Any] = {"state": "ok", "message": None, "urls": 0, "requests": 0, "days": 0,
                              "rows": 0, "first_date": None}
    customer = db.get(CustomerWebsite, customer_id)
    if customer is None:
        return {**result, "state": "error", "message": "Klant niet gevonden."}
    last = today or local_today()
    first = last - timedelta(days=max(1, days) - 1)
    owns = client is None
    http = client or httpx.Client(timeout=BACKFILL_TIMEOUT_SECONDS)
    try:
        state, rows, message = organic_rows(str(customer.base_url or ""), client=http)
        if state != "ok":
            return {**result, "state": state, "message": message or STATE_MESSAGES.get(state)}
        url_ids = [url_id for url_id, _ in Counter(
            _int(raw.get("url_id")) for raw in rows if _int(raw.get("url_id")) is not None
        ).most_common()]
        by_day: dict[date, list[PositionRow]] = {}
        try:
            for url_id in url_ids:
                start = first
                while start <= last:
                    end = min(last, start + timedelta(days=BACKFILL_BLOCK_DAYS - 1))
                    if result["requests"] and pause:
                        time.sleep(pause)
                    terms = prt.url_history(url_id, start.isoformat(), end.isoformat(), client=http)
                    result["requests"] += 1
                    for day, day_rows in history_to_positions(terms, first=start, last=end).items():
                        by_day.setdefault(day, []).extend(day_rows)
                    start = end + timedelta(days=1)
        except prt.ProRankTrackerServiceError as exc:
            logger.warning("Posities: terugvullen van klant %s mislukt (%s)", customer_id, exc.code)
            return {**result, "state": "error", "message": f"Geschiedenis niet opgehaald uit ProRankTracker: {exc}"}
    finally:
        if owns:
            http.close()

    result["urls"] = len(url_ids)
    for day in sorted(by_day):
        result["rows"] += store_positions(db, customer_id, by_day[day], day, tracker="prt", source="backfill")
    result["days"] = len(by_day)
    result["first_date"] = min(by_day).isoformat() if by_day else None
    return result


# --- uitrekenen voor het scherm Posities -------------------------------------------------

PERIODS: tuple[int, ...] = (30, 90, 365)
# Een delta zoekt de rij van 7 of 30 dagen eerder, of één dag ernaast.
DELTA_SLACK_DAYS = 1
# Gestegen of gedaald over 30 dagen: minstens zoveel plekken.
MOVE_MIN_PLACES = 5
NO_HISTORY_MESSAGE = (
    "Er zijn nog geen posities opgeslagen voor deze klant. Klik op Vernieuwen om ze nu op te halen."
)


def _delta(old: int | None, old_day: date, new: int | None, new_day: date) -> tuple[int | None, bool]:
    """Delta oud − nieuw (positief = gestegen): `(delta, ondergrens)`.

    Een lege kant telt als de diepte van die dag + 1 (101 of 31):
    - beide bekend → het verschil; beide leeg → 0;
    - één kant leeg en de bekende positie ligt binnen de diepte van de lege kant → het verschil
      is een ondergrens ("minstens 19 gedaald");
    - één kant leeg en de bekende positie ligt erbuiten (was 45, nu 30+) → `None` (niet te zeggen).
    """
    if old is not None and new is not None:
        return old - new, False
    if old is None and new is None:
        return 0, False
    if new is None:
        depth = depth_on(new_day)
        return (old - (depth + 1), True) if old <= depth else (None, False)
    depth = depth_on(old_day)
    return ((depth + 1) - new, True) if new <= depth else (None, False)


def _iso(value: date | datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _round(value: float | None) -> float | None:
    return round(value, 1) if value is not None else None


def _ident(row: CustomerKeywordPosition) -> tuple[str, str, str]:
    return (row.keyword_key, row.location or "", row.engine or "")


def row_key(keyword_key_value: str, location: str, engine: str) -> str:
    """Unieke sleutel van een zoekwoord in het antwoord: `keyword_key|locatie|zoekmachine`."""
    return f"{keyword_key_value}|{location}|{engine}"


def _row_near(by_date: dict[date, CustomerKeywordPosition], target: date) -> CustomerKeywordPosition | None:
    """De rij op `target`, anders één dag later of eerder (DELTA_SLACK_DAYS)."""
    for offset in (0, DELTA_SLACK_DAYS, -DELTA_SLACK_DAYS):
        row = by_date.get(target + timedelta(days=offset))
        if row is not None:
            return row
    return None


def _old_position(
    by_date: dict[date, CustomerKeywordPosition], current: CustomerKeywordPosition, days: int
) -> tuple[bool, int | None, str | None, date | None]:
    """Positie van `days` dagen vóór de laatste rij: `(gevonden, positie, bron, dag)`.

    Eerst de eigen reeks (bron "own", dag van de gevonden rij), anders de waarde die
    ProRankTracker bij de laatste rij meegaf (bron "prt", dag = laatste rij − `days`; alleen als
    die er is). Niet gevonden: `(False, None, None, None)`.
    """
    old = _row_near(by_date, current.date - timedelta(days=days))
    if old is not None:
        return True, old.position, "own", old.date
    fallback = current.week_ago_position if days == 7 else current.month_ago_position
    if fallback is not None:
        return True, fallback, "prt", current.date - timedelta(days=days)
    return False, None, None, None


def _compare(current: CustomerKeywordPosition, found: bool, old: int | None,
             old_day: date | None) -> tuple[dict[str, Any] | None, int | None, bool]:
    """`(ago, delta, ondergrens)` voor één vergelijking; zonder vergelijkingsrij `(None, None, False)`."""
    if not found or old_day is None:
        return None, None, False
    delta, at_least = _delta(old, old_day, current.position, current.date)
    return {"date": old_day.isoformat(), "position": old}, delta, at_least


def _url_changes(series: list[CustomerKeywordPosition]) -> list[dict[str, Any]]:
    """Dagen waarop de rankende URL anders is dan op de vorige dag met een URL."""
    changes: list[dict[str, Any]] = []
    previous: str | None = None
    for row in series:
        if not row.url:
            continue
        if previous is not None and row.url != previous:
            changes.append({"date": row.date.isoformat(), "from_url": previous, "to_url": row.url})
        previous = row.url
    return changes


def _keyword_item(series: list[CustomerKeywordPosition], period_start: date) -> dict[str, Any]:
    """Eén zoekwoord met reeks, delta's en URL-wissels; `series` gesorteerd op datum."""
    current = series[-1]
    by_date = {row.date: row for row in series}
    in_period = [row for row in series if row.date >= period_start]
    found_7, old_7, source_7, day_7 = _old_position(by_date, current, 7)
    found_30, old_30, source_30, day_30 = _old_position(by_date, current, 30)
    ago_7, delta_7, min_7 = _compare(current, found_7, old_7, day_7)
    ago_30, delta_30, min_30 = _compare(current, found_30, old_30, day_30)
    best = None
    for row in in_period:
        # Beste positie; bij gelijke positie de meest recente dag.
        if row.position is not None and (best is None or row.position <= best.position):
            best = row
    return {
        "key": row_key(*_ident(current)),
        "keyword": current.keyword,
        "location": current.location or "",
        "engine": current.engine or "",
        "tracker": current.tracker,
        "checked_at": current.date.isoformat(),
        "url": current.url,
        "volume": current.volume,
        "position": current.position,
        "best_position": best.position if best else None,
        "best_date": best.date.isoformat() if best else None,
        "delta_7": delta_7,
        "delta_30": delta_30,
        # True: de delta is een ondergrens (één kant leeg, zie `_delta`).
        "delta_7_min": min_7,
        "delta_30_min": min_30,
        "delta_source": source_30 or source_7,
        # De vergelijking zelf: `{date, position}` of None zonder vergelijkingsrij.
        "ago_7": ago_7,
        "ago_30": ago_30,
        "series": [{"date": row.date.isoformat(), "position": row.position} for row in in_period],
        "url_changes": _url_changes(in_period),
        # Alleen intern, voor de samenvatting; valt weg in het antwoord.
        "_old_30": (found_30, old_30),
    }


def _summary(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Kerncijfers. Gemiddelde en top 3 alleen over gemeten posities; gestegen/gedaald volgt
    `delta_30` (ook een ondergrens telt; `None` = niet te zeggen telt niet mee)."""
    now = [item["position"] for item in items if item["position"] is not None]
    pairs = [
        (item["_old_30"][1], item["position"]) for item in items
        if item["position"] is not None and item["_old_30"][0] and item["_old_30"][1] is not None
    ]
    avg_delta = None
    if pairs:
        avg_delta = _round(sum(old for old, _ in pairs) / len(pairs) - sum(new for _, new in pairs) / len(pairs))
    top3 = sum(1 for rank in now if rank <= 3)
    with_old = [item["_old_30"][1] for item in items if item["_old_30"][0]]
    top3_delta = top3 - sum(1 for old in with_old if old is not None and old <= 3) if with_old else None
    return {
        "keywords": len(items),
        "avg_position": _round(sum(now) / len(now)) if now else None,
        "avg_position_delta": avg_delta,
        "top3": top3,
        "top3_delta": top3_delta,
        "top10": sum(1 for rank in now if rank <= 10),
        "up": sum(1 for item in items if (item["delta_30"] or 0) >= MOVE_MIN_PLACES),
        "down": sum(1 for item in items if (item["delta_30"] or 0) <= -MOVE_MIN_PLACES),
    }


def _empty_summary() -> dict[str, Any]:
    return {"keywords": 0, "avg_position": None, "avg_position_delta": None, "top3": 0,
            "top3_delta": None, "top10": 0, "up": 0, "down": 0}


def _average_series(rows: list[CustomerKeywordPosition], period_start: date, last_day: date) -> list[dict[str, Any]]:
    """Gemiddelde positie per dag (alleen gemeten posities), van de eerste dag met rijen in de
    periode t/m de laatste dag; een dag zonder rijen of zonder posities heeft `null`."""
    by_day: dict[date, list[int]] = {}
    for row in rows:
        if row.date < period_start:
            continue
        values = by_day.setdefault(row.date, [])
        if row.position is not None:
            values.append(row.position)
    if not by_day:
        return []
    series = []
    day = min(by_day)
    while day <= last_day:
        values = by_day.get(day) or []
        series.append({"date": day.isoformat(), "avg_position": _round(sum(values) / len(values)) if values else None})
        day += timedelta(days=1)
    return series


def _updates(db: Session, period_start: date, last_day: date) -> list[dict[str, Any]]:
    """Google-updates die in de periode begonnen (anders aangekondigd), oudste eerst."""
    found = []
    for update in db.query(GoogleUpdate).all():
        moment = update.started_at or update.announced_at
        if moment is None:
            continue
        day = local_today(moment)
        if period_start <= day <= last_day:
            found.append({"date": day.isoformat(), "name": update.title})
    found.sort(key=lambda item: (item["date"], item["name"]))
    return found


def positions_payload(db: Session, customer_id: str, *, days: int = 30) -> dict[str, Any]:
    """Het antwoord van `GET /api/customers/{id}/positions` (zie het contract van het scherm).

    De periode loopt t/m de laatste dag met rijen (`days` dagen); een zoekwoord staat erin als
    zijn laatste rij in die periode valt. Zonder rijen komt de state uit de momentopname.
    `depth_limit` zegt altijd sinds wanneer de meetdiepte beperkt is (zie `depth_on`).
    """
    snapshot = db.get(CustomerRankSnapshot, customer_id)
    base = {"state": "ok", "message": None, "fetched_at": None, "first_date": None, "days": days,
            "depth_limit": {"since": DEPTH_LIMIT_SINCE.isoformat(), "depth": DEPTH_LIMIT},
            "summary": _empty_summary(), "average_series": [], "updates": [], "keywords": []}
    last_day = db.query(func.max(CustomerKeywordPosition.date)).filter(
        CustomerKeywordPosition.customer_website_id == customer_id
    ).scalar()
    if last_day is None:
        if not prt.is_configured():
            state = "not_configured"
        elif snapshot is not None and snapshot.state != "ok":
            state = snapshot.state
        else:
            state = "not_tracked"
        message = snapshot.message if snapshot is not None and snapshot.state == state else None
        if state == "not_tracked" and (snapshot is None or snapshot.state == "ok"):
            message = NO_HISTORY_MESSAGE
        base.update({
            "state": state,
            "message": message or STATE_MESSAGES.get(state),
            "fetched_at": _iso(snapshot.fetched_at) if snapshot is not None else None,
        })
        return base

    period_start = last_day - timedelta(days=days - 1)
    # Voor de delta's ook de rijen tot 31 dagen vóór de periode.
    rows = (
        db.query(CustomerKeywordPosition)
        .filter(
            CustomerKeywordPosition.customer_website_id == customer_id,
            CustomerKeywordPosition.date >= period_start - timedelta(days=30 + DELTA_SLACK_DAYS),
        )
        .order_by(CustomerKeywordPosition.date)
        .all()
    )
    grouped: dict[tuple[str, str, str], list[CustomerKeywordPosition]] = {}
    for row in rows:
        grouped.setdefault(_ident(row), []).append(row)
    items = [
        _keyword_item(series, period_start)
        for series in grouped.values()
        if series[-1].date >= period_start
    ]
    summary = _summary(items)
    for item in items:
        item.pop("_old_30", None)
    items.sort(key=lambda item: (-(item["volume"] or -1), item["key"]))

    first_date = db.query(func.min(CustomerKeywordPosition.date)).filter(
        CustomerKeywordPosition.customer_website_id == customer_id
    ).scalar()
    fetched_at = snapshot.fetched_at if snapshot is not None else None
    if fetched_at is None:
        fetched_at = max((row.updated_at for row in rows if row.updated_at is not None), default=None)
    base.update({
        "fetched_at": _iso(fetched_at),
        "first_date": _iso(first_date),
        "summary": summary,
        "average_series": _average_series(rows, period_start, last_day),
        "updates": _updates(db, period_start, last_day),
        "keywords": items,
    })
    return base


__all__ = [
    "BACKFILL_DAYS",
    "DEPTH_LIMIT",
    "DEPTH_LIMIT_SINCE",
    "NOT_RANKED",
    "PERIODS",
    "PositionRow",
    "SOURCES",
    "TRACKERS",
    "backfill_customer",
    "depth_on",
    "has_backfill",
    "history_to_positions",
    "local_today",
    "positions_payload",
    "row_key",
    "rows_to_positions",
    "store_positions",
]
