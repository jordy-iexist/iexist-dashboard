"""Clusters (zoekwoordclusters & kannibalisatie) per klant.

Zelfde prefix `/api/keywords` als de andere keyword-routers, zodat de bestaande frontend-proxy
werkt. Het berekenen gebeurt in de taak `worker/clusters.py`; deze router maakt de rij aan, zet
hem op `pending` en plant de taak in. Alle endpoints geven `ClustersOverview` terug. Klanten zijn
team-globaal: geen eigenaarscontrole.

- `GET  /customers/{cid}/clusters`: altijd 200 (404 alleen bij een onbekende klant). Een run
  zonder levensteken (ouder dan `STALE_RUN_AFTER`) wordt eerst `failed`.
- `POST /customers/{cid}/clusters/start`: geen body. 409 tijdens een run, 503 zonder wachtrij.
  `data`, `resolved` en `tasks` blijven staan; `data` wordt pas vervangen als de nieuwe run slaagt.
- `POST /customers/{cid}/clusters/issues/{key}/resolve`: markeert een probleem uit de laatste run
  als opgelost (idempotent); 404 als de sleutel er niet in staat.
- `POST /customers/{cid}/clusters/issues/{key}/task`: maakt een eigen kaart in de kolom Kans van
  de Werkvoorraad (soort content) en bewaart het kaart-id bij het probleem. Staat de kaart er al,
  dan niets nieuws.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.dependencies import require_user_id
from app.db.models import CustomerKeywordClusters as Row, CustomerWebsite, WorkItem
from app.db.session import get_db
from app.features.keywords.cluster_mappers import resolved_of, tasks_of, to_overview
from app.features.keywords.cluster_schemas import ACTIVE_CLUSTER_STATUSES, ClustersOverview
from app.features.launch_checklist.services.scan_recovery import is_older_than
from app.features.work_queue.services import actions
from app.features.work_queue.services.actions import ActionError
from app.features.work_queue.services.types import KIND_CONTENT, STATUS_KANS, STATUS_REMOVED

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/keywords", tags=["keywords-clusters"])

# De taak heeft een harde limiet van 10 minuten; daarna loopt er zeker niets meer.
STALE_RUN_AFTER = timedelta(minutes=15)

MESSAGES: dict[str, str] = {
    "customer": "Klant niet gevonden.",
    "running": "De clusters worden al berekend. Wacht tot dat klaar is.",
    "not_queued": "Het berekenen van de clusters kon niet worden ingepland: de takenwachtrij is niet "
                  "bereikbaar. Probeer het later opnieuw.",
    "stale": "Het berekenen van de clusters is onderbroken (bijvoorbeeld door een herstart van de server). "
             "Probeer het opnieuw.",
    "issue": "Dit probleem staat niet (meer) in de laatste berekening. Ververs het scherm.",
}

ISSUE_TYPE_LABELS: dict[str, str] = {"cannibalization": "Kannibalisatie", "wrong_page": "Verkeerde pagina"}

IssueKey = Path(..., min_length=1, max_length=64)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _require_customer(db: Session, customer_id: str) -> CustomerWebsite:
    customer = db.get(CustomerWebsite, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail=MESSAGES["customer"])
    return customer


def _find(db: Session, customer_id: str, *, lock: bool = False) -> Row | None:
    return db.get(Row, customer_id, with_for_update=lock)


def _response(db: Session, customer_id: str) -> ClustersOverview:
    db.expire_all()
    return to_overview(_find(db, customer_id))


def recover_stale_run(db: Session, row: Row | None, now: datetime | None = None) -> bool:
    """Zet een actieve run zonder levensteken (ouder dan `STALE_RUN_AFTER`) op `failed`."""
    if row is None or row.status not in ACTIVE_CLUSTER_STATUSES:
        return False
    if not is_older_than(row.updated_at, STALE_RUN_AFTER, now=now):
        return False
    count = db.query(Row).filter(
        Row.customer_website_id == row.customer_website_id, Row.status.in_(ACTIVE_CLUSTER_STATUSES),
    ).update({"status": "failed", "error_message": MESSAGES["stale"], "updated_at": now or _now()},
             synchronize_session=False)
    db.commit()
    db.refresh(row)
    return count == 1


def _to_pending(db: Session, customer_id: str) -> bool:
    """Atomair naar `pending` vanaf een niet-actieve status; `data`, `resolved` en `tasks` blijven."""
    count = db.query(Row).filter(
        Row.customer_website_id == customer_id, Row.status.notin_(ACTIVE_CLUSTER_STATUSES),
    ).update({"status": "pending", "error_message": None, "updated_at": _now()}, synchronize_session=False)
    db.commit()
    return count == 1


def _enqueue(db: Session, customer_id: str) -> None:
    """Plan de taak in; lukt dat niet, dan `failed` met een melding en 503."""
    from app.worker.tasks import run_keyword_clusters_task  # voorkom circulaire import

    try:
        run_keyword_clusters_task.delay(customer_id)
    except Exception as exc:  # noqa: BLE001 - bijv. Redis niet bereikbaar
        logger.exception("Clusters van klant %s niet ingepland", customer_id)
        db.query(Row).filter(Row.customer_website_id == customer_id).update(
            {"status": "failed", "error_message": MESSAGES["not_queued"], "updated_at": _now()},
            synchronize_session=False,
        )
        db.commit()
        raise HTTPException(status_code=503, detail=MESSAGES["not_queued"]) from exc


def _create(db: Session, customer_id: str, user_id: str) -> bool:
    """Maak de rij aan op `pending`; False als die er (intussen) al is."""
    now = _now()
    db.add(Row(customer_website_id=customer_id, status="pending", created_by=user_id, created_at=now,
               updated_at=now))
    try:
        db.commit()
        return True
    except IntegrityError:  # tegelijk aangemaakt: de andere aanvraag won
        db.rollback()
        return False


def _issue(row: Row | None, issue_key: str) -> dict[str, Any]:
    """Het probleem uit de laatste run (`data.issues`); 404 als het er niet in staat."""
    data = row.data if row is not None and isinstance(row.data, dict) else {}
    for issue in data.get("issues") or []:
        if isinstance(issue, dict) and issue.get("key") == issue_key:
            return issue
    raise HTTPException(status_code=404, detail=MESSAGES["issue"])


def task_title(issue: dict[str, Any]) -> str:
    """De titel van het probleem, ingekort tot wat de Werkvoorraad accepteert."""
    title = " ".join(str(issue.get("title") or "").split())
    if not title:
        label = ISSUE_TYPE_LABELS.get(str(issue.get("type")), "Probleem")
        title = f"{label}: “{issue.get('keyword') or ''}”"
    if len(title) > actions.TITLE_MAX:
        title = title[: actions.TITLE_MAX - 1].rstrip() + "…"
    return title


def task_note(issue: dict[str, Any]) -> str:
    """Uitleg, advies (indien aanwezig) en de betrokken URL's, elk op een eigen regel."""
    parts: list[str] = []
    explanation = str(issue.get("explanation") or "").strip()
    if explanation:
        parts.append(explanation)
    advice = str(issue.get("advice") or "").strip()
    if advice:
        parts.append(f"Advies: {advice}")
    urls = [str(u).strip() for u in issue.get("urls") or [] if u and str(u).strip()]
    if urls:
        parts.append("\n".join(urls))
    return "\n\n".join(parts)


