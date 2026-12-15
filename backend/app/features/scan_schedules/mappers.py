"""Van planningen en instellingen naar `ScheduleOverview`, en van meldingen naar
`NotificationList`."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import CustomerWebsite, Notification
from app.features.scan_schedules.schemas import (
    FixedItem,
    NotificationItem,
    NotificationList,
    ScheduleItem,
    ScheduleOverview,
)
from app.features.scan_schedules.services.fixed import FIXED_SPECS
from app.features.scan_schedules.services.registry import SPECS
from app.features.scan_schedules.services.schedules import rows_by_type
from app.features.scan_schedules.services.timing import TIMEZONE_NAME, as_utc

WEEKDAY_NAMES: tuple[str, ...] = ("maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag", "zondag")
OFF = "Uit"


def _cron_weekday_name(cron_weekday: int) -> str:
    """Celery `crontab(day_of_week=...)` telt 0 = zondag; de namen hierboven beginnen op maandag."""
    return WEEKDAY_NAMES[(int(cron_weekday) - 1) % 7]


def schedule_items(db: Session, customer: CustomerWebsite) -> list[ScheduleItem]:
    rows = rows_by_type(db, customer.id)
    items: list[ScheduleItem] = []
    for spec in SPECS:
        row = rows.get(spec.key)
        reason = spec.availability(db, customer)
        enabled = bool(row.enabled) if row is not None else False
        active = enabled and bool(customer.auto_scans_enabled)
        last_status = row.last_status if row is not None else None
        items.append(ScheduleItem(
            scan_type=spec.key,
            label=spec.label,
            group=spec.group,
            enabled=enabled,
            cadence=row.cadence if row is not None else spec.default_cadence,
            weekday=row.weekday if row is not None else spec.default_weekday,
            day_of_month=row.day_of_month if row is not None else spec.default_day_of_month,
            time_of_day=row.time_of_day if row is not None else spec.default_time,
            allowed_cadences=list(spec.allowed_cadences),
            available=reason is None,
            unavailable_reason=reason,
            cost_hint=spec.cost_hint,
            next_run_at=as_utc(row.next_run_at) if active and row is not None else None,
            retry_until=as_utc(row.retry_until) if active and row is not None else None,
            last_run_at=as_utc(row.last_run_at) if row is not None else None,
            last_status=last_status,
            last_message=row.last_message if row is not None else None,
            last_link=spec.link(db, customer.id, row.last_ref_id) if row is not None and last_status else None,
        ))
    return items


def _fixed_description(key: str, value: str) -> str:
    """Het vaste tijdstip van een ronde die echt draait (de config geldt voor alle klanten)."""
    if key == "sitemap_monitor":
        return f"Dagelijks om {settings.sitemap_monitor_hour:02d}:00"
    if key == "ai_visibility":
        return (f"Wekelijks op {_cron_weekday_name(settings.ai_visibility_weekly_weekday)} om "
                f"{settings.ai_visibility_weekly_hour:02d}:00")
    monitor_day = _cron_weekday_name(settings.competitor_monitor_weekday)
    monitor_hour = f"{settings.competitor_monitor_hour:02d}:00"
    if value == "weekly":
        return f"Wekelijks op {monitor_day} om {monitor_hour}"
    return f"Maandelijks · eerste {monitor_day} {monitor_hour}"


def _fixed_link(key: str, customer_id: str) -> str:
    return {
        "sitemap_monitor": f"/dashboard/livegang/seo-geo/{customer_id}/monitor",
        "ai_visibility": f"/dashboard/klanten/{customer_id}/ai-zichtbaarheid",
        "competitor_monitor": f"/dashboard/klanten/{customer_id}/monitoring",
    }[key]


def fixed_items(db: Session, customer: CustomerWebsite) -> list[FixedItem]:
    """De drie vaste rondes: stand per klant, beschikbaarheid en een link naar hun eigen scherm."""
    items: list[FixedItem] = []
    for spec in FIXED_SPECS:
        value = spec.value_of(db, customer)
        reason = spec.availability(db, customer)
        enabled = value != "off" and reason is None
        items.append(FixedItem(
            key=spec.key,
            label=spec.label,
            description=_fixed_description(spec.key, value) if enabled else OFF,
            enabled=enabled,
            link=_fixed_link(spec.key, customer.id),
            control=spec.control,
            value=value,
            options=list(spec.options),
            available=reason is None,
            unavailable_reason=reason,
        ))
    return items


def to_overview(db: Session, customer: CustomerWebsite) -> ScheduleOverview:
    return ScheduleOverview(
        customer_website_id=customer.id,
        auto_scans_enabled=bool(customer.auto_scans_enabled),
        timezone=TIMEZONE_NAME,
        schedules=schedule_items(db, customer),
        fixed=fixed_items(db, customer),
    )


def to_notification_list(rows: list[tuple[Notification, str | None]], unread: int) -> NotificationList:
    return NotificationList(
        items=[
            NotificationItem(
                id=row.id, customer_website_id=row.customer_website_id, customer_name=name, kind=row.kind,
                title=row.title, body=row.body, link=row.link, created_at=as_utc(row.created_at),
            )
            for row, name in rows
        ],
        unread=unread,
    )


__all__ = ["fixed_items", "schedule_items", "to_notification_list", "to_overview"]
