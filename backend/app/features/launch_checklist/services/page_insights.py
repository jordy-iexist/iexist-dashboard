"""Fase 3 › pagina › Concurrenten: de pagina vergelijken met de top 10 van het focuszoekwoord.

De stand staat in `launch_page_insights` (één rij per klant + URL + focuszoekwoord). `advance`
zet een run één stap verder; de Celery-taak staat in `worker/page_insights.py`.

1. `queued` → de top 10 uit Monitoring als het zoekwoord in de laatste geslaagde run staat (en
   die run nieuwer is dan onze vorige vergelijking, of er is nog geen vergelijking), met
   `source="monitoring"`. Anders een DataForSEO-taak posten (`post_tasks`) → `serp`, terugkomen
   na `runner.POLL_FIRST_SECONDS`.
2. `serp` → de uitslag ophalen (`get_task`); nog niet klaar en korter dan `runner.MAX_SERP_WAIT`
   geleden gepost: terugkomen na `runner.POLL_SECONDS`. Klaar: `organic_top10` en, als het
   resultaat ze bevat, de vragen van "Mensen vragen ook" → `fetching`.
3. `fetching` → nieuwe domeinen laten beoordelen (`runner.judge_new_domains`, net als in de
   Monitoring), eigen domein en uitgesloten domeinen eruit (`monitor_excluded_check` +
   `runner.competitor_pages`) en de concurrentpagina's parallel lezen
   (`pipeline.fetch_and_extract`) → `analyzing`.
4. `analyzing` → één Claude-aanroep voor de onderwerpen (`insights.build_keyword_prompt` met
   alleen de module "topics", `_TOPICS_RULES` en `KeywordOutTopics`; telling van
   `postprocess_keyword`) → `done`.

De vergelijkingstabel (jij / mediaan / top 3 / verschil) wordt bij het lezen berekend
(`comparison_rows`), zodat "Geen concurrent" meteen meetelt. De on-page van de eigen pagina komt
uit de opgeslagen pagina van de content-scan, niet uit een nieuwe ophaalpoging.

Een run die langer dan `STALE_AFTER` niets van zich liet horen, wordt bij het lezen `failed`.
"""
from __future__ import annotations

import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from statistics import median
from types import SimpleNamespace
from typing import Any, Callable

from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy.orm import Session, load_only

from app.db.models import CustomerWebsite, LaunchContentPage, LaunchPageInsight, LaunchScan
from app.features.competitor_analysis.services import comparison, insights
from app.features.competitor_analysis.services.page_facts import as_onpage, onpage_from_extract
from app.features.competitor_analysis.services.pipeline import FetchOutcome, fetch_and_extract
from app.features.competitor_monitor.schemas import KeywordSerp, SerpEntry
from app.features.competitor_monitor.services import history, runner, runs
from app.features.competitor_monitor.services.exclusions import monitor_excluded_check
from app.features.competitor_monitor.services.runner import Step
from app.features.customers.rankings import keyword_key
from app.features.keywords.mappers import customer_domain
from app.features.launch_checklist.services.content_checks import FIRST_PARAGRAPH_MAX_WORDS
from app.features.launch_checklist.services.discovery import url_key
from app.features.launch_checklist.services.page_sections import count_words, first_paragraph
from app.features.launch_checklist.services.scan_recovery import is_older_than
from app.services import dataforseo
from app.services.ai_models import resolve_model
from app.services.anthropic import client as claude
from app.services.anthropic.client import AnthropicServiceError
from app.services.dataforseo import DataForSeoServiceError

logger = logging.getLogger(__name__)

ACTIVE_STATUSES: tuple[str, ...] = ("queued", "serp", "fetching", "analyzing")
STALE_AFTER = timedelta(minutes=30)
FETCH_WORKERS = 6
MAX_PAA = 10
OWN_ID = "eigen-pagina"
TOPICS_FUNCTION = "content_page_topics"

STEP_TOTAL = 3
STEPS: dict[str, tuple[int, str]] = {
    "queued": (1, "Top 10 ophalen"),
    "serp": (1, "Top 10 ophalen"),
    "fetching": (2, "Pagina's van de concurrenten lezen"),
    "analyzing": (3, "Onderwerpen vergelijken"),
}

