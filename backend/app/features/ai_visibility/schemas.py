"""Contract van het scherm AI-zichtbaarheid (Vindbaarheid › AI-zichtbaarheid, per klant).

Eén-op-één met de types in `frontend/src/lib/ai-visibility.ts`. Percentages zijn getallen
0–100 met één decimaal; datums ISO-8601 in UTC. De kolom `data` van `customer_ai_visibility`
heeft de vorm van `AiVisibilityData` (uit `services/compute.build_data`), `answers` per prompt
die van `PromptDetail` en `suggestions` die van `PromptSuggestions`.
"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

# none = nog nooit vernieuwd (geen rij, of alleen een promptvoorstel). pending (router) →
# running (worker) → completed of failed. Bij failed blijft `data` van de vorige geslaagde run staan.
AiVisibilityStatus = Literal["none", "pending", "running", "completed", "failed"]
ACTIVE_STATUSES: frozenset[str] = frozenset({"pending", "running"})

AiVisibilityState = Literal["ok", "not_configured", "not_tracked", "error"]
BadgeKind = Literal["mentioned", "cited", "not_mentioned"]
LinkKind = Literal["link", "citation"]
Sentiment = Literal["positief", "neutraal", "negatief"]
# Stand van de Claude-analyse bij de laatste run: ok, partial (een deel van de prompts mislukt) of
# unavailable (Claude niet gekoppeld of alles mislukt; de vorige analyse blijft gebruikt waar die klopt).
AnalysisState = Literal["ok", "partial", "unavailable"]
PositionSource = Literal["analysis", "prt"]
# Soort van een adviespunt: de soorten van de werkvoorraad die hier passen (eigen site, vermeldingen
# elders, techniek); de kaart krijgt dezelfde soort.
AdviceKind = Literal["content", "links", "techniek"]
# ok = advies bij deze meting (nieuw of ongewijzigd overgenomen); unavailable = niet bijgewerkt
# (Claude niet gekoppeld, fout of te weinig tijd), het vorige advies blijft staan als dat er is.
AdviceState = Literal["ok", "unavailable"]


class Quota(BaseModel):
    package_quota: int = 0
    active_terms: int = 0
    remaining_terms: int = 0


class PlatformRef(BaseModel):
    key: str
    label: str


class DomainShare(BaseModel):
    domain: str
    value: float  # aandeel 0–100


class ShareOfVoice(BaseModel):
    value: float | None = None  # None = geen geciteerde links
    best_competitor: DomainShare | None = None


class CountKpi(BaseModel):
    count: int = 0
    total: int = 0  # prompts × gevolgde platforms
    delta_month: int | None = None  # nu − een maand geleden


class AvgPosition(BaseModel):
    value: float | None = None
    # analysis = positie tussen de merken volgens Claude; prt = mention-rank van PRT (zonder analyse).
    source: PositionSource | None = None


class SentimentKpi(BaseModel):
    """Hoe AI over de klant schrijft, over de cellen waarin de klant volgens de analyse genoemd is."""

    value: float | None = None  # aandeel positief 0–100
    label: Sentiment | None = None  # het vaakste sentiment
    count: int = 0  # cellen met een sentiment


class Kpis(BaseModel):
    share_of_voice: ShareOfVoice
    mentioned: CountKpi
    cited: CountKpi
    avg_position: AvgPosition
    sentiment: SentimentKpi | None = None  # None = geen analyse of de klant wordt niet genoemd


class DomainCount(BaseModel):
    domain: str
    count: int  # in hoeveel prompts geciteerd


class PlatformRow(BaseModel):
    key: str
    label: str
    mentioned: int = 0
    cited: int = 0
    total: int = 0  # gevolgde prompts op dit platform
    top_competitor: DomainCount | None = None
    trend_week: int | None = None  # genoemd nu − genoemd een week geleden


class Badge(BaseModel):
    kind: BadgeKind
    rank: int | None = None  # beste mention-rank


class PromptPlatform(BaseModel):
    key: str
    tracked: bool = False
    mentioned: bool = False
    cited: bool = False
    rank: int | None = None


class PromptRow(BaseModel):
    prompt_id: int
    prompt: str
    location: str | None = None
    lang: str | None = None
    badge: Badge
    summary: str = ""
    platforms: list[PromptPlatform] = Field(default_factory=list)


class SourceRow(BaseModel):
    """Eén rij van "Bronnen die AI het vaakst citeert"."""

    domain: str
    share: float = 0  # aandeel 0–100 van alle citaties (zoals share of voice)
    prompts: int = 0  # in hoeveel prompts geciteerd
    is_own: bool = False


class DailyPoint(BaseModel):
    date: str  # YYYY-MM-DD (Europe/Amsterdam)
    value: float  # gemiddeld genoemd-% over de prompts op die dag


class MentionedWeek(BaseModel):
    """Tab "Genoemd": het weekgemiddelde van de dagreeks met de band ± de meetmarge."""

    week: str  # ISO-week, "2026-W49"
    label: str  # "wk 49"
    days: int = 0  # gemeten dagen in die week
    value: float
    low: float | None = None  # None = nog geen meetmarge (minder dan 14 dagen)
    high: float | None = None


class SovLine(BaseModel):
    """Een lijn in de tab "Share of voice": de klant of een van de sterkste concurrenten."""

    domain: str
    is_own: bool = False
    latest: float | None = None  # aandeel in de laatste meting


class SovWeek(BaseModel):
    week: str  # ISO-week
    label: str  # "wk 49"
    date: str  # dag van de laatste meting in die week
    values: list[float | None] = Field(default_factory=list)  # per lijn in `sov_lines`; None = onbekend


class Timeline(BaseModel):
    mentioned_weeks: list[MentionedWeek] = Field(default_factory=list)
    sov_lines: list[SovLine] = Field(default_factory=list)
    sov_weeks: list[SovWeek] = Field(default_factory=list)


class ReliabilitySample(BaseModel):
    prompts: int = 0
    platforms: int = 0
    cells: int = 0  # gevolgde combinaties prompt × platform
    per_week: int = 0  # cells × 7 (PRT meet dagelijks)


class Reliability(BaseModel):
    days: int = 0  # dagen in de dagreeks
    sample: ReliabilitySample
    margin: float  # 95%-marge van een weekgemiddelde, in procentpunten genoemd
    settings: str | None = None  # "Nederland · Nederlands"
    reading: str = ""  # de leeszin voor "Hoe lees je dit?"


class CompetitorRow(BaseModel):
    """Eén rij van "Concurrenten volgens AI" (uit de Claude-analyse); de klant zelf is `is_own`."""

    name: str
    domain: str | None = None
    is_own: bool = False
    mentioned: int = 0  # geanalyseerde cellen waarin het merk genoemd wordt
    mentioned_pct: float | None = None  # mentioned / geanalyseerde cellen, 0–100
    avg_position: float | None = None  # plek tussen de genoemde merken
    sentiment: Sentiment | None = None
    descriptions: list[str] = Field(default_factory=list)  # hoe AI het merk omschrijft (1–2)
    in_google_top10: bool | None = None  # None = onbekend (geen domein of geen concurrentenoverzicht)


class TopicRow(BaseModel):
    """Eén rij van "Per onderwerp"."""

    topic: str
    prompts: int = 0
    visibility: float | None = None  # % gevolgde cellen waarin de klant genoemd wordt (PRT)
    avg_position: float | None = None  # positie van de klant tussen de merken (analyse)
    sentiment: Sentiment | None = None  # vaakste sentiment over de klant
    strongest_brand: str | None = None  # vaakst genoemde merk (de klant telt mee)
    strongest_is_own: bool = False


class AdviceItem(BaseModel):
    """Eén adviespunt (Figma 11:1554)."""

    key: str  # hash van de genormaliseerde tekst (`advice.item_key`); sleutel in de kolom `tasks`
    text: str
    kind: AdviceKind = "content"
    # Alleen in de API (de mapper vult het uit `tasks`): de kaart op de werkvoorraad, als die nog bestaat.
    task_id: str | None = None


class Advice(BaseModel):
    items: list[AdviceItem] = Field(default_factory=list)
    generated_at: str | None = None
    model: str | None = None


class AiVisibilityData(BaseModel):
    state: AiVisibilityState
    message: str | None = None
    fetched_at: str
    url: str | None = None
    brand: str = ""
    own_domain: str = ""
    quota: Quota | None = None
    platforms_tracked: list[PlatformRef] = Field(default_factory=list)
    kpis: Kpis | None = None  # None als state != ok
    platforms: list[PlatformRow] = Field(default_factory=list)
    prompts: list[PromptRow] = Field(default_factory=list)
    # Sinds de tijdlijn; ontbreken in oudere opgeslagen data.
    sources: list[SourceRow] = Field(default_factory=list)
    daily: list[DailyPoint] = Field(default_factory=list)
    timeline: Timeline | None = None
    reliability: Reliability | None = None  # None = te weinig gegevens (zie reliability_message)
    reliability_message: str | None = None
    # Sinds de Claude-analyse; ontbreken in oudere opgeslagen data.
    competitors: list[CompetitorRow] = Field(default_factory=list)  # top 8 + de klant
    competitors_note: str | None = None  # de zin in het vak "Opvallend"
    topics: list[TopicRow] = Field(default_factory=list)
    analysis_state: AnalysisState | None = None  # None = (nog) geen analyse gedraaid
    analysis_message: str | None = None
    # Sinds het advies; ontbreken in oudere opgeslagen data.
    advice: Advice | None = None  # None = (nog) geen advies
    advice_state: AdviceState | None = None
    advice_message: str | None = None  # melding bij unavailable


class SuggestionItem(BaseModel):
    prompt: str
    topic: str
    reason: str | None = None


class SuggestionSources(BaseModel):
    keywords: int = 0
    queries: int = 0
    existing_prompts: int = 0


class PromptSuggestions(BaseModel):
    generated_at: str
    model: str | None = None
    items: list[SuggestionItem] = Field(default_factory=list)
    sources: SuggestionSources = Field(default_factory=SuggestionSources)


class AiVisibilityResponse(BaseModel):
    """Antwoord van GET, POST refresh en POST advice/tasks."""

    status: AiVisibilityStatus
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    updated_at: datetime | None = None
    data: AiVisibilityData | None = None
    suggestions: PromptSuggestions | None = None


class DetailLink(BaseModel):
    url: str
    title: str | None = None
    rank: int | None = None
    kind: LinkKind | None = None
    is_own: bool = False


class DetailPlatform(BaseModel):
    platform: str
    label: str
    tracked: bool = True
    mentioned: bool = False
    cited: bool = False
    rank: int | None = None  # mention-rank
    rank_yesterday: int | None = None
    rank_week_ago: int | None = None
    rank_month_ago: int | None = None
    # Of PRT toen gemeten heeft (anders werd de prompt toen nog niet gevolgd).
    measured_yesterday: bool = False
    measured_week_ago: bool = False
    measured_month_ago: bool = False
    # Uit de Claude-analyse van dit antwoord (leeg / None zonder analyse).
    analyzed: bool = False
    sentiment: Sentiment | None = None
    traits: list[str] = Field(default_factory=list)  # eigenschappen die AI de klant toeschrijft
    position: int | None = None  # plek van de klant tussen de genoemde merken
    brands_count: int | None = None  # aantal genoemde merken (voor "#1 van 3")
    answer_text: str | None = None
    mention_sentences: list[str] = Field(default_factory=list)
    links: list[DetailLink] = Field(default_factory=list)


class PromptDetail(BaseModel):
    prompt_id: int
    prompt: str
    fetched_at: str
    platforms: list[DetailPlatform] = Field(default_factory=list)  # DETAIL_ORDER, alleen gevolgde platforms
