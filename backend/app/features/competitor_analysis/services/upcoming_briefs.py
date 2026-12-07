"""Briefs die eraan komen: zoekwoorden van een lopende analyse met `auto_brief`.

"Content brief maken" (Zoekwoorddetail) en "Briefs maken" (Zoekwoordkansen) starten een
concurrentieanalyse met `auto_brief`; de rij in `content_briefs` ontstaat pas als die analyse
klaar is (`worker/analysis.py`, `_start_auto_briefs`). Tot dan staat hier per zoekwoord dat er
een brief aankomt. Gebruikt door `brief_router.list_briefs` (lijst `upcoming`) en
`keywords/opportunity_router._briefs` (status `analysis`).

Vastgelopen runs worden eerst `failed` (`recovery.recover_customer_runs`, zoals de lijst met
analyses doet), zodat een run zonder levensteken niet eeuwig als lopend telt. Dat commit alleen
als er iets is hersteld.
"""
from __future__ import annotations

from sqlalchemy.engine import Row
from sqlalchemy.orm import Session

from app.db.models import CompetitorAnalysis, CompetitorAnalysisKeyword, ContentBrief
from app.features.competitor_analysis.schemas import ACTIVE_STATUSES
from app.features.competitor_analysis.services.recovery import recover_customer_runs


def upcoming_brief_rows(db: Session, customer_id: str) -> list[Row]:
    """Per zoekwoord van een lopende analyse met `auto_brief` van deze klant zonder brief-rij:
    `analysis_id`, `status` en `created_at` (van de analyse) en `keyword_id`, `keyword`,
    `keyword_key` en `target_url`. Nieuwste analyse eerst, daarbinnen de volgorde van de
    zoekwoorden in de analyse. Twee query's (herstel + lijst), plus een commit bij herstel."""
    recover_customer_runs(db, customer_id)
    return (
        db.query(
            CompetitorAnalysis.id.label("analysis_id"),
            CompetitorAnalysis.status.label("status"),
            CompetitorAnalysis.created_at.label("created_at"),
            CompetitorAnalysisKeyword.id.label("keyword_id"),
            CompetitorAnalysisKeyword.keyword.label("keyword"),
            CompetitorAnalysisKeyword.keyword_key.label("keyword_key"),
            CompetitorAnalysisKeyword.target_url.label("target_url"),
        )
        .join(CompetitorAnalysisKeyword, CompetitorAnalysisKeyword.analysis_id == CompetitorAnalysis.id)
        .outerjoin(ContentBrief, ContentBrief.keyword_id == CompetitorAnalysisKeyword.id)
        .filter(
            CompetitorAnalysis.customer_website_id == customer_id,
            CompetitorAnalysis.status.in_(ACTIVE_STATUSES),
            CompetitorAnalysis.auto_brief.is_(True),
            ContentBrief.id.is_(None),
        )
        .order_by(
            CompetitorAnalysis.created_at.desc(),
            CompetitorAnalysis.id.desc(),
            CompetitorAnalysisKeyword.sort_order,
            CompetitorAnalysisKeyword.id,
        )
        .all()
    )
