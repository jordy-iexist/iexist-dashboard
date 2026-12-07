/**
 * Zoekwoorden › Zoekwoordkansen per klant: types, labels, kleuren en de API-aanroepen.
 * Alles loopt via de proxy onder `/api/keywords`.
 *
 * De types volgen `backend/app/features/keywords/opportunity_schemas.py` één-op-één (zelfde
 * veldnamen). Tijdstippen ISO met tijdzone; Ahrefs in units; CPC en waarde in euro.
 */

import type { Tone } from "@/components/livegang/shared"
import { customerHref } from "@/lib/active-customer"
import { isBriefActive, type ContentBriefStatus } from "@/lib/content-brief"

// --- Statussen ------------------------------------------------------------------------------

/** `idle` = nog nooit berekend. */
export type OpportunitiesStatus =
  | "idle"
  | "pending"
  | "collecting"
  | "enriching"
  | "grouping"
  | "completed"
  | "failed"

export const ACTIVE_OPPORTUNITY_STATUSES: readonly OpportunitiesStatus[] = [
  "pending",
  "collecting",
  "enriching",
  "grouping",
]

/** Waarom berekenen niet kan: ahrefs_not_configured = geen Ahrefs-sleutel. */
export type OpportunitiesBlocked = "ahrefs_not_configured"

// --- Antwoord -------------------------------------------------------------------------------

/**
 * quick_win = positie 11–20; new_page = gap-zoekwoord zonder eigen pagina;
 * improve = positie 21–50 met een rankende pagina; lost = posities verloren.
 */
export type OpportunityType = "quick_win" | "new_page" | "improve" | "lost"

/** Wat de rij voorstelt; `later` bij een score onder de 50. */
export type OpportunityAction = "brief" | "optimize" | "rewrite" | "cause" | "later"

export type OpportunitySource = "gap" | "ahrefs" | "prt"

export type MergeMethod = "parent_topic" | "ai"

export type ScoreWeights = {
  traffic: number
  feasibility: number
  value: number
}

/** De drie delen van de score, elk 0–100. */
export type ScoreComponents = ScoreWeights

export type OpportunityVariant = {
  keyword: string
  volume: number | null
}

/**
 * Status van de brief voor een zoekwoord: `analysis` = er loopt nog een concurrentieanalyse met
 * `auto_brief` waar straks een brief uit komt; verder de status van de brief zelf.
 */
export type OpportunityBriefStatus = "analysis" | ContentBriefStatus

/**
 * Content brief voor het zoekwoord (uit een concurrentieanalyse). Bij status `analysis` is
 * `analysis_id` de lopende analyse en `keyword_id` het zoekwoord daarin.
 */
export type OpportunityBrief = {
  status: OpportunityBriefStatus
  analysis_id: string
  keyword_id: string
}

export type Opportunity = {
  key: string
  keyword: string
  type: OpportunityType
  position: number | null
  /** Positie 30 dagen geleden; gevuld bij Verloren. */
  previous_position: number | null
  /** De rankende pagina van de klant; null = er is nog geen pagina. */
  url: string | null
  volume: number | null
  traffic_potential: number | null
  kd: number | null
  cpc_eur: number | null
  parent_topic: string | null
  /** Dienst uit het klantprofiel waar het zoekwoord bij hoort. */
  service: string | null
  /** Samengevoegde zoekwoorden (zonder het hoofdzoekwoord). */
  variants: OpportunityVariant[]
  merged_by: MergeMethod | null
  components: ScoreComponents
  score: number
  action: OpportunityAction
  brief: OpportunityBrief | null
  sources: OpportunitySource[]
}

export type OpportunityKpis = {
  opportunities: number
  quick_wins: number
  /** Extra bezoekers per maand bij positie 5, voor de kansen op positie ≤ 20. */
  extra_traffic: number
  /** Extra verkeer × CPC, in euro per maand. */
  estimated_value_eur: number
}

export type OpportunityCounts = {
  all: number
  quick_win: number
  new_page: number
  improve: number
  lost: number
}

/** Het grootste samengevoegde voorbeeld, voor de kaart "Voorkomen dat je dubbel bouwt". */
export type MergedExample = {
  method: MergeMethod
  keyword: string
  variants: string[]
}

/** Schatting per zoekwoord voor "Briefs maken" (concurrentieanalyse plus brief). */
export type BriefEstimate = {
  ahrefs_units_per_keyword: number
  claude_usd_per_keyword: number
}

/** Antwoord van alle drie de endpoints. Zonder resultaat is `has_result` false en de lijst leeg. */
export type KeywordOpportunitiesOverview = {
  status: OpportunitiesStatus
  error: string | null
  blocked: OpportunitiesBlocked | null
  has_result: boolean
  customer_domain: string
  customer_dr: number | null
  weights: ScoreWeights
  kpis: OpportunityKpis
  counts: OpportunityCounts
  /** Op score aflopend. */
  opportunities: Opportunity[]
  merged_example: MergedExample | null
  /** Of het klantprofiel diensten heeft (anders is Waarde alleen de CPC). */
  has_profile_services: boolean
  /** Of er een voltooide content gap is. */
  gap_available: boolean
  /** De content gap (of de selectie/het AI-filter daarin) is nieuwer dan deze run. */
  stale: boolean
  /** De selectie of het AI-filter in de content gap is gewijzigd na deze run (voor de meldingstekst). */
  gap_selection_changed: boolean
  brief_estimate: BriefEstimate | null
  /** Maximum aantal zoekwoorden in één concurrentieanalyse. */
  max_brief_keywords: number
  warnings: string[]
  units: number
  max_units: number
  started_at: string | null
  completed_at: string | null
}

