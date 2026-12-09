"""De stappen van één run van de concurrentmonitoring (zonder Celery; de taak staat in `worker/run.py`).

`advance` zet de run één stap verder en zegt of de taak later terug moet komen:

1. `queued` → zoekwoorden uit `competitor_monitor_settings.keywords`, SERP-taken posten bij
   DataForSEO (`post_serps`) → `serps`, terugkomen na `POLL_FIRST_SECONDS`.
2. `serps` → de uitslagen ophalen die klaar zijn (`poll_serps`). Nog niet alles binnen en minder
   dan `MAX_SERP_WAIT` sinds het posten: terugkomen na `POLL_SECONDS`. Daarna de top 10 per
   zoekwoord met de positie van de klant (uit dezelfde uitslag) in `runs.keywords` → `pages`.
3. `pages` → eerst laat Claude de domeinen uit de top 10 beoordelen die nog nergens een keuze of
   oordeel hebben (`judge_new_domains`, één keer per domein per klant). Dan concurrenten filteren
   (eigen domein en uitgesloten domeinen, zie `exclusions.py`), elke URL één keer ophalen,
   vergelijken met de vorige snapshot, impact en samenvatting (`process_pages`), daarna het
   AI-advies (`advise_changes`) → `done`.

De allereerste geslaagde run van een klant is de nulmeting: snapshots opslaan, geen wijzigingen.
Elke stap werkt het levensteken (`updated_at`) bij; zie `runs.STALE_RUN_AFTER`.
"""
from __future__ import annotations

import logging
import time
import uuid
from urllib.parse import urlsplit
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy.orm import Session

from app.db.models import (
    CompetitorMonitorChange,
    CompetitorMonitorPage,
    CompetitorMonitorRun,
    CompetitorMonitorSettings,
    CustomerKeywordOpportunities,
    CustomerKeywordResearch,
    CustomerWebsite,
)
from app.features.competitor_analysis.services.page_facts import MIN_READABLE_WORDS
from app.features.competitor_monitor.schemas import (
    MAX_ADVICE_PER_RUN,
    ChangeDetail,
    ChangeKeyword,
    DomainJudgment,
    KeywordSerp,
    PageSnapshot,
    RunPage,
    RunStats,
    SerpEntry,
)
from app.features.competitor_monitor.services import advice as advice_service
from app.features.competitor_monitor.services.diff import content_change, new_competitor_detail, title_meta_change
from app.features.competitor_monitor.services.exclusions import load_sources, monitor_excluded_check
from app.features.competitor_monitor.services.impact import IMPACT_RANK, impact_of
from app.features.competitor_monitor.services.selection import research_candidates, stored_keywords
from app.features.competitor_monitor.services.snapshot import fetch_snapshot
from app.features.competitor_monitor.services.summary import summarize
from app.features.customers.profile import parse_profile
from app.features.customers.rankings import keyword_key
from app.features.keywords.mappers import customer_domain
from app.features.keywords.opportunity_mappers import snapshot_of as opportunity_snapshot_of
from app.features.keywords.schemas import Candidate, DomainClass
from app.features.keywords.services import ai as keyword_ai
from app.services import dataforseo
from app.services.anthropic import client as claude
from app.services.dataforseo import DataForSeoServiceError

logger = logging.getLogger(__name__)

POLL_FIRST_SECONDS = 180
POLL_SECONDS = 90
MAX_SERP_WAIT = timedelta(hours=1)
# Tegelijk op te halen pagina's (verschillende domeinen; één klant-run tegelijk per worker-slot).
FETCH_WORKERS = 6
# Levensteken na zoveel opgehaalde pagina's.
LIFESIGN_EVERY = 20
# Na zoveel seconden in de stap `pages` geen nieuwe adviezen meer (de taak heeft een harde grens).
ADVICE_DEADLINE_SECONDS = 2400

