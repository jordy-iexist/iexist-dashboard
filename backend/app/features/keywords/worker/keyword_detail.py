"""Celery-taak: het detail van één zoekwoord van één klant ophalen (Zoekwoorden › Zoekwoorddetail).

Statussen op `customer_keyword_details`: pending → collecting → crawling → advising →
completed, of failed met een melding. Elke statuswissel werkt `updated_at` bij (het levensteken
voor het herstel van vastgelopen runs in de router). Bij een fout blijft `data` van de vorige
geslaagde run staan: het resultaat wordt pas aan het eind in één UPDATE geschreven (Vernieuwen
laat het oude resultaat dus staan tot het nieuwe klaar is).

1. Atomair claimen (`pending` → `collecting`, `started_at`); een tweede aflevering doet niets.
2. `collecting`: Ahrefs-overview met 24 maanden historie en de SERP (top 10 + features); de DR
   van de klant uit de concurrentenscan of Zoekwoordkansen, anders live (`domain_overview`).
3. `crawling`: de top 10 ophalen en de woorden tellen (met browser-herkansing).
4. Rekenregels (`detail_compute`) en de bestaande pagina van de klant: de eigen positie in de
   SERP, anders de bekende posities (`proposal.keyword_data`, PRT + quick wins), anders de kans
   uit Zoekwoordkansen.
5. `advising`: één Claude-aanroep (`detail_ai.advise`). Zonder sleutel, bij een fout of bij een
   time-out blijven de AI-velden leeg met een melding in `ai.error`; de run wordt toch
   `completed` en de Ahrefs-gegevens blijven behouden.
6. Alles in één keer wegschrijven.

Alle Ahrefs-stappen lopen via `collect.UnitBudget` (`AHREFS_KEYWORD_DETAIL_MAX_UNITS`). Geen
sleutels of klantgegevens in logregels en foutmeldingen.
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
    CustomerKeywordDetail as Row,
    CustomerKeywordOpportunities,
    CustomerWebsite,
    LaunchSitemapSnapshot,
)
from app.db.session import SessionLocal
from app.features.competitor_analysis.schemas import AiUsage
from app.features.competitor_analysis.services import pipeline, proposal
from app.features.competitor_analysis.services.insights import add_usage
from app.features.customers.profile import CustomerProfile, parse_profile
from app.features.customers.rankings import keyword_key
from app.features.keywords.detail_schemas import (
    ACTIVE_DETAIL_STATUSES,
    TOP_N,
    AiAdvice,
    ExistingPage,
    Feasibility,
    IntentInfo,
    KeywordDetailData,
)
from app.features.keywords.mappers import customer_domain
from app.features.keywords.opportunity_mappers import snapshot_of as opportunity_snapshot_of
from app.features.keywords.services import detail_ai, detail_collect, detail_compute, opportunity_collect
from app.features.keywords.services.collect import UnitBudget
from app.features.keywords.worker.opportunities import scan_domain_rating
from app.features.keywords.worker.refresh import skipped_warning
from app.features.launch_checklist.services.discovery import root_domain_of
from app.services.ahrefs import AhrefsServiceError
from app.services.ahrefs import client as ahrefs
from app.services.anthropic import client as claude
from app.services.anthropic.client import AnthropicServiceError
from app.worker.celery_app import celery_app

logger = get_task_logger(__name__)

TIMEOUT_MESSAGE = "Het ophalen van dit zoekwoord duurde te lang en is afgebroken. Probeer het opnieuw."
GONE_MESSAGE = "De klant of het zoekwoord bestaat niet meer."
AHREFS_FAILED_MESSAGE = "Ahrefs gaf een fout bij het ophalen van dit zoekwoord: {detail}"
NO_DATA_MESSAGE = "Ahrefs leverde geen gegevens voor dit zoekwoord ({detail})."
AI_NOT_CONFIGURED = "Claude niet geconfigureerd: ANTHROPIC_API_KEY ontbreekt, dus geen advies."
AI_FAILED = "Claude gaf geen advies: {detail}"
AI_TIMEOUT = "Claude gaf niet op tijd advies; de cijfers zijn wel opgehaald."
AI_UNEXPECTED = "Claude gaf geen advies door een interne fout ({name})."
# De Claude-aanroep moet ruim binnen de soft time limit (540 s) blijven.
AI_TIMEOUT_SECONDS = 180.0


class _Failed(Exception):
    """De run kan niet verder; de tekst is de melding voor de gebruiker."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --- database ------------------------------------------------------------------------------


def _claim(detail_id: str) -> bool:
    """`pending` → `collecting` in één update; False als de rij niet (meer) op `pending` staat."""
    now = _now()
    with SessionLocal() as db:
        count = db.query(Row).filter(Row.id == detail_id, Row.status == "pending").update(
            {"status": "collecting", "started_at": now, "updated_at": now}, synchronize_session=False,
        )
        db.commit()
        return count == 1


