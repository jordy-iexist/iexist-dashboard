/**
 * Zoekwoorden › Concurrenten per klant: types, hulpjes en de API-aanroepen.
 * Alles loopt via de proxy onder `/api/keywords`.
 *
 * De types volgen `backend/app/features/keywords/schemas.py` één-op-één (zelfde veldnamen).
 * Een domein is een kale host zonder `www.`; percentages zijn 0–100; tijdstippen ISO met
 * tijdzone; Ahrefs in units, Claude-verbruik in USD (`AiUsage.cost_usd`).
 */

import type { AiUsage } from "@/lib/competitor-analysis"

// --- Statussen en constanten ----------------------------------------------------------------

/** `idle` = nog nooit opgehaald. */
export type OverviewStatus =
  | "idle"
  | "pending"
  | "collecting"
  | "classifying"
  | "summarizing"
  | "completed"
  | "failed"

export const ACTIVE_OVERVIEW_STATUSES: readonly OverviewStatus[] = [
  "pending",
  "collecting",
  "classifying",
  "summarizing",
]

export type CompetitorType = "landelijk" | "regio" | "lokaal"

export const COMPETITOR_TYPE_LABELS: Record<CompetitorType, string> = {
  landelijk: "Landelijk",
  regio: "Regio",
  lokaal: "Lokaal",
}

/**
 * ahrefs = organische concurrenten; tracked = via de gevolgde zoekwoorden; monitor = uit de top 10
 * van een controle in Monitoring; manual = toegevoegd.
 */
export type CompetitorOrigin = "ahrefs" | "tracked" | "monitor" | "manual"

/**
 * Waar Gedeeld en Overlap op gebaseerd zijn; één basis per momentopname.
 * ahrefs = organische concurrenten; tracked = top 10 van gevolgde zoekwoorden (ProRankTracker);
 * monitor = top 10 uit de laatste controle in Monitoring.
 */
export type OverlapBasis = "ahrefs" | "tracked" | "monitor"

/** full = alles opnieuw ophalen; reuse = bewaarde gegevens hergebruiken ("Bijwerken"). */
export type RefreshMode = "full" | "reuse"

export type BlockedReason = "ahrefs_not_configured" | "no_website"

/**
 * ahrefs: ok | not_configured | error
 * prt: ok | not_configured | not_tracked | error
 * claude: ok | not_configured | error
 * profile: ok | empty
 */
export type SourceState = "ok" | "not_configured" | "not_tracked" | "empty" | "error"

/**
 * competitors: ok | empty | not_configured | error
 * heatmap: ok | no_profile | no_keywords | not_configured | error
 * summary: ok | not_configured | error | skipped
 */
export type SectionState =
  | "ok"
  | "empty"
  | "no_profile"
  | "no_keywords"
  | "not_configured"
  | "skipped"
  | "error"

export const TOP_COMPETITORS = 5
/**
 * Bij basis "tracked" en "monitor": een gevonden domein is concurrent vanaf zoveel zoekwoorden in
 * de top 10 (backend `SAMPLE_MIN_SHARED`). Bij een kleine steekproef vult de backend aan met de
 * vaakst voorkomende domeinen; die kunnen er dan op minder zoekwoorden staan.
 */
export const SAMPLE_MIN_SHARED = 2
export const MAX_MANUAL_COMPETITORS = 10
/** Onder dit aantal zoekwoorden toont een onderwerp "te weinig zoekwoorden" (lege `cells`). */
export const MIN_TOPIC_KEYWORDS = 5

// --- Antwoord -------------------------------------------------------------------------------

export type SourceInfo = {
  state: SourceState
  message: string | null
}

export type Sources = {
  ahrefs: SourceInfo
  prt: SourceInfo
  claude: SourceInfo
  profile: SourceInfo
}

/** Zoekwoord uit de steekproef waarop een concurrent in de top 10 staat (beste positie). */
export type SharedKeyword = {
  keyword: string
  position: number
}

