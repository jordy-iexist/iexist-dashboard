"""Statusfeed van Google Search verwerken tot rijen in `google_updates`.

Twee lagen:

1. `parse_incident(raw)` (puur): één melding uit `incidents.json` → `ParsedUpdate`, of `None`
   als het geen ranking-update is of de melding onbruikbaar is. Nooit een exception naar buiten.
2. `sync_feed(db, now=...)`: feed ophalen, per ranking-update de rij aanmaken of bijwerken en
   committen. Rijen worden nooit verwijderd; `summary*` en `impact*` blijven onaangeroerd.

Regels voor de toestand (in deze volgorde):

1. `end` gevuld, of een notitie met status `AVAILABLE`: "done". `ended_at` = `end`, anders de
   `when` van de nieuwste AVAILABLE-notitie.
2. Een notitie waarvan de tekst met "Released" begint: "rolling".
3. Een notitie waarvan de tekst met "Preannounced" begint: "announced" (zonder startdatum).
4. Anders: "rolling" vanaf `begin`, met een waarschuwing in het log.

`started_at` is de `when` van de oudste "Released"-notitie; zonder zo'n notitie `begin` (behalve
bij "announced"). `announced_at` is de `when` van de oudste "Preannounced"-notitie.

Soort uit de titel (kleine letters, in deze volgorde: er bestaat een "Discover core update"):
"discover", dan "spam", dan "core", anders "other".

Let op: bij een lopende of aangekondigde melding ontbreekt de sleutel `end` in de feed.
Alle afgeleide velden worden elke ronde opnieuw gezet, zodat een aangepaste regel geen migratie
of handmatige correctie vraagt.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy.orm import Session

from app.db.models import GoogleUpdate
from app.services.google_search_status import fetch_incidents

logger = logging.getLogger(__name__)

STATUS_PAGE_URL = "https://status.search.google.com"
DOC_HOST = "developers.google.com"
RANKING_SERVICE = "ranking"
AVAILABLE = "AVAILABLE"
MAX_ID_LENGTH = 64
MAX_TITLE_LENGTH = 255

# URL's staan in de notities tussen punthaken: "... core update <https://developers.google.com/...>".
_URL_RE = re.compile(r"<\s*(https?://[^<>\s]+)\s*>", re.IGNORECASE)

# Velden die `sync_feed` uit de feed op de rij zet (en vergelijkt voor "changed").
_FIELDS = ("title", "kind", "status", "announced_at", "started_at", "ended_at", "notes", "feed_modified_at")


@dataclass(frozen=True)
class ParsedUpdate:
    """Eén ranking-update uit de feed, met de afgeleide soort en toestand."""

    id: str
    title: str
    kind: str  # core | spam | discover | other
    status: str  # announced | rolling | done
    announced_at: datetime | None
    started_at: datetime | None
    ended_at: datetime | None
    # `[{"when": iso | None, "status": str, "text": str}]`, nieuwste eerst.
    notes: list[dict[str, Any]] = field(default_factory=list)
    feed_modified_at: datetime | None = None


# --- kleine helpers (ook gebruikt door de mapper en de samenvatting) ---------------------------


def as_utc(value: datetime | None) -> datetime | None:
    """Tijdzonebewust in UTC. Een naïeve tijd (SQLite leest zo terug) geldt als UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def parse_time(raw: Any) -> datetime | None:
    """ISO-tijd uit de feed → datetime in UTC; leeg of onleesbaar → None."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        return as_utc(datetime.fromisoformat(text))
    except ValueError:
        return None


def source_url(update_id: str) -> str:
    """De melding op het Search Status Dashboard."""
    return f"{STATUS_PAGE_URL}/incidents/{update_id}"


def doc_urls(notes: list[dict[str, Any]] | None) -> list[str]:
    """Unieke URL's op `developers.google.com` uit de notities, in volgorde van voorkomen
    (oudste notitie eerst; `notes` staat nieuwste eerst)."""
    found: list[str] = []
    for note in reversed(list(notes or [])):
        text = note.get("text") if isinstance(note, dict) else None
        if not isinstance(text, str):
            continue
        for match in _URL_RE.finditer(text):
            url = match.group(1).rstrip(".,;)")
            if is_doc_url(url) and url not in found:
                found.append(url)
    return found


def is_doc_url(url: str) -> bool:
    """True als de URL op `developers.google.com` staat (http of https, geen andere host)."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    return parsed.scheme in {"http", "https"} and (parsed.hostname or "").lower() == DOC_HOST


def kind_of(title: str) -> str:
    lowered = title.lower()
    if "discover" in lowered:
        return "discover"
    if "spam" in lowered:
        return "spam"
    if "core" in lowered:
        return "core"
    return "other"


# --- één melding --------------------------------------------------------------------------------


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _notes(raw_updates: Any) -> list[dict[str, Any]]:
    """Notities als `{when, status, text}`, nieuwste eerst. Notities zonder tekst vallen weg."""
    rows: list[tuple[datetime | None, dict[str, Any]]] = []
    for item in raw_updates if isinstance(raw_updates, list) else []:
        if not isinstance(item, dict):
            continue
        text = _text(item.get("text"))
        if not text:
            continue
        when = parse_time(item.get("when")) or parse_time(item.get("created"))
        rows.append((when, {
            "when": when.isoformat() if when else None,
            "status": _text(item.get("status")),
            "text": text,
        }))
    # Stabiel sorteren: notities zonder tijd achteraan, verder de volgorde van de feed.
    floor = datetime.min.replace(tzinfo=timezone.utc)
    rows.sort(key=lambda row: row[0] or floor, reverse=True)
    return [note for _, note in rows]


