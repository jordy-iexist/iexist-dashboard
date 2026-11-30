"""Contract van het scherm Zoekwoorden › Zoekwoorddetail (één zoekwoord van één klant).

Eén bestand voor de ophaler (`services/detail_collect.py`), de rekenregels
(`services/detail_compute.py`), Claude (`services/detail_ai.py`), de worker
(`worker/keyword_detail.py`), de mapper en de router (`detail_router.py`):
1. Literal-types en constanten.
2. De vorm van de JSON-kolom `data` van `customer_keyword_details` (`KeywordDetailData`).
3. Het antwoord van `/api/keywords/customers/{cid}/keyword-details` (`KeywordDetailOverview`)
   en van `/recent` (`RecentKeywordDetails`).

Conventies zoals in `opportunity_schemas.py`: zoekwoorden worden vergeleken met
`rankings.keyword_key`, tijdstippen zijn UTC, CPC in euro en Ahrefs-verbruik in units. Alle
getallen mogen None zijn (onbekend of overgeslagen).
"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.features.keywords.opportunity_schemas import BriefEstimate, BriefRef

# --- Statussen en constanten -----------------------------------------------------------------

# idle = nog nooit opgehaald. pending (router) → collecting (Ahrefs) → crawling (woorden tellen)
# → advising (Claude) → completed of failed. Bij failed blijft `data` van de vorige run staan.
DetailStatus = Literal["idle", "pending", "collecting", "crawling", "advising", "completed", "failed"]
ACTIVE_DETAIL_STATUSES: frozenset[str] = frozenset({"pending", "collecting", "crawling", "advising"})

Intent = Literal["informational", "commercial", "transactional", "navigational", "local"]
# Volgorde waarin de hoofdintentie wordt gekozen als Ahrefs er meer dan één geeft.
INTENT_PRIORITY: tuple[str, ...] = ("transactional", "commercial", "local", "informational", "navigational")

DetailPageType = Literal["gids", "dienst", "product", "categorie", "blog", "vergelijker", "homepage", "overig"]

# Maandhistorie: 24 maanden (oud → nieuw), vergelijking laatste 12 tegen de 12 daarvoor.
HISTORY_MONTHS = 24
# Piekmaand: minstens zoveel keer het gemiddelde; hooguit `MAX_PEAK_MONTHS`; publiceren
# `PUBLISH_LEAD_MONTHS` maanden vóór de vroegste piek.
PEAK_FACTOR = 1.2
MAX_PEAK_MONTHS = 2
PUBLISH_LEAD_MONTHS = 2

# De top 10 en de SERP-aanvraag (zie `client.organic_rows`: features tellen mee in `position`).
TOP_N = 10
# Aantal topresultaten waartegen de bronnen van de AI Overview worden vergeleken.
AI_TOP_N = 5
# CPC-label: zoveel advertenties bovenaan of meer = "veel adverteerders".
MANY_ADS = 3

RECENT_LIMIT = 20
MAX_KEYWORD_CHARS = 200

# Ahrefs-units (volgens de unit-tabellen van de spec; minimaal 50 per aanvraag).
# overview: keyword 1 + volume 10 + difficulty 10 + cpc 1 + traffic_potential 10 + parent_topic 1
#   + intents 10 + serp_features 1 = 44, plus 2 per maand historie (48).
UNITS_OVERVIEW = 44 + 2 * HISTORY_MONTHS
# serp-overview met `KEYWORD_DETAIL_SERP_FIELDS`: tien velden van 1, refdomains 5, traffic 10.
UNITS_PER_SERP_ROW = 25
# Verwacht aantal rijen bij top_positions = TOP_N + SERP_EXTRA_POSITIONS (organisch, sitelinks,
# features, advertenties). Ruim geschat: past dit niet meer, dan wordt de SERP overgeslagen.
SERP_ROWS_ESTIMATE = 30


# --- data: het resultaat ---------------------------------------------------------------------


class Metrics(BaseModel):
    volume: int | None = None
    volume_yoy_pct: float | None = None  # som laatste 12 mnd vs de 12 daarvoor, in %
    kd: int | None = None
    kd_label: str | None = None  # "heel makkelijk" | "makkelijk" | "gemiddeld" | "moeilijk" | "zeer moeilijk"
    traffic_potential: int | None = None
    parent_topic: str | None = None
    cpc_eur: float | None = None
    ads_top: int | None = None
    cpc_label: str | None = None  # "veel adverteerders" | "enkele adverteerders" | "geen advertenties"


class HistoryPoint(BaseModel):
    month: str  # "2025-01"
    volume: int | None = None


class Season(BaseModel):
    peak_months: list[int] = Field(default_factory=list)  # 1-12
    publish_by_month: int | None = None  # 1-12


class IntentInfo(BaseModel):
    primary: Intent | None = None
    all: list[str] = Field(default_factory=list)
    nuance: str | None = None  # Claude


class AiOverviewSourceRef(BaseModel):
    domain: str
    url: str


class SerpInfo(BaseModel):
    date: str | None = None
    ai_overview: bool = False
    ai_overview_sources: list[AiOverviewSourceRef] = Field(default_factory=list)
    ai_overview_cites_top5: int = 0
    own_cited: bool = False
    paa_questions: list[str] = Field(default_factory=list)
    ads_top: int = 0
    local_pack: bool = False


class TopResult(BaseModel):
    position: int
    url: str
    domain: str
    title: str | None = None
    domain_rating: float | None = None
    url_rating: float | None = None
    refdomains: int | None = None
    words: int | None = None  # zelf geteld; None als ophalen mislukte
    page_type: DetailPageType | None = None
    traffic: int | None = None
    is_own: bool = False
    is_aggregator: bool = False


class Median(BaseModel):
    """Medianen over de top 10 zonder eigen site en zonder vergelijkingssites."""

    domain_rating: float | None = None
    url_rating: float | None = None
    refdomains: float | None = None
    words: float | None = None
    count: int = 0


class ExistingPage(BaseModel):
    url: str
    position: int | None = None


class InternalLink(BaseModel):
    url: str
    title: str | None = None


class Feasibility(BaseModel):
    customer_dr: int | None = None
    median_dr: float | None = None
    dr_verdict: str | None = None  # Claude
    existing_page: ExistingPage | None = None
    internal_links: list[InternalLink] = Field(default_factory=list)  # Claude, alleen sitemap-URL's


class AiAdvice(BaseModel):
    geo_opportunity: str | None = None
    advice: list[str] = Field(default_factory=list)
    error: str | None = None


class KeywordDetailData(BaseModel):
    metrics: Metrics = Field(default_factory=Metrics)
    history: list[HistoryPoint] = Field(default_factory=list)
    season: Season = Field(default_factory=Season)
    intent: IntentInfo = Field(default_factory=IntentInfo)
    serp: SerpInfo = Field(default_factory=SerpInfo)
    top10: list[TopResult] = Field(default_factory=list)
    median: Median = Field(default_factory=Median)
    feasibility: Feasibility = Field(default_factory=Feasibility)
    ai: AiAdvice = Field(default_factory=AiAdvice)
    # Overgeslagen stappen (unit-plafond of Ahrefs-fout); extra t.o.v. het contract.
    warnings: list[str] = Field(default_factory=list)


# --- API -------------------------------------------------------------------------------------


class StartKeywordDetail(BaseModel):
    keyword: str = ""


class KeywordDetailOverview(BaseModel):
    """Antwoord van GET en POST start; zonder rij `status: "idle"` en `data: null`."""

    status: DetailStatus
    keyword: str
    keyword_key: str
    country: str
    error: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    ahrefs_units: int | None = None
    customer_name: str
    customer_domain: str | None = None
    opportunity_rank: int | None = None
    brief: BriefRef | None = None
    brief_estimate: BriefEstimate | None = None
    ai_configured: bool = False
    data: KeywordDetailData | None = None


class RecentKeywordDetail(BaseModel):
    keyword: str
    keyword_key: str
    status: DetailStatus
    completed_at: datetime | None = None
    volume: int | None = None
    kd: int | None = None


class RecentKeywordDetails(BaseModel):
    items: list[RecentKeywordDetail] = Field(default_factory=list)
