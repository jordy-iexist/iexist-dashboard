"""Monitoring › Controles: de lijst met runs en per run de top 10 per zoekwoord.

Alles komt uit wat een run al bewaart (`keywords`, `serp_tasks`, `pages`, `stats`); er gaat niets
naar DataForSEO.

- De nulmeting is de eerste geslaagde run van de klant (op `started_at`).
- De vorige run is de laatste geslaagde run van de klant die vóór deze run begon. De nulmeting
  heeft er dus geen.
- Zoekwoorden worden gematcht op `keyword_key`, pagina's op `page_key` (host zonder `www.` + pad
  zonder slash aan het eind). Een zoekwoord zonder top 10 in de vorige run (toen mislukt of
  later toegevoegd) wordt niet vergeleken: geen "nieuw" en geen uitgevallen pagina's.
- "Geen concurrent" volgt de *huidige* uitsluiting (`exclusions.py`), net als het overzicht.

De vergelijking zelf zit in pure functies (`keyword_history`, `serp_status`, …).
"""
from __future__ import annotations

from typing import Any, Callable

from sqlalchemy.orm import Session

from app.db.models import CompetitorMonitorChange, CompetitorMonitorRun, CustomerWebsite
from app.features.competitor_monitor.mappers import as_utc, to_change_out, to_run_out
from app.features.competitor_monitor.schemas import (
    ChangeOut,
    DroppedResult,
    KeywordHistory,
    KeywordSerp,
    RunDetailOut,
    RunListItem,
    RunPage,
    RunRef,
    RunResult,
    RunsOut,
)
from app.features.competitor_monitor.services import runs
from app.features.competitor_monitor.services.exclusions import monitor_excluded_check
from app.features.competitor_monitor.services.impact import IMPACT_RANK
from app.features.competitor_monitor.services.prioritize import page_key
from app.features.competitor_monitor.services.runner import is_own_domain, keyword_serp
from app.features.customers.rankings import keyword_key
from app.features.keywords.mappers import customer_domain

RUN_LIST_LIMIT = 100


# --- pure hulpfuncties -----------------------------------------------------------------------


def _page(url: str) -> str:
    """`page_key`, of de URL zelf als die geen sleutel oplevert."""
    return page_key(url) or url


def stored_serps(value: Any) -> list[KeywordSerp]:
    """`run.keywords` als `KeywordSerp`-lijst; onleesbare items vallen weg."""
    out: list[KeywordSerp] = []
    for raw in value if isinstance(value, list) else []:
        if not isinstance(raw, dict):
            continue
        try:
            out.append(KeywordSerp.model_validate(raw))
        except (ValueError, TypeError):
            continue
    return out


def stored_pages(value: Any) -> dict[str, RunPage] | None:
    """`run.pages` per `page_key`; None als de run geen ophaalstatus heeft bewaard."""
    if value is None:
        return None
    out: dict[str, RunPage] = {}
    for raw in value if isinstance(value, list) else []:
        if not isinstance(raw, dict):
            continue
        try:
            page = RunPage.model_validate(raw)
        except (ValueError, TypeError):
            continue
        out.setdefault(_page(page.url), page)
    return out


def serp_status(serp_tasks: Any, serps: list[KeywordSerp], own: str) -> list[tuple[KeywordSerp, bool, str | None]]:
    """Per gevolgd zoekwoord: de top 10 (leeg als die niet binnenkwam), gelukt en de foutmelding.

    De volgorde is die van `serp_tasks` (de gevolgde lijst bij het posten). Een taak die "ready"
    is maar nog niet in `run.keywords` staat (de run haalt nog uitslagen op), krijgt zijn top 10
    uit de taak zelf. Zonder `serp_tasks` (of zoekwoorden die er niet in staan): `run.keywords`,
    als gelukt.
    """
    by_key = {keyword_key(serp.keyword): serp for serp in serps}
    tasks = serp_tasks.get("tasks") if isinstance(serp_tasks, dict) else None
    out: list[tuple[KeywordSerp, bool, str | None]] = []
    seen: set[str] = set()
    for task in tasks if isinstance(tasks, list) else []:
        if not isinstance(task, dict) or not str(task.get("keyword") or "").strip():
            continue
        key = keyword_key(task["keyword"])
        if key in seen:
            continue
        seen.add(key)
        if task.get("state") == "ready":
            serp = by_key.get(key)
            if serp is None:
                try:
                    serp = keyword_serp(str(task["keyword"]), list(task.get("results") or []), own)
                except (ValueError, TypeError):
                    serp = KeywordSerp(keyword=str(task["keyword"]))
            out.append((serp, True, None))
        else:
            error = task.get("error") if task.get("state") == "error" else None
            out.append((KeywordSerp(keyword=str(task["keyword"])), False, str(error) if error else None))
    for serp in serps:
        key = keyword_key(serp.keyword)
        if key not in seen:
            seen.add(key)
            out.append((serp, True, None))
    return out


