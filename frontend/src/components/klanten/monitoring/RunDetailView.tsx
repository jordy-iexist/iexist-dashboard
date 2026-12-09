"use client"

import { useCallback, useEffect, useState } from "react"
import Link from "next/link"
import { ArrowLeft, ChevronDown, ExternalLink, ListChecks, Loader2, RotateCcw } from "lucide-react"

import { formatInt, shortUrl } from "@/components/klanten/analyses/result-parts"
import { RunsHeader, runHref } from "@/components/klanten/monitoring/RunsView"
import {
  BaselineBadge,
  ImpactBadge,
  KindBadge,
  RUN_STATUS_LINES,
  RunStatusBadge,
  TRIGGER_LABELS,
  errorMessage,
  formatCost,
  formatDateTime,
  formatPosition,
} from "@/components/klanten/monitoring/monitor-parts"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { CompactStat, Pill, PollingFailedNotice, StatGrid } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Skeleton } from "@/components/ui/skeleton"
import { usePolling } from "@/hooks/use-polling"
import { customerHref } from "@/lib/active-customer"
import {
  MonitorError,
  fetchRunDetail,
  isRunning,
  keywordKey,
  type KeywordHistory,
  type MonitorChange,
  type RunDetail,
  type RunResult,
} from "@/lib/competitor-monitor"
import { cn } from "@/lib/utils"

export type RunDetailViewProps = {
  customerId: string
  customerName: string
  runId: string
}

const POLL_INTERVAL_MS = 10_000
/** Zoveel zoekwoorden met beweging staan bij het openen uitgeklapt. */
const DEFAULT_OPEN = 3

const UP = "text-[#027a48] dark:text-green-300"
const DOWN = "text-[#b42318] dark:text-red-300"

// --- Vergelijking per zoekwoord ---------------------------------------------------------------

/**
 * Het zoekwoord had geen top 10 in de vorige controle (bijvoorbeeld net toegevoegd): de backend zet
 * dan geen `is_new` en geen vorige posities. Dan tonen we geen vergelijking (ook niet bij de klant).
 */
function withoutComparison(keyword: KeywordHistory, hasPrevious: boolean) {
  if (!hasPrevious) return true
  return (
    keyword.results.length > 0 &&
    keyword.dropped.length === 0 &&
    keyword.results.every((result) => !result.is_new && result.previous_position == null)
  )
}

/** Positieverschil ten opzichte van de vorige controle: positief = gestegen. */
function delta(position: number, previous: number | null) {
  return previous == null ? 0 : previous - position
}

/** Is er bij dit zoekwoord iets veranderd (nieuw, uitgevallen of verschoven, ook bij de klant)? */
function hasMovement(keyword: KeywordHistory, hasPrevious: boolean) {
  if (!keyword.serp_ok || withoutComparison(keyword, hasPrevious)) return false
  return (
    keyword.dropped.length > 0 ||
    keyword.customer_position !== keyword.previous_customer_position ||
    keyword.results.some((result) => result.is_new || delta(result.position, result.previous_position) !== 0)
  )
}

/** Klant: "#3 ↑2", "#5 nieuw in top 10", "— (was #4)" of "—". */
function CustomerPosition({ keyword, compare }: { keyword: KeywordHistory; compare: boolean }) {
  const current = keyword.customer_position
  const previous = keyword.previous_customer_position
  let change: React.ReactNode = null
  if (compare) {
    if (current != null && previous == null) {
      change = <span className={UP}>nieuw in top 10</span>
    } else if (current == null && previous != null) {
      change = <span className={DOWN}>was #{previous}</span>
    } else if (current != null && previous != null && current !== previous) {
      const diff = previous - current
      change = (
        <span className={diff > 0 ? UP : DOWN}>
          <span aria-hidden="true">{diff > 0 ? "↑" : "↓"}</span>
          <span className="sr-only">{diff > 0 ? "gestegen" : "gedaald"} </span>
          {Math.abs(diff)}
        </span>
      )
    }
  }
  return (
    <span
      className="inline-flex items-center gap-1.5 whitespace-nowrap tabular-nums"
      title={current == null ? "De klant staat niet in de top 10." : (keyword.customer_url ?? undefined)}
    >
      <span className="text-muted-foreground">Klant</span>
      <span className="font-semibold">{current == null ? "—" : `#${current}`}</span>
      {change}
    </span>
  )
}

