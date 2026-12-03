import { formatInt } from "@/components/klanten/analyses/result-parts"
import { KpiCard, type KpiTone } from "@/components/klanten/dashboard/KpiCard"
import {
  SENTIMENT_LABELS,
  formatDelta,
  formatPercent,
  formatRankAverage,
  type AiAnalysisState,
  type AiVisibilityKpis,
} from "@/lib/ai-visibility"

/** "↑ 3 t.o.v. vorige maand" met groen/rood; null = geen regel. */
function monthDelta(delta: number | null): { hint: string | null; tone: KpiTone } {
  const text = formatDelta(delta)
  if (text === null || delta === null) return { hint: null, tone: "muted" }
  if (delta === 0) return { hint: "gelijk aan vorige maand", tone: "muted" }
  return { hint: `${text} t.o.v. vorige maand`, tone: delta > 0 ? "good" : "bad" }
}

/** Tegel Sentiment: het vaakste sentiment, met het aandeel positief. */
function sentimentTile(
  kpis: AiVisibilityKpis,
  brand: string,
  analysisState: AiAnalysisState | null
): { value: string; hint: string; tone: KpiTone } {
  const sentiment = kpis.sentiment
  if (sentiment?.label) {
    return {
      value: SENTIMENT_LABELS[sentiment.label],
      hint: `${formatPercent(sentiment.value == null ? null : Math.round(sentiment.value))} positief · hoe AI over ${brand} schrijft`,
      tone: sentiment.label === "positief" ? "good" : sentiment.label === "negatief" ? "bad" : "muted",
    }
  }
  if (!analysisState) return { value: "–", hint: `na de volgende meting: hoe AI over ${brand} schrijft`, tone: "muted" }
  return { value: "–", hint: `${brand} wordt in de gelezen antwoorden niet genoemd`, tone: "muted" }
}

/** De vijf tegels boven het scherm (Figma 11:1413). */
export function KpiCards({
  kpis,
  brand,
  analysisState,
}: {
  kpis: AiVisibilityKpis
  brand: string
  analysisState: AiAnalysisState | null
}) {
  const best = kpis.share_of_voice.best_competitor
  const mentioned = monthDelta(kpis.mentioned.delta_month)
  const cited = monthDelta(kpis.cited.delta_month)
  const sentiment = sentimentTile(kpis, brand, analysisState)
  const fromAnalysis = kpis.avg_position.source === "analysis"

  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
      <KpiCard
        label="AI share of voice"
        value={formatPercent(kpis.share_of_voice.value)}
        hint={best ? `beste concurrent: ${best.domain} ${formatPercent(best.value)}` : "aandeel in geciteerde links"}
      />
      <KpiCard
        label="Genoemd in antwoorden"
        value={`${formatInt(kpis.mentioned.count)} / ${formatInt(kpis.mentioned.total)}`}
        hint={mentioned.hint}
        tone={mentioned.tone}
      />
      <KpiCard
        label="Geciteerd met link"
        value={`${formatInt(kpis.cited.count)} / ${formatInt(kpis.cited.total)}`}
        hint={cited.hint}
        tone={cited.tone}
      />
      <KpiCard
        label="Gem. positie in antwoord"
        value={formatRankAverage(kpis.avg_position.value)}
        hint={
          kpis.avg_position.value == null
            ? `${brand} wordt nog niet genoemd`
            : fromAnalysis
              ? "tussen de merken die AI noemt"
              : `als ${brand} genoemd wordt`
        }
      />
      <KpiCard label="Sentiment" value={sentiment.value} hint={sentiment.hint} tone={sentiment.tone} />
    </div>
  )
}