def _starts_with(note: dict[str, Any], word: str) -> bool:
    return note["text"].lower().startswith(word)


def _oldest_when(notes: list[dict[str, Any]]) -> datetime | None:
    times = [parse_time(note["when"]) for note in notes]
    times = [t for t in times if t is not None]
    return min(times) if times else None


def _newest_when(notes: list[dict[str, Any]]) -> datetime | None:
    times = [parse_time(note["when"]) for note in notes]
    times = [t for t in times if t is not None]
    return max(times) if times else None


def _parse(raw: dict[str, Any]) -> ParsedUpdate | None:
    if _text(raw.get("service_name")).lower() != RANKING_SERVICE:
        return None
    update_id = _text(raw.get("id"))
    title = _text(raw.get("external_desc"))
    if not update_id or len(update_id) > MAX_ID_LENGTH or not title:
        logger.warning("Google-updates: ranking-melding zonder bruikbaar id of titel overgeslagen (id=%r)", update_id)
        return None

    notes = _notes(raw.get("updates"))
    begin = parse_time(raw.get("begin")) or parse_time(raw.get("created"))
    end = parse_time(raw.get("end"))  # ontbreekt bij een lopende of aangekondigde melding
    available = [note for note in notes if note["status"].upper() == AVAILABLE]
    released = [note for note in notes if _starts_with(note, "released")]
    preannounced = [note for note in notes if _starts_with(note, "preannounced")]

    ended_at: datetime | None = None
    if end is not None or available:
        status = "done"
        ended_at = end or _newest_when(available)
    elif released:
        status = "rolling"
    elif preannounced:
        status = "announced"
    else:
        status = "rolling"
        logger.warning(
            "Google-updates: geen 'Released'- of 'Preannounced'-notitie bij %s (%s); geldt als lopend vanaf begin",
            update_id, title,
        )

    started_at = _oldest_when(released)
    if started_at is None and status != "announced":
        started_at = begin

    # Versie van de notities voor de samenvatting; zonder `modified` de nieuwste notitie.
    modified = parse_time(raw.get("modified")) or _newest_when(notes) or parse_time(raw.get("created"))

    return ParsedUpdate(
        id=update_id,
        title=title[:MAX_TITLE_LENGTH],
        kind=kind_of(title),
        status=status,
        announced_at=_oldest_when(preannounced),
        started_at=started_at,
        ended_at=ended_at,
        notes=notes,
        feed_modified_at=modified,
    )


def parse_incident(raw: dict[str, Any]) -> ParsedUpdate | None:
    """Eén melding uit de feed → `ParsedUpdate`; `None` als het geen ranking-update is of als
    de melding onbruikbaar is. Gooit nooit een exception."""
    if not isinstance(raw, dict):
        return None
    try:
        return _parse(raw)
    except Exception:  # één rare melding mag de ronde niet breken
        logger.warning("Google-updates: melding %r kon niet worden gelezen", raw.get("id"), exc_info=True)
        return None


# --- synchroniseren -----------------------------------------------------------------------------


def _same(current: Any, new: Any) -> bool:
    if isinstance(current, datetime) or isinstance(new, datetime):
        return as_utc(current) == as_utc(new)
    return current == new


def sync_feed(db: Session, *, now: datetime, client: httpx.Client | None = None) -> dict[str, Any]:
    """Haal de feed op en werk `google_updates` bij; commit zelf.

    Bij een fout van de feed (`GoogleSearchStatusError`) verandert er niets en gaat de fout door
    naar de aanroeper. Rijen die uit de feed verdwijnen blijven staan (alleen `last_seen_at` loopt
    dan niet meer mee). Resultaat: `{"state": "ok", "seen", "created", "changed", "skipped"}`;
    `skipped` telt meldingen die geen (bruikbare) ranking-update zijn.
    """
    incidents = fetch_incidents(client=client)

    parsed: dict[str, ParsedUpdate] = {}
    skipped = 0
    for raw in incidents:
        update = parse_incident(raw)
        if update is None:
            skipped += 1
            continue
        parsed.setdefault(update.id, update)  # dubbel id: de eerste (nieuwste) telt

    created = changed = 0
    try:
        for update in parsed.values():
            values = {name: getattr(update, name) for name in _FIELDS}
            row = db.get(GoogleUpdate, update.id)
            if row is None:
                db.add(GoogleUpdate(id=update.id, last_seen_at=now, created_at=now, updated_at=now, **values))
                created += 1
                continue
            if any(not _same(getattr(row, name), value) for name, value in values.items()):
                for name, value in values.items():
                    setattr(row, name, value)
                row.updated_at = now
                changed += 1
            row.last_seen_at = now
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {"state": "ok", "seen": len(parsed), "created": created, "changed": changed, "skipped": skipped}
