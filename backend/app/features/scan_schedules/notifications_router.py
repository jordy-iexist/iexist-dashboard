"""Meldingen in het belletje: `/api/notifications`.

- `GET /`: de laatste 30 meldingen (nieuwste eerst) en het aantal ongelezen voor de ingelogde
  gebruiker (nieuwer dan `users.notifications_seen_at`).
- `POST /seen`: alles tot nu toe gelezen; antwoord `{"unread": 0}`.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.dependencies import require_user_id
from app.db.session import get_db
from app.features.scan_schedules.mappers import to_notification_list
from app.features.scan_schedules.schemas import NotificationList, NotificationsSeen
from app.features.scan_schedules.services import notifications

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("", response_model=NotificationList)
@router.get("/", response_model=NotificationList, include_in_schema=False)
def list_notifications(
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    return to_notification_list(notifications.latest(db), notifications.unread_count(db, user_id))


@router.post("/seen", response_model=NotificationsSeen)
def mark_notifications_seen(
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    notifications.mark_seen(db, user_id)
    return NotificationsSeen(unread=0)
