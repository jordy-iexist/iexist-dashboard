from datetime import datetime, timezone
import threading
from typing import Any
from urllib.parse import urlparse
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.dependencies import require_user_id, utc_now_iso
from app.core.url_guard import UnsafeURLError, validate_external_url
from app.db.models import Blog, CustomerCategory, CustomerWebsite, SerpScan, WebsiteMetaRun
from app.db.session import get_db
from app.features.customers import profile_suggestion, quick_wins, search_console_insights
from app.features.customers.profile import CustomerProfile, parse_profile
from app.features.customers.rankings import customer_rankings
from app.features.customers.schemas import (
    CustomerQuickWinsResponse,
    CustomerRankingsResponse,
    CustomerSearchConsoleInsightsResponse,
    ProfileSuggestionRequest,
    ProfileSuggestionResponse,
)
from app.features.customers.services import delete_customer_website_cascade
from app.features.seo_tracker.mappers import to_customer_website_item
from app.features.seo_tracker.schemas import (
    CustomerCategoriesResponse,
    CustomerCategoryCreateRequest,
    CustomerCategoryItem,
    CustomerCategoryUpdateRequest,
    CustomerKind,
    CustomerWebsiteCreateRequest,
    CustomerWebsiteDetailResponse,
    CustomerWebsiteItem,
    CustomerWebsiteListItem,
    CustomerWebsiteProfileItem,
    CustomerWebsitesListResponse,
    CustomerWebsiteUpdateRequest,
)
from app.features.seo_tracker.services import normalize_website_url

router = APIRouter(tags=["customers"])

SITEMAP_URL_MAX_LENGTH = 500


def _clean_sitemap_url(value: str | None) -> str | None:
    """Spaties weg, leeg = None; anders een publieke http(s)-URL van maximaal 500 tekens.

    De sitemap zelf wordt niet opgehaald: de scan meldt het als hij niet bereikbaar is.
    """
    cleaned = (value or "").strip()
    if not cleaned:
        return None
    if len(cleaned) > SITEMAP_URL_MAX_LENGTH:
        raise HTTPException(
            status_code=422,
            detail=f"De sitemap-URL mag maximaal {SITEMAP_URL_MAX_LENGTH} tekens lang zijn.",
        )
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise HTTPException(
            status_code=422,
            detail="Vul een volledige sitemap-URL in die begint met http:// of https://.",
        )
    try:
        validate_external_url(cleaned)
    except UnsafeURLError as exc:
        raise HTTPException(
            status_code=422, detail=f"Deze sitemap-URL kan niet worden gebruikt: {exc}"
        ) from exc
    return cleaned


def _row_to_dict(obj: Any) -> dict[str, Any]:
    return {c.key: getattr(obj, c.key) for c in obj.__table__.columns}  # type: ignore[union-attr]


def _category_name_map(
    db: Session, category_ids: list[str | None]
) -> dict[str, str]:
    ids = {cid for cid in category_ids if cid}
    if not ids:
        return {}
    categories = (
        db.query(CustomerCategory).filter(CustomerCategory.id.in_(ids)).all()
    )
    return {str(c.id): c.name for c in categories}


def _customer_counts_by_category(db: Session) -> dict[str, int]:
    rows = (
        db.query(CustomerWebsite.category_id, func.count(CustomerWebsite.id))
        .filter(CustomerWebsite.category_id.isnot(None))
        .group_by(CustomerWebsite.category_id)
        .all()
    )
    return {str(category_id): int(count) for category_id, count in rows}


def _current_month_bounds() -> tuple[datetime, datetime]:
    now = datetime.now(timezone.utc)
    month_start = now.replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    if month_start.month == 12:
        next_month_start = month_start.replace(year=month_start.year + 1, month=1)
    else:
        next_month_start = month_start.replace(month=month_start.month + 1)
    return month_start, next_month_start


