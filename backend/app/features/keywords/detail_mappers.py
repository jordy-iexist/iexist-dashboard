"""Rij van `customer_keyword_details` + klant → `KeywordDetailOverview` (en de recente lijst).

Pure functies (op `claude.is_configured()`, `brief_estimate()` en de instellingen na). De
plek in Zoekwoordkansen ("kans #N") wordt bij het lezen berekend met dezelfde score als het
scherm Zoekwoordkansen (`opportunity_mappers.score_opportunities` met de gewichten van de
klant); de bestaande brief geeft de router mee. Verdraagzaam voor een lege of ongeldige `data`:
die geldt als afwezig.
"""
from __future__ import annotations

from typing import Iterable

from app.core.config import settings
from app.db.models import CustomerKeywordDetail, CustomerKeywordOpportunities, CustomerWebsite
from app.features.competitor_analysis.mappers import _choice, _model
from app.features.customers.rankings import keyword_key
from app.features.keywords.detail_schemas import (
    DetailStatus,
    KeywordDetailData,
    KeywordDetailOverview,
    RecentKeywordDetail,
    RecentKeywordDetails,
)
from app.features.keywords.mappers import customer_domain
from app.features.keywords.opportunity_mappers import brief_estimate, score_opportunities, snapshot_of, weights_of
from app.features.keywords.opportunity_schemas import BriefRef
from app.features.launch_checklist.services.scan_recovery import as_utc
from app.services.anthropic import client as claude


def clean_keyword(value: object) -> str:
    """Witruimte samengevoegd en aan de randen weg."""
    return " ".join(str(value or "").split())


def country() -> str:
    return (settings.ahrefs_country or "nl").strip().lower() or "nl"


def data_of(row: CustomerKeywordDetail | None) -> KeywordDetailData | None:
    return _model(KeywordDetailData, row.data) if row is not None else None


def opportunity_rank(row: CustomerKeywordOpportunities | None, key: str) -> int | None:
    """De plek (1 = hoogste score) van dit zoekwoord in Zoekwoordkansen; ook als het daar als
    variant van een samengevoegde kans staat. None als het er niet in staat."""
    snapshot = snapshot_of(row)
    if snapshot is None or not key:
        return None
    for index, item in enumerate(score_opportunities(snapshot, weights_of(row)), start=1):
        if item.key == key or keyword_key(item.keyword) == key:
            return index
        if any(keyword_key(variant.keyword) == key for variant in item.variants):
            return index
    return None


def to_overview(
    row: CustomerKeywordDetail | None,
    customer: CustomerWebsite,
    *,
    keyword: str,
    rank: int | None = None,
    brief: BriefRef | None = None,
) -> KeywordDetailOverview:
    """Het antwoord voor één zoekwoord; zonder rij `idle` met het gevraagde zoekwoord."""
    status: DetailStatus = "idle" if row is None else (_choice(row.status, DetailStatus) or "failed")
    return KeywordDetailOverview(
        status=status,
        keyword=row.keyword if row is not None else clean_keyword(keyword),
        keyword_key=row.keyword_key if row is not None else keyword_key(keyword),
        country=(row.country if row is not None and row.country else country()),
        error=row.error if row is not None else None,
        started_at=as_utc(row.started_at) if row is not None else None,
        completed_at=as_utc(row.completed_at) if row is not None else None,
        ahrefs_units=row.ahrefs_units if row is not None else None,
        customer_name=customer.name or "",
        customer_domain=customer_domain(customer) or None,
        opportunity_rank=rank,
        brief=brief,
        brief_estimate=brief_estimate(),
        ai_configured=claude.is_configured(),
        data=data_of(row),
    )


def recent(rows: Iterable[CustomerKeywordDetail]) -> RecentKeywordDetails:
    items = []
    for row in rows:
        data = data_of(row)
        items.append(RecentKeywordDetail(
            keyword=row.keyword,
            keyword_key=row.keyword_key,
            status=_choice(row.status, DetailStatus) or "failed",
            completed_at=as_utc(row.completed_at),
            volume=data.metrics.volume if data is not None else None,
            kd=data.metrics.kd if data is not None else None,
        ))
    return RecentKeywordDetails(items=items)
