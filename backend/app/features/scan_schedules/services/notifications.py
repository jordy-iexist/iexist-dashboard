"""Meldingen in het belletje (bureaubreed): aanmaken, lijst en "gezien".

Een melding is ongelezen als hij nieuwer is dan `users.notifications_seen_at` van de ingelogde
gebruiker; er is geen leestabel per melding. De services committen niet zelf, behalve
`mark_seen` (één kleine schrijfactie voor de router).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.db.models import CustomerWebsite, Notification, User

LIST_LIMIT = 30
KINDS: tuple[str, ...] = ("scan_completed", "scan_failed", "scan_skipped")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def add_notification(
    db: Session,
    *,
    kind: str,
    title: str,
    customer_id: str | None = None,
    body: str | None = None,
    link: str | None = None,
    now: datetime | None = None,
) -> Notification:
    """Nieuwe melding (zonder commit)."""
    row = Notification(
        id=str(uuid.uuid4()), customer_website_id=customer_id, kind=kind, title=title,
        body=body, link=link, created_at=now or _now(),
    )
    db.add(row)
    return row


def latest(db: Session, limit: int = LIST_LIMIT) -> list[tuple[Notification, str | None]]:
    """De laatste meldingen, nieuwste eerst, met de naam van de klant."""
    return (
        db.query(Notification, CustomerWebsite.name)
        .outerjoin(CustomerWebsite, CustomerWebsite.id == Notification.customer_website_id)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(limit)
        .all()
    )


def unread_count(db: Session, user_id: str) -> int:
    user = db.get(User, user_id)
    seen_at = user.notifications_seen_at if user is not None else None
    query = db.query(Notification)
    if seen_at is not None:
        query = query.filter(Notification.created_at > seen_at)
    return query.count()


def mark_seen(db: Session, user_id: str, now: datetime | None = None) -> None:
    """Alles tot nu toe telt als gelezen voor deze gebruiker (commit)."""
    user = db.get(User, user_id)
    if user is None:
        return
    user.notifications_seen_at = now or _now()
    db.commit()


__all__ = ["KINDS", "LIST_LIMIT", "add_notification", "latest", "mark_seen", "unread_count"]
