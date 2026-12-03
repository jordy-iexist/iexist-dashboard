/**
 * Omzetpotentieel per klant: types, getalopmaak en de API-aanroepen.
 * Alles loopt via de proxy onder `/api/keywords` (het opslaan per zoekwoord via een eigen route,
 * omdat een zoekwoord spaties en andere tekens bevat die de algemene proxy weigert).
 *
 * De types volgen `backend/app/features/keywords/potential_schemas.py` één-op-één. Percentages
 * zijn fracties 0–1 (1,5% = 0.015), ook bij het opslaan; het scherm toont en vraagt procenten.
 *
 * Soort klant (`business_model`): "leads" (aanvragen) of "webshop" (bestellingen). De velden heten
 * bij beide hetzelfde (`leads`, `client_value_eur`); de teksten komen uit `labels(model)`.
 */

import { customerHref } from "@/lib/active-customer"

// --- Antwoord -------------------------------------------------------------------------------

export type PotentialState = "ok" | "no_prt"
export type PrtState = "ok" | "not_configured" | "not_tracked" | "error"
export type CtrMode = "own" | "standard"
export type AssumptionSource = "default" | "custom"
export type BusinessModel = "leads" | "webshop"
/** "profile" = volgt het webshop-vinkje uit het klantprofiel. */
export type BusinessModelSource = "profile" | "custom"
/** Bronnen van een rij: ProRankTracker, Search Console, Ahrefs en een Zoekwoordkans (nieuwe pagina). */
export type PotentialSource = "prt" | "gsc" | "ahrefs" | "opportunity"
/** "ranking": de site rankt of het zoekwoord wordt gevolgd; "new_page": kans uit Zoekwoordkansen. */
export type RowKind = "ranking" | "new_page"
/** "page": bestaande pagina; "new_page": nieuwe-paginakans; "no_page": zoekwoord zonder bekende pagina. */
export type PageKind = "page" | "new_page" | "no_page"
export type SourceStateValue =
  | "ok"
  | "not_configured"
  | "not_tracked"
  | "token_expired"
  | "no_property"
  | "not_fetched"
  | "none"
  | "error"
/** Top 3 in de werkvoorraad: zoekwoorden of pagina's (volgt de gekozen weergave). */
export type WorkQueueMode = "keywords" | "pages"
/** Waarom de standaardcurve geldt; null bij een eigen curve. */
export type CurveReason = "chosen" | "not_configured" | "token_expired" | "no_property" | "error" | "no_data"

export type PotentialAssumptions = {
  /** Fractie: 0.015 = 1,5%. */
  visit_to_lead: number
  /** Fractie: 0.25 = 25%. Opgeslagen waarde; bij een webshop rekent de backend met 100%. */
  lead_to_client: number
  /** null = nog niet ingevuld: dan geen bedragen. Bij een webshop: gemiddelde orderwaarde. */
  client_value_eur: number | null
  ctr_mode: CtrMode
  business_model: BusinessModel
  sources: Record<"visit_to_lead" | "lead_to_client" | "client_value_eur" | "ctr_mode", AssumptionSource> & {
    business_model: BusinessModelSource
  }
}

export type PotentialCurve = {
  source: CtrMode
  mode: CtrMode
  /** CTR (fractie) op positie 1–20; `values[i]` hoort bij positie i+1. */
  values: number[]
  own_positions: number
  min_impressions: number
  days: number
  property: string | null
  property_label: string | null
  reason: CurveReason | null
  message: string | null
}

export type PotentialKpis = {
  total_value_eur: number | null
  extra_visits: number
  extra_leads: number
  best_per_hour_eur: number | null
  best_keyword: string | null
}

