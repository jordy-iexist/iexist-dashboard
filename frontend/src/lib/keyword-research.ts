/**
 * Zoekwoorden › Zoekwoordonderzoek per klant: types, labels, kleuren en de API-aanroepen.
 * Alles loopt via de proxy onder `/api/keywords`.
 *
 * De types volgen `backend/app/features/keywords/research_schemas.py` één-op-één (zelfde
 * veldnamen). Tijdstippen ISO met tijdzone; Ahrefs in units.
 */

import type { Tone } from "@/components/livegang/shared"
import { customerHref } from "@/lib/active-customer"

// --- Statussen ------------------------------------------------------------------------------

/** `idle` = nog nooit gedraaid. */
export type ResearchStatus =
  | "idle"
  | "pending"
  | "collecting"
  | "enriching"
  | "grouping"
  | "completed"
  | "failed"

export const ACTIVE_RESEARCH_STATUSES: readonly ResearchStatus[] = [
  "pending",
  "collecting",
  "enriching",
  "grouping",
]

/**
 * Waarom starten niet kan: ahrefs_not_configured = geen Ahrefs-sleutel; no_sources = geen
 * diensten in het profiel, geen content gap, geen kansen en geen Search Console.
 */
export type ResearchBlocked = "ahrefs_not_configured" | "no_sources"

// --- Antwoord -------------------------------------------------------------------------------

export type ResearchSource = "gap" | "opportunity" | "gsc" | "seed"

/** De vier intenties van een groep (Claude kiest er één). */
export type ResearchIntent = "commercieel" | "lokaal" | "informatief" | "merk"

export type ResearchPriority = "hoog" | "middel" | "laag"

export type LandingKind = "new_page" | "improve" | "rewrite" | "blog" | "not_for_customer" | "none"

export type ResearchLanding = {
  kind: LandingKind
  /** Bij improve/rewrite de volledige URL. */
  url: string | null
  /** Kant-en-klaar, bijv. "Nieuwe pagina", "/websites verbeteren", "4 blogartikelen". */
  label: string
  /** Aantal blogartikelen bij `blog`. */
  count: number | null
}

export type ResearchCompetitor = {
  domain: string
  position: number
}

export type ResearchKeyword = {
  key: string
  keyword: string
  volume: number | null
  kd: number | null
  /** Ahrefs-namen (commercial, informational, …). */
  intents: string[]
  /** Positie van de klant (≤ 50); null = niet gevonden. */
  position: number | null
  /** Rankende pagina van de klant. */
  url: string | null
  /** De best scorende van de top 5 uit de concurrentenscan. */
  best_competitor: ResearchCompetitor | null
  sources: ResearchSource[]
  /** Handmatig naar deze groep verplaatst. */
  moved: boolean
}

export type ResearchGroup = {
  id: string
  name: string
  intent: ResearchIntent
  /** Past bij wat de klant verkoopt. */
  relevant: boolean
  /** Dienst uit het klantprofiel, "Lokaal" of null. */
  service: string | null
  /** Effectief: de handmatige keuze of de standaard (relevant en geen merk). */
  included: boolean
  /** Effectief; null = merkgroep ("—"). */
  priority: ResearchPriority | null
  priority_auto: ResearchPriority | null
  priority_overridden: boolean
  count: number
  volume: number
  /** Zoekwoorden met positie ≤ 10. */
  top10: number
  landing: ResearchLanding
  /** Op volume aflopend (zonder volume onderaan). */
  keywords: ResearchKeyword[]
}

export type ResearchKpis = {
  keywords: number
  groups: number
  volume: number
  top10: number
  /** 0–100, afgerond. */
  top10_pct: number
  included_groups: number
  included_keywords: number
}

/** Antwoord van alle drie de endpoints. Zonder resultaat is `has_result` false en de lijst leeg. */
export type KeywordResearchOverview = {
  status: ResearchStatus
  error: string | null
  blocked: ResearchBlocked | null
  has_result: boolean
  customer_domain: string
  customer_dr: number | null
  /** Top 5-domeinen uit de concurrentenscan. */
  competitors: string[]
  sources_used: ResearchSource[]
  /** false = de klant staat niet in Search Console (melding, geen fout). */
  gsc_available: boolean
  has_profile_services: boolean
  /** De content gap of de kansen zijn na deze run opnieuw voltooid. */
  stale: boolean
  kpis: ResearchKpis
  /** Aangevinkt eerst, dan prioriteit hoog > middel > laag > geen, dan volume aflopend. */
  groups: ResearchGroup[]
  warnings: string[]
  units: number
  max_units: number
  started_at: string | null
  completed_at: string | null
}

