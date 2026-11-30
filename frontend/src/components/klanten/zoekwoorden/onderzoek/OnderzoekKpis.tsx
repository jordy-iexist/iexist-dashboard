import { formatInt } from "@/components/klanten/analyses/result-parts"
import { KpiCard } from "@/components/klanten/dashboard/KpiCard"
import type { KeywordResearchOverview } from "@/lib/keyword-research"

function plural(count: number, one: string, many: string) {
  return `${formatInt(count)} ${count === 1 ? one : many}`
}

/** De vier tegels boven de zoekwoordgroepen. */
export function OnderzoekKpis({ overview }: { overview: KeywordResearchOverview }) {
  const { kpis } = overview
  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <KpiCard label="Zoekwoorden" value={formatInt(kpis.keywords)} hint={`in ${plural(kpis.groups, "groep", "groepen")}`} />
      <KpiCard label="Gezamenlijk zoekvolume" value={`${formatInt(kpis.volume)} /mnd`} hint="schatting Ahrefs" />
      <KpiCard
        label="Nu in de top 10"
        value={`${formatInt(kpis.top10)} / ${formatInt(kpis.keywords)}`}
        tone="warn"
        hint={`${formatInt(kpis.top10_pct)}% van de zoekwoorden`}
      />
      <KpiCard
        label="Mee naar de klant"
        value={plural(kpis.included_groups, "groep", "groepen")}
        tone="accent"
        hint={plural(kpis.included_keywords, "zoekwoord", "zoekwoorden")}
      />
    </div>
  )
}
