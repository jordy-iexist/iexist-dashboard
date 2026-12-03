"""Een vernieuwing van de AI-zichtbaarheid klaarzetten: gedeeld door de knop Vernieuwen
(`router.py`) en de wekelijkse meting (`worker/weekly.py`).

Alles werkt op `customer_ai_visibility` met atomaire UPDATE's op de status: een handmatige
Vernieuwen en de wekelijkse meting kunnen elkaar niet inhalen; wie de rij als eerste op
`pending` zet, plant de taak in, de ander krijgt False.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import CustomerAiVisibility as Row
from app.features.ai_visibility.schemas import ACTIVE_STATUSES
from app.features.launch_checklist.services.scan_recovery import is_older_than

# `created_by` van een rij die de wekelijkse meting aanmaakt (geen gebruiker; de kolom heeft
# geen foreign key naar `users`).
SYSTEM_USER = "system:weekly"

# De taak heeft een harde limiet van 10 minuten; daarna loopt er zeker niets meer.
STALE_RUN_AFTER = timedelta(minutes=15)

STALE_MESSAGE = ("Het vernieuwen van de AI-zichtbaarheid is onderbroken (bijvoorbeeld door een herstart van de "
                 "server). Probeer het opnieuw.")
NOT_QUEUED_MESSAGE = ("Het vernieuwen kon niet worden ingepland: de takenwachtrij is niet bereikbaar. "
                      "Probeer het later opnieuw.")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def recover_stale_run(db: Session, row: Row | None, now: datetime | None = None) -> bool:
    """Zet een actieve run zonder levensteken (ouder dan `STALE_RUN_AFTER`) op `failed`."""
    if row is None or row.status not in ACTIVE_STATUSES:
        return False
    if not is_older_than(row.updated_at, STALE_RUN_AFTER, now=now):
        return False
    count = db.query(Row).filter(
        Row.customer_website_id == row.customer_website_id, Row.status.in_(ACTIVE_STATUSES),
    ).update({"status": "failed", "error_message": STALE_MESSAGE, "updated_at": now or _now()},
             synchronize_session=False)
    db.commit()
    db.refresh(row)
    return count == 1


def to_pending(db: Session, customer_id: str) -> bool:
    """Atomair naar `pending` vanaf een niet-actieve status; `data` en de rest blijven."""
    count = db.query(Row).filter(
        Row.customer_website_id == customer_id, Row.status.notin_(ACTIVE_STATUSES),
    ).update({"status": "pending", "error_message": None, "updated_at": _now()}, synchronize_session=False)
    db.commit()
    return count == 1


def create_row(db: Session, customer_id: str, created_by: str, status: str) -> bool:
    """Maak de rij aan; False als die er (intussen) al is."""
    now = _now()
    db.add(Row(customer_website_id=customer_id, status=status, created_by=created_by, created_at=now, updated_at=now))
    try:
        db.commit()
        return True
    except IntegrityError:  # tegelijk aangemaakt: de andere aanvraag won
        db.rollback()
        return False


def start_run(db: Session, customer_id: str, created_by: str) -> bool:
    """Rij aanmaken of op `pending` zetten (een vastgelopen run eerst op `failed`).

    False als er al een run actief is; dan is er niets veranderd en mag er geen taak worden
    ingepland. Bij True plant de aanroeper `run_ai_visibility_task` in.
    """
    if db.get(Row, customer_id) is None and create_row(db, customer_id, created_by, "pending"):
        return True
    row = db.get(Row, customer_id)
    recover_stale_run(db, row)
    return row is not None and row.status not in ACTIVE_STATUSES and to_pending(db, customer_id)


def mark_not_queued(db: Session, customer_id: str) -> None:
    """De taak kon niet worden ingepland: `failed` met een melding."""
    db.query(Row).filter(Row.customer_website_id == customer_id).update(
        {"status": "failed", "error_message": NOT_QUEUED_MESSAGE, "updated_at": _now()},
        synchronize_session=False,
    )
    db.commit()
