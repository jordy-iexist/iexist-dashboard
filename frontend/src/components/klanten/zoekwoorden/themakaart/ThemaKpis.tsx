import { formatCount } from "@/components/klanten/zoekwoorden/CompetitorKpis"
import { KpiCard } from "@/components/klanten/dashboard/KpiCard"
import type { ThemeKpis } from "@/lib/keyword-theme-map"

/** De vier tegels boven de themaverdeling. */
export function ThemaKpis({ kpis, customerName }: { kpis: ThemeKpis; customerName: string }) {
  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <KpiCard
        label={`Thema's van ${customerName}`}
        value={formatCount(kpis.customer_themes)}
        hint={`waarvan ${formatCount(kpis.customer_strong)} met autoriteit`}
      />
      <KpiCard
        label="Thema's bij concurrenten"
        value={formatCount(kpis.competitor_themes)}
        hint="samen, op relevante pagina's"
      />
      <KpiCard
        label="Thema-gaps"
        value={formatCount(kpis.gaps)}
        tone="bad"
        hint={`≥ 2 concurrenten sterk, ${customerName} niet`}
      />
      <KpiCard
        label="Passende uitbreidingen"
        value={formatCount(kpis.fitting_expansions)}
        tone="good"
        hint="sluiten aan op diensten"
      />
    </div>
  )
}
