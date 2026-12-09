"use client"

import { useState } from "react"
import Link from "next/link"
import { ArrowRight, ChevronDown } from "lucide-react"

import { formatShortDate } from "@/components/klanten/analyses/result-parts"
import { runHref } from "@/components/klanten/monitoring/RunsView"
import { formatCount } from "@/components/klanten/zoekwoorden/CompetitorKpis"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import type { OverlapBasis, SampleKeyword } from "@/lib/keyword-competitors"

/**
 * Positie van de klant op een zoekwoord uit de steekproef: "#3", of zonder positie
 * "niet in de top 10" (Monitoring kent alleen de top 10) of "geen positie" (ProRankTracker).
 */
export function customerPositionLabel(position: number | null | undefined, basis: OverlapBasis) {
  if (position != null) return `#${position}`
  return basis === "monitor" ? "niet in de top 10" : "geen positie"
}

/** De zin over de basis: hoeveel zoekwoorden en waar ze vandaan komen. */
function basisSentence(basis: OverlapBasis, trackedSample: number, monitorRunAt: string | null) {
  const count = formatCount(trackedSample)
  if (basis === "monitor") {
    const runDate = formatShortDate(monitorRunAt)
    return `Gebaseerd op de top 10 in Google op ${count} zoekwoorden uit Monitoring${runDate ? ` · controle van ${runDate}` : ""}`
  }
  return `Gebaseerd op de top 10 in Google op ${count} gevolgde zoekwoorden uit ProRankTracker`
}

/**
 * Blok "Basis" boven de tabel met concurrenten: op welke zoekwoorden Gedeeld en Overlap
 * gebaseerd zijn. Alleen bij basis "monitor" en "tracked"; uitklapbaar naar de zoekwoorden met de
 * positie van de klant, en bij "monitor" een link naar de controle met de top 10 per zoekwoord.
 */
export function CompetitorBasis({
  customerId,
  basis,
  trackedSample,
  monitorRunAt,
  monitorRunId,
  sampleKeywords,
}: {
  customerId: string
  basis: OverlapBasis
  trackedSample: number
  monitorRunAt: string | null
  monitorRunId: string | null
  sampleKeywords: SampleKeyword[]
}) {
  const [open, setOpen] = useState(false)

  if (basis !== "monitor" && basis !== "tracked") return null

  const sentence = basisSentence(basis, trackedSample, monitorRunAt)
  const runLink =
    basis === "monitor" && monitorRunId ? (
      <Link
        href={runHref(customerId, monitorRunId)}
        className="inline-flex shrink-0 items-center gap-1 text-[13px] font-medium underline-offset-2 hover:underline"
      >
        Bekijk de top 10 per zoekwoord
        <ArrowRight className="size-3 text-muted-foreground" aria-hidden="true" />
      </Link>
    ) : null

  // Zonder lijst (bijv. een momentopname van vóór deze velden) alleen de zin, niets om uit te klappen.
  if (sampleKeywords.length === 0) {
    return (
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 rounded-[10px] border px-4 py-3 text-[13px]">
        <p className="min-w-0 flex-1">
          <span className="font-semibold">Basis</span>
          <span className="text-muted-foreground"> · {sentence}</span>
        </p>
        {runLink}
      </div>
    )
  }

  return (
    <Collapsible open={open} onOpenChange={setOpen} className="rounded-[10px] border">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 px-4 py-3">
        <CollapsibleTrigger className="group flex min-w-0 flex-1 basis-72 cursor-pointer items-start gap-2 rounded-md text-left text-[13px] outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50">
          <ChevronDown
            className="mt-0.5 size-4 shrink-0 text-muted-foreground transition-transform group-data-[state=closed]:-rotate-90"
            aria-hidden="true"
          />
          <span className="min-w-0">
            <span className="font-semibold">Basis</span>
            <span className="text-muted-foreground"> · {sentence}</span>
            <span className="text-muted-foreground underline-offset-2 group-hover:underline">
              {" "}
              · {open ? "zoekwoorden verbergen" : "zoekwoorden tonen"}
            </span>
          </span>
        </CollapsibleTrigger>
        {runLink}
      </div>
      <CollapsibleContent>
        <div className="border-t px-4 pt-3 pb-4">
          <h3 className="mb-2 text-xs font-semibold text-muted-foreground">Zoekwoorden en de positie van de klant</h3>
          <ul className="grid gap-x-6 gap-y-1 text-[13px] sm:grid-cols-2 lg:grid-cols-3">
            {sampleKeywords.map((item) => (
              <li key={item.keyword} className="flex min-w-0 items-baseline justify-between gap-3 border-b border-dashed py-1">
                <span className="min-w-0 truncate" title={item.keyword}>
                  {item.keyword}
                </span>
                <span
                  className={
                    item.customer_position == null
                      ? "shrink-0 text-xs text-muted-foreground"
                      : "shrink-0 font-semibold tabular-nums"
                  }
                >
                  {customerPositionLabel(item.customer_position, basis)}
                </span>
              </li>
            ))}
          </ul>
        </div>
      </CollapsibleContent>
    </Collapsible>
  )
}
