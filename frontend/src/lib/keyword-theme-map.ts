/**
 * Zoekwoorden › Themakaart per klant: types, labels, kleuren en de API-aanroepen.
 * Alles loopt via de proxy onder `/api/keywords`.
 *
 * De types volgen het contract met `backend/app/features/keywords/theme_schemas.py` één-op-één
 * (zelfde veldnamen, snake_case). Tijdstippen ISO met tijdzone; Ahrefs in units.
 */

import { customerHref } from "@/lib/active-customer"

// --- Statussen ------------------------------------------------------------------------------

/** `idle` = nog nooit gedraaid. */
export type ThemeMapStatus = "idle" | "pending" | "collecting" | "grouping" | "completed" | "failed"

export const ACTIVE_THEME_MAP_STATUSES: readonly ThemeMapStatus[] = ["pending", "collecting", "grouping"]

/** Status van één thema voor de klant. */
export type ThemeStatus = "sterk" | "te_dun" | "gap" | "geen_dienst" | "opkomend"

export type ThemeMapBlockedReason = "ahrefs_not_configured" | "no_scan" | "too_few_competitors"

export type ThemeMapBlocked = {
  reason: ThemeMapBlockedReason
  message: string
}

// --- Antwoord -------------------------------------------------------------------------------

export type Theme = {
  /** Stabiele slug binnen deze snapshot, bv. "t1". */
  id: string
  name: string
  /** Gekoppelde dienst uit het klantprofiel; null = geen. */
  service: string | null
  /** 0..5 voor de 6 grootste thema's (legenda + balk); null = valt onder Overig. */
  color_index: number | null
}

export type DistributionSegment = {
  /** null = Overig. */
  theme_id: string | null
  /** Geheel getal; de segmenten van een domein tellen op tot 100. */
  share_pct: number
}

export type DomainDistribution = {
  domain: string
  is_customer: boolean
  /** Som van het verkeer van de niet-merk-zoekwoorden in de steekproef. */
  total_traffic: number
  /** De 6 gekleurde thema's + Overig; lege lijst bij 0 verkeer. */
  segments: DistributionSegment[]
}

export type ThemeDetail = {
  theme_id: string
  name: string
  service: string | null
  /** Unieke rankende URL's met positie ≤ 10. */
  customer_pages: number
  /** Zoekwoorden in de top 10. */
  customer_keywords: number
  /** Aantal concurrenten dat sterk is in dit thema. */
  strong_competitors: number
  /** Aantal concurrenten in de kaart (noemer van "x / 5"). */
  competitor_count: number
  /** Concurrent met de meeste pagina's (> 0), anders null. */
  deepest: { domain: string; pages: number } | null
  status: ThemeStatus
}

export type ThemeKpis = {
  /** Thema's met ≥ 1 pagina van de klant. */
  customer_themes: number
  /** Waarvan status "sterk". */
  customer_strong: number
  /** Thema's met ≥ 1 pagina bij een concurrent. */
  competitor_themes: number
  /** ≥ 2 concurrenten sterk en de klant niet. */
  gaps: number
  /** Voorstellen met `has_service === true`. */
  fitting_expansions: number
}

export type AdjacentPair = {
  a_theme_id: string
  a_name: string
  b_theme_id: string
  b_name: string
  /** Concurrenten sterk in A én B. */
  both: number
  /** Concurrenten sterk in A (voor de zin bij het bovenste paar). */
  strong_in_a: number
  /** Aantal concurrenten (balk = both / total). */
  total: number
}

export type ExpansionItem = {
  theme_id: string
  name: string
  /** ≥ 1. */
  pages_suggested: number
  /** null = het profiel heeft geen diensten (kolom toont "—"). */
  has_service: boolean | null
  /** Grenst aan een sterk thema van de klant. */
  adjacent: boolean
  /** €, €€, €€€. */
  value_level: 1 | 2 | 3
  /** 0..100. */
  score: number
  status: ThemeStatus
}

