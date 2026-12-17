from __future__ import annotations

import secrets
from datetime import date, datetime
from typing import Any, Optional

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.sql import text


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    # Meldingen (belletje): een melding telt als ongelezen als hij nieuwer is dan dit tijdstip.
    notifications_seen_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class AuthRefreshToken(Base):
    __tablename__ = "auth_refresh_tokens"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), nullable=False)
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    revoked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CsvUpload(Base):
    __tablename__ = "csv_uploads"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    template: Mapped[str] = mapped_column(Text, nullable=False)
    skipped_rows: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("'0'")
    )
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    dismissed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    rows: Mapped[list["CsvRow"]] = relationship("CsvRow", back_populates="upload")


class CsvRow(Base):
    __tablename__ = "csv_rows"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    upload_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("csv_uploads.id"), nullable=False
    )
    data: Mapped[Any] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    upload: Mapped["CsvUpload"] = relationship("CsvUpload", back_populates="rows")
    jobs: Mapped[list["Job"]] = relationship(
        "Job", back_populates="row", foreign_keys="Job.row_id"
    )


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    row_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("csv_rows.id"), nullable=True
    )
    blog_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("blogs.id"), nullable=True
    )
    landing_page_row_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("landing_page_rows.id"), nullable=True
    )
    job_type: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'blog_generation'")
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'pending'")
    )
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    row: Mapped[Optional["CsvRow"]] = relationship(
        "CsvRow", back_populates="jobs", foreign_keys=[row_id]
    )
    blog: Mapped[Optional["Blog"]] = relationship(
        "Blog", back_populates="generation_job", foreign_keys=[blog_id]
    )
    landing_page_row: Mapped[Optional["LandingPageRow"]] = relationship(
        "LandingPageRow", back_populates="jobs", foreign_keys=[landing_page_row_id]
    )


class Blog(Base):
    __tablename__ = "blogs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("jobs.id"), nullable=False
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    share_token: Mapped[str] = mapped_column(
        String(43), nullable=False, unique=True, index=True,
        default=lambda: secrets.token_urlsafe(32),
    )
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    is_public: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    customer_website_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    published_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    placement_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    generation_job: Mapped[list["Job"]] = relationship(
        "Job", back_populates="blog", foreign_keys="Job.blog_id"
    )
    blog_job: Mapped[Optional["Job"]] = relationship(
        "Job", foreign_keys=[job_id], primaryjoin="Blog.job_id == Job.id"
    )
    images: Mapped[list["BlogImage"]] = relationship("BlogImage", back_populates="blog")
    publications: Mapped[list["BlogPublication"]] = relationship(
        "BlogPublication", back_populates="blog"
    )


class WordPressSite(Base):
    __tablename__ = "wordpress_sites"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    base_url: Mapped[str] = mapped_column(Text, nullable=False)
    wp_login: Mapped[str] = mapped_column(Text, nullable=False)
    app_password_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    publications: Mapped[list["BlogPublication"]] = relationship(
        "BlogPublication", back_populates="wordpress_site"
    )


class BlogPublication(Base):
    __tablename__ = "blog_publications"
    __table_args__ = (
        UniqueConstraint(
            "blog_id", "wordpress_site_id", name="uq_blog_publications_blog_site"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    blog_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("blogs.id"), nullable=False
    )
    wordpress_site_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("wordpress_sites.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'pending'")
    )
    requested_by: Mapped[str] = mapped_column(String(36), nullable=False)
    wp_post_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    wp_post_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    wp_media_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    blog_image_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    wp_status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'draft'")
    )
    scheduled_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    wp_category_ids: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    error_code: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    warning_code: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    warning_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    blog: Mapped["Blog"] = relationship("Blog", back_populates="publications")
    wordpress_site: Mapped["WordPressSite"] = relationship(
        "WordPressSite", back_populates="publications"
    )


class BlogImage(Base):
    __tablename__ = "blog_images"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    blog_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("blogs.id"), nullable=False
    )
    source: Mapped[str] = mapped_column(Text, nullable=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    mime_type: Mapped[str] = mapped_column(Text, nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    width: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    height: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    is_primary: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    generation_prompt: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    blog: Mapped["Blog"] = relationship("Blog", back_populates="images")


class CustomerCategory(Base):
    __tablename__ = "customer_categories"
    __table_args__ = (
        UniqueConstraint("name", name="uq_customer_categories_name"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    customer_websites: Mapped[list["CustomerWebsite"]] = relationship(
        "CustomerWebsite", back_populates="category"
    )


# Vaste soorten klant (los van de vrije branche/categorie). Gelijk houden met `CustomerKind`
# in features/seo_tracker/schemas.py en de CHECK-constraint uit migratie 0073.
CUSTOMER_KINDS: tuple[str, ...] = ("klant", "affiliate", "lead")


class CustomerWebsite(Base):
    __tablename__ = "customer_websites"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    base_url: Mapped[str] = mapped_column(Text, nullable=False)
    domain: Mapped[str] = mapped_column(Text, nullable=False)
    seo_customer_since: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    seo_goals: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Schrijfstijl voor teksten (content brief): vrije tekst en de aanspreekvorm "je" | "u".
    tone_of_voice: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    form_of_address: Mapped[Optional[str]] = mapped_column(String(2), nullable=True)
    # Klantprofiel (bedrijf, diensten en prijzen, USP's, bewijs, regels voor AI-content). De vorm
    # en het opschonen staan in features/customers/profile.py; lezen altijd via `parse_profile`.
    profile: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    category_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("customer_categories.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Soort: "klant" | "affiliate" (affiliate/intern) | "lead"; zie CUSTOMER_KINDS.
    kind: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'klant'"), default="klant"
    )
    target_blogs_per_month: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True
    )
    target_links_per_month: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True
    )
    spreadsheet_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    launch_is_webshop: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    monday_board_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    monday_board_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    monday_group_fase1_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    monday_group_fase2_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    monday_group_fase3_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    monday_group_fase4_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Groep van de livegangchecklist (livegangscans hebben phase = 5).
    monday_group_fase5_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Groep van de sitemap-monitor (monitorscans hebben phase = 6).
    monday_group_fase6_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Dagelijkse sitemap-monitor aan/uit voor deze klant. Standaard uit; gaat aan na de
    # eerste voltooide nulmeting (fase 1).
    sitemap_monitor_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Hoofdschakelaar "Automatische scans voor deze klant" (features/scan_schedules). Standaard
    # uit; staat hij uit, dan draait er niets automatisch, maar de planningen blijven bewaard.
    auto_scans_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Wekelijkse meting van de AI-zichtbaarheid aan/uit voor deze klant (los van de
    # hoofdschakelaar hierboven). Standaard aan; de meting draait alleen als de site ook in de
    # AI-tracking van ProRankTracker staat. De knop Vernieuwen werkt ook als deze uit staat.
    ai_visibility_weekly_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    # Handmatig gekozen Search Console-property (bijv. "sc-domain:example.nl").
    # Leeg = automatisch zoeken op domein.
    gsc_property: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Handmatige sitemap-URL. Alleen gebruikt als de scans zelf geen sitemap vinden
    # (robots.txt en de standaardadressen). Leeg = automatisch.
    sitemap_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    category: Mapped[Optional["CustomerCategory"]] = relationship(
        "CustomerCategory", back_populates="customer_websites"
    )
    keywords: Mapped[list["WebsiteKeyword"]] = relationship(
        "WebsiteKeyword", back_populates="website"
    )
    serp_scans: Mapped[list["SerpScan"]] = relationship(
        "SerpScan", back_populates="website"
    )
    meta_runs: Mapped[list["WebsiteMetaRun"]] = relationship(
        "WebsiteMetaRun", back_populates="website"
    )
    sheet_columns: Mapped[list["CustomerSheetColumn"]] = relationship(
        "CustomerSheetColumn", back_populates="customer_website"
    )


class CustomerSheetColumn(Base):
    __tablename__ = "customer_sheet_columns"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    label: Mapped[str] = mapped_column(Text, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    customer_website: Mapped["CustomerWebsite"] = relationship(
        "CustomerWebsite", back_populates="sheet_columns"
    )
    cells: Mapped[list["CustomerSheetCell"]] = relationship(
        "CustomerSheetCell", back_populates="column"
    )


class CustomerSheetCell(Base):
    __tablename__ = "customer_sheet_cells"
    __table_args__ = (
        UniqueConstraint(
            "column_id", "blog_id", name="uq_customer_sheet_cells_column_blog"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    column_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_sheet_columns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    blog_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("blogs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    column: Mapped["CustomerSheetColumn"] = relationship(
        "CustomerSheetColumn", back_populates="cells"
    )


class WebsiteKeyword(Base):
    __tablename__ = "website_keywords"
    __table_args__ = (
        UniqueConstraint(
            "website_id", "keyword", name="uq_website_keywords_website_keyword"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    website_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("customer_websites.id"), nullable=False
    )
    keyword: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    website: Mapped["CustomerWebsite"] = relationship(
        "CustomerWebsite", back_populates="keywords"
    )
    serp_scan_results: Mapped[list["SerpScanResult"]] = relationship(
        "SerpScanResult", back_populates="keyword"
    )


class SerpScan(Base):
    __tablename__ = "serp_scans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    website_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("customer_websites.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'pending'")
    )
    requested_by: Mapped[str] = mapped_column(String(36), nullable=False)
    market: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'google_nl_desktop'")
    )
    total_keywords: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("'0'")
    )
    processed_keywords: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("'0'")
    )
    failed_keywords: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("'0'")
    )
    max_requests_per_scan: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("'25'")
    )
    skipped_due_to_limit: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("'0'")
    )
    truncated_by_limit: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    website: Mapped["CustomerWebsite"] = relationship(
        "CustomerWebsite", back_populates="serp_scans"
    )
    results: Mapped[list["SerpScanResult"]] = relationship(
        "SerpScanResult", back_populates="scan"
    )


