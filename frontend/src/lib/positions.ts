// Types en fetch-helpers van het scherm Posities (Gevolgd en Voorstellen).
// Volgt het API-contract van `/api/customers/{id}/positions/…`; alle aanroepen gaan via de
// Next-proxy onder `app/api/customers/[id]/positions/`.

import { customerHref } from "@/lib/active-customer"

// --- Gevolgd: posities ----------------------------------------------------------------------

export type Tracker = "prt" | "dataforseo" | "ahrefs"

export type PositionsPeriod = 30 | 90 | 365

export const POSITIONS_PERIODS: readonly PositionsPeriod[] = [30, 90, 365]

export const PERIOD_LABELS: Record<PositionsPeriod, string> = {
  30: "30 dagen",
  90: "90 dagen",
  365: "1 jaar",
}

export type PositionsState = "ok" | "not_configured" | "not_tracked" | "error"

export type PositionPoint = { date: string; position: number | null }

export type UrlChange = { date: string; from_url: string | null; to_url: string | null }

/**
 * Hoe diep er gemeten wordt: vanaf `since` (YYYY-MM-DD) nog `depth` resultaten, daarvoor 100.
 * Sinds 16 dec 2026 toont Google zonder inloggen nog 30 resultaten.
 */
export type DepthLimit = { since: string; depth: number }

/** De meting waarmee een delta vergeleken is (`position` null = toen niet gevonden). */
export type PositionAgo = { date: string; position: number | null }

export type PositionKeyword = {
  key: string
  keyword: string
  location: string
  engine: string
  tracker: Tracker
  checked_at: string
  url: string | null
  volume: number | null
  position: number | null
  best_position: number | null
  best_date: string | null
  delta_7: number | null
  delta_30: number | null
  delta_source: "own" | "prt" | null
  /**
   * Vergelijkingsmeting van 7 / 30 dagen geleden; `null` = geen vergelijking. Ontbreekt bij een
   * oudere backend (`undefined`).
   */
  ago_7?: PositionAgo | null
  ago_30?: PositionAgo | null
  /** De delta is een ondergrens ("minstens zoveel plekken"): één kant was niet gevonden. */
  delta_7_min?: boolean
  delta_30_min?: boolean
  series: PositionPoint[]
  url_changes: UrlChange[]
}

export type PositionsSummary = {
  keywords: number
  avg_position: number | null
  avg_position_delta: number | null
  top3: number
  top3_delta: number | null
  top10: number
  up: number
  down: number
}

export type PositionsResponse = {
  state: PositionsState
  message: string | null
  fetched_at: string | null
  first_date: string | null
  days: number
  summary: PositionsSummary
  average_series: { date: string; avg_position: number | null }[]
  updates: { date: string; name: string }[]
  keywords: PositionKeyword[]
  /** Ontbreekt bij een oudere backend: dan geldt overal diepte 100. */
  depth_limit?: DepthLimit | null
}

// --- Gevolgd: schatting uit Search Console --------------------------------------------------

export type PositionsSearchConsoleState =
  | "ok"
  | "not_configured"
  | "token_expired"
  | "no_property"
  | "property_inaccessible"
  | "error"

export type SearchConsoleEstimate = { position: number; impressions: number; clicks: number }

export type PositionsSearchConsoleResponse = {
  state: PositionsSearchConsoleState
  message: string | null
  /** Periode in dagen (28). */
  days: number
  /** Per `key` van een zoekwoord; zonder bruikbare gegevens staat het er niet in. */
  keywords: Record<string, SearchConsoleEstimate>
}

// --- Gevolgd: beheer van de zoekwoordenlijst ------------------------------------------------

export type TrackedStatus = "active" | "pending" | "failed" | "removed"

export type Device = "desktop" | "mobile"

export type TrackedKeyword = {
  id: string
  keyword: string
  location: string
  device: Device
  tracker: Tracker
  status: TrackedStatus
  origin: string
  created_at: string
  approved_at: string | null
  last_error: string | null
}