def keyword_history(
    current: KeywordSerp,
    previous: KeywordSerp | None,
    *,
    own: str,
    is_excluded: Callable[[str], bool],
    pages: dict[str, RunPage] | None,
    serp_ok: bool = True,
    serp_error: str | None = None,
) -> KeywordHistory:
    """De top 10 van één zoekwoord, vergeleken met de top 10 van de vorige run (`previous`; None
    = geen vorige top 10 voor dit zoekwoord, dan geen vergelijking)."""
    previous_positions: dict[str, int] = {}
    previous_entries: dict[str, Any] = {}
    if previous is not None:
        for entry in sorted(previous.results, key=lambda e: e.position):
            key = _page(entry.url)
            if key not in previous_positions:
                previous_positions[key] = entry.position
                previous_entries[key] = entry

    results: list[RunResult] = []
    current_keys: set[str] = set()
    for entry in sorted(current.results, key=lambda e: e.position) if serp_ok else []:
        key = _page(entry.url)
        current_keys.add(key)
        is_customer = is_own_domain(entry.domain, own)
        fetch, fetch_error = None, None
        status = pages.get(key) if pages is not None and not is_customer else None
        if status is not None:
            fetch = "ok" if status.ok else "blocked"
            fetch_error = None if status.ok else status.error
        results.append(RunResult(
            position=entry.position, url=entry.url, domain=entry.domain, title=entry.title,
            is_customer=is_customer, excluded=not is_customer and is_excluded(entry.domain),
            previous_position=previous_positions.get(key),
            is_new=previous is not None and key not in previous_positions,
            fetch=fetch, fetch_error=fetch_error,
        ))

    dropped: list[DroppedResult] = []
    if previous is not None and serp_ok:
        for key, entry in previous_entries.items():
            if key not in current_keys:
                dropped.append(DroppedResult(url=entry.url, domain=entry.domain, title=entry.title,
                                             previous_position=entry.position))
        dropped.sort(key=lambda d: (d.previous_position, d.url))

    return KeywordHistory(
        keyword=current.keyword,
        customer_position=current.customer_position if serp_ok else None,
        customer_url=current.customer_url if serp_ok else None,
        previous_customer_position=previous.customer_position if previous is not None else None,
        serp_ok=serp_ok,
        serp_error=serp_error,
        results=results,
        dropped=dropped,
    )


def sort_changes(changes: list[ChangeOut]) -> list[ChangeOut]:
    """Zoals het overzicht: impact hoog > middel > laag, dan nieuwste eerst."""
    return sorted(changes, key=lambda c: (IMPACT_RANK.get(c.impact, 3), -c.detected_at.timestamp(), c.id))


# --- met de database -------------------------------------------------------------------------


def _baseline_id(db: Session, customer_id: str) -> str | None:
    row = (
        db.query(CompetitorMonitorRun.id)
        .filter(CompetitorMonitorRun.customer_website_id == customer_id, CompetitorMonitorRun.status == "done")
        .order_by(CompetitorMonitorRun.started_at.asc(), CompetitorMonitorRun.id.asc())
        .first()
    )
    return row[0] if row is not None else None


def _previous_run(db: Session, run: CompetitorMonitorRun) -> CompetitorMonitorRun | None:
    return (
        db.query(CompetitorMonitorRun)
        .filter(
            CompetitorMonitorRun.customer_website_id == run.customer_website_id,
            CompetitorMonitorRun.status == "done",
            CompetitorMonitorRun.started_at < run.started_at,
            CompetitorMonitorRun.id != run.id,
        )
        .order_by(CompetitorMonitorRun.started_at.desc(), CompetitorMonitorRun.id.desc())
        .first()
    )


def list_runs(db: Session, customer: CustomerWebsite, limit: int = RUN_LIST_LIMIT) -> RunsOut:
    """Alle runs van de klant (hooguit `limit`), de nieuwste eerst. Een vastgelopen run wordt
    eerst `failed` (zoals bij het overzicht)."""
    runs.recover_stale_runs(db, customer.id)
    rows = (
        db.query(CompetitorMonitorRun)
        .filter(CompetitorMonitorRun.customer_website_id == customer.id)
        .order_by(CompetitorMonitorRun.started_at.desc(), CompetitorMonitorRun.id.desc())
        .limit(limit)
        .all()
    )
    baseline = _baseline_id(db, customer.id)
    return RunsOut(runs=[
        RunListItem(**to_run_out(row).model_dump(), is_baseline=row.id == baseline) for row in rows
    ])


def run_detail(db: Session, customer: CustomerWebsite, run_id: str) -> RunDetailOut | None:
    """De top 10 per zoekwoord van één run, vergeleken met de vorige run, en de wijzigingen van
    de run (ook de genegeerde). None als de run niet bestaat of van een andere klant is."""
    runs.recover_stale_runs(db, customer.id)
    run = db.get(CompetitorMonitorRun, run_id)
    if run is None or run.customer_website_id != customer.id:
        return None
    own = customer_domain(customer)
    previous = _previous_run(db, run)
    previous_serps = {keyword_key(serp.keyword): serp for serp in stored_serps(previous.keywords)} if previous else {}
    is_excluded = monitor_excluded_check(db, customer)
    pages = stored_pages(run.pages)

    keywords = [
        keyword_history(serp, previous_serps.get(keyword_key(serp.keyword)), own=own, is_excluded=is_excluded,
                        pages=pages, serp_ok=ok, serp_error=error)
        for serp, ok, error in serp_status(run.serp_tasks, stored_serps(run.keywords), own)
    ]
    rows = (
        db.query(CompetitorMonitorChange)
        .filter(CompetitorMonitorChange.run_id == run.id, CompetitorMonitorChange.customer_website_id == customer.id)
        .all()
    )
    return RunDetailOut(
        run=to_run_out(run),
        is_baseline=run.id == _baseline_id(db, customer.id),
        previous_run=RunRef(id=previous.id, started_at=as_utc(previous.started_at)) if previous else None,
        has_page_status=run.pages is not None,
        keywords=keywords,
        changes=sort_changes([to_change_out(row) for row in rows]),
    )


__all__ = [
    "RUN_LIST_LIMIT",
    "keyword_history",
    "list_runs",
    "run_detail",
    "serp_status",
    "sort_changes",
    "stored_pages",
    "stored_serps",
]
