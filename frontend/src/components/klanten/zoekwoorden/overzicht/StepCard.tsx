import Link from "next/link"
import { ArrowRight, Check, FileSearch, Loader2 } from "lucide-react"

import { formatShortDate } from "@/components/klanten/analyses/result-parts"
import { Pill } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { STEP_INFO, stepHref, type Step, type StepKey } from "@/lib/keyword-steps"
import { cn } from "@/lib/utils"

const countFormat = new Intl.NumberFormat("nl-NL")

/** Het getal bij een stap in woorden; alleen bij de stappen die er een meesturen. */
function countLine(key: StepKey, count: number | null) {
  if (count === null) return null
  const n = countFormat.format(count)
  switch (key) {
    case "profile":
      return count === 1 ? "1 dienst" : `${n} diensten`
    case "monitoring":
      return count === 1 ? "1 zoekwoord gekozen" : `${n} zoekwoorden gekozen`
    case "detail":
      return count === 1 ? "1 zoekwoord uitgewerkt" : `${n} zoekwoorden uitgewerkt`
    default:
      return null
  }
}

/** De stand als pil: gedaan (met datum), bezig, nog niet gedaan, mislukt of "Eerst: …". */
function StatePill({ step }: { step: Step }) {
  switch (step.state) {
    case "done": {
      const date = formatShortDate(step.completed_at)
      return (
        <Pill tone="green">
          <Check className="size-3" aria-hidden="true" />
          {date ? `Gedaan op ${date}` : "Gedaan"}
        </Pill>
      )
    }
    case "running":
      return (
        <Pill tone="blue">
          <Loader2 className="size-3 animate-spin" aria-hidden="true" />
          Bezig
        </Pill>
      )
    case "failed":
      return <Pill tone="red">Mislukt</Pill>
    case "blocked":
      return (
        <Pill tone="amber">
          {step.blocked_by ? `Eerst: ${STEP_INFO[step.blocked_by]?.title ?? "vorige stap"}` : "Kan nog niet"}
        </Pill>
      )
    default:
      return <Pill tone="muted">Nog niet gedaan</Pill>
  }
}

/**
 * Eén kaart op Zoekwoorden › overzicht: nummer, titel, waarom de stap hier staat, de stand en
 * een knop naar het scherm. De kaart start zelf niets; hij linkt alleen.
 */
export function StepCard({
  step,
  number,
  isNext,
  customerId,
}: {
  step: Step
  /** Plek in de volgorde; null bij een stap buiten de volgorde (Zoekwoorddetail). */
  number: number | null
  isNext: boolean
  customerId: string
}) {
  const info = STEP_INFO[step.key]
  const titleId = `stap-${step.key}-titel`
  const extra = [step.detail, countLine(step.key, step.count)].filter(Boolean).join(" · ")

  return (
    <section
      aria-labelledby={titleId}
      className={cn(
        "flex flex-col gap-4 rounded-xl border bg-card px-5 py-4 sm:flex-row sm:items-center",
        isNext && "border-primary ring-1 ring-primary"
      )}
    >
      <div className="flex min-w-0 flex-1 gap-3.5">
        <span
          aria-hidden="true"
          className={cn(
            "flex size-8 shrink-0 items-center justify-center rounded-full text-sm font-semibold",
            isNext
              ? "bg-primary text-primary-foreground"
              : step.state === "done"
                ? "bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300"
                : "bg-muted text-muted-foreground"
          )}
        >
          {number ?? <FileSearch className="size-4" />}
        </span>
        <div className="min-w-0 flex-1 space-y-1.5">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <h3 id={titleId} className="text-[15px] font-semibold break-words">
              {number !== null && <span className="sr-only">Stap {number}: </span>}
              {info.title}
            </h3>
            {info.label && <Pill tone="muted">{info.label}</Pill>}
            {isNext && <Pill tone="blue">Volgende stap</Pill>}
          </div>
          <p className="text-[13px] text-muted-foreground">{info.why}</p>
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <StatePill step={step} />
            {extra && <span className="text-xs text-muted-foreground">{extra}</span>}
          </div>
        </div>
      </div>
      <div className="flex shrink-0 justify-end">
        {isNext ? (
          <Button asChild className="w-full font-semibold sm:w-auto">
            <Link href={stepHref(step.key, customerId)} aria-label={`${info.title} openen`}>
              Openen
              <ArrowRight aria-hidden="true" />
            </Link>
          </Button>
        ) : (
          <Button asChild variant="outline" size="sm" className="w-full font-semibold sm:w-auto">
            <Link href={stepHref(step.key, customerId)} aria-label={`${info.title} openen`}>
              Openen
            </Link>
          </Button>
        )}
      </div>
    </section>
  )
}
