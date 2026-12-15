// Pure hulpfuncties van de Monitor (dagelijkse sitemapcontrole): tellingen over de laatste 30 dagen,
// het logboek per dag, de koppeling tussen een actiepunt en wat de monitor in de sitemap zag, en
// "Eerst oppakken". Geen React, zodat de tabs en het paneel dezelfde regels gebruiken.

import { openBySeverity, type IssueFacets } from "@/components/livegang/scan/contracts"
import { displayPath, SEVERITY_RANK } from "@/components/livegang/scan/issues-logic"
import type { DotTone } from "@/components/livegang/scan/ui"
import { formatCount, type IssueGroup, type IssueSeverity, type LaunchScanIssue } from "@/lib/launch-checklist"
import type {
  SitemapChange,
  SitemapChangeKind,
  SitemapMonitorStatus,
  SitemapRunLogItem,
} from "@/lib/sitemap-monitor"

/** Periode van de tegels ("laatste 30 dagen"). */
export const RECENT_DAYS = 30
const DAY_MS = 24 * 60 * 60 * 1000

/** Zoveel wijzigingen bewaart de backend (zie `recent_changes`). */
export const MAX_RECENT_CHANGES = 300

/** Open punten van de monitor-scan: tellingen over de hele scan en de open punten zelf (voor paden en pagina's). */
export type MonitorOpenIssues = IssueFacets & { issues: LaunchScanIssue[] }

/** Filter waarmee de tab Sitemap opent (vanuit een tegel of "Laatste controles"). */
export type SitemapFocus = {
  kind?: SitemapChangeKind | null
  /** Dag als "2026-12-15" (lokale tijd). */
  day?: string | null
  nonce: number
}

export function plural(count: number, one: string, many: string): string {
  return `${formatCount(count)} ${count === 1 ? one : many}`
}

