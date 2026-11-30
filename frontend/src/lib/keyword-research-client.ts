/**
 * Zoekwoordonderzoek › Klantversie: types, API-aanroepen en weergavehelpers.
 *
 * De types volgen het API-contract (`client_schemas.py` in de backend) één-op-één. De interne
 * aanroepen lopen via de proxy onder `/api/keywords`; de openbare pagina haalt de bevroren
 * `ClientReport` zelf op bij de backend (`/api/keywords/research-share/{token}`).
 */

import { ResearchError, researchHref, type ResearchPriority } from "@/lib/keyword-research"

// --- Types ----------------------------------------------------------------------------------

export type ClientFormOfAddress = "je" | "u"

export type ClientKeyword = {
  keyword: string
  /** Afgerond (<10 zoals het is, <1000 op 10, anders op 100); null mag. */
  volume: number | null
  /** Positie van de klant; null = niet gevonden. */
  position: number | null
}

export type ClientCompetitor = {
  domain: string
  /** Bijv. "staat bovenaan bij 3 van de 24 zoekwoorden"; aan te passen. */
  note: string
}

export type ClientGroup = {
  id: string
  /** Volgnummer ("Groep 1"), in de volgorde van het interne scherm. */
  number: number
  name: string
  priority: ResearchPriority | null
  /** Afgerond. */
  volume: number
  count: number
  top10: number
  /** Top 10 op volume. */
  keywords: ClientKeyword[]
  more_count: number
  /** Max 3. */
  competitors: ClientCompetitor[]
  description: string
  proposal: string
}

export type ClientKpis = {
  /** Afgerond; alleen de meegenomen groepen. */
  volume: number
  keywords: number
  top10: number
}

export type ClientChance = {
  group_id: string | null
  title: string
  text: string
}

/** De bevroren klantversie; ook het antwoord van de openbare route. */
export type ClientReport = {
  customer_name: string
  customer_domain: string
  prepared_by: string | null
  prepared_at: string
  country: string
  form_of_address: ClientFormOfAddress
  positions_measured_at: string | null
  intro: string
  kpis: ClientKpis
  chance: ClientChance
  groups: ClientGroup[]
}

export type ClientVersionStatus = "idle" | "writing" | "ready" | "failed"

/** Stand van de klantversie (intern). */
export type ClientVersion = {
  status: ClientVersionStatus
  error: string | null
  warning: string | null
  share_token: string | null
  /** null = niet gedeeld (de openbare link geeft dan een 404). */
  shared_at: string | null
  created_at: string | null
  updated_at: string | null
  content: ClientReport | null
  research_completed_at: string | null
  /** Het onderzoek of de vinkjes zijn gewijzigd sinds de kopie. */
  outdated: boolean
  can_start: boolean
  blocked_reason: string | null
}

export type ClientGroupTextsPatch = {
  description?: string
  proposal?: string
  /** Per domein de nieuwe regel. */
  competitor_notes?: Record<string, string>
}

/** Alleen meegegeven velden wijzigen. */
export type ClientTextsPatch = {
  intro?: string
  chance_title?: string
  chance_text?: string
  groups?: Record<string, ClientGroupTextsPatch>
}

/** Maximale lengte van een tekstveld (de backend kapt ook af). */
export const CLIENT_TEXT_MAX_LENGTH = 2000

// --- Adressen -------------------------------------------------------------------------------

/** Adres van het scherm Klantversie van een klant. */
export function clientVersionHref(customerId: string) {
  return `${researchHref(customerId)}/klantversie`
}

/** Pad van de openbare pagina (zonder domein). */
export function sharePath(token: string) {
  return `/share/zoekwoordonderzoek/${encodeURIComponent(token)}`
}

/** Volledige openbare link; alleen in de browser. */
export function shareUrl(token: string) {
  return `${window.location.origin}${sharePath(token)}`
}

// --- API ------------------------------------------------------------------------------------

const API_BASE = "/api/keywords"

async function versionFetch(path: string, init?: RequestInit): Promise<ClientVersion> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, { cache: "no-store", ...init })
  } catch {
    throw new ResearchError("Geen verbinding met de server.", 0)
  }
  const payload = (await response.json().catch(() => null)) as
    | (ClientVersion & { error?: string; detail?: unknown })
    | null
  if (!response.ok) {
    // De proxy zet de `detail` van de backend om naar `error`.
    const message = payload?.error?.trim() || (typeof payload?.detail === "string" ? payload.detail.trim() : "")
    throw new ResearchError(message || "Er ging iets mis.", response.status)
  }
  if (!payload || !payload.status) {
    throw new ResearchError("Onverwacht antwoord van de server.", response.status)
  }
  return payload
}

const clientPath = (customerId: string) => `/customers/${encodeURIComponent(customerId)}/research/client`

/** De stand; zonder klantversie `status: "idle"`. */
export function fetchClientVersion(customerId: string) {
  return versionFetch(clientPath(customerId))
}

/** Maakt (opnieuw) de bevroren kopie en laat Claude de teksten schrijven. 409 als het niet kan. */
export function startClientVersion(customerId: string) {
  return versionFetch(`${clientPath(customerId)}/start`, { method: "POST" })
}

