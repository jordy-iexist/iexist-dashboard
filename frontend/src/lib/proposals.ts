// Voorstel voor de klant (akkoordlijst), intern deel: types (één-op-één met het contract en
// `backend/app/features/proposals/schemas.py`), de API-aanroepen via de ingelogde proxy
// `/api/proposals`, adressen, labels en `toPublicPreview` voor het voorbeeld van de klantpagina.
// Vrij van React. Importeert uit `work-queue.ts` (niet andersom, behalve types).

import type { PublicProposal } from "@/lib/proposal-share"
import { BOARD_PARAMS, STATUS_LABELS, WORK_BOARD_URL, type PointGroup, type WorkKind } from "@/lib/work-queue"

export type { PointGroup, WorkKind }

// --- Types ----------------------------------------------------------------------------------

export type ProposalStatus = "writing" | "concept" | "shared" | "answered" | "failed"
export type ProposalChoice = "akkoord" | "niet_akkoord" | "vraag"
export type ProposalResolution = "akkoord" | "niet_akkoord"

export type ProposalCounts = {
  total: number
  /** Keuze akkoord. */
  akkoord: number
  niet_akkoord: number
  /** Keuze vraag (ook als hij al is afgehandeld). */
  vraag: number
  /** Nog geen keuze. */
  pending: number
  /** Keuze vraag zonder `resolved_at`. */
  open_questions: number
}

export type ProposalSummary = {
  id: string
  customer_id: string
  customer_name: string
  status: ProposalStatus
  /** "YYYY-MM-DD" */
  reply_by: string | null
  /** `shared` en `reply_by` vóór vandaag. */
  overdue: boolean
  /** ISO-tijdstip. */
  shared_at: string | null
  submitted_at: string | null
  created_by_name: string | null
  created_at: string
  counts: ProposalCounts
}

export type ProposalItemCard = {
  status: "kans" | "voorstel" | "todo" | "doing" | "review" | "done" | "removed"
  title: string
  assignee_name: string | null
  resolved_by_source: boolean
  /** Vingerafdruk van de kaart wijkt af van die bij het schrijven. */
  changed: boolean
}

/** Eén punt op de paginakaart, om te kiezen (vinkje). */
export type ProposalPointOption = {
  key: string
  label: string
  group: PointGroup | null
}

/** De tekst bij één gekozen punt: Nu + Voorstel, of Aanpak. */
export type ProposalPointText = {
  key: string
  label: string
  current_text: string
  proposed_text: string
  approach: string
  /** Uit de kaart; null als het punt niet meer op de kaart staat. */
  group: PointGroup | null
  /** Keuze van de klant voor dit punt, en de afhandeling van een vraag. */
  choice?: ProposalChoice | null
  comment?: string | null
  chosen_at?: string | null
  resolution?: ProposalResolution | null
  resolved_at?: string | null
}

export type ProposalPointField = "label" | "current_text" | "proposed_text" | "approach"

/** Wijziging van één punt: alleen de meegestuurde velden tellen. */
export type ProposalPointPatch = { key: string } & Partial<Record<ProposalPointField, string>>

export type ProposalItem = {
  id: string
  position: number
  work_item_id: string | null
  category: WorkKind
  category_label: string
  title: string
  description: string
  current_text: string
  proposed_text: string
  impact: string
  /** Met `points` een samenvatting van de keuzes per punt (vraag > akkoord > niet akkoord). */
  choice: ProposalChoice | null
  comment: string | null
  chosen_at: string | null
  resolution: ProposalResolution | null
  resolved_by_name: string | null
  resolved_at: string | null
  /** null als de kaart niet meer bestaat. */
  card: ProposalItemCard | null
  /** Alleen bij een paginakaart (anders null): alle punten die nu op de kaart staan. */
  available_points?: ProposalPointOption[] | null
  /** De gekozen punten (paginakaart); anders null. */
  point_keys?: string[] | null
  /** Tekst per gekozen punt; null zolang Claude niet geschreven heeft. Vervangt dan Nu/Voorstel. */
  points?: ProposalPointText[] | null
  /** De keuze wijkt af van de punten in `points` ("Je keuze is gewijzigd"). */
  points_changed?: boolean
}

export type ProposalDetail = ProposalSummary & {
  intro: string
  share_token: string
  submitted_name: string | null
  error_message: string | null
  warning: string | null
  updated_at: string
  /** Aanspreekvorm van de klant, voor het voorbeeld van de klantpagina. */
  form_of_address?: "je" | "u"
  items: ProposalItem[]
}

export type ProposalCreate = { customer_id: string; card_ids: string[] }

export type ProposalPatch = { intro?: string; reply_by?: string }

