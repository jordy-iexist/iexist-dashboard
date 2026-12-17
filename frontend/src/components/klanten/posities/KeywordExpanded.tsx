"use client"

import Link from "next/link"
import { ArrowRight, ArrowUpRight } from "lucide-react"
import { useEffect, useState } from "react"

import { STATUS_COLORS, TrendLineChart, seriesColor } from "@/components/analytics/charts"
import { toChartData, updateMarkers } from "@/components/klanten/posities/chart-data"
import { FieldRow } from "@/components/livegang/scan/ui"
import { PanelTabs } from "@/components/livegang/shared"
import { keywordDetailHref } from "@/lib/keyword-detail"
import { plural } from "@/components/klanten/posities/parts"
import {
  PERIOD_LABELS,
  POSITIONS_PERIODS,
  depthOn,
  formatDay,
  formatPosition,
  isBeyondDepthLimit,
  searchConsoleEstimate,
  urlPath,
  type DepthLimit,
  type PositionKeyword,
  type PositionsPeriod,
  type PositionsResponse,
  type PositionsSearchConsoleResponse,
} from "@/lib/positions"

/**
 * Positie 30 dagen geleden uit `ago_30`, met de diepte van die meting ("> 100" vóór 16 dec, "30+"
 * erna). Oudere backend zonder `ago_30`: teruggerekend uit de delta (oud = nu + delta, 101 = > 100).
 */
function positionThirtyDaysAgo(item: PositionKeyword, limit: DepthLimit | null | undefined) {
  if (item.ago_30 === undefined) {
    if (item.delta_30 == null) return "—"
    const old = (item.position ?? 101) + item.delta_30
    return formatPosition(old >= 101 ? null : old)
  }
  if (!item.ago_30) return "—"
  return formatPosition(item.ago_30.position, depthOn(item.ago_30.date, limit))
}

const SERIES_KEY = "position"

/**
 * Opengeklapte rij (Figma P2): positie per dag met een eigen periodekiezer, top 3 / top 10 als
 * banden, URL-wissels als stip, Google-updates als lijn; rechts de feitenkaart.
 */
