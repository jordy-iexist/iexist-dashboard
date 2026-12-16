from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Discriminator, Field, Tag

ScanStatus = Literal[
    "pending", "discovering", "inventory", "vitals", "analyzing",
    "fetching", "linking", "checking",
    "completed", "failed", "canceled",
]
IssueStatus = Literal["open", "doorgezet", "opgelost", "genegeerd"]
ACTIVE_STATUSES = {"pending", "discovering", "inventory", "vitals", "analyzing", "fetching", "linking", "checking"}
ManualStatus = Literal["open", "afgerond", "nvt"]


class LaunchScanCreateRequest(BaseModel):
    customer_website_id: str = Field(..., min_length=1)
    max_pages: int = Field(default=500, ge=1, le=2000)
    vitals_max_pages: int = Field(default=100, ge=0, le=500)


class LaunchScanItem(BaseModel):
    id: str
    customer_website_id: str
    phase: int
    source_scan_id: str | None = None
    status: ScanStatus
    base_url: str
    discovery_source: str | None = None
    total_urls: int
    inventoried_urls: int
    failed_urls: int
    max_pages: int
    vitals_max_pages: int
    vitals_total: int
    vitals_measured: int
    # Fase 4: ronde (kwartaal), bijv. "2026-Q4".
    period: str | None = None
    summary_stats: Any = None
    warnings: Any = None
    error_message: str | None = None
    created_by: str
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


BrowserCheckStatus = Literal["pending", "running", "completed", "failed", "skipped"]


class BrowserCheckState(BaseModel):
    """Stand van de browsercontrole na de nulmeting (`worker/browser_check.py`)."""

    status: BrowserCheckStatus
    done: int = 0
    total: int = 0
    failed_pages: int = 0
    started_at: str | None = None
    finished_at: str | None = None
    error: str | None = None


class BrowserCheckStartResponse(BaseModel):
    browser_check: BrowserCheckState


AiReviewStatus = Literal["pending", "running", "completed", "failed"]


class AiReviewState(BaseModel):
    """Stand van de AI-beoordeling van gekozen pagina's (`worker/ai_review.py`)."""

    status: AiReviewStatus
    done: int = 0
    total: int = 0
    failed_pages: int = 0
    started_at: str | None = None
    finished_at: str | None = None
    error: str | None = None


class AiReviewStartRequest(BaseModel):
    # 1 t/m 50 pagina's van de scan; de grenzen controleert het endpoint (400 met een melding).
    page_ids: list[str] = Field(default_factory=list)


class AiReviewStartResponse(BaseModel):
    ai_review: AiReviewState


class PageAiReview(BaseModel):
    """AI-beoordeling van één pagina in de inventaris (samenvatting van `facts["ai_review"]`)."""

    status: Literal["ok", "failed"]
    reviewed_at: str | None = None
    spelling_count: int = 0
    ai_likelihood: str | None = None
    relevance: str | None = None


class LaunchScanDetail(LaunchScanItem):
    # Fase 1: browsercontrole na de nulmeting; None voor oudere scans en andere fases.
    browser_check: BrowserCheckState | None = None
    # Fase 1: AI-beoordeling van gekozen pagina's; None = nooit gestart.
    ai_review: AiReviewState | None = None
    # Of er een Claude-sleutel is ingesteld (zonder sleutel kan de beoordeling niet starten).
    ai_review_available: bool = False
    ai_checks: Any = None
    # Ahrefs-snapshot: {target, country, fetched_at, reused_from, units, domain, errors, ...}
    ahrefs: Any = None
    # ProRankTracker-snapshot (fase 1, 2 en 4): {state, message, fetched_at, url_id, url,
    # totals, platforms, prompts, errors}; None voor scans van vóór de koppeling.
    proranktracker: Any = None
    ai_summary: str | None = None
    agent_trace: Any = None


# --- ProRankTracker: promptdetail (live) ----------------------------------------------

PrtPlatform = Literal["aio", "aim", "chatgpt", "gemini", "copilot", "perplexity"]


class PrtMentionItem(BaseModel):
    brand: str
    sentence: str


class PrtMentions(BaseModel):
    rank: int | None = None
    total: int = 0
    counts: dict[str, int] = Field(default_factory=dict)
    items: list[PrtMentionItem] = Field(default_factory=list)


