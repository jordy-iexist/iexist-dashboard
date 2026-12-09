"use client"

import {
  ChartFrame,
  ChartLegend,
  TrendLineChart,
  seriesColor,
  type ChartDatum,
  type ChartSeries,
} from "@/components/analytics/charts"
import { monthLabel, monthName, shiftMonth, type MonthPoint, type Period } from "@/lib/monthly-report"

import { dayMonth, nl, percent, shortMonth, signed, trendOf } from "./format"
import { Card, TrendText } from "./parts"

const CHART_HEIGHT = 220

const formatValue = (value: number) => nl(value)
const formatTick = (value: number) => nl(value)

function StatCard({
  label,
  value,
  children,
}: {
  label: string
  value: string
  children?: React.ReactNode
}) {
  return (
    <Card className="client-keep px-5 py-4">
      <p className="text-[13px] text-slate-600">{label}</p>
      <p className="mt-1 text-2xl leading-tight font-bold tracking-tight text-slate-900 tabular-nums">{value}</p>
      {children && <p className="mt-1 text-xs text-slate-500">{children}</p>}
    </Card>
  )
}

function change(current: number | null, previous: number | null, previousName: string) {
  if (current == null || previous == null) return null
  if (previous === 0) {
    const trend = trendOf(current - previous) ?? "flat"
    return (
      <TrendText trend={trend}>
        {signed(current - previous)} t.o.v. {previousName}
      </TrendText>
    )
  }
  const pct = Math.round(((current - previous) / previous) * 100)
  const trend = trendOf(pct) ?? "flat"
  return <TrendText trend={trend}>{pct === 0 ? `gelijk aan ${previousName}` : `${signed(pct, "%")} t.o.v. ${previousName}`}</TrendText>
}

/**
 * "Bezoekers uit Google per maand": een lijn over 6 maanden (lege maanden als gat) met daarnaast
 * de stand van deze maand. Een lopende maand telt alleen de dagen tot nu.
 */
export function ClicksTrend({ month, points, period }: { month: string; points: MonthPoint[]; period: Period | null }) {
  const data: ChartDatum[] = points.map((point) => ({
    x: point.month,
    xLabel: shortMonth(point.month),
    clicks: point.clicks,
  }))
  const series: ChartSeries[] = [{ key: "clicks", label: "Bezoekers uit Google", color: seriesColor(0) }]

  const current = points.find((point) => point.month === month) ?? null
  const previousMonth = shiftMonth(month, -1)
  const previous = points.find((point) => point.month === previousMonth) ?? null
  const previousName = monthName(previousMonth)
  const known = points.filter((point) => point.clicks != null)
  const average = known.length > 0 ? known.reduce((sum, point) => sum + (point.clicks ?? 0), 0) / known.length : null
  const best = known.reduce<MonthPoint | null>(
    (top, point) => (top === null || (point.clicks ?? 0) > (top.clicks ?? 0) ? point : top),
    null
  )
  const partial = period && !period.complete ? dayMonth(period.end) : null
  const ctr =
    current?.clicks != null && current.impressions ? (current.clicks / current.impressions) * 100 : null

  return (
    <div className="grid gap-4 @3xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
      <ChartFrame
        title="Bezoekers uit Google per maand"
        description={partial ? `${monthLabel(month)} telt t/m ${partial}.` : undefined}
        height={CHART_HEIGHT}
        className="client-keep client-chart rounded-xl border-slate-200 bg-white p-5 shadow-none"
        footer={<ChartLegend series={series} />}
        empty={known.length < 2 ? "Er zijn nog te weinig maanden gemeten voor een lijn." : undefined}
      >
        <TrendLineChart
          data={data}
          series={series}
          formatValue={formatValue}
          formatTick={formatTick}
          integerTicks
          description="Aantal bezoekers dat via Google op de website kwam, per maand"
        />
      </ChartFrame>

      <div className="grid gap-4 @xl:grid-cols-3 @3xl:grid-cols-1">
        <StatCard label={`Bezoekers in ${monthName(month)}`} value={current?.clicks != null ? nl(current.clicks) : "–"}>
          {change(current?.clicks ?? null, previous?.clicks ?? null, previousName)}
        </StatCard>
        <StatCard
          label="Keer getoond in Google"
          value={current?.impressions != null ? nl(current.impressions) : "–"}
        >
          {ctr != null ? `${percent(ctr)} daarvan klikte door naar de website` : null}
        </StatCard>
        <StatCard label="Gemiddeld per maand" value={average != null ? nl(average) : "–"}>
          {best?.clicks != null && known.length > 1
            ? `beste maand: ${monthName(best.month)} (${nl(best.clicks)})`
            : null}
        </StatCard>
      </div>
    </div>
  )
}
