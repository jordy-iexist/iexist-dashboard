from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

UpdateKind = Literal["core", "spam", "discover", "other"]
UpdateStatus = Literal["announced", "rolling", "done"]
# "none" = er is (nog) geen samenvatting gemaakt.
SummaryState = Literal["none", "ok", "not_configured", "error"]
# "none" = er is (nog) niet gemeten.
ImpactState = Literal[
    "none",
    "ok",
    "not_started",
    "too_early",
    "not_applicable",
    "not_measured",
    "not_configured",
    "token_expired",
    "error",
]
ImpactRowState = Literal[
    "down", "up", "flat", "low_volume", "no_baseline", "no_property", "property_inaccessible", "error"
]


class UpdateListItem(BaseModel):
    id: str
    title: str
    kind: UpdateKind
    status: UpdateStatus
    announced_at: datetime | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None


class UpdateNote(BaseModel):
    when: datetime | None = None
    # De originele (Engelse) tekst uit de feed.
    text: str


class UpdateSummary(BaseModel):
    state: SummaryState
    message: str | None = None
    # "Over deze update" (uit de notities van Google).
    about: str | None = None
    # "Algemeen advies van Google" (uit de gelinkte pagina's van Google Search Central).
    guidance: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    generated_at: datetime | None = None


class ImpactWindow(BaseModel):
    # Meetvenster rond de update en het even lange venster ervoor (dezelfde weekdagen).
    current_start: date
    current_end: date
    previous_start: date
    previous_end: date
    days: int


class ImpactCounts(BaseModel):
    down: int
    up: int
    flat: int
    # Alle rijen die niet down/up/flat zijn.
    unmeasured: int


class ImpactRow(BaseModel):
    customer_id: str
    customer_name: str
    state: ImpactRowState
    clicks: int | None = None
    clicks_before: int | None = None
    delta_pct: float | None = None
    # Toelichting uit vaste regels.
    note: str | None = None


class UpdateImpact(BaseModel):
    state: ImpactState
    message: str | None = None
    measured_at: datetime | None = None
    # True zolang het meetvenster nog groeit ("voorlopig").
    provisional: bool
    # Alleen bij "too_early": de datum waarop meten wel kan.
    measurable_from: date | None = None
    window: ImpactWindow | None = None
    counts: ImpactCounts
    rows: list[ImpactRow] = Field(default_factory=list)


class UpdateDetail(BaseModel):
    id: str
    title: str
    kind: UpdateKind
    status: UpdateStatus
    announced_at: datetime | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    # Dag van de uitrol (1 = startdag); alleen bij "rolling".
    day_number: int | None = None
    # De melding op status.search.google.com.
    source_url: str
    # De gelinkte pagina van Google Search Central, als die er is.
    doc_url: str | None = None
    notes: list[UpdateNote] = Field(default_factory=list)
    summary: UpdateSummary
    impact: UpdateImpact


class GoogleUpdatesOverview(BaseModel):
    generated_at: datetime
    # Laatste geslaagde ophaalronde van de feed; null als er nog nooit is opgehaald.
    checked_at: datetime | None = None
    feed_stale: bool
    # Loopt er een uitrol.
    active: bool
    updates: list[UpdateListItem]
    selected: UpdateDetail | None = None


class GoogleUpdatesStatus(BaseModel):
    active: bool
    update_id: str | None = None
    title: str | None = None
