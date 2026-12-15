"""De planner: start de scans die aan de beurt zijn en volgt de runs die hij startte.

`dispatch_due` (stap 1) pakt planningen die `enabled` zijn, waarvan de klant
`auto_scans_enabled` aan heeft en met `next_run_at <= nu`, elk met `FOR UPDATE SKIP LOCKED`
(een tweede planner slaat een planning die al wordt behandeld over), en roept `start` aan:
- gestart: `last_status=queued`, `last_ref_id` gevuld, `next_run_at` naar het volgende moment,
  `retry_until` leeg;
- bezet (`busy`): de eerste keer `retry_until = gepland + RETRY_WINDOW`. Vóór die tijd blijft
  alles staan (de volgende tik probeert het opnieuw); daarna `skipped` met de reden, een melding
  en `next_run_at` schuift door;
- andere blokkade of onverwachte fout: meteen `skipped` (of `failed`) met een melding.

`check_queued` (stap 2) kijkt bij planningen met `last_status=queued` via `status_of` of de run
klaar of mislukt is, zet `completed`/`failed` en maakt een melding. De workers van de scans
hoeven daarvoor niets te weten.

Het volgende moment wordt gerekend vanaf het *geplande* moment, met nu als ondergrens: zo
schuift een late start het ritme niet op en draait een lang gemist moment niet meer in.

Elke planning heeft een eigen sessie: een fout bij de ene raakt de andere niet. De startfunctie
draait in een tweede sessie, zodat het slot op de planning blijft staan terwijl de feature zelf
commit.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable

from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy.orm import Session

from app.core.start_blocked import StartBlocked
from app.db.models import CustomerWebsite, ScanSchedule
from app.features.scan_schedules.services.notifications import add_notification
from app.features.scan_schedules.services.registry import REGISTRY, ScanSpec
from app.features.scan_schedules.services.schedules import next_run
from app.features.scan_schedules.services.timing import as_utc

logger = logging.getLogger(__name__)

RETRY_WINDOW = timedelta(hours=12)
UNEXPECTED = "Starten mislukt door een onverwachte fout. Probeer de scan met de hand te starten."
BUSY_TOO_LONG = "{reason} Na 12 uur opnieuw proberen liep er nog steeds een run; deze keer is overgeslagen."

SessionFactory = Callable[[], Session]


@dataclass
class DispatchResult:
    queued: list[str] = field(default_factory=list)
    retrying: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    completed: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, list[str]]:
        return {"queued": self.queued, "retrying": self.retrying, "skipped": self.skipped,
                "failed": self.failed, "completed": self.completed}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _advance(row: ScanSchedule, now: datetime) -> datetime:
    scheduled = as_utc(row.next_run_at) or now
    return next_run(row, max(scheduled, now))


def _notify(db: Session, row: ScanSchedule, spec: ScanSpec, *, kind: str, title: str, body: str | None,
            link: str, now: datetime) -> None:
    add_notification(db, kind=kind, title=title, customer_id=row.customer_website_id, body=body, link=link, now=now)


def _skip(db: Session, row: ScanSchedule, spec: ScanSpec, reason: str, now: datetime, *, status: str = "skipped") -> None:
    row.last_status = status
    row.last_message = reason
    row.last_run_at = now
    row.last_ref_id = None
    row.retry_until = None
    row.next_run_at = _advance(row, now)
    row.updated_at = now
    word = "overgeslagen" if status == "skipped" else "mislukt"
    _notify(db, row, spec, kind=f"scan_{status}", title=f"{spec.label} {word}", body=reason,
            link=spec.link(db, row.customer_website_id, None), now=now)


def due_ids(db: Session, now: datetime) -> list[str]:
    """Id's van de planningen die nu aan de beurt zijn (scan aan, klant aan, moment voorbij)."""
    rows = (
        db.query(ScanSchedule.id)
        .join(CustomerWebsite, CustomerWebsite.id == ScanSchedule.customer_website_id)
        .filter(
            ScanSchedule.enabled.is_(True),
            CustomerWebsite.auto_scans_enabled.is_(True),
            ScanSchedule.next_run_at.isnot(None),
            ScanSchedule.next_run_at <= now,
        )
        .order_by(ScanSchedule.next_run_at.asc(), ScanSchedule.id.asc())
        .all()
    )
    return [row_id for (row_id,) in rows]