export type Kpis = {
  organic_keywords: { value: number | null; top10: number | null }
  /** `change_pct` t.o.v. de vorige maand; null = onbekend. */
  organic_traffic: { value: number | null; change_pct: number | null }
  domain_rating: { value: number | null; competitor_median: number | null }
  /** Gemiddelde overlap met de vijf. */
  top5_overlap: { pct: number | null; shared_avg: number | null }
}

/** Rij in de tabel, met de handmatige keuzes toegepast. */
export type CompetitorRow = {
  domain: string
  origin: CompetitorOrigin
  type: CompetitorType | null
  type_source: "ai" | "manual" | null
  excluded: boolean
  excluded_source: "ai" | "manual" | null
  /** Bijv. "geen concurrent" of "handmatig uitgesloten". */
  exclude_reason: string | null
  /** Een van "de vijf": telt mee in de heatmap, de KPI's en de content gap. */
  in_top5: boolean
  /** Handmatig toegevoegd na de laatste run: nog geen cijfers, eerst "Bijwerken". */
  pending: boolean
  /**
   * Ahrefs-cijfers: alleen bij de vijf en handmatige concurrenten, anders null (bij basis
   * "ahrefs" komt de DR uit de organische concurrenten en staat die er wel).
   */
  domain_rating: number | null
  organic_keywords: number | null
  top10_keywords: number | null
  traffic: number | null
  shared: number
  overlap_pct: number
  /** Zoekwoorden uit de steekproef waarop dit domein in de top 10 staat, op positie; leeg bij basis "ahrefs". */
  keywords: SharedKeyword[]
}

export type CompetitorsSection = {
  state: SectionState
  message: string | null
  /**
   * De vijf op overlap aflopend, dan de overige concurrenten op Gedeeld aflopend, dan handmatige
   * zonder cijfers (`pending`), daarna de uitgesloten (die tekent de tabel niet).
   */
  rows: CompetitorRow[]
}

export type HeatmapColumn = {
  domain: string
  is_customer: boolean
  /** Lijst afgekapt: het aandeel kan hoger zijn. */
  truncated: boolean
}

/** `level` 0..3: 0–9, 10–24, 25–49, ≥50 procent. */
export type HeatmapCell = {
  pct: number
  level: number
}

/** `cells` loopt gelijk met `Heatmap.columns`; leeg bij te weinig zoekwoorden. */
export type HeatmapRow = {
  topic: string
  kind: "service" | "local"
  keywords: number
  cells: HeatmapCell[]
}

export type Heatmap = {
  state: SectionState
  message: string | null
  columns: HeatmapColumn[]
  rows: HeatmapRow[]
  universe: { total: number; tracked: number; assigned: number }
}

export type Summary = {
  state: SectionState
  message: string | null
  paragraph: string | null
  /** Precies drie bij state "ok". */
  points: string[]
}

/** Antwoord van alle endpoints. Zonder momentopname is `kpis` null en zijn de secties leeg. */
export type CompetitorOverview = {
  status: OverviewStatus
  error_message: string | null
  customer_id: string
  domain: string | null
  country: string
  fetched_at: string | null
  expires_at: string | null
  /** Ahrefs-units van de laatste run. */
  units: number
  unit_cap: number
  /** Schatting voor een volledige verversing (voor bij de knop). */
  unit_estimate: number
  /** Er zijn keuzes gemaakt sinds de laatste run die de vijf raken: toon "Bijwerken". */
  dirty: boolean
  blocked_reason: BlockedReason | null
  blocked_message: string | null
  warnings: string[]
  overlap_basis: OverlapBasis
  /** Aantal zoekwoorden in de steekproef bij basis "tracked" en "monitor". */
  tracked_sample: number
  /** De controle in Monitoring waaruit de steekproef komt (alleen bij basis "monitor"). */
  monitor_run_at: string | null
  monitor_run_id: string | null
  sources: Sources | null
  kpis: Kpis | null
  competitors: CompetitorsSection
  heatmap: Heatmap
  summary: Summary
  ai_usage: AiUsage | null
  model: string | null
}