export type PotentialRow = {
  key: string
  keyword: string
  volume: number | null
  /** Positie nu (1–100); null = niet in de top 100. */
  position: number | null
  target: number
  target_default: number
  target_custom: boolean
  hours: number
  hours_default: number
  hours_custom: boolean
  ctr_now: number
  ctr_target: number
  visits: number
  leads: number
  value_eur: number | null
  per_hour_eur: number | null
  rank: 1 | 2 | 3 | null
  /** De pagina die rankt (PRT, dan Search Console, dan Ahrefs); null bij een kans of onbekend. */
  url: string | null
  /** Alle bronnen waarin het zoekwoord voorkomt. */
  sources: PotentialSource[]
  /** true: volume ≈ vertoningen ÷ 3 uit Search Console (toon "≈"). */
  volume_estimated: boolean
  /** "new_page": positie null, standaard 16 uur. */
  kind: RowKind
}

/**
 * Eén groep in de weergave "Per pagina" (op € per uur aflopend). `keys` verwijst naar
 * `rows[].key` in de volgorde van de rijen. `hours` = het hoogste aantal uren van de
 * zoekwoorden (niet te bewerken).
 */
export type PotentialPage = {
  key: string
  kind: PageKind
  url: string | null
  /** Bijv. "/seo/"; null bij new_page/no_page. */
  path: string | null
  /** Het pad, "Nieuwe pagina · {zoekwoord}" of "Geen pagina · {zoekwoord}". */
  label: string
  keys: string[]
  keyword_count: number
  visits: number
  leads: number
  value_eur: number | null
  hours: number
  per_hour_eur: number | null
  rank: 1 | 2 | 3 | null
}

/** Toestand van één bron; `keywords` = het aantal rijen met deze bron. */
export type SourceState = {
  state: SourceStateValue
  message: string | null
  keywords: number
}

export type SourceStates = {
  /** ok | not_configured | not_tracked | error */
  prt: SourceState
  /** ok | not_configured | token_expired | no_property | error */
  gsc: SourceState
  /** ok | not_configured | not_fetched | error; bij ok kan `message` zeggen dat vernieuwen mislukte. */
  ahrefs: SourceState
  /** ok | none (nog geen Zoekwoordkansen-run) */
  opportunities: SourceState
  /** Laatste geslaagde Ahrefs-ophaling (ISO). */
  ahrefs_fetched_at: string | null
  /** Units van die ophaling. */
  ahrefs_units: number
}

/** Som over de rijen met winst; `keywords` = het aantal van die rijen. */
export type PotentialTotals = {
  keywords: number
  visits: number
  leads: number
  value_eur: number | null
  hours: number
  avg_per_hour_eur: number | null
}

/** De som uitgeschreven voor de bovenste rij (kaart "Berekening"). */
export type PotentialExample = {
  keyword: string
  volume: number
  position: number | null
  target: number
  ctr_now: number
  ctr_target: number
  visits: number
  visit_to_lead: number
  leads: number
  /** De gebruikte waarde: 1 bij een webshop. */
  lead_to_client: number
  client_value_eur: number | null
  value_eur: number | null
  hours: number
  per_hour_eur: number | null
  business_model: BusinessModel
}

export type KeywordPotentialOverview = {
  state: PotentialState
  customer_domain: string
  prt_state: PrtState
  prt_message: string | null
  has_value: boolean
  value_message: string | null
  assumptions: PotentialAssumptions
  curve: PotentialCurve
  kpis: PotentialKpis
  /** Op € per uur aflopend; rijen zonder winst onderaan. */
  rows: PotentialRow[]
  totals: PotentialTotals
  example: PotentialExample | null
  /** Weergave "Per pagina"; op € per uur aflopend. */
  pages: PotentialPage[]
  source_states: SourceStates
  fetched_at: string | null
}

export type WorkQueueResult = {
  created: number
  skipped: number
  titles: string[]
  skipped_titles: string[]
}

/**
 * Alleen meegestuurde velden veranderen; `null` zet terug op de standaard (waarde: leeg; soort
 * klant: het klantprofiel).
 */
export type AssumptionsPatch = Partial<{
  visit_to_lead: number | null
  lead_to_client: number | null
  client_value_eur: number | null
  ctr_mode: CtrMode | null
  business_model: BusinessModel | null
}>

