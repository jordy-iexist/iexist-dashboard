/**
 * AI-zichtbaarheid per klant: types, notaties en de API-aanroepen.
 * Alles loopt via de proxy onder `/api/ai-visibility`.
 *
 * De types volgen het API-contract met `backend/app/features/ai_visibility/` één-op-één
 * (zelfde veldnamen, snake_case). Percentages 0–100 met één decimaal, tijdstippen ISO-8601 UTC.
 * Bron van de cijfers is de AI-tracking van ProRankTracker; het dashboard schrijft niets naar PRT.
 */

import { customerHref } from "@/lib/active-customer"

// --- Statussen ------------------------------------------------------------------------------

/** `none` = nog nooit vernieuwd (er is nog geen rij). */
export type AiVisibilityStatus = "none" | "pending" | "running" | "completed" | "failed"

export const ACTIVE_STATUSES: readonly AiVisibilityStatus[] = ["pending", "running"]

/** Stand van de PRT-koppeling bij de laatste geslaagde run. */
export type AiVisibilityState = "ok" | "not_configured" | "not_tracked" | "error"

// --- Antwoord -------------------------------------------------------------------------------

export type AiVisibilityQuota = {
  package_quota: number
  active_terms: number
  remaining_terms: number
}

export type AiVisibilityPlatformRef = { key: string; label: string }

/** Hoe AI over een merk schrijft (uit de Claude-analyse). */
export type AiSentiment = "positief" | "neutraal" | "negatief"

/** Stand van de Claude-analyse bij de laatste meting. */
export type AiAnalysisState = "ok" | "partial" | "unavailable"

export type AiVisibilitySentimentKpi = {
  /** Aandeel positief 0–100 onder de antwoorden waarin de klant genoemd wordt. */
  value: number | null
  /** Het vaakste sentiment. */
  label: AiSentiment | null
  /** Antwoorden met een sentiment. */
  count: number
}

export type AiVisibilityKpis = {
  share_of_voice: { value: number | null; best_competitor: { domain: string; value: number } | null }
  mentioned: { count: number; total: number; delta_month: number | null }
  cited: { count: number; total: number; delta_month: number | null }
  /**
   * Gemiddelde positie waar genoemd, één decimaal. `analysis` = plek tussen de genoemde merken volgens
   * Claude; `prt` = mention-rank van ProRankTracker (zonder analyse).
   */
  avg_position: { value: number | null; source?: "analysis" | "prt" | null }
  /** null = geen analyse, of de klant wordt volgens de analyse nergens genoemd. */
  sentiment: AiVisibilitySentimentKpi | null
}

export type AiVisibilityPlatform = {
  key: string
  label: string
  mentioned: number
  cited: number
  /** Gevolgde prompts op dit platform. */
  total: number
  /** Meest geciteerde andere domein (in hoeveel prompts). */
  top_competitor: { domain: string; count: number } | null
  /** Genoemd nu − genoemd een week geleden. */
  trend_week: number | null
}

export type AiVisibilityBadgeKind = "mentioned" | "cited" | "not_mentioned"

export type AiVisibilityPrompt = {
  prompt_id: number
  prompt: string
  location: string | null
  lang: string | null
  /** `rank` = beste mention-rank. */
  badge: { kind: AiVisibilityBadgeKind; rank: number | null }
  summary: string
  platforms: { key: string; tracked: boolean; mentioned: boolean; cited: boolean; rank: number | null }[]
}

/** Rij van "Bronnen die AI het vaakst citeert": top 8 plus altijd het eigen domein. */
export type AiVisibilitySource = {
  domain: string
  /** Aandeel 0–100 van alle citaties (zelfde telling als share of voice). */
  share: number
  /** In hoeveel prompts geciteerd. */
  prompts: number
  is_own: boolean
}

/** Gemiddeld genoemd-% over de prompts op één dag (uit `trend` van PRT, aangevuld per run). */
export type AiVisibilityDailyPoint = { date: string; value: number }

/** Tab "Genoemd": weekgemiddelde met de band ± de meetmarge (null = nog geen marge). */
export type AiVisibilityMentionedWeek = {
  /** ISO-week, "2026-W49". */
  week: string
  /** "wk 49". */
  label: string
  /** Gemeten dagen in die week. */
  days: number
  value: number
  low: number | null
  high: number | null
}

/** Een lijn in de tab "Share of voice": de klant of een van de twee sterkste concurrenten. */
export type AiVisibilitySovLine = { domain: string; is_own: boolean; latest: number | null }

export type AiVisibilitySovWeek = {
  week: string
  label: string
  /** Dag van de laatste meting in die week. */
  date: string
  /** Per lijn in `sov_lines`; null = onbekend. */
  values: (number | null)[]
}

export type AiVisibilityTimeline = {
  mentioned_weeks: AiVisibilityMentionedWeek[]
  sov_lines: AiVisibilitySovLine[]
  sov_weeks: AiVisibilitySovWeek[]
}

