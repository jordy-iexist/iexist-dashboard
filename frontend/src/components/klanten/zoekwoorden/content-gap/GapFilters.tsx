"use client"

import { useId } from "react"
import { ChevronDown } from "lucide-react"

import { Switch, checkboxClass } from "@/components/klanten/analyses/form-controls"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import {
  DEFAULT_GAP_FILTERS,
  INTENT_LABELS,
  MIN_COMPETITOR_OPTIONS,
  extraFilterCount,
  type GapFilterState,
  type GapTopic,
} from "@/lib/keyword-content-gap"
import { cn } from "@/lib/utils"

const groupTitle = "text-xs font-semibold text-muted-foreground"

/** Leeg veld = geen grens; anders een geheel getal ≥ 0. */
function parseLimit(value: string): number | null {
  if (value.trim() === "") return null
  const number = Number(value)
  return Number.isFinite(number) && number >= 0 ? Math.round(number) : null
}

function toggle<T>(list: readonly T[], value: T): T[] {
  return list.includes(value) ? list.filter((item) => item !== value) : [...list, value]
}

/** Lijst met vinkjes voor een meerkeuzefilter. */
function CheckList<T extends string>({
  title,
  options,
  selected,
  onChange,
}: {
  title: string
  options: { value: T; label: string }[]
  selected: readonly T[]
  onChange: (next: T[]) => void
}) {
  return (
    <fieldset className="space-y-1.5">
      <legend className={groupTitle}>{title}</legend>
      <div className="max-h-40 space-y-1 overflow-y-auto pr-1">
        {options.map((option) => (
          <label key={option.value} className="flex items-center gap-2 text-[13px]">
            <input
              type="checkbox"
              className={checkboxClass}
              checked={selected.includes(option.value)}
              onChange={() => onChange(toggle(selected, option.value))}
            />
            <span className="min-w-0 break-words">{option.label}</span>
          </label>
        ))}
      </div>
    </fieldset>
  )
}

/**
 * Knop "Filters: ≥ 2 concurrenten · NL" met een popover. Filtert alleen in de browser; er start
 * geen nieuwe run. Het land staat vast op NL (alleen tekst).
 */
export function GapFilters({
  filters,
  onChange,
  topics,
  excludedAvailable,
}: {
  filters: GapFilterState
  onChange: (next: GapFilterState) => void
  topics: GapTopic[]
  /** Zijn er uitgesloten zoekwoorden om te tonen? */
  excludedAvailable: boolean
}) {
  const id = useId()
  const extra = extraFilterCount(filters)
  const set = (patch: Partial<GapFilterState>) => onChange({ ...filters, ...patch })

  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button variant="outline" className="font-semibold">
          Filters: ≥ {filters.minCompetitors} concurrenten · NL{extra > 0 && ` · +${extra}`}
          <ChevronDown aria-hidden="true" />
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-[min(20rem,calc(100vw-2rem))] space-y-4 p-4">
        <div className="space-y-1.5">
          <p id={`${id}-min`} className={groupTitle}>
            Min. concurrenten in de top 10
          </p>
          <div role="group" aria-labelledby={`${id}-min`} className="flex gap-1.5">
            {MIN_COMPETITOR_OPTIONS.map((value) => {
              const pressed = filters.minCompetitors === value
              return (
                <button
                  key={value}
                  type="button"
                  aria-pressed={pressed}
                  onClick={() => set({ minCompetitors: value })}
                  className={cn(
                    "h-8 min-w-10 flex-1 rounded-md border text-[13px] font-semibold tabular-nums transition-colors outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50",
                    pressed ? "border-primary bg-primary text-primary-foreground" : "bg-card hover:bg-muted"
                  )}
                >
                  ≥ {value}
                </button>
              )
            })}
          </div>
        </div>

        {topics.length > 0 && (
          <CheckList
            title="Onderwerpen"
            options={topics.map((topic) => ({ value: topic.id, label: topic.name }))}
            selected={filters.topics}
            onChange={(next) => set({ topics: next })}
          />
        )}

        <CheckList
          title="Intentie"
          options={INTENT_LABELS.map((label) => ({ value: label, label }))}
          selected={filters.intents}
          onChange={(next) => set({ intents: next })}
        />

        <div className="grid grid-cols-2 gap-3">
          <div className="space-y-1.5">
            <label htmlFor={`${id}-volume`} className={groupTitle}>
              Min. volume
            </label>
            <Input
              id={`${id}-volume`}
              type="number"
              inputMode="numeric"
              min={0}
              placeholder="Geen"
              value={filters.minVolume ?? ""}
              onChange={(event) => set({ minVolume: parseLimit(event.target.value) })}
            />
          </div>
          <div className="space-y-1.5">
            <label htmlFor={`${id}-kd`} className={groupTitle}>
              Max. KD
            </label>
            <Input
              id={`${id}-kd`}
              type="number"
              inputMode="numeric"
              min={0}
              max={100}
              placeholder="Geen"
              value={filters.maxKd ?? ""}
              onChange={(event) => set({ maxKd: parseLimit(event.target.value) })}
            />
          </div>
        </div>

        <Switch
          checked={filters.showExcluded}
          onCheckedChange={(checked) => set({ showExcluded: checked })}
          disabled={!excludedAvailable && !filters.showExcluded}
          label="Uitgesloten tonen"
        />

        <div className="flex items-center justify-between gap-3 border-t pt-3">
          <p className="text-xs text-muted-foreground">Land: Nederland</p>
          <Button size="sm" variant="ghost" onClick={() => onChange(DEFAULT_GAP_FILTERS)}>
            Wissen
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  )
}
