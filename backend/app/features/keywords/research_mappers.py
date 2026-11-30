"""Rij van `customer_keyword_research` + klant + bronnen omzetten naar `KeywordResearchOverview`.

Pure functies (op `ahrefs.is_configured()`, de Search Console-controle en de instellingen na).
Prioriteit, landingspagina, aantallen en tegels worden bij het lezen berekend
(`services/research_compute.py`). Ook de gedeelde regels voor router en worker staan hier:
welke Zoekwoordkansen bruikbaar zijn (`usable_opportunities`), of de klant in Search Console
staat (`gsc_state`), wanneer starten geblokkeerd is (`blocked_of`) en wanneer het onderzoek
verouderd is (`is_stale`). Verdraagzaam voor een lege of ongeldige `data`/`edits`: die gelden
als afwezig.
"""
from __future__ import annotations

import logging
from typing import Any, Literal

from app.core.config import settings
from app.db.models import (
    CustomerCompetitorOverview,
    CustomerKeywordGap,
    CustomerKeywordOpportunities,
    CustomerKeywordResearch,
    CustomerWebsite,
)
from app.features.competitor_analysis.mappers import _choice, _model
from app.features.keywords.gap_mappers import scan_top5
from app.features.keywords.mappers import BLOCKED_MESSAGES as SCAN_BLOCKED_MESSAGES
from app.features.keywords.mappers import customer_domain, service_names
from app.features.keywords.opportunity_mappers import snapshot_of as opportunity_snapshot_of
from app.features.keywords.opportunity_mappers import usable_gap
from app.features.keywords.opportunity_schemas import OpportunitySnapshot
from app.features.keywords.research_schemas import (
    KeywordResearchOverview,
    ResearchBlockedReason,
    ResearchEdits,
    ResearchSnapshot,
    ResearchStatus,
)
from app.features.keywords.services import research_compute
from app.features.launch_checklist.services.gsc_enrich import resolve_property
from app.features.launch_checklist.services.scan_recovery import as_utc
from app.services import ahrefs
from app.services.search_console import client as gsc
from app.services.search_console import sites as gsc_sites

logger = logging.getLogger(__name__)

BLOCKED_MESSAGES: dict[str, str] = {
    "ahrefs_not_configured": SCAN_BLOCKED_MESSAGES["ahrefs_not_configured"],
    "no_sources": "Er is nog geen enkele bron voor het zoekwoordonderzoek: geen diensten in het klantprofiel, "
                  "geen content gap, geen zoekwoordkansen en geen Search Console. Vul de diensten in het "
                  "klantprofiel in of draai eerst de content gap of de zoekwoordkansen.",
}
# Geen website-adres: starten geeft 400 (geen eigen `blocked`-waarde in het contract).
NO_WEBSITE_MESSAGE = SCAN_BLOCKED_MESSAGES["no_website"].replace("concurrenten op te halen",
                                                                 "een zoekwoordonderzoek te maken")

GscState = Literal["yes", "no", "unknown"]


def snapshot_of(row: CustomerKeywordResearch | None) -> ResearchSnapshot | None:
    return _model(ResearchSnapshot, row.data) if row is not None else None


def edits_of(row: CustomerKeywordResearch | None) -> ResearchEdits:
    """De keuzes van de medewerker; leeg of ongeldig = geen keuzes."""
    return (_model(ResearchEdits, row.edits) if row is not None else None) or ResearchEdits()


def usable_opportunities(row: CustomerKeywordOpportunities | None, domain: str) -> OpportunitySnapshot | None:
    """Het resultaat van Zoekwoordkansen als dat bruikbaar is (voltooid, voor dit klantdomein).

    Een run die opnieuw loopt telt mee zolang zijn vorige resultaat er nog staat.
    """
    snapshot = opportunity_snapshot_of(row)
    if row is None or snapshot is None or row.completed_at is None or not domain:
        return None
    if snapshot.customer_domain != domain:
        return None
    return snapshot


