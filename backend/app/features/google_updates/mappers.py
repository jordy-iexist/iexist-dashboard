"""Een `GoogleUpdate`-rij als antwoordmodel (zie `schemas.py`).

De JSON-kolommen (`notes`, `summary`, `impact`, `impact_window`) worden voorzichtig gelezen:
een ontbrekende of onverwachte sleutel (oude rijen) geeft een lege waarde, nooit een fout.
Onbekende toestanden worden "error" (samenvatting, meting, klantrij) of "other" (soort).
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, get_args

from app.db.models import GoogleUpdate
from app.features.google_updates.schemas import (
    ImpactCounts,
    ImpactRow,
    ImpactRowState,
    ImpactState,
    ImpactWindow,
    SummaryState,
    UpdateDetail,
    UpdateImpact,
    UpdateKind,
    UpdateListItem,
    UpdateNote,
    UpdateStatus,
    UpdateSummary,
)
from app.features.google_updates.services.feed import as_utc, doc_urls, parse_time, source_url
from app.features.google_updates.services.impact import pending_state
from app.features.monthly_report.services.periods import today_local

_KINDS = frozenset(get_args(UpdateKind))
_STATUSES = frozenset(get_args(UpdateStatus))
_SUMMARY_STATES = frozenset(get_args(SummaryState))
_IMPACT_STATES = frozenset(get_args(ImpactState))
_ROW_STATES = frozenset(get_args(ImpactRowState))
# Toestanden die `pending_state` bepaalt: opgeslagen maar niet meer van toepassing → "not_measured".
_PENDING_STATES = frozenset({"not_started", "not_applicable", "too_early"})
_COUNTED = ("down", "up", "flat")

BROKEN_DETAIL_MESSAGE = "De gegevens van deze update konden niet worden gelezen."


# --- voorzichtig lezen ------------------------------------------------------------------------

def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _str(value: Any) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def _strings(value: Any) -> list[str]:
    return [item.strip() for item in _list(value) if isinstance(item, str) and item.strip()]


def _int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def _float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return as_utc(value)
    return parse_time(value)


def _date(value: Any) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _local_date(value: datetime | None) -> date | None:
    value = as_utc(value)
    return today_local(value) if value is not None else None


def _kind(update: GoogleUpdate) -> str:
    return update.kind if update.kind in _KINDS else "other"


def _status(update: GoogleUpdate) -> str:
    # Een onbekende toestand geldt als afgerond: dan geen stip, signaal of dagteller.
    return update.status if update.status in _STATUSES else "done"


# --- onderdelen -------------------------------------------------------------------------------

def to_list_item(update: GoogleUpdate) -> UpdateListItem:
    return UpdateListItem(
        id=update.id,
        title=update.title or update.id,
        kind=_kind(update),
        status=_status(update),
        announced_at=_time(update.announced_at),
        started_at=_time(update.started_at),
        ended_at=_time(update.ended_at),
    )


def _notes(update: GoogleUpdate) -> list[UpdateNote]:
    notes = []
    for note in _list(update.notes):
        text = _str(_dict(note).get("text"))
        if text:
            notes.append(UpdateNote(when=_time(note.get("when")), text=text))
    return notes


def _stored_summary(update: GoogleUpdate) -> dict[str, Any] | None:
    """De opgeslagen samenvatting als die bruikbare tekst bevat, anders None."""
    summary = _dict(update.summary)
    return summary if _str(summary.get("about")) or _strings(summary.get("guidance")) else None


def to_summary(update: GoogleUpdate) -> UpdateSummary:
    """Geen poging → "none"; een opgeslagen samenvatting → "ok" (ook als een latere poging
    mislukte); anders de opgeslagen toestand met de melding."""
    if not update.summary_state:
        return UpdateSummary(state="none")
    stored = _stored_summary(update)
    if stored is not None:
        return UpdateSummary(
            state="ok",
            about=_str(stored.get("about")),
            guidance=_strings(stored.get("guidance")),
            sources=list(dict.fromkeys(_strings(stored.get("sources")))),
            generated_at=_time(stored.get("generated_at")),
        )
    state = update.summary_state
    if state == "ok":  # "ok" zonder bruikbare tekst: niets te tonen
        return UpdateSummary(state="none")
    if state not in _SUMMARY_STATES:
        state = "error"
    return UpdateSummary(state=state, message=_str(update.summary_message))


def _doc_url(update: GoogleUpdate) -> str | None:
    sources = _strings(_dict(update.summary).get("sources"))
    if sources:
        return sources[0]
    found = doc_urls([note for note in _list(update.notes) if isinstance(note, dict)])
    return found[0] if found else None


def _row(raw: Any) -> ImpactRow | None:
    row = _dict(raw)
    customer_id = _str(row.get("customer_id"))
    if customer_id is None:
        return None
    state = row.get("state")
    return ImpactRow(
        customer_id=customer_id,
        customer_name=_str(row.get("customer_name")) or "",
        state=state if state in _ROW_STATES else "error",
        clicks=_int(row.get("clicks")),
        clicks_before=_int(row.get("clicks_before")),
        delta_pct=_float(row.get("delta_pct")),
        note=_str(row.get("note")),
    )


def _counts(rows: list[ImpactRow]) -> ImpactCounts:
    counted = {state: sum(1 for row in rows if row.state == state) for state in _COUNTED}
    return ImpactCounts(**counted, unmeasured=len(rows) - sum(counted.values()))


def _window(raw: Any) -> ImpactWindow | None:
    """Het meetvenster uit `impact_window`, alleen als `current` en `previous` gevuld zijn."""
    stored = _dict(raw)
    current, previous = _list(stored.get("current")), _list(stored.get("previous"))
    if len(current) != 2 or len(previous) != 2:
        return None
    days = [_date(value) for value in (*current, *previous)]
    if any(day is None for day in days):
        return None
    current_start, current_end, previous_start, previous_end = days
    return ImpactWindow(
        current_start=current_start,
        current_end=current_end,
        previous_start=previous_start,
        previous_end=previous_end,
        days=(current_end - current_start).days + 1,  # type: ignore[operator]
    )


def _empty_counts() -> ImpactCounts:
    return ImpactCounts(down=0, up=0, flat=0, unmeasured=0)


def to_impact(update: GoogleUpdate, *, today: date) -> UpdateImpact:
    """Eerst de toestand waarin (nog) niet gemeten wordt (`pending_state`), zonder rijen; anders
    de opgeslagen meting (de cijfers blijven zichtbaar als de laatste poging mislukte)."""
    pending = pending_state(update, today)
    if pending is not None:
        state, measurable_from = pending
        return UpdateImpact(state=state, provisional=False, measurable_from=measurable_from,
                            counts=_empty_counts())

    state = update.impact_state
    if not state or state in _PENDING_STATES:
        # Nog nooit gemeten, of opgeslagen van vóór de update meetbaar werd.
        state = "not_measured"
    elif state not in _IMPACT_STATES:
        state = "error"
    rows = [row for row in (_row(raw) for raw in _list(update.impact)) if row is not None]
    window = _window(update.impact_window)
    final = _dict(update.impact_window).get("final") is True
    return UpdateImpact(
        state=state,
        message=_str(update.impact_message) if state != "not_measured" else None,
        measured_at=_time(update.impact_measured_at),
        provisional=window is not None and not final,
        window=window,
        counts=_counts(rows),
        rows=rows,
    )


def _day_number(update: GoogleUpdate, today: date) -> int | None:
    if _status(update) != "rolling":
        return None
    start = _local_date(update.started_at)
    return (today - start).days + 1 if start is not None else None


def to_detail(update: GoogleUpdate, *, today: date) -> UpdateDetail:
    """De gekozen update met notities, samenvatting en meting. `today` is de datum in Amsterdam."""
    item = to_list_item(update)
    return UpdateDetail(
        **item.model_dump(),
        day_number=_day_number(update, today),
        source_url=source_url(update.id),
        doc_url=_doc_url(update),
        notes=_notes(update),
        summary=to_summary(update),
        impact=to_impact(update, today=today),
    )


def fallback_detail(update: GoogleUpdate) -> UpdateDetail:
    """Laatste redmiddel als een rij niet te lezen is: kop en bron, verder een foutmelding."""
    return UpdateDetail(
        id=update.id,
        title=str(update.title or update.id),
        kind=_kind(update),
        status=_status(update),
        source_url=source_url(update.id),
        summary=UpdateSummary(state="error", message=BROKEN_DETAIL_MESSAGE),
        impact=UpdateImpact(state="error", message=BROKEN_DETAIL_MESSAGE, provisional=False,
                            counts=_empty_counts()),
    )


__all__ = ["fallback_detail", "to_detail", "to_impact", "to_list_item", "to_summary"]