def _handle(session_factory: SessionFactory, schedule_id: str, now: datetime,
            registry: dict[str, ScanSpec], result: DispatchResult) -> None:
    with session_factory() as db:
        row = (
            db.query(ScanSchedule)
            .filter(ScanSchedule.id == schedule_id, ScanSchedule.enabled.is_(True),
                    ScanSchedule.next_run_at <= now)
            .with_for_update(skip_locked=True)
            .first()
        )
        if row is None:  # al behandeld of net uitgezet
            return
        customer = db.get(CustomerWebsite, row.customer_website_id)
        spec = registry.get(row.scan_type)
        if customer is None or not customer.auto_scans_enabled:
            return
        if spec is None:
            row.enabled = False
            row.next_run_at = None
            db.commit()
            return

        user_id = row.updated_by or customer.created_by
        try:
            with session_factory() as work:
                work_customer = work.get(CustomerWebsite, customer.id)
                ref_id = spec.start(work, work_customer, user_id)
        except StartBlocked as exc:
            if exc.busy:
                scheduled = as_utc(row.next_run_at) or now
                if row.retry_until is None:
                    row.retry_until = scheduled + RETRY_WINDOW
                if now < as_utc(row.retry_until):
                    row.updated_at = now
                    db.commit()
                    result.retrying.append(schedule_id)
                    return
                _skip(db, row, spec, BUSY_TOO_LONG.format(reason=exc.message), now)
            else:
                _skip(db, row, spec, exc.message, now)
            db.commit()
            result.skipped.append(schedule_id)
            return
        except SoftTimeLimitExceeded:
            raise
        except Exception:  # noqa: BLE001 - de ene planning mag de andere niet raken
            logger.exception("Automatische scans: planning %s (%s) niet gestart", schedule_id, row.scan_type)
            db.rollback()
            row = db.get(ScanSchedule, schedule_id)
            if row is None:
                return
            _skip(db, row, spec, UNEXPECTED, now, status="failed")
            db.commit()
            result.failed.append(schedule_id)
            return

        row.last_status = "queued"
        row.last_ref_id = str(ref_id)
        row.last_message = None
        row.last_run_at = now
        row.retry_until = None
        row.next_run_at = _advance(row, now)
        row.updated_at = now
        db.commit()
        result.queued.append(schedule_id)


def dispatch_due(session_factory: SessionFactory, now: datetime | None = None,
                 registry: dict[str, ScanSpec] | None = None, result: DispatchResult | None = None) -> DispatchResult:
    """Stap 1: start wat aan de beurt is."""
    now = now or _now()
    registry = registry if registry is not None else REGISTRY
    result = result if result is not None else DispatchResult()
    with session_factory() as db:
        ids = due_ids(db, now)
    for schedule_id in ids:
        _handle(session_factory, schedule_id, now, registry, result)
    return result


def check_queued(session_factory: SessionFactory, now: datetime | None = None,
                 registry: dict[str, ScanSpec] | None = None, result: DispatchResult | None = None) -> DispatchResult:
    """Stap 2: runs die de planner startte nakijken; klaar of mislukt → status en melding."""
    now = now or _now()
    registry = registry if registry is not None else REGISTRY
    result = result if result is not None else DispatchResult()
    with session_factory() as db:
        ids = [row_id for (row_id,) in db.query(ScanSchedule.id).filter(ScanSchedule.last_status == "queued").all()]
    for schedule_id in ids:
        with session_factory() as db:
            row = db.get(ScanSchedule, schedule_id)
            spec = registry.get(row.scan_type) if row is not None else None
            if row is None or spec is None or row.last_status != "queued":
                continue
            try:
                state, message = spec.status_of(db, row.last_ref_id) if row.last_ref_id else ("failed", None)
            except SoftTimeLimitExceeded:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("Automatische scans: status van planning %s niet gelezen", schedule_id)
                db.rollback()
                continue
            if state == "running":
                continue
            row = db.get(ScanSchedule, schedule_id)
            link = spec.link(db, row.customer_website_id, row.last_ref_id)
            row.updated_at = now
            if state == "completed":
                row.last_status = "completed"
                row.last_message = None
                _notify(db, row, spec, kind="scan_completed", title=f"{spec.label} voltooid",
                        body="De automatische scan is klaar.", link=link, now=now)
                result.completed.append(schedule_id)
            else:
                row.last_status = "failed"
                row.last_message = message
                _notify(db, row, spec, kind="scan_failed", title=f"{spec.label} mislukt", body=message,
                        link=link, now=now)
                result.failed.append(schedule_id)
            db.commit()
    return result


__all__ = ["BUSY_TOO_LONG", "DispatchResult", "RETRY_WINDOW", "UNEXPECTED", "check_queued", "dispatch_due", "due_ids"]