# Hooguit zoveel domeinen per Claude-aanroep bij het beoordelen (de output past dan ruim).
JUDGE_BATCH = 100

# Tijdelijke fouten bij het pollen: de taak blijft "pending" en wordt de volgende keer opnieuw gevraagd.
TRANSIENT_CODES = frozenset({"timeout", "connection_error", "rate_limited", "dataforseo_error"})

MESSAGES = {
    "no_keywords": "Er zijn geen zoekwoorden gekozen om te volgen. Kies eerst zoekwoorden.",
    "no_website": "Deze klant heeft nog geen website-adres. Vul het adres in bij het klantprofiel.",
    "no_tasks": "DataForSEO heeft geen enkele zoekopdracht aangenomen: {detail}",
    "no_serps": "Er is geen enkele top 10 binnengekomen van DataForSEO: {detail}",
    "serp_timeout": "Geen uitslag van DataForSEO binnen een uur.",
    "unexpected": "De controle is mislukt door een onverwachte fout.",
}

FetchFn = Callable[[str], "tuple[PageSnapshot | None, str | None]"]
AdviseFn = Callable[[advice_service.AdviceInput], "str | None"]
# Zelfde vorm als `keywords.services.ai.classify_domains`.
ClassifyFn = Callable[..., "tuple[dict[str, DomainClass], dict, str | None]"]


@dataclass(frozen=True)
class Step:
    """Uitkomst van `advance`: "wait" (terugkomen na `countdown` seconden) of "done"."""

    state: str
    countdown: int = 0


class RunError(Exception):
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


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return _as_utc(datetime.fromisoformat(value))
    except ValueError:
        return None


def _stats(run: CompetitorMonitorRun) -> RunStats:
    try:
        return RunStats.model_validate(run.stats or {})
    except (ValueError, TypeError):
        return RunStats()


def _save_stats(run: CompetitorMonitorRun, stats: RunStats) -> None:
    run.stats = stats.model_dump()


def _touch(db: Session, run: CompetitorMonitorRun) -> None:
    run.updated_at = _now()
    db.commit()


# --- pure hulpfuncties -----------------------------------------------------------------------


def is_own_domain(domain: str, own: str) -> bool:
    """Het eigen domein of een subdomein ervan."""
    return bool(own) and (domain == own or domain.endswith(f".{own}"))


def customer_position(entries: list[SerpEntry], own: str) -> tuple[int | None, str | None]:
    """Positie en pagina van de klant in de top 10; (None, None) = buiten de top 10."""
    for entry in sorted(entries, key=lambda e: e.position):
        if is_own_domain(entry.domain, own):
            return entry.position, entry.url
    return None, None


def keyword_serp(keyword: str, entries: list[dict[str, Any]], own: str) -> KeywordSerp:
    results = [SerpEntry.model_validate(entry) for entry in entries]
    position, url = customer_position(results, own)
    return KeywordSerp(keyword=keyword, customer_position=position, customer_url=url, results=results)


def competitor_pages(
    serps: list[KeywordSerp], own: str, is_excluded: Callable[[str], bool]
) -> dict[str, dict[str, Any]]:
    """Per concurrent-URL het domein en de zoekwoorden (beste positie eerst), zonder het eigen
    domein en zonder uitgesloten domeinen. De volgorde is die van de beste positie."""
    pages: dict[str, dict[str, Any]] = {}
    for serp in serps:
        for entry in serp.results:
            if is_own_domain(entry.domain, own) or is_excluded(entry.domain):
                continue
            page = pages.setdefault(entry.url, {"domain": entry.domain, "keywords": {}})
            key = keyword_key(serp.keyword)
            current = page["keywords"].get(key)
            if current is None or entry.position < current.position:
                page["keywords"][key] = ChangeKeyword(
                    keyword=serp.keyword, position=entry.position, customer_position=serp.customer_position,
                )
    out: dict[str, dict[str, Any]] = {}
    for url, page in pages.items():
        keywords = sorted(page["keywords"].values(), key=lambda k: (k.position, keyword_key(k.keyword)))
        out[url] = {"domain": page["domain"], "keywords": keywords}
    return dict(sorted(out.items(), key=lambda item: (item[1]["keywords"][0].position, item[0])))