/**
 * Of "Opnieuw" dit zoekwoord in ProRankTracker zet (kost 1 term, vraagt akkoord): mislukt, of
 * "in afwachting" zonder melding = nooit verstuurd (toegevoegd toen het toevoegen nog uit stond).
 * Zelfde regel als `needs_prt_approval` in de backend; alleen als het toevoegen aan staat.
 */
export function needsPrtApproval(k: TrackedKeyword, prtAddSupported = true) {
  return (
    prtAddSupported && k.tracker === "prt" && (k.status === "failed" || (k.status === "pending" && !k.last_error))
  )
}

export type PrtQuota = { available: boolean; total: number | null; free: number | null }

export type TrackedKeywordsResponse = {
  keywords: TrackedKeyword[]
  by_tracker: Record<Tracker, number>
  pending: number
  prt_quota: PrtQuota
  prt_add_supported: boolean
}

export type SkipReason = "already_tracked" | "duplicate" | "empty"

export type SkippedKeyword = { keyword: string; reason: SkipReason }

export type AddKeywordsBody = {
  keywords: string[]
  location: string
  device: Device
  tracker: Tracker
  suggestion_ids: string[]
}

export type AddKeywordsPreview = {
  new: string[]
  skipped: SkippedKeyword[]
  tracker: Tracker
  tracked_before: number
  tracked_after: number
  prt_terms_needed: number
  prt_free_before: number | null
  prt_free_after: number | null
  estimate: { dataforseo_eur_month: number | null; ahrefs_units_per_check: number | null }
  prt_add_supported: boolean
  first_check: string
}

export type AddKeywordsResult = {
  added: string[]
  skipped: SkippedKeyword[]
  failed: { keyword: string; error: string }[]
  list: TrackedKeywordsResponse
}

// --- Voorstellen ----------------------------------------------------------------------------

export type SuggestionsState = "ok" | "empty" | "never" | "running" | "error"

export type SuggestionPriority = "high" | "medium" | "low"

export type Suggestion = {
  id: string
  keyword: string
  reason: string | null
  service: string | null
  priority: SuggestionPriority
  sources: string[]
  volume: number | null
  position: number | null
  position_source: string | null
}

export type SuggestionsResponse = {
  state: SuggestionsState
  message: string | null
  generated_at: string | null
  ai: boolean
  warnings: { source: string; message: string }[]
  counts: { found: number; opportunities: number; total: number }
  found: Suggestion[]
  opportunities: Suggestion[]
}

// --- Labels ---------------------------------------------------------------------------------

export const TRACKER_LABELS: Record<Tracker, string> = {
  prt: "PRT",
  dataforseo: "DataForSEO",
  ahrefs: "Ahrefs",
}

export const TRACKER_NAMES: Record<Tracker, string> = {
  prt: "ProRankTracker",
  dataforseo: "DataForSEO",
  ahrefs: "Ahrefs",
}

/** Hoe vaak een tracker meet; PRT dagelijks (geen extra regel in de tabel). */
export const TRACKER_FREQUENCY: Record<Tracker, string> = {
  prt: "dagelijks",
  dataforseo: "wekelijks",
  ahrefs: "maandelijks",
}

export const DEVICE_LABELS: Record<Device, string> = { desktop: "Desktop", mobile: "Mobiel" }

/** Eén locatie in de eerste versie. */
export const LOCATIONS = ["Nederland"] as const

// --- Adressen -------------------------------------------------------------------------------

export const TAB_PARAM = "tab"
export const SUGGESTIONS_TAB = "voorstellen"

export type PositionsTab = "gevolgd" | "voorstellen"

export function parsePositionsTab(value: string | string[] | undefined): PositionsTab {
  const raw = Array.isArray(value) ? value[0] : value
  return raw === SUGGESTIONS_TAB ? "voorstellen" : "gevolgd"
}

export function positionsHref(customerId: string, tab: PositionsTab = "gevolgd") {
  const base = customerHref("posities", customerId)
  return tab === "voorstellen" ? `${base}?${TAB_PARAM}=${SUGGESTIONS_TAB}` : base
}

