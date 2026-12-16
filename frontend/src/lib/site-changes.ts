/**
 * Aanpassingen per pagina: voorstellen en actiepunten van een klantsite beoordelen,
 * doorvoeren (zelf of via WordPress) en laten controleren op de live pagina. Alles loopt via
 * de proxy onder `/api/site-changes`.
 *
 * Doorvoeren via WordPress gaat altijd in twee stappen: eerst `prepare` (alleen lezen; geeft per
 * punt "nu live → wordt" en een `confirm_token`), daarna pas na een expliciete bevestiging de
 * schrijfroute met dat token. Er is geen functie die zonder token schrijft.
 */

import { seoGeoSectionHref } from "@/lib/seo-geo-sections"

export type Topic =
  | "meta_title"
  | "meta_description"
  | "headings"
  | "text"
  | "faq"
  | "image_alt"
  | "internal_links"
  | "technical"
  | "performance"
  | "other"

export type ChangeStatus = "open" | "goedgekeurd" | "afgewezen" | "doorgevoerd"
export type ChangeSourceKind = "content_suggestion" | "scan_issue"
export type ChangeAction = "approve" | "reject" | "reopen" | "done"

export type ChangeSourceRef = { suggestion_id?: string; issue_id?: string }

export type VerifyDetail = {
  checked_at: string
  message: string | null
  live_value: string | null
  missing: string[]
}

export type ChangeItem = {
  key: string
  change_id: string | null
  source_kind: ChangeSourceKind
  source_ref: ChangeSourceRef
  topic: Topic
  title: string
  description: string | null
  current_value: string | null
  /** null bij actiepunten. */
  proposed_value: string | null
  approved_value: string | null
  edited: boolean
  /** Voorstel: waarom; actiepunt: aanpak. */
  rationale: string | null
  ref: string | null
  severity: "laag" | "middel" | "hoog" | null
  item_label: string | null
  status: ChangeStatus
  checkable: boolean
  /** true = live teruggezien, false = gecontroleerd maar niet gevonden, null = niet gecontroleerd. */
  verified: boolean | null
  verify_detail: VerifyDetail | null
  /** Weergavenaam. */
  reviewed_by: string | null
  reviewed_at: string | null
  done_by: string | null
  done_at: string | null
  /** Bij afgewezen punten: de reden. */
  note: string | null
  /** Herkomst: fase 1, 3 of 4, of 6 = Monitor. Ontbreekt bij een oudere backend. */
  source_phase?: number | null
  source_date?: string | null
  /** Code uit de scanlijst ("T5.2"); alleen bij actiepunten. */
  code?: string | null
  /** Welke WordPress-knop er kan komen. Ontbreekt bij een oudere backend. */
  apply?: ApplyInfo | null
  /** Wat het dashboard via WordPress heeft gedaan (live gezet of concept). */
  applied?: AppliedInfo | null
}

export type ApplyMode = "rankmath" | "elementor"

/** rankmath = direct live (meta), elementor = eerst als concept (zichtbare tekst, V4). */
export type ApplyInfo = { mode: ApplyMode | null; blocked_reason: string | null }

export type AppliedInfo = {
  via: ApplyMode | string | null
  at: string | null
  /** Weergavenaam. */
  by: string | null
  /** true = staat als concept in WordPress, nog niet gepubliceerd. */
  concept: boolean
  can_revert: boolean
  previous_value: string | null
  error: string | null
  /** Bij een concept: links die de backend al heeft (anders via `previewPage`). */
  preview_url?: string | null
  edit_url?: string | null
}

/** Koppeling van de klantsite met WordPress (gedeeld op domein). */
export type WordPressInfo = {
  connected: boolean
  site_name: string | null
  /** Collega (e-mailadres) van wie de koppeling is; null = eigen koppeling. */
  shared_by: string | null
  rank_math: boolean
  /** null = niet vastgesteld. */
  elementor_v4: boolean | null
  problem: string | null
}

export type PageSummary = {
  url: string
  path: string
  title: string | null
  open_count: number
  approved_count: number
  done_count: number
}

export type SourceKind = "nulmeting" | "content" | "kwartaal" | "monitor"

/** Een voltooide scan waaruit de punten komen ("nulmeting", 10 dec). */
export type SourceInfo = { kind: SourceKind; label: string; date: string }