/** `null` zet het veld terug op de regel. */
export type KeywordPatch = Partial<{ target: number | null; hours: number | null }>

// --- Grenzen --------------------------------------------------------------------------------

export const TARGET_MIN = 1
export const TARGET_MAX = 20
export const HOURS_MIN = 0.5
export const HOURS_MAX = 200

/** Bandbreedte van de schatting in de offerte (70%–130%). */
export const BAND_LOW = 0.7
export const BAND_HIGH = 1.3

/** Bevestiging bij "Ahrefs vernieuwen". */
export const AHREFS_COST_TEXT = "Dit kost Ahrefs-units (24 per zoekwoord, max 200 zoekwoorden)."

/** Korte namen voor de badges in de kolom Bron, en wat ze betekenen. */
export const SOURCE_BADGES: Record<PotentialSource, { label: string; title: string }> = {
  prt: { label: "PRT", title: "Gevolgd in ProRankTracker" },
  gsc: { label: "GSC", title: "Google Search Console" },
  ahrefs: { label: "Ahrefs", title: "Ahrefs (organische zoekwoorden)" },
  opportunity: { label: "Kans", title: "Nieuwe-paginakans uit Zoekwoordkansen" },
}

/** Vaste volgorde van de badges. */
export const SOURCE_ORDER: PotentialSource[] = ["prt", "gsc", "ahrefs", "opportunity"]

export const ESTIMATED_VOLUME_TITLE = "geschat uit Search Console-vertoningen"

export const LET_OP_TEXT =
  "Dit is een schatting om te prioriteren en het gesprek met de klant te onderbouwen – geen belofte. " +
  "Toon het richting klanten altijd als bandbreedte."

// --- Teksten per soort klant ----------------------------------------------------------------

export type PotentialLabels = {
  /** Waarde van de tegel "Soort klant". */
  model: string
  /** Aanname 1. */
  visitToLead: string
  /** Aanname 2; null bij een webshop (telt als 100% en is verborgen). */
  leadToClient: string | null
  /** Aanname 3. */
  value: string
  /** Toelichting bij aanname 3. */
  valueHint: string
  /** "aanvragen" / "bestellingen" (meervoud, klein). */
  leads: string
  /** Kolomkop in de tabel. */
  leadsColumn: string
  /** KPI-tegel en kop in de offerte. */
  extraLeads: string
  /** Melding als de waarde ontbreekt. */
  noValue: string
}

const LABELS: Record<BusinessModel, PotentialLabels> = {
  leads: {
    model: "Aanvragen",
    visitToLead: "Bezoek → aanvraag",
    leadToClient: "Aanvraag → klant",
    value: "Waarde nieuwe klant",
    valueHint: "gem. omzet jaar 1",
    leads: "aanvragen",
    leadsColumn: "Aanvragen",
    extraLeads: "Extra aanvragen",
    noValue: "Vul “Waarde nieuwe klant” in bij de aannames: zonder bedrag is er geen potentieel in euro's.",
  },
  webshop: {
    model: "Webshop",
    visitToLead: "Bezoek → bestelling",
    leadToClient: null,
    value: "Gemiddelde orderwaarde",
    valueHint: "per bestelling",
    leads: "bestellingen",
    leadsColumn: "Bestellingen",
    extraLeads: "Extra bestellingen",
    noValue: "Vul “Gemiddelde orderwaarde” in bij de aannames: zonder bedrag is er geen potentieel in euro's.",
  },
}

/** Alle teksten die verschillen tussen een klant met aanvragen en een webshop. */
export function labels(model: BusinessModel | null | undefined): PotentialLabels {
  return LABELS[model === "webshop" ? "webshop" : "leads"]
}

// --- Hulpfuncties ---------------------------------------------------------------------------

/** Rijen die iets opleveren (extra bezoek); alleen die tellen in het totaal en de offerte. */
export function gainingRows(rows: PotentialRow[]) {
  return rows.filter((row) => row.visits > 0)
}

