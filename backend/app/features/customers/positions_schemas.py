"""Schema's van het scherm Posities (`positions_router.py`).

Delta's zijn oud − nieuw (positief = gestegen); "niet in de top 100" telt als 101.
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
    delta_source: Literal["own", "prt"] | None = None
    series: list[PositionsSeriesPoint] = Field(default_factory=list)
    url_changes: list[PositionsUrlChange] = Field(default_factory=list)


class PositionsResponse(BaseModel):
    state: Literal["ok", "not_configured", "not_tracked", "error"]
    message: str | None = None
    fetched_at: str | None = None
    first_date: str | None = None
    days: int
    summary: PositionsSummary = Field(default_factory=PositionsSummary)
    average_series: list[PositionsAveragePoint] = Field(default_factory=list)
    updates: list[PositionsUpdate] = Field(default_factory=list)
    keywords: list[PositionsKeyword] = Field(default_factory=list)


class BackfillResponse(BaseModel):
    """Antwoord van `POST /api/customers/{id}/positions/backfill`."""

    started: bool
    message: str | None = None
