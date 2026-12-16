// Fase 3 › eigen pagina per URL: types en aanroepen van de endpoints onder `/content-pages/{id}`.
// Alles gaat via de catch-all proxy `/api/launch-checklist/[...path]`; URL's gaan nooit in het pad.
// Veldnamen volgen het API-contract van het plan (zelfde namen als `schemas.py` in de backend).

import { apiFetch, type ClientApproval, type ContentPageDetail, type ContentSuggestion } from "@/lib/launch-checklist"

// --- Pagina -------------------------------------------------------------------------------------

/** Detail van één pagina zonder scan in het adres; met de scan erbij en of het de nieuwste scan is. */
export type ContentPageFull = ContentPageDetail & {
  scan_id: string
  customer_id: string
  /** De pagina hoort bij de nieuwste voltooide fase 3-scan. */
  is_latest: boolean
  /** Dezelfde URL in de nieuwste voltooide fase 3-scan; null als die er niet in staat. */
  latest_page_id: string | null
  /** De open paginakaart "Content verbeteren /pad" in de werkvoorraad; null als er niets open staat. */
  work_item_id?: string | null
  /** Status van die kaart (kans, voorstel, todo, …). */
  work_item_status?: string | null
  /** Akkoord van de klant per checklistpunt (`c3_meta_title`), voor actiepunten zonder voorstel. */
  item_approvals?: Record<string, ClientApproval>
}

export function fetchContentPage(pageId: string) {
  return apiFetch<ContentPageFull>(`/content-pages/${encodeURIComponent(pageId)}`)
}

// --- Prestaties ---------------------------------------------------------------------------------

/** Stand van Search Console voor deze klant (zelfde staten als Search Console-inzichten). */
export type PerformanceState =
  | "ok"
  | "not_configured"
  | "token_expired"
  | "no_property"
  | "property_inaccessible"
  | "error"

export type PerformanceTotals = {
  clicks: number
  impressions: number
  /** Doorklikratio; de frontend rekent hem zelf uit klikken en vertoningen als dat kan. */
  ctr: number | null
  /** Gemiddelde positie in Search Console. */
  position: number | null
  /** Dezelfde cijfers over de 90 dagen ervoor. */
  prev: { clicks: number | null; impressions: number | null; ctr: number | null; position: number | null } | null
}

export type PerformanceWeek = {
  /** Begin van de week (ISO-datum). */
  week: string
  clicks: number | null
}

/** Datum waarop een aanpassing voor deze URL is doorgevoerd (streep in de grafiek). */
export type PerformanceMarker = { date: string; label: string }

export type PerformanceKeyword = {
  keyword: string
  position: number | null
  /** Verandering in posities (positief = gestegen); null = onbekend. */
  change: number | null
  impressions: number | null
  clicks: number | null
  /** Bron van de positie: "prt" of "gsc". */
  source: string | null
}

export type PerformanceFocus = {
  keyword: string | null
  position: number | null
  previous: number | null
  /** Bron van de positie, bijv. "prt" of "monitoring". */
  source: string | null
  checked_at: string | null
}

export type PagePerformance = {
  state: PerformanceState
  message?: string | null
  /** ProRankTracker, los van Search Console: ok | not_configured | not_tracked | error. */
  prt_state?: string | null
  prt_message?: string | null
  /** null als Search Console niet beschikbaar is. */
  totals: PerformanceTotals | null
  weekly: PerformanceWeek[]
  markers: PerformanceMarker[]
  keywords: PerformanceKeyword[]
  focus: PerformanceFocus | null
}

export function fetchPagePerformance(pageId: string) {
  return apiFetch<PagePerformance>(`/content-pages/${encodeURIComponent(pageId)}/performance`)
}

// --- Vergelijking met de top 10 -----------------------------------------------------------------

export type InsightStatus = "none" | "queued" | "serp" | "fetching" | "analyzing" | "done" | "failed"

/** De taak loopt nog (wachtrij, SERP, pagina's lezen of onderwerpen). */
export function isInsightRunning(status: InsightStatus | null | undefined): boolean {
  return status === "queued" || status === "serp" || status === "fetching" || status === "analyzing"
}

export type Top10Row = {
  position: number | null
  url: string
  domain: string
  title: string | null
  /** Woorden en H2's van de concurrentpagina; null = niet gelezen. */
  words?: number | null
  h2?: number | null
  /** "ok" = gelezen; "blocked", "not_html" of "error" = niet gelezen; null = niet opgehaald (eigen domein, uitgesloten). */
  fetch_status?: string | null
  /** Optioneel: waarom de pagina niet gelezen is. */
  fetch_error?: string | null
  /** Telt niet als concurrent (gedeelde lijst met Monitoring en Zoekwoorden › Concurrenten). */
  excluded?: boolean
  is_own?: boolean
}

/**
 * Eén rij jij / mediaan / top 3 / verschil. `kind` "number": alles getallen, `diff` = jij − mediaan.
 * `kind` "bool": `own` ja/nee, `median` = aantal meegetelde concurrenten met het kenmerk (van `total`),
 * `top3` = aantal in de top 3 (van `top3_total`), `diff` leeg. `flag` = duidelijk slechter dan de top 10.
 */
export type ComparisonRow = {
  /** "words" | "h2_count" | "faq" | "answer_first" | "images" | "internal_links" | "title_length" | "schema" */
  key: string
  label: string
  kind: "number" | "bool"
  own: number | boolean | null
  median: number | null
  top3: number | null
  diff: number | null
  flag: boolean
  total: number
  top3_total: number
}

export type MissingTopic = { topic: string; covered: number; total: number }

