export type ScanStatus =
  | "pending"
  | "discovering"
  | "inventory"
  | "vitals"
  | "analyzing"
  | "fetching"
  | "linking"
  | "checking"
  | "completed"
  | "failed"
  | "canceled"

export const ACTIVE_STATUSES: ScanStatus[] = [
  "pending",
  "discovering",
  "inventory",
  "vitals",
  "analyzing",
  "fetching",
  "linking",
  "checking",
]

export type CwvRating = "good" | "needs_improvement" | "poor"

export type SummaryStats = {
  total_urls: number
  status: Record<string, number>
  html_pages: number
  indexable: number
  non_indexable: number
  http2_pages: number
  missing_title: number
  missing_meta: number
  missing_h1: number
  multiple_h1: number
  broken_link_pages: number
  images_missing_alt: number
  avg_response_ms: number | null
  avg_word_count: number | null
  redirects: number
  final_4xx: number
  cwv: {
    measured: number
    good: number
    needs_improvement: number
    poor: number
    avg_performance_score: number | null
  }
  issues: {
    total: number
    by_severity: Record<string, number>
    by_category: Record<string, number>
    by_type: Record<string, number>
  }
  /**
   * De scanner werd door de website tegengehouden (firewall of bot-protectie): `pages` van de `total`
   * pagina's, waarvan `refused` met een verbroken verbinding. Ontbreekt bij oudere scans en backends;
   * dan herkent `scanBlockedInfo` de melding aan de tekst.
   */
  blocked?: { pages: number; total: number; refused: number } | null
}

export type LaunchScan = {
  id: string
  customer_website_id: string
  phase: number
  source_scan_id: string | null
  status: ScanStatus
  base_url: string
  discovery_source: string | null
  total_urls: number
  inventoried_urls: number
  failed_urls: number
  max_pages: number
  vitals_max_pages: number
  vitals_total: number
  vitals_measured: number
  /** Fase 4: ronde (kwartaal), bijv. "2026-Q4". */
  period?: string | null
  summary_stats: SummaryStats | null
  warnings: string[] | null
  error_message: string | null
  created_by: string
  created_at: string
  updated_at: string
  completed_at: string | null
}

export type AiCheck = {
  key: string
  label: string
  status: "ok" | "warning" | "error"
  message: string
  details: unknown
  /** Code van de controle in de scanlijst, bijv. "A2". Ontbreekt bij oudere backends. */
  code?: string | null
}

export type AiChecks = {
  score: number
  checks: AiCheck[]
  bots: { bot: string; label: string; allowed: boolean }[]
}

export type AgentTrace = {
  /** Fase 3: opgetelde tokens van alle AI-analyses van deze scan. */
  analysis_usage?: { input_tokens: number; output_tokens: number; calls: number }
  model?: string
  steps?: { step: number; tool: string; arguments: Record<string, unknown>; output_preview: string }[]
  usage?: { input_tokens: number; output_tokens: number }
  stopped_reason?: string
  error?: string
}

/** Ahrefs-snapshot van het domein (alleen op een fase 1-scan). */
export type AhrefsScan = {
  target: string
  country: string
  fetched_at: string
  /** Scan waarvan de data is overgenomen (herscan binnen de bewaartermijn: 0 units). */
  reused_from: string | null
  units: number
  domain: {
    domain_rating?: number | null
    refdomains?: number | null
    backlinks?: number | null
    org_traffic?: number | null
    org_keywords?: number | null
    org_keywords_1_3?: number | null
    /** Geschatte waarde van het organische verkeer, in dollarcenten per maand. */
    org_cost?: number | null
  }
  errors: string[]
  pages_with_traffic: number
  pages_with_backlinks: number
  /** URL's die Ahrefs kent maar die niet in de crawl zaten. */
  extra_urls: number
  /** URL's met verkeer of backlinks die niet (meer) werken. */
  lost_value_urls: number
}

/** Ahrefs-details per pagina; verkeer en verwijzende domeinen staan los op de pagina. */
export type AhrefsPage = {
  /** "ahrefs" = de URL zat niet in de crawl en is alleen bij Ahrefs bekend. */
  source: "crawl" | "ahrefs"
  keywords?: number
  top_keyword?: string
  top_keyword_position?: number
  top_keyword_volume?: number
  dofollow_backlinks?: number
  broken_backlinks?: { url_from: string; dr: number | null; anchor: string }[]
}

/** Het zoekwoord waarop een pagina nu het meeste organische verkeer krijgt (Ahrefs). */
export type AhrefsKeyword = {
  keyword: string
  position: number | null
  volume: number | null
  traffic: number | null
}

/** Waarom een actiepunt zwaarder weegt: de pagina heeft verkeer of backlinks. */
export type ValueBoost = { org_traffic: number | null; refdomains: number | null; from: IssueSeverity | null }

export function valueBoostOf(details: unknown): ValueBoost | null {
  if (!details || typeof details !== "object") return null
  const boost = (details as { value_boost?: unknown }).value_boost
  return boost && typeof boost === "object" ? (boost as ValueBoost) : null
}

export function formatCount(value: number | null | undefined) {
  return value == null ? "—" : value.toLocaleString("nl-NL")
}

export type LaunchScanDetail = LaunchScan & {
  ai_checks: AiChecks | null
  ahrefs?: AhrefsScan | null
  /** AI-zichtbaarheid uit ProRankTracker; ontbreekt bij scans van vóór de koppeling. */
  proranktracker?: ProRankTrackerSnapshot | null
  ai_summary: string | null
  agent_trace: AgentTrace | null
  /**
   * Browsercontrole (alleen fase 1): na de nulmeting laadt de backend elke pagina ook in een echte browser.
   * `null` = oudere nulmeting waarvoor de controle nooit is gestart; ontbreekt bij een backend zonder browsercontrole.
   */
  browser_check?: BrowserCheck | null
  /**
   * AI-beoordeling per pagina (alleen fase 1): de laatste handmatig gestarte beoordeling. `null` = nooit
   * gestart; ontbreekt bij een backend zonder AI-beoordeling.
   */
  ai_review?: AiReview | null
  /** Op de server is een Claude-sleutel ingesteld; ontbreekt bij een backend zonder AI-beoordeling. */
  ai_review_available?: boolean
}

export type AiReviewStatus = "pending" | "running" | "completed" | "failed"

/** Voortgang van een AI-beoordeling over de gekozen pagina's. */
export type AiReview = {
  status: AiReviewStatus
  /** Pagina's die al beoordeeld zijn (ook de mislukte). */
  done: number
  total: number
  /** Pagina's waarvan de beoordeling mislukte. */
  failed_pages: number
  started_at: string | null
  finished_at: string | null
  error: string | null
}

/** Uitkomst van de AI-beoordeling van één pagina, voor het label in de inventaris. */
export type PageAiReview = {
  status: "ok" | "failed"
  reviewed_at: string
  /** Aantal gevonden spel- en grammaticafouten. */
  spelling_count: number
  /** Inschatting van het AI-gehalte van de tekst. */
  ai_likelihood: "laag" | "middel" | "hoog" | null
  relevance: "goed" | "matig" | "laag" | null
}

/** Zoveel pagina's mag één AI-beoordeling hebben. */
export const AI_REVIEW_MAX_PAGES = 50

/** Alleen HTML-pagina's met status 200 kunnen worden beoordeeld (zoals de backend). */
export function canAiReview(page: Pick<LaunchScanPage, "status_code" | "content_type">): boolean {
  return page.status_code === 200 && (page.content_type ?? "").toLowerCase().includes("html")
}

/** AI-beoordeling starten voor 1 t/m 50 pagina's; 409 als er al een loopt, 400 met een leesbare melding. */
export function startAiReview(scanId: string, pageIds: string[]) {
  return apiFetch<{ ai_review: AiReview }>(`/scans/${scanId}/ai-review`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ page_ids: pageIds }),
  })
}

