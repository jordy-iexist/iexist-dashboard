"""Content brief + concepttekst per zoekwoord van een concurrentieanalyse.

Tweede router in deze feature (zelfde prefix `/api/competitor-analyses`, zodat de bestaande
frontend-proxy werkt). Het schrijven zelf gebeurt in de taak `worker/brief.py`; deze router
maakt de rij aan, zet hem op `pending` en plant de taak in, via `services/brief_start.py` (ook
gebruikt door de analyse-worker voor `auto_brief`).

- `GET  /analyses/{aid}/keywords/{kid}/brief`: de brief; 404 als er nog geen is. Een brief die
  langer dan `STALE_BRIEF_AFTER` actief staat zonder levensteken wordt eerst `failed`.
- `POST /analyses/{aid}/keywords/{kid}/brief`: starten, of na `failed` hervatten vanaf de
  mislukte stap (staat de brief er al, dan alleen het concept). 409 bij een lopende of
  afgeronde brief.
- `POST /analyses/{aid}/keywords/{kid}/brief/concept`: alleen de concepttekst opnieuw ("Tekst
  opnieuw schrijven"); de brief en het vorige concept blijven staan tot het nieuwe concept
  klaar is.
- `POST /analyses/{aid}/keywords/{kid}/brief/regenerate`: brief én concepttekst opnieuw ("Brief
  opnieuw maken"); de oude brief en het oude concept blijven staan tot de nieuwe zijn
  opgeslagen. Zelfde controles als `…/concept` (gedeeld via `_restart`).
- `GET  /customers/{cid}/briefs`: overzicht van de briefs van een klant, laatst gewijzigd eerst,
  plus `upcoming`: de briefs die nog uit een lopende analyse met `auto_brief` komen
  (`services/upcoming_briefs.py`; vastgelopen analyses worden daarvoor eerst `failed`).
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.dependencies import require_user_id
from app.db.models import (
    CompetitorAnalysis,
    CompetitorAnalysisKeyword,
    ContentBrief as ContentBriefRow,
    CustomerWebsite,
)
from app.db.session import get_db
from app.features.competitor_analysis.mappers import (
    to_content_brief,
    to_content_brief_list_item,
    to_upcoming_brief,
)
from app.features.competitor_analysis.schemas import (
    ACTIVE_BRIEF_STATUSES,
    ContentBrief,
    ContentBriefListResponse,
)
from app.features.competitor_analysis.services.brief_start import (
    MESSAGES,
    STALE_BRIEF_AFTER,
    BriefStartError,
    create_and_enqueue_brief,
    enqueue_brief,
    find_brief,
    recover_stale_brief,
    restart_brief,
)
from app.features.competitor_analysis.services.upcoming_briefs import upcoming_brief_rows
from app.services.anthropic import client as anthropic_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/competitor-analyses", tags=["competitor-analyses-brief"])

__all__ = ["MESSAGES", "STALE_BRIEF_AFTER", "recover_stale_brief", "router"]

# HTTP-code per fout uit `services/brief_start.py`.
STATUS_CODES: dict[str, int] = {
    "not_completed": 400,
    "not_configured": 503,
    "running": 409,
    "exists": 409,
    "not_queued": 503,
}


def _get_keyword(db: Session, analysis_id: str, keyword_id: str) -> tuple[CompetitorAnalysis, CompetitorAnalysisKeyword]:
    analysis = db.get(CompetitorAnalysis, analysis_id)
    if analysis is None:
        raise HTTPException(status_code=404, detail=MESSAGES["analysis"])
    keyword = db.get(CompetitorAnalysisKeyword, keyword_id)
    if keyword is None or keyword.analysis_id != analysis_id:
        raise HTTPException(status_code=404, detail=MESSAGES["keyword"])
    return analysis, keyword


def _find(db: Session, keyword_id: str) -> ContentBriefRow | None:
    return find_brief(db, keyword_id)


def _http_error(exc: BriefStartError, subject: str) -> HTTPException:
    """`BriefStartError` → HTTPException; een niet ingeplande taak wordt gelogd."""
    if exc.code == "not_queued":
        logger.error("Content brief %s niet ingepland", subject, exc_info=exc.__cause__ or exc)
    return HTTPException(status_code=STATUS_CODES.get(exc.code, 400), detail=exc.message)


def _require_claude() -> None:
    if not anthropic_client.is_configured():
        raise HTTPException(status_code=503, detail=MESSAGES["not_configured"])


@router.get("/analyses/{analysis_id}/keywords/{keyword_id}/brief", response_model=ContentBrief)
async def get_brief(
    analysis_id: str,
    keyword_id: str,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """De brief van dit zoekwoord; licht genoeg om elke 3 seconden te pollen."""
    analysis, keyword = _get_keyword(db, analysis_id, keyword_id)
    row = _find(db, keyword.id)
    if row is None:
        raise HTTPException(status_code=404, detail=MESSAGES["no_brief"])
    recover_stale_brief(db, row)
    return to_content_brief(row, keyword, analysis)


@router.post("/analyses/{analysis_id}/keywords/{keyword_id}/brief", response_model=ContentBrief)
def start_brief(
    analysis_id: str,
    keyword_id: str,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Start de brief (of hervat na `failed`: met een bestaande brief alleen het concept)."""
    analysis, keyword = _get_keyword(db, analysis_id, keyword_id)
    try:
        row = create_and_enqueue_brief(db, analysis, keyword, user_id)
    except BriefStartError as exc:
        raise _http_error(exc, f"voor zoekwoord {keyword.id}") from exc
    db.refresh(row)
    return to_content_brief(row, keyword, analysis)