export type PageCompetitors = {
  keyword: string | null
  status: InsightStatus
  error: string | null
  source: "monitoring" | "dataforseo" | string | null
  fetched_at: string | null
  /** Optioneel: wanneer de lopende taak is gestart (stuurt de backend nu niet mee). */
  started_at?: string | null
  /** Stap van de lopende taak ("Stap 2 van 3 · pagina's van concurrenten lezen"). */
  step: { n: number; total: number; label: string } | null
  /** Top 10 uit de laatste controle van Monitoring, als het zoekwoord daar in staat. */
  monitor_top10: Top10Row[] | null
  /** Datum van de Monitoring-controle waar `monitor_top10` uit komt. */
  monitor_checked_at?: string | null
  top10: Top10Row[]
  comparison: ComparisonRow[]
  /** `state`: ok | skipped | not_configured | error | null (nog niet bepaald), met eventueel een melding. */
  topics: { missing: MissingTopic[]; covered: string[]; state?: string | null; message?: string | null } | null
  paa: { question: string; in_text: boolean }[]
}

export function fetchPageCompetitors(pageId: string) {
  return apiFetch<PageCompetitors>(`/content-pages/${encodeURIComponent(pageId)}/competitors`)
}

/**
 * Start (of herhaalt) de vergelijking met de top 10 voor het huidige focuszoekwoord. Met `fresh` altijd een
 * nieuwe top 10 bij DataForSEO, ook als Monitoring er een heeft.
 */
export function startPageCompetitors(pageId: string, fresh = false) {
  return apiFetch<PageCompetitors>(`/content-pages/${encodeURIComponent(pageId)}/competitors`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ fresh }),
  })
}

// --- Verbeteren (secties) -----------------------------------------------------------------------

/** `block`: herhaalde blokken (reviews, cases, sliders) onder een sectie; alleen te lezen, nooit herschreven. */
export type SectionKind = "intro" | "h2" | "whole" | "block"

/** `details` van een suggestie met `item_key = "c3_section_rewrite"`. */
export type SectionRewriteDetails = {
  section_key: string | null
  heading: string | null
  kind: "rewrite" | "new"
  topic: string | null
  changes: string[]
  instruction: string | null
  words_before: number | null
  words_after: number | null
}

export const SECTION_REWRITE_KEY = "c3_section_rewrite"

export function rewriteDetails(suggestion: ContentSuggestion | null | undefined): SectionRewriteDetails | null {
  const details = suggestion?.details as Partial<SectionRewriteDetails> | null | undefined
  if (!details) return null
  return {
    section_key: details.section_key ?? null,
    heading: details.heading ?? null,
    kind: details.kind === "new" ? "new" : "rewrite",
    topic: details.topic ?? null,
    changes: Array.isArray(details.changes) ? details.changes.filter((c): c is string => typeof c === "string") : [],
    instruction: details.instruction ?? null,
    words_before: typeof details.words_before === "number" ? details.words_before : null,
    words_after: typeof details.words_after === "number" ? details.words_after : null,
  }
}

export type PageSection = {
  key: string
  kind: SectionKind
  heading: string
  text: string
  words: number
  /** Alleen bij `block`: het aantal herhaalde items (bijv. 20 reviews). */
  items?: number | null
  suggestion: ContentSuggestion | null
}

export type NewSectionProposal = {
  /** Sleutel van de nieuwe sectie (ook `job.current_key` terwijl Claude hem schrijft). */
  key: string
  topic: string
  covered: number | null
  total: number | null
  suggestion: ContentSuggestion | null
}

export type RewriteJob = {
  /** Bijv. "none" | "queued" | "running" | "done" | "failed". */
  status: string
  done: number
  total: number
  /** Sectie waar Claude nu aan schrijft (ook de sleutel van een nieuwe sectie). */
  current_key: string | null
  error?: string | null
}

export function isJobRunning(job: RewriteJob | null | undefined): boolean {
  return job?.status === "queued" || job?.status === "running"
}

export type PageSections = {
  sections: PageSection[]
  new_sections: NewSectionProposal[]
  job: RewriteJob | null
}

export function fetchPageSections(pageId: string) {
  return apiFetch<PageSections>(`/content-pages/${encodeURIComponent(pageId)}/sections`)
}

/** Secties laten herschrijven ("all" = alle nog niet overgenomen secties), eventueel met een extra instructie. */
export function startRewrite(pageId: string, sectionKeys: string[] | "all", instruction?: string) {
  return apiFetch<{ job: RewriteJob }>(`/content-pages/${encodeURIComponent(pageId)}/rewrite`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ section_keys: sectionKeys, ...(instruction ? { instruction } : {}) }),
  })
}

/** Een nieuwe sectie laten schrijven voor een onderwerp dat de top 10 wel behandelt. */
export function startNewSection(pageId: string, topic: string) {
  return apiFetch<{ job: RewriteJob }>(`/content-pages/${encodeURIComponent(pageId)}/new-section`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ topic }),
  })
}

// --- Adres --------------------------------------------------------------------------------------

export type PageTab = "overzicht" | "verbeterpunten" | "concurrenten" | "verbeteren"

/** Adres van de pagina van één URL in fase 3, eventueel op een tab en met een punt open. */
export function contentPageHref(
  customerId: string,
  pageId: string,
  options: { tab?: PageTab; punt?: string | null } = {}
): string {
  const query = new URLSearchParams()
  if (options.tab && options.tab !== "overzicht") query.set("tab", options.tab)
  if (options.punt) query.set("punt", options.punt)
  const search = query.toString()
  return `/dashboard/livegang/seo-geo/${encodeURIComponent(customerId)}/content/pagina/${encodeURIComponent(pageId)}${
    search ? `?${search}` : ""
  }`
}