MESSAGES = {
    "no_keyword": "Deze pagina heeft nog geen focuszoekwoord. Kies eerst een focuszoekwoord.",
    "not_configured": "DataForSEO is niet gekoppeld: DATAFORSEO_LOGIN of DATAFORSEO_PASSWORD ontbreekt in de "
                      "backend-configuratie.",
    "not_posted": "DataForSEO heeft de zoekopdracht niet aangenomen: {detail}",
    "serp_error": "Er kwam geen top 10 binnen van DataForSEO: {detail}",
    "serp_timeout": "Geen uitslag van DataForSEO binnen een uur.",
    "no_results": "DataForSEO gaf geen gewone zoekresultaten terug voor dit zoekwoord.",
    "stale": "De vergelijking is onderbroken (bijvoorbeeld door een herstart van de server). Probeer het opnieuw.",
    "timeout": "De vergelijking duurde te lang en is afgebroken. Probeer het opnieuw.",
    "unexpected": "De vergelijking is mislukt door een onverwachte fout.",
    "topics_not_configured": "Claude is niet ingesteld (ANTHROPIC_API_KEY ontbreekt); de onderwerpen zijn niet "
                             "bepaald.",
    "topics_skipped": "Geen leesbare concurrentpagina's; de onderwerpen zijn niet bepaald.",
    "topics_error": "De onderwerpen konden niet worden bepaald: {detail}",
}

FetchFn = Callable[[str], FetchOutcome]


