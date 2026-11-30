"""Celery-taak: het zoekwoordonderzoek van één klant (Zoekwoorden › Zoekwoordonderzoek).

Statussen op `customer_keyword_research`: pending → collecting → enriching → grouping →
completed, of failed met een melding. Elke statuswissel werkt `updated_at` bij (het
levensteken voor het herstel van vastgelopen runs in de router). Bij een fout blijft `data` van
de vorige geslaagde run staan: het resultaat wordt pas aan het eind in één UPDATE geschreven
(en dan worden ook de keuzes gewist; de router doet dat al bij de start).

1. Atomair claimen (`pending` → `collecting`, `started_at`); een tweede aflevering doet niets.
2. Bronnen: de voltooide content gap, het resultaat van Zoekwoordkansen (kansen en varianten),
   Search Console (laatste 28 dagen; staat de klant er niet in, dan een melding en geen fout)
   en zoekwoordideeën per dienst uit het klantprofiel (Ahrefs matching-terms, samen hoogstens
   de helft van het plafond). Alles samengevoegd op `keyword_key`.
3. `enriching`, binnen het plafond `AHREFS_RESEARCH_MAX_UNITS`: de DR van de klant (uit de
   concurrentenscan, anders `domain_overview`), de posities van de klant (≤ 50, met pagina) en
   van de top 5 uit de concurrentenscan (≤ 10; wat de content gap al weet niet opnieuw), en
   volume, KD en intentie voor zoekwoorden zonder volume (eerst de meeste vertoningen).
4. `grouping`: één Claude-aanroep (hoogstens `AI_MAX_KEYWORDS` zoekwoorden; de rest via het
   parent topic bij een groep, anders "Overig"). Zonder Claude of bij een fout alleen op parent
   topic, met een waarschuwing. Merkzoektermen uit Search Console gaan altijd naar de groep
   "Merk {klant}".
5. Alles in één keer wegschrijven. Prioriteit en landingspagina worden bij het lezen berekend.

Een overgeslagen stap (plafond bereikt of een Ahrefs-fout) komt als waarschuwing op het scherm.
Geen sleutels of klantgegevens in logregels en foutmeldingen.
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
    CustomerKeywordOpportunities,
    CustomerKeywordResearch as Row,
    CustomerWebsite,
)
from app.db.session import SessionLocal
from app.features.competitor_analysis.schemas import AiUsage
from app.features.competitor_analysis.services.insights import add_usage
from app.features.customers.profile import CustomerProfile, parse_profile
from app.features.keywords.gap_mappers import scan_top5
from app.features.keywords.gap_schemas import GapSnapshot
from app.features.keywords.mappers import customer_domain
from app.features.keywords.opportunity_mappers import usable_gap
from app.features.keywords.opportunity_schemas import OpportunitySnapshot
from app.features.keywords.research_mappers import NO_WEBSITE_MESSAGE, blocked_of, usable_opportunities
from app.features.keywords.research_schemas import (
    ACTIVE_RESEARCH_STATUSES,
    AI_MAX_KEYWORDS,
    BRAND_GROUP_ID,
    SEED_BUDGET_SHARE,
    SOURCE_ORDER,
    TOP10,
    CollectedKeyword,
    ResearchSnapshot,
)
from app.features.keywords.schemas import COUNTRY
from app.features.keywords.services import gap_collect, opportunity_collect, research_ai, research_collect
from app.features.keywords.services.collect import UnitBudget
from app.features.keywords.worker.opportunities import scan_domain_rating
from app.features.keywords.worker.refresh import skipped_warning
from app.services.ahrefs import AhrefsServiceError
from app.services.anthropic import client as claude
from app.services.anthropic.client import AnthropicServiceError
from app.worker.celery_app import celery_app

logger = get_task_logger(__name__)

TIMEOUT_MESSAGE = "Het zoekwoordonderzoek duurde te lang en is afgebroken. Probeer het opnieuw."
GONE_MESSAGE = "De klant bestaat niet meer."
AHREFS_FAILED_MESSAGE = "Ahrefs gaf een fout bij het zoekwoordonderzoek: {detail}"
NO_KEYWORDS_MESSAGE = ("Er zijn geen zoekwoorden gevonden in de bronnen (content gap, zoekwoordkansen, Search "
                       "Console en de diensten uit het klantprofiel). Vul de diensten in het klantprofiel aan of "
                       "draai eerst de content gap of de zoekwoordkansen.")

NO_SERVICES_WARNING = ("Er staan geen diensten in het klantprofiel: er zijn geen zoekwoordideeën op basis van de "
                       "diensten opgehaald en de groepen zijn niet aan diensten gekoppeld.")
NO_CLAUDE_WARNING = ("Claude is niet ingesteld: de zoekwoorden zijn alleen gegroepeerd op het parent topic van "
                     "Ahrefs, zonder intentie- en relevantiecontrole.")
GROUP_FAILED_WARNING = "Claude kon de zoekwoorden niet groeperen ({detail}); alleen gegroepeerd op parent topic."
AI_CUT_WARNING = ("{left} zoekwoorden met het laagste volume zijn niet door Claude ingedeeld maar via hun parent "
                  "topic bij een groep gezet (of in Overig).")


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
            Row.customer_website_id == customer_id, Row.status.in_(ACTIVE_RESEARCH_STATUSES),
        ).update(fields, synchronize_session=False)
        db.commit()


def _fail(customer_id: str, message: str) -> None:
    try:
        _update(customer_id, status="failed", error_message=message[:1000])
    except Exception:  # noqa: BLE001 - laatste poging; niets meer aan te doen
        logger.exception("Zoekwoordonderzoek %s: status 'failed' niet opgeslagen", customer_id)


@dataclass
class _Context:
    """Wat de run bij de start uit de database leest."""

    domain: str
    name: str
    base_url: str
    gsc_property: str | None
    profile: CustomerProfile
    competitors: list[str] = field(default_factory=list)  # top 5 uit de concurrentenscan
    customer_dr: int | None = None  # uit de concurrentenscan
    gap: GapSnapshot | None = None
    gap_completed_at: datetime | None = None
    opportunities: OpportunitySnapshot | None = None
    opportunities_completed_at: datetime | None = None

    @property
    def services(self) -> list[str]:
        return list(dict.fromkeys(service.name for service in self.profile.services if service.name))


def _load(customer_id: str) -> _Context:
    with SessionLocal() as db:
        row = db.get(Row, customer_id)
        customer = db.get(CustomerWebsite, customer_id)
        if row is None or customer is None:
            raise _Failed(GONE_MESSAGE)
        gap_row = db.get(CustomerKeywordGap, customer_id)
        opportunities_row = db.get(CustomerKeywordOpportunities, customer_id)
        blocked = blocked_of(customer, gap=gap_row, opportunities=opportunities_row)
        if blocked is not None:
            raise _Failed(blocked[1])
        domain = customer_domain(customer)
        if not domain:
            raise _Failed(NO_WEBSITE_MESSAGE)
        scan = db.get(CustomerCompetitorOverview, customer_id)
        gap = usable_gap(gap_row, domain)
        opportunities = usable_opportunities(opportunities_row, domain)
        return _Context(
            domain=domain,
            name=str(customer.name or ""),
            base_url=str(customer.base_url or ""),
            gsc_property=customer.gsc_property,
            profile=parse_profile(customer.profile),
            competitors=scan_top5(scan, domain) or [],
            customer_dr=scan_domain_rating(scan, domain) if scan is not None else None,
            gap=gap,
            gap_completed_at=gap_row.completed_at if gap is not None else None,
            opportunities=opportunities,
            opportunities_completed_at=opportunities_row.completed_at if opportunities is not None else None,
        )


# --- de taak -------------------------------------------------------------------------------


@dataclass
class _Usage:
    total: AiUsage = field(default_factory=AiUsage)

    def add(self, usage: dict, model: str | None) -> None:
        self.total = add_usage(self.total, usage, model)


def _enrich(ctx: _Context, items: dict[str, CollectedKeyword], budget: UnitBudget) -> int | None:
    """DR, posities (klant en top 5) en cijfers, binnen het budget. Geeft de DR terug."""
    customer_dr = ctx.customer_dr
    if customer_dr is None:
        customer_dr = opportunity_collect.collect_domain_rating(ctx.domain, country=COUNTRY, budget=budget)

    todo = research_collect.customer_todo(items)
    if todo:
        check = research_collect.collect_customer_positions(ctx.domain, todo, country=COUNTRY, budget=budget)
        research_collect.apply_customer_check(items, check)
    for domain in ctx.competitors:
        todo = research_collect.competitor_todo(items, domain)
        if todo:
            check = gap_collect.collect_positions(domain, todo, country=COUNTRY, max_position=TOP10, budget=budget)
            research_collect.apply_competitor_check(items, domain, check)

    todo = research_collect.facts_todo(items)
    if todo:
        facts = gap_collect.collect_facts(todo, country=COUNTRY, budget=budget)
        research_collect.apply_facts(items, facts)
    return customer_dr


def _ai_keywords(items: list[CollectedKeyword]) -> list[research_ai.AiKeyword]:
    out = []
    for item in items:
        position, _url = research_collect.choose_position(item)
        out.append(research_ai.AiKeyword(key=item.key, keyword=item.keyword, volume=item.volume,
                                         intents=list(item.intents), position=position,
                                         parent_topic=item.parent_topic))
    return out


def _group(ctx: _Context, items: dict[str, CollectedKeyword], usage: _Usage,
           warnings: list[str]) -> research_ai.Grouping:
    """Groepen en indeling: Claude (of de terugval) voor de gewone zoekwoorden, de merkgroep apart."""
    plain = _ai_keywords([i for i in items.values() if not i.brand])
    brand = [i for i in items.values() if i.brand]
    ordered = research_ai.ai_order(plain)
    to_ai, rest = ordered[:AI_MAX_KEYWORDS], ordered[AI_MAX_KEYWORDS:]
    services = ctx.services

    grouping: research_ai.Grouping | None = None
    if len(to_ai) >= 2 and claude.is_configured():
        try:
            grouping, call_usage, model = research_ai.group_research(
                to_ai, services=services, company_type=ctx.profile.company_type,
                service_area=ctx.profile.service_area,
            )
        except AnthropicServiceError as exc:
            logger.warning("Zoekwoordonderzoek: Claude-fout bij het groeperen (%s)", exc.code)
            warnings.append(GROUP_FAILED_WARNING.format(detail=exc.message))
            grouping = None
        else:
            usage.add(call_usage, model)
        if grouping is not None and not grouping.assignment:
            warnings.append(GROUP_FAILED_WARNING.format(detail="geen bruikbare indeling"))
            grouping = None
        if grouping is not None:
            if rest:
                warnings.append(AI_CUT_WARNING.format(left=len(rest)))
            # Wat Claude niet indeelde en de rest boven de 300: via het parent topic.
            grouping = research_ai.attach_rest(grouping, [k for k in ordered if k.key not in grouping.assignment],
                                               ordered)
    elif len(to_ai) >= 2:
        warnings.append(NO_CLAUDE_WARNING)
    if grouping is None:
        grouping = research_ai.fallback_grouping(ordered, services=services)

    if brand:
        grouping.groups.append(research_ai.brand_group(ctx.name))
        for item in brand:
            grouping.assignment[item.key] = BRAND_GROUP_ID
    return grouping


def _run(customer_id: str) -> None:
    ctx = _load(customer_id)
    cap = int(settings.ahrefs_research_max_units)
    budget = UnitBudget(cap)
    usage = _Usage()
    warnings: list[str] = []

    # 2. Bronnen.
    gsc = research_collect.collect_gsc(name=ctx.name, domain=ctx.domain, base_url=ctx.base_url,
                                       gsc_property=ctx.gsc_property)
    if gsc.message:
        warnings.append(gsc.message)
    seeds: list[research_collect.SeedTerm] = []
    if ctx.services:
        seeds = research_collect.collect_seeds(ctx.services, service_area=ctx.profile.service_area,
                                               country=COUNTRY, budget=budget, cap=int(cap * SEED_BUDGET_SHARE))
    else:
        warnings.append(NO_SERVICES_WARNING)
    items = research_collect.merge(gap=ctx.gap, opportunities=ctx.opportunities, gsc=gsc.queries, seeds=seeds)
    if not items:
        raise _Failed(NO_KEYWORDS_MESSAGE)

    # 3. DR, posities en cijfers.
    _update(customer_id, status="enriching")
    customer_dr = _enrich(ctx, items, budget)

    # 4. Groeperen.
    _update(customer_id, status="grouping")
    grouping = _group(ctx, items, usage, warnings)

    # 5. Alles in één keer wegschrijven; de keuzes van een vorige run vervallen.
    keywords = research_collect.finalize(items, competitors=ctx.competitors, assignment=grouping.assignment)
    used = {source for item in items.values() for source in item.sources}
    snapshot = ResearchSnapshot(
        customer_domain=ctx.domain,
        customer_dr=customer_dr,
        country=COUNTRY,
        competitors=list(ctx.competitors),
        groups=[group for group in grouping.groups if any(k.group_id == group.id for k in keywords)],
        keywords=keywords,
        warnings=[skipped_warning(step) for step in budget.skipped] + warnings,
        sources_used=[source for source in SOURCE_ORDER if source in used],
        gsc_available=gsc.available,
        has_profile_services=bool(ctx.services),
    )
    _update(customer_id, status="completed", data=snapshot.model_dump(mode="json"), edits=None,
            ahrefs_units=int(budget.spent), ai_usage=usage.total.model_dump(mode="json"),
            source_gap_completed_at=ctx.gap_completed_at,
            source_opportunities_completed_at=ctx.opportunities_completed_at,
            completed_at=_now(), error_message=None)


@celery_app.task(
    bind=True,
    name="app.worker.tasks.run_keyword_research_task",
    soft_time_limit=540,
    time_limit=600,
)
def run_keyword_research_task(self, customer_id: str) -> str:
    """Maakt het zoekwoordonderzoek van één klant (zie de module-docstring)."""
    if not _claim(customer_id):
        logger.info("Zoekwoordonderzoek %s niet gestart: niet gevonden of niet meer 'pending'.", customer_id)
        return customer_id
    try:
        _run(customer_id)
    except SoftTimeLimitExceeded:
        logger.warning("Zoekwoordonderzoek %s: tijdslimiet bereikt.", customer_id)
        _fail(customer_id, TIMEOUT_MESSAGE)
    except AhrefsServiceError as exc:
        logger.warning("Zoekwoordonderzoek %s: Ahrefs-fout (%s)", customer_id, exc.code)
        _fail(customer_id, AHREFS_FAILED_MESSAGE.format(detail=exc))
    except _Failed as exc:
        logger.warning("Zoekwoordonderzoek %s mislukt: %s", customer_id, exc)
        _fail(customer_id, str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.exception("Zoekwoordonderzoek %s onverwacht mislukt", customer_id)
        _fail(customer_id, f"Het zoekwoordonderzoek is gestopt door een interne fout ({type(exc).__name__}).")
    return customer_id
