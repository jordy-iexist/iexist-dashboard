"""Rij van `customer_keyword_opportunities` + klant + content gap omzetten naar
`KeywordOpportunitiesOverview`.

Pure functies (op `ahrefs.is_configured()`, `claude.is_configured()` en de instellingen na).
Hier wordt de score berekend met de gewichten van de klant, zodat een nieuw gewicht direct de
volgorde verandert; ook de tegels, de tellers per type en het voorbeeld van een samengevoegde
groep worden bij het lezen berekend. De bestaande briefs geeft de router mee (`briefs`, per
`keyword_key`). Verdraagzaam voor een lege of ongeldige `data`: die geldt als afwezig.
"""
from __future__ import annotations

from typing import Any

from app.core.config import settings
from app.db.models import CustomerKeywordGap, CustomerKeywordOpportunities, CustomerWebsite
from app.features.competitor_analysis.mappers import _choice, _model
from app.features.competitor_analysis.schemas import ALL_MODULES
from app.features.competitor_analysis.services import estimate
from app.features.keywords.gap_mappers import gap_snapshot_of, opportunity_keywords
from app.features.keywords.gap_schemas import GapKeyword
from app.features.keywords.mappers import BLOCKED_MESSAGES as SCAN_BLOCKED_MESSAGES
from app.features.keywords.mappers import customer_domain, service_names
from app.features.keywords.opportunity_schemas import (
    BriefEstimate,
    BriefRef,
    Counts,
    KeywordOpportunitiesOverview,
    MergedExample,
    Opportunity,
    OpportunityBlockedReason,
    OpportunitySnapshot,
    OpportunityStatus,
    ScoreWeights,
)
from app.features.keywords.services import opportunity_score
from app.features.launch_checklist.services.scan_recovery import as_utc
from app.services import ahrefs
from app.services.anthropic import client as claude

BLOCKED_MESSAGES: dict[str, str] = {
    "ahrefs_not_configured": SCAN_BLOCKED_MESSAGES["ahrefs_not_configured"],
}
# Geen website-adres: starten geeft 400 (geen eigen `blocked`-waarde in het contract).
NO_WEBSITE_MESSAGE = SCAN_BLOCKED_MESSAGES["no_website"].replace("concurrenten op te halen",
                                                                 "zoekwoordkansen te berekenen")

# Schatting voor "Briefs maken": een concurrentieanalyse met de standaardinstellingen van de
# wizard (top 10, alle modules) per zoekwoord.
BRIEF_TOP_N = 10


def snapshot_of(row: CustomerKeywordOpportunities | None) -> OpportunitySnapshot | None:
    return _model(OpportunitySnapshot, row.data) if row is not None else None


def weights_of(row: CustomerKeywordOpportunities | None) -> ScoreWeights:
    """De gewichten van de klant; leeg of ongeldig = de standaard 40/35/25."""
    return (_model(ScoreWeights, row.weights) if row is not None else None) or ScoreWeights()


def blocked_of(customer: CustomerWebsite) -> tuple[OpportunityBlockedReason, str] | None:
    """Waarom starten niet kan, met de melding; None als het wel kan."""
    if not ahrefs.is_configured():
        return "ahrefs_not_configured", BLOCKED_MESSAGES["ahrefs_not_configured"]
    return None


def usable_gap(gap: CustomerKeywordGap | None, domain: str):
    """De content gap als die bruikbaar is (voltooid resultaat voor dit klantdomein), anders None.

    Een gap die opnieuw loopt telt mee zolang zijn vorige resultaat er nog staat.
    """
    snapshot = gap_snapshot_of(gap)
    if gap is None or snapshot is None or gap.completed_at is None or not domain:
        return None
    if snapshot.customer_domain != domain:
        return None
    return snapshot


def gap_keywords_of(gap: CustomerKeywordGap | None, domain: str) -> list[GapKeyword] | None:
    """De gap-zoekwoorden voor de kansen, na het AI-filter en de keuzes van de specialist: de
    selectie als die er is, anders alle relevante (ook de weer meegetelde), nooit de
    uitgesloten. None = geen bruikbare content gap."""
    snapshot = usable_gap(gap, domain)
    if snapshot is None:
        return None
    return list(opportunity_keywords(gap, snapshot))


def gap_selection_changed(
    row: CustomerKeywordOpportunities | None,
    snapshot: OpportunitySnapshot | None,
    gap: CustomerKeywordGap | None,
    domain: str,
) -> bool:
    """De selectie of de teruggezette zoekwoorden van de content gap zijn na deze run gewijzigd."""
    if row is None or snapshot is None or usable_gap(gap, domain) is None:
        return False
    changed, completed = as_utc(gap.choices_updated_at), as_utc(row.completed_at)
    return changed is not None and completed is not None and changed > completed


