"use client"

import { Button } from "@/components/ui/button"

/** Zwarte balk boven de punten zodra er vinkjes staan: "3 gekozen · 2 gaan direct live · 1 als concept". */
export function BulkBar({
  count,
  live,
  concept,
  onClear,
  onApply,
}: {
  count: number
  live: number
  concept: number
  onClear: () => void
  onApply: () => void
}) {
  const parts = [
    live ? `${live} ${live === 1 ? "gaat" : "gaan"} direct live` : null,
    concept ? `${concept} als concept op deze pagina` : null,
  ].filter(Boolean)
  return (
    <div
      role="region"
      aria-label="Gekozen punten"
      className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl bg-[#101828] px-4 py-2.5 text-[13px] text-white dark:bg-neutral-800"
    >
      <span className="font-semibold">{count} gekozen</span>
      <span className="min-w-0 flex-1 text-xs text-white/70">{parts.join(" · ")}</span>
      <button type="button" onClick={onClear} className="rounded-sm font-medium hover:underline">
        Wissen
      </button>
      <Button size="sm" variant="outline" className="border-white bg-white text-black hover:bg-neutral-100" onClick={onApply}>
        Doorvoeren in WordPress
      </Button>
    </div>
  )
}
