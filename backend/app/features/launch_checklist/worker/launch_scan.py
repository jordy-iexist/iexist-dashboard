"""Celery-task: livegang fase 1 (Nulmeting & AI scan)."""
from __future__ import annotations

import asyncio
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from celery.utils.log import get_task_logger

from app.agents import AGENTS, run_agent
from app.agents.nulmeting.tools import NulmetingContext
from app.core.config import settings
from app.db.models import CustomerWebsite, LaunchScan, LaunchScanIssue, LaunchScanPage
from app.db.session import SessionLocal
from app.features.launch_checklist.services import ahrefs_enrich, prt_enrich
from app.features.launch_checklist.services.ai_checks import run_ai_checks
from app.features.launch_checklist.services.discovery import (
    FALLBACK_SITEMAP_WARNING,
    crawl_warning,
    discover_from_sitemaps,
    url_key,
    uses_fallback,
)
from app.features.launch_checklist.services.golive_checks import (
    blocked_summary,
    blocked_warning,
    refused_majority,
)
from app.features.launch_checklist.services.inventory import (
    BLOCKED_RETRY_WAIT_SECONDS,
    PageRecord,
    images_unchecked_warning,
    is_blocked_for_retry,
    run_inventory,
)
from app.features.launch_checklist.services.issue_state import (
    previous_issue_state,
    with_carried_state,
)
from app.features.launch_checklist.services.issues import generate_issues
from app.features.launch_checklist.services.pagespeed import measure_vitals
from app.features.launch_checklist.services.scan_changes import discovery_fields
from app.features.launch_checklist.services.scan_recovery import heartbeat
from app.features.launch_checklist.services.serp_titles import apply_serp_titles, load_serp_titles
from app.features.launch_checklist.services.sitemap_monitor import enable_after_first_nulmeting
from app.features.launch_checklist.services.stats import build_summary_stats
from app.services.ahrefs import is_configured as ahrefs_is_configured
from app.worker.celery_app import celery_app

logger = get_task_logger(__name__)


def queue_browser_check(scan_id: str) -> None:
    """Browsercontrole klaarzetten en inplannen (`worker/browser_check.py`); gooit nooit een fout."""
    try:
        from app.features.launch_checklist.worker.browser_check import queue_after_nulmeting

        queue_after_nulmeting(scan_id)
    except Exception as exc:  # ook een importfout mag de voltooide nulmeting niet raken
        logger.warning("Browsercontrole na scan %s niet gestart: %s", scan_id, exc)