class InsightError(Exception):
    """Een fout die de run op `failed` zet, met een Nederlandse melding."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


# --- pagina's en rijen -------------------------------------------------------------------------


def latest_page(db: Session, customer_id: str, page_url: str) -> tuple[LaunchScan | None, LaunchContentPage | None]:
    """De nieuwste fase 3-scan van de klant (voltooid of in AI-analyse) en daarin de pagina met
    dezelfde URL. Een scan in AI-analyse telt mee: de analyse draait op die scan en de pagina's
    erin blijven de nieuwste, ook voor Concurrenten en Verbeteren."""
    scan = (
        db.query(LaunchScan)
        .filter(LaunchScan.customer_website_id == customer_id,
                LaunchScan.phase == 3,
                LaunchScan.status.in_(("completed", "analyzing")))
        .order_by(LaunchScan.created_at.desc())
        .first()
    )
    if scan is None:
        return None, None
    exact = (
        db.query(LaunchContentPage)
        .filter(LaunchContentPage.scan_id == scan.id, LaunchContentPage.url == page_url)
        .first()
    )
    if exact is not None:
        return scan, exact
    key = url_key(page_url)
    for row in (
        db.query(LaunchContentPage)
        .options(load_only(LaunchContentPage.id, LaunchContentPage.url))
        .filter(LaunchContentPage.scan_id == scan.id)
    ):
        if url_key(row.url) == key:
            return scan, db.get(LaunchContentPage, row.id)
    return scan, None


def find_row(db: Session, customer_id: str, page_url: str, keyword: str) -> LaunchPageInsight | None:
    return (
        db.query(LaunchPageInsight)
        .filter(LaunchPageInsight.customer_website_id == customer_id,
                LaunchPageInsight.url_key == url_key(page_url),
                LaunchPageInsight.keyword == keyword)
        .first()
    )


def get_or_create_row(db: Session, customer_id: str, page_url: str, keyword: str,
                      user_id: str | None = None) -> LaunchPageInsight:
    row = find_row(db, customer_id, page_url, keyword)
    if row is not None:
        return row
    now = _now()
    row = LaunchPageInsight(
        id=str(uuid.uuid4()), customer_website_id=customer_id, url_key=url_key(page_url), page_url=page_url,
        keyword=keyword, status="none", created_by=user_id, created_at=now, updated_at=now,
    )
    db.add(row)
    db.flush()
    return row


def is_active(row: LaunchPageInsight | None) -> bool:
    return row is not None and row.status in ACTIVE_STATUSES


def recover_stale(db: Session, row: LaunchPageInsight | None, *, now: datetime | None = None) -> bool:
    """Een actieve run zonder levensteken sinds `STALE_AFTER` → `failed`. Commit."""
    if not is_active(row) or not is_older_than(row.updated_at, STALE_AFTER, now=now):
        return False
    row.status = "failed"
    row.error = MESSAGES["stale"]
    row.updated_at = now or _now()
    db.commit()
    return True


def fail(db: Session, row: LaunchPageInsight, message: str) -> None:
    row.status = "failed"
    row.error = message[:1000]
    row.updated_at = _now()
    db.commit()


def monitor_serp(db: Session, customer_id: str, keyword: str) -> tuple[KeywordSerp | None, Any]:
    """De top 10 van dit zoekwoord uit de laatste geslaagde Monitoring-run, met die run."""
    key = keyword_key(keyword)
    run = runs.latest_done_run(db, customer_id)
    if not key or run is None:
        return None, None
    for serp in history.stored_serps(run.keywords):
        if keyword_key(serp.keyword) == key and serp.results:
            return serp, run
    return None, None


# --- pure hulpfuncties -------------------------------------------------------------------------


def people_also_ask(result: dict[str, Any] | None, limit: int = MAX_PAA) -> list[str]:
    """Vragen uit items van het type `people_also_ask` (alleen in de geavanceerde SERP van
    DataForSEO; de gewone uitslag die de client ophaalt bevat ze niet, dan is de lijst leeg)."""
    questions: list[str] = []
    for item in (result or {}).get("items") or []:
        if not isinstance(item, dict) or item.get("type") != "people_also_ask":
            continue
        for sub in item.get("items") or []:
            title = sub.get("title") if isinstance(sub, dict) else None
            if isinstance(title, str) and title.strip() and title.strip() not in questions:
                questions.append(title.strip())
    return questions[:limit]


def answer_first(paragraph: str | None) -> bool:
    """Heuristiek van `content_checks._answer_first`: er is een eerste alinea onder de H1 en die
    is niet langer dan `FIRST_PARAGRAPH_MAX_WORDS` woorden."""
    return bool(paragraph) and count_words(paragraph) <= FIRST_PARAGRAPH_MAX_WORDS


def own_onpage_of(page: LaunchContentPage) -> dict[str, Any]:
    """On-page van de eigen pagina uit de opgeslagen content-scan (dezelfde velden als `ContentExtract`)."""
    extract = SimpleNamespace(
        title=page.title, meta_description=page.meta_description,
        headings=[h for h in (page.headings or []) if isinstance(h, dict)],
        body_text=page.body_text or "", word_count=page.word_count or 0,
        images=[i for i in (page.images or []) if isinstance(i, dict)],
        links=[link for link in (page.links or []) if isinstance(link, dict)],
        signals=page.signals if isinstance(page.signals, dict) else {},
    )
    onpage = onpage_from_extract(extract).model_dump()
    onpage["answer_first"] = answer_first(page.first_paragraph)
    return onpage


def question_in_text(question: str, text: str) -> bool:
    """Staat de vraag (grotendeels) in de tekst? ≥ 70% van de woorden van 4+ letters komt erin voor."""
    words = [w.lower() for w in question.replace("?", " ").split() if len(w) >= 4]
    haystack = (text or "").lower()
    if not words:
        return False
    return sum(1 for w in words if w in haystack) / len(words) >= 0.7


@dataclass
class CmpPage:
    """Paginarij met de attributen die `comparison` verwacht (zie de module-docstring daar)."""

    id: str
    url: str
    domain: str
    position: int | None
    is_own: bool
    is_excluded: bool
    fetch_status: str | None
    onpage: Any
    answer_first: bool | None = None
    exclude_reason: str | None = None
    page_type: str | None = None
    refdomains: int | None = None
    domain_rating: int | None = None
    lcp_ms: int | None = None


def comparison_pages(
    entries: list[dict[str, Any]],
    own_onpage: dict[str, Any] | None,
    own_url: str,
    is_excluded: Callable[[str], bool],
) -> list[CmpPage]:
    """Concurrenten uit `serp` plus de eigen pagina. Resultaten van het eigen domein vallen weg
    (ook uit de korte id's P1, P2, ... in de Claude-prompt); de eigen pagina komt uit `own_onpage`."""
    pages: list[CmpPage] = []
    for entry in entries:
        if entry.get("is_own"):
            continue
        pages.append(CmpPage(
            id=str(entry.get("url")), url=str(entry.get("url")), domain=str(entry.get("domain") or ""),
            position=entry.get("position"), is_own=False, is_excluded=is_excluded(str(entry.get("domain") or "")),
            fetch_status=entry.get("fetch_status"), onpage=entry.get("onpage"),
            answer_first=entry.get("answer_first"),
        ))
    if own_onpage is not None:
        pages.append(CmpPage(
            id=OWN_ID, url=own_url, domain="", position=None, is_own=True, is_excluded=False,
            fetch_status="ok", onpage=own_onpage, answer_first=own_onpage.get("answer_first"),
        ))
    return pages


# Getallen: (sleutel, label, waarde uit OnPage/CmpPage, ondergrens van het verschil voor rood).
_NUMBER_EXTRA: tuple[tuple[str, str, Callable[[CmpPage], float | None], float], ...] = (
    ("images", "Afbeeldingen", lambda p: float(as_onpage(p.onpage).images), 2),
    ("internal_links", "Interne links", lambda p: float(as_onpage(p.onpage).internal_links), 3),
)
TITLE_MIN_CHARS = 30
TITLE_MAX_CHARS = 60
LABELS = {
    "words": "Woorden", "h2_count": "H2-koppen", "faq": "FAQ", "answer_first": "Antwoord eerst",
    "images": "Afbeeldingen", "internal_links": "Interne links", "title_length": "Lengte title",
    "schema": "Schema",
}
ORDER = ("words", "h2_count", "faq", "answer_first", "images", "internal_links", "title_length", "schema")


def _mid(values: list[float], minimum: int) -> float | None:
    return round(float(median(values)), 1) if len(values) >= minimum else None


def _title_length(page: CmpPage) -> float | None:
    onpage = as_onpage(page.onpage)
    return float(len((onpage.title or "").strip())) if onpage is not None else None


def comparison_rows(pages: list[CmpPage]) -> list[dict[str, Any]]:
    """De tabel jij / mediaan / top 3 / verschil.

    Woorden, H2's, FAQ en schema met `comparison.median_row`/`flags`. Afbeeldingen, interne links,
    lengte van de title en antwoord-eerst met dezelfde regels (mediaan vanaf
    `comparison.MIN_MEDIAN_VALUES` waarden, rood onder 75% van de mediaan én minstens de
    ondergrens; een ja/nee-punt is rood als de eigen pagina het mist en minstens de helft van de
    concurrenten het heeft). De title is rood buiten 30–60 tekens. `top3` is de mediaan (ja/nee:
    het aantal) van de eerste drie meegetelde concurrenten. Ja/nee-rijen: `median` = aantal
    meegetelde concurrenten met het kenmerk, `total` = aantal meegetelde concurrenten.
    """
    med = comparison.median_row(pages)
    own = comparison.own_page(pages)
    red = comparison.flags(own, med)
    usable = [p for p in comparison.counted_competitors(pages) if comparison.onpage_usable(p)]
    top3 = usable[:3]
    own_ok = own is not None and comparison.onpage_usable(own)
    own_m = comparison.metrics(own) if own_ok else {}
    minimum = comparison.MIN_MEDIAN_VALUES

    def number_row(key: str, own_value: float | None, values: list[float], top_values: list[float],
                   med_value: float | None, flag: bool) -> dict[str, Any]:
        diff = round(own_value - med_value, 1) if own_value is not None and med_value is not None else None
        return {"key": key, "label": LABELS[key], "kind": "number", "own": own_value, "median": med_value,
                "top3": _mid(top_values, 1), "diff": diff, "flag": flag, "total": len(values),
                "top3_total": len(top_values)}

    def bool_row(key: str, own_value: bool | None, has: Callable[[CmpPage], bool], flag: bool) -> dict[str, Any]:
        return {"key": key, "label": LABELS[key], "kind": "bool", "own": own_value,
                "median": float(sum(1 for p in usable if has(p))), "top3": float(sum(1 for p in top3 if has(p))),
                "diff": None, "flag": flag, "total": len(usable), "top3_total": len(top3)}

    def onpage_values(pages_: list[CmpPage], key: str) -> list[float]:
        return [float(comparison.metrics(p)[key]) for p in pages_ if comparison.metrics(p)[key] is not None]

    rows: dict[str, dict[str, Any]] = {}
    for key in ("words", "h2_count"):
        rows[key] = number_row(key, float(own_m[key]) if own_m.get(key) is not None else None,
                               onpage_values(usable, key), onpage_values(top3, key),
                               getattr(med, key), red[key])
    rows["faq"] = bool_row("faq", own_m.get("faq") if own_ok else None,
                           lambda p: bool(as_onpage(p.onpage).has_faq), red["faq"])
    rows["schema"] = bool_row("schema", own_m.get("schema") if own_ok else None,
                              lambda p: bool(comparison.content_schema_types(as_onpage(p.onpage).schema_types)),
                              red["schema"])

    af_count = sum(1 for p in usable if p.answer_first)
    own_af = bool(own.answer_first) if own_ok and own.answer_first is not None else None
    rows["answer_first"] = bool_row(
        "answer_first", own_af, lambda p: bool(p.answer_first),
        own_af is False and len(usable) >= minimum and af_count >= len(usable) * comparison.PRESENCE_SHARE,
    )

    for key, _label, getter, gap in _NUMBER_EXTRA:
        values = [getter(p) for p in usable]
        top_values = [getter(p) for p in top3]
        med_value = _mid(values, minimum)
        own_value = getter(own) if own_ok else None
        flag = (own_value is not None and med_value is not None
                and own_value < med_value * comparison.BELOW_MEDIAN_RATIO and med_value - own_value >= gap)
        rows[key] = number_row(key, own_value, values, top_values, med_value, flag)

    values = [v for v in (_title_length(p) for p in usable) if v is not None]
    top_values = [v for v in (_title_length(p) for p in top3) if v is not None]
    own_title = _title_length(own) if own_ok else None
    rows["title_length"] = number_row(
        "title_length", own_title, values, top_values, _mid(values, minimum),
        own_title is not None and not (TITLE_MIN_CHARS <= own_title <= TITLE_MAX_CHARS),
    )
    return [rows[key] for key in ORDER]


# --- stappen ------------------------------------------------------------------------------------


def start(db: Session, row: LaunchPageInsight, *, fresh: bool, user_id: str | None) -> None:
    """Zet de rij klaar voor een nieuwe run (`queued`). Commit."""
    row.status = "queued"
    row.error = None
    row.serp_task = {"fresh": bool(fresh)}
    row.created_by = user_id or row.created_by
    row.updated_at = _now()
    db.commit()


def _entries_with_own(entries: list[dict[str, Any]], own: str) -> list[dict[str, Any]]:
    return [{**entry, "is_own": runner.is_own_domain(str(entry.get("domain") or ""), own)} for entry in entries]


def _step_queued(db: Session, row: LaunchPageInsight, customer: CustomerWebsite, *, client: Any) -> Step:
    task = row.serp_task if isinstance(row.serp_task, dict) else {}
    own = customer_domain(customer)
    if not task.get("fresh"):
        serp, run = monitor_serp(db, customer.id, row.keyword)
        moment = _as_utc(run.finished_at or run.started_at) if run is not None else None
        fetched = _as_utc(row.fetched_at)
        if serp is not None and (fetched is None or (moment is not None and moment > fetched)):
            row.serp = _entries_with_own([entry.model_dump() for entry in serp.results], own)
            row.source = "monitoring"
            row.paa = []
            row.serp_task = {**task, "monitor_run_id": run.id,
                             "monitor_checked_at": moment.isoformat() if moment else None}
            row.status = "fetching"
            row.updated_at = _now()
            db.commit()
            return Step("continue")
    if not dataforseo.is_configured():
        raise InsightError(MESSAGES["not_configured"])
    posted = dataforseo.post_tasks([row.keyword], tag=row.id, client=client)
    first = posted[0] if posted else None
    if first is None or not first.task_id:
        raise InsightError(MESSAGES["not_posted"].format(detail=(first.error if first else None) or "onbekende fout"))
    row.serp_task = {"fresh": bool(task.get("fresh")), "posted_at": _now().isoformat(), "task_id": first.task_id,
                     "cost": first.cost}
    row.status = "serp"
    row.updated_at = _now()
    db.commit()
    return Step("wait", runner.POLL_FIRST_SECONDS)


def _step_serp(db: Session, row: LaunchPageInsight, customer: CustomerWebsite, *, client: Any) -> Step:
    task = dict(row.serp_task or {})
    posted_at = runner._parse_time(task.get("posted_at")) or _as_utc(row.updated_at) or _now()
    within = _now() - posted_at < runner.MAX_SERP_WAIT
    try:
        result = dataforseo.get_task(str(task.get("task_id") or ""), client=client)
    except DataForSeoServiceError as exc:
        if exc.code in runner.TRANSIENT_CODES and within:
            row.updated_at = _now()
            db.commit()
            return Step("wait", runner.POLL_SECONDS)
        raise
    if result.state == "pending":
        if not within:
            raise InsightError(MESSAGES["serp_timeout"])
        row.updated_at = _now()
        db.commit()
        return Step("wait", runner.POLL_SECONDS)
    if result.state == "error":
        raise InsightError(MESSAGES["serp_error"].format(detail=result.error or "onbekende fout"))
    top = dataforseo.organic_top10(result.result)
    if not top.entries:
        raise InsightError(MESSAGES["no_results"])
    row.serp = _entries_with_own(top.entries, customer_domain(customer))
    row.paa = people_also_ask(result.result)
    row.source = "dataforseo"
    row.serp_task = {**task, "cost": round(float(task.get("cost") or 0) + result.cost, 4), "skipped": top.skipped}
    row.status = "fetching"
    row.updated_at = _now()
    db.commit()
    return Step("continue")


def _fetch_all(urls: list[str], fetch: FetchFn, workers: int = FETCH_WORKERS) -> dict[str, FetchOutcome]:
    if not urls:
        return {}
    out: dict[str, FetchOutcome] = {}
    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(urls)))) as pool:
        futures = {url: pool.submit(fetch, url) for url in urls}
        for url, future in futures.items():
            try:
                out[url] = future.result()
            except SoftTimeLimitExceeded:
                raise
            except Exception as exc:  # noqa: BLE001 - een pagina mag de run niet laten vallen
                out[url] = FetchOutcome(status="error", error=f"Ophalen mislukt ({type(exc).__name__}).")
    return out