export type PagesResponse = {
  pages: PageSummary[]
  totals: { open: number; approved: number; done: number }
  has_sources: boolean
  /** Ontbreekt bij een oudere backend. */
  sources?: SourceInfo[]
  /** Goedgekeurde punten die via WordPress door te voeren zijn ("Doorvoeren op de site (n)"). */
  approved_count?: number
}

export type SchemaSummary = {
  status: "none" | "suggested" | "approved" | "rejected" | "placed"
  types: string[]
  placed_at: string | null
  verified: boolean | null
}

export type ChangeGroup = { topic: Topic; label: string; items: ChangeItem[] }

export type PageDetail = {
  url: string
  path: string
  title: string | null
  /** Status open + goedgekeurd. */
  groups: ChangeGroup[]
  rejected: ChangeItem[]
  /** Nieuwste eerst. */
  done: ChangeItem[]
  schema: SchemaSummary | null
  last_checked_at: string | null
  /** Ontbreekt bij een oudere backend. */
  wordpress?: WordPressInfo | null
}

export type PageCheckResponse = {
  page: PageDetail
  checked: number
  verified: number
  resolved_issues: number
}

export const TOPIC_LABELS: Record<Topic, string> = {
  meta_title: "Meta title",
  meta_description: "Meta description",
  headings: "Koppen",
  text: "Tekst",
  faq: "FAQ",
  image_alt: "Alt-teksten",
  internal_links: "Interne links",
  technical: "Techniek",
  performance: "Performance",
  other: "Overig",
}

export const SCHEMA_STATUS_LABELS: Record<SchemaSummary["status"], string> = {
  none: "Geen voorstel",
  suggested: "Voorstel klaar",
  approved: "Goedgekeurd",
  rejected: "Afgewezen",
  placed: "Geplaatst",
}

function parseDate(value: string | null | undefined): Date | null {
  if (!value) return null
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : date
}

/** "9 dec" (met jaar als het niet dit jaar is); null bij geen of een ongeldige datum. */
export function shortDate(value: string | null | undefined): string | null {
  const date = parseDate(value)
  if (!date) return null
  const sameYear = date.getFullYear() === new Date().getFullYear()
  return date.toLocaleDateString(
    "nl-NL",
    sameYear ? { day: "numeric", month: "short" } : { day: "numeric", month: "short", year: "numeric" }
  )
}

/** "15 dec, 10:12"; null bij geen of een ongeldige datum. */
export function shortDateTime(value: string | null | undefined): string | null {
  const date = parseDate(value)
  if (!date) return null
  return `${shortDate(value)}, ${date.toLocaleTimeString("nl-NL", { hour: "2-digit", minute: "2-digit" })}`
}

/** True voor actiepunten uit een scan (geen tekstvoorstel). */
export function isIssueItem(item: ChangeItem) {
  return item.source_kind === "scan_issue" || item.proposed_value === null
}

/**
 * Herkomst van een punt: "Voorstel · fase 3, 9 dec" bij voorstellen, "Fase 1, 10 dec" of
 * "Monitor, 15 dec" bij actiepunten. null als de backend (nog) niets meestuurt.
 */
export function sourceLabel(item: ChangeItem): string | null {
  const phase = item.source_phase ?? null
  const date = shortDate(item.source_date)
  if (phase === null && !date) return null
  const where = phase === null ? null : phase === 6 ? "monitor" : `fase ${phase}`
  const origin = [where, date].filter(Boolean).join(", ")
  if (!isIssueItem(item)) return `Voorstel · ${origin}`
  return origin.charAt(0).toUpperCase() + origin.slice(1)
}

export const API_BASE = "/api/site-changes"

/** Fout met de HTTP-status, zodat een 404 ("geen punten op deze URL") of 409 apart te tonen is. */
export class SiteChangesError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
  }
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, { cache: "no-store", ...init })
  const payload = (await response.json().catch(() => null)) as (T & { error?: string }) | null
  if (!response.ok) {
    throw new SiteChangesError(payload?.error?.trim() || "Er ging iets mis.", response.status)
  }
  return payload as T
}

export function fetchPages(customerId: string) {
  return apiFetch<PagesResponse>(`/customers/${encodeURIComponent(customerId)}/pages`)
}

