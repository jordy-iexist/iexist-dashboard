"use client"

import { useEffect, useState } from "react"
import Link from "next/link"
import { ArrowRight } from "lucide-react"

import { Button } from "@/components/ui/button"
import { customerHref } from "@/lib/active-customer"
import { PHASE_INFO, fetchWerkwijze, knownPhases, resolveNext, type WorkflowOverview } from "@/lib/werkwijze"
import { cn } from "@/lib/utils"

/** Kleur van het streepje per fase: gedaan groen, huidig in de primaire kleur, doorlopend lichtblauw. */
const DOT_CLASS = {
  done: "bg-green-500",
  current: "bg-primary",
  ongoing: "bg-blue-200 dark:bg-blue-900/60",
  todo: "bg-muted-foreground/25",
} as const

/**
 * Balk "Volgende stap" op het klantdashboard: fase, de stap die nu aan de beurt is, de 6 fases
 * als streepjes en een knop naar het scherm. Zonder volgende stap of bij een fout toont hij niets.
 */
export function NextStepBanner({ customerId }: { customerId: string }) {
  const [data, setData] = useState<WorkflowOverview | null>(null)

  useEffect(() => {
    let ignore = false
    fetchWerkwijze(customerId)
      .then((next) => {
        if (!ignore) setData(next)
      })
      .catch(() => {
        // Geen balk bij een fout: het dashboard werkt ook zonder.
      })
    return () => {
      ignore = true
    }
  }, [customerId])

  const next = data ? resolveNext(data) : null
  if (!data || !next) return null

  const phase = PHASE_INFO[next.phase.key]
  const phases = knownPhases(data)

  return (
    <section
      aria-label="Volgende stap"
      className="flex flex-wrap items-center gap-x-6 gap-y-3 rounded-xl border border-primary/30 bg-primary/5 px-5 py-3.5"
    >
      <div className="flex min-w-0 flex-1 basis-72 items-center gap-3">
        <span
          aria-hidden="true"
          className="flex size-7 shrink-0 items-center justify-center rounded-full bg-primary text-xs font-semibold text-primary-foreground"
        >
          {phase.number}
        </span>
        <div className="min-w-0">
          <p className="text-sm font-semibold break-words">
            Fase {phase.number} {phase.title} <span aria-hidden="true">·</span> Volgende stap: {next.info.action}
          </p>
          <p className="text-xs text-muted-foreground">
            {next.phase.done_count} van {next.phase.total} stappen in deze fase gedaan.
          </p>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
        <ol className="flex items-center gap-1" aria-label="Fases">
          {phases.map((item) => (
            <li
              key={item.key}
              title={`${PHASE_INFO[item.key].title}`}
              className={cn("h-1.5 w-5 rounded-full", DOT_CLASS[item.state])}
            >
              <span className="sr-only">
                {PHASE_INFO[item.key].title}:{" "}
                {item.state === "done" ? "gedaan" : item.state === "current" ? "nu bezig" : item.state === "ongoing" ? "loopt door" : "nog niet"}
              </span>
            </li>
          ))}
        </ol>
        <Link
          href={customerHref("werkwijze", customerId)}
          className="text-[13px] font-medium text-primary underline-offset-4 hover:underline"
        >
          Werkwijze bekijken
        </Link>
        <Button asChild size="sm" className="font-semibold">
          <Link href={next.info.href(customerId)}>
            Open {next.info.title}
            <ArrowRight aria-hidden="true" />
          </Link>
        </Button>
      </div>
    </section>
  )
}