STOPPED_STATUSES = {"canceled", "deleted"}
# Meldingen tijdens de scan: de scanner moest een andere naam gebruiken, of haalt
# tegengehouden pagina's aan het eind van de inventaris rustiger opnieuw op.
FALLBACK_USER_AGENT_WARNING = (
    "De website verbreekt de verbinding met de scanner onder zijn gewone naam. De scan gebruikt "
    "daarom een andere naam en loopt daarmee door."
)
_PAGE_FIELDS = {c.key for c in LaunchScanPage.__table__.columns} - {"id", "scan_id", "created_at"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _current_status(scan_id: str) -> str:
    with SessionLocal() as db:
        row = db.query(LaunchScan.status).filter(LaunchScan.id == scan_id).first()
        return "deleted" if row is None else str(row[0] or "").lower()


def _is_stopped(scan_id: str) -> bool:
    return _current_status(scan_id) in STOPPED_STATUSES


def _update(scan_id: str, **fields: Any) -> None:
    """Werk de scan bij, behalve als hij inmiddels geannuleerd is."""
    fields["updated_at"] = _now()
    with SessionLocal() as db:
        db.query(LaunchScan).filter(
            LaunchScan.id == scan_id, LaunchScan.status != "canceled"
        ).update(fields, synchronize_session=False)
        db.commit()


def _enrich_with_proranktracker(base_url: str, warnings: list[str]) -> dict[str, Any]:
    """ProRankTracker-snapshot (AI-zichtbaarheid) van de klantsite; altijd een dict met een `state`.

    Zonder token, of als de site niet in AI-tracking staat, komt er geen waarschuwing
    bij de scan: dat is voor de meeste klanten de gewone situatie. Alleen echte
    fouten worden gemeld. Gebruikt door fase 1, 2 en 4.
    """
    snapshot = prt_enrich.collect(base_url)
    if snapshot["state"] == "error":
        warnings.append(f"ProRankTracker: {snapshot.get('message') or 'data niet opgehaald'}")
    return snapshot


def _proranktracker_step(scan_id: str, base_url: str, warnings: list[str]) -> dict[str, Any]:
    """`_enrich_with_proranktracker` met vangnet: een fout laat de scan nooit mislukken."""
    try:
        return _enrich_with_proranktracker(base_url, warnings)
    except SoftTimeLimitExceeded:  # time-out niet inslikken: de buitenste handler rondt af
        raise
    except Exception as exc:  # ProRankTracker is een verrijking: de scan gaat zonder door
        logger.warning("ProRankTracker-verrijking faalde voor scan %s: %s", scan_id, exc)
        warnings.append(f"ProRankTracker-data niet opgehaald: {exc}")
        return prt_enrich.empty_snapshot("error", message="ProRankTracker-data is niet opgehaald.")


def _blocked_retry_warning(count: int) -> str:
    subject, them = ("1 pagina werd", "die") if count == 1 else (f"{count} pagina's werden", "ze")
    return (
        f"{subject} tegengehouden (403, 429, 503 of een verbroken verbinding). De scanner "
        f"wacht {BLOCKED_RETRY_WAIT_SECONDS} seconden en probeert {them} daarna rustiger opnieuw."
    )


def _blocked_retry_result(recovered: int, count: int) -> str:
    return f"{recovered} van de {count} tegengehouden pagina's zijn bij de tweede poging alsnog opgehaald."


def _serp_title_step(scan_id: str, customer_id: str | None, base_url: str, records: list[PageRecord]) -> None:
    """`facts["serp_title"]` uit opgeslagen zoekresultaten van de klant (`serp_titles`: alleen
    lezen, geen kosten). Een verrijking: een fout laat de scan nooit mislukken. Gebruikt door
    fase 1, fase 4 en de sitemap-monitor."""
    if not customer_id:
        return
    try:
        with SessionLocal() as db:
            titles = load_serp_titles(db, customer_id, base_url)
        apply_serp_titles(records, titles)
    except SoftTimeLimitExceeded:  # time-out niet inslikken: de buitenste handler rondt af
        raise
    except Exception as exc:
        logger.warning("Titels uit de zoekresultaten niet geladen voor scan %s: %s", scan_id, exc)


def _record_to_row(scan_id: str, rec: PageRecord) -> LaunchScanPage:
    data = {k: v for k, v in asdict(rec).items() if k in _PAGE_FIELDS}
    return LaunchScanPage(id=str(uuid.uuid4()), scan_id=scan_id, **data)


def _enrich_with_ahrefs(scan_id: str, records: list[PageRecord], warnings: list[str]) -> dict[str, Any] | None:
    """Zet verkeer en backlinks uit Ahrefs op de records en haal onbekende URL's op.

    URL's die Ahrefs kent maar de crawl niet vond (oude of gewijzigde URL's)
    worden aan `records` toegevoegd, zodat een 404 daarop een actiepunt wordt.
    """
    if not ahrefs_is_configured():
        warnings.append("AHREFS_API_KEY ontbreekt: geen verkeers- en backlinkdata uit Ahrefs.")
        return None
    with SessionLocal() as db:
        scan = db.get(LaunchScan, scan_id)
        if scan is None:
            return None
        snapshot = ahrefs_enrich.load_snapshot(db, scan)
    warnings.extend(f"Ahrefs: {error}" for error in snapshot.errors)

    unknown = ahrefs_enrich.merge_into_records(records, snapshot)
    if unknown and not _is_stopped(scan_id):
        # Tot 300 extra URL's: levensteken per batch, anders lijkt de scan vastgelopen (scan_recovery).
        def on_extra(_batch: list[PageRecord]) -> bool:
            _update(scan_id)
            return not _is_stopped(scan_id)

        extra = asyncio.run(
            run_inventory(
                seed_urls=unknown,
                in_sitemap=False,
                follow_links=False,
                max_pages=len(unknown),
                concurrency=settings.launch_scan_http_concurrency,
                on_batch=on_extra,
                on_progress=heartbeat(lambda: _update(scan_id)),
            )
        )
        ahrefs_enrich.mark_extra_records(extra, snapshot)
        records.extend(extra)
    return ahrefs_enrich.scan_summary(snapshot, records)


def _vitals_candidates(pages: list[LaunchScanPage], base_url: str, limit: int) -> list[LaunchScanPage]:
    candidates = [
        p for p in pages
        if p.indexable is True and p.status_code == 200 and not p.redirect_chain
        and "html" in (p.content_type or "").lower()
    ]
    home_key = url_key(base_url.rstrip("/") + "/")
    # Homepage eerst, daarna ondiepe (belangrijkere) pagina's.
    candidates.sort(key=lambda p: (url_key(p.url) != home_key, p.path.count("/"), len(p.path)))
    return candidates[:limit]


@celery_app.task(
    bind=True,
    name="app.worker.tasks.run_launch_scan_task",
    soft_time_limit=3300,
    time_limit=3600,
)
def run_launch_scan_task(self, scan_id: str) -> None:
    warnings: list[str] = []
    with SessionLocal() as db:
        scan = db.get(LaunchScan, scan_id)
        # 'failed' vóór de start: de scan is als vastgelopen hersteld terwijl de taak nog in de
        # wachtrij stond (scan_recovery); dan niet alsnog beginnen.
        if scan is None or str(scan.status).lower() in STOPPED_STATUSES | {"failed"}:
            logger.info("Launch scan %s niet gevonden of geannuleerd.", scan_id)
            return
        customer = db.get(CustomerWebsite, scan.customer_website_id)
        customer_id = scan.customer_website_id
        base_url = scan.base_url
        max_pages = int(scan.max_pages or 500)
        vitals_max = int(scan.vitals_max_pages or 0)
        user_id = scan.created_by
        customer_name = customer.name if customer else base_url
        fallback_sitemap_url = customer.sitemap_url if customer else None

    def note_fallback() -> bool:
        """Melding (één keer) als de scanner voor deze site de tweede naam gebruikt; True als hij nieuw is."""
        if uses_fallback(base_url) and FALLBACK_USER_AGENT_WARNING not in warnings:
            warnings.append(FALLBACK_USER_AGENT_WARNING)
            return True
        return False

    try:
        # 1. Discovery
        _update(scan_id, status="discovering")
        discovery = discover_from_sitemaps(
            base_url,
            max_urls=max_pages,
            on_progress=heartbeat(lambda: _update(scan_id)),
            fallback_sitemap_url=fallback_sitemap_url,
        )
        if discovery.urls:
            source, seeds, follow = "sitemap", discovery.urls, False
            if discovery.used_fallback:
                warnings.append(FALLBACK_SITEMAP_WARNING)
            if discovery.skipped_due_to_limit:
                warnings.append(
                    f"Sitemap bevat {discovery.skipped_due_to_limit} URL's meer dan het maximum van {max_pages}."
                )
        else:
            source, seeds, follow = "crawl", [base_url], True
            warnings.append(crawl_warning(discovery))
        note_fallback()
        _update(
            scan_id,
            status="inventory",
            discovery_source=source,
            total_urls=len(seeds) if not follow else 0,
            warnings=warnings,
            # Voor het overzicht "Wijzigingen" (robots.txt en aantal sitemap-URL's).
            **discovery_fields(discovery),
        )
        if _is_stopped(scan_id):
            return

        # 2. Inventaris
        progress = {"done": 0, "failed": 0}
        # Aantal tegengehouden pagina's in de ronde aan het eind van de inventaris (0 = geen ronde).
        retry = {"count": 0}
        # Afbeeldingen die door een grens van de afbeeldingsronde niet op grootte gecontroleerd zijn.
        unchecked_images: list[str] = []

        def on_batch(batch: list[PageRecord]) -> bool:
            progress["done"] += len(batch)
            progress["failed"] += len([r for r in batch if r.error])
            extra = {"warnings": warnings} if note_fallback() else {}
            _update(scan_id, inventoried_urls=progress["done"], failed_urls=progress["failed"], **extra)
            return not _is_stopped(scan_id)

        def on_blocked_retry(count: int) -> None:
            # Direct wegschrijven: het scherm toont de melding tijdens de scan.
            retry["count"] = count
            note_fallback()
            warnings.append(_blocked_retry_warning(count))
            _update(scan_id, warnings=warnings)

        records = asyncio.run(
            run_inventory(
                seed_urls=seeds,
                in_sitemap=(source == "sitemap"),
                follow_links=follow,
                max_pages=max_pages,
                concurrency=settings.launch_scan_http_concurrency,
                on_batch=on_batch,
                on_progress=heartbeat(lambda: _update(scan_id)),
                on_blocked_retry=on_blocked_retry,
                # Afbeeldingen (grootte) en scripts/stylesheets (status, grootte CSS): zie _check_images.
                check_images=True,
                on_images_unchecked=lambda count, reason: unchecked_images.append(
                    images_unchecked_warning(count, reason)
                ),
                lastmods=discovery.lastmod,
            )
        )
        if _is_stopped(scan_id):
            return
        note_fallback()
        if retry["count"]:
            # De tussenmelding ("probeert ze daarna rustiger opnieuw") vervangen door de uitkomst.
            # Records worden alleen vervangen als ze niet meer tegengehouden zijn, dus wat nu nog
            # tegengehouden is, hoort bij de pagina's uit de ronde.
            recovered = retry["count"] - len([r for r in records if is_blocked_for_retry(r)])
            notice = _blocked_retry_warning(retry["count"])
            warnings = [
                _blocked_retry_result(recovered, retry["count"]) if w == notice else w for w in warnings
            ]
        if refused_majority(records):
            # "Geen sitemap gevonden" komt dan door de weigering; die melding klopt niet.
            warnings = [w for w in warnings if w != crawl_warning(discovery)]
        block_warning = blocked_warning(records)
        # Cijfers bij de blokkade-melding voor `summary_stats["blocked"]`; pas bij de kerncijfers
        # (stap 5) weggeschreven, zodat `summary_stats` nooit half gevuld is.
        blocked_stats = blocked_summary(records) if block_warning else None
        if block_warning:
            warnings.append(block_warning)
        warnings.extend(unchecked_images)
        _update(
            scan_id,
            warnings=warnings,
            failed_urls=len([r for r in records if r.error]),
        )

        # 3. AI-checks (gebruikt de in-memory records van de eigen crawl)
        ai_checks = run_ai_checks(
            base_url=base_url,
            robots_txt=discovery.robots_txt,
            robots_status=discovery.robots_status,
            sitemaps=discovery.sitemaps,
            records=records,
        )

        # 3b. Ahrefs: verkeer en backlinks per URL, plus URL's die de crawl niet vond.
        # Na de AI-checks, zodat die extra URL's de schema-dekking niet vertekenen.
        ahrefs_summary: dict[str, Any] | None = None
        try:
            ahrefs_summary = _enrich_with_ahrefs(scan_id, records, warnings)
        except SoftTimeLimitExceeded:  # time-out niet inslikken: de buitenste handler rondt af
            raise
        except Exception as exc:  # Ahrefs is een verrijking: de scan gaat zonder door
            logger.warning("Ahrefs-verrijking faalde voor scan %s: %s", scan_id, exc)
            warnings.append(f"Ahrefs-data niet opgehaald: {exc}")
        if _is_stopped(scan_id):
            return

        # 3c. ProRankTracker: AI-zichtbaarheid (mentions en links in AI-antwoorden)
        prt_snapshot = _proranktracker_step(scan_id, base_url, warnings)
        if _is_stopped(scan_id):
            return

        # 3d. Titel in de zoekresultaten per pagina (opgeslagen SERP's, geen API-aanroep)
        _serp_title_step(scan_id, customer_id, base_url, records)

        with SessionLocal() as db:
            db.add_all([_record_to_row(scan_id, r) for r in records])
            db.commit()
        _update(
            scan_id,
            total_urls=len(records),
            inventoried_urls=len(records),
            ai_checks=ai_checks,
            warnings=warnings,
            proranktracker=prt_snapshot,
            **({"ahrefs": ahrefs_summary} if ahrefs_summary is not None else {}),
        )

        # 4. Core Web Vitals via PSI
        with SessionLocal() as db:
            pages = db.query(LaunchScanPage).filter(LaunchScanPage.scan_id == scan_id).all()
            candidates = [(p.id, p.url) for p in _vitals_candidates(pages, base_url, vitals_max)]

        api_key = str(settings.pagespeed_api_key or "").strip()
        if not candidates:
            pass
        elif not api_key:
            warnings.append("PAGESPEED_API_KEY ontbreekt: Core Web Vitals zijn niet gemeten.")
            _update(scan_id, warnings=warnings)
        else:
            _update(scan_id, status="vitals", vitals_total=len(candidates))
            id_by_url = {url: pid for pid, url in candidates}
            vitals_state = {"measured": 0, "failed": 0}

            def on_result(url: str, data: dict[str, Any] | None, error: str | None) -> bool:
                with SessionLocal() as db:
                    values: dict[str, Any] = (
                        {"cwv": data, "cwv_status": data.get("status")}
                        if data else {"cwv": {"error": error}, "cwv_status": None}
                    )
                    db.query(LaunchScanPage).filter(LaunchScanPage.id == id_by_url[url]).update(
                        values, synchronize_session=False
                    )
                    db.commit()
                vitals_state["measured"] += 1
                if not data:
                    vitals_state["failed"] += 1
                _update(scan_id, vitals_measured=vitals_state["measured"])
                return not _is_stopped(scan_id)

            asyncio.run(
                measure_vitals(
                    [url for _, url in candidates],
                    api_key=api_key,
                    concurrency=settings.launch_scan_psi_concurrency,
                    on_result=on_result,
                )
            )
            if vitals_state["failed"]:
                warnings.append(f"{vitals_state['failed']} CWV-meting(en) mislukt (zie per pagina).")
                _update(scan_id, warnings=warnings)
            if _is_stopped(scan_id):
                return

        # 5. Actiepunten + kerncijfers
        with SessionLocal() as db:
            pages = db.query(LaunchScanPage).filter(LaunchScanPage.scan_id == scan_id).all()
            issues = generate_issues(pages, ai_checks)
            carried = previous_issue_state(db, db.get(LaunchScan, scan_id))
            now = _now()
            db.add_all([
                LaunchScanIssue(id=str(uuid.uuid4()), scan_id=scan_id,
                                created_at=now, updated_at=now,
                                **with_carried_state(issue, carried))
                for issue in issues
            ])
            stats = build_summary_stats(pages, issues)
            db.commit()
        if blocked_stats is not None:
            # Blijft staan bij latere herberekeningen: browsercontrole en AI-beoordeling voegen
            # hun cijfers samen met de bestaande `summary_stats`.
            stats["blocked"] = blocked_stats
        _update(scan_id, status="analyzing", summary_stats=stats)

        # 6. Nulmeting-agent schrijft het rapport
        ai_summary: str | None = None
        agent_trace: dict[str, Any] | None = None
        try:
            with SessionLocal() as db:
                agent = AGENTS["nulmeting"]()
                result = run_agent(
                    agent,
                    user_id=user_id,
                    input=f"Schrijf de nulmeting voor {customer_name} ({base_url}).",
                    context=NulmetingContext(db=db, scan_id=scan_id, customer_name=customer_name),
                    on_step=lambda: _update(scan_id),  # levensteken: het rapport kan lang duren
                )
                ai_summary = result.output or None
                agent_trace = result.to_trace()
        except SoftTimeLimitExceeded:
            raise
        except Exception as exc:  # geen key / API-fout: scan zelf is wel klaar
            logger.warning("Nulmeting-agent faalde voor scan %s: %s", scan_id, exc)
            warnings.append(f"AI-rapport niet gegenereerd: {exc}")
            agent_trace = {"error": str(exc)}

        _update(
            scan_id,
            status="completed",
            ai_summary=ai_summary,
            agent_trace=agent_trace,
            warnings=warnings,
            completed_at=_now(),
        )

        # 6b. Browsercontrole (eigen taak op de wachtrij `browser`): pas nu, zodat de nulmeting zelf
        # klaar is. Vangt zelf elke fout af: de voltooide scan blijft voltooid.
        queue_browser_check(scan_id)

        # 7. Eerste voltooide nulmeting: dagelijkse sitemapcontrole aanzetten. Eigen
        # try/except: een fout hier mag de voltooide scan niet alsnog op 'failed' zetten.
        try:
            with SessionLocal() as db:
                scan = db.get(LaunchScan, scan_id)
                customer_id = scan.customer_website_id if scan is not None else None
                if customer_id and enable_after_first_nulmeting(db, customer_id, scan_id):
                    logger.info("Dagelijkse sitemapcontrole aangezet voor klant %s.", customer_id)
        except Exception as exc:
            logger.warning("Dagelijkse sitemapcontrole niet aangezet na scan %s: %s", scan_id, exc)
    except SoftTimeLimitExceeded:
        _update(scan_id, status="failed", error_message="Scan duurde te lang en is afgebroken.", warnings=warnings)
    except Exception as exc:
        logger.exception("Launch scan %s mislukt", scan_id)
        _update(scan_id, status="failed", error_message=str(exc)[:1000], warnings=warnings)
