import type { ChartDatum, ChartMarker } from "@/components/analytics/charts"
import { formatDay } from "@/lib/positions"

/** Kleur van een Google-update in de grafieken (oranje, zoals in het ontwerp). */
export const UPDATE_COLOR = "var(--status-warning)"

/** Punten voor TrendLineChart: x = de datum, xLabel = "4 dec". */
export function toChartData<T extends { date: string }>(
  points: T[],
  key: string,
  value: (point: T) => number | null
): ChartDatum[] {
  return points.map((point) => ({ x: point.date, xLabel: formatDay(point.date) ?? point.date, [key]: value(point) }))
}

/**
 * Google-updates als verticale lijn op de eerste gemeten dag vanaf de update (de grafiek kent
 * alleen datums met een punt). Updates buiten de reeks vallen weg.
 */
export function updateMarkers(data: ChartDatum[], updates: { date: string; name: string }[]): ChartMarker[] {
  if (data.length === 0) return []
  const first = data[0].x
  const last = data[data.length - 1].x
  const seen = new Set<string>()
  const markers: ChartMarker[] = []
  for (const update of updates) {
    const day = update.date.slice(0, 10)
    if (day < first || day > last) continue
    const point = data.find((d) => d.x >= day)
    if (!point || seen.has(point.x)) continue
    seen.add(point.x)
    markers.push({ x: point.x, label: `${update.name} · ${formatDay(day) ?? day}`, color: UPDATE_COLOR })
  }
  return markers
}