def _restart(db: Session, analysis_id: str, keyword_id: str, *, rebuild: bool) -> ContentBrief:
    """Een bestaande, afgeronde of mislukte brief opnieuw inplannen: alleen het concept, of met
    `rebuild` brief én concept. 409 zonder brief-rij, tijdens een run of zonder brief; 503
    zonder Claude of wachtrij. Wat er staat blijft staan tot het nieuwe klaar is."""
    analysis, keyword = _get_keyword(db, analysis_id, keyword_id)
    row = _find(db, keyword.id)
    if row is None:
        raise HTTPException(status_code=409, detail=MESSAGES["no_brief"])
    recover_stale_brief(db, row)
    if row.status in ACTIVE_BRIEF_STATUSES:
        raise HTTPException(status_code=409, detail=MESSAGES["running"])
    if row.brief is None:
        raise HTTPException(status_code=409, detail=MESSAGES["no_brief" if rebuild else "concept_without_brief"])
    _require_claude()
    restart_brief(db, row)
    try:
        enqueue_brief(db, row, concept_only=not rebuild, rebuild=rebuild)
    except BriefStartError as exc:
        raise _http_error(exc, row.id) from exc
    db.refresh(row)
    return to_content_brief(row, keyword, analysis)


@router.post("/analyses/{analysis_id}/keywords/{keyword_id}/brief/concept", response_model=ContentBrief)
def regenerate_concept(
    analysis_id: str,
    keyword_id: str,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Alleen de concepttekst opnieuw; de brief blijft staan (en het vorige concept tot het
    nieuwe klaar is)."""
    return _restart(db, analysis_id, keyword_id, rebuild=False)


@router.post("/analyses/{analysis_id}/keywords/{keyword_id}/brief/regenerate", response_model=ContentBrief)
def regenerate_brief(
    analysis_id: str,
    keyword_id: str,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Brief én concepttekst opnieuw; de oude brief en het oude concept blijven staan tot de
    nieuwe zijn opgeslagen."""
    return _restart(db, analysis_id, keyword_id, rebuild=True)


@router.get("/customers/{customer_id}/briefs", response_model=ContentBriefListResponse)
async def list_briefs(
    customer_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Content briefs van de klant, laatst gewijzigd eerst, en de briefs die nog uit een lopende
    analyse komen. Vastgelopen briefs en analyses eerst `failed`."""
    if db.get(CustomerWebsite, customer_id) is None:
        raise HTTPException(status_code=404, detail=MESSAGES["customer"])
    active = (
        db.query(ContentBriefRow)
        .filter(ContentBriefRow.customer_website_id == customer_id,
                ContentBriefRow.status.in_(ACTIVE_BRIEF_STATUSES))
        .all()
    )
    for row in active:
        recover_stale_brief(db, row)
    rows = (
        db.query(ContentBriefRow, CompetitorAnalysisKeyword, CompetitorAnalysis)
        .join(CompetitorAnalysisKeyword, CompetitorAnalysisKeyword.id == ContentBriefRow.keyword_id)
        .join(CompetitorAnalysis, CompetitorAnalysis.id == ContentBriefRow.analysis_id)
        .filter(ContentBriefRow.customer_website_id == customer_id)
        .order_by(ContentBriefRow.updated_at.desc(), ContentBriefRow.id.desc())
        .limit(limit)
        .all()
    )
    return ContentBriefListResponse(
        items=[to_content_brief_list_item(row, keyword, analysis) for row, keyword, analysis in rows],
        upcoming=[to_upcoming_brief(row) for row in upcoming_brief_rows(db, customer_id)],
    )