// --- API ------------------------------------------------------------------------------------

export class PositionsError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
    this.name = "PositionsError"
  }
}

async function apiFetch<T>(customerId: string, path: string, init?: RequestInit): Promise<T> {
  const url = `/api/customers/${encodeURIComponent(customerId)}/positions${path}`
  let response: Response
  try {
    response = await fetch(url, { cache: "no-store", ...init })
  } catch {
    throw new PositionsError("Geen verbinding met de server.", 0)
  }
  const payload = (await response.json().catch(() => null)) as (T & { error?: string; detail?: unknown }) | null
  if (!response.ok) {
    // De proxy zet de `detail` van de backend om naar `error`.
    const message = payload?.error?.trim() || (typeof payload?.detail === "string" ? payload.detail.trim() : "")
    throw new PositionsError(message || "Er ging iets mis.", response.status)
  }
  if (!payload) throw new PositionsError("Onverwacht antwoord van de server.", response.status)
  return payload
}

function jsonInit(method: string, body: unknown): RequestInit {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
}

/** Posities met verloop over `days` dagen. */
export function fetchPositions(customerId: string, days: PositionsPeriod) {
  return apiFetch<PositionsResponse>(customerId, `?days=${days}`)
}

/** Haalt de posities van deze klant nu op uit ProRankTracker (antwoord: 30 dagen). */
export function refreshPositions(customerId: string) {
  return apiFetch<PositionsResponse>(customerId, "/refresh", { method: "POST" })
}

/** Gevolgde zoekwoorden per tracker, PRT-quotum en of PRT via de API kan toevoegen. */
export function fetchTrackedKeywords(customerId: string) {
  return apiFetch<TrackedKeywordsResponse>(customerId, "/keywords")
}

/** "Nu → wordt" voor het venster Zoekwoorden toevoegen; schrijft niets. */
export function previewAddKeywords(customerId: string, body: AddKeywordsBody, signal?: AbortSignal) {
  return apiFetch<AddKeywordsPreview>(customerId, "/keywords/preview", { ...jsonInit("POST", body), signal })
}

/**
 * Voegt zoekwoorden toe. Bij ProRankTracker moet `approve_prt_terms` gelijk zijn aan het aantal
 * nieuwe zoekwoorden (het akkoordvinkje); zonder akkoord gaat er niets naar PRT.
 */
export function addKeywords(customerId: string, body: AddKeywordsBody & { approve_prt_terms: number }) {
  return apiFetch<AddKeywordsResult>(customerId, "/keywords", jsonInit("POST", body))
}

/**
 * Opnieuw proberen. Een mislukt ProRankTracker-zoekwoord gaat alleen opnieuw naar PRT met akkoord voor
 * 1 term (`approvePrtTerms = 1`); zonder akkoord geeft de backend een 400.
 */
export function retryKeyword(customerId: string, keywordId: string, approvePrtTerms?: number) {
  const path = `/keywords/${encodeURIComponent(keywordId)}/retry`
  return apiFetch<TrackedKeywordsResponse>(
    customerId,
    path,
    approvePrtTerms != null ? jsonInit("POST", { approve_prt_terms: approvePrtTerms }) : { method: "POST" }
  )
}

/** Stopt met volgen in het dashboard; bij PRT blijft de term in ProRankTracker staan. */
export function removeKeyword(customerId: string, keywordId: string) {
  return apiFetch<TrackedKeywordsResponse>(customerId, `/keywords/${encodeURIComponent(keywordId)}`, {
    method: "DELETE",
  })
}

/**
 * Gemiddelde positie uit Search Console (laatste 28 dagen) per zoekwoord, als schatting naast "30+".
 * Altijd HTTP 200; een andere `state` dan "ok" is een gewone toestand (bv. niet in Search Console).
 */
export function fetchPositionsSearchConsole(customerId: string) {
  return apiFetch<PositionsSearchConsoleResponse>(customerId, "/search-console")
}