class PrtLinkItem(BaseModel):
    url: str
    title: str | None = None
    rank: int | None = None
    kind: Literal["link", "citation"] | None = None
    checked_at: str | None = None
    is_own: bool = False


class PrtLinks(BaseModel):
    rank: int | None = None
    total: int = 0
    items: list[PrtLinkItem] = Field(default_factory=list)


class PrtPlatformDetail(BaseModel):
    platform: PrtPlatform
    label: str
    tracked: bool
    mentions: PrtMentions
    links: PrtLinks
    answer_text: str | None = None


class PrtPromptDetail(BaseModel):
    prompt_id: int
    prompt: str
    url: str | None = None
    fetched_at: str
    platforms: list[PrtPlatformDetail]


class LaunchScanListResponse(BaseModel):
    items: list[LaunchScanItem]
    total: int


class LaunchCustomerItem(BaseModel):
    id: str
    name: str
    base_url: str
    domain: str
    category_name: str | None = None
    # Soort klant (zie CUSTOMER_KINDS in db/models.py).
    kind: Literal["klant", "affiliate", "lead"] = "klant"
    latest_scan: LaunchScanItem | None = None
    latest_geo_scan: LaunchScanItem | None = None
    checklist_progress: "ChecklistProgress | None" = None
    latest_content_scan: LaunchScanItem | None = None
    content_progress: "ChecklistProgress | None" = None
    # Fase 2/3 gebaseerd op een oudere nulmeting dan de nieuwste (ook lopende) fase-1-scan.
    geo_outdated: bool = False
    content_outdated: bool = False
    # Fase 4: laatste scan, en de voortgang van de ronde van die scan.
    latest_quarterly_scan: LaunchScanItem | None = None
    quarterly_progress: "ChecklistProgress | None" = None
    quarterly_period: str | None = None
    # Livegang (fase 5): laatste scan en de voortgang van de livegangchecklist
    # (None = nog niet gescand en niets afgevinkt).
    latest_golive_scan: LaunchScanItem | None = None
    golive_progress: "ChecklistProgress | None" = None
    # Sitemap-monitor (phase = 6): open actiepunten in de monitor-scan en de laatste
    # keer dat de sitemap veranderde (None = nog nooit een wijziging gezien).
    monitor_open_issues: int = 0
    monitor_changed_at: datetime | None = None


class LaunchCustomerListResponse(BaseModel):
    customers: list[LaunchCustomerItem]


class LaunchScanPageItem(BaseModel):
    id: str
    url: str
    path: str
    in_sitemap: bool
    status_code: int | None = None
    final_url: str | None = None
    redirect_chain: Any = None
    response_time_ms: int | None = None
    content_type: str | None = None
    size_bytes: int | None = None
    http_version: str | None = None
    indexable: bool | None = None
    indexability_reason: str | None = None
    meta_robots: str | None = None
    title: str | None = None
    title_length: int | None = None
    meta_description: str | None = None
    meta_description_length: int | None = None
    h1: Any = None
    h1_count: int | None = None
    h2: Any = None
    canonical: str | None = None
    word_count: int | None = None
    # Woorden buiten nav/header/footer/aside; None = geen paginastructuur herkend.
    main_word_count: int | None = None
    lang: str | None = None
    hreflang: Any = None
    internal_links: int | None = None
    external_links: int | None = None
    broken_links: Any = None
    images_total: int | None = None
    images_missing_alt: int | None = None
    schema_types: Any = None
    open_graph: Any = None
    cwv: Any = None
    cwv_status: str | None = None
    error: str | None = None
    page_type: str | None = None
    page_type_source: str | None = None
    click_depth: int | None = None
    inlinks: int | None = None
    schema_all: list[str] | None = None
    # Ahrefs: organisch verkeer per maand, verwijzende domeinen en details (topzoekwoord, bron).
    org_traffic: int | None = None
    refdomains: int | None = None
    ahrefs: Any = None
    # Wanneer er met "Maak schema" JSON-LD is gegenereerd; de inhoud zelf zit niet in de lijst.
    schema_suggestion_at: datetime | None = None
    # Wanneer het schema in Rank Math op de klantsite is gezet ("Plaats in Rank Math").
    schema_placed_at: datetime | None = None
    # Beoordeling van het huidige voorstel; None = geen geldige beoordeling (of geen voorstel).
    schema_review_status: Literal["approved", "rejected"] | None = None
    # Eigen keuze van schema-types voor "Maak schema"; None = automatisch op paginatype.
    schema_target_types: list[str] | None = None
    # AI-beoordeling van de pagina (fase 1, handmatig gestart); None = niet beoordeeld.
    ai_review: PageAiReview | None = None
    issue_count: int = 0


