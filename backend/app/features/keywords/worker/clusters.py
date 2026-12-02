"""Celery-taak: de zoekwoordclusters van één klant berekenen (scherm Clusters).

Statussen op `customer_keyword_clusters`: pending → running → completed, of failed met een
melding. Elke stap werkt `updated_at` bij (het levensteken voor het herstel van vastgelopen runs
in de router). Bij een fout blijft `data` van de vorige geslaagde run staan: het resultaat wordt
pas aan het eind in één UPDATE geschreven. `resolved` en `tasks` raakt de taak nooit aan.

1. Atomair claimen (`pending` → `running`, `started_at`); een tweede aflevering doet niets.
2. De gevolgde zoekwoorden uit ProRankTracker (`cluster_collect.collect_tracked`).
3. De top 10 per zoekwoord via Ahrefs binnen `AHREFS_CLUSTERS_MAX_UNITS`; SERP's uit de vorige
   run die jong genoeg zijn worden hergebruikt (`collect_serps(previous=...)`).
4. Search Console-weekdata voor kannibalisatie (`collect_gsc`; gooit niet, zonder koppeling of
   property loopt de run gewoon door).
5. Clusters en problemen (`cluster_compute.build_raw`), daarna één Claude-aanroep voor de namen
   en teksten (`cluster_ai`); valt Claude uit, dan blijven de vaste teksten staan.
6. Alles in één keer wegschrijven, met de units en het Claude-verbruik.

Geen sleutels of klantgegevens in logregels en foutmeldingen.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from celery.utils.log import get_task_logger

from app.core.config import settings
from app.db.models import CustomerKeywordClusters as Row, CustomerWebsite
from app.db.session import SessionLocal
from app.features.competitor_analysis.schemas import AiUsage
from app.features.competitor_analysis.services.insights import add_usage
from app.features.customers.profile import CustomerProfile, parse_profile
from app.features.keywords.cluster_schemas import ACTIVE_CLUSTER_STATUSES
from app.features.keywords.schemas import COUNTRY
from app.features.keywords.services import cluster_ai, cluster_collect, cluster_compute
from app.features.keywords.services.cluster_collect import ClusterCollectError
from app.features.keywords.services.collect import UnitBudget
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
    profile: CustomerProfile
    previous_serps: dict[str, Any]

    @property
    def services(self) -> list[str]:
        return [service.name for service in self.profile.services if service.name]


def _load(customer_id: str) -> _Context:
    with SessionLocal() as db:
        row = db.get(Row, customer_id)
        customer = db.get(CustomerWebsite, customer_id)
        if row is None or customer is None:
            raise _Failed(GONE_MESSAGE)
        data = row.data if isinstance(row.data, dict) else {}
        previous = data.get("serps")
        return _Context(
            customer=_Customer(base_url=str(customer.base_url or ""), gsc_property=customer.gsc_property),
            profile=parse_profile(customer.profile),
            previous_serps=previous if isinstance(previous, dict) else {},
        )


# --- de taak -------------------------------------------------------------------------------


@dataclass
class _Usage:
    total: AiUsage = field(default_factory=AiUsage)

    def add(self, usage: dict, model: str | None) -> None:
        self.total = add_usage(self.total, usage, model)


def _texts(customer_id: str, ctx: _Context, raw: dict[str, Any], usage: _Usage) -> dict[str, Any]:
    """Namen en probleemteksten van Claude; zonder Claude of bij een fout de vaste teksten."""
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
    budget = UnitBudget(settings.ahrefs_clusters_max_units)
    usage = _Usage()

    # 2. ProRankTracker.
    keywords = cluster_collect.collect_tracked(ctx.customer.base_url)
    _heartbeat(customer_id)

    # 3. Ahrefs-SERP's (met hergebruik van de vorige run).
    serps = cluster_collect.collect_serps(keywords, country=COUNTRY, budget=budget, previous=ctx.previous_serps)
    _heartbeat(customer_id)

    # 4. Search Console.
    weeks = cluster_collect.gsc_weeks()
    gsc = cluster_collect.collect_gsc(ctx.customer, keywords, weeks)
    _heartbeat(customer_id)

    # 5. Clusters, problemen en teksten.
    raw = cluster_compute.build_raw(keywords, serps.serps, weeks=weeks, gsc_state=gsc.state,
                                    gsc_message=gsc.message, gsc_rows=gsc.rows, skipped_keywords=serps.skipped)
    raw = _texts(customer_id, ctx, raw, usage)

    # 6. Alles in één keer wegschrijven.
    _update(customer_id, status="completed", data=raw, ahrefs_units=int(budget.spent),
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
