"""AI-zichtbaarheid voor het maandrapport (`schemas.AiSection`).

Leest alleen wat het scherm AI-zichtbaarheid al heeft opgeslagen (`customer_ai_visibility`),
zonder aanroep van ProRankTracker:
- `history.runs` (`compute.history_runs`): per meting een regel met `mentioned`, `cited`,
  `total`, `platforms` en `sov`. De eindstand is de laatste meting in de maand, de vergelijking
  de laatste meting in de maand ervoor.
- `history.daily` (`compute.history_daily`): de dagreeks genoemd-%, per week gemiddeld
  (`compute.mean_between`) over de vorige maand en deze maand.
- `data.prompts`: per prompt de platforms waarop de klant genoemd wordt, alleen als de laatste
  meting (`completed_at`) in de maand of hooguit `PROMPTS_WINDOW_DAYS` dagen erna viel.

Eenheid: `mentioned`/`cited`/`total` tellen antwoorden, dus cellen prompt × platform (zie
`compute._kpis`: alle gevolgde cellen). Dat is dezelfde telling als de kaart "Genoemd in
antwoorden" (x / y) op het scherm AI-zichtbaarheid; de tegel "Genoemd door AI" krijgt daarom
`total_label = "antwoorden"`. De oude tegel uit ProRankTracker (`collect.ai_metric`) telt prompts
met een vermelding ("vragen") en is alleen nog de terugval.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import CustomerAiVisibility, CustomerWebsite
from app.features.ai_visibility.services.compute import history_daily, history_runs, mean_between
from app.features.customers.rankings import host_of
from app.features.launch_checklist.services.prt_enrich import DETAIL_ORDER, PLATFORM_LABELS
from app.features.launch_checklist.services.scan_recovery import as_utc
from app.features.monthly_report.schemas import AiPlatform, AiPrompt, AiSection, AiShare, AiWeek, Metric
from app.features.monthly_report.services.periods import (
    first_day,
    last_day,
    month_bounds_utc,
    previous_month,
)

PROMPTS_WINDOW_DAYS = 7
SOV_OTHERS = 2
AI_TOTAL_LABEL = "antwoorden"

MESSAGES: dict[str, str] = {
    "never": "De AI-zichtbaarheid is voor deze klant nog niet gemeten (Vindbaarheid › AI-zichtbaarheid).",
    "not_in_month": "In deze maand is de AI-zichtbaarheid niet gemeten.",
}


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _moment(run: dict[str, Any]) -> datetime | None:
    """Tijdstip van een meting: `fetched_at`, anders middernacht (UTC) van `date`."""
    for raw in (run.get("fetched_at"), run.get("date")):
        try:
            moment = datetime.fromisoformat(str(raw))
        except (TypeError, ValueError):
            continue
        return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
    return None


def _platforms(run: dict[str, Any]) -> list[AiPlatform]:
    raw = run.get("platforms") if isinstance(run.get("platforms"), dict) else {}
    keys = [k for k in DETAIL_ORDER if k in raw] + sorted(k for k in raw if k not in DETAIL_ORDER)
    out = []
    for key in keys:
        row = raw[key] if isinstance(raw[key], dict) else {}
        total = _int(row.get("total")) or 0
        if total <= 0:
            continue
        out.append(AiPlatform(key=key, label=PLATFORM_LABELS.get(key, key), mentioned=_int(row.get("mentioned")) or 0,
                              cited=_int(row.get("cited")) or 0, total=total))
    return out


def _share_of_voice(run: dict[str, Any], own_domain: str) -> list[AiShare]:
    """De klant plus de `SOV_OTHERS` domeinen met het grootste aandeel in die meting."""
    sov = run.get("sov")
    if not isinstance(sov, dict):
        # Oudere regels: alleen het aandeel van de klant.
        own = _float(run.get("share_of_voice"))
        return [AiShare(domain=own_domain, value=round(own, 1), own=True)] if own is not None and own_domain else []
    shares = [(str(d), v) for d, v in ((d, _float(v)) for d, v in sov.items()) if v is not None]
    others = sorted(((d, v) for d, v in shares if d != own_domain), key=lambda kv: (-kv[1], kv[0]))[:SOV_OTHERS]
    out = []
    if own_domain:
        out.append(AiShare(domain=own_domain, value=round(dict(shares).get(own_domain, 0.0), 1), own=True))
    out += [AiShare(domain=d, value=round(v, 1), own=False) for d, v in others]
    return out


def weekly(daily: list[dict[str, Any]], month: str, today: date) -> list[AiWeek]:
    """Per week (maandag–zondag) van de vorige maand t/m vandaag het gemiddelde genoemd-%.

    Alleen de dagen binnen de twee maanden (en t/m vandaag) tellen mee. `in_month`: het
    middelste van die dagen valt in de rapportmaand, zodat een week over de maandgrens bij de
    maand hoort waarin de meeste van zijn dagen liggen.
    """
    start = first_day(previous_month(month))
    end = min(last_day(month), today)
    if end < start:
        return []
    month_start, month_end = first_day(month), last_day(month)
    monday = start - timedelta(days=start.weekday())
    out = []
    while monday <= end:
        low, high = max(monday, start), min(monday + timedelta(days=6), end)
        value = mean_between(daily, low, high)
        middle = low + (high - low) / 2
        out.append(AiWeek(week_start=monday.isoformat(), value=round(value, 1) if value is not None else None,
                          in_month=month_start <= middle <= month_end))
        monday += timedelta(days=7)
    return out


def _prompts(data: dict[str, Any]) -> list[AiPrompt]:
    out = []
    for prompt in data.get("prompts") or []:
        if not isinstance(prompt, dict) or not str(prompt.get("prompt") or "").strip():
            continue
        cells = [p for p in prompt.get("platforms") or [] if isinstance(p, dict) and p.get("tracked")]
        if not cells:
            continue
        out.append(AiPrompt(
            prompt=str(prompt["prompt"]).strip(),
            mentioned_on=[PLATFORM_LABELS.get(str(p.get("key")), str(p.get("key"))) for p in cells if p.get("mentioned")],
            platforms_total=len(cells),
        ))
    return out


def build_section(record: Any, own_domain: str, month: str, today: date) -> AiSection:
    """De sectie uit een `CustomerAiVisibility`-rij (of None); puur."""
    history = record.history if record is not None else None
    data = record.data if record is not None and isinstance(record.data, dict) else {}
    own_domain = str(data.get("own_domain") or own_domain or "")
    runs = sorted(((m, r) for r in history_runs(history) if (m := _moment(r)) is not None), key=lambda mr: mr[0])
    start, end = month_bounds_utc(month)
    prev_start, _ = month_bounds_utc(previous_month(month))
    in_month = [(m, r) for m, r in runs if start <= m < end]
    if not in_month:
        if not runs:
            state = data.get("state")
            if state in ("not_configured", "not_tracked"):
                return AiSection(state=state, message=str(data.get("message") or "") or MESSAGES["never"])
            return AiSection(state="no_data", message=MESSAGES["never"])
        return AiSection(state="no_data", message=MESSAGES["not_in_month"])

    measured_at, run = in_month[-1]
    before = [(m, r) for m, r in runs if prev_start <= m < start]
    previous_at, previous = before[-1] if before else (None, None)

    prompts: list[AiPrompt] = []
    completed = as_utc(record.completed_at) if record is not None else None
    if completed is not None and start <= completed < end + timedelta(days=PROMPTS_WINDOW_DAYS):
        prompts = _prompts(data)

    return AiSection(
        state="ok",
        measured_at=measured_at,
        previous_measured_at=previous_at,
        mentioned=_int(run.get("mentioned")),
        cited=_int(run.get("cited")),
        total=_int(run.get("total")),
        mentioned_previous=_int(previous.get("mentioned")) if previous is not None else None,
        total_previous=_int(previous.get("total")) if previous is not None else None,
        share_of_voice=_share_of_voice(run, own_domain),
        platforms=_platforms(run),
        weekly=weekly(history_daily(history), month, today),
        prompts=prompts,
    )


def ai_section(db: Session, customer: CustomerWebsite, month: str, today: date) -> AiSection:
    record = db.get(CustomerAiVisibility, customer.id)
    return build_section(record, host_of(customer.base_url) or str(customer.domain or ""), month, today)


def ai_tile(section: AiSection) -> Metric | None:
    """De tegel "Genoemd door AI" uit de sectie; None als er in de maand geen meting is."""
    if section.state != "ok" or section.mentioned is None:
        return None
    previous = section.mentioned_previous
    return Metric(
        state="ok",
        value=section.mentioned,
        previous=previous,
        delta=section.mentioned - previous if previous is not None else None,
        total=section.total,
        total_label=AI_TOTAL_LABEL,
        captured_at=section.measured_at,
    )


__all__ = ["AI_TOTAL_LABEL", "MESSAGES", "ai_section", "ai_tile", "build_section", "weekly"]