class LaunchScanPageListResponse(BaseModel):
    pages: list[LaunchScanPageItem]
    total: int


class LaunchScanIssueItem(BaseModel):
    id: str
    scan_id: str
    page_id: str | None = None
    issue_type: str
    issue_label: str | None = None
    category: str
    severity: str
    title: str
    description: str
    recommendation: str | None = None
    url: str | None = None
    details: Any = None
    status: IssueStatus
    external_provider: str | None = None
    external_item_id: str | None = None
    external_url: str | None = None
    pushed_at: datetime | None = None
    # Wanneer er een "Maak prompt"-opdracht is gegenereerd; de tekst zelf zit niet in de lijst.
    fix_prompt_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    # Plek in de scanlijst (scan_catalog): code van de controle ("O3.2"), hoofdregel ("O3", "H1")
    # en blok ("on-page", "On-page"). Onbekende types vallen onder "X" / "Overig".
    code: str | None = None
    issue_group: str | None = None
    issue_group_label: str | None = None
    section: str | None = None
    section_label: str | None = None
    # Tekst van de controle bij `code` ("Pagina geeft 4xx-fout"); bij een hoofdregel-code de tekst
    # van de hoofdregel. None onder "Overig" (X): daar hoort geen controle uit de scanlijst bij.
    code_label: str | None = None


class IssueGroup(BaseModel):
    """Eén zijbalkrij: alle actiepunten van één issue_type."""

    issue_type: str
    label: str
    category: str
    severity: str
    count: int
    open: int
    # Hoofditem van dit onderwerp in Monday (fase 1, 3, 4 en de monitor); None = nog niet doorgezet.
    monday_url: str | None = None
    # Plek in de scanlijst, zie LaunchScanIssueItem; `rank` = volgorde in het document.
    code: str | None = None
    group: str | None = None
    group_label: str | None = None
    section: str | None = None
    section_label: str | None = None
    rank: int | None = None
    # Zie LaunchScanIssueItem.code_label.
    code_label: str | None = None
    # Actiepunten met status "open" per ernst ({"hoog": n, "middel": n, "laag": n}); telt op tot `open`.
    open_by_severity: dict[str, int] | None = None


class LaunchScanIssueListResponse(BaseModel):
    issues: list[LaunchScanIssueItem]
    total: int
    groups: list[IssueGroup]


# --- fasebalk boven de SEO/GEO-scan ------------------------------------------

class ScanOverviewProgress(BaseModel):
    done: int
    total: int


class ScanOverviewQuarterly(ScanOverviewProgress):
    # Ronde van de checklist, bijv. "2026-Q4".
    period: str | None = None


class ScanOverviewMonitor(BaseModel):
    # Schakelaar van de klant (zoals SitemapMonitorStatus.enabled), los van de globale instelling.
    enabled: bool
    # Actiepunten met status "open" in de monitor-scan.
    open_issues: int = 0


class ScanOverviewResponse(BaseModel):
    """Stand van fase 2, 3, 4 en de sitemap-monitor; None = (nog) niet aanwezig voor deze klant."""

    geo: ScanOverviewProgress | None = None
    content: ScanOverviewProgress | None = None
    quarterly: ScanOverviewQuarterly | None = None
    monitor: ScanOverviewMonitor | None = None


class IssueStatusUpdate(BaseModel):
    status: IssueStatus


class IssueBulkStatusUpdate(BaseModel):
    issue_ids: list[str] = Field(..., min_length=1, max_length=2000)
    status: IssueStatus


# --- fase 2: GEO/SEO-checklist ---------------------------------------------

class ChecklistProgress(BaseModel):
    done: int
    total: int
    percent: int


class ChecklistItemOut(BaseModel):
    key: str
    label: str
    description: str | None = None
    mode: str
    applies_to: str
    priority: str
    auto: Any = None
    manual_status: ManualStatus | None = None
    note: str | None = None
    updated_at: datetime | None = None
    external_url: str | None = None
    pushed_at: datetime | None = None
    effective: Literal["done", "open", "nvt"]
    f1_issue_types: list[str] = []
    # Plek in de scanlijst: code van het punt, hoofdregel en naam daarvan (None als onbekend),
    # en de fase 1-hoofdregels bij `f1_issue_types`.
    code: str | None = None
    group: str | None = None
    group_label: str | None = None
    f1_groups: list[str] = []


