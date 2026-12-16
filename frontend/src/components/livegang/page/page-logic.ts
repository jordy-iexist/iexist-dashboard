// Rekenwerk en notatie van de pagina per URL (fase 3). Geen React.

import type { ChartDatum, ChartMarker } from "@/components/analytics/charts"
import type {
  ComparisonRow,
  PageCompetitors,
  PageSection,
  PerformanceMarker,
  PerformanceState,
  PerformanceWeek,
  Top10Row,
} from "@/lib/content-page"
import { rewriteDetails } from "@/lib/content-page"
import { effectiveValue, type ContentSuggestion } from "@/lib/launch-checklist"

/** Getal in Nederlandse notatie; `digits` decimalen (standaard hele getallen). */
export function nl(value: number | null | undefined, digits = 0): string {
  if (value == null || !Number.isFinite(value)) return "—"
  return value.toLocaleString("nl-NL", { minimumFractionDigits: digits, maximumFractionDigits: digits })
}

/** "+18% t.o.v. de 90 dagen ervoor"; null als er niets te vergelijken is. */
export function changeText(current: number | null | undefined, previous: number | null | undefined): string | null {
  if (current == null || previous == null) return null
  if (previous === 0) return current === 0 ? "gelijk aan de 90 dagen ervoor" : null
  const pct = Math.round(((current - previous) / previous) * 100)
  if (pct === 0) return "gelijk aan de 90 dagen ervoor"
  return `${pct > 0 ? "+" : ""}${pct}% t.o.v. de 90 dagen ervoor`
}

/** Hostnaam zonder www ("iexist.nl"). */
export function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "")
  } catch {
    return url
  }
}

/** URL zonder protocol en zonder slash aan het eind ("iexist.nl/diensten/seo-utrecht"). */
export function displayUrl(url: string): string {
  return url.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "")
}

/** "9 dec 2026, 14:20". */
export function dateTime(value: string | null | undefined): string | null {
  if (!value) return null
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return null
  return `${date.toLocaleDateString("nl-NL", { day: "numeric", month: "short", year: "numeric" })}, ${timeOf(value)}`
}

/** "14:20". */
export function timeOf(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleTimeString("nl-NL", { hour: "2-digit", minute: "2-digit" })
}

/** "vandaag 10:42", "gisteren 09:10" of "9 dec, 14:20". */
export function relativeDayTime(value: string | null | undefined): string | null {
  if (!value) return null
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return null
  const today = new Date()
  const startOf = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
  const days = Math.round((startOf(today) - startOf(date)) / 86_400_000)
  const time = timeOf(value)
  if (days === 0) return `vandaag ${time}`
  if (days === 1) return `gisteren ${time}`
  return `${date.toLocaleDateString("nl-NL", { day: "numeric", month: "short" })}, ${time}`
}

/** Bron van een zoekwoord of positie leesbaar: "prt+gsc" → "PRT + GSC". */
export function sourceLabel(source: string | null | undefined): string {
  if (!source) return "—"
  const names: Record<string, string> = {
    prt: "PRT",
    proranktracker: "PRT",
    gsc: "GSC",
    search_console: "GSC",
    monitoring: "Monitoring",
    ahrefs: "Ahrefs",
    both: "PRT + GSC",
  }
  return source
    .split(/[+,&/ ]+|_and_/)
    .filter(Boolean)
    .map((part) => names[part.toLowerCase()] ?? part)
    .join(" + ")
}

/** Bron van de positie van het focuszoekwoord, voluit ("ProRankTracker", "Monitoring"). */
export function focusSourceLabel(source: string | null | undefined): string | null {
  if (!source) return null
  const key = source.toLowerCase()
  if (key === "prt" || key === "proranktracker") return "ProRankTracker"
  if (key === "monitoring") return "Monitoring"
  if (key === "gsc") return "Search Console"
  if (key === "ahrefs") return "Ahrefs"
  return source
}

