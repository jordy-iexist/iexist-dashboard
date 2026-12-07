// Google-updates: bureaubreed scherm met de ranking-updates van Google (core, spam, Discover),
// een samenvatting per update en het verschil in klikken per klant. Types (één-op-één met
// `backend/app/features/google_updates/schemas.py`), de API-aanroepen via de proxy
// `/api/google-updates`, labels en datumnotaties. Vrij van React.

export const GOOGLE_UPDATES_URL = "/dashboard/google-updates"

/** Naam van de queryparameter met de gekozen update. */
export const UPDATE_PARAM = "update"

const API_BASE = "/api/google-updates"

// --- Types ----------------------------------------------------------------------------------

export type UpdateKind = "core" | "spam" | "discover" | "other"
export type UpdateStatus = "announced" | "rolling" | "done"

export type GoogleUpdateItem = {
  id: string
  title: string
  kind: UpdateKind
  status: UpdateStatus
  announced_at: string | null
  started_at: string | null
  ended_at: string | null
}

export type UpdateNote = {
  when: string | null
  /** Originele Engelse tekst; URL's staan erin als `<https://...>`. */
  text: string
}

export type SummaryState = "none" | "ok" | "not_configured" | "error"

export type UpdateSummary = {
  state: SummaryState
  message: string | null
  about: string | null
  guidance: string[]
  sources: string[]
  generated_at: string | null
}

export type ImpactState =
  | "none"
  | "ok"
  | "not_started"
  | "too_early"
  | "not_applicable"
  | "not_measured"
  | "not_configured"
  | "token_expired"
  | "error"

export type ImpactRowState =
  | "down"
  | "up"
  | "flat"
  | "low_volume"
  | "no_baseline"
  | "no_property"
  | "property_inaccessible"
  | "error"

export type ImpactWindow = {
  /** "YYYY-MM-DD" */
  current_start: string
  current_end: string
  previous_start: string
  previous_end: string
  days: number
}

export type ImpactCounts = {
  down: number
  up: number
  flat: number
  unmeasured: number
}

export type ImpactRow = {
  customer_id: string
  customer_name: string
  state: ImpactRowState
  clicks: number | null
  clicks_before: number | null
  delta_pct: number | null
  note: string | null
}

export type UpdateImpact = {
  state: ImpactState
  message: string | null
  measured_at: string | null
  /** Het meetvenster groeit nog; de cijfers worden dagelijks bijgewerkt. */
  provisional: boolean
  /** "YYYY-MM-DD": vanaf deze dag kan er gemeten worden (bij `too_early`). */
  measurable_from: string | null
  window: ImpactWindow | null
  counts: ImpactCounts
  /** Al gesorteerd door de backend. */
  rows: ImpactRow[]
}

export type GoogleUpdateDetail = GoogleUpdateItem & {
  /** Dag van de uitrol, alleen bij status "rolling". */
  day_number: number | null
  /** De melding op status.search.google.com. */
  source_url: string
  /** Pagina van Google Search Central. */
  doc_url: string | null
  /** Nieuwste eerst. */
  notes: UpdateNote[]
  summary: UpdateSummary
  impact: UpdateImpact
}

export type GoogleUpdatesOverview = {
  generated_at: string
  checked_at: string | null
  /** De feed is al even niet opgehaald. */
  feed_stale: boolean
  /** Er loopt nu een uitrol. */
  active: boolean
  updates: GoogleUpdateItem[]
  selected: GoogleUpdateDetail | null
}

export type GoogleUpdatesStatus = {
  active: boolean
  update_id: string | null
  title: string | null
}

// --- Adressen en labels ---------------------------------------------------------------------

/** Adres van het scherm, eventueel met een gekozen update. */
export function googleUpdatesHref(updateId?: string | null): string {
  const id = updateId?.trim()
  return id ? `${GOOGLE_UPDATES_URL}?${UPDATE_PARAM}=${encodeURIComponent(id)}` : GOOGLE_UPDATES_URL
}