def is_stale(
    row: CustomerKeywordOpportunities | None,
    snapshot: OpportunitySnapshot | None,
    gap: CustomerKeywordGap | None,
    domain: str,
) -> bool:
    """De content gap is na deze run (opnieuw) voltooid of de keuzes erin zijn gewijzigd, of het
    klantdomein is gewijzigd."""
    if row is None or snapshot is None:
        return False
    if snapshot.customer_domain != domain:
        return True
    if usable_gap(gap, domain) is None:
        return False
    if gap_selection_changed(row, snapshot, gap, domain):
        return True
    gap_completed = as_utc(gap.completed_at)
    source = as_utc(row.source_gap_completed_at)
    return gap_completed is not None and (source is None or gap_completed > source)


def brief_estimate() -> BriefEstimate | None:
    """Units en Claude-dollars per zoekwoord voor "Briefs maken" (een concurrentieanalyse).

    None zonder Ahrefs: dan kan er geen analyse starten. De Claude-kosten van de brief zelf
    (eigen agent) zitten er niet in.
    """
    if not ahrefs.is_configured():
        return None
    plan = estimate.estimate(keywords=1, top_n=BRIEF_TOP_N, own_urls=0, modules=list(ALL_MODULES),
                             ai_configured=claude.is_configured())
    return BriefEstimate(
        ahrefs_units_per_keyword=int(plan.ahrefs_units),
        claude_usd_per_keyword=round(plan.ai_cost_eur / estimate.USD_TO_EUR, 2),
    )


def score_opportunities(
    snapshot: OpportunitySnapshot, weights: ScoreWeights, briefs: dict[str, BriefRef] | None = None
) -> list[Opportunity]:
    """Delen, score, actie en brief per kans; score aflopend (dan verkeer, dan sleutel)."""
    briefs = briefs or {}
    items = snapshot.opportunities
    top = opportunity_score.max_traffic(items)
    out: list[Opportunity] = []
    for item in items:
        parts = opportunity_score.components(item, max_value=top, customer_dr=snapshot.customer_dr)
        value = opportunity_score.score(parts, weights)
        out.append(Opportunity(
            **item.model_dump(),
            components=parts,
            score=value,
            action=opportunity_score.action(item.type, value),
            brief=briefs.get(item.key),
        ))
    out.sort(key=lambda o: (-o.score, -opportunity_score.traffic_basis(o), o.key))
    return out


def counts_of(opportunities: list[Opportunity]) -> Counts:
    counts = Counts(all=len(opportunities))
    for item in opportunities:
        setattr(counts, item.type, getattr(counts, item.type) + 1)
    return counts


def merged_example(opportunities: list[Opportunity]) -> MergedExample | None:
    """De samengevoegde kans met de meeste varianten (bij gelijkspel de hoogste score)."""
    best: Opportunity | None = None
    for item in opportunities:
        if item.merged_by and item.variants and (best is None or len(item.variants) > len(best.variants)):
            best = item
    if best is None:
        return None
    return MergedExample(method=best.merged_by, keyword=best.keyword,
                         variants=[variant.keyword for variant in best.variants])


def to_overview(
    row: CustomerKeywordOpportunities | None,
    customer: CustomerWebsite,
    *,
    gap: CustomerKeywordGap | None = None,
    briefs: dict[str, BriefRef] | None = None,
) -> KeywordOpportunitiesOverview:
    """Het antwoord voor één klant; zonder resultaat lege lijsten."""
    domain = customer_domain(customer)
    blocked = blocked_of(customer)
    snapshot = snapshot_of(row)
    weights = weights_of(row)
    status: OpportunityStatus = "idle" if row is None else (_choice(row.status, OpportunityStatus) or "failed")
    base: dict[str, Any] = dict(
        status=status,
        error=row.error_message if row is not None else None,
        blocked=blocked[0] if blocked else None,
        has_result=snapshot is not None,
        customer_domain=domain,
        weights=weights,
        brief_estimate=brief_estimate(),
        max_brief_keywords=int(settings.competitor_analysis_max_keywords),
        units=int(row.ahrefs_units or 0) if row is not None else 0,
        max_units=int(settings.ahrefs_opportunities_max_units),
        started_at=as_utc(row.started_at) if row is not None else None,
        completed_at=as_utc(row.completed_at) if row is not None else None,
        stale=is_stale(row, snapshot, gap, domain),
        gap_selection_changed=gap_selection_changed(row, snapshot, gap, domain),
    )
    if snapshot is None:
        return KeywordOpportunitiesOverview(**base, gap_available=usable_gap(gap, domain) is not None,
                                            has_profile_services=bool(service_names(customer)))
    opportunities = score_opportunities(snapshot, weights, briefs)
    return KeywordOpportunitiesOverview(
        **base,
        customer_dr=snapshot.customer_dr,
        kpis=opportunity_score.kpis(snapshot.opportunities),
        counts=counts_of(opportunities),
        opportunities=opportunities,
        merged_example=merged_example(opportunities),
        has_profile_services=snapshot.has_profile_services,
        gap_available=snapshot.gap_available,
        warnings=list(snapshot.warnings),
    )