// --- Hulpfuncties ---------------------------------------------------------------------------

export function isOverviewActive(status: OverviewStatus) {
  return ACTIVE_OVERVIEW_STATUSES.includes(status)
}

/** Basis waarbij de steekproef (zoekwoorden + top 10) bekend is. */
export function hasKeywordSample(basis: OverlapBasis) {
  return basis === "tracked" || basis === "monitor"
}

/**
 * Een oudere backend stuurt de velden van de steekproef nog niet mee: vul ze aan met leeg/null,
 * zodat de componenten er zonder controles op kunnen rekenen.
 */
function normalizeOverview(payload: CompetitorOverview): CompetitorOverview {
  const partial = payload as Partial<CompetitorOverview>
  const competitors = payload.competitors ?? { state: "empty", message: null, rows: [] }
  return {
    ...payload,
    overlap_basis: partial.overlap_basis ?? "ahrefs",
    tracked_sample: partial.tracked_sample ?? 0,
    monitor_run_at: partial.monitor_run_at ?? null,
    monitor_run_id: partial.monitor_run_id ?? null,
    competitors: {
      ...competitors,
      rows: (competitors.rows ?? []).map((row) => ({
        ...row,
        keywords: Array.isArray(row.keywords) ? row.keywords : [],
      })),
    },
  }
}

// --- API ------------------------------------------------------------------------------------

const API_BASE = "/api/keywords"

export class KeywordCompetitorsError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
    this.name = "KeywordCompetitorsError"
  }
}

async function overviewFetch(path: string, init?: RequestInit): Promise<CompetitorOverview> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, { cache: "no-store", ...init })
  } catch {
    throw new KeywordCompetitorsError("Geen verbinding met de server.", 0)
  }
  const payload = (await response.json().catch(() => null)) as
    | (CompetitorOverview & { error?: string })
    | null
  if (!response.ok) {
    throw new KeywordCompetitorsError(payload?.error?.trim() || "Er ging iets mis.", response.status)
  }
  if (!payload) {
    throw new KeywordCompetitorsError("Onverwacht antwoord van de server.", response.status)
  }
  return normalizeOverview(payload)
}

const overviewPath = (customerId: string) =>
  `/customers/${encodeURIComponent(customerId)}/competitors`

const jsonInit = (method: "POST" | "PATCH", body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
})

/** Het overzicht; zonder gegevens `status: "idle"`. Plant zelf een run in als het verlopen is. */
export function fetchCompetitorOverview(customerId: string) {
  return overviewFetch(overviewPath(customerId))
}

/** Start een verversing. 409 als er al een loopt, 400 als ophalen niet kan, 503 zonder wachtrij. */
export function refreshCompetitorOverview(customerId: string, mode: RefreshMode) {
  return overviewFetch(`${overviewPath(customerId)}/refresh`, jsonInit("POST", { mode }))
}

/** Voegt een concurrent handmatig toe; 400 bij het eigen domein, een dubbele of te veel. */
export function addManualCompetitor(customerId: string, domain: string) {
  return overviewFetch(`${overviewPath(customerId)}/manual`, jsonInit("POST", { domain }))
}

export function removeManualCompetitor(customerId: string, domain: string) {
  return overviewFetch(`${overviewPath(customerId)}/manual/remove`, jsonInit("POST", { domain }))
}

/**
 * Type en uitsluiting van één concurrent; beide velden worden altijd overschreven,
 * `null` = terug naar het oordeel van Claude.
 */
export function saveCompetitorChoice(
  customerId: string,
  choice: { domain: string; type: CompetitorType | null; excluded: boolean | null },
) {
  return overviewFetch(`${overviewPath(customerId)}/choice`, jsonInit("PATCH", choice))
}