export async function fetchPageDetail(customerId: string, url: string): Promise<PageDetail> {
  const response = await fetch(
    `${API_BASE}/customers/${encodeURIComponent(customerId)}/page?url=${encodeURIComponent(url)}`,
    { cache: "no-store" }
  )
  const payload = (await response.json().catch(() => null)) as (PageDetail & { error?: string }) | null
  if (!response.ok) {
    throw new SiteChangesError(payload?.error?.trim() || "Er ging iets mis.", response.status)
  }
  return payload as PageDetail
}

export function updateChange(
  customerId: string,
  item: ChangeItem,
  action: ChangeAction,
  extra: { value?: string; note?: string } = {}
) {
  return apiFetch<ChangeItem>(`/customers/${encodeURIComponent(customerId)}/changes`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      key: item.key,
      source_kind: item.source_kind,
      source_ref: item.source_ref,
      action,
      ...extra,
    }),
  })
}

export function checkPage(customerId: string, url: string) {
  return apiFetch<PageCheckResponse>(`/customers/${encodeURIComponent(customerId)}/page/check`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url }),
  })
}

/** Link naar het scherm Aanpassingen, eventueel direct op één pagina (`?url=`). */
export function changesHref(customerId: string, url?: string | null) {
  const href = seoGeoSectionHref(customerId, "aanpassingen")
  return url ? `${href}?${new URLSearchParams({ url })}` : href
}

// --- doorvoeren via WordPress ------------------------------------------------

/** Verwijzing naar één punt voor de doorvoer-routes. */
export type ApplyRef = { source_kind: ChangeSourceKind; source_key: string }

export function applyRef(item: ChangeItem): ApplyRef {
  return { source_kind: item.source_kind, source_key: item.key }
}

/** Eén punt in het antwoord van een `prepare`-route: wat er precies gaat gebeuren. */
export type PrepareItem = {
  source_key: string
  page_url: string
  site_name: string | null
  shared_by: string | null
  post_id: number | string | null
  /** "Rank Math · meta title", "Elementor · kop e-heading 3d57bbe1". */
  route: string | null
  target: string | null
  /** Wat er nu live staat. */
  live_value: string | null
  /** Wat het wordt. */
  new_value: string | null
  can_apply: boolean
  /** Waarom het niet kan (bij can_apply = false). */
  reason: string | null
  /** Niet in de afspraak, maar handig als de backend het meestuurt. */
  title?: string | null
  topic?: Topic | null
  mode?: ApplyMode | null
}

export type PrepareResponse = {
  confirm_token: string | null
  expires_at: string | null
  items: PrepareItem[]
}

export type ApplyOutcome = "live_verified" | "live_not_seen" | "concept" | "failed" | "skipped" | "changed"

export type ApplyResult = { source_key: string; outcome: ApplyOutcome; message: string | null; page_url?: string | null }

export type ApplyResponse = { results: ApplyResult[] }

/** Goedgekeurde punten van één pagina voor het venster "Doorvoeren op de site". */
export type ApprovedPage = { url: string; path?: string | null; title?: string | null; items: ChangeItem[] }

export type ApprovedResponse = { pages: ApprovedPage[]; wordpress?: WordPressInfo | null }

export type PreviewResponse = { preview_url: string | null; edit_url: string | null }

function customerPath(customerId: string, path: string) {
  return `/customers/${encodeURIComponent(customerId)}${path}`
}

function postJson<T>(path: string, body: unknown) {
  return apiFetch<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  })
}

/** Goedgekeurde punten per pagina (met `apply`). Alleen lezen. */
export function fetchApproved(customerId: string) {
  return apiFetch<ApprovedResponse>(customerPath(customerId, "/approved"))
}

/** Stap 1 van doorvoeren: alleen lezen, geeft het plan en een `confirm_token` (10 min geldig, max. 60 punten). */
export function prepareApply(customerId: string, items: ApplyRef[]) {
  return postJson<PrepareResponse>(customerPath(customerId, "/apply/prepare"), { items })
}

/** Stap 2: voert precies het bevestigde plan uit. Alleen aanroepen na de knop "Ja, doorvoeren". */
export function confirmApply(customerId: string, confirmToken: string) {
  return postJson<ApplyResponse>(customerPath(customerId, "/apply"), { confirm_token: confirmToken })
}