export type BrowserCheckStatus = "pending" | "running" | "completed" | "failed" | "skipped"

export type BrowserCheck = {
  status: BrowserCheckStatus
  /** Pagina's die al in de browser geladen zijn (ook de mislukte). */
  done: number
  total: number
  /** Pagina's die de browser niet kon laden. */
  failed_pages: number
  started_at: string | null
  finished_at: string | null
  error: string | null
}

/** Browsercontrole (opnieuw) starten; 409 als hij al loopt. */
export function startBrowserCheck(scanId: string) {
  return apiFetch<{ browser_check: BrowserCheck }>(`/scans/${scanId}/browser-check`, { method: "POST" })
}

// --- ProRankTracker: AI-zichtbaarheid ------------------------------------------

export type PrtPlatform = "aio" | "aim" | "chatgpt" | "copilot" | "gemini" | "perplexity"

/** Platformen in weergavevolgorde: eerst Google AI, dan de chatbots. */
export const PRT_PLATFORMS: { key: PrtPlatform; label: string }[] = [
  { key: "aio", label: "AI Overviews" },
  { key: "aim", label: "AI Mode" },
  { key: "chatgpt", label: "ChatGPT" },
  { key: "gemini", label: "Gemini" },
  { key: "copilot", label: "Copilot" },
  { key: "perplexity", label: "Perplexity" },
]

export const PRT_PLATFORM_LABELS = Object.fromEntries(PRT_PLATFORMS.map((p) => [p.key, p.label])) as Record<
  PrtPlatform,
  string
>

export type PrtTotals = {
  /** Score 0–100. */
  visibility: number | null
  appearances: number
  mentions: number
  links: number
  links_avg: number | null
  prompts: number
}

export type PrtPlatformStats = {
  /** Score 0–100; `null` als er op dit platform geen prompt getrackt wordt. */
  visibility: number | null
  appearances: number
  mentions: number
  links: number
  links_avg: number | null
  prompts_tracked: number
  prompts_shown: number
}

export type PrtPromptStatus = "shown" | "not_shown" | "not_added"

export type PrtPrompt = {
  prompt_id: number
  prompt: string
  location: string | null
  lang: string | null
  visibility: number | null
  appearances: number
  mentions: number
  links: number
  platforms: Record<PrtPlatform, { status: PrtPromptStatus; count: number }>
  trend: number[]
}

export type ProRankTrackerSnapshot = {
  state: "ok" | "not_configured" | "not_tracked" | "error"
  message: string | null
  /** ISO-8601. */
  fetched_at: string | null
  url_id: number | null
  url: string | null
  totals: PrtTotals | null
  platforms: Record<PrtPlatform, PrtPlatformStats> | null
  prompts: PrtPrompt[]
  errors: string[]
}

export type PrtLink = {
  url: string
  title: string | null
  rank: number | null
  kind: "link" | "citation" | null
  checked_at: string | null
  /** Link naar de eigen site van de klant. */
  is_own: boolean
}

export type PrtPlatformDetail = {
  platform: PrtPlatform
  label: string
  tracked: boolean
  mentions: { rank: number | null; total: number; counts: Record<string, number>; items: { brand: string; sentence: string }[] }
  links: { rank: number | null; total: number; items: PrtLink[] }
  answer_text: string | null
}

/** Live opgehaald antwoord van één prompt (altijd zes platformen, in weergavevolgorde). */
export type PrtPromptDetail = {
  prompt_id: number
  prompt: string
  url: string | null
  fetched_at: string
  platforms: PrtPlatformDetail[]
}

export type LaunchCustomer = {
  id: string
  name: string
  base_url: string
  domain: string
  category_name: string | null
  latest_scan: LaunchScan | null
  latest_geo_scan: LaunchScan | null
  checklist_progress: ChecklistProgress | null
  latest_content_scan: LaunchScan | null
  content_progress: ChecklistProgress | null
  /** Fase 2/3 gebaseerd op een oudere nulmeting dan de nieuwste (ook lopende). */
  geo_outdated?: boolean
  content_outdated?: boolean
  /** Fase 4: laatste scan en de voortgang van de ronde van die scan. */
  latest_quarterly_scan?: LaunchScan | null
  quarterly_progress?: ChecklistProgress | null
  quarterly_period?: string | null
  /** Livegang (fase 5): laatste scan en voortgang; null = nog niet gescand en niets afgevinkt. */
  latest_golive_scan?: LaunchScan | null
  golive_progress?: ChecklistProgress | null
  /** Sitemap-monitor: open actiepunten en de laatste sitemapwijziging (null = nog nooit gezien). */
  monitor_open_issues?: number
  monitor_changed_at?: string | null
}

export type CwvMetric = { value: number | null; rating: CwvRating | null }

export type CwvData = {
  lab?: {
    lcp: number | null
    cls: number | null
    tbt: number | null
    fcp: number | null
    si: number | null
    ttfb: number | null
    /** Totale overdrachtsgrootte in bytes (Lighthouse total-byte-weight); ontbreekt bij oudere metingen. */
    total_byte_weight?: number | null
    performance_score: number | null
  }
  field?: ({ origin_fallback: boolean; overall: CwvRating | null } & Partial<
    Record<"lcp" | "inp" | "cls" | "fcp" | "ttfb", CwvMetric>
  >) | null
  status?: CwvRating | null
  source?: "field" | "lab"
  error?: string
}

export type LaunchScanPage = {
  id: string
  url: string
  path: string
  in_sitemap: boolean
  status_code: number | null
  final_url: string | null
  redirect_chain: { url: string; status: number; location?: string; final?: boolean }[] | null
  response_time_ms: number | null
  content_type: string | null
  size_bytes: number | null
  http_version: string | null
  indexable: boolean | null
  indexability_reason: string | null
  meta_robots: string | null
  title: string | null
  title_length: number | null
  meta_description: string | null
  meta_description_length: number | null
  h1: string[] | null
  h1_count: number | null
  h2: string[] | null
  canonical: string | null
  word_count: number | null
  /** Woorden buiten nav/header/footer/aside; null = geen paginastructuur herkend (of oudere scan). */
  main_word_count: number | null
  lang: string | null
  hreflang: { lang: string; href: string }[] | null
  internal_links: number | null
  external_links: number | null
  broken_links: { url: string; status: number | null }[] | null
  images_total: number | null
  images_missing_alt: number | null
  schema_types: string[] | null
  open_graph: Record<string, string> | null
  cwv: CwvData | null
  cwv_status: CwvRating | null
  error: string | null
  page_type: string | null
  page_type_source: "rule" | "ai" | "manual" | null
  click_depth: number | null
  inlinks: number | null
  schema_all: string[] | null
  /** Ahrefs: geschat organisch verkeer per maand en aantal verwijzende domeinen. */
  org_traffic: number | null
  refdomains: number | null
  ahrefs: AhrefsPage | null
  issue_count: number
  /** Moment van de opgeslagen schema-suggestie (JSON-LD); null = nog niet gemaakt. */
  schema_suggestion_at: string | null
  /** Moment waarop het schema via Rank Math op de klantsite is gezet; null = niet geplaatst. */
  schema_placed_at: string | null
  /** Beoordeling van het huidige schemavoorstel; null = nog niet beoordeeld (of geen voorstel). */
  schema_review_status?: "approved" | "rejected" | null
  /** Eigen keuze van schema-types voor deze pagina; null = automatisch op paginatype. Ontbreekt bij een oude backend. */
  schema_target_types?: string[] | null
  /** Laatste AI-beoordeling van deze pagina; null = nooit beoordeeld. Ontbreekt bij een oude backend. */
  ai_review?: PageAiReview | null
}

export type IssueStatus = "open" | "doorgezet" | "opgelost" | "genegeerd"
export type IssueSeverity = "hoog" | "middel" | "laag"