class SerpScanResult(Base):
    __tablename__ = "serp_scan_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    scan_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("serp_scans.id"), nullable=False
    )
    website_id: Mapped[str] = mapped_column(String(36), nullable=False)
    keyword_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("website_keywords.id"), nullable=False
    )
    keyword: Mapped[str] = mapped_column(Text, nullable=False)
    position: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    result_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    matched_host: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    serp_checked_depth: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("'100'")
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    scan: Mapped["SerpScan"] = relationship("SerpScan", back_populates="results")
    keyword: Mapped["WebsiteKeyword"] = relationship(  # type: ignore[assignment]
        "WebsiteKeyword", back_populates="serp_scan_results", foreign_keys=[keyword_id]
    )


class WebsiteMetaRun(Base):
    __tablename__ = "website_meta_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    website_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("customer_websites.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'pending'")
    )
    requested_by: Mapped[str] = mapped_column(String(36), nullable=False)
    source: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'sitemap_first'")
    )
    total_pages: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("'0'")
    )
    processed_pages: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("'0'")
    )
    failed_pages: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("'0'")
    )
    max_pages_per_run: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("'50'")
    )
    skipped_due_to_limit: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("'0'")
    )
    include_paths: Mapped[Any] = mapped_column(
        JSON, nullable=False, server_default=text("'[]'")
    )
    exclude_paths: Mapped[Any] = mapped_column(
        JSON, nullable=False, server_default=text("'[]'")
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    website: Mapped["CustomerWebsite"] = relationship(
        "CustomerWebsite", back_populates="meta_runs"
    )
    pages: Mapped[list["WebsiteMetaPage"]] = relationship(
        "WebsiteMetaPage", back_populates="run"
    )


class WebsiteMetaPage(Base):
    __tablename__ = "website_meta_pages"
    __table_args__ = (
        UniqueConstraint("run_id", "url", name="uq_website_meta_pages_run_url"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("website_meta_runs.id"), nullable=False
    )
    website_id: Mapped[str] = mapped_column(String(36), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    current_title: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    current_description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    suggested_title: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    suggested_description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    approved_title: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    approved_description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    review_status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'pending_review'")
    )
    generation_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reviewed_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    run: Mapped["WebsiteMetaRun"] = relationship(
        "WebsiteMetaRun", back_populates="pages"
    )


class BlogGenerationSettings(Base):
    __tablename__ = "blog_generation_settings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), nullable=False, unique=True)
    system_prompt: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reasoning_effort: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    model: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    max_output_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    image_style_instruction: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    image_size: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    image_model: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    image_quality: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    image_output_format: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    image_output_compression: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class LandingPageUpload(Base):
    __tablename__ = "landing_page_uploads"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    template: Mapped[str] = mapped_column(Text, nullable=False)
    skipped_rows: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("'0'")
    )
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    dismissed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    rows: Mapped[list["LandingPageRow"]] = relationship(
        "LandingPageRow", back_populates="upload"
    )


class LandingPageRow(Base):
    __tablename__ = "landing_page_rows"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    upload_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("landing_page_uploads.id"), nullable=False
    )
    data: Mapped[Any] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    upload: Mapped["LandingPageUpload"] = relationship(
        "LandingPageUpload", back_populates="rows"
    )
    jobs: Mapped[list["Job"]] = relationship(
        "Job", back_populates="landing_page_row", foreign_keys="[Job.landing_page_row_id]"
    )


class LandingPage(Base):
    __tablename__ = "landing_pages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("jobs.id"), nullable=False
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    meta_title: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    meta_description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    slug: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    share_token: Mapped[str] = mapped_column(
        String(43), nullable=False, unique=True, index=True,
        default=lambda: secrets.token_urlsafe(32),
    )
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    is_public: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    customer_website_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    landing_page_job: Mapped[Optional["Job"]] = relationship(
        "Job", foreign_keys=[job_id], primaryjoin="LandingPage.job_id == Job.id"
    )


class LandingPageGenerationSettings(Base):
    __tablename__ = "landing_page_generation_settings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), nullable=False, unique=True)
    system_prompt: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reasoning_effort: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    model: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    max_output_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class UserAISettings(Base):
    __tablename__ = "user_ai_settings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), nullable=False, unique=True)
    encrypted_openai_api_key: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class AIModelSetting(Base):
    """Gekozen Claude-model per AI-functie, voor het hele bureau (Instellingen › Bureau › AI-modellen).

    Geen rij = het standaardmodel (`app.services.ai_models.DEFAULT_MODEL`). De sleutels staan in
    `app.services.ai_models.FUNCTIONS`.
    """

    __tablename__ = "ai_model_settings"

    function_key: Mapped[str] = mapped_column(String(50), primary_key=True)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    updated_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class OAuthConnection(Base):
    """Eén OAuth-koppeling voor de hele app, per externe dienst (nu: Bing Webmaster)."""

    __tablename__ = "oauth_connections"

    provider: Mapped[str] = mapped_column(String(50), primary_key=True)
    refresh_token_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    # API en worker draaien los van elkaar: het access-token staat hier, niet in het proces.
    access_token_encrypted: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    access_token_expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    connected_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    connected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    # Gezet als verversen mislukt (toegang ingetrokken): de koppeling moet opnieuw.
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class WebsiteAudit(Base):
    __tablename__ = "website_audits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    domain: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'pending'")
    )
    total_pages: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("'0'")
    )
    scanned_pages: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("'0'")
    )
    failed_pages: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("'0'")
    )
    max_pages: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("'50'")
    )
    crawl_source: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    summary: Mapped[Any] = mapped_column(JSON, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    pages: Mapped[list["AuditPage"]] = relationship("AuditPage", back_populates="audit")
    issues: Mapped[list["AuditIssue"]] = relationship(
        "AuditIssue", back_populates="audit"
    )


class AuditPage(Base):
    __tablename__ = "audit_pages"
    __table_args__ = (
        UniqueConstraint("audit_id", "url", name="uq_audit_pages_audit_url"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    audit_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("website_audits.id"), nullable=False
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'pending'")
    )
    typography_data: Mapped[Any] = mapped_column(JSON, nullable=True)
    performance_data: Mapped[Any] = mapped_column(JSON, nullable=True)
    accessibility_data: Mapped[Any] = mapped_column(JSON, nullable=True)
    console_errors: Mapped[Any] = mapped_column(JSON, nullable=True)
    meta_data: Mapped[Any] = mapped_column(JSON, nullable=True)
    links_data: Mapped[Any] = mapped_column(JSON, nullable=True)
    responsive_data: Mapped[Any] = mapped_column(JSON, nullable=True)
    screenshots: Mapped[Any] = mapped_column(JSON, nullable=True)
    issue_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("'0'")
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    audit: Mapped["WebsiteAudit"] = relationship("WebsiteAudit", back_populates="pages")
    issues: Mapped[list["AuditIssue"]] = relationship(
        "AuditIssue", back_populates="page"
    )


class AuditIssue(Base):
    __tablename__ = "audit_issues"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    audit_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("website_audits.id"), nullable=False
    )
    page_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("audit_pages.id"), nullable=True
    )
    category: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    selector: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    page_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    issue_metadata: Mapped[Any] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    audit: Mapped["WebsiteAudit"] = relationship(
        "WebsiteAudit", back_populates="issues"
    )
    page: Mapped[Optional["AuditPage"]] = relationship(
        "AuditPage", back_populates="issues"
    )