class ChecklistSectionOut(BaseModel):
    key: str
    label: str
    items: list[ChecklistItemOut]
    done: int
    total: int


class ChecklistResponse(BaseModel):
    customer_id: str
    customer_name: str
    base_url: str
    scan: LaunchScanItem | None = None
    source_scan_id: str | None = None
    is_webshop: bool
    webshop_detected: bool | None = None
    webshop_override: bool | None = None
    webshop_reasons: list[str] = []
    page_types: dict[str, int] = {}
    generated_at: str | None = None
    sections: list[ChecklistSectionOut]
    done: int
    total: int
    percent: int


class ChecklistStateUpdate(BaseModel):
    manual_status: ManualStatus | None = None
    note: str | None = Field(default=None, max_length=5000)


class WebshopUpdate(BaseModel):
    is_webshop: bool | None = None


class PageTypeUpdate(BaseModel):
    page_type: str = Field(..., min_length=1, max_length=40)


class GeoScanCreateRequest(BaseModel):
    source_scan_id: str | None = None


# --- Fase 3: content & onpage ------------------------------------------------

SuggestionStatus = Literal["open", "overgenomen", "afgewezen"]


class ContentChecklistResponse(BaseModel):
    customer_id: str
    customer_name: str
    base_url: str
    scan: LaunchScanItem | None = None
    source_scan_id: str | None = None
    page_types: dict[str, int] = {}
    generated_at: str | None = None
    gap_analyzed_at: str | None = None
    summary: Any = None
    max_pages_per_analysis: int
    sections: list[ChecklistSectionOut]
    done: int
    total: int
    percent: int


class ClientApproval(BaseModel):
    """Akkoord van de klant op een punt, via een beantwoord voorstel."""

    proposal_id: str
    approved_at: datetime | None = None


class ContentSuggestionItem(BaseModel):
    id: str
    scan_id: str
    content_page_id: str | None = None
    page_url: str | None = None
    item_key: str
    item_label: str
    agent: str
    title: str | None = None
    current_value: str | None = None
    # Origineel van de AI; de geldende tekst is `edited_value` als die er is.
    proposed_value: str
    edited_value: str | None = None
    edited_at: datetime | None = None
    rationale: str | None = None
    details: Any = None
    status: SuggestionStatus
    created_at: datetime
    updated_at: datetime
    # Alleen gevuld in de detailpagina (`GET /content-pages/{page_id}`).
    client_approval: ClientApproval | None = None


class ContentSuggestionListResponse(BaseModel):
    items: list[ContentSuggestionItem]
    total: int


class ContentPageItem(BaseModel):
    id: str
    url: str
    path: str
    page_type: str | None = None
    title: str | None = None
    meta_description: str | None = None
    word_count: int | None = None
    # Woorden zonder site-brede blokken (reviews, projecten); None = nog niet berekend.
    own_word_count: int | None = None
    problem_count: int
    # item_key → {status, message, details}
    checks: dict[str, Any] = {}
    analysis_status: str
    analysis_error: str | None = None
    focus_keyword: str | None = None
    intent: str | None = None
    keyword_source: str | None = None
    # Ahrefs: het zoekwoord waarop de pagina nu het meeste verkeer krijgt.
    ahrefs_keyword: dict[str, Any] | None = None
    analyzed_at: datetime | None = None
    suggestions_open: int = 0
    suggestions_total: int = 0
    # Checklistpunten waarvoor deze pagina open AI-voorstellen heeft.
    suggestion_items: list[str] = []


class ContentPageDetail(ContentPageItem):
    headings: Any = None
    first_paragraph: str | None = None
    readability: str | None = None
    images_total: int = 0
    links_total: int = 0
    suggestions: list[ContentSuggestionItem] = []


class ContentPageListResponse(BaseModel):
    items: list[ContentPageItem]
    total: int
    page_types: dict[str, int] = {}


class ContentAnalysisRequest(BaseModel):
    # Leeg mag als alleen de contentgap-analyse moet draaien.
    page_ids: list[str] = Field(default_factory=list, max_length=200)
    # Ook de contentgap-analyse (nieuwe content) opnieuw draaien.
    run_gap: bool = True


