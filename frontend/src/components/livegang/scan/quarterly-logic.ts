// Rekenwerk van fase 4 (Kwartaal): bronnen, de vorige ronde, "Eerst oppakken" en de omvang van een punt.
// Geen React: de scanregel, het Overzicht en de Vergelijking gebruiken dezelfde regels.

import { itemKind, itemSeverity } from "@/components/livegang/scan/checklist-logic"
import {
  formatCount,
  periodLabel,
  type BingState,
  type ChecklistItem,
  type IssueSeverity,
  type NewPagesDetails,
  type QuarterlyChecklist,
  type QuarterlyComparison,
  type SearchConsoleDetails,
} from "@/lib/launch-checklist"

export function plural(count: number, one: string, many: string): string {
  return `${formatCount(count)} ${count === 1 ? one : many}`
}

/** Getal met teken: "+4", "−12" (echt minteken), "0". */
export function signed(value: number, digits = 0): string {
  const text = Math.abs(value).toLocaleString("nl-NL", { maximumFractionDigits: digits })
  if (value > 0) return `+${text}`
  if (value < 0) return `−${text}`
  return text
}

/** "2 dec 2026". */
export function dayLabel(value: string | null | undefined): string | null {
  if (!value) return null
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return null
  return date.toLocaleDateString("nl-NL", { day: "numeric", month: "short", year: "numeric" })
}

/** Punt van de checklist op sleutel (bijv. `c4_new_pages`). */
export function findItem(checklist: QuarterlyChecklist, key: string): ChecklistItem | null {
  for (const section of checklist.sections) {
    const item = section.items.find((i) => i.key === key)
    if (item) return item
  }
  return null
}

/** Korte naam van de basis van de vergelijking: "Q3 2026", of "de nulmeting" bij de eerste ronde. */
export function baseLabel(comparison: QuarterlyComparison | null | undefined): string | null {
  const base = comparison?.base
  if (!base) return null
  return base.phase === 4 && base.period ? periodLabel(base.period) : "de nulmeting"
}

/** De laatste gescande ronde vóór `period` (uit de keuzelijst van rondes). */
export function previousScannedPeriod(checklist: QuarterlyChecklist, period: string): string | null {
  const earlier = checklist.periods.filter((p) => p.scanned && p.period < period).sort((a, b) => (a.period < b.period ? 1 : -1))
  return earlier[0]?.period ?? null
}

/** Details van `c4_new_pages`, als het punt die heeft. */
export function newPagesDetails(checklist: QuarterlyChecklist): NewPagesDetails | null {
  const details = findItem(checklist, "c4_new_pages")?.auto?.details
  if (!details || typeof details !== "object" || !("new" in details)) return null
  return details as NewPagesDetails
}

// --- Bronnen ---------------------------------------------------------------------------------------------

const BING_STATE_LABELS: Record<BingState, string> = {
  ok: "Nog geen data",
  not_configured: "Niet ingesteld",
  not_connected: "Niet gekoppeld",
  token_expired: "Koppeling verlopen",
  site_not_linked: "Site niet in het account",
  site_not_verified: "Site niet geverifieerd",
  error: "Niet opgehaald",
}

/** Bing heeft deze ronde niets opgeleverd omdat de koppeling (of de site in het account) ontbreekt. */
export function bingMissingConnection(comparison: QuarterlyComparison | null | undefined): boolean {
  const state = comparison?.bing_webmaster?.state
  return state === "not_connected" || state === "token_expired" || state === "site_not_linked" || state === "site_not_verified"
}

export function bingStateLabel(state: BingState): string {
  return BING_STATE_LABELS[state]
}

export type SourceRow = { key: string; label: string; connected: boolean; value: string }

/** "Bronnen deze ronde": wat de scan van elke bron kreeg. */
export function sourceRows(checklist: QuarterlyChecklist): SourceRow[] {
  const comparison = checklist.comparison
  const gsc = comparison?.search_console ?? null
  const bing = comparison?.bing_webmaster ?? null
  const rankings = comparison?.rankings ?? null
  const ahrefs = comparison?.ahrefs ?? null
  const bingOk = !!bing && bing.state === "ok" && bing.has_data
  return [
    {
      key: "search_console",
      label: "Search Console",
      connected: !!gsc,
      value: gsc ? gsc.property : "Niet gekoppeld",
    },
    {
      key: "bing_webmaster",
      label: "Bing Webmaster",
      connected: bingOk,
      value: bingOk ? (bing.site ?? "Gekoppeld") : bing ? bingStateLabel(bing.state) : "Niet gemeten",
    },
    {
      key: "seo_tracker",
      label: "SEO-tracker",
      connected: !!rankings,
      value: rankings ? plural(rankings.keywords, "zoekwoord", "zoekwoorden") : "Geen zoekwoorden",
    },
    {
      key: "ahrefs",
      label: "Ahrefs",
      connected: !!ahrefs,
      value: ahrefs ? (dayLabel(ahrefs.fetched_after) ? `Opgehaald op ${dayLabel(ahrefs.fetched_after)}` : "Opgehaald") : "Geen data",
    },
  ]
}

