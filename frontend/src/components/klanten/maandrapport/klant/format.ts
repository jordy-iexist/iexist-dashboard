// Notaties en kleine rekenhulpjes voor de klantpagina van het maandrapport. Geen React, zodat
// zowel de servercomponenten als de interactieve delen ze gebruiken.

import { NOT_LINKED_METRIC_STATES, type KeywordRow, type MetricState } from "@/lib/monthly-report"

const TIME_ZONE = "Europe/Amsterdam"

const longDateFormat = new Intl.DateTimeFormat("nl-NL", {
  day: "numeric",
  month: "long",
  year: "numeric",
  timeZone: TIME_ZONE,
})
const dayMonthFormat = new Intl.DateTimeFormat("nl-NL", { day: "numeric", month: "long", timeZone: TIME_ZONE })
const shortDayMonthFormat = new Intl.DateTimeFormat("nl-NL", { day: "numeric", month: "short", timeZone: "UTC" })
const shortMonthFormat = new Intl.DateTimeFormat("nl-NL", { month: "short", timeZone: "UTC" })

function toDate(value: string | null | undefined) {
  if (!value) return null
  // Een kale datum ("2026-11-03") als middernacht UTC lezen, anders verschuift hij een dag.
  const date = new Date(/^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value}T12:00:00Z` : value)
  return Number.isNaN(date.getTime()) ? null : date
}

/** "27 november 2026"; null bij een ongeldige datum. */
export function longDate(value: string | null | undefined) {
  const date = toDate(value)
  return date ? longDateFormat.format(date) : null
}

/** "27 november"; null bij een ongeldige datum. */
export function dayMonth(value: string | null | undefined) {
  const date = toDate(value)
  return date ? dayMonthFormat.format(date) : null
}

/** "3 nov" voor een ISO-datum (as-labels). */
export function shortDayMonth(value: string) {
  const date = toDate(value)
  return date ? shortDayMonthFormat.format(date).replace(/\.$/, "") : value
}

/** "nov" voor "2026-11". */
export function shortMonth(month: string) {
  const [year, index] = month.split("-").map(Number)
  return shortMonthFormat.format(new Date(Date.UTC(year, index - 1, 1))).replace(/\.$/, "")
}

/** Heel getal met puntjes: 12.400. */
export function nl(value: number) {
  return Math.round(value).toLocaleString("nl-NL")
}

/** Percentage zonder of met één decimaal: "18%" of "7,5%". */
export function percent(value: number) {
  const rounded = Math.round(value * 10) / 10
  return `${rounded.toLocaleString("nl-NL", { maximumFractionDigits: rounded < 10 ? 1 : 0 })}%`
}

/** "+12" of "−3" (echt minteken); 0 zonder teken. */
export function signed(amount: number, suffix = "") {
  const text = `${nl(Math.abs(amount))}${suffix}`
  return amount > 0 ? `+${text}` : amount < 0 ? `−${text}` : text
}

export type Trend = "up" | "down" | "flat"

export function trendOf(amount: number | null | undefined): Trend | null {
  if (amount == null || !Number.isFinite(amount)) return null
  return amount > 0 ? "up" : amount < 0 ? "down" : "flat"
}

/**
 * Een onderdeel zonder gekoppelde bron laten we weg (de klant heeft er niets aan); een onderdeel
 * dat wel gekoppeld is maar deze maand geen cijfers heeft, krijgt één korte regel.
 */
export function isHiddenState(state: MetricState) {
  return NOT_LINKED_METRIC_STATES.includes(state)
}

/** Verbetering in plaatsen (positief = gestegen); null als een van beide ontbreekt. */
export function positionGain(row: KeywordRow) {
  return row.position != null && row.previous != null ? row.previous - row.position : null
}

export function isImproved(row: KeywordRow) {
  return row.status === "up" || row.status === "new"
}

export function isDeclined(row: KeywordRow) {
  return row.status === "down" || row.status === "lost"
}