class ContentKeywordUpdate(BaseModel):
    """Handmatig focuszoekwoord; leeg = weer door de AI laten bepalen."""
    focus_keyword: str | None = Field(default=None, max_length=200)
    intent: Literal["informatief", "commercieel", "transactioneel", "navigatie", "lokaal"] | None = None


class SuggestionStatusUpdate(BaseModel):
    status: SuggestionStatus


class SuggestionValueUpdate(BaseModel):
    """Aangepaste tekst van een AI-voorstel; leeg of null = terug naar het AI-voorstel."""
    value: str | None = None


# --- Fase 3 › eigen pagina per URL (content_page_router.py) ---------------------

class ContentPageWorkspaceDetail(ContentPageDetail):
    """`GET /content-pages/{id}`: de pagina zonder scan in het adres.

    `is_latest`: de rij hoort bij de nieuwste fase 3-scan van de klant (voltooid of in AI-analyse).
    `latest_page_id`: dezelfde URL in die scan (gelijk aan `id` als `is_latest`), of None.
    `work_item_id`/`work_item_status`: de open paginakaart "Content verbeteren /pad" in de
    werkvoorraad, of None als er voor deze pagina niets open staat.
    """
    scan_id: str
    customer_id: str
    is_latest: bool
    latest_page_id: str | None = None
    work_item_id: str | None = None
    work_item_status: str | None = None
    # Actiepunten (c3_*-item_key) met akkoord van de klant via een beantwoord voorstel.
    item_approvals: dict[str, ClientApproval] = Field(default_factory=dict)


class PerformancePrev(BaseModel):
    clicks: int
    impressions: int
    ctr: float
    position: float | None = None


class PerformanceTotals(PerformancePrev):
    # De 90 dagen vóór de meetperiode; None als die niet op te halen was.
    prev: PerformancePrev | None = None


class PerformanceWeek(BaseModel):
    # Maandag van de week (ISO-datum).
    week: str
    clicks: int


class PerformanceMarker(BaseModel):
    date: str
    label: str


class PerformanceKeyword(BaseModel):
    keyword: str
    position: float | None = None
    # Positief = gestegen (PRT: monthagorank − rank; GSC: positie vorige periode − nu).
    change: float | None = None
    impressions: int | None = None
    clicks: int | None = None
    source: Literal["prt", "gsc"]


class PerformanceFocus(BaseModel):
    keyword: str | None = None
    position: int | None = None
    previous: int | None = None
    source: Literal["prt", "monitoring"] | None = None
    checked_at: str | None = None


class PagePerformanceResponse(BaseModel):
    # Search Console: ok | not_configured | token_expired | no_property | property_inaccessible | error
    state: str
    message: str | None = None
    # ProRankTracker: ok | not_configured | not_tracked | error (los van `state`).
    prt_state: str | None = None
    prt_message: str | None = None
    totals: PerformanceTotals | None = None
    weekly: list[PerformanceWeek] = []
    markers: list[PerformanceMarker] = []
    keywords: list[PerformanceKeyword] = []
    focus: PerformanceFocus


PageInsightStatus = Literal["none", "queued", "serp", "fetching", "analyzing", "done", "failed"]


class PageInsightStep(BaseModel):
    n: int
    total: int
    label: str


class PageTop10Item(BaseModel):
    position: int | None = None
    url: str
    domain: str
    title: str | None = None
    words: int | None = None
    h2: int | None = None
    # ok | blocked | not_html | error | None (niet opgehaald: eigen domein of uitgesloten)
    fetch_status: str | None = None
    fetch_error: str | None = None
    excluded: bool = False
    is_own: bool = False


class PageComparisonRow(BaseModel):
    """Eén rij van jij / mediaan / top 3 / verschil.

    `kind` "number": `own`, `median`, `top3` en `diff` zijn getallen. `kind` "bool": `own` is
    ja/nee, `median` = aantal meegetelde concurrenten met het kenmerk (van `total`), `top3` = aantal
    in de top 3 (van `top3_total`). `flag` = duidelijk slechter dan de top 10.
    """
    key: Literal["words", "h2_count", "faq", "answer_first", "images", "internal_links", "title_length", "schema"]
    label: str
    kind: Literal["number", "bool"]
    own: float | bool | None = None
    median: float | None = None
    top3: float | None = None
    diff: float | None = None
    flag: bool = False
    total: int = 0
    top3_total: int = 0


