"""Contract van de pagina Werkwijze (per klant): 6 fases met hun stappen en de volgende stap.

Eén antwoord voor `GET /api/werkwijze/customers/{cid}`, gebouwd door `services/phases.py` en
`router.py`. Alleen lezen: het endpoint schrijft niets en plant niets in.

Conventies:
- `phases` staat altijd in `PHASE_ORDER`; de stappen per fase in `PHASE_STEPS`.
- Stap-`state`: todo, running, done, failed (laatste poging mislukt of onderbroken), blocked
  (eerst `blocked_by`). Zelfde betekenis als bij Zoekwoorden (`keywords/steps_schemas.py`).
- `completed_at`: het laatste moment waarop de stap voltooid werd (UTC), ook als de stap nu
  weer open staat (vorig kwartaal) of een nieuwe poging loopt; None als hij nooit voltooid werd.
- `detail`: één korte Nederlandse regel voor op de kaart, of None.
- `count`: een aantal bij de stap (diensten, koppelingen, kansen, afgeronde stukken); anders None.
- Fase-`state`: done (alle niet-optionele stappen gedaan), current (bevat de volgende stap),
  ongoing (uitvoeren/meten met minstens één gedane stap), anders todo.
- `done_count` / `total`: gedane en alle niet-optionele stappen van de fase.
- `next`: de eerste niet-optionele stap in fase 1 t/m 5 die niet `done` en niet `blocked` is;
  None als die er niet is. Fase 6 (meten) telt nooit als volgende stap.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.features.keywords.steps_schemas import StepState

PhaseKey = Literal["inrichten", "nulmeting", "onderzoek", "plannen", "uitvoeren", "meten"]
PhaseState = Literal["done", "current", "ongoing", "todo"]

PHASE_ORDER: tuple[str, ...] = ("inrichten", "nulmeting", "onderzoek", "plannen", "uitvoeren", "meten")

PHASE_STEPS: dict[str, tuple[str, ...]] = {
    "inrichten": ("profile", "connections", "livegang"),
    "nulmeting": ("seo_geo_scan", "search_console", "ai_visibility"),
    "onderzoek": (
        "research", "monitoring", "competitors", "content_gap", "theme_map", "opportunities", "detail",
    ),
    "plannen": ("choose", "proposal", "approval"),
    "uitvoeren": ("top10", "briefs", "blogs", "changes"),
    "meten": ("positions", "analytics", "report"),
}

# Optionele stappen tellen niet mee in `total` en worden nooit "Volgende stap".
OPTIONAL_STEPS: frozenset[str] = frozenset({"livegang", "search_console", "theme_map", "detail", "analytics"})

# Fases die doorlopen: "ongoing" zodra er iets gedaan is.
ONGOING_PHASES: frozenset[str] = frozenset({"uitvoeren", "meten"})

# Fases waaruit de volgende stap gekozen wordt (meten nooit).
NEXT_PHASES: tuple[str, ...] = ("inrichten", "nulmeting", "onderzoek", "plannen", "uitvoeren")


class WorkflowStep(BaseModel):
    key: str
    state: StepState = "todo"
    optional: bool = False
    completed_at: datetime | None = None
    detail: str | None = None
    blocked_by: str | None = None
    count: int | None = None


class WorkflowPhase(BaseModel):
    key: PhaseKey
    state: PhaseState = "todo"
    done_count: int = 0
    total: int = 0
    steps: list[WorkflowStep] = Field(default_factory=list)


class NextStep(BaseModel):
    phase: PhaseKey
    step: str


class WorkflowOverview(BaseModel):
    phases: list[WorkflowPhase] = Field(default_factory=list)
    next: NextStep | None = None


__all__ = [
    "NEXT_PHASES",
    "ONGOING_PHASES",
    "OPTIONAL_STEPS",
    "PHASE_ORDER",
    "PHASE_STEPS",
    "NextStep",
    "PhaseKey",
    "PhaseState",
    "WorkflowOverview",
    "WorkflowPhase",
    "WorkflowStep",
]
