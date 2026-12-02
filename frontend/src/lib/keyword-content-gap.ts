/**
 * Zoekwoorden › Content gap per klant: types, hulpjes en de API-aanroepen.
 * Alles loopt via de proxy onder `/api/keywords`.
 *
 * De types volgen `backend/app/features/keywords/gap_schemas.py` één-op-één (zelfde veldnamen).
 * Een domein is een kale host zonder `www.`; tijdstippen ISO met tijdzone; Ahrefs in units.
 */

import { customerHref } from "@/lib/active-customer"

// --- Statussen ------------------------------------------------------------------------------

/** `idle` = nog nooit opgehaald. */
/** `filtering` = Claude beoordeelt de kandidaten op relevantie (tussen `collecting` en `enriching`). */
export type ContentGapStatus =
  | "idle"
  | "pending"
  | "collecting"
  | "filtering"
  | "enriching"
  | "completed"
  | "failed"

export const ACTIVE_CONTENT_GAP_STATUSES: readonly ContentGapStatus[] = ["pending", "collecting", "filtering", "enriching"]

/**
 * Waarom starten niet kan:
 * no_scan = nog geen voltooide concurrentenscan;
 * too_few_competitors = minder dan 2 concurrenten in de top 5;
 * ahrefs_not_configured = geen Ahrefs-sleutel.
 */
export type ContentGapBlocked = "no_scan" | "too_few_competitors" | "ahrefs_not_configured"

/** Minimaal aantal concurrenten in de top 10 voor een gap-zoekwoord. */
export const MIN_GAP_COMPETITORS = 2

// --- Antwoord -------------------------------------------------------------------------------

export type GapKeyword = {
  keyword: string
  /** Genormaliseerde sleutel; gebruikt voor de selectie en het terugdraaien van uitsluitingen. */
  key: string
  volume: number | null
  kd: number | null
  /** Ahrefs-namen: commercial, informational, local, transactional, navigational, branded. */
  intents: string[]
  competitors_count: number
  /** Positie per concurrentdomein; null = niet in de top 10. */
  positions: Record<string, number | null>
  /** Positie van de klant; null = helemaal niet gevonden. */
  own_position: number | null
  /** Onderwerp (id uit `topics`); null = "Overig" of geen AI-filter. */
  topic_id: string | null
  /** Door Claude uitgesloten en door de specialist weer meegeteld (dan soms zonder cijfers). */
  restored: boolean
}

/** Onderwerp met het aantal relevante gap-zoekwoorden en hun gezamenlijke volume. */
export type GapTopic = {
  id: string
  name: string
  /** Dienst uit het klantprofiel; null = niet aan een dienst gekoppeld. */
  service: string | null
  count: number
  volume: number
}

/** Een door Claude uitgesloten zoekwoord. */
export type GapExcludedKeyword = {
  keyword: string
  key: string
  competitors_count: number
}

/** Uitsluitingen van één reden. */
export type GapExclusion = {
  reason: string
  /** Nederlandse omschrijving van de reden, bijv. "Vacatures". */
  label: string
  /** Eén voorbeeldzoekwoord; null = geen voorbeeld. */
  example: string | null
  count: number
  keywords: GapExcludedKeyword[]
}

/** Door Claude uitgesloten, door de specialist weer meegeteld. */
export type GapRestoredKeyword = GapExcludedKeyword & {
  reason: string
  label: string
}

/** Antwoord van beide endpoints. Zonder resultaat is `has_result` false en `keywords` leeg. */
export type ContentGapOverview = {
  status: ContentGapStatus
  error: string | null
  blocked: ContentGapBlocked | null
  has_result: boolean
  customer_domain: string
  /** Domeinen in kolomvolgorde. */
  competitors: string[]
  /** Alle gevonden gap-zoekwoorden, ook de afgekapte. */
  found: number
  /** De uitgewerkte zoekwoorden, op volume aflopend. */
  keywords: GapKeyword[]
  units: number
  max_units: number
  started_at: string | null
  completed_at: string | null
  /** De concurrentenscan is nieuwer dan deze content gap. */
  stale: boolean
  warnings: string[]
  /** Of het AI-relevantiefilter is toegepast (false bij een oud resultaat of als het is overgeslagen). */
  ai_applied: boolean
  /** Aantal relevante gap-zoekwoorden (na het AI-filter, inclusief weer meegeteld). */
  relevant: number
  excluded_count: number
  /** Op volume aflopend, "Overig" als laatste; leeg zonder AI-filter. */
  topics: GapTopic[]
  exclusions: GapExclusion[]
  restored: GapRestoredKeyword[]
  /** "Let op"-tekst van Claude over een twijfelachtige uitsluiting. */
  note: string | null
  /** Opgeslagen selectie voor Zoekwoordkansen (keyword-sleutels). */
  selection: string[]
}

