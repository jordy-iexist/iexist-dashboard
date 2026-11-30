/**
 * Zoekwoorden › Zoekwoorddetail per klant: types, labels en de API-aanroepen.
 * Alles loopt via de proxy onder `/api/keywords`. Het zoekwoord gaat als query (GET) of in de
 * body (POST) mee, nooit in het pad: de proxy laat alleen `[A-Za-z0-9_-]` in padsegmenten toe.
 *
 * De types volgen het API-contract van `backend/app/features/keywords/detail_schemas.py`
 * (zelfde veldnamen). Tijdstippen ISO met tijdzone; CPC in euro; alle getallen kunnen null zijn.
 */

import type { PageType } from "@/lib/competitor-analysis"
import { customerHref } from "@/lib/active-customer"
import type { BriefEstimate, OpportunityBrief } from "@/lib/keyword-opportunities"

// --- Statussen ------------------------------------------------------------------------------

/** `idle` = nog nooit opgehaald. */
export type KeywordDetailStatus =
  | "idle"
  | "pending"
  | "collecting"
  | "crawling"
  | "advising"
  | "completed"
  | "failed"

export const ACTIVE_DETAIL_STATUSES: readonly KeywordDetailStatus[] = [
  "pending",
  "collecting",
  "crawling",
  "advising",
]

/** Wat er gebeurt tijdens een lopende run. */
export const DETAIL_STATUS_LINES: Partial<Record<KeywordDetailStatus, string>> = {
  pending: "In de wachtrij…",
  collecting: "Zoekvolume, historie en de top 10 ophalen uit Ahrefs…",
  crawling: "De pagina's in de top 10 lezen en de woorden tellen…",
  advising: "Advies, GEO-kans en interne links laten schrijven door Claude…",
}

export function isDetailActive(status: KeywordDetailStatus) {
  return ACTIVE_DETAIL_STATUSES.includes(status)
}

// --- Antwoord -------------------------------------------------------------------------------

export type SearchIntent = "informational" | "commercial" | "transactional" | "navigational" | "local"

export type KeywordDetailMetrics = {
  volume: number | null
  /** Som van de laatste 12 maanden tegenover de 12 daarvoor, in %. */
  volume_yoy_pct: number | null
  kd: number | null
  /** "heel makkelijk" | "makkelijk" | "gemiddeld" | "moeilijk" | "zeer moeilijk" */
  kd_label: string | null
  traffic_potential: number | null
  parent_topic: string | null
  cpc_eur: number | null
  ads_top: number | null
  /** "veel adverteerders" | "enkele adverteerders" | "geen advertenties" */
  cpc_label: string | null
}

export type VolumePoint = {
  /** "2025-01" */
  month: string
  volume: number | null
}

export type KeywordSeason = {
  /** Maanden 1–12, maximaal twee. */
  peak_months: number[]
  /** Uiterlijk publiceren in deze maand (1–12); null zonder piek. */
  publish_by_month: number | null
}

export type KeywordIntent = {
  primary: SearchIntent | null
  all: string[]
  /** Korte nuance van Claude, bv. "oriënteren op prijs". */
  nuance: string | null
}

export type AiOverviewSource = {
  domain: string
  url: string
}

export type KeywordSerp = {
  date: string | null
  ai_overview: boolean | null
  ai_overview_sources: AiOverviewSource[]
  ai_overview_cites_top5: number | null
  own_cited: boolean | null
  paa_questions: string[]
  ads_top: number | null
  local_pack: boolean | null
}

export type Top10Row = {
  position: number | null
  url: string
  domain: string
  title: string | null
  domain_rating: number | null
  url_rating: number | null
  refdomains: number | null
  /** Zelf geteld; null als ophalen mislukte. */
  words: number | null
  page_type: PageType | null
  traffic: number | null
  is_own: boolean
  is_aggregator: boolean
}

/** Medianen van de top 10, zonder eigen site. */
export type Top10Median = {
  domain_rating: number | null
  url_rating: number | null
  refdomains: number | null
  words: number | null
  count: number | null
}

export type InternalLink = {
  url: string
  title: string | null
}

export type KeywordFeasibility = {
  customer_dr: number | null
  median_dr: number | null
  /** Claude, bv. "haalbaar met 10 à 15 relevante links". */
  dr_verdict: string | null
  existing_page: { url: string; position: number | null } | null
  /** Claude, alleen URL's uit de sitemap. */
  internal_links: InternalLink[]
}

export type KeywordAi = {
  geo_opportunity: string | null
  /** 3–5 regels. */
  advice: string[]
  /** Bv. "Claude niet geconfigureerd" of een foutmelding. */
  error: string | null
}

