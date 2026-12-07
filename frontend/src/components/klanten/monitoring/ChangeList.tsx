import { ListChecks } from "lucide-react"

import { shortUrl } from "@/components/klanten/analyses/result-parts"
import { ImpactBadge, KindBadge, daysAgoLabel } from "@/components/klanten/monitoring/monitor-parts"
import { Pill } from "@/components/livegang/shared"
import type { MonitorChange } from "@/lib/competitor-monitor"
import { cn } from "@/lib/utils"

/**
 * Kaart "Wijzigingen deze week" (bij maandelijks "deze maand"): per wijziging de soort, de impact,
 * hoe lang geleden, domein + pad en de samenvatting. De gekozen wijziging heeft een paarse rand;
 * een geprioriteerde wijziging krijgt het kenmerk "In werkvoorraad".
 */
export function ChangeList({
  title,
  changes,
  selectedId,
  emptyText,
  onSelect,
}: {
  title: string
  changes: MonitorChange[]
  selectedId: string | null
  emptyText: string
  onSelect: (id: string) => void
}) {
  return (
    <section aria-labelledby="monitoring-wijzigingen" className="flex min-w-0 flex-col gap-3.5 rounded-xl border bg-card px-6 py-5">
      <h2 id="monitoring-wijzigingen" className="text-base font-semibold">
        {title}
      </h2>
      {changes.length === 0 ? (
        <p className="text-[13px] text-muted-foreground">{emptyText}</p>
      ) : (
        <ul className="flex flex-col gap-3">
          {changes.map((change) => {
            const selected = change.id === selectedId
            const prioritized = change.status === "prioritized" || change.work_item_id !== null
            return (
              <li key={change.id}>
                <button
                  type="button"
                  aria-pressed={selected}
                  onClick={() => onSelect(change.id)}
                  className={cn(
                    "flex w-full flex-col gap-1.5 rounded-[10px] border bg-card p-3.5 text-left transition-colors outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50",
                    selected
                      ? "border-2 border-[#4f46e5] bg-[#f5f7ff] p-[13px] dark:border-indigo-400 dark:bg-indigo-950/40"
                      : "border-[#eef0f3] hover:bg-muted/50 dark:border-border"
                  )}
                >
                  <span className="flex w-full flex-wrap items-center gap-1.5">
                    <KindBadge kind={change.kind} />
                    <ImpactBadge impact={change.impact} />
                    {prioritized && (
                      <Pill tone="blue">
                        <ListChecks className="size-3" aria-hidden="true" />
                        In werkvoorraad
                      </Pill>
                    )}
                    <span className="ml-auto text-xs text-[#98a2b3]">{daysAgoLabel(change.detected_at)}</span>
                  </span>
                  <span className="truncate text-sm font-semibold" title={change.url}>
                    {shortUrl(change.url)}
                  </span>
                  {change.summary && (
                    <span className="text-[13px] text-[#475467] dark:text-foreground/70">{change.summary}</span>
                  )}
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}