/** De huidige top 3 (badges "top 1/2/3"), op volgorde. */
export function topThree(rows: PotentialRow[]) {
  return rows.filter((row) => row.rank != null).sort((a, b) => (a.rank ?? 0) - (b.rank ?? 0))
}

/** De huidige top 3 pagina's (badges "top 1/2/3"), op volgorde. */
export function topThreePages(pages: PotentialPage[]) {
  return pages.filter((page) => page.rank != null).sort((a, b) => (a.rank ?? 0) - (b.rank ?? 0))
}

/** Pad van een URL ("https://klant.nl/seo/" → "/seo/"); bij een ongeldige URL de URL zelf. */
export function urlPath(url: string) {
  try {
    return new URL(url).pathname || "/"
  } catch {
    return url
  }
}

/** Adres van het Omzetpotentieel-scherm van een klant. */
export function potentialHref(customerId: string) {
  return customerHref("potentieel", customerId)
}

/** Adres van de offerteversie (printbaar, met bandbreedtes). */
export function offerteHref(customerId: string) {
  return `${potentialHref(customerId)}/offerte`
}

// --- Getalopmaak (NL) -----------------------------------------------------------------------

export const DASH = "–"

const intFormat = new Intl.NumberFormat("nl-NL", { maximumFractionDigits: 0 })
const oneDecimal = new Intl.NumberFormat("nl-NL", { maximumFractionDigits: 1 })

/** 4400 → "4.400"; null → "–". */
export function formatNumber(value: number | null | undefined) {
  return value == null ? DASH : intFormat.format(Math.round(value))
}

/** Hooguit één decimaal: 4.4 → "4,4", 10 → "10". */
export function formatDecimal(value: number | null | undefined) {
  return value == null ? DASH : oneDecimal.format(value)
}

/** Hele euro's: 17700 → "€ 17.700"; null → "–". */
export function formatEuro(value: number | null | undefined) {
  return value == null ? DASH : `€ ${intFormat.format(Math.round(value))}`
}

/** Fractie als procent: 0.015 → "1,5%", 0.25 → "25%". `digits` = maximaal aantal decimalen. */
export function formatPercent(fraction: number | null | undefined, digits = 1) {
  if (fraction == null) return DASH
  const text = new Intl.NumberFormat("nl-NL", { maximumFractionDigits: digits }).format(fraction * 100)
  return `${text}%`
}

/** Extra bezoek: 290 → "+ 290"; 0 → "0". */
export function formatGain(value: number) {
  return value > 0 ? `+ ${formatNumber(value)}` : "0"
}

const shortDate = new Intl.DateTimeFormat("nl-NL", { day: "numeric", month: "short" })

/** ISO-datum → "3 dec"; null of ongeldig → null. */
export function formatShortDate(iso: string | null | undefined) {
  if (!iso) return null
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return null
  return shortDate.format(date).replace(/\.$/, "")
}

/** Positie nu: 9 → "9"; null → "–". */
export function formatPosition(position: number | null | undefined) {
  return position == null ? DASH : String(position)
}

/** Afronden voor een bandbreedte: ≥ 1000 op honderdtallen, ≥ 100 op tientallen, anders heel. */
function roundBand(value: number) {
  const size = Math.abs(value)
  const step = size >= 1000 ? 100 : size >= 100 ? 10 : 1
  return Math.round(value / step) * step
}

/** € 6.600 → "€ 4.600 – € 8.600". */
export function formatEuroBand(value: number | null | undefined) {
  if (value == null) return DASH
  return `${formatEuro(roundBand(value * BAND_LOW))} – ${formatEuro(roundBand(value * BAND_HIGH))}`
}

/** 290 → "200 – 380". */
export function formatNumberBand(value: number) {
  return `${formatNumber(roundBand(value * BAND_LOW))} – ${formatNumber(roundBand(value * BAND_HIGH))}`
}

