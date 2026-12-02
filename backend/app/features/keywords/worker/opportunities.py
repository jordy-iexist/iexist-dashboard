"""Celery-taak: de zoekwoordkansen van één klant berekenen (Zoekwoorden › Zoekwoordkansen).

Statussen op `customer_keyword_opportunities`: pending → collecting → enriching → grouping →
completed, of failed met een melding. Elke statuswissel werkt `updated_at` bij (het
levensteken voor het herstel van vastgelopen runs in de router). Bij een fout blijft `data` van
de vorige geslaagde run staan: het resultaat wordt pas aan het eind in één UPDATE geschreven.
`weights` blijft altijd ongemoeid.

1. Atomair claimen (`pending` → `collecting`, `started_at`); een tweede aflevering doet niets.
2. Bronnen: de voltooide content gap na het AI-filter (de opgeslagen selectie, anders alle
   relevante zoekwoorden inclusief de weer meegetelde; uitgesloten nooit; ontbreekt de gap, dan
   een waarschuwing en geen nieuwe pagina's), Ahrefs organic-keywords op positie 6–50 met het verschil over 30 dagen
   (`AHREFS_OPPORTUNITIES_KEYWORD_LIMIT` rijen) en de gevolgde zoekwoorden uit ProRankTracker.
3. Indelen (`opportunity_compute.candidates`), voorlopige volgorde (volume × typegewicht) en de
   DR van de klant (uit de concurrentenscan, anders `domain_overview`).
4. Afkappen op wat het resterende budget kan uitwerken.
5. `enriching`: volume, KD, CPC, traffic potential en parent topic (`keywords_overview`).
6. `grouping`: samenvoegen op parent topic, daarna de losse zoekwoorden via Claude
   (`ai.group_keywords`), en de dienst per kans (`ai.assign_keywords`, alleen met diensten in
   het klantprofiel). Zonder Claude alleen op parent topic, met een waarschuwing.
7. Alles in één keer wegschrijven. De score wordt niet opgeslagen maar bij het lezen berekend.

Alle Ahrefs-stappen lopen via `collect.UnitBudget` (`AHREFS_OPPORTUNITIES_MAX_UNITS`); een
overgeslagen stap komt als waarschuwing op het scherm. Geen sleutels of klantgegevens in
logregels en foutmeldingen.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from celery.utils.log import get_task_logger

from app.core.config import settings
from app.db.models import (
    CustomerCompetitorOverview,
    CustomerKeywordGap,
    CustomerKeywordOpportunities as Row,
    CustomerWebsite,
)
from app.db.session import SessionLocal
from app.features.competitor_analysis.mappers import _model
from app.features.competitor_analysis.schemas import AiUsage
from app.features.competitor_analysis.services.insights import add_usage
from app.features.customers.profile import CustomerProfile, parse_profile
from app.features.keywords.gap_schemas import GapKeyword
from app.features.keywords.mappers import customer_domain
from app.features.keywords.mappers import snapshot_of as scan_snapshot_of
from app.features.keywords.opportunity_mappers import NO_WEBSITE_MESSAGE, blocked_of, gap_keywords_of
from app.features.keywords.opportunity_schemas import (
    ACTIVE_OPPORTUNITY_STATUSES,
    AI_GROUP_MAX_KEYWORDS,
    OpportunitySnapshot,
)
from app.features.keywords.schemas import COUNTRY, Raw
from app.features.keywords.services import ai, opportunity_collect, opportunity_compute
from app.features.keywords.services.collect import UnitBudget
from app.features.keywords.worker.refresh import skipped_warning
from app.services.ahrefs import AhrefsServiceError
from app.services.anthropic import client as claude
from app.services.anthropic.client import AnthropicServiceError
from app.worker.celery_app import celery_app

logger = get_task_logger(__name__)

TIMEOUT_MESSAGE = "Het berekenen van de zoekwoordkansen duurde te lang en is afgebroken. Probeer het opnieuw."
GONE_MESSAGE = "De klant bestaat niet meer."
AHREFS_FAILED_MESSAGE = "Ahrefs gaf een fout bij het berekenen van de zoekwoordkansen: {detail}"

NO_GAP_WARNING = ("Er is nog geen voltooide content gap voor deze klant: nieuwe pagina's ontbreken. Haal de "
                  "content gap op en bereken de kansen daarna opnieuw.")
PRT_NOT_TRACKED_WARNING = "Deze site staat niet in ProRankTracker; de posities komen alleen uit Ahrefs."
PRT_ERROR_WARNING = "ProRankTracker gaf een fout; de posities komen alleen uit Ahrefs."
PRT_NOT_CONFIGURED_WARNING = "ProRankTracker is niet gekoppeld; de posities komen alleen uit Ahrefs."
CUT_WARNING = ("Unit-plafond bereikt: {left} van de {total} kansen zijn niet uitgewerkt (de kansen met het "
               "laagste volume vallen af).")
NO_CLAUDE_WARNING = ("Claude is niet ingesteld: zoekwoorden zijn alleen samengevoegd op het parent topic van "
                     "Ahrefs en niet ingedeeld bij de diensten.")
GROUP_FAILED_WARNING = "Claude kon de losse zoekwoorden niet samenvoegen ({detail}); alleen samengevoegd op parent topic."
ASSIGN_FAILED_WARNING = "Claude kon de kansen niet bij de diensten indelen ({detail}); Waarde telt alleen de CPC."


class _Failed(Exception):
    """De run kan niet verder; de tekst is de melding voor de gebruiker."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --- database ------------------------------------------------------------------------------


