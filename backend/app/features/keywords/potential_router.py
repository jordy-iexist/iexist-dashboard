"""Zoekwoorden › Omzetpotentieel per klant.

Zelfde prefix `/api/keywords` als de andere keyword-routers, zodat de bestaande frontend-proxy
werkt. Er draait geen taak: elke aanvraag haalt PRT, Search Console en de CTR-curve op (kort in
het geheugen bewaard), leest de bewaarde Ahrefs-stand en de nieuwe-paginakansen, en rekent met de
aannames en eigen doelen/uren uit `customer_keyword_potential` (zie `services/potential_collect.py`).
Klanten zijn team-globaal: geen eigenaarscontrole.

- `GET   /customers/{cid}/potential[?refresh=true]`: altijd 200 (404 bij een onbekende klant).
  Geen rijen (`state = "no_prt"`), geen klantwaarde (`has_value = false`), een bron die niet
  beschikbaar is (`source_states`) en de terugval van de curve zijn meldingen, geen fouten.
  `refresh` haalt de gratis bronnen opnieuw op (PRT, Search Console, curve). Ahrefs wordt alleen
  hier vanzelf opgehaald: als er nog niets is, de stand ouder is dan 30 dagen of het domein/land
  is gewijzigd (kost units; bij een fout blijft de vorige stand staan).
- `POST  /customers/{cid}/potential/ahrefs/refresh`: Ahrefs nu opnieuw ophalen (kost units).
  Geeft het overzicht terug (ook bij een fout: zie `source_states.ahrefs`).
- `PATCH /customers/{cid}/potential/assumptions`: aannames opslaan (fracties 0–1); `null` zet
  terug op de standaard (bij `business_model`: het klantprofiel). Geeft het overzicht terug.
- `PATCH /customers/{cid}/potential/keywords/{keyword_key}`: doel (1–20) en uren (0,5–200);
  `null` zet terug op de regel. Geeft het overzicht terug.
- `POST  /customers/{cid}/potential/work-queue` met body `{mode: "keywords" | "pages"}` (optioneel,
  standaard "keywords"): kaarten in de kolom Kans voor de huidige top 3 zoekwoorden of pagina's
  (soort Content); met al een open kaart met dezelfde titel (ook een kans of voorstel) wordt
  overgeslagen. 422 zonder klantwaarde of zonder potentieel.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.dependencies import require_user_id
from app.db.models import CustomerKeywordPotential as Row
from app.db.models import CustomerKeywordOpportunities, CustomerWebsite, WorkItem
from app.db.session import get_db
from app.features.customers.rankings import keyword_key
from app.features.keywords.potential_mappers import assumptions_of, overrides_of, stored_assumptions, to_overview
from app.features.keywords.potential_schemas import (
    AssumptionsUpdate,
    KeywordPotentialOverview,
    KeywordUpdate,
    PotentialPage,
    PotentialRow,
    WorkQueueRequest,
    WorkQueueResult,
)
from app.features.keywords.services import potential_collect, potential_compute
from app.features.work_queue.services import actions
from app.features.work_queue.services.actions import ActionError
from app.features.work_queue.services.types import ACTIVE_STATUSES, KIND_CONTENT, STATUS_KANS

router = APIRouter(prefix="/api/keywords", tags=["keywords-potential"])

# Bandbreedte van de geschatte waarde in de notitie (en de offerte).
BAND_LOW, BAND_HIGH = 0.7, 1.3

MESSAGES: dict[str, str] = {
    "customer": "Klant niet gevonden.",
    "keyword": "Geef een zoekwoord op.",
    "no_value": "Vul eerst de waarde van een nieuwe klant in bij de aannames: zonder bedrag is er geen "
                "potentieel in euro's.",
    "no_value_webshop": "Vul eerst de gemiddelde orderwaarde in bij de aannames: zonder bedrag is er geen "
                        "potentieel in euro's.",
    "no_rows": "Er zijn geen zoekwoorden met potentieel om in de werkvoorraad te zetten.",
    "no_pages": "Er zijn geen pagina's met potentieel om in de werkvoorraad te zetten.",
}
# Hooguit zoveel zoekwoorden in de notitie van een paginakaart.
NOTE_KEYWORDS_MAX = 25


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _require_customer(db: Session, customer_id: str) -> CustomerWebsite:
    customer = db.get(CustomerWebsite, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail=MESSAGES["customer"])
    return customer


def _find(db: Session, customer_id: str) -> Row | None:
    return db.get(Row, customer_id)


def _overview(db: Session, customer: CustomerWebsite, *, refresh: bool = False, auto_ahrefs: bool = False,
              force_ahrefs: bool = False) -> KeywordPotentialOverview:
    """Het overzicht. `auto_ahrefs`: Ahrefs ophalen als dat nodig is (alleen bij de GET);
    `force_ahrefs`: altijd ophalen (de knop "Ahrefs vernieuwen")."""
    db.expire_all()
    row = _find(db, customer.id)
    fetch = None
    if (force_ahrefs and potential_collect.ahrefs_blocked(customer) is None) \
            or (auto_ahrefs and potential_collect.ahrefs_needs_fetch(row, customer)):
        fetch = (potential_collect.ahrefs_target(customer), potential_collect.ahrefs_country())
    collected = potential_collect.collect(customer, assumptions_of(row).ctr_mode, refresh=refresh,
                                          ahrefs_fetch=fetch)
    if fetch is not None and collected["ahrefs"] is not None:
        _save(db, customer.id, None, **potential_collect.ahrefs_fields(row, *fetch, collected["ahrefs"]))
        db.expire_all()
        row = _find(db, customer.id)
    opportunities = potential_collect.new_page_opportunities(db.get(CustomerKeywordOpportunities, customer.id))
    return to_overview(customer, row, collected["prt"], collected["curve"], gsc=collected["gsc"],
                       opportunities=opportunities, fetched_at=_now())


def _save(db: Session, customer_id: str, user_id: str | None, **fields: Any) -> None:
    """Werk de rij bij (of maak hem aan) met nieuwe waarden. Zonder `user_id` (een Ahrefs-ophaling)
    blijven `updated_at`/`updated_by` van de instellingen staan."""
    now = _now()
    stamp = {"updated_at": now, "updated_by": user_id} if user_id is not None else {}
    row = _find(db, customer_id)
    if row is None:
        db.add(Row(customer_website_id=customer_id, created_at=now, updated_at=now, updated_by=user_id, **fields))
        try:
            db.commit()
            return
        except IntegrityError:  # tegelijk aangemaakt: de andere aanvraag won
            db.rollback()
    db.query(Row).filter(Row.customer_website_id == customer_id).update(
        {**fields, **stamp}, synchronize_session=False,
    )
    db.commit()


# --- tekst voor de werkvoorraad --------------------------------------------------------------


def _thousands(value: float) -> str:
    """Heel getal (half naar boven afgerond) met een punt per duizendtal."""
    whole = int(abs(value) + 0.5) * (-1 if value < 0 else 1)
    return f"{whole:,}".replace(",", ".")


def eur(value: float) -> str:
    """€ in hele euro's met een punt per duizendtal: 6525.4 → "€ 6.525"."""
    return f"€ {_thousands(value)}"