def _step_fetch(
    db: Session, row: LaunchPageInsight, customer: CustomerWebsite, *,
    fetch: FetchFn, classify: Any, homepage_fetch: Any,
) -> dict[str, str]:
    """Domeinen beoordelen, uitsluiten en de concurrentpagina's lezen. Geeft URL → tekst terug
    (alleen in het geheugen; de tekst wordt niet bewaard)."""
    own = customer_domain(customer)
    entries = [dict(e) for e in row.serp or [] if isinstance(e, dict)]
    serp = KeywordSerp(keyword=row.keyword, results=[
        SerpEntry(position=e["position"], url=e["url"], domain=e.get("domain") or "", title=e.get("title"))
        for e in entries if e.get("url") and isinstance(e.get("position"), int)
    ])
    shim = SimpleNamespace(id=row.id, keywords=[serp.model_dump()], updated_at=None)
    try:
        runner.judge_new_domains(db, shim, customer, classify=classify, fetch=homepage_fetch)
    except SoftTimeLimitExceeded:
        raise
    except Exception as exc:  # noqa: BLE001 - beoordelen is een extraatje
        db.rollback()
        logger.warning("Pagina-vergelijking %s: domeinen niet beoordeeld (%s)", row.id, type(exc).__name__)
    is_excluded = monitor_excluded_check(db, customer)
    targets = runner.competitor_pages([serp], own, is_excluded)
    row.updated_at = _now()
    db.commit()

    fetched = _fetch_all(list(targets), fetch)
    texts: dict[str, str] = {}
    for entry in entries:
        entry["excluded"] = not entry.get("is_own") and is_excluded(str(entry.get("domain") or ""))
        outcome = fetched.get(entry.get("url"))
        if outcome is None:
            entry.update(fetch_status=None, fetch_error=None, onpage=None, answer_first=None)
            continue
        entry.update(
            fetch_status=outcome.status, fetch_error=outcome.error,
            onpage=outcome.onpage.model_dump() if outcome.onpage is not None else None,
            answer_first=answer_first(first_paragraph(outcome.text)) if outcome.status == "ok" else None,
        )
        if outcome.status == "ok" and outcome.text:
            texts[entry["url"]] = outcome.text
    row.serp = entries
    row.status = "analyzing"
    row.updated_at = _now()
    db.commit()
    return texts