/** Previewlink en Elementor-link van het concept. Alleen lezen. */
export function previewPage(customerId: string, url: string) {
  return postJson<PreviewResponse>(customerPath(customerId, "/page/preview"), { url })
}

/** Publiceren voorbereiden: de concepten op de pagina (nu → wordt) en een `confirm_token`. Alleen lezen. */
export function preparePublish(customerId: string, url: string) {
  return postJson<PrepareResponse>(customerPath(customerId, "/page/publish/prepare"), { url })
}

/** Publiceren na bevestiging; daarna controleert de backend de live pagina. */
export function confirmPublish(customerId: string, confirmToken: string) {
  return postJson<ApplyResponse>(customerPath(customerId, "/page/publish"), { confirm_token: confirmToken })
}

/** Concept weggooien: de oude teksten terug in het concept; de live pagina verandert niet. Alleen na bevestiging. */
export function discardConcept(customerId: string, url: string) {
  return postJson<unknown>(customerPath(customerId, "/page/discard"), { url })
}

/** Terugdraaien voorbereiden (alleen lezen). */
export function prepareRevert(customerId: string, item: ChangeItem) {
  return postJson<PrepareResponse>(customerPath(customerId, "/changes/revert/prepare"), { items: [applyRef(item)] })
}

/** Terugdraaien na bevestiging: de oude tekst terug op de site; het punt gaat terug naar door te voeren. */
export function confirmRevert(customerId: string, confirmToken: string) {
  return postJson<ApplyResponse>(customerPath(customerId, "/changes/revert"), { confirm_token: confirmToken })
}

/** Kan dit punt (nu) met een vinkje / knop via WordPress worden doorgevoerd? */
export function canApply(item: ChangeItem) {
  return (
    item.status === "goedgekeurd" &&
    !isIssueItem(item) &&
    !!item.apply?.mode &&
    !item.apply.blocked_reason &&
    !item.applied?.concept
  )
}

export const APPLY_VIA_LABELS: Record<string, string> = {
  rankmath: "WordPress (Rank Math)",
  elementor: "WordPress (Elementor)",
}

const PHASE_SOURCES: Record<number, string> = {
  1: "de nulmeting (fase 1)",
  2: "de GEO-checklist (fase 2)",
  3: "de content-scan (fase 3)",
  4: "de kwartaalscan (fase 4)",
  6: "Monitor",
}

/** "Akkoord klant via voorstel van 12 dec" staat in `note` als het punt via het klantvoorstel is goedgekeurd. */
export function clientApproval(item: ChangeItem): string | null {
  const note = item.note?.trim()
  return note && /^akkoord klant/i.test(note) ? note : null
}

/**
 * Herkomstregel van een voorstel: "Voorstel uit de content-scan (fase 3) · 9 dec", of
 * "Akkoord klant via voorstel van 12 dec", met daarachter wie het goedkeurde of als concept zette.
 */
export function originLine(item: ChangeItem): string | null {
  const parts: string[] = []
  const client = clientApproval(item)
  if (item.applied?.concept) {
    const at = shortDateTime(item.applied.at)
    const engine = item.applied.via === "elementor" ? " · Elementor V4" : ""
    return `Als concept gezet via het dashboard${item.applied.by ? ` door ${item.applied.by}` : ""}${at ? ` op ${at}` : ""}${engine}`
  }
  if (client) parts.push(client)
  else {
    const phase = item.source_phase ?? null
    const date = shortDate(item.source_date)
    const where = phase === null ? null : PHASE_SOURCES[phase] ?? `fase ${phase}`
    if (where || date) parts.push(`Voorstel${where ? ` uit ${where}` : ""}${date ? ` · ${date}` : ""}`)
  }
  if (item.status === "goedgekeurd") {
    const at = shortDateTime(item.reviewed_at)
    if (client && !item.edited) parts.push("goedgekeurd met de tekst die de klant zag")
    else if (item.reviewed_by) parts.push(`goedgekeurd door ${item.reviewed_by}${at ? ` op ${at}` : ""}`)
    if (item.edited) parts.push("tekst aangepast")
  }
  return parts.length ? parts.join(" · ") : null
}
