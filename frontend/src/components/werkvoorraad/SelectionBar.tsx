"use client"

import { FileText, Loader2, TriangleAlert } from "lucide-react"

import { Button } from "@/components/ui/button"
import { MAX_PROPOSAL_CARDS } from "@/lib/proposals"

/**
 * Balk onderaan het bord in de selectiemodus: "5 kansen van {klant} · Voorstel maken · Annuleren".
 * Staat in dezelfde vaste container als de melding van het bord, eronder.
 */
export function SelectionBar({
  count,
  customerName,
  creating,
  error,
  onCreate,
  onCancel,
}: {
  count: number
  customerName: string | null
  creating: boolean
  error: string | null
  onCreate: () => void
  onCancel: () => void
}) {
  const full = count >= MAX_PROPOSAL_CARDS
  return (
    <div
      role="region"
      aria-label="Kansen kiezen voor een voorstel"
      className="flex flex-col gap-2 rounded-xl border bg-card px-4 py-3 text-sm shadow-lg"
    >
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <p className="min-w-0 flex-1 basis-56" aria-live="polite">
          {count === 0 ? (
            <span className="text-muted-foreground">Vink kansen van één klant aan in de kolom Kans.</span>
          ) : (
            <>
              <span className="font-semibold tabular-nums">
                {count} {count === 1 ? "kans" : "kansen"}
              </span>
              {customerName && (
                <>
                  {" "}
                  van <span className="font-semibold">{customerName}</span>
                </>
              )}
              {full && <span className="text-muted-foreground"> · maximaal {MAX_PROPOSAL_CARDS}</span>}
            </>
          )}
        </p>
        <div className="flex items-center gap-2">
          <Button type="button" size="sm" className="font-semibold" disabled={count === 0 || creating} onClick={onCreate}>
            {creating ? <Loader2 className="animate-spin" aria-hidden /> : <FileText aria-hidden />}
            Voorstel maken
          </Button>
          <Button type="button" size="sm" variant="ghost" disabled={creating} onClick={onCancel}>
            Annuleren
          </Button>
        </div>
      </div>
      {error && (
        <p role="alert" className="flex items-start gap-1.5 text-[13px] text-red-700 dark:text-red-300">
          <TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          <span className="min-w-0 break-words">{error}</span>
        </p>
      )}
    </div>
  )
}
