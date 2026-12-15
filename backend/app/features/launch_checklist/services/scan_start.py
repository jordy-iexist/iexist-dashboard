"""Starten van de SEO/GEO-scan, fase 1–4 (gebruikt door de router en door de planner).

Elke functie controleert of starten kan, maakt de `LaunchScan` aan (commit) en plant de taak
in. Kan starten niet, dan volgt `StartBlocked` met dezelfde melding als de router altijd gaf;
`busy=True` als er al een scan voor de klant loopt. De klant zelf (404) controleert de aanroeper.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.start_blocked import StartBlocked
from app.core.url_guard import UnsafeURLError, validate_external_url
from app.db.models import CustomerWebsite, LaunchScan
from app.features.launch_checklist.schemas import ACTIVE_STATUSES, LaunchScanCreateRequest
from app.features.launch_checklist.services.checklist_view import (
    latest_completed_geo,
    latest_completed_scan,
    latest_content_scan,
)
from app.features.launch_checklist.services.content_rebuild import recover_stale_analysis
from app.features.launch_checklist.services.quarterly_checklist import period_of
from app.features.launch_checklist.services.scan_recovery import recover_stale_scan

MESSAGES: dict[str, str] = {
    "no_url": "Deze klant heeft geen website-URL.",
    "running": "Er loopt al een scan voor deze klant.",
    "no_phase1": "Voer eerst een voltooide fase-1 scan (nulmeting) uit.",
    "no_phase2": "Voer eerst een voltooide fase-2 scan (GEO/SEO-checklist) uit.",
    "no_phase3": "Voer eerst een voltooide fase-3 scan (content & onpage) uit.",
}

DEFAULT_MAX_PAGES: int = LaunchScanCreateRequest.model_fields["max_pages"].default
DEFAULT_VITALS_MAX_PAGES: int = LaunchScanCreateRequest.model_fields["vitals_max_pages"].default


def _now() -> datetime:
    return datetime.now(timezone.utc)


def normalize_base_url(raw: str) -> str:
    url = str(raw or "").strip()
    if not url.startswith(("http://", "https://")):
        url = f"https://{url}"
    return url


def _ensure_idle(db: Session, customer_id: str) -> None:
    """Herstel vastgelopen scans van de klant; loopt er dan nog een, dan `StartBlocked(busy)`."""
    active = (
        db.query(LaunchScan)
        .filter(LaunchScan.customer_website_id == customer_id, LaunchScan.status.in_(ACTIVE_STATUSES))
        .all()
    )
    for scan in active:
        recover_stale_analysis(db, scan) or recover_stale_scan(db, scan)
    running = (
        db.query(LaunchScan)
        .filter(LaunchScan.customer_website_id == customer_id, LaunchScan.status.in_(ACTIVE_STATUSES))
        .first()
    )
    if running:
        raise StartBlocked("running", MESSAGES["running"], busy=True)


def _safe_url(raw: str) -> str:
    base_url = normalize_base_url(raw)
    try:
        validate_external_url(base_url)
    except UnsafeURLError as exc:
        raise StartBlocked("unsafe_url", str(exc)) from exc
    return base_url


def _new_scan(customer_id: str, user_id: str, *, phase: int, base_url: str, max_pages: int,
              vitals_max_pages: int = 0, **extra) -> LaunchScan:
    now = _now()
    return LaunchScan(
        id=str(uuid.uuid4()),
        customer_website_id=customer_id,
        phase=phase,
        status="pending",
        base_url=base_url,
        total_urls=0,
        inventoried_urls=0,
        failed_urls=0,
        max_pages=max_pages,
        vitals_max_pages=vitals_max_pages,
        vitals_total=0,
        vitals_measured=0,
        created_by=user_id,
        created_at=now,
        updated_at=now,
        **extra,
    )


def _save(db: Session, scan: LaunchScan) -> LaunchScan:
    db.add(scan)
    db.commit()
    db.refresh(scan)
    return scan


def start_nulmeting(
    db: Session,
    customer: CustomerWebsite,
    user_id: str,
    *,
    max_pages: int | None = None,
    vitals_max_pages: int | None = None,
) -> LaunchScan:
    """Fase 1. Zonder `max_pages`/`vitals_max_pages` (planner) gelden die van de vorige
    nulmeting, of anders de standaardwaarden van `LaunchScanCreateRequest`."""
    from app.worker.tasks import run_launch_scan_task  # voorkom circulaire import

    if not customer.base_url:
        raise StartBlocked("no_url", MESSAGES["no_url"])
    _ensure_idle(db, customer.id)
    base_url = _safe_url(customer.base_url)

    if max_pages is None or vitals_max_pages is None:
        previous = latest_completed_scan(db, customer.id, 1)
        if max_pages is None:
            max_pages = previous.max_pages if previous is not None and previous.max_pages else DEFAULT_MAX_PAGES
        if vitals_max_pages is None:
            vitals_max_pages = (
                previous.vitals_max_pages
                if previous is not None and previous.vitals_max_pages is not None
                else DEFAULT_VITALS_MAX_PAGES
            )

    scan = _save(db, _new_scan(customer.id, user_id, phase=1, base_url=base_url, max_pages=max_pages,
                               vitals_max_pages=vitals_max_pages))
    run_launch_scan_task.delay(scan.id)
    return scan


def start_geo(db: Session, customer: CustomerWebsite, user_id: str, *, source_scan_id: str | None = None) -> LaunchScan:
    """Fase 2 op basis van de laatste (of de gekozen) voltooide nulmeting."""
    from app.worker.tasks import run_geo_scan_task  # voorkom circulaire import

    query = db.query(LaunchScan).filter(
        LaunchScan.customer_website_id == customer.id, LaunchScan.phase == 1,
        LaunchScan.status == "completed",
    )
    if source_scan_id:
        query = query.filter(LaunchScan.id == source_scan_id)
    source = query.order_by(LaunchScan.created_at.desc()).first()
    if source is None:
        raise StartBlocked("no_phase1", MESSAGES["no_phase1"])
    _ensure_idle(db, customer.id)

    scan = _save(db, _new_scan(customer.id, user_id, phase=2, base_url=source.base_url,
                               max_pages=source.max_pages, source_scan_id=source.id,
                               discovery_source=source.discovery_source))
    run_geo_scan_task.delay(scan.id)
    return scan


def start_content(db: Session, customer: CustomerWebsite, user_id: str) -> LaunchScan:
    """Fase 3 op basis van de nulmeting achter de laatste voltooide fase-2 scan."""
    from app.worker.tasks import run_content_scan_task  # voorkom circulaire import

    geo = latest_completed_geo(db, customer.id)
    source = db.get(LaunchScan, geo.source_scan_id) if geo and geo.source_scan_id else None
    if geo is None or source is None:
        raise StartBlocked("no_phase2", MESSAGES["no_phase2"])
    _ensure_idle(db, customer.id)

    scan = _save(db, _new_scan(customer.id, user_id, phase=3, base_url=source.base_url,
                               max_pages=source.max_pages, source_scan_id=source.id,
                               discovery_source=source.discovery_source))
    run_content_scan_task.delay(scan.id)
    return scan


def start_quarterly(db: Session, customer: CustomerWebsite, user_id: str) -> LaunchScan:
    """Fase 4 (ronde = kwartaal van vandaag); vraagt een fase-3 scan en een nulmeting."""
    from app.worker.tasks import run_quarterly_scan_task  # voorkom circulaire import

    if latest_content_scan(db, customer.id) is None:
        raise StartBlocked("no_phase3", MESSAGES["no_phase3"])
    nulmeting = latest_completed_scan(db, customer.id, 1)
    if nulmeting is None:
        raise StartBlocked("no_phase1", MESSAGES["no_phase1"])
    _ensure_idle(db, customer.id)
    base_url = _safe_url(customer.base_url or nulmeting.base_url)

    now = _now()
    scan = _save(db, _new_scan(customer.id, user_id, phase=4, base_url=base_url,
                               max_pages=nulmeting.max_pages, period=period_of(now)))
    run_quarterly_scan_task.delay(scan.id)
    return scan


__all__ = [
    "MESSAGES",
    "normalize_base_url",
    "start_content",
    "start_geo",
    "start_nulmeting",
    "start_quarterly",
]
