"""AI-advies bij een wijziging: één Claude-aanroep per wijziging (Sonnet 5.5, bureausleutel).

Invoer: de wijziging (soort, samenvatting, verschilregels of title/meta, cijfers), de
zoekwoorden met posities, de pagina en positie van de klant, en de open verbeterpunten voor die
pagina uit Aanpassingen (`site_changes`). Uitvoer: twee à drie zinnen Nederlands.

`write_advice` gooit nooit: een fout of een leeg antwoord geeft None (de run gaat door).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.features.competitor_monitor.schemas import ChangeDetail, ChangeKeyword
from app.features.launch_checklist.services.discovery import url_key
from app.features.site_changes.services.changes import APPROVED, OPEN
from app.features.site_changes.services.sources import collect_entries
from app.services.anthropic import client as claude
from app.services.anthropic.client import AnthropicServiceError
from app.services.ai_models import resolve_model

logger = logging.getLogger(__name__)

EFFORT = "low"
# max_tokens is inclusief thinking (staat op Sonnet 5.5 altijd aan).
MAX_TOKENS = 3000
# Korte grens per aanroep en geen herkansing: er volgen nog tot 29 andere adviezen.
TIMEOUT_SECONDS = 90.0
MAX_PROMPT_LINES = 40
MAX_OPEN_POINTS = 8
MAX_ADVICE_CHARS = 900

KIND_LABELS = {
    "content": "inhoud van de pagina gewijzigd",
    "title_meta": "title en/of meta description gewijzigd",
    "new_competitor": "nieuwe pagina in de top 10",
}

SYSTEM = (
    "Je bent SEO-specialist bij een Nederlands online marketingbureau. Je krijgt één wijziging bij een "
    "concurrent van een klant: wat er veranderde, op welke zoekwoorden de concurrent staat en hoe de klant "
    "daar staat. Geef in twee à drie korte zinnen gewoon Nederlands advies wat de klant nu het beste kan doen "
    "met de eigen pagina. Wees concreet (welke sectie, welk onderwerp, welke vragen), verwijs naar een open "
    "verbeterpunt als dat past, en verzin geen cijfers of feiten die niet in de invoer staan. Geen opsomming, "
    "geen aanhef."
)


class AdviceOut(BaseModel):
    advice: str = Field(description="Twee à drie zinnen Nederlands advies voor de klant, zonder opsomming.")


@dataclass
class AdviceInput:
    kind: str
    domain: str
    url: str
    summary: str
    detail: ChangeDetail
    keywords: list[ChangeKeyword]
    customer_domain: str
    customer_url: str | None = None
    customer_url_source: str | None = None  # "serp" | "research"
    open_points: list[str] = field(default_factory=list)


def _metric(label: str, metric: Any) -> str | None:
    if metric is None:
        return None
    return f"{label}: {metric.before if metric.before is not None else '?'} → {metric.after if metric.after is not None else '?'}"


def build_prompt(data: AdviceInput) -> str:
    lines = [
        f"Klant: {data.customer_domain}",
        f"Concurrent: {data.domain}",
        f"Pagina van de concurrent: {data.url}",
        f"Soort wijziging: {KIND_LABELS.get(data.kind, data.kind)}",
        f"Samenvatting: {data.summary}",
        "",
        "Zoekwoorden (positie concurrent / positie klant):",
    ]
    for keyword in data.keywords[:10]:
        customer = f"#{keyword.customer_position}" if keyword.customer_position is not None else "buiten top 10"
        lines.append(f"- {keyword.keyword}: #{keyword.position} / {customer}")
    if data.customer_url:
        source = " (rankende pagina volgens het zoekwoordonderzoek)" if data.customer_url_source == "research" else ""
        lines.append(f"Pagina van de klant: {data.customer_url}{source}")
    else:
        lines.append("Pagina van de klant: onbekend (de klant staat niet in de top 10)")

    detail = data.detail
    if data.kind == "content":
        metrics = [m for m in (
            _metric("Woorden", detail.words), _metric("H2's", detail.h2), _metric("FAQ-vragen", detail.faq),
        ) if m]
        if detail.change_pct is not None:
            metrics.append(f"Tekstverschil: {detail.change_pct:.0f}%")
        lines += ["", "Cijfers (voor → na): " + "; ".join(metrics), "", "Verschil (+ toegevoegd, − weggehaald):"]
        for line in detail.lines[:MAX_PROMPT_LINES]:
            mark = {"add": "+", "remove": "−", "context": "kop:"}[line.op]
            lines.append(f"{mark} {line.text}")
    elif data.kind == "title_meta":
        lines.append("")
        if detail.title_before is not None or detail.title_after is not None:
            lines.append(f"Title: “{detail.title_before or ''}” → “{detail.title_after or ''}”")
        if detail.meta_before is not None or detail.meta_after is not None:
            lines.append(f"Meta description: “{detail.meta_before or ''}” → “{detail.meta_after or ''}”")
    else:
        lines.append("")
        lines.append("Het domein stond al eerder in de top 10." if detail.known_domain
                     else "Het domein stond nog niet eerder in de top 10 van deze klant.")
        if detail.opportunity:
            lines.append("Het zoekwoord is ook een contentkans van de klant (Zoekwoordkansen).")

    if data.open_points:
        lines += ["", "Open verbeterpunten voor de pagina van de klant (Aanpassingen):"]
        lines += [f"- {point}" for point in data.open_points[:MAX_OPEN_POINTS]]
    return "\n".join(lines)


def open_points_for(db: Session, customer_id: str, customer_url: str | None) -> list[str]:
    """Titels van de open verbeterpunten (open of goedgekeurd) voor de pagina van de klant."""
    if not customer_url:
        return []
    try:
        _sources, entries = collect_entries(db, customer_id, url_key(customer_url))
        points: list[str] = []
        for entry in entries:
            if entry.status not in (OPEN, APPROVED):
                continue
            title = " ".join(str(entry.field("title") or "").split())
            if title and title not in points:
                points.append(title)
        return points[:MAX_OPEN_POINTS]
    except SoftTimeLimitExceeded:
        raise
    except Exception:  # noqa: BLE001 - zonder verbeterpunten kan het advies ook
        logger.info("Monitoring: verbeterpunten voor het advies niet gelezen", exc_info=True)
        db.rollback()
        return []


def write_advice(data: AdviceInput, *, client: Any = None) -> str | None:
    """Het advies, of None (Claude niet ingesteld, fout of leeg antwoord)."""
    if not claude.is_configured():
        return None
    try:
        result = claude.parse_structured(
            system=SYSTEM,
            prompt=build_prompt(data),
            output_model=AdviceOut,
            effort=EFFORT,
            max_tokens=MAX_TOKENS,
            model=resolve_model("competitor_monitor"),
            client=client,
            timeout=TIMEOUT_SECONDS,
            max_retries=0,
        )
    except AnthropicServiceError as exc:
        logger.warning("Monitoring: advies mislukt (%s): %s", exc.code, exc.message)
        return None
    advice = " ".join(str(getattr(result.parsed, "advice", "") or "").split())
    if not advice:
        return None
    return advice[:MAX_ADVICE_CHARS]


__all__ = ["AdviceInput", "AdviceOut", "build_prompt", "open_points_for", "write_advice"]
