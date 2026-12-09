"""Contract van de pagina Zoekwoorden (per klant): de stappen in een vaste volgorde.

Eén antwoord voor `GET /api/keywords/customers/{cid}/steps`, gebouwd door `services/steps.py`
en `steps_router.py`. Alleen lezen: het endpoint schrijft niets en plant niets in.

Conventies:
- `key` volgt `STEP_ORDER`; elke stap staat er precies één keer in.
- `state`: todo (nog niet gedaan), running (bezig), done (gedaan), failed (laatste poging
  mislukt of onderbroken), blocked (eerst `blocked_by`).
- `completed_at`: het laatste moment waarop de stap voltooid werd (UTC), ook als er nu een
  nieuwe poging loopt of mislukt is; None als hij nooit voltooid werd.
- `detail`: één korte Nederlandse regel voor op de kaart, of None.
- `count`: aantal diensten (`profile`), gekozen zoekwoorden (`monitoring`) of uitgewerkte
  zoekwoorden (`detail`); None bij de andere stappen.
- `next`: de eerste niet-optionele stap die niet `done` en niet `blocked` is; None als alles
  gedaan is.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

StepKey = Literal[
    "profile", "research", "monitoring", "competitors", "content_gap", "theme_map", "opportunities", "detail"
]
StepState = Literal["todo", "running", "done", "failed", "blocked"]

STEP_ORDER: tuple[str, ...] = (
    "profile", "research", "monitoring", "competitors", "content_gap", "theme_map", "opportunities", "detail",
)
# Optionele stappen worden nooit "Volgende stap".
OPTIONAL_STEPS: frozenset[str] = frozenset({"theme_map", "detail"})


class Step(BaseModel):
    key: StepKey
    state: StepState = "todo"
    optional: bool = False
    completed_at: datetime | None = None
    detail: str | None = None
    blocked_by: StepKey | None = None
    count: int | None = None


class StepsOverview(BaseModel):
    steps: list[Step] = Field(default_factory=list)
    next: StepKey | None = None


__all__ = ["OPTIONAL_STEPS", "STEP_ORDER", "Step", "StepKey", "StepState", "StepsOverview"]