// --- Hulpfuncties ---------------------------------------------------------------------------

export function isContentGapActive(status: ContentGapStatus) {
  return ACTIVE_CONTENT_GAP_STATUSES.includes(status)
}

export type IntentLabel = "Lokaal" | "Commercieel" | "Informatief" | "Navigatie"

/** Alle labels, in de volgorde van het filter. */
export const INTENT_LABELS: readonly IntentLabel[] = ["Commercieel", "Informatief", "Lokaal", "Navigatie"]

/** Eén label per zoekwoord, in deze volgorde van voorrang; null bij een lege lijst. */
export function intentLabel(intents: string[]): IntentLabel | null {
  const set = new Set(intents.map((intent) => intent.toLowerCase()))
  if (set.has("local")) return "Lokaal"
  if (set.has("commercial") || set.has("transactional")) return "Commercieel"
  if (set.has("informational")) return "Informatief"
  if (set.has("navigational") || set.has("branded")) return "Navigatie"
  return null
}

// Tweedelige extensies (bijv. "co.uk"): die vallen in hun geheel weg.
const SECOND_LEVEL = new Set(["co", "com", "org", "net", "ac", "gov"])

/** Korte kolomkop: het domein zonder "www." en zonder extensie ("rankmeister.nl" → "rankmeister"). */
export function domainLabel(domain: string) {
  const parts = domain.trim().toLowerCase().replace(/^www\./, "").split(".")
  if (parts.length <= 1) return parts[0] ?? domain
  const cut = parts.length >= 3 && SECOND_LEVEL.has(parts[parts.length - 2]) ? 2 : 1
  return parts.slice(0, parts.length - cut).join(".")
}

/** Id van het onderwerp "Overig" (zoekwoorden zonder onderwerp, `topic_id` null). */
export const OTHER_TOPIC_ID = "overig"

export function isOtherTopic(topic: Pick<GapTopic, "id" | "name">) {
  return topic.id === OTHER_TOPIC_ID || topic.name.trim().toLowerCase() === OTHER_TOPIC_ID
}

// --- Filters (alleen in de browser) ---------------------------------------------------------

export type GapFilterState = {
  /** Minimaal aantal concurrenten in de top 10 (2–5). */
  minCompetitors: number
  /** Onderwerp-id's; leeg = alle onderwerpen. */
  topics: string[]
  /** Leeg = alle intenties. */
  intents: IntentLabel[]
  /** null = geen ondergrens. */
  minVolume: number | null
  /** null = geen bovengrens. */
  maxKd: number | null
  /** Uitgesloten zoekwoorden onderaan de tabel tonen. */
  showExcluded: boolean
}

export const MIN_COMPETITOR_OPTIONS = [2, 3, 4, 5] as const

export const DEFAULT_GAP_FILTERS: GapFilterState = {
  minCompetitors: MIN_GAP_COMPETITORS,
  topics: [],
  intents: [],
  minVolume: null,
  maxKd: null,
  showExcluded: false,
}

/** Aantal actieve filters naast het aantal concurrenten (voor "+k" op de knop). */
export function extraFilterCount(filters: GapFilterState) {
  return (
    (filters.topics.length > 0 ? 1 : 0) +
    (filters.intents.length > 0 ? 1 : 0) +
    (filters.minVolume != null ? 1 : 0) +
    (filters.maxKd != null ? 1 : 0) +
    (filters.showExcluded ? 1 : 0)
  )
}

/** Of de filters zoekwoorden kunnen wegfilteren (uitgesloten tonen telt niet mee). */
export function narrowsKeywords(filters: GapFilterState) {
  return (
    filters.minCompetitors > MIN_GAP_COMPETITORS ||
    filters.topics.length > 0 ||
    filters.intents.length > 0 ||
    filters.minVolume != null ||
    filters.maxKd != null
  )
}