def _update(detail_id: str, **fields: Any) -> None:
    """Werk de rij bij (altijd `updated_at`), maar alleen zolang de run actief is."""
    fields["updated_at"] = _now()
    with SessionLocal() as db:
        db.query(Row).filter(Row.id == detail_id, Row.status.in_(ACTIVE_DETAIL_STATUSES)).update(
            fields, synchronize_session=False,
        )
        db.commit()


def _fail(detail_id: str, message: str) -> None:
    try:
        _update(detail_id, status="failed", error=message[:1000])
    except Exception:  # noqa: BLE001 - laatste poging; niets meer aan te doen
        logger.exception("Zoekwoorddetail %s: status 'failed' niet opgeslagen", detail_id)


@dataclass
class _Context:
    """Wat de run bij de start uit de database leest."""

    customer_id: str
    keyword: str
    key: str
    country: str
    name: str
    domain: str
    root: str | None
    profile: CustomerProfile
    tone: str | None
    sitemap: dict = field(default_factory=dict)
    customer_dr: int | None = None
    # De kans uit Zoekwoordkansen voor dit zoekwoord: (url, positie).
    opportunity_page: tuple[str | None, int | None] | None = None


def _opportunity(row: CustomerKeywordOpportunities | None, domain: str, key: str):
    """(DR uit Zoekwoordkansen, (url, positie) van de kans voor dit zoekwoord)."""
    snapshot = opportunity_snapshot_of(row)
    if snapshot is None or not domain or snapshot.customer_domain != domain:
        return None, None
    page = next(
        ((item.url, item.position) for item in snapshot.opportunities
         if item.key == key or any(keyword_key(v.keyword) == key for v in item.variants)),
        None,
    )
    return snapshot.customer_dr, page


def _load(detail_id: str) -> _Context:
    with SessionLocal() as db:
        row = db.get(Row, detail_id)
        customer = db.get(CustomerWebsite, row.customer_website_id) if row is not None else None
        if row is None or customer is None:
            raise _Failed(GONE_MESSAGE)
        domain = customer_domain(customer)
        base_url = str(customer.base_url or "")
        snapshot = db.get(LaunchSitemapSnapshot, customer.id)
        opp_dr, opp_page = _opportunity(db.get(CustomerKeywordOpportunities, customer.id), domain, row.keyword_key)
        scan_dr = scan_domain_rating(db.get(CustomerCompetitorOverview, customer.id), domain)
        return _Context(
            customer_id=customer.id,
            keyword=row.keyword,
            key=row.keyword_key,
            country=(row.country or settings.ahrefs_country or "nl").strip().lower(),
            name=customer.name or "",
            domain=domain,
            root=root_domain_of(base_url) if base_url else None,
            profile=parse_profile(customer.profile),
            tone=(customer.tone_of_voice or "").strip() or None,
            sitemap=snapshot.entries if snapshot is not None and isinstance(snapshot.entries, dict) else {},
            customer_dr=scan_dr if scan_dr is not None else opp_dr,
            opportunity_page=opp_page,
        )


def _known_page(ctx: _Context) -> ExistingPage | None:
    """De bestaande pagina buiten de SERP om: PRT en quick wins, anders Zoekwoordkansen."""
    try:
        with SessionLocal() as db:
            customer = db.get(CustomerWebsite, ctx.customer_id)
            known = proposal.keyword_data(db, customer).by_key().get(ctx.key) if customer is not None else None
    except SoftTimeLimitExceeded:
        raise
    except Exception:  # noqa: BLE001 - de bekende posities zijn een extraatje
        logger.warning("Zoekwoorddetail: bekende posities niet opgehaald", exc_info=True)
        known = None
    if known is not None and known.url:
        return ExistingPage(url=known.url, position=known.position)
    if ctx.opportunity_page and ctx.opportunity_page[0]:
        return ExistingPage(url=ctx.opportunity_page[0], position=ctx.opportunity_page[1])
    return None


def _existing_page(ctx: _Context, result: ahrefs.AhrefsResult, facts: pipeline.SerpFacts) -> ExistingPage | None:
    if facts.own_rank is not None:
        rows = ahrefs.organic_rows(result, 10_000)
        row = next((r for r in rows if r["organic_position"] == facts.own_rank), None)
        if row is not None and row.get("url"):
            return ExistingPage(url=str(row["url"]).strip(), position=facts.own_rank)
    return _known_page(ctx)


# --- de taak -------------------------------------------------------------------------------


