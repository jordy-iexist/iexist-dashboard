"""Celery-taak: de zoekwoordclusters van één klant berekenen (scherm Clusters).

Statussen op `customer_keyword_clusters`: pending → running → completed, of failed met een
melding. Elke stap werkt `updated_at` bij (het levensteken voor het herstel van vastgelopen runs
in de router). Bij een fout blijft `data` van de vorige geslaagde run staan: het resultaat wordt
pas aan het eind in één UPDATE geschreven. `resolved` en `tasks` raakt de taak nooit aan.

1. Atomair claimen (`pending` → `running`, `started_at`); een tweede aflevering doet niets.
2. De gevolgde zoekwoorden uit ProRankTracker (`cluster_collect.collect_tracked`; optioneel).
3. Search Console: zoekterm × pagina over 90 dagen (`collect_queries`; gooit niet).
4. Zoekwoorden samenvoegen (`cluster_compute.merge_keywords`); levert dat niets op (geen PRT én
   geen Search Console), dan faalt de run met een melding.
5. Claude deelt in op onderwerp en kiest per zoekwoord de doelpagina (`cluster_ai.group_clusters`);
   zonder Claude of bij een fout de terugval op de diensten (`fallback_grouping`).
6. Kannibalisatiekandidaten uit de 90 dagen en hun weekdata (`collect_gsc`, alleen voor die
   kandidaten).
7. Clusters en problemen (`cluster_compute.build_raw`), daarna één Claude-aanroep voor de
   probleemteksten (`cluster_ai.write_texts`); valt Claude uit, dan blijven de vaste teksten staan.
8. Alles in één keer wegschrijven, met het Claude-verbruik van beide aanroepen (geen Ahrefs: 0 units).

Geen sleutels of klantgegevens in logregels en foutmeldingen.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from celery.utils.log import get_task_logger

from app.db.models import CustomerKeywordClusters as Row, CustomerWebsite
from app.db.session import SessionLocal
from app.features.competitor_analysis.schemas import AiUsage
from app.features.competitor_analysis.services.insights import add_usage
from app.features.customers.profile import CustomerProfile, parse_profile
from app.features.customers.rankings import host_of
from app.features.keywords.cluster_schemas import ACTIVE_CLUSTER_STATUSES
from app.features.keywords.services import cluster_ai, cluster_collect, cluster_compute
from app.features.keywords.services.cluster_collect import ClusterCollectError, GscResult
from app.features.keywords.services.cluster_compute import ClusterGrouping
from app.services.anthropic import client as claude
from app.services.anthropic.client import AnthropicServiceError
from app.worker.celery_app import celery_app

logger = get_task_logger(__name__)

TIMEOUT_MESSAGE = "Het berekenen van de clusters duurde te lang en is afgebroken. Probeer het opnieuw."
GONE_MESSAGE = "De klant bestaat niet meer."
INTERNAL_MESSAGE = "Het berekenen van de clusters is gestopt door een interne fout ({detail}). Probeer het opnieuw."


class _Failed(Exception):
    """De run kan niet verder; de tekst is de melding voor de gebruiker."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --- database ------------------------------------------------------------------------------


def _claim(customer_id: str) -> bool:
    """`pending` → `running` in één update; False als de rij niet (meer) op `pending` staat."""
    now = _now()
    with SessionLocal() as db:
        count = db.query(Row).filter(
            Row.customer_website_id == customer_id, Row.status == "pending",
        ).update({"status": "running", "started_at": now, "updated_at": now}, synchronize_session=False)
        db.commit()
        return count == 1


def _update(customer_id: str, **fields: Any) -> None:
    """Werk de rij bij (altijd `updated_at`), maar alleen zolang de run actief is."""
    fields["updated_at"] = _now()
    with SessionLocal() as db:
        db.query(Row).filter(
            Row.customer_website_id == customer_id, Row.status.in_(ACTIVE_CLUSTER_STATUSES),
        ).update(fields, synchronize_session=False)
        db.commit()


def _heartbeat(customer_id: str) -> None:
    _update(customer_id)


def _fail(customer_id: str, message: str) -> None:
    try:
        _update(customer_id, status="failed", error_message=message[:1000])
    except Exception:  # noqa: BLE001 - laatste poging; niets meer aan te doen
        logger.exception("Clusters %s: status 'failed' niet opgeslagen", customer_id)


@dataclass
class _Customer:
    """Wat `cluster_collect.collect_gsc` van de klant gebruikt (los van de databasesessie)."""

    base_url: str
    gsc_property: str | None


@dataclass
class _Context:
    """Wat de run bij de start uit de database leest."""

    customer: _Customer
    name: str
    domain: str
    profile: CustomerProfile

    @property
    def services(self) -> list[str]:
        return [service.name for service in self.profile.services if service.name]


def _load(customer_id: str) -> _Context:
    with SessionLocal() as db:
        row = db.get(Row, customer_id)
        customer = db.get(CustomerWebsite, customer_id)
        if row is None or customer is None:
            raise _Failed(GONE_MESSAGE)
        base_url = str(customer.base_url or "")
        return _Context(
            customer=_Customer(base_url=base_url, gsc_property=customer.gsc_property),
            name=str(customer.name or ""),
            domain=host_of(base_url) or str(customer.domain or ""),
            profile=parse_profile(customer.profile),
        )


