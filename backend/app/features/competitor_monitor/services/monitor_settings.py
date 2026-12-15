"""De instelling van Monitoring per klant opslaan: frequentie en de gevolgde zoekwoorden.

Gebruikt door `PUT /api/competitor-monitor/customers/{cid}/settings` (scherm Monitoring) en door
de kaart Automatische scans in het klantprofiel (`PUT /api/scan-schedules/.../fixed/competitor_monitor`).

- Geen rij = frequentie "off" en een lege lijst; de rij wordt bij de eerste wijziging aangemaakt.
- Gaat de frequentie van "off" naar "weekly" of "monthly" terwijl de lijst leeg is (en komt er
  geen nieuwe lijst mee), dan krijgt de lijst het voorstel uit het zoekwoordonderzoek.
De functies hier committen.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import CompetitorMonitorSettings, CustomerKeywordResearch, CustomerWebsite
from app.features.competitor_monitor.schemas import MonitorKeyword
from app.features.competitor_monitor.services.overview import FREQUENCIES, frequency_of
from app.features.competitor_monitor.services.selection import stored_keywords, suggest_from_research

ACTIVE_FREQUENCIES = ("weekly", "monthly")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def settings_row(db: Session, customer_id: str, user_id: str) -> CompetitorMonitorSettings:
    """De rij van de klant; maakt hem aan (frequentie off, lege lijst) als hij er nog niet is."""
    row = db.get(CompetitorMonitorSettings, customer_id)
    if row is not None:
        return row
    now = _now()
    db.add(CompetitorMonitorSettings(customer_website_id=customer_id, frequency="off", keywords=[],
                                     updated_by=user_id, created_at=now, updated_at=now))
    try:
        db.commit()
    except IntegrityError:  # tegelijk aangemaakt: de andere aanvraag won
        db.rollback()
    return db.get(CompetitorMonitorSettings, customer_id)


def apply_settings(
    db: Session,
    customer: CustomerWebsite,
    user_id: str,
    *,
    frequency: str | None = None,
    keywords: list[MonitorKeyword] | None = None,
) -> CompetitorMonitorSettings:
    """Sla de meegegeven velden op (None = niet wijzigen). `keywords` is de volledige nieuwe,
    al schoongemaakte lijst. Zie de module-uitleg voor het voorstel uit het onderzoek."""
    if frequency is not None and frequency not in FREQUENCIES:
        raise ValueError(f"Onbekende frequentie: {frequency}")
    row = settings_row(db, customer.id, user_id)
    previous = frequency_of(row)
    if frequency is not None:
        row.frequency = frequency
    if keywords is not None:
        row.keywords = [item.model_dump() for item in keywords]
    elif (frequency in ACTIVE_FREQUENCIES and previous == "off"
          and not stored_keywords(row.keywords)):
        suggestion = suggest_from_research(db.get(CustomerKeywordResearch, customer.id))
        row.keywords = [item.model_dump() for item in suggestion]
    row.updated_by = user_id
    row.updated_at = _now()
    db.commit()
    return row


def set_frequency(db: Session, customer: CustomerWebsite, frequency: str, user_id: str) -> CompetitorMonitorSettings:
    """Alleen de frequentie ("weekly", "monthly" of "off"); de lijst blijft, of krijgt het
    voorstel uit het onderzoek als hij leeg is en de monitoring van uit naar aan gaat."""
    return apply_settings(db, customer, user_id, frequency=frequency)


__all__ = ["ACTIVE_FREQUENCIES", "apply_settings", "set_frequency", "settings_row"]