TopicsCall = Callable[..., Any]


def _step_analyze(
    db: Session, row: LaunchPageInsight, customer: CustomerWebsite, page: LaunchContentPage | None,
    texts: dict[str, str], *, topics_call: TopicsCall | None,
) -> None:
    own_onpage = own_onpage_of(page) if page is not None else None
    row.own_onpage = own_onpage
    pages = comparison_pages([e for e in row.serp or [] if isinstance(e, dict)], own_onpage,
                             page.url if page is not None else row.page_url,
                             monitor_excluded_check(db, customer))
    all_texts = dict(texts)
    if page is not None and page.body_text:
        all_texts[OWN_ID] = page.body_text
    paa = [q for q in row.paa or [] if isinstance(q, str)]
    prepared = insights.build_keyword_prompt(
        keyword=row.keyword, pages=pages, texts=all_texts, modules=["topics"], top_n=10, paa=paa,
        customer_domain=customer_domain(customer),
    )
    topics: dict[str, Any]
    missing: list[dict[str, Any]] = []
    if not prepared.competitor_ids:
        topics = {"state": "skipped", "message": MESSAGES["topics_skipped"], "items": []}
    elif topics_call is None and not claude.is_configured():
        topics = {"state": "not_configured", "message": MESSAGES["topics_not_configured"], "items": []}
    else:
        call = topics_call or claude.parse_structured
        try:
            result = call(
                system=prepared.system, prompt=prepared.prompt, output_model=prepared.output_model,
                effort=insights.ANALYZE_EFFORT, max_tokens=insights.ANALYZE_MAX_TOKENS,
                model=resolve_model(TOPICS_FUNCTION),
            )
        except AnthropicServiceError as exc:
            if exc.code == "not_configured":
                topics = {"state": "not_configured", "message": MESSAGES["topics_not_configured"], "items": []}
            else:
                topics = {"state": "error", "message": MESSAGES["topics_error"].format(detail=exc.message),
                          "items": []}
        else:
            found = insights.postprocess_keyword(result.parsed, prepared, usage=result.usage, model=result.model)
            topics = {
                "state": "ok", "message": found.message,
                "items": [{"topic": t.topic, "kind": t.kind, "covered": t.covered, "total": t.total,
                           "own_covers": t.own_covers} for t in found.topics],
                "serp_summary": found.serp_summary, "search_intent": found.search_intent,
                "usage": dict(result.usage or {}), "model": result.model,
                "cost_usd": claude.cost_usd(result.usage or {}, result.model),
            }
            missing = [m.model_dump() for m in found.missing_topics]
    row.topics = topics
    row.missing_topics = missing
    row.status = "done"
    row.error = None
    row.fetched_at = _now()
    row.updated_at = _now()
    db.commit()


