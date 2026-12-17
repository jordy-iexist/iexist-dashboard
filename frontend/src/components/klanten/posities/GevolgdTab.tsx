"use client"

import Link from "next/link"
import { ArrowUpRight, Loader2, Plus, RotateCcw } from "lucide-react"
import { useCallback, useEffect, useRef, useState } from "react"

import { TrendLineChart, seriesColor } from "@/components/analytics/charts"
import { UPDATE_COLOR, toChartData, updateMarkers } from "@/components/klanten/posities/chart-data"
import { KeywordsTable, normalizeKeyword } from "@/components/klanten/posities/KeywordsTable"
import { EmptyState, StatusCard, plural } from "@/components/klanten/posities/parts"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { Card, CardHeader, Tile } from "@/components/livegang/scan/ui"
import { PanelTabs } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { customerHref } from "@/lib/active-customer"
import {
  PERIOD_LABELS,
  POSITIONS_PERIODS,
  fetchPositions,
  fetchPositionsSearchConsole,
  formatDayYear,
  formatMoment,
  isBeyondDepthLimit,
  refreshPositions,
  type PositionsPeriod,
  type PositionsResponse,
  type PositionsSearchConsoleResponse,
  type Tracker,
  type TrackedKeywordsResponse,
  needsPrtApproval,
} from "@/lib/positions"

const PRT_URL = "https://proranktracker.com/"

function errorMessage(err: unknown) {
  return err instanceof Error && err.message ? err.message : "Er ging iets mis."
}

function decimal(value: number, digits = 1) {
  return value.toLocaleString("nl-NL", { minimumFractionDigits: digits, maximumFractionDigits: digits })
}

const AGO: Record<PositionsPeriod, string> = {
  30: "30 dagen geleden",
  90: "90 dagen geleden",
  365: "1 jaar geleden",
}

const IN_PERIOD: Record<PositionsPeriod, string> = {
  30: "in 30 dagen",
  90: "in 90 dagen",
  365: "in een jaar",
}

const GOOD = "text-[#0b8a0b] dark:text-green-400"
const BAD = "text-[#d03b3b] dark:text-red-400"

/** "▲ 1,7 t.o.v. 30 dagen geleden" (positief = verbeterd). */
function avgHint(delta: number | null, period: PositionsPeriod) {
  if (delta == null) return "geen vergelijking"
  const rounded = Math.round(delta * 10) / 10
  if (rounded === 0) return `gelijk aan ${AGO[period]}`
  return (
    <span className={rounded > 0 ? GOOD : BAD}>
      <span aria-hidden="true" className="text-[10px]">
        {rounded > 0 ? "▲" : "▼"}
      </span>{" "}
      {decimal(Math.abs(rounded))} t.o.v. {AGO[period]}
    </span>
  )
}

/** "+2 t.o.v. 30 dagen geleden". */
function countHint(delta: number | null, period: PositionsPeriod) {
  if (delta == null) return "geen vergelijking"
  if (delta === 0) return `gelijk aan ${AGO[period]}`
  return (
    <span className={delta > 0 ? GOOD : BAD}>
      {delta > 0 ? "+" : "−"}
      {Math.abs(delta)} t.o.v. {AGO[period]}
    </span>
  )
}

/** Bronregel: "41 via ProRankTracker (dagelijks · 312 termen vrij) · 5 via DataForSEO (wekelijks) · …". */
function sourceParts(list: TrackedKeywordsResponse | null) {
  if (!list) return []
  const parts: string[] = []
  const { prt, dataforseo, ahrefs } = list.by_tracker
  if (prt > 0) {
    const free = list.prt_quota.available && list.prt_quota.free != null ? ` · ${list.prt_quota.free.toLocaleString("nl-NL")} termen vrij` : ""
    parts.push(`${prt.toLocaleString("nl-NL")} via ProRankTracker (dagelijks${free})`)
  }
  if (dataforseo > 0) parts.push(`${dataforseo.toLocaleString("nl-NL")} via DataForSEO (wekelijks)`)
  if (ahrefs > 0) parts.push(`${ahrefs.toLocaleString("nl-NL")} via Ahrefs (maandelijks)`)
  if (list.pending > 0) parts.push(`${list.pending.toLocaleString("nl-NL")} in afwachting`)
  return parts
}

/** Melding van de backend bij "not_tracked" zonder opgeslagen rijen terwijl PRT wel antwoordt. */
function isNoHistory(message: string | null) {
  return (message ?? "").startsWith("Er zijn nog geen posities opgeslagen")
}

