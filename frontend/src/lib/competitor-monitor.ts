/**
 * Monitoring (concurrentmonitoring) per klant: types, een paar rekenhulpjes en de API-aanroepen.
 * Alles loopt via de proxy onder `/api/competitor-monitor`.
 *
 * De types volgen `backend/app/features/competitor_monitor/schemas.py` één-op-één.
 * - Posities zijn de plek tussen de gewone resultaten (1–10); `customer_position` null betekent
 *   dat de klant niet in de top 10 staat ("buiten top 10").
 * - Impact en prioriteit gebruiken dezelfde woorden als de werkvoorraad: hoog, middel, laag.
 * - Bedragen van DataForSEO zijn in dollars.
 */

// --- Vaste waarden (gelijk aan schemas.py) --------------------------------------------------

export const DEFAULT_KEYWORD_COUNT = 20
export const KEYWORD_MAX_CHARS = 200
export const WEEKS_PER_MONTH = 4.33

// --- Types -----------------------------------------------------------------------------------

export type Frequency = "weekly" | "monthly" | "off"
export type KeywordSource = "research" | "manual"
export type Priority = "hoog" | "middel" | "laag"
export type Impact = "hoog" | "middel" | "laag"
export type ChangeKind = "content" | "title_meta" | "new_competitor"
export type ChangeStatus = "open" | "prioritized" | "ignored"
/** queued → serps (top 10 ophalen) → pages (pagina's ophalen en vergelijken) → done | failed */
export type RunStatus = "queued" | "serps" | "pages" | "done" | "failed"
export type RunTrigger = "scheduled" | "manual"
export type DiffOp = "add" | "remove" | "context"

export type MonitorKeyword = {
  keyword: string
  source: KeywordSource
}

export type RunStats = {
  keywords: number
  serps: number
  serp_cost_usd: number
  skipped_urls: number
  pages_ok: number
  pages_blocked: number
  changes: number
  advice_calls: number
}

export type DiffLine = {
  op: DiffOp
  text: string
  /** Een kop (H2/H3); bij `context` de kop waaronder de wijziging staat. */
  heading: boolean
  /** Kopniveau (2 of 3) als `heading` waar is. */
  level: number | null
}

export type Metric = {
  before: number | null
  after: number | null
}

/**
 * Inhoud van het paneel "Wat veranderde er?". Welke velden gevuld zijn hangt af van de soort:
 * - content: `lines`, `words`, `h2`, `faq`, `change_pct`;
 * - title_meta: `title_before/after` en/of `meta_before/after` (alleen wat wijzigde);
 * - new_competitor: `known_domain` en `opportunity`.
 */
export type ChangeDetail = {
  /** Datum van de snapshot waarmee vergeleken is; null bij een nieuwe concurrent. */
  compared_at: string | null
  lines: DiffLine[]
  lines_truncated: boolean
  words: Metric | null
  h2: Metric | null
  faq: Metric | null
  /** 0–100. */
  change_pct: number | null
  title_before: string | null
  title_after: string | null
  meta_before: string | null
  meta_after: string | null
  /** false = nieuw domein in de top 10 van deze klant; true = nieuwe pagina van een bekend domein. */
  known_domain: boolean | null
  /** Het zoekwoord is ook een contentkans van de klant. */
  opportunity: boolean
}

export type ChangeKeyword = {
  keyword: string
  position: number
  customer_position: number | null
}

export type MonitorChange = {
  id: string
  kind: ChangeKind
  impact: Impact
  domain: string
  url: string
  summary: string
  detail: ChangeDetail
  /** Beste positie eerst. */
  keywords: ChangeKeyword[]
  advice: string | null
  status: ChangeStatus
  work_item_id: string | null
  detected_at: string
}

export type MonitorRun = {
  id: string
  status: RunStatus
  trigger: RunTrigger
  error: string | null
  stats: RunStats
  started_at: string
  finished_at: string | null
}

export type MonitorCounts = {
  all: number
  content: number
  title_meta: number
  new_competitor: number
}

