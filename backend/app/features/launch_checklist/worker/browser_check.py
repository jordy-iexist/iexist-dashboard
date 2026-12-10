"""Celery-taak: browsercontrole na de nulmeting (fase 1, "ronde 6" van de scanlijst).

Na een voltooide nulmeting laadt deze taak elke indexeerbare HTML-pagina van de scan in Chromium
(mobiel, `services/browser_render.py`) en zet het resultaat per pagina in `facts["rendered"]`.
Aan het eind vervangt hij de actiepunten van de browsercontrole (`rules_rendered.TYPES`).

In stukken
    Elke aanroep doet `settings.launch_scan_browser_chunk` pagina's (vaste volgorde, zie
    `selected_pages`), slaat de voortgang op en plant zichzelf opnieuw in voor het volgende stuk.
    Zo blijft elk stuk ruim binnen de tijdslimiet, lopen andere scans ertussendoor, en kost een
    herstart van de worker hooguit één stuk (`task_acks_late`: de taak komt dan terug).

Stand in `launch_scans.browser_check`
    {status, done, total, failed_pages, started_at, finished_at, error} — dat is wat het scherm
    krijgt (`public_state`). Intern staan er nog drie sleutels bij: `run_id` (welke run de stand
    bezit: een nieuwe start maakt een oude keten onschadelijk), `progress_at` (laatste voortgang,
    voor "vastgelopen na een uur") en `fail_streak` (mislukte pagina's op rij, over de stukken heen).
"""
from __future__ import annotations

import uuid
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from celery.exceptions import SoftTimeLimitExceeded
from celery.utils.log import get_task_logger
from sqlalchemy.orm import Session, load_only

from app.core.config import settings
from app.db.models import LaunchScan, LaunchScanIssue, LaunchScanPage
from app.db.session import SessionLocal
from app.features.launch_checklist.services.issues import (  # vóór rules_rendered (kringverwijzing)
    apply_value_boost,
    drop_superseded,
    superseded_pairs,
)
from app.features.launch_checklist.services import rules_rendered
from app.features.launch_checklist.services.browser_render import RenderSession, failure_result
from app.features.launch_checklist.services.discovery import url_key
from app.features.launch_checklist.services.issue_state import remove_superseded, replace_issues
from app.features.launch_checklist.services.scan_recovery import as_utc
from app.features.launch_checklist.services.stats import build_summary_stats
from app.worker.celery_app import celery_app

logger = get_task_logger(__name__)

TASK_NAME = "app.worker.tasks.run_browser_check_task"
ACTIVE = {"pending", "running"}
PUBLIC_KEYS = ("status", "done", "total", "failed_pages", "started_at", "finished_at", "error")
# Zo lang mag een lopende controle zonder voortgang zijn voordat hij opnieuw gestart mag worden.
STALE_AFTER = timedelta(hours=1)
MAX_FAILURES_IN_ROW = 10

MSG_STREAK = (
    "{count} pagina's op rij konden niet in de browser worden geladen (laatste: {error}). "
    "De controle is gestopt; wat al gemeten is, blijft staan."
)
MSG_TIMEOUT = "De browsercontrole duurde te lang en is afgebroken; wat al gemeten is, blijft staan."
MSG_QUEUE = "De browsercontrole kon niet worden ingepland."

Enqueue = Callable[[str, int, str], None]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.isoformat()


# --- stand --------------------------------------------------------------------


def public_state(state: Any) -> dict[str, Any] | None:
    """De stand zoals het scherm hem krijgt (zonder de interne sleutels); None voor oude scans."""
    if not isinstance(state, dict):
        return None
    return {key: state.get(key) for key in PUBLIC_KEYS}


def is_active(state: Any, *, now: datetime | None = None) -> bool:
    """Loopt de controle nog? 'pending'/'running' zonder voortgang sinds STALE_AFTER geldt als vastgelopen."""
    if not isinstance(state, dict) or state.get("status") not in ACTIVE:
        return False
    stamp = state.get("progress_at") or state.get("started_at")
    try:
        last = as_utc(datetime.fromisoformat(stamp)) if stamp else None
    except (TypeError, ValueError):
        last = None
    if last is None:
        return False
    return (now or _now()) - last < STALE_AFTER


