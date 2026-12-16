"""Fase 3 › eigen pagina per URL: Overzicht, Concurrenten en Verbeteren.

Alle routes gaan uit van de pagina-id (`LaunchContentPage.id`); de scan wordt uit de rij gelezen.

- `GET  /content-pages/{id}`: de pagina (zoals `GET /scans/{scan}/content-pages/{id}`) plus
  `scan_id`, `customer_id`, `is_latest`, `latest_page_id` en de open paginakaart in de
  werkvoorraad (`work_item_id`, `work_item_status`), voor de knop "Naar werkvoorraad".
  Met het akkoord van de klant (beantwoorde voorstellen): `client_approval` per AI-voorstel en
  `item_approvals` per actiepunt (item_key), voor het label "Akkoord klant".
- `GET  /content-pages/{id}/performance`: Search Console + ProRankTracker live (1 uur cache).
- `GET  /content-pages/{id}/competitors`: de vergelijking met de top 10 van het focuszoekwoord.
- `POST /content-pages/{id}/competitors`: start de vergelijking (`run_page_insights_task`).
- `GET  /content-pages/{id}/sections`: de secties met hun voorstel en de stand van het herschrijven
  (herhaalde blokken als `kind` "block" met `items`, zonder voorstel; die worden niet herschreven).
  Het voorstel van een sectie heeft `client_approval` bij akkoord van de klant.
- `POST /content-pages/{id}/rewrite` en `/new-section`: start `run_page_rewrite_task`.

Herschrijven gebeurt altijd op dezelfde URL in de nieuwste voltooide fase 3-scan, want daar horen
de voorstellen bij (en zo komen ze in Aanpassingen).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.dependencies import require_user_id
from app.db.models import CustomerWebsite, LaunchContentPage, LaunchScan, WorkItem
from app.db.session import get_db
from app.features.customers.rankings import keyword_key
from app.features.launch_checklist.mappers import to_suggestion_item
from app.features.launch_checklist.router import _content_page_detail
from app.features.launch_checklist.schemas import (
    ClientApproval,
    ContentPageDetail,
    ContentSuggestionItem,
    ContentPageWorkspaceDetail,
    PageCompetitorsResponse,
    PageCompetitorsStart,
    PageNewSection,
    PageNewSectionRequest,
    PagePerformanceResponse,
    PageRewriteJob,
    PageRewriteJobResponse,
    PageRewriteRequest,
    PageSection,
    PageSectionsResponse,
)
from app.features.launch_checklist.services import page_insights, page_performance, page_rewrite
from app.features.launch_checklist.services.page_sections import BLOCK_KIND, new_section_key, split_sections
from app.features.launch_checklist.services.content_checklist import ITEMS as CONTENT_ITEMS
from app.features.launch_checklist.services.discovery import url_key
from app.features.proposals.services.approvals import Approval, client_approvals
from app.features.site_changes.services.changes import issue_source_key
from app.features.site_changes.services.sources import keyed_suggestions
from app.features.work_queue.services.sources_site_changes import site_changes_adapter
from app.features.work_queue.services.sync import apply_groups
from app.features.work_queue.services.types import ACTIVE_STATUSES, SOURCE_SITE_CHANGES

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/launch-checklist", tags=["launch-checklist-content-page"])

NOT_QUEUED_MESSAGE = "De vergelijking kon niet worden ingepland: de takenwachtrij is niet bereikbaar."


def _resolve(db: Session, page_id: str) -> tuple[LaunchContentPage, LaunchScan, CustomerWebsite]:
    page = db.get(LaunchContentPage, page_id)
    scan = db.get(LaunchScan, page.scan_id) if page is not None else None
    if page is None or scan is None or scan.phase != 3:
        raise HTTPException(status_code=404, detail="Pagina niet gevonden.")
    customer = db.get(CustomerWebsite, scan.customer_website_id)
    if customer is None:
        raise HTTPException(status_code=404, detail="Klant niet gevonden.")
    return page, scan, customer


@router.get("/content-pages/{page_id}", response_model=ContentPageWorkspaceDetail)
def get_content_page_by_id(
    page_id: str,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    page, scan, customer = _resolve(db, page_id)
    latest_scan, latest = page_insights.latest_page(db, customer.id, page.url)
    is_latest = latest_scan is not None and latest_scan.id == scan.id
    detail = _content_page_detail(db, page)
    card = _page_card(db, customer.id, page.url)
    item_approvals = _attach_client_approvals(db, customer.id, scan, page, detail)
    return ContentPageWorkspaceDetail(
        **detail.model_dump(),
        scan_id=scan.id,
        customer_id=customer.id,
        is_latest=is_latest,
        latest_page_id=page.id if is_latest else (latest.id if latest is not None else None),
        work_item_id=card[0] if card else None,
        work_item_status=card[1] if card else None,
        item_approvals=item_approvals,
    )


def _attach_client_approvals(
    db: Session, customer_id: str, scan: LaunchScan, page: LaunchContentPage, detail: ContentPageDetail,
) -> dict[str, ClientApproval]:
    """Akkoord van de klant (beantwoorde voorstellen) bij de punten van deze pagina.

    Per AI-voorstel via dezelfde sleutel als Aanpassingen (`keyed_suggestions`) als
    `client_approval` op de suggestie; per actiepunt (`issue_source_key`) in de teruggegeven
    tabel item_key → akkoord.
    """
    approvals = client_approvals(db, customer_id)
    if not approvals:
        return {}
    ukey = url_key(page.url)
    _set_client_approvals(db, approvals, scan, page, detail.suggestions)
    result: dict[str, ClientApproval] = {}
    for item_key in CONTENT_ITEMS:
        found = approvals.get(issue_source_key(item_key, ukey))
        if found is not None:
            result[item_key] = ClientApproval(proposal_id=found.proposal_id, approved_at=found.approved_at)
    return result


def _set_client_approvals(
    db: Session, approvals: dict[str, Approval], scan: LaunchScan | None, page: LaunchContentPage,
    items: list[ContentSuggestionItem],
) -> None:
    """Zet `client_approval` op deze AI-voorstellen van de pagina, via dezelfde sleutel als
    Aanpassingen (`keyed_suggestions`). Gedeeld door de verbeterpunten en de secties (Verbeteren)."""
    if not approvals or scan is None or not items:
        return
    keys = {keyed.row.id: keyed.key
            for keyed in keyed_suggestions(db, scan, url_key(page.url), {page.id: page})}
    for suggestion in items:
        found = approvals.get(keys.get(suggestion.id, ""))
        if found is not None:
            suggestion.client_approval = ClientApproval(proposal_id=found.proposal_id,
                                                        approved_at=found.approved_at)


def _page_card(db: Session, customer_id: str, url: str) -> tuple[str, str] | None:
    """(id, status) van de open paginakaart "Content verbeteren /pad" in de werkvoorraad.

    Staat er nog geen kaart (het bord is sinds de scan niet geopend), dan wordt alleen de bron
    Aanpassingen van deze klant gesynchroniseerd, zoals `GET /work-queue/board` dat doet. Een fout
    daarbij laat de pagina gewoon laden, zonder kaart.
    """
    ukey = url_key(url)

    def find() -> tuple[str, str] | None:
        row = (
            db.query(WorkItem.id, WorkItem.status)
            .filter(
                WorkItem.customer_website_id == customer_id,
                WorkItem.source == SOURCE_SITE_CHANGES,
                WorkItem.group_key == ukey,
                WorkItem.status.in_(ACTIVE_STATUSES),
            )
            .first()
        )
        return (row[0], row[1]) if row else None

    found = find()
    if found is not None:
        return found
    try:
        groups = site_changes_adapter.collect(db, {customer_id})
        if not any(group.group_key == ukey for group in groups):
            return None
        apply_groups(db, groups, sources={SOURCE_SITE_CHANGES}, customer_ids={customer_id},
                     now=datetime.now(timezone.utc))
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("Contentpagina: paginakaart in de werkvoorraad bijwerken mislukt")
        return None
    return find()


@router.get("/content-pages/{page_id}/performance", response_model=PagePerformanceResponse)
def get_content_page_performance(
    page_id: str,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    page, _scan, customer = _resolve(db, page_id)
    return page_performance.page_performance(db, customer, page.url, page.focus_keyword)


# --- Concurrenten -------------------------------------------------------------------------------


def _insight_row(db: Session, customer: CustomerWebsite, page: LaunchContentPage):
    keyword = keyword_key(page.focus_keyword)
    if not keyword:
        return None
    row = page_insights.find_row(db, customer.id, page.url, keyword)
    page_insights.recover_stale(db, row)
    return row


@router.get("/content-pages/{page_id}/competitors", response_model=PageCompetitorsResponse)
def get_content_page_competitors(
    page_id: str,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    page, _scan, customer = _resolve(db, page_id)
    return page_insights.view(db, customer, page, _insight_row(db, customer, page))


@router.post("/content-pages/{page_id}/competitors", response_model=PageCompetitorsResponse)
def start_content_page_competitors(
    page_id: str,
    payload: PageCompetitorsStart | None = Body(default=None),
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Start de vergelijking met de top 10. Loopt er al een, dan komt de huidige stand terug."""
    from app.worker.tasks import run_page_insights_task  # voorkom circulaire import

    page, _scan, customer = _resolve(db, page_id)
    keyword = keyword_key(page.focus_keyword)
    if not keyword:
        raise HTTPException(status_code=400, detail=page_insights.MESSAGES["no_keyword"])
    row = page_insights.get_or_create_row(db, customer.id, page.url, keyword, user_id)
    db.commit()
    page_insights.recover_stale(db, row)
    if not page_insights.is_active(row):
        page_insights.start(db, row, fresh=bool(payload and payload.fresh), user_id=user_id)
        try:
            run_page_insights_task.delay(row.id)
        except Exception as exc:  # noqa: BLE001 - bijv. Redis niet bereikbaar
            logger.warning("Pagina-vergelijking %s niet ingepland (%s)", row.id, type(exc).__name__)
            page_insights.fail(db, row, NOT_QUEUED_MESSAGE)
        db.refresh(row)
    return page_insights.view(db, customer, page, row)