/** Uitleg bij een Search Console-staat anders dan "ok". */
export function performanceStateText(state: PerformanceState, domain: string, message?: string | null): string {
  switch (state) {
    case "not_configured":
      return "Search Console is nog niet gekoppeld voor deze klant. Klikken, vertoningen en de lijst met zoekwoorden blijven leeg; de positie uit ProRankTracker zie je wel."
    case "no_property":
      return `${domain} staat niet in de gekoppelde Search Console. Klikken, vertoningen en de lijst met zoekwoorden blijven leeg; de positie uit ProRankTracker zie je wel.`
    case "token_expired":
      return "De koppeling met Google is verlopen. Koppel opnieuw; tot die tijd blijven klikken, vertoningen en de zoekwoorden uit Search Console leeg."
    case "property_inaccessible":
      return `Het gekoppelde Google-account heeft geen toegang (meer) tot ${domain} in Search Console. De positie uit ProRankTracker zie je wel.`
    case "error":
      return message?.trim() || "Search Console gaf een fout. Probeer het later opnieuw."
    default:
      return ""
  }
}

// --- Grafiek ------------------------------------------------------------------------------------

/** Klikken per week als punten voor de grafiek, met de strepen op de week van de doorgevoerde aanpassing. */
export function weeklyChart(weekly: PerformanceWeek[], markers: PerformanceMarker[]) {
  const weeks = [...weekly].sort((a, b) => a.week.localeCompare(b.week))
  const data: ChartDatum[] = weeks.map((w) => ({
    x: w.week,
    xLabel: new Date(w.week).toLocaleDateString("nl-NL", { day: "numeric", month: "short" }),
    clicks: w.clicks,
  }))
  // Per week één streep; meerdere aanpassingen in dezelfde week komen in één label.
  const byWeek = new Map<string, string[]>()
  for (const marker of markers) {
    const day = marker.date.slice(0, 10)
    const week = [...weeks].reverse().find((w) => w.week.slice(0, 10) <= day)
    if (!week) continue
    const labels = byWeek.get(week.week) ?? []
    labels.push(marker.label)
    byWeek.set(week.week, labels)
  }
  const chartMarkers: ChartMarker[] = [...byWeek.entries()].map(([x, labels]) => ({
    x,
    label: labels.length > 1 ? `${labels.length} aanpassingen` : "",
  }))
  return { data, markers: chartMarkers }
}

// --- Vergelijking -------------------------------------------------------------------------------

function cmpNumber(value: number | null, key: string): string {
  if (value == null) return "—"
  const text = nl(value, Number.isInteger(value) ? 0 : 1)
  return key === "title_length" ? `${text} tekens` : text
}

/** Jij: getal (title met "tekens") of ja/nee. */
export function cmpOwn(row: ComparisonRow): string {
  if (row.kind === "bool") return row.own == null ? "—" : row.own ? "ja" : "nee"
  return cmpNumber(typeof row.own === "number" ? row.own : null, row.key)
}

/** Mediaan: getal, of bij ja/nee "7 van 10". */
export function cmpMedian(row: ComparisonRow): string {
  if (row.kind === "bool") return row.median == null || row.total === 0 ? "—" : `${nl(row.median)} van ${nl(row.total)}`
  return cmpNumber(row.median, row.key === "title_length" ? "" : row.key)
}

/** Top 3: mediaan van de eerste drie, of bij ja/nee "2 van 3". */
export function cmpTop3(row: ComparisonRow): string {
  if (row.kind === "bool") return row.top3 == null || row.top3_total === 0 ? "—" : `${nl(row.top3)} van ${nl(row.top3_total)}`
  return cmpNumber(row.top3, row.key === "title_length" ? "" : row.key)
}

/** Verschil als woorden: "618 minder", "ontbreekt", "te lang", "gelijk". */
export function cmpDiff(row: ComparisonRow): string {
  if (row.key === "title_length") {
    const own = typeof row.own === "number" ? row.own : null
    if (own == null) return "—"
    if (row.flag) return own > 60 ? "te lang" : "te kort"
    return "goed"
  }
  if (row.kind === "bool") {
    if (row.own == null) return "—"
    if (row.own) return "aanwezig"
    return row.flag ? "ontbreekt" : "niet nodig"
  }
  if (row.diff == null) return "—"
  const rounded = Math.round(Math.abs(row.diff))
  if (rounded === 0) return "gelijk"
  return `${nl(rounded)} ${row.diff < 0 ? "minder" : "meer"}`
}