class LaunchScan(Base):
    __tablename__ = "launch_scans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    phase: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1")
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'pending'")
    )
    base_url: Mapped[str] = mapped_column(Text, nullable=False)
    discovery_source: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    total_urls: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    inventoried_urls: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    failed_urls: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    max_pages: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("500")
    )
    vitals_max_pages: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("100")
    )
    vitals_total: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    vitals_measured: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    source_scan_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("launch_scans.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    checklist: Mapped[Any] = mapped_column(JSON, nullable=True)
    ai_checks: Mapped[Any] = mapped_column(JSON, nullable=True)
    summary_stats: Mapped[Any] = mapped_column(JSON, nullable=True)
    ai_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    agent_trace: Mapped[Any] = mapped_column(JSON, nullable=True)
    warnings: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Ahrefs-snapshot van het domein (fase 1): baseline, verbruik en herkomst.
    ahrefs: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Fase 4: Search Console-snapshot (prestaties, sitemaps, URL-inspectie).
    search_console: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Fase 4: Bing Webmaster-snapshot (index, crawlfouten, sitemaps, klikken).
    bing_webmaster: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Fase 1, 2 en 4: ProRankTracker-snapshot (AI-zichtbaarheid per platform en per prompt).
    proranktracker: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Fase 4: de ronde (kwartaal) waar de scan bij hoort, bijv. "2026-Q4".
    period: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Fase 1 en 4: robots.txt tijdens de scan (afgekapt; "" = er was geen robots.txt) en het
    # aantal URL's uit de sitemaps. NULL = onbekend (scan van vóór deze kolommen of niet op te halen).
    robots_txt: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    sitemap_url_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Fase 1: browsercontrole na de nulmeting (worker/browser_check.py): {status, done, total,
    # failed_pages, started_at, finished_at, error}. NULL voor scans van vóór deze kolom.
    browser_check: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Fase 1: AI-beoordeling van handmatig gekozen pagina's (worker/ai_review.py): {status, done,
    # total, failed_pages, started_at, finished_at, error} plus interne sleutels. NULL = nooit gestart.
    ai_review: Mapped[Any] = mapped_column(JSON, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class LaunchScanPage(Base):
    __tablename__ = "launch_scan_pages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    scan_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("launch_scans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    in_sitemap: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    status_code: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    final_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    redirect_chain: Mapped[Any] = mapped_column(JSON, nullable=True)
    response_time_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    content_type: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    size_bytes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    http_version: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    indexable: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    indexability_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    meta_robots: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    title: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    title_length: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    meta_description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    meta_description_length: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True
    )
    h1: Mapped[Any] = mapped_column(JSON, nullable=True)
    h1_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    h2: Mapped[Any] = mapped_column(JSON, nullable=True)
    canonical: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    word_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Woorden buiten nav/header/footer/aside; NULL als de pagina geen van die elementen heeft.
    main_word_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    lang: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    hreflang: Mapped[Any] = mapped_column(JSON, nullable=True)
    internal_links: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    external_links: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    broken_links: Mapped[Any] = mapped_column(JSON, nullable=True)
    images_total: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    images_missing_alt: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    schema_types: Mapped[Any] = mapped_column(JSON, nullable=True)
    open_graph: Mapped[Any] = mapped_column(JSON, nullable=True)
    cwv: Mapped[Any] = mapped_column(JSON, nullable=True)
    cwv_status: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Verrijking door fase 2 (GEO/SEO-checklist)
    page_type: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    page_type_source: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    jsonld: Mapped[Any] = mapped_column(JSON, nullable=True)
    click_depth: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    inlinks: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    outlinks: Mapped[Any] = mapped_column(JSON, nullable=True)
    signals: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Ahrefs: organisch verkeer en verwijzende domeinen per URL (scalair voor sorteren/filteren).
    org_traffic: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    refdomains: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    ahrefs: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Extra gegevens per pagina uit fase 1 (dict): "heading_levels" (koppen in paginavolgorde),
    # "placeholder_text" (fragment rond "lorem ipsum" of None) en "large_images"
    # ([{url, bytes}], None = niet gecontroleerd). NULL voor scans van vóór deze kolom.
    facts: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Gegenereerde JSON-LD ("Maak schema"): {jsonld, types, placeholders, notes, problems}.
    # Gaat niet mee naar een rescan.
    schema_suggestion: Mapped[Any] = mapped_column(JSON, nullable=True)
    schema_suggestion_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Eigen keuze van schema-types voor "Maak schema" (lijst met typenamen); None = automatisch
    # op paginatype. Gaat niet mee naar een rescan.
    schema_target_types: Mapped[Any] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class LaunchChecklistState(Base):
    """Handmatige status per checklistpunt per klant (blijft over scans heen).

    `period` is leeg voor fase 2 en 3; fase 4 bewaart de status per ronde (kwartaal).
    """

    __tablename__ = "launch_checklist_states"
    __table_args__ = (
        UniqueConstraint(
            "customer_website_id", "item_key", "period", name="uq_launch_checklist_state"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    item_key: Mapped[str] = mapped_column(Text, nullable=False)
    period: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    manual_status: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    updated_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    external_provider: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    external_item_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    external_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    pushed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class LaunchPageTypeOverride(Base):
    """Handmatige correctie van het paginatype, per klant en pad."""

    __tablename__ = "launch_page_type_overrides"
    __table_args__ = (
        UniqueConstraint("customer_website_id", "path", name="uq_launch_page_type_override"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    path: Mapped[str] = mapped_column(Text, nullable=False)
    page_type: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class LaunchMondayTopic(Base):
    """Monday-hoofditem per klant en onderwerp (issue_type).

    Fase-1 actiepunten per pagina worden subitems van dit hoofditem, zodat het
    bord op onderwerp gegroepeerd is. Blijft over scans heen bestaan.
    """

    __tablename__ = "launch_monday_topics"
    __table_args__ = (
        UniqueConstraint("customer_website_id", "issue_type", name="uq_launch_monday_topic"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    issue_type: Mapped[str] = mapped_column(Text, nullable=False)
    item_id: Mapped[str] = mapped_column(Text, nullable=False)
    item_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class LaunchScanIssue(Base):
    __tablename__ = "launch_scan_issues"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    scan_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("launch_scans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    page_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("launch_scan_pages.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    issue_type: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    recommendation: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    details: Mapped[Any] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'open'")
    )
    external_provider: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    external_item_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    external_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    pushed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Gegenereerde opdracht voor Claude Code ("Maak prompt"); gaat niet mee naar een rescan.
    fix_prompt: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    fix_prompt_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class LaunchSitemapSnapshot(Base):
    """Laatst bekende sitemap-stand per klant voor de dagelijkse sitemap-monitor.

    `entries` is `{url_key: {"url": ..., "lastmod": ... | None}}`; `recent_changes`
    is een lijst `{"kind": "new" | "changed" | "removed", "url", "lastmod",
    "detected_at"}`, nieuwste eerst en begrensd (zie de monitorservice).
    `run_log` is per controle (run) één regel `{"at", "kind", "new", "changed",
    "removed", "scanned", "issues_found", "resolved", "error"}`, nieuwste eerst en
    begrensd op MAX_RUN_LOG (zie `run_log_item` in de monitorservice).
    """

    __tablename__ = "launch_sitemap_snapshots"

    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        primary_key=True,
    )
    entries: Mapped[Any] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )
    recent_changes: Mapped[Any] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    run_log: Mapped[Any] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    # Laatste controle (ook zonder wijzigingen) en laatste keer dat er iets veranderde.
    checked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    changed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Fout van de laatste run (lege/onbereikbare sitemap); leeg na een geslaagde run.
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CustomerQuickWins(Base):
    """Laatst opgehaalde Ahrefs-quick wins (positie 4–20) per klant voor het klantdashboard.

    `rows` is een lijst al omgezette rijen `{keyword, position, delta, volume, kd, url, kans}`
    in de volgorde van Ahrefs (volume aflopend). `target` en `country` horen bij de stand:
    wijzigt het domein of het land, dan wordt opnieuw opgehaald.
    """

    __tablename__ = "customer_quick_wins"

    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        primary_key=True,
    )
    target: Mapped[str] = mapped_column(Text, nullable=False)
    country: Mapped[str] = mapped_column(Text, nullable=False)
    rows: Mapped[Any] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    # Verbruikte Ahrefs-units van de laatste geslaagde ophaalactie.
    units: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    # Laatste geslaagde ophaalactie (ook bij 0 rijen); leeg zolang er nooit iets is opgehaald.
    fetched_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Fout van de laatste poging; leeg na een geslaagde ophaalactie.
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CustomerRankSnapshot(Base):
    """Dagelijkse momentopname van de ProRankTracker-posities per klant voor het bureau-overzicht.

    `state`: ok | not_configured | not_tracked | error (zoals de rankings van het klantdashboard).
    `keywords`, `top10` en `top10_month_ago` zijn alleen gevuld bij `ok`; `top10_month_ago` blijft
    leeg als ProRankTracker geen positie van een maand geleden gaf. `drops` is een lijst
    `{keyword, rank, month_ago_rank, url}` (grootste daling eerst; `rank` leeg = niet in de top 100).
    De regels staan in `features/agency_overview/services/rank_snapshots.py`.
    """

    __tablename__ = "customer_rank_snapshots"

    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        primary_key=True,
    )
    state: Mapped[str] = mapped_column(Text, nullable=False)
    message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    keywords: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    top10: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    top10_month_ago: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    drops: Mapped[Any] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    # Tijdstip van de laatste ophaalpoging (ook bij een fout).
    fetched_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CustomerKeywordPosition(Base):
    """Positie van één zoekwoord van een klant op één dag (scherm Posities).

    Eén rij per klant, `keyword_key`, `location`, `engine` en `date` (dag in Europe/Amsterdam).
    `tracker`: prt | dataforseo | ahrefs; `source`: daily (dagelijkse ronde of knop) | backfill
    (terugvullen uit ProRankTracker, overschrijft niets) | check (losse controle via DataForSEO of
    Ahrefs). `position` leeg = niet in de top 100. `week_ago_position` en `month_ago_position` zijn
    de waarden die ProRankTracker zelf meegeeft (terugval voor de delta's). De regels staan in
    `features/customers/services/position_history.py`.
    """

    __tablename__ = "customer_keyword_positions"
    __table_args__ = (
        UniqueConstraint(
            "customer_website_id", "keyword_key", "location", "engine", "date",
            name="uq_customer_keyword_positions_day",
        ),
        Index("ix_customer_keyword_positions_customer_date", "customer_website_id", "date"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        nullable=False,
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)
    keyword_key: Mapped[str] = mapped_column(Text, nullable=False)
    keyword: Mapped[str] = mapped_column(Text, nullable=False)
    location: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    engine: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    tracker: Mapped[str] = mapped_column(
        String(20), nullable=False, default="prt", server_default=text("'prt'")
    )
    prt_url_term_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    position: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    volume: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    week_ago_position: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    month_ago_position: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    source: Mapped[str] = mapped_column(
        String(20), nullable=False, default="daily", server_default=text("'daily'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CustomerTrackedKeyword(Base):
    """Een gevolgd zoekwoord van een klant (scherm Posities › Gevolgd).

    `tracker`: prt | dataforseo | ahrefs. `status`: active | pending (wacht tot het zoekwoord in
    ProRankTracker opduikt) | failed (laatste controle mislukt, zie `last_error`) | removed (niet
    meer volgen; blijft bewaard). `origin`: prt (vanzelf uit ProRankTracker), manual, of de bron
    van het voorstel (search_console, ahrefs, competitor_monitor, content_gap, opportunities,
    research, competitors). `location` is de weergavenaam ("Nederland"), `device` desktop | mobile.
    Uniek per klant, `keyword_key`, `location` en `device` zolang de status niet removed is
    (partiële index). `approved_by`/`approved_at`: wie akkoord gaf voor termen in ProRankTracker.
    De regels staan in `features/rank_tracking/services/tracked.py`.
    """

    __tablename__ = "customer_tracked_keywords"
    __table_args__ = (
        Index(
            "uq_customer_tracked_keywords_live",
            "customer_website_id", "keyword_key", "location", "device",
            unique=True,
            postgresql_where=text("status <> 'removed'"),
            sqlite_where=text("status <> 'removed'"),
        ),
        Index("ix_customer_tracked_keywords_tracker", "tracker", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        nullable=False,
    )
    keyword: Mapped[str] = mapped_column(Text, nullable=False)
    keyword_key: Mapped[str] = mapped_column(Text, nullable=False)
    location: Mapped[str] = mapped_column(
        Text, nullable=False, default="Nederland", server_default=text("'Nederland'")
    )
    device: Mapped[str] = mapped_column(
        String(20), nullable=False, default="desktop", server_default=text("'desktop'")
    )
    tracker: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="active", server_default=text("'active'")
    )
    origin: Mapped[str] = mapped_column(
        String(40), nullable=False, default="manual", server_default=text("'manual'")
    )
    prt_url_term_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Laatste geslaagde controle via DataForSEO of Ahrefs (leeg bij PRT: die meet dagelijks).
    last_checked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    approved_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CustomerKeywordSuggestion(Base):
    """Een voorgesteld zoekwoord om te volgen (scherm Posities › Voorstellen).

    `group`: found (de site wordt er al op gevonden) | opportunities (kans uit de zoekwoordschermen).
    `sources` is een lijst bronlabels ("Search Console", "Ahrefs", ...). `priority`: high | medium |
    low; `reason` en `service` komen van Claude (leeg als Claude niet meedeed). `status`: open |
    added | dismissed (Niet volgen: komt nooit terug). Eén rij per klant en `keyword_key`; Vernieuwen
    vervangt de open voorstellen. De regels staan in `features/rank_tracking/services/suggestions.py`.
    """

    __tablename__ = "customer_keyword_suggestions"
    __table_args__ = (
        UniqueConstraint("customer_website_id", "keyword_key", name="uq_customer_keyword_suggestions_key"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        nullable=False,
    )
    keyword: Mapped[str] = mapped_column(Text, nullable=False)
    keyword_key: Mapped[str] = mapped_column(Text, nullable=False)
    group: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    service: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    priority: Mapped[str] = mapped_column(
        String(10), nullable=False, default="medium", server_default=text("'medium'")
    )
    sources: Mapped[Any] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    volume: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    position: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    position_source: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="open", server_default=text("'open'")
    )
    generated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CustomerKeywordSuggestionRun(Base):
    """Staat van de laatste keer Vernieuwen van de voorstellen, één rij per klant.

    `status`: running | ok | error. `warnings` is een lijst `{source, message}` (bronnen die niet
    gelezen konden worden, of Claude die niet meedeed). `ai`: Claude heeft de voorstellen geordend.
    `updated_at` is het levensteken van de worker.
    """

    __tablename__ = "customer_keyword_suggestion_runs"

    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        primary_key=True,
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="running", server_default=text("'running'")
    )
    message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    warnings: Mapped[Any] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    ai: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    ai_usage: Mapped[Any] = mapped_column(JSON, nullable=True)
    generated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class GoogleUpdate(Base):
    """Ranking-update uit de statusfeed van Google Search voor het scherm Google-updates.

    Eén rij per update; `id` is het id uit de feed (geen FK's) en rijen worden nooit verwijderd.
    `kind`: core | spam | discover | other. `status`: announced | rolling | done (de regels staan
    in `features/google_updates/services/feed.py`). `notes` is een lijst
    `{when: iso, status: str, text: str}`, nieuwste eerst zoals in de feed.

    `summary` is `{about: str, guidance: [str], sources: [str], model: str, generated_at: iso}`;
    `summary_state`: ok | not_configured | error. `summary_for` is de `feed_modified_at` waarvoor
    de samenvatting is gemaakt: wijken die af, dan zijn de notities sindsdien gewijzigd.

    `impact` is een lijst met één rij per klant `{customer_id, customer_name, state, clicks,
    clicks_before, delta_pct, note}` (`clicks`, `clicks_before`, `delta_pct` en `note` mogen leeg
    zijn). `impact_state`: ok | not_started | too_early | not_applicable | not_measured |
    not_configured | token_expired | error. `impact_window` is `{current: [start_iso, end_iso],
    previous: [start_iso, end_iso], final: bool, measurable_from: iso | null}`. De regels staan in
    `features/google_updates/services/impact.py`.
    """

    __tablename__ = "google_updates"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    announced_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ended_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    notes: Mapped[Any] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    # `modified` uit de feed.
    feed_modified_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Laatste geslaagde ophaalronde waarin deze update in de feed stond.
    last_seen_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    summary: Mapped[Any] = mapped_column(JSON, nullable=True)
    summary_state: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    summary_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    summary_for: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    impact: Mapped[Any] = mapped_column(JSON, nullable=True)
    impact_state: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    impact_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    impact_window: Mapped[Any] = mapped_column(JSON, nullable=True)
    impact_measured_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CustomerCompetitorOverview(Base):
    """Concurrentenoverzicht per klant voor het scherm Zoekwoorden › Concurrenten.

    Eén rij per klant. `raw` is `Raw` (ruwe Ahrefs- en PRT-gegevens, voor hergebruik), `data`
    is `Snapshot` (de laatste geslaagde momentopname; blijft staan als een nieuwe run faalt),
    `overrides` is `Overrides` (handmatige keuzes, alleen door de router geschreven) en
    `ai_usage` is `AiUsage`; de vormen staan in `features/keywords/schemas.py`. `target` en
    `country` horen bij de momentopname: wijzigt het domein of het land, dan is die verlopen.
    """

    __tablename__ = "customer_competitor_overviews"

    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        primary_key=True,
    )
    # idle | pending | collecting | classifying | summarizing | completed | failed
    # idle = de rij draagt alleen handmatige keuzes; er is nog geen run gestart.
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="idle", server_default=text("'idle'")
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    target: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    country: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    data: Mapped[Any] = mapped_column(JSON, nullable=True)
    raw: Mapped[Any] = mapped_column(JSON, nullable=True)
    overrides: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Laatste toevoeging, verwijdering of uitsluiting; later dan `started_at` = bijwerken nodig.
    overrides_changed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Verbruikte Ahrefs-units van de laatste run.
    ahrefs_units: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    ai_usage: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Model van de laatste geslaagde Claude-aanroep.
    model: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Start van de laatste run en einde van de laatste geslaagde run (de TTL telt vanaf hier).
    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    # Levensteken van de worker: wordt bij elke statuswissel bijgewerkt.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CustomerKeywordGap(Base):
    """Content gap per klant voor het scherm Zoekwoorden › Content gap.

    Eén rij per klant, geen geschiedenis: opnieuw ophalen vervangt de vorige. `data` is
    `GapSnapshot` (het laatste geslaagde resultaat; blijft staan als een nieuwe run faalt); de
    vorm staat in `features/keywords/gap_schemas.py`. De naam vermijdt verwarring met het
    schema `CustomerContentGap` in `customers/schemas.py`.
    """

    __tablename__ = "customer_keyword_gaps"

    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        primary_key=True,
    )
    # idle | pending | collecting | filtering | enriching | completed | failed
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="idle", server_default=text("'idle'")
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    target: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    country: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    data: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Keuzes van de specialist; een run laat ze staan. `overrides`: {"<keyword_key>": true} =
    # door Claude uitgesloten maar weer meegeteld. `selection`: lijst met keyword-keys voor
    # Zoekwoordkansen (None = geen selectie). `choices_updated_at`: laatste wijziging van een
    # van beide (Zoekwoordkansen ziet daaraan dat opnieuw berekenen zin heeft).
    overrides: Mapped[Any] = mapped_column(JSON, nullable=True)
    selection: Mapped[Any] = mapped_column(JSON, nullable=True)
    choices_updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Claude-verbruik van de laatste geslaagde run (`AiUsage`).
    ai_usage: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Verbruikte Ahrefs-units van de laatste geslaagde run.
    ahrefs_units: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    # `completed_at` van de concurrentenscan waarop de laatste geslaagde run draaide; is de
    # scan daarna vernieuwd, dan is de content gap verouderd.
    source_completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Start van de laatste run en einde van de laatste geslaagde run.
    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    # Levensteken van de worker: wordt bij elke statuswissel bijgewerkt.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CustomerKeywordOpportunities(Base):
    """Zoekwoordkansen per klant voor het scherm Zoekwoorden › Zoekwoordkansen.

    Eén rij per klant, geen geschiedenis: opnieuw berekenen vervangt de vorige. `data` is
    `OpportunitySnapshot` (het laatste geslaagde resultaat; blijft staan als een nieuwe run
    faalt); de vorm staat in `features/keywords/opportunity_schemas.py`. `weights` zijn de
    score-gewichten van de klant (`ScoreWeights`; leeg = standaard) en blijven bij een nieuwe
    run staan. De score zelf wordt bij het lezen berekend.
    """

    __tablename__ = "customer_keyword_opportunities"

    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        primary_key=True,
    )
    # idle | pending | collecting | enriching | grouping | completed | failed
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="idle", server_default=text("'idle'")
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    target: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    country: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    data: Mapped[Any] = mapped_column(JSON, nullable=True)
    weights: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Verbruikte Ahrefs-units en Claude-verbruik (`AiUsage`) van de laatste geslaagde run.
    ahrefs_units: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    ai_usage: Mapped[Any] = mapped_column(JSON, nullable=True)
    # `completed_at` van de content gap die de laatste geslaagde run gebruikte; is de content
    # gap daarna (opnieuw) voltooid, dan zijn de kansen verouderd.
    source_gap_completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Start van de laatste run en einde van de laatste geslaagde run.
    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    # Levensteken van de worker: wordt bij elke statuswissel bijgewerkt.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CustomerKeywordThemeMap(Base):
    """Themakaart per klant voor het scherm Zoekwoorden › Themakaart.

    Eén rij per klant, geen geschiedenis: Vernieuwen vervangt de vorige. `data` is
    `ThemeMapSnapshot` (het laatste geslaagde resultaat; blijft staan als een nieuwe run faalt);
    de vorm staat in `features/keywords/theme_schemas.py`.
    """

    __tablename__ = "customer_keyword_theme_maps"

    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        primary_key=True,
    )
    # pending | collecting | grouping | completed | failed
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="idle", server_default=text("'idle'")
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    target: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    country: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    data: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Verbruikte Ahrefs-units en Claude-verbruik (`AiUsage`) van de laatste geslaagde run.
    ahrefs_units: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    ai_usage: Mapped[Any] = mapped_column(JSON, nullable=True)
    # `completed_at` van de concurrentenscan die de laatste geslaagde run gebruikte; is de scan
    # daarna vernieuwd, dan is de themakaart verouderd.
    source_scan_completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Start van de laatste run en einde van de laatste geslaagde run.
    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    # Levensteken van de worker: wordt bij elke statuswissel bijgewerkt.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CustomerKeywordClusters(Base):
    """Zoekwoordclusters en kannibalisatie per klant (scherm Clusters).

    Eén rij per klant, geen geschiedenis: herberekenen vervangt `data` pas als de nieuwe run
    klaar is (blijft staan als een run faalt). `data` is de ruwe run-uitkomst van
    `features/keywords/services/cluster_compute.build_raw`. `resolved` en `tasks` zijn keuzes van
    de specialist en worden door een nieuwe run NIET overschreven.
    """

    __tablename__ = "customer_keyword_clusters"

    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        primary_key=True,
    )
    # pending | running | completed | failed
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="pending", server_default=text("'pending'")
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    data: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Verbruikte Ahrefs-units en Claude-verbruik (`AiUsage`) van de laatste geslaagde run.
    ahrefs_units: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    ai_usage: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Lijst met issue-sleutels die als opgelost zijn gemarkeerd.
    resolved: Mapped[Any] = mapped_column(JSON, nullable=True)
    # {"<issue_key>": "<work_item_id>"}: taken die via 'Maak taak' op de Werkvoorraad staan.
    tasks: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Start van de laatste run en einde van de laatste geslaagde run.
    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    # Levensteken van de worker: wordt bij elke statuswissel bijgewerkt.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CustomerAiVisibility(Base):
    """AI-zichtbaarheid per klant (Vindbaarheid › AI-zichtbaarheid), uit ProRankTracker.

    Eén rij per klant. Vernieuwen vervangt `data` en `answers` pas als de nieuwe run klaar is
    (blijven staan als een run faalt). `data` is de snapshot zonder antwoordteksten
    (`features/ai_visibility/services/compute.build_data`); `answers` bevat per prompt de
    antwoordtekst, vermeldingen en links per platform. `history` is `{"runs": [...], "daily": [...]}`:
    per vernieuwing hooguit één regel per dag (met share of voice per domein) en de doorlopende
    dagreeks genoemd-% (hooguit 120 dagen); oudere rijen hebben alleen de lijst met regels.
    `suggestions` is het laatste
    promptvoorstel van Claude en wordt door een run niet aangeraakt. `analysis` is de cache van
    de Claude-analyse van de antwoorden (merken, sentiment, onderwerpen; per antwoord op een hash
    van platform + tekst, `features/ai_visibility/services/analyze.py`). `tasks` koppelt
    adviespunten aan kaarten op de werkvoorraad.
    """

    __tablename__ = "customer_ai_visibility"

    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        primary_key=True,
    )
    # none (alleen een voorstel, nog nooit vernieuwd) | pending | running | completed | failed
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="none", server_default=text("'none'")
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    data: Mapped[Any] = mapped_column(JSON, nullable=True)
    answers: Mapped[Any] = mapped_column(JSON, nullable=True)
    history: Mapped[Any] = mapped_column(JSON, nullable=True)
    suggestions: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Claude-verbruik (`AiUsage`) van deze klant bij elkaar opgeteld: promptvoorstellen en de
    # analyse van de antwoorden bij elke meting (het verbruik van de laatste run staat ook in
    # `analysis.usage`).
    ai_usage: Mapped[Any] = mapped_column(JSON, nullable=True)
    analysis: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Adviespunt (`key`) → kaart-id op de werkvoorraad.
    tasks: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Start van de laatste run en einde van de laatste geslaagde run.
    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    # Levensteken van de worker: wordt bij elke statuswissel bijgewerkt.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CustomerKeywordPotential(Base):
    """Instellingen van het scherm Zoekwoorden › Omzetpotentieel per klant.

    Eén rij per klant; de berekening zelf wordt niet opgeslagen (PRT-posities en de CTR-curve
    komen live binnen). `assumptions` bevat alleen wat zelf is ingesteld
    (`visit_to_lead`, `lead_to_client` als fractie 0–1, `client_value_eur`, `ctr_mode`); een
    ontbrekende sleutel = de standaardwaarde. `overrides` is `{keyword_key: {target, hours}}`
    (zie `features/keywords/potential_schemas.py`).

    `ahrefs_*` is de bewaarde Ahrefs-ophaling (positie 1–50, hooguit 200 zoekwoorden):
    `ahrefs_rows` is een lijst `{keyword, position, volume, url}`; `target`/`country` horen bij de
    stand. Na 30 dagen (of met "Ahrefs vernieuwen") wordt opnieuw opgehaald; bij een fout blijft de
    vorige stand staan en staat de fout in `ahrefs_error` (zie `services/potential_collect.py`).
    """

    __tablename__ = "customer_keyword_potential"

    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        primary_key=True,
    )
    assumptions: Mapped[Any] = mapped_column(JSON, nullable=True)
    overrides: Mapped[Any] = mapped_column(JSON, nullable=True)
    ahrefs_rows: Mapped[Any] = mapped_column(JSON, nullable=True)
    ahrefs_target: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ahrefs_country: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Verbruikte Ahrefs-units van de laatste geslaagde ophaling.
    ahrefs_units: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    # Laatste geslaagde ophaling (ook bij 0 rijen); leeg zolang er nooit iets is opgehaald.
    ahrefs_fetched_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    ahrefs_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)