function joinList(parts: string[]): string {
  if (parts.length <= 1) return parts.join("")
  return `${parts.slice(0, -1).join(", ")} en ${parts[parts.length - 1]}`
}

/** "de scan, de SEO-tracker, Ahrefs en Search Console": waar het conceptrapport op bouwt. */
export function reportSources(checklist: QuarterlyChecklist): string {
  const sources = checklist.sources
  return joinList(
    [
      "de scan",
      sources?.seo_tracker ? "de SEO-tracker" : null,
      sources?.ahrefs ? "Ahrefs" : null,
      sources?.search_console ? "Search Console" : null,
      sources?.bing_webmaster ? "Bing Webmaster" : null,
    ].filter((s): s is string => !!s)
  )
}

/** Wat je zelf in het rapport aanvult: "GA4, Bing Webmaster en ProRankTracker". */
export function reportToFill(checklist: QuarterlyChecklist): string {
  const sources = checklist.sources
  return joinList(
    [
      sources?.search_console ? null : "Search Console",
      "GA4",
      sources?.bing_webmaster ? null : "Bing Webmaster",
      "ProRankTracker",
    ].filter((s): s is string => !!s)
  )
}

// --- Eerst oppakken --------------------------------------------------------------------------------------

const SEVERITY_ORDER: Record<IssueSeverity, number> = { hoog: 0, middel: 1, laag: 2 }

const URL_LIKE = /^(https?:\/\/|\/)/i

/** Omvang van een punt: pagina's of meldingen uit de details, anders sitebreed (of zelf doen bij handmatig). */
export function quarterlyItemScope(item: ChecklistItem): string {
  const details = item.auto?.details
  if (details && typeof details === "object") {
    if (item.key === "c4_new_pages") {
      const d = details as NewPagesDetails
      const count = (d.new ?? []).filter((r) => r.result !== "ok").length + (d.broken_total ?? 0)
      if (count > 0) return plural(count, "pagina", "pagina's")
    }
    if (item.key === "c4_schema_validation") {
      const d = details as { error_pages?: number; warning_pages?: number }
      const count = (d.error_pages ?? 0) + (d.warning_pages ?? 0)
      if (count > 0) return plural(count, "pagina", "pagina's")
    }
    if (item.key === "c4_search_console") {
      const d = details as SearchConsoleDetails
      const count =
        (d.not_indexed?.length ?? 0) +
        (d.sitemaps?.length ?? 0) +
        (d.rich_results ?? []).filter((r) => r.errors > 0).length +
        (d.clicks_drop_pct != null ? 1 : 0)
      if (count > 0) return plural(count, "melding", "meldingen")
    }
  }
  const pages = (item.auto?.evidence ?? []).filter((e) => URL_LIKE.test(e.trim())).length
  if (pages > 0) return plural(pages, "pagina", "pagina's")
  const kind = itemKind(item)
  if (kind === "handmatig") return "Zelf controleren"
  if (kind === "hint" && !item.auto) return "Bevestigen"
  return "Sitebreed"
}

export type FirstRow = {
  key: string
  section: string
  group: string | null
  code: string
  severity: IssueSeverity
  label: string
  detail: string | null
  scope: string
  extra: number
}

/**
 * Open punten met een probleem uit de scan, per hoofdregel (het zwaarste punt als voorbeeld, de rest als "+n"),
 * gesorteerd op ernst en daarna op de volgorde van de checklist.
 */
export function quarterlyFirstRows(checklist: QuarterlyChecklist): FirstRow[] {
  const rows = new Map<string, FirstRow>()
  let order = 0
  const orderOf = new Map<string, number>()
  for (const section of checklist.sections) {
    for (const item of section.items) {
      const severity = itemSeverity(item)
      if (!severity) continue
      const key = item.group ?? item.key
      const existing = rows.get(key)
      if (existing) {
        existing.extra += 1
        if (SEVERITY_ORDER[severity] < SEVERITY_ORDER[existing.severity]) existing.severity = severity
        continue
      }
      orderOf.set(key, order++)
      rows.set(key, {
        key,
        section: section.key,
        group: item.group ?? null,
        code: item.group ?? item.code ?? "",
        severity,
        label: item.group_label ?? item.label,
        detail: item.auto?.message || (item.group_label && item.group_label !== item.label ? item.label : null),
        scope: quarterlyItemScope(item),
        extra: 0,
      })
    }
  }
  return [...rows.values()].sort(
    (a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity] || (orderOf.get(a.key) ?? 0) - (orderOf.get(b.key) ?? 0)
  )
}

/** Open handmatige punten, als "Q8 ProRankTracker AI overzicht". */
export function openManualLabels(checklist: QuarterlyChecklist): string[] {
  const labels: string[] = []
  for (const section of checklist.sections) {
    for (const item of section.items) {
      if (item.effective !== "open" || itemKind(item) !== "handmatig") continue
      const code = item.group ?? item.code
      // Lange labels inkorten tot het deel vóór de dubbele punt ("Maandrapportage opstellen: …").
      const label = item.label.split(":")[0].trim()
      labels.push(code ? `${code} ${label}` : label)
    }
  }
  return labels
}