def selected_pages(pages: list[Any], base_url: str, limit: int) -> list[Any]:
    """Pagina's voor de browser: indexeerbaar, HTML, status 200, geen redirect; vaste volgorde.

    Homepage eerst, dan ondiepe (belangrijkere) pagina's, dan op URL: zo valt bij het maximum het
    minst belangrijke weg, en geeft elk stuk na een herstart dezelfde pagina's.
    """
    candidates = [
        p for p in pages
        if p.indexable is True and p.status_code == 200 and not p.redirect_chain
        and "html" in (p.content_type or "").lower()
    ]
    home_key = url_key(base_url.rstrip("/") + "/")
    candidates.sort(key=lambda p: (url_key(p.url) != home_key, p.path.count("/"), len(p.path), p.url, p.id))
    return candidates[:max(0, limit)]


def _load_pages(db: Session, scan_id: str) -> list[LaunchScanPage]:
    return (
        db.query(LaunchScanPage)
        .options(load_only(
            LaunchScanPage.id, LaunchScanPage.url, LaunchScanPage.path, LaunchScanPage.status_code,
            LaunchScanPage.indexable, LaunchScanPage.redirect_chain, LaunchScanPage.content_type,
        ))
        .filter(LaunchScanPage.scan_id == scan_id)
        .all()
    )


def prepare_browser_check(db: Session, scan: LaunchScan, *, now: datetime | None = None) -> dict[str, Any]:
    """Zet de controle klaar en commit: 'pending' met `total`, of 'skipped' als hij uit staat of
    er geen pagina's zijn. Geeft de (interne) stand; bij 'pending' hoort er een taak bij met `run_id`."""
    now = now or _now()
    if not settings.launch_scan_browser_check_enabled:
        status, total = "skipped", 0
    else:
        pages = selected_pages(_load_pages(db, scan.id), scan.base_url, settings.launch_scan_browser_max_pages)
        total = len(pages)
        status = "pending" if total else "skipped"
    state = {
        "status": status,
        "done": 0,
        "total": total,
        "failed_pages": 0,
        "started_at": None,
        "finished_at": _iso(now) if status == "skipped" else None,
        "error": None,
        "run_id": str(uuid.uuid4()),
        "progress_at": _iso(now),
        "fail_streak": 0,
    }
    scan.browser_check = state
    db.commit()
    return state


def default_enqueue(scan_id: str, offset: int, run_id: str) -> None:
    run_browser_check_task.apply_async(args=[scan_id], kwargs={"offset": offset, "run_id": run_id})


def start_browser_check(db: Session, scan: LaunchScan, *, enqueue: Enqueue | None = None) -> dict[str, Any]:
    """Klaarzetten en inplannen. Lukt het inplannen niet, dan staat de controle op 'failed'."""
    state = prepare_browser_check(db, scan)
    if state["status"] != "pending":
        return state
    try:
        (enqueue or default_enqueue)(scan.id, 0, state["run_id"])
    except Exception as exc:
        logger.warning("Browsercontrole voor scan %s niet ingepland: %s", scan.id, exc)
        state = {**state, "status": "failed", "error": MSG_QUEUE, "finished_at": _iso(_now())}
        scan.browser_check = state
        db.commit()
    return state


def queue_after_nulmeting(scan_id: str) -> None:
    """Aanroep vanuit de nulmeting, nadat de scan als voltooid is opgeslagen. Gooit nooit een fout."""
    try:
        with SessionLocal() as db:
            scan = db.get(LaunchScan, scan_id)
            if scan is None or scan.status != "completed":
                return
            state = start_browser_check(db, scan)
            logger.info("Browsercontrole voor scan %s: %s (%s pagina's).", scan_id, state["status"], state["total"])
    except Exception as exc:
        logger.warning("Browsercontrole na scan %s niet gestart: %s", scan_id, exc)


