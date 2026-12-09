"use client"

import { useState } from "react"
import { Check, ChevronDown } from "lucide-react"

import {
  ChartFrame,
  ChartLegend,
  TrendLineChart,
  seriesColor,
  type ChartDatum,
  type ChartMarker,
  type ChartSeries,
} from "@/components/analytics/charts"
import { monthName, shiftMonth, type AiSection } from "@/lib/monthly-report"
import { cn } from "@/lib/utils"

import { dayMonth, nl, percent, shortDayMonth, signed, trendOf } from "./format"
import { Card, TrendText } from "./parts"

const CHART_HEIGHT = 200

const formatValue = (value: number) => percent(value)
const formatTick = (value: number) => `${value.toLocaleString("nl-NL")}%`

/** Verschil met de vorige meting: in aantallen als het aantal vragen gelijk is, anders in procentpunten. */
function Difference({ ai, against }: { ai: AiSection; against: string }) {
  const { mentioned, total, mentioned_previous: previous, total_previous: previousTotal } = ai
  if (mentioned == null || previous == null) return null
  if (total != null && previousTotal != null && total === previousTotal) {
    const diff = mentioned - previous
    const trend = trendOf(diff) ?? "flat"
    return (
      <TrendText trend={trend}>{diff === 0 ? `gelijk aan ${against}` : `${signed(diff)} t.o.v. ${against}`}</TrendText>
    )
  }
  if (!total || !previousTotal) return null
  const points = Math.round((mentioned / total) * 100 - (previous / previousTotal) * 100)
  const trend = trendOf(points) ?? "flat"
  return (
    <TrendText trend={trend}>
      {points === 0 ? `gelijk aan ${against}` : `${signed(points)} procentpunt t.o.v. ${against}`}
    </TrendText>
  )
}

function Bar({ value, color, muted }: { value: number; color: string; muted?: boolean }) {
  const width = Math.max(0, Math.min(100, value))
  return (
    <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100" aria-hidden="true">
      <div
        className={cn("h-full rounded-full", muted && "opacity-50")}
        style={{ width: `${width}%`, backgroundColor: color }}
      />
    </div>
  )
}

function Platforms({ ai }: { ai: AiSection }) {
  if (ai.platforms.length === 0) return null
  return (
    <Card className="client-keep px-5 py-4">
      <h3 className="text-sm font-semibold text-slate-900">Per AI-assistent</h3>
      <p className="mt-0.5 text-xs text-slate-500">In hoeveel antwoorden de website genoemd wordt.</p>
      <ul className="mt-4 space-y-3">
        {ai.platforms.map((platform) => {
          const share = platform.total > 0 ? (platform.mentioned / platform.total) * 100 : 0
          return (
            <li key={platform.key} className="space-y-1.5">
              <div className="flex items-baseline justify-between gap-3 text-[13px]">
                <span className="font-medium text-slate-800">{platform.label}</span>
                <span className="text-slate-500 tabular-nums">
                  {nl(platform.mentioned)} van {nl(platform.total)}
                </span>
              </div>
              <Bar value={share} color={seriesColor(0)} />
            </li>
          )
        })}
      </ul>
    </Card>
  )
}

function ShareOfVoice({ ai, domain }: { ai: AiSection; domain: string }) {
  if (ai.share_of_voice.length === 0) return null
  const max = Math.max(...ai.share_of_voice.map((share) => share.value), 1)
  return (
    <Card className="client-keep px-5 py-4">
      <h3 className="text-sm font-semibold text-slate-900">Aandeel in de bronnen</h3>
      <p className="mt-0.5 text-xs text-slate-500">
        Hoe vaak AI-assistenten een website als bron gebruiken, naast de twee sterkste andere websites.
      </p>
      <ul className="mt-4 space-y-3">
        {ai.share_of_voice.map((share) => (
          <li key={share.domain} className="space-y-1.5">
            <div className="flex items-baseline justify-between gap-3 text-[13px]">
              <span className={cn("min-w-0 truncate", share.own ? "font-semibold text-slate-900" : "text-slate-700")}>
                {share.own ? domain || share.domain : share.domain}
              </span>
              <span className="text-slate-500 tabular-nums">{percent(share.value)}</span>
            </div>
            {/* Schaal op het hoogste aandeel, zodat kleine verschillen zichtbaar blijven. */}
            <Bar value={(share.value / max) * 100} color={share.own ? seriesColor(0) : "#94a3b8"} />
          </li>
        ))}
      </ul>
    </Card>
  )
}

