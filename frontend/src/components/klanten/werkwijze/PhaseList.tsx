"use client"

import { useState } from "react"
import Link from "next/link"
import { ArrowRight, Check, ChevronDown, Circle, Loader2 } from "lucide-react"

import { formatShortDate } from "@/components/klanten/analyses/result-parts"
import { LooseRow } from "@/components/klanten/werkwijze/LooseRow"
import {
  PHASE_INFO,
  blockedLabel,
  phaseSteps,
  stepExtra,
  stepInfo,
  type PhaseKey,
  type StepInfo,
  type WorkflowPhase,
  type WorkflowStep,
} from "@/lib/werkwijze"
import { cn } from "@/lib/utils"

/** Stand van een fase voor schermlezers (het pictogram zelf is verborgen). */
const PHASE_STATE_LABEL: Record<WorkflowPhase["state"], string> = {
  done: "gedaan",
  current: "nu aan de beurt",
  ongoing: "loopt door",
  todo: "nog niet",
}

/** "3 van 6 gedaan"; een doorlopende fase "loopt door". */
function phaseProgress(phase: WorkflowPhase) {
  return phase.state === "ongoing" ? "loopt door" : `${phase.done_count} van ${phase.total} gedaan`
}

/** De stand van een stap als één grijze regel, bijv. "2 dec · 142 zoekwoorden" of "Eerst: Monitoring". */
export function stepStatusText(step: WorkflowStep, info: StepInfo): string {
  const extra = stepExtra(step)
  // Zonder opgeslagen stand (Search Console, Analytics) is er niets af te vinken.
  if (info.noStatus) return ["wanneer je wilt", extra].filter(Boolean).join(" · ")
  switch (step.state) {
    case "done":
      return [formatShortDate(step.completed_at) ?? "gedaan", extra].filter(Boolean).join(" · ")
    case "blocked":
      return blockedLabel(step)
    case "running":
      return "bezig"
    case "failed":
      return "mislukt"
    default:
      if (step.optional) return "optioneel"
      return extra || "nog niet gedaan"
  }
}

/** Pictogram van een fase: vinkje als gedaan, gevuld rondje als huidige fase, anders een leeg rondje. */
function PhaseIcon({ state }: { state: WorkflowPhase["state"] }) {
  return (
    <span className="flex size-4 shrink-0 items-center justify-center" aria-hidden="true">
      {state === "done" ? (
        <Check className="size-4 text-muted-foreground" />
      ) : state === "current" ? (
        <span className="size-2.5 rounded-full bg-primary" />
      ) : (
        <Circle className="size-3.5 text-muted-foreground/60" />
      )}
    </span>
  )
}

/** Pictogram van een stap, met de betekenis als tekst voor schermlezers. */
function StepIcon({ step, info, isNext }: { step: WorkflowStep; info: StepInfo; isNext: boolean }) {
  const [icon, label] =
    step.state === "running"
      ? [<Loader2 key="icon" className="size-4 animate-spin text-muted-foreground" />, "bezig"]
      : isNext
        ? [<ArrowRight key="icon" className="size-4 text-primary" />, "volgende stap"]
        : step.state === "done" && !info.noStatus
          ? [<Check key="icon" className="size-4 text-muted-foreground" />, "gedaan"]
          : [<Circle key="icon" className="size-3.5 text-muted-foreground/60" />, "nog niet gedaan"]

  return (
    <span className="mt-px flex size-4 shrink-0 items-center justify-center">
      <span aria-hidden="true" className="flex">
        {icon}
      </span>
      <span className="sr-only">{label}: </span>
    </span>
  )
}