class PageMissingTopic(BaseModel):
    topic: str
    covered: int
    total: int


class PageTopics(BaseModel):
    missing: list[PageMissingTopic] = []
    covered: list[str] = []
    # ok | skipped | not_configured | error | None (nog niet bepaald)
    state: str | None = None
    message: str | None = None


class PagePaaItem(BaseModel):
    question: str
    in_text: bool


class PageCompetitorsResponse(BaseModel):
    keyword: str | None = None
    status: PageInsightStatus
    error: str | None = None
    source: Literal["monitoring", "dataforseo"] | None = None
    fetched_at: datetime | None = None
    # Alleen tijdens een run.
    step: PageInsightStep | None = None
    # De top 10 uit de laatste Monitoring-run als het zoekwoord daar in staat, anders None.
    monitor_top10: list[PageTop10Item] | None = None
    monitor_checked_at: datetime | None = None
    top10: list[PageTop10Item] = []
    comparison: list[PageComparisonRow] = []
    topics: PageTopics = PageTopics()
    paa: list[PagePaaItem] = []


class PageCompetitorsStart(BaseModel):
    """Optioneel: `fresh` = altijd een nieuwe top 10 bij DataForSEO, ook als Monitoring er een heeft."""
    fresh: bool = False


class PageRewriteJob(BaseModel):
    # none | queued | running | done | failed
    status: str
    done: int = 0
    total: int = 0
    current_key: str | None = None
    error: str | None = None


class PageSection(BaseModel):
    key: str
    kind: Literal["intro", "h2", "whole", "block"]
    heading: str
    text: str
    words: int
    # Alleen bij `block` (herhaalde blokken: reviews, cases, sliders): het aantal items.
    items: int | None = None
    suggestion: ContentSuggestionItem | None = None


class PageNewSection(BaseModel):
    key: str
    topic: str
    covered: int | None = None
    total: int | None = None
    suggestion: ContentSuggestionItem | None = None


class PageSectionsResponse(BaseModel):
    sections: list[PageSection]
    new_sections: list[PageNewSection] = []
    job: PageRewriteJob


class PageRewriteRequest(BaseModel):
    # Lijst sleutels uit GET /sections, of "all" (al overgenomen secties worden dan overgeslagen).
    section_keys: list[str] | Literal["all"]
    instruction: str | None = Field(default=None, max_length=1000)


class PageNewSectionRequest(BaseModel):
    topic: str = Field(..., min_length=1, max_length=200)
    instruction: str | None = Field(default=None, max_length=1000)


class PageRewriteJobResponse(BaseModel):
    job: PageRewriteJob


# --- Fase 4: kwartaal GEO-werkzaamheden -----------------------------------------

class QuarterlyPeriodOption(BaseModel):
    period: str
    label: str
    scanned: bool


class QuarterlyChecklistResponse(BaseModel):
    customer_id: str
    customer_name: str
    base_url: str
    # De getoonde ronde en de huidige ronde (kwartaal van vandaag).
    period: str
    period_label: str
    current_period: str
    periods: list[QuarterlyPeriodOption]
    scan: LaunchScanItem | None = None
    generated_at: str | None = None
    # Vergelijking met de vorige ronde of de nulmeting (zie quarterly_compare).
    comparison: Any = None
    sources: Any = None
    summary: Any = None
    sections: list[ChecklistSectionOut]
    done: int
    total: int
    percent: int


# --- Livegang (fase 5): oplevering van een nieuwe website ------------------------

class GoLiveScanCreateRequest(BaseModel):
    max_pages: int = Field(default=500, ge=1, le=2000)


class GoLiveChecklistResponse(BaseModel):
    customer_id: str
    customer_name: str
    base_url: str
    # Laatste voltooide livegangscan; None = nog niet gescand (alleen handmatig afvinken).
    scan: LaunchScanItem | None = None
    generated_at: str | None = None
    summary: Any = None
    sections: list[ChecklistSectionOut]
    done: int
    total: int
    percent: int


# --- Monday ----------------------------------------------------------------

class MondaySettingsResponse(BaseModel):
    token_configured: bool
    folder_name: str
    board_id: str | None = None
    board_url: str | None = None
    board_name: str | None = None
    # Melding als het gekoppelde bord niet (meer) bereikbaar is.
    board_error: str | None = None