def _claim(customer_id: str) -> bool:
    """`pending` → `collecting` in één update; False als de rij niet (meer) op `pending` staat."""
    now = _now()
    with SessionLocal() as db:
        count = db.query(Row).filter(
            Row.customer_website_id == customer_id, Row.status == "pending",
        ).update({"status": "collecting", "started_at": now, "updated_at": now}, synchronize_session=False)
        db.commit()
        return count == 1


def _update(customer_id: str, **fields: Any) -> None:
    """Werk de rij bij (altijd `updated_at`), maar alleen zolang de run actief is."""
    fields["updated_at"] = _now()
    with SessionLocal() as db:
        db.query(Row).filter(
            Row.customer_website_id == customer_id, Row.status.in_(ACTIVE_OPPORTUNITY_STATUSES),
        ).update(fields, synchronize_session=False)
        db.commit()


def _fail(customer_id: str, message: str) -> None:
    try:
        _update(customer_id, status="failed", error_message=message[:1000])
    except Exception:  # noqa: BLE001 - laatste poging; niets meer aan te doen
        logger.exception("Zoekwoordkansen %s: status 'failed' niet opgeslagen", customer_id)


@dataclass
class _Context:
    """Wat de run bij de start uit de database leest."""

    domain: str
    base_url: str
    profile: CustomerProfile
    gap_keywords: list[GapKeyword] | None = None  # None = geen bruikbare content gap
    gap_completed_at: datetime | None = None
    customer_dr: int | None = None  # uit de concurrentenscan

    @property
    def services(self) -> list[str]:
        return [service.name for service in self.profile.services if service.name]


def _round(value: Any) -> int | None:
    try:
        return int(round(float(value))) if value is not None and not isinstance(value, bool) else None
    except (TypeError, ValueError, OverflowError):
        return None


def scan_domain_rating(scan: CustomerCompetitorOverview | None, domain: str) -> int | None:
    """DR van de klant uit de concurrentenscan (KPI, anders de ruwe cijfers); None = onbekend."""
    if scan is None or not domain or scan.target != domain or (scan.country or COUNTRY) != COUNTRY:
        return None
    snapshot = scan_snapshot_of(scan)
    if snapshot is not None and snapshot.kpis is not None and snapshot.kpis.domain_rating.value is not None:
        return _round(snapshot.kpis.domain_rating.value)
    raw = _model(Raw, scan.raw)
    metrics = raw.metrics.get(domain) if raw is not None else None
    return _round(metrics.domain_rating) if metrics is not None else None


def _load(customer_id: str) -> _Context:
    with SessionLocal() as db:
        row = db.get(Row, customer_id)
        customer = db.get(CustomerWebsite, customer_id)
        if row is None or customer is None:
            raise _Failed(GONE_MESSAGE)
        blocked = blocked_of(customer)
        if blocked is not None:
            raise _Failed(blocked[1])
        domain = customer_domain(customer)
        if not domain:
            raise _Failed(NO_WEBSITE_MESSAGE)
        gap_row = db.get(CustomerKeywordGap, customer_id)
        gap_keywords = gap_keywords_of(gap_row, domain)
        return _Context(
            domain=domain,
            base_url=str(customer.base_url or ""),
            profile=parse_profile(customer.profile),
            gap_keywords=gap_keywords,
            gap_completed_at=gap_row.completed_at if gap_keywords is not None else None,
            customer_dr=scan_domain_rating(db.get(CustomerCompetitorOverview, customer_id), domain),
        )


# --- de taak -------------------------------------------------------------------------------


@dataclass
class _Usage:
    total: AiUsage = field(default_factory=AiUsage)

    def add(self, usage: dict, model: str | None) -> None:
        self.total = add_usage(self.total, usage, model)


def _prt_warning(state: str) -> str | None:
    return {"not_tracked": PRT_NOT_TRACKED_WARNING, "error": PRT_ERROR_WARNING,
            "not_configured": PRT_NOT_CONFIGURED_WARNING}.get(state)


