"""De drie vaste rondes per klant: stand, beschikbaarheid en opslaan.

Sitemap-monitor, AI-zichtbaarheid en Concurrentmonitoring draaien elk op een vast tijdstip voor
alle klanten (Celery beat). Per klant stel je alleen in óf ze draaien (en voor de
concurrentmonitoring hoe vaak). Ze staan los van de hoofdschakelaar `auto_scans_enabled`.

- `value_of`: de stand per klant zoals gekozen ("on"/"off" of "weekly"/"monthly"/"off"), los van
  de noodrem in de config en de koppeling.
- `availability`: None als de ronde voor deze klant kan draaien, anders de reden (korte tekst).
- `set_fixed`: opslaan. `ScheduleError` bij een ongeldige waarde of bij aanzetten terwijl de
  ronde niet beschikbaar is; uitzetten mag altijd. Commit.

Imports van de features staan in de functies (zoals in `registry.py`).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Optional

from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import CompetitorMonitorSettings, CustomerAiVisibility, CustomerWebsite
from app.features.scan_schedules.services.registry import NO_WEBSITE
from app.features.scan_schedules.services.schedules import ScheduleError

TOGGLE_OPTIONS: tuple[str, ...] = ("on", "off")
FREQUENCY_OPTIONS: tuple[str, ...] = ("weekly", "monthly", "off")

MESSAGES: dict[str, str] = {
    "toggle": "Kies aan of uit.",
    "frequency": "Kies Wekelijks, Maandelijks of Uit.",
    "unavailable": "{label} kan nog niet aan: {reason}.",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --- beschikbaarheid ---------------------------------------------------------------------

def _sitemap_available(db: Session, customer: CustomerWebsite) -> Optional[str]:
    from app.features.launch_checklist.services.checklist_view import latest_completed_scan

    if not settings.sitemap_monitor_enabled:
        return "Staat uit voor alle klanten (SITEMAP_MONITOR_ENABLED)"
    if not customer.base_url:
        return NO_WEBSITE
    if latest_completed_scan(db, customer.id, 1) is None:
        return "Voer eerst een nulmeting uit"
    return None


def _ai_visibility_available(db: Session, customer: CustomerWebsite) -> Optional[str]:
    from app.services.proranktracker import client as prt

    if not settings.ai_visibility_weekly_enabled:
        return "Staat uit voor alle klanten (AI_VISIBILITY_WEEKLY_ENABLED)"
    if not prt.is_configured():
        return "ProRankTracker niet gekoppeld"
    # De wekelijkse meting neemt alleen de sites uit de AI-tracking van ProRankTracker; een rij
    # met status "none" is alleen een voorstel (nog nooit gemeten).
    visibility = db.get(CustomerAiVisibility, customer.id)
    if visibility is None or visibility.status == "none":
        return "Nog niet gemeten: staat de site in de AI-tracking van ProRankTracker?"
    return None


def _competitor_available(_db: Session, _customer: CustomerWebsite) -> Optional[str]:
    from app.services import dataforseo

    if not settings.competitor_monitor_enabled:
        return "Staat uit voor alle klanten (COMPETITOR_MONITOR_ENABLED)"
    if not dataforseo.is_configured():
        return "DataForSEO niet gekoppeld"
    return None


# --- stand per klant ---------------------------------------------------------------------

def _sitemap_value(_db: Session, customer: CustomerWebsite) -> str:
    return "on" if customer.sitemap_monitor_enabled else "off"


def _ai_visibility_value(_db: Session, customer: CustomerWebsite) -> str:
    return "on" if customer.ai_visibility_weekly_enabled else "off"


def _competitor_value(db: Session, customer: CustomerWebsite) -> str:
    from app.features.competitor_monitor.services.overview import frequency_of

    return frequency_of(db.get(CompetitorMonitorSettings, customer.id))


# --- opslaan -----------------------------------------------------------------------------

def _save_sitemap(db: Session, customer: CustomerWebsite, value: str, _user_id: str) -> None:
    # Zoals `update_sitemap_monitor` in launch_checklist/router.py.
    customer.sitemap_monitor_enabled = value == "on"
    customer.updated_at = _now()
    db.commit()


def _save_ai_visibility(db: Session, customer: CustomerWebsite, value: str, _user_id: str) -> None:
    customer.ai_visibility_weekly_enabled = value == "on"
    customer.updated_at = _now()
    db.commit()


def _save_competitor(db: Session, customer: CustomerWebsite, value: str, user_id: str) -> None:
    from app.features.competitor_monitor.services.monitor_settings import set_frequency

    set_frequency(db, customer, value, user_id)


@dataclass(frozen=True)
class FixedSpec:
    key: str
    label: str
    control: str  # "toggle" | "frequency"
    options: tuple[str, ...]
    invalid_message: str
    value_of: Callable[[Session, CustomerWebsite], str]
    availability: Callable[[Session, CustomerWebsite], Optional[str]]
    save: Callable[[Session, CustomerWebsite, str, str], None]


FIXED_SPECS: tuple[FixedSpec, ...] = (
    FixedSpec("sitemap_monitor", "Sitemap-monitor", "toggle", TOGGLE_OPTIONS, MESSAGES["toggle"],
              _sitemap_value, _sitemap_available, _save_sitemap),
    FixedSpec("ai_visibility", "AI-zichtbaarheid", "toggle", TOGGLE_OPTIONS, MESSAGES["toggle"],
              _ai_visibility_value, _ai_visibility_available, _save_ai_visibility),
    FixedSpec("competitor_monitor", "Concurrentmonitoring", "frequency", FREQUENCY_OPTIONS, MESSAGES["frequency"],
              _competitor_value, _competitor_available, _save_competitor),
)
FIXED_REGISTRY: dict[str, FixedSpec] = {spec.key: spec for spec in FIXED_SPECS}


def set_fixed(db: Session, customer: CustomerWebsite, spec: FixedSpec, value: str, user_id: str) -> None:
    """Sla de stand van één vaste ronde op. `ScheduleError` bij een ongeldige waarde, of bij
    aanzetten (elke waarde behalve "off") terwijl de ronde niet beschikbaar is."""
    if value not in spec.options:
        raise ScheduleError(spec.invalid_message)
    if value != "off":
        reason = spec.availability(db, customer)
        if reason:
            raise ScheduleError(MESSAGES["unavailable"].format(label=spec.label, reason=reason))
    spec.save(db, customer, value, user_id)


__all__ = [
    "FIXED_REGISTRY",
    "FIXED_SPECS",
    "FREQUENCY_OPTIONS",
    "FixedSpec",
    "MESSAGES",
    "TOGGLE_OPTIONS",
    "set_fixed",
]
