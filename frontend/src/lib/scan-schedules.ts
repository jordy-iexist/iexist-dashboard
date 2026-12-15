// Automatische scans per klant: types van de backend (`/api/scan-schedules/...` via de proxy),
// de vaste labels en opmaak van datums en tijden in Europe/Amsterdam.

export type ScanType =
  | "seo_phase1"
  | "seo_phase2"
  | "seo_phase3"
  | "seo_phase4"
  | "keyword_competitors"
  | "content_gap"
  | "competitor_analysis"
  | "monthly_report"

export type ScanGroup = "seo_geo" | "keywords" | "reporting"

export type Cadence = "weekly" | "biweekly" | "monthly" | "quarterly"

export type ScanRunStatus = "queued" | "completed" | "failed" | "skipped"

export type ScanSchedule = {
  scan_type: ScanType
  label: string
  group: ScanGroup
  enabled: boolean
  cadence: Cadence
  /** 0 = maandag … 6 = zondag; alleen bij weekly/biweekly. */
  weekday: number | null
  /** 1–28; alleen bij monthly/quarterly. */
  day_of_month: number | null
  /** "HH:MM" in Europe/Amsterdam, minuten 00/15/30/45. */
  time_of_day: string
  allowed_cadences: Cadence[]
  available: boolean
  unavailable_reason: string | null
  cost_hint: string | null
  /** ISO 8601 (UTC). */
  next_run_at: string | null
  retry_until: string | null
  last_run_at: string | null
  last_status: ScanRunStatus | null
  last_message: string | null
  last_link: string | null
}

export type FixedScanKey = "sitemap_monitor" | "ai_visibility" | "competitor_monitor"

/** "toggle": aan/uit ("on"/"off"); "frequency": een keuze uit `options` (bv. "weekly"/"monthly"/"off"). */
export type FixedControl = "toggle" | "frequency"

/** Vaste ronde (vast tijdstip voor alle klanten), per klant aan/uit of met een frequentie. */
export type FixedScan = {
  key: FixedScanKey
  label: string
  /** Het vaste tijdstip, of "Uit". */
  description: string
  /** Draait echt: stand per klant aan, en koppeling en noodrem in orde. */
  enabled: boolean
  link: string
  control: FixedControl
  /** De stand per klant: "on"/"off" of een van `options`. */
  value: string
  options: string[]
  available: boolean
  unavailable_reason: string | null
}

export type CustomerScanSchedules = {
  customer_website_id: string
  auto_scans_enabled: boolean
  timezone: string
  schedules: ScanSchedule[]
  fixed: FixedScan[]
}

/** De instelbare velden van één scan (body van de PUT per scan). */
export type ScheduleSettings = {
  enabled: boolean
  cadence: Cadence
  weekday: number | null
  day_of_month: number | null
  time_of_day: string
}

export const SCAN_GROUPS: { key: ScanGroup; label: string }[] = [
  { key: "seo_geo", label: "SEO/GEO-scan" },
  { key: "keywords", label: "Zoekwoorden & concurrenten" },
  { key: "reporting", label: "Rapportage" },
]

export const CADENCE_LABELS: Record<Cadence, string> = {
  weekly: "Wekelijks",
  biweekly: "Elke 2 weken",
  monthly: "Maandelijks",
  quarterly: "Elk kwartaal",
}

/** Index = weekday van de backend (0 = maandag). */
export const WEEKDAY_LABELS = ["Maandag", "Dinsdag", "Woensdag", "Donderdag", "Vrijdag", "Zaterdag", "Zondag"]

export const DAYS_OF_MONTH = Array.from({ length: 28 }, (_, index) => index + 1)

/** 00:00 t/m 23:45 in stappen van 15 minuten. */
export const TIME_OPTIONS = Array.from({ length: 96 }, (_, index) => {
  const hours = String(Math.floor(index / 4)).padStart(2, "0")
  const minutes = String((index % 4) * 15).padStart(2, "0")
  return `${hours}:${minutes}`
})

/** Labels van de keuzes bij een vaste ronde met control "frequency". */
export const FIXED_OPTION_LABELS: Record<string, string> = {
  weekly: "Wekelijks",
  monthly: "Maandelijks",
  off: "Uit",
}

export const RUN_STATUS_LABELS: Record<ScanRunStatus, string> = {
  queued: "gestart",
  completed: "voltooid",
  failed: "mislukt",
  skipped: "overgeslagen",
}

export function usesWeekday(cadence: Cadence) {
  return cadence === "weekly" || cadence === "biweekly"
}

/** De instelbare velden van een scan, met alleen de dag die bij het ritme hoort. */
export function settingsOf(schedule: ScanSchedule): ScheduleSettings {
  const weekly = usesWeekday(schedule.cadence)
  return {
    enabled: schedule.enabled,
    cadence: schedule.cadence,
    weekday: weekly ? (schedule.weekday ?? 0) : null,
    day_of_month: weekly ? null : (schedule.day_of_month ?? 1),
    time_of_day: schedule.time_of_day,
  }
}