def gsc_state(customer: CustomerWebsite) -> GscState:
    """Staat de klant in Search Console? Licht gehouden: een gekozen property, anders de
    (gecachte) lijst properties. Bij een fout "unknown" (dan niet blokkeren)."""
    if (customer.gsc_property or "").strip():
        return "yes"
    try:
        if not gsc.is_configured():
            return "no"
        sites = gsc_sites.cached_sites()
        site_url, _source = resolve_property(None, str(customer.base_url or ""), sites)
    except Exception:  # noqa: BLE001 - bij twijfel niet blokkeren
        logger.info("Search Console-controle voor het zoekwoordonderzoek mislukt", exc_info=True)
        return "unknown"
    return "yes" if site_url else "no"


def blocked_of(
    customer: CustomerWebsite,
    *,
    gap: CustomerKeywordGap | None,
    opportunities: CustomerKeywordOpportunities | None,
) -> tuple[ResearchBlockedReason, str] | None:
    """Waarom starten niet kan, met de melding; None als het wel kan.

    Search Console wordt alleen bekeken als de andere drie bronnen ontbreken.
    """
    if not ahrefs.is_configured():
        return "ahrefs_not_configured", BLOCKED_MESSAGES["ahrefs_not_configured"]
    domain = customer_domain(customer)
    if service_names(customer) or usable_gap(gap, domain) is not None:
        return None
    if usable_opportunities(opportunities, domain) is not None:
        return None
    if gsc_state(customer) == "no":
        return "no_sources", BLOCKED_MESSAGES["no_sources"]
    return None


def is_stale(
    row: CustomerKeywordResearch | None,
    snapshot: ResearchSnapshot | None,
    domain: str,
    *,
    gap: CustomerKeywordGap | None,
    opportunities: CustomerKeywordOpportunities | None,
) -> bool:
    """De content gap of Zoekwoordkansen is na deze run (opnieuw) voltooid, of het klantdomein
    is gewijzigd."""
    if row is None or snapshot is None:
        return False
    if snapshot.customer_domain != domain:
        return True
    if usable_gap(gap, domain) is not None:
        completed, source = as_utc(gap.completed_at), as_utc(row.source_gap_completed_at)
        if completed is not None and (source is None or completed > source):
            return True
    if usable_opportunities(opportunities, domain) is not None:
        completed, source = as_utc(opportunities.completed_at), as_utc(row.source_opportunities_completed_at)
        if completed is not None and (source is None or completed > source):
            return True
    return False


def to_overview(
    row: CustomerKeywordResearch | None,
    customer: CustomerWebsite,
    *,
    gap: CustomerKeywordGap | None = None,
    opportunities: CustomerKeywordOpportunities | None = None,
    scan: CustomerCompetitorOverview | None = None,
) -> KeywordResearchOverview:
    """Het antwoord voor één klant; zonder resultaat lege lijsten en de huidige top 5."""
    domain = customer_domain(customer)
    blocked = blocked_of(customer, gap=gap, opportunities=opportunities)
    snapshot = snapshot_of(row)
    status: ResearchStatus = "idle" if row is None else (_choice(row.status, ResearchStatus) or "failed")
    base: dict[str, Any] = dict(
        status=status,
        error=row.error_message if row is not None else None,
        blocked=blocked[0] if blocked else None,
        has_result=snapshot is not None,
        customer_domain=domain,
        has_profile_services=bool(service_names(customer)),
        units=int(row.ahrefs_units or 0) if row is not None else 0,
        max_units=int(settings.ahrefs_research_max_units),
        started_at=as_utc(row.started_at) if row is not None else None,
        completed_at=as_utc(row.completed_at) if row is not None else None,
        stale=is_stale(row, snapshot, domain, gap=gap, opportunities=opportunities),
    )
    if snapshot is None:
        return KeywordResearchOverview(**base, competitors=scan_top5(scan, domain) or [],
                                       gsc_available=gsc_state(customer) != "no")
    groups = research_compute.groups_out(snapshot, edits_of(row))
    return KeywordResearchOverview(
        **base,
        customer_dr=snapshot.customer_dr,
        competitors=list(snapshot.competitors),
        sources_used=list(snapshot.sources_used),
        gsc_available=snapshot.gsc_available,
        kpis=research_compute.kpis(groups),
        groups=groups,
        warnings=list(snapshot.warnings),
    )