const KIND_LABELS: Record<UpdateKind, string> = {
  core: "Core update",
  spam: "Spam update",
  discover: "Discover-update",
  other: "Update",
}

const STATUS_LABELS: Record<UpdateStatus, string> = {
  announced: "Aangekondigd",
  rolling: "Uitrol loopt",
  done: "Afgerond",
}

/** "Core update", "Spam update", "Discover-update" of "Update" (ook bij een onbekende soort). */
export function kindLabel(kind: string): string {
  return KIND_LABELS[kind as UpdateKind] ?? KIND_LABELS.other
}

/** "Aangekondigd", "Uitrol loopt" of "Afgerond"; een onbekende toestand blijft zichtbaar. */
export function statusLabel(status: string): string {
  return STATUS_LABELS[status as UpdateStatus] ?? status
}

// --- Datums ---------------------------------------------------------------------------------

const TIME_ZONE = "Europe/Amsterdam"
const DATE_ONLY = /^(\d{4})-(\d{2})-(\d{2})$/

const dayMonthFormat = new Intl.DateTimeFormat("nl-NL", { timeZone: TIME_ZONE, day: "numeric", month: "long" })
const yearFormat = new Intl.DateTimeFormat("nl-NL", { timeZone: TIME_ZONE, year: "numeric" })
const monthYearFormat = new Intl.DateTimeFormat("nl-NL", { timeZone: TIME_ZONE, month: "short", year: "numeric" })
const dateTimeFormat = new Intl.DateTimeFormat("nl-NL", {
  timeZone: TIME_ZONE,
  day: "numeric",
  month: "long",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
})

/**
 * Datum uit "YYYY-MM-DD" of een ISO-tijdstip. Een losse datum wordt als middag in Amsterdam
 * gelezen, zodat hij in elke tijdzone op dezelfde dag valt.
 */
function parseDate(value: string | null | undefined): Date | null {
  if (!value) return null
  const match = DATE_ONLY.exec(value.trim())
  const date = match
    ? new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]), 11))
    : new Date(value)
  return Number.isNaN(date.getTime()) ? null : date
}

function dayMonth(date: Date) {
  return dayMonthFormat.format(date)
}

function year(date: Date) {
  return yearFormat.format(date)
}

/** "24 november 2026"; null bij een lege of ongeldige waarde. */
export function formatLongDate(value: string | null | undefined): string | null {
  const date = parseDate(value)
  return date ? `${dayMonth(date)} ${year(date)}` : null
}

/** "24 november 2026 om 07:00"; null bij een lege of ongeldige waarde. */
export function formatDateTime(value: string | null | undefined): string | null {
  const date = parseDate(value)
  return date ? dateTimeFormat.format(date) : null
}

/** "dec 2026" (voor de tijdlijn); null bij een lege of ongeldige waarde. */
export function formatMonthYear(value: string | null | undefined): string | null {
  const date = parseDate(value)
  return date ? monthYearFormat.format(date).replace(".", "") : null
}

/**
 * Periode in gewone taal. Met `withYear` altijd het jaar erbij ("10 november t/m 24 november
 * 2026"); zonder alleen als de periode over de jaargrens gaat ("2 t/m 4 december").
 */
export function formatRange(
  start: string | null | undefined,
  end: string | null | undefined,
  { withYear = false }: { withYear?: boolean } = {}
): string | null {
  const from = parseDate(start)
  const to = parseDate(end)
  if (!from || !to) return null
  if (year(from) !== year(to)) {
    return `${dayMonth(from)} ${year(from)} t/m ${dayMonth(to)} ${year(to)}`
  }
  if (withYear) return `${dayMonth(from)} t/m ${dayMonth(to)} ${year(to)}`
  // Zelfde maand: de maand maar één keer ("2 t/m 4 december").
  const [fromDay, fromMonth] = dayMonth(from).split(" ")
  if (fromMonth === dayMonth(to).split(" ")[1]) return `${fromDay} t/m ${dayMonth(to)}`
  return `${dayMonth(from)} t/m ${dayMonth(to)}`
}