export type ProposalItemField = "title" | "description" | "current_text" | "proposed_text" | "impact"

export type ProposalItemPatch = Partial<Pick<ProposalItem, ProposalItemField>> & {
  points?: ProposalPointPatch[]
}

// --- Grenzen en labels ----------------------------------------------------------------------

/** Hooguit zoveel kaarten per voorstel. */
export const MAX_PROPOSAL_CARDS = 20

/** Lengtegrenzen uit het contract. */
export const PROPOSAL_LIMITS = {
  title: 200,
  description: 2000,
  current_text: 2000,
  proposed_text: 2000,
  impact: 500,
  intro: 2000,
  point_label: 150,
  point_text: 1000,
} as const

/** Hooguit zoveel punten per onderdeel (paginakaart). */
export const MAX_PROPOSAL_POINTS = 20

/** Of een onderdeel over een paginakaart gaat (punten kiezen en teksten per punt). */
export function isPageItem(item: ProposalItem): boolean {
  return Array.isArray(item.available_points)
}

export const PROPOSAL_STATUS_LABELS: Record<ProposalStatus, string> = {
  writing: "Wordt geschreven",
  concept: "Concept",
  shared: "Gedeeld",
  answered: "Beantwoord",
  failed: "Mislukt",
}

/** Kleur van de statuspil (tonen van `Pill` in livegang/shared). */
export const PROPOSAL_STATUS_TONES: Record<ProposalStatus, "green" | "amber" | "red" | "blue" | "muted"> = {
  writing: "blue",
  concept: "muted",
  shared: "amber",
  answered: "green",
  failed: "red",
}

export const CHOICE_LABELS: Record<ProposalChoice, string> = {
  akkoord: "Akkoord",
  niet_akkoord: "Niet akkoord",
  vraag: "Vraag",
}

/** Waar de kaart van een onderdeel nu staat. */
export const CARD_STATUS_LABELS: Record<ProposalItemCard["status"], string> = {
  ...STATUS_LABELS,
  done: "Klaar",
  removed: "Verwijderd",
}

// --- Adressen -------------------------------------------------------------------------------

export const PROPOSALS_URL = `${WORK_BOARD_URL}/voorstellen`

/** Queryparameter van het klantfilter; dezelfde naam als op het bord. */
export const PROPOSALS_CUSTOMER_PARAM = BOARD_PARAMS.customer

/** Lijst met voorstellen, eventueel gefilterd op klant. */
export function proposalsHref(customerId?: string | null): string {
  const id = customerId?.trim()
  return id ? `${PROPOSALS_URL}?${new URLSearchParams({ [PROPOSALS_CUSTOMER_PARAM]: id })}` : PROPOSALS_URL
}

export function proposalHref(id: string): string {
  return `${PROPOSALS_URL}/${encodeURIComponent(id)}`
}

/** Pad van de openbare klantpagina. */
export function sharePath(token: string): string {
  return `/share/voorstel/${encodeURIComponent(token)}`
}

/** Volledige openbare link (met het adres van het dashboard); op de server alleen het pad. */
export function shareUrl(token: string): string {
  const path = sharePath(token)
  return typeof window === "undefined" ? path : `${window.location.origin}${path}`
}

// --- Datums ---------------------------------------------------------------------------------

const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/

const dateFormat = new Intl.DateTimeFormat("nl-NL", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "Europe/Amsterdam",
})

const isoDateFormat = new Intl.DateTimeFormat("en-CA", {
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  timeZone: "Europe/Amsterdam",
})

function parseDate(value: string): Date {
  // Een losse datum op het midden van de dag, zodat de tijdzone hem niet een dag verschuift.
  return new Date(DATE_ONLY.test(value) ? `${value}T12:00:00Z` : value)
}

/** "9 dec 2026" (zonder punt), of "" bij een lege of ongeldige datum. */
export function formatProposalDate(value: string | null | undefined): string {
  if (!value) return ""
  const date = parseDate(value)
  if (Number.isNaN(date.getTime())) return ""
  return dateFormat
    .formatToParts(date)
    .map((part) => (part.type === "month" ? part.value.replace(/\.$/, "") : part.value))
    .join("")
}

/** Datum als "YYYY-MM-DD" in Amsterdam (vandaag zonder argument). */
export function amsterdamIsoDate(value: string | Date = new Date()): string {
  const date = typeof value === "string" ? parseDate(value) : value
  return Number.isNaN(date.getTime()) ? "" : isoDateFormat.format(date)
}

// --- Weergave -------------------------------------------------------------------------------

function plural(count: number, one: string, many: string) {
  return `${count} ${count === 1 ? one : many}`
}