# --- de taak -------------------------------------------------------------------------------


@dataclass
class _Usage:
    total: AiUsage = field(default_factory=AiUsage)

    def add(self, usage: dict, model: str | None) -> None:
        self.total = add_usage(self.total, usage, model)


def _group(customer_id: str, ctx: _Context, keywords: list[dict[str, Any]], pages: list[str],
           usage: _Usage) -> tuple[ClusterGrouping, bool]:
    """De indeling op onderwerp en of Claude die maakte; anders de terugval op de diensten."""
    if claude.is_configured():
        try:
            grouping, call_usage, model = cluster_ai.group_clusters(
                keywords, pages, services=ctx.services, company_type=ctx.profile.company_type,
                service_area=ctx.profile.service_area,
            )
        except AnthropicServiceError as exc:
            logger.warning("Clusters %s: Claude-fout bij het indelen (%s)", customer_id, exc.code)
        else:
            usage.add(call_usage, model)
            if grouping.assignment:
                return grouping, True
            logger.warning("Clusters %s: Claude gaf geen bruikbare indeling", customer_id)
    return cluster_ai.fallback_grouping(keywords, services=ctx.services), False


def _texts(customer_id: str, ctx: _Context, raw: dict[str, Any], usage: _Usage) -> dict[str, Any]:
    """Probleemteksten van Claude; zonder Claude of bij een fout de vaste teksten."""
    if not claude.is_configured() or not cluster_ai.needs_call(raw):
        return raw
    try:
        texts, call_usage, model = cluster_ai.write_texts(
            raw, services=ctx.services, company_type=ctx.profile.company_type,
            service_area=ctx.profile.service_area,
        )
    except AnthropicServiceError as exc:
        logger.warning("Clusters %s: Claude-fout bij de teksten (%s)", customer_id, exc.code)
        return raw
    usage.add(call_usage, model)
    return cluster_ai.apply_ai(raw, texts)


def _run(customer_id: str) -> None:
    ctx = _load(customer_id)
    usage = _Usage()

    # 2. ProRankTracker (optioneel).
    tracked, prt_message = cluster_collect.collect_tracked(ctx.customer.base_url)
    _heartbeat(customer_id)

    # 3. Search Console: zoekterm × pagina over 90 dagen.
    queries = cluster_collect.collect_queries(ctx.customer)
    _heartbeat(customer_id)

    # 4. Zoekwoorden samenvoegen.
    keywords = cluster_compute.merge_keywords(tracked, queries.rows, name=ctx.name, domain=ctx.domain)
    if not keywords:
        raise ClusterCollectError(cluster_collect.no_keywords_message(prt_message, queries))
    pages = cluster_compute.own_pages(keywords, queries.rows)

    # 5. Indelen op onderwerp, met de doelpagina per zoekwoord.
    grouping, ai_grouping = _group(customer_id, ctx, keywords, pages, usage)
    _heartbeat(customer_id)

    # 6. Kannibalisatie: kandidaten uit de 90 dagen, weekdata alleen voor die kandidaten.
    weeks = cluster_collect.gsc_weeks()
    candidates: list[dict[str, Any]] = []
    weekly = GscResult(state="ok")
    if queries.state == "ok":
        candidates = cluster_compute.cannibalization_candidates(queries.rows, keywords)
        if candidates:
            weekly = cluster_collect.collect_gsc(ctx.customer, candidates, weeks)
            if weekly.state != "ok":
                logger.warning("Clusters %s: weekdata niet opgehaald (%s)", customer_id, weekly.state)
    _heartbeat(customer_id)

    # 7. Clusters, problemen en teksten.
    raw = cluster_compute.build_raw(
        keywords, grouping, weeks=weeks, gsc_state=queries.state, gsc_message=queries.message,
        candidates=candidates, gsc_rows=weekly.rows if weekly.state == "ok" else {}, ai_grouping=ai_grouping,
        prt_message=prt_message,
    )
    raw = _texts(customer_id, ctx, raw, usage)

    # 8. Alles in één keer wegschrijven.
    _update(customer_id, status="completed", data=raw, ahrefs_units=0,
            ai_usage=usage.total.model_dump(mode="json"), completed_at=_now(), error_message=None)


@celery_app.task(
    bind=True,
    name="app.worker.tasks.run_keyword_clusters_task",
    soft_time_limit=540,
    time_limit=600,
)
def run_keyword_clusters_task(self, customer_id: str) -> str:
    """Berekent de zoekwoordclusters van één klant (zie de module-docstring)."""
    if not _claim(customer_id):
        logger.info("Clusters %s niet gestart: niet gevonden of niet meer 'pending'.", customer_id)
        return customer_id
    try:
        _run(customer_id)
    except SoftTimeLimitExceeded:
        logger.warning("Clusters %s: tijdslimiet bereikt.", customer_id)
        _fail(customer_id, TIMEOUT_MESSAGE)
    except (ClusterCollectError, _Failed) as exc:
        logger.warning("Clusters %s mislukt: %s", customer_id, exc)
        _fail(customer_id, str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.exception("Clusters %s onverwacht mislukt", customer_id)
        _fail(customer_id, INTERNAL_MESSAGE.format(detail=type(exc).__name__))
    return customer_id