export function KeywordExpanded({
  customerId,
  keyword,
  initialPeriod,
  updates: pageUpdates,
  depthLimit: pageDepthLimit,
  loadPeriod,
  searchConsole,
  searchConsoleLoading,
}: {
  customerId: string
  keyword: PositionKeyword
  initialPeriod: PositionsPeriod
  /** Google-updates uit de periode van de pagina. */
  updates: { date: string; name: string }[]
  /** Meetdiepte uit het antwoord van de pagina (null bij een oudere backend). */
  depthLimit: DepthLimit | null
  /** Posities van alle zoekwoorden over een periode (gedeelde cache in de tab). */
  loadPeriod: (days: PositionsPeriod) => Promise<PositionsResponse>
  /** Schatting uit Search Console bij "30+"; null = niet opgehaald, mislukt of niet gekoppeld. */
  searchConsole: PositionsSearchConsoleResponse | null
  searchConsoleLoading: boolean
}) {
  const [period, setPeriod] = useState<PositionsPeriod>(initialPeriod)
  const [loaded, setLoaded] = useState<{ period: PositionsPeriod; data: PositionsResponse } | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (period === initialPeriod) return
    let ignore = false
    loadPeriod(period)
      .then((data) => {
        if (ignore) return
        setLoaded({ period, data })
        setError(null)
      })
      .catch((err: unknown) => {
        if (!ignore) setError(err instanceof Error ? err.message : "Het verloop kon niet worden opgehaald.")
      })
    return () => {
      ignore = true
    }
  }, [period, initialPeriod, loadPeriod])

  // Bij de periode van de pagina is het zoekwoord al bekend; anders uit de opgehaalde periode.
  const fromPeriod = period === initialPeriod ? null : loaded?.period === period ? loaded.data : null
  const pending = period !== initialPeriod && !fromPeriod && !error
  const item = period === initialPeriod ? keyword : (fromPeriod?.keywords.find((k) => k.key === keyword.key) ?? keyword)
  const updates = fromPeriod?.updates ?? pageUpdates
  const depthLimit = fromPeriod?.depth_limit ?? pageDepthLimit
  const beyondLimit = isBeyondDepthLimit(item.position, item.checked_at, depthLimit)
  const estimate = beyondLimit ? searchConsoleEstimate(searchConsole, item.key) : null
  const estimateText = estimate
    ? `≈ ${Math.round(estimate.position)} · ${plural(estimate.impressions, "vertoning", "vertoningen")}`
    : searchConsoleLoading
      ? "ophalen…"
      : "geen gegevens"

  const data = toChartData(item.series, SERIES_KEY, (p) => p.position)
  const measured = item.series.map((p) => p.position).filter((v): v is number => v != null)
  const worst = measured.length ? Math.max(...measured) : 10
  const upper = Math.min(101, Math.max(12, Math.ceil(worst * 1.1)))
  const pointMarkers = item.url_changes
    .map((change) => {
      const point = item.series.find((p) => p.date >= change.date && p.position != null)
      return point ? { x: point.date, y: point.position as number, label: `URL gewisseld · ${formatDay(change.date)}` } : null
    })
    .filter((m): m is NonNullable<typeof m> => m !== null)

  const best =
    item.best_position != null
      ? `${item.best_position}${item.best_date ? ` · ${formatDay(item.best_date)}` : ""}`
      : "—"
  const url = urlPath(item.url)
  const trackedOn = [item.engine, item.location].filter(Boolean).join(" · ") || "—"

  return (
    <div className="grid gap-4 bg-[#f7f8fd] px-5 py-4 lg:grid-cols-[minmax(0,1fr)_280px] dark:bg-muted/30">
      <div className="min-w-0 rounded-xl border bg-card px-4 py-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-[13px] font-semibold">
            Positie per dag · laatste {PERIOD_LABELS[period].replace("1 jaar", "jaar")}
          </p>
          <PanelTabs
            tabs={POSITIONS_PERIODS.map((p) => ({ key: String(p), label: PERIOD_LABELS[p] }))}
            active={String(period)}
            onSelect={(key) => setPeriod(Number(key) as PositionsPeriod)}
          />
        </div>
        {error ? (
          <p className="py-10 text-center text-[13px] text-red-700 dark:text-red-300">{error}</p>
        ) : data.length < 2 ? (
          <p className="py-10 text-center text-[13px] text-muted-foreground">
            Nog geen verloop: er is pas één meting opgeslagen.
          </p>
        ) : (
          <div className={pending ? "h-56 opacity-50 transition-opacity" : "h-56"} aria-busy={pending}>
            <TrendLineChart
              data={data}
              series={[{ key: SERIES_KEY, label: "Positie", color: seriesColor(0) }]}
              formatValue={(v) => `positie ${v}`}
              formatTick={(v) => String(v)}
              invertY
              integerTicks
              yDomain={[1, upper]}
              showDots={data.length <= 31}
              yBands={[
                { from: 1, to: 3, label: "top 3", color: STATUS_COLORS.good },
                { from: 3, to: 10, label: "top 10", color: STATUS_COLORS.good },
              ]}
              markers={updateMarkers(data, updates)}
              pointMarkers={pointMarkers}
              description={`Positie per dag van "${item.keyword}"`}
            />
          </div>
        )}
        {item.url_changes.length > 0 && (
          <ul className="mt-2 space-y-0.5 text-xs text-muted-foreground">
            {item.url_changes.map((change) => (
              <li key={change.date}>
                URL gewisseld op {formatDay(change.date)}: {urlPath(change.from_url) ?? "geen"} →{" "}
                {urlPath(change.to_url) ?? "geen"}
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="rounded-xl border bg-card px-4 py-2">
        <div className="divide-y">
          <FieldRow label="Nu">{formatPosition(item.position, depthOn(item.checked_at, depthLimit))}</FieldRow>
          {beyondLimit && (
            <FieldRow label={`Search Console (${searchConsole?.days ?? 28} d)`}>{estimateText}</FieldRow>
          )}
          <FieldRow label={`Beste in ${PERIOD_LABELS[period]}`}>{best}</FieldRow>
          <FieldRow label="30 dagen geleden">{positionThirtyDaysAgo(item, depthLimit)}</FieldRow>
          <FieldRow label="Rankende URL">
            {item.url && url ? (
              <a
                href={item.url}
                target="_blank"
                rel="noreferrer noopener"
                className="break-all underline-offset-4 hover:underline"
              >
                {url}
              </a>
            ) : (
              "geen"
            )}
          </FieldRow>
          <FieldRow label="Zoekvolume">
            {item.volume != null ? `${item.volume.toLocaleString("nl-NL")} / mnd` : "—"}
          </FieldRow>
          <FieldRow label="Gevolgd op">{trackedOn}</FieldRow>
        </div>
        <div className="space-y-1 border-t py-3">
          <Link
            href={keywordDetailHref(customerId, item.keyword)}
            className="inline-flex items-center gap-1 text-[13px] font-semibold underline-offset-4 hover:underline"
          >
            Open Zoekwoorddetail
            <ArrowRight className="size-3.5" aria-hidden="true" />
          </Link>
          {item.tracker === "prt" && (
            <a
              href="https://proranktracker.com/"
              target="_blank"
              rel="noreferrer noopener"
              className="flex items-center gap-1 text-xs text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
            >
              Bekijk in ProRankTracker
              <ArrowUpRight className="size-3" aria-hidden="true" />
            </a>
          )}
        </div>
      </div>
    </div>
  )
}