def number(value: float) -> str:
    """Hooguit één decimaal met een komma: 10.0 → "10", 7.5 → "7,5"."""
    text = f"{value:.1f}".replace(".", ",")
    return text[:-2] if text.endswith(",0") else text


def _cut(title: str) -> str:
    if len(title) > actions.TITLE_MAX:
        title = title[: actions.TITLE_MAX - 1].rstrip() + "…"
    return title


def _move(row: PotentialRow) -> str:
    now = str(row.position) if row.position is not None else "–"
    return f"positie {now} → {row.target}"


def task_title(row: PotentialRow) -> str:
    if row.kind == "new_page":
        return _cut(f"Nieuwe pagina: {row.keyword}")
    return _cut(f"Optimaliseren: {row.keyword} ({_move(row)})")


def page_title(page: PotentialPage, rows_by_key: dict[str, PotentialRow]) -> str:
    first = rows_by_key.get(page.keys[0]) if page.keys else None
    keyword = first.keyword if first is not None else page.label
    if page.kind == "new_page":
        return _cut(f"Nieuwe pagina: {keyword}")
    if page.kind == "no_page":
        return _cut(f"Optimaliseren: {keyword} (nog geen pagina)")
    word = "zoekwoord" if page.keyword_count == 1 else "zoekwoorden"
    return _cut(f"Optimaliseren: {page.path or page.label} ({page.keyword_count} {word})")


def _figures(value_eur: float | None, hours: float, per_hour_eur: float | None, visits: int, leads: float,
             business_model: str) -> list[str]:
    value = value_eur or 0.0
    leads_word = "bestellingen" if business_model == "webshop" else "aanvragen"
    per_hour = eur(per_hour_eur) if per_hour_eur is not None else "–"
    return [
        f"Geschatte waarde: {eur(value * BAND_LOW)} – {eur(value * BAND_HIGH)} per maand "
        f"(bandbreedte 70%–130%).",
        f"Uren: {number(hours)}",
        f"€ per uur: {per_hour}",
        f"Extra bezoekers: {_thousands(visits)} per maand, extra {leads_word}: {number(leads)} per maand.",
    ]


def task_note(row: PotentialRow, business_model: str = "leads") -> str:
    return "\n".join([
        *_figures(row.value_eur, row.hours, row.per_hour_eur, row.visits, row.leads, business_model),
        "Uit Zoekwoorden › Omzetpotentieel.",
    ])


