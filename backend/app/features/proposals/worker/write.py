"""Celery-taak: de teksten van één voorstel voor de klant laten schrijven.

Het voorstel staat op `writing` (aangemaakt of "opnieuw schrijven" in de router). Verloop:

1. Levensteken (`state.touch_writing`): is het voorstel weg of niet meer `writing` (intussen
   verwijderd, mislukt verklaard na 15 minuten zonder levensteken), dan stil stoppen.
2. De feiten per kaart verzamelen (`services/sources.py`); een fout bij één kaart valt terug op
   titel en soort. Het klantprofiel gaat mee via `parse_profile`.
3. Eén aanroep van de agent (`services/agent.write_proposal`). Het verbruik telt op in
   `ai_usage` (`add_usage` met het model dat werkelijk antwoordde).
4. `state.finish_writing`: alleen als het voorstel nog `writing` is (`writing → concept`); alleen
   dan committen.

Elke fout → `state.fail_writing` met een platte Nederlandse melding, en commit. Een voorstel
dat intussen weg is of niet meer `writing` wordt stil overgeslagen. Geen sleutels, prompts of
klantgegevens in logregels en foutmeldingen.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from celery.utils.log import get_task_logger
from sqlalchemy.orm import undefer

from app.db.models import CustomerWebsite, Proposal, ProposalItem, WorkItem
from app.db.session import SessionLocal
from app.features.competitor_analysis.mappers import _model
from app.features.competitor_analysis.schemas import AiUsage
from app.features.competitor_analysis.services.insights import NOT_CONFIGURED_MESSAGE
from app.features.customers.profile import parse_profile
from app.features.customers.rankings import host_of
from app.features.proposals.services import agent
from app.features.proposals.services import state
from app.features.proposals.services.sources import collect_facts
from app.services.anthropic.client import AnthropicServiceError
from app.worker.celery_app import celery_app

logger = get_task_logger(__name__)

TIMEOUT_MESSAGE = "Het schrijven van het voorstel duurde te lang en is afgebroken. Laat het opnieuw schrijven."
INTERNAL_MESSAGE = "Het schrijven van het voorstel is gestopt door een interne fout ({name}). Laat het opnieuw schrijven."
CLAUDE_MESSAGE = "Claude gaf een fout: {message}"
EMPTY_MESSAGE = "Dit voorstel heeft geen onderdelen meer."


class _Failed(Exception):
    """De run kan niet verder; de tekst is de melding voor de gebruiker."""


class _Gone(Exception):
    """Het voorstel is weg of staat niet meer op `writing`: stil stoppen."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --- database ------------------------------------------------------------------------------


def _touch(proposal_id: str) -> bool:
    """Levensteken; False = stoppen (voorstel weg of niet meer `writing`)."""
    with SessionLocal() as db:
        alive = state.touch_writing(db, proposal_id, now=_now())
        if alive:
            db.commit()
        else:
            db.rollback()
        return alive


def _customer(customer: CustomerWebsite) -> agent.ProposalCustomer:
    base_url = str(customer.base_url or "")
    return agent.ProposalCustomer(
        name=customer.name or "",
        domain=host_of(base_url) or customer.domain or "",
        seo_goals=customer.seo_goals,
        tone_of_voice=customer.tone_of_voice,
        form_of_address=customer.form_of_address,
        profile=parse_profile(customer.profile),
    )