export type LaunchScanIssue = {
  id: string
  scan_id: string
  page_id: string | null
  issue_type: string
  issue_label: string | null
  category: string
  severity: IssueSeverity
  title: string
  description: string
  recommendation: string | null
  url: string | null
  details: unknown
  status: IssueStatus
  external_provider: string | null
  external_item_id: string | null
  external_url: string | null
  pushed_at: string | null
  /** Moment waarop de opgeslagen prompt voor Claude Code is gemaakt; null = nog geen prompt. */
  fix_prompt_at: string | null
  created_at: string
  updated_at: string
  /** Code van de controle in de scanlijst, bijv. "O3.2" (of de hoofdregel zelf, "T5"). Ontbreekt bij oudere backends. */
  code?: string | null
  /** Hoofdregel in de scanlijst, bijv. "O3" met label "H1"; onbekende types vallen onder "X" / "Overig". */
  issue_group?: string | null
  issue_group_label?: string | null
  /** Blok in de scanlijst, bijv. "on-page" / "On-page". */
  section?: string | null
  section_label?: string | null
  /** Tekst van de controle in de scanlijst bij `code`, bijv. "Pagina geeft 4xx-fout". Ontbreekt bij oudere backends. */
  code_label?: string | null
}

/** Antwoord van `GET /scans/{id}/issues`. `groups` telt over de hele scan, los van de filters. */
export type LaunchScanIssueList = {
  issues: LaunchScanIssue[]
  total: number
  groups: IssueGroup[]
}

export type IssueGroup = {
  issue_type: string
  label: string
  category: string
  severity: IssueSeverity
  count: number
  open: number
  /** Monday-hoofditem voor dit type (bestaat pas na de eerste keer doorzetten). */
  monday_url: string | null
  /** Plek in de scanlijst; zie LaunchScanIssue. `group` is de hoofdregel ("O3"), `rank` de documentvolgorde. */
  code?: string | null
  group?: string | null
  group_label?: string | null
  section?: string | null
  section_label?: string | null
  rank?: number | null
  /** Zie LaunchScanIssue.code_label. */
  code_label?: string | null
  /** Actiepunten met status `open` per ernst (zelfde telling als `open`). Ontbreekt bij oudere backends. */
  open_by_severity?: Partial<Record<IssueSeverity, number>> | null
}

/** Voortgang van een checklist of fase: `done` van de `total` punten. */
export type ScanOverviewProgress = { done: number; total: number }

/**
 * Stand voor de fasebalk boven de SEO/GEO-scan (`GET /customers/{id}/scan-overview`).
 * Alles is optioneel: een oudere backend kent het endpoint niet (404) of mist velden.
 */
export type ScanOverview = {
  /** Checklist van fase 2 (GEO/SEO). null = nog geen checklist. */
  geo?: ScanOverviewProgress | null
  /** Checklist van fase 3 (content & onpage). */
  content?: ScanOverviewProgress | null
  /** Checklist van fase 4 (kwartaal), nieuwste ronde. */
  quarterly?: (ScanOverviewProgress & { period?: string | null }) | null
  /** Sitemap-monitor: staat hij aan en hoeveel punten staan er open. */
  monitor?: { enabled: boolean; open_issues: number } | null
}

/** Stand voor de fasebalk; geeft null als de backend het endpoint (nog) niet kent of het ophalen mislukt. */
export async function fetchScanOverview(customerId: string): Promise<ScanOverview | null> {
  try {
    return await apiFetch<ScanOverview>(`/customers/${encodeURIComponent(customerId)}/scan-overview`)
  } catch {
    return null
  }
}

/** Herkenning van "de scanner werd tegengehouden" in de losse meldingen van oudere scans. */
const BLOCKED_WARNING_PATTERNS = [/verbreekt de verbinding met de scanner \(/i, /wordt waarschijnlijk geblokkeerd/i]

/**
 * Is de scanner door de website tegengehouden? Leest eerst `summary_stats.blocked`; bij oudere scans de
 * tekst van de meldingen. `text` is de melding die erbij hoort (voor de vaste regel in de scanregel).
 */
export function scanBlockedInfo(
  scan: Pick<LaunchScan, "summary_stats" | "warnings">
): { pages: number | null; total: number | null; text: string | null } | null {
  const text = scan.warnings?.find((w) => BLOCKED_WARNING_PATTERNS.some((p) => p.test(w))) ?? null
  const blocked = scan.summary_stats?.blocked
  if (blocked && blocked.pages > 0) return { pages: blocked.pages, total: blocked.total, text }
  return text ? { pages: null, total: null, text } : null
}

/** Meldingen van de scan zonder de melding over de tegengehouden scanner (die krijgt een vaste regel). */
export function otherScanWarnings(scan: Pick<LaunchScan, "summary_stats" | "warnings">): string[] {
  const blockedText = scanBlockedInfo(scan)?.text
  return (scan.warnings ?? []).filter((w) => w !== blockedText)
}

/** Velden die per pagina met de vorige nulmeting worden vergeleken (`GET /scans/{id}/changes`). */
export type ScanChangeField =
  | "title"
  | "meta_description"
  | "h1"
  | "canonical"
  | "redirect_target"
  | "indexable"
  | "word_count"

/** Waarde van `field` op het changes-endpoint: een veld, of alleen nieuwe/verdwenen pagina's. */
export type ScanChangeFilter = ScanChangeField | "new" | "removed"

export type ScanChangeValue = string | number | boolean | null

export type ScanPageChange = {
  field: ScanChangeField
  code: string | null
  label: string
  old: ScanChangeValue
  new: ScanChangeValue
  /** Alleen bij `indexable`: waarom de pagina niet indexeerbaar is. */
  reason?: string | null
}

export type ScanChangedPage = {
  url: string
  path: string
  /** `new`: alleen in deze scan; `removed`: alleen in de vorige. Bij beide is `changes` leeg. */
  kind: "changed" | "new" | "removed"
  changes: ScanPageChange[]
}

/** Sitebreed onderdeel; alleen aanwezig als beide scans een waarde hebben. */
export type ScanSiteChange = {
  field: "robots_txt" | "sitemap_urls"
  code: string | null
  label: string
  changed: boolean
  /** robots_txt: toegevoegde en verwijderde regels. */
  added?: string[]
  removed?: string[]
  /** sitemap_urls: aantal URL's in de vorige en deze scan. */
  old?: number | null
  new?: number | null
  diff?: number | null
}

export type ScanChanges = {
  /** `null` als er geen eerdere voltooide nulmeting is; dan zijn `site` en `pages` leeg. */
  previous_scan: { id: string; completed_at: string | null; pages: number } | null
  summary: {
    pages_changed: number
    pages_new: number
    pages_removed: number
    /** Alle velden in vaste volgorde, ook met `count` 0. */
    by_field: { field: ScanChangeField; code: string | null; label: string; count: number }[]
  }
  site: ScanSiteChange[]
  /** Aantal pagina's dat aan het filter voldoet; `pages` is de gevraagde bladzijde. */
  total: number
  pages: ScanChangedPage[]
}

export const API_BASE = "/api/launch-checklist"

/** Fout van de backend, met de HTTP-status (bijv. 409: loopt al). */
export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
    this.name = "ApiError"
  }
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, { cache: "no-store", ...init })
  const payload = (await response.json().catch(() => null)) as (T & { error?: string }) | null
  if (!response.ok) {
    throw new ApiError(payload?.error?.trim() || "Er ging iets mis.", response.status)
  }
  return payload as T
}

export type FixPromptResponse = {
  prompt: string
  generated_at: string
  /** True = de opgeslagen prompt, zonder nieuwe modelaanroep. */
  cached: boolean
}

/**
 * Prompt voor Claude Code bij één actiepunt. Zonder `regenerate` geeft de backend de opgeslagen
 * prompt terug als die er is; anders maakt het model een nieuwe (synchroon, kan even duren).
 */
export function createFixPrompt(issueId: string, regenerate = false) {
  return apiFetch<FixPromptResponse>(`/issues/${issueId}/fix-prompt`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ regenerate }),
  })
}

