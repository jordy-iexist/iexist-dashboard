"""Celery-taak: AI-beoordeling per pagina in de nulmeting (fase 1, "ronde 7" van de scanlijst).

De gebruiker kiest zelf pagina's van een voltooide nulmeting (hooguit `MAX_PAGES`) en start de
beoordeling; nooit automatisch bij een scan. Per pagina haalt de taak de hoofdtekst op en doet
één Claude-aanroep (`services/ai_review.py`); het resultaat komt in `facts["ai_review"]`. Aan het
eind vervangt hij de actiepunten van `rules_ai_review.TYPES`, alleen voor de pagina's van deze run.

Opzet zoals de browsercontrole (`worker/browser_check.py`)
    In stukken van `CHUNK` pagina's; elk stuk slaat na elke pagina de voortgang op en plant het
    volgende stuk in. De wachtrij is `default`: korte Claude-aanroepen, niet achter lange scans.

Stand in `launch_scans.ai_review`
    {status, done, total, failed_pages, started_at, finished_at, error} — dat is wat het scherm
    krijgt (`public_state`). Intern: `run_id` (welke run de stand bezit), `progress_at` (voor
    "vastgelopen na een uur"), `fail_streak` (mislukte pagina's op rij), `page_ids` (de gekozen
    pagina's in volgorde) en `usage` (opgeteld tokenverbruik).

Vervangen per pagina
    Alleen pagina's die in deze run een geslaagde beoordeling kregen: hun punten van de drie types
    worden vervangen (status en Monday-koppeling blijven zoals bij de browsercontrole). Een pagina
    die in deze run mislukte, houdt haar punten van een eerdere beoordeling; pagina's buiten de run
    blijven onaangeroerd.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Callable, Iterable

from celery.exceptions import SoftTimeLimitExceeded
from celery.utils.log import get_task_logger
from sqlalchemy.orm import Session, load_only

from app.db.models import LaunchScan, LaunchScanIssue, LaunchScanPage
from app.db.session import SessionLocal
from app.features.launch_checklist.services.issues import apply_value_boost  # vóór rules_ai_review (kringverwijzing)
from app.features.launch_checklist.services import rules_ai_review
from app.features.launch_checklist.services.ai_review import MSG_NO_KEY, ReviewOutcome, failed_result, review_page
from app.features.launch_checklist.services.issue_state import replace_issues
from app.features.launch_checklist.services.stats import build_summary_stats
from app.features.launch_checklist.worker.browser_check import ACTIVE, _iso, _now, is_active, public_state
from app.services.anthropic import client as claude
from app.worker.celery_app import celery_app

logger = get_task_logger(__name__)

TASK_NAME = "app.worker.tasks.run_ai_review_task"
MAX_PAGES = 50
# Pagina's per taak. Per pagina hooguit ±20 s ophalen en 2 × 120 s Claude (één herkansing): een stuk
# van drie blijft ruim binnen de tijdslimiet (1500 s).
CHUNK = 3
MAX_FAILURES_IN_ROW = 5
_USAGE_KEYS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")

MSG_STREAK = (
    "{count} pagina's op rij konden niet worden beoordeeld (laatste: {error}). "
    "De beoordeling is gestopt; wat al beoordeeld is, blijft staan."
)
MSG_TIMEOUT = "De AI-beoordeling duurde te lang en is afgebroken; wat al beoordeeld is, blijft staan."
MSG_QUEUE = "De AI-beoordeling kon niet worden ingepland."
MSG_PAGE_GONE = "De pagina staat niet meer in de scan."

MSG_NO_PAGES = "Kies minstens één pagina om te beoordelen."
MSG_TOO_MANY = f"Kies hooguit {MAX_PAGES} pagina's per keer."
MSG_INVALID = (
    "Niet alle gekozen pagina's horen bij deze scan of zijn HTML-pagina's met status 200 "
    "({count} ongeldig)."
)

Enqueue = Callable[[str, int, str], None]
Review = Callable[..., ReviewOutcome]

__all__ = [
    "MAX_FAILURES_IN_ROW",
    "MAX_PAGES",
    "default_enqueue",
    "is_active",
    "is_reviewable",
    "prepare_ai_review",
    "public_state",
    "run_ai_review",
    "run_ai_review_task",
    "selection_error",
    "start_ai_review",
]


# --- keuze en start ----------------------------------------------------------------


def is_reviewable(page: Any) -> bool:
    """HTML-pagina met status 200 (zonder redirect: dan is de eerste status niet 200)."""
    return page.status_code == 200 and "html" in (page.content_type or "").lower()


def _unique(page_ids: Iterable[Any]) -> list[str]:
    return list(dict.fromkeys(str(pid).strip() for pid in page_ids if str(pid or "").strip()))


def selection_error(db: Session, scan_id: str, page_ids: list[Any]) -> str | None:
    """Melding als de keuze niet kan (geen, te veel of ongeldige pagina's); None als hij goed is."""
    ids = _unique(page_ids or [])
    if not ids:
        return MSG_NO_PAGES
    if len(ids) > MAX_PAGES:
        return MSG_TOO_MANY
    pages = (
        db.query(LaunchScanPage)
        .options(load_only(LaunchScanPage.id, LaunchScanPage.status_code, LaunchScanPage.content_type))
        .filter(LaunchScanPage.scan_id == scan_id, LaunchScanPage.id.in_(ids))
        .all()
    )
    valid = {p.id for p in pages if is_reviewable(p)}
    invalid = len([pid for pid in ids if pid not in valid])
    return MSG_INVALID.format(count=invalid) if invalid else None


def prepare_ai_review(db: Session, scan: LaunchScan, page_ids: list[Any], *, now: datetime | None = None) -> dict[str, Any]:
    """Zet de beoordeling op 'pending' met de gekozen pagina's en commit. Controleer de keuze eerst
    met `selection_error`."""
    now = now or _now()
    ids = _unique(page_ids)[:MAX_PAGES]
    state = {
        "status": "pending",
        "done": 0,
        "total": len(ids),
        "failed_pages": 0,
        "started_at": None,
        "finished_at": None,
        "error": None,
        "run_id": str(uuid.uuid4()),
        "progress_at": _iso(now),
        "fail_streak": 0,
        "page_ids": ids,
        "usage": {},
    }
    scan.ai_review = state
    db.commit()
    return state


def default_enqueue(scan_id: str, offset: int, run_id: str) -> None:
    run_ai_review_task.apply_async(args=[scan_id], kwargs={"offset": offset, "run_id": run_id})


def start_ai_review(
    db: Session, scan: LaunchScan, page_ids: list[Any], *, enqueue: Enqueue | None = None,
) -> dict[str, Any]:
    """Klaarzetten en inplannen. Lukt het inplannen niet, dan staat de beoordeling op 'failed'."""
    state = prepare_ai_review(db, scan, page_ids)
    try:
        (enqueue or default_enqueue)(scan.id, 0, state["run_id"])
    except Exception as exc:
        logger.warning("AI-beoordeling voor scan %s niet ingepland: %s", scan.id, exc)
        state = {**state, "status": "failed", "error": MSG_QUEUE, "finished_at": _iso(_now())}
        scan.ai_review = state
        db.commit()
    return state


# --- de taak ------------------------------------------------------------------------


def _read_state(db: Session, scan_id: str, run_id: str | None) -> tuple[LaunchScan | None, dict[str, Any] | None]:
    """Scan en stand, of (scan, None) als deze run niet (meer) aan de beurt is."""
    scan = db.get(LaunchScan, scan_id)
    if scan is None or scan.phase != 1 or scan.status != "completed":
        return scan, None
    state = scan.ai_review
    if not isinstance(state, dict) or state.get("status") not in ACTIVE:
        return scan, None
    if run_id is not None and state.get("run_id") != run_id:
        return scan, None
    return scan, dict(state)


def _write_state(scan: LaunchScan, state: dict[str, Any], now: datetime) -> None:
    scan.ai_review = {**state, "progress_at": _iso(now)}


def _fail(scan_id: str, run_id: str | None, error: str) -> str:
    with SessionLocal() as db:
        scan, state = _read_state(db, scan_id, run_id)
        if state is not None:
            now = _now()
            _write_state(scan, {**state, "status": "failed", "error": error, "finished_at": _iso(now)}, now)
            db.commit()
    return "failed"


def _add_usage(total: Any, usage: dict[str, int]) -> dict[str, int]:
    out = {k: int(v) for k, v in (total or {}).items() if isinstance(v, int)} if isinstance(total, dict) else {}
    for key in _USAGE_KEYS:
        if isinstance(usage.get(key), int):
            out[key] = out.get(key, 0) + usage[key]
    return out


def _save_page(scan_id: str, run_id: str | None, page_id: str, outcome: ReviewOutcome) -> dict[str, Any] | None:
    """`facts["ai_review"]` en de voortgang in één transactie; None als deze run niet meer aan de beurt is."""
    with SessionLocal() as db:
        scan, state = _read_state(db, scan_id, run_id)
        if state is None:
            return None
        page = db.get(LaunchScanPage, page_id)
        if page is not None and page.scan_id == scan_id:
            page.facts = {**(page.facts if isinstance(page.facts, dict) else {}), "ai_review": outcome.result}
        state["done"] = int(state.get("done") or 0) + 1
        state["failed_pages"] = int(state.get("failed_pages") or 0) + (1 if outcome.failed else 0)
        if not outcome.failed:
            state["fail_streak"] = 0
        elif outcome.in_streak:
            state["fail_streak"] = int(state.get("fail_streak") or 0) + 1
        state["usage"] = _add_usage(state.get("usage"), outcome.usage)
        _write_state(scan, state, _now())
        db.commit()
        return state


def _begin(scan_id: str, run_id: str | None, offset: int) -> bool:
    """Stand op 'running'; bij het eerste stuk de tellers op nul."""
    with SessionLocal() as db:
        scan, state = _read_state(db, scan_id, run_id)
        if state is None:
            return False
        now = _now()
        state["status"] = "running"
        state["done"] = min(int(state.get("done") or 0), offset)
        if offset == 0:
            state.update(done=0, failed_pages=0, fail_streak=0, started_at=_iso(now), finished_at=None,
                         error=None, usage={})
        _write_state(scan, state, now)
        db.commit()
        return True


def _review_of(page: LaunchScanPage) -> dict[str, Any] | None:
    value = page.facts.get("ai_review") if isinstance(page.facts, dict) else None
    return value if isinstance(value, dict) else None


def _finish(scan_id: str, run_id: str | None, *, status: str = "completed", error: str | None = None) -> str:
    """Actiepunten vervangen voor de pagina's die in deze run slaagden, kerncijfers bijwerken, stand
    op `status` ('completed', of 'failed' na te veel mislukkingen op rij)."""
    with SessionLocal() as db:
        scan, state = _read_state(db, scan_id, run_id)
        if state is None:
            return "stopped"
        now = _now()
        processed = set((state.get("page_ids") or [])[: int(state.get("done") or 0)])
        pages = db.query(LaunchScanPage).filter(LaunchScanPage.scan_id == scan_id).all()
        reviewed = [
            p for p in pages
            if p.id in processed and (_review_of(p) or {}).get("status") == "ok"
        ]
        reviewed_ids = {p.id for p in reviewed}
        types = set(rules_ai_review.TYPES)
        new_issues = [i for i in rules_ai_review.generate_ai_review_issues(reviewed) if i.get("issue_type") in types]
        # Zoals `generate_issues`: pagina's met waarde krijgen een hogere prioriteit.
        apply_value_boost(new_issues, pages)
        counts = replace_issues(db, scan, types, new_issues, now, page_ids=reviewed_ids)
        # Kerncijfers zoals de nulmeting ze maakt: alle actiepunten van de scan, met de nieuwe van
        # deze run in plaats van de oude op dezelfde pagina's.
        others = [
            {"issue_type": t, "severity": s, "category": c}
            for t, s, c, pid in db.query(
                LaunchScanIssue.issue_type, LaunchScanIssue.severity, LaunchScanIssue.category, LaunchScanIssue.page_id,
            ).filter(LaunchScanIssue.scan_id == scan_id)
            if not (t in types and pid in reviewed_ids)
        ]
        stats = build_summary_stats(pages, others + new_issues)
        scan.summary_stats = {**(scan.summary_stats if isinstance(scan.summary_stats, dict) else {}), **stats}
        scan.updated_at = now
        _write_state(scan, {**state, "status": status, "finished_at": _iso(now), "error": error}, now)
        db.commit()
    logger.info("AI-beoordeling van scan %s: %s (%s), tokens %s", scan_id, status, counts, state.get("usage"))
    return status


def run_ai_review(
    scan_id: str,
    offset: int = 0,
    run_id: str | None = None,
    *,
    review: Review = review_page,
    enqueue: Enqueue | None = None,
) -> str:
    """Eén stuk van de beoordeling. Geeft "stopped", "next", "completed" of "failed" (voor tests en logs)."""
    offset = max(0, int(offset or 0))
    with SessionLocal() as db:
        scan, state = _read_state(db, scan_id, run_id)
        if state is None:
            logger.info("AI-beoordeling voor scan %s niet (meer) aan de beurt.", scan_id)
            return "stopped"
        run_id = run_id or state.get("run_id")
        page_ids = [str(pid) for pid in state.get("page_ids") or []]
        chunk_ids = page_ids[offset:offset + CHUNK]
        rows = (
            db.query(LaunchScanPage)
            .options(load_only(LaunchScanPage.id, LaunchScanPage.url, LaunchScanPage.lang))
            .filter(LaunchScanPage.scan_id == scan_id, LaunchScanPage.id.in_(chunk_ids or [""]))
            .all()
        )
        targets = {p.id: (p.url, p.lang) for p in rows}
    if not claude.is_configured():
        return _fail(scan_id, run_id, MSG_NO_KEY)
    if not _begin(scan_id, run_id, offset):
        return "stopped"

    try:
        for page_id in chunk_ids:
            target = targets.get(page_id)
            if target is None:
                outcome = ReviewOutcome(failed_result(MSG_PAGE_GONE), failed=True)
            else:
                outcome = review(target[0], lang=target[1])
            if outcome.fatal:
                return _fail(scan_id, run_id, outcome.result.get("error") or MSG_NO_KEY)
            state = _save_page(scan_id, run_id, page_id, outcome)
            if state is None:
                return "stopped"
            if state["fail_streak"] >= MAX_FAILURES_IN_ROW:
                return _finish(scan_id, run_id, status="failed", error=MSG_STREAK.format(
                    count=state["fail_streak"], error=outcome.result.get("error")))

        next_offset = offset + len(chunk_ids)
        if next_offset < len(page_ids):
            try:
                (enqueue or default_enqueue)(scan_id, next_offset, run_id)
            except Exception as exc:
                logger.warning("Volgend stuk van de AI-beoordeling (scan %s) niet ingepland: %s", scan_id, exc)
                return _finish(scan_id, run_id, status="failed", error=MSG_QUEUE)
            return "next"
        return _finish(scan_id, run_id)
    except SoftTimeLimitExceeded:
        return _fail(scan_id, run_id, MSG_TIMEOUT)
    except Exception as exc:
        logger.exception("AI-beoordeling voor scan %s mislukt", scan_id)
        return _fail(scan_id, run_id, f"De AI-beoordeling is mislukt: {str(exc)[:300]}")


@celery_app.task(bind=True, name=TASK_NAME)
def run_ai_review_task(self, scan_id: str, offset: int = 0, run_id: str | None = None) -> str:
    return run_ai_review(scan_id, offset, run_id)
