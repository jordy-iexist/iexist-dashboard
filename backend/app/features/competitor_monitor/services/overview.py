"""De antwoorden van het scherm Monitoring opbouwen: `MonitorOverview` en `KeywordsOut`."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.db.models import (
    CompetitorMonitorChange,
    CompetitorMonitorRun,
    CompetitorMonitorSettings,
    CustomerKeywordResearch,
    CustomerWebsite,
)
from app.features.competitor_monitor.mappers import as_utc, to_change_out, to_run_out
from app.features.competitor_monitor.schemas import (
    DEFAULT_KEYWORD_COUNT,
    PERIOD_DAYS_MONTHLY,
    PERIOD_DAYS_WEEKLY,
    Counts,
    KeywordsOut,
    MonitorOverview,
    ResearchOption,
    SelectedKeyword,
)
from app.features.competitor_monitor.services import runs
from app.features.competitor_monitor.services.exclusions import monitor_excluded_check
from app.features.competitor_monitor.services.impact import IMPACT_RANK
from app.features.competitor_monitor.services.selection import (
    has_research,
    max_keywords,
    research_candidates,
    stored_keywords,
)
from app.features.customers.rankings import keyword_key
from app.features.keywords.mappers import customer_domain
from app.services import dataforseo

FREQUENCIES = ("weekly", "monthly", "off")


def frequency_of(row: CompetitorMonitorSettings | None) -> str:
    return row.frequency if row is not None and row.frequency in FREQUENCIES else "off"


def period_days(frequency: str) -> int:
    return PERIOD_DAYS_MONTHLY if frequency == "monthly" else PERIOD_DAYS_WEEKLY


def build_overview(db: Session, customer: CustomerWebsite, *, now: datetime) -> MonitorOverview:
    """Kop, laatste run, aantallen en de wijzigingen van de periode (zonder genegeerde en zonder
    domeinen die nu niet als concurrent tellen; die rijen blijven bewaard voor "Toch concurrent")."""
    runs.recover_stale_runs(db, customer.id, now)
    settings_row = db.get(CompetitorMonitorSettings, customer.id)
    frequency = frequency_of(settings_row)
    days = period_days(frequency)

    last = runs.last_run(db, customer.id)
    done = (
        db.query(CompetitorMonitorRun)
        .filter(CompetitorMonitorRun.customer_website_id == customer.id, CompetitorMonitorRun.status == "done")
        .order_by(CompetitorMonitorRun.finished_at.desc())
        .all()
    )
    rows = (
        db.query(CompetitorMonitorChange)
        .filter(
            CompetitorMonitorChange.customer_website_id == customer.id,
            CompetitorMonitorChange.detected_at >= now - timedelta(days=days),
            CompetitorMonitorChange.status != "ignored",
        )
        .all()
    )
    is_excluded = monitor_excluded_check(db, customer)
    changes = [to_change_out(row) for row in rows if not is_excluded(row.domain or "")]
    changes.sort(key=lambda c: (IMPACT_RANK.get(c.impact, 3), -c.detected_at.timestamp(), c.id))
    counts = Counts(
        all=len(changes),
        content=sum(1 for c in changes if c.kind == "content"),
        title_meta=sum(1 for c in changes if c.kind == "title_meta"),
        new_competitor=sum(1 for c in changes if c.kind == "new_competitor"),
    )
    return MonitorOverview(
        customer_domain=customer_domain(customer),
        configured=dataforseo.is_configured(),
        frequency=frequency,
        keyword_count=len(stored_keywords(settings_row.keywords if settings_row else None)),
        max_keywords=max_keywords(),
        has_research=has_research(db.get(CustomerKeywordResearch, customer.id)),
        last_run=to_run_out(last) if last is not None else None,
        running=last is not None and last.status in runs.ACTIVE_RUN_STATUSES,
        last_completed_at=as_utc(done[0].finished_at) if done else None,
        completed_runs=len(done),
        period_days=days,
        counts=counts,
        changes=changes,
    )


def build_keywords(db: Session, customer: CustomerWebsite) -> KeywordsOut:
    """De gevolgde lijst en de zoekwoorden uit het onderzoek, voor "Zoekwoorden kiezen"."""
    settings_row = db.get(CompetitorMonitorSettings, customer.id)
    research_row = db.get(CustomerKeywordResearch, customer.id)
    candidates = research_candidates(research_row)
    by_key = {c.key: c for c in candidates}
    selected = stored_keywords(settings_row.keywords if settings_row else None)
    selected_keys = {keyword_key(item.keyword) for item in selected}
    return KeywordsOut(
        frequency=frequency_of(settings_row),
        selected=[
            SelectedKeyword(
                keyword=item.keyword,
                source=item.source,
                volume=by_key[keyword_key(item.keyword)].volume if keyword_key(item.keyword) in by_key else None,
                priority=by_key[keyword_key(item.keyword)].priority if keyword_key(item.keyword) in by_key else None,
            )
            for item in selected
        ],
        research=[
            ResearchOption(
                keyword=c.keyword, group=c.group, priority=c.priority, volume=c.volume,
                suggested=index < DEFAULT_KEYWORD_COUNT, selected=c.key in selected_keys,
            )
            for index, c in enumerate(candidates)
        ],
        has_research=has_research(research_row),
        max_keywords=max_keywords(),
    )


__all__ = ["build_keywords", "build_overview", "frequency_of", "period_days"]