/** Vergelijkbare sleutel van een URL: zonder #fragment en slash aan het eind, in kleine letters. */
export function urlKey(url: string): string {
  return url.trim().replace(/#.*$/, "").replace(/\/+$/, "").toLowerCase()
}

function parse(value: string | null | undefined): Date | null {
  if (!value) return null
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : date
}

/** Dag in lokale tijd als "2026-12-15"; null bij een ongeldige datum. */
export function dayKey(value: string | null | undefined): string | null {
  const date = parse(value)
  if (!date) return null
  const pad = (n: number) => String(n).padStart(2, "0")
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

/** "15 dec" (met jaar als het niet dit jaar is). */
export function shortDay(value: string | null | undefined): string | null {
  const date = parse(value)
  if (!date) return null
  const sameYear = date.getFullYear() === new Date().getFullYear()
  return date.toLocaleDateString(
    "nl-NL",
    sameYear ? { day: "numeric", month: "short" } : { day: "numeric", month: "short", year: "numeric" }
  )
}

/** "15 dec, 05:00". */
export function dayTime(value: string | null | undefined): string | null {
  const date = parse(value)
  if (!date) return null
  const time = date.toLocaleTimeString("nl-NL", { hour: "2-digit", minute: "2-digit" })
  return `${shortDay(value)}, ${time}`
}

/** "15 dec" uit een dagsleutel ("2026-12-15"). */
export function dayKeyLabel(day: string): string {
  const [y, m, d] = day.split("-").map(Number)
  return shortDay(new Date(y, (m || 1) - 1, d || 1).toISOString()) ?? day
}

function withinDays(value: string | null | undefined, days: number, now: number): boolean {
  const date = parse(value)
  return date !== null && now - date.getTime() <= days * DAY_MS
}

export type ChangeCounts = Record<SitemapChangeKind, number>

export function countChanges(changes: SitemapChange[]): ChangeCounts {
  const counts: ChangeCounts = { new: 0, changed: 0, removed: 0 }
  for (const change of changes) counts[change.kind] += 1
  return counts
}

/** Nieuwe, gewijzigde en verwijderde pagina's van de laatste `days` dagen (op `detected_at`). */
export function recentCounts(changes: SitemapChange[], days = RECENT_DAYS, now = Date.now()): ChangeCounts {
  return countChanges(changes.filter((c) => withinDays(c.detected_at, days, now)))
}

/** Open punten die de laatste `days` dagen zijn afgesloten omdat hun pagina verdween; null zonder logboek. */
export function resolvedRecently(runs: SitemapRunLogItem[] | undefined, days = RECENT_DAYS, now = Date.now()): number | null {
  if (!runs?.length) return null
  return runs.filter((r) => withinDays(r.at, days, now)).reduce((sum, r) => sum + (r.resolved || 0), 0)
}

/** Een mislukte, gestopte of overgeslagen controle (geen geslaagde run met een sitemapmelding). */
export function isFailedRun(run: SitemapRunLogItem): boolean {
  return run.kind === "error" || run.kind === "failed" || run.kind === "stopped" || run.kind === "skipped"
}

/** "1 nieuw · 2 gewijzigd · 1 verwijderd"; leeg als er niets veranderde. */
export function changeParts(counts: { new: number; changed: number; removed: number }): string {
  return [
    counts.new > 0 ? `${formatCount(counts.new)} nieuw` : null,
    counts.changed > 0 ? `${formatCount(counts.changed)} gewijzigd` : null,
    counts.removed > 0 ? `${formatCount(counts.removed)} verwijderd` : null,
  ]
    .filter(Boolean)
    .join(" · ")
}

/** Regel in "Laatste controles": een dag met wat de monitor zag. */
export type ControlRow = {
  key: string
  at: string
  day: string | null
  /** Hoofdregel ("1 nieuw · 2 gewijzigd", "Geen wijzigingen in de sitemap", een foutmelding). */
  main: string
  /** Tweede regel ("3 pagina's gescand · 4 nieuwe punten"); null = geen. */
  sub: string | null
  /** Stip vóór de hoofdregel: rood bij een mislukte controle, open (grijs) bij een overgeslagen controle. */
  tone: DotTone | "hollow" | null
  /** Er staan wijzigingen in de sitemap voor deze dag: doorklikken naar de tab Sitemap. */
  hasChanges: boolean
}

function runRow(run: SitemapRunLogItem, index: number, totalUrls: number, newest: boolean): ControlRow {
  const base = { key: `${run.at}:${index}`, at: run.at, day: dayKey(run.at) }
  if (isFailedRun(run)) {
    const fallback =
      run.kind === "skipped" ? "Overgeslagen: er liep een andere scan" : run.kind === "stopped" ? "Controle gestopt" : "Controle mislukt"
    return { ...base, main: run.error?.trim() || fallback, sub: null, tone: run.kind === "skipped" ? "hollow" : "red", hasChanges: false }
  }
  if (run.kind === "baseline") {
    const urls = newest && totalUrls > 0 ? ` (${plural(totalUrls, "URL", "URL's")})` : ""
    return { ...base, main: `Uitgangssituatie vastgelegd${urls}`, sub: run.error, tone: null, hasChanges: false }
  }
  const changes = changeParts(run)
  const sub = [
    run.scanned > 0 ? plural(run.scanned, "pagina gescand", "pagina's gescand") : null,
    run.issues_found > 0
      ? plural(run.issues_found, "nieuw punt", "nieuwe punten")
      : run.scanned > 0
        ? "geen nieuwe punten"
        : null,
    run.resolved > 0 ? plural(run.resolved, "punt afgesloten", "punten afgesloten") : null,
    run.error,
  ]
    .filter(Boolean)
    .join(" · ")
  return {
    ...base,
    main: changes || "Geen wijzigingen in de sitemap",
    sub: sub || null,
    tone: null,
    hasChanges: changes !== "",
  }
}

/**
 * Regels voor "Laatste controles", nieuwste eerst. Uit het logboek (`runs`); bij een oudere backend zonder
 * logboek de wijzigingen per dag, zonder de tellingen van de scan.
 */
export function controlRows(status: SitemapMonitorStatus, limit: number): ControlRow[] {
  if (status.runs?.length) {
    return status.runs.slice(0, limit).map((run, index) => runRow(run, index, status.total_urls, index === 0))
  }
  const days = new Map<string, { at: string; counts: ChangeCounts }>()
  for (const change of status.recent_changes) {
    const day = dayKey(change.detected_at)
    if (!day) continue
    const entry = days.get(day) ?? { at: change.detected_at, counts: { new: 0, changed: 0, removed: 0 } }
    entry.counts[change.kind] += 1
    days.set(day, entry)
  }
  return [...days.entries()]
    .sort((a, b) => (a[0] < b[0] ? 1 : -1))
    .slice(0, limit)
    .map(([day, entry]) => ({
      key: day,
      at: entry.at,
      day,
      main: changeParts(entry.counts),
      sub: null,
      tone: null,
      hasChanges: true,
    }))
}

// --- Actiepunt ↔ sitemap ------------------------------------------------------------------------------

/** Laatste wijziging in de sitemap per URL (sleutel `urlKey`); `recent_changes` staat al nieuwste eerst. */
export function changeIndex(changes: SitemapChange[]): Map<string, SitemapChange> {
  const index = new Map<string, SitemapChange>()
  for (const change of changes) {
    const key = urlKey(change.url)
    if (!index.has(key)) index.set(key, change)
  }
  return index
}

/** "lastmod 14 dec" (of de ruwe waarde als het geen datum is). */
function lastmodLabel(lastmod: string | null): string | null {
  if (!lastmod) return null
  return `lastmod ${shortDay(lastmod) ?? lastmod}`
}

/** Zin voor "Wat de monitor zag": "De pagina /blog/x stond op 15 dec nieuw in de sitemap." */
export function changeSentence(change: SitemapChange): string {
  const path = displayPath(change.url)
  const day = shortDay(change.detected_at) ?? "onbekende datum"
  if (change.kind === "new") return `De pagina ${path} stond op ${day} nieuw in de sitemap.`
  if (change.kind === "changed") return `De pagina ${path} had op ${day} een nieuwe lastmod in de sitemap.`
  return `De pagina ${path} is op ${day} uit de sitemap verdwenen.`
}

/** Grijze regel per pagina in het paneel: "Nieuw in de sitemap op 15 dec · lastmod 14 dec". */
export function changeLine(change: SitemapChange): string {
  const day = shortDay(change.detected_at) ?? "onbekende datum"
  const what =
    change.kind === "new"
      ? `Nieuw in de sitemap op ${day}`
      : change.kind === "changed"
        ? `Gewijzigd in de sitemap op ${day}`
        : `Uit de sitemap verdwenen op ${day}`
  return [what, change.kind === "removed" ? null : lastmodLabel(change.lastmod)].filter(Boolean).join(" · ")
}

/** Aantal verschillende pagina's met een open punt. */
export function openPageCount(issues: LaunchScanIssue[]): number {
  return new Set(issues.filter((i) => i.status === "open" && i.url).map((i) => urlKey(i.url!))).size
}

// --- Eerst oppakken -------------------------------------------------------------------------------------

/** Zoveel hoofdregels toont "Eerst oppakken". */
export const FIRST_LIMIT = 4

export type MonitorFirstRow = {
  key: string
  /** Hoofdregel voor het filter op Actiepunten; null bij een oudere backend zonder scanlijst. */
  group: string | null
  code: string
  label: string
  /** Tekst van de zwaarste soort, met het pad als het om één pagina gaat. */
  detail: string | null
  severity: IssueSeverity
  /** Open punten met ernst Hoog of Middel. */
  open: number
  /** Verschillende pagina's met die punten (0 = onbekend, bijv. sitebreed). */
  pages: number
}

type Draft = MonitorFirstRow & { topOpen: number; topRank: number; urls: Set<string>; firstPath: string | null }

/**
 * Hoofdregels met open punten van ernst Hoog of Middel: zwaarste ernst eerst, daarbinnen de meeste punten.
 * Zelfde opzet als "Eerst oppakken" van fase 1 (OverviewTab), maar met Middel erbij en de paden van de pagina's.
 */
export function monitorFirstRows(groups: IssueGroup[], issues: LaunchScanIssue[]): MonitorFirstRow[] {
  const byGroup = new Map<string, Draft>()
  const ruleOfType = new Map<string, string>()
  for (const g of groups) {
    const counts = openBySeverity(g)
    const open = counts.hoog + counts.middel
    if (open <= 0) continue
    const key = g.group ?? g.issue_type
    ruleOfType.set(g.issue_type, key)
    const severity: IssueSeverity = counts.hoog > 0 ? "hoog" : "middel"
    const rank = SEVERITY_RANK[severity]
    const detail = g.code_label ?? g.label
    const row = byGroup.get(key)
    if (!row) {
      byGroup.set(key, {
        key,
        group: g.group ?? null,
        code: g.group ?? g.code ?? "",
        label: g.group_label ?? g.label,
        detail,
        severity,
        open,
        pages: 0,
        topOpen: open,
        topRank: rank,
        urls: new Set(),
        firstPath: null,
      })
    } else {
      row.open += open
      if (rank < SEVERITY_RANK[row.severity]) row.severity = severity
      if (rank < row.topRank || (rank === row.topRank && open > row.topOpen)) {
        row.topRank = rank
        row.topOpen = open
        row.detail = detail
      }
    }
  }
  for (const issue of issues) {
    if (issue.status !== "open" || issue.severity === "laag" || !issue.url) continue
    const row = byGroup.get(ruleOfType.get(issue.issue_type) ?? "")
    if (!row) continue
    row.urls.add(urlKey(issue.url))
    row.firstPath ??= displayPath(issue.url)
  }
  return [...byGroup.values()]
    .sort(
      (a, b) =>
        SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity] ||
        b.open - a.open ||
        a.code.localeCompare(b.code, "nl", { numeric: true })
    )
    .map((row) => {
      const text = row.detail && row.detail !== row.label ? row.detail : null
      const path = row.urls.size === 1 ? row.firstPath : null
      return {
        key: row.key,
        group: row.group,
        code: row.code,
        label: row.label,
        detail: [text, path].filter(Boolean).join(" · ") || null,
        severity: row.severity,
        open: row.open,
        pages: row.urls.size,
      }
    })
}

/** Open punten met ernst Laag over de hele scan (voor "Daarna: … met ernst Laag"). */
export function openLow(groups: IssueGroup[]): number {
  return groups.reduce((sum, g) => sum + openBySeverity(g).laag, 0)
}
