"use client"

import { useMemo } from "react"

import { StackedBarChart, seriesColor, type ChartDatum, type ChartSeries } from "@/components/analytics/charts"
import { ResultCard, formatCompact, formatInt } from "@/components/klanten/analyses/result-parts"
import { monthName, type KeywordDetailData } from "@/lib/keyword-detail"

const CHART_HEIGHT = 200

const SERIES: ChartSeries[] = [{ key: "volume", label: "Zoekvolume", color: seriesColor(0) }]

const SHORT_MONTHS = ["jan", "feb", "mrt", "apr", "mei", "jun", "jul", "aug", "sep", "okt", "nov", "dec"]

/** "2025-01" → [2025, 1]; ongeldig → null. */
function parseMonth(value: string): [number, number] | null {
  const match = /^(\d{4})-(\d{2})/.exec(value)
  if (!match) return null
  const month = Number(match[2])
  return month >= 1 && month <= 12 ? [Number(match[1]), month] : null
}

/** "januari en september" */
function joinMonths(months: number[]) {
  const names = months.map(monthName).filter((name): name is NonNullable<typeof name> => name !== null)
  if (names.length <= 1) return names[0] ?? ""
  return `${names.slice(0, -1).join(", ")} en ${names[names.length - 1]}`
}

/** "Seizoen: piek in januari en september – publiceer uiterlijk in november." */
function seasonSentence(data: KeywordDetailData) {
  const peaks = joinMonths(data.season.peak_months)
  if (!peaks) return "Geen duidelijk seizoen: het zoekvolume is het hele jaar ongeveer gelijk."
  const publishBy = monthName(data.season.publish_by_month)
  return `Seizoen: piek in ${peaks}${publishBy ? ` – publiceer uiterlijk in ${publishBy}` : ""}.`
}

/** Kaart "Zoekvolume, laatste 24 maanden": één staaf per maand, de piekmaanden vol gekleurd. */
export function VolumeChart({ data }: { data: KeywordDetailData }) {
  const peaks = useMemo(() => new Set(data.season.peak_months), [data.season.peak_months])

  const chartData = useMemo<ChartDatum[]>(
    () =>
      data.history.map((point) => {
        const parsed = parseMonth(point.month)
        return {
          x: point.month,
          xLabel: parsed ? `${SHORT_MONTHS[parsed[1] - 1]} '${String(parsed[0]).slice(2)}` : point.month,
          volume: point.volume,
          month: parsed ? parsed[1] : null,
        }
      }),
    [data.history]
  )

  const hasData = chartData.some((point) => point.volume != null)

  return (
    <ResultCard id="zoekvolume-24-maanden" title="Zoekvolume, laatste 24 maanden" description={seasonSentence(data)}>
      <div style={{ height: CHART_HEIGHT }}>
        {hasData ? (
          <StackedBarChart
            data={chartData}
            series={SERIES}
            formatValue={(value) => `${formatInt(value)} /mnd`}
            formatTick={formatCompact}
            integerTicks
            highlight={peaks.size > 0 ? (datum) => peaks.has(datum.month as number) : undefined}
            description="Zoekvolume per maand over de laatste 24 maanden; de piekmaanden zijn donkerder."
          />
        ) : (
          <div className="flex h-full items-center justify-center rounded-md bg-muted/40 px-4 text-center text-sm text-muted-foreground">
            Geen historie beschikbaar in Ahrefs.
          </div>
        )}
      </div>
    </ResultCard>
  )
}
