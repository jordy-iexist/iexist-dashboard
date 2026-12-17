"""Posities › zoekwoorden beheren en voorstellen, per klant. Klanten zijn team-globaal.

Alle routes zijn gewone `def`'s (threadpool). 404 bij een onbekende klant of een onbekend zoekwoord.

- `GET  /api/customers/{id}/positions/keywords` → `KeywordsOut`. Leest ProRankTracker live (alleen
  GET) en zet de PRT-zoekwoorden in de lijst (`sync_prt_keywords`); daarna het pakket (`user/quota`).
- `POST …/positions/keywords/preview` → `PreviewOut`: nu → wordt, zonder iets toe te voegen.
- `POST …/positions/keywords` → `AddKeywordsOut`. Bij tracker "prt" moet `approve_prt_terms`
  gelijk zijn aan het aantal nieuwe zoekwoorden, anders 400 (en er gaat niets naar PRT). Met akkoord
  gaan ze direct naar PRT (POST, kost termen; `prt_add_supported`); staat dat uit, dan status
  "pending". DataForSEO en Ahrefs krijgen direct een eerste controle.
- `POST …/positions/keywords/{kid}/retry` (optionele body `{"approve_prt_terms": 1}`) en
  `DELETE …/positions/keywords/{kid}` → `KeywordsOut`. Een mislukt PRT-zoekwoord gaat alleen met
  dat akkoord opnieuw naar PRT (anders 400, zonder aanroep); een wachtend PRT-zoekwoord wordt
  alleen opnieuw gelezen.
- `GET  …/positions/suggestions` → `SuggestionsOut`; `POST …/suggestions/refresh` start de
  Celery-taak (antwoord met state "running"); `POST …/suggestions/dismiss` → "Niet volgen".
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.dependencies import require_user_id
from app.db.models import CustomerWebsite
from app.db.session import get_db
from app.features.rank_tracking.schemas import (
    AddKeywordsIn,
    AddKeywordsOut,
    DismissIn,
    KeywordsIn,
    KeywordsOut,
    PreviewOut,
    RetryIn,
    SuggestionsOut,
)
from app.features.rank_tracking.services import suggestions as suggestion_service
from app.features.rank_tracking.services import tracked
from app.features.rank_tracking.worker import tasks as worker

logger = logging.getLogger(__name__)

router = APIRouter(tags=["rank-tracking"])

BASE = "/api/customers/{customer_id}/positions"
MESSAGES = {
    "customer": "Klant niet gevonden.",
    "keyword": "Dit zoekwoord wordt niet (meer) gevolgd.",
}


def _customer_or_404(db: Session, customer_id: str) -> CustomerWebsite:
    customer = db.get(CustomerWebsite, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail=MESSAGES["customer"])
    return customer


def _request(body: KeywordsIn) -> tracked.Request:
    return tracked.Request(keywords=list(body.keywords), location=body.location, device=body.device,
                           tracker=body.tracker, suggestion_ids=list(body.suggestion_ids))


def _synced_list(db: Session, customer: CustomerWebsite) -> dict:
    tracked.read_and_sync(db, customer)
    db.commit()
    return tracked.keywords_payload(db, customer.id, quota=tracked.prt_quota())


@router.get(f"{BASE}/keywords", response_model=KeywordsOut)
def get_keywords(customer_id: str, user_id: str = Depends(require_user_id), db: Session = Depends(get_db)):
    customer = _customer_or_404(db, customer_id)
    return _synced_list(db, customer)


@router.post(f"{BASE}/keywords/preview", response_model=PreviewOut)
def preview_keywords(customer_id: str, body: KeywordsIn, user_id: str = Depends(require_user_id),
                     db: Session = Depends(get_db)):
    customer = _customer_or_404(db, customer_id)
    tracked.read_and_sync(db, customer)
    db.commit()
    try:
        return tracked.preview_payload(db, customer_id, _request(body), tracked.prt_quota())
    except tracked.TrackingError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc


@router.post(f"{BASE}/keywords", response_model=AddKeywordsOut)
def add_keywords(customer_id: str, body: AddKeywordsIn, user_id: str = Depends(require_user_id),
                 db: Session = Depends(get_db)):
    customer = _customer_or_404(db, customer_id)
    request = _request(body)
    # Alleen lezen uit PRT (GET); zonder het juiste akkoord stopt `add_keywords` met een 400 vóór
    # elke schrijvende aanroep.
    read = tracked.read_and_sync(db, customer)
    db.commit()
    quota = tracked.prt_quota() if body.tracker == "prt" else None
    try:
        result = tracked.add_keywords(db, customer_id, request, approve_prt_terms=body.approve_prt_terms,
                                      user_id=user_id, quota=quota, prt_read=read)
    except tracked.TrackingError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=exc.message) from exc
    db.commit()
    if result.check_ids:
        schedule = worker.schedule_dataforseo_check if body.tracker == "dataforseo" else worker.schedule_ahrefs_check
        schedule(customer_id, result.check_ids)
    payload = tracked.keywords_payload(db, customer_id, quota=quota if quota is not None else tracked.prt_quota())
    return AddKeywordsOut(added=result.added, skipped=result.skipped, failed=result.failed, list_=payload)


@router.post(f"{BASE}/keywords/{{keyword_id}}/retry", response_model=KeywordsOut)
def retry_keyword(customer_id: str, keyword_id: str, body: RetryIn | None = None,
                  user_id: str = Depends(require_user_id), db: Session = Depends(get_db)):
    customer = _customer_or_404(db, customer_id)
    row = tracked.get_row(db, customer_id, keyword_id)
    if row is None:
        raise HTTPException(status_code=404, detail=MESSAGES["keyword"])
    if tracked.needs_prt_approval(row):
        approve = body.approve_prt_terms if body is not None else None
        if approve != 1:
            raise HTTPException(status_code=400, detail="Geef akkoord voor 1 term in ProRankTracker om het "
                                                        "opnieuw te proberen.")
        read = tracked.read_and_sync(db, customer)
        db.commit()
        row = tracked.get_row(db, customer_id, keyword_id)
        if row is not None and tracked.needs_prt_approval(row):
            try:
                tracked.retry_prt(db, customer, row, approve_prt_terms=approve, user_id=user_id,
                                  quota=tracked.prt_quota(), prt_read=read)
            except tracked.TrackingError as exc:
                db.rollback()
                raise HTTPException(status_code=400, detail=exc.message) from exc
            db.commit()
        return tracked.keywords_payload(db, customer_id, quota=tracked.prt_quota())
    if tracked.retry(row):
        db.commit()
        schedule = worker.schedule_dataforseo_check if row.tracker == "dataforseo" else worker.schedule_ahrefs_check
        schedule(customer_id, [row.id])
    # PRT: opnieuw kijken of het zoekwoord er intussen in staat (alleen GET).
    return _synced_list(db, customer)


@router.delete(f"{BASE}/keywords/{{keyword_id}}", response_model=KeywordsOut)
def delete_keyword(customer_id: str, keyword_id: str, user_id: str = Depends(require_user_id),
                   db: Session = Depends(get_db)):
    _customer_or_404(db, customer_id)
    row = tracked.get_row(db, customer_id, keyword_id)
    if row is None:
        raise HTTPException(status_code=404, detail=MESSAGES["keyword"])
    tracked.remove(row)
    db.commit()
    # Geen nieuwe sync: een PRT-zoekwoord zou anders meteen terugkomen.
    return tracked.keywords_payload(db, customer_id, quota=tracked.prt_quota())


@router.get(f"{BASE}/suggestions", response_model=SuggestionsOut)
def get_suggestions(customer_id: str, user_id: str = Depends(require_user_id), db: Session = Depends(get_db)):
    _customer_or_404(db, customer_id)
    return suggestion_service.suggestions_payload(db, customer_id)


@router.post(f"{BASE}/suggestions/refresh", response_model=SuggestionsOut)
def refresh_suggestions(customer_id: str, user_id: str = Depends(require_user_id), db: Session = Depends(get_db)):
    _customer_or_404(db, customer_id)
    started = suggestion_service.start_run(db, customer_id)
    db.commit()
    if started:
        try:
            worker.run_keyword_suggestions_task.delay(customer_id)
        except Exception as exc:  # noqa: BLE001 - bijv. Redis niet bereikbaar
            logger.warning("Voorstellen: taak voor klant %s niet gestart (%s)", customer_id, type(exc).__name__)
            suggestion_service.fail_run(db, customer_id, suggestion_service.MESSAGES["no_queue"])
            db.commit()
    return suggestion_service.suggestions_payload(db, customer_id)


@router.post(f"{BASE}/suggestions/dismiss", response_model=SuggestionsOut)
def dismiss_suggestions(customer_id: str, body: DismissIn, user_id: str = Depends(require_user_id),
                        db: Session = Depends(get_db)):
    _customer_or_404(db, customer_id)
    suggestion_service.dismiss(db, customer_id, body.ids)
    db.commit()
    return suggestion_service.suggestions_payload(db, customer_id)
