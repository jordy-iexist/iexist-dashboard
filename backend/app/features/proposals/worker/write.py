"""Celery-taak: de teksten van één voorstel voor de klant laten schrijven.

Het voorstel staat op `writing` (aangemaakt of "opnieuw schrijven" in de router). Met
`item_ids` ("tekst opnieuw schrijven" bij één onderdeel) schrijft de taak alleen die onderdelen;
de inleiding en de andere onderdelen blijven staan. Verloop:

1. Levensteken (`state.touch_writing`): is het voorstel weg of niet meer `writing` (intussen
   verwijderd, mislukt verklaard na 15 minuten zonder levensteken), dan stil stoppen.
2. De feiten per kaart verzamelen (`services/sources.py`), bij een paginakaart alleen de gekozen
   punten zonder die uit een eerdere ronde (`state.keys_to_write`); een fout bij één kaart valt
   terug op titel en soort. In een aanvulling (ronde 2 of later) plant de router altijd alleen
   de onderdelen van de huidige ronde in; `finish_writing` zet de nieuwe punten achter de
   eerdere en laat titel, uitleg, impact en inleiding staan.
   Het klantprofiel gaat mee via `parse_profile`.
3. Eén aanroep van de agent (`services/agent.write_proposal`). Het verbruik telt op in
   `ai_usage` (`add_usage` met het model dat werkelijk antwoordde).
4. `state.finish_writing`: alleen als het voorstel nog `writing` is (`writing → concept`); alleen
   dan committen. Bij losse onderdelen vervangen hun nieuwe waarschuwingen de oude regels over
   die onderdelen; de rest van de waarschuwing blijft staan.

Elke fout → `state.fail_writing` met een platte Nederlandse melding, en commit. Bij losse
onderdelen gaat het voorstel dan terug naar `concept` met de melding in de waarschuwing
(`state.abort_partial_writing`), zodat de bestaande teksten blijven staan. Een voorstel dat
intussen weg is of niet meer `writing` wordt stil overgeslagen. Geen sleutels, prompts of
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
PARTIAL_PREFIX = "Opnieuw schrijven van een onderdeel mislukt: "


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


def _collect(
    proposal_id: str, item_ids: list[str] | None = None,
) -> tuple[list[agent.ProposalPoint], Any, AiUsage, str | None, list[str]]:
    """De onderdelen met de feiten van hun kaart (met `item_ids` alleen die), de klant voor de
    agent, het verbruik tot nu toe, de huidige waarschuwing en de titels van die onderdelen."""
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
        if item_ids is not None:
            wanted = set(item_ids)
            items = [item for item in items if item.id in wanted]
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
            # Aanvulling: alleen de punten van de huidige ronde (`state.keys_to_write`).
            rows.append((item.id, card, title, kind, state.keys_to_write(item, card)))
        old_titles = [item.title or "" for item in items]
        warning = proposal.warning
        facts = collect_facts(db, rows)
        points = [agent.ProposalPoint(item_id=item_id, facts=facts[item_id], fallback_title=title)
                  for item_id, _card, title, _kind, _keys in rows]
        return points, prepared_customer, usage, warning, old_titles


def merge_warning(old: str | None, new: str | None, titles: list[str]) -> str | None:
    """Waarschuwing na het opnieuw schrijven van losse onderdelen: de oude regels zonder die over
    deze onderdelen (titel tussen aanhalingstekens), plus de nieuwe regels."""
    quoted = [f'"{agent._quote(title)}"' for title in titles if title]
    kept = [line for line in (old or "").splitlines()
            if line.strip() and not any(quote in line for quote in quoted)]
    lines = agent._dedupe([*kept, *(new or "").splitlines()], agent.MAX_WARNINGS)
    return "\n".join(lines) or None


def _finish(
    proposal_id: str, result: agent.ProposalResult, item_ids: list[str] | None = None,
    old_warning: str | None = None, old_titles: list[str] | None = None,
) -> bool:
    """Resultaat wegschrijven (`writing → concept`); False als het voorstel intussen weg is of
    een andere status heeft (dan niets)."""
    warning = result.warning
    if item_ids is not None:
        warning = merge_warning(old_warning, result.warning, old_titles or [])
    with SessionLocal() as db:
        done = state.finish_writing(
            db,
            proposal_id,
            now=_now(),
            intro=result.intro,
            items=result.items,
            warning=warning,
            ai_usage=result.ai_usage.model_dump(mode="json") if result.ai_usage is not None else None,
            model=result.model or None,
            only_ids=item_ids,
        )
        if done:
            db.commit()
        else:
            db.rollback()
        return done


def _fail(proposal_id: str, message: str, item_ids: list[str] | None = None) -> None:
    """`writing → failed` met de melding (bij losse onderdelen terug naar `concept` met de
    melding in de waarschuwing); doet niets als het voorstel niet meer `writing` is."""
    try:
        with SessionLocal() as db:
            if item_ids is not None:
                done = state.abort_partial_writing(db, proposal_id, (PARTIAL_PREFIX + message)[:1000], now=_now())
            else:
                done = state.fail_writing(db, proposal_id, message[:1000], now=_now())
            if done:
                db.commit()
            else:
                db.rollback()
    except Exception:  # noqa: BLE001 - laatste poging; niets meer aan te doen
        logger.exception("Voorstel %s: status 'failed' niet opgeslagen", proposal_id)


# --- de taak -------------------------------------------------------------------------------


def _run(proposal_id: str, item_ids: list[str] | None = None) -> None:
    if not _touch(proposal_id):
        raise _Gone()
    points, customer, usage, old_warning, old_titles = _collect(proposal_id, item_ids)
    if item_ids is not None and not points:
        # De onderdelen zijn intussen weg: niets te schrijven, terug naar concept.
        with SessionLocal() as db:
            if state.abort_partial_writing(db, proposal_id, "", now=_now()):
                db.commit()
            else:
                db.rollback()
        return
    result = agent.write_proposal(points, customer, previous_usage=usage, only_ids=item_ids)
    if result.state != "ok":
        raise _Failed(result.message or NOT_CONFIGURED_MESSAGE)
    if not _finish(proposal_id, result, item_ids, old_warning, old_titles):
        raise _Gone()


@celery_app.task(
    bind=True,
    name="app.worker.tasks.write_proposal_task",
    soft_time_limit=540,
    time_limit=600,
)
def write_proposal_task(self, proposal_id: str, item_ids: list[str] | None = None) -> str:
    """Laat de teksten van het voorstel schrijven (zie de module-docstring); met `item_ids`
    alleen die onderdelen."""
    item_ids = [str(item_id) for item_id in item_ids] if item_ids else None
    try:
        _run(proposal_id, item_ids)
    except _Gone:
        logger.info("Voorstel %s overgeslagen: niet gevonden of niet meer 'writing'.", proposal_id)
    except SoftTimeLimitExceeded:
        logger.warning("Voorstel %s: tijdslimiet bereikt.", proposal_id)
        _fail(proposal_id, TIMEOUT_MESSAGE, item_ids)
    except AnthropicServiceError as exc:
        logger.warning("Voorstel %s: Claude-fout (%s)", proposal_id, exc.code)
        _fail(proposal_id, CLAUDE_MESSAGE.format(message=exc.message), item_ids)
    except _Failed as exc:
        logger.warning("Voorstel %s mislukt: %s", proposal_id, exc)
        _fail(proposal_id, str(exc), item_ids)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Voorstel %s onverwacht mislukt", proposal_id)
        _fail(proposal_id, INTERNAL_MESSAGE.format(name=type(exc).__name__), item_ids)
    return proposal_id
