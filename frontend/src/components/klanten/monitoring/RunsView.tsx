"use client"

import { useCallback, useEffect, useState } from "react"
import Link from "next/link"
import { useRouter } from "next/navigation"
import { Binoculars, ChevronRight, History, RotateCcw } from "lucide-react"

import { formatInt } from "@/components/klanten/analyses/result-parts"
import {
  BaselineBadge,
  RunStatusBadge,
  TRIGGER_LABELS,
  errorMessage,
  formatCost,
  formatDateTime,
} from "@/components/klanten/monitoring/monitor-parts"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { PollingFailedNotice } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { usePolling } from "@/hooks/use-polling"
import { customerHref } from "@/lib/active-customer"
import { fetchRuns, isRunning, type RunListItem } from "@/lib/competitor-monitor"
import { cn } from "@/lib/utils"

export type RunsViewProps = {
  customerId: string
  customerName: string
}

const POLL_INTERVAL_MS = 10_000

const COLUMNS: { label: string; width?: number; srOnly?: boolean; numeric?: boolean }[] = [
  { label: "Datum", width: 150 },
  { label: "Soort", width: 116 },
  { label: "Status" },
  { label: "Zoekwoorden", width: 112, numeric: true },
  { label: "Pagina’s", width: 210 },
  { label: "Wijzigingen", width: 104, numeric: true },
  { label: "Kosten", width: 96, numeric: true },
  { label: "Openen", width: 36, srOnly: true },
]

const td = "px-2 py-3 align-middle"

/** Adres van één controle. */
export function runHref(customerId: string, runId: string) {
  return `${customerHref("monitoringRuns", customerId)}/${encodeURIComponent(runId)}`
}

/** Kop in de stijl van het Overzicht: kruimelpad, titel en een regel uitleg. */
export function RunsHeader({
  customerId,
  customerName,
  title,
  subtitle,
  children,
}: {
  customerId: string
  customerName: string
  title: string
  subtitle: React.ReactNode
  children?: React.ReactNode
}) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
      <div className="min-w-0 max-w-3xl space-y-1">
        <p className="text-[13px] text-muted-foreground">
          <Link href={customerHref("monitoring", customerId)} className="underline-offset-2 hover:underline">
            Monitoring
          </Link>{" "}
          <span aria-hidden="true">/</span> {customerName}
        </p>
        <h1 className="text-2xl font-bold tracking-tight break-words sm:text-[28px]">{title}</h1>
        <div className="text-[13px] text-muted-foreground">{subtitle}</div>
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </header>
  )
}

function RunsSkeleton() {
  return (
    <div className="flex flex-col gap-3 rounded-xl border bg-card px-6 py-5" aria-busy="true" aria-label="Controles laden">
      <Skeleton className="h-8 w-full" />
      {Array.from({ length: 5 }, (_, index) => (
        <Skeleton key={index} className="h-9 w-full opacity-70" />
      ))}
    </div>
  )
}

/** "20" of "19 van 20" als niet elke top 10 is opgehaald. */
function keywordCount(run: RunListItem) {
  const { serps, keywords } = run.stats
  // Tijdens de run, of als de run vóór de top 10 al mislukte, is er nog niets te vergelijken.
  if (serps === keywords || isRunning(run.status) || (run.status === "failed" && serps === 0)) {
    return formatInt(keywords)
  }
  return `${formatInt(serps)} van ${formatInt(keywords)}`
}

function pagesCell(run: RunListItem) {
  const { pages_ok, pages_blocked } = run.stats
  if (pages_ok === 0 && pages_blocked === 0) return <span className="text-muted-foreground">—</span>
  return (
    <span>
      {formatInt(pages_ok)} opgehaald
      {pages_blocked > 0 && (
        <span className="text-muted-foreground"> · {formatInt(pages_blocked)} niet op te halen</span>
      )}
    </span>
  )
}

/**
 * Monitoring › Controles: alle controles (runs) van één klant, de nieuwste eerst. Een klik op een
 * rij opent de controle met de top 10 per zoekwoord. Zolang er een controle loopt, ververst de
 * lijst zich elke 10 seconden.
 */
