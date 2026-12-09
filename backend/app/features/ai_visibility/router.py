"""AI-zichtbaarheid per klant (Vindbaarheid › AI-zichtbaarheid), bron ProRankTracker.

Prefix `/api/ai-visibility` (frontend-proxy `/api/ai-visibility/[...path]`). Het ophalen gebeurt
in de taak `worker/refresh.py`; deze router maakt de rij aan, zet hem op `pending` en plant de
taak in (`services/runs.py`, gedeeld met de wekelijkse meting in `worker/weekly.py`). Klanten
zijn team-globaal, net als bij Clusters: geen eigenaarscontrole, 404 alleen bij een onbekende
klant.

- `GET  /customers/{cid}`: altijd 200. Een run zonder levensteken (ouder dan `runs.STALE_RUN_AFTER`)
  wordt eerst `failed`.
- `POST /customers/{cid}/refresh`: geen body. 409 tijdens een run, 503 zonder wachtrij. `data`
  blijft staan tot de nieuwe run slaagt.
- `GET  /customers/{cid}/prompts/{prompt_id}`: antwoorden per platform uit de opgeslagen
  `answers` (geen live aanvraag naar ProRankTracker). 404 als de prompt er niet in staat.
- `POST /customers/{cid}/prompt-suggestions`: synchroon promptvoorstel van Claude; slaat het op in
  `suggestions` en telt het verbruik op bij `ai_usage`. 503 zonder Claude-sleutel, 429 als er al twee voorstellen lopen, 502 bij een
  Claude-fout. Werkt ook als de site niet in ProRankTracker staat.
- `POST /customers/{cid}/advice/tasks`: een eigen kaart in de kolom Kans van de Werkvoorraad voor
  elk adviespunt dat nog geen (niet-verwijderde) kaart heeft; de kaart-ids staan in de kolom `tasks` (sleutel van het
  punt → kaart-id). Een tweede klik maakt geen dubbele kaarten; een verwijderde kaart wordt opnieuw
  aangemaakt. 409 zonder advies.
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.dependencies import require_user_id
from app.db.models import CustomerAiVisibility as Row, CustomerWebsite, WorkItem
from app.db.session import get_db
from app.features.ai_visibility.mappers import tasks_of, to_detail, to_response
from app.features.ai_visibility.schemas import (
    Advice,
    AdviceItem,
    AiVisibilityResponse,
    PromptDetail,
    PromptSuggestions,
)
from app.features.ai_visibility.services import runs
from app.features.ai_visibility.services.analyze import total_usage
from app.features.ai_visibility.services import suggest as suggest_service
from app.features.ai_visibility.services.runs import recover_stale_run
from app.features.competitor_analysis.services.insights import add_usage
from app.features.customers.profile import parse_profile
from app.features.customers.rankings import host_of
from app.features.work_queue.services import actions
from app.features.work_queue.services.actions import ActionError
from app.features.work_queue.services.types import STATUS_KANS, STATUS_REMOVED

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ai-visibility", tags=["ai-visibility"])

MESSAGES: dict[str, str] = {
    "customer": "Klant niet gevonden.",
    "running": "De AI-zichtbaarheid wordt al vernieuwd. Wacht tot dat klaar is.",
    "not_queued": runs.NOT_QUEUED_MESSAGE,
    "stale": runs.STALE_MESSAGE,
    "prompt": "Deze prompt staat niet (meer) in de laatste meting. Vernieuw het scherm.",
    "busy": "Er lopen al twee promptvoorstellen. Wacht even en probeer het dan opnieuw.",
    "no_advice": "Er is nog geen advies om taken van te maken. Vernieuw eerst de AI-zichtbaarheid.",
}

# Titel van een kaart: het adviespunt, ingekort; de volledige tekst staat in de notitie.
TASK_TITLE_CHARS = 140
TASK_NOTE_SOURCE = "Uit AI-zichtbaarheid (advies van {date})."

# Hooguit twee voorstellen tegelijk (elk houdt een thread tot anderhalve minuut bezet).
_SUGGESTION_SLOTS = threading.BoundedSemaphore(2)
_SUGGESTION_STATUS = {"not_configured": 503, "claude_error": 502}


def _require_customer(db: Session, customer_id: str) -> CustomerWebsite:
    customer = db.get(CustomerWebsite, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail=MESSAGES["customer"])
    return customer


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _find(db: Session, customer_id: str, *, lock: bool = False) -> Row | None:
    return db.get(Row, customer_id, with_for_update=lock)


def _live_tasks(db: Session, row: Row | None) -> dict[str, str]:
    """De kaarten uit `tasks` die nog op de werkvoorraad staan (niet verwijderd)."""
    tasks = tasks_of(row)
    if not tasks:
        return {}
    live = {card_id for (card_id,) in db.query(WorkItem.id).filter(
        WorkItem.id.in_(set(tasks.values())), WorkItem.status != STATUS_REMOVED,
    )}
    return {key: card_id for key, card_id in tasks.items() if card_id in live}


def _response(db: Session, customer_id: str) -> AiVisibilityResponse:
    db.expire_all()
    row = _find(db, customer_id)
    return to_response(row, _live_tasks(db, row))


def _advice(row: Row | None) -> Advice | None:
    """Het opgeslagen advies met minstens één punt; None als er geen (geldig) advies is."""
    value = row.data.get("advice") if row is not None and isinstance(row.data, dict) else None
    if not isinstance(value, dict):
        return None
    try:
        advice = Advice.model_validate(value)
    except ValidationError:
        logger.warning("AI-zichtbaarheid %s: opgeslagen advies past niet in het contract", row.customer_website_id)
        return None
    return advice if advice.items else None


def task_title(item: AdviceItem) -> str:
    text = " ".join(item.text.split())
    if len(text) <= TASK_TITLE_CHARS:
        return text
    cut = text[: TASK_TITLE_CHARS - 1]
    cut = cut.rsplit(" ", 1)[0] if " " in cut[TASK_TITLE_CHARS // 2:] else cut
    return cut.rstrip(" ,;:–-") + "…"


def task_note(item: AdviceItem, advice: Advice) -> str:
    date = (advice.generated_at or "")[:10]
    if len(date) == 10:
        date = f"{date[8:10]}-{date[5:7]}-{date[0:4]}"
    return f"{item.text}\n\n{TASK_NOTE_SOURCE.format(date=date or 'onbekende datum')}"


def _card_exists(db: Session, card_id: str | None) -> bool:
    if not card_id:
        return False
    card = db.get(WorkItem, card_id)
    return card is not None and card.status != STATUS_REMOVED


def _enqueue(db: Session, customer_id: str) -> None:
    """Plan de taak in; lukt dat niet, dan `failed` met een melding en 503."""
    from app.worker.tasks import run_ai_visibility_task  # voorkom circulaire import

    try:
        run_ai_visibility_task.delay(customer_id)
    except Exception as exc:  # noqa: BLE001 - bijv. Redis niet bereikbaar
        logger.exception("AI-zichtbaarheid van klant %s niet ingepland", customer_id)
        runs.mark_not_queued(db, customer_id)
        raise HTTPException(status_code=503, detail=MESSAGES["not_queued"]) from exc


@dataclass
class _SiteRef:
    """Wat `collect_queries` van de klant gebruikt (los van de databasesessie)."""

    base_url: str
    gsc_property: str | None


# --- endpoints -------------------------------------------------------------------------------


@router.get("/customers/{customer_id}", response_model=AiVisibilityResponse)
def get_ai_visibility(
    customer_id: str,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Status, laatste meting en promptvoorstel; licht genoeg om tijdens een run te pollen."""
    _require_customer(db, customer_id)
    recover_stale_run(db, _find(db, customer_id))
    return _response(db, customer_id)


