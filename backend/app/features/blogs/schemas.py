from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class ManualUploadRequest(BaseModel):
    template: str
    rows: list[dict[str, Any]]


class UploadResponse(BaseModel):
    upload_id: str
    rows_count: int
    jobs_queued: int
    skipped_rows: int = 0
    images_target: int = 0
    status: str


class UploadStatus(BaseModel):
    upload_id: str
    filename: str
    template: str
    total_jobs: int
    jobs_created: int
    completed: int
    failed: int
    processing: int
    pending: int
    canceled: int = 0
    processed: int
    remaining: int
    skipped_rows: int
    images_generated: int = 0
    images_target: int = 0
    is_done: bool
    final_status: Literal["processing", "completed", "completed_with_errors", "canceled"]
    error_messages: list[str] = Field(default_factory=list)


class RecentUploadItem(BaseModel):
    upload_id: str
    filename: str
    template: str
    created_at: datetime
    total_jobs: int
    completed: int
    failed: int
    canceled: int
    processed: int
    is_done: bool
    final_status: Literal["processing", "completed", "completed_with_errors", "canceled"]
    error_messages: list[str] = Field(default_factory=list)


class RecentUploadsResponse(BaseModel):
    uploads: list[RecentUploadItem]


class BlogItem(BaseModel):
    id: str
    row_data: dict[str, Any]
    content: str
    created_at: datetime


class BlogsResponse(BaseModel):
    blogs: list[BlogItem]


class BlogPublicationSummary(BaseModel):
    total: int = 0
    succeeded: int = 0
    failed: int = 0
    pending: int = 0
    processing: int = 0


class BlogsListItem(BaseModel):
    id: str
    row_data: dict[str, Any] = Field(default_factory=dict)
    content: str
    filename: str
    created_at: datetime
    published_at: datetime | None = None
    placement_url: str | None = None
    publication: BlogPublicationSummary | None = None
    share_token: str
    is_public: bool = False
    is_owner: bool = True
    customer_website_id: str | None = None
    customer_name: str | None = None


class BlogsListResponse(BaseModel):
    blogs: list[BlogsListItem]
    total: int
    page: int
    page_size: int


class BlogIdItem(BaseModel):
    id: str
    share_token: str
    is_owner: bool
    is_public: bool = False
    customer_website_id: str | None = None


class BlogsIdsResponse(BaseModel):
    blogs: list[BlogIdItem]
    total: int


class BlogDetailResponse(BaseModel):
    id: str
    row_data: dict[str, Any] = Field(default_factory=dict)
    content: str
    filename: str
    status: str
    created_at: datetime
    published_at: datetime | None = None
    placement_url: str | None = None
    share_token: str
    is_public: bool = False
    is_owner: bool = True
    customer_website_id: str | None = None
    customer_name: str | None = None


class BlogShareResponse(BaseModel):
    id: str
    content: str
    created_at: datetime
    images: list["BlogImageItem"] = Field(default_factory=list)


class BlogUpdateRequest(BaseModel):
    content: str | None = None
    is_public: bool | None = None
    customer_website_id: str | None = None
    is_published: bool | None = None
    placement_url: str | None = None


BlogImageSource = Literal["auto_generated", "manual_upload"]
BlogImageGenerationState = Literal[
    "idle",
    "pending",
    "processing",
    "completed",
    "failed",
]


class BlogImageItem(BaseModel):
    id: str
    blog_id: str
    source: BlogImageSource
    storage_path: str
    signed_url: str | None = None
    mime_type: str
    file_size_bytes: int
    width: int | None = None
    height: int | None = None
    is_primary: bool
    generation_prompt: str | None = None
    created_by: str | None = None
    created_at: datetime
    updated_at: datetime


class BlogImagesResponse(BaseModel):
    images: list[BlogImageItem]


class GenerateBlogImageResponse(BaseModel):
    status: Literal["queued"]
    message: str
    job_id: str


class BlogImageGenerationStatusResponse(BaseModel):
    blog_id: str
    state: BlogImageGenerationState
    progress_percent: int = Field(ge=0, le=100)
    message: str
    job_id: str | None = None
    error_message: str | None = None
    has_primary_image: bool
    primary_image_id: str | None = None
    primary_image_created_at: datetime | None = None


# WordPress schemas

PublicationStatus = Literal[
    "pending",
    "processing",
    "succeeded",
    "failed",
    "blocked_duplicate",
]
WordPressPostStatus = Literal["draft", "publish", "future"]


class WordPressSiteCreateRequest(BaseModel):
    name: str | None = None
    base_url: str
    wp_login: str
    wp_password: str


class WordPressSiteUpdateRequest(BaseModel):
    name: str | None = None
    base_url: str | None = None
    wp_login: str | None = None
    wp_password: str | None = None
    is_active: bool | None = None


class WordPressSiteItem(BaseModel):
    id: str
    name: str
    base_url: str
    wp_login: str
    is_active: bool
    created_by: str
    created_at: datetime
    updated_at: datetime
    # Klanten met dezelfde hostnaam (zie `app.services.site_matching`); meestal 0 of 1.
    customer_website_ids: list[str] = Field(default_factory=list)


class WordPressSitesResponse(BaseModel):
    sites: list[WordPressSiteItem]


class WordPressCategoryItem(BaseModel):
    id: int
    name: str
    parent: int = 0


