"use client"

import { Check } from "lucide-react"
import { Fragment } from "react"

import { Dot, HollowDot } from "@/components/livegang/scan/ui"
import { isIssueItem, type ChangeItem } from "@/lib/site-changes"
import { cn } from "@/lib/utils"

type StepState = "done" | "active" | "todo" | "warn"
type Step = { label: string; state: StepState }

/**
 * Stappen van een voorstel: Beoordelen → Doorvoeren in WordPress → Live gecontroleerd. Bij een
 * concept heet de tweede stap "Concept in WordPress"; als de tekst niet automatisch te controleren
 * is, valt de derde stap weg. null bij actiepunten (die hebben geen stappenlijn).
 */
export function proposalSteps(item: ChangeItem, checking: boolean): Step[] | null {
  if (isIssueItem(item)) return null
  const live = (state: StepState, label = "Live gecontroleerd"): Step[] => (item.checkable ? [{ label, state }] : [])

  if (item.status === "open" || item.status === "afgewezen") {
    return [
      { label: "Beoordelen", state: "active" },
      { label: "Doorvoeren in WordPress", state: "todo" },
      ...live("todo"),
    ]
  }
  if (item.status === "doorgevoerd") {
    return [
      { label: "Beoordelen", state: "done" },
      { label: "Doorvoeren in WordPress", state: "done" },
      ...(item.verified === true ? live("done") : []),
    ]
  }
  // goedgekeurd
  if (item.applied?.concept) {
    return [
      { label: "Beoordelen", state: "done" },
      { label: "Concept in WordPress", state: "active" },
      ...live("todo"),
    ]
  }
  if (checking && item.checkable) {
    return [
      { label: "Beoordelen", state: "done" },
      { label: "Doorvoeren in WordPress", state: "done" },
      { label: "Controleren…", state: "active" },
    ]
  }
  if (item.verified === false) {
    return [
      { label: "Beoordelen", state: "done" },
      { label: "Doorvoeren in WordPress", state: "done" },
      { label: "Nog niet live", state: "warn" },
    ]
  }
  return [
    { label: "Beoordelen", state: "done" },
    { label: "Doorvoeren in WordPress", state: "active" },
    ...live("todo"),
  ]
}

function StepMark({ state }: { state: StepState }) {
  if (state === "done") return <Check className="size-3.5 shrink-0 text-[#0ca30c]" aria-hidden="true" />
  if (state === "warn") return <Dot tone="amber" />
  if (state === "active") return <span aria-hidden="true" className="inline-block size-2 shrink-0 rounded-full bg-foreground" />
  return <HollowDot />
}

const STATE_TEXT: Record<StepState, string> = {
  done: "afgerond",
  active: "huidige stap",
  todo: "nog niet",
  warn: "let op",
}

/** De stappenlijn rechts in de kop van een voorstel. */
export function StepLine({ item, checking = false, className }: { item: ChangeItem; checking?: boolean; className?: string }) {
  const steps = proposalSteps(item, checking)
  if (!steps) return null
  return (
    <ol
      aria-label="Stappen"
      className={cn("flex flex-wrap items-center gap-x-2 gap-y-1 text-xs whitespace-nowrap", className)}
    >
      {steps.map((step, index) => (
        <Fragment key={step.label}>
          {index > 0 && (
            <li aria-hidden="true" className="text-muted-foreground/60">
              —
            </li>
          )}
          <li
            className={cn(
              "inline-flex items-center gap-1.5",
              step.state === "done" && "text-muted-foreground",
              step.state === "todo" && "text-muted-foreground/70",
              (step.state === "active" || step.state === "warn") && "font-medium text-foreground"
            )}
          >
            <StepMark state={step.state} />
            {step.label}
            <span className="sr-only"> ({STATE_TEXT[step.state]})</span>
          </li>
        </Fragment>
      ))}
    </ol>
  )
}
