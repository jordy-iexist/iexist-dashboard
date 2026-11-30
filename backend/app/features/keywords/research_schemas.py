"""Contract van het scherm Zoekwoorden › Zoekwoordonderzoek (per klant).

Het zoekwoordonderzoek bundelt vier bronnen tot groepen zoekwoorden met een intentie, een
prioriteit en een landingspagina:
- `gap`: de zoekwoorden uit de voltooide content gap;
- `opportunity`: de kansen (met hun varianten) uit Zoekwoordkansen;
- `gsc`: zoektermen uit Search Console (laatste 28 dagen, positie ≤ 30);
- `seed`: zoekwoordideeën uit Ahrefs (matching-terms) op basis van de diensten in het
  klantprofiel.

Eén bestand voor de ophaler (`services/research_collect.py`), de groepering door Claude
(`services/research_ai.py`), de rekenregels bij het lezen (`services/research_compute.py`),
de worker (`worker/research.py`), de mapper en de router (`research_router.py`):
1. Literal-types en constanten.
2. De tussenvorm van het verzamelen (`CollectedKeyword`).
3. De vorm van de JSON-kolom `data` van `customer_keyword_research` (`ResearchSnapshot`) en
   van `edits` (`ResearchEdits`).
4. Het antwoord van `/api/keywords/customers/{cid}/research` (`KeywordResearchOverview`) en de
   body van de PATCH (`ResearchEditsPatch`).

Prioriteit, landingspagina, aantallen en tegels staan niet in `data`: die worden bij het lezen
berekend uit de snapshot en de keuzes van de medewerker (`edits`), zodat een verplaatsing of
vinkje direct meetelt. Conventies zoals in `gap_schemas.py`: zoekwoorden worden vergeleken met
`rankings.keyword_key`, tijdstippen zijn UTC en Ahrefs-verbruik is in units.
"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

# --- Statussen en constanten -----------------------------------------------------------------

# idle = nog nooit gestart. pending (router) → collecting (bronnen en diensten-ideeën) →
# enriching (DR, posities, volume/KD/intentie) → grouping (Claude) → completed of failed. Bij
# failed blijft `data` staan.
ResearchStatus = Literal["idle", "pending", "collecting", "enriching", "grouping", "completed", "failed"]
ACTIVE_RESEARCH_STATUSES: frozenset[str] = frozenset({"pending", "collecting", "enriching", "grouping"})

# Waarom starten niet kan (POST start geeft dan 400). Volgorde: Ahrefs niet ingesteld → geen
# enkele bron (geen diensten in het profiel, geen bruikbare content gap, geen resultaat van
# Zoekwoordkansen en geen Search Console-property).
ResearchBlockedReason = Literal["ahrefs_not_configured", "no_sources"]

ResearchSource = Literal["gap", "opportunity", "gsc", "seed"]
SOURCE_ORDER: tuple[str, ...] = ("gap", "opportunity", "gsc", "seed")

GroupIntent = Literal["commercieel", "lokaal", "informatief", "merk"]
Priority = Literal["hoog", "middel", "laag"]
LandingKind = Literal["new_page", "improve", "rewrite", "blog", "not_for_customer", "none"]

# De dienst "Lokaal" (zelfde naam als in de heatmap van Zoekwoorden › Concurrenten).
LOCAL_SERVICE = "Lokaal"

# Vaste groepen naast die van Claude.
BRAND_GROUP_ID = "merk"
OTHER_GROUP_ID = "overig"
OTHER_GROUP_NAME = "Overig"

# Grenzen van de posities.
MAX_POSITION = 50  # positie van de klant: daarboven telt hij als "niet gevonden"
TOP10 = 10
TOP30 = 30  # haalbaarheid: aandeel zoekwoorden dat al op positie ≤ 30 staat
IMPROVE_MAX_POSITION = 20  # landingspagina: beste positie ≤ 20 → verbeteren, anders herschrijven

# Search Console: laatste 28 dagen, positie ≤ 30, de 100 zoektermen met de meeste vertoningen
# (merkzoektermen apart, hoogstens `GSC_BRAND_LIMIT`).
GSC_DAYS = 28
GSC_MAX_POSITION = 30
GSC_LIMIT = 100
GSC_BRAND_LIMIT = 20
GSC_MAX_ROWS = 25_000

# Diensten-ideeën uit matching-terms: hoogstens 15 per dienst, bij een lokale klant ook 5 met
# de plaats erbij. Samen hoogstens de helft van het plafond.
SEED_LIMIT = 15
SEED_LOCAL_LIMIT = 5
SEED_BUDGET_SHARE = 0.5

# Units per rij van keywords-explorer/matching-terms met keyword, volume, difficulty, intents
# en parent_topic. De spec noemt geen kosten per rij voor dit endpoint; dezelfde velden kosten
# bij overview 31 (keyword 1, volume 10, difficulty 10, intents 10) plus parent_topic 1.
# TODO: meten in de eerste echte run (`x-api-units-cost-row`) en zo nodig bijstellen.
UNITS_PER_MATCHING_TERM_ROW = 32

# Groepering door Claude: hoogstens zoveel zoekwoorden in de aanroep; 5–15 groepen.
AI_MAX_KEYWORDS = 300
MIN_GROUPS = 5
MAX_GROUPS = 15

# --- tussenvorm: één zoekwoord na het samenvoegen ---------------------------------------------


class CollectedKeyword(BaseModel):
    """Eén zoekwoord uit de bronnen, samengevoegd op `key` (= `rankings.keyword_key`).

    Posities per bron, zodat de volgorde Ahrefs → Kansen/PRT → Search Console bij het
    afronden gekozen kan worden. `customer_checked`: de positie van de klant is al bij Ahrefs
    nagevraagd (content gap of de navraag in deze run). `competitor_positions` bevat alleen
    posities ≤ 10; `competitors_checked` zegt bij welke domeinen is nagevraagd.
    """

    keyword: str
    key: str
    volume: int | None = None
    kd: int | None = None
    intents: list[str] = Field(default_factory=list)
    parent_topic: str | None = None
    ahrefs_position: int | None = None
    ahrefs_url: str | None = None
    tracked_position: int | None = None  # Zoekwoordkansen (Ahrefs of ProRankTracker)
    tracked_url: str | None = None
    gsc_position: float | None = None
    gsc_url: str | None = None
    impressions: int = 0
    customer_checked: bool = False
    competitor_positions: dict[str, int] = Field(default_factory=dict)
    competitors_checked: list[str] = Field(default_factory=list)
    sources: list[ResearchSource] = Field(default_factory=list)
    brand: bool = False


# --- data: het resultaat ---------------------------------------------------------------------


class ResearchGroup(BaseModel):
    id: str
    name: str
    intent: GroupIntent
    relevant: bool = True  # past bij wat de klant verkoopt
    service: str | None = None  # dienstnaam uit het profiel, `LOCAL_SERVICE` of None


class BestCompetitor(BaseModel):
    domain: str
    position: int


class ResearchKeyword(BaseModel):
    key: str
    keyword: str
    volume: int | None = None
    kd: int | None = None
    intents: list[str] = Field(default_factory=list)  # Ahrefs-namen
    parent_topic: str | None = None
    position: int | None = None  # positie klant (≤ 50), None = niet gevonden
    url: str | None = None  # rankende pagina klant
    best_competitor: BestCompetitor | None = None
    sources: list[ResearchSource] = Field(default_factory=list)
    group_id: str


class ResearchSnapshot(BaseModel):
    customer_domain: str
    customer_dr: int | None = None
    country: str = "nl"
    competitors: list[str] = Field(default_factory=list)  # de top 5 uit de concurrentenscan
    groups: list[ResearchGroup] = Field(default_factory=list)
    keywords: list[ResearchKeyword] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    sources_used: list[ResearchSource] = Field(default_factory=list)
    gsc_available: bool = False
    has_profile_services: bool = False


class GroupEdit(BaseModel):
    """Keuzes per groep; een ontbrekend veld = automatisch."""

    included: bool | None = None
    priority: Priority | None = None


class ResearchEdits(BaseModel):
    """`customer_keyword_research.edits`: vinkjes, prioriteit en verplaatsingen.

    `moves`: keyword_key → group_id (alleen zoekwoorden die niet in hun oorspronkelijke groep
    staan). Een nieuwe run wist alles.
    """

    groups: dict[str, GroupEdit] = Field(default_factory=dict)
    moves: dict[str, str] = Field(default_factory=dict)


# --- API: /api/keywords/customers/{cid}/research ---------------------------------------------


class Kpis(BaseModel):
    keywords: int = 0
    groups: int = 0
    volume: int = 0
    top10: int = 0
    top10_pct: int = 0  # 0-100, afgerond
    included_groups: int = 0
    included_keywords: int = 0


class Landing(BaseModel):
    kind: LandingKind
    url: str | None = None  # bij improve/rewrite de volledige URL
    label: str
    count: int | None = None  # aantal blogartikelen bij blog


class ResearchKeywordOut(BaseModel):
    key: str
    keyword: str
    volume: int | None = None
    kd: int | None = None
    intents: list[str] = Field(default_factory=list)
    position: int | None = None
    url: str | None = None
    best_competitor: BestCompetitor | None = None
    sources: list[ResearchSource] = Field(default_factory=list)
    moved: bool = False  # handmatig naar deze groep verplaatst


class ResearchGroupOut(BaseModel):
    id: str
    name: str
    intent: GroupIntent
    relevant: bool
    service: str | None = None
    included: bool  # effectief (override of standaard)
    priority: Priority | None = None  # effectief; None = merkgroep ("—")
    priority_auto: Priority | None = None
    priority_overridden: bool = False
    count: int = 0
    volume: int = 0
    top10: int = 0
    landing: Landing
    keywords: list[ResearchKeywordOut] = Field(default_factory=list)  # volume aflopend, None onderaan


class KeywordResearchOverview(BaseModel):
    """Antwoord van GET, POST start en PATCH edits. Zonder resultaat lege lijsten en nullen."""

    status: ResearchStatus
    error: str | None = None
    blocked: ResearchBlockedReason | None = None
    has_result: bool = False
    customer_domain: str = ""
    customer_dr: int | None = None
    competitors: list[str] = Field(default_factory=list)
    sources_used: list[ResearchSource] = Field(default_factory=list)
    gsc_available: bool = False
    has_profile_services: bool = False
    stale: bool = False  # gap of kansen na deze run opnieuw voltooid (of ander klantdomein)
    kpis: Kpis = Field(default_factory=Kpis)
    # Aangevinkt eerst, dan prioriteit hoog > middel > laag > None, dan volume aflopend.
    groups: list[ResearchGroupOut] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    units: int = 0
    max_units: int = 0
    started_at: datetime | None = None
    completed_at: datetime | None = None


class GroupEditPatch(BaseModel):
    """Alleen meegegeven velden wijzigen; null = terug naar automatisch."""

    included: bool | None = None
    priority: Priority | None = None


class ResearchEditsPatch(BaseModel):
    groups: dict[str, GroupEditPatch] | None = None
    moves: dict[str, str | None] | None = None  # None = terug naar de oorspronkelijke groep


# --- Afgesproken functies per module ---------------------------------------------------------
#
# services/research_collect.py (ophalen en samenvoegen; Ahrefs via `collect.UnitBudget`)
#   def collect_gsc(*, name, domain, base_url, gsc_property, today=None) -> GscCollect
#   def collect_seeds(services, *, service_area, country, budget, cap) -> list[dict]
#   def merge(*, gap, opportunities, gsc, seeds) -> dict[str, CollectedKeyword]
#   def collect_customer_positions(domain, keywords, *, country, budget) -> CustomerCheck
#   def facts_todo(items) -> list[str]
#   def finalize(items, *, competitors, assignment) -> list[ResearchKeyword]
#
# services/research_ai.py (Claude; gooit `AnthropicServiceError`)
#   def group_research(keywords, *, services, company_type, service_area) -> (Grouping, usage, model)
#   def fallback_grouping(items) -> Grouping
#
# services/research_compute.py (puur, bij het lezen)
#   def groups_out(snapshot, edits) -> list[ResearchGroupOut]
#   def kpis(groups) -> Kpis
