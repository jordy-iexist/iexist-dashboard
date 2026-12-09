"""De fases van de pagina Werkwijze: per stap de stand, uit de bestaande rijen.

Twee delen, net als `keywords/services/steps.py`:
- `gather`: leest de rijen van één klant en zet ze om in `PhaseInputs` (gewone waarden). Alleen
  lezen: geen commit, geen herstel van vastgelopen runs (`recover_stale_*`), geen verversing,
  geen Search Console (`research_mappers.gsc_state`) en geen `sync_board` van de werkvoorraad.
  Fase 3 (onderzoek) komt uit `steps_of` van Zoekwoorden, dat dezelfde regels volgt.
- `build_phases`: puur, zonder database; maakt van `PhaseInputs` de fases en de volgende stap.

Een run die "bezig" is maar geen levensteken meer gaf (ouder dan de grens van het eigen scherm),
toont hier als `failed` met "De vorige poging is onderbroken."; de rij zelf blijft ongewijzigd.

Fase 2 (nulmeting) telt per kwartaal: een uitvoering uit een eerder kwartaal zet de stap weer
open, met "Laatst op dd-mm-jjjj (vorig kwartaal)". Fase 4 (plannen) ook: alleen voorstellen van
dit kwartaal tellen; een gedeeld voorstel van eerder staat als melding bij `proposal`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db.models import (
    Blog,
    CompetitorAnalysis,
    ContentBrief,
    CustomerAiVisibility,
    CustomerRankSnapshot,
    CustomerWebsite,
    LaunchContentSuggestion,
    LaunchScan,
    MonthlyReport,
    Proposal,
    SiteChange,
    WordPressSite,
    WorkItem,
)
from app.features.ai_visibility.schemas import ACTIVE_STATUSES as ACTIVE_AI_STATUSES
from app.features.ai_visibility.services.runs import STALE_RUN_AFTER as AI_STALE_AFTER
from app.features.keywords.services.steps import (
    FAILED_DETAIL,
    STALE_DETAIL,
    RunInfo,
    StepInputs,
    _run_info,
    _run_state,
    build_steps,
    format_date,
    steps_of,
)
from app.features.keywords.steps_schemas import Step
from app.features.launch_checklist.schemas import ACTIVE_STATUSES as ACTIVE_SCAN_STATUSES
from app.features.launch_checklist.services.golive_checklist import PHASE as GOLIVE_PHASE
from app.features.launch_checklist.services.quarterly_checklist import period_of
from app.features.launch_checklist.services.scan_recovery import (
    SCAN_MAX_AGE,
    STALE_SCAN_AFTER,
    as_utc,
    is_older_than,
)
from app.features.monthly_report.router import STALE_REPORT_AFTER
from app.features.monthly_report.schemas import ACTIVE_REPORT_STATUSES
from app.features.monthly_report.services.periods import month_of, parse_month, previous_month, today_local
from app.features.proposals.services.state import (
    STALE_WRITING_AFTER,
    STATUS_ANSWERED,
    STATUS_CONCEPT,
    STATUS_FAILED,
    STATUS_SHARED,
    STATUS_WRITING,
)
from app.features.werkwijze.schemas import (
    NEXT_PHASES,
    ONGOING_PHASES,
    OPTIONAL_STEPS,
    PHASE_ORDER,
    PHASE_STEPS,
    NextStep,
    WorkflowOverview,
    WorkflowPhase,
    WorkflowStep,
)
from app.features.work_queue.services.types import STATUS_KANS, STATUS_VOORSTEL
from app.features.launch_checklist.services.gsc_enrich import resolve_property
from app.services import ahrefs
from app.services.search_console import client as gsc
from app.services.search_console.client import SearchConsoleServiceError
from app.services.search_console.sites import cached_sites
from app.services.site_matching import match_customer_ids

# De nulmeting (SEO/GEO-scan) is fase 1 van de livegang-scans.
SEO_GEO_PHASE = 1
CONNECTIONS_TOTAL = 4

PREVIOUS_QUARTER_DETAIL = "Laatst op {date} (vorig kwartaal)"
PREVIOUS_PROPOSAL_DETAIL = "Laatst gedeeld op {date} (vorig kwartaal)"
CONNECTIONS_DETAIL = "{linked} van {total} gekoppeld"
GSC_LINKED_DETAIL = "Gekoppeld"
GSC_NOT_LINKED_DETAIL = "Niet gekoppeld"
CONCEPT_DETAIL = "Concept klaar, nog niet gedeeld"
WAITING_DETAIL = "Wacht op antwoord van de klant"
POSITIONS_DETAIL = "Bijgewerkt op {date}"
POSITIONS_NONE_DETAIL = "Nog niet opgehaald"
POSITIONS_UNTRACKED_DETAIL = "Niet gevolgd in ProRankTracker"
POSITIONS_FAILED_DETAIL = "De laatste ophaalpoging is mislukt."
REPORT_SHARED_DETAIL = "{month} verstuurd op {date}"
REPORT_COMPLETED_DETAIL = "{month} klaar op {date}, nog niet verstuurd"
REPORT_MISSING_DETAIL = "{month}: nog niet gemaakt"

MONTH_NAMES: tuple[str, ...] = (
    "januari", "februari", "maart", "april", "mei", "juni",
    "juli", "augustus", "september", "oktober", "november", "december",
)


# --- invoer ----------------------------------------------------------------------------------


def _default_keyword_steps() -> list[Step]:
    return build_steps(StepInputs()).steps


@dataclass
class ProposalInfo:
    """Het laatste voorstel van de klant."""

    status: str
    shared_at: datetime | None = None
    submitted_at: datetime | None = None
    stale: bool = False  # `writing` zonder levensteken


@dataclass
class Tally:
    """Aantal afgeronde stukken en het laatste moment (fase uitvoeren)."""

    count: int = 0
    last: datetime | None = None


@dataclass
class PhaseInputs:
    now: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    # Zoekwoorden (`steps_of`): `profile` gaat naar inrichten, de rest naar onderzoek.
    keyword_steps: list[Step] = field(default_factory=_default_keyword_steps)
    # inrichten
    gsc_linked: bool = False
    prt_linked: bool = False
    wordpress_linked: bool = False
    ahrefs_configured: bool = False
    golive: RunInfo | None = None
    # nulmeting
    seo_geo_scan: RunInfo | None = None
    ai_visibility: RunInfo | None = None
    # plannen
    chosen_this_quarter: bool = False  # voorstel (niet mislukt) dit kwartaal of een kaart In voorstel
    open_kansen: int = 0
    proposal: ProposalInfo | None = None  # het laatste voorstel van dit kwartaal
    previous_proposal_shared_at: datetime | None = None  # het laatste gedeelde voorstel van eerder
    # uitvoeren
    top10: Tally = field(default_factory=Tally)
    briefs: Tally = field(default_factory=Tally)
    blogs: Tally = field(default_factory=Tally)
    changes: Tally = field(default_factory=Tally)
    open_suggestions: int = 0
    # meten
    rank_state: str | None = None
    rank_fetched_at: datetime | None = None
    report_month: str = ""  # de vorige kalendermaand, "YYYY-MM"
    report: RunInfo | None = None
    report_shared_at: datetime | None = None


# --- puur: van invoer naar fases -------------------------------------------------------------


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def _month_name(month: str) -> str:
    try:
        return MONTH_NAMES[parse_month(month)[1] - 1]
    except ValueError:
        return month


def _from_keyword(step: Step) -> WorkflowStep:
    return WorkflowStep(**step.model_dump(exclude={"optional"}))


def _run_step(key: str, run: RunInfo | None) -> WorkflowStep:
    state, detail = _run_state(run)
    return WorkflowStep(key=key, state=state, detail=detail, completed_at=as_utc(run.completed_at) if run else None)


def _this_quarter(key: str, run: RunInfo | None, now: datetime) -> WorkflowStep:
    """Nulmeting: alleen gedaan als de laatste voltooiing in het huidige kwartaal valt."""
    step = _run_step(key, run)
    if step.state == "done" and step.completed_at is not None and period_of(step.completed_at) != period_of(now):
        step.state = "todo"
        step.detail = PREVIOUS_QUARTER_DETAIL.format(date=format_date(step.completed_at))
    return step


def _connections(inputs: PhaseInputs) -> WorkflowStep:
    linked = sum((inputs.gsc_linked, inputs.prt_linked, inputs.wordpress_linked, inputs.ahrefs_configured))
    return WorkflowStep(
        key="connections",
        state="done" if inputs.gsc_linked and inputs.prt_linked else "todo",
        detail=CONNECTIONS_DETAIL.format(linked=linked, total=CONNECTIONS_TOTAL),
        count=linked,
    )


def _choose(inputs: PhaseInputs) -> WorkflowStep:
    count = inputs.open_kansen
    detail = f"{_plural(count, 'kans', 'kansen')} op het bord" if count else "Geen kansen op het bord"
    return WorkflowStep(key="choose", state="done" if inputs.chosen_this_quarter else "todo", detail=detail,
                        count=count)


def _proposal(inputs: PhaseInputs, choose: WorkflowStep) -> WorkflowStep:
    step = WorkflowStep(key="proposal")
    proposal = inputs.proposal
    if proposal is None:
        if choose.state != "done":
            step.state, step.blocked_by = "blocked", "choose"
        previous = as_utc(inputs.previous_proposal_shared_at)
        if previous is not None:
            step.completed_at = previous
            step.detail = PREVIOUS_PROPOSAL_DETAIL.format(date=format_date(previous))
        return step
    step.completed_at = as_utc(proposal.shared_at)
    if proposal.status == STATUS_WRITING:
        step.state, step.detail = ("failed", STALE_DETAIL) if proposal.stale else ("running", None)
    elif proposal.status == STATUS_CONCEPT:
        step.detail = CONCEPT_DETAIL
    elif proposal.status in (STATUS_SHARED, STATUS_ANSWERED):
        step.state = "done"
    elif proposal.status == STATUS_FAILED:
        step.state, step.detail = "failed", FAILED_DETAIL
    return step


def _approval(inputs: PhaseInputs, proposal_step: WorkflowStep) -> WorkflowStep:
    step = WorkflowStep(key="approval")
    proposal = inputs.proposal
    if proposal_step.state != "done" or proposal is None:
        step.state, step.blocked_by = "blocked", "proposal"
        return step
    if proposal.status == STATUS_ANSWERED:
        step.state, step.completed_at = "done", as_utc(proposal.submitted_at)
    else:
        step.detail = WAITING_DETAIL
    return step


def _tally(key: str, tally: Tally, detail: str | None = None) -> WorkflowStep:
    return WorkflowStep(key=key, state="done" if tally.count else "todo", count=tally.count,
                        completed_at=as_utc(tally.last) if tally.count else None, detail=detail)


def _positions(inputs: PhaseInputs) -> WorkflowStep:
    fetched = as_utc(inputs.rank_fetched_at)
    if inputs.rank_state is None:
        return WorkflowStep(key="positions", detail=POSITIONS_NONE_DETAIL)
    if inputs.rank_state == "ok":
        return WorkflowStep(key="positions", state="done", completed_at=fetched,
                            detail=POSITIONS_DETAIL.format(date=format_date(fetched)) if fetched else None)
    if inputs.rank_state == "error":
        return WorkflowStep(key="positions", state="failed", detail=POSITIONS_FAILED_DETAIL)
    return WorkflowStep(key="positions", detail=POSITIONS_UNTRACKED_DETAIL)


def _report(inputs: PhaseInputs) -> WorkflowStep:
    step = _run_step("report", inputs.report)
    month = _month_name(inputs.report_month)
    shared = as_utc(inputs.report_shared_at)
    if step.state == "done":
        if shared is not None:
            step.detail = REPORT_SHARED_DETAIL.format(month=month, date=format_date(shared))
        elif step.completed_at is not None:
            step.detail = REPORT_COMPLETED_DETAIL.format(month=month, date=format_date(step.completed_at))
    elif step.state == "todo":
        step.detail = REPORT_MISSING_DETAIL.format(month=month)
    return step


def _phase_state(key: str, steps: list[WorkflowStep], next_step: NextStep | None) -> str:
    required = [s for s in steps if not s.optional]
    if all(s.state == "done" for s in required):
        return "done"
    if next_step is not None and next_step.phase == key:
        return "current"
    if key in ONGOING_PHASES and any(s.state == "done" for s in steps):
        return "ongoing"
    return "todo"


def build_phases(inputs: PhaseInputs) -> WorkflowOverview:
    """De fases in `PHASE_ORDER` met hun stappen in `PHASE_STEPS`, en de volgende stap."""
    now = as_utc(inputs.now)
    keyword = {s.key: _from_keyword(s) for s in inputs.keyword_steps}
    choose = _choose(inputs)
    proposal = _proposal(inputs, choose)
    built: dict[str, WorkflowStep] = {
        **keyword,
        "connections": _connections(inputs),
        "livegang": _run_step("livegang", inputs.golive),
        "seo_geo_scan": _this_quarter("seo_geo_scan", inputs.seo_geo_scan, now),
        "search_console": WorkflowStep(
            key="search_console", detail=GSC_LINKED_DETAIL if inputs.gsc_linked else GSC_NOT_LINKED_DETAIL,
        ),
        "ai_visibility": _this_quarter("ai_visibility", inputs.ai_visibility, now),
        "choose": choose,
        "proposal": proposal,
        "approval": _approval(inputs, proposal),
        "top10": _tally("top10", inputs.top10),
        "briefs": _tally("briefs", inputs.briefs),
        "blogs": _tally("blogs", inputs.blogs),
        "changes": _tally(
            "changes", inputs.changes,
            detail=f"{_plural(inputs.open_suggestions, 'open voorstel', 'open voorstellen')}"
            if inputs.open_suggestions else None,
        ),
        "positions": _positions(inputs),
        "analytics": WorkflowStep(key="analytics"),
        "report": _report(inputs),
    }

    grouped: dict[str, list[WorkflowStep]] = {}
    for phase in PHASE_ORDER:
        steps = []
        for key in PHASE_STEPS[phase]:
            step = built.get(key) or WorkflowStep(key=key)
            step.optional = key in OPTIONAL_STEPS
            steps.append(step)
        grouped[phase] = steps

    upcoming = next(
        (
            NextStep(phase=phase, step=s.key)
            for phase in NEXT_PHASES
            for s in grouped[phase]
            if not s.optional and s.state not in ("done", "blocked")
        ),
        None,
    )
    phases = []
    for phase in PHASE_ORDER:
        steps = grouped[phase]
        required = [s for s in steps if not s.optional]
        phases.append(WorkflowPhase(
            key=phase, state=_phase_state(phase, steps, upcoming),
            done_count=sum(1 for s in required if s.state == "done"), total=len(required), steps=steps,
        ))
    return WorkflowOverview(phases=phases, next=upcoming)


# --- lezen uit de database -------------------------------------------------------------------


def _scan_info(db: Session, customer_id: str, phase: int, now: datetime) -> RunInfo | None:
    """Laatste scan van een fase (geannuleerde tellen niet), met het einde van de laatste voltooide.

    Vastgelopen volgens `scan_recovery.recover_stale_scan`: `pending` op `created_at`, de andere
    actieve statussen op `updated_at`.
    """
    base = db.query(LaunchScan).filter(LaunchScan.customer_website_id == customer_id, LaunchScan.phase == phase)
    latest = base.filter(LaunchScan.status != "canceled").order_by(LaunchScan.created_at.desc()).first()
    if latest is None:
        return None
    completed = latest if latest.status == "completed" else (
        base.filter(LaunchScan.status == "completed").order_by(LaunchScan.created_at.desc()).first()
    )
    active = latest.status in ACTIVE_SCAN_STATUSES
    if latest.status == "pending":
        stale = is_older_than(latest.created_at, SCAN_MAX_AGE, now=now)
    else:
        stale = active and is_older_than(latest.updated_at, STALE_SCAN_AFTER, now=now)
    return RunInfo(
        status=latest.status,
        completed_at=as_utc(completed.completed_at or completed.created_at) if completed is not None else None,
        active=active,
        stale=stale,
    )


def _tally_of(db: Session, column_count, column_last, *conditions) -> Tally:
    count, last = db.query(func.count(column_count), func.max(column_last)).filter(*conditions).one()
    return Tally(count=int(count or 0), last=as_utc(last))


def _wordpress_linked(db: Session, customer: CustomerWebsite) -> bool:
    """Een actieve WordPress-koppeling met dezelfde hostnaam als de klant."""
    sites = db.query(WordPressSite.id, WordPressSite.base_url).filter(WordPressSite.is_active.is_(True)).all()
    matches = match_customer_ids(sites, [(customer.id, customer.domain, customer.base_url)])
    return any(matches.values())


def _gsc_linked(customer: CustomerWebsite) -> bool:
    """Heeft de klant een Search Console-property, gekozen of automatisch op het domein?

    Zonder gekozen property zoeken we, net als het bureau-overzicht, in de lijst properties van
    het account (`cached_sites`, een uur in het geheugen). Dat is een leesvraag, geen taak; een
    fout van Search Console telt als niet gekoppeld.
    """
    if (customer.gsc_property or "").strip():
        return True
    if not gsc.is_configured():
        return False
    try:
        sites = cached_sites()
    except SearchConsoleServiceError:
        return False
    site_url, _source = resolve_property(None, str(customer.base_url or ""), sites)
    return bool(site_url)


def gather(db: Session, customer: CustomerWebsite, *, now: datetime | None = None) -> PhaseInputs:
    """Alle invoer voor `build_phases` van één klant; schrijft niets."""
    now = now or datetime.now(timezone.utc)
    cid = customer.id
    rank = db.get(CustomerRankSnapshot, cid)
    inputs = PhaseInputs(
        now=now,
        keyword_steps=steps_of(db, customer, now=now).steps,
        gsc_linked=_gsc_linked(customer),
        prt_linked=rank is not None and rank.state == "ok",
        wordpress_linked=_wordpress_linked(db, customer),
        ahrefs_configured=ahrefs.is_configured(),
        golive=_scan_info(db, cid, GOLIVE_PHASE, now),
        seo_geo_scan=_scan_info(db, cid, SEO_GEO_PHASE, now),
        ai_visibility=_run_info(db.get(CustomerAiVisibility, cid), ACTIVE_AI_STATUSES, AI_STALE_AFTER, now),
        rank_state=rank.state if rank is not None else None,
        rank_fetched_at=as_utc(rank.fetched_at) if rank is not None else None,
    )

    # Plannen: voorstellen en kaarten op het bord (alleen lezen; geen `sync_board`). Alleen
    # voorstellen van dit kwartaal tellen; van eerder alleen het laatste gedeelde moment.
    proposals = (
        db.query(Proposal.status, Proposal.created_at, Proposal.updated_at, Proposal.shared_at, Proposal.submitted_at)
        .filter(Proposal.customer_website_id == cid)
        .order_by(Proposal.created_at.desc())
        .all()
    )
    quarter = period_of(now)
    in_proposal = db.query(func.count(WorkItem.id)).filter(
        WorkItem.customer_website_id == cid, WorkItem.status == STATUS_VOORSTEL,
    ).scalar()

    def in_quarter(row) -> bool:
        return row.created_at is not None and period_of(as_utc(row.created_at)) == quarter

    current = [row for row in proposals if in_quarter(row)]
    inputs.chosen_this_quarter = bool(in_proposal) or any(row.status != STATUS_FAILED for row in current)
    inputs.previous_proposal_shared_at = next(
        (as_utc(row.shared_at) for row in proposals if not in_quarter(row) and row.shared_at is not None), None,
    )
    inputs.open_kansen = int(db.query(func.count(WorkItem.id)).filter(
        WorkItem.customer_website_id == cid, WorkItem.status == STATUS_KANS,
    ).scalar() or 0)
    if current:
        latest = current[0]
        inputs.proposal = ProposalInfo(
            status=latest.status,
            shared_at=as_utc(latest.shared_at),
            submitted_at=as_utc(latest.submitted_at),
            stale=latest.status == STATUS_WRITING and is_older_than(latest.updated_at, STALE_WRITING_AFTER, now=now),
        )

    # Uitvoeren: afgeronde stukken met het laatste moment.
    inputs.top10 = _tally_of(db, CompetitorAnalysis.id, CompetitorAnalysis.completed_at,
                             CompetitorAnalysis.customer_website_id == cid, CompetitorAnalysis.status == "completed")
    inputs.briefs = _tally_of(db, ContentBrief.id, ContentBrief.completed_at,
                              ContentBrief.customer_website_id == cid, ContentBrief.status == "completed")
    blogs_count, blogs_created, blogs_published = (
        db.query(func.count(Blog.id), func.max(Blog.created_at), func.max(Blog.published_at))
        .filter(Blog.customer_website_id == cid)
        .one()
    )
    moments = [as_utc(value) for value in (blogs_created, blogs_published) if value is not None]
    inputs.blogs = Tally(count=int(blogs_count or 0), last=max(moments) if moments else None)
    inputs.changes = _tally_of(db, SiteChange.id, SiteChange.done_at,
                               SiteChange.customer_website_id == cid, SiteChange.status == "doorgevoerd")
    inputs.open_suggestions = int(db.query(func.count(LaunchContentSuggestion.id)).filter(
        LaunchContentSuggestion.customer_website_id == cid, LaunchContentSuggestion.status == "open",
    ).scalar() or 0)

    # Meten: het rapport van de vorige kalendermaand (zonder `recover_stale_report`).
    inputs.report_month = previous_month(month_of(today_local(now)))
    report = (
        db.query(MonthlyReport)
        .filter(MonthlyReport.customer_website_id == cid, MonthlyReport.month == inputs.report_month)
        .first()
    )
    inputs.report = _run_info(report, ACTIVE_REPORT_STATUSES, STALE_REPORT_AFTER, now)
    inputs.report_shared_at = as_utc(report.shared_at) if report is not None else None
    return inputs


def phases_of(db: Session, customer: CustomerWebsite, *, now: datetime | None = None) -> WorkflowOverview:
    return build_phases(gather(db, customer, now=now))


__all__ = ["PhaseInputs", "ProposalInfo", "Tally", "build_phases", "gather", "phases_of"]
