"""De titel waarmee Google een pagina van de klant toont (`facts["serp_title"]`).

Alleen lezen uit de database: geen API-aanroepen en geen kosten. De bronnen, in deze volgorde:

1. Monitoring (DataForSEO), tabel `competitor_monitor_runs`, kolom `keywords`: de meest
   recente run met een top 10. Per zoekwoord de gewone resultaten (`SerpEntry`: position, url,
   domain, title), ook die van de klant zelf. `source` = "dataforseo".
2. Concurrentieanalyse (SERP uit Ahrefs), tabel `competitor_analysis_pages`, kolom
   `serp_title`: pagina's op het klantdomein met een positie (de eigen doelpagina en andere
   pagina's van de klant), uit de nieuwste analyses; het zoekwoord komt uit
   `competitor_analysis_keywords`. `source` = "ahrefs". Vult alleen URL's aan die de
   monitoring niet heeft.

Staat een URL bij meer zoekwoorden, dan telt het zoekwoord met de beste positie. Zonder
opgeslagen resultaten voor de klant blijft `serp_title` None.
"""
from __future__ import annotations

from typing import Any, Iterable

from sqlalchemy.orm import Session

from app.db.models import CompetitorAnalysis, CompetitorAnalysisKeyword, CompetitorAnalysisPage, CompetitorMonitorRun
from app.features.launch_checklist.services.discovery import clean_url, is_internal, root_domain_of, url_key

SOURCE_DATAFORSEO = "dataforseo"
SOURCE_AHREFS = "ahrefs"
# Zoveel recente monitoring-runs bekijken om de nieuwste met een top 10 te vinden (een
# mislukte run heeft een lege lijst).
MAX_MONITOR_RUNS = 5
# Zoveel rijen uit de concurrentieanalyse (nieuwste analyses eerst).
MAX_ANALYSIS_ROWS = 2000
MAX_TITLE_CHARS = 300


def _entries(raw: Any) -> Iterable[tuple[str, str, str, int]]:
    """(zoekwoord, url, titel, positie) uit `competitor_monitor_runs.keywords`."""
    if not isinstance(raw, list):
        return
    for serp in raw:
        if not isinstance(serp, dict) or not isinstance(serp.get("results"), list):
            continue
        keyword = str(serp.get("keyword") or "").strip()
        for entry in serp["results"]:
            if not isinstance(entry, dict):
                continue
            position = entry.get("position")
            yield keyword, str(entry.get("url") or ""), str(entry.get("title") or ""), (
                position if isinstance(position, int) else 10_000)


def _add(found: dict[str, tuple[int, dict[str, Any]]], url: str, title: str, keyword: str, position: int,
         source: str, root_domain: str) -> None:
    title = " ".join(title.split())[:MAX_TITLE_CHARS]
    absolute = clean_url(url)
    if not title or not absolute or not is_internal(absolute, root_domain):
        return
    key = url_key(absolute)
    current = found.get(key)
    if current is None or position < current[0]:
        found[key] = (position, {"title": title, "source": source, "keyword": keyword or None})


def load_serp_titles(db: Session, customer_id: str, base_url: str) -> dict[str, dict[str, Any]]:
    """url_key → {"title", "source", "keyword"} voor de pagina's van de klant (zie de moduletekst)."""
    root_domain = root_domain_of(base_url) or ""
    if not customer_id or not root_domain:
        return {}

    monitor: dict[str, tuple[int, dict[str, Any]]] = {}
    runs = (
        db.query(CompetitorMonitorRun.keywords)
        .filter(CompetitorMonitorRun.customer_website_id == customer_id)
        .order_by(CompetitorMonitorRun.started_at.desc())
        .limit(MAX_MONITOR_RUNS)
        .all()
    )
    for (keywords,) in runs:
        for keyword, url, title, position in _entries(keywords):
            _add(monitor, url, title, keyword, position, SOURCE_DATAFORSEO, root_domain)
        if monitor:
            break  # alleen de nieuwste run met resultaten van de klant

    analysis: dict[str, tuple[int, dict[str, Any]]] = {}
    rows = (
        db.query(
            CompetitorAnalysisPage.url, CompetitorAnalysisPage.serp_title, CompetitorAnalysisPage.position,
            CompetitorAnalysisKeyword.keyword, CompetitorAnalysis.id,
        )
        .join(CompetitorAnalysisKeyword, CompetitorAnalysisKeyword.id == CompetitorAnalysisPage.keyword_id)
        .join(CompetitorAnalysis, CompetitorAnalysis.id == CompetitorAnalysisPage.analysis_id)
        .filter(
            CompetitorAnalysis.customer_website_id == customer_id,
            CompetitorAnalysisPage.serp_title.isnot(None),
            CompetitorAnalysisPage.position.isnot(None),
        )
        .order_by(CompetitorAnalysis.created_at.desc(), CompetitorAnalysisPage.position.asc())
        .limit(MAX_ANALYSIS_ROWS)
        .all()
    )
    # Nieuwste analyse eerst: een URL uit een oudere analyse vervangt hem niet meer.
    newest: dict[str, str] = {}
    for url, title, position, keyword, analysis_id in rows:
        absolute = clean_url(url or "")
        if not absolute:
            continue
        key = url_key(absolute)
        if newest.setdefault(key, analysis_id) != analysis_id:
            continue
        _add(analysis, url, title or "", keyword or "", int(position), SOURCE_AHREFS, root_domain)

    titles = {key: value for key, (_, value) in analysis.items()}
    titles.update({key: value for key, (_, value) in monitor.items()})
    return titles


def apply_serp_titles(records: Iterable[Any], titles: dict[str, dict[str, Any]]) -> int:
    """Zet `facts["serp_title"]` op elke geparste HTML-pagina; geeft het aantal gevonden titels.

    Gezocht op de eind-URL en op de opgevraagde URL. Niet geparste records krijgen niets.
    """
    count = 0
    for rec in records:
        if "heading_levels" not in rec.facts:
            continue
        keys = [url_key(u) for u in (rec.final_url, rec.url) if u]
        value = next((titles[k] for k in keys if k in titles), None)
        rec.facts["serp_title"] = dict(value) if value else None
        count += value is not None
    return count