class MondayBoardLink(BaseModel):
    """Bestaand bord koppelen (id of bord-URL); None ontkoppelt."""
    board: str | None = Field(default=None, max_length=500)


class MondayPushIssuesRequest(BaseModel):
    issue_ids: list[str] = Field(..., min_length=1, max_length=25)


class MondayPushChecklistRequest(BaseModel):
    item_keys: list[str] = Field(..., min_length=1, max_length=25)


class MondayPushOutcome(BaseModel):
    ref: str
    status: Literal["pushed", "skipped", "failed"]
    message: str | None = None
    external_url: str | None = None


class MondayPushResponse(BaseModel):
    board_url: str | None = None
    pushed: int
    skipped: int
    failed: int
    outcomes: list[MondayPushOutcome]


class SearchConsoleProperty(BaseModel):
    site_url: str
    permission: str


class SearchConsoleSettingsResponse(BaseModel):
    # Of GSC_CLIENT_ID, GSC_CLIENT_SECRET en GSC_REFRESH_TOKEN zijn gezet.
    configured: bool
    # De property die de fase 4-scan gebruikt, en of die gekozen of automatisch gevonden is.
    property: str | None = None
    property_source: Literal["manual", "auto"] | None = None
    # Properties die bij het domein van de klant passen, beste eerst.
    candidates: list[str] = Field(default_factory=list)
    # Alle properties waar het Google-account bij kan.
    properties: list[SearchConsoleProperty] = Field(default_factory=list)
    # Melding als de properties niet opgehaald konden worden of de gekozen property ontbreekt.
    error: str | None = None


class SearchConsolePropertyUpdate(BaseModel):
    """Property kiezen (bijv. "sc-domain:example.nl"); None = weer automatisch op domein."""
    property: str | None = Field(default=None, max_length=500)


class BingWebmasterSettingsResponse(BaseModel):
    # Of er een API-key of OAuth-client (BING_CLIENT_ID, BING_CLIENT_SECRET,
    # BING_WEBMASTER_REDIRECT_URI) is ingesteld.
    configured: bool
    # "api_key" (lokaal testen) wint van "oauth"; None als er niets is ingesteld.
    mode: Literal["api_key", "oauth"] | None = None
    # Of de koppelknop kan werken (OAuth-client ingesteld).
    oauth_available: bool = False
    # Of er een werkende koppeling is. Eén koppeling geldt voor alle klanten.
    connected: bool = False
    connected_at: datetime | None = None
    # De site van deze klant in het Bing-account, en of hij daar (geverifieerd) staat.
    site: str | None = None
    site_state: Literal["linked", "not_linked", "not_verified"] | None = None
    # Aantal geverifieerde sites in het Bing-account.
    sites_total: int | None = None
    # Melding als de koppeling verlopen is of de sites niet opgehaald konden worden.
    error: str | None = None


class BingWebmasterAuthorizeUrl(BaseModel):
    url: str


class BingWebmasterExchangeRequest(BaseModel):
    code: str = Field(min_length=1, max_length=4000)


class BingWebmasterConnectionResponse(BaseModel):
    connected: bool


# --- sitemap-monitor (phase = 6) -----------------------------------------------------

class SitemapChangeItem(BaseModel):
    kind: Literal["new", "changed", "removed"]
    url: str
    lastmod: str | None = None
    detected_at: datetime


class SitemapRunLogItem(BaseModel):
    """Eén controle (run) van de monitor; zie `run_log_item` in services/sitemap_monitor.py."""

    at: datetime
    # baseline | unchanged | changes | skipped | error | stopped | failed
    kind: str
    new: int = 0
    changed: int = 0
    removed: int = 0
    # Pagina's die echt gescand zijn.
    scanned: int = 0
    # Nieuwe open punten op de gescande pagina's.
    issues_found: int = 0
    # Open punten op 'opgelost' gezet omdat hun pagina uit de sitemap verdween.
    resolved: int = 0
    error: str | None = None