def _placed_counts_by_customer(
    db: Session, customer_ids: list[str] | None = None
) -> dict[str, int]:
    month_start, next_month_start = _current_month_bounds()
    query = db.query(Blog.customer_website_id, func.count(Blog.id)).filter(
        Blog.customer_website_id.isnot(None),
        Blog.published_at.isnot(None),
        Blog.published_at >= month_start,
        Blog.published_at < next_month_start,
    )
    if customer_ids is not None:
        query = query.filter(Blog.customer_website_id.in_(customer_ids))
    return {
        str(customer_id): int(count)
        for customer_id, count in query.group_by(Blog.customer_website_id).all()
    }


@router.get("/api/customers", response_model=CustomerWebsitesListResponse)
async def list_customers(
    category_id: str | None = Query(default=None),
    # Filter op soort; een onbekende waarde geeft 422.
    kind: CustomerKind | None = Query(default=None),
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    query = db.query(CustomerWebsite)
    if kind:
        query = query.filter(CustomerWebsite.kind == kind)
    if category_id == "none":
        query = query.filter(CustomerWebsite.category_id.is_(None))
    elif category_id:
        query = query.filter(CustomerWebsite.category_id == category_id)
    websites = query.order_by(CustomerWebsite.name.asc()).all()
    placed_counts = _placed_counts_by_customer(db, [str(w.id) for w in websites])
    category_names = _category_name_map(db, [w.category_id for w in websites])
    return CustomerWebsitesListResponse(
        websites=[
            CustomerWebsiteListItem(
                **to_customer_website_item(
                    {
                        **_row_to_dict(w),
                        "category_name": category_names.get(str(w.category_id))
                        if w.category_id
                        else None,
                    }
                ).model_dump(),
                placed_this_month=placed_counts.get(str(w.id), 0),
                # Placeholder until linkbuilding registration exists.
                links_placed_this_month=0,
            )
            for w in websites
        ]
    )


# Hooguit twee aanvullingen tegelijk. Elk houdt een thread tot ongeveer drie minuten bezet
# (homepage, herkansing via de browser, Claude) en start bij een herkansing één Chromium.
_PROFILE_SUGGESTION_SLOTS = threading.BoundedSemaphore(2)
PROFILE_SUGGESTION_BUSY = (
    "Er lopen al twee aanvullingen vanuit een website. Wacht even en probeer het dan opnieuw."
)
# Code van `ProfileSuggestionError` → HTTP-status (zie het contract in het plan).
_PROFILE_SUGGESTION_STATUS = {
    "invalid_url": 400,
    "not_configured": 503,
    "site_unreachable": 502,
    "too_little_text": 422,
    "rate_limited": 429,
    "timeout": 504,
    "claude_error": 502,
}


@router.post(
    "/api/customers/profile-suggestion", response_model=ProfileSuggestionResponse
)
def suggest_customer_profile(
    payload: ProfileSuggestionRequest,
    user_id: str = Depends(require_user_id),
):
    """Voorstel voor profielvelden vanaf de website van de klant (knop "Aanvullen vanuit
    website (AI)"); er wordt niets opgeslagen.

    Synchrone functie (threadpool) zonder databasesessie: de aanroep duurt meestal 15–45 s
    en mag geen databaseverbinding vasthouden. Eerst de goedkope controles (URL, Claude-
    sleutel), dan een plek bemachtigen (anders 429), dan ophalen en Claude.
    """
    try:
        profile_suggestion.normalize_url(payload.base_url)
        if not profile_suggestion.claude.is_configured():
            raise profile_suggestion.ProfileSuggestionError(
                profile_suggestion.MESSAGES["not_configured"], "not_configured"
            )
    except profile_suggestion.ProfileSuggestionError as exc:
        raise HTTPException(
            status_code=_PROFILE_SUGGESTION_STATUS.get(exc.code, 502), detail=exc.message
        ) from exc

    if not _PROFILE_SUGGESTION_SLOTS.acquire(blocking=False):
        raise HTTPException(status_code=429, detail=PROFILE_SUGGESTION_BUSY)
    try:
        result = profile_suggestion.suggest_profile(payload.base_url, payload.existing)
    except profile_suggestion.ProfileSuggestionError as exc:
        raise HTTPException(
            status_code=_PROFILE_SUGGESTION_STATUS.get(exc.code, 502), detail=exc.message
        ) from exc
    finally:
        _PROFILE_SUGGESTION_SLOTS.release()
    return ProfileSuggestionResponse(
        profile=result.profile, pages=result.pages, note=result.note
    )


@router.get(
    "/api/customers/{customer_id}", response_model=CustomerWebsiteDetailResponse
)
async def get_customer(
    customer_id: str,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    website = (
        db.query(CustomerWebsite)
        .filter(CustomerWebsite.id == customer_id)
        .first()
    )
    if not website:
        raise HTTPException(status_code=404, detail="Klant niet gevonden.")

    placed_this_month = _placed_counts_by_customer(db, [customer_id]).get(
        customer_id, 0
    )

    category_names = _category_name_map(db, [website.category_id])
    base = to_customer_website_item(
        {
            **_row_to_dict(website),
            "category_name": category_names.get(str(website.category_id))
            if website.category_id
            else None,
        }
    )
    return CustomerWebsiteDetailResponse(
        **base.model_dump(),
        profile=parse_profile(website.profile),
        placed_this_month=placed_this_month,
        # Placeholder until linkbuilding registration exists.
        links_placed_this_month=0,
        pending_blogs=None,
    )


@router.get(
    "/api/customers/{customer_id}/rankings", response_model=CustomerRankingsResponse
)
def get_customer_rankings(
    customer_id: str,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Zoekwoordposities van de klant, live uit ProRankTracker; niets wordt opgeslagen.

    Synchrone functie: FastAPI draait hem in de threadpool, zodat de httpx-aanroep
    naar ProRankTracker de event loop niet blokkeert. Fouten van ProRankTracker
    geven HTTP 200 met `state: "error"`.
    """
    website = (
        db.query(CustomerWebsite)
        .filter(CustomerWebsite.id == customer_id)
        .first()
    )
    if not website:
        raise HTTPException(status_code=404, detail="Klant niet gevonden.")
    return CustomerRankingsResponse(**customer_rankings(website.base_url or ""))


def _customer_or_404(db: Session, customer_id: str) -> CustomerWebsite:
    website = (
        db.query(CustomerWebsite)
        .filter(CustomerWebsite.id == customer_id)
        .first()
    )
    if not website:
        raise HTTPException(status_code=404, detail="Klant niet gevonden.")
    return website


@router.get(
    "/api/customers/{customer_id}/quick-wins", response_model=CustomerQuickWinsResponse
)
def get_customer_quick_wins(
    customer_id: str,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Quick wins (positie 4–20): bewaarde Ahrefs-stand samengevoegd met ProRankTracker.

    Ahrefs haalt eerst opnieuw op als er nog niets is, de stand ouder is dan
    AHREFS_QUICK_WINS_TTL_DAYS of het domein is gewijzigd (24 units per rij); de
    PRT-zoekwoorden worden live opgehaald en niet bewaard. Synchrone functie
    (threadpool), net als de rankings. Fouten geven HTTP 200 met `state: "error"`
    of, als één bron wel werkt, een melding in `message`.
    """
    website = _customer_or_404(db, customer_id)
    result = quick_wins.load_merged(db, website)
    db.commit()
    return CustomerQuickWinsResponse(**result)


@router.post(
    "/api/customers/{customer_id}/quick-wins/refresh",
    response_model=CustomerQuickWinsResponse,
)
def refresh_customer_quick_wins(
    customer_id: str,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """Quick wins opnieuw ophalen uit Ahrefs en bewaren (knop "Vernieuwen"), samengevoegd met PRT."""
    website = _customer_or_404(db, customer_id)
    result = quick_wins.refresh_merged(db, website)
    db.commit()
    return CustomerQuickWinsResponse(**result)


@router.get(
    "/api/customers/{customer_id}/search-console-insights",
    response_model=CustomerSearchConsoleInsightsResponse,
)
def get_customer_search_console_insights(
    customer_id: str,
    days: int = Query(default=28),
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    """KPI's, CTR-kansen, niet-gevolgde zoektermen en dalende pagina's uit Search Console.

    Live uit Google (het berekende antwoord blijft een uur in het geheugen); niets wordt
    opgeslagen. Synchrone functie (threadpool), net als de rankings. Altijd HTTP 200 met
    `state`, behalve 404 bij een onbekende klant en 422 als `days` niet 7, 28 of 90 is.
    """
    if days not in search_console_insights.ALLOWED_DAYS:
        raise HTTPException(status_code=422, detail="days moet 7, 28 of 90 zijn.")
    website = _customer_or_404(db, customer_id)
    return CustomerSearchConsoleInsightsResponse(
        **search_console_insights.customer_insights(website, days)
    )


@router.post("/api/customers", response_model=CustomerWebsiteProfileItem)
async def create_customer(
    payload: CustomerWebsiteCreateRequest,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    name = str(payload.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Naam is verplicht.")

    try:
        normalized_base_url, root_domain = normalize_website_url(payload.base_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    duplicate = (
        db.query(CustomerWebsite).filter(CustomerWebsite.domain == root_domain).first()
    )
    if duplicate:
        raise HTTPException(
            status_code=409,
            detail="Er bestaat al een klant met dit domein.",
        )

    category_id = payload.category_id or None
    if category_id:
        category = (
            db.query(CustomerCategory)
            .filter(CustomerCategory.id == category_id)
            .first()
        )
        if not category:
            raise HTTPException(status_code=400, detail="Categorie niet gevonden.")

    website_id = str(uuid.uuid4())
    now = utc_now_iso()
    website = CustomerWebsite(
        id=website_id,
        name=name,
        base_url=normalized_base_url,
        domain=root_domain,
        seo_customer_since=payload.seo_customer_since,
        seo_goals=(payload.seo_goals.strip() or None)
        if isinstance(payload.seo_goals, str)
        else None,
        category_id=category_id,
        kind=payload.kind,
        target_blogs_per_month=payload.target_blogs_per_month,
        target_links_per_month=payload.target_links_per_month,
        spreadsheet_url=(payload.spreadsheet_url.strip() or None)
        if isinstance(payload.spreadsheet_url, str)
        else None,
        tone_of_voice=(payload.tone_of_voice.strip() or None)
        if isinstance(payload.tone_of_voice, str)
        else None,
        form_of_address=payload.form_of_address,
        # Klantprofiel meteen bij het aanmaken; niet meegestuurd of leeg = geen profiel.
        profile=payload.profile.model_dump()
        if payload.profile is not None and payload.profile != CustomerProfile()
        else None,
        created_by=user_id,
        created_at=now,
        updated_at=now,
    )
    db.add(website)
    db.commit()
    db.refresh(website)
    category_names = _category_name_map(db, [website.category_id])
    base = to_customer_website_item(
        {
            **_row_to_dict(website),
            "category_name": category_names.get(str(website.category_id))
            if website.category_id
            else None,
        }
    )
    return CustomerWebsiteProfileItem(
        **base.model_dump(), profile=parse_profile(website.profile)
    )


@router.patch("/api/customers/{customer_id}", response_model=CustomerWebsiteProfileItem)
async def update_customer(
    customer_id: str,
    payload: CustomerWebsiteUpdateRequest,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    website = (
        db.query(CustomerWebsite)
        .filter(CustomerWebsite.id == customer_id)
        .first()
    )
    if not website:
        raise HTTPException(status_code=404, detail="Klant niet gevonden.")

    updates: dict[str, Any] = {"updated_at": utc_now_iso()}

    if isinstance(payload.name, str):
        next_name = payload.name.strip()
        if not next_name:
            raise HTTPException(status_code=400, detail="Naam mag niet leeg zijn.")
        updates["name"] = next_name

    if isinstance(payload.base_url, str):
        try:
            next_base_url, next_domain = normalize_website_url(payload.base_url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        duplicate = (
            db.query(CustomerWebsite)
            .filter(
                CustomerWebsite.domain == next_domain,
                CustomerWebsite.id != customer_id,
            )
            .first()
        )
        if duplicate:
            raise HTTPException(
                status_code=409,
                detail="Er bestaat al een klant met dit domein.",
            )
        updates["base_url"] = next_base_url
        updates["domain"] = next_domain

    provided = payload.model_fields_set
    if "seo_customer_since" in provided:
        updates["seo_customer_since"] = payload.seo_customer_since
    if "seo_goals" in provided:
        updates["seo_goals"] = (
            payload.seo_goals.strip() or None
            if isinstance(payload.seo_goals, str)
            else None
        )
    if "category_id" in provided:
        next_category_id = payload.category_id or None
        if next_category_id:
            category = (
                db.query(CustomerCategory)
                .filter(CustomerCategory.id == next_category_id)
                .first()
            )
            if not category:
                raise HTTPException(
                    status_code=400, detail="Categorie niet gevonden."
                )
        updates["category_id"] = next_category_id
    if "kind" in provided and payload.kind is not None:
        updates["kind"] = payload.kind
    if "target_blogs_per_month" in provided:
        updates["target_blogs_per_month"] = payload.target_blogs_per_month
    if "target_links_per_month" in provided:
        updates["target_links_per_month"] = payload.target_links_per_month
    if "spreadsheet_url" in provided:
        updates["spreadsheet_url"] = (
            payload.spreadsheet_url.strip() or None
            if isinstance(payload.spreadsheet_url, str)
            else None
        )
    if "tone_of_voice" in provided:
        updates["tone_of_voice"] = (
            payload.tone_of_voice.strip() or None
            if isinstance(payload.tone_of_voice, str)
            else None
        )
    if "form_of_address" in provided:
        updates["form_of_address"] = payload.form_of_address
    if "profile" in provided:
        # null = leegmaken, een object vervangt het hele (al opgeschoonde) profiel.
        updates["profile"] = (
            payload.profile.model_dump() if payload.profile is not None else None
        )
    if "sitemap_url" in provided:
        updates["sitemap_url"] = _clean_sitemap_url(payload.sitemap_url)

    if len(updates) == 1:
        raise HTTPException(status_code=400, detail="Geen wijzigingen ontvangen.")

    db.query(CustomerWebsite).filter(CustomerWebsite.id == customer_id).update(
        updates  # type: ignore
    )
    db.commit()

    updated_website = (
        db.query(CustomerWebsite)
        .filter(CustomerWebsite.id == customer_id)
        .first()
    )
    if not updated_website:
        raise HTTPException(status_code=500, detail="Kon klant niet bijwerken.")
    category_names = _category_name_map(db, [updated_website.category_id])
    base = to_customer_website_item(
        {
            **_row_to_dict(updated_website),
            "category_name": category_names.get(str(updated_website.category_id))
            if updated_website.category_id
            else None,
        }
    )
    return CustomerWebsiteProfileItem(
        **base.model_dump(), profile=parse_profile(updated_website.profile)
    )


@router.delete("/api/customers/{customer_id}")
async def delete_customer(
    customer_id: str,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    website = (
        db.query(CustomerWebsite)
        .filter(CustomerWebsite.id == customer_id)
        .first()
    )
    if not website:
        raise HTTPException(status_code=404, detail="Klant niet gevonden.")

    running_scan = (
        db.query(SerpScan)
        .filter(
            SerpScan.website_id == customer_id,
            SerpScan.status.in_(["pending", "processing"]),
        )
        .first()
    )
    if running_scan:
        raise HTTPException(
            status_code=409,
            detail="Er draait nog een scan voor deze klant. Annuleer de scan eerst.",
        )

    running_meta = (
        db.query(WebsiteMetaRun)
        .filter(
            WebsiteMetaRun.website_id == customer_id,
            WebsiteMetaRun.status.in_(["pending", "processing"]),
        )
        .first()
    )
    if running_meta:
        raise HTTPException(
            status_code=409,
            detail="Er draait nog een meta run voor deze klant.",
        )

    delete_customer_website_cascade(db, customer_id)
    db.commit()
    return {"success": True}


@router.get("/api/customer-categories", response_model=CustomerCategoriesResponse)
async def list_customer_categories(
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    categories = db.query(CustomerCategory).order_by(CustomerCategory.name.asc()).all()
    counts = _customer_counts_by_category(db)
    return CustomerCategoriesResponse(
        categories=[
            CustomerCategoryItem(
                id=str(c.id),
                name=c.name,
                customer_count=counts.get(str(c.id), 0),
                created_at=c.created_at,
                updated_at=c.updated_at,
            )
            for c in categories
        ]
    )


@router.post("/api/customer-categories", response_model=CustomerCategoryItem)
async def create_customer_category(
    payload: CustomerCategoryCreateRequest,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    name = str(payload.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Naam is verplicht.")

    duplicate = (
        db.query(CustomerCategory)
        .filter(func.lower(CustomerCategory.name) == name.lower())
        .first()
    )
    if duplicate:
        raise HTTPException(status_code=409, detail="Deze categorie bestaat al.")

    now = utc_now_iso()
    category = CustomerCategory(
        id=str(uuid.uuid4()),
        name=name,
        created_by=user_id,
        created_at=now,
        updated_at=now,
    )
    db.add(category)
    db.commit()
    db.refresh(category)
    return CustomerCategoryItem(
        id=str(category.id),
        name=category.name,
        customer_count=0,
        created_at=category.created_at,
        updated_at=category.updated_at,
    )


@router.patch(
    "/api/customer-categories/{category_id}", response_model=CustomerCategoryItem
)
async def update_customer_category(
    category_id: str,
    payload: CustomerCategoryUpdateRequest,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    category = (
        db.query(CustomerCategory).filter(CustomerCategory.id == category_id).first()
    )
    if not category:
        raise HTTPException(status_code=404, detail="Categorie niet gevonden.")

    name = str(payload.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Naam mag niet leeg zijn.")

    duplicate = (
        db.query(CustomerCategory)
        .filter(
            func.lower(CustomerCategory.name) == name.lower(),
            CustomerCategory.id != category_id,
        )
        .first()
    )
    if duplicate:
        raise HTTPException(status_code=409, detail="Deze categorie bestaat al.")

    category.name = name
    category.updated_at = utc_now_iso()
    db.commit()
    db.refresh(category)
    counts = _customer_counts_by_category(db)
    return CustomerCategoryItem(
        id=str(category.id),
        name=category.name,
        customer_count=counts.get(str(category.id), 0),
        created_at=category.created_at,
        updated_at=category.updated_at,
    )


@router.delete("/api/customer-categories/{category_id}")
async def delete_customer_category(
    category_id: str,
    user_id: str = Depends(require_user_id),
    db: Session = Depends(get_db),
):
    category = (
        db.query(CustomerCategory).filter(CustomerCategory.id == category_id).first()
    )
    if not category:
        raise HTTPException(status_code=404, detail="Categorie niet gevonden.")

    db.query(CustomerWebsite).filter(
        CustomerWebsite.category_id == category_id
    ).update({"category_id": None})
    db.delete(category)
    db.commit()
    return {"success": True}
