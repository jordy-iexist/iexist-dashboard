from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.dependencies import require_user_id
from app.db.session import get_db
from app.features.settings.schemas import (
    AIModelSettingsResponse,
    AIModelSettingsUpdateRequest,
)
from app.services import ai_models

router = APIRouter(tags=["settings"])


# Bureaubreed: elke ingelogde gebruiker mag kijken en aanpassen. Gewone `def`: de DB-aanroepen
# en het ophalen van de modellenlijst blokkeren, dus in de threadpool.
@router.get("/api/settings/ai-models", response_model=AIModelSettingsResponse)
def get_ai_model_settings(
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    return ai_models.overview(db)


@router.put("/api/settings/ai-models", response_model=AIModelSettingsResponse)
def update_ai_model_settings(
    payload: AIModelSettingsUpdateRequest,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    unknown = sorted(key for key in payload.models if key not in ai_models.FUNCTION_KEYS)
    if unknown:
        raise HTTPException(status_code=422, detail=f"Onbekende AI-functie: {', '.join(unknown)}")
    ai_models.save_models(db, payload.models, user_id=user_id)
    return ai_models.overview(db)
