"""Welke domeinen in de Monitoring niet als concurrent tellen.

Volgorde per domein (de eerste die iets zegt, wint):
1. de handmatige keuze in `overrides` van Zoekwoorden › Concurrenten (ook gezet met "Geen
   concurrent" / "Toch concurrent" in de Monitoring);
2. het oordeel van Claude in de momentopname van Zoekwoorden › Concurrenten (`ai_is_aggregator`,
   alleen als Claude het domein daar beoordeeld heeft);
3. het oordeel van Claude uit de Monitoring zelf (`competitor_monitor_settings.domain_judgments`);
4. anders telt het domein als concurrent.

Gebruikt door de run (niet ophalen), het overzicht en de lijst-endpoint (wijzigingen verbergen;
de rijen blijven staan, zodat "Toch concurrent" ze weer toont).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from sqlalchemy.orm import Session

from app.db.models import CompetitorMonitorSettings, CustomerCompetitorOverview, CustomerWebsite
from app.features.competitor_monitor.mappers import judgments_of
from app.features.competitor_monitor.schemas import DomainJudgment, ExcludedDomain
from app.features.keywords.mappers import overrides_of, snapshot_of
from app.features.keywords.schemas import Overrides, SnapshotCompetitor

MANUAL_REASON = "Handmatig uitgesloten"


@dataclass
class ExclusionSources:
    """Alles wat over uitsluiting gaat, één keer gelezen."""

    overrides: Overrides = field(default_factory=Overrides)
    # Alleen concurrenten die Claude in Zoekwoorden › Concurrenten beoordeeld heeft.
    snapshot: dict[str, SnapshotCompetitor] = field(default_factory=dict)
    judgments: dict[str, DomainJudgment] = field(default_factory=dict)

    def manual_choice(self, domain: str) -> bool | None:
        choice = self.overrides.domains.get(domain)
        return choice.excluded if choice is not None else None

    def is_excluded(self, domain: str) -> bool:
        manual = self.manual_choice(domain)
        if manual is not None:
            return manual
        competitor = self.snapshot.get(domain)
        if competitor is not None:
            return competitor.ai_is_aggregator
        judgment = self.judgments.get(domain)
        if judgment is not None:
            return not judgment.is_competitor
        return False

    def is_known(self, domain: str) -> bool:
        """Heeft dit domein al een keuze of een oordeel (dan hoeft Claude er niet naar te kijken)?"""
        return self.manual_choice(domain) is not None or domain in self.snapshot or domain in self.judgments


def load_sources(db: Session, customer_id: str) -> ExclusionSources:
    row = db.get(CustomerCompetitorOverview, customer_id)
    snapshot = snapshot_of(row)
    judged: dict[str, SnapshotCompetitor] = {}
    for competitor in snapshot.competitors if snapshot is not None else []:
        if competitor.ai_type is not None and competitor.domain not in judged:
            judged[competitor.domain] = competitor
    return ExclusionSources(
        overrides=overrides_of(row),
        snapshot=judged,
        judgments=judgments_of(db.get(CompetitorMonitorSettings, customer_id)),
    )


def monitor_excluded_check(db: Session, customer: CustomerWebsite) -> Callable[[str], bool]:
    """`domein → uitgesloten?` volgens de volgorde bovenaan dit bestand."""
    return load_sources(db, customer.id).is_excluded


def excluded_domains(db: Session, customer: CustomerWebsite) -> list[ExcludedDomain]:
    """De domeinen die nu niet als concurrent tellen, met bron en reden; gesorteerd op domein.

    Alleen domeinen waar iets over gezegd is: handmatig uitgesloten, vergelijkingssites e.d. uit
    Zoekwoorden › Concurrenten en de domeinen die Claude in de Monitoring afwees.
    """
    sources = load_sources(db, customer.id)
    out: dict[str, ExcludedDomain] = {}
    for domain, choice in sources.overrides.domains.items():
        if choice.excluded is True:
            out[domain] = ExcludedDomain(domain=domain, source="manual", reason=MANUAL_REASON)
    for domain, competitor in sources.snapshot.items():
        if domain not in out and sources.manual_choice(domain) is None and competitor.ai_is_aggregator:
            out[domain] = ExcludedDomain(domain=domain, source="ai", reason=competitor.ai_reason or None)
    for domain, judgment in sources.judgments.items():
        if domain not in out and sources.is_excluded(domain) and not judgment.is_competitor:
            out[domain] = ExcludedDomain(domain=domain, source="ai", reason=judgment.reason or None)
    return [out[domain] for domain in sorted(out)]


__all__ = ["MANUAL_REASON", "ExclusionSources", "excluded_domains", "load_sources", "monitor_excluded_check"]