// --- Labels en kleuren ----------------------------------------------------------------------

export const DEFAULT_WEIGHTS: ScoreWeights = { traffic: 40, feasibility: 35, value: 25 }

export const WEIGHT_LABELS: Record<keyof ScoreWeights, string> = {
  traffic: "Verkeerspotentieel",
  feasibility: "Haalbaarheid",
  value: "Waarde",
}

export const OPPORTUNITY_TYPE_LABELS: Record<OpportunityType, string> = {
  quick_win: "Snelle winst",
  new_page: "Nieuwe pagina",
  improve: "Verbeteren",
  lost: "Verloren",
}

/** Kleur van de typebadge (en de filterbadge). */
export const OPPORTUNITY_TYPE_PILL: Record<OpportunityType, { tone: Tone; className?: string }> = {
  quick_win: { tone: "green" },
  new_page: { tone: "blue" },
  improve: { tone: "muted", className: "bg-indigo-100 text-indigo-800 dark:bg-indigo-900/30 dark:text-indigo-300" },
  lost: { tone: "muted", className: "bg-orange-100 text-orange-800 dark:bg-orange-900/30 dark:text-orange-300" },
}

export const OPPORTUNITY_ACTION_LABELS: Record<OpportunityAction, string> = {
  brief: "Brief maken",
  optimize: "Pagina optimaliseren",
  rewrite: "Pagina herschrijven",
  cause: "Naar Oorzaakanalyse",
  later: "Later",
}

/** Acties die nog niet gebouwd zijn ('Binnenkort'). */
export const SOON_ACTIONS: readonly OpportunityAction[] = ["optimize", "rewrite", "cause"]

/** De filterbadges boven de tabel; Verbeteren zie je onder Alle. */
export type OpportunityFilter = "all" | "quick_win" | "new_page" | "lost"

export const OPPORTUNITY_FILTERS: readonly OpportunityFilter[] = ["all", "quick_win", "new_page", "lost"]

export type ScoreBand = "high" | "mid" | "low"

/** ≥ 75 groen, 50–74 oranje, < 50 grijs. */
export function scoreBand(score: number): ScoreBand {
  if (score >= 75) return "high"
  if (score >= 50) return "mid"
  return "low"
}

// --- Hulpfuncties ---------------------------------------------------------------------------

export function isOpportunitiesActive(status: OpportunitiesStatus) {
  return ACTIVE_OPPORTUNITY_STATUSES.includes(status)
}

/** Loopt er nog iets voor deze brief: de concurrentieanalyse of het maken van de brief zelf. */
export function isBriefInProgress(brief: OpportunityBrief | null | undefined) {
  if (!brief) return false
  return brief.status === "analysis" || isBriefActive(brief.status)
}

/** Kansen binnen een filterbadge. */
export function filterOpportunities(opportunities: Opportunity[], filter: OpportunityFilter) {
  return filter === "all" ? opportunities : opportunities.filter((item) => item.type === filter)
}

/**
 * De standaardselectie voor een brief: de bovenste drie die niet op "Later" staan en nog geen
 * brief hebben, binnen het maximum per analyse.
 */
export function defaultSelection(overview: KeywordOpportunitiesOverview): string[] {
  const limit = Math.min(3, Math.max(0, overview.max_brief_keywords))
  return overview.opportunities
    .filter((item) => item.action !== "later" && item.brief === null)
    .slice(0, limit)
    .map((item) => item.key)
}

export function weightsTotal(weights: ScoreWeights) {
  return weights.traffic + weights.feasibility + weights.value
}

/** Adres van het Zoekwoordkansen-scherm van een klant. */
export function opportunitiesHref(customerId: string) {
  return customerHref("zoekwoordKansen", customerId)
}

// --- API ------------------------------------------------------------------------------------

const API_BASE = "/api/keywords"

export class OpportunitiesError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
    this.name = "OpportunitiesError"
  }
}

async function overviewFetch(path: string, init?: RequestInit): Promise<KeywordOpportunitiesOverview> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, { cache: "no-store", ...init })
  } catch {
    throw new OpportunitiesError("Geen verbinding met de server.", 0)
  }
  const payload = (await response.json().catch(() => null)) as
    | (KeywordOpportunitiesOverview & { error?: string; detail?: unknown })
    | null
  if (!response.ok) {
    // De proxy zet de `detail` van de backend om naar `error`.
    const message = payload?.error?.trim() || (typeof payload?.detail === "string" ? payload.detail.trim() : "")
    throw new OpportunitiesError(message || "Er ging iets mis.", response.status)
  }
  if (!payload) {
    throw new OpportunitiesError("Onverwacht antwoord van de server.", response.status)
  }
  return payload
}

const opportunitiesPath = (customerId: string) => `/customers/${encodeURIComponent(customerId)}/opportunities`

/** De kansen; zonder gegevens `status: "idle"` en `has_result: false`. */
export function fetchOpportunities(customerId: string) {
  return overviewFetch(opportunitiesPath(customerId))
}

/** Start een run. 409 als er al een loopt, 400 als starten niet kan, 503 zonder wachtrij. */
export function startOpportunities(customerId: string) {
  return overviewFetch(`${opportunitiesPath(customerId)}/start`, { method: "POST" })
}

/** Slaat de gewichten op (som 100, anders 422); het antwoord heeft de nieuwe volgorde. */
export function saveWeights(customerId: string, weights: ScoreWeights) {
  return overviewFetch(`${opportunitiesPath(customerId)}/weights`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(weights),
  })
}