# --- de taak ------------------------------------------------------------------


def _read_state(db: Session, scan_id: str, run_id: str | None) -> tuple[LaunchScan | None, dict[str, Any] | None]:
    """Scan en stand, of (scan, None) als deze run niet (meer) aan de beurt is."""
    scan = db.get(LaunchScan, scan_id)
    if scan is None or scan.phase != 1 or scan.status != "completed":
        return scan, None
    state = scan.browser_check
    if not isinstance(state, dict) or state.get("status") not in ACTIVE:
        return scan, None
    if run_id is not None and state.get("run_id") != run_id:
        return scan, None
    return scan, dict(state)


def _write_state(db: Session, scan: LaunchScan, state: dict[str, Any], now: datetime) -> None:
    scan.browser_check = {**state, "progress_at": _iso(now)}


def _fail(scan_id: str, run_id: str | None, error: str) -> str:
    with SessionLocal() as db:
        scan, state = _read_state(db, scan_id, run_id)
        if state is not None:
            now = _now()
            _write_state(db, scan, {**state, "status": "failed", "error": error, "finished_at": _iso(now)}, now)
            db.commit()
    return "failed"


def _save_page(scan_id: str, run_id: str | None, page_id: str, result: dict[str, Any], *, failed: bool) -> dict[str, Any] | None:
    """`facts["rendered"]` en de voortgang in één transactie; None als deze run niet meer aan de beurt is."""
    with SessionLocal() as db:
        scan, state = _read_state(db, scan_id, run_id)
        if state is None:
            return None
        page = db.get(LaunchScanPage, page_id)
        if page is not None:
            page.facts = {**(page.facts if isinstance(page.facts, dict) else {}), "rendered": result}
        state["done"] = int(state.get("done") or 0) + 1
        state["failed_pages"] = int(state.get("failed_pages") or 0) + (1 if failed else 0)
        state["fail_streak"] = int(state.get("fail_streak") or 0) + 1 if failed else 0
        _write_state(db, scan, state, _now())
        db.commit()
        return state


def _begin(scan_id: str, run_id: str | None, offset: int, selection_ids: set[str]) -> bool:
    """Stand op 'running'. Bij het eerste stuk: tellers op nul, en een oud `rendered` weg bij pagina's
    die nu buiten de selectie vallen (opnieuw starten overschrijft de rest)."""
    with SessionLocal() as db:
        scan, state = _read_state(db, scan_id, run_id)
        if state is None:
            return False
        now = _now()
        state["status"] = "running"
        state["done"] = min(int(state.get("done") or 0), offset)
        if offset == 0:
            state.update(done=0, failed_pages=0, fail_streak=0, started_at=_iso(now), finished_at=None, error=None)
            for page in db.query(LaunchScanPage).filter(LaunchScanPage.scan_id == scan_id):
                if page.id not in selection_ids and isinstance(page.facts, dict) and "rendered" in page.facts:
                    page.facts = {k: v for k, v in page.facts.items() if k != "rendered"}
        _write_state(db, scan, state, now)
        db.commit()
        return True