def compare(
    before: PageSnapshot | None,
    after: PageSnapshot | None,
    *,
    compared_at: datetime | None,
) -> list[tuple[str, ChangeDetail]]:
    """Wijzigingen tussen twee snapshots van dezelfde pagina (content en/of title/meta).

    Geen vergelijking als een van beide ontbreekt. De inhoud wordt alleen vergeleken als beide
    versies leesbaar zijn (minstens `MIN_READABLE_WORDS` woorden), anders geeft een pagina die met
    JavaScript wordt opgebouwd steeds valse wijzigingen.
    """
    if before is None or after is None:
        return []
    changes: list[tuple[str, ChangeDetail]] = []
    if before.words >= MIN_READABLE_WORDS and after.words >= MIN_READABLE_WORDS:
        content = content_change(before, after, compared_at=compared_at)
        if content is not None:
            changes.append(("content", content))
    title_meta = title_meta_change(before, after, compared_at=compared_at)
    if title_meta is not None:
        changes.append(("title_meta", title_meta))
    return changes


# --- stap 1: SERP-taken posten ---------------------------------------------------------------


def post_serps(db: Session, run: CompetitorMonitorRun, *, client: Any = None) -> Step:
    """Zoekwoorden uit de instellingen posten; daarna status `serps`."""
    settings_row = db.get(CompetitorMonitorSettings, run.customer_website_id)
    keywords = [item.keyword for item in stored_keywords(settings_row.keywords if settings_row else None)]
    if not keywords:
        raise RunError(MESSAGES["no_keywords"])
    posted = dataforseo.post_tasks(keywords, tag=run.id, client=client)
    tasks = [
        {"keyword": p.keyword, "task_id": p.task_id, "cost": p.cost,
         "state": "pending" if p.task_id else "error", "error": p.error, "results": [], "skipped": 0}
        for p in posted
    ]
    stats = _stats(run)
    stats.keywords = len(keywords)
    stats.serp_cost_usd = round(sum(p.cost for p in posted), 4)
    _save_stats(run, stats)
    if not any(task["state"] == "pending" for task in tasks):
        detail = next((t["error"] for t in tasks if t["error"]), "onbekende fout")
        run.serp_tasks = {"posted_at": _now().isoformat(), "tasks": tasks}
        raise RunError(MESSAGES["no_tasks"].format(detail=detail))
    run.serp_tasks = {"posted_at": _now().isoformat(), "tasks": tasks}
    run.status = "serps"
    run.updated_at = _now()
    db.commit()
    return Step("wait", POLL_FIRST_SECONDS)


# --- stap 2: uitslagen ophalen ---------------------------------------------------------------


