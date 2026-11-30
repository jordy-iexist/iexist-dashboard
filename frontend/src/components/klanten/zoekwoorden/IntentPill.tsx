import { Pill, type Tone } from "@/components/livegang/shared"
import { intentLabel } from "@/lib/keyword-content-gap"
import { RESEARCH_INTENT_LABELS, type ResearchIntent } from "@/lib/keyword-research"

type PillStyle = { tone: Tone; className?: string }

/** Kleur per label; Navigatie (Ahrefs) en Merk (onderzoek) krijgen een eigen accent. */
const INTENT_PILL: Record<string, PillStyle> = {
  Commercieel: { tone: "blue" },
  Informatief: { tone: "muted" },
  Lokaal: { tone: "green" },
  Navigatie: { tone: "muted", className: "bg-indigo-100 text-indigo-800 dark:bg-indigo-900/30 dark:text-indigo-300" },
  Merk: { tone: "muted", className: "bg-violet-100 text-violet-800 dark:bg-violet-900/30 dark:text-violet-300" },
}

/**
 * Badge met de zoekintentie, gedeeld door de schermen onder Zoekwoorden.
 *
 * - `intents`: de Ahrefs-namen van één zoekwoord (Content gap); één label volgens `intentLabel`.
 * - `intent`: één van de vier intenties van een groep uit het Zoekwoordonderzoek.
 *
 * Zonder label een grijs streepje.
 */
export function IntentPill(props: { intents: string[] } | { intent: ResearchIntent | null }) {
  const label = "intents" in props ? intentLabel(props.intents) : props.intent ? RESEARCH_INTENT_LABELS[props.intent] : null
  if (!label) return <span className="text-muted-foreground">—</span>
  const pill = INTENT_PILL[label] ?? { tone: "muted" }
  return (
    <Pill tone={pill.tone} className={pill.className}>
      {label}
    </Pill>
  )
}
