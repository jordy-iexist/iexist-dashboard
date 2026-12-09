import Link from "next/link"
import { ArrowRight } from "lucide-react"

import { Button } from "@/components/ui/button"
import { PHASE_INFO, stepExtra, type NextStep } from "@/lib/werkwijze"

/**
 * Bovenaan Werkwijze: wat nu aan de beurt is (fase, plek in de fase, titel en waarom), met een knop
 * naar het scherm.
 */
export function NextStepCard({ next, customerId }: { next: NextStep; customerId: string }) {
  const phase = PHASE_INFO[next.phase.key]
  const extra = stepExtra(next.step)

  return (
    <section
      aria-labelledby="volgende-stap-titel"
      className="flex flex-wrap items-center justify-between gap-x-6 gap-y-4 rounded-xl border bg-card px-6 py-5"
    >
      <div className="min-w-0 flex-1 basis-72 space-y-1">
        <p className="text-xs text-muted-foreground">
          Nu aan de beurt <span aria-hidden="true">·</span> Fase {phase.number} {phase.title}, stap{" "}
          {next.position} van {next.of}
        </p>
        <h2 id="volgende-stap-titel" className="text-lg font-semibold tracking-tight break-words">
          {next.info.action}
        </h2>
        <p className="text-[13px] text-muted-foreground">{next.info.why}</p>
        {extra && <p className="text-xs text-muted-foreground">{extra}</p>}
      </div>
      <Button asChild className="shrink-0 font-semibold">
        <Link href={next.info.href(customerId)} aria-label={`${next.info.title} openen`}>
          Openen
          <ArrowRight aria-hidden="true" />
        </Link>
      </Button>
    </section>
  )
}
