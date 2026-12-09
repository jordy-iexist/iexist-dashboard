"""De handmatige keuzes (`overrides`) van Zoekwoorden › Concurrenten lezen en schrijven.

Gedeeld door `keywords/router.py` en de Monitoring (`competitor_monitor/router.py`, knop "Geen
concurrent" / "Toch concurrent"), zodat beide schermen één lijst uitgesloten domeinen hebben.
`overrides` wordt gelezen met `with_for_update()` en alleen die kolom (plus
`overrides_changed_at`) wordt geschreven: `updated_at` is het levensteken van de taak.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import CustomerCompetitorOverview as Row
from app.features.customers.rankings import host_of
from app.features.keywords.schemas import Overrides

_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_DOMAIN_RE = re.compile(rf"^(?:{_LABEL}\.)+(?:[a-z]{{2,63}}|xn--[a-z0-9-]{{1,59}})$")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def normalize_domain(value: str) -> str:
    """"https://www.voorbeeld.nl/pad" → "voorbeeld.nl"; leeg als het geen geldig domein is."""
    domain = host_of(value).strip(".")
    try:
        domain = domain.encode("idna").decode("ascii").lower()
    except UnicodeError:
        return ""
    return domain if len(domain) <= 253 and _DOMAIN_RE.match(domain) else ""


def find_row(db: Session, customer_id: str, *, lock: bool = False) -> Row | None:
    query = db.query(Row).filter(Row.customer_website_id == customer_id)
    if lock:
        query = query.with_for_update()
    return query.first()


def locked_row(db: Session, customer_id: str, user_id: str) -> Row | None:
    """De rij met een schrijfslot; maakt hem aan (status `idle`) als hij ontbreekt. None als hij
    net weer verwijderd is (bijvoorbeeld omdat de klant weg is)."""
    row = find_row(db, customer_id, lock=True)
    if row is not None:
        return row
    now = _now()
    db.add(Row(customer_website_id=customer_id, status="idle", overrides=Overrides().model_dump(mode="json"),
               created_by=user_id, created_at=now, updated_at=now))
    try:
        db.commit()
    except IntegrityError:  # tegelijk aangemaakt: dan de bestaande rij
        db.rollback()
    return find_row(db, customer_id, lock=True)


def save_overrides(db: Session, customer_id: str, overrides: Overrides, *, changed: bool) -> None:
    """Alleen `overrides` (en zo nodig `overrides_changed_at`); `updated_at` blijft ongemoeid. Commit."""
    fields: dict = {"overrides": overrides.model_dump(mode="json")}
    if changed:
        fields["overrides_changed_at"] = _now()
    db.query(Row).filter(Row.customer_website_id == customer_id).update(fields, synchronize_session=False)
    db.commit()


__all__ = ["find_row", "locked_row", "normalize_domain", "save_overrides"]
