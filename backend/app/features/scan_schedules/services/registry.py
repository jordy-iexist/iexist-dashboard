"""Welke scans je kunt plannen, en hoe de planner ze start en volgt.

Per `scan_type` een `ScanSpec`:
- `availability(db, customer)`: None als plannen kan, anders de reden (korte tekst).
- `start(db, customer, user_id)`: roept de startfunctie van de feature aan en geeft de id van
  de scan of run terug (`ref_id`). Kan starten niet, dan `StartBlocked` (`busy` = er loopt al
  iets). De startfuncties committen zelf.
- `status_of(db, ref_id)`: ("running" | "completed" | "failed", melding of None). Een vastgelopen
  run wordt daarbij eerst hersteld (zoals de schermen dat ook doen bij het lezen).
- `link(db, customer_id, ref_id)`: frontend-pad naar het scherm (met de run als die bekend is).

Imports van de features staan in de functies: zo laadt dit bestand ook in de worker zonder
kringverwijzingen (de routers importeren `app.worker.tasks`).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Literal, Optional

from sqlalchemy.orm import Session

from app.core.start_blocked import StartBlocked
from app.db.models import CustomerWebsite

RunState = Literal["running", "completed", "failed"]
Group = Literal["seo_geo", "keywords", "reporting"]

ALL_CADENCES: tuple[str, ...] = ("weekly", "biweekly", "monthly", "quarterly")

AHREFS_MISSING = "Ahrefs niet gekoppeld"
CLAUDE_MISSING = "Claude niet gekoppeld"
NO_WEBSITE = "Deze klant heeft geen website-adres"
RUN_GONE = "De run is niet meer gevonden (verwijderd)."
FAILED_DEFAULT = "De run is mislukt."


@dataclass(frozen=True)
class ScanSpec:
    key: str
    label: str
    group: Group
    allowed_cadences: tuple[str, ...]
    default_cadence: str
    default_weekday: Optional[int]
    default_day_of_month: Optional[int]
    cost_hint: Optional[str]
    availability: Callable[[Session, CustomerWebsite], Optional[str]]
    start: Callable[[Session, CustomerWebsite, str], str]
    status_of: Callable[[Session, str], tuple[RunState, Optional[str]]]
    link: Callable[[Session, str, Optional[str]], str]
    default_time: str = "06:00"


# --- SEO/GEO-scan (fase 1–4) -------------------------------------------------------------

_PHASE_PATHS = {1: "nulmeting", 2: "geo-checklist", 3: "content", 4: "kwartaal"}


def _phase_link(phase: int) -> Callable[[Session, str, Optional[str]], str]:
    def link(_db: Session, customer_id: str, _ref_id: Optional[str]) -> str:
        return f"/dashboard/livegang/seo-geo/{customer_id}/{_PHASE_PATHS[phase]}"
    return link


def _launch_status(db: Session, ref_id: str) -> tuple[RunState, Optional[str]]:
    from app.features.launch_checklist.services import issues  # noqa: F401 - vóór rules_* (kringverwijzing)
    from app.db.models import LaunchScan
    from app.features.launch_checklist.schemas import ACTIVE_STATUSES
    from app.features.launch_checklist.services.content_rebuild import recover_stale_analysis
    from app.features.launch_checklist.services.scan_recovery import recover_stale_scan

    scan = db.get(LaunchScan, ref_id)
    if scan is None:
        return "failed", RUN_GONE
    status = str(scan.status or "").lower()
    if status in ACTIVE_STATUSES:
        if recover_stale_analysis(db, scan) or recover_stale_scan(db, scan):
            db.refresh(scan)
            status = str(scan.status or "").lower()
        if status in ACTIVE_STATUSES:
            return "running", None
    if status == "completed":
        return "completed", None
    if status == "canceled":
        return "failed", "De scan is geannuleerd."
    return "failed", scan.error_message or FAILED_DEFAULT


def _phase1_available(_db: Session, customer: CustomerWebsite) -> Optional[str]:
    return None if customer.base_url else NO_WEBSITE


def _phase2_available(db: Session, customer: CustomerWebsite) -> Optional[str]:
    from app.features.launch_checklist.services.checklist_view import latest_completed_scan

    return None if latest_completed_scan(db, customer.id, 1) is not None else "Voer eerst een nulmeting uit"


def _phase3_available(db: Session, customer: CustomerWebsite) -> Optional[str]:
    from app.features.launch_checklist.services.checklist_view import latest_completed_geo

    geo = latest_completed_geo(db, customer.id)
    return None if geo is not None and geo.source_scan_id else "Voer eerst de GEO-checklist (fase 2) uit"


def _phase4_available(db: Session, customer: CustomerWebsite) -> Optional[str]:
    from app.features.launch_checklist.services.checklist_view import latest_completed_scan, latest_content_scan

    if latest_content_scan(db, customer.id) is None:
        return "Voer eerst de contentscan (fase 3) uit"
    if latest_completed_scan(db, customer.id, 1) is None:
        return "Voer eerst een nulmeting uit"
    return None


def _start_phase(phase: int) -> Callable[[Session, CustomerWebsite, str], str]:
    def start(db: Session, customer: CustomerWebsite, user_id: str) -> str:
        from app.features.launch_checklist.services import issues  # noqa: F401 - vóór rules_* (kringverwijzing)
        from app.features.launch_checklist.services import scan_start

        starter = {
            1: scan_start.start_nulmeting,
            2: scan_start.start_geo,
            3: scan_start.start_content,
            4: scan_start.start_quarterly,
        }[phase]
        return starter(db, customer, user_id).id
    return start


# --- Zoekwoorden › Concurrenten en Content gap ------------------------------------------

def _keyword_competitors_available(_db: Session, customer: CustomerWebsite) -> Optional[str]:
    from app.features.keywords.mappers import blocked_of

    blocked = blocked_of(customer)
    if blocked is None:
        return None
    return AHREFS_MISSING if blocked[0] == "ahrefs_not_configured" else NO_WEBSITE


def _start_keyword_competitors(db: Session, customer: CustomerWebsite, user_id: str) -> str:
    from app.features.keywords.router import start_refresh

    start_refresh(db, customer, user_id, "full")
    return customer.id


def _keyword_competitors_status(db: Session, ref_id: str) -> tuple[RunState, Optional[str]]:
    from app.db.models import CustomerCompetitorOverview
    from app.features.keywords.router import recover_stale_run
    from app.features.keywords.schemas import ACTIVE_OVERVIEW_STATUSES

    row = db.get(CustomerCompetitorOverview, ref_id)
    return _row_status(db, row, ACTIVE_OVERVIEW_STATUSES, recover_stale_run)


def _content_gap_available(db: Session, customer: CustomerWebsite) -> Optional[str]:
    from app.db.models import CustomerCompetitorOverview
    from app.features.keywords.gap_mappers import blocked_of

    blocked = blocked_of(customer, db.get(CustomerCompetitorOverview, customer.id))
    if blocked is None:
        return None
    return {
        "ahrefs_not_configured": AHREFS_MISSING,
        "no_scan": "Haal eerst de concurrenten op (Zoekwoorden › Concurrenten)",
        "too_few_competitors": "Te weinig concurrenten in de top 5 van Zoekwoorden › Concurrenten",
    }.get(blocked[0], blocked[1])


def _start_content_gap(db: Session, customer: CustomerWebsite, user_id: str) -> str:
    from app.features.keywords.gap_router import start_gap

    start_gap(db, customer, user_id)
    return customer.id


def _content_gap_status(db: Session, ref_id: str) -> tuple[RunState, Optional[str]]:
    from app.db.models import CustomerKeywordGap
    from app.features.keywords.gap_router import recover_stale_run
    from app.features.keywords.gap_schemas import ACTIVE_GAP_STATUSES

    row = db.get(CustomerKeywordGap, ref_id)
    return _row_status(db, row, ACTIVE_GAP_STATUSES, recover_stale_run)


def _row_status(db: Session, row, active: frozenset[str], recover) -> tuple[RunState, Optional[str]]:
    """Status van een rij met één run per klant (Concurrenten, Content gap)."""
    if row is None:
        return "failed", RUN_GONE
    if row.status in active:
        recover(db, row)
        if row.status in active:
            return "running", None
    if row.status == "completed":
        return "completed", None
    return "failed", row.error_message or FAILED_DEFAULT


def _static_link(path: str) -> Callable[[Session, str, Optional[str]], str]:
    def link(_db: Session, customer_id: str, _ref_id: Optional[str]) -> str:
        return f"/dashboard/klanten/{customer_id}/{path}"
    return link


# --- Concurrentieanalyse ----------------------------------------------------------------

def _competitor_analysis_available(db: Session, customer: CustomerWebsite) -> Optional[str]:
    from app.features.competitor_analysis.router import last_completed_analysis
    from app.services.ahrefs import client as ahrefs

    if not ahrefs.is_configured():
        return AHREFS_MISSING
    if last_completed_analysis(db, customer.id) is None:
        return "Nog geen concurrentieanalyse"
    return None


def _start_competitor_analysis(db: Session, customer: CustomerWebsite, user_id: str) -> str:
    from app.features.competitor_analysis.router import repeat_last_analysis

    return repeat_last_analysis(db, customer.id, user_id).id


def _competitor_analysis_status(db: Session, ref_id: str) -> tuple[RunState, Optional[str]]:
    from app.db.models import CompetitorAnalysis
    from app.features.competitor_analysis.schemas import ACTIVE_STATUSES
    from app.features.competitor_analysis.services.recovery import recover_stale_run

    analysis = db.get(CompetitorAnalysis, ref_id)
    if analysis is None:
        return "failed", RUN_GONE
    if analysis.status in ACTIVE_STATUSES:
        recover_stale_run(db, analysis)
        if analysis.status in ACTIVE_STATUSES:
            return "running", None
    if analysis.status == "completed":
        return "completed", None
    if analysis.status == "canceled":
        return "failed", "De analyse is geannuleerd."
    return "failed", analysis.error_message or FAILED_DEFAULT


def _competitor_analysis_link(_db: Session, customer_id: str, ref_id: Optional[str]) -> str:
    base = f"/dashboard/klanten/{customer_id}/analyses"
    return f"{base}/{ref_id}" if ref_id else base


# --- Maandrapport -----------------------------------------------------------------------

def _monthly_report_available(_db: Session, _customer: CustomerWebsite) -> Optional[str]:
    from app.services.anthropic import client as anthropic_client

    return None if anthropic_client.is_configured() else CLAUDE_MISSING


def _start_monthly_report(db: Session, customer: CustomerWebsite, user_id: str) -> str:
    from app.features.monthly_report.router import start_previous_month

    return start_previous_month(db, customer.id, user_id).id


def _monthly_report_status(db: Session, ref_id: str) -> tuple[RunState, Optional[str]]:
    from app.db.models import MonthlyReport
    from app.features.monthly_report.router import recover_stale_report
    from app.features.monthly_report.schemas import ACTIVE_REPORT_STATUSES

    row = db.get(MonthlyReport, ref_id)
    if row is None:
        return "failed", RUN_GONE
    if row.status in ACTIVE_REPORT_STATUSES:
        recover_stale_report(db, row)
        if row.status in ACTIVE_REPORT_STATUSES:
            return "running", None
    if row.status == "completed":
        return "completed", None
    return "failed", row.error_message or FAILED_DEFAULT


def _monthly_report_link(db: Session, customer_id: str, ref_id: Optional[str]) -> str:
    from app.db.models import MonthlyReport

    base = f"/dashboard/klanten/{customer_id}/maandrapport"
    row = db.get(MonthlyReport, ref_id) if ref_id else None
    return f"{base}?maand={row.month}" if row is not None else base


# --- register ---------------------------------------------------------------------------

def _phase_spec(key: str, label: str, phase: int, available, cost_hint: Optional[str], **defaults) -> ScanSpec:
    return ScanSpec(
        key=key, label=label, group="seo_geo", allowed_cadences=ALL_CADENCES,
        default_cadence=defaults.get("cadence", "weekly"),
        default_weekday=defaults.get("weekday", 0),
        default_day_of_month=defaults.get("day_of_month"),
        cost_hint=cost_hint, availability=available, start=_start_phase(phase),
        status_of=_launch_status, link=_phase_link(phase),
    )


SPECS: tuple[ScanSpec, ...] = (
    _phase_spec("seo_phase1", "Nulmeting", 1, _phase1_available, "Kost Ahrefs-units"),
    _phase_spec("seo_phase2", "GEO-checklist", 2, _phase2_available, None),
    _phase_spec("seo_phase3", "Content", 3, _phase3_available, "Kost Ahrefs-units"),
    _phase_spec("seo_phase4", "Kwartaal", 4, _phase4_available, "Kost Ahrefs-units",
                cadence="quarterly", weekday=None, day_of_month=1),
    ScanSpec(
        key="keyword_competitors", label="Zoekwoorden › Concurrenten", group="keywords",
        allowed_cadences=ALL_CADENCES, default_cadence="weekly", default_weekday=0, default_day_of_month=None,
        cost_hint="Kost Ahrefs-units", availability=_keyword_competitors_available,
        start=_start_keyword_competitors, status_of=_keyword_competitors_status,
        link=_static_link("zoekwoorden/concurrenten"),
    ),
    ScanSpec(
        key="content_gap", label="Content gap", group="keywords",
        allowed_cadences=ALL_CADENCES, default_cadence="weekly", default_weekday=0, default_day_of_month=None,
        cost_hint="Kost Ahrefs-units", availability=_content_gap_available,
        start=_start_content_gap, status_of=_content_gap_status,
        link=_static_link("zoekwoorden/content-gap"),
    ),
    ScanSpec(
        key="competitor_analysis", label="Concurrentieanalyse", group="keywords",
        allowed_cadences=ALL_CADENCES, default_cadence="weekly", default_weekday=0, default_day_of_month=None,
        cost_hint="Kost Ahrefs-units", availability=_competitor_analysis_available,
        start=_start_competitor_analysis, status_of=_competitor_analysis_status,
        link=_competitor_analysis_link,
    ),
    ScanSpec(
        key="monthly_report", label="Maandrapport", group="reporting",
        allowed_cadences=("monthly",), default_cadence="monthly", default_weekday=None, default_day_of_month=2,
        cost_hint="Eén Claude-aanroep", availability=_monthly_report_available,
        start=_start_monthly_report, status_of=_monthly_report_status,
        link=_monthly_report_link,
    ),
)

REGISTRY: dict[str, ScanSpec] = {spec.key: spec for spec in SPECS}
SCAN_TYPES: tuple[str, ...] = tuple(spec.key for spec in SPECS)


__all__ = ["REGISTRY", "SCAN_TYPES", "SPECS", "ScanSpec", "StartBlocked"]