export type SchemaMarkupResponse = {
  /** Volledig `<script type="application/ld+json">`-blok; "" als `nothing_missing`. */
  script: string
  /** Schema-types in het blok. */
  types: string[]
  /** Plaatshouders die nog ingevuld moeten worden vóór plaatsen. */
  placeholders: string[]
  /** Korte toelichting; kan leeg zijn. */
  notes: string
  /** Validatieproblemen als leesbare regels. */
  problems: string[]
  generated_at: string
  /** True = de opgeslagen versie, zonder nieuwe modelaanroep. */
  cached: boolean
  /** True = het verwachte schema staat er al; er is niets gemaakt of opgeslagen. */
  nothing_missing: boolean
  /** Types die al op de pagina staan en niet in het blok zijn herhaald; [] bij een oude opgeslagen versie. */
  existing_types: string[]
  /** Plaatsing via Rank Math op de klantsite; null = niet geplaatst. Kan ook bij `nothing_missing` gevuld zijn. */
  placement: SchemaPlacement | null
  /** True = het schema kan via Rank Math op de klantsite gezet worden. */
  can_place: boolean
  /** Waarom plaatsen niet kan; "" als `can_place` true is. */
  place_blocked_reason: string
  /** Standaardtypes van Rank Math die bij plaatsen voor deze pagina vervallen; [] als geen of onbekend. */
  replaces_default_types: string[]
  /** Beoordeling van het huidige voorstel; opnieuw genereren zet hem terug op "pending". */
  review_status: SchemaReviewStatus
  reviewed_at: string | null
  // De velden hieronder ontbreken bij een oude backend; de weergave moet zonder ze werken.
  /** Types waarvoor het voorstel is gemaakt (of gemaakt zou worden). */
  target_types?: string[]
  /** "manual" = eigen keuze per pagina; "auto" = afgeleid van het paginatype. */
  target_types_source?: SchemaTargetTypesSource
  /** True = er is een voorstel, maar de typekeuze is daarna gewijzigd; opnieuw genereren nodig. */
  stale?: boolean
  /** Aanbevolen eigenschappen die niet in te vullen waren, als "Type.eigenschap". */
  omitted?: string[]
  /** Alle entiteiten van de pagina zoals die na plaatsen worden: bestaand, nieuw en wat vervalt. */
  page_graph?: SchemaGraphEntity[]
  /** Compleet `<script>`-blok met bestaand plus nieuw (zonder wat vervalt); "" als onbekend. */
  full_script?: string
  /** True = het nieuwe blok is handmatig bewerkt (na het genereren). */
  edited?: boolean
  /** Moment van de laatste handmatige bewerking; null als niet bewerkt. */
  edited_at?: string | null
}

export type SchemaTargetTypesSource = "manual" | "auto"

export type SchemaGraphEntity = {
  types: string[]
  id: string | null
  /** existing = staat al op de pagina; new = in het nieuwe blok; lapses = standaardschema dat bij plaatsen vervalt. */
  status: "existing" | "new" | "lapses"
  properties: string[]
}

export type SchemaReviewStatus = "pending" | "approved" | "rejected"

/** Maximaal aantal eigen schema-types per pagina (zelfde grens als de backend). */
export const MAX_SCHEMA_TARGET_TYPES = 8

/**
 * Zet de eigen keuze van schema-types voor één of meer pagina's (max. 200) in één aanvraag; `null` = terug
 * naar automatisch op paginatype. Een bestaand voorstel blijft staan en is daarna `stale` tot het opnieuw
 * gemaakt is.
 */
export function setSchemaTargetTypes(scanId: string, pageIds: string[], types: string[] | null) {
  return apiFetch<{ updated: number; pages: { page_id: string; schema_target_types: string[] | null }[] }>(
    `/scans/${scanId}/schema-markup/target-types`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ page_ids: pageIds, types }),
    }
  )
}

export type SchemaOverviewItem = {
  page_id: string
  url: string
  path: string
  title: string | null
  page_type: string | null
  /** null = nog geen voorstel opgeslagen. */
  result: SchemaMarkupResponse | null
}

export type SchemaPlacement = {
  placed_at: string
  /** True = de types zijn teruggevonden in de HTML van de pagina. */
  verified: boolean
  /** False = het voorstel is na het plaatsen opnieuw gegenereerd. */
  current: boolean
  site_name: string
  post_id: number
}

/**
 * JSON-LD-schema voor één pagina van een scan. Zonder `regenerate` geeft de backend de opgeslagen
 * versie terug als die er is; anders maakt het model een nieuwe (synchroon, kan even duren).
 */
export function createSchemaMarkup(scanId: string, pageId: string, regenerate = false) {
  return apiFetch<SchemaMarkupResponse>(`/scans/${scanId}/pages/${pageId}/schema-markup`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ regenerate }),
  })
}

/**
 * Zet het opgeslagen schema via Rank Math op de live pagina van de klantsite. Met `requireApproved`
 * weigert de backend (400) als het huidige voorstel niet door een mens is goedgekeurd.
 */
export function placeSchemaMarkup(scanId: string, pageId: string, options?: { requireApproved?: boolean }) {
  return apiFetch<SchemaMarkupResponse>(`/scans/${scanId}/pages/${pageId}/schema-markup/place`, {
    method: "POST",
    ...(options?.requireApproved
      ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify({ require_approved: true }) }
      : {}),
  })
}

/** Keurt het huidige schemavoorstel goed of af, of zet de beoordeling terug ("pending"). */
export function reviewSchemaMarkup(scanId: string, pageId: string, status: SchemaReviewStatus) {
  return apiFetch<SchemaMarkupResponse>(`/scans/${scanId}/pages/${pageId}/schema-markup/review`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status }),
  })
}

/**
 * Slaat een handmatig bewerkt nieuw blok op (kale JSON; een `<script>`-omhulsel mag ook). De backend rekent
 * types, plaatshouders en problemen opnieuw uit; een beoordeling gaat terug naar "pending" en een bestaande
 * plaatsing is daarna niet meer `current`. 400 met een melding bij ongeldige JSON of een blok zonder entiteiten.
 */
export function saveSchemaMarkupContent(scanId: string, pageId: string, jsonld: string) {
  return apiFetch<SchemaMarkupResponse>(`/scans/${scanId}/pages/${pageId}/schema-markup/content`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ jsonld }),
  })
}

/** Opgeslagen schemavoorstellen voor meerdere pagina's (max. 200), zonder modelaanroep. */
export function fetchSchemaOverview(scanId: string, pageIds: string[]) {
  return apiFetch<{ items: SchemaOverviewItem[] }>(`/scans/${scanId}/schema-markup/overview`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ page_ids: pageIds }),
  })
}

/** Haalt het geplaatste schema weer uit Rank Math op de live pagina; daarna is `placement` null. */
export function removeSchemaMarkup(scanId: string, pageId: string) {
  return apiFetch<SchemaMarkupResponse>(`/scans/${scanId}/pages/${pageId}/schema-markup/place`, {
    method: "DELETE",
  })
}

export const STATUS_LABELS: Record<ScanStatus, string> = {
  pending: "In de wachtrij",
  discovering: "Sitemap ophalen",
  inventory: "Site-inventaris",
  vitals: "Core Web Vitals meten",
  analyzing: "AI-analyse",
  fetching: "Pagina's ophalen",
  linking: "Paginatypes & linkgraaf",
  checking: "Checklist controleren",
  completed: "Voltooid",
  failed: "Mislukt",
  canceled: "Geannuleerd",
}

export const SEVERITY_LABELS: Record<IssueSeverity, string> = {
  hoog: "Hoog",
  middel: "Middel",
  laag: "Laag",
}

export const CATEGORY_LABELS: Record<string, string> = {
  techniek: "Techniek",
  "on-page": "On-page",
  content: "Content",
  performance: "Performance",
  ai: "AI-vindbaarheid",
  schema: "Schema.org",
  entiteit: "Entiteit & vertrouwen",
}