/** 4,4 → "3,1 – 5,7". */
export function formatDecimalBand(value: number) {
  return `${formatDecimal(value * BAND_LOW)} – ${formatDecimal(value * BAND_HIGH)}`
}

/**
 * Getal uit een invoerveld (komma of punt als decimaalteken, punten als duizendtal bij een
 * komma); leeg of ongeldig = null.
 */
export function parseNumberInput(text: string): number | null {
  let value = text.trim().replace(/[€%\s]/g, "")
  if (!value) return null
  if (value.includes(",")) value = value.replace(/\./g, "").replace(",", ".")
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : null
}

/** Getal voor in een invoerveld: 1.5 → "1,5". */
export function toInputText(value: number | null | undefined, digits = 2) {
  if (value == null) return ""
  return new Intl.NumberFormat("nl-NL", { maximumFractionDigits: digits, useGrouping: false }).format(value)
}

// --- API ------------------------------------------------------------------------------------

const API_BASE = "/api/keywords"

export class PotentialError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
    this.name = "PotentialError"
  }
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, { cache: "no-store", ...init })
  } catch {
    throw new PotentialError("Geen verbinding met de server.", 0)
  }
  const payload = (await response.json().catch(() => null)) as (T & { error?: string; detail?: unknown }) | null
  if (!response.ok) {
    // De proxy zet de `detail` van de backend om naar `error`.
    const message = payload?.error?.trim() || (typeof payload?.detail === "string" ? payload.detail.trim() : "")
    throw new PotentialError(message || "Er ging iets mis.", response.status)
  }
  if (!payload) {
    throw new PotentialError("Onverwacht antwoord van de server.", response.status)
  }
  return payload
}

const potentialPath = (customerId: string) => `/customers/${encodeURIComponent(customerId)}/potential`

function patchJson(body: unknown): RequestInit {
  return { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
}

/**
 * Het overzicht; `refresh` haalt de gratis bronnen (PRT, Search Console) en de CTR-curve opnieuw
 * op (anders uit de cache). Ahrefs ververst alleen vanzelf na 30 dagen of via `refreshAhrefs`.
 */
export function fetchPotential(customerId: string, options: { refresh?: boolean } = {}) {
  const query = options.refresh ? "?refresh=true" : ""
  return apiFetch<KeywordPotentialOverview>(`${potentialPath(customerId)}${query}`)
}

/** Slaat aannames op (fracties 0–1; 422 daarbuiten). Geeft het hele overzicht terug. */
export function saveAssumptions(customerId: string, patch: AssumptionsPatch) {
  return apiFetch<KeywordPotentialOverview>(`${potentialPath(customerId)}/assumptions`, patchJson(patch))
}

/** Eigen doel (1–20) en/of uren (0,5–200) voor één zoekwoord. Geeft het hele overzicht terug. */
export function saveKeyword(customerId: string, keyword: string, patch: KeywordPatch) {
  return apiFetch<KeywordPotentialOverview>(
    `${potentialPath(customerId)}/keywords/${encodeURIComponent(keyword)}`,
    patchJson(patch)
  )
}

/**
 * Kaarten voor de huidige top 3 zoekwoorden (`mode = "keywords"`) of pagina's (`"pages"`).
 * 422 (met uitleg) zonder klantwaarde of zonder potentieel.
 */
export function toWorkQueue(customerId: string, mode: WorkQueueMode = "keywords") {
  return apiFetch<WorkQueueResult>(`${potentialPath(customerId)}/work-queue`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode }),
  })
}

/**
 * Haalt de Ahrefs-zoekwoorden opnieuw op (kost units). Altijd 200 met het hele overzicht; een
 * mislukte ophaling staat in `source_states.ahrefs.message` (de vorige stand blijft).
 */
export function refreshAhrefs(customerId: string) {
  return apiFetch<KeywordPotentialOverview>(`${potentialPath(customerId)}/ahrefs/refresh`, { method: "POST" })
}
