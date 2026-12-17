"""Schema's van het scherm Posities (`positions_router.py`).

Delta's zijn oud − nieuw (positief = gestegen). Een lege positie betekent "niet gevonden binnen de
meetdiepte van die dag": tot 100 vóór 2026-12-16, tot 30 vanaf die dag (`depth_limit`). Is één kant
leeg, dan is de delta een ondergrens (`delta_*_min`) of `None` als het niet te zeggen is; zie
`services/position_history.py`.
"""
from typing import Literal

from pydantic import BaseModel, Field

Tracker = Literal["prt", "dataforseo", "ahrefs"]


class PositionsSummary(BaseModel):
    keywords: int = 0
    avg_position: float | None = None
    avg_position_delta: float | None = None
    top3: int = 0
    top3_delta: int | None = None
    top10: int = 0
    # Over 30 dagen minstens 5 plekken gestegen / gedaald.
    up: int = 0
    down: int = 0


class PositionsAveragePoint(BaseModel):
    date: str
    avg_position: float | None = None


class PositionsUpdate(BaseModel):
    date: str
    name: str


class PositionsSeriesPoint(BaseModel):
    date: str
    position: int | None = None


class PositionsUrlChange(BaseModel):
    date: str
    from_url: str | None = None
    to_url: str | None = None


class PositionsAgo(BaseModel):
    """De vergelijkingsmeting van een delta: dag en positie (None = niet gevonden op die dag)."""

    date: str
    position: int | None = None


class PositionsDepthLimit(BaseModel):
    """Sinds `since` keek een meting nog maar tot plek `depth`; daarvóór tot 100."""

    since: str
    depth: int


class PositionsKeyword(BaseModel):
    # `keyword_key|locatie|zoekmachine`: uniek per rij.
    key: str
    keyword: str
    location: str = ""
    engine: str = ""
    tracker: Tracker
    checked_at: str
    url: str | None = None
    volume: int | None = None
    position: int | None = None
    best_position: int | None = None
    best_date: str | None = None
    delta_7: int | None = None
    delta_30: int | None = None
    # True: de delta is een ondergrens ("minstens 19 gedaald").
    delta_7_min: bool = False
    delta_30_min: bool = False
    delta_source: Literal["own", "prt"] | None = None
    # De meting waarmee vergeleken is; None zonder vergelijking.
    ago_7: PositionsAgo | None = None
    ago_30: PositionsAgo | None = None
    series: list[PositionsSeriesPoint] = Field(default_factory=list)
    url_changes: list[PositionsUrlChange] = Field(default_factory=list)


class PositionsResponse(BaseModel):
    state: Literal["ok", "not_configured", "not_tracked", "error"]
    message: str | None = None
    fetched_at: str | None = None
    first_date: str | None = None
    days: int
    depth_limit: PositionsDepthLimit
    summary: PositionsSummary = Field(default_factory=PositionsSummary)
    average_series: list[PositionsAveragePoint] = Field(default_factory=list)
    updates: list[PositionsUpdate] = Field(default_factory=list)
    keywords: list[PositionsKeyword] = Field(default_factory=list)


class BackfillResponse(BaseModel):
    """Antwoord van `POST /api/customers/{id}/positions/backfill`."""

    started: bool
    message: str | None = None


class PositionsSearchConsoleKeyword(BaseModel):
    # Gemiddelde positie in Search Console (1 decimaal), gewogen naar vertoningen.
    position: float
    impressions: int
    clicks: int


class PositionsSearchConsoleResponse(BaseModel):
    """Antwoord van `GET /api/customers/{id}/positions/search-console`: schatting uit Search
    Console voor de gevolgde zoekwoorden. Sleutel van `keywords` = `key` uit `PositionsKeyword`."""

    state: Literal["ok", "not_configured", "token_expired", "no_property", "property_inaccessible", "error"]
    message: str | None = None
    days: int
    keywords: dict[str, PositionsSearchConsoleKeyword] = Field(default_factory=dict)