def _finish(scan_id: str, run_id: str | None) -> str:
    """Actiepunten van de browsercontrole vervangen, kerncijfers bijwerken, stand op 'completed'."""
    with SessionLocal() as db:
        scan, state = _read_state(db, scan_id, run_id)
        if state is None:
            return "stopped"
        now = _now()
        pages = db.query(LaunchScanPage).filter(LaunchScanPage.scan_id == scan_id).all()
        types = set(rules_rendered.TYPES)
        # Zoals `generate_issues`: specifiekere punten laten algemenere vervallen, waardevolle
        # pagina's krijgen een hogere prioriteit (`generate_rendered_issues` doet dat zelf niet).
        new_issues = drop_superseded(
            [i for i in rules_rendered.generate_rendered_issues(pages) if i.get("issue_type") in types])
        apply_value_boost(new_issues, pages)
        counts = replace_issues(db, scan, types, new_issues, now)
        # Algemenere punten van de nulmeting die nu vervallen (bijv. psi_tap_targets door
        # mobile_tap_targets); alleen punten zonder triage.
        counts["superseded"] = remove_superseded(
            db, scan, {(url, t) for url, t in superseded_pairs(new_issues) if t not in types})
        # Kerncijfers zoals de nulmeting ze maakt: alle actiepunten van de scan, met de nieuwe van
        # de browsercontrole in plaats van de oude.
        others = [
            {"issue_type": t, "severity": s, "category": c}
            for t, s, c in db.query(LaunchScanIssue.issue_type, LaunchScanIssue.severity, LaunchScanIssue.category)
            .filter(LaunchScanIssue.scan_id == scan_id)
            if t not in types
        ]
        stats = build_summary_stats(pages, others + new_issues)
        scan.summary_stats = {**(scan.summary_stats if isinstance(scan.summary_stats, dict) else {}), **stats}
        scan.updated_at = now
        _write_state(db, scan, {**state, "status": "completed", "finished_at": _iso(now), "error": None}, now)
        db.commit()
    logger.info("Browsercontrole van scan %s klaar: %s", scan_id, counts)
    return "completed"


def run_browser_check(
    scan_id: str,
    offset: int = 0,
    run_id: str | None = None,
    *,
    session_factory: Callable[[], Any] = RenderSession,
    enqueue: Enqueue | None = None,
) -> str:
    """Eén stuk van de controle. Geeft "stopped", "next", "completed" of "failed" (voor tests en logs)."""
    offset = max(0, int(offset or 0))
    with SessionLocal() as db:
        scan, state = _read_state(db, scan_id, run_id)
        if state is None:
            logger.info("Browsercontrole voor scan %s niet (meer) aan de beurt.", scan_id)
            return "stopped"
        run_id = run_id or state.get("run_id")
        selection = [(p.id, p.url) for p in selected_pages(
            _load_pages(db, scan_id), scan.base_url, settings.launch_scan_browser_max_pages)]
    if not _begin(scan_id, run_id, offset, {pid for pid, _ in selection}):
        return "stopped"

    try:
        chunk = selection[offset:offset + settings.launch_scan_browser_chunk]
        if chunk:
            with ExitStack() as stack:
                session = stack.enter_context(session_factory())
                start_error = getattr(session, "start_error", None)
                if start_error:
                    return _fail(scan_id, run_id, start_error)
                for page_id, url in chunk:
                    try:
                        result = session.render(url)
                    except SoftTimeLimitExceeded:
                        raise
                    except Exception as exc:
                        result = failure_result(None, f"Laden mislukt ({type(exc).__name__}).")
                    failed = bool(result.get("error"))
                    state = _save_page(scan_id, run_id, page_id, result, failed=failed)
                    if state is None:
                        return "stopped"
                    if state["fail_streak"] >= MAX_FAILURES_IN_ROW:
                        return _fail(scan_id, run_id, MSG_STREAK.format(
                            count=state["fail_streak"], error=result.get("error")))

        next_offset = offset + len(chunk)
        if next_offset < len(selection):
            try:
                (enqueue or default_enqueue)(scan_id, next_offset, run_id)
            except Exception as exc:
                logger.warning("Volgend stuk van de browsercontrole (scan %s) niet ingepland: %s", scan_id, exc)
                return _fail(scan_id, run_id, MSG_QUEUE)
            return "next"
        return _finish(scan_id, run_id)
    except SoftTimeLimitExceeded:
        return _fail(scan_id, run_id, MSG_TIMEOUT)
    except Exception as exc:
        logger.exception("Browsercontrole voor scan %s mislukt", scan_id)
        return _fail(scan_id, run_id, f"De browsercontrole is mislukt: {str(exc)[:300]}")


@celery_app.task(bind=True, name=TASK_NAME)
def run_browser_check_task(self, scan_id: str, offset: int = 0, run_id: str | None = None) -> str:
    return run_browser_check(scan_id, offset, run_id)
