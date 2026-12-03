import { ResultCard, formatInt } from "@/components/klanten/analyses/result-parts"
import { th, td } from "@/components/klanten/ai-zichtbaarheid/PlatformTable"
import { SentimentBadge } from "@/components/klanten/ai-zichtbaarheid/SentimentBadge"
import { formatPercent, formatRankAverage, type AiAnalysisState, type AiVisibilityTopic } from "@/lib/ai-visibility"
import { cn } from "@/lib/utils"

function emptyText(analysisState: AiAnalysisState | null) {
  if (analysisState === "unavailable") {
    return "Claude kon de prompts nog niet indelen (zie de melding bovenaan). Zodra dat lukt, staan hier de onderwerpen."
  }
  return "Na de volgende meting deelt Claude de prompts in op onderwerp; dan staat hier per onderwerp hoe zichtbaar de klant is."
}

/**
 * Kaart "Per onderwerp" (Figma 74:3971): de prompts ingedeeld op onderwerp door Claude, met per
 * onderwerp het aantal vragen, hoe vaak de klant genoemd wordt (balk), de gemiddelde positie,
 * het sentiment en het merk dat AI binnen het onderwerp het vaakst noemt.
 */
export function OnderwerpenCard({
  topics,
  brand,
  analysisState,
}: {
  topics: AiVisibilityTopic[]
  brand: string
  analysisState: AiAnalysisState | null
}) {
  return (
    <ResultCard id="ai-onderwerpen" title="Per onderwerp" description="Prompts ingedeeld op onderwerp door Claude.">
      {topics.length === 0 ? (
        <p className="text-[13px] text-muted-foreground">{emptyText(analysisState)}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full table-fixed text-[13px]" style={{ minWidth: 760 }}>
            <colgroup>
              <col />
              <col style={{ width: 70 }} />
              <col style={{ width: 190 }} />
              <col style={{ width: 90 }} />
              <col style={{ width: 100 }} />
              <col style={{ width: 180 }} />
            </colgroup>
            <thead>
              <tr>
                <th scope="col" className={th}>
                  Onderwerp
                </th>
                <th scope="col" className={th}>
                  Vragen
                </th>
                <th scope="col" className={th}>
                  Zichtbaarheid {brand}
                </th>
                <th scope="col" className={th}>
                  Gem. positie
                </th>
                <th scope="col" className={th}>
                  Sentiment
                </th>
                <th scope="col" className={th}>
                  Sterkste merk in AI
                </th>
              </tr>
            </thead>
            <tbody>
              {topics.map((topic) => {
                const width = Math.max(0, Math.min(100, topic.visibility ?? 0))
                return (
                  <tr key={topic.topic}>
                    <th scope="row" className={cn(td, "truncate text-left font-semibold")} title={topic.topic}>
                      {topic.topic}
                    </th>
                    <td className={cn(td, "tabular-nums")}>{formatInt(topic.prompts)}</td>
                    <td className={td}>
                      <span
                        className="grid grid-cols-[minmax(0,1fr)_44px] items-center gap-2"
                        title={`${brand} wordt in ${formatPercent(topic.visibility)} van de antwoorden binnen dit onderwerp genoemd`}
                      >
                        <span className="h-2 overflow-hidden rounded-full bg-muted" aria-hidden="true">
                          <span className="block h-full rounded-full bg-primary" style={{ width: `${width}%` }} />
                        </span>
                        <span className="text-right tabular-nums">
                          {formatPercent(topic.visibility == null ? null : Math.round(topic.visibility))}
                        </span>
                      </span>
                    </td>
                    <td className={cn(td, "tabular-nums whitespace-nowrap")}>
                      {topic.avg_position == null ? (
                        <span className="text-muted-foreground">—</span>
                      ) : (
                        formatRankAverage(topic.avg_position)
                      )}
                    </td>
                    <td className={td}>
                      <SentimentBadge sentiment={topic.sentiment} />
                    </td>
                    <td
                      className={cn(td, "truncate", topic.strongest_is_own && "font-semibold text-primary")}
                      title={topic.strongest_brand ?? undefined}
                    >
                      {topic.strongest_brand ?? <span className="text-muted-foreground">—</span>}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </ResultCard>
  )
}