export type KeywordDetailData = {
  metrics: KeywordDetailMetrics
  /** 24 maanden, oud → nieuw. */
  history: VolumePoint[]
  season: KeywordSeason
  intent: KeywordIntent
  serp: KeywordSerp
  top10: Top10Row[]
  median: Top10Median
  feasibility: KeywordFeasibility
  ai: KeywordAi
}

export type KeywordDetailOverview = {
  status: KeywordDetailStatus
  keyword: string
  keyword_key: string
  /** "nl" */
  country: string
  error: string | null
  started_at: string | null
  /** = "bijgewerkt". */
  completed_at: string | null
  ahrefs_units: number | null
  customer_name: string
  customer_domain: string | null
  /** "kans #N"; alleen als het zoekwoord in Zoekwoordkansen staat. */
  opportunity_rank: number | null
  brief: OpportunityBrief | null
  brief_estimate: BriefEstimate | null
  ai_configured: boolean
  /** Gevuld na een voltooide run; bij Vernieuwen blijft de oude data staan tot de nieuwe klaar is. */
  data: KeywordDetailData | null
}

export type RecentKeywordDetail = {
  keyword: string
  keyword_key: string
  status: KeywordDetailStatus
  completed_at: string | null
  volume: number | null
  kd: number | null
}

// --- Labels ---------------------------------------------------------------------------------

export const INTENT_LABELS: Record<SearchIntent, string> = {
  informational: "Informatief",
  commercial: "Commercieel",
  transactional: "Transactioneel",
  navigational: "Navigatie",
  local: "Lokaal",
}

/** Label van een intentie uit Ahrefs; onbekende waarden ongewijzigd. */
export function intentName(intent: string) {
  return INTENT_LABELS[intent as SearchIntent] ?? intent
}

const MONTH_NAMES = [
  "januari",
  "februari",
  "maart",
  "april",
  "mei",
  "juni",
  "juli",
  "augustus",
  "september",
  "oktober",
  "november",
  "december",
] as const

/** Maand 1–12 → "januari"; daarbuiten null. */
export function monthName(month: number | null | undefined) {
  if (month == null || month < 1 || month > 12) return null
  return MONTH_NAMES[month - 1]
}

// --- Adressen -------------------------------------------------------------------------------

/** Querynaam van het zoekwoord in het adres van het scherm. */
export const KEYWORD_PARAM = "zoekwoord"

/** Adres van Zoekwoorddetail; zonder zoekwoord het zoekveld. */
export function keywordDetailHref(customerId: string, keyword?: string | null) {
  const base = customerHref("zoekwoordDetail", customerId)
  const text = keyword?.trim()
  return text ? `${base}?${new URLSearchParams({ [KEYWORD_PARAM]: text })}` : base
}

// --- API ------------------------------------------------------------------------------------

const API_BASE = "/api/keywords"

export class KeywordDetailError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
    this.name = "KeywordDetailError"
  }
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, { cache: "no-store", ...init })
  } catch {
    throw new KeywordDetailError("Geen verbinding met de server.", 0)
  }
  const payload = (await response.json().catch(() => null)) as (T & { error?: string; detail?: unknown }) | null
  if (!response.ok) {
    // De proxy zet de `detail` van de backend om naar `error`.
    const message = payload?.error?.trim() || (typeof payload?.detail === "string" ? payload.detail.trim() : "")
    throw new KeywordDetailError(message || "Er ging iets mis.", response.status)
  }
  if (!payload) {
    throw new KeywordDetailError("Onverwacht antwoord van de server.", response.status)
  }
  return payload
}

const detailsPath = (customerId: string) => `/customers/${encodeURIComponent(customerId)}/keyword-details`

/** Het snapshot van één zoekwoord; zonder gegevens `status: "idle"` en `data: null`. */
export function fetchKeywordDetail(customerId: string, keyword: string) {
  return apiFetch<KeywordDetailOverview>(
    `${detailsPath(customerId)}?${new URLSearchParams({ [KEYWORD_PARAM]: keyword })}`
  )
}

/** Start (of vernieuwt) een run. 409 als er al een loopt, 400 bij leeg zoekwoord, 503 zonder Ahrefs. */
export function startKeywordDetail(customerId: string, keyword: string) {
  return apiFetch<KeywordDetailOverview>(`${detailsPath(customerId)}/start`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ keyword }),
  })
}

/** Eerder bekeken zoekwoorden van de klant, nieuwste eerst (maximaal 20). */
export async function fetchRecentDetails(customerId: string) {
  const payload = await apiFetch<{ items: RecentKeywordDetail[] }>(`${detailsPath(customerId)}/recent`)
  return payload.items ?? []
}
