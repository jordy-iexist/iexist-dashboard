import { ResultCard, formatInt } from "@/components/klanten/analyses/result-parts"
import { th, td } from "@/components/klanten/ai-zichtbaarheid/PlatformTable"
import { SentimentBadge, YesNoBadge } from "@/components/klanten/ai-zichtbaarheid/SentimentBadge"
import {
  formatPercent,
  formatRankAverage,
  type AiAnalysisState,
  type AiVisibilityCompetitor,
} from "@/lib/ai-visibility"
import { cn } from "@/lib/utils"

/** Uitleg als er (nog) geen merken zijn. */
function emptyText(brand: string, analysisState: AiAnalysisState | null) {
  if (analysisState === "unavailable") {
    return "Claude kon de antwoorden nog niet lezen (zie de melding bovenaan). Zodra dat lukt, staan hier de merken die AI noemt."
  }
  if (analysisState) return `AI noemt in de antwoorden geen andere merken dan ${brand}.`
  return `Na de volgende meting leest Claude de antwoorden en staan hier de merken die AI naast of in plaats van ${brand} noemt.`
}

/**
 * Kaart "Concurrenten volgens AI" (Figma 74:4090): de merken die Claude in de antwoorden vindt, met
 * hoe vaak en op welke plek AI ze noemt, het sentiment, hoe AI ze omschrijft en of ze ook in de
 * Google top 10 staan. De klant zelf staat er ook in; daaronder het vak "Opvallend".
 */
export function ConcurrentenCard({
  competitors,
  note,
  brand,
  analysisState,
}: {
  competitors: AiVisibilityCompetitor[]
  note: string | null
  brand: string
  analysisState: AiAnalysisState | null
}) {
  const others = competitors.filter((competitor) => !competitor.is_own)
  const googleUnknown = competitors.length > 0 && competitors.every((competitor) => competitor.in_google_top10 == null)

  return (
    <ResultCard
      id="ai-concurrenten"
      title="Concurrenten volgens AI"
      description={`Merken die AI naast of in plaats van ${brand} noemt. Niet altijd dezelfde als de concurrenten in Google.`}
    >
      {others.length === 0 ? (
        <p className="text-[13px] text-muted-foreground">{emptyText(brand, analysisState)}</p>
      ) : (
        <>
          <div className="overflow-x-auto">
            <table className="w-full table-fixed text-[13px]" style={{ minWidth: 820 }}>
              <colgroup>
                <col style={{ width: 200 }} />
                <col style={{ width: 90 }} />
                <col style={{ width: 90 }} />
                <col style={{ width: 100 }} />
                <col />
                <col style={{ width: 130 }} />
              </colgroup>
              <thead>
                <tr>
                  <th scope="col" className={th}>
                    Merk
                  </th>
                  <th scope="col" className={th}>
                    Genoemd
                  </th>
                  <th scope="col" className={th}>
                    Gem. positie
                  </th>
                  <th scope="col" className={th}>
                    Sentiment
                  </th>
                  <th scope="col" className={th}>
                    Hoe AI het omschrijft
                  </th>
                  <th scope="col" className={th}>
                    In Google top 10?
                  </th>
                </tr>
              </thead>
              <tbody>
                {competitors.map((competitor) => {
                  const [description] = competitor.descriptions
                  return (
                    <tr
                      key={`${competitor.is_own ? "eigen" : "merk"}-${competitor.domain ?? competitor.name}`}
                      className={cn(competitor.is_own && "bg-[#eef2ff] dark:bg-indigo-500/10")}
                    >
                      <th scope="row" className={cn(td, "text-left font-semibold")}>
                        <span
                          className={cn("block truncate", competitor.is_own && "text-primary")}
                          title={competitor.domain ? `${competitor.name} (${competitor.domain})` : competitor.name}
                        >
                          {competitor.name}
                        </span>
                        {competitor.domain && competitor.domain.toLowerCase() !== competitor.name.toLowerCase() && (
                          <span className="block truncate text-xs font-normal text-muted-foreground">
                            {competitor.domain}
                          </span>
                        )}
                      </th>
                      <td
                        className={cn(td, "tabular-nums whitespace-nowrap")}
                        title={`In ${formatInt(competitor.mentioned)} gelezen antwoorden genoemd`}
                      >
                        {formatPercent(competitor.mentioned_pct == null ? null : Math.round(competitor.mentioned_pct))}
                      </td>
                      <td className={cn(td, "tabular-nums whitespace-nowrap")}>
                        {competitor.avg_position == null ? (
                          <span className="text-muted-foreground">—</span>
                        ) : (
                          formatRankAverage(competitor.avg_position)
                        )}
                      </td>
                      <td className={td}>
                        <SentimentBadge sentiment={competitor.sentiment} />
                      </td>
                      <td className={cn(td, "truncate")} title={competitor.descriptions.join(" · ") || undefined}>
                        {description ? (
                          <span className="text-muted-foreground italic">“{description}”</span>
                        ) : (
                          <span className="text-muted-foreground">—</span>
                        )}
                      </td>
                      <td className={td}>
                        <YesNoBadge
                          value={competitor.in_google_top10}
                          title={
                            competitor.in_google_top10 == null
                              ? competitor.domain
                                ? "Onbekend: er is nog geen concurrentenoverzicht"
                                : "Onbekend: AI noemt geen domein bij dit merk"
                              : undefined
                          }
                        />
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          {note && (
            <div className="rounded-lg bg-muted/60 px-4 py-3 text-[13px]">
              <span className="font-semibold">Opvallend: </span>
              {note}
            </div>
          )}
          {googleUnknown && (
            <p className="text-xs text-muted-foreground">
              Of een merk in de Google top 10 staat, komt uit Zoekwoorden › Concurrenten. Daar is voor deze klant nog
              geen overzicht.
            </p>
          )}
        </>
      )}
    </ResultCard>
  )
}
