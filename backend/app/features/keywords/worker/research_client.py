"""Celery-taak: de teksten van de klantversie van het zoekwoordonderzoek schrijven.

De router heeft de bevroren kopie al gemaakt (status `writing`, teksten leeg). Deze taak:
1. Leest de kopie, het klantprofiel en (als het onderzoek sinds de kopie niet opnieuw is
   voltooid) de intentie en dienst per groep. Werkt `updated_at` bij (het levensteken voor het
   herstel van vastgelopen versies in de router).
2. Eén Claude-aanroep (`client_ai.write_client_texts`). Bij een fout of zonder Claude: lege
   teksten en de melding "vul ze zelf in"; de status wordt toch `ready`.
3. Schrijft de teksten in de kopie en zet de status op `ready`, maar alleen als de versie nog
   dezelfde is (status `writing` en hetzelfde `created_at`).
Een onverwachte fout in de rest geeft `failed` met een melding. Geen klantgegevens in logregels.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from celery.utils.log import get_task_logger

from app.db.models import (
    CustomerKeywordResearch,
    CustomerKeywordResearchClient as Row,
    CustomerWebsite,
)
from app.db.session import SessionLocal
from app.features.competitor_analysis.services.insights import add_usage
from app.features.customers.profile import parse_profile
from app.features.keywords.client_mappers import ClientTexts, apply_ai_texts, report_of
from app.features.keywords.client_schemas import CLAUDE_FAILED_WARNING, ClientReport
from app.features.keywords.research_mappers import snapshot_of
from app.features.keywords.services import client_ai
from app.features.launch_checklist.services.scan_recovery import as_utc
from app.worker.celery_app import celery_app

logger = get_task_logger(__name__)

GONE_MESSAGE = "De klantversie of de klant bestaat niet meer."
INVALID_MESSAGE = "De kopie van de klantversie is ongeldig. Maak de klantversie opnieuw."


class _Failed(Exception):
    """De taak kan niet verder; de tekst is de melding voor de gebruiker."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _update(customer_id: str, created_at: datetime | None, **fields: Any) -> bool:
    """Werk de rij bij (altijd `updated_at`), alleen zolang dezelfde versie `writing` is."""
    fields["updated_at"] = _now()
    with SessionLocal() as db:
        row = db.get(Row, customer_id)
        if row is None or row.status != "writing":
            return False
        if created_at is not None and as_utc(row.created_at) != created_at:
            return False
        for name, value in fields.items():
            setattr(row, name, value)
        db.commit()
        return True


def _load(customer_id: str) -> tuple[datetime | None, ClientReport, client_ai.CustomerInfo,
                                      dict[str, client_ai.GroupInfo]]:
    with SessionLocal() as db:
        row = db.get(Row, customer_id)
        customer = db.get(CustomerWebsite, customer_id)
        if row is None or customer is None:
            raise _Failed(GONE_MESSAGE)
        report = report_of(row)
        if report is None:
            raise _Failed(INVALID_MESSAGE)
        profile = parse_profile(customer.profile)
        info = client_ai.CustomerInfo(
            name=str(customer.name or report.customer_name),
            form_of_address=report.form_of_address,
            company_type=profile.company_type,
            service_area=profile.service_area,
            target_audience=profile.target_audience,
            services=list(dict.fromkeys(s.name for s in profile.services if s.name)),
        )
        groups: dict[str, client_ai.GroupInfo] = {}
        research = db.get(CustomerKeywordResearch, customer_id)
        snapshot = snapshot_of(research)
        # Alleen als het onderzoek nog hetzelfde is als bij de kopie (anders kunnen id's iets anders zijn).
        if snapshot is not None and as_utc(research.completed_at) == as_utc(row.source_completed_at):
            groups = {g.id: client_ai.GroupInfo(intent=g.intent, service=g.service) for g in snapshot.groups}
        return as_utc(row.created_at), report, info, groups


def _run(customer_id: str) -> None:
    created_at, report, customer, groups = _load(customer_id)
    if not _update(customer_id, created_at):  # levensteken; een nieuwere versie wint
        logger.info("Klantversie %s: niet meer 'writing' of vervangen; niets te doen.", customer_id)
        return

    warning: str | None = None
    usage = None
    try:
        texts, call_usage, model = client_ai.write_client_texts(report, customer=customer, groups=groups)
        usage = add_usage(None, call_usage, model).model_dump(mode="json")
    except Exception as exc:  # noqa: BLE001 - AnthropicServiceError of iets anders: zelf invullen
        logger.warning("Klantversie %s: Claude kon de teksten niet schrijven (%s)", customer_id,
                       getattr(exc, "code", type(exc).__name__))
        texts, warning = ClientTexts(), CLAUDE_FAILED_WARNING

    content = apply_ai_texts(report, texts).model_dump(mode="json")
    if not _update(customer_id, created_at, status="ready", content=content, warning=warning,
                   error_message=None, ai_usage=usage):
        logger.info("Klantversie %s: intussen vervangen; teksten niet opgeslagen.", customer_id)


def _fail(customer_id: str, message: str) -> None:
    try:
        _update(customer_id, None, status="failed", error_message=message[:1000])
    except Exception:  # noqa: BLE001 - laatste poging; niets meer aan te doen
        logger.exception("Klantversie %s: status 'failed' niet opgeslagen", customer_id)


@celery_app.task(
    bind=True,
    name="app.worker.tasks.write_research_client_texts_task",
    soft_time_limit=240,
    time_limit=300,
)
def write_research_client_texts_task(self, customer_id: str) -> str:
    """Schrijft de teksten van de klantversie van één klant (zie de module-docstring)."""
    try:
        _run(customer_id)
    except _Failed as exc:
        logger.warning("Klantversie %s mislukt: %s", customer_id, exc)
        _fail(customer_id, str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.exception("Klantversie %s onverwacht mislukt", customer_id)
        _fail(customer_id, f"De klantversie is gestopt door een interne fout ({type(exc).__name__}).")
    return customer_id
