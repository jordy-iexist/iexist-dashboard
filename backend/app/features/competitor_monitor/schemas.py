"""Contract van het scherm Monitoring (concurrentmonitoring, per klant).

Per klant een eigen lijst zoekwoorden (voorstel uit het zoekwoordonderzoek plus handmatig; los
van ProRankTracker) en een frequentie: wekelijks, maandelijks of uit. Een run haalt per zoekwoord
de top 10 op bij DataForSEO, haalt de pagina's van concurrenten op, vergelijkt ze met de vorige
snapshot en bewaart de wijzigingen (content, title/meta, nieuwe concurrent) met een AI-advies.

De frontend volgt dit bestand één-op-één in `frontend/src/lib/competitor-monitor.ts`.

Conventies:
- Posities zijn de plek tussen de gewone resultaten (`rank_group` van DataForSEO), 1–10.
  `customer_position` is `None` als de klant niet in de top 10 staat ("buiten top 10").
- Zoekwoorden worden vergeleken op `keyword_key`: casefold en witruimte samengevoegd.
- Impact en prioriteit gebruiken dezelfde woorden als de werkvoorraad: hoog, middel, laag.
- Bedragen van DataForSEO zijn in dollars.
- Foutmeldingen van de endpoints zijn platte Nederlandse zinnen in `detail`.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

# --- vaste waarden ---------------------------------------------------------------------------

# Voorstel uit het zoekwoordonderzoek bij de eerste keer aanzetten.
DEFAULT_KEYWORD_COUNT = 20
KEYWORD_MAX_CHARS = 200
TOP_N = 10
# Standaardwachtrij ($0,0006) met `resolve_poisoned_results` (+1 basisprijs).
COST_PER_SERP_USD = 0.0012
WEEKS_PER_MONTH = 4.33
# Hoeveel dagen terug de lijst met wijzigingen kijkt, per frequentie (bij "off": als wekelijks).
PERIOD_DAYS_WEEKLY = 7
PERIOD_DAYS_MONTHLY = 31
# Hooguit zoveel AI-adviezen per run (hoog en middel eerst).
MAX_ADVICE_PER_RUN = 30
# Hooguit zoveel verschilregels per wijziging in `ChangeDetail.lines`.
MAX_DIFF_LINES = 40

Frequency = Literal["weekly", "monthly", "off"]
KeywordSource = Literal["research", "manual"]
Priority = Literal["hoog", "middel", "laag"]
Impact = Literal["hoog", "middel", "laag"]
ChangeKind = Literal["content", "title_meta", "new_competitor"]
ChangeStatus = Literal["open", "prioritized", "ignored"]
# queued → serps (top 10 ophalen) → pages (pagina's ophalen en vergelijken) → done | failed
RunStatus = Literal["queued", "serps", "pages", "done", "failed"]
RunTrigger = Literal["scheduled", "manual"]
DiffOp = Literal["add", "remove", "context"]
ExcludedSource = Literal["manual", "ai"]
# Ophaalstatus van een pagina in een run: opgehaald of niet op te halen.
FetchStatus = Literal["ok", "blocked"]


# --- opgeslagen vormen (JSON-kolommen) -------------------------------------------------------


class MonitorKeyword(BaseModel):
    """Eén zoekwoord uit `competitor_monitor_settings.keywords`."""

    keyword: str
    source: KeywordSource = "manual"


class SerpEntry(BaseModel):
    """Eén gewoon resultaat uit de top 10."""

    position: int
    url: str
    domain: str
    title: str | None = None


class KeywordSerp(BaseModel):
    """De top 10 van één zoekwoord, zoals bewaard in `competitor_monitor_runs.keywords`."""

    keyword: str
    customer_position: int | None = None
    customer_url: str | None = None
    results: list[SerpEntry] = Field(default_factory=list)


class RunStats(BaseModel):
    """Tellers van een run (`competitor_monitor_runs.stats`)."""

    keywords: int = 0
    serps: int = 0
    serp_cost_usd: float = 0.0
    skipped_urls: int = 0  # resultaten zonder bruikbare URL
    pages_ok: int = 0
    pages_blocked: int = 0  # niet op te halen (geblokkeerd, fout, geen HTML)
    changes: int = 0
    advice_calls: int = 0


class RunPage(BaseModel):
    """Ophaalstatus van één concurrentpagina in een run (`competitor_monitor_runs.pages`).

    Alleen pagina's die de run heeft opgehaald: niet de klant zelf en niet de uitgesloten domeinen.
    """

    url: str
    domain: str
    ok: bool
    error: str | None = None  # waarom niet op te halen (geblokkeerd, fout, geen HTML)


class DomainJudgment(BaseModel):
    """Oordeel van Claude over één domein (`competitor_monitor_settings.domain_judgments[domein]`).

    Alleen voor domeinen uit de monitoring-top 10 zonder keuze of oordeel in Zoekwoorden ›
    Concurrenten. `is_competitor` False = platform, naslagsite, vergelijkingssite e.d.
    """

    is_competitor: bool
    reason: str | None = None
    judged_at: datetime


class PageSnapshot(BaseModel):
    """Wat er van een pagina bewaard wordt (`competitor_monitor_pages.snapshot`)."""

    title: str | None = None
    meta_description: str | None = None
    h1: str | None = None
    h2: list[str] = Field(default_factory=list)
    words: int = 0
    faq_count: int = 0
    # Tekstblokken in paginavolgorde; een kop begint met "H2  " of "H3  " (twee spaties).
    blocks: list[str] = Field(default_factory=list)


class DiffLine(BaseModel):
    """Eén regel van het verschilblok: toegevoegd, weggehaald of een kop als context."""

    op: DiffOp
    text: str
    heading: bool = False
    level: int | None = None  # kopniveau (2 of 3) als `heading` waar is


class Metric(BaseModel):
    """Een cijfer voor → na (bijvoorbeeld woorden 1.510 → 2.150)."""

    before: int | None = None
    after: int | None = None


class ChangeDetail(BaseModel):
    """Inhoud van het paneel "Wat veranderde er?" (`competitor_monitor_changes.detail`).

    Welke velden gevuld zijn hangt af van de soort:
    - content: `lines`, `words`, `h2`, `faq`, `change_pct`;
    - title_meta: `title_before/after` en/of `meta_before/after` (alleen wat wijzigde);
    - new_competitor: `known_domain` (False = het domein stond nog niet eerder in de top 10 van
      deze klant, True = nieuwe pagina van een bekend domein) en `opportunity` (het zoekwoord is
      ook een contentkans van de klant).
    """

    # Datum van de snapshot waarmee vergeleken is; None bij een nieuwe concurrent.
    compared_at: datetime | None = None
    lines: list[DiffLine] = Field(default_factory=list)
    lines_truncated: bool = False
    words: Metric | None = None
    h2: Metric | None = None
    faq: Metric | None = None
    change_pct: float | None = None  # 0–100
    title_before: str | None = None
    title_after: str | None = None
    meta_before: str | None = None
    meta_after: str | None = None
    known_domain: bool | None = None
    opportunity: bool = False


class ChangeKeyword(BaseModel):
    """Een zoekwoord waarop de pagina in de top 10 staat."""

    keyword: str
    position: int
    customer_position: int | None = None


# --- antwoorden ------------------------------------------------------------------------------


class ChangeOut(BaseModel):
    id: str
    kind: ChangeKind
    impact: Impact
    domain: str
    url: str
    summary: str
    detail: ChangeDetail
    # Beste positie eerst.
    keywords: list[ChangeKeyword] = Field(default_factory=list)
    advice: str | None = None
    status: ChangeStatus = "open"
    work_item_id: str | None = None
    detected_at: datetime


class RunOut(BaseModel):
    id: str
    status: RunStatus
    trigger: RunTrigger
    error: str | None = None
    stats: RunStats = Field(default_factory=RunStats)
    started_at: datetime
    finished_at: datetime | None = None


class RunListItem(RunOut):
    """Eén regel van Monitoring › Controles. `is_baseline`: de eerste geslaagde run van de klant."""

    is_baseline: bool = False


class RunsOut(BaseModel):
    """Antwoord van GET …/runs: alle runs van de klant, de nieuwste eerst."""

    runs: list[RunListItem] = Field(default_factory=list)


class RunRef(BaseModel):
    id: str
    started_at: datetime


class RunResult(BaseModel):
    """Eén resultaat uit de top 10 van een run, vergeleken met de vorige run.

    Dezelfde pagina = zelfde `page_key` (host zonder `www.` + pad zonder slash aan het eind).
    - `excluded`: telt volgens de *huidige* uitsluiting niet als concurrent;
    - `previous_position`: positie van dezelfde pagina voor dit zoekwoord in de vorige run;
    - `is_new`: er is een vorige top 10 voor dit zoekwoord en de pagina stond er niet in;
    - `fetch`: "ok" of "blocked" (niet op te halen, reden in `fetch_error`); None voor de klant,
      uitgesloten domeinen en runs zonder ophaalstatus.
    """

    position: int
    url: str
    domain: str
    title: str | None = None
    is_customer: bool = False
    excluded: bool = False
    previous_position: int | None = None
    is_new: bool = False
    fetch: FetchStatus | None = None
    fetch_error: str | None = None


class DroppedResult(BaseModel):
    """Een pagina die in de vorige top 10 stond en nu niet meer."""

    url: str
    domain: str
    title: str | None = None
    previous_position: int


class KeywordHistory(BaseModel):
    """De top 10 van één zoekwoord in een run. `serp_ok` False = de top 10 is niet opgehaald
    (`serp_error` zegt waarom; leeg zolang de taak nog loopt), `results` is dan leeg.
    `previous_customer_position` is None zonder vorige top 10 of als de klant daar niet in stond."""

    keyword: str
    customer_position: int | None = None
    customer_url: str | None = None
    previous_customer_position: int | None = None
    serp_ok: bool = True
    serp_error: str | None = None
    # Op positie.
    results: list[RunResult] = Field(default_factory=list)
    # Op vorige positie; leeg zonder vorige top 10 voor dit zoekwoord.
    dropped: list[DroppedResult] = Field(default_factory=list)


class RunDetailOut(BaseModel):
    """Antwoord van GET …/runs/{run_id}.

    `previous_run`: de laatste geslaagde run van de klant die vóór deze run begon (geen bij de
    nulmeting). `has_page_status`: de run heeft de ophaalstatus per pagina bewaard (runs van vóór
    die kolom niet). `keywords` in de volgorde van de gevolgde lijst. `changes`: alle wijzigingen
    van deze run, ook de genegeerde; impact hoog > middel > laag, dan nieuwste eerst.
    """

    run: RunOut
    is_baseline: bool = False
    previous_run: RunRef | None = None
    has_page_status: bool = False
    keywords: list[KeywordHistory] = Field(default_factory=list)
    changes: list[ChangeOut] = Field(default_factory=list)


class Counts(BaseModel):
    """Aantallen voor de filterchips (zelfde selectie als `changes`)."""

    all: int = 0
    content: int = 0
    title_meta: int = 0
    new_competitor: int = 0


class MonitorOverview(BaseModel):
    """Antwoord van GET /customers/{id} en van POST …/run."""

    customer_domain: str = ""
    # DataForSEO-inlog staat in de omgeving.
    configured: bool = False
    frequency: Frequency = "off"
    keyword_count: int = 0
    max_keywords: int = 0
    has_research: bool = False
    # Laatste run, ook een lopende of mislukte. `running` = status queued, serps of pages.
    last_run: RunOut | None = None
    running: bool = False
    # Einde van de laatste geslaagde run.
    last_completed_at: datetime | None = None
    # Aantal geslaagde runs: 0 = nog geen run, 1 = alleen de nulmeting.
    completed_runs: int = 0
    period_days: int = PERIOD_DAYS_WEEKLY
    counts: Counts = Field(default_factory=Counts)
    # Laatste `period_days` dagen, zonder genegeerde en zonder domeinen die niet als concurrent tellen
    # (zie GET …/domains/excluded); impact hoog > middel > laag, dan nieuwste eerst.
    changes: list[ChangeOut] = Field(default_factory=list)


class ExcludedDomain(BaseModel):
    """Een domein dat niet als concurrent telt. `source`: "manual" = gekozen in Monitoring of in
    Zoekwoorden › Concurrenten; "ai" = oordeel van Claude (in een van beide schermen)."""

    domain: str
    source: ExcludedSource
    reason: str | None = None


class ExcludedDomainsOut(BaseModel):
    """Antwoord van GET …/domains/excluded en POST …/domains/exclude; gesorteerd op domein."""

    domains: list[ExcludedDomain] = Field(default_factory=list)


class SelectedKeyword(BaseModel):
    """Een gevolgd zoekwoord; volume en prioriteit alleen als het in het onderzoek staat."""

    keyword: str
    source: KeywordSource
    volume: int | None = None
    priority: Priority | None = None


class ResearchOption(BaseModel):
    """Een zoekwoord uit het zoekwoordonderzoek, voor het paneel "Zoekwoorden kiezen"."""

    keyword: str
    group: str
    priority: Priority | None = None
    volume: int | None = None
    suggested: bool = False  # zit in het voorstel (top `DEFAULT_KEYWORD_COUNT`)
    selected: bool = False  # staat al in de lijst


class KeywordsOut(BaseModel):
    """Antwoord van GET …/keywords en van PUT …/settings."""

    frequency: Frequency = "off"
    selected: list[SelectedKeyword] = Field(default_factory=list)
    # Alleen aangevinkte groepen, zonder merkgroepen; prioriteit hoog > middel > laag, dan volume.
    research: list[ResearchOption] = Field(default_factory=list)
    has_research: bool = False
    max_keywords: int = 0
    default_count: int = DEFAULT_KEYWORD_COUNT
    cost_per_serp_usd: float = COST_PER_SERP_USD


# --- verzoeken -------------------------------------------------------------------------------


class SettingsUpdate(BaseModel):
    """PUT …/settings. Alleen meegegeven velden wijzigen.

    `keywords` is de volledige nieuwe lijst. Gaat `frequency` van "off" naar "weekly" of
    "monthly" terwijl de lijst leeg is (en er geen `keywords` meekomt), dan vult de server de
    lijst met het voorstel uit het zoekwoordonderzoek.
    """

    frequency: Frequency | None = None
    keywords: list[MonitorKeyword] | None = None


class DomainExcludeIn(BaseModel):
    """POST …/domains/exclude. `excluded` True = "Geen concurrent"; False = "Toch concurrent"
    (ook als Claude het domein had uitgesloten). Geldt ook in Zoekwoorden › Concurrenten."""

    domain: str
    excluded: bool
