"use client"

import Link from "next/link"
import { ArrowRight } from "lucide-react"

import { formatShortDate } from "@/components/klanten/analyses/result-parts"
import { runHref } from "@/components/klanten/monitoring/RunsView"
import { formatCount } from "@/components/klanten/zoekwoorden/CompetitorKpis"
import { type OverlapBasis, SAMPLE_MIN_SHARED } from "@/lib/keyword-competitors"

/**
 * De zin over de basis: welke domeinen, op hoeveel zoekwoorden en waar die vandaan komen.
 * `toppedUp`: de steekproef was klein en de backend vulde aan met domeinen op minder dan
 * `SAMPLE_MIN_SHARED` zoekwoorden; dan klopt "minstens 2" niet en noemen we de vaakst voorkomende.
 */
function basisSentence(basis: OverlapBasis, trackedSample: number, monitorRunAt: string | null, toppedUp: boolean) {
  const count = formatCount(trackedSample)
  const keywords =
    basis === "monitor" ? `${count} zoekwoorden uit Monitoring` : `${count} gevolgde zoekwoorden uit ProRankTracker`
  const domains = toppedUp
    ? `De vaakst voorkomende domeinen in de top 10 van Google op ${keywords}`
    : `Domeinen die op minstens ${SAMPLE_MIN_SHARED} van de ${keywords} in de top 10 van Google staan`
  const runDate = basis === "monitor" ? formatShortDate(monitorRunAt) : null
  return `${domains}${runDate ? ` · controle van ${runDate}` : ""}`
}

/**
 * Regel "Basis" boven de tabel met concurrenten: op welke zoekwoorden Gedeeld en Overlap
 * gebaseerd zijn. Alleen bij basis "monitor" en "tracked"; bij "monitor" met een link naar de
 * controle in Monitoring, waar de top 10 per zoekwoord staat.
 */
export function CompetitorBasis({
  customerId,
  basis,
  trackedSample,
  monitorRunAt,
  monitorRunId,
  toppedUp = false,
}: {
  customerId: string
  basis: OverlapBasis
  trackedSample: number
  monitorRunAt: string | null
  monitorRunId: string | null
  /** Er staan gevonden domeinen op minder dan `SAMPLE_MIN_SHARED` zoekwoorden in de tabel. */
  toppedUp?: boolean
}) {
  if (basis !== "monitor" && basis !== "tracked") return null

  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 rounded-[10px] border px-4 py-3 text-[13px]">
      <p className="min-w-0 flex-1">
        <span className="font-semibold">Basis</span>
        <span className="text-muted-foreground"> · {basisSentence(basis, trackedSample, monitorRunAt, toppedUp)}</span>
      </p>
      {basis === "monitor" && monitorRunId && (
        <Link
          href={runHref(customerId, monitorRunId)}
          className="inline-flex shrink-0 items-center gap-1 text-[13px] font-medium underline-offset-2 hover:underline"
        >
          Bekijk de top 10 per zoekwoord
          <ArrowRight className="size-3 text-muted-foreground" aria-hidden="true" />
        </Link>
      )}
    </div>
  )
}
