from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Topic = Literal[
    "meta_title", "meta_description", "headings", "text", "faq", "image_alt", "internal_links",
    "technical", "performance", "other",
]
SourceKind = Literal["content_suggestion", "scan_issue"]
ChangeStatus = Literal["open", "goedgekeurd", "afgewezen", "doorgevoerd"]
ChangeAction = Literal["approve", "reject", "reopen", "done"]


class SourceRef(BaseModel):
    suggestion_id: str | None = None
    issue_id: str | None = None


class VerifyDetail(BaseModel):
    checked_at: str
    message: str | None = None
    live_value: str | None = None
    missing: list[str] = Field(default_factory=list)


ApplyMode = Literal["rankmath", "elementor"]
ApplyOutcome = Literal[
    "live_verified", "live_not_seen", "concept", "failed", "skipped", "changed", "reverted", "discarded",
]


class ApplyInfo(BaseModel):
    """Welke WordPress-knop een punt krijgt; `blocked_reason` = waarom die uit staat."""

    mode: ApplyMode | None = None
    blocked_reason: str | None = None


class AppliedInfo(BaseModel):
    """Doorgevoerd via het dashboard (of de laatste mislukte poging, met `error`)."""

    via: ApplyMode | None = None
    at: datetime | None = None
    by: str | None = None
    concept: bool = False
    can_revert: bool = False
    previous_value: str | None = None
    error: str | None = None
    preview_url: str | None = None
    edit_url: str | None = None


class ChangeItem(BaseModel):
    key: str
    change_id: str | None = None
    source_kind: SourceKind
    source_ref: SourceRef
    topic: Topic
    title: str
    description: str | None = None
    current_value: str | None = None
    proposed_value: str | None = None
    approved_value: str | None = None
    edited: bool = False
    rationale: str | None = None
    ref: str | None = None
    severity: Literal["laag", "middel", "hoog"] | None = None
    item_label: str | None = None
    status: ChangeStatus
    checkable: bool
    verified: bool | None = None
    verify_detail: VerifyDetail | None = None
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None
    done_by: str | None = None
    done_at: datetime | None = None
    note: str | None = None
    # Herkomst: fase van de bronscan (3 = content, 6 = monitor), datum van die scan (monitor:
    # wanneer het punt werd gevonden) en de code uit de scanlijst ("T5.2"; None voor voorstellen).
    source_phase: int | None = None
    source_date: datetime | None = None
    code: str | None = None
    apply: ApplyInfo = Field(default_factory=ApplyInfo)
    applied: AppliedInfo | None = None


class SourceInfo(BaseModel):
    kind: Literal["nulmeting", "content", "kwartaal", "monitor"]
    label: str
    date: datetime


class PageSummary(BaseModel):
    url: str
    path: str
    title: str | None = None
    open_count: int
    approved_count: int
    done_count: int


class PageTotals(BaseModel):
    open: int
    approved: int
    done: int
    # Deel van `open` met severity `hoog`.
    open_high: int = 0


class PagesResponse(BaseModel):
    pages: list[PageSummary]
    totals: PageTotals
    has_sources: bool
    # Bronnen die er zijn, in de volgorde nulmeting, content, kwartaal, monitor.
    sources: list[SourceInfo] = Field(default_factory=list)
    # Goedgekeurde punten met een WordPress-route die nog niet als concept klaarstaan
    # (voor de knop "Doorvoeren op de site (n)"); zonder probe van de site.
    approved_count: int = 0


class WordPressInfo(BaseModel):
    connected: bool
    site_name: str | None = None
    # E-mailadres van de collega van wie de koppeling is (None = eigen koppeling).
    shared_by: str | None = None
    rank_math: bool = False
    elementor_v4: bool | None = None
    problem: str | None = None


class SchemaSummary(BaseModel):
    status: Literal["none", "suggested", "approved", "rejected", "placed"]
    types: list[str] = Field(default_factory=list)
    placed_at: datetime | None = None
    verified: bool | None = None


class ChangeGroup(BaseModel):
    topic: Topic
    label: str
    items: list[ChangeItem]


class PageDetail(BaseModel):
    url: str
    path: str
    title: str | None = None
    groups: list[ChangeGroup]
    rejected: list[ChangeItem]
    done: list[ChangeItem]
    schema_: SchemaSummary | None = Field(default=None, alias="schema", serialization_alias="schema")
    last_checked_at: datetime | None = None
    wordpress: WordPressInfo | None = None

    model_config = {"populate_by_name": True}


class ChangeUpdate(BaseModel):
    key: str = Field(min_length=1, max_length=128)
    source_kind: SourceKind
    source_ref: SourceRef = Field(default_factory=SourceRef)
    action: ChangeAction
    value: str | None = Field(default=None, max_length=20_000)
    note: str | None = Field(default=None, max_length=2_000)


class PageCheckRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2_000)


class PageCheckResponse(BaseModel):
    page: PageDetail
    checked: int
    verified: int
    resolved_issues: int


# --- doorvoeren in WordPress ------------------------------------------------------------

class ApprovedPage(BaseModel):
    url: str
    path: str
    title: str | None = None
    items: list[ChangeItem]


class ApprovedResponse(BaseModel):
    pages: list[ApprovedPage]
    wordpress: WordPressInfo
    approved_count: int


class ApplyItemRef(BaseModel):
    source_kind: SourceKind
    source_key: str = Field(min_length=1, max_length=128)


class ItemsRequest(BaseModel):
    items: list[ApplyItemRef] = Field(min_length=1)


class PlanItemOut(BaseModel):
    source_key: str
    source_kind: str
    topic: str | None = None
    title: str | None = None
    page_url: str
    site_name: str | None = None
    shared_by: str | None = None
    post_id: int | None = None
    route: str | None = None
    target: str | None = None
    live_value: str | None = None
    new_value: str | None = None
    can_apply: bool
    reason: str | None = None


class PrepareResponse(BaseModel):
    confirm_token: str
    expires_at: datetime
    items: list[PlanItemOut]


class ConfirmRequest(BaseModel):
    confirm_token: str = Field(min_length=1, max_length=50_000)


class ApplyResult(BaseModel):
    source_key: str
    outcome: ApplyOutcome
    message: str | None = None


class ApplyResponse(BaseModel):
    results: list[ApplyResult]


class PageUrlRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2_000)


class PreviewResponse(BaseModel):
    preview_url: str | None = None
    edit_url: str | None = None