type RefreshState =
  | { kind: "idle" }
  | { kind: "running"; startedAt: Date }
  | { kind: "failed"; at: Date; message: string }

const timeFormat = new Intl.DateTimeFormat("nl-NL", { hour: "2-digit", minute: "2-digit" })

/**
 * Tab Gevolgd (Figma P1–P3): bronregel met "Nu ophalen", periodekiezer, vier tegels, de grafiek
 * Gemiddelde positie en de tabel Zoekwoorden. Bij een andere periode blijven de vorige cijfers
 * gedimd staan tot de nieuwe binnen zijn.
 */
export function GevolgdTab({
  customerId,
  domain,
  list,
  retrying,
  onRetry,
  onAdd,
  onListStale,
}: {
  customerId: string
  domain: string
  list: TrackedKeywordsResponse | null
  /** Id van het zoekwoord dat opnieuw wordt geprobeerd, of "*" voor meerdere. */
  retrying: string | null
  onRetry: (ids: string[]) => void
  /** Opent het venster Zoekwoorden toevoegen, eventueel vooraf gevuld. */
  onAdd: (prefill?: { keywords: string[]; tracker?: Tracker }) => void
  /** Na een ophaalronde kunnen er PRT-zoekwoorden bij zijn gekomen. */
  onListStale: () => void
}) {
  const [period, setPeriod] = useState<PositionsPeriod>(30)
  const [data, setData] = useState<{ period: PositionsPeriod; response: PositionsResponse } | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [refresh, setRefresh] = useState<RefreshState>({ kind: "idle" })
  // Antwoorden per periode, gedeeld met de opengeklapte rijen (die een eigen periode kiezen).
  const cache = useRef(new Map<PositionsPeriod, Promise<PositionsResponse>>())
  // Schatting uit Search Console voor "30+": één keer per klant; `data` null = mislukt.
  const [searchConsole, setSearchConsole] = useState<{
    customerId: string
    data: PositionsSearchConsoleResponse | null
  } | null>(null)
  const searchConsoleRequested = useRef<string | null>(null)

  const loadPeriod = useCallback(
    (days: PositionsPeriod) => {
      const cached = cache.current.get(days)
      if (cached) return cached
      const request = fetchPositions(customerId, days)
      cache.current.set(days, request)
      request.catch(() => cache.current.delete(days))
      return request
    },
    [customerId]
  )

  useEffect(() => {
    let ignore = false
    loadPeriod(period)
      .then((response) => {
        if (ignore) return
        setData({ period, response })
        setLoadError(null)
      })
      .catch((err: unknown) => {
        if (!ignore) setLoadError(errorMessage(err))
      })
    return () => {
      ignore = true
    }
  }, [period, attempt, loadPeriod])

  // Search Console pas ophalen als er een zoekwoord is zonder positie bij een meting met beperkte
  // diepte ("30+"); niet opnieuw bij een andere periode.
  const current = data?.response ?? null
  const needsSearchConsole =
    current?.keywords.some((k) => isBeyondDepthLimit(k.position, k.checked_at, current.depth_limit)) ?? false

  useEffect(() => {
    if (!needsSearchConsole || searchConsoleRequested.current === customerId) return
    searchConsoleRequested.current = customerId
    // Geen afbreken bij een periodewissel: het antwoord hoort bij de klant, niet bij de periode.
    fetchPositionsSearchConsole(customerId)
      .then((result) => setSearchConsole({ customerId, data: result }))
      // Mislukt: geen schatting en geen foutscherm.
      .catch(() => setSearchConsole({ customerId, data: null }))
  }, [needsSearchConsole, customerId])

  const searchConsoleData = searchConsole?.customerId === customerId ? searchConsole.data : null
  const searchConsoleLoading = needsSearchConsole && searchConsole?.customerId !== customerId

  async function fetchNow() {
    setRefresh({ kind: "running", startedAt: new Date() })
    try {
      const response = await refreshPositions(customerId)
      // Nieuwe ophaalronde: alle perioden opnieuw ophalen.
      cache.current.clear()
      cache.current.set(30, Promise.resolve(response))
      if (period === 30) setData({ period: 30, response })
      else setAttempt((value) => value + 1)
      // Mislukt met bestaande geschiedenis: HTTP 200, state "ok" en de PRT-fout in `message`.
      setRefresh(
        response.state === "ok" && response.message
          ? { kind: "failed", at: new Date(), message: response.message }
          : { kind: "idle" }
      )
      onListStale()
    } catch (err) {
      setRefresh({ kind: "failed", at: new Date(), message: errorMessage(err) })
    }
  }

  const response = data?.response ?? null
  const stale = data !== null && data.period !== period
  const shownPeriod = data?.period ?? period

  if (!response) {
    if (loadError) {
      return (
        <Notice
          tone="red"
          action={
            <Button size="sm" variant="outline" onClick={() => setAttempt((value) => value + 1)}>
              <RotateCcw aria-hidden="true" />
              Opnieuw proberen
            </Button>
          }
        >
          De posities konden niet worden opgehaald: {loadError}
        </Notice>
      )
    }
    return <GevolgdSkeleton />
  }

  const waiting = (list?.keywords ?? []).filter((k) => {
    // Ook actieve zoekwoorden zonder positie (net toegevoegd, eerste controle loopt nog).
    if (k.status !== "pending" && k.status !== "failed" && k.status !== "active") return false
    const key = normalizeKeyword(k.keyword)
    return !response.keywords.some((p) => normalizeKeyword(p.keyword) === key)
  })
  // Mislukt, of PRT-zoekwoorden die nooit naar ProRankTracker zijn gestuurd: die kunnen met Opnieuw.
  const failed = waiting.filter(
    (k) => k.status === "failed" || needsPrtApproval(k, list?.prt_add_supported ?? false),
  )
  const hasRows = response.keywords.length > 0
  const busy = refresh.kind === "running"

  // --- Bronregel en staten ---------------------------------------------------------------
  const fetchButton = (
    <Button onClick={() => void fetchNow()} disabled={busy} className="font-semibold">
      {busy ? "Bezig…" : "Nu ophalen"}
    </Button>
  )

  let sourceCard: React.ReactNode
  if (response.state === "not_configured" && !hasRows) {
    sourceCard = (
      <StatusCard tone="muted" title="ProRankTracker niet gekoppeld">
        {response.message ||
          "PRORANKTRACKER_API_X_TOKEN ontbreekt in de backend-configuratie. Zonder koppeling worden er geen posities opgeslagen."}
      </StatusCard>
    )
  } else if (busy) {
    sourceCard = (
      <StatusCard tone="blue" title="Posities ophalen…" action={fetchButton}>
        Gestart om {timeFormat.format(refresh.startedAt)} door de knop · de tabel ververst vanzelf zodra het klaar is
        (meestal binnen een minuut)
      </StatusCard>
    )
  } else if (response.state === "not_tracked" && !hasRows && isNoHistory(response.message)) {
    // De site staat wel in PRT (of er is nog nooit opgehaald), maar er zijn nog geen rijen opgeslagen.
    sourceCard = (
      <StatusCard tone="amber" title="Nog geen posities opgeslagen" action={fetchButton}>
        Er zijn nog geen posities opgeslagen voor deze klant. Klik op Nu ophalen om ze nu uit ProRankTracker op te
        halen; daarna gebeurt dat elke ochtend om 07:00. Het afgelopen jaar wordt daarbij vanzelf aangevuld uit de
        geschiedenis van ProRankTracker.
      </StatusCard>
    )
  } else if (response.state === "not_tracked" && !hasRows) {
    sourceCard = (
      <StatusCard
        tone="amber"
        title={`${domain} staat niet in ProRankTracker`}
        action={
          <>
            <Button variant="outline" asChild>
              <a href={PRT_URL} target="_blank" rel="noreferrer noopener">
                Open ProRankTracker
                <ArrowUpRight aria-hidden="true" />
              </a>
            </Button>
            {fetchButton}
          </>
        }
      >
        {response.message ||
          "Voeg de site en de zoekwoorden toe in ProRankTracker. Vanaf de eerstvolgende ochtend (07:00) worden de posities hier opgeslagen."}{" "}
        Je kunt zoekwoorden ook via DataForSEO of Ahrefs volgen met &quot;+ Zoekwoord toevoegen&quot;.
      </StatusCard>
    )
  } else if (refresh.kind === "failed" || response.state === "error" || (response.state === "ok" && response.message)) {
    const lastDay = response.keywords.reduce<string | null>(
      (latest, k) => (latest === null || k.checked_at > latest ? k.checked_at : latest),
      null
    )
    const when =
      refresh.kind === "failed"
        ? timeFormat.format(refresh.at)
        : response.state === "error"
          ? formatMoment(response.fetched_at)
          : null
    // Mislukte ophaalronde met bestaande geschiedenis: state blijft "ok", de PRT-fout staat in `message`.
    const reason = refresh.kind === "failed" ? refresh.message : response.message || "ProRankTracker gaf een fout."
    sourceCard = (
      <StatusCard
        tone="red"
        title={`Ophalen mislukt${when ? ` · ${when}` : ""}`}
        action={
          <Button onClick={() => void fetchNow()} className="font-semibold">
            Opnieuw proberen
          </Button>
        }
      >
        {reason}
        {hasRows && lastDay ? ` De posities tot en met ${formatDayYear(lastDay)} blijven zichtbaar.` : ""} Morgen om
        07:00 volgt een nieuwe poging.
      </StatusCard>
    )
  } else {
    const total = list
      ? list.by_tracker.prt + list.by_tracker.dataforseo + list.by_tracker.ahrefs
      : response.summary.keywords
    const since = formatDayYear(response.first_date)
    const fetched = formatMoment(response.fetched_at)
    const parts = [
      ...sourceParts(list),
      since ? `gegevens sinds ${since}` : null,
      fetched ? `laatst opgehaald ${fetched}` : null,
    ].filter(Boolean)
    sourceCard = (
      <StatusCard tone="green" title={`${plural(total, "zoekwoord", "zoekwoorden")} gevolgd`} action={fetchButton}>
        {parts.join(" · ")}
      </StatusCard>
    )
  }

  const failedCard =
    failed.length > 0 ? (
      <StatusCard
        tone="amber"
        title={`${plural(failed.length, "zoekwoord", "zoekwoorden")} in afwachting`}
        action={
          <>
            <Button
              variant="outline"
              onClick={() => onAdd({ keywords: failed.map((k) => k.keyword), tracker: "dataforseo" })}
            >
              <Plus aria-hidden="true" />
              Via DataForSEO volgen
            </Button>
            <Button
              onClick={() => onRetry(failed.map((k) => k.id))}
              disabled={retrying !== null}
              className="font-semibold"
            >
              {retrying !== null && <Loader2 className="animate-spin" aria-hidden="true" />}
              Opnieuw
            </Button>
          </>
        }
      >
        {failed.map((k) => `"${k.keyword}"`).join(" en ")} {failed.length === 1 ? "is" : "zijn"} niet in
        ProRankTracker gezet
        {failed[0].last_error ? ` (fout: ${failed[0].last_error})` : ""}. Er is geen term verbruikt. In de tabel staan
        ze met het label &quot;in afwachting&quot;.
      </StatusCard>
    ) : null

  // Geen posities en niet gekoppeld/gevolgd: alleen de melding en de tabel om zelf toe te voegen.
  if (!hasRows && response.state !== "ok" && response.state !== "error") {
    return (
      <div className="space-y-6">
        {sourceCard}
        {failedCard}
        <KeywordsTable
          customerId={customerId}
          data={response}
          period={shownPeriod}
          waiting={waiting}
          prtAddSupported={list?.prt_add_supported ?? false}
          retrying={retrying}
          onRetry={onRetry}
          onAdd={() => onAdd()}
          loadPeriod={loadPeriod}
        />
      </div>
    )
  }

  const { summary } = response
  // Melding over de meetdiepte (sinds 16 dec 2026 nog 30 resultaten); alleen als er posities zijn.
  const depthLimit = response.depth_limit ?? null
  const depthCard =
    depthLimit && response.state === "ok" && hasRows ? (
      <StatusCard
        tone="blue"
        title={`Sinds ${formatDayYear(depthLimit.since) ?? depthLimit.since} toont Google zonder inloggen nog ${depthLimit.depth} resultaten`}
      >
        Buiten de top {depthLimit.depth} staat er &quot;{depthLimit.depth}+&quot;, met waar mogelijk de gemiddelde
        positie uit Search Console.
      </StatusCard>
    ) : null
  // Niet in Search Console (of niet gekoppeld): een gewone regel onder de tabel, geen fout.
  const searchConsoleNote =
    searchConsoleData && searchConsoleData.state !== "ok"
      ? searchConsoleData.message || "Er is geen schatting uit Search Console beschikbaar voor deze klant."
      : null
  const chartData = toChartData(response.average_series, "avg", (p) => p.avg_position)
  const measuredDays = response.average_series.filter((p) => p.avg_position != null).length
  const aiHref = customerHref("aiZichtbaarheid", customerId)

  return (
    <div className="space-y-6">
      {sourceCard}
      {failedCard}
      {depthCard}

      <div className="space-y-3">
        <PanelTabs
          tabs={POSITIONS_PERIODS.map((p) => ({ key: String(p), label: PERIOD_LABELS[p] }))}
          active={String(period)}
          onSelect={(key) => setPeriod(Number(key) as PositionsPeriod)}
        />
        <p className="text-[13px] text-muted-foreground">
          Positie per dag in Google. ProRankTracker meet elke dag; DataForSEO en Ahrefs tonen de laatste controle. Een
          lagere positie is beter; een zoekwoord zonder gemeten positie (30+) telt niet mee in het gemiddelde. AI-termen staan op{" "}
          <Link href={aiHref} className="underline underline-offset-4 hover:text-foreground">
            AI-zichtbaarheid
          </Link>
          .
        </p>
        {stale && loadError && (
          <Notice tone="red">
            De cijfers over {PERIOD_LABELS[period]} konden niet worden opgehaald: {loadError}
          </Notice>
        )}
      </div>

      <div className={stale ? "space-y-6 opacity-60 transition-opacity" : "space-y-6"} aria-busy={stale}>
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <Tile
            label="Gem. positie"
            value={summary.avg_position != null ? decimal(summary.avg_position) : "—"}
            hint={avgHint(summary.avg_position_delta, shownPeriod)}
          />
          <Tile label="Top 3" value={summary.top3.toLocaleString("nl-NL")} hint={countHint(summary.top3_delta, shownPeriod)} />
          <Tile
            label="Top 10"
            value={summary.top10.toLocaleString("nl-NL")}
            hint={`van ${plural(summary.keywords, "zoekwoord", "zoekwoorden")}`}
          />
          <Tile
            label="Gestegen / gedaald"
            value={`${summary.up.toLocaleString("nl-NL")} / ${summary.down.toLocaleString("nl-NL")}`}
            hint={`5 of meer plekken ${IN_PERIOD[shownPeriod]}`}
          />
        </div>

        <Card flush>
          <CardHeader
            title="Gemiddelde positie"
            description="Alle gevolgde zoekwoorden met een gemeten positie, per dag"
            aside={
              <ul className="flex items-center gap-4 text-xs text-muted-foreground">
                <li className="flex items-center gap-1.5">
                  <span aria-hidden="true" className="h-0.5 w-3.5 rounded-full" style={{ backgroundColor: seriesColor(0) }} />
                  Gem. positie
                </li>
                <li className="flex items-center gap-1.5">
                  <span aria-hidden="true" className="h-3 w-0.5 rounded-full" style={{ backgroundColor: UPDATE_COLOR }} />
                  Google-update
                </li>
              </ul>
            }
          />
          {measuredDays < 2 ? (
            <EmptyState title="Nog geen verloop">
              Er is pas één dag opgeslagen. Het afgelopen jaar wordt op de achtergrond aangevuld uit de geschiedenis van
              ProRankTracker; laad de pagina over een paar minuten opnieuw. Tot die tijd gebruiken de kolommen 7 d en 30 d
              de vergelijking van ProRankTracker zelf (week en maand geleden).
            </EmptyState>
          ) : (
            <div className="h-60 px-3 pt-2 pb-3">
              <TrendLineChart
                data={chartData}
                series={[{ key: "avg", label: "Gem. positie", color: seriesColor(0) }]}
                formatValue={(v) => `gem. positie ${decimal(v)}`}
                formatTick={(v) => String(Math.round(v * 10) / 10).replace(".", ",")}
                invertY
                showDots={chartData.length <= 31}
                markers={updateMarkers(chartData, response.updates)}
                description="Gemiddelde positie van alle gevolgde zoekwoorden met een gemeten positie, per dag"
              />
            </div>
          )}
        </Card>

        <KeywordsTable
          // Andere periode: dichtgeklapte rijen en een verse filterstand zijn niet nodig; alleen de data wisselt.
          customerId={customerId}
          data={response}
          period={shownPeriod}
          waiting={waiting}
          prtAddSupported={list?.prt_add_supported ?? false}
          retrying={retrying}
          onRetry={onRetry}
          onAdd={() => onAdd()}
          loadPeriod={loadPeriod}
          searchConsole={searchConsoleData}
          searchConsoleLoading={searchConsoleLoading}
        />
        {searchConsoleNote && <p className="px-1 text-[13px] text-muted-foreground">{searchConsoleNote}</p>}
      </div>
    </div>
  )
}

export function GevolgdSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Posities laden">
      <Skeleton className="h-20 rounded-xl" />
      <Skeleton className="h-9 w-64 rounded-full" />
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="h-24 rounded-xl" />
        ))}
      </div>
      <Skeleton className="h-72 rounded-xl" />
      <Skeleton className="h-96 rounded-xl" />
    </div>
  )
}