/** Antwoord van GET /customers/{id} en van POST …/run. */
export type MonitorOverview = {
  customer_domain: string
  /** DataForSEO-inlog staat in de omgeving. */
  configured: boolean
  frequency: Frequency
  keyword_count: number
  max_keywords: number
  has_research: boolean
  /** Laatste run, ook een lopende of mislukte. */
  last_run: MonitorRun | null
  running: boolean
  last_completed_at: string | null
  /** Aantal geslaagde runs: 0 = nog geen run, 1 = alleen de nulmeting. */
  completed_runs: number
  period_days: number
  counts: MonitorCounts
  /** Laatste `period_days` dagen, zonder genegeerde; impact hoog > middel > laag, dan nieuwste eerst. */
  changes: MonitorChange[]
}

export type SelectedKeyword = {
  keyword: string
  source: KeywordSource
  volume: number | null
  priority: Priority | null
}

export type ResearchOption = {
  keyword: string
  group: string
  priority: Priority | null
  volume: number | null
  /** Zit in het voorstel (top `default_count`). */
  suggested: boolean
  /** Staat al in de lijst. */
  selected: boolean
}

/** Antwoord van GET …/keywords en van PUT …/settings. */
export type MonitorKeywords = {
  frequency: Frequency
  selected: SelectedKeyword[]
  research: ResearchOption[]
  has_research: boolean
  max_keywords: number
  default_count: number
  cost_per_serp_usd: number
}

export type ExcludedDomainSource = "manual" | "ai"

/** Een domein dat niet als concurrent telt; geldt ook voor Zoekwoorden › Concurrenten. */
export type ExcludedDomain = {
  domain: string
  /** "ai" = door Claude als geen concurrent beoordeeld; "manual" = met de hand uitgesloten. */
  source: ExcludedDomainSource
  reason: string | null
}

/** Antwoord van GET …/domains/excluded en van POST …/domains/exclude (gesorteerd op domein). */
export type ExcludedDomainsOut = {
  domains: ExcludedDomain[]
}

// --- Controles (historie van de runs) ---------------------------------------------------------

/** Een controle in de lijst Controles; `is_baseline` = de nulmeting (eerste geslaagde run). */
export type RunListItem = MonitorRun & {
  is_baseline: boolean
}

/** Antwoord van GET …/runs: nieuwste eerst. */
export type RunsOut = {
  runs: RunListItem[]
}

/** Ophaalstatus van de pagina in deze run; null = niet opgehaald (klant, uitgesloten) of oude run. */
export type PageFetch = "ok" | "blocked"

/** Eén plek in de top 10 van een zoekwoord in deze run. */
export type RunResult = {
  position: number
  url: string
  domain: string
  title: string | null
  is_customer: boolean
  /** Telt volgens de huidige uitsluitingen niet als concurrent. */
  excluded: boolean
  /** Positie van dezelfde pagina in de vorige run; null als hij er niet in stond (of geen vorige run). */
  previous_position: number | null
  /** Niet in de top 10 van de vorige run (altijd false bij de nulmeting). */
  is_new: boolean
  fetch: PageFetch | null
  fetch_error: string | null
}

/** Een pagina die in de vorige run in de top 10 stond en nu niet meer. */
export type DroppedResult = {
  url: string
  domain: string
  title: string | null
  previous_position: number
}

export type KeywordHistory = {
  keyword: string
  customer_position: number | null
  customer_url: string | null
  /** Null als er geen vorige run is of de klant toen niet in de top 10 stond. */
  previous_customer_position: number | null
  serp_ok: boolean
  serp_error: string | null
  results: RunResult[]
  dropped: DroppedResult[]
}

/** Antwoord van GET …/runs/{runId}; 404 als de controle niet bij deze klant hoort. */
export type RunDetail = {
  run: MonitorRun
  is_baseline: boolean
  /** De laatste geslaagde run van deze klant vóór deze; null bij de nulmeting. */
  previous_run: { id: string; started_at: string } | null
  /** De run heeft de ophaalstatus per pagina bewaard (oude runs niet). */
  has_page_status: boolean
  keywords: KeywordHistory[]
  /** Alle wijzigingen van deze run, ook de genegeerde. */
  changes: MonitorChange[]
}

