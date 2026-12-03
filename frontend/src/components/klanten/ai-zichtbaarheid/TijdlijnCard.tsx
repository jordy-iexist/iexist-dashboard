"use client"

import { useState } from "react"

import { ResultCard } from "@/components/klanten/analyses/result-parts"
import {
  ChartLegend,
  TrendLineChart,
  seriesColor,
  type ChartDatum,
  type ChartSeries,
} from "@/components/analytics/charts"
import { formatPercent, type AiVisibilityTimeline } from "@/lib/ai-visibility"
import { cn } from "@/lib/utils"

type Tab = "mentioned" | "sov"

const TABS: { key: Tab; label: string }[] = [
  { key: "mentioned", label: "Genoemd" },
  { key: "sov", label: "Share of voice" },
]

const CHART_HEIGHT = 240

const formatValue = (value: number) => formatPercent(value)
const formatTick = (value: number) => `${value.toLocaleString("nl-NL")}%`

/** Grafiek of, bij minder dan twee punten, de uitleg dat de lijn met elke meting groeit. */
function ChartArea({
  data,
  series,
  band,
  empty,
  description,
}: {
  data: ChartDatum[]
  series: ChartSeries[]
  band?: boolean
  empty: string
  description: string
}) {
  if (data.length < 2) {
    return (
      <div
        className="flex items-center justify-center rounded-md bg-muted/40 px-4 text-center text-[13px] text-muted-foreground"
        style={{ height: CHART_HEIGHT }}
      >
        {empty}
      </div>
    )
  }
  return (
    <div style={{ height: CHART_HEIGHT }}>
      <TrendLineChart
        data={data}
        series={series}
        formatValue={formatValue}
        formatTick={formatTick}
        band={band ? { lowKey: "low", highKey: "high", color: series[0].color, label: "Meetmarge" } : undefined}
        description={description}
      />
    </div>
  )
}

/**
 * Kaart "Zichtbaarheid over tijd" (Figma 74:3922) met twee tabs:
 * - Genoemd: per week het gemiddelde genoemd-% uit de dagcijfers van ProRankTracker, met de
 *   meetmarge als band;
 * - Share of voice: de klant en de twee sterkste concurrenten uit de laatste meting, per week uit
 *   onze eigen metingen.
 */
export function TijdlijnCard({ timeline, brand }: { timeline: AiVisibilityTimeline | null; brand: string }) {
  const [tab, setTab] = useState<Tab>("mentioned")

  const weeks = timeline?.mentioned_weeks ?? []
  const lines = timeline?.sov_lines ?? []
  const sovWeeks = timeline?.sov_weeks ?? []

  const mentionedData: ChartDatum[] = weeks.map((week) => ({
    x: week.week,
    xLabel: week.label,
    value: week.value,
    low: week.low,
    high: week.high,
  }))
  const latestWeek = weeks.at(-1)
  const mentionedSeries: ChartSeries[] = [
    {
      key: "value",
      label: latestWeek ? `${brand} (${formatPercent(latestWeek.value)})` : brand,
      color: seriesColor(0),
    },
  ]
  const hasBand = weeks.some((week) => week.low != null && week.high != null)

  // Recharts leest een key met een punt als pad; daarom s0, s1, … in plaats van het domein.
  const sovData: ChartDatum[] = sovWeeks.map((week) => {
    const datum: ChartDatum = { x: week.week, xLabel: week.label }
    lines.forEach((_, index) => {
      datum[`s${index}`] = week.values[index] ?? null
    })
    return datum
  })
  const sovSeries: ChartSeries[] = lines.map((line, index) => ({
    key: `s${index}`,
    label: `${line.is_own ? brand : line.domain} (${formatPercent(line.latest)})`,
    color: seriesColor(index),
  }))

  const description =
    tab === "mentioned"
      ? `Per week het gemiddelde percentage antwoorden waarin ${brand} genoemd wordt${hasBand ? "; de band is de meetmarge" : ""}.`
      : `Aandeel van ${brand} en de twee sterkste concurrenten in de geciteerde bronnen, per week.`

  return (
    <ResultCard
      id="ai-tijdlijn"
      title="Zichtbaarheid over tijd"
      description={description}
      aside={
        <div role="group" aria-label="Wat de grafiek toont" className="inline-grid grid-cols-2 gap-1 rounded-lg border bg-card p-1">
          {TABS.map((item) => {
            const selected = item.key === tab
            return (
              <button
                key={item.key}
                type="button"
                aria-pressed={selected}
                onClick={() => setTab(item.key)}
                className={cn(
                  "rounded-md px-3 py-1 text-[13px] whitespace-nowrap transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
                  selected ? "bg-muted font-medium text-foreground shadow-xs" : "text-muted-foreground hover:text-foreground"
                )}
              >
                {item.label}
              </button>
            )
          })}
        </div>
      }
    >
      {!timeline ? (
        <p className="text-[13px] text-muted-foreground">
          De tijdlijn is voor deze meting nog niet berekend. Klik op Vernieuwen om hem op te bouwen.
        </p>
      ) : tab === "mentioned" ? (
        <div className="flex flex-col gap-3">
          {mentionedData.length >= 2 && <ChartLegend series={mentionedSeries} />}
          <ChartArea
            data={mentionedData}
            series={mentionedSeries}
            band={hasBand}
            description={`Genoemd per week voor ${brand}`}
            empty={
              mentionedData.length === 0
                ? `ProRankTracker heeft nog geen dagcijfers waarin ${brand} genoemd wordt. De lijn groeit met elke meting.`
                : "Er is nog maar één week gemeten. De lijn groeit met elke meting."
            }
          />
        </div>
      ) : (
        <div className="flex flex-col gap-3">
          {sovData.length >= 2 && <ChartLegend series={sovSeries} />}
          <ChartArea
            data={sovData}
            series={sovSeries}
            description={`Share of voice per week voor ${brand} en de sterkste concurrenten`}
            empty={
              sovData.length === 0
                ? "Er zijn nog geen geciteerde bronnen gemeten. De lijn groeit met elke meting."
                : `Share of voice komt uit onze eigen metingen en daarvan is er nu ${sovData.length === 1 ? "één week" : `${sovData.length} weken`}. De lijn groeit met elke meting.`
            }
          />
        </div>
      )}
    </ResultCard>
  )
}