/** Slaat aangepaste teksten op. 409 als de versie niet klaar is, 422 bij een onbekende groep of domein. */
export function saveClientTexts(customerId: string, patch: ClientTextsPatch) {
  return versionFetch(`${clientPath(customerId)}/texts`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
  })
}

/** Zet de openbare link aan of uit. 409 als de versie niet klaar is. */
export function setClientShared(customerId: string, shared: boolean) {
  return versionFetch(`${clientPath(customerId)}/share`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ shared }),
  })
}

// --- Bewerken -------------------------------------------------------------------------------

/** Past een tekstwijziging meteen toe op de kopie (voor de directe weergave). */
export function applyTextsPatch(report: ClientReport, patch: ClientTextsPatch): ClientReport {
  const groups = patch.groups
  return {
    ...report,
    intro: patch.intro ?? report.intro,
    chance: {
      ...report.chance,
      title: patch.chance_title ?? report.chance.title,
      text: patch.chance_text ?? report.chance.text,
    },
    groups: groups
      ? report.groups.map((group) => {
          const edit = groups[group.id]
          if (!edit) return group
          const notes = edit.competitor_notes
          return {
            ...group,
            description: edit.description ?? group.description,
            proposal: edit.proposal ?? group.proposal,
            competitors: notes
              ? group.competitors.map((competitor) =>
                  notes[competitor.domain] === undefined ? competitor : { ...competitor, note: notes[competitor.domain] }
                )
              : group.competitors,
          }
        })
      : report.groups,
  }
}

// --- Weergave -------------------------------------------------------------------------------

/** Afgerond zoekvolume: "± 2.900"; null = "—". De backend rondt al af. */
export function formatVolume(value: number | null | undefined) {
  return value == null ? "—" : `± ${Math.round(value).toLocaleString("nl-NL")}`
}

export type PositionTone = "green" | "orange" | "red"

/** "#6" (pagina 1), "pagina 3" of "niet gevonden". */
export function positionLabel(position: number | null | undefined) {
  if (position == null || position <= 0) return "niet gevonden"
  const rounded = Math.round(position)
  return rounded <= 10 ? `#${rounded}` : `pagina ${Math.ceil(rounded / 10)}`
}

/** Groen op pagina 1, oranje daarna, rood als de klant niet gevonden is. */
export function positionTone(position: number | null | undefined): PositionTone {
  if (position == null || position <= 0) return "red"
  return Math.round(position) <= 10 ? "green" : "orange"
}

/** Kleur van de badge "x van y" op pagina 1: rood onder 15%, oranje onder 50%, anders groen. */
export function top10Tone(top10: number, count: number): PositionTone {
  if (count <= 0 || top10 <= 0) return "red"
  const share = top10 / count
  return share < 0.15 ? "red" : share < 0.5 ? "orange" : "green"
}

/** Toegestane afwijking van de eenvoudige breuk (absoluut aandeel). */
const FRACTION_TOLERANCE = 0.03

/**
 * Deel op pagina 1 in gewone taal, zoals in het ontwerp: 30 van 150 → "1 op de 5". Eerst
 * de dichtstbijzijnde "1 op de n" (n = 2–10), dan "x op de 10", telkens binnen 3 procentpunt; anders een
 * percentage ("23%"). Zonder treffers "0 van de 150", en alles op pagina 1 "150 van de 150".
 */
export function top10Fraction(top10: number, keywords: number) {
  if (keywords <= 0) return "—"
  if (top10 <= 0) return `0 van de ${keywords.toLocaleString("nl-NL")}`
  if (top10 >= keywords) return `${keywords.toLocaleString("nl-NL")} van de ${keywords.toLocaleString("nl-NL")}`
  const share = top10 / keywords
  const denominator = Math.round(1 / share)
  if (denominator >= 2 && denominator <= 10 && Math.abs(1 / denominator - share) <= FRACTION_TOLERANCE) {
    return `1 op de ${denominator}`
  }
  const tenths = Math.round(share * 10)
  if (tenths >= 1 && tenths <= 9 && Math.abs(tenths / 10 - share) <= FRACTION_TOLERANCE) {
    return `${tenths} op de 10`
  }
  const pct = Math.round(share * 100)
  return `${pct < 1 ? "<1" : pct}%`
}

const monthYearFormat = new Intl.DateTimeFormat("nl-NL", {
  month: "long",
  year: "numeric",
  timeZone: "Europe/Amsterdam",
})

const longDateFormat = new Intl.DateTimeFormat("nl-NL", {
  day: "numeric",
  month: "long",
  year: "numeric",
  timeZone: "Europe/Amsterdam",
})

function parseDate(value: string | null | undefined) {
  if (!value) return null
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : date
}

/** "november 2026"; null bij een lege of ongeldige waarde. */
export function formatMonthYear(value: string | null | undefined) {
  const date = parseDate(value)
  return date ? monthYearFormat.format(date) : null
}

/** "25 november 2026"; null bij een lege of ongeldige waarde. */
export function formatLongDate(value: string | null | undefined) {
  const date = parseDate(value)
  return date ? longDateFormat.format(date) : null
}

/** Landnaam bij een landcode: "nl" → "Nederland". */
export function countryName(code: string | null | undefined) {
  if (!code) return null
  try {
    return new Intl.DisplayNames(["nl-NL"], { type: "region" }).of(code.toUpperCase()) ?? code.toUpperCase()
  } catch {
    return code.toUpperCase()
  }
}