class SitemapMonitorStatus(BaseModel):
    customer_id: str
    # Schakelaar per klant (dagelijkse run); `global_enabled` is de noodrem SITEMAP_MONITOR_ENABLED.
    enabled: bool
    global_enabled: bool
    # Voltooide nulmeting aanwezig: zonder die slaat de dagelijkse run de klant over en
    # weigert "Nu controleren" (400).
    has_nulmeting: bool
    # De doorlopende monitor-scan; None tot de eerste run met nieuwe/gewijzigde pagina's.
    scan_id: str | None = None
    scan_status: ScanStatus | None = None
    # De monitor-scan verwerkt nu pagina's (status in ACTIVE_STATUSES).
    running: bool = False
    checked_at: datetime | None = None
    changed_at: datetime | None = None
    last_error: str | None = None
    # Aantal URL's in de laatst bekende sitemap-stand (0 = nog geen uitgangssituatie).
    total_urls: int = 0
    has_lastmod: bool = False
    # Nieuwste eerst, hooguit 300.
    recent_changes: list[SitemapChangeItem] = []
    open_issues: int = 0
    # Logboek van controles, nieuwste eerst (hooguit MAX_RUN_LOG).
    runs: list[SitemapRunLogItem] = []
    # Uur van de dagelijkse controle, in Europe/Amsterdam (timezone van Celery beat).
    check_hour: int = 5
    # Plafond op nieuwe/gewijzigde pagina's per run (SITEMAP_MONITOR_MAX_PAGES_PER_RUN).
    max_pages_per_run: int = 0
    # Afronding (of anders aanmaak) van de laatste voltooide nulmeting (fase 1).
    nulmeting_at: datetime | None = None
    # Voortgang van een lopende run (alleen gevuld als `running`), uit LaunchScan
    # `inventoried_urls` / `total_urls`. Per stap van de run (inventaris, ophalen,
    # inhoud) beginnen ze opnieuw, dus de balk kan tussen stappen terugspringen.
    processed_urls: int = 0
    target_urls: int = 0


class SitemapMonitorUpdate(BaseModel):
    enabled: bool


# --- wijzigingen sinds de vorige scan (GET /scans/{id}/changes) -----------------------

ChangeField = Literal[
    "title", "meta_description", "h1", "canonical", "redirect_target", "indexable", "word_count",
]
ChangeValue = bool | int | str | None


class ScanChangesPrevious(BaseModel):
    id: str
    completed_at: datetime | None = None
    pages: int


class ScanChangesFieldCount(BaseModel):
    field: ChangeField
    code: str
    label: str
    count: int


class ScanChangesSummary(BaseModel):
    pages_changed: int = 0
    pages_new: int = 0
    pages_removed: int = 0
    # Alle velden in vaste volgorde, ook met count 0.
    by_field: list[ScanChangesFieldCount] = []


class ScanFieldChange(BaseModel):
    field: ChangeField
    code: str
    label: str
    old: ChangeValue = None
    new: ChangeValue = None


class ScanIndexableChange(ScanFieldChange):
    # Alleen bij `indexable`: de huidige reden (of None).
    reason: str | None = None


def _change_kind(value: Any) -> str:
    field = value.get("field") if isinstance(value, dict) else getattr(value, "field", None)
    return "indexable" if field == "indexable" else "other"


# Alleen een wijziging van `indexable` heeft de sleutel `reason`.
ScanPageChange = Annotated[
    Annotated[ScanIndexableChange, Tag("indexable")] | Annotated[ScanFieldChange, Tag("other")],
    Discriminator(_change_kind),
]


class ScanRobotsChange(BaseModel):
    field: Literal["robots_txt"]
    code: str
    label: str
    changed: bool
    added: list[str] = []
    removed: list[str] = []


class ScanSitemapCountChange(BaseModel):
    field: Literal["sitemap_urls"]
    code: str
    label: str
    changed: bool
    old: int
    new: int
    diff: int


class ScanChangedPage(BaseModel):
    url: str
    path: str
    kind: Literal["changed", "new", "removed"]
    changes: list[ScanPageChange] = []


class ScanChangesResponse(BaseModel):
    # None als er geen eerdere voltooide scan van dezelfde klant en fase is.
    previous_scan: ScanChangesPrevious | None = None
    summary: ScanChangesSummary
    # Sitebrede punten waarvoor beide scans een waarde hebben (los van het filter `field`).
    site: list[Annotated[ScanRobotsChange | ScanSitemapCountChange, Field(discriminator="field")]] = []
    total: int = 0
    pages: list[ScanChangedPage] = []


LaunchCustomerItem.model_rebuild()