def _run(customer_id: str) -> None:
    ctx = _load(customer_id)
    budget = UnitBudget(settings.ahrefs_opportunities_max_units)
    claude_ready = claude.is_configured()
    usage = _Usage()
    warnings: list[str] = []

    # 2. Bronnen.
    if ctx.gap_keywords is None:
        warnings.append(NO_GAP_WARNING)
    ranked = opportunity_collect.collect_ranked(ctx.domain, country=COUNTRY,
                                                limit=settings.ahrefs_opportunities_keyword_limit, budget=budget)
    prt_state, prt, _ = opportunity_collect.collect_prt(ctx.base_url)
    if _prt_warning(prt_state):
        warnings.append(_prt_warning(prt_state))

    # 3. Indelen, voorlopige volgorde en de DR van de klant.
    ordered = opportunity_compute.preliminary_order(
        opportunity_compute.candidates(ctx.gap_keywords or [], ranked, prt)
    )
    customer_dr = ctx.customer_dr
    if customer_dr is None and ordered:
        customer_dr = opportunity_collect.collect_domain_rating(ctx.domain, country=COUNTRY, budget=budget)

    # 4. Afkappen op wat het resterende budget kan uitwerken.
    limit = opportunity_compute.max_keywords(budget.cap - budget.spent)
    kept = ordered[:limit]
    if len(ordered) > len(kept):
        warnings.append(CUT_WARNING.format(left=len(ordered) - len(kept), total=len(ordered)))

    # 5. Cijfers.
    facts = {}
    if kept:
        _update(customer_id, status="enriching")
        facts = opportunity_collect.collect_facts([item.keyword for item in kept], country=COUNTRY, budget=budget)
    items = opportunity_compute.enrich(kept, facts)

    # 6. Samenvoegen en diensten.
    _update(customer_id, status="grouping")
    items = opportunity_compute.merge_parent_topics(items)
    services = ctx.services
    if not claude_ready:
        if items:
            warnings.append(NO_CLAUDE_WARNING)
    else:
        loose = opportunity_compute.singles(items)[:AI_GROUP_MAX_KEYWORDS]
        if len(loose) >= 2:
            try:
                groups, call_usage, model = ai.group_keywords(
                    [item.keyword for item in loose], company_type=ctx.profile.company_type,
                    service_area=ctx.profile.service_area,
                )
            except AnthropicServiceError as exc:
                logger.warning("Zoekwoordkansen %s: Claude-fout bij het samenvoegen (%s)", customer_id, exc.code)
                warnings.append(GROUP_FAILED_WARNING.format(detail=exc.message))
            else:
                usage.add(call_usage, model)
                items = opportunity_compute.merge_groups(
                    items, {item.key: group for item, group in zip(loose, groups)}
                )
        if services and items:
            try:
                assignment, call_usage, model = ai.assign_keywords(
                    [item.keyword for item in items], services, company_type=ctx.profile.company_type,
                    service_area=ctx.profile.service_area,
                )
            except AnthropicServiceError as exc:
                logger.warning("Zoekwoordkansen %s: Claude-fout bij de diensten (%s)", customer_id, exc.code)
                warnings.append(ASSIGN_FAILED_WARNING.format(detail=exc.message))
            else:
                usage.add(call_usage, model)
                items = opportunity_compute.apply_services(items, assignment)

    # 7. Alles in één keer wegschrijven; `weights` blijft ongemoeid.
    snapshot = OpportunitySnapshot(
        customer_domain=ctx.domain,
        customer_dr=customer_dr,
        found=len(ordered),
        opportunities=items,
        has_profile_services=bool(services),
        gap_available=ctx.gap_keywords is not None,
        warnings=[skipped_warning(step) for step in budget.skipped] + warnings,
    )
    _update(customer_id, status="completed", data=snapshot.model_dump(mode="json"), target=ctx.domain,
            country=COUNTRY, ahrefs_units=int(budget.spent), ai_usage=usage.total.model_dump(mode="json"),
            source_gap_completed_at=ctx.gap_completed_at, completed_at=_now(), error_message=None)


@celery_app.task(
    bind=True,
    name="app.worker.tasks.run_keyword_opportunities_task",
    soft_time_limit=540,
    time_limit=600,
)
def run_keyword_opportunities_task(self, customer_id: str) -> str:
    """Berekent de zoekwoordkansen van één klant (zie de module-docstring)."""
    if not _claim(customer_id):
        logger.info("Zoekwoordkansen %s niet gestart: niet gevonden of niet meer 'pending'.", customer_id)
        return customer_id
    try:
        _run(customer_id)
    except SoftTimeLimitExceeded:
        logger.warning("Zoekwoordkansen %s: tijdslimiet bereikt.", customer_id)
        _fail(customer_id, TIMEOUT_MESSAGE)
    except AhrefsServiceError as exc:
        logger.warning("Zoekwoordkansen %s: Ahrefs-fout (%s)", customer_id, exc.code)
        _fail(customer_id, AHREFS_FAILED_MESSAGE.format(detail=exc))
    except _Failed as exc:
        logger.warning("Zoekwoordkansen %s mislukt: %s", customer_id, exc)
        _fail(customer_id, str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.exception("Zoekwoordkansen %s onverwacht mislukt", customer_id)
        _fail(customer_id, f"Het berekenen is gestopt door een interne fout ({type(exc).__name__}).")
    return customer_id