export const ISSUE_STATUS_LABELS: Record<IssueStatus, string> = {
  open: "Open",
  doorgezet: "Doorgezet",
  opgelost: "Opgelost",
  genegeerd: "Genegeerd",
}

export const CWV_LABELS: Record<CwvRating, string> = {
  good: "Goed",
  needs_improvement: "Verbeteren",
  poor: "Slecht",
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—"
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return "—"
  return new Intl.DateTimeFormat("nl-NL", { dateStyle: "medium", timeStyle: "short" }).format(date)
}

// --- fase 2: GEO/SEO-checklist ---------------------------------------------

export type ChecklistProgress = { done: number; total: number; percent: number }

export type AutoStatus = "ok" | "warning" | "error" | "nvt" | "unknown" | "info"
export type ManualStatus = "open" | "afgerond" | "nvt"
export type EffectiveStatus = "done" | "open" | "nvt"

export type ChecklistAuto = {
  status: AutoStatus
  message: string
  evidence: string[]
  details: unknown
}

export type ChecklistItem = {
  key: string
  label: string
  description: string | null
  mode: "auto" | "manual" | "hybrid"
  applies_to: "all" | "webshop"
  priority: "hoog" | "normaal" | "laag"
  auto: ChecklistAuto | null
  manual_status: ManualStatus | null
  note: string | null
  updated_at: string | null
  external_url: string | null
  pushed_at: string | null
  effective: EffectiveStatus
  f1_issue_types: string[]
  /** Code in de scanlijst, bijv. "S3.5" of de hoofdregel zelf ("B1"); null als onbekend (Livegang). */
  code: string | null
  /** Hoofdregel in de scanlijst, bijv. "S3"; null als onbekend. */
  group: string | null
  /** Naam van de hoofdregel, bijv. "Inhoud van de sitemap". */
  group_label: string | null
  /** Fase 1-hoofdregels bij `f1_issue_types` (uniek, volgorde van de scanlijst), bijv. ["T1", "T3"]. */
  f1_groups: string[]
}

/** Actiepunten van de nulmeting (fase 1), gefilterd op een hoofdregel uit de scanlijst. */
export function phase1IssuesHref(customerId: string, group: string): string {
  const params = new URLSearchParams({ tab: "issues", hoofdregel: group })
  return `/dashboard/livegang/seo-geo/${encodeURIComponent(customerId)}/nulmeting?${params}`
}

export type ChecklistSection = {
  key: string
  label: string
  items: ChecklistItem[]
  done: number
  total: number
}

export type Checklist = ChecklistProgress & {
  customer_id: string
  customer_name: string
  base_url: string
  scan: LaunchScan | null
  source_scan_id: string | null
  is_webshop: boolean
  webshop_detected: boolean | null
  webshop_override: boolean | null
  webshop_reasons: string[]
  page_types: Record<string, number>
  generated_at: string | null
  sections: ChecklistSection[]
}

// --- Fase 3: content & onpage ------------------------------------------------

/** Welke checklist: fase 2 (GEO/SEO), fase 3 (content & onpage), fase 4 (kwartaal) of livegang. */
export type ChecklistPath = "checklist" | "content-checklist" | "quarterly-checklist" | "golive-checklist"

export type ContentSummary = {
  pages_fetched: number
  pages_with_problems: number
  pages_analysed: number
  suggestions_open: number
}

export type ContentChecklist = ChecklistProgress & {
  customer_id: string
  customer_name: string
  base_url: string
  scan: LaunchScan | null
  source_scan_id: string | null
  page_types: Record<string, number>
  generated_at: string | null
  gap_analyzed_at: string | null
  summary: ContentSummary | null
  max_pages_per_analysis: number
  sections: ChecklistSection[]
}

export type AnalysisStatus = "none" | "queued" | "running" | "done" | "failed"
export type SuggestionStatus = "open" | "overgenomen" | "afgewezen"

export type ContentCheck = { status: AutoStatus; message: string; details?: unknown }

/** Eén <a>-tag naar een kapot of doorverwezen doel; `href` zoals hij in de HTML staat. */
export type LinkAnchor = { text: string; href: string; in_content: boolean }

/** Kapotte of doorverwezen interne link (`c3_redirects_404`). Oudere scans hebben geen `anchors`. */
export type LinkProblem = {
  url: string
  text: string
  status: number | null
  final_url?: string | null
  final_status?: number | null
  in_content?: boolean
  anchors?: LinkAnchor[]
}

export type RedirectDetails = {
  broken?: LinkProblem[]
  redirects?: LinkProblem[]
  broken_total?: number
  redirects_total?: number
}

export type ImageProblem = {
  src: string
  filename: string
  alt: string | null
  missing_alt: boolean
  generic_filename: boolean
}

export type InternalLinkDetails = {
  generic?: { url: string; text: string }[]
  /** F12.2: links in de tekst zonder ankertekst (sinds ronde 4). */
  without_text?: { url: string; text: string }[]
}

export type ContentSuggestion = {
  id: string
  scan_id: string
  content_page_id: string | null
  page_url: string | null
  item_key: string
  item_label: string
  agent: string
  title: string | null
  current_value: string | null
  proposed_value: string
  rationale: string | null
  details: { ref?: string; length?: number; pixels?: number; trimmed_from?: string } | null
  status: SuggestionStatus
  /** Eigen aanpassing van het voorstel; null = het AI-voorstel geldt. */
  edited_value: string | null
  edited_at: string | null
  /**
   * Akkoord van de klant via een gedeeld voorstel. Alleen gevuld in de content-page-detail en in de
   * secties (`/content-pages/{id}/sections`); elders null of afwezig.
   */
  client_approval?: ClientApproval | null
  created_at: string
  updated_at: string
}

/** Akkoord van de klant op een punt uit een gedeeld voorstel. */
export type ClientApproval = { proposal_id: string; approved_at: string | null }

/** De tekst die geldt: de eigen aanpassing als die er is, anders het AI-voorstel. */
export function effectiveValue(s: ContentSuggestion): string {
  return s.edited_value?.trim() ? s.edited_value : s.proposed_value
}

export type ContentPage = {
  id: string
  url: string
  path: string
  page_type: string | null
  title: string | null
  meta_description: string | null
  word_count: number | null
  /** Woorden zonder site-brede blokken (reviews, projecten); null = nog niet berekend. */
  own_word_count: number | null
  problem_count: number
  checks: Record<string, ContentCheck>
  analysis_status: AnalysisStatus
  analysis_error: string | null
  focus_keyword: string | null
  intent: string | null
  keyword_source: string | null
  ahrefs_keyword: AhrefsKeyword | null
  analyzed_at: string | null
  suggestions_open: number
  suggestions_total: number
  /** Checklistpunten waarvoor deze pagina open AI-voorstellen heeft. */
  suggestion_items: string[]
}

export type ContentPageDetail = ContentPage & {
  headings: { level: number; text: string }[] | null
  first_paragraph: string | null
  readability: string | null
  images_total: number
  links_total: number
  suggestions: ContentSuggestion[]
}

export const ANALYSIS_STATUS_LABELS: Record<AnalysisStatus, string> = {
  none: "Niet geanalyseerd",
  queued: "In wachtrij",
  running: "Bezig…",
  done: "Geanalyseerd",
  failed: "Mislukt",
}

export const SUGGESTION_STATUS_LABELS: Record<SuggestionStatus, string> = {
  open: "Open",
  overgenomen: "Overgenomen",
  afgewezen: "Afgewezen",
}

export const AGENT_LABELS: Record<string, string> = {
  content_meta: "Meta",
  content_text: "Tekst & structuur",
  content_trust: "Vertrouwen & conversie",
  content_links: "Links & afbeeldingen",
  content_gap: "Contentgap",
}

export const INTENTS = ["informatief", "commercieel", "transactioneel", "navigatie", "lokaal"] as const