class WordPressCategoriesResponse(BaseModel):
    categories: list[WordPressCategoryItem]


class PublishItemOptions(BaseModel):
    blog_id: str
    # Leeg = val terug op de top-level site_ids van de batch.
    site_ids: list[str] = Field(default_factory=list)
    scheduled_at: datetime | None = None
    category_ids_by_site: dict[str, list[int]] = Field(default_factory=dict)


def _validate_schedule(wp_status: str, scheduled_at: datetime | None, label: str) -> None:
    if wp_status != "future":
        return
    if scheduled_at is None:
        raise ValueError(f"{label}: kies een datum om in te plannen.")
    aware = scheduled_at if scheduled_at.tzinfo else scheduled_at.replace(tzinfo=timezone.utc)
    if aware <= datetime.now(timezone.utc):
        raise ValueError(f"{label}: de geplande datum moet in de toekomst liggen.")


class PublishBlogRequest(BaseModel):
    site_ids: list[str] = Field(default_factory=list)
    wp_status: WordPressPostStatus = "draft"
    scheduled_at: datetime | None = None
    category_ids_by_site: dict[str, list[int]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_schedule(self) -> "PublishBlogRequest":
        _validate_schedule(self.wp_status, self.scheduled_at, "Inplannen")
        return self


class PublishBatchRequest(BaseModel):
    blog_ids: list[str] = Field(default_factory=list)
    site_ids: list[str] = Field(default_factory=list)
    wp_status: WordPressPostStatus = "draft"
    items: list[PublishItemOptions] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_schedule(self) -> "PublishBatchRequest":
        if self.wp_status == "future":
            options_by_blog = {item.blog_id: item for item in self.items}
            for blog_id in self.blog_ids:
                item = options_by_blog.get(blog_id)
                _validate_schedule(
                    self.wp_status,
                    item.scheduled_at if item else None,
                    f"Blog {blog_id}",
                )
        return self


class DeleteBatchRequest(BaseModel):
    blog_ids: list[str] = Field(default_factory=list)


class DeleteBatchResponse(BaseModel):
    requested: int
    deleted: int
    missing: list[str] = Field(default_factory=list)


class ShareBatchRequest(BaseModel):
    blog_ids: list[str] = Field(default_factory=list)
    is_public: bool


class ShareBatchResponse(BaseModel):
    requested: int
    updated: int
    missing: list[str] = Field(default_factory=list)


class PublicationItem(BaseModel):
    id: str
    blog_id: str
    wordpress_site_id: str
    status: PublicationStatus
    requested_by: str
    wp_post_id: str | None = None
    wp_post_url: str | None = None
    wp_media_id: str | None = None
    blog_image_id: str | None = None
    wp_status: WordPressPostStatus
    scheduled_at: datetime | None = None
    wp_category_ids: list[int] = Field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None
    warning_code: str | None = None
    warning_message: str | None = None
    created_at: datetime
    updated_at: datetime


class BlockedPublicationItem(BaseModel):
    blog_id: str
    wordpress_site_id: str
    status: Literal["blocked_duplicate"] = "blocked_duplicate"
    reason: str = "Deze blog is al gepubliceerd naar deze WordPress site."


class PublishActionResponse(BaseModel):
    requested: int
    queued: int
    blocked_duplicates: int
    publications: list[PublicationItem]
    blocked: list[BlockedPublicationItem]


class PublicationListResponse(BaseModel):
    publications: list[PublicationItem]


# Denkdiepte van Claude per gebruiker. Het model zelf staat bureaubreed op
# Instellingen › Bureau › AI-modellen (functie `blog_text`).
REASONING_EFFORTS = ("low", "medium", "high")


def normalize_reasoning_effort(value: object) -> str | None:
    """Leeg = standaard (None); anders low/medium/high, hoofdletters en spaties genegeerd."""
    normalized = str(value or "").strip().lower()
    if not normalized:
        return None
    if normalized not in REASONING_EFFORTS:
        raise ValueError("Denkdiepte moet low, medium of high zijn.")
    return normalized


class BlogGenerationSettingsResponse(BaseModel):
    system_prompt: str | None = None
    reasoning_effort: str | None = None
    max_output_tokens: int | None = None
    image_style_instruction: str | None = None
    image_size: str | None = None
    image_model: str | None = None
    image_quality: str | None = None
    image_output_format: str | None = None
    image_output_compression: int | None = None
    effective_system_prompt: str
    effective_reasoning_effort: str
    # Wat de generatie echt gebruikt: minimaal 8000 (de denkruimte telt mee).
    effective_max_output_tokens: int
    effective_image_style_instruction: str
    effective_image_size: str
    effective_image_model: str
    effective_image_quality: str
    effective_image_output_format: str
    effective_image_output_compression: int


class BlogGenerationSettingsUpdateRequest(BaseModel):
    system_prompt: str | None = None
    reasoning_effort: str | None = None
    max_output_tokens: int | None = Field(default=None, ge=1)
    image_style_instruction: str | None = None
    image_size: str | None = None
    image_model: str | None = None
    image_quality: str | None = None
    image_output_format: str | None = None
    image_output_compression: int | None = None

    @field_validator("reasoning_effort", mode="before")
    @classmethod
    def _validate_reasoning_effort(cls, value: object) -> str | None:
        return normalize_reasoning_effort(value)