function Prompts({ ai }: { ai: AiSection }) {
  const [open, setOpen] = useState(false)
  if (ai.prompts.length === 0) return null
  return (
    <Card className="overflow-hidden">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        aria-controls="client-ai-prompts"
        className="flex w-full items-center justify-between gap-3 px-5 py-4 text-left hover:bg-slate-50 focus-visible:ring-2 focus-visible:ring-indigo-300 focus-visible:outline-none focus-visible:ring-inset"
      >
        <span>
          <span className="block text-sm font-semibold text-slate-900">De vragen die we stelden</span>
          <span className="mt-0.5 block text-xs text-slate-500">
            {nl(ai.prompts.length)} {ai.prompts.length === 1 ? "vraag" : "vragen"}, met de AI-assistenten die de website
            noemen
          </span>
        </span>
        <ChevronDown
          className={cn("size-4 shrink-0 text-slate-400 transition-transform print:hidden", open && "rotate-180")}
          aria-hidden="true"
        />
      </button>
      <ul id="client-ai-prompts" className={cn("border-t border-slate-100", !open && "hidden print:block")}>
        {ai.prompts.map((prompt, index) => (
          <li
            key={`${prompt.prompt}-${index}`}
            className="client-row flex flex-col gap-2 border-b border-slate-100 px-5 py-3 last:border-b-0 @xl:flex-row @xl:items-start @xl:justify-between"
          >
            <p className="min-w-0 text-[13px] text-slate-800">{prompt.prompt}</p>
            <div className="flex shrink-0 flex-wrap items-center gap-1.5 @xl:max-w-[50%] @xl:justify-end">
              {prompt.mentioned_on.length > 0 ? (
                prompt.mentioned_on.map((label) => (
                  <span
                    key={label}
                    className="inline-flex items-center gap-1 rounded-full bg-green-50 px-2 py-0.5 text-[11px] font-medium text-green-800"
                  >
                    <Check className="size-3" aria-hidden="true" />
                    {label}
                  </span>
                ))
              ) : (
                <span className="text-[11px] text-slate-400">nog niet genoemd</span>
              )}
              {prompt.platforms_total > 0 && (
                <span className="text-[11px] text-slate-400 tabular-nums">
                  ({nl(prompt.mentioned_on.length)} van {nl(prompt.platforms_total)})
                </span>
              )}
            </div>
          </li>
        ))}
      </ul>
    </Card>
  )
}

/**
 * AI-zichtbaarheid: genoemd in x van y antwoorden met het verschil, de lijn per week, per
 * AI-assistent een balk, het aandeel in de bronnen en de vragen (uitklapbaar, open bij afdrukken).
 */
export function AiVisibility({ ai, domain, month }: { ai: AiSection; domain: string; month: string }) {
  const previousDate = dayMonth(ai.previous_measured_at)
  const against = previousDate ? `de meting van ${previousDate}` : monthName(shiftMonth(month, -1))
  const measured = dayMonth(ai.measured_at)

  const data: ChartDatum[] = ai.weekly.map((week) => ({
    x: week.week_start,
    xLabel: shortDayMonth(week.week_start),
    value: week.value,
  }))
  const firstInMonth = ai.weekly.find((week) => week.in_month)
  const markers: ChartMarker[] =
    firstInMonth && ai.weekly[0]?.week_start !== firstInMonth.week_start
      ? [{ x: firstInMonth.week_start, label: monthName(month) }]
      : []
  const series: ChartSeries[] = [{ key: "value", label: "Genoemd in de antwoorden", color: seriesColor(0) }]
  const measuredWeeks = ai.weekly.filter((week) => week.value != null).length

  const hasHeadline = ai.mentioned != null && ai.total != null && ai.total > 0

  return (
    <div className="space-y-4">
      <div className="grid gap-4 @3xl:grid-cols-[minmax(0,1fr)_minmax(0,1.6fr)]">
        {hasHeadline && (
          <Card className="client-keep flex flex-col justify-center px-5 py-5">
            <p className="text-[13px] text-slate-600">Genoemd in AI-antwoorden</p>
            <p className="mt-1 text-[28px] leading-tight font-bold tracking-tight text-slate-900">
              {nl(ai.mentioned ?? 0)} <span className="text-lg font-semibold text-slate-500">van {nl(ai.total ?? 0)}</span>
            </p>
            <p className="mt-0.5 text-[13px] text-slate-600">
              antwoorden noemen {domain || "de website"} ({percent(((ai.mentioned ?? 0) / (ai.total ?? 1)) * 100)})
            </p>
            <p className="mt-2 text-xs">
              <Difference ai={ai} against={against} />
            </p>
            {ai.cited != null && ai.cited > 0 && (
              <p className="mt-2 text-xs text-slate-500">
                In {nl(ai.cited)} {ai.cited === 1 ? "antwoord" : "antwoorden"} staat een link naar de website als bron.
              </p>
            )}
            {measured && <p className="mt-3 text-[11px] text-slate-400">Gemeten op {measured}</p>}
          </Card>
        )}
        {ai.weekly.length > 0 && (
          <ChartFrame
            title="Genoemd per week"
            description="Percentage antwoorden waarin de website genoemd wordt."
            height={CHART_HEIGHT}
            className={cn(
              "client-keep client-chart rounded-xl border-slate-200 bg-white p-5 shadow-none",
              !hasHeadline && "@3xl:col-span-2"
            )}
            footer={<ChartLegend series={series} />}
            empty={measuredWeeks < 2 ? "Er zijn nog te weinig weken gemeten voor een lijn." : undefined}
          >
            <TrendLineChart
              data={data}
              series={series}
              formatValue={formatValue}
              formatTick={formatTick}
              markers={markers}
              description="Percentage AI-antwoorden per week waarin de website genoemd wordt"
            />
          </ChartFrame>
        )}
      </div>

      {(ai.platforms.length > 0 || ai.share_of_voice.length > 0) && (
        <div className="grid gap-4 @2xl:grid-cols-2">
          <Platforms ai={ai} />
          <ShareOfVoice ai={ai} domain={domain} />
        </div>
      )}

      <Prompts ai={ai} />
    </div>
  )
}
