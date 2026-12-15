// Rekenwerk van fase 3 (Content & onpage): pagina's, voorstellen voor nieuwe content en de opzet daarvan.
// Geen React: de workspace, het Overzicht, de Checklist (paneel), Pagina's en Nieuwe content gebruiken dezelfde regels.

import type { DotTone } from "@/components/livegang/scan/ui"
import {
  formatCount,
  type AutoStatus,
  type ChecklistItem,
  type ChecklistSection,
  type ContentPage,
  type ContentSuggestion,
} from "@/lib/launch-checklist"

/** Sectie van de checklist met de punten voor nieuwe content (F15/F16). */
export const NEW_CONTENT_SECTION = "nieuw"

/**
 * Namen van voorstelsoorten die geen punt van de checklist zijn (zonder naam uit de checklist valt de weergave
 * terug op deze naam, en anders op `item_label` van de backend).
 */
export const EXTRA_ITEM_LABELS: Record<string, string> = {
  c3_section_rewrite: "Sectie herschreven (Verbeteren)",
}

/** Punten die alleen de regelcontrole oplevert; de AI maakt hier geen voorstellen voor. */
export const RULE_ONLY_KEYS = new Set(["c3_redirects_404"])

/** Soort pagina per punt voor nieuwe content (kop van het paneel). */
export const GAP_TYPE_LABELS: Record<string, string> = {
  c3_landing_pages: "Landingspagina",
  c3_blogs: "Blog",
  c3_other_content: "Overige content",
}

/** Zoveel rijen tegelijk in de tabel Pagina's ("Meer tonen" voegt er zoveel bij). */
export const PAGE_LIMIT = 50

export type PagesFilter = "problems" | "not_analysed" | "analysed" | "all"

export const PAGE_FILTERS: { key: PagesFilter; label: string }[] = [
  { key: "problems", label: "Met verbeterpunten" },
  { key: "not_analysed", label: "Niet geanalyseerd" },
  { key: "analysed", label: "Geanalyseerd" },
  { key: "all", label: "Alle" },
]

/** Waar de tab Pagina's op opent na een klik elders (Overzicht, paneel van een checklistpunt). */
export type ContentPagesFocus = {
  filter?: PagesFilter | null
  /** Alleen pagina's met dit checklistpunt. */
  item?: string | null
  nonce: number
}

/** Waar de tab Nieuwe content op opent: een punt bovenaan en eventueel een voorstel open. */
export type ContentGapFocus = { item?: string | null; suggestionId?: string | null; nonce: number }

/** Waar de tab Checklist op opent (zelfde vorm als bij fase 2). */
export type ContentChecklistFocus = { section?: string | null; group?: string | null }

export function plural(count: number, one: string, many: string): string {
  return `${formatCount(count)} ${count === 1 ? one : many}`
}

export function isBad(status: AutoStatus | undefined | null): boolean {
  return status === "error" || status === "warning"
}

export function matchesFilter(page: ContentPage, filter: PagesFilter): boolean {
  if (filter === "problems") return page.problem_count > 0
  if (filter === "analysed") return page.analysis_status === "done"
  if (filter === "not_analysed") return page.analysis_status === "none" || page.analysis_status === "failed"
  return true
}

/** Pagina heeft dit punt: een fout of waarschuwing uit de regelcontrole, of een open AI-voorstel (zoals de backend telt). */
export function pageHasItem(page: ContentPage, key: string): boolean {
  return isBad(page.checks[key]?.status) || page.suggestion_items.includes(key)
}

export function isAnalysisBusy(page: ContentPage): boolean {
  return page.analysis_status === "queued" || page.analysis_status === "running"
}

/** Stip bij het aantal verbeterpunten van een pagina: rood bij een fout, oranje bij alleen waarschuwingen. */
export function pageTone(page: ContentPage): DotTone {
  const statuses = Object.values(page.checks).map((c) => c.status)
  if (statuses.includes("error")) return "red"
  if (statuses.includes("warning")) return "amber"
  return "muted"
}

/** "9 dec 2026" (dag, maand, jaar). */
export function longDate(value: string | null | undefined): string | null {
  if (!value) return null
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return null
  return date.toLocaleDateString("nl-NL", { day: "numeric", month: "short", year: "numeric" })
}

/** Tokens leesbaar: "1,2 mln" of "84.310". */
export function formatTokens(value: number): string {
  if (value >= 1_000_000) {
    return `${(value / 1_000_000).toLocaleString("nl-NL", { maximumFractionDigits: 1 })} mln`
  }
  return formatCount(value)
}

export type ContentItemInfo = {
  key: string
  code: string | null
  label: string
  section: string
  item: ChecklistItem
}