def page_note(page: PotentialPage, rows_by_key: dict[str, PotentialRow], business_model: str = "leads") -> str:
    rows = [rows_by_key[key] for key in page.keys if key in rows_by_key]
    listed = [f"{row.keyword} ({_move(row)})" for row in rows[:NOTE_KEYWORDS_MAX]]
    if len(rows) > NOTE_KEYWORDS_MAX:
        listed.append(f"en nog {len(rows) - NOTE_KEYWORDS_MAX}")
    lines = [f"Pagina: {page.url}"] if page.url else []
    lines.append(f"Zoekwoorden: {', '.join(listed)}.")
    return "\n".join([
        *lines,
        *_figures(page.value_eur, page.hours, page.per_hour_eur, page.visits, page.leads, business_model),
        "Uit Zoekwoorden › Omzetpotentieel (per pagina).",
    ])


def _open_card_exists(db: Session, customer_id: str, title: str) -> bool:
    return db.query(WorkItem.id).filter(
        WorkItem.customer_website_id == customer_id,
        WorkItem.status.in_(ACTIVE_STATUSES),
        WorkItem.title == title,
    ).first() is not None


# --- endpoints -------------------------------------------------------------------------------


@router.get("/customers/{customer_id}/potential", response_model=KeywordPotentialOverview)
def get_potential(
    customer_id: str,
    refresh: bool = Query(default=False),
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Het omzetpotentieel; `refresh` haalt PRT, Search Console en de curve opnieuw op (anders kort
    uit de cache). Ahrefs alleen als de bewaarde stand ontbreekt of ouder is dan 30 dagen."""
    customer = _require_customer(db, customer_id)
    return _overview(db, customer, refresh=refresh, auto_ahrefs=True)


@router.post("/customers/{customer_id}/potential/ahrefs/refresh", response_model=KeywordPotentialOverview)
def refresh_ahrefs(
    customer_id: str,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Ahrefs nu opnieuw ophalen (kost units). Bij een fout blijft de vorige stand staan."""
    customer = _require_customer(db, customer_id)
    return _overview(db, customer, force_ahrefs=True)


@router.patch("/customers/{customer_id}/potential/assumptions", response_model=KeywordPotentialOverview)
def save_assumptions(
    customer_id: str,
    payload: AssumptionsUpdate,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Sla de meegestuurde aannames op; `null` zet een aanname terug op de standaard."""
    customer = _require_customer(db, customer_id)
    stored = stored_assumptions(_find(db, customer_id))
    for name in payload.model_fields_set:
        value = getattr(payload, name)
        if value is None:
            stored.pop(name, None)
        else:
            stored[name] = value
    _save(db, customer_id, user_id, assumptions=stored)
    return _overview(db, customer)


@router.patch("/customers/{customer_id}/potential/keywords/{keyword:path}", response_model=KeywordPotentialOverview)
def save_keyword(
    customer_id: str,
    keyword: str,
    payload: KeywordUpdate,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Eigen doel en/of uren voor één zoekwoord; `null` zet het terug op de regel."""
    customer = _require_customer(db, customer_id)
    key = keyword_key(keyword)
    if not key:
        raise HTTPException(status_code=422, detail=MESSAGES["keyword"])
    overrides = overrides_of(_find(db, customer_id))
    current = dict(overrides.get(key) or {})
    for name in payload.model_fields_set:
        value = getattr(payload, name)
        if value is None:
            current.pop(name, None)
        else:
            current[name] = value
    if current:
        overrides[key] = current
    else:
        overrides.pop(key, None)
    _save(db, customer_id, user_id, overrides=overrides)
    return _overview(db, customer)


@router.post("/customers/{customer_id}/potential/work-queue", response_model=WorkQueueResult)
def to_work_queue(
    customer_id: str,
    payload: WorkQueueRequest | None = Body(default=None),
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Kaarten in de kolom Kans voor de huidige top 3 zoekwoorden of pagina's; met al een open
    kaart met dezelfde titel (in elke open kolom, kansen inbegrepen): overslaan."""
    mode = payload.mode if payload is not None else "keywords"
    customer = _require_customer(db, customer_id)
    overview = _overview(db, customer)
    business_model = overview.assumptions.business_model
    if not overview.has_value:
        key = "no_value_webshop" if business_model == "webshop" else "no_value"
        raise HTTPException(status_code=422, detail=MESSAGES[key])
    if mode == "pages":
        rows_by_key = {row.key: row for row in overview.rows}
        cards = [(page_title(page, rows_by_key), page_note(page, rows_by_key, business_model))
                 for page in potential_compute.top3_pages(overview.pages)]
        empty = "no_pages"
    else:
        cards = [(task_title(row), task_note(row, business_model)) for row in potential_compute.top3(overview.rows)]
        empty = "no_rows"
    if not cards:
        raise HTTPException(status_code=422, detail=MESSAGES[empty])

    result = WorkQueueResult()
    now = _now()
    try:
        for title, note in cards:
            if _open_card_exists(db, customer_id, title) or title in result.titles:
                result.skipped += 1
                result.skipped_titles.append(title)
                continue
            actions.create_task(db, user_id=user_id, now=now, title=title, customer_id=customer_id,
                                kind=KIND_CONTENT, note=note, status=STATUS_KANS)
            result.created += 1
            result.titles.append(title)
        db.commit()
    except ActionError as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return result
