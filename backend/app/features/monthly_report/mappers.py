"""Rijen van `monthly_reports` omzetten naar het antwoord van `/api/monthly-reports`.

Pure functies. Verdraagzaam voor lege of ongeldige JSON-kolommen: die worden `None`, zodat
elk endpoint in elke fase van een run een geldig antwoord geeft. De aanvragen (`Leads`) worden
bij elk lezen opnieuw berekend uit `manual` van deze rij en van het rapport van de vorige maand.

`to_client_view` maakt de klantweergave (`ClientMonthlyReport`) uit de laatst voltooide tekst en
de cijfers die daarbij horen. Daarin komt nooit iets interns: geen opmerkingen voor de
specialist, property, foutmeldingen, wie wat invulde, verbruik of verwijzingen naar werk-id's.
"""
from __future__ import annotations

from typing import Any

from app.db.models import CustomerWebsite, MonthlyReport as MonthlyReportRow
from app.features.competitor_analysis.mappers import _choice, _model
from app.features.competitor_analysis.schemas import AiUsage
from app.features.customers.rankings import host_of
from app.features.keywords.client_mappers import prepared_name
from app.features.monthly_report.schemas import (
    METRIC_ORDER,
    TILE_LABELS,
    USABLE_METRIC_STATES,
    AiSection,
    ClientItem,
    ClientMonthlyReport,
    ClientTile,
    Leads,
    Manual,
    Metric,
    MonthlyReport,
    Positions,
    ReportData,
    ReportStatus,
    ReportText,
)


def manual_of(row: MonthlyReportRow | None) -> Manual | None:
    return _model(Manual, row.manual) if row is not None else None


def leads_from(manual: Manual | None, previous_manual: Manual | None) -> Leads:
    """`previous` uit `manual.leads_previous`; anders `leads` van het rapport van de vorige maand."""
    value = manual.leads if manual is not None else None
    previous, source = None, None
    if manual is not None and manual.leads_previous is not None:
        previous, source = manual.leads_previous, "manual"
    elif previous_manual is not None and previous_manual.leads is not None:
        previous, source = previous_manual.leads, "previous_report"
    return Leads(
        value=value,
        previous=previous,
        previous_source=source,
        updated_at=manual.updated_at if manual is not None else None,
    )


def effective_leads(row: MonthlyReportRow | None, previous_row: MonthlyReportRow | None) -> Leads:
    return leads_from(manual_of(row), manual_of(previous_row))


def text_outdated(row: MonthlyReportRow | None, leads: Leads) -> bool:
    """True als er tekst is en de aanvragen afwijken van wat de agent bij het schrijven kreeg."""
    if row is None or _model(ReportText, row.report) is None:
        return False
    data = _model(ReportData, row.data)
    written: tuple[Any, Any] = (None, None)
    if data is not None:
        written = (data.metrics.leads.value, data.metrics.leads.previous)
    return (leads.value, leads.previous) != written


def to_monthly_report(
    row: MonthlyReportRow | None,
    *,
    customer_id: str,
    month: str,
    previous_row: MonthlyReportRow | None,
) -> MonthlyReport:
    """Het antwoord voor één klant en maand; zonder rij een leeg `draft`-antwoord."""
    leads = effective_leads(row, previous_row)
    if row is None:
        return MonthlyReport(customer_website_id=customer_id, month=month, leads=leads)
    return MonthlyReport(
        id=row.id,
        customer_website_id=row.customer_website_id,
        month=row.month,
        status=_choice(row.status, ReportStatus) or "failed",
        error_message=row.error_message,
        model=row.model,
        ai_usage=_model(AiUsage, row.ai_usage) or AiUsage(),
        created_at=row.created_at,
        updated_at=row.updated_at,
        completed_at=row.completed_at,
        leads=leads,
        text_outdated=text_outdated(row, leads),
        data=_model(ReportData, row.data),
        report=_model(ReportText, row.report),
        share_token=row.share_token,
        shared_at=row.shared_at,
        first_viewed_at=row.first_viewed_at,
    )