/** Alleen meegegeven velden wijzigen; null = terug naar automatisch. */
export type ResearchGroupEdit = {
  included?: boolean | null
  priority?: ResearchPriority | null
}

export type ResearchEditsPatch = {
  groups?: Record<string, ResearchGroupEdit> | null
  /** null = terug naar de oorspronkelijke groep. */
  moves?: Record<string, string | null> | null
}

// --- Labels en kleuren ----------------------------------------------------------------------

export const RESEARCH_INTENT_LABELS: Record<ResearchIntent, string> = {
  commercieel: "Commercieel",
  lokaal: "Lokaal",
  informatief: "Informatief",
  merk: "Merk",
}

export const PRIORITY_LABELS: Record<ResearchPriority, string> = {
  hoog: "Hoog",
  middel: "Middel",
  laag: "Laag",
}

export const PRIORITY_ORDER: readonly ResearchPriority[] = ["hoog", "middel", "laag"]

/** Hoog rood, middel oranje, laag neutraal. */
export const PRIORITY_PILL: Record<ResearchPriority, { tone: Tone; className?: string }> = {
  hoog: { tone: "red" },
  middel: { tone: "muted", className: "bg-orange-100 text-orange-800 dark:bg-orange-900/30 dark:text-orange-300" },
  laag: { tone: "muted" },
}

export const RESEARCH_SOURCE_LABELS: Record<ResearchSource, string> = {
  gap: "Content gap",
  opportunity: "Zoekwoordkansen",
  gsc: "Search Console",
  seed: "Diensten uit het klantprofiel",
}

// --- Hulpfuncties ---------------------------------------------------------------------------

export function isResearchActive(status: ResearchStatus) {
  return ACTIVE_RESEARCH_STATUSES.includes(status)
}

/** "Lager kijken" in de tabel en de export: geen landingspagina bij niet voor klant en merk. */
export function isLandingMuted(landing: ResearchLanding) {
  return landing.kind === "not_for_customer" || landing.kind === "none"
}

/** Zijn er handmatige keuzes die een nieuwe run zou wissen? */
export function hasManualEdits(overview: KeywordResearchOverview) {
  return overview.groups.some(
    (group) =>
      group.priority_overridden ||
      group.included !== (group.relevant && group.intent !== "merk") ||
      group.keywords.some((keyword) => keyword.moved)
  )
}

/** Adres van het Zoekwoordonderzoek-scherm van een klant. */
export function researchHref(customerId: string) {
  return customerHref("zoekwoordOnderzoek", customerId)
}

/** Adres van de printpagina (PDF via "Opslaan als PDF" in het printvenster). */
export function researchPrintHref(customerId: string) {
  return `${researchHref(customerId)}/print`
}

// --- API ------------------------------------------------------------------------------------

const API_BASE = "/api/keywords"

export class ResearchError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
    this.name = "ResearchError"
  }
}

async function overviewFetch(path: string, init?: RequestInit): Promise<KeywordResearchOverview> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, { cache: "no-store", ...init })
  } catch {
    throw new ResearchError("Geen verbinding met de server.", 0)
  }
  const payload = (await response.json().catch(() => null)) as
    | (KeywordResearchOverview & { error?: string; detail?: unknown })
    | null
  if (!response.ok) {
    // De proxy zet de `detail` van de backend om naar `error`.
    const message = payload?.error?.trim() || (typeof payload?.detail === "string" ? payload.detail.trim() : "")
    throw new ResearchError(message || "Er ging iets mis.", response.status)
  }
  if (!payload) {
    throw new ResearchError("Onverwacht antwoord van de server.", response.status)
  }
  return payload
}

const researchPath = (customerId: string) => `/customers/${encodeURIComponent(customerId)}/research`

/** Het onderzoek; zonder gegevens `status: "idle"` en `has_result: false`. */
export function fetchResearch(customerId: string) {
  return overviewFetch(researchPath(customerId))
}

/** Start een run (wist de handmatige keuzes). 409 als er al een loopt, 400/409 als starten niet kan. */
export function startResearch(customerId: string) {
  return overviewFetch(`${researchPath(customerId)}/start`, { method: "POST" })
}

/**
 * Slaat vinkjes, prioriteiten en verplaatsingen op. Onbekende groep of zoekwoord → 422; zonder
 * resultaat → 409. Het antwoord heeft de nieuwe cijfers en volgorde.
 */
export function saveResearchEdits(customerId: string, patch: ResearchEditsPatch) {
  return overviewFetch(`${researchPath(customerId)}/edits`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
  })
}