class CustomerKeywordDetail(Base):
    """Zoekwoorddetail per klant en zoekwoord (Zoekwoorden › Zoekwoorddetail).

    Eén rij per (klant, `keyword_key`), geen geschiedenis: Vernieuwen vervangt het vorige
    resultaat pas als de nieuwe run klaar is. `data` is `KeywordDetailData` (het laatste
    geslaagde resultaat; blijft staan als een nieuwe run faalt); de vorm staat in
    `features/keywords/detail_schemas.py`.
    """

    __tablename__ = "customer_keyword_details"
    __table_args__ = (
        UniqueConstraint("customer_website_id", "keyword_key", name="uq_customer_keyword_details_key"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    keyword: Mapped[str] = mapped_column(Text, nullable=False)
    # `rankings.keyword_key(keyword)`: casefold en samengevoegde witruimte.
    keyword_key: Mapped[str] = mapped_column(Text, nullable=False)
    country: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # idle | pending | collecting | crawling | advising | completed | failed
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="idle", server_default=text("'idle'")
    )
    data: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Verbruikte Ahrefs-units en Claude-verbruik (`AiUsage`) van de laatste geslaagde run.
    ahrefs_units: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    ai_usage: Mapped[Any] = mapped_column(JSON, nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Start van de laatste run en einde van de laatste geslaagde run.
    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    # Levensteken van de worker: wordt bij elke statuswissel bijgewerkt.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CustomerKeywordResearch(Base):
    """Zoekwoordonderzoek per klant voor het scherm Zoekwoorden › Zoekwoordonderzoek.

    Eén rij per klant, geen geschiedenis: een nieuwe run vervangt de vorige. `data` is
    `ResearchSnapshot` (het laatste geslaagde resultaat; blijft staan als een nieuwe run
    faalt); `edits` zijn de keuzes van de medewerker (`ResearchEdits`: vinkjes, prioriteit en
    verplaatsingen) en worden bij een nieuwe run gewist. De vormen staan in
    `features/keywords/research_schemas.py`; prioriteit en landingspagina worden bij het lezen
    berekend.
    """

    __tablename__ = "customer_keyword_research"

    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        primary_key=True,
    )
    # idle | pending | collecting | enriching | grouping | completed | failed
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="idle", server_default=text("'idle'")
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    data: Mapped[Any] = mapped_column(JSON, nullable=True)
    edits: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Verbruikte Ahrefs-units en Claude-verbruik (`AiUsage`) van de laatste geslaagde run.
    ahrefs_units: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    ai_usage: Mapped[Any] = mapped_column(JSON, nullable=True)
    # `completed_at` van de content gap en van Zoekwoordkansen die de laatste geslaagde run
    # gebruikte; is een van beide daarna (opnieuw) voltooid, dan is het onderzoek verouderd.
    source_gap_completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    source_opportunities_completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Start van de laatste run en einde van de laatste geslaagde run.
    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    # Levensteken van de worker: wordt bij elke statuswissel bijgewerkt.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CustomerKeywordResearchClient(Base):
    """Klantversie van het zoekwoordonderzoek (Zoekwoordonderzoek › Klantversie).

    Eén rij per klant, geen geschiedenis: "Klantversie maken" vervangt de vorige versie.
    `content` is `ClientReport` (`features/keywords/client_schemas.py`): een bevroren kopie
    van de aangevinkte groepen met de teksten van Claude, die de medewerker daarna aanpast. Een
    aparte tabel, zodat een nieuwe onderzoeksrun (die `edits` wist) de gedeelde versie niet
    raakt. `share_token` blijft gelijk bij opnieuw maken; de openbare link werkt alleen als
    `shared_at` gezet is en de status `ready` is. `source_completed_at` en `source_edits` zijn
    `completed_at` en `edits` van het onderzoek op het moment van de kopie (voor de vlag
    'verouderd').
    """

    __tablename__ = "customer_keyword_research_client"

    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        primary_key=True,
    )
    # idle | writing | ready | failed
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="idle", server_default=text("'idle'")
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Melding bij `ready`, bijvoorbeeld als Claude de teksten niet kon schrijven.
    warning: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # `secrets.token_urlsafe(32)`; null = nog nooit gemaakt.
    share_token: Mapped[Optional[str]] = mapped_column(
        String(43), nullable=True, unique=True, index=True
    )
    # Null = niet gedeeld (de openbare link geeft 404).
    shared_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    content: Mapped[Any] = mapped_column(JSON, nullable=True)
    source_completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    source_edits: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Claude-verbruik (`AiUsage`) van het schrijven van de teksten.
    ai_usage: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Gebruiker die de versie (opnieuw) maakte.
    prepared_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    # Moment van de laatste "Klantversie maken".
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    # Levensteken van de worker tijdens `writing`; daarna de laatste wijziging.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class LaunchContentPage(Base):
    """Pagina-inhoud van een fase-3 scan (eigen rijen, los van fase 1/2)."""

    __tablename__ = "launch_content_pages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    scan_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("launch_scans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_page_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("launch_scan_pages.id", ondelete="SET NULL"),
        nullable=True,
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    page_type: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    title: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    meta_description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    headings: Mapped[Any] = mapped_column(JSON, nullable=True)
    body_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    first_paragraph: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    word_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    images: Mapped[Any] = mapped_column(JSON, nullable=True)
    links: Mapped[Any] = mapped_column(JSON, nullable=True)
    signals: Mapped[Any] = mapped_column(JSON, nullable=True)
    checks: Mapped[Any] = mapped_column(JSON, nullable=True)
    problem_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    # none | queued | running | done | failed
    analysis_status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'none'")
    )
    analysis_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    focus_keyword: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    intent: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # 'ai' nu; later ook 'ahrefs'.
    keyword_source: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    analyzed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class LaunchContentSuggestion(Base):
    """Concreet verbetervoorstel van een fase-3 agent.

    `content_page_id` leeg = voorstel op siteniveau (contentgap).
    """

    __tablename__ = "launch_content_suggestions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    scan_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("launch_scans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        nullable=False,
    )
    content_page_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("launch_content_pages.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    item_key: Mapped[str] = mapped_column(Text, nullable=False)
    agent: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    current_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Origineel van de AI; de sleutel in `site_changes` rekent hier soms mee, dus nooit overschrijven.
    proposed_value: Mapped[str] = mapped_column(Text, nullable=False)
    # Aangepaste tekst van een medewerker (fase 3 › Bewerken); leeg = het AI-voorstel geldt.
    edited_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    edited_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    edited_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    rationale: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    details: Mapped[Any] = mapped_column(JSON, nullable=True)
    # open | overgenomen | afgewezen
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'open'")
    )
    updated_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class LaunchPageInsight(Base):
    """Fase 3 › pagina: vergelijking met de top 10 en de stand van het herschrijven.

    Eén rij per klant + `url_key` + focuszoekwoord (`keyword`, als `keyword_key`); de sleutel is
    de URL, zodat de vergelijking een nieuwe scan overleeft. De rij met `keyword == ""` bewaart
    alleen `rewrite_state` (herschrijven per sectie, los van het focuszoekwoord).

    `status`: none | queued | serp | fetching | analyzing | done | failed. `source`: monitoring |
    dataforseo. `serp_task`: {posted_at, task_id, cost}. `serp`: lijst `{position, url, domain,
    title, is_own, excluded, fetch_status, fetch_error, onpage, answer_first}`. `own_onpage`: de
    on-page van de eigen pagina (OnPage + answer_first). `topics`: {state, message, items,
    serp_summary, search_intent, usage, model}. `missing_topics`: lijst `MissingTopic`. `paa`:
    lijst vragen. `rewrite_state`: {status, done, total, current_key, items, instruction, error,
    started_at, updated_at} (zie `services/page_rewrite.py`).
    """

    __tablename__ = "launch_page_insights"
    __table_args__ = (
        UniqueConstraint("customer_website_id", "url_key", "keyword", name="uq_launch_page_insights_page"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    url_key: Mapped[str] = mapped_column(Text, nullable=False)
    page_url: Mapped[str] = mapped_column(Text, nullable=False)
    keyword: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default=text("''"))
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="none", server_default=text("'none'")
    )
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    serp_task: Mapped[Any] = mapped_column(JSON, nullable=True)
    serp: Mapped[Any] = mapped_column(JSON, nullable=True)
    own_onpage: Mapped[Any] = mapped_column(JSON, nullable=True)
    topics: Mapped[Any] = mapped_column(JSON, nullable=True)
    missing_topics: Mapped[Any] = mapped_column(JSON, nullable=True)
    paa: Mapped[Any] = mapped_column(JSON, nullable=True)
    fetched_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    rewrite_state: Mapped[Any] = mapped_column(JSON, nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class SiteChange(Base):
    """Beslissing of afhandeling van een medewerker over één voorstel of actiepunt op een pagina.

    Open punten zonder beslissing hebben geen rij. `source_key` is stabiel over herscans en
    heranalyses (issue-rijen en open voorstellen worden dan opnieuw aangemaakt); de rij bewaart
    genoeg om zelfstandig te tonen als de bronrij verdwenen is.
    `status`: goedgekeurd | afgewezen | doorgevoerd. `verified`: true = live teruggezien,
    false = gecontroleerd maar niet gevonden, None = niet (automatisch) gecontroleerd.
    """

    __tablename__ = "site_changes"
    __table_args__ = (
        UniqueConstraint("customer_website_id", "source_key", name="uq_site_change_source"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    page_url: Mapped[str] = mapped_column(Text, nullable=False)
    url_key: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    topic: Mapped[str] = mapped_column(Text, nullable=False)
    # content_suggestion | scan_issue
    source_kind: Mapped[str] = mapped_column(Text, nullable=False)
    source_key: Mapped[str] = mapped_column(Text, nullable=False)
    # Vluchtige id's als hint: {"suggestion_id": ...} of {"issue_id": ...}.
    source_ref: Mapped[Any] = mapped_column(JSON, nullable=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    current_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    proposed_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    approved_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    edited: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    rationale: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ref: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    severity: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    item_label: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    verified: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    # {checked_at, message, live_value, missing}
    verify_detail: Mapped[Any] = mapped_column(JSON, nullable=True)
    reviewed_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    done_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    done_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Doorvoeren via WordPress (na bevestiging): `rankmath` | `elementor`; leeg = niet via het dashboard.
    applied_via: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    applied_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    applied_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    # De tekst die vóór het doorvoeren live stond (voor Terugdraaien).
    previous_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # {site_id, site_name, post_id, route, element_ids, old_texts, concept, error, confirmed_by,
    #  confirmed_at, preview_url, edit_url, published_at, revert}
    apply_detail: Mapped[Any] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CompetitorAnalysis(Base):
    """Eén run van de concurrentieanalyse voor een klant (één of meer zoekwoorden).

    De vorm van de JSON-kolommen staat in `features/competitor_analysis/schemas.py`:
    `modules` en `warnings` zijn lijsten, `sources` is `Sources`, `estimate` is `Estimate`,
    `ai_usage` is `AiUsage`. Medianen worden niet opgeslagen maar bij het lezen berekend.
    """

    __tablename__ = "competitor_analyses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    # pending | serp | fetching | analyzing | completed | failed | canceled
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="pending", server_default=text("'pending'")
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    warnings: Mapped[Any] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    # Instellingen uit de wizard.
    country: Mapped[str] = mapped_column(Text, nullable=False)
    top_n: Mapped[int] = mapped_column(
        Integer, nullable=False, default=10, server_default=text("10")
    )
    exclude_aggregators: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    modules: Mapped[Any] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    # Na afloop automatisch een content brief per voltooid zoekwoord (Zoekwoordkansen,
    # "Briefs maken"). Alleen als Claude is ingesteld.
    auto_brief: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Voortgangstellers.
    total_keywords: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    done_keywords: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    total_pages: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    fetched_pages: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    failed_pages: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    vitals_total: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    vitals_measured: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    # Werkelijk verbruik naast de schatting vooraf.
    ahrefs_units: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    ai_usage: Mapped[Any] = mapped_column(JSON, nullable=True)
    estimate: Mapped[Any] = mapped_column(JSON, nullable=True)
    sources: Mapped[Any] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class CompetitorAnalysisKeyword(Base):
    """Eén zoekwoord binnen een concurrentieanalyse, met de SERP-gegevens en de AI-uitkomst.

    `target_url` leeg = er komt een nieuwe pagina (geen eigen pagina om te vergelijken).
    `keyword_key` is het genormaliseerde zoekwoord (`customers.rankings.keyword_key`).
    """

    __tablename__ = "competitor_analysis_keywords"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    analysis_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("competitor_analyses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    keyword: Mapped[str] = mapped_column(Text, nullable=False)
    keyword_key: Mapped[str] = mapped_column(Text, nullable=False)
    target_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    own_position: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # prt | ahrefs
    own_position_source: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    volume: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    kd: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Lijst van actieve intenties (namen), lijst van SERP-featuretypes.
    intents: Mapped[Any] = mapped_column(JSON, nullable=True)
    serp_features: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Datum van de SERP-stand zoals Ahrefs hem geeft (ISO-tekst).
    serp_date: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # `Paa` en `AiOverview` uit de eigen Google-poging (of Ahrefs).
    paa: Mapped[Any] = mapped_column(JSON, nullable=True)
    ai_overview: Mapped[Any] = mapped_column(JSON, nullable=True)
    # ok | not_configured | error | skipped; leeg zolang de AI-stap nog niet gedraaid heeft.
    ai_state: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ai_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    serp_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    search_intent: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Lijst van `MissingTopic`.
    missing_topics: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Volledige onderwerpenlijst: lijst van `TopicCoverage`. Leeg (None) bij analyses van vóór
    # migratie 0041; de content brief valt dan terug op `missing_topics`.
    topics: Mapped[Any] = mapped_column(JSON, nullable=True)
    # pending | completed | failed
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="pending", server_default=text("'pending'")
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CompetitorAnalysisPage(Base):
    """Eén pagina bij één zoekwoord: een concurrent uit de top X of de eigen doelpagina.

    De paginatekst wordt niet bewaard; alleen de uitgelezen kenmerken (`onpage` = `OnPage`,
    `eeat` = `Eeat`, `cwv` = `Cwv`). `ahrefs` bewaart de overige Ahrefs-velden van de SERP-rij.
    """

    __tablename__ = "competitor_analysis_pages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    keyword_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("competitor_analysis_keywords.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    analysis_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("competitor_analyses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    is_own: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Positie in de SERP; leeg voor een eigen pagina buiten de top X.
    position: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    url_key: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    final_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    domain: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    serp_title: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Ruwe Ahrefs-waarde; `page_type` is de eigen indeling (dienst | product | ... | overig).
    ahrefs_page_type: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    page_type: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Vergelijkingssite of gids; leeg zolang de pagina nog niet is ingedeeld.
    is_aggregator: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    # Telt niet mee in de medianen.
    is_excluded: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # aggregator | own_site
    exclude_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    domain_rating: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    refdomains: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    ahrefs: Mapped[Any] = mapped_column(JSON, nullable=True)
    # ok | blocked | not_html | error; leeg zolang de pagina nog niet is opgehaald.
    fetch_status: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    fetch_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    onpage: Mapped[Any] = mapped_column(JSON, nullable=True)
    eeat: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Lab-meting mobiel (ms), scalair voor de mediaan; details in `cwv`.
    lcp_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    cwv: Mapped[Any] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CompetitorAnalysisAction(Base):
    """Verbeterpunt bij één zoekwoord. Eigen tabel, zodat afvinken één update is.

    `impact` en `effort`: hoog | middel | laag. `category`: een van de modules
    (serp | onpage | topics | authority | tech | eeat).
    """

    __tablename__ = "competitor_analysis_actions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    keyword_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("competitor_analysis_keywords.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    analysis_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("competitor_analyses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    impact: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    effort: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    category: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    done: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    done_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    done_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class ContentBrief(Base):
    """Content brief en concepttekst voor één zoekwoord uit een concurrentieanalyse.

    Eén per zoekwoord (`keyword_id` uniek). `brief` is `Brief`, `concept` is `Concept`,
    `ai_usage` is `AiUsage` (opgeteld over alle aanroepen, ook "concept opnieuw"); de vormen
    staan in `features/competitor_analysis/schemas.py`. Eigen status, los van de analyse.
    """

    __tablename__ = "content_briefs"
    __table_args__ = (
        UniqueConstraint("keyword_id", name="uq_content_briefs_keyword_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    keyword_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("competitor_analysis_keywords.id", ondelete="CASCADE"),
        nullable=False,
    )
    analysis_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("competitor_analyses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # pending | brief | concept | completed | failed
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="pending", server_default=text("'pending'")
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    brief: Mapped[Any] = mapped_column(JSON, nullable=True)
    concept: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Model van de laatste geslaagde aanroep (bij een server-side fallback het werkelijke model).
    model: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ai_usage: Mapped[Any] = mapped_column(JSON, nullable=True)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class MonthlyReport(Base):
    """Maandrapport van één klant voor één kalendermaand ("YYYY-MM").

    Eén per klant en maand. `data` is `ReportData` (momentopname van cijfers en werk), `report`
    is `ReportText` (tekst van de agent), `manual` is `Manual` (handmatige cijfers, alleen door
    de router geschreven), `ai_usage` is `AiUsage`; de vormen staan in
    `features/monthly_report/schemas.py`. `data` en `report` worden samen weggeschreven.
    """

    __tablename__ = "monthly_reports"
    __table_args__ = (
        UniqueConstraint("customer_website_id", "month", name="uq_monthly_reports_customer_month"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        nullable=False,
    )
    month: Mapped[str] = mapped_column(String(7), nullable=False)
    # draft | pending | collecting | writing | completed | failed
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="pending", server_default=text("'pending'")
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    data: Mapped[Any] = mapped_column(JSON, nullable=True)
    report: Mapped[Any] = mapped_column(JSON, nullable=True)
    manual: Mapped[Any] = mapped_column(JSON, nullable=True)
    ai_usage: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Model van de laatste geslaagde aanroep.
    model: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Klantpagina: `secrets.token_urlsafe(32)` bij het eerste delen, daarna altijd hetzelfde
    # (ook na opnieuw genereren); null = nooit gedeeld.
    share_token: Mapped[Optional[str]] = mapped_column(
        String(43), nullable=True, unique=True, index=True
    )
    # Null = niet gedeeld (de openbare link geeft 404).
    shared_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Eerste keer dat de klant de openbare pagina opende.
    first_viewed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class WorkItem(Base):
    """Kaart op de werkvoorraad: een gebundelde groep punten uit één bron, of een eigen taak.

    `source`: scan | analysis | search_console | site_changes | manual. `group_key` is de vaste
    sleutel van de groep binnen (klant, bron); leeg bij een eigen taak. `active_key` is gelijk
    aan `group_key` zolang de kaart open is (kans/voorstel/todo/doing/review) en anders NULL,
    zodat er per groep hooguit één open kaart is en afgeronde of verwijderde kaarten blijven
    bestaan. `status`: kans | voorstel | todo | doing | review | done | removed; automatische
    kaarten komen binnen als kans. `kind`: ctr | techniek | content | links | update | rapport.
    `severity`: hoog | middel | laag. `effort`: klein | middel | groot; NULL = nog niet bepaald
    (de sync vult hem met de standaard van de bron, het bord toont dan middel). `items` is een
    momentopname: lijst van `{key, title, url, severity, ref, suppress_key}` (zie
    `features/work_queue/services/types.py`). `resolved_by_source`: vanzelf afgerond omdat de
    bron niets open meer heeft. `scope_keys`: de itemsleutels die in een voorstel gekozen zijn
    (alleen bij de paginakaart van `site_changes`); NULL = alle punten. De sync rondt de kaart
    af zodra binnen de scope niets meer open staat.
    """

    __tablename__ = "work_items"
    __table_args__ = (
        UniqueConstraint("customer_website_id", "source", "active_key", name="uq_work_item_active"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source: Mapped[str] = mapped_column(Text, nullable=False)
    group_key: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    active_key: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="todo", server_default=text("'todo'"), index=True
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    # Zonder aantal; de frontend zet `item_count` en de eenheid erachter.
    title: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(
        Text, nullable=False, default="middel", server_default=text("'middel'")
    )
    # Een gekozen moeite wordt door de sync nooit overschreven.
    effort: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    item_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    # Zwaar; alleen laden waar de lijst nodig is (detail, sync bij een gewijzigde groep).
    items: Mapped[Any] = mapped_column(JSON, nullable=True, deferred=True)
    # sha1 over de itemsleutels en de ernst; gelijk = niets bijwerken.
    fingerprint: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    # Volgorde binnen de kolom (oplopend); slepen zet de positie tussen de buren.
    position: Mapped[float] = mapped_column(Float, nullable=False)
    assignee_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    resolved_by_source: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    done_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    done_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    # Gekozen punten in een voorstel (lijst itemsleutels); NULL = alle punten.
    scope_keys: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Leeg = automatisch aangemaakt door de synchronisatie.
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CompetitorMonitorSettings(Base):
    """Instellingen van het scherm Monitoring (concurrentmonitoring), één rij per klant.

    `frequency`: weekly | monthly | off (standaard off). `keywords` is een lijst
    `{keyword, source}` met `source` research | manual (`MonitorKeyword` in
    `features/competitor_monitor/schemas.py`); de lijst staat altijd expliciet opgeslagen, zodat
    een nieuw zoekwoordonderzoek de monitoring niet ongemerkt verandert.

    `domain_judgments` is per domein `{is_competitor, reason, judged_at}` (`DomainJudgment`): het
    oordeel van Claude over domeinen uit de monitoring-top 10 die nog nergens beoordeeld waren
    (geen keuze en geen oordeel in Zoekwoorden › Concurrenten). Eén keer per domein per klant.
    """

    __tablename__ = "competitor_monitor_settings"

    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        primary_key=True,
    )
    frequency: Mapped[str] = mapped_column(
        Text, nullable=False, default="off", server_default=text("'off'")
    )
    keywords: Mapped[Any] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    domain_judgments: Mapped[Any] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )
    updated_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CompetitorMonitorRun(Base):
    """Eén controle van de concurrenten van een klant (Monitoring).

    `status`: queued | serps | pages | done | failed. `trigger`: scheduled | manual.
    `keywords` is een lijst `KeywordSerp` (zoekwoord → top 10 en de positie van de klant),
    `stats` is `RunStats` (vormen in `features/competitor_monitor/schemas.py`). `serp_tasks` is
    intern: per zoekwoord `{keyword, task_id, cost, state, error}` van de DataForSEO-taken.
    `pages` is een lijst `RunPage` (`{url, domain, ok, error}`) per opgehaalde concurrentpagina;
    None bij runs van vóór deze kolom en zolang de pagina's nog niet zijn opgehaald.
    `updated_at` is het levensteken van de worker (bij elke stap en elke poging bijgewerkt).
    """

    __tablename__ = "competitor_monitor_runs"
    __table_args__ = (
        Index("ix_competitor_monitor_runs_customer_started", "customer_website_id", "started_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="queued", server_default=text("'queued'")
    )
    trigger: Mapped[str] = mapped_column(Text, nullable=False)
    keywords: Mapped[Any] = mapped_column(JSON, nullable=True)
    serp_tasks: Mapped[Any] = mapped_column(JSON, nullable=True)
    stats: Mapped[Any] = mapped_column(JSON, nullable=True)
    pages: Mapped[Any] = mapped_column(JSON, nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Leeg bij een geplande run.
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    finished_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class CompetitorMonitorPage(Base):
    """Laatste snapshot van één concurrentpagina per klant (Monitoring).

    `snapshot` is `PageSnapshot` (title, meta, h1, H2's, woorden, FAQ, tekstblokken); leeg als
    de pagina nog nooit opgehaald kon worden. `first_seen_at`: eerste keer in de top 10 van deze
    klant (bepaalt "nieuwe concurrent"); `last_seen_at`: laatste run waarin hij er stond.
    """

    __tablename__ = "competitor_monitor_pages"
    __table_args__ = (
        UniqueConstraint("customer_website_id", "url", name="uq_competitor_monitor_page_url"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        nullable=False,
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    domain: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot: Mapped[Any] = mapped_column(JSON, nullable=True)
    fetched_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    last_seen_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class CompetitorMonitorChange(Base):
    """Eén gevonden wijziging bij een concurrent (Monitoring).

    `kind`: content | title_meta | new_competitor. `impact`: hoog | middel | laag. `keywords` is
    een lijst `ChangeKeyword` (zoekwoord, positie, positie klant), `detail` is `ChangeDetail`
    (vormen in `features/competitor_monitor/schemas.py`). `status`: open | prioritized | ignored;
    `work_item_id` is de kaart op de werkvoorraad na "Prioriteit verhogen".
    """

    __tablename__ = "competitor_monitor_changes"
    __table_args__ = (
        Index("ix_competitor_monitor_changes_customer_detected", "customer_website_id", "detected_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        nullable=False,
    )
    run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("competitor_monitor_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    impact: Mapped[str] = mapped_column(Text, nullable=False)
    domain: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    keywords: Mapped[Any] = mapped_column(JSON, nullable=True)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    detail: Mapped[Any] = mapped_column(JSON, nullable=True)
    advice: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="open", server_default=text("'open'")
    )
    work_item_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    updated_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class Proposal(Base):
    """Voorstel voor de klant (akkoordlijst), gemaakt uit kaarten in de kolom Kans.

    `status`: writing | concept | shared | answered | failed. Claude schrijft de teksten in de
    taak `features/proposals/worker/write.py`; die schrijft alleen weg zolang de status nog
    `writing` is. De openbare link (`share_token`, `secrets.token_urlsafe(32)`) werkt bij
    `shared` en `answered`. `reply_by` is de reactiedatum (leeg = nog niet gedeeld).
    `submitted_name` is de naam die de klant bij het versturen invult. `ai_usage` is `AiUsage`
    van het schrijven. De statusregels staan in `features/proposals/services/state.py`.
    """

    __tablename__ = "proposals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="writing", server_default=text("'writing'")
    )
    intro: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    reply_by: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    share_token: Mapped[str] = mapped_column(
        String(43), nullable=False, unique=True, index=True
    )
    shared_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    submitted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    submitted_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Huidige ronde (1 = het eerste voorstel; +1 per aanvulling na een akkoord). `shared_at`,
    # `reply_by`, `submitted_at` en `submitted_name` horen bij deze ronde; de afgeronde eerdere
    # rondes staan in `rounds` (zie `features/proposals/services/state.py`).
    round: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))
    rounds: Mapped[Any] = mapped_column(JSON, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Melding bij `concept`, bijvoorbeeld een onderdeel dat Claude oversloeg.
    warning: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ai_usage: Mapped[Any] = mapped_column(JSON, nullable=True)
    # Model van de laatste geslaagde aanroep.
    model: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    # Levensteken van de worker tijdens `writing`; daarna de laatste wijziging.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class ProposalItem(Base):
    """Eén onderdeel van een voorstel: precies één kaart van de werkvoorraad.

    `work_item_id` wordt leeg als de kaart verdwijnt. `category` is de `kind` van de kaart.
    `choice` (akkoord | niet_akkoord | vraag) is de keuze van de klant; `resolution` (akkoord |
    niet_akkoord) legt een medewerker vast na contact over een Vraag, waarbij `choice` blijft
    staan. `card_fingerprint` is `work_items.fingerprint` op het moment van aanmaken.

    Alleen bij een paginakaart (`site_changes`): `point_keys` zijn de gekozen itemsleutels van de
    kaart (NULL = alle punten, zie `work_items.scope_keys`), en `points` de tekst per gekozen punt,
    een lijst `{key, label, current_text, proposed_text, approach}`; die vervangt dan de algemene
    velden `current_text` en `proposed_text`. Heeft een onderdeel `points`, dan kiest de klant per
    punt: `point_choices` is `{point_key: {choice, comment, chosen_at, resolution, resolved_at}}`
    (tijdstippen als ISO-tekst) en `choice`, `comment`, `chosen_at`, `resolution`, `resolved_by`
    en `resolved_at` van het onderdeel zijn daar een samenvatting van (zie
    `proposals/services/state.py`).
    """

    __tablename__ = "proposal_items"
    __table_args__ = (
        UniqueConstraint("proposal_id", "work_item_id", name="uq_proposal_items_card"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    proposal_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("proposals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    work_item_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("work_items.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    current_text: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    proposed_text: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    impact: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    choice: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    chosen_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    resolution: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    resolved_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    card_fingerprint: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    point_keys: Mapped[Any] = mapped_column(JSON, nullable=True)
    points: Mapped[Any] = mapped_column(JSON, nullable=True)
    point_choices: Mapped[Any] = mapped_column(JSON, nullable=True)
    # De ronde waarin het onderdeel voor het laatst iets nieuws kreeg; per punt in `points` staat
    # `round` (zonder: ronde 1). Een onderdeel of punt uit een eerdere ronde ligt vast.
    round: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )



class ScanSchedule(Base):
    """Automatische scan per klant en soort (features/scan_schedules). Geen rij = uit.

    `scan_type`: seo_phase1 | seo_phase2 | seo_phase3 | seo_phase4 | keyword_competitors |
    content_gap | competitor_analysis | monthly_report. `cadence`: weekly | biweekly | monthly |
    quarterly. `weekday` (0 = maandag) hoort bij weekly/biweekly, `day_of_month` (1–28) bij
    monthly/quarterly; `time_of_day` is "HH:MM" in Europe/Amsterdam (stappen van 15 min).
    `anchor_date` is de eerste week van "Elke 2 weken". `next_run_at` en de andere tijden in UTC.
    `retry_until`: zolang er al een run loopt, probeert de planner het tot dit moment opnieuw.
    `last_status`: queued | completed | failed | skipped; `last_ref_id` is de scan of run (voor de
    link). `updated_by` is de gebruiker die de planning het laatst opsloeg; geplande runs krijgen
    die als `created_by`.
    """

    __tablename__ = "scan_schedules"
    __table_args__ = (
        UniqueConstraint("customer_website_id", "scan_type", name="uq_scan_schedules_customer_type"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_website_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    scan_type: Mapped[str] = mapped_column(String(40), nullable=False)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    cadence: Mapped[str] = mapped_column(
        String(20), nullable=False, default="weekly", server_default=text("'weekly'")
    )
    weekday: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    day_of_month: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    time_of_day: Mapped[str] = mapped_column(
        String(5), nullable=False, default="06:00", server_default=text("'06:00'")
    )
    anchor_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    next_run_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    retry_until: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_run_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_status: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    last_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_ref_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    updated_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class Notification(Base):
    """Melding in het belletje, voor het hele bureau (geen ontvanger per gebruiker).

    `kind`: scan_completed | scan_failed | scan_skipped. `link` is een frontend-pad. Ongelezen =
    nieuwer dan `users.notifications_seen_at` van de ingelogde gebruiker.
    """

    __tablename__ = "notifications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_website_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("customer_websites.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    link: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()"), index=True
    )


__all__ = [
    "Base",
    "User",
    "AuthRefreshToken",
    "CsvUpload",
    "CsvRow",
    "Job",
    "Blog",
    "WordPressSite",
    "BlogPublication",
    "BlogImage",
    "CustomerWebsite",
    "CustomerSheetColumn",
    "CustomerSheetCell",
    "WebsiteKeyword",
    "SerpScan",
    "SerpScanResult",
    "WebsiteMetaRun",
    "WebsiteMetaPage",
    "BlogGenerationSettings",
    "UserAISettings",
    "AIModelSetting",
    "WebsiteAudit",
    "AuditPage",
    "AuditIssue",
    "LaunchScan",
    "LaunchScanPage",
    "LaunchScanIssue",
    "LandingPageUpload",
    "LandingPageRow",
    "LandingPage",
    "LandingPageGenerationSettings",
    "SiteChange",
    "CompetitorAnalysis",
    "CompetitorAnalysisKeyword",
    "CompetitorAnalysisPage",
    "CompetitorAnalysisAction",
    "ContentBrief",
    "MonthlyReport",
    "WorkItem",
    "CustomerRankSnapshot",
    "CustomerTrackedKeyword",
    "CustomerKeywordSuggestion",
    "CustomerKeywordSuggestionRun",
    "GoogleUpdate",
    "CustomerCompetitorOverview",
    "CompetitorMonitorSettings",
    "CompetitorMonitorRun",
    "CompetitorMonitorPage",
    "CompetitorMonitorChange",
    "ScanSchedule",
    "Notification",
]