export function fetchSuggestions(customerId: string) {
  return apiFetch<SuggestionsResponse>(customerId, "/suggestions")
}

/** Start het verzamelen van voorstellen (achtergrondtaak); daarna pollen zolang state "running" is. */
export function refreshSuggestions(customerId: string) {
  return apiFetch<SuggestionsResponse>(customerId, "/suggestions/refresh", { method: "POST" })
}

/** "Niet volgen": de voorstellen komen niet terug. */
export function dismissSuggestions(customerId: string, ids: string[]) {
  return apiFetch<SuggestionsResponse>(customerId, "/suggestions/dismiss", jsonInit("POST", { ids }))
}

// --- Notaties -------------------------------------------------------------------------------

/** Zonder `depth_limit` (oudere backend) of vóór de datum werd er tot 100 gemeten. */
const FULL_DEPTH = 100

/** Meetdiepte op een dag (YYYY-MM-DD of ISO-tijdstip): `limit.depth` vanaf `limit.since`, anders 100. */
export function depthOn(day: string | null | undefined, limit: DepthLimit | null | undefined) {
  if (!limit || !day) return FULL_DEPTH
  return day.slice(0, 10) >= limit.since ? limit.depth : FULL_DEPTH
}

/** Lege positie bij een meting met beperkte diepte ("30+"): dan kan Search Console een schatting geven. */
export function isBeyondDepthLimit(
  position: number | null | undefined,
  day: string | null | undefined,
  limit: DepthLimit | null | undefined
) {
  return position == null && depthOn(day, limit) < FULL_DEPTH
}

/** Positie, of bij een lege positie "> 100" (diepte 100) of "30+" (diepte 30). */
export function formatPosition(position: number | null | undefined, depth = FULL_DEPTH) {
  if (position != null) return String(position)
  return depth >= FULL_DEPTH ? "> 100" : `${depth}+`
}

/** Schatting uit Search Console voor dit zoekwoord, alleen bij state "ok". */
export function searchConsoleEstimate(
  data: PositionsSearchConsoleResponse | null | undefined,
  key: string
): SearchConsoleEstimate | null {
  if (!data || data.state !== "ok") return null
  return data.keywords?.[key] ?? null
}

const dayFormat = new Intl.DateTimeFormat("nl-NL", { day: "numeric", month: "short", timeZone: "UTC" })
const dayYearFormat = new Intl.DateTimeFormat("nl-NL", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
})

function parseDay(day: string) {
  const date = new Date(`${day.slice(0, 10)}T00:00:00Z`)
  return Number.isNaN(date.getTime()) ? null : date
}

/** "4 dec" (een YYYY-MM-DD-datum). */
export function formatDay(day: string | null | undefined) {
  const date = day ? parseDay(day) : null
  return date ? dayFormat.format(date).replace(".", "") : null
}

/** "3 nov 2026". */
export function formatDayYear(day: string | null | undefined) {
  const date = day ? parseDay(day) : null
  return date ? dayYearFormat.format(date).replace(".", "") : null
}

const timeFormat = new Intl.DateTimeFormat("nl-NL", {
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "Europe/Amsterdam",
})
const dateKeyFormat = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Amsterdam" })

/** "vandaag 07:00", "gisteren 07:00" of "16 dec 07:00" (een ISO-tijdstip). */
export function formatMoment(value: string | null | undefined) {
  if (!value) return null
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return null
  const time = timeFormat.format(date)
  const key = dateKeyFormat.format(date)
  const today = dateKeyFormat.format(new Date())
  const yesterday = dateKeyFormat.format(new Date(Date.now() - 86_400_000))
  if (key === today) return `vandaag ${time}`
  if (key === yesterday) return `gisteren ${time}`
  return `${formatDay(key)} ${time}`
}

/** Pad van een URL ("/seo-bureau/"); valt terug op de hele waarde. */
export function urlPath(url: string | null | undefined) {
  if (!url) return null
  try {
    const parsed = new URL(url)
    return `${parsed.pathname}${parsed.search}` || "/"
  } catch {
    return url
  }
}