def advance(
    db: Session,
    row: LaunchPageInsight,
    *,
    client: Any = None,
    fetch: FetchFn = fetch_and_extract,
    homepage_fetch: Any = None,
    classify: Any = None,
    topics_call: TopicsCall | None = None,
) -> Step:
    """Zet de run zo ver mogelijk door. "wait" = later terugkomen, "done" = klaar.

    `InsightError` en `DataForSeoServiceError` gaan naar de aanroeper (die zet `failed`).
    `homepage_fetch`: zie `runner.judge_new_domains` (de taak geeft `fetch_snapshot` mee).
    """
    customer = db.get(CustomerWebsite, row.customer_website_id)
    if customer is None:
        raise InsightError(MESSAGES["unexpected"])
    if row.status == "queued":
        step = _step_queued(db, row, customer, client=client)
        if step.state == "wait":
            return step
    if row.status == "serp":
        step = _step_serp(db, row, customer, client=client)
        if step.state == "wait":
            return step
    if row.status in ("fetching", "analyzing"):
        texts = _step_fetch(db, row, customer, fetch=fetch, classify=classify, homepage_fetch=homepage_fetch)
        _, page = latest_page(db, customer.id, row.page_url)
        _step_analyze(db, row, customer, page, texts, topics_call=topics_call)
    return Step("done")