/**
 * De zoekwoorden die door de filters komen. Zonder volume of KD valt een zoekwoord alleen weg
 * als er op volume of KD gefilterd wordt; zonder onderwerp hoort het bij "Overig" (`otherTopicId`).
 */
export function filterGapKeywords(keywords: GapKeyword[], filters: GapFilterState, otherTopicId = OTHER_TOPIC_ID) {
  const topics = new Set(filters.topics)
  const intents = new Set<IntentLabel>(filters.intents)
  return keywords.filter((row) => {
    if (row.competitors_count < filters.minCompetitors) return false
    if (topics.size > 0 && !topics.has(row.topic_id ?? otherTopicId)) return false
    if (intents.size > 0) {
      const label = intentLabel(row.intents)
      if (!label || !intents.has(label)) return false
    }
    if (filters.minVolume != null && (row.volume == null || row.volume < filters.minVolume)) return false
    if (filters.maxKd != null && (row.kd == null || row.kd > filters.maxKd)) return false
    return true
  })
}

/** Een uitgesloten zoekwoord met zijn reden, voor de grijze rijen onderaan de tabel. */
export type GapExcludedRow = GapExcludedKeyword & { label: string }

/**
 * De uitgesloten zoekwoorden voor "Uitgesloten tonen". Ze hebben geen cijfers of onderwerp; alleen
 * het minimale aantal concurrenten wordt toegepast.
 */
export function excludedGapRows(exclusions: GapExclusion[], filters: GapFilterState): GapExcludedRow[] {
  return exclusions.flatMap((group) =>
    group.keywords
      .filter((row) => row.competitors_count >= filters.minCompetitors)
      .map((row) => ({ ...row, label: group.label }))
  )
}

/** Adres van het Content gap-scherm van een klant. */
export function contentGapHref(customerId: string) {
  return customerHref("zoekwoordContentGap", customerId)
}

// --- API ------------------------------------------------------------------------------------

const API_BASE = "/api/keywords"

export class ContentGapError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
    this.name = "ContentGapError"
  }
}

async function overviewFetch(path: string, init?: RequestInit): Promise<ContentGapOverview> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, { cache: "no-store", ...init })
  } catch {
    throw new ContentGapError("Geen verbinding met de server.", 0)
  }
  const payload = (await response.json().catch(() => null)) as
    | (ContentGapOverview & { error?: string; detail?: string })
    | null
  if (!response.ok) {
    // De proxy zet de `detail` van de backend om naar `error`.
    const message = payload?.error?.trim() || (typeof payload?.detail === "string" ? payload.detail.trim() : "")
    throw new ContentGapError(message || "Er ging iets mis.", response.status)
  }
  if (!payload) {
    throw new ContentGapError("Onverwacht antwoord van de server.", response.status)
  }
  return payload
}

const gapPath = (customerId: string) => `/customers/${encodeURIComponent(customerId)}/content-gap`

/** De content gap; zonder gegevens `status: "idle"` en `has_result: false`. */
export function fetchContentGap(customerId: string) {
  return overviewFetch(gapPath(customerId))
}

/** Start een run. 409 als er al een loopt, 400 als starten niet kan, 503 zonder wachtrij. */
export function startContentGap(customerId: string) {
  return overviewFetch(`${gapPath(customerId)}/start`, { method: "POST" })
}

const JSON_HEADERS = { "Content-Type": "application/json" }

/**
 * Een door Claude uitgesloten zoekwoord weer meetellen (`included: true`) of terugzetten naar
 * uitgesloten (`false`). 409 tijdens een run, 400 bij een onbekende sleutel.
 */
export function restoreGapKeyword(customerId: string, key: string, included: boolean) {
  return overviewFetch(`${gapPath(customerId)}/keywords`, {
    method: "PATCH",
    headers: JSON_HEADERS,
    body: JSON.stringify({ key, included }),
  })
}

/** Slaat de selectie voor Zoekwoordkansen op (leeg = wissen). 409 tijdens een run. */
export function saveGapSelection(customerId: string, keys: string[]) {
  return overviewFetch(`${gapPath(customerId)}/selection`, {
    method: "PUT",
    headers: JSON_HEADERS,
    body: JSON.stringify({ keys }),
  })
}
