import { CardMessage, ResultCard } from "@/components/klanten/analyses/result-parts"
import type { KeywordDetailData } from "@/lib/keyword-detail"

/** Kaart "Advies (AI)": de adviesregels van Claude en daaronder de knop voor een content brief. */
export function AdviesCard({
  data,
  aiConfigured,
  action,
}: {
  data: KeywordDetailData
  aiConfigured: boolean
  /** "Content brief maken" of "Brief bekijken", over de volle breedte. */
  action: React.ReactNode
}) {
  const { ai } = data

  return (
    <ResultCard id="advies-ai" title="Advies (AI)">
      {ai.advice.length > 0 ? (
        <ul className="space-y-2.5 text-[13px] leading-relaxed">
          {ai.advice.map((line, index) => (
            <li key={index} className="flex gap-2">
              <span aria-hidden="true" className="shrink-0 font-semibold text-muted-foreground">
                →
              </span>
              <span className="min-w-0">{line}</span>
            </li>
          ))}
        </ul>
      ) : (
        <CardMessage
          state={!aiConfigured ? "not_configured" : ai.error ? "unavailable" : "empty"}
          texts={{
            not_configured: ai.error || "Claude is niet ingesteld, dus er is geen advies geschreven.",
            unavailable: "Het advies kon niet worden geschreven.",
            empty: "Claude gaf geen advies voor dit zoekwoord.",
          }}
          error={ai.error}
        />
      )}
      {ai.advice.length > 0 && ai.error && <p className="text-xs text-muted-foreground">{ai.error}</p>}
      {action}
    </ResultCard>
  )
}
