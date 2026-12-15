from app.db.models import CUSTOMER_KINDS
from app.features.seo_tracker.schemas import (
    CustomerWebsiteItem,
    SerpScanItem,
    WebsiteKeywordItem,
)
from app.features.seo_tracker.services import (
    is_scan_canceled_error_message,
    strip_scan_canceled_error_marker,
)


def to_customer_website_item(record: dict) -> CustomerWebsiteItem:
    return CustomerWebsiteItem(
        id=str(record["id"]),
        name=str(record["name"]),
        base_url=str(record["base_url"]),
        domain=str(record["domain"]),
        seo_customer_since=record.get("seo_customer_since"),
        seo_goals=record.get("seo_goals"),
        category_id=record.get("category_id"),
        category_name=record.get("category_name"),
        # Onbekend of leeg (bijv. een record zonder de kolom) wordt "klant".
        kind=record.get("kind") if record.get("kind") in CUSTOMER_KINDS else "klant",
        target_blogs_per_month=record.get("target_blogs_per_month"),
        target_links_per_month=record.get("target_links_per_month"),
        spreadsheet_url=record.get("spreadsheet_url"),
        tone_of_voice=record.get("tone_of_voice"),
        # Een onbekende waarde in de kolom wordt "niet vastgelegd".
        form_of_address=record.get("form_of_address") if record.get("form_of_address") in ("je", "u") else None,
        sitemap_url=record.get("sitemap_url"),
        created_by=str(record["created_by"]),
        created_at=record["created_at"],
        updated_at=record["updated_at"],
    )


def to_website_keyword_item(record: dict) -> WebsiteKeywordItem:
    return WebsiteKeywordItem(
        id=str(record["id"]),
        website_id=str(record["website_id"]),
        keyword=str(record["keyword"]),
        is_active=bool(record.get("is_active", True)),
        created_by=str(record["created_by"]),
        created_at=record["created_at"],
        updated_at=record["updated_at"],
    )


def to_serp_scan_item(record: dict) -> SerpScanItem:
    status = str(record.get("status") or "pending")
    total_keywords = int(record.get("total_keywords") or 0)
    processed_keywords = int(record.get("processed_keywords") or 0)
    failed_keywords = int(record.get("failed_keywords") or 0)
    error_message = strip_scan_canceled_error_marker(record.get("error_message"))

    if status == "failed" and is_scan_canceled_error_message(record.get("error_message")):
        status = "canceled"
    if status not in {"pending", "processing", "completed", "failed", "canceled"}:
        status = "pending"

    return SerpScanItem(
        id=str(record["id"]),
        website_id=str(record["website_id"]),
        status=status,
        requested_by=str(record["requested_by"]),
        market=str(record.get("market") or "google_nl_desktop"),
        total_keywords=total_keywords,
        processed_keywords=processed_keywords,
        failed_keywords=failed_keywords,
        max_requests_per_scan=int(record.get("max_requests_per_scan") or 1),
        skipped_due_to_limit=int(record.get("skipped_due_to_limit") or 0),
        truncated_by_limit=bool(record.get("truncated_by_limit", False)),
        error_message=error_message,
        created_at=record["created_at"],
        updated_at=record["updated_at"],
    )