export type AiVisibilityReliability = {
  /** Dagen in de dagreeks. */
  days: number
  sample: {
    prompts: number
    platforms: number
    /** Gevolgde combinaties prompt × platform. */
    cells: number
    /** cells × 7 (PRT meet dagelijks). */
    per_week: number
  }
  /** 95%-marge van een weekgemiddelde, in procentpunten genoemd. */
  margin: number
  /** "Nederland · Nederlands". */
  settings: string | null
  /** De leeszin voor "Hoe lees je dit?". */
  reading: string
}

/** Rij van "Concurrenten volgens AI": de top 8 merken en altijd de klant zelf (`is_own`). */
export type AiVisibilityCompetitor = {
  name: string
  domain: string | null
  is_own: boolean
  /** Geanalyseerde antwoorden waarin het merk genoemd wordt. */
  mentioned: number
  mentioned_pct: number | null
  /** Plek tussen de genoemde merken. */
  avg_position: number | null
  sentiment: AiSentiment | null
  /** Hoe AI het merk omschrijft (1–2). */
  descriptions: string[]
  /** null = onbekend (geen domein of geen concurrentenoverzicht). */
  in_google_top10: boolean | null
}

/** Rij van "Per onderwerp". */
export type AiVisibilityTopic = {
  topic: string
  prompts: number
  /** % gevolgde antwoorden waarin de klant genoemd wordt. */
  visibility: number | null
  avg_position: number | null
  sentiment: AiSentiment | null
  /** Vaakst genoemde merk (de klant telt mee). */
  strongest_brand: string | null
  strongest_is_own: boolean
}

/** Soort van een adviespunt; de kaart op de werkvoorraad krijgt dezelfde soort. */
export type AiAdviceKind = "content" | "links" | "techniek"

/** Eén adviespunt (Figma 11:1554). */
export type AiAdviceItem = {
  /** Hash van de genormaliseerde tekst; vaste sleutel voor "Maak taken". */
  key: string
  text: string
  kind: AiAdviceKind
  /** Kaart op de werkvoorraad; null = (nog) niet op het bord of de kaart is verwijderd. */
  task_id?: string | null
}

export type AiAdvice = {
  items: AiAdviceItem[]
  generated_at: string | null
  model: string | null
}

/** ok = advies bij deze meting; unavailable = niet bijgewerkt (het vorige advies blijft staan als dat er is). */
export type AiAdviceState = "ok" | "unavailable"

export type AiVisibilityData = {
  state: AiVisibilityState
  /** Melding bij `state !== "ok"`. */
  message: string | null
  fetched_at: string
  /** Getrackte URL in PRT. */
  url: string | null
  brand: string
  /** Host zonder www. */
  own_domain: string
  quota: AiVisibilityQuota | null
  /** Volgorde van PRT, alleen platforms met ≥ 1 gevolgde prompt. */
  platforms_tracked: AiVisibilityPlatformRef[]
  /** null als `state !== "ok"`. */
  kpis: AiVisibilityKpis | null
  platforms: AiVisibilityPlatform[]
  prompts: AiVisibilityPrompt[]
  // Sinds de tijdlijn; kunnen ontbreken in data van een oudere run.
  sources?: AiVisibilitySource[]
  daily?: AiVisibilityDailyPoint[]
  timeline?: AiVisibilityTimeline | null
  /** null = te weinig gegevens (zie `reliability_message`). */
  reliability?: AiVisibilityReliability | null
  reliability_message?: string | null
  // Sinds de Claude-analyse; kunnen ontbreken in data van een oudere run.
  competitors?: AiVisibilityCompetitor[]
  /** De zin in het vak "Opvallend". */
  competitors_note?: string | null
  topics?: AiVisibilityTopic[]
  /** null = nog geen analyse gedraaid. */
  analysis_state?: AiAnalysisState | null
  analysis_message?: string | null
  // Sinds het advies; kunnen ontbreken in data van een oudere run.
  /** null = (nog) geen advies. */
  advice?: AiAdvice | null
  advice_state?: AiAdviceState | null
  /** Melding bij `advice_state === "unavailable"`. */
  advice_message?: string | null
}

export type PromptSuggestion = { prompt: string; topic: string; reason: string | null }

export type PromptSuggestions = {
  generated_at: string
  model: string | null
  items: PromptSuggestion[]
  sources: { keywords: number; queries: number; existing_prompts: number }
}

export type AiVisibilityResponse = {
  status: AiVisibilityStatus
  error_message: string | null
  started_at: string | null
  completed_at: string | null
  updated_at: string | null
  /** Data van de laatste geslaagde run; blijft staan tijdens en na een mislukte run. */
  data: AiVisibilityData | null
  suggestions: PromptSuggestions | null
}

export type PromptDetailLink = {
  url: string
  title: string | null
  rank: number | null
  kind: "link" | "citation" | null
  is_own: boolean
}