/** Mediaan in een korte regel ("mediaan 1.460" of "7 van 10"). */
export function cmpMedianShort(row: ComparisonRow): string {
  return row.kind === "bool" ? cmpMedian(row) : row.median == null ? "geen mediaan" : `mediaan ${cmpMedian(row)}`
}

/** Rij uit de vergelijking op sleutel (bijv. "words"). */
export function comparisonRow(competitors: PageCompetitors | null, key: string): ComparisonRow | undefined {
  return competitors?.comparison.find((row) => row.key === key)
}

/** Concurrentpagina is gelezen. */
export function isRead(row: Top10Row): boolean {
  return row.fetch_status === "ok"
}

/** Telt als concurrent: niet de eigen pagina en niet uitgesloten. */
export function isCompetitor(row: Top10Row): boolean {
  return !row.is_own && !row.excluded
}

// --- Secties ------------------------------------------------------------------------------------

/** Tekst zonder een kopregel bovenaan die gelijk is aan de kop (die staat al apart). */
export function stripHeading(text: string, heading: string | null): string {
  const lines = text.replace(/\r\n/g, "\n").split("\n")
  const first = lines[0]?.replace(/^#+\s*/, "").trim()
  if (lines[0]?.startsWith("#") && (!heading || first === heading.trim())) return lines.slice(1).join("\n").trim()
  return text.trim()
}

/** Telt als herschreven: er is een voorstel dat niet is afgewezen. */
export function isRewritten(suggestion: ContentSuggestion | null): boolean {
  return !!suggestion && suggestion.status !== "afgewezen"
}

/** Woorden na overnemen van de voorstellen (afgewezen voorstellen tellen niet). */
export function wordsAfter(section: PageSection): number {
  if (!isRewritten(section.suggestion)) return section.words
  const suggestion = section.suggestion!
  const details = rewriteDetails(suggestion)
  // Na een eigen aanpassing telt de aangepaste tekst; anders het aantal dat Claude meegaf.
  if (details?.words_after != null && !suggestion.edited_value?.trim()) return details.words_after
  return countWords(stripHeading(effectiveValue(suggestion), details?.heading ?? section.heading))
}

export function countWords(text: string): number {
  return text.split(/\s+/).filter(Boolean).length
}

/**
 * De hele tekst van de pagina met de voorstellen erin (afgewezen voorstellen niet), als markdown:
 * intro met `#`, secties met `##`, nieuwe secties onderaan. Herhaalde blokken (`block`) ongewijzigd,
 * met de kop van hun sectie als die sectie zelf geen eigen tekst had (dan staat hij niet in de lijst).
 */
export function fullText(sections: PageSection[], newSections: { suggestion: ContentSuggestion | null; topic: string }[]): string {
  const block = (prefix: string, heading: string | null, text: string) =>
    [heading ? `${prefix}${heading}` : null, text.trim()].filter(Boolean).join("\n\n")
  const parts = sections.map((section, index) => {
    if (section.kind === "block") {
      const owner = section.key.replace(/-blok$/, "")
      const ownerListed = sections[index - 1]?.key === owner
      const prefix = owner === "intro" ? "# " : "## "
      return block(prefix, ownerListed || owner === "whole" ? null : section.heading, section.text)
    }
    const prefix = section.kind === "intro" ? "# " : section.kind === "h2" ? "## " : ""
    if (isRewritten(section.suggestion)) {
      const details = rewriteDetails(section.suggestion)
      const heading = details?.heading ?? section.heading
      return block(prefix, section.kind === "whole" ? null : heading, stripHeading(effectiveValue(section.suggestion!), heading))
    }
    return block(prefix, section.kind === "whole" ? null : section.heading, stripHeading(section.text, section.heading))
  })
  for (const proposal of newSections) {
    if (!isRewritten(proposal.suggestion)) continue
    const details = rewriteDetails(proposal.suggestion)
    const heading = details?.heading ?? proposal.topic
    parts.push(block("## ", heading, stripHeading(effectiveValue(proposal.suggestion!), heading)))
  }
  return parts.filter(Boolean).join("\n\n")
}