export const KEYWORD_SOURCE_LABELS: Record<string, string> = {
  ai: "AI",
  manual: "Handmatig",
  ahrefs: "Ahrefs",
}

/** Focuszoekwoord handmatig vastleggen; leeg = weer automatisch (Ahrefs-ranking, anders de AI). */
export function updatePageKeyword(scanId: string, pageId: string, focus_keyword: string, intent: string | null) {
  return apiFetch<ContentPageDetail>(`/scans/${scanId}/content-pages/${pageId}/keyword`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ focus_keyword, intent }),
  })
}

export function updateSuggestionStatus(id: string, status: SuggestionStatus) {
  return apiFetch<ContentSuggestion>(`/suggestions/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status }),
  })
}

/** Voorstel aanpassen vóór het naar de klant gaat; null of leeg = terug naar het AI-voorstel. */
export function updateSuggestionValue(id: string, value: string | null) {
  return apiFetch<ContentSuggestion>(`/suggestions/${id}/value`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ value }),
  })
}

export const PAGE_TYPE_LABELS: Record<string, string> = {
  home: "Homepage",
  dienst: "Dienstpagina",
  landing: "Landingspagina",
  product: "Productpagina",
  categorie: "Categoriepagina",
  blog: "Blog / artikel",
  vacature: "Vacature",
  over_ons: "Over ons / team",
  contact: "Contact",
  overzicht: "Overzichtspagina",
  archief: "Archief",
  juridisch: "Juridisch",
  overig: "Overig",
}

/** Verwachte schema-types per paginatype (zelfde logica als de backend-checks). */
export const EXPECTED_SCHEMA: Record<string, string[]> = {
  home: ["Organization", "WebSite"],
  dienst: ["Service", "BreadcrumbList"],
  landing: ["Service", "BreadcrumbList"],
  product: ["Product", "Brand", "BreadcrumbList"],
  categorie: ["ItemList", "BreadcrumbList"],
  blog: ["BlogPosting|Article", "Person", "BreadcrumbList"],
  vacature: ["JobPosting", "BreadcrumbList"],
  over_ons: ["Person", "BreadcrumbList"],
  contact: ["BreadcrumbList"],
}

export const AUTO_STATUS_LABELS: Record<AutoStatus, string> = {
  ok: "In orde",
  warning: "Aandacht",
  error: "Probleem",
  nvt: "N.v.t.",
  unknown: "Onbekend",
  info: "Handmatig",
}

export const MANUAL_STATUS_LABELS: Record<ManualStatus, string> = {
  open: "Open",
  afgerond: "Afgerond",
  nvt: "N.v.t.",
}

export const MODE_LABELS: Record<ChecklistItem["mode"], string> = {
  auto: "Automatisch",
  manual: "Handmatig",
  hybrid: "Hint + handmatig",
}

// --- Monday ---------------------------------------------------------------

export type MondaySettings = {
  token_configured: boolean
  folder_name: string
  board_id: string | null
  board_url: string | null
  board_name: string | null
  board_error: string | null
}

type MondayPushResponse = {
  board_url: string | null
  pushed: number
  skipped: number
  failed: number
  outcomes: { ref: string; status: "pushed" | "skipped" | "failed"; message: string | null; external_url: string | null }[]
}

export type MondayPushSummary = {
  pushed: number
  skipped: number
  failed: number
  /** Unieke meldingen van mislukte punten en waarschuwingen. */
  messages: string[]
  board_url: string | null
}

export type MondayPushTarget =
  | { kind: "issues" }
  | { kind: "checklist"; customerId: string; path?: ChecklistPath; period?: string }

/** De backend accepteert maximaal dit aantal punten per request. */
const MONDAY_BATCH_SIZE = 25
/** Afgevuurd na elke wijziging aan de Monday-koppeling (bord aangemaakt, punten doorgezet). */
export const MONDAY_CHANGED_EVENT = "livegang:monday-changed"

function notifyMondayChanged() {
  if (typeof window !== "undefined") window.dispatchEvent(new Event(MONDAY_CHANGED_EVENT))
}

const JSON_HEADERS = { "Content-Type": "application/json" }

export function fetchMondaySettings(customerId: string) {
  return apiFetch<MondaySettings>(`/customers/${customerId}/monday`)
}

export async function createMondayBoard(customerId: string) {
  const result = await apiFetch<MondaySettings>(`/customers/${customerId}/monday/board`, { method: "POST", headers: JSON_HEADERS, body: "{}" })
  notifyMondayChanged()
  return result
}

/** Koppel een bestaand bord (id of URL); `null` ontkoppelt. */
export async function linkMondayBoard(customerId: string, board: string | null) {
  const result = await apiFetch<MondaySettings>(`/customers/${customerId}/monday`, {
    method: "PATCH",
    headers: JSON_HEADERS,
    body: JSON.stringify({ board }),
  })
  notifyMondayChanged()
  return result
}

// --- Search Console ---------------------------------------------------------

export type SearchConsoleSettings = {
  /** Of de GSC_*-instellingen in de backend zijn gezet. */
  configured: boolean
  /** De property die de fase 4-scan gebruikt. */
  property: string | null
  property_source: "manual" | "auto" | null
  /** Properties die bij het domein passen, beste eerst. */
  candidates: string[]
  /** Alle properties waar het Google-account bij kan. */
  properties: { site_url: string; permission: string }[]
  error: string | null
}

export function fetchSearchConsoleSettings(customerId: string, refresh = false) {
  return apiFetch<SearchConsoleSettings>(`/customers/${customerId}/search-console${refresh ? "?refresh=true" : ""}`)
}

/** Kies de property van de klant; null = weer automatisch op domein. */
export function setSearchConsoleProperty(customerId: string, property: string | null) {
  return apiFetch<SearchConsoleSettings>(`/customers/${customerId}/search-console`, {
    method: "PATCH",
    headers: JSON_HEADERS,
    body: JSON.stringify({ property }),
  })
}

// --- Bing Webmaster ---------------------------------------------------------

export type BingWebmasterSettings = {
  /** Of er een API-key of OAuth-client in de backend is ingesteld. */
  configured: boolean
  /** "api_key" (lokaal testen) wint van "oauth". */
  mode: "api_key" | "oauth" | null
  /** Of de koppelknop kan werken (OAuth-client ingesteld). */
  oauth_available: boolean
  /** Of er een werkende koppeling is. Eén koppeling geldt voor alle klanten. */
  connected: boolean
  connected_at: string | null
  /** De site van deze klant in het Bing-account, als die er (al dan niet geverifieerd) staat. */
  site: string | null
  site_state: "linked" | "not_linked" | "not_verified" | null
  /** Aantal geverifieerde sites in het Bing-account. */
  sites_total: number | null
  error: string | null
}

export function fetchBingWebmasterSettings(customerId: string, refresh = false) {
  return apiFetch<BingWebmasterSettings>(`/customers/${customerId}/bing-webmaster${refresh ? "?refresh=true" : ""}`)
}

/** Verwijdert de OAuth-koppeling (voor alle klanten). */
export function disconnectBingWebmaster() {
  return apiFetch<{ connected: boolean }>("/bing-webmaster/connection", { method: "DELETE" })
}

/** Start de OAuth-flow; na toestemming komt de gebruiker terug op fase 4 van deze klant. */
export function bingWebmasterConnectUrl(customerId: string) {
  return `/api/bing-webmaster/connect?customer=${encodeURIComponent(customerId)}`
}

/**
 * Ruimt koppelingen op naar items die in Monday verwijderd zijn, zodat die
 * punten weer als niet-doorgezet verschijnen. Geeft het aantal opgeruimde
 * koppelingen terug; een fout hier mag de pagina niet blokkeren.
 */
export async function syncMondayLinks(customerId: string): Promise<number> {
  try {
    const result = await apiFetch<{ cleared: number }>(`/customers/${customerId}/monday/sync`, {
      method: "POST",
      headers: JSON_HEADERS,
      body: "{}",
    })
    return result.cleared
  } catch {
    return 0
  }
}

/**
 * Zet punten in batches door naar Monday. Stopt bij de eerste batch die als
 * geheel mislukt; wat al doorgezet is blijft staan en staat in de samenvatting.
 */
export async function pushToMonday(
  target: MondayPushTarget,
  refs: string[],
  onProgress?: (done: number, total: number) => void
): Promise<MondayPushSummary> {
  const summary: MondayPushSummary = { pushed: 0, skipped: 0, failed: 0, messages: [], board_url: null }
  const messages = new Set<string>()
  const path =
    target.kind === "issues"
      ? "/issues/push-monday"
      : `/customers/${target.customerId}/${target.path ?? "checklist"}/push-monday${periodQuery(target.period)}`
  const bodyKey = target.kind === "issues" ? "issue_ids" : "item_keys"
  try {
    for (let start = 0; start < refs.length; start += MONDAY_BATCH_SIZE) {
      const batch = refs.slice(start, start + MONDAY_BATCH_SIZE)
      onProgress?.(start, refs.length)
      let response: MondayPushResponse
      try {
        response = await apiFetch<MondayPushResponse>(path, {
          method: "POST",
          headers: JSON_HEADERS,
          body: JSON.stringify({ [bodyKey]: batch }),
        })
      } catch (err) {
        summary.failed += refs.length - start
        messages.add((err as Error).message)
        break
      }
      summary.pushed += response.pushed
      summary.skipped += response.skipped
      summary.failed += response.failed
      summary.board_url = response.board_url ?? summary.board_url
      for (const outcome of response.outcomes) {
        if (outcome.message && (outcome.status === "failed" || outcome.status === "pushed")) messages.add(outcome.message)
      }
    }
  } finally {
    summary.messages = [...messages]
    notifyMondayChanged()
  }
  return summary
}

export function describeMondayPush(summary: MondayPushSummary): string {
  const parts = [`${summary.pushed} doorgezet`]
  if (summary.skipped) parts.push(`${summary.skipped} al doorgezet`)
  if (summary.failed) parts.push(`${summary.failed} mislukt`)
  return `Monday: ${parts.join(" · ")}.`
}

// --- Fase 4: kwartaal GEO-werkzaamheden ----------------------------------------

/** Query-deel voor een ronde (leeg = huidige ronde, die kiest de backend). */
export function periodQuery(period: string | null | undefined): string {
  return period ? `?period=${encodeURIComponent(period)}` : ""
}

export type QuarterlyPeriodOption = { period: string; label: string; scanned: boolean }

export type AiCheckChange = {
  key: string
  label: string
  before: AiCheck["status"] | null
  after: AiCheck["status"]
  message: string | null
  change: "better" | "worse" | "same" | "new"
}

export type IssueChange = {
  issue_type: string
  label: string
  category: string
  /** null bij een nieuwe controle die de basis-scan nog niet deed (comparable false). */
  before: number | null
  after: number
  delta: number | null
  /** Ontbreekt bij scans van vóór de regelset-versie: dan altijd vergelijkbaar. */
  comparable?: boolean
}

export type AhrefsMetricChange = {
  key: string
  label: string
  before: number | null
  after: number | null
  delta: number | null
}

export type RankingRow = {
  keyword: string
  before: number | null
  after: number | null
  /** Positief = gestegen. */
  delta: number | null
  url: string | null
  checked_at: string | null
}

export type QuarterlyComparison = {
  base: { scan_id: string; phase: number; period: string | null; label: string; completed_at: string | null } | null
  ai: { before: number | null; after: number | null; checks: AiCheckChange[]; improved: number; worsened: number }
  /** Totalen zonder nieuwe controles; `not_compared` = hun aantal actiepunten in deze ronde. */
  issues: { before: number; after: number; not_compared?: number; rows: IssueChange[] }
  pages: { before: number; after: number; new: number; removed: number; broken: number; new_examples: string[] }
  ahrefs: {
    metrics: AhrefsMetricChange[]
    fetched_before: string | null
    fetched_after: string | null
    /** Zelfde Ahrefs-meting als de basis (hergebruikt binnen de bewaartermijn). */
    same_snapshot?: boolean
    lost_value_urls: number | null
  } | null
  rankings: {
    keywords: number
    top3: number
    top10: number
    improved: number
    declined: number
    compared: number
    last_checked_at: string | null
    rows: RankingRow[]
  } | null
  /** Search Console: meetperiode t.o.v. de periode ervoor. null = niet gekoppeld of geen data. */
  search_console?: QuarterlySearchConsole | null
  /** Bing Webmaster. Ontbreekt bij scans van vóór de koppeling; zonder site in het account alleen `state` en `message`. */
  bing_webmaster?: QuarterlyBingWebmaster | null
}

export type BingState =
  | "ok"
  | "not_configured"
  | "not_connected"
  | "token_expired"
  | "site_not_linked"
  | "site_not_verified"
  | "error"

export type BingMetricChange = {
  key: "clicks" | "impressions" | "ctr"
  label: string
  /** Periode ervoor; null als de geschiedenis van Bing die niet dekt. */
  before: number | null
  after: number | null
  delta: number | null
  pct: number | null
}

export type BingSitemap = {
  url: string
  status: string
  type: string
  url_count: number
  last_crawled: string | null
  submitted: string | null
  state: "ok" | "pending" | "error"
}

export type BingCrawlIssue = {
  url: string
  http_code: number | null
  in_links: number
  issues: { key: string; label: string }[]
  /** Serverfout, malware of een belangrijke URL die geblokkeerd is. */
  severe: boolean
}

export type QuarterlyBingWebmaster = {
  state: BingState
  /** Uitleg als er geen data is (niet gekoppeld, site niet in het account). */
  message: string | null
  site: string | null
  auth_mode: "api_key" | "oauth" | null
  has_data: boolean
  fetched_at: string | null
  // De velden hieronder zijn er alleen bij state "ok".
  period?: GscSpan
  previous?: GscSpan
  has_performance?: boolean
  metrics?: BingMetricChange[]
  queries?: GscMovers
  pages?: GscMovers
  index?: {
    date: string | null
    in_index: {
      before: number | null
      after: number | null
      delta: number | null
      pct: number | null
      before_date: string | null
      /** "bing": begin van de meetperiode; "base": de vorige ronde. */
      before_source: "bing" | "base" | null
    }
    in_links: number | null
    /** Aantal door Bing gecrawlde pagina's in de meetperiode. */
    crawled_pages: number | null
    /** Stand van de crawl op de laatste dag (2xx, redirects, fouten, geblokkeerd). */
    status: { key: string; label: string; value: number | null }[]
  } | null
  crawl_issues?: { total: number; rows: BingCrawlIssue[] } | null
  sitemaps?: { total: number; with_errors: number; pending: number; rows: BingSitemap[] } | null
}

/**
 * Details van het checklistpunt `c4_bing_webmaster`. Alleen bij `state: "ok"` zijn de overige
 * velden gevuld; zonder koppeling ontbreekt ook `site`. `sitemaps` bevat alleen sitemaps met een fout.
 */
export type BingWebmasterDetails = {
  state: BingState | "no_data"
  site?: string | null
  index_drop_pct?: number | null
  clicks_drop_pct?: number | null
  malware?: number
  server_errors?: number
  no_sitemap?: boolean
  sitemaps?: BingSitemap[]
  crawl_issues_total?: number
  crawl_issues?: BingCrawlIssue[]
}

export type GscSpan = { start: string; end: string; days: number }

export type GscMetricChange = {
  key: "clicks" | "impressions" | "ctr" | "position"
  label: string
  /** Periode ervoor. */
  before: number | null
  /** Meetperiode. */
  after: number | null
  delta: number | null
  pct: number | null
  last_year: number | null
  pct_last_year: number | null
}

/** Zoekopdracht of pagina; `key` is de zoekopdracht of de URL. Vorige waarden zijn null als ze onbekend zijn. */
export type GscRow = {
  key: string
  clicks: number | null
  impressions: number | null
  ctr: number | null
  position: number | null
  clicks_prev: number | null
  impressions_prev: number | null
  position_prev: number | null
  delta?: number
}

export type GscMovers = { total: number; top: GscRow[]; risers: GscRow[]; fallers: GscRow[] }

export type GscSitemap = {
  path: string
  last_submitted: string | null
  last_downloaded: string | null
  is_pending: boolean
  is_index: boolean
  errors: number
  warnings: number
  submitted: number
}

export type GscNotIndexed = {
  url: string
  /** "blocked": door iets op de site; "not_indexed": (nog) niet opgenomen zonder harde oorzaak. */
  state: "blocked" | "not_indexed"
  reason: string | null
  last_crawl_time: string | null
  google_canonical: string | null
  link: string | null
}

export type QuarterlySearchConsole = {
  property: string
  property_source: "manual" | "auto" | null
  period: GscSpan
  previous: GscSpan
  last_year: GscSpan
  has_performance: boolean
  metrics: GscMetricChange[]
  queries: GscMovers
  pages: GscMovers
  sitemaps: { total: number; with_errors: number; with_warnings: number; rows: GscSitemap[] } | null
  inspection: {
    requested: number
    /** Aantal indexeerbare pagina's dat in aanmerking kwam; ontbreekt bij oudere scans. */
    eligible?: number | null
    checked: number
    indexed: number
    /** Alle indexeerbare pagina's zijn geïnspecteerd. */
    complete?: boolean
    not_indexed: GscNotIndexed[]
    /** Pagina's waarop Google rich results heeft gevonden. */
    with_rich_results?: number
    /** Alleen pagina's met een melding, fouten eerst. */
    rich_results?: GscRichResultRow[]
  } | null
  fetched_at: string | null
}

/** Rich-results-meldingen van één URL volgens de URL-inspectie. */
export type GscRichResultRow = {
  url: string
  link: string | null
  types: string[]
  /** Aantal meldingen met severity "ERROR". */
  errors: number
  issues: { type: string; item: string | null; message: string; severity: "ERROR" | "WARNING" | string }[]
}

/** Details van het checklistpunt `c4_search_console`. */
export type SearchConsoleDetails = {
  property: string | null
  clicks_drop_pct: number | null
  sitemaps: GscSitemap[]
  inspection?: { eligible: number | null; checked: number; indexed: number; complete: boolean } | null
  not_indexed: GscNotIndexed[]
  rich_results?: GscRichResultRow[]
}

export type QuarterlySources = {
  ahrefs: boolean
  seo_tracker: boolean
  search_console: boolean | null
  ga4: boolean | null
  bing_webmaster: boolean | null
}

export type QuarterlyChecklist = ChecklistProgress & {
  customer_id: string
  customer_name: string
  base_url: string
  period: string
  period_label: string
  current_period: string
  periods: QuarterlyPeriodOption[]
  scan: LaunchScan | null
  generated_at: string | null
  comparison: QuarterlyComparison | null
  sources: QuarterlySources | null
  summary: { auto_status: Record<string, number>; pages: number; new_pages: number; broken_pages: number } | null
  sections: ChecklistSection[]
}

/** Nieuwe pagina (`c4_new_pages`). */
export type NewPageRow = {
  page_id: string
  url: string
  path: string
  status_code: number | null
  indexable: boolean | null
  in_sitemap: boolean
  result: "ok" | "warning" | "error"
  problems: string[]
  /** Indexstatus volgens de URL-inspectie van Search Console; null = niet geïnspecteerd. */
  google?: { state: "indexed" | "blocked" | "not_indexed"; reason: string | null } | null
}

export type NewPagesDetails = {
  new_total: number
  new: NewPageRow[]
  broken_total: number
  broken: { page_id: string; url: string; path: string; before: number | null; status_code: number | null }[]
  removed_total: number
  removed: string[]
}

export type SchemaProblem = { type: string; severity: "error" | "warning"; missing: string[]; problems: string[] }

/** Schema-validatie (`c4_schema_validation`). */
export type SchemaValidationDetails = {
  checked: number
  with_schema: number
  error_pages: number
  warning_pages: number
  pages: {
    page_id: string
    url: string
    path: string
    result: "error" | "warning"
    invalid_blocks: number
    problems: SchemaProblem[]
    lost_types: string[]
  }[]
}

export function periodLabel(period: string | null | undefined): string {
  const match = /^(\d{4})-Q([1-4])$/.exec(period ?? "")
  return match ? `Q${match[2]} ${match[1]}` : period ?? ""
}

// --- Livegang (fase 5): oplevering van een nieuwe website ----------------------

export type GoLiveChecklist = ChecklistProgress & {
  customer_id: string
  customer_name: string
  base_url: string
  /** Laatste voltooide livegangscan; null = nog niet gescand (alles handmatig af te vinken). */
  scan: LaunchScan | null
  generated_at: string | null
  summary: GoLiveSummary | null
  sections: ChecklistSection[]
}

export type GoLiveSummary = {
  auto_status: Record<string, number>
  pages: number
  pages_parsed: number
  blocked_pages: number
  discovery_source: "sitemap" | "crawl"
  origin: string | null
}

/** Details per livegangpunt (`auto.details`); lijsten zijn gecapt, `*_total` is het echte aantal. */
export type GoLiveHop = { url: string; status: number; location: string | null }

export type GoLiveVariant = {
  start: string
  status: AutoStatus
  note: string
  chain: GoLiveHop[]
  final_url: string | null
  final_status: number | null
  error: string | null
}

export type GoLiveUrlRow = {
  page: string
  url: string
  tag?: string
  kind?: string
  issue?: string
  type?: string
  host?: string
  level?: "error" | "warning"
  reason?: string
}

export type GoLiveDetails = {
  // gl_https
  variant?: { start: string; chain: GoLiveHop[]; final_url: string | null; final_status: number | null; error: string | null }
  hsts?: string | null
  // gl_http_redirect / gl_host_variants
  variants?: GoLiveVariant[]
  target?: string | null
  // gl_mixed_content
  active?: GoLiveUrlRow[]
  active_total?: number
  passive?: GoLiveUrlRow[]
  passive_total?: number
  // gl_internal_urls / gl_staging_refs
  urls?: GoLiveUrlRow[] | number
  total?: number
  hosts?: { host: string; level: "error" | "warning"; reason: string; pages: number; types: string[]; refs: number }[]
  refs?: GoLiveUrlRow[]
  // gl_robots_open
  blocked?: { url: string; rule: string | null }[]
  blocked_total?: number
  // gl_noindex / gl_forms_tested
  pages?: { url: string; reason?: string; in_sitemap?: boolean; forms?: number; actions?: string[] }[]
  pages_total?: number
  // gl_sitemap
  foreign?: string[]
  foreign_total?: number
  wrong_host?: string[]
  wrong_host_total?: number
  not_ok?: { url: string; status: number | null; error: string | null }[]
  not_ok_total?: number
  // gl_pages_ok
  failing?: { url: string; status: number | null; error: string | null }[]
  failing_total?: number
  broken?: { page: string; url: string; status: number | null }[]
  broken_total?: number
  // gl_tracking_installed / gl_viewport
  ids?: { id: string; kind: "gtm" | "ga4"; pages: number }[]
  ua?: string[]
  other?: string[]
  missing?: (string | { url: string; viewport: string | null })[]
  missing_total?: number
  pages_checked?: number
  // gl_404 / gl_favicon
  probes?: { url: string; status: AutoStatus; note: string; chain: GoLiveHop[]; final_url: string | null; final_status: number | null }[]
  candidates?: { url: string; final_url: string | null; status: number | null; content_type: string | null; error: string | null; ok: boolean }[]
}