/** "4 van 8 beoordeeld" (de voortgang van de klant op een gedeeld voorstel). */
export function progressText(counts: ProposalCounts): string {
  return `${Math.max(0, counts.total - counts.pending)} van ${counts.total} beoordeeld`
}

/** "5 akkoord · 2 vraag (1 open) · 1 niet akkoord"; lege delen vallen weg. */
export function countsText(counts: ProposalCounts): string {
  const parts: string[] = []
  if (counts.akkoord > 0) parts.push(`${counts.akkoord} akkoord`)
  if (counts.vraag > 0) {
    const open = counts.open_questions > 0 && counts.open_questions !== counts.vraag ? ` (${counts.open_questions} open)` : ""
    parts.push(`${counts.vraag} vraag${open}`)
  }
  if (counts.niet_akkoord > 0) parts.push(`${counts.niet_akkoord} niet akkoord`)
  if (counts.pending > 0) parts.push(`${counts.pending} zonder keuze`)
  return parts.join(" · ")
}

/** Uitkomst van een punt: de keuze, of bij een vraag de afhandeling (null = nog open of geen keuze). */
export function pointOutcome(point: Pick<ProposalPointText, "choice" | "resolution">): ProposalResolution | null {
  if (point.choice === "vraag") return point.resolution ?? null
  return point.choice ?? null
}

/** "3 van 5 punten akkoord" (na contact meegeteld); null zonder punten. */
export function pointsAgreedText(item: ProposalItem): string | null {
  const points = item.points ?? []
  if (points.length === 0) return null
  const agreed = points.filter((point) => pointOutcome(point) === "akkoord").length
  return `${agreed} van ${points.length} ${points.length === 1 ? "punt" : "punten"} akkoord`
}

export function itemCountText(count: number): string {
  return plural(count, "onderdeel", "onderdelen")
}

/** "Jordy" uit "jordy@iexist.nl"; een naam zonder @ blijft zoals hij is. */
function preparedBy(name: string | null): string | null {
  const value = name?.trim()
  if (!value) return null
  if (!value.includes("@")) return value
  const local = value.split("@")[0]?.trim()
  return local ? local.charAt(0).toLocaleUpperCase("nl-NL") + local.slice(1) : null
}

/**
 * Het voorstel zoals de klant het ziet, voor het alleen-lezen voorbeeld in het dashboard.
 */
export function toPublicPreview(detail: ProposalDetail): PublicProposal {
  return {
    customer_name: detail.customer_name,
    form_of_address: detail.form_of_address === "u" ? "u" : "je",
    prepared_by: preparedBy(detail.created_by_name),
    created_on: amsterdamIsoDate(detail.created_at),
    reply_by: detail.reply_by,
    intro: detail.intro,
    state: detail.status === "answered" ? "submitted" : "open",
    submitted_at: detail.submitted_at,
    submitted_name: detail.submitted_name,
    items: [...detail.items]
      .sort((a, b) => a.position - b.position)
      .map((item) => ({
        id: item.id,
        position: item.position,
        category: item.category,
        category_label: item.category_label,
        title: item.title,
        description: item.description,
        current_text: item.current_text,
        proposed_text: item.proposed_text,
        impact: item.impact,
        choice: item.choice,
        comment: item.comment,
        points:
          item.points && item.points.length > 0
            ? item.points.map((point) => ({
                key: point.key,
                label: point.label,
                current_text: point.current_text,
                proposed_text: point.proposed_text,
                approach: point.approach,
                choice: point.choice ?? null,
                comment: point.comment ?? null,
              }))
            : null,
      })),
  }
}

// --- API ------------------------------------------------------------------------------------

const API_BASE = "/api/proposals"

/** Fout met de HTTP-status (0 = geen verbinding), zodat bijv. 404 en 409 apart te tonen zijn. */
export class ProposalError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
    this.name = "ProposalError"
  }
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, { cache: "no-store", ...init })
  } catch (error) {
    // Een afgebroken verzoek (AbortController) niet als verbindingsfout verpakken.
    if (error instanceof DOMException && error.name === "AbortError") throw error
    throw new ProposalError("Geen verbinding met de server.", 0)
  }
  const payload = (await response.json().catch(() => null)) as
    | (T & { error?: unknown; detail?: unknown })
    | null
  if (!response.ok || payload === null) {
    const message =
      (typeof payload?.error === "string" && payload.error.trim()) ||
      (typeof payload?.detail === "string" && payload.detail.trim()) ||
      "Er ging iets mis."
    throw new ProposalError(message, response.status)
  }
  return payload
}

function jsonInit(method: string, body: unknown): RequestInit {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }
}

const proposalPath = (id: string) => `/${encodeURIComponent(id)}`
const itemPath = (id: string, itemId: string) => `${proposalPath(id)}/items/${encodeURIComponent(itemId)}`

