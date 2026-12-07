"""Het scherm Google-updates: tijdlijn, de gekozen update en of er een uitrol loopt.

- `updates`: alle rijen, nieuwste eerst op `started_at`, anders `announced_at`, anders `created_at`.
- `selected`: de update met `update_id` (onbekend → `UnknownUpdateError`, de router maakt er een
  404 van). Zonder id de lopende uitrol (de nieuwste), anders de nieuwste update.
- `active`: er is een update met status "rolling" die hooguit `ACTIVE_MAX_DAYS` dagen geleden is
  gestart (datums in Europe/Amsterdam). Een uitrol zonder einde telt daarna niet meer als lopend,
  voor de stip in het menu en het signaal op het Bureau-overzicht.
- `checked_at`: de hoogste `last_seen_at`; `feed_stale` als die leeg is of ouder dan
  `STALE_AFTER` terwijl er wel rijen zijn.

Leest alleen de database; de vertaling van een rij naar het antwoord staat in `mappers.py`.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.db.models import GoogleUpdate
from app.features.google_updates.mappers import fallback_detail, to_detail, to_list_item
from app.features.google_updates.schemas import GoogleUpdatesOverview, GoogleUpdatesStatus
from app.features.google_updates.services.feed import as_utc
from app.features.monthly_report.services.periods import today_local

logger = logging.getLogger(__name__)

# Zolang telt een uitrol zonder einde als lopend (stip in het menu, signaal, standaardkeuze).
ACTIVE_MAX_DAYS = 45
# Zonder geslaagde ophaalronde in deze periode is de feed verouderd.
STALE_AFTER = timedelta(days=2)

_FLOOR = datetime.min.replace(tzinfo=timezone.utc)


class UnknownUpdateError(LookupError):
    """De gevraagde update bestaat niet (meer)."""


def local_date(value: datetime | None) -> date | None:
    """De datum in Europe/Amsterdam; een naïeve tijd (SQLite) geldt als UTC."""
    value = as_utc(value)
    return today_local(value) if value is not None else None


def recency(update: GoogleUpdate) -> datetime:
    """Sorteersleutel van de tijdlijn: start, anders aankondiging, anders aangemaakt."""
    for value in (update.started_at, update.announced_at, update.created_at):
        if isinstance(value, datetime):
            return as_utc(value)  # type: ignore[return-value]
    return _FLOOR


def newest_first(updates: list[GoogleUpdate]) -> list[GoogleUpdate]:
    return sorted(updates, key=lambda u: (recency(u), u.id), reverse=True)


def all_updates(db: Session) -> list[GoogleUpdate]:
    """Alle rijen, nieuwste eerst."""
    return newest_first(db.query(GoogleUpdate).all())


def is_active(update: GoogleUpdate, today: date) -> bool:
    """Lopende uitrol: status "rolling" en hooguit `ACTIVE_MAX_DAYS` dagen geleden gestart."""
    if update.status != "rolling":
        return False
    start = local_date(update.started_at)
    return start is not None and (today - start).days <= ACTIVE_MAX_DAYS


def active_update(updates: list[GoogleUpdate], today: date) -> GoogleUpdate | None:
    """De nieuwste lopende uitrol; `updates` staat nieuwste eerst."""
    return next((u for u in updates if is_active(u, today)), None)


def _checked_at(updates: list[GoogleUpdate]) -> datetime | None:
    seen = [as_utc(u.last_seen_at) for u in updates if isinstance(u.last_seen_at, datetime)]
    return max(seen) if seen else None  # type: ignore[type-var]


def _select(updates: list[GoogleUpdate], update_id: str | None, today: date) -> GoogleUpdate | None:
    if update_id:
        chosen = next((u for u in updates if u.id == update_id), None)
        if chosen is None:
            raise UnknownUpdateError(update_id)
        return chosen
    return active_update(updates, today) or (updates[0] if updates else None)


def build_overview(db: Session, *, update_id: str | None, now: datetime) -> GoogleUpdatesOverview:
    """Het antwoord van `GET /api/google-updates/overview`. Gooit `UnknownUpdateError` bij een
    onbekende `update_id`."""
    now = as_utc(now)  # type: ignore[assignment]
    today = today_local(now)
    updates = all_updates(db)
    selected = _select(updates, update_id, today)

    items = []
    for update in updates:
        try:
            items.append(to_list_item(update))
        except Exception:  # noqa: BLE001 - één rare rij mag de tijdlijn niet breken
            logger.exception("Google-updates: rij %s kon niet in de tijdlijn", update.id)

    detail = None
    if selected is not None:
        try:
            detail = to_detail(selected, today=today)
        except Exception:  # noqa: BLE001 - één rare rij mag het scherm niet breken
            logger.exception("Google-updates: details van %s konden niet worden gelezen", selected.id)
            detail = fallback_detail(selected)

    checked_at = _checked_at(updates)
    return GoogleUpdatesOverview(
        generated_at=now,
        checked_at=checked_at,
        feed_stale=bool(updates) and (checked_at is None or now - checked_at > STALE_AFTER),
        active=active_update(updates, today) is not None,
        updates=items,
        selected=detail,
    )


def build_status(db: Session, *, now: datetime) -> GoogleUpdatesStatus:
    """Het antwoord van `GET /api/google-updates/status` (de stip in het menu)."""
    active = active_update(all_updates(db), today_local(as_utc(now)))
    if active is None:
        return GoogleUpdatesStatus(active=False)
    return GoogleUpdatesStatus(active=True, update_id=active.id, title=active.title)


__all__ = [
    "ACTIVE_MAX_DAYS",
    "STALE_AFTER",
    "UnknownUpdateError",
    "active_update",
    "all_updates",
    "build_overview",
    "build_status",
    "is_active",
    "local_date",
]
