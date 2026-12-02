"""Contract van het scherm Zoekwoorden › Content gap (per klant).

Een content gap: zoekwoorden waarop minstens `MIN_COMPETITORS` van de vijf concurrenten uit de
concurrentenscan (`Snapshot.competitors` met `in_top5`) in de Google top 10 staan en de klant
niet. Claude beoordeelt de kandidaten vóór het uitwerken (`services/gap_ai.py`): wat duidelijk
niet relevant is wordt uitgesloten met een vaste reden (`GapExcludeReason`) en de rest wordt
ingedeeld in onderwerpen, gekoppeld aan de diensten uit het klantprofiel. Zo gaan de Ahrefs-units
alleen naar relevante zoekwoorden. De specialist kan een uitsluiting terugdraaien (`overrides`)
en een selectie voor Zoekwoordkansen opslaan (`selection`); beide staan in eigen kolommen van
`customer_keyword_gaps` en blijven staan bij een nieuwe run.

Eén bestand voor de ophaler (`services/gap_collect.py`), de rekenregels
(`services/gap_compute.py`), de worker (`worker/gap.py`) en de router (`gap_router.py`):
1. Literal-types en constanten.
2. De tussenvormen (`GapCandidate`, `PositionCheck`, `GapGrouping`).
3. De vorm van de JSON-kolom `data` van `customer_keyword_gaps` (`GapSnapshot`). Schrijven:
   `GapSnapshot(...).model_dump(mode="json")`; lezen: `GapSnapshot.model_validate(waarde)`.
4. Het antwoord van `/api/keywords/customers/{cid}/content-gap` (`ContentGapOverview`) en de
   bodies van PATCH `.../keywords` en PUT `.../selection`.

Conventies zoals in `features/keywords/schemas.py`: een domein is een kale host zonder `www.`,
zoekwoorden worden vergeleken met `rankings.keyword_key` (de getoonde tekst is de eerste
schrijfwijze die binnenkwam), tijdstippen zijn UTC en Ahrefs-verbruik is in units.
"""
from datetime import datetime
from typing import Literal, get_args

from pydantic import BaseModel, Field

from app.features.competitor_analysis.services.estimate import AHREFS_UNITS_PER_KEYWORD

# --- Statussen en constanten -----------------------------------------------------------------

# idle = nog nooit gestart. pending (router) → collecting (lijsten, kandidaten) → filtering
# (Claude: relevantie en onderwerpen; overgeslagen zonder Claude) → enriching (posities, volume,
# KD, intentie) → completed of failed. Bij failed blijft `data` staan. Zonder Claude lopen de
# posities nog onder collecting.
GapStatus = Literal["idle", "pending", "collecting", "filtering", "enriching", "completed", "failed"]
ACTIVE_GAP_STATUSES: frozenset[str] = frozenset({"pending", "collecting", "filtering", "enriching"})

# Waarom Claude een zoekwoord uitsluit (vaste lijst; labels in `gap_mappers.EXCLUDE_LABELS`).
GapExcludeReason = Literal["vacatures", "zelf_doen", "gratis", "merknaam_concurrent", "ander_land_taal",
                           "geen_dienst"]
EXCLUDE_REASONS: tuple[str, ...] = get_args(GapExcludeReason)

# Hoeveel kandidaten Claude hoogstens beoordeelt (in de volgorde van `gap_compute.candidates`);
# de rest is niet beoordeeld en telt als relevant, zonder onderwerp.
GAP_AI_MAX_KEYWORDS = 600
MIN_TOPICS = 5
MAX_TOPICS = 12
# Relevante zoekwoorden zonder onderwerp staan in het overzicht onder dit onderwerp.
OTHER_TOPIC_ID = "overig"
OTHER_TOPIC_NAME = "Overig"

# Waarom starten niet kan (POST start geeft dan 400). Volgorde van controleren: Ahrefs niet
# ingesteld → geen voltooide concurrentenscan voor het huidige klantdomein → minder dan
# `MIN_COMPETITORS` concurrenten met `in_top5`.
GapBlockedReason = Literal["no_scan", "too_few_competitors", "ahrefs_not_configured"]

# Een zoekwoord is een gap als minstens zoveel concurrenten in de top 10 staan.
MIN_COMPETITORS = 2
TOP10 = 10

# Units per uitgewerkt zoekwoord: volume, KD en intentie 31 (gemeten, zie
# competitor_analysis/services/estimate.py) plus de posities bij vijf concurrenten en de klant,
# geschat op 8 (2 units per teruggegeven rij, circa vier rijen per zoekwoord; op het gratis
# testdomein ahrefs.com niet per rij te meten, zie de Ahrefs-client).
UNITS_PER_GAP_KEYWORD_FACTS = AHREFS_UNITS_PER_KEYWORD
UNITS_PER_GAP_KEYWORD_POSITIONS = 8
UNITS_PER_GAP_KEYWORD = UNITS_PER_GAP_KEYWORD_FACTS + UNITS_PER_GAP_KEYWORD_POSITIONS  # 39