function MoveCell({ result, compare }: { result: RunResult; compare: boolean }) {
  if (!compare) return null
  if (result.is_new) return <Pill tone="blue">nieuw</Pill>
  const diff = delta(result.position, result.previous_position)
  if (diff === 0) return null
  return (
    <span className={cn("font-semibold tabular-nums", diff > 0 ? UP : DOWN)} title={`Was #${result.previous_position}`}>
      <span aria-hidden="true">{diff > 0 ? "↑" : "↓"}</span>
      <span className="sr-only">{diff > 0 ? "gestegen" : "gedaald"} </span>
      {Math.abs(diff)}
    </span>
  )
}

function FetchCell({ result }: { result: RunResult }) {
  if (result.fetch === "blocked") {
    return (
      <span
        className="cursor-help text-[#b54708] underline decoration-dotted underline-offset-2 dark:text-amber-300"
        title={result.fetch_error ?? "De pagina kon niet worden opgehaald."}
      >
        niet op te halen
      </span>
    )
  }
  if (result.fetch === "ok") return <span className="text-muted-foreground">opgehaald</span>
  return null
}

function ExternalPageLink({ url, domain }: { url: string; domain: string }) {
  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      title={url}
      className="inline-flex min-w-0 items-center gap-1 font-medium underline-offset-2 hover:underline"
    >
      <span className="truncate">{domain}</span>
      <ExternalLink className="size-3 shrink-0 text-muted-foreground" aria-hidden="true" />
      <span className="sr-only">(opent in een nieuw tabblad)</span>
    </a>
  )
}

const th = "bg-muted p-2 text-left text-xs font-semibold text-muted-foreground first:rounded-l-md last:rounded-r-md"
const td = "px-2 py-2 align-middle"

