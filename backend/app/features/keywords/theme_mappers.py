"""Rij van `customer_keyword_theme_maps` + klant + concurrentenscan omzetten naar `ThemeMapOverview`.

Pure functies (op `ahrefs.is_configured()` na). Verdraagzaam voor een lege of ongeldige `data`:
die geldt als afwezig. De bron is dezelfde als bij de content gap: de vijf uit de voltooide
concurrentenscan (`scan_top5`), met dezelfde blokkades en meldingen (`blocked_of`).
"""
from __future__ import annotations

from app.db.models import CustomerCompetitorOverview, CustomerKeywordThemeMap, CustomerWebsite
from app.features.competitor_analysis.mappers import _choice, _model
from app.features.keywords.gap_mappers import BLOCKED_MESSAGES, blocked_of, scan_top5
from app.features.keywords.mappers import customer_domain, service_names
from app.features.keywords.schemas import TOP_COMPETITORS
from app.features.keywords.services.theme_collect import domain_estimate
from app.features.keywords.theme_schemas import Blocked, ThemeMapOverview, ThemeMapSnapshot, ThemeMapStatus
from app.features.launch_checklist.services.scan_recovery import as_utc

__all__ = ["BLOCKED_MESSAGES", "blocked", "blocked_of", "is_stale", "snapshot_of", "to_overview", "unit_estimate"]


def snapshot_of(row: CustomerKeywordThemeMap | None) -> ThemeMapSnapshot | None:
    return _model(ThemeMapSnapshot, row.data) if row is not None else None


def blocked(customer: CustomerWebsite, scan: CustomerCompetitorOverview | None) -> Blocked | None:
    found = blocked_of(customer, scan)
    return Blocked(reason=found[0], message=found[1]) if found is not None else None


def unit_estimate(competitors: int) -> int:
    """Schatting voor een nieuwe run: (klant + concurrenten) × 150 zoekwoorden × 14 units (minimaal
    50 per aanvraag). Zonder bekende concurrenten rekenen we met de vijf."""
    return (1 + (competitors or TOP_COMPETITORS)) * domain_estimate()


def is_stale(
    row: CustomerKeywordThemeMap | None,
    snapshot: ThemeMapSnapshot | None,
    scan: CustomerCompetitorOverview | None,
    domain: str,
) -> bool:
    """De concurrentenscan is na deze themakaart vernieuwd, of het klantdomein is gewijzigd."""
    if row is None or snapshot is None:
        return False
    if snapshot.customer_domain != domain:
        return True
    scan_completed = as_utc(scan.completed_at) if scan is not None else None
    source = as_utc(row.source_scan_completed_at)
    return scan_completed is not None and (source is None or scan_completed > source)


def to_overview(
    row: CustomerKeywordThemeMap | None,
    customer: CustomerWebsite,
    scan: CustomerCompetitorOverview | None,
) -> ThemeMapOverview:
    """Het antwoord voor één klant; het vorige resultaat blijft staan tijdens een nieuwe run."""
    domain = customer_domain(customer)
    snapshot = snapshot_of(row)
    status: ThemeMapStatus = "idle" if row is None else (_choice(row.status, ThemeMapStatus) or "failed")
    competitors = scan_top5(scan, domain) or []
    return ThemeMapOverview(
        customer_id=customer.id,
        domain=domain,
        status=status,
        error_message=row.error_message if row is not None else None,
        started_at=as_utc(row.started_at) if row is not None else None,
        completed_at=as_utc(row.completed_at) if row is not None else None,
        ahrefs_units=int(row.ahrefs_units or 0) if row is not None and snapshot is not None else None,
        unit_estimate=unit_estimate(len(competitors)),
        blocked=blocked(customer, scan),
        stale=is_stale(row, snapshot, scan, domain),
        has_profile_services=bool(service_names(customer)),
        competitors=competitors,
        snapshot=snapshot,
    )