/** De stappen van een opengeklapte fase als regels: pictogram, titel, stand en bij de volgende stap "Openen". */
function StepRows({
  phase,
  customerId,
  nextStep,
}: {
  phase: WorkflowPhase
  customerId: string
  nextStep: string | null
}) {
  return (
    <ol className="space-y-1" aria-label={`Stappen van ${PHASE_INFO[phase.key].title}`}>
      {phaseSteps(phase).map((step) => {
        const info = stepInfo(step.key)!
        const isNext = step.key === nextStep
        return (
          <li key={step.key} className="flex items-start gap-3 py-1">
            <StepIcon step={step} info={info} isNext={isNext} />
            <div className="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-4 gap-y-0.5 text-[13px]">
              <Link
                href={info.href(customerId)}
                className={cn(
                  "break-words underline-offset-4 hover:underline sm:w-48 sm:shrink-0",
                  isNext ? "font-semibold" : "font-medium"
                )}
              >
                {info.title}
              </Link>
              <span
                className={cn(
                  "min-w-0 flex-1",
                  step.state === "failed" && !info.noStatus ? "text-destructive" : "text-muted-foreground"
                )}
              >
                {stepStatusText(step, info)}
              </span>
              {isNext && (
                <Link
                  href={info.href(customerId)}
                  aria-label={`${info.title} openen`}
                  className="inline-flex shrink-0 items-center gap-1 font-medium text-primary underline-offset-4 hover:underline"
                >
                  Openen
                  <ArrowRight className="size-3.5" aria-hidden="true" />
                </Link>
              )}
            </div>
          </li>
        )
      })}
    </ol>
  )
}

/**
 * De 6 fases als inklapbare regels in één kaart: pictogram, nummer en naam, ritme, voortgang en een
 * pijltje. Open staan de huidige fase en de fase uit het anker (`#onderzoek`); een klik klapt een
 * fase open of dicht. Opengeklapt staan de uitleg en de stappen als regels.
 */
export function PhaseList({
  phases,
  customerId,
  nextStep,
  hashPhase,
  detailStep,
}: {
  phases: WorkflowPhase[]
  customerId: string
  /** Sleutel van de volgende stap, voor de markering in de lijst. */
  nextStep: string | null
  /** Fase uit het anker van het adres bij het laden. */
  hashPhase: PhaseKey | null
  /** Zoekwoorddetail (losse stap uit Onderzoek), voor de rij "Los te gebruiken". */
  detailStep: WorkflowStep | null
}) {
  // Alleen wat de gebruiker zelf open- of dichtklapte; de rest volgt de huidige fase en het anker.
  const [toggled, setToggled] = useState<Partial<Record<PhaseKey, boolean>>>({})

  const isOpen = (phase: WorkflowPhase) =>
    toggled[phase.key] ?? (phase.state === "current" || phase.key === hashPhase)

  const toggle = (phase: WorkflowPhase) =>
    setToggled((current) => ({ ...current, [phase.key]: !isOpen(phase) }))

  return (
    <div className="divide-y overflow-hidden rounded-xl border bg-card">
      {phases.map((phase) => {
        const info = PHASE_INFO[phase.key]
        const open = isOpen(phase)
        const panelId = `fase-${phase.key}-stappen`
        return (
          <div key={phase.key} id={phase.key} className="scroll-mt-6">
            <h2>
              <button
                type="button"
                onClick={() => toggle(phase)}
                aria-expanded={open}
                aria-controls={panelId}
                className="flex w-full items-center gap-3 px-5 py-3.5 text-left transition-colors outline-none hover:bg-muted/40 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
              >
                <PhaseIcon state={phase.state} />
                <span className="min-w-0 flex-1">
                  <span className="block text-sm font-semibold">
                    <span className="mr-1.5 font-normal text-muted-foreground tabular-nums">{info.number}</span>
                    {info.title}
                    <span className="sr-only">, {PHASE_STATE_LABEL[phase.state]}</span>
                  </span>
                  <span className="block text-xs font-normal text-muted-foreground sm:hidden">{info.rhythm}</span>
                </span>
                <span className="hidden w-28 shrink-0 text-[13px] font-normal text-muted-foreground sm:block">
                  {info.rhythm}
                </span>
                <span className="shrink-0 text-right text-[13px] font-normal text-muted-foreground tabular-nums sm:w-28">
                  {phaseProgress(phase)}
                </span>
                <ChevronDown
                  className={cn("size-4 shrink-0 text-muted-foreground transition-transform", open && "rotate-180")}
                  aria-hidden="true"
                />
              </button>
            </h2>
            {open && (
              <div id={panelId} className="space-y-3 pr-5 pb-4 pl-12">
                <p className="text-[13px] text-muted-foreground">{info.intro}</p>
                <StepRows phase={phase} customerId={customerId} nextStep={nextStep} />
                {phase.key === "onderzoek" && <LooseRow customerId={customerId} detail={detailStep} />}
              </div>
            )}
          </div>
        )
      })}
    </div>
  )
}
