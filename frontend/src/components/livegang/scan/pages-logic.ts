// Pure hulpfuncties voor de tab Pagina's (weergaven Algemeen en Snelheid) en het paneel van een pagina.
// De drempels en de score-opmaak komen uit de oude tab Core Web Vitals (VitalsTab).

import type { DotTone } from "@/components/livegang/scan/ui"
import { formatCount, type CwvRating, type LaunchScanPage, type PageAiReview } from "@/lib/launch-checklist"

/** Filters van de weergave Algemeen ("Toon"); sleutels zoals de backend (`GET /scans/{id}/pages?filter=`). */
export const GENERAL_FILTERS: { value: string; label: string }[] = [
  { value: "", label: "Alle pagina's" },
  { value: "errors", label: "Met een fout" },
  { value: "redirects", label: "Redirects" },
  { value: "non_indexable", label: "Niet indexeerbaar" },
  { value: "indexable", label: "Indexeerbaar" },
  { value: "missing_title", label: "Zonder title" },
  { value: "missing_meta", label: "Zonder meta description" },
  { value: "missing_h1", label: "Zonder H1" },
  { value: "multiple_h1", label: "Meerdere H1" },
  { value: "cwv_poor", label: "Core Web Vitals slecht" },
]

/** Alleen als de scan Ahrefs-data heeft; deze filters sorteren op verkeer. */
export const AHREFS_FILTERS: { value: string; label: string }[] = [
  { value: "value", label: "Met verkeer of backlinks" },
  { value: "value_lost", label: "Waarde, werkt niet" },
  { value: "ahrefs_only", label: "Niet in crawl (Ahrefs)" },
]
export const AHREFS_FILTER_VALUES = new Set(AHREFS_FILTERS.map((f) => f.value))

export type SpeedFilter = "all" | "poor"
export const SPEED_FILTERS: { value: SpeedFilter; label: string }[] = [
  { value: "all", label: "Alle gemeten pagina's" },
  { value: "poor", label: "Alleen slecht" },
]

export const PAGE_SIZE = 50

export function pagesLabel(count: number): string {
  return count === 1 ? "1 pagina" : `${formatCount(count)} pagina's`
}

/** "1–50 van 412 pagina's"; bij 0 alleen "0 pagina's". */
export function rangeLabel(offset: number, shown: number, total: number, noun = "pagina's"): string {
  if (total === 0 || shown === 0) return `${formatCount(total)} ${noun}`
  return `${formatCount(offset + 1)}–${formatCount(offset + shown)} van ${formatCount(total)} ${noun}`
}

// --- status en oordeel ----------------------------------------------------------------------------

export const CWV_TONES: Record<CwvRating, DotTone> = { good: "green", needs_improvement: "amber", poor: "red" }

/** Toon van de HTTP-status: 2xx groen, 3xx blauw, 4xx/5xx of niet geladen rood. */
export function httpStatusTone(status: number | null): DotTone {
  if (status === null) return "red"
  return status < 300 ? "green" : status < 400 ? "blue" : "red"
}

/** Rustige tekstkleur bij een oordeel: goed blijft gewoon, verbeteren amber, slecht rood. */
export const RATING_TEXT: Record<CwvRating, string> = {
  good: "",
  needs_improvement: "text-amber-700 dark:text-amber-400",
  poor: "text-red-700 dark:text-red-400",
}

export type LengthTone = "red" | "amber" | null

/** Lengte van title/meta: leeg is rood, buiten [min, max] amber. */
export function lengthTone(length: number | null, min: number, max: number): LengthTone {
  if (length === null || length === 0) return "red"
  if (length > max || length < min) return "amber"
  return null
}

export const LENGTH_TEXT: Record<"red" | "amber", string> = {
  red: "text-red-700 dark:text-red-400",
  amber: "text-amber-700 dark:text-amber-400",
}

export const TITLE_RANGE: [number, number] = [30, 60]
export const META_RANGE: [number, number] = [70, 160]

// --- Core Web Vitals ------------------------------------------------------------------------------

export type CwvMetricKey = "lcp" | "cls" | "tbt" | "fcp" | "inp"

/** Grenzen [goed, slecht] per meetwaarde (ms, CLS zonder eenheid), zoals de oude tab Core Web Vitals. */
const THRESHOLDS: Record<CwvMetricKey, [number, number]> = {
  lcp: [2500, 4000],
  cls: [0.1, 0.25],
  tbt: [200, 600],
  fcp: [1800, 3000],
  inp: [200, 500],
}

export function rateMetric(metric: CwvMetricKey, value: number | null | undefined): CwvRating | null {
  if (value === null || value === undefined) return null
  const [good, poor] = THRESHOLDS[metric]
  return value <= good ? "good" : value > poor ? "poor" : "needs_improvement"
}

/** Lighthouse-score: 90+ goed, 50–89 verbeteren, lager slecht. */
export function rateScore(score: number | null | undefined): CwvRating | null {
  if (score === null || score === undefined) return null
  return score >= 90 ? "good" : score >= 50 ? "needs_improvement" : "poor"
}

const nl = (value: number, digits: number) =>
  value.toLocaleString("nl-NL", { minimumFractionDigits: digits, maximumFractionDigits: digits })

export function formatMetric(metric: CwvMetricKey, value: number | null | undefined): string {
  if (value === null || value === undefined) return "—"
  if (metric === "cls") return nl(value, 2)
  if (metric === "lcp" || metric === "fcp") return `${nl(value / 1000, 1)} s`
  return `${formatCount(Math.round(value))} ms`
}

export function formatMegabytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined) return "—"
  return `${(bytes / (1024 * 1024)).toLocaleString("nl-NL", { maximumFractionDigits: 1 })} MB`
}

export function formatKilobytes(bytes: number | null | undefined): string {
  if (!bytes) return "—"
  return `${formatCount(Math.round(bytes / 1024))} KB`
}

/** Velddata van de pagina zelf; niet als die alleen voor het hele domein geldt (`origin_fallback`). */
export function pageFieldData(page: LaunchScanPage) {
  const field = page.cwv?.field
  return field && !field.origin_fallback ? field : null
}

/** Sortering van de weergave Snelheid: laagste score eerst, zonder score achteraan. */
export function byScoreWorstFirst(a: LaunchScanPage, b: LaunchScanPage): number {
  return (a.cwv?.lab?.performance_score ?? 101) - (b.cwv?.lab?.performance_score ?? 101)
}

// --- AI-beoordeling -------------------------------------------------------------------------------

export type AiFinding = { tone: "amber" | "red"; text: string }

/** Uitkomsten van een AI-beoordeling die opvallen (zoals de labels in de oude inventaris). */
export function aiReviewFindings(review: PageAiReview): AiFinding[] {
  const findings: AiFinding[] = []
  if (review.spelling_count > 0) {
    findings.push({
      tone: "amber",
      text: review.spelling_count === 1 ? "1 taalfout" : `${formatCount(review.spelling_count)} taalfouten`,
    })
  }
  if (review.ai_likelihood === "hoog") findings.push({ tone: "amber", text: "AI-gehalte hoog" })
  if (review.relevance === "laag") findings.push({ tone: "red", text: "relevantie laag" })
  else if (review.relevance === "matig") findings.push({ tone: "amber", text: "relevantie matig" })
  return findings
}

export const PAGE_TYPE_SOURCE_LABELS: Record<NonNullable<LaunchScanPage["page_type_source"]>, string> = {
  rule: "regel",
  ai: "AI",
  manual: "handmatig",
}