/** Regel onder de titel, afhankelijk van de toestand van de update. */
export function updateDateLine(update: GoogleUpdateItem): string | null {
  switch (update.status) {
    case "announced": {
      const announced = formatLongDate(update.announced_at)
      return announced
        ? `Aangekondigd op ${announced} · de uitrol is nog niet gestart`
        : "Aangekondigd · de uitrol is nog niet gestart"
    }
    case "rolling": {
      const started = formatLongDate(update.started_at)
      return started ? `Gestart op ${started} · de uitrol loopt nog` : "De uitrol loopt nog"
    }
    case "done": {
      const range = formatRange(update.started_at, update.ended_at, { withYear: true })
      if (range) return `Uitrol van ${range}`
      const ended = formatLongDate(update.ended_at)
      return ended ? `Uitrol afgerond op ${ended}` : "De uitrol is afgerond"
    }
    default:
      return null
  }
}

/** Datum voor de tijdlijn: de start, anders de aankondiging. */
export function timelineMonth(update: GoogleUpdateItem): string | null {
  return formatMonthYear(update.started_at ?? update.announced_at)
}

// --- Notities -------------------------------------------------------------------------------

export type NotePart = { type: "text"; text: string } | { type: "link"; href: string }

const NOTE_LINK = /<(https?:\/\/[^\s>]+)>/g

/** Splitst een notitie in tekst en links (`<https://...>` in de tekst van Google). */
export function splitNoteText(text: string): NotePart[] {
  const parts: NotePart[] = []
  let last = 0
  for (const match of text.matchAll(NOTE_LINK)) {
    const index = match.index ?? 0
    if (index > last) parts.push({ type: "text", text: text.slice(last, index) })
    parts.push({ type: "link", href: match[1] })
    last = index + match[0].length
  }
  if (last < text.length) parts.push({ type: "text", text: text.slice(last) })
  return parts
}

// --- API ------------------------------------------------------------------------------------

export class GoogleUpdatesError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
    this.name = "GoogleUpdatesError"
  }
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, { cache: "no-store", ...init })
  } catch (error) {
    // Een afgebroken verzoek (AbortController) niet als verbindingsfout verpakken.
    if (error instanceof DOMException && error.name === "AbortError") throw error
    throw new GoogleUpdatesError("Geen verbinding met de server.", 0)
  }
  const payload = (await response.json().catch(() => null)) as
    | (T & { error?: unknown; detail?: unknown })
    | null
  if (!response.ok || payload === null) {
    const message =
      (typeof payload?.error === "string" && payload.error.trim()) ||
      (typeof payload?.detail === "string" && payload.detail.trim()) ||
      "Er ging iets mis."
    throw new GoogleUpdatesError(message, response.status)
  }
  return payload
}

/** Tijdlijn plus de gekozen update; zonder id kiest de backend de lopende, anders de nieuwste. */
export function fetchOverview(updateId?: string | null, signal?: AbortSignal): Promise<GoogleUpdatesOverview> {
  const id = updateId?.trim()
  const query = id ? `?${UPDATE_PARAM}=${encodeURIComponent(id)}` : ""
  return apiFetch<GoogleUpdatesOverview>(`/overview${query}`, { signal })
}

/** Haalt de feed van Google nu op; geeft daarna het nieuwe overzicht. */
export function refreshFeed(signal?: AbortSignal): Promise<GoogleUpdatesOverview> {
  return apiFetch<GoogleUpdatesOverview>("/refresh", { method: "POST", signal })
}

/** Meet de klikken rond een update nu (±30 seconden); geeft het overzicht met die update. */
export function measureUpdate(id: string, signal?: AbortSignal): Promise<GoogleUpdatesOverview> {
  return apiFetch<GoogleUpdatesOverview>(`/${encodeURIComponent(id)}/measure`, { method: "POST", signal })
}
