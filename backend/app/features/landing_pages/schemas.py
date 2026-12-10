from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator

LANDING_PAGE_MAX_OUTPUT_TOKENS_MIN = 1000
LANDING_PAGE_MAX_OUTPUT_TOKENS_MAX = 50000
# Denkdiepte van Claude per gebruiker. Het model zelf staat bureaubreed op
# Instellingen › Bureau › AI-modellen (functie `landing_page`).
REASONING_EFFORTS = ("low", "medium", "high")


def normalize_reasoning_effort(value: object) -> str | None:
    """Leeg = standaard (None); anders low/medium/high, hoofdletters en spaties genegeerd."""
    normalized = str(value or "").strip().lower()
    if not normalized:
        return None
    if normalized not in REASONING_EFFORTS:
        raise ValueError("Denkdiepte moet low, medium of high zijn.")
    return normalized


class LandingPageManualUploadRequest(BaseModel):
    template: str = ""
    rows: list[dict[str, str]]


class LandingPageUploadResponse(BaseModel):
    upload_id: str
    rows_count: int
    jobs_queued: int
    skipped_rows: int = 0
    status: str


class LandingPageUploadStatusResponse(BaseModel):
    upload_id: str
    filename: str
    total_jobs: int
    completed: int
    failed: int
    processing: int
    pending: int
    canceled: int = 0
    processed: int
    remaining: int
    skipped_rows: int
    is_done: bool
    final_status: Literal["processing", "completed", "completed_with_errors", "canceled"]


class LandingPageRecentUploadItem(BaseModel):
    upload_id: str
    filename: str
    created_at: datetime
    total_jobs: int
    completed: int
    failed: int
    canceled: int
    processed: int
    is_done: bool
    final_status: Literal["processing", "completed", "completed_with_errors", "canceled"]


class LandingPageRecentUploadsResponse(BaseModel):
    uploads: list[LandingPageRecentUploadItem]


class LandingPageListItem(BaseModel):
    id: str
    meta_title: str | None = None
    onderwerp: str = ""  # from row_data for preview
    filename: str = ""
    status: str
    created_at: datetime
    is_public: bool = False
    is_owner: bool = True
    customer_website_id: str | None = None
    customer_name: str | None = None


class LandingPageListResponse(BaseModel):
    landing_pages: list[LandingPageListItem]
    total: int
    page: int
    page_size: int


class LandingPageDetailResponse(BaseModel):
    id: str
    content: str
    meta_title: str | None = None
    meta_description: str | None = None
    slug: str | None = None
    share_token: str
    status: str
    onderwerp: str = ""  # from row_data for display
    filename: str = ""
    created_at: datetime
    is_public: bool = False
    is_owner: bool = True
    customer_website_id: str | None = None
    customer_name: str | None = None


class LandingPageUpdateRequest(BaseModel):
    content: str | None = None
    meta_title: str | None = None
    meta_description: str | None = None
    slug: str | None = None
    is_public: bool | None = None
    customer_website_id: str | None = None


class LandingPageGenerationSettingsResponse(BaseModel):
    system_prompt: str | None = None
    reasoning_effort: str | None = None
    max_output_tokens: int | None = None
    effective_system_prompt: str
    effective_reasoning_effort: str
    # Wat de generatie echt gebruikt: minimaal 8000 (de denkruimte telt mee).
    effective_max_output_tokens: int


class LandingPageGenerationSettingsUpdateRequest(BaseModel):
    system_prompt: str | None = None
    reasoning_effort: str | None = None
    max_output_tokens: int | None = Field(
        default=None,
        ge=LANDING_PAGE_MAX_OUTPUT_TOKENS_MIN,
        le=LANDING_PAGE_MAX_OUTPUT_TOKENS_MAX,
    )

    @field_validator("reasoning_effort", mode="before")
    @classmethod
    def _validate_reasoning_effort(cls, value: object) -> str | None:
        return normalize_reasoning_effort(value)


class DeleteBatchRequest(BaseModel):
    landing_page_ids: list[str] = Field(default_factory=list)


class DeleteBatchResponse(BaseModel):
    requested: int
    deleted: int
    missing: list[str] = Field(default_factory=list)


class ShareBatchRequest(BaseModel):
    landing_page_ids: list[str] = Field(default_factory=list)
    is_public: bool


class ShareBatchResponse(BaseModel):
    requested: int
    updated: int
    missing: list[str] = Field(default_factory=list)