function TopTenTable({
  keyword,
  compare,
  showFetch,
}: {
  keyword: KeywordHistory
  compare: boolean
  showFetch: boolean
}) {
  if (keyword.results.length === 0) {
    return <p className="text-[13px] text-muted-foreground">Geen resultaten in de top 10.</p>
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[560px] table-fixed text-[13px]">
        <colgroup>
          <col style={{ width: 52 }} />
          <col style={{ width: 84 }} />
          <col />
          {showFetch && <col style={{ width: 132 }} />}
        </colgroup>
        <thead>
          <tr>
            <th scope="col" className={th}>
              Pos.
            </th>
            <th scope="col" className={th}>
              Verschil
            </th>
            <th scope="col" className={th}>
              Pagina
            </th>
            {showFetch && (
              <th scope="col" className={th}>
                Ophalen
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {keyword.results.map((result) => (
            <tr
              key={`${result.position}-${result.url}`}
              className={cn(
                "border-b last:border-b-0",
                result.is_customer && "bg-[#f5f7ff] dark:bg-indigo-950/40",
                result.excluded && !result.is_customer && "text-muted-foreground"
              )}
            >
              <td className={cn(td, "font-semibold tabular-nums")}>#{result.position}</td>
              <td className={td}>
                <MoveCell result={result} compare={compare} />
              </td>
              <td className={cn(td, "max-w-0")}>
                <div className="flex min-w-0 items-center gap-1.5">
                  <ExternalPageLink url={result.url} domain={result.domain} />
                  {result.is_customer && <Pill tone="blue">Klant</Pill>}
                  {result.excluded && !result.is_customer && (
                    <span title="Telt niet als concurrent (Niet als concurrent geteld op het overzicht).">
                      <Pill>geen concurrent</Pill>
                    </span>
                  )}
                </div>
                {result.title && (
                  <p className="truncate text-xs text-muted-foreground" title={result.title}>
                    {result.title}
                  </p>
                )}
              </td>
              {showFetch && (
                <td className={td}>
                  <FetchCell result={result} />
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function KeywordCard({
  keyword,
  compare,
  showFetch,
  pending,
  open,
  onOpenChange,
}: {
  keyword: KeywordHistory
  compare: boolean
  showFetch: boolean
  /** De controle loopt nog: een top 10 zonder foutmelding wordt nog opgehaald. */
  pending: boolean
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const newCount = compare ? keyword.results.filter((result) => result.is_new).length : 0
  const droppedCount = compare ? keyword.dropped.length : 0
  const waiting = !keyword.serp_ok && pending && !keyword.serp_error
  return (
    <Collapsible open={open} onOpenChange={onOpenChange} className="rounded-[10px] border bg-card">
      <CollapsibleTrigger className="group flex w-full cursor-pointer flex-wrap items-center gap-x-4 gap-y-1.5 rounded-[10px] px-4 py-3 text-left outline-none hover:bg-muted/50 focus-visible:ring-[3px] focus-visible:ring-ring/50">
        <span className="flex min-w-0 flex-1 basis-56 items-center gap-2">
          <ChevronDown
            className="size-4 shrink-0 text-muted-foreground transition-transform group-data-[state=closed]:-rotate-90"
            aria-hidden="true"
          />
          <span className="truncate text-sm font-semibold" title={keyword.keyword}>
            {keyword.keyword}
          </span>
        </span>
        {keyword.serp_ok ? (
          <span className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px]">
            <CustomerPosition keyword={keyword} compare={compare} />
            {newCount > 0 && <Pill tone="blue">{formatInt(newCount)} nieuw</Pill>}
            {droppedCount > 0 && <Pill tone="amber">{formatInt(droppedCount)} uit top 10</Pill>}
          </span>
        ) : (
          <span className="text-[13px] text-muted-foreground">
            {waiting ? "Top 10 wordt opgehaald…" : "Top 10 niet opgehaald"}
          </span>
        )}
      </CollapsibleTrigger>
      <CollapsibleContent>
        <div className="space-y-4 border-t px-4 pt-3 pb-4">
          {keyword.serp_ok ? (
            <TopTenTable keyword={keyword} compare={compare} showFetch={showFetch} />
          ) : (
            <p className="text-[13px] text-muted-foreground">
              {waiting
                ? "De top 10 van dit zoekwoord wordt nog opgehaald."
                : `De top 10 van dit zoekwoord kon bij deze controle niet worden opgehaald${keyword.serp_error ? `: ${keyword.serp_error}` : "."}`}
            </p>
          )}
          {compare && keyword.dropped.length > 0 && (
            <div className="space-y-1.5">
              <h4 className="text-xs font-semibold text-muted-foreground">Uit de top 10 sinds de vorige controle</h4>
              <ul className="flex flex-col gap-1 text-[13px]">
                {keyword.dropped.map((page) => (
                  <li key={page.url} className="flex min-w-0 items-center gap-2">
                    <span className="w-14 shrink-0 text-muted-foreground tabular-nums">was #{page.previous_position}</span>
                    <ExternalPageLink url={page.url} domain={page.domain} />
                    {page.title && (
                      <span className="min-w-0 truncate text-xs text-muted-foreground" title={page.title}>
                        {page.title}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </CollapsibleContent>
    </Collapsible>
  )
}

// --- Wijzigingen ---------------------------------------------------------------------------------

function RunChanges({ changes, isBaseline }: { changes: MonitorChange[]; isBaseline: boolean }) {
  return (
    <section aria-labelledby="controle-wijzigingen" className="flex flex-col gap-3.5 rounded-xl border bg-card px-6 py-5">
      <div className="space-y-1">
        <h2 id="controle-wijzigingen" className="text-base font-semibold">
          Wijzigingen in deze controle
        </h2>
        <p className="text-[13px] text-muted-foreground">
          Wat deze controle bij concurrenten in de top 10 vond: veranderde tekst, een andere title of meta description,
          of een nieuwe pagina. Genegeerde wijzigingen staan er ook bij, grijs.
        </p>
      </div>
      {changes.length === 0 ? (
        <p className="text-[13px] text-muted-foreground">
          {isBaseline
            ? "De nulmeting legt de top 10 en de pagina’s alleen vast; wijzigingen zie je vanaf de volgende controle."
            : "Geen wijzigingen gevonden die de drempel halen."}
        </p>
      ) : (
        <ul className="flex flex-col gap-3">
          {changes.map((change) => {
            const ignored = change.status === "ignored"
            const prioritized = change.status === "prioritized" || change.work_item_id !== null
            const best = change.keywords[0]
            return (
              <li
                key={change.id}
                className={cn(
                  "flex flex-col gap-1.5 rounded-[10px] border border-[#eef0f3] p-3.5 dark:border-border",
                  ignored && "opacity-60"
                )}
              >
                <span className="flex flex-wrap items-center gap-1.5">
                  <KindBadge kind={change.kind} />
                  <ImpactBadge impact={change.impact} />
                  {prioritized && (
                    <Pill tone="blue">
                      <ListChecks className="size-3" aria-hidden="true" />
                      In werkvoorraad
                    </Pill>
                  )}
                  {ignored && <Pill>Genegeerd</Pill>}
                </span>
                <a
                  href={change.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  title={change.url}
                  className="inline-flex min-w-0 items-center gap-1 text-sm font-semibold underline-offset-2 hover:underline"
                >
                  <span className="truncate">{shortUrl(change.url)}</span>
                  <ExternalLink className="size-3 shrink-0 text-muted-foreground" aria-hidden="true" />
                  <span className="sr-only">(opent in een nieuw tabblad)</span>
                </a>
                {change.summary && (
                  <span className="text-[13px] text-[#475467] dark:text-foreground/70">{change.summary}</span>
                )}
                {best && (
                  <span className="text-xs text-muted-foreground">
                    {best.keyword}: {formatPosition(best.position)}
                    {change.keywords.length > 1 &&
                      ` (en nog ${change.keywords.length - 1} ${change.keywords.length - 1 === 1 ? "zoekwoord" : "zoekwoorden"})`}
                  </span>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}

// --- Scherm --------------------------------------------------------------------------------------

function DetailSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Controle laden">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
        {Array.from({ length: 5 }, (_, index) => (
          <Skeleton key={index} className="h-[78px] rounded-xl" />
        ))}
      </div>
      <div className="space-y-2">
        {Array.from({ length: 5 }, (_, index) => (
          <Skeleton key={index} className="h-12 w-full rounded-[10px] opacity-70" />
        ))}
      </div>
    </div>
  )
}

/**
 * Eén controle (run) van de monitoring: tellers, per zoekwoord de top 10 vergeleken met de vorige
 * geslaagde controle (verschuivingen, nieuw, uit de top 10) en de wijzigingen die deze controle vond.
 *
 * - Zoekwoorden met beweging staan bij het openen uitgeklapt (de eerste paar); de rest is in te klappen.
 * - Uitgesloten domeinen ("geen concurrent") volgen de huidige uitsluiting en staan grijs.
 * - Zolang de controle loopt, ververst het scherm zich elke 10 seconden.
 */
export function RunDetailView({ customerId, customerName, runId }: RunDetailViewProps) {
  const [detail, setDetail] = useState<RunDetail | null>(null)
  const [loadError, setLoadError] = useState<{ message: string; notFound: boolean } | null>(null)
  const [attempt, setAttempt] = useState(0)
  /** Met de hand open- of dichtgeklapt; de rest volgt de standaard. */
  const [toggled, setToggled] = useState<Record<string, boolean>>({})

  useEffect(() => {
    let ignore = false
    fetchRunDetail(customerId, runId)
      .then((next) => {
        if (ignore) return
        setDetail(next)
        setLoadError(null)
      })
      .catch((err: unknown) => {
        if (ignore) return
        setLoadError({ message: errorMessage(err), notFound: err instanceof MonitorError && err.status === 404 })
      })
    return () => {
      ignore = true
    }
  }, [customerId, runId, attempt])

  const running = detail ? isRunning(detail.run.status) : false
  const refresh = useCallback(async () => {
    setDetail(await fetchRunDetail(customerId, runId))
  }, [customerId, runId])
  const { failing } = usePolling(refresh, running, POLL_INTERVAL_MS)

  const listHref = customerHref("monitoringRuns", customerId)
  const backLink = (
    <Link
      href={listHref}
      className="inline-flex items-center gap-1.5 text-[13px] font-medium text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
    >
      <ArrowLeft className="size-3.5" aria-hidden="true" />
      Alle controles
    </Link>
  )

  if (!detail) {
    return (
      <div className="space-y-6">
        {backLink}
        <RunsHeader customerId={customerId} customerName={customerName} title="Controle" subtitle="Laden…" />
        {loadError ? (
          <Notice
            tone="red"
            action={
              loadError.notFound ? undefined : (
                <Button size="sm" variant="outline" onClick={() => setAttempt((value) => value + 1)}>
                  <RotateCcw aria-hidden="true" />
                  Opnieuw proberen
                </Button>
              )
            }
          >
            {loadError.notFound
              ? `Deze controle bestaat niet (meer) of hoort niet bij ${customerName}.`
              : `De controle kon niet worden opgehaald: ${loadError.message}`}
          </Notice>
        ) : (
          <DetailSkeleton />
        )}
      </div>
    )
  }

  const { run, is_baseline: isBaseline, previous_run: previousRun } = detail
  const hasPrevious = previousRun !== null
  const moment = formatDateTime(run.started_at) ?? "onbekende datum"
  const statusLine = RUN_STATUS_LINES[run.status]

  // Standaard uitgeklapt: de eerste paar zoekwoorden met beweging; zonder beweging alleen het eerste.
  const moving = detail.keywords.filter((keyword) => hasMovement(keyword, hasPrevious)).slice(0, DEFAULT_OPEN)
  const defaultOpen = new Set((moving.length > 0 ? moving : detail.keywords.slice(0, 1)).map((k) => keywordKey(k.keyword)))
  const isOpen = (keyword: KeywordHistory) => {
    const key = keywordKey(keyword.keyword)
    return toggled[key] ?? defaultOpen.has(key)
  }
  const allOpen = detail.keywords.length > 0 && detail.keywords.every(isOpen)
  function setAll(open: boolean) {
    setToggled(Object.fromEntries(detail!.keywords.map((keyword) => [keywordKey(keyword.keyword), open])))
  }

  const { stats } = run
  const keywordsValue =
    stats.serps === stats.keywords || running ? formatInt(stats.keywords) : `${formatInt(stats.serps)} / ${formatInt(stats.keywords)}`

  return (
    <div className="space-y-6">
      {backLink}
      <RunsHeader
        customerId={customerId}
        customerName={customerName}
        title={`Controle van ${moment}`}
        subtitle={
          <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span>{TRIGGER_LABELS[run.trigger]}</span>
            <span aria-hidden="true">·</span>
            <RunStatusBadge status={run.status} />
            {isBaseline && <BaselineBadge />}
          </span>
        }
      />

      {(run.status === "failed" || running || failing) && (
        <div className="space-y-2">
          <PollingFailedNotice failing={failing} />
          {run.status === "failed" && (
            <Notice tone="red">Deze controle is mislukt: {run.error || "onbekende fout."}</Notice>
          )}
          {running && (
            <Notice tone="neutral" icon={<Loader2 className="size-4 shrink-0 animate-spin" aria-hidden="true" />}>
              <span className="font-medium">Controle loopt…</span>
              {statusLine && <span className="text-muted-foreground"> {statusLine}</span>}
            </Notice>
          )}
        </div>
      )}

      <StatGrid className="grid-cols-2 sm:grid-cols-3 lg:grid-cols-5">
        <CompactStat
          label="Zoekwoorden"
          value={keywordsValue}
          hint={stats.serps < stats.keywords && !running ? "top 10 opgehaald / gekozen" : undefined}
        />
        <CompactStat label="Pagina’s opgehaald" value={formatInt(stats.pages_ok)} />
        <CompactStat
          label="Niet op te halen"
          value={formatInt(stats.pages_blocked)}
          tone={stats.pages_blocked > 0 ? "warn" : undefined}
        />
        <CompactStat label="Wijzigingen" value={formatInt(stats.changes)} />
        <CompactStat label="Kosten" value={formatCost(stats.serp_cost_usd)} hint="DataForSEO" />
      </StatGrid>

      <section aria-labelledby="controle-top10" className="space-y-3">
        <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-1">
          <div className="space-y-0.5">
            <h2 id="controle-top10" className="text-base font-semibold">
              Top 10 per zoekwoord
            </h2>
            <p className="text-[13px] text-muted-foreground">
              {isBaseline ? (
                "Nulmeting: geen vergelijking met een eerdere controle."
              ) : previousRun ? (
                <>
                  Vergeleken met de vorige controle van{" "}
                  <Link href={runHref(customerId, previousRun.id)} className="underline underline-offset-2 hover:text-foreground">
                    {formatDateTime(previousRun.started_at) ?? "eerder"}
                  </Link>
                  . ↑↓ is de verschuiving in de top 10, “nieuw” stond er toen nog niet in.
                </>
              ) : (
                "Er is geen eerdere geslaagde controle om mee te vergelijken."
              )}
            </p>
          </div>
          {detail.keywords.length > 1 && (
            <Button size="sm" variant="ghost" onClick={() => setAll(!allOpen)}>
              {allOpen ? "Alles inklappen" : "Alles uitklappen"}
            </Button>
          )}
        </div>
        {detail.keywords.length === 0 ? (
          <p className="rounded-xl border border-dashed bg-card px-6 py-8 text-center text-[13px] text-muted-foreground">
            {running
              ? "De top 10 wordt nog opgehaald."
              : "Deze controle heeft geen top 10 vastgelegd."}
          </p>
        ) : (
          <div className="flex flex-col gap-2">
            {detail.keywords.map((keyword) => {
              const key = keywordKey(keyword.keyword)
              return (
                <KeywordCard
                  key={key}
                  keyword={keyword}
                  compare={!withoutComparison(keyword, hasPrevious)}
                  showFetch={detail.has_page_status}
                  pending={running}
                  open={isOpen(keyword)}
                  onOpenChange={(open) => setToggled((current) => ({ ...current, [key]: open }))}
                />
              )
            })}
          </div>
        )}
      </section>

      <RunChanges changes={detail.changes} isBaseline={isBaseline} />
    </div>
  )
}
