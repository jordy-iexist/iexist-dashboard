import { formatInt } from "@/components/klanten/analyses/result-parts"
import { KIND_LABELS } from "@/components/klanten/monitoring/monitor-parts"
import { Pill } from "@/components/livegang/shared"
import type { ChangeKind, MonitorCounts } from "@/lib/competitor-monitor"
import { cn } from "@/lib/utils"

export type ChangeFilter = "all" | ChangeKind

const FILTERS: { key: ChangeFilter; label: string }[] = [
  { key: "all", label: "Alles" },
  { key: "content", label: KIND_LABELS.content },
  { key: "title_meta", label: KIND_LABELS.title_meta },
  { key: "new_competitor", label: KIND_LABELS.new_competitor },
]

const chipClass =
  "inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full border px-3 text-[13px] font-medium whitespace-nowrap transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"

/**
 * Chips boven de lijst: Alles, Content, Title / meta en Nieuwe concurrent met hun aantallen.
 * Backlinks staat er grijs bij met "Binnenkort". Filteren gebeurt in de browser.
 */
export function ChangeFilters({
  counts,
  active,
  onSelect,
}: {
  counts: MonitorCounts
  active: ChangeFilter
  onSelect: (filter: ChangeFilter) => void
}) {
  return (
    <div role="group" aria-label="Soort wijziging" className="flex flex-wrap items-center gap-2">
      {FILTERS.map((filter) => {
        const selected = filter.key === active
        return (
          <button
            key={filter.key}
            type="button"
            aria-pressed={selected}
            onClick={() => onSelect(filter.key)}
            className={cn(
              chipClass,
              "cursor-pointer",
              selected
                ? "border-foreground bg-foreground text-background"
                : "border-[#d0d5dd] bg-card text-[#344054] hover:bg-muted dark:border-border dark:text-foreground/80"
            )}
          >
            {filter.label} ({formatInt(counts[filter.key])})
          </button>
        )
      })}
      <span
        aria-disabled="true"
        title="Nieuwe backlinks van concurrenten komen in een volgende stap."
        className={cn(chipClass, "cursor-not-allowed border-dashed bg-card text-muted-foreground opacity-70")}
      >
        Backlinks
        <Pill>Binnenkort</Pill>
      </span>
    </div>
  )
}