export function RunsView({ customerId, customerName }: RunsViewProps) {
  const router = useRouter()
  const [runs, setRuns] = useState<RunListItem[] | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let ignore = false
    fetchRuns(customerId)
      .then((next) => {
        if (ignore) return
        setRuns(next.runs)
        setLoadError(null)
      })
      .catch((err: unknown) => {
        if (!ignore) setLoadError(errorMessage(err))
      })
    return () => {
      ignore = true
    }
  }, [customerId, attempt])

  const anyRunning = runs?.some((run) => isRunning(run.status)) ?? false
  const refresh = useCallback(async () => {
    setRuns((await fetchRuns(customerId)).runs)
  }, [customerId])
  const { failing } = usePolling(refresh, anyRunning, POLL_INTERVAL_MS)

  const overviewButton = (
    <Button asChild variant="outline">
      <Link href={customerHref("monitoring", customerId)}>
        <Binoculars aria-hidden="true" />
        Naar het overzicht
      </Link>
    </Button>
  )

  function body() {
    if (loadError && !runs) {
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
          De controles konden niet worden opgehaald: {loadError}
        </Notice>
      )
    }
    if (!runs) return <RunsSkeleton />
    if (runs.length === 0) {
      return (
        <section className="flex flex-col items-center gap-3 rounded-xl border border-dashed bg-card px-6 py-10 text-center">
          <span className="flex size-10 items-center justify-center rounded-full bg-muted">
            <History className="size-5 text-muted-foreground" aria-hidden="true" />
          </span>
          <h2 className="text-base font-semibold">Nog geen controles</h2>
          <p className="max-w-xl text-[13px] text-muted-foreground">
            Hier komt elke controle van de top 10 te staan, automatisch of met “Nu controleren”. Zet de monitoring aan
            en kies zoekwoorden op het overzicht.
          </p>
          <div className="mt-1">{overviewButton}</div>
        </section>
      )
    }
    return (
      <section aria-label="Controles" className="flex flex-col gap-4 rounded-xl border bg-card px-6 py-5">
        <PollingFailedNotice failing={failing} />
        <div className="overflow-x-auto">
          <table className="w-full min-w-[900px] table-fixed text-[13px]">
            <colgroup>
              {COLUMNS.map((column) => (
                <col key={column.label} style={column.width ? { width: column.width } : undefined} />
              ))}
            </colgroup>
            <thead>
              <tr>
                {COLUMNS.map((column) => (
                  <th
                    key={column.label}
                    scope="col"
                    className={cn(
                      "bg-muted p-2 text-left text-xs font-semibold text-muted-foreground first:rounded-l-md last:rounded-r-md",
                      column.numeric && "text-right"
                    )}
                  >
                    {column.srOnly ? <span className="sr-only">{column.label}</span> : column.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => {
                const href = runHref(customerId, run.id)
                const moment = formatDateTime(run.started_at) ?? "—"
                return (
                  <tr
                    key={run.id}
                    onClick={() => router.push(href)}
                    className="cursor-pointer border-b transition-colors last:border-b-0 hover:bg-muted/50"
                  >
                    <td className={cn(td, "whitespace-nowrap tabular-nums")}>
                      {/* De link maakt de rij met het toetsenbord bereikbaar; klikken kan op de hele rij. */}
                      <Link
                        href={href}
                        onClick={(event) => event.stopPropagation()}
                        className="font-medium underline-offset-2 hover:underline"
                      >
                        {moment}
                      </Link>
                    </td>
                    <td className={td}>{TRIGGER_LABELS[run.trigger]}</td>
                    <td className={cn(td, "max-w-0")}>
                      <span className="flex flex-wrap items-center gap-1.5">
                        <RunStatusBadge status={run.status} />
                        {run.is_baseline && <BaselineBadge />}
                      </span>
                      {run.status === "failed" && run.error && (
                        <span className="mt-1 block truncate text-xs text-red-700 dark:text-red-300" title={run.error}>
                          {run.error}
                        </span>
                      )}
                    </td>
                    <td className={cn(td, "text-right tabular-nums")}>{keywordCount(run)}</td>
                    <td className={cn(td, "tabular-nums")}>{pagesCell(run)}</td>
                    <td className={cn(td, "text-right tabular-nums")}>
                      {run.status === "done" ? formatInt(run.stats.changes) : "—"}
                    </td>
                    <td className={cn(td, "text-right tabular-nums")}>{formatCost(run.stats.serp_cost_usd)}</td>
                    <td className={cn(td, "text-right")}>
                      <ChevronRight className="ml-auto size-4 text-muted-foreground" aria-hidden="true" />
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </section>
    )
  }

  return (
    <div className="space-y-6">
      <RunsHeader
        customerId={customerId}
        customerName={customerName}
        title="Controles"
        subtitle="Elke controle van de top 10, de nieuwste eerst. Open een controle voor de top 10 per zoekwoord en wat er veranderde."
      >
        {overviewButton}
      </RunsHeader>
      {body()}
    </div>
  )
}
