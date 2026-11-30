"""Celery-taak: de themakaart van één klant maken (Zoekwoorden › Themakaart).

Statussen op `customer_keyword_theme_maps`: pending → collecting → grouping → completed, of
failed met een melding. Elke statuswissel werkt `updated_at` bij (het levensteken voor het
herstel van vastgelopen runs in de router). Bij een fout blijft `data` van de vorige geslaagde run
staan: het resultaat wordt pas aan het eind in één UPDATE geschreven.

1. Atomair claimen (`pending` → `collecting`, `started_at`); een tweede aflevering doet niets.
2. `collecting`: per domein (klant + de vijf uit de concurrentenscan) de 150 zoekwoorden met het
   meeste verkeer (`theme_collect.collect_domain`), binnen `AHREFS_THEME_MAP_MAX_UNITS`. Lukt de
   klant niet, of blijven er minder dan `MIN_COMPETITORS` concurrenten over, dan mislukt de run.
3. `grouping`: de ontdubbelde niet-merkzoekwoorden in thema's (Claude, anders de diensten als
   thema's), de berekening (`theme_compute.build_snapshot`) en "Waarom niet alles?" (Claude,
   anders een vaste tekst).
4. Alles in één keer wegschrijven, met de units, het Claude-verbruik en `completed_at` van de
   gebruikte concurrentenscan.

Geen sleutels of klantgegevens in logregels en foutmeldingen.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from celery.utils.log import get_task_logger

from app.core.config import settings
from app.db.models import CustomerCompetitorOverview, CustomerKeywordThemeMap as Row, CustomerWebsite
from app.db.session import SessionLocal
from app.features.competitor_analysis.schemas import AiUsage
from app.features.competitor_analysis.services.insights import add_usage
from app.features.customers.profile import CustomerProfile, parse_profile
from app.features.keywords.gap_schemas import MIN_COMPETITORS
from app.features.keywords.mappers import customer_domain
from app.features.keywords.schemas import COUNTRY
from app.features.keywords.services import theme_ai, theme_collect, theme_compute
from app.features.keywords.services.collect import UnitBudget
from app.features.keywords.gap_mappers import blocked_of, scan_top5
from app.features.keywords.theme_schemas import ACTIVE_THEME_MAP_STATUSES, ThemeGrouping, ThemeKeyword
from app.services.ahrefs import AhrefsServiceError
from app.services.anthropic import client as claude
from app.services.anthropic.client import AnthropicServiceError
from app.worker.celery_app import celery_app

logger = get_task_logger(__name__)

TIMEOUT_MESSAGE = "Het maken van de themakaart duurde te lang en is afgebroken. Probeer het opnieuw."
GONE_MESSAGE = "De klant bestaat niet meer."
AHREFS_FAILED_MESSAGE = "Ahrefs gaf een fout bij het maken van de themakaart: {detail}"
CUSTOMER_FAILED_MESSAGE = ("De zoekwoorden van de klant konden niet uit Ahrefs worden opgehaald ({detail}). "
                           "Probeer het later opnieuw.")
TOO_FEW_MESSAGE = (f"Van minder dan {MIN_COMPETITORS} concurrenten konden de zoekwoorden worden opgehaald "
                   "({detail}). Probeer het later opnieuw.")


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
            Row.customer_website_id == customer_id, Row.status.in_(ACTIVE_THEME_MAP_STATUSES),
        ).update(fields, synchronize_session=False)
        db.commit()


def _fail(customer_id: str, message: str) -> None:
    try:
        _update(customer_id, status="failed", error_message=message[:1000])
    except Exception:  # noqa: BLE001 - laatste poging; niets meer aan te doen
        logger.exception("Themakaart %s: status 'failed' niet opgeslagen", customer_id)


@dataclass
class _Context:
    """Wat de run bij de start uit de database leest."""

    domain: str
    competitors: list[str]
    profile: CustomerProfile
    source_scan_completed_at: datetime | None

    @property
    def services(self) -> list[str]:
        return [service.name for service in self.profile.services if service.name]


def _load(customer_id: str) -> _Context:
    with SessionLocal() as db:
        row = db.get(Row, customer_id)
        customer = db.get(CustomerWebsite, customer_id)
        if row is None or customer is None:
            raise _Failed(GONE_MESSAGE)
        scan = db.get(CustomerCompetitorOverview, customer_id)
        blocked = blocked_of(customer, scan)
        if blocked is not None:
            raise _Failed(blocked[1])
        domain = customer_domain(customer)
        return _Context(
            domain=domain,
            competitors=scan_top5(scan, domain) or [],
            profile=parse_profile(customer.profile),
            source_scan_completed_at=scan.completed_at,
        )


# --- de taak -------------------------------------------------------------------------------


@dataclass
class _Usage:
    total: AiUsage = field(default_factory=AiUsage)

    def add(self, usage: dict, model: str | None) -> None:
        self.total = add_usage(self.total, usage, model)


def _skipped(budget: UnitBudget) -> str:
    return "; ".join(budget.skipped) or "onbekende fout"


def _collect(ctx: _Context, budget: UnitBudget) -> dict[str, list[ThemeKeyword]]:
    """Klant eerst, dan de concurrenten in scanvolgorde; alleen de domeinen die lukten."""
    domains: dict[str, list[ThemeKeyword]] = {}
    rows = theme_collect.collect_domain(ctx.domain, country=COUNTRY, budget=budget)
    if rows is None:
        raise _Failed(CUSTOMER_FAILED_MESSAGE.format(detail=_skipped(budget)))
    domains[ctx.domain] = rows
    for competitor in ctx.competitors:
        rows = theme_collect.collect_domain(competitor, country=COUNTRY, budget=budget)
        if rows is not None:
            domains[competitor] = rows
    if len(domains) - 1 < MIN_COMPETITORS:
        raise _Failed(TOO_FEW_MESSAGE.format(detail=_skipped(budget)))
    return domains


def _group(customer_id: str, ctx: _Context, domains: dict[str, list[ThemeKeyword]],
           usage: _Usage) -> tuple[ThemeGrouping, bool]:
    """De indeling in thema's en of Claude die maakte."""
    keywords = theme_ai.ai_keywords(domains)
    services = ctx.services
    if len(keywords) >= 2 and claude.is_configured():
        try:
            grouping, call_usage, model = theme_ai.group_themes(
                keywords, services=services, company_type=ctx.profile.company_type,
                service_area=ctx.profile.service_area,
            )
        except AnthropicServiceError as exc:
            logger.warning("Themakaart %s: Claude-fout bij het indelen (%s)", customer_id, exc.code)
        else:
            usage.add(call_usage, model)
            if grouping.assignment:
                return grouping, True
            logger.warning("Themakaart %s: Claude gaf geen bruikbare indeling", customer_id)
    return theme_ai.fallback_themes(keywords, services=services), False