# --- weergave -----------------------------------------------------------------------------------


def step_of(row: LaunchPageInsight | None) -> dict[str, Any] | None:
    if not is_active(row):
        return None
    n, label = STEPS[row.status]
    return {"n": n, "total": STEP_TOTAL, "label": label}


def _top10_item(entry: dict[str, Any], is_excluded: Callable[[str], bool]) -> dict[str, Any]:
    onpage = as_onpage(entry.get("onpage")) if entry.get("fetch_status") == "ok" else None
    is_own = bool(entry.get("is_own"))
    return {
        "position": entry.get("position"),
        "url": entry.get("url"),
        "domain": entry.get("domain") or "",
        "title": entry.get("title"),
        "words": onpage.word_count if onpage is not None else None,
        "h2": onpage.h2_count if onpage is not None else None,
        "fetch_status": entry.get("fetch_status"),
        "fetch_error": entry.get("fetch_error"),
        "excluded": (not is_own) and is_excluded(str(entry.get("domain") or "")),
        "is_own": is_own,
    }


def view(
    db: Session,
    customer: CustomerWebsite,
    page: LaunchContentPage,
    row: LaunchPageInsight | None,
) -> dict[str, Any]:
    """Het antwoord van `GET /content-pages/{id}/competitors` (zie `PageCompetitorsResponse`)."""
    keyword = (page.focus_keyword or "").strip() or None
    own = customer_domain(customer)
    is_excluded = monitor_excluded_check(db, customer)
    out: dict[str, Any] = {
        "keyword": keyword, "status": row.status if row is not None else "none",
        "error": row.error if row is not None else None, "source": row.source if row is not None else None,
        "fetched_at": row.fetched_at if row is not None else None, "step": step_of(row),
        "monitor_top10": None, "monitor_checked_at": None, "top10": [], "comparison": [],
        "topics": {"missing": [], "covered": [], "state": None, "message": None}, "paa": [],
    }
    if keyword is None:
        return out
    serp, run = monitor_serp(db, customer.id, keyword)
    if serp is not None:
        out["monitor_top10"] = [_top10_item(e, is_excluded)
                                for e in _entries_with_own([r.model_dump() for r in serp.results], own)]
        moment = run.finished_at or run.started_at
        out["monitor_checked_at"] = _as_utc(moment)
    if row is None:
        return out
    entries = [e for e in row.serp or [] if isinstance(e, dict)]
    out["top10"] = [_top10_item(e, is_excluded) for e in entries]
    if row.own_onpage is not None or row.fetched_at is not None:
        own_onpage = row.own_onpage if isinstance(row.own_onpage, dict) else None
        if own_onpage is None and page is not None:
            own_onpage = own_onpage_of(page)
        out["comparison"] = comparison_rows(comparison_pages(entries, own_onpage, page.url, is_excluded))
    topics = row.topics if isinstance(row.topics, dict) else {}
    out["topics"] = {
        "missing": [{"topic": m.get("topic"), "covered": m.get("covered"), "total": m.get("total")}
                    for m in row.missing_topics or [] if isinstance(m, dict)],
        "covered": [t.get("topic") for t in topics.get("items") or [] if isinstance(t, dict) and t.get("own_covers")],
        "state": topics.get("state"),
        "message": topics.get("message"),
    }
    out["paa"] = [{"question": q, "in_text": question_in_text(q, page.body_text or "")}
                  for q in row.paa or [] if isinstance(q, str)]
    return out


__all__ = [
    "ACTIVE_STATUSES",
    "CmpPage",
    "InsightError",
    "MESSAGES",
    "STALE_AFTER",
    "advance",
    "answer_first",
    "comparison_pages",
    "comparison_rows",
    "fail",
    "find_row",
    "get_or_create_row",
    "is_active",
    "latest_page",
    "monitor_serp",
    "own_onpage_of",
    "people_also_ask",
    "recover_stale",
    "start",
    "step_of",
    "view",
]
