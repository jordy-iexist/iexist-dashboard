"""Welke Google-update het Bureau-overzicht nu noemt (hooguit één), voor het signaal "update".

In deze volgorde, telkens de nieuwste:

1. een lopende uitrol (`is_active`: status "rolling", hooguit `ACTIVE_MAX_DAYS` dagen geleden
   gestart): `state` "rolling", `day` = startdatum;
2. een update met status "announced", hooguit `RECENT_DAYS` dagen geleden aangekondigd: `state`
   "announced", `day` = datum van de aankondiging;
3. een update met status "done", hooguit `RECENT_DAYS` dagen geleden afgerond: `state` "done",
   `day` = einddatum.

Datums in Europe/Amsterdam. De tekst en het signaal maakt `agency_overview/services/signals.py`.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone

from sqlalchemy.orm import Session

from app.db.models import GoogleUpdate
from app.features.google_updates.services.feed import as_utc
from app.features.google_updates.services.overview import active_update, all_updates, local_date
from app.features.monthly_report.services.periods import today_local

# Zolang na een aankondiging of na het einde van een uitrol staat er een signaal.
RECENT_DAYS = 7

_FLOOR = datetime.min.replace(tzinfo=timezone.utc)


@dataclass(frozen=True)
class CurrentUpdate:
    id: str
    title: str
    state: str  # rolling | announced | done
    day: date | None


def _newest_by(updates: list[GoogleUpdate], field: str) -> list[GoogleUpdate]:
    """Nieuwste eerst op `field`; rijen zonder die datum achteraan."""
    return sorted(updates, key=lambda u: (as_utc(getattr(u, field)) or _FLOOR, u.id), reverse=True)


def _recent(updates: list[GoogleUpdate], status: str, field: str, today: date) -> CurrentUpdate | None:
    for update in updates:
        if update.status != status:
            continue
        day = local_date(getattr(update, field))
        if day is not None and (today - day).days <= RECENT_DAYS:
            return CurrentUpdate(id=update.id, title=update.title, state=status, day=day)
    return None


def current_update(db: Session, *, now: datetime) -> CurrentUpdate | None:
    """De update voor het signaal op het Bureau-overzicht, of None."""
    today = today_local(as_utc(now))
    updates = all_updates(db)
    active = active_update(updates, today)
    if active is not None:
        return CurrentUpdate(id=active.id, title=active.title, state="rolling", day=local_date(active.started_at))
    return (_recent(_newest_by(updates, "announced_at"), "announced", "announced_at", today)
            or _recent(_newest_by(updates, "ended_at"), "done", "ended_at", today))


__all__ = ["RECENT_DAYS", "CurrentUpdate", "current_update"]