def poll_serps(db: Session, run: CompetitorMonitorRun, customer: CustomerWebsite, *, client: Any = None) -> Step:
    """Uitslagen ophalen die klaar zijn. "wait" als er nog taken lopen (binnen het uur), anders
    "continue" met de top 10 in `run.keywords` en status `pages`."""
    stored = dict(run.serp_tasks or {})
    tasks = [dict(task) for task in stored.get("tasks") or [] if isinstance(task, dict)]
    for task in tasks:
        if task.get("state") != "pending" or not task.get("task_id"):
            continue
        try:
            result = dataforseo.get_task(task["task_id"], client=client)
        except DataForSeoServiceError as exc:
            if exc.code in TRANSIENT_CODES:
                logger.info("Monitoring: taak %s nog niet opgehaald (%s)", task["task_id"], exc.code)
                continue
            raise
        if result.state == "pending":
            continue
        if result.state == "error":
            task.update(state="error", error=result.error)
            continue
        top = dataforseo.organic_top10(result.result)
        task.update(state="ready", results=top.entries, skipped=top.skipped, error=None)
    stored["tasks"] = tasks
    run.serp_tasks = stored

    pending = [task for task in tasks if task.get("state") == "pending"]
    posted_at = _parse_time(stored.get("posted_at")) or _as_utc(run.started_at) or _now()
    if pending and _now() - posted_at < MAX_SERP_WAIT:
        run.updated_at = _now()
        db.commit()
        return Step("wait", POLL_SECONDS)
    for task in pending:
        task.update(state="error", error=MESSAGES["serp_timeout"])
    run.serp_tasks = {**stored, "tasks": tasks}

    own = customer_domain(customer)
    serps = [keyword_serp(task["keyword"], task.get("results") or [], own)
             for task in tasks if task.get("state") == "ready"]
    stats = _stats(run)
    stats.serps = len(serps)
    stats.skipped_urls = sum(int(task.get("skipped") or 0) for task in tasks)
    _save_stats(run, stats)
    run.keywords = [serp.model_dump() for serp in serps]
    if not serps:
        detail = next((t.get("error") for t in tasks if t.get("error")), "onbekende fout")
        raise RunError(MESSAGES["no_serps"].format(detail=detail))
    run.status = "pages"
    run.updated_at = _now()
    db.commit()
    return Step("continue")


# --- stap 3: pagina's ophalen en vergelijken -------------------------------------------------


def _titled_path(url: str, title: str | None) -> str:
    """Titel met het pad ervoor ("/blog/…: titel"): een ranglijst op het blog van een aanbieder
    is iets anders dan een ranglijstsite. Pad eerst en kort, want de titel wordt afgekapt."""
    title = " ".join((title or "").split())
    if not title:
        return ""
    segments = [part for part in urlsplit(url or "").path.split("/") if part]
    if not segments:
        return title
    path = "/" + "/".join(segment[:30] for segment in segments[:2]) + ("/…" if len(segments) > 2 else "/")
    return f"{path}: {title}"


def judge_candidates(serps: list[KeywordSerp], own: str, is_known: Callable[[str], bool]) -> list[Candidate]:
    """Domeinen uit de top 10 die nog geen keuze of oordeel hebben, met hun SERP-titels en het
    aantal gevolgde zoekwoorden waarop ze in de top 10 staan; meest gedeelde eerst."""
    found: dict[str, dict[str, Any]] = {}
    for serp in serps:
        for entry in serp.results:
            domain = entry.domain
            if not domain or is_own_domain(domain, own) or is_known(domain):
                continue
            item = found.setdefault(domain, {"keywords": set(), "titles": []})
            item["keywords"].add(keyword_key(serp.keyword))
            title = _titled_path(entry.url, entry.title)
            if title and title not in item["titles"]:
                item["titles"].append(title)
    candidates = [
        Candidate(domain=domain, origin="tracked", domain_rating=None, shared=len(item["keywords"]),
                  titles=item["titles"][:keyword_ai.MAX_TITLES])
        for domain, item in found.items()
    ]
    return sorted(candidates, key=lambda c: (-c.shared, c.domain))


def homepage_line(snapshot: PageSnapshot | None) -> str:
    """"homepage: titel — omschrijving", of "" als de homepage niets bruikbaars gaf."""
    if snapshot is None:
        return ""
    title = " ".join((snapshot.title or snapshot.h1 or "").split())
    meta = " ".join((snapshot.meta_description or "").split())
    text = " — ".join(part for part in (title, meta) if part)
    return f"homepage: {text}" if text else ""