/** PUT …/settings: alleen meegegeven velden wijzigen; `keywords` is de volledige nieuwe lijst. */
export type SettingsUpdate = {
  frequency?: Frequency
  keywords?: MonitorKeyword[]
}

// --- Hulpjes ---------------------------------------------------------------------------------

/** Zelfde vergelijking als de backend: kleine letters en witruimte samengevoegd. */
export function keywordKey(keyword: string) {
  return keyword.trim().replace(/\s+/g, " ").toLocaleLowerCase("nl-NL")
}

/** Geschatte kosten per maand in dollars; 0 bij "off". */
export function monthlyCostUsd(count: number, frequency: Frequency, costPerSerpUsd: number) {
  if (frequency === "off") return 0
  const runs = frequency === "weekly" ? WEEKS_PER_MONTH : 1
  return count * costPerSerpUsd * runs
}

export function isRunning(status: RunStatus | null | undefined) {
  return status === "queued" || status === "serps" || status === "pages"
}

// --- API-aanroepen ---------------------------------------------------------------------------

const API_BASE = "/api/competitor-monitor"

export class MonitorError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
    this.name = "MonitorError"
  }
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, { cache: "no-store", ...init })
  } catch {
    throw new MonitorError("Geen verbinding met de server.", 0)
  }
  const payload = (await response.json().catch(() => null)) as (T & { error?: string; detail?: unknown }) | null
  if (!response.ok) {
    // De proxy zet de `detail` van de backend om naar `error`.
    const message = payload?.error?.trim() || (typeof payload?.detail === "string" ? payload.detail.trim() : "")
    throw new MonitorError(message || "Er ging iets mis.", response.status)
  }
  if (!payload) {
    throw new MonitorError("Onverwacht antwoord van de server.", response.status)
  }
  return payload
}

const customerPath = (customerId: string) => `/customers/${encodeURIComponent(customerId)}`

export function fetchMonitor(customerId: string) {
  return apiFetch<MonitorOverview>(customerPath(customerId))
}

export function fetchMonitorKeywords(customerId: string) {
  return apiFetch<MonitorKeywords>(`${customerPath(customerId)}/keywords`)
}

export function saveMonitorSettings(customerId: string, update: SettingsUpdate) {
  return apiFetch<MonitorKeywords>(`${customerPath(customerId)}/settings`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(update),
  })
}

/** "Nu controleren": start een run. 409 als er al een loopt, 422 als het niet kan. */
export function startMonitorRun(customerId: string) {
  return apiFetch<MonitorOverview>(`${customerPath(customerId)}/run`, { method: "POST" })
}

/** "Prioriteit verhogen": zet de wijziging als kaart (ernst hoog, bovenaan) in de werkvoorraad. */
export function prioritizeChange(customerId: string, changeId: string) {
  return apiFetch<MonitorChange>(
    `${customerPath(customerId)}/changes/${encodeURIComponent(changeId)}/prioritize`,
    { method: "POST" }
  )
}

export function ignoreChange(customerId: string, changeId: string) {
  return apiFetch<MonitorChange>(
    `${customerPath(customerId)}/changes/${encodeURIComponent(changeId)}/ignore`,
    { method: "POST" }
  )
}

export function fetchExcludedDomains(customerId: string) {
  return apiFetch<ExcludedDomainsOut>(`${customerPath(customerId)}/domains/excluded`)
}

/** "Geen concurrent" (`excluded: true`) of "Toch concurrent" (`excluded: false`); geeft de bijgewerkte lijst. */
export function setDomainExcluded(customerId: string, domain: string, excluded: boolean) {
  return apiFetch<ExcludedDomainsOut>(`${customerPath(customerId)}/domains/exclude`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ domain, excluded }),
  })
}

/** Alle controles van de klant, nieuwste eerst. */
export function fetchRuns(customerId: string) {
  return apiFetch<RunsOut>(`${customerPath(customerId)}/runs`)
}

/** Eén controle met de top 10 per zoekwoord en de vergelijking met de vorige controle. */
export function fetchRunDetail(customerId: string, runId: string) {
  return apiFetch<RunDetail>(`${customerPath(customerId)}/runs/${encodeURIComponent(runId)}`)
}