export type PromptDetailPlatform = {
  platform: string
  label: string
  tracked: boolean
  mentioned: boolean
  cited: boolean
  /** Mention-rank. */
  rank: number | null
  rank_week_ago: number | null
  // Sinds de Claude-analyse; kunnen ontbreken in een oudere opgeslagen meting.
  rank_yesterday?: number | null
  rank_month_ago?: number | null
  /** false = toen nog niet gevolgd. */
  measured_yesterday?: boolean
  measured_week_ago?: boolean
  measured_month_ago?: boolean
  /** Dit antwoord is door Claude gelezen. */
  analyzed?: boolean
  /** Hoe het antwoord over de klant schrijft. */
  sentiment?: AiSentiment | null
  /** Eigenschappen die AI de klant toeschrijft. */
  traits?: string[]
  /** Plek van de klant tussen de genoemde merken ("#position van brands_count"). */
  position?: number | null
  brands_count?: number | null
  answer_text: string | null
  /** De zinnen met de vermelding. */
  mention_sentences: string[]
  links: PromptDetailLink[]
}

export type PromptDetail = {
  prompt_id: number
  prompt: string
  fetched_at: string
  /** Volgorde van PRT, alleen gevolgde platforms. */
  platforms: PromptDetailPlatform[]
}

// --- Hulpfuncties ---------------------------------------------------------------------------

export function isAiVisibilityActive(status: AiVisibilityStatus) {
  return ACTIVE_STATUSES.includes(status)
}

/** Adres van het scherm AI-zichtbaarheid van een klant. */
export function aiVisibilityHref(customerId: string) {
  return customerHref("aiZichtbaarheid", customerId)
}

/** Percentage met hoogstens één decimaal in Nederlandse notatie: 8.5 → "8,5%"; null = "–". */
export function formatPercent(value: number | null | undefined) {
  if (value == null) return "–"
  return `${value.toLocaleString("nl-NL", { maximumFractionDigits: 1 })}%`
}

/** Positie met één decimaal: 3.4 → "#3,4"; null = "–". */
export function formatRankAverage(value: number | null | undefined) {
  if (value == null) return "–"
  return `#${value.toLocaleString("nl-NL", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}`
}

export const SENTIMENT_LABELS: Record<AiSentiment, string> = {
  positief: "Positief",
  neutraal: "Neutraal",
  negatief: "Negatief",
}

/** Procentpunten met één decimaal: 1.6 → "1,6". */
export function formatPoints(value: number) {
  return value.toLocaleString("nl-NL", { minimumFractionDigits: 1, maximumFractionDigits: 1 })
}

/** Verschil als pijl: 3 → "↑ 3", -1 → "↓ 1", 0 → "–"; null = null. */
export function formatDelta(value: number | null | undefined) {
  if (value == null) return null
  if (value === 0) return "–"
  return `${value > 0 ? "↑" : "↓"} ${Math.abs(value).toLocaleString("nl-NL")}`
}

// --- API ------------------------------------------------------------------------------------

const API_BASE = "/api/ai-visibility"

export class AiVisibilityError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
    this.name = "AiVisibilityError"
  }
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, { cache: "no-store", ...init })
  } catch {
    throw new AiVisibilityError("Geen verbinding met de server.", 0)
  }
  const payload = (await response.json().catch(() => null)) as (T & { error?: string; detail?: unknown }) | null
  if (!response.ok) {
    // De proxy zet de `detail` van de backend om naar `error`.
    const message = payload?.error?.trim() || (typeof payload?.detail === "string" ? payload.detail.trim() : "")
    throw new AiVisibilityError(message || "Er ging iets mis.", response.status)
  }
  if (!payload) {
    throw new AiVisibilityError("Onverwacht antwoord van de server.", response.status)
  }
  return payload
}

const customerPath = (customerId: string) => `/customers/${encodeURIComponent(customerId)}`

/** De stand; nog nooit vernieuwd = `status: "none"` zonder data. */
export function fetchAiVisibility(customerId: string) {
  return apiFetch<AiVisibilityResponse>(customerPath(customerId))
}

/** Start het ophalen uit ProRankTracker. 409 als er al een run loopt. */
export function refreshAiVisibility(customerId: string) {
  return apiFetch<AiVisibilityResponse>(`${customerPath(customerId)}/refresh`, { method: "POST" })
}

/** Antwoorden per platform van één prompt (uit de opgeslagen kopie). */
export function fetchPromptDetail(customerId: string, promptId: number) {
  return apiFetch<PromptDetail>(`${customerPath(customerId)}/prompts/${encodeURIComponent(String(promptId))}`)
}

/**
 * Zet elk adviespunt dat nog geen kaart heeft als eigen taak op de werkvoorraad. Geeft het bijgewerkte
 * antwoord terug (met `task_id` per punt). 409 als er geen advies is.
 */
export function createAdviceTasks(customerId: string) {
  return apiFetch<AiVisibilityResponse>(`${customerPath(customerId)}/advice/tasks`, { method: "POST" })
}

/** Laat Claude prompts voorstellen (synchroon, tot ongeveer een minuut). */
export function suggestPrompts(customerId: string) {
  return apiFetch<PromptSuggestions>(`${customerPath(customerId)}/prompt-suggestions`, { method: "POST" })
}