def with_homepages(
    db: Session, run: CompetitorMonitorRun, candidates: list[Candidate], fetch: FetchFn
) -> list[Candidate]:
    """Zet de homepage (titel + omschrijving) vóór de SERP-titels van elke kandidaat. Een
    homepage die niet op te halen is, wordt overgeslagen."""
    urls = {f"https://{c.domain}/": c.domain for c in candidates}
    fetched = fetch_all(db, run, list(urls), fetch)
    lines = {domain: homepage_line(fetched.get(url, (None, None))[0]) for url, domain in urls.items()}
    out: list[Candidate] = []
    for candidate in candidates:
        line = lines.get(candidate.domain)
        titles = ([line] if line else []) + list(candidate.titles)
        out.append(candidate.model_copy(update={"titles": titles[:keyword_ai.MAX_TITLES]}))
    return out


def judge_new_domains(
    db: Session,
    run: CompetitorMonitorRun,
    customer: CustomerWebsite,
    *,
    classify: ClassifyFn | None = None,
    fetch: FetchFn | None = None,
) -> int:
    """Claude laat beoordelen of nieuwe domeinen uit de top 10 concurrenten zijn; het oordeel gaat
    in `competitor_monitor_settings.domain_judgments`. Commit. Geeft het aantal beoordeelde
    domeinen terug.

    Met `fetch` wordt eerst de homepage van elk nieuw domein opgehaald: de titel daarvan zegt meer
    over het bedrijf dan één pagina uit Google (een ranglijst op het blog van een bureau maakt dat
    bureau geen ranglijstsite).

    Lukt het niet (Claude niet ingesteld of een fout), dan wordt er niets bewaard: de volgende run
    probeert het opnieuw en tot die tijd telt het domein als concurrent. Een run valt hierdoor nooit
    om. Zonder `classify` wordt `keywords.services.ai.classify_domains` gebruikt (alleen als Claude
    is ingesteld).
    """
    settings_row = db.get(CompetitorMonitorSettings, customer.id)
    if settings_row is None:
        logger.info("Monitoring: geen instellingen voor klant %s; domeinen niet beoordeeld", customer.id)
        return 0
    own = customer_domain(customer)
    serps = [KeywordSerp.model_validate(raw) for raw in run.keywords or [] if isinstance(raw, dict)]
    candidates = judge_candidates(serps, own, load_sources(db, customer.id).is_known)
    if not candidates:
        return 0
    if classify is None:
        if not claude.is_configured():
            logger.info("Monitoring: Claude niet ingesteld; %d domein(en) van klant %s niet beoordeeld",
                        len(candidates), customer.id)
            return 0
        classify = keyword_ai.classify_domains
    if fetch is not None:
        candidates = with_homepages(db, run, candidates, fetch)

    profile = parse_profile(customer.profile)
    judged: dict[str, DomainClass] = {}
    for start in range(0, len(candidates), JUDGE_BATCH):
        batch = candidates[start:start + JUDGE_BATCH]
        try:
            result, usage, model = classify(batch, customer_domain=own, company_type=profile.company_type,
                                            service_area=profile.service_area)
        except SoftTimeLimitExceeded:
            raise
        except Exception as exc:  # noqa: BLE001 - beoordelen is een extraatje; de run gaat door
            logger.warning("Monitoring: domeinen van klant %s niet beoordeeld (%s: %s)",
                           customer.id, type(exc).__name__, getattr(exc, "code", exc))
            break
        judged.update(result)
        logger.info("Monitoring: %d domein(en) beoordeeld voor run %s (%s tokens in, %s uit, $%.4f)",
                    len(result), run.id, (usage or {}).get("input_tokens"), (usage or {}).get("output_tokens"),
                    claude.cost_usd(usage or {}, model))
    if not judged:
        return 0

    now = _now()
    stored = dict(settings_row.domain_judgments) if isinstance(settings_row.domain_judgments, dict) else {}
    for domain, value in judged.items():
        stored[domain] = DomainJudgment(
            is_competitor=not value.is_aggregator, reason=value.reason or None, judged_at=now,
        ).model_dump(mode="json")
    settings_row.domain_judgments = stored
    run.updated_at = now
    db.commit()
    return len(judged)