/**
 * Ander ritme: de dag die erbij hoort krijgt een zinnige standaard (de vorige weekdag of dag
 * van de maand als die er was, anders maandag of dag 1).
 */
export function withCadence(
  settings: ScheduleSettings,
  cadence: Cadence,
  previous: { weekday: number | null; day_of_month: number | null }
): ScheduleSettings {
  if (usesWeekday(cadence)) {
    return { ...settings, cadence, weekday: settings.weekday ?? previous.weekday ?? 0, day_of_month: null }
  }
  return { ...settings, cadence, weekday: null, day_of_month: settings.day_of_month ?? previous.day_of_month ?? 1 }
}

export function settingsKey(settings: ScheduleSettings) {
  return JSON.stringify([
    settings.enabled,
    settings.cadence,
    settings.weekday,
    settings.day_of_month,
    settings.time_of_day,
  ])
}

// --- Opmaak (Europe/Amsterdam, nl-NL) -----------------------------------------------------------

export const TIME_ZONE = "Europe/Amsterdam"

const dateTimeParts = new Intl.DateTimeFormat("nl-NL", {
  timeZone: TIME_ZONE,
  weekday: "short",
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
})

function parts(value: string | null | undefined) {
  if (!value) return null
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return null
  const map: Partial<Record<Intl.DateTimeFormatPartTypes, string>> = {}
  for (const part of dateTimeParts.formatToParts(date)) map[part.type] = part.value
  const clean = (text: string | undefined) => (text ?? "").replace(/\.$/, "")
  return {
    weekday: clean(map.weekday),
    day: map.day ?? "",
    month: clean(map.month),
    year: map.year ?? "",
    time: `${map.hour ?? ""}:${map.minute ?? ""}`,
  }
}

const currentYear = () =>
  new Intl.DateTimeFormat("nl-NL", { timeZone: TIME_ZONE, year: "numeric" }).format(new Date())

/** "15 dec" (met jaar als het niet dit jaar is). */
export function formatDay(value: string | null | undefined) {
  const p = parts(value)
  if (!p) return null
  return p.year === currentYear() ? `${p.day} ${p.month}` : `${p.day} ${p.month} ${p.year}`
}

/** "ma 22 dec 06:00" (met jaar als het niet dit jaar is). */
export function formatMoment(value: string | null | undefined) {
  const p = parts(value)
  if (!p) return null
  const year = p.year === currentYear() ? "" : ` ${p.year}`
  return `${p.weekday} ${p.day} ${p.month}${year} ${p.time}`
}

// --- API (client) ---------------------------------------------------------------------------------

const JSON_HEADERS = { "Content-Type": "application/json" }

async function request(path: string, init?: RequestInit): Promise<CustomerScanSchedules> {
  let response: Response
  try {
    response = await fetch(`/api/scan-schedules/${path}`, { cache: "no-store", ...init })
  } catch {
    throw new Error("Kon de server niet bereiken.")
  }
  const payload = (await response.json().catch(() => null)) as
    | (CustomerScanSchedules & { error?: string })
    | null
  if (!response.ok) {
    throw new Error(payload?.error?.trim() || "Er ging iets mis.")
  }
  if (!payload || !Array.isArray(payload.schedules)) {
    throw new Error("Onverwacht antwoord van de server.")
  }
  return { ...payload, fixed: Array.isArray(payload.fixed) ? payload.fixed : [] }
}

export function fetchScanSchedules(customerId: string) {
  return request(`customers/${encodeURIComponent(customerId)}`)
}

/** Hoofdschakelaar "Automatische scans voor deze klant". */
export function setAutoScansEnabled(customerId: string, enabled: boolean) {
  return request(`customers/${encodeURIComponent(customerId)}`, {
    method: "PUT",
    headers: JSON_HEADERS,
    body: JSON.stringify({ enabled }),
  })
}

/** Stand per klant van een vaste ronde ("on"/"off" of een frequentie); antwoord = de hele kaart. */
export function saveFixedScan(customerId: string, key: FixedScanKey, value: string) {
  return request(`customers/${encodeURIComponent(customerId)}/fixed/${encodeURIComponent(key)}`, {
    method: "PUT",
    headers: JSON_HEADERS,
    body: JSON.stringify({ value }),
  })
}

export function saveScanSchedule(customerId: string, scanType: ScanType, settings: ScheduleSettings) {
  return request(`customers/${encodeURIComponent(customerId)}/${encodeURIComponent(scanType)}`, {
    method: "PUT",
    headers: JSON_HEADERS,
    body: JSON.stringify(settings),
  })
}
