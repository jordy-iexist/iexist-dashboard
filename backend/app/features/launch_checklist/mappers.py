from datetime import datetime
from typing import Any

from pydantic import ValidationError

from app.features.launch_checklist.schemas import (
    ACTIVE_STATUSES,
    AiReviewState,
    BrowserCheckState,
    LaunchScanDetail,
    LaunchScanIssueItem,
    LaunchScanItem,
    LaunchScanPageItem,
    SitemapChangeItem,
    SitemapRunLogItem,
    SitemapMonitorStatus,
)
from app.features.launch_checklist.services.ai_review import page_summary as ai_review_summary
from app.features.launch_checklist.services.geo_extract import all_types
from app.features.launch_checklist.services.issues import ISSUE_TYPES
from app.features.launch_checklist.services.rankmath_schema import REVIEW_PENDING, placed_at_of, review_view
from app.features.launch_checklist.services.scan_catalog import code_for, code_label, entry_for
from app.features.launch_checklist.services.sitemap_monitor import snapshot_summary
from app.services.anthropic import client as claude


def row_to_dict(obj: Any) -> dict[str, Any]:
    return {c.key: getattr(obj, c.key) for c in obj.__table__.columns}


def to_scan_item(row: Any) -> LaunchScanItem:
    return LaunchScanItem.model_validate(row_to_dict(row))


def browser_check_state(value: Any) -> BrowserCheckState | None:
    """Stand van de browsercontrole voor het scherm; de interne sleutels (run_id, ...) vallen weg."""
    if not isinstance(value, dict):
        return None
    try:
        return BrowserCheckState.model_validate(value)
    except ValidationError:
        return None


def ai_review_state(value: Any) -> AiReviewState | None:
    """Stand van de AI-beoordeling voor het scherm; de interne sleutels (run_id, page_ids, ...) vallen weg."""
    if not isinstance(value, dict):
        return None
    try:
        return AiReviewState.model_validate(value)
    except ValidationError:
        return None


def ai_checks_with_codes(value: Any) -> Any:
    """`ai_checks` met per controle de code uit de scanlijst (via het actiepunt `ai_<key>`).

    Werkt op een kopie: de opgeslagen JSON van de scan blijft ongewijzigd.
    """
    if not isinstance(value, dict) or not isinstance(value.get("checks"), list):
        return value
    checks = [
        {**check, "code": code_for(f"ai_{check.get('key') or ''}")} if isinstance(check, dict) else check
        for check in value["checks"]
    ]
    return {**value, "checks": checks}


def to_scan_detail(row: Any) -> LaunchScanDetail:
    data = row_to_dict(row)
    data["browser_check"] = browser_check_state(data.get("browser_check"))
    data["ai_review"] = ai_review_state(data.get("ai_review"))
    data["ai_checks"] = ai_checks_with_codes(data.get("ai_checks"))
    data["ai_review_available"] = claude.is_configured()
    return LaunchScanDetail.model_validate(data)


def to_page_item(row: Any, issue_count: int = 0) -> LaunchScanPageItem:
    data = row_to_dict(row)
    jsonld = data.pop("jsonld", None)
    data.pop("signals", None)
    data.pop("outlinks", None)
    # Het gegenereerde schema hoort niet in elke lijstrespons; alleen de tijdstippen en de beoordeling gaan mee.
    suggestion = data.pop("schema_suggestion", None)
    data["schema_placed_at"] = placed_at_of(suggestion)
    review_status, _ = review_view(suggestion)
    data["schema_review_status"] = review_status if review_status != REVIEW_PENDING else None
    data["schema_all"] = sorted(all_types(jsonld)) if jsonld is not None else None
    chosen = data.get("schema_target_types")
    data["schema_target_types"] = [str(t) for t in chosen] if isinstance(chosen, list) and chosen else None
    facts = data.pop("facts", None)
    data["ai_review"] = ai_review_summary(facts.get("ai_review")) if isinstance(facts, dict) else None
    return LaunchScanPageItem.model_validate({**data, "issue_count": issue_count})


def to_issue_item(row: Any) -> LaunchScanIssueItem:
    data = row_to_dict(row)
    # De prompttekst hoort niet in elke lijstrespons; alleen het tijdstip gaat mee.
    data.pop("fix_prompt", None)
    data["fix_prompt_at"] = getattr(row, "fix_prompt_at", None)
    data["issue_label"] = ISSUE_TYPES.get(row.issue_type, {}).get("label", row.issue_type)
    # Plek in de scanlijst (hoofdregel en blok); afgeleid bij het uitlezen, niet opgeslagen.
    entry = entry_for(row.issue_type)
    data["code"] = entry.code
    data["issue_group"] = entry.group
    data["issue_group_label"] = entry.group_label
    data["section"] = entry.section
    data["section_label"] = entry.section_label
    data["code_label"] = code_label(entry)
    return LaunchScanIssueItem.model_validate(data)


