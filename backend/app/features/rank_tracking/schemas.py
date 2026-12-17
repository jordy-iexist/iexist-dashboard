"""Pydantic-modellen van Posities › zoekwoorden beheren en voorstellen (zie het HTTP-contract)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Tracker = Literal["prt", "dataforseo", "ahrefs"]
Device = Literal["desktop", "mobile"]
Priority = Literal["high", "medium", "low"]

# Hooguit zoveel regels in één verzoek (de service kapt nieuwe zoekwoorden af op 200).
MAX_INPUT = 1000


# --- gevolgde zoekwoorden ---------------------------------------------------------------------


class TrackedKeywordOut(BaseModel):
    id: str
    keyword: str
    location: str
    device: Device
    tracker: Tracker
    status: Literal["active", "pending", "failed", "removed"]
    origin: str
    created_at: str | None
    approved_at: str | None
    last_error: str | None


class TrackerCounts(BaseModel):
    prt: int = 0
    dataforseo: int = 0
    ahrefs: int = 0


class PrtQuota(BaseModel):
    available: bool
    total: int | None
    free: int | None


class KeywordsOut(BaseModel):
    keywords: list[TrackedKeywordOut]
    by_tracker: TrackerCounts
    pending: int
    prt_quota: PrtQuota
    prt_add_supported: bool


class KeywordsIn(BaseModel):
    keywords: list[str] = Field(default_factory=list, max_length=MAX_INPUT)
    location: str = "Nederland"
    device: Device = "desktop"
    tracker: Tracker
    suggestion_ids: list[str] = Field(default_factory=list, max_length=MAX_INPUT)


class AddKeywordsIn(KeywordsIn):
    approve_prt_terms: int | None = None


class RetryIn(BaseModel):
    """Opnieuw proberen van een mislukt PRT-zoekwoord: akkoord voor 1 term (anders 400)."""

    approve_prt_terms: int | None = None


class SkippedKeyword(BaseModel):
    keyword: str
    reason: Literal["already_tracked", "duplicate", "empty"]


class Estimate(BaseModel):
    dataforseo_eur_month: float | None
    ahrefs_units_per_check: int | None


class PreviewOut(BaseModel):
    new: list[str]
    skipped: list[SkippedKeyword]
    tracker: Tracker
    tracked_before: int
    tracked_after: int
    prt_terms_needed: int
    prt_free_before: int | None
    prt_free_after: int | None
    estimate: Estimate
    prt_add_supported: bool
    first_check: str


class FailedKeyword(BaseModel):
    keyword: str
    error: str


class AddKeywordsOut(BaseModel):
    """`list` is de GET-lijst na het toevoegen (in Python `list_`, om de builtin niet te verbergen)."""

    model_config = ConfigDict(populate_by_name=True)

    added: list[str]
    skipped: list[SkippedKeyword]
    failed: list[FailedKeyword]
    list_: KeywordsOut = Field(alias="list")


# --- voorstellen ------------------------------------------------------------------------------


class SuggestionOut(BaseModel):
    id: str
    keyword: str
    reason: str | None
    service: str | None
    priority: Priority
    sources: list[str]
    volume: int | None
    position: int | None
    position_source: str | None


class SuggestionWarning(BaseModel):
    source: str
    message: str


class SuggestionCounts(BaseModel):
    found: int
    opportunities: int
    total: int


class SuggestionsOut(BaseModel):
    state: Literal["ok", "empty", "never", "running", "error"]
    message: str | None
    generated_at: str | None
    ai: bool
    warnings: list[SuggestionWarning]
    counts: SuggestionCounts
    found: list[SuggestionOut]
    opportunities: list[SuggestionOut]


class DismissIn(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=MAX_INPUT)