/** Alle voorstellen (nieuwste eerst), eventueel van één klant. */
export function listProposals(customerId: string | null, signal?: AbortSignal) {
  const search = customerId ? `?${new URLSearchParams({ customer_id: customerId })}` : ""
  return apiFetch<ProposalSummary[]>(search, { signal })
}

/** Nieuw voorstel uit kaarten in Kans; 201 met status `writing` (of `failed`). 409/503 met een zin. */
export function createProposal(body: ProposalCreate) {
  return apiFetch<ProposalDetail>("", jsonInit("POST", body))
}

export function fetchProposal(id: string, signal?: AbortSignal) {
  return apiFetch<ProposalDetail>(proposalPath(id), { signal })
}

/** Intro (alleen bij `concept`) of reactiedatum (bij `concept` of `shared`). */
export function updateProposal(id: string, patch: ProposalPatch) {
  return apiFetch<ProposalDetail>(proposalPath(id), jsonInit("PATCH", patch))
}

/** Verwijdert het voorstel; kaarten die nog In voorstel staan gaan terug naar Kans. */
/** Wat er bij verwijderen gebeurt, per status; voor het bevestigingsvenster. */
export function deleteProposalWarning(status: ProposalStatus): string {
  if (status === "shared") {
    return "De link die je de klant stuurde werkt daarna niet meer, en keuzes die de klant al maakte gaan verloren. Kaarten die nog In voorstel staan, gaan terug naar Kans."
  }
  if (status === "answered") {
    return "De reactie van de klant wordt mee verwijderd. Kaarten die al zijn ingepland of teruggezet blijven staan waar ze zijn; een kaart met een open vraag gaat terug naar Kans."
  }
  return "Kaarten die nog In voorstel staan, gaan terug naar Kans."
}

export function deleteProposal(id: string) {
  return apiFetch<{ ok: true }>(proposalPath(id), { method: "DELETE" })
}

/** Alles opnieuw laten schrijven (bij `concept` of `failed`); handmatige wijzigingen vervallen. */
export function rewriteProposal(id: string) {
  return apiFetch<ProposalDetail>(`${proposalPath(id)}/rewrite`, { method: "POST" })
}

/** Delen aan (vanuit `concept`, met optionele reactiedatum) of uit (vanuit `shared`). */
export function setProposalShared(id: string, shared: boolean, replyBy?: string | null) {
  const body: { shared: boolean; reply_by?: string } = { shared }
  if (shared && replyBy) body.reply_by = replyBy
  return apiFetch<ProposalDetail>(`${proposalPath(id)}/share`, jsonInit("POST", body))
}

export function updateProposalItem(id: string, itemId: string, patch: ProposalItemPatch) {
  return apiFetch<ProposalDetail>(itemPath(id, itemId), jsonInit("PATCH", patch))
}

/** Kiest de punten van een onderdeel met een paginakaart (minstens één); alleen bij `concept`. */
export function updateProposalItemPoints(id: string, itemId: string, pointKeys: string[]) {
  return apiFetch<ProposalDetail>(`${itemPath(id, itemId)}/points`, jsonInit("PATCH", { point_keys: pointKeys }))
}

/** Alleen dit onderdeel opnieuw laten schrijven; het voorstel gaat naar `writing`. */
export function rewriteProposalItem(id: string, itemId: string) {
  return apiFetch<ProposalDetail>(`${itemPath(id, itemId)}/rewrite`, { method: "POST" })
}

/** Haalt een onderdeel uit het voorstel; de kaart gaat terug naar Kans. */
export function deleteProposalItem(id: string, itemId: string) {
  return apiFetch<ProposalDetail>(itemPath(id, itemId), { method: "DELETE" })
}

/**
 * Legt vast wat een Vraag van de klant na contact is geworden. Bij een onderdeel met punten geldt
 * dat voor alle open vragen van het onderdeel.
 */
export function resolveProposalItem(id: string, itemId: string, resolution: ProposalResolution) {
  return apiFetch<ProposalDetail>(`${itemPath(id, itemId)}/resolve`, jsonInit("POST", { resolution }))
}

/**
 * Legt vast wat de Vraag bij één punt na contact is geworden. Na de laatste open vraag van het
 * onderdeel verschuift de kaart (akkoordpunten naar Te doen, anders Kans).
 */
export function resolveProposalPoint(id: string, itemId: string, pointKey: string, resolution: ProposalResolution) {
  return apiFetch<ProposalDetail>(
    `${itemPath(id, itemId)}/points/${encodeURIComponent(pointKey)}/resolve`,
    jsonInit("POST", { resolution })
  )
}
