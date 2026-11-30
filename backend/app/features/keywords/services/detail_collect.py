"""Ophalen voor Zoekwoorden › Zoekwoorddetail: Ahrefs binnen een unit-budget en woorden tellen.

- `collect_overview`: `keywords_overview` met `KEYWORD_DETAIL_OVERVIEW_FIELDS` en 24 maanden
  historie (±92 units);
- `collect_serp`: `serp_overview` met `KEYWORD_DETAIL_SERP_FIELDS` (`SERP_FIELDS` + traffic) en
  `top_positions = TOP_N + SERP_EXTRA_POSITIONS` (±25 units per rij);
- de DR van de klant loopt via `opportunity_collect.collect_domain_rating` (alleen als de
  concurrentenscan of de zoekwoordkansen hem niet al hebben);
- `count_words`: de top 10 ophalen met `pipeline.fetch_and_extract` en dezelfde
  browser-herkansing als de concurrentieanalyse (geblokkeerd of te weinig tekst).

Elke Ahrefs-aanroep loopt via `collect.UnitBudget`: vooraf een schatting, achteraf de
werkelijke kosten. Past een stap niet, dan wordt hij overgeslagen (`budget.skipped`); bij een
Ahrefs-fout staat de fout tussen haakjes erachter. Een fout met een code uit `FATAL_CODES` wordt
doorgegooid. Geen databasecode.
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from typing import Any, Callable

from celery.exceptions import SoftTimeLimitExceeded

from app.core.config import settings
from app.features.competitor_analysis.services import pipeline
from app.features.competitor_analysis.services.google_serp import BrowserSession
from app.features.competitor_analysis.services.page_facts import is_unreadable
from app.features.keywords.detail_schemas import (
    HISTORY_MONTHS,
    SERP_ROWS_ESTIMATE,
    TOP_N,
    UNITS_OVERVIEW,
    UNITS_PER_SERP_ROW,
)
from app.features.keywords.services.collect import UnitBudget, _estimate
from app.features.keywords.services.detail_compute import overview_row
from app.features.keywords.services.gap_collect import FATAL_CODES
from app.services.ahrefs import client as ahrefs
from app.services.ahrefs.client import (
    KEYWORD_DETAIL_OVERVIEW_FIELDS,
    KEYWORD_DETAIL_SERP_FIELDS,
    SERP_EXTRA_POSITIONS,
    AhrefsResult,
    AhrefsServiceError,
)

logger = logging.getLogger(__name__)

OVERVIEW_STEP = "cijfers en maandhistorie van het zoekwoord"
SERP_STEP = "SERP (top 10, AI Overview, vragen en advertenties)"


def history_range(today: date) -> tuple[date, date]:
    """De laatste `HISTORY_MONTHS` volle maanden: eerste dag van de oudste tot de laatste dag
    van de vorige maand."""
    first_of_month = today.replace(day=1)
    index = first_of_month.year * 12 + (first_of_month.month - 1) - HISTORY_MONTHS
    return date(index // 12, index % 12 + 1, 1), first_of_month - timedelta(days=1)


def _skip(budget: UnitBudget, step: str, exc: AhrefsServiceError | None = None) -> None:
    budget.skipped.append(f"{step} ({exc})" if exc is not None else step)


def collect_overview(
    keyword: str, *, country: str, budget: UnitBudget, today: date | None = None
) -> dict[str, Any] | None:
    """De overview-rij van het zoekwoord (met `volume_monthly_history`); None als overgeslagen."""
    if not budget.allows(_estimate(1, UNITS_OVERVIEW)):
        _skip(budget, OVERVIEW_STEP)
        return None
    date_from, date_to = history_range(today or date.today())
    try:
        result = ahrefs.keywords_overview(
            [keyword], country=country, fields=KEYWORD_DETAIL_OVERVIEW_FIELDS,
            volume_monthly_date_from=date_from, volume_monthly_date_to=date_to,
        )
    except AhrefsServiceError as exc:
        if exc.code in FATAL_CODES:
            raise
        _skip(budget, OVERVIEW_STEP, exc)
        return None
    budget.add(result.units)
    return overview_row(result.rows, keyword)


def collect_serp(keyword: str, *, country: str, budget: UnitBudget) -> AhrefsResult | None:
    """De SERP van het zoekwoord; None als overgeslagen."""
    if not budget.allows(_estimate(SERP_ROWS_ESTIMATE, UNITS_PER_SERP_ROW)):
        _skip(budget, SERP_STEP)
        return None
    try:
        result = ahrefs.serp_overview(
            keyword, country=country, top_positions=TOP_N + SERP_EXTRA_POSITIONS,
            fields=KEYWORD_DETAIL_SERP_FIELDS,
        )
    except AhrefsServiceError as exc:
        if exc.code in FATAL_CODES:
            raise
        _skip(budget, SERP_STEP, exc)
        return None
    budget.add(result.units)
    return result


# --- woorden tellen --------------------------------------------------------------------------


def _words(outcome: pipeline.FetchOutcome | None) -> int | None:
    """Aantal woorden van een opgehaalde, leesbare pagina; anders None ("—")."""
    if outcome is None or outcome.status != "ok" or outcome.onpage is None or is_unreadable(outcome.onpage):
        return None
    return outcome.onpage.word_count


def _fetch_all(urls: list[str]) -> dict[str, pipeline.FetchOutcome]:
    outcomes: dict[str, pipeline.FetchOutcome] = {}
    workers = max(1, min(len(urls), int(settings.launch_scan_http_concurrency or 1)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {url: pool.submit(pipeline.fetch_and_extract, url) for url in urls}
        for url, future in futures.items():
            try:
                outcomes[url] = future.result()
            except SoftTimeLimitExceeded:
                raise
            except Exception as exc:  # noqa: BLE001 - `fetch_and_extract` gooit normaal niet
                outcomes[url] = pipeline.FetchOutcome(status="error", error=f"Ophalen mislukt ({type(exc).__name__}).")
    return outcomes


def _retry_in_browser(outcomes: dict[str, pipeline.FetchOutcome], beat: Callable[[], None]) -> None:
    """Eén herkansing via de browser voor geblokkeerde en te dunne pagina's (zoals de analyse):
    samen hooguit `MAX_BROWSER_RETRIES`; alleen vervangen als het beter is."""
    blocked = [url for url, o in outcomes.items() if o.status == "blocked"]
    thin = [url for url, o in outcomes.items() if pipeline.is_thin(o)]
    candidates = (blocked + thin)[: pipeline.MAX_BROWSER_RETRIES]
    if not candidates:
        return
    with BrowserSession() as browser:
        if not browser.available:
            logger.info("Zoekwoorddetail: browser-herkansing niet mogelijk (%s)", browser.start_error)
            return
        for url in candidates:
            beat()
            before = outcomes[url]
            html = browser.page_html(url, timeout=pipeline.BROWSER_RETRY_TIMEOUT_SECONDS)
            if not html:
                continue
            try:
                outcome = pipeline.outcome_from_html(html, url)
            except SoftTimeLimitExceeded:
                raise
            except Exception:  # noqa: BLE001 - dan blijft de eerste uitkomst staan
                continue
            if before.status == "blocked" or pipeline.richer(outcome, before):
                outcomes[url] = outcome


def count_words(urls: list[str], *, beat: Callable[[], None] = lambda: None) -> dict[str, int | None]:
    """Woorden per URL (zoals opgegeven); None als ophalen of uitlezen mislukte. Gooit nooit
    (behalve een time-out)."""
    unique = list(dict.fromkeys(u for u in urls if u))
    if not unique:
        return {}
    outcomes = _fetch_all(unique)
    beat()
    try:
        _retry_in_browser(outcomes, beat)
    except SoftTimeLimitExceeded:
        raise
    except Exception:  # noqa: BLE001 - de herkansing is een extraatje
        logger.exception("Zoekwoorddetail: browser-herkansing mislukt")
    return {url: _words(outcomes.get(url)) for url in unique}
