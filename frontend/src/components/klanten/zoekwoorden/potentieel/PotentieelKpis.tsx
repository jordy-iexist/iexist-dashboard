import { KpiCard } from "@/components/klanten/dashboard/KpiCard"
import {
  DASH,
  formatDecimal,
  formatEuro,
  formatGain,
  labels,
  type KeywordPotentialOverview,
} from "@/lib/keyword-potential"

/**
 * De vier tegels boven de aannames. Zonder "Waarde nieuwe klant" (webshop: "Gemiddelde
 * orderwaarde") staan de bedragen op "–".
 */
export function PotentieelKpis({ overview }: { overview: KeywordPotentialOverview }) {
  const { kpis, has_value } = overview
  const text = labels(overview.assumptions.business_model)
  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <KpiCard
        label="Totaal potentieel"
        value={has_value ? formatEuro(kpis.total_value_eur) : DASH}
        tone={has_value ? "good" : "muted"}
        hint={has_value ? "per maand, bij de doelposities" : `vul “${text.value}” in`}
      />
      <KpiCard label="Extra bezoekers" value={formatGain(kpis.extra_visits)} tone="good" hint="per maand" />
      <KpiCard
        label={text.extraLeads}
        value={kpis.extra_leads > 0 ? `+ ${formatDecimal(kpis.extra_leads)}` : "0"}
        tone="good"
        hint="per maand"
      />
      <KpiCard
        label="Beste waarde per uur"
        value={has_value ? formatEuro(kpis.best_per_hour_eur) : DASH}
        tone="accent"
        hint={kpis.best_keyword ? <span className="break-words">“{kpis.best_keyword}”</span> : null}
      />
    </div>
  )
}
