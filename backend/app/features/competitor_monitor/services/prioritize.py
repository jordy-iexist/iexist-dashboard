""""Prioriteit verhogen": een wijziging als taak op de werkvoorraad zetten.

- Staat er al een open kaart van de klant met de pagina van de klant in `items[].url`, dan gaat
  die naar ernst hoog en bovenaan zijn kolom. Staat die kaart nog in Kans of In voorstel, dan
  eerst naar Te doen (de kolom Kans staat op score: bovenaan zetten doet daar niets). Een kaart
  in Te doen, Bezig of Review gaat vóór een kans of voorstel.
- Anders een nieuwe eigen taak in Te doen (`actions.create_task`, soort content, titel
  "Reageren op {domein}: …", notitie = advies + samenvatting + link), daarna ernst hoog en
  bovenaan.

In beide gevallen krijgt de wijziging `work_item_id` en status `prioritized`. Commit niet; de
router commit (of draait terug bij een `ActionError`).
"""
from __future__ import annotations

from datetime import datetime
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from app.db.models import CompetitorMonitorChange, CompetitorMonitorRun, WorkItem
from app.features.competitor_monitor.schemas import KeywordSerp
from app.features.customers.rankings import keyword_key
from app.features.work_queue.services import actions
from app.features.work_queue.services.cards import position_top
from app.features.work_queue.services.sync import mark_active
from app.features.work_queue.services.types import (
    ACTIVE_STATUSES,
    BACKLOG_STATUSES,
    KIND_CONTENT,
    SEVERITY_HIGH,
    STATUS_TODO,
)
from app.services.site_matching import normalize_host

TITLE_TEXT_MAX = 140


def page_key(url: str | None) -> str:
    """Vergelijkingssleutel voor een pagina: host zonder `www.` + pad zonder slash aan het eind."""
    if not url:
        return ""
    host = normalize_host(url)
    if not host:
        return ""
    path = urlparse(url if "://" in url else f"https://{url}").path or "/"
    if len(path) > 1:
        path = path.rstrip("/")
    return f"{host}{path}"


def customer_urls(run: CompetitorMonitorRun | None, change: CompetitorMonitorChange) -> list[str]:
    """De pagina's van de klant voor de zoekwoorden van de wijziging (uit de top 10 van de run)."""
    if run is None:
        return []
    wanted = {keyword_key(item.get("keyword")) for item in change.keywords or [] if isinstance(item, dict)}
    urls: list[str] = []
    for raw in run.keywords or []:
        try:
            serp = KeywordSerp.model_validate(raw)
        except (ValueError, TypeError):
            continue
        if keyword_key(serp.keyword) in wanted and serp.customer_url and serp.customer_url not in urls:
            urls.append(serp.customer_url)
    return urls


def find_open_card(db: Session, customer_id: str, urls: list[str]) -> WorkItem | None:
    """Open kaart van de klant met een van deze pagina's in `items[].url`. Ingepland werk (Te doen,
    Bezig, Review) gaat vóór een kans of voorstel; daarbinnen de bovenste eerst."""
    keys = {page_key(url) for url in urls} - {""}
    if not keys:
        return None
    cards = (
        db.query(WorkItem)
        .filter(WorkItem.customer_website_id == customer_id, WorkItem.status.in_(ACTIVE_STATUSES))
        .order_by(WorkItem.position, WorkItem.id)
        .all()
    )
    cards.sort(key=lambda card: card.status in BACKLOG_STATUSES)  # stabiel: positie blijft binnen de groep
    for card in cards:
        for item in card.items or []:
            if isinstance(item, dict) and page_key(item.get("url")) in keys:
                return card
    return None


def task_title(change: CompetitorMonitorChange) -> str:
    text = " ".join((change.summary or "").split())
    first = text.split(". ")[0].rstrip(".")
    if len(first) > TITLE_TEXT_MAX:
        first = first[:TITLE_TEXT_MAX - 1].rstrip() + "…"
    title = f"Reageren op {change.domain}: {first[:1].lower()}{first[1:]}" if first else f"Reageren op {change.domain}"
    return title[:actions.TITLE_MAX]


def task_note(change: CompetitorMonitorChange) -> str:
    parts = []
    if change.advice:
        parts.append(change.advice.strip())
    if change.summary:
        parts.append(change.summary.strip())
    parts.append(change.url)
    return "\n\n".join(parts)


def _raise(card: WorkItem, db: Session, now: datetime) -> None:
    if card.status in BACKLOG_STATUSES:
        mark_active(card, STATUS_TODO, now=now)
    card.severity = SEVERITY_HIGH
    card.position = position_top(db, card.status)
    card.updated_at = now


def prioritize(
    db: Session, change: CompetitorMonitorChange, *, user_id: str, now: datetime
) -> WorkItem:
    """Bestaande kaart omhoog of een nieuwe kaart; geeft de kaart terug. Commit niet."""
    run = db.get(CompetitorMonitorRun, change.run_id)
    card = find_open_card(db, change.customer_website_id, customer_urls(run, change))
    if card is None:
        card = actions.create_task(
            db, user_id=user_id, now=now, title=task_title(change), customer_id=change.customer_website_id,
            kind=KIND_CONTENT, note=task_note(change),
        )
    _raise(card, db, now)
    change.work_item_id = card.id
    change.status = "prioritized"
    change.updated_by = user_id
    change.updated_at = now
    db.flush()
    return card


__all__ = ["customer_urls", "find_open_card", "page_key", "prioritize", "task_note", "task_title"]