def _card_exists(db: Session, card_id: str | None) -> bool:
    if not card_id:
        return False
    card = db.get(WorkItem, card_id)
    return card is not None and card.status != STATUS_REMOVED


# --- endpoints -------------------------------------------------------------------------------


@router.get("/customers/{customer_id}/clusters", response_model=ClustersOverview)
def get_clusters(
    customer_id: str,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """De clusters; licht genoeg om tijdens een run elke paar seconden te pollen."""
    _require_customer(db, customer_id)
    recover_stale_run(db, _find(db, customer_id))
    return _response(db, customer_id)


@router.post("/customers/{customer_id}/clusters/start", response_model=ClustersOverview)
def start_clusters(
    customer_id: str,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Start een run; het vorige resultaat blijft zichtbaar tot de nieuwe klaar is."""
    _require_customer(db, customer_id)
    created = _find(db, customer_id) is None and _create(db, customer_id, user_id)
    if not created:
        row = _find(db, customer_id)
        recover_stale_run(db, row)
        if row is None or row.status in ACTIVE_CLUSTER_STATUSES or not _to_pending(db, customer_id):
            raise HTTPException(status_code=409, detail=MESSAGES["running"])

    _enqueue(db, customer_id)
    return _response(db, customer_id)


@router.post("/customers/{customer_id}/clusters/issues/{issue_key}/resolve", response_model=ClustersOverview)
def resolve_issue(
    customer_id: str,
    issue_key: str = IssueKey,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Markeer een probleem als opgelost; het telt daarna niet meer mee (ook niet na herberekenen,
    zolang het met dezelfde URL's terugkomt)."""
    _require_customer(db, customer_id)
    row = _find(db, customer_id, lock=True)
    _issue(row, issue_key)
    resolved = resolved_of(row)
    if issue_key not in resolved:
        row.resolved = [*resolved, issue_key]  # nieuwe lijst: SQLAlchemy ziet een mutatie van JSON niet
        db.commit()
    else:
        db.rollback()  # lock vrijgeven
    return _response(db, customer_id)


@router.post("/customers/{customer_id}/clusters/issues/{issue_key}/task", response_model=ClustersOverview)
def create_issue_task(
    customer_id: str,
    issue_key: str = IssueKey,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Maak een eigen kaart in de kolom Kans van de Werkvoorraad voor een probleem; bestaat die
    kaart al (in welke kolom ook), dan niets nieuws."""
    _require_customer(db, customer_id)
    row = _find(db, customer_id, lock=True)
    issue = _issue(row, issue_key)
    tasks = tasks_of(row)
    if _card_exists(db, tasks.get(issue_key)):
        db.rollback()  # lock vrijgeven
        return _response(db, customer_id)
    try:
        card = actions.create_task(
            db, user_id=user_id, now=_now(), title=task_title(issue), customer_id=customer_id,
            kind=KIND_CONTENT, note=task_note(issue), status=STATUS_KANS,
        )
        row.tasks = {**tasks, issue_key: card.id}  # nieuwe dict: SQLAlchemy ziet een mutatie van JSON niet
        db.commit()
    except ActionError as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return _response(db, customer_id)