def _note(customer_id: str, expansion, candidates, *, has_services: bool, usage: _Usage) -> str | None:
    """"Waarom niet alles?": Claude, anders (of bij een lege tekst) de vaste tekst."""
    if not theme_ai.note_needed(expansion, candidates, has_services=has_services):
        return None
    if claude.is_configured():
        try:
            note, call_usage, model = theme_ai.write_expansion_note(expansion, candidates,
                                                                    has_services=has_services)
        except AnthropicServiceError as exc:
            logger.warning("Themakaart %s: Claude-fout bij 'Waarom niet alles?' (%s)", customer_id, exc.code)
        else:
            usage.add(call_usage, model)
            if note:
                return note
    return theme_ai.fallback_note(expansion, candidates, has_services=has_services)


def _run(customer_id: str) -> None:
    ctx = _load(customer_id)
    budget = UnitBudget(settings.ahrefs_theme_map_max_units)
    usage = _Usage()

    # 2. Ahrefs.
    domains = _collect(ctx, budget)

    # 3. Thema's, berekening en uitleg.
    _update(customer_id, status="grouping")
    has_services = bool(ctx.services)
    grouping, ai_used = _group(customer_id, ctx, domains, usage)
    snapshot, candidates = theme_compute.build_snapshot(ctx.domain, ctx.competitors, domains, grouping,
                                                        has_services=has_services, ai_used=ai_used)
    snapshot.expansion_note = _note(customer_id, snapshot.expansion, candidates, has_services=has_services,
                                    usage=usage)

    # 4. Alles in één keer wegschrijven.
    _update(customer_id, status="completed", data=snapshot.model_dump(mode="json"), target=ctx.domain,
            country=COUNTRY, ahrefs_units=int(budget.spent), ai_usage=usage.total.model_dump(mode="json"),
            source_scan_completed_at=ctx.source_scan_completed_at, completed_at=_now(), error_message=None)


@celery_app.task(
    bind=True,
    name="app.worker.tasks.run_keyword_theme_map_task",
    soft_time_limit=540,
    time_limit=600,
)
def run_keyword_theme_map_task(self, customer_id: str) -> str:
    """Maakt de themakaart van één klant (zie de module-docstring)."""
    if not _claim(customer_id):
        logger.info("Themakaart %s niet gestart: niet gevonden of niet meer 'pending'.", customer_id)
        return customer_id
    try:
        _run(customer_id)
    except SoftTimeLimitExceeded:
        logger.warning("Themakaart %s: tijdslimiet bereikt.", customer_id)
        _fail(customer_id, TIMEOUT_MESSAGE)
    except AhrefsServiceError as exc:
        logger.warning("Themakaart %s: Ahrefs-fout (%s)", customer_id, exc.code)
        _fail(customer_id, AHREFS_FAILED_MESSAGE.format(detail=exc))
    except _Failed as exc:
        logger.warning("Themakaart %s mislukt: %s", customer_id, exc)
        _fail(customer_id, str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.exception("Themakaart %s onverwacht mislukt", customer_id)
        _fail(customer_id, f"Het maken van de themakaart is gestopt door een interne fout ({type(exc).__name__}).")
    return customer_id
