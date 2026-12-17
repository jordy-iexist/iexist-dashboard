"""Posities meten voor de zoekwoorden die niet via ProRankTracker gevolgd worden.

**DataForSEO** (tracker "dataforseo", wekelijks + eerste controle na toevoegen): zelfde aanpak als
Concurrentmonitoring. `post_checks` post per zoekwoord een SERP-taak (standaardwachtrij,
`resolve_poisoned_results`, diepte `RANK_TRACKING_DATAFORSEO_DEPTH`); `poll_checks` haalt de
uitslagen op die klaar zijn en bepaalt de positie van de klant (`own_position`: de eerste gewone
uitslag op het eigen domein of een subdomein, op `rank_group`). Geen positie = niet in de top
`depth` (standaard 30: sinds 2026-12-16 toont Google zonder inloggen niet meer resultaten). De taken staan niet in de database maar gaan mee in de argumenten van de Celery-retry.

**Ahrefs** (tracker "ahrefs", maandelijks + eerste controle): `check_ahrefs` vraagt
site-explorer/organic-keywords op met een or-lijst van de zoekwoorden (`top10_keywords` zonder
positiegrens, velden keyword/best_position/best_position_url, ±3 units per rij, minimaal 50 per
aanvraag) in delen van 150. Wat niet terugkomt staat niet in de top 100. Een deel dat niet meer
in het unit-plafond past, wordt overgeslagen.

Beide slaan op via `store_positions(..., tracker=..., source="check")` (Backend A) en zetten het
gevolgde zoekwoord op active (of failed met `last_error`). De functies committen niet.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import CustomerTrackedKeyword, CustomerWebsite
from app.features.competitor_monitor.services.runner import is_own_domain
from app.features.customers.rankings import MAX_POSITION, host_of, keyword_key
from app.features.rank_tracking.services.tracked import (
    AHREFS_CHUNK,
    AHREFS_MIN_UNITS_PER_REQUEST,
    AHREFS_UNITS_PER_ROW,
    find_location,
    position_engine,
)
from app.services import dataforseo
from app.services.ahrefs import client as ahrefs
from app.services.ahrefs.client import TOP10_KEYWORD_URL_FIELDS, AhrefsServiceError
from app.services.dataforseo import DataForSeoServiceError
from app.services.site_matching import normalize_host

logger = logging.getLogger(__name__)

CHECK_STATUSES: tuple[str, ...] = ("active", "failed")
# Tijdelijke fouten bij het ophalen: de taak blijft "pending".
TRANSIENT_CODES = frozenset({"timeout", "connection_error", "rate_limited", "dataforseo_error"})
AHREFS_FATAL_CODES = frozenset({"not_configured", "unauthorized", "forbidden"})

MESSAGES = {
    "timeout": "Geen uitslag van DataForSEO binnen een uur.",
    "no_location": "Deze locatie wordt niet ondersteund.",
    "ahrefs": "Ahrefs-controle mislukt: {detail}",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _store(db: Session, customer_id: str, rows: list[Any], tracker: str, now: datetime) -> None:
    from app.features.customers.services.position_history import local_today, store_positions

    if rows:
        store_positions(db, customer_id, rows, local_today(now), tracker=tracker, source="check")


def _position_row(row: CustomerTrackedKeyword, position: int | None, url: str | None) -> Any:
    from app.features.customers.services.position_history import PositionRow

    location = find_location(row.location)
    return PositionRow(
        keyword=row.keyword,
        position=position,
        location=location.prt_name if location else row.location,
        engine=position_engine(location, row.device) if location else "",
        url=url,
    )


def _mark_ok(row: CustomerTrackedKeyword, now: datetime) -> None:
    row.status, row.last_error, row.last_checked_at, row.updated_at = "active", None, now, now


def _mark_failed(row: CustomerTrackedKeyword, message: str, now: datetime) -> None:
    row.status, row.last_error, row.updated_at = "failed", str(message)[:500], now


def due_rows(
    db: Session,
    tracker: str,
    *,
    customer_id: str | None = None,
    keyword_ids: list[str] | None = None,
    limit: int | None = None,
) -> list[CustomerTrackedKeyword]:
    """De te controleren zoekwoorden (active of failed) van één tracker, per klant en oudste eerst."""
    query = db.query(CustomerTrackedKeyword).filter(
        CustomerTrackedKeyword.tracker == tracker,
        CustomerTrackedKeyword.status.in_(CHECK_STATUSES),
    )
    if customer_id is not None:
        query = query.filter(CustomerTrackedKeyword.customer_website_id == customer_id)
    if keyword_ids is not None:
        query = query.filter(CustomerTrackedKeyword.id.in_(list(keyword_ids) or [""]))
    query = query.order_by(CustomerTrackedKeyword.customer_website_id, CustomerTrackedKeyword.created_at,
                           CustomerTrackedKeyword.keyword_key)
    if limit is not None:
        query = query.limit(max(0, limit))
    return query.all()


# --- DataForSEO -------------------------------------------------------------------------------


def own_position(result: dict[str, Any] | None, own: str, depth: int) -> tuple[int | None, str | None]:
    """Positie (`rank_group`) en URL van de eerste gewone uitslag op het eigen domein, tot `depth`."""
    best: tuple[int, str] | None = None
    for item in (result or {}).get("items") or []:
        if not isinstance(item, dict) or item.get("type") != "organic":
            continue
        rank = item.get("rank_group")
        if isinstance(rank, bool) or not isinstance(rank, int) or rank < 1 or rank > min(depth, MAX_POSITION):
            continue
        url = item.get("url")
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            continue
        if is_own_domain(normalize_host(url), own) and (best is None or rank < best[0]):
            best = (rank, url)
    return (best[0], best[1]) if best else (None, None)


def post_checks(
    db: Session, customer: CustomerWebsite, rows: list[CustomerTrackedKeyword], *, client: Any = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """SERP-taken posten, per locatie en apparaat. Geeft `[{id, task_id}]` van de geposte taken;
    zoekwoorden zonder taak worden failed. Een fout van het hele verzoek gaat naar de aanroeper."""
    now = now or _now()
    groups: dict[tuple[int, str, str], list[CustomerTrackedKeyword]] = {}
    for row in rows:
        location = find_location(row.location)
        if location is None:
            _mark_failed(row, MESSAGES["no_location"], now)
            continue
        groups.setdefault((location.dataforseo_code, location.language, row.device), []).append(row)

    tasks: list[dict[str, Any]] = []
    for (code, language, device), group in groups.items():
        posted = dataforseo.post_tasks(
            [row.keyword for row in group], tag=f"posities:{customer.id}", location_code=code,
            language_code=language, device=device, depth=settings.rank_tracking_dataforseo_depth,
            client=client,
        )
        for row, task in zip(group, posted):
            if task.task_id:
                tasks.append({"id": row.id, "task_id": task.task_id})
            else:
                _mark_failed(row, task.error or "Taak niet aangemaakt bij DataForSEO.", now)
    db.flush()
    return tasks


@dataclass
class PollResult:
    pending: list[dict[str, Any]] = field(default_factory=list)
    stored: int = 0
    failed: int = 0


def poll_checks(
    db: Session, customer: CustomerWebsite, tasks: list[dict[str, Any]], *, give_up: bool,
    client: Any = None, now: datetime | None = None,
) -> PollResult:
    """Uitslagen ophalen die klaar zijn, posities opslaan. Met `give_up` worden taken die nog niet
    klaar zijn failed (na een uur). Fouten die niet tijdelijk zijn gaan naar de aanroeper."""
    now = now or _now()
    own = host_of(customer.base_url or "")
    depth = settings.rank_tracking_dataforseo_depth
    result = PollResult()
    rows_by_id = {row.id: row for row in db.query(CustomerTrackedKeyword).filter(
        CustomerTrackedKeyword.id.in_([t["id"] for t in tasks] or [""])).all()}
    positions: list[Any] = []
    checked: list[CustomerTrackedKeyword] = []
    for task in tasks:
        row = rows_by_id.get(task.get("id"))
        if row is None or row.status == "removed" or row.tracker != "dataforseo":
            continue  # intussen gestopt of naar een andere tracker
        try:
            outcome = dataforseo.get_task(task["task_id"], client=client)
        except DataForSeoServiceError as exc:
            if exc.code not in TRANSIENT_CODES:
                raise
            outcome = dataforseo.TaskResult(state="pending")
        if outcome.state == "pending":
            if give_up:
                _mark_failed(row, MESSAGES["timeout"], now)
                result.failed += 1
            else:
                result.pending.append(task)
            continue
        if outcome.state == "error":
            _mark_failed(row, outcome.error or "DataForSEO-fout.", now)
            result.failed += 1
            continue
        position, url = own_position(outcome.result, own, depth)
        positions.append(_position_row(row, position, url))
        checked.append(row)
    _store(db, customer.id, positions, "dataforseo", now)
    for row in checked:
        _mark_ok(row, now)
    result.stored = len(checked)
    db.flush()
    return result


# --- Ahrefs -----------------------------------------------------------------------------------


@dataclass
class AhrefsOutcome:
    units: int = 0
    stored: int = 0
    failed: int = 0
    skipped: int = 0  # niet gecontroleerd: past niet meer in het plafond


def estimate_units(count: int) -> int:
    return max(AHREFS_MIN_UNITS_PER_REQUEST, count * AHREFS_UNITS_PER_ROW)


def check_ahrefs(
    db: Session, customer: CustomerWebsite, rows: list[CustomerTrackedKeyword], *, budget: int,
    client: Any = None, now: datetime | None = None,
) -> AhrefsOutcome:
    """Posities uit Ahrefs voor de gegeven zoekwoorden van één klant, binnen `budget` units.

    Een fout die voor het hele bureau geldt (geen sleutel, geweigerd) gaat als `AhrefsServiceError`
    naar de aanroeper; een andere fout zet het deel op failed.
    """
    now = now or _now()
    outcome = AhrefsOutcome()
    target = host_of(customer.base_url or "")
    if not target:
        for row in rows:
            _mark_failed(row, "Deze klant heeft geen website-adres.", now)
        outcome.failed = len(rows)
        db.flush()
        return outcome

    by_country: dict[str, dict[str, list[CustomerTrackedKeyword]]] = {}
    for row in rows:
        location = find_location(row.location)
        if location is None:
            _mark_failed(row, MESSAGES["no_location"], now)
            outcome.failed += 1
            continue
        by_country.setdefault(location.ahrefs_country, {}).setdefault(row.keyword_key, []).append(row)

    for country, by_key in by_country.items():
        keys = list(by_key)
        for start in range(0, len(keys), AHREFS_CHUNK):
            chunk = keys[start:start + AHREFS_CHUNK]
            estimate = estimate_units(len(chunk))
            if outcome.units + estimate > budget:
                outcome.skipped += sum(len(by_key[k]) for k in keys[start:])
                break
            keywords = [by_key[key][0].keyword for key in chunk]
            try:
                answer = ahrefs.top10_keywords(target, country=country, limit=len(chunk), keywords=keywords,
                                               max_position=None, fields=TOP10_KEYWORD_URL_FIELDS, client=client)
            except AhrefsServiceError as exc:
                if exc.code in AHREFS_FATAL_CODES:
                    raise
                for key in chunk:
                    for row in by_key[key]:
                        _mark_failed(row, MESSAGES["ahrefs"].format(detail=exc), now)
                        outcome.failed += 1
                continue
            outcome.units += answer.units or estimate
            found: dict[str, tuple[int | None, str | None]] = {}
            for item in answer.rows:
                key = keyword_key(item.get("keyword"))
                rank = item.get("best_position")
                rank = int(rank) if isinstance(rank, (int, float)) and not isinstance(rank, bool) else None
                if rank is not None and not 1 <= rank <= MAX_POSITION:
                    rank = None
                url = item.get("best_position_url") if isinstance(item.get("best_position_url"), str) else None
                if key and (key not in found or (rank is not None and (found[key][0] or 999) > rank)):
                    found[key] = (rank, url if rank is not None else None)
            positions = []
            for key in chunk:
                rank, url = found.get(key, (None, None))
                for row in by_key[key]:
                    positions.append(_position_row(row, rank, url))
                    _mark_ok(row, now)
                    outcome.stored += 1
            _store(db, customer.id, positions, "ahrefs", now)
    db.flush()
    return outcome


__all__ = [
    "AhrefsOutcome",
    "PollResult",
    "check_ahrefs",
    "due_rows",
    "estimate_units",
    "own_position",
    "poll_checks",
    "post_checks",
]