# --- tussenvormen ----------------------------------------------------------------------------


class GapCandidate(BaseModel):
    """Gap-kandidaat na stap 2: in minstens twee lijsten van de vijf, niet in die van de klant.

    `domains` zijn de concurrenten in wier top 10-lijst het zoekwoord staat (in kolomvolgorde);
    `first_index` is de vroegste plek in die lijsten (de lijsten staan op verkeer aflopend).
    """

    keyword: str
    key: str
    domains: list[str] = Field(default_factory=list)
    first_index: int = 0


class PositionCheck(BaseModel):
    """Navraag van posities bij één domein (stap 4).

    `checked`: sleutels die echt zijn nagevraagd (een overgeslagen deel ontbreekt).
    `positions`: beste positie per sleutel; wat niet terugkwam rankt niet (binnen de grens).
    """

    checked: set[str] = Field(default_factory=set)
    positions: dict[str, int] = Field(default_factory=dict)


class GapTopic(BaseModel):
    """Een onderwerp van Claude. `service` is de dienstnaam uit het profiel (None = geen)."""

    id: str
    name: str
    service: str | None = None


class GapGrouping(BaseModel):
    """Uitkomst van `gap_ai.filter_and_group`, na de controle in code.

    `assignment`: keyword_key → onderwerp-id van de relevante zoekwoorden (ontbreekt = geen
    onderwerp). `exclusions`: keyword_key → reden. Een beoordeeld zoekwoord dat in geen van
    beide staat is relevant zonder onderwerp.
    """

    topics: list[GapTopic] = Field(default_factory=list)
    assignment: dict[str, str] = Field(default_factory=dict)
    exclusions: dict[str, GapExcludeReason] = Field(default_factory=dict)
    note: str | None = None


# --- data: het resultaat ---------------------------------------------------------------------


class GapKeyword(BaseModel):
    keyword: str
    # keyword_key; leeg in resultaten van vóór het AI-filter (de mapper vult hem dan aan).
    key: str = ""
    topic_id: str | None = None  # id uit `GapSnapshot.topics`; None = geen onderwerp (Overig)
    volume: int | None = None
    kd: int | None = None
    # Ahrefs-namen: commercial, informational, local, transactional, navigational, branded.
    intents: list[str] = Field(default_factory=list)
    competitors_count: int = 0  # hoeveel van de concurrenten in de top 10 staan
    positions: dict[str, int | None] = Field(default_factory=dict)  # één sleutel per concurrent
    own_position: int | None = None  # positie van de klant buiten de top 10, anders None


class GapRest(BaseModel):
    """Een kandidaat die niet (als relevant) is uitgewerkt.

    `reason` None: relevant, maar niet uitgewerkt (budget op of niet door Claude beoordeeld).
    Met `reason`: door Claude uitgesloten. Een uitgesloten zoekwoord dat bij de run al was
    teruggezet (`overrides`) en is uitgewerkt, staat óók in `GapSnapshot.keywords`; zo weet het
    overzicht de reden nog.
    """

    keyword: str
    key: str = ""
    competitors_count: int = 0
    topic_id: str | None = None
    reason: GapExcludeReason | None = None


class GapSnapshot(BaseModel):
    """Alles met een standaardwaarde, zodat resultaten van vóór het AI-filter blijven laden
    (`ai_applied` False, geen onderwerpen en geen `others`)."""

    customer_domain: str
    competitors: list[str] = Field(default_factory=list)  # kolomvolgorde
    # Alle gap-kandidaten (ook de niet-uitgewerkte en de uitgesloten), min wat na de navraag
    # afvalt (klant toch in de top 10, of te weinig concurrenten).
    found: int = 0
    # De uitgewerkte relevante zoekwoorden; volume aflopend, onbekend achteraan.
    keywords: list[GapKeyword] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    ai_applied: bool = False  # Claude heeft de kandidaten beoordeeld en ingedeeld
    topics: list[GapTopic] = Field(default_factory=list)
    others: list[GapRest] = Field(default_factory=list)  # in de volgorde van de kandidaten
    note: str | None = None  # "Let op" van Claude over een twijfelachtige uitsluiting


# --- API: /api/keywords/customers/{cid}/content-gap ------------------------------------------


class GapKeywordRow(GapKeyword):
    """Een zoekwoord in de tabel. `restored`: door Claude uitgesloten en door de specialist weer
    meegeteld; zonder uitwerking zijn volume en KD None en alle posities None."""

    restored: bool = False


class GapTopicStat(BaseModel):
    """Een onderwerp met het aantal relevante zoekwoorden (uitgewerkt, niet uitgewerkt en weer
    meegeteld) en de som van de bekende volumes."""

    id: str
    name: str
    service: str | None = None
    count: int = 0
    volume: int = 0


class GapExcludedKeyword(BaseModel):
    keyword: str
    key: str
    competitors_count: int = 0


