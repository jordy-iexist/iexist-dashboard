import { formatInt } from "@/components/klanten/analyses/result-parts"
import { Pill } from "@/components/livegang/shared"
import {
  OPPORTUNITY_FILTERS,
  OPPORTUNITY_TYPE_LABELS,
  OPPORTUNITY_TYPE_PILL,
  type OpportunityCounts,
  type OpportunityFilter,
} from "@/lib/keyword-opportunities"
import { cn } from "@/lib/utils"

function filterLabel(filter: OpportunityFilter) {
  return filter === "all" ? "Alle" : OPPORTUNITY_TYPE_LABELS[filter]
}

function filterCount(filter: OpportunityFilter, counts: OpportunityCounts) {
  return filter === "all" ? counts.all : counts[filter]
}

/**
 * Filterbadges boven de tabel ("Alle · 318"), in de kleur van het type. De gekozen badge
 * krijgt een rand; Verbeteren heeft geen eigen badge en staat onder Alle.
 */
export function TypeTabs({
  counts,
  value,
  onChange,
}: {
  counts: OpportunityCounts
  value: OpportunityFilter
  onChange: (filter: OpportunityFilter) => void
}) {
  return (
    <div role="group" aria-label="Filter op type" className="flex flex-wrap items-center gap-2">
      {OPPORTUNITY_FILTERS.map((filter) => {
        const pill = filter === "all" ? OPPORTUNITY_TYPE_PILL.new_page : OPPORTUNITY_TYPE_PILL[filter]
        const active = filter === value
        return (
          <button
            key={filter}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(filter)}
            className="rounded-full focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
          >
            <Pill
              tone={pill.tone}
              className={cn(
                "px-2.5 py-1 text-xs ring-1 ring-transparent transition-shadow",
                pill.className,
                active ? "ring-current" : "opacity-80 hover:opacity-100"
              )}
            >
              {filterLabel(filter)} · {formatInt(filterCount(filter, counts))}
            </Pill>
          </button>
        )
      })}
    </div>
  )
}