# --- Verbeteren ---------------------------------------------------------------------------------


def _target(db: Session, customer: CustomerWebsite, page: LaunchContentPage):
    """(scan, pagina) in de nieuwste voltooide fase 3-scan met dezelfde URL, of (None, None)."""
    return page_insights.latest_page(db, customer.id, page.url)


def _job(db: Session, customer: CustomerWebsite, page_url: str) -> PageRewriteJob:
    row = page_insights.find_row(db, customer.id, page_url, "")
    page_rewrite.recover_stale(db, row)
    return PageRewriteJob(**page_rewrite.public_job(row))


@router.get("/content-pages/{page_id}/sections", response_model=PageSectionsResponse)
def get_content_page_sections(
    page_id: str,
    _user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    page, _scan, customer = _resolve(db, page_id)
    _latest_scan, target = _target(db, customer, page)
    source = target or page
    suggestions = page_rewrite.section_suggestions(db, source.scan_id, source.id)
    latest = page_rewrite.latest_by_key(suggestions)

    def item(row):
        return to_suggestion_item(row, source.url) if row is not None else None

    sections = [
        PageSection(key=s.key, kind=s.kind, heading=s.heading, text=s.text, words=s.words,
                    items=s.items if s.kind == BLOCK_KIND else None,
                    suggestion=None if s.kind == BLOCK_KIND else item(latest.get(s.key)))
        for s in split_sections(source.body_text)
    ]
    new_sections: list[PageNewSection] = []
    seen: set[str] = set()
    keyword = keyword_key(source.focus_keyword)
    insight = page_insights.find_row(db, customer.id, source.url, keyword) if keyword else None
    if insight is not None and insight.status == "done":
        for missing in insight.missing_topics or []:
            topic = str((missing or {}).get("topic") or "").strip() if isinstance(missing, dict) else ""
            if not topic:
                continue
            key = new_section_key(topic)
            if key in seen:
                continue
            seen.add(key)
            new_sections.append(PageNewSection(key=key, topic=topic, covered=missing.get("covered"),
                                               total=missing.get("total"), suggestion=item(latest.get(key))))
    for key, row in latest.items():
        details = row.details if isinstance(row.details, dict) else {}
        if details.get("kind") != "new" or key in seen:
            continue
        seen.add(key)
        new_sections.append(PageNewSection(key=key, topic=str(details.get("topic") or details.get("heading") or ""),
                                           suggestion=item(row)))
    # Label "Akkoord klant" per sectie (zoals bij de verbeterpunten in GET /content-pages/{id}).
    items = [s.suggestion for s in [*sections, *new_sections] if s.suggestion is not None]
    _set_client_approvals(db, client_approvals(db, customer.id), db.get(LaunchScan, source.scan_id), source,
                          items)
    return PageSectionsResponse(sections=sections, new_sections=new_sections, job=_job(db, customer, source.url))


def _start_rewrite(
    db: Session, customer: CustomerWebsite, page: LaunchContentPage, items: list[page_rewrite.Item],
    instruction: str | None, user_id: str,
) -> PageRewriteJobResponse:
    from app.worker.tasks import run_page_rewrite_task  # voorkom circulaire import

    try:
        row, run_id = page_rewrite.prepare(db, customer.id, page.url, items, instruction, user_id)
    except page_rewrite.RewriteError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    try:
        run_page_rewrite_task.delay(row.id, run_id)
    except Exception as exc:  # noqa: BLE001 - bijv. Redis niet bereikbaar
        logger.warning("Herschrijven %s niet ingepland (%s)", row.id, type(exc).__name__)
        page_rewrite.mark_not_queued(db, row)
    return PageRewriteJobResponse(job=PageRewriteJob(**page_rewrite.public_job(row)))


def _require_target(db: Session, customer: CustomerWebsite, page: LaunchContentPage):
    _scan, target = _target(db, customer, page)
    if target is None:
        raise HTTPException(status_code=409, detail=page_rewrite.MESSAGES["no_scan_page"])
    return target


@router.post("/content-pages/{page_id}/rewrite", response_model=PageRewriteJobResponse)
def rewrite_content_page_sections(
    page_id: str,
    payload: PageRewriteRequest,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    page, _scan, customer = _resolve(db, page_id)
    target = _require_target(db, customer, page)
    sections = split_sections(target.body_text)
    if not sections:
        raise HTTPException(status_code=400, detail=page_rewrite.MESSAGES["no_text"])
    if isinstance(payload.section_keys, list) and len(payload.section_keys) > 100:
        raise HTTPException(status_code=400, detail="Kies hooguit 100 secties.")
    # Herhaalde blokken (reviews, cases, sliders) worden nooit herschreven; `plan_rewrite` slaat ze
    # ook over bij "all".
    blocks = {s.key for s in sections if s.kind == BLOCK_KIND}
    if isinstance(payload.section_keys, list) and blocks.intersection(payload.section_keys):
        raise HTTPException(status_code=400, detail=page_rewrite.MESSAGES["block_section"])
    latest = page_rewrite.latest_by_key(page_rewrite.section_suggestions(db, target.scan_id, target.id))
    try:
        items = page_rewrite.plan_rewrite(sections, latest, payload.section_keys)
    except page_rewrite.RewriteError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return _start_rewrite(db, customer, target, items, payload.instruction, user_id)


@router.post("/content-pages/{page_id}/new-section", response_model=PageRewriteJobResponse)
def write_content_page_new_section(
    page_id: str,
    payload: PageNewSectionRequest,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    page, _scan, customer = _resolve(db, page_id)
    target = _require_target(db, customer, page)
    topic = " ".join(payload.topic.split())
    if not topic:
        raise HTTPException(status_code=400, detail=page_rewrite.MESSAGES["no_topic"])
    item = page_rewrite.Item(new_section_key(topic), "new", topic)
    return _start_rewrite(db, customer, target, [item], payload.instruction, user_id)
