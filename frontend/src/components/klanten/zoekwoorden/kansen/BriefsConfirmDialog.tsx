"use client"

import { useState } from "react"
import Link from "next/link"
import { CircleAlert, Info, Loader2, Play } from "lucide-react"

import { formatInt, formatUsd, shortUrl } from "@/components/klanten/analyses/result-parts"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  ALL_MODULES,
  CompetitorAnalysisError,
  analysesHref,
  startAnalysis,
  type AnalysisDetail,
} from "@/lib/competitor-analysis"
import type { BriefEstimate, Opportunity } from "@/lib/keyword-opportunities"

/** Wat de dialoog van een zoekwoord nodig heeft; een `Opportunity` past hier ook in. */
export type BriefTarget = Pick<Opportunity, "key" | "keyword" | "url">

/** Land van de analyse; de kansen komen uit Ahrefs NL. */
const COUNTRY = "nl"

/** Standaardinstellingen van de analyse (zoals de backend ze zonder wizard invult). */
const TOP_N = 10

function ConfirmBody({
  customerId,
  targets,
  estimate,
  onCancel,
  onStarted,
}: {
  customerId: string
  targets: BriefTarget[]
  estimate: BriefEstimate | null
  onCancel: () => void
  onStarted: (analysis: AnalysisDetail) => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [conflict, setConflict] = useState(false)
  const count = targets.length

  async function confirm() {
    setBusy(true)
    setError(null)
    setConflict(false)
    try {
      const analysis = await startAnalysis(customerId, {
        keywords: targets.map((item) => ({ keyword: item.keyword, target_url: item.url })),
        country: COUNTRY,
        top_n: TOP_N,
        exclude_aggregators: true,
        modules: [...ALL_MODULES],
        auto_brief: true,
      })
      onStarted(analysis)
    } catch (err) {
      if (err instanceof CompetitorAnalysisError && err.status === 409) {
        setConflict(true)
      } else {
        setError(err instanceof Error && err.message ? err.message : "Er ging iets mis.")
      }
      setBusy(false)
    }
  }

  return (
    <div className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{count === 1 ? "Brief maken" : `${count} briefs maken`}</DialogTitle>
        <DialogDescription>
          Eerst loopt er een concurrentieanalyse op {count === 1 ? "dit zoekwoord" : "deze zoekwoorden"} (top{" "}
          {TOP_N} van Google). Zodra die klaar is, starten de content briefs automatisch.
        </DialogDescription>
      </DialogHeader>

      <ul className="max-h-64 divide-y overflow-y-auto rounded-md border text-[13px]">
        {targets.map((item) => (
          <li key={item.key} className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5 px-3 py-2">
            <span className="min-w-0 font-semibold break-words">{item.keyword}</span>
            <span className="min-w-0 truncate text-xs text-muted-foreground" title={item.url ?? undefined}>
              {item.url ? `bestaande pagina: ${shortUrl(item.url)}` : "nieuwe pagina"}
            </span>
          </li>
        ))}
      </ul>

      {estimate && (
        <p className="text-sm">
          Schatting: ± {formatInt(estimate.ahrefs_units_per_keyword * count)} Ahrefs-units en ±{" "}
          {formatUsd(estimate.claude_usd_per_keyword * count)} aan Claude.
        </p>
      )}

      <p className="flex items-start gap-2 rounded-md border px-3 py-2 text-[13px] text-muted-foreground">
        <Info className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
        <span className="min-w-0">
          Per klant kan er één concurrentieanalyse tegelijk lopen. De briefs verschijnen daarna onder Content briefs.
        </span>
      </p>

      {conflict && (
        <p
          role="alert"
          className="flex flex-wrap items-start gap-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-500/50 dark:bg-amber-900/20 dark:text-amber-200"
        >
          <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span className="min-w-0 flex-1">
            Er loopt al een concurrentieanalyse voor deze klant. Wacht tot die klaar is en probeer het daarna opnieuw.{" "}
            <Link href={analysesHref(customerId)} className="font-medium underline underline-offset-2">
              Naar de analyses
            </Link>
          </span>
        </p>
      )}
      {error && (
        <p
          role="alert"
          className="flex items-start gap-2 rounded-md border border-red-300 px-3 py-2 text-sm text-red-700 dark:text-red-300"
        >
          <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span className="min-w-0">{error}</span>
        </p>
      )}

      <DialogFooter>
        <Button type="button" variant="outline" onClick={onCancel} disabled={busy}>
          Annuleren
        </Button>
        <Button type="button" onClick={() => void confirm()} disabled={busy || count === 0}>
          {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Play aria-hidden="true" />}
          Analyse starten
        </Button>
      </DialogFooter>
    </div>
  )
}

/**
 * Bevestiging voor "Briefs maken (n)" en "Brief maken" per rij: de gekozen zoekwoorden, de
 * schatting en de melding dat er één analyse tegelijk kan lopen. Start een concurrentieanalyse
 * met `auto_brief`, zodat de briefs na afloop vanzelf starten.
 */
export function BriefsConfirmDialog({
  customerId,
  targets,
  estimate,
  onClose,
  onStarted,
}: {
  customerId: string
  /** De zoekwoorden voor de analyse; null = venster dicht. */
  targets: BriefTarget[] | null
  estimate: BriefEstimate | null
  onClose: () => void
  onStarted: (analysis: AnalysisDetail, count: number) => void
}) {
  const open = targets !== null
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent>
        {targets && (
          <ConfirmBody
            customerId={customerId}
            targets={targets}
            estimate={estimate}
            onCancel={onClose}
            onStarted={(analysis) => {
              onStarted(analysis, targets.length)
              onClose()
            }}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}
