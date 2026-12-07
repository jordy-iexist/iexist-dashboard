"""Rijen van de concurrentmonitoring omzetten naar de antwoordmodellen (`schemas.py`).

Verdraagzaam voor lege of onverwachte JSON-kolommen: een onleesbare waarde geeft een lege
waarde, nooit een fout. Onbekende toestanden vallen terug op een veilige waarde.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, get_args

from app.db.models import CompetitorMonitorChange, CompetitorMonitorRun
from app.features.competitor_monitor.schemas import (
    ChangeDetail,
    ChangeKeyword,
    ChangeKind,
    ChangeOut,
    ChangeStatus,
    Impact,
    RunOut,
    RunStats,
    RunStatus,
    RunTrigger,
)

_KINDS = frozenset(get_args(ChangeKind))
_IMPACTS = frozenset(get_args(Impact))
_CHANGE_STATUSES = frozenset(get_args(ChangeStatus))
_RUN_STATUSES = frozenset(get_args(RunStatus))
_TRIGGERS = frozenset(get_args(RunTrigger))


def as_utc(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _model(model: Any, value: Any) -> Any:
    try:
        return model.model_validate(value if isinstance(value, dict) else {})
    except (ValueError, TypeError):
        return model()


def _keywords(value: Any) -> list[ChangeKeyword]:
    out: list[ChangeKeyword] = []
    for raw in value if isinstance(value, list) else []:
        try:
            out.append(ChangeKeyword.model_validate(raw))
        except (ValueError, TypeError):
            continue
    return sorted(out, key=lambda k: (k.position, k.keyword))


def to_change_out(row: CompetitorMonitorChange) -> ChangeOut:
    return ChangeOut(
        id=row.id,
        kind=row.kind if row.kind in _KINDS else "content",
        impact=row.impact if row.impact in _IMPACTS else "laag",
        domain=row.domain or "",
        url=row.url or "",
        summary=row.summary or "",
        detail=_model(ChangeDetail, row.detail),
        keywords=_keywords(row.keywords),
        advice=(row.advice or "").strip() or None,
        status=row.status if row.status in _CHANGE_STATUSES else "open",
        work_item_id=row.work_item_id,
        detected_at=as_utc(row.detected_at),
    )


def to_run_out(row: CompetitorMonitorRun) -> RunOut:
    return RunOut(
        id=row.id,
        status=row.status if row.status in _RUN_STATUSES else "failed",
        trigger=row.trigger if row.trigger in _TRIGGERS else "manual",
        error=row.error,
        stats=_model(RunStats, row.stats),
        started_at=as_utc(row.started_at),
        finished_at=as_utc(row.finished_at),
    )


__all__ = ["as_utc", "to_change_out", "to_run_out"]
