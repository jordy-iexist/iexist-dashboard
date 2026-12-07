"""Contract van het scherm Zoekwoorden › Zoekwoordkansen (per klant).

Vier soorten kansen in één lijst, gerangschikt op een score:
- `new_page`: een zoekwoord uit de content gap zonder eigen positie binnen de 50;
- `quick_win`: positie 11–20;
- `improve`: positie 21–50 met een rankende pagina;
- `lost`: minstens `DROP_MIN_PLACES` plekken gedaald in 30 dagen, vanaf een positie ≤ 20.

Eén bestand voor de ophaler (`services/opportunity_collect.py`), de rekenregels
(`services/opportunity_compute.py` en `services/opportunity_score.py`), de worker
(`worker/opportunities.py`), de mapper en de router (`opportunity_router.py`):
1. Literal-types en constanten.
2. De tussenvormen (`RankedKeyword`, `Candidate`, `OpportunityFacts`).
3. De vorm van de JSON-kolom `data` van `customer_keyword_opportunities`
   (`OpportunitySnapshot`), en van `weights` (`ScoreWeights`).
4. Het antwoord van `/api/keywords/customers/{cid}/opportunities` (`KeywordOpportunitiesOverview`).

De score en zijn delen staan niet in `data`: die worden bij het lezen berekend met de
gewichten van de klant, zodat een nieuw gewicht direct werkt. Conventies zoals in
`gap_schemas.py`: zoekwoorden worden vergeleken met `rankings.keyword_key`, tijdstippen zijn
UTC en Ahrefs-verbruik is in units.
"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.features.agency_overview.services.rank_snapshots import DROP_MIN_PLACES

# --- Statussen en constanten -----------------------------------------------------------------

# idle = nog nooit gestart (of alleen gewichten opgeslagen). pending (router) → collecting
# (bronnen, indelen, DR) → enriching (cijfers uit keywords_overview) → grouping (samenvoegen en
# diensten) → completed of failed. Bij failed blijft `data` staan.
OpportunityStatus = Literal["idle", "pending", "collecting", "enriching", "grouping", "completed", "failed"]
ACTIVE_OPPORTUNITY_STATUSES: frozenset[str] = frozenset({"pending", "collecting", "enriching", "grouping"})

OpportunityBlockedReason = Literal["ahrefs_not_configured"]

OpportunityType = Literal["quick_win", "new_page", "improve", "lost"]
OpportunityAction = Literal["brief", "optimize", "rewrite", "cause", "later"]
OpportunitySource = Literal["gap", "ahrefs", "prt"]
MergeMethod = Literal["parent_topic", "ai"]

# Grenzen van de typen (zie `opportunity_compute.classify`).
QUICK_WIN_MIN, QUICK_WIN_MAX = 11, 20
IMPROVE_MIN, IMPROVE_MAX = 21, 50
LOST_WATCH_LIMIT = 20  # vorige positie ≤ 20 ...
LOST_MIN_PLACES = DROP_MIN_PLACES  # ... en minstens zoveel plekken gedaald
NOT_RANKED = 101  # "niet in de top 100" telt bij een daling als positie 101
COMPARE_DAYS = 30

# Actie per type; onder `LATER_BELOW` wordt het "later".
ACTION_BY_TYPE: dict[str, str] = {"new_page": "brief", "quick_win": "optimize", "improve": "rewrite", "lost": "cause"}
LATER_BELOW = 50

# Voorlopige volgorde vóór het afkappen: volume × typegewicht.
TYPE_WEIGHTS: dict[str, float] = {"lost": 1.2, "quick_win": 1.0, "new_page": 0.8, "improve": 0.6}

# De dienst "Lokaal" (zelfde naam als in de heatmap van Zoekwoorden › Concurrenten).
LOCAL_SERVICE = "Lokaal"

# Ahrefs organic-keywords met de zes velden van de wrapper (keyword, best_position,
# best_position_diff, best_position_url, volume, keyword_difficulty): 24 units per rij
# (gemeten op het testdomein), minimaal 50 per aanvraag.
UNITS_PER_RANKED_ROW = 24

# keywords_overview met `OPPORTUNITY_OVERVIEW_FIELDS` (keyword 1, volume 10, difficulty 10,
# cpc 1, traffic_potential 10, parent_topic 1 volgens de unit-tabel in de OpenAPI-spec van
# keywords-explorer; de bestaande selectie met intents kost gemeten 31 = 1+10+10+10, wat
# met die tabel klopt).
# TODO: meten in een echte run (`x-api-units-cost-row`) en zo nodig bijstellen.
UNITS_PER_OPPORTUNITY_KEYWORD = 33

# Plafond voor de groepering door Claude (twijfelgevallen) per run.
AI_GROUP_MAX_KEYWORDS = 300

# --- tussenvormen ----------------------------------------------------------------------------


class RankedKeyword(BaseModel):
    """Eén zoekwoord waarop de klant rankt (Ahrefs of ProRankTracker), omgezet.

    `previous_position`: de positie 30 dagen terug (None = toen niet in de lijst/top 100).
    """

    keyword: str
    key: str
    position: int | None = None
    previous_position: int | None = None
    url: str | None = None
    volume: int | None = None
    kd: int | None = None


class Candidate(BaseModel):
    """Kandidaat na het samenvoegen van de bronnen en het indelen, vóór de cijfers."""

    keyword: str
    key: str
    type: OpportunityType
    position: int | None = None
    previous_position: int | None = None
    url: str | None = None
    volume: int | None = None
    kd: int | None = None
    sources: list[OpportunitySource] = Field(default_factory=list)


class OpportunityFacts(BaseModel):
    """Cijfers uit `keywords_overview` voor één zoekwoord; CPC al in euro."""

    volume: int | None = None
    kd: int | None = None
    cpc_eur: float | None = None
    traffic_potential: int | None = None
    parent_topic: str | None = None


# --- data: het resultaat ---------------------------------------------------------------------


class Variant(BaseModel):
    keyword: str
    volume: int | None = None


class OpportunityItem(BaseModel):
    """Eén kans zoals opgeslagen (zonder score, delen, actie en brief)."""

    key: str
    keyword: str
    type: OpportunityType
    position: int | None = None
    previous_position: int | None = None
    url: str | None = None
    volume: int | None = None
    traffic_potential: int | None = None
    kd: int | None = None
    cpc_eur: float | None = None
    parent_topic: str | None = None
    service: str | None = None  # dienstnaam uit het profiel, `LOCAL_SERVICE` of None
    variants: list[Variant] = Field(default_factory=list)
    merged_by: MergeMethod | None = None
    sources: list[OpportunitySource] = Field(default_factory=list)


class OpportunitySnapshot(BaseModel):
    customer_domain: str
    customer_dr: int | None = None
    found: int = 0  # kandidaten vóór het afkappen
    opportunities: list[OpportunityItem] = Field(default_factory=list)
    has_profile_services: bool = False
    gap_available: bool = False  # een voltooide content gap is gebruikt
    warnings: list[str] = Field(default_factory=list)


class ScoreWeights(BaseModel):
    """Gewichten van de score in procenten; samen precies 100 (anders 422 bij de PATCH)."""

    traffic: int = Field(default=40, ge=0, le=100)
    feasibility: int = Field(default=35, ge=0, le=100)
    value: int = Field(default=25, ge=0, le=100)

    @model_validator(mode="after")
    def _sum_is_100(self) -> "ScoreWeights":
        if self.traffic + self.feasibility + self.value != 100:
            raise ValueError("De gewichten moeten samen precies 100 zijn.")
        return self


# --- API: /api/keywords/customers/{cid}/opportunities ----------------------------------------


class Components(BaseModel):
    traffic: int = 0
    feasibility: int = 0
    value: int = 0


class BriefRef(BaseModel):
    """De content brief voor dit zoekwoord bij deze klant.

    `status` is de status van de nieuwste brief (`content_briefs.status`), of `analysis`: er
    loopt een concurrentieanalyse met `auto_brief` waar straks een brief uit komt (gaat vóór een
    oudere brief). Bij `analysis` is `analysis_id` die lopende analyse en `keyword_id` het
    zoekwoord daarin (`competitor_analysis_keywords.id`); er is dan nog geen brief-rij.
    """

    status: str
    analysis_id: str
    keyword_id: str


class Opportunity(OpportunityItem):
    components: Components = Field(default_factory=Components)
    score: int = 0
    action: OpportunityAction = "later"
    brief: BriefRef | None = None


class Kpis(BaseModel):
    opportunities: int = 0
    quick_wins: int = 0
    extra_traffic: int = 0
    estimated_value_eur: int = 0


class Counts(BaseModel):
    all: int = 0
    quick_win: int = 0
    new_page: int = 0
    improve: int = 0
    lost: int = 0


class MergedExample(BaseModel):
    method: MergeMethod
    keyword: str
    variants: list[str] = Field(default_factory=list)


class BriefEstimate(BaseModel):
    ahrefs_units_per_keyword: int
    claude_usd_per_keyword: float


class KeywordOpportunitiesOverview(BaseModel):
    """Antwoord van GET, POST start en PATCH weights. Zonder resultaat lege lijsten en nullen."""

    status: OpportunityStatus
    error: str | None = None
    blocked: OpportunityBlockedReason | None = None
    has_result: bool = False
    customer_domain: str = ""
    customer_dr: int | None = None
    weights: ScoreWeights = Field(default_factory=ScoreWeights)
    kpis: Kpis = Field(default_factory=Kpis)
    counts: Counts = Field(default_factory=Counts)
    opportunities: list[Opportunity] = Field(default_factory=list)  # score aflopend
    merged_example: MergedExample | None = None  # de grootste samengevoegde groep
    has_profile_services: bool = False
    gap_available: bool = False
    # De content gap is na deze run (opnieuw) voltooid, of de selectie of het AI-filter in de
    # content gap is daarna gewijzigd (dan ook `gap_selection_changed`).
    stale: bool = False
    gap_selection_changed: bool = False
    brief_estimate: BriefEstimate | None = None
    max_brief_keywords: int = 0
    warnings: list[str] = Field(default_factory=list)
    units: int = 0
    max_units: int = 0
    started_at: datetime | None = None
    completed_at: datetime | None = None


# --- Afgesproken functies per module ---------------------------------------------------------
#
# services/opportunity_collect.py (ophalen; elke Ahrefs-aanroep loopt via `collect.UnitBudget`)
#   def collect_ranked(target, *, country, limit, budget) -> list[RankedKeyword]
#   def collect_prt(base_url) -> tuple[str, list[RankedKeyword], str | None]
#   def collect_domain_rating(target, *, country, budget) -> int | None
#   def collect_facts(keywords, *, country, budget) -> dict[str, OpportunityFacts]
#
# services/opportunity_compute.py (puur)
#   def classify(position, previous_position, url, *, in_gap) -> OpportunityType | None
#   def candidates(gap, ahrefs_rows, prt_rows) -> list[Candidate]
#   def preliminary_order(items) -> list[Candidate]
#   def max_keywords(units) -> int
#   def enrich(items, facts) -> list[OpportunityItem]
#   def merge_parent_topics(items) -> list[OpportunityItem]
#   def merge_groups(items, groups) -> list[OpportunityItem]
#   def apply_services(items, assignment) -> list[OpportunityItem]
#
# services/opportunity_score.py (puur)
#   def components(item, *, max_traffic, customer_dr) -> Components
#   def score(components, weights) -> int
#   def action(type, score) -> OpportunityAction
#   def extra_traffic(volume, position) -> float
#   def kpis(items) -> Kpis