def _opportunity_keys(db: Session, customer: CustomerWebsite) -> set[str]:
    snapshot = opportunity_snapshot_of(db.get(CustomerKeywordOpportunities, customer.id))
    if snapshot is None or snapshot.customer_domain != customer_domain(customer):
        return set()
    keys: set[str] = set()
    for item in snapshot.opportunities:
        keys.add(keyword_key(item.keyword))
        keys.update(keyword_key(variant.keyword) for variant in item.variants)
    return keys


def is_baseline(db: Session, run: CompetitorMonitorRun) -> bool:
    """Geen eerdere geslaagde run van deze klant: dit is de nulmeting."""
    return db.query(CompetitorMonitorRun.id).filter(
        CompetitorMonitorRun.customer_website_id == run.customer_website_id,
        CompetitorMonitorRun.status == "done",
        CompetitorMonitorRun.id != run.id,
    ).first() is None


def fetch_all(
    db: Session, run: CompetitorMonitorRun, urls: list[str], fetch: FetchFn, *, workers: int = FETCH_WORKERS
) -> dict[str, tuple[PageSnapshot | None, str | None]]:
    """Elke URL één keer ophalen (een paar tegelijk); levensteken om de `LIFESIGN_EVERY` pagina's."""
    results: dict[str, tuple[PageSnapshot | None, str | None]] = {}
    if not urls:
        return results
    pool = ThreadPoolExecutor(max_workers=max(1, workers))
    try:
        futures = {pool.submit(fetch, url): url for url in urls}
        pending = set(futures)
        done_since_touch = 0
        while pending:
            finished, pending = wait(pending, return_when=FIRST_COMPLETED)
            for future in finished:
                url = futures[future]
                try:
                    results[url] = future.result()
                except Exception as exc:  # noqa: BLE001 - een pagina mag de run niet laten vallen
                    results[url] = (None, f"Ophalen mislukt ({type(exc).__name__}).")
                done_since_touch += 1
            if done_since_touch >= LIFESIGN_EVERY:
                _touch(db, run)
                done_since_touch = 0
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return results


def _snapshot(value: Any) -> PageSnapshot | None:
    if not isinstance(value, dict):
        return None
    try:
        return PageSnapshot.model_validate(value)
    except (ValueError, TypeError):
        return None


