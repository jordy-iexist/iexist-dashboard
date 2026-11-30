import { formatInt } from "@/components/klanten/analyses/result-parts"
import { KpiCard } from "@/components/klanten/dashboard/KpiCard"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import type { KeywordOpportunitiesOverview } from "@/lib/keyword-opportunities"

/** De vier tegels boven de filterbadges. */
export function KansenKpis({ overview }: { overview: KeywordOpportunitiesOverview }) {
  const { kpis } = overview
  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <KpiCard
        label="Kansen"
        value={formatInt(kpis.opportunities)}
        hint="uit gap, positie 11–20 en verlies"
      />
      <KpiCard label="Snelle winst" value={formatInt(kpis.quick_wins)} tone="good" hint="al op positie 11–20" />
      <KpiCard
        label="Extra verkeer top 20"
        value={`+${formatInt(kpis.extra_traffic)} /mnd`}
        tone="accent"
        hint={
          <span title="Extra bezoekers per maand als de kansen op positie 20 of hoger naar positie 5 gaan (vaste CTR-curve).">
            schatting bij top 5
          </span>
        }
      />
      <KpiCard
        label="Geschatte waarde"
        value={`€ ${formatInt(kpis.estimated_value_eur)} /mnd`}
        tone="accent"
        hint={
          <Tooltip>
            <TooltipTrigger className="cursor-help underline decoration-dotted underline-offset-2">
              via Omzetpotentieel
            </TooltipTrigger>
            <TooltipContent className="max-w-72">
              Het extra verkeer uit de tegel ernaast × de CPC van elk zoekwoord: wat dat verkeer via Google Ads zou
              kosten. Marge per dienst en conversie uit het CRM komen later.
            </TooltipContent>
          </Tooltip>
        }
      />
    </div>
  )
}
