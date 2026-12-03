import { Pill, type Tone } from "@/components/livegang/shared"
import { SENTIMENT_LABELS, type AiSentiment } from "@/lib/ai-visibility"

const TONES: Record<AiSentiment, Tone> = { positief: "green", neutraal: "muted", negatief: "red" }

/** Badge Positief / Neutraal / Negatief; zonder sentiment "—". */
export function SentimentBadge({ sentiment }: { sentiment: AiSentiment | null | undefined }) {
  if (!sentiment) return <span className="text-muted-foreground">—</span>
  return <Pill tone={TONES[sentiment]}>{SENTIMENT_LABELS[sentiment]}</Pill>
}

/** Badge Ja / Nee; onbekend "—". */
export function YesNoBadge({ value, title }: { value: boolean | null | undefined; title?: string }) {
  if (value == null) {
    return (
      <span className="text-muted-foreground" title={title ?? "Onbekend"}>
        —<span className="sr-only">{title ?? "Onbekend"}</span>
      </span>
    )
  }
  return (
    <span title={title}>
      <Pill tone={value ? "green" : "muted"}>{value ? "Ja" : "Nee"}</Pill>
    </span>
  )
}