def process_pages(
    db: Session,
    run: CompetitorMonitorRun,
    customer: CustomerWebsite,
    *,
    fetch: FetchFn = fetch_snapshot,
    workers: int = FETCH_WORKERS,
    classify: ClassifyFn | None = None,
) -> list[CompetitorMonitorChange]:
    """Nieuwe domeinen laten beoordelen, pagina's ophalen, snapshots bijwerken en wijzigingen
    aanmaken (geen bij de nulmeting). Uitgesloten domeinen worden niet opgehaald. De ophaalstatus
    per pagina (met de reden als het niet lukte) gaat in `run.pages`. Commit."""
    judge_new_domains(db, run, customer, classify=classify, fetch=fetch)
    own = customer_domain(customer)
    serps = [KeywordSerp.model_validate(raw) for raw in run.keywords or [] if isinstance(raw, dict)]
    pages = competitor_pages(serps, own, monitor_excluded_check(db, customer))
    existing = {
        row.url: row for row in
        db.query(CompetitorMonitorPage).filter(CompetitorMonitorPage.customer_website_id == customer.id).all()
    }
    known_domains = {row.domain for row in existing.values()}
    baseline = is_baseline(db, run)
    opportunity_keys = _opportunity_keys(db, customer) if not baseline else set()

    fetched = fetch_all(db, run, list(pages), fetch, workers=workers)
    now = _now()
    stats = _stats(run)
    changes: list[CompetitorMonitorChange] = []
    page_status: list[RunPage] = []
    for url, page in pages.items():
        snapshot, error = fetched.get(url, (None, None))
        if snapshot is not None:
            stats.pages_ok += 1
        else:
            stats.pages_blocked += 1
        domain, keywords = page["domain"], page["keywords"]
        page_status.append(RunPage(url=url, domain=domain, ok=snapshot is not None,
                                   error=None if snapshot is not None else (error or None)))
        found: list[tuple[str, ChangeDetail]] = []
        row = existing.get(url)
        if row is None:
            db.add(CompetitorMonitorPage(
                id=str(uuid.uuid4()), customer_website_id=customer.id, url=url, domain=domain,
                snapshot=snapshot.model_dump() if snapshot is not None else None,
                fetched_at=now if snapshot is not None else None, first_seen_at=now, last_seen_at=now,
            ))
            if not baseline:
                opportunity = any(keyword_key(k.keyword) in opportunity_keys for k in keywords)
                found.append(("new_competitor", new_competitor_detail(
                    known_domain=domain in known_domains, opportunity=opportunity)))
        else:
            if not baseline:
                found = compare(_snapshot(row.snapshot), snapshot, compared_at=_as_utc(row.fetched_at))
            if snapshot is not None:
                row.snapshot = snapshot.model_dump()
                row.fetched_at = now
            row.domain = domain
            row.last_seen_at = now
        for kind, detail in found:
            change = CompetitorMonitorChange(
                id=str(uuid.uuid4()), customer_website_id=customer.id, run_id=run.id, kind=kind,
                impact=impact_of(kind, keywords, change_pct=detail.change_pct), domain=domain, url=url,
                keywords=[k.model_dump() for k in keywords],
                summary=summarize(kind, url=url, domain=domain, detail=detail, keywords=keywords),
                detail=detail.model_dump(mode="json"), advice=None, status="open", work_item_id=None,
                detected_at=now, updated_at=now,
            )
            db.add(change)
            changes.append(change)
    stats.changes = len(changes)
    _save_stats(run, stats)
    run.pages = [item.model_dump() for item in page_status]
    run.updated_at = _now()
    db.commit()
    return changes


# --- stap 4: advies --------------------------------------------------------------------------


def _change_keywords(change: CompetitorMonitorChange) -> list[ChangeKeyword]:
    out = []
    for raw in change.keywords or []:
        try:
            out.append(ChangeKeyword.model_validate(raw))
        except (ValueError, TypeError):
            continue
    return out


def _best_position(change: CompetitorMonitorChange) -> int:
    keywords = _change_keywords(change)
    return min((k.position for k in keywords), default=99)


def advice_order(changes: list[CompetitorMonitorChange]) -> list[CompetitorMonitorChange]:
    """Hoog, middel, laag; daarbinnen de beste positie eerst."""
    return sorted(changes, key=lambda c: (IMPACT_RANK.get(c.impact, 3), _best_position(c), c.url, c.kind))