# --- klantweergave ---------------------------------------------------------------------------

# Een onderdeel zonder bruikbare cijfers krijgt bij de klant een nette regel in plaats van de
# interne melding (die kan een foutmelding of configuratie-uitleg zijn).
CLIENT_MESSAGES: dict[str, str] = {
    "positions": "Voor deze maand zijn er geen posities beschikbaar.",
    "ai": "Voor deze maand is er geen meting van de AI-zichtbaarheid.",
}
# Eenheid van `total` bij oude rapporten zonder `total_label`.
DEFAULT_TOTAL_LABELS: dict[str, str] = {"top10": "zoekwoorden", "ai_mentions": "vragen"}


def _client_tile(key: str, metric: Metric) -> ClientTile | None:
    if metric.state not in USABLE_METRIC_STATES or metric.value is None:
        return None
    delta = metric.delta
    if delta is None and metric.previous is not None:
        delta = metric.value - metric.previous
    return ClientTile(
        key=key,
        label=TILE_LABELS[key],
        value=metric.value,
        previous=metric.previous,
        delta=delta,
        delta_pct=metric.delta_pct if key == "clicks" else None,
        total=metric.total,
        total_label=(metric.total_label or DEFAULT_TOTAL_LABELS.get(key)) if metric.total is not None else None,
    )


def _client_positions(positions: Positions | None) -> Positions | None:
    if positions is None or positions.state == "ok":
        return positions
    return Positions(state=positions.state, message=CLIENT_MESSAGES["positions"])


def _client_ai(ai: AiSection | None) -> AiSection | None:
    if ai is None or ai.state == "ok":
        return ai
    return AiSection(state=ai.state, message=CLIENT_MESSAGES["ai"])


def _sources(data: ReportData, tiles: list[ClientTile]) -> list[str]:
    keys = {tile.key for tile in tiles}
    sources: list[str] = []
    positions = data.positions if data.positions is not None and data.positions.state == "ok" else None
    if ("clicks" in keys or any(p.clicks is not None for p in data.clicks_trend)
            or (positions is not None and positions.clicks_state == "ok")):
        sources.append("Google Search Console")
    if positions is not None and positions.source == "prt":
        sources.append("ProRankTracker")
    elif positions is not None and positions.source == "monitor":
        sources.append("Eigen controle van de zoekresultaten (top 10)")
    elif "top10" in keys:
        sources.append("ProRankTracker")
    if (data.ai is not None and data.ai.state == "ok") or "ai_mentions" in keys:
        sources.append("AI-zichtbaarheid (ProRankTracker)")
    return sources


def to_client_view(
    row: MonthlyReportRow, customer: CustomerWebsite, *, creator_email: str | None = None
) -> ClientMonthlyReport | None:
    """De klantweergave van de laatst voltooide tekst; None als er (nog) geen tekst is.

    De tegels komen uit de momentopname die bij de tekst hoort (`data`), ook "Aanvragen": zo
    zegt de tekst nooit iets anders dan de tegels. Alleen tegels met een bruikbare toestand.
    """
    report = _model(ReportText, row.report)
    data = _model(ReportData, row.data)
    if report is None or data is None:
        return None
    tiles = [
        tile for tile in (_client_tile(key, getattr(data.metrics, key)) for key in METRIC_ORDER)
        if tile is not None
    ]
    return ClientMonthlyReport(
        customer_name=customer.name or "",
        domain=host_of(customer.base_url) or (customer.domain or ""),
        month=row.month,
        period=data.period,
        prepared_by=prepared_name(creator_email),
        generated_at=row.completed_at,
        summary=list(report.summary),
        tiles=tiles,
        clicks_trend=list(data.clicks_trend),
        positions=_client_positions(data.positions),
        ai=_client_ai(data.ai),
        work_done=[ClientItem(text=item.text) for item in report.work_done],
        next_month=[ClientItem(text=item.text) for item in report.next_month],
        sources=_sources(data, tiles),
    )
