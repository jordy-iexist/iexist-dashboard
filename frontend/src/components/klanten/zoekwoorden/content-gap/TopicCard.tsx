import { ResultCard, formatInt } from "@/components/klanten/analyses/result-parts"
import type { GapTopic } from "@/lib/keyword-content-gap"
import { cn } from "@/lib/utils"

/** Zin voor een kaart zonder AI-filter of zonder inhoud. */
export function CardNote({ children }: { children: React.ReactNode }) {
  return <p className="rounded-lg border border-dashed px-4 py-5 text-[13px] text-muted-foreground">{children}</p>
}

/**
 * Kaart "Per onderwerp": per onderwerp het aantal relevante gap-zoekwoorden en een balk naar
 * verhouding tot het grootste volume. Een klik op een onderwerp zet (of wist) het onderwerpfilter.
 */
export function TopicCard({
  topics,
  aiApplied,
  noAiText,
  activeTopics,
  onToggleTopic,
}: {
  topics: GapTopic[]
  aiApplied: boolean
  /** Uitleg zonder AI-filter. */
  noAiText: string
  /** Onderwerp-id's in het filter. */
  activeTopics: readonly string[]
  onToggleTopic: (id: string) => void
}) {
  const maxVolume = Math.max(0, ...topics.map((topic) => topic.volume))

  return (
    <ResultCard
      id="per-onderwerp"
      title="Per onderwerp"
      description="Aantal relevante gap-zoekwoorden en gezamenlijk volume."
    >
      {!aiApplied ? (
        <CardNote>{noAiText}</CardNote>
      ) : topics.length === 0 ? (
        <CardNote>Er zijn geen onderwerpen: Claude heeft geen relevante gap-zoekwoorden gevonden.</CardNote>
      ) : (
        <ul className="-mx-2 space-y-0.5">
          {topics.map((topic) => {
            const pressed = activeTopics.includes(topic.id)
            const width = maxVolume > 0 ? Math.max(2, (topic.volume / maxVolume) * 100) : 0
            return (
              <li key={topic.id}>
                <button
                  type="button"
                  aria-pressed={pressed}
                  onClick={() => onToggleTopic(topic.id)}
                  title={pressed ? "Onderwerpfilter wissen" : "Alleen dit onderwerp tonen in de tabel"}
                  className={cn(
                    "grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1.5 rounded-md px-2 py-1.5 text-left text-[13px] transition-colors outline-none hover:bg-muted focus-visible:ring-[3px] focus-visible:ring-ring/50 sm:grid-cols-[minmax(0,14rem)_minmax(0,1fr)_6.5rem]",
                    pressed && "bg-muted"
                  )}
                >
                  <span className={cn("min-w-0 truncate", pressed && "font-semibold")}>
                    {topic.name}
                    <span className="text-muted-foreground"> · {formatInt(topic.count)}</span>
                    {topic.service && <span className="sr-only"> (dienst: {topic.service})</span>}
                  </span>
                  <span
                    className="order-last col-span-2 h-2 overflow-hidden rounded-full bg-muted-foreground/15 sm:order-none sm:col-span-1"
                    aria-hidden="true"
                  >
                    <span className="block h-full rounded-full bg-primary" style={{ width: `${width}%` }} />
                  </span>
                  <span className="font-semibold tabular-nums">{formatInt(topic.volume)} /mnd</span>
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </ResultCard>
  )
}