def advise_changes(
    db: Session,
    run: CompetitorMonitorRun,
    customer: CustomerWebsite,
    changes: list[CompetitorMonitorChange],
    *,
    advise: AdviseFn | None = None,
    deadline: float | None = None,
    limit: int = MAX_ADVICE_PER_RUN,
) -> int:
    """Hooguit `limit` adviezen (hoog en middel eerst). Een mislukt advies blijft leeg. Commit per
    advies (ook het levensteken). Geeft het aantal aanroepen terug."""
    advise = advise or advice_service.write_advice
    serps = {keyword_key(s.keyword): s for s in
             (KeywordSerp.model_validate(raw) for raw in run.keywords or [] if isinstance(raw, dict))}
    research = {c.key: c.url for c in research_candidates(db.get(CustomerKeywordResearch, customer.id)) if c.url}
    own = customer_domain(customer)
    points_cache: dict[str, list[str]] = {}
    stats = _stats(run)
    calls = 0
    for change in advice_order(changes)[:limit]:
        if deadline is not None and time.monotonic() > deadline:
            logger.info("Monitoring: adviestijd op voor run %s na %d advies(en)", run.id, calls)
            break
        keywords = _change_keywords(change)
        customer_url, source = None, None
        for keyword in keywords:
            serp = serps.get(keyword_key(keyword.keyword))
            if serp is not None and serp.customer_url:
                customer_url, source = serp.customer_url, "serp"
                break
        if customer_url is None:
            for keyword in keywords:
                if research.get(keyword_key(keyword.keyword)):
                    customer_url, source = research[keyword_key(keyword.keyword)], "research"
                    break
        if customer_url and customer_url not in points_cache:
            points_cache[customer_url] = advice_service.open_points_for(db, customer.id, customer_url)
        try:
            detail = ChangeDetail.model_validate(change.detail or {})
        except (ValueError, TypeError):
            detail = ChangeDetail()
        data = advice_service.AdviceInput(
            kind=change.kind, domain=change.domain, url=change.url, summary=change.summary, detail=detail,
            keywords=keywords, customer_domain=own, customer_url=customer_url, customer_url_source=source,
            open_points=points_cache.get(customer_url or "", []),
        )
        calls += 1
        try:
            text = advise(data)
        except SoftTimeLimitExceeded:
            raise
        except Exception:  # noqa: BLE001 - advies is een extraatje; de run gaat door
            logger.exception("Monitoring: advies voor wijziging %s mislukt", change.id)
            text = None
        if text:
            change.advice = text
        stats.advice_calls = calls
        _save_stats(run, stats)
        run.updated_at = _now()
        db.commit()
    return calls


# --- alles samen -----------------------------------------------------------------------------


def finish(db: Session, run: CompetitorMonitorRun) -> None:
    now = _now()
    run.status = "done"
    run.error = None
    run.finished_at = now
    run.updated_at = now
    db.commit()


def advance(
    db: Session,
    run: CompetitorMonitorRun,
    *,
    client: Any = None,
    fetch: FetchFn = fetch_snapshot,
    advise: AdviseFn | None = None,
    workers: int = FETCH_WORKERS,
    classify: ClassifyFn | None = None,
) -> Step:
    """Zet de run zo ver mogelijk door. "wait" = later terugkomen; "done" = klaar (of niets te
    doen). `RunError` en `DataForSeoServiceError` gaan naar de aanroeper (die zet `failed`)."""
    customer = db.get(CustomerWebsite, run.customer_website_id)
    if customer is None:
        raise RunError("Deze klant bestaat niet meer.")
    if not customer_domain(customer):
        raise RunError(MESSAGES["no_website"])
    if run.status == "queued":
        return post_serps(db, run, client=client)
    if run.status == "serps":
        step = poll_serps(db, run, customer, client=client)
        if step.state == "wait":
            return step
    if run.status == "pages":
        started = time.monotonic()
        changes = process_pages(db, run, customer, fetch=fetch, workers=workers, classify=classify)
        if changes:
            try:
                advise_changes(db, run, customer, changes, advise=advise,
                               deadline=started + ADVICE_DEADLINE_SECONDS)
            except SoftTimeLimitExceeded:
                # De wijzigingen staan er al; zonder (alle) adviezen is de run toch klaar.
                logger.warning("Monitoring: tijdslimiet tijdens het advies van run %s", run.id)
                db.rollback()
        finish(db, run)
    return Step("done")


__all__ = [
    "MESSAGES",
    "RunError",
    "Step",
    "advance",
    "advice_order",
    "advise_changes",
    "compare",
    "competitor_pages",
    "customer_position",
    "fetch_all",
    "is_baseline",
    "is_own_domain",
    "judge_candidates",
    "judge_new_domains",
    "keyword_serp",
    "poll_serps",
    "post_serps",
    "process_pages",
]