/** Alle punten van de checklist in volgorde, met hun sectie. */
export function contentItems(sections: ChecklistSection[]): ContentItemInfo[] {
  return sections.flatMap((section) =>
    section.items.map((item) => ({ key: item.key, code: item.code, label: item.label, section: section.key, item }))
  )
}

export type GapGroup = {
  key: string
  code: string | null
  label: string
  suggestions: ContentSuggestion[]
  open: number
}

/** Voorstellen voor nieuwe content per checklistpunt, in de volgorde van de checklist. */
export function gapGroups(suggestions: ContentSuggestion[], items: ContentItemInfo[]): GapGroup[] {
  const map = new Map<string, GapGroup>()
  for (const s of suggestions) {
    let group = map.get(s.item_key)
    if (!group) {
      const info = items.find((i) => i.key === s.item_key)
      group = { key: s.item_key, code: info?.code ?? null, label: info?.label ?? EXTRA_ITEM_LABELS[s.item_key] ?? s.item_label, suggestions: [], open: 0 }
      map.set(s.item_key, group)
    }
    group.suggestions.push(s)
    if (s.status === "open") group.open += 1
  }
  const order = new Map(items.map((item, index) => [item.key, index]))
  return [...map.values()].sort((a, b) => (order.get(a.key) ?? 999) - (order.get(b.key) ?? 999))
}

// --- Opzet van een voorstel voor nieuwe content -------------------------------------------------------

export type GapOutline = {
  keyword: string | null
  intent: string | null
  url: string | null
  metaTitle: string | null
  /** Tussenkoppen, zonder "H2"-voorvoegsel. */
  headings: string[]
  /** Wat de klant moet aanleveren. */
  deliver: string[]
  /** Er is iets herkend; anders toont het paneel de opzet als markdown. */
  parsed: boolean
}

const LABEL_LINE = /^\s*(?:[-*+]\s+)?\*\*([^*]+?)\*\*\s*:?\s*(.*)$/
const LIST_LINE = /^\s*(?:[-*+]|\d+[.)])\s+(.*)$/

function clean(text: string): string {
  return text.replace(/[*`]/g, "").replace(/\s+/g, " ").trim()
}

function labelKey(label: string): string {
  return clean(label).replace(/:$/, "").toLowerCase()
}

/**
 * Leest de opzet die de contentgap-agent als markdown schrijft: "**Zoekwoord:** …", "**Zoekintentie:** …",
 * "**URL:** …", "**Opzet:**" met tussenkoppen als opsomming en "**Aan te leveren door klant:**" met een lijst.
 */
export function parseGapOutline(markdown: string): GapOutline {
  const fields = new Map<string, { value: string; list: string[] }>()
  let current: { value: string; list: string[] } | null = null
  for (const line of markdown.split(/\r?\n/)) {
    if (!line.trim()) continue
    const label = line.match(LABEL_LINE)
    if (label) {
      current = { value: clean(label[2] ?? ""), list: [] }
      fields.set(labelKey(label[1]), current)
      continue
    }
    if (!current) continue
    const item = line.match(LIST_LINE)
    const text = clean(item ? item[1] : line.replace(/^#+\s*/, ""))
    if (text) current.list.push(text)
  }

  const find = (...names: string[]) => {
    for (const [key, field] of fields) if (names.some((name) => key.startsWith(name))) return field
    return null
  }
  const value = (...names: string[]) => {
    const field = find(...names)
    return field ? field.value || field.list[0] || null : null
  }
  const listOf = (...names: string[]) => {
    const field = find(...names)
    if (!field) return []
    return field.value ? [field.value, ...field.list] : field.list
  }

  const headings = listOf("opzet", "tussenkoppen").map((h) => h.replace(/^h[2-4]\s*[:.–-]?\s*/i, "").trim()).filter(Boolean)
  const outline: GapOutline = {
    keyword: value("zoekwoord"),
    intent: value("zoekintentie", "intentie"),
    url: value("url"),
    metaTitle: value("meta titel", "metatitel", "meta title"),
    headings,
    deliver: listOf("aan te leveren"),
    parsed: false,
  }
  outline.parsed = Boolean(outline.keyword || outline.url || outline.headings.length || outline.deliver.length)
  return outline
}

/** Tweede regel onder de titel van een voorstel: "Zoekwoord: … · /url". */
export function gapSubline(suggestion: ContentSuggestion): string | null {
  const outline = parseGapOutline(suggestion.proposed_value)
  const parts = [outline.keyword ? `Zoekwoord: ${outline.keyword}` : null, outline.url].filter(Boolean)
  return parts.length ? parts.join(" · ") : null
}

/** Titel van een voorstel; zonder titel het begin van de tekst. */
export function suggestionTitle(suggestion: ContentSuggestion): string {
  return suggestion.title || clean(suggestion.proposed_value).slice(0, 80)
}

/** Tekst naar het klembord; false als de browser het weigert. */
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    return false
  }
}