def _collect(proposal_id: str) -> tuple[list[agent.ProposalPoint], Any, AiUsage]:
    """De onderdelen met de feiten van hun kaart, de klant voor de agent en het verbruik tot nu toe."""
    with SessionLocal() as db:
        proposal = db.get(Proposal, proposal_id)
        if proposal is None or proposal.status != state.STATUS_WRITING:
            raise _Gone()
        customer = db.get(CustomerWebsite, proposal.customer_website_id)
        if customer is None:
            raise _Gone()
        usage = _model(AiUsage, proposal.ai_usage) or AiUsage()
        prepared_customer = _customer(customer)

        items = (
            db.query(ProposalItem)
            .filter(ProposalItem.proposal_id == proposal_id)
            .order_by(ProposalItem.position, ProposalItem.id)
            .all()
        )
        if not items:
            raise _Failed(EMPTY_MESSAGE)
        card_ids = sorted({item.work_item_id for item in items if item.work_item_id})
        cards = {
            card.id: card
            for card in db.query(WorkItem).options(undefer(WorkItem.items)).filter(WorkItem.id.in_(card_ids)).all()
        } if card_ids else {}

        # Gewone waarden vooraf: na een terugval (rollback) in `collect_facts` verlopen de objecten.
        rows = []
        for item in items:
            card = cards.get(item.work_item_id) if item.work_item_id else None
            title = (card.title if card is not None else None) or item.title or ""
            kind = (card.kind if card is not None else None) or item.category or ""
            rows.append((item.id, card, title, kind))
        facts = collect_facts(db, rows)
        points = [agent.ProposalPoint(item_id=item_id, facts=facts[item_id], fallback_title=title)
                  for item_id, _card, title, _kind in rows]
        return points, prepared_customer, usage


def _finish(proposal_id: str, result: agent.ProposalResult) -> bool:
    """Resultaat wegschrijven (`writing → concept`); False als het voorstel intussen weg is of
    een andere status heeft (dan niets)."""
    with SessionLocal() as db:
        done = state.finish_writing(
            db,
            proposal_id,
            now=_now(),
            intro=result.intro,
            items=result.items,
            warning=result.warning,
            ai_usage=result.ai_usage.model_dump(mode="json") if result.ai_usage is not None else None,
            model=result.model or None,
        )
        if done:
            db.commit()
        else:
            db.rollback()
        return done


def _fail(proposal_id: str, message: str) -> None:
    """`writing → failed` met de melding; doet niets als het voorstel niet meer `writing` is."""
    try:
        with SessionLocal() as db:
            if state.fail_writing(db, proposal_id, message[:1000], now=_now()):
                db.commit()
            else:
                db.rollback()
    except Exception:  # noqa: BLE001 - laatste poging; niets meer aan te doen
        logger.exception("Voorstel %s: status 'failed' niet opgeslagen", proposal_id)


# --- de taak -------------------------------------------------------------------------------


def _run(proposal_id: str) -> None:
    if not _touch(proposal_id):
        raise _Gone()
    points, customer, usage = _collect(proposal_id)
    result = agent.write_proposal(points, customer, previous_usage=usage)
    if result.state != "ok":
        raise _Failed(result.message or NOT_CONFIGURED_MESSAGE)
    if not _finish(proposal_id, result):
        raise _Gone()


@celery_app.task(
    bind=True,
    name="app.worker.tasks.write_proposal_task",
    soft_time_limit=540,
    time_limit=600,
)
def write_proposal_task(self, proposal_id: str) -> str:
    """Laat de teksten van het voorstel schrijven (zie de module-docstring)."""
    try:
        _run(proposal_id)
    except _Gone:
        logger.info("Voorstel %s overgeslagen: niet gevonden of niet meer 'writing'.", proposal_id)
    except SoftTimeLimitExceeded:
        logger.warning("Voorstel %s: tijdslimiet bereikt.", proposal_id)
        _fail(proposal_id, TIMEOUT_MESSAGE)
    except AnthropicServiceError as exc:
        logger.warning("Voorstel %s: Claude-fout (%s)", proposal_id, exc.code)
        _fail(proposal_id, CLAUDE_MESSAGE.format(message=exc.message))
    except _Failed as exc:
        logger.warning("Voorstel %s mislukt: %s", proposal_id, exc)
        _fail(proposal_id, str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.exception("Voorstel %s onverwacht mislukt", proposal_id)
        _fail(proposal_id, INTERNAL_MESSAGE.format(name=type(exc).__name__))
    return proposal_id