# --- fase 3 ------------------------------------------------------------------

def to_suggestion_item(row: Any, page_url: str | None = None, client_approval: Any = None):
    from app.features.launch_checklist.schemas import ContentSuggestionItem
    from app.features.launch_checklist.services.content_checklist import ITEMS as CONTENT_ITEMS
    from app.features.launch_checklist.services.page_sections import SECTION_REWRITE_ITEM, SECTION_REWRITE_LABEL

    item = CONTENT_ITEMS.get(row.item_key)
    label = item.label if item else (SECTION_REWRITE_LABEL if row.item_key == SECTION_REWRITE_ITEM else row.item_key)
    return ContentSuggestionItem(
        id=row.id,
        scan_id=row.scan_id,
        content_page_id=row.content_page_id,
        page_url=page_url,
        item_key=row.item_key,
        item_label=label,
        agent=row.agent,
        title=row.title,
        current_value=row.current_value,
        proposed_value=row.proposed_value,
        edited_value=row.edited_value,
        edited_at=row.edited_at,
        rationale=row.rationale,
        details=row.details,
        status=row.status,
        created_at=row.created_at,
        updated_at=row.updated_at,
        client_approval=client_approval,
    )


def content_page_fields(row: Any, counts: tuple[int, int] = (0, 0)) -> dict[str, Any]:
    """Velden voor ContentPageItem; `counts` = (open voorstellen, alle voorstellen)."""
    return {
        "id": row.id,
        "url": row.url,
        "path": row.path,
        "page_type": row.page_type,
        "title": row.title,
        "meta_description": row.meta_description,
        "word_count": row.word_count,
        "own_word_count": (row.signals or {}).get("own_word_count"),
        "problem_count": row.problem_count or 0,
        "checks": row.checks or {},
        "analysis_status": row.analysis_status,
        "analysis_error": row.analysis_error,
        "focus_keyword": row.focus_keyword,
        "intent": row.intent,
        "keyword_source": row.keyword_source,
        "ahrefs_keyword": (row.signals or {}).get("ahrefs") or None,
        "analyzed_at": row.analyzed_at,
        "suggestions_open": counts[0],
        "suggestions_total": counts[1],
    }


# --- sitemap-monitor ---------------------------------------------------------

def to_sitemap_monitor_status(
    customer: Any,
    snapshot: Any | None,
    scan: Any | None,
    *,
    open_issues: int,
    has_nulmeting: bool,
    global_enabled: bool,
    check_hour: int = 5,
    max_pages_per_run: int = 0,
    nulmeting_at: datetime | None = None,
) -> SitemapMonitorStatus:
    """Stand van de sitemap-monitor voor één klant; `snapshot` en `scan` mogen ontbreken."""
    entries = (snapshot.entries if snapshot is not None else None) or {}
    changes: list[SitemapChangeItem] = []
    for raw in (snapshot.recent_changes if snapshot is not None else None) or []:
        try:
            changes.append(SitemapChangeItem.model_validate(raw))
        except ValidationError:
            continue  # een beschadigde regel mag de rest niet blokkeren
    runs: list[SitemapRunLogItem] = []
    for raw in (getattr(snapshot, "run_log", None) if snapshot is not None else None) or []:
        try:
            runs.append(SitemapRunLogItem.model_validate(raw))
        except ValidationError:
            continue
    running = scan is not None and scan.status in ACTIVE_STATUSES
    summary = snapshot_summary(entries if isinstance(entries, dict) else {})
    return SitemapMonitorStatus(
        customer_id=customer.id,
        enabled=bool(customer.sitemap_monitor_enabled),
        global_enabled=global_enabled,
        has_nulmeting=has_nulmeting,
        scan_id=scan.id if scan is not None else None,
        scan_status=scan.status if scan is not None else None,
        running=running,
        checked_at=snapshot.checked_at if snapshot is not None else None,
        changed_at=snapshot.changed_at if snapshot is not None else None,
        last_error=snapshot.last_error if snapshot is not None else None,
        total_urls=summary["total_urls"],
        has_lastmod=summary["has_lastmod"],
        recent_changes=changes,
        open_issues=open_issues,
        runs=runs,
        check_hour=check_hour,
        max_pages_per_run=max_pages_per_run,
        nulmeting_at=nulmeting_at,
        processed_urls=int(scan.inventoried_urls or 0) if running else 0,
        target_urls=int(scan.total_urls or 0) if running else 0,
    )