class GapExclusion(BaseModel):
    """De huidig uitgesloten zoekwoorden met één reden; `example` is het eerste zoekwoord."""

    reason: GapExcludeReason
    label: str
    example: str | None = None
    count: int = 0
    keywords: list[GapExcludedKeyword] = Field(default_factory=list)


class GapRestored(BaseModel):
    """Door Claude uitgesloten, door de specialist weer meegeteld."""

    keyword: str
    key: str
    competitors_count: int = 0
    reason: GapExcludeReason
    label: str


class ContentGapOverview(BaseModel):
    """Antwoord van GET, POST start, PATCH keywords en PUT selection. Zonder resultaat zijn de
    lijsten leeg en de tellers 0.

    `relevant` = `found` − `excluded_count` (weer meegeteld telt als relevant). `topics` is leeg
    als `ai_applied` False is; relevante zoekwoorden zonder onderwerp staan onder "Overig"
    (altijd als laatste). `keywords` zijn de uitgewerkte relevante plus de weer meegetelde.
    `selection`: keyword-keys voor Zoekwoordkansen, alleen die nog in `keywords` staan.
    """

    status: GapStatus
    error: str | None = None  # foutmelding van de laatste mislukte run
    blocked: GapBlockedReason | None = None
    has_result: bool = False  # er is een opgeslagen resultaat (ook tijdens of na een mislukte run)
    customer_domain: str = ""
    # Van het resultaat; zonder resultaat de huidige vijf uit de concurrentenscan.
    competitors: list[str] = Field(default_factory=list)
    found: int = 0
    keywords: list[GapKeywordRow] = Field(default_factory=list)
    ai_applied: bool = False
    relevant: int = 0
    excluded_count: int = 0
    topics: list[GapTopicStat] = Field(default_factory=list)  # volume aflopend, Overig laatst
    exclusions: list[GapExclusion] = Field(default_factory=list)  # aantal aflopend
    restored: list[GapRestored] = Field(default_factory=list)
    note: str | None = None
    selection: list[str] = Field(default_factory=list)
    units: int = 0  # Ahrefs-units van de laatste run
    max_units: int = 0
    started_at: datetime | None = None
    completed_at: datetime | None = None
    stale: bool = False  # de concurrentenscan is na deze content gap vernieuwd
    warnings: list[str] = Field(default_factory=list)


class GapKeywordChoice(BaseModel):
    """Body van PATCH `.../content-gap/keywords`: een uitgesloten zoekwoord weer meetellen
    (`included` true) of terugzetten naar uitgesloten (false)."""

    key: str
    included: bool


class GapSelectionIn(BaseModel):
    """Body van PUT `.../content-gap/selection`; een lege lijst wist de selectie."""

    keys: list[str] = Field(default_factory=list)


# --- Afgesproken functies per module ---------------------------------------------------------
#
# services/gap_collect.py (ophalen; elke Ahrefs-aanroep loopt via `collect.UnitBudget`)
#   def collect_lists(raw: Raw, *, customer_domain: str, competitors: list[str], country: str,
#                     budget: UnitBudget) -> dict[str, list[str]]
#       Stap 1: top 10-lijsten van klant + concurrenten uit `raw.top10`, ontbrekende ophalen.
#   def collect_positions(domain: str, keywords: list[str], *, country: str,
#                         max_position: int | None, budget: UnitBudget) -> PositionCheck
#       Stap 4 voor één domein, in delen van `collect.CHECK_CHUNK`.
#   def collect_facts(keywords: list[str], *, country: str,
#                     budget: UnitBudget) -> dict[str, KeywordFacts]
#       Stap 5: volume, KD en intentie; past het niet, dan zoveel als het budget toelaat.
#   Een Ahrefs-fout met een code uit `FATAL_CODES` wordt doorgegooid (run `failed`); andere
#   fouten slaan alleen die stap over en komen in `budget.skipped`.
#
# services/gap_ai.py (één Claude-aanroep; gooit AnthropicServiceError)
#   def filter_and_group(candidates: list[GapCandidate], *, services: list[str], company_type: str,
#                        service_area: str) -> tuple[GapGrouping, dict, str | None]
#
# services/gap_compute.py (puur, geen I/O)
#   def max_keywords(units: int) -> int
#   def candidates(lists: dict[str, list[str]], *, customer_domain: str,
#                  competitors: list[str]) -> list[GapCandidate]
#   def relevant_order(items: list[GapCandidate], judged: dict[str, bool] | None,
#                      overrides: set[str]) -> list[GapCandidate]
#   def build_snapshot(items: list[GapCandidate], *, limit: int, customer_domain: str,
#                      competitors: list[str], checks: dict[str, PositionCheck],
#                      facts: dict[str, KeywordFacts], warnings: list[str],
#                      relevant: list[GapCandidate] | None = None,
#                      grouping: GapGrouping | None = None) -> GapSnapshot
