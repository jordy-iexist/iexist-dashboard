"""De stappen van de pagina Zoekwoorden: per stap de stand, uit de bestaande rijen.

Twee delen:
- `gather`: leest de rijen van één klant en zet ze om in `StepInputs` (gewone waarden). Alleen
  lezen: geen commit, geen herstel van vastgelopen runs (`recover_stale_*`) en geen verversing.
  Daarom worden de GET-handlers van de schermen hier niet aangeroepen: die van Concurrenten plant
  zelf een verversing in als de momentopname verlopen is.
- `build_steps`: puur, zonder database; maakt van `StepInputs` de kaarten en de volgende stap.

Een run die "bezig" is maar geen levensteken meer gaf (ouder dan de grens van het eigen scherm),
toont hier als `failed` met "De vorige poging is onderbroken."; de rij zelf blijft ongewijzigd.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db.models import (
    CompetitorMonitorSettings,
    CustomerCompetitorOverview,
    CustomerKeywordDetail,
    CustomerKeywordGap,
    CustomerKeywordOpportunities,
    CustomerKeywordResearch,
    CustomerKeywordThemeMap,
    CustomerWebsite,
)
from app.features.competitor_monitor.mappers import as_utc
from app.features.competitor_monitor.services import runs as monitor_runs
from app.features.competitor_monitor.services.history import stored_serps
from app.features.competitor_monitor.services.overview import frequency_of
from app.features.competitor_monitor.services.selection import stored_keywords
from app.features.keywords import research_mappers
from app.features.keywords.gap_mappers import scan_top5
from app.features.keywords.gap_router import STALE_RUN_AFTER as GAP_STALE_AFTER
from app.features.keywords.gap_schemas import ACTIVE_GAP_STATUSES, MIN_COMPETITORS
from app.features.keywords.mappers import customer_domain, service_names, snapshot_of
from app.features.keywords.opportunity_mappers import usable_gap
from app.features.keywords.opportunity_router import STALE_RUN_AFTER as OPPORTUNITY_STALE_AFTER
from app.features.keywords.opportunity_schemas import ACTIVE_OPPORTUNITY_STATUSES
from app.features.keywords.research_router import STALE_RUN_AFTER as RESEARCH_STALE_AFTER
from app.features.keywords.research_schemas import ACTIVE_RESEARCH_STATUSES
from app.features.keywords.router import STALE_RUN_AFTER as SCAN_STALE_AFTER
from app.features.keywords.schemas import ACTIVE_OVERVIEW_STATUSES
from app.features.keywords.services import collect
from app.features.keywords.steps_schemas import OPTIONAL_STEPS, STEP_ORDER, Step, StepsOverview
from app.features.keywords.theme_router import STALE_RUN_AFTER as THEME_STALE_AFTER
from app.features.keywords.theme_schemas import ACTIVE_THEME_MAP_STATUSES
from app.features.launch_checklist.services.scan_recovery import is_older_than
from app.services import ahrefs

TIMEZONE = ZoneInfo("Europe/Amsterdam")

STALE_DETAIL = "De vorige poging is onderbroken."
FAILED_DETAIL = "De laatste poging is mislukt."
NO_AHREFS_DETAIL = "Ahrefs is niet gekoppeld."
NO_WEBSITE_DETAIL = "Vul eerst het website-adres in bij het klantprofiel."
NO_SERVICES_DETAIL = "Nog geen diensten ingevuld"
NO_SOURCES_DETAIL = "Nog geen bron: vul eerst de diensten in het klantprofiel in"
RESEARCH_STALE_DETAIL = "Bijwerken: de content gap of de kansen zijn nieuwer"
NO_KEYWORDS_DETAIL = "Nog geen zoekwoorden gekozen"
FREQUENCY_OFF_DETAIL = "Frequentie staat op Uit"
MONITOR_FAILED_DETAIL = "De laatste controle is mislukt."
SCAN_MONITOR_DETAIL = "Op basis van Monitoring"
SCAN_AHREFS_DETAIL = "Nog niet op basis van Monitoring: vernieuw om de controle van {date} te gebruiken"
SCAN_NEWER_DETAIL = "Er is een nieuwere controle van {date}: vernieuw om die te gebruiken"
TOO_FEW_COMPETITORS_DETAIL = f"Minder dan {MIN_COMPETITORS} concurrenten in de top 5 van Concurrenten"

# Stappen die Ahrefs en een website-adres nodig hebben om te kunnen starten.
_AHREFS_STEPS: frozenset[str] = frozenset({"research", "competitors", "content_gap", "theme_map", "opportunities"})


# --- invoer ----------------------------------------------------------------------------------


@dataclass
class RunInfo:
    """Stand van één rij met een run (status + levensteken), al beoordeeld op vastlopen."""

    status: str | None = None
    completed_at: datetime | None = None
    active: bool = False  # status is een van de "bezig"-statussen van het scherm
    stale: bool = False  # bezig, maar het levensteken is ouder dan de grens


@dataclass
class StepInputs:
    services: int = 0
    ahrefs_configured: bool = True
    has_website: bool = True
    research: RunInfo | None = None
    research_has_sources: bool = True
    research_stale: bool = False
    monitor_frequency: str = "off"
    monitor_keywords: int = 0
    monitor_active: RunInfo | None = None  # alleen een actieve run
    monitor_last_failed: bool = False  # de laatste run is mislukt
    monitor_done_at: datetime | None = None  # einde van de laatste geslaagde controle
    usable_monitor_id: str | None = None  # de laatste geslaagde controle, als die bruikbaar is
    usable_monitor_at: datetime | None = None
    scan: RunInfo | None = None
    scan_basis: str | None = None  # overlap_basis van de momentopname
    scan_monitor_id: str | None = None
    scan_monitor_at: datetime | None = None
    scan_too_few: bool = False  # voltooide scan, maar te weinig concurrenten in de top 5
    scan_usable: bool = False  # er is een voltooide scan voor dit domein (`scan_top5`)
    gap: RunInfo | None = None
    theme_map: RunInfo | None = None
    opportunities: RunInfo | None = None
    details_completed: int = 0
    details_last: datetime | None = None


# --- puur: van invoer naar kaarten -----------------------------------------------------------


def format_date(value: datetime) -> str:
    """dd-mm-jjjj in Nederlandse tijd."""
    value = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    return value.astimezone(TIMEZONE).strftime("%d-%m-%Y")


def _run_state(run: RunInfo | None) -> tuple[str, str | None]:
    """Stand en melding van een gewone run: geen rij of idle = todo, bezig (of onderbroken),
    voltooid of mislukt."""
    if run is None or not run.status or run.status == "idle":
        return "todo", None
    if run.active:
        return ("failed", STALE_DETAIL) if run.stale else ("running", None)
    if run.status == "completed":
        return "done", None
    if run.status == "failed":
        return "failed", FAILED_DETAIL
    return "todo", None


def _run_step(key: str, run: RunInfo | None) -> Step:
    state, detail = _run_state(run)
    return Step(key=key, state=state, detail=detail, completed_at=as_utc(run.completed_at) if run else None)


def _profile(inputs: StepInputs) -> Step:
    count = inputs.services
    if count:
        return Step(key="profile", state="done", detail=f"{count} dienst" if count == 1 else f"{count} diensten",
                    count=count)
    return Step(key="profile", state="todo", detail=NO_SERVICES_DETAIL, count=0)


def _research(inputs: StepInputs) -> Step:
    step = _run_step("research", inputs.research)
    if step.state == "done" and inputs.research_stale:
        step.detail = RESEARCH_STALE_DETAIL
    elif step.state in ("todo", "failed") and inputs.ahrefs_configured and not inputs.research_has_sources:
        step.state, step.blocked_by, step.detail = "blocked", "profile", NO_SOURCES_DETAIL
    return step


def _monitoring(inputs: StepInputs) -> Step:
    step = Step(key="monitoring", completed_at=as_utc(inputs.monitor_done_at), count=inputs.monitor_keywords)
    active = inputs.monitor_active
    if active is not None:
        step.state, step.detail = ("failed", STALE_DETAIL) if active.stale else ("running", None)
        return step
    step.state = "done" if inputs.monitor_done_at is not None else "todo"
    if not inputs.monitor_keywords:
        step.detail = NO_KEYWORDS_DETAIL
    elif inputs.monitor_frequency == "off":
        step.detail = FREQUENCY_OFF_DETAIL
    elif step.state == "todo" and inputs.monitor_last_failed:
        step.detail = MONITOR_FAILED_DETAIL
    return step


def _competitors(inputs: StepInputs) -> Step:
    step = _run_step("competitors", inputs.scan)
    if step.state != "done":
        return step
    usable_at = as_utc(inputs.usable_monitor_at)
    if inputs.scan_basis == "monitor":
        used_at = as_utc(inputs.scan_monitor_at)
        newer = (
            inputs.usable_monitor_id is not None and usable_at is not None
            and inputs.usable_monitor_id != inputs.scan_monitor_id
            and (used_at is None or usable_at > used_at)
        )
        step.detail = SCAN_NEWER_DETAIL.format(date=format_date(usable_at)) if newer else SCAN_MONITOR_DETAIL
    elif inputs.usable_monitor_id is not None and usable_at is not None:
        step.detail = SCAN_AHREFS_DETAIL.format(date=format_date(usable_at))
    return step


def _needs_scan(key: str, inputs: StepInputs) -> Step:
    """Content gap en Themakaart: eerst een voltooide concurrentenscan met genoeg concurrenten."""
    step = _run_step(key, inputs.gap if key == "content_gap" else inputs.theme_map)
    if step.state in ("todo", "failed") and (not inputs.scan_usable or inputs.scan_too_few):
        step.state, step.blocked_by = "blocked", "competitors"
        step.detail = TOO_FEW_COMPETITORS_DETAIL if inputs.scan_usable else None
    return step


def _detail(inputs: StepInputs) -> Step:
    count = inputs.details_completed
    return Step(key="detail", state="done" if count else "todo", count=count,
                completed_at=as_utc(inputs.details_last) if count else None)


def build_steps(inputs: StepInputs) -> StepsOverview:
    """De kaarten in `STEP_ORDER` en de volgende stap."""
    built = {
        "profile": _profile(inputs),
        "research": _research(inputs),
        "monitoring": _monitoring(inputs),
        "competitors": _competitors(inputs),
        "content_gap": _needs_scan("content_gap", inputs),
        "theme_map": _needs_scan("theme_map", inputs),
        "opportunities": _run_step("opportunities", inputs.opportunities),
        "detail": _detail(inputs),
    }
    steps: list[Step] = []
    for key in STEP_ORDER:
        step = built[key]
        step.optional = key in OPTIONAL_STEPS
        # Zonder Ahrefs of website-adres kan de stap niet starten: zeg dat op de kaart.
        if key in _AHREFS_STEPS and step.state == "todo" and step.detail is None:
            if not inputs.ahrefs_configured:
                step.detail = NO_AHREFS_DETAIL
            elif not inputs.has_website:
                step.detail = NO_WEBSITE_DETAIL
        steps.append(step)
    upcoming = next(
        (s.key for s in steps if not s.optional and s.state not in ("done", "blocked")), None
    )
    return StepsOverview(steps=steps, next=upcoming)


# --- lezen uit de database -------------------------------------------------------------------


def _run_info(row, active_statuses: frozenset[str], stale_after: timedelta, now: datetime) -> RunInfo | None:
    if row is None:
        return None
    active = row.status in active_statuses
    return RunInfo(
        status=row.status,
        completed_at=as_utc(row.completed_at),
        active=active,
        stale=active and is_older_than(row.updated_at, stale_after, now=now),
    )


def _has_research_source(customer: CustomerWebsite, gap: CustomerKeywordGap | None,
                         opportunities: CustomerKeywordOpportunities | None) -> bool:
    """De bron-controle van `research_mappers.blocked_of`, zonder Search Console te raadplegen.

    Waarom: `research_mappers.gsc_state` kan de lijst properties bij Google ophalen (een
    netwerkaanroep); deze pagina leest alleen. Search Console telt hier dus alleen mee als er
    een property is ingesteld bij de klant.
    """
    domain = customer_domain(customer)
    return bool(
        service_names(customer)
        or usable_gap(gap, domain) is not None
        or research_mappers.usable_opportunities(opportunities, domain) is not None
        or (customer.gsc_property or "").strip()
    )


def gather(db: Session, customer: CustomerWebsite, *, now: datetime | None = None) -> StepInputs:
    """Alle invoer voor `build_steps` van één klant; schrijft niets."""
    now = now or datetime.now(timezone.utc)
    cid = customer.id
    domain = customer_domain(customer)
    scan = db.get(CustomerCompetitorOverview, cid)
    research = db.get(CustomerKeywordResearch, cid)
    gap = db.get(CustomerKeywordGap, cid)
    theme_map = db.get(CustomerKeywordThemeMap, cid)
    opportunities = db.get(CustomerKeywordOpportunities, cid)
    monitor_settings = db.get(CompetitorMonitorSettings, cid)

    inputs = StepInputs(
        services=len(service_names(customer)),
        ahrefs_configured=ahrefs.is_configured(),
        has_website=bool(domain),
        research=_run_info(research, ACTIVE_RESEARCH_STATUSES, RESEARCH_STALE_AFTER, now),
        research_has_sources=_has_research_source(customer, gap, opportunities),
        research_stale=research_mappers.is_stale(research, research_mappers.snapshot_of(research), domain,
                                                 gap=gap, opportunities=opportunities),
        monitor_frequency=frequency_of(monitor_settings),
        monitor_keywords=len(stored_keywords(monitor_settings.keywords if monitor_settings else None)),
        scan=_run_info(scan, ACTIVE_OVERVIEW_STATUSES, SCAN_STALE_AFTER, now),
        gap=_run_info(gap, ACTIVE_GAP_STATUSES, GAP_STALE_AFTER, now),
        theme_map=_run_info(theme_map, ACTIVE_THEME_MAP_STATUSES, THEME_STALE_AFTER, now),
        opportunities=_run_info(opportunities, ACTIVE_OPPORTUNITY_STATUSES, OPPORTUNITY_STALE_AFTER, now),
    )

    # Monitoring: een actieve run, de laatste run en de laatste geslaagde controle.
    active = monitor_runs.active_run(db, cid)
    if active is not None:
        inputs.monitor_active = RunInfo(
            status=active.status, active=True,
            stale=is_older_than(active.updated_at, monitor_runs.STALE_RUN_AFTER, now=now),
        )
    last = monitor_runs.last_run(db, cid)
    inputs.monitor_last_failed = last is not None and last.status == "failed"
    done = monitor_runs.latest_done_run(db, cid)
    if done is not None:
        done_at = as_utc(done.finished_at) or as_utc(done.started_at)
        inputs.monitor_done_at = done_at
        if done_at is not None:
            sample = collect.MonitorSample(run_id=done.id, run_at=done_at, serps=stored_serps(done.keywords))
            if collect.usable_monitor(sample, customer=domain, now=now):
                inputs.usable_monitor_id, inputs.usable_monitor_at = done.id, done_at

    # Concurrenten: de basis van de momentopname en of de content gap kan starten. Dezelfde
    # scan-regels als `gap_mappers.blocked_of`, zonder de Ahrefs-controle (die staat als
    # melding op de kaart, het is geen eerdere stap).
    snapshot = snapshot_of(scan)
    if snapshot is not None:
        inputs.scan_basis = snapshot.overlap_basis
        inputs.scan_monitor_id = snapshot.monitor_run_id
        inputs.scan_monitor_at = as_utc(snapshot.monitor_run_at)
    top5 = scan_top5(scan, domain)
    inputs.scan_usable = top5 is not None
    inputs.scan_too_few = top5 is not None and len(top5) < MIN_COMPETITORS

    # Zoekwoorddetail: uitgewerkte zoekwoorden (met een voltooid resultaat).
    count, last_completed = (
        db.query(func.count(CustomerKeywordDetail.id), func.max(CustomerKeywordDetail.completed_at))
        .filter(CustomerKeywordDetail.customer_website_id == cid, CustomerKeywordDetail.completed_at.isnot(None))
        .one()
    )
    inputs.details_completed = int(count or 0)
    inputs.details_last = as_utc(last_completed)
    return inputs


def steps_of(db: Session, customer: CustomerWebsite, *, now: datetime | None = None) -> StepsOverview:
    return build_steps(gather(db, customer, now=now))


__all__ = ["RunInfo", "StepInputs", "build_steps", "format_date", "gather", "steps_of"]
