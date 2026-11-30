"""Contract van het scherm Zoekwoorden › Themakaart (per klant).

In welke thema's halen de klant en de vijf concurrenten uit Zoekwoorden › Concurrenten hun
verkeer, waar is de klant te dun of heeft hij een gat, welke thema's komen bij concurrenten samen
voor en welke uitbreiding levert het meest op.

Eén bestand voor de ophaler (`services/theme_collect.py`), Claude (`services/theme_ai.py`), de
rekenregels (`services/theme_compute.py`), de worker (`worker/theme_map.py`), de mapper en de
router (`theme_router.py`):
1. Literal-types en constanten (de drempels staan hier, zodat ze na de eerste echte runs bij te
   stellen zijn).
2. De tussenvormen (`ThemeKeyword`, `ThemeDef`, `ThemeGrouping`).
3. De vorm van de JSON-kolom `data` van `customer_keyword_theme_maps` (`ThemeMapSnapshot`).
4. Het antwoord van `/api/keywords/customers/{cid}/theme-map` (`ThemeMapOverview`).

Merkzoekwoorden (`is_branded` volgens Ahrefs) tellen nergens mee: niet in de verdeling, de diepte
of de indeling door Claude; ze worden alleen geteld in `sample.branded_excluded`.
"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

# --- Statussen en constanten -----------------------------------------------------------------

# idle = nog nooit gestart (alleen in het antwoord, nooit in de tabel). pending (router) →
# collecting (Ahrefs) → grouping (Claude en de berekening) → completed of failed. Bij failed blijft
# `data` van de vorige geslaagde run staan.
ThemeMapStatus = Literal["idle", "pending", "collecting", "grouping", "completed", "failed"]
ACTIVE_THEME_MAP_STATUSES: frozenset[str] = frozenset({"pending", "collecting", "grouping"})

ThemeMapBlockedReason = Literal["ahrefs_not_configured", "no_scan", "too_few_competitors"]

ThemeStatus = Literal["sterk", "te_dun", "gap", "geen_dienst", "opkomend"]
# Statussen die een kandidaat voor het uitbreidingsvoorstel zijn.
EXPANSION_STATUSES: frozenset[str] = frozenset({"te_dun", "gap", "opkomend", "geen_dienst"})

# Ahrefs: per domein de zoekwoorden met het meeste verkeer (standaardvolgorde, geen order_by).
KEYWORDS_PER_DOMAIN = 150
# organic-keywords met `THEME_KEYWORD_FIELDS` (keyword, best_position, best_position_url,
# sum_traffic, is_branded): 14 units per rij, gemeten op het testdomein (2026-11-30); minimaal 50
# per aanvraag (`UNITS_MIN_PER_REQUEST`).
UNITS_PER_THEME_ROW = 14

# Een pagina en een zoekwoord tellen voor de diepte als de positie ≤ 10 is.
TOP_POSITION = 10

# Sterk in een thema: alle drie de drempels.
STRONG_MIN_PAGES = 5
STRONG_MIN_KEYWORDS = 10
STRONG_MIN_SHARE_PCT = 10.0

# Status: opkomend als hoogstens zoveel concurrenten sterk zijn; te dun als de klant minstens
# zoveel pagina's heeft; een thema-gap (KPI) bij minstens zoveel sterke concurrenten.
EMERGING_MAX_STRONG = 1
THIN_MIN_PAGES = 3
GAP_MIN_STRONG = 2

# Themaverdeling: de zes grootste thema's (over alle domeinen) krijgen een kleur 0..5.
COLORED_THEMES = 6

# Aangrenzende thema's: hoogstens zoveel paren, elk met minstens één concurrent sterk in beide.
MAX_ADJACENT = 4
ADJACENT_MIN_BOTH = 1
# "Grenst aan een sterk thema van de klant": een paar met minstens zoveel concurrenten sterk in beide.
BORDER_MIN_BOTH = 2

# Uitbreidingsvoorstel: hoogstens zoveel voorstellen; score = 40 × dienst + 30 × grenst + 30 ×
# waarde. Zonder diensten in het profiel vervalt de dienst en tellen grenst en waarde elk 50.
MAX_EXPANSION = 4
SCORE_SERVICE = 40
SCORE_ADJACENT = 30
SCORE_VALUE = 30

# Claude: 6–12 thema's; hoogstens zoveel zoekwoorden (meeste verkeer eerst), de rest is Overig.
MIN_THEMES = 6
MAX_THEMES = 12
AI_MAX_KEYWORDS = 600


# --- tussenvormen ----------------------------------------------------------------------------


class ThemeKeyword(BaseModel):
    """Eén zoekwoord van één domein uit organic-keywords, omgezet."""

    keyword: str
    key: str  # `rankings.keyword_key`
    position: int | None = None
    url: str | None = None
    traffic: int = 0
    branded: bool = False


class ThemeDef(BaseModel):
    """Een thema uit de indeling (Claude of de terugval)."""

    id: str
    name: str
    service: str | None = None  # dienstnaam uit het profiel, None = geen


class ThemeGrouping(BaseModel):
    themes: list[ThemeDef] = Field(default_factory=list)
    assignment: dict[str, str] = Field(default_factory=dict)  # keyword_key → theme id; ontbreekt = Overig


# --- data: het resultaat ---------------------------------------------------------------------


class Theme(BaseModel):
    id: str
    name: str
    service: str | None = None
    color_index: int | None = None  # 0..5 voor de zes grootste, None = valt onder Overig


class Segment(BaseModel):
    theme_id: str | None = None  # None = Overig
    share_pct: int = 0


class DomainDistribution(BaseModel):
    domain: str
    is_customer: bool = False
    total_traffic: int = 0
    segments: list[Segment] = Field(default_factory=list)


class Deepest(BaseModel):
    domain: str
    pages: int


class ThemeDetail(BaseModel):
    theme_id: str
    name: str
    service: str | None = None
    customer_pages: int = 0
    customer_keywords: int = 0
    strong_competitors: int = 0
    competitor_count: int = 0
    deepest: Deepest | None = None
    status: ThemeStatus


class ThemeKpis(BaseModel):
    customer_themes: int = 0
    customer_strong: int = 0
    competitor_themes: int = 0
    gaps: int = 0
    fitting_expansions: int = 0


class AdjacentPair(BaseModel):
    a_theme_id: str
    a_name: str
    b_theme_id: str
    b_name: str
    both: int
    strong_in_a: int
    total: int


class ExpansionItem(BaseModel):
    theme_id: str
    name: str
    pages_suggested: int = 1
    has_service: bool | None = None
    adjacent: bool = False
    value_level: Literal[1, 2, 3] = 1
    score: int = 0
    status: ThemeStatus


class Sample(BaseModel):
    keywords_per_domain: int = KEYWORDS_PER_DOMAIN
    branded_excluded: int = 0
    ai_used: bool = False


class ThemeMapSnapshot(BaseModel):
    customer_domain: str
    competitors: list[str] = Field(default_factory=list)
    has_profile_services: bool = False
    themes: list[Theme] = Field(default_factory=list)  # totaal verkeer aflopend
    distribution: list[DomainDistribution] = Field(default_factory=list)  # klant eerst, dan scanvolgorde
    details: list[ThemeDetail] = Field(default_factory=list)  # volgorde van `themes`
    kpis: ThemeKpis = Field(default_factory=ThemeKpis)
    adjacent: list[AdjacentPair] = Field(default_factory=list)
    expansion: list[ExpansionItem] = Field(default_factory=list)  # score aflopend
    expansion_note: str | None = None
    sample: Sample = Field(default_factory=Sample)


# --- API: /api/keywords/customers/{cid}/theme-map --------------------------------------------


class Blocked(BaseModel):
    reason: ThemeMapBlockedReason
    message: str


class ThemeMapOverview(BaseModel):
    """Antwoord van GET en POST start."""

    customer_id: str
    domain: str
    status: ThemeMapStatus
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    ahrefs_units: int | None = None
    unit_estimate: int = 0
    blocked: Blocked | None = None
    stale: bool = False
    has_profile_services: bool = False
    competitors: list[str] = Field(default_factory=list)
    snapshot: ThemeMapSnapshot | None = None


# --- Afgesproken functies per module ---------------------------------------------------------
#
# services/theme_collect.py (ophalen; elke Ahrefs-aanroep loopt via `collect.UnitBudget`)
#   def keyword_rows(rows) -> list[ThemeKeyword]
#   def collect_domain(domain, *, country, budget) -> list[ThemeKeyword] | None
#
# services/theme_ai.py (Claude; gooit `AnthropicServiceError`)
#   def group_themes(keywords, *, services, company_type, service_area) -> (ThemeGrouping, usage, model)
#   def fallback_themes(keywords, *, services) -> ThemeGrouping
#   def write_expansion_note(...) -> (str | None, usage, model)
#   def fallback_note(...) -> str | None
#
# services/theme_compute.py (puur)
#   def build_snapshot(...) -> ThemeMapSnapshot (zonder expansion_note)