export type ThemeMapSnapshot = {
  customer_domain: string
  /** De domeinen waarmee deze kaart gemaakt is (max 5). */
  competitors: string[]
  has_profile_services: boolean
  /** Alle thema's, op totaal verkeer aflopend. */
  themes: Theme[]
  /** Klant eerst, daarna de concurrenten in scanvolgorde. */
  distribution: DomainDistribution[]
  /** Eén rij per thema (zelfde volgorde als `themes`). */
  details: ThemeDetail[]
  kpis: ThemeKpis
  /** Max 4. */
  adjacent: AdjacentPair[]
  /** Max 4, score aflopend. */
  expansion: ExpansionItem[]
  /** "Waarom niet alles?"; null = blok niet tonen. */
  expansion_note: string | null
  sample: { keywords_per_domain: number; branded_excluded: number; ai_used: boolean }
}

export type ThemeMapOverview = {
  customer_id: string
  /** Klantdomein. */
  domain: string
  status: ThemeMapStatus
  error_message: string | null
  started_at: string | null
  completed_at: string | null
  /** Werkelijk verbruikt bij de laatste run. */
  ahrefs_units: number | null
  /** Schatting voor een nieuwe run. */
  unit_estimate: number
  blocked: ThemeMapBlocked | null
  /** De concurrentenscan is na deze themakaart vernieuwd (of het domein is gewijzigd). */
  stale: boolean
  has_profile_services: boolean
  /** De huidige vijf uit de concurrentenscan (voor de popover "Concurrenten: 5"). */
  competitors: string[]
  /** Laatste voltooide resultaat; blijft staan tijdens een nieuwe run. */
  snapshot: ThemeMapSnapshot | null
}

// --- Labels en kleuren ----------------------------------------------------------------------

export const THEME_STATUS_LABELS: Record<ThemeStatus, string> = {
  sterk: "Sterk",
  te_dun: "Te dun",
  gap: "Gap",
  geen_dienst: "Geen dienst",
  opkomend: "Opkomend",
}

/** Kleur van de statusbadge (klassen voor `Pill`). */
export const THEME_STATUS_CLASSES: Record<ThemeStatus, string> = {
  sterk: "bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300",
  te_dun: "bg-orange-100 text-orange-800 dark:bg-orange-900/30 dark:text-orange-300",
  gap: "bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-300",
  geen_dienst: "bg-muted text-muted-foreground",
  opkomend: "bg-violet-100 text-violet-800 dark:bg-violet-900/30 dark:text-violet-300",
}

// --- Hulpfuncties ---------------------------------------------------------------------------

export function isThemeMapActive(status: ThemeMapStatus) {
  return ACTIVE_THEME_MAP_STATUSES.includes(status)
}

/** Adres van het Themakaart-scherm van een klant. */
export function themeMapHref(customerId: string) {
  return customerHref("zoekwoordThemakaart", customerId)
}

// --- API ------------------------------------------------------------------------------------

const API_BASE = "/api/keywords"

export class ThemeMapError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
    this.name = "ThemeMapError"
  }
}

async function overviewFetch(path: string, init?: RequestInit): Promise<ThemeMapOverview> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, { cache: "no-store", ...init })
  } catch {
    throw new ThemeMapError("Geen verbinding met de server.", 0)
  }
  const payload = (await response.json().catch(() => null)) as
    | (ThemeMapOverview & { error?: string; detail?: unknown })
    | null
  if (!response.ok) {
    // De proxy zet de `detail` van de backend om naar `error`.
    const message = payload?.error?.trim() || (typeof payload?.detail === "string" ? payload.detail.trim() : "")
    throw new ThemeMapError(message || "Er ging iets mis.", response.status)
  }
  if (!payload) {
    throw new ThemeMapError("Onverwacht antwoord van de server.", response.status)
  }
  return payload
}

const themeMapPath = (customerId: string) => `/customers/${encodeURIComponent(customerId)}/theme-map`

/** De themakaart; nog nooit gedraaid = `status: "idle"` en `snapshot: null`. */
export function fetchThemeMap(customerId: string) {
  return overviewFetch(themeMapPath(customerId))
}

/** Start een run. 409 als er al een loopt of het geblokkeerd is, 503 zonder Ahrefs of wachtrij. */
export function startThemeMap(customerId: string) {
  return overviewFetch(`${themeMapPath(customerId)}/start`, { method: "POST" })
}