@router.post("/customers/{customer_id}/refresh", response_model=AiVisibilityResponse)
def refresh_ai_visibility(
    customer_id: str,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Start een vernieuwing; de vorige meting blijft zichtbaar tot de nieuwe klaar is."""
    _require_customer(db, customer_id)
    if not runs.start_run(db, customer_id, user_id):
        raise HTTPException(status_code=409, detail=MESSAGES["running"])

    _enqueue(db, customer_id)
    return _response(db, customer_id)


@router.get("/customers/{customer_id}/prompts/{prompt_id}", response_model=PromptDetail)
def get_prompt_detail(
    customer_id: str,
    prompt_id: int,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Antwoorden per gevolgd platform voor één prompt, uit de laatste geslaagde meting."""
    _require_customer(db, customer_id)
    detail = to_detail(_find(db, customer_id), prompt_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=MESSAGES["prompt"])
    return detail


@router.post("/customers/{customer_id}/prompt-suggestions", response_model=PromptSuggestions)
def create_prompt_suggestions(
    customer_id: str,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Laat Claude ongeveer 20 prompts voorstellen en bewaar het voorstel.

    Synchrone functie (threadpool). De databaseverbinding wordt vrijgegeven vóór de aanroepen
    naar ProRankTracker, Search Console en Claude (samen meestal 15–60 s).
    """
    customer = _require_customer(db, customer_id)
    base_url = str(customer.base_url or "")
    site = _SiteRef(base_url=base_url, gsc_property=customer.gsc_property)
    brand = str(customer.name or "")
    domain = host_of(base_url) or host_of(customer.domain)
    profile = parse_profile(customer.profile)
    row = _find(db, customer_id)
    stored_data = row.data if row is not None else None
    db.close()  # verbinding terug naar de pool tijdens het wachten

    if not suggest_service.claude.is_configured():
        raise HTTPException(status_code=503, detail=suggest_service.MESSAGES["not_configured"])
    if not _SUGGESTION_SLOTS.acquire(blocking=False):
        raise HTTPException(status_code=429, detail=MESSAGES["busy"])
    try:
        inp = suggest_service.gather(site, profile, brand=brand, domain=domain, stored_data=stored_data)
        result = suggest_service.suggest(inp)
    except suggest_service.SuggestError as exc:
        raise HTTPException(status_code=_SUGGESTION_STATUS.get(exc.code, 502), detail=exc.message) from exc
    finally:
        _SUGGESTION_SLOTS.release()

    if _find(db, customer_id) is None:
        runs.create_row(db, customer_id, user_id, "none")
    # `ai_usage` is het totaal van alle Claude-aanroepen voor deze klant (ook de analyse bij elke meting).
    row = db.query(Row).filter(Row.customer_website_id == customer_id).with_for_update().first()
    usage = total_usage(row.ai_usage if row is not None else None, add_usage(None, result.usage, result.model))
    db.query(Row).filter(Row.customer_website_id == customer_id).update(
        {"suggestions": result.suggestions, "ai_usage": usage}, synchronize_session=False,
    )
    db.commit()
    return result.suggestions


@router.post("/customers/{customer_id}/advice/tasks", response_model=AiVisibilityResponse)
def create_advice_tasks(
    customer_id: str,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Maak een eigen kaart in de kolom Kans van de Werkvoorraad voor elk adviespunt zonder kaart;
    punten die al op het bord staan (in welke kolom ook), slaan we over. Geeft het bijgewerkte antwoord terug (met `task_id` per punt)."""
    _require_customer(db, customer_id)
    row = _find(db, customer_id, lock=True)
    advice = _advice(row)
    if row is None or advice is None:
        db.rollback()  # lock vrijgeven
        raise HTTPException(status_code=409, detail=MESSAGES["no_advice"])
    tasks = tasks_of(row)
    updated = dict(tasks)
    now = _now()
    try:
        for item in advice.items:
            if _card_exists(db, tasks.get(item.key)):
                continue
            card = actions.create_task(
                db, user_id=user_id, now=now, title=task_title(item), customer_id=customer_id, kind=item.kind,
                note=task_note(item, advice), status=STATUS_KANS,
            )
            updated[item.key] = card.id
        if updated != tasks:
            row.tasks = updated  # nieuwe dict: SQLAlchemy ziet een mutatie van JSON niet
            db.commit()
        else:
            db.rollback()  # alles stond al op het bord; lock vrijgeven
    except ActionError as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return _response(db, customer_id)