def _advise(ctx: _Context, data: KeywordDetailData) -> AiUsage:
    """Stap 5: vult `data.ai`, `intent.nuance`, `dr_verdict` en `internal_links` (in place) en
    geeft het Claude-verbruik terug. Gooit niet: elke fout wordt `ai.error`."""
    if not claude.is_configured():
        data.ai = AiAdvice(error=AI_NOT_CONFIGURED)
        return AiUsage()
    links = detail_ai.sitemap_links(
        ctx.sitemap, keyword=ctx.keyword,
        exclude_url=data.feasibility.existing_page.url if data.feasibility.existing_page else None,
    )
    try:
        result, call_usage, model = detail_ai.advise(
            keyword=ctx.keyword, data=data, customer_name=ctx.name, customer_domain=ctx.domain or None,
            profile=ctx.profile, tone=ctx.tone, links=links, timeout=AI_TIMEOUT_SECONDS,
        )
    except AnthropicServiceError as exc:
        logger.warning("Zoekwoorddetail: Claude-fout (%s)", exc.code)
        data.ai = AiAdvice(error=AI_FAILED.format(detail=exc.message))
        return AiUsage()
    except SoftTimeLimitExceeded:
        logger.warning("Zoekwoorddetail: tijdslimiet tijdens het advies")
        data.ai = AiAdvice(error=AI_TIMEOUT)
        return AiUsage()
    except Exception as exc:  # noqa: BLE001 - de Ahrefs-gegevens blijven behouden
        logger.exception("Zoekwoorddetail: onverwachte fout bij Claude")
        data.ai = AiAdvice(error=AI_UNEXPECTED.format(name=type(exc).__name__))
        return AiUsage()
    data.ai = AiAdvice(geo_opportunity=result.geo_opportunity, advice=result.advice)
    data.intent.nuance = result.intent_nuance
    data.feasibility.dr_verdict = result.dr_verdict
    data.feasibility.internal_links = result.internal_links
    return add_usage(None, call_usage, model)


def _run(detail_id: str) -> None:
    ctx = _load(detail_id)
    budget = UnitBudget(settings.ahrefs_keyword_detail_max_units)

    # 2. Ahrefs.
    overview = detail_collect.collect_overview(ctx.keyword, country=ctx.country, budget=budget)
    serp = detail_collect.collect_serp(ctx.keyword, country=ctx.country, budget=budget)
    if overview is None and serp is None:
        detail = "; ".join(budget.skipped) or "geen resultaat"
        raise _Failed(NO_DATA_MESSAGE.format(detail=detail))
    customer_dr = ctx.customer_dr
    if customer_dr is None and ctx.domain:
        customer_dr = opportunity_collect.collect_domain_rating(ctx.domain, country=ctx.country, budget=budget)
    result = serp or ahrefs.AhrefsResult()
    facts = pipeline.serp_facts(result, top_n=TOP_N, target_url=None, customer_root=ctx.root,
                                with_serp=True, with_authority=True)

    # 3. Woorden tellen.
    _update(detail_id, status="crawling")
    urls = [r.url for r in detail_compute.top10(result, customer_root=ctx.root)]
    words = detail_collect.count_words(urls, beat=lambda: _update(detail_id))

    # 4. Rekenregels.
    top = detail_compute.top10(result, customer_root=ctx.root, words=words)
    history = detail_compute.history_points((overview or {}).get("volume_monthly_history"))
    primary, all_intents = detail_compute.intents((overview or {}).get("intents"))
    serp_info = detail_compute.serp_info(result, facts, top, customer_root=ctx.root,
                                         overview_features=(overview or {}).get("serp_features") or [])
    median = detail_compute.median(top)
    data = KeywordDetailData(
        metrics=detail_compute.metrics(overview, ads_top=serp_info.ads_top if serp is not None else None,
                                       usd_eur_rate=settings.ahrefs_usd_eur_rate),
        history=history,
        season=detail_compute.season(history),
        intent=IntentInfo(primary=primary, all=all_intents),
        serp=serp_info,
        top10=top,
        median=median,
        feasibility=Feasibility(customer_dr=customer_dr, median_dr=median.domain_rating,
                                existing_page=_existing_page(ctx, result, facts)),
        warnings=[skipped_warning(step) for step in budget.skipped],
    )

    # 5. Claude.
    _update(detail_id, status="advising")
    usage = _advise(ctx, data)

    # 6. Alles in één keer wegschrijven.
    _update(detail_id, status="completed", data=data.model_dump(mode="json"), ahrefs_units=int(budget.spent),
            ai_usage=usage.model_dump(mode="json"), completed_at=_now(), error=None)


@celery_app.task(
    bind=True,
    name="app.worker.tasks.run_keyword_detail_task",
    soft_time_limit=540,
    time_limit=600,
)
def run_keyword_detail_task(self, detail_id: str) -> str:
    """Haalt het detail van één zoekwoord op (zie de module-docstring)."""
    if not _claim(detail_id):
        logger.info("Zoekwoorddetail %s niet gestart: niet gevonden of niet meer 'pending'.", detail_id)
        return detail_id
    try:
        _run(detail_id)
    except SoftTimeLimitExceeded:
        logger.warning("Zoekwoorddetail %s: tijdslimiet bereikt.", detail_id)
        _fail(detail_id, TIMEOUT_MESSAGE)
    except AhrefsServiceError as exc:
        logger.warning("Zoekwoorddetail %s: Ahrefs-fout (%s)", detail_id, exc.code)
        _fail(detail_id, AHREFS_FAILED_MESSAGE.format(detail=exc))
    except _Failed as exc:
        logger.warning("Zoekwoorddetail %s mislukt: %s", detail_id, exc)
        _fail(detail_id, str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.exception("Zoekwoorddetail %s onverwacht mislukt", detail_id)
        _fail(detail_id, f"Het ophalen is gestopt door een interne fout ({type(exc).__name__}).")
    return detail_id
