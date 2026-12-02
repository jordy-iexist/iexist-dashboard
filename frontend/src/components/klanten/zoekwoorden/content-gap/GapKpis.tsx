import { formatInt } from "@/components/klanten/analyses/result-parts"
import { KpiCard } from "@/components/klanten/dashboard/KpiCard"
import { isOtherTopic, type ContentGapOverview } from "@/lib/keyword-content-gap"

/** Gezamenlijk zoekvolume van de relevante, uitgewerkte zoekwoorden (onbekend telt als 0). */
export function totalVolume(overview: ContentGapOverview) {
  return overview.keywords.reduce((sum, keyword) => sum + (keyword.volume ?? 0), 0)
}

const NO_AI_HINT = "Opnieuw ophalen voor AI-filter"

/**
 * De vier tegels boven de tabel. Ze volgen de filters niet. Zonder AI-filter (oud resultaat of
 * overgeslagen) staan "Relevant na AI-filter" en "Onderwerpen" op "—".
 */
export function GapKpis({ overview }: { overview: ContentGapOverview }) {
  const ai = overview.ai_applied
  const topicCount = overview.topics.filter((topic) => !isOtherTopic(topic)).length
  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <KpiCard
        label="Gap-zoekwoorden"
        value={formatInt(overview.found)}
        hint={`${formatInt(overview.keywords.length)} uitgewerkt · uit Ahrefs`}
      />
      <KpiCard
        label="Relevant na AI-filter"
        value={ai ? formatInt(overview.relevant) : "—"}
        tone={ai && overview.excluded_count > 0 ? "accent" : "muted"}
        hint={
          !ai ? (
            NO_AI_HINT
          ) : overview.excluded_count > 0 ? (
            <a href="#ai-relevantiefilter" className="underline-offset-2 hover:underline">
              {formatInt(overview.excluded_count)} uitgesloten
            </a>
          ) : (
            "0 uitgesloten"
          )
        }
      />
      <KpiCard
        label="Gezamenlijk volume"
        value={`${formatInt(totalVolume(overview))} /mnd`}
        tone="good"
        hint={ai ? "van de relevante zoekwoorden" : "van de uitgewerkte zoekwoorden"}
      />
      <KpiCard
        label="Onderwerpen"
        value={ai ? formatInt(topicCount) : "—"}
        hint={ai ? "automatisch gegroepeerd" : NO_AI_HINT}
      />
    </div>
  )
}
