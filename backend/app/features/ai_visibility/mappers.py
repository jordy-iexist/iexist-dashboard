"""Rij van `customer_ai_visibility` omzetten naar het contract (`AiVisibilityResponse`, `PromptDetail`).

Pure functies. Tijdens een run (`pending`/`running`) en na een mislukte run staan `data` en
`answers` van de vorige geslaagde run nog in de rij, zodat het scherm niet leeg wordt. Opgeslagen
data in een onverwachte vorm (bijv. van een oudere versie) geldt als afwezig in plaats van een 500.
"""
from __future__ import annotations

import logging
from typing import Any

from pydantic import ValidationError

from app.db.models import CustomerAiVisibility
from app.features.ai_visibility.schemas import (
    AiVisibilityData,
    AiVisibilityResponse,
    AiVisibilityStatus,
    PromptDetail,
    PromptSuggestions,
)
from app.features.competitor_analysis.mappers import _choice
from app.features.launch_checklist.services.scan_recovery import as_utc

logger = logging.getLogger(__name__)

__all__ = ["tasks_of", "to_detail", "to_response", "to_suggestions"]


def tasks_of(row: CustomerAiVisibility | None) -> dict[str, str]:
    """Sleutel van een adviespunt → id van de WorkItem-kaart (verdraagzaam voor een lege of ongeldige kolom)."""
    value = row.tasks if row is not None else None
    return {str(k): str(v) for k, v in value.items() if k and v} if isinstance(value, dict) else {}


def _valid(model: Any, value: Any, row: CustomerAiVisibility, column: str) -> Any:
    if not isinstance(value, dict) or not value:
        return None
    try:
        return model.model_validate(value)
    except ValidationError:
        logger.warning("AI-zichtbaarheid %s: opgeslagen %s past niet in het contract", row.customer_website_id,
                       column, exc_info=True)
        return None


def to_suggestions(row: CustomerAiVisibility | None) -> PromptSuggestions | None:
    return _valid(PromptSuggestions, row.suggestions, row, "suggestions") if row is not None else None


def to_response(row: CustomerAiVisibility | None, tasks: dict[str, str] | None = None) -> AiVisibilityResponse:
    """Het antwoord voor één klant; geen rij = `none` zonder data.

    `tasks` (sleutel → kaart-id) zijn de kaarten die nog op de werkvoorraad staan (de router laat
    verwijderde kaarten weg); None = alles uit de kolom `tasks`. Elk adviespunt krijgt zo zijn `task_id`."""
    if row is None:
        return AiVisibilityResponse(status="none")
    status: AiVisibilityStatus = _choice(row.status, AiVisibilityStatus) or "failed"
    data: AiVisibilityData | None = _valid(AiVisibilityData, row.data, row, "data")
    if data is not None and data.advice is not None:
        cards = tasks_of(row) if tasks is None else tasks
        for item in data.advice.items:
            item.task_id = cards.get(item.key)
    return AiVisibilityResponse(
        status=status,
        error_message=row.error_message,
        started_at=as_utc(row.started_at),
        completed_at=as_utc(row.completed_at),
        updated_at=as_utc(row.updated_at),
        data=data,
        suggestions=to_suggestions(row),
    )


def to_detail(row: CustomerAiVisibility | None, prompt_id: int) -> PromptDetail | None:
    """De opgeslagen antwoorden van één prompt; None als die er niet is."""
    if row is None or not isinstance(row.answers, dict):
        return None
    return _valid(PromptDetail, row.answers.get(str(prompt_id)), row, "answers")
