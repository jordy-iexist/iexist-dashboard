"use client"

import { useState } from "react"
import { CircleAlert, ListPlus, Loader2 } from "lucide-react"

import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  formatDecimal,
  formatEuro,
  formatPosition,
  labels,
  toWorkQueue,
  type BusinessModel,
  type PotentialRow,
  type WorkQueueResult,
} from "@/lib/keyword-potential"

function ConfirmBody({
  customerId,
  rows,
  businessModel,
  onCancel,
  onDone,
}: {
  customerId: string
  rows: PotentialRow[]
  businessModel: BusinessModel
  onCancel: () => void
  onDone: (result: WorkQueueResult) => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function confirm() {
    setBusy(true)
    setError(null)
    try {
      onDone(await toWorkQueue(customerId))
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : "Er ging iets mis.")
      setBusy(false)
    }
  }

  return (
    <div className="grid gap-4">
      <DialogHeader>
        <DialogTitle>Top 3 in de werkvoorraad zetten</DialogTitle>
        <DialogDescription>
          Per zoekwoord komt er een kaart &quot;Optimaliseren&quot; (soort Content) bij deze klant. De geschatte waarde,
          de uren, de € per uur en de extra {labels(businessModel).leads} staan in de notitie. Een zoekwoord met al
          een open kaart wordt overgeslagen.
        </DialogDescription>
      </DialogHeader>

      <ol className="divide-y rounded-lg border text-[13px]">
        {rows.map((row) => (
          <li key={row.key} className="flex items-center justify-between gap-3 px-3 py-2">
            <span className="min-w-0">
              <span className="block font-semibold break-words">{row.keyword}</span>
              <span className="text-xs text-muted-foreground tabular-nums">
                positie {formatPosition(row.position)} → {row.target} · {formatDecimal(row.leads)}{" "}
                {labels(businessModel).leads} · {formatDecimal(row.hours)} uur
              </span>
            </span>
            <span className="shrink-0 text-right tabular-nums">
              <span className="block font-semibold text-green-700 dark:text-green-400">
                {formatEuro(row.value_eur)} /mnd
              </span>
              <span className="text-xs text-muted-foreground">{formatEuro(row.per_hour_eur)} per uur</span>
            </span>
          </li>
        ))}
      </ol>

      {error && (
        <p
          role="alert"
          className="flex items-start gap-2 rounded-md border border-red-300 px-3 py-2 text-sm text-red-700 dark:text-red-300"
        >
          <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span className="min-w-0">{error}</span>
        </p>
      )}

      <DialogFooter>
        <Button type="button" variant="outline" onClick={onCancel} disabled={busy}>
          Annuleren
        </Button>
        <Button type="button" onClick={() => void confirm()} disabled={busy}>
          {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <ListPlus aria-hidden="true" />}
          {rows.length === 1 ? "Kaart aanmaken" : `${rows.length} kaarten aanmaken`}
        </Button>
      </DialogFooter>
    </div>
  )
}

/** Bevestiging voor "Zet top 3 in werkvoorraad"; na afloop geeft `onDone` het resultaat. */
export function TopDrieDialog({
  customerId,
  rows,
  businessModel,
  open,
  onOpenChange,
  onDone,
}: {
  customerId: string
  /** De huidige top 3 (rijen met `rank`). */
  rows: PotentialRow[]
  businessModel: BusinessModel
  open: boolean
  onOpenChange: (open: boolean) => void
  onDone: (result: WorkQueueResult) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        {open && (
          <ConfirmBody
            customerId={customerId}
            rows={rows}
            businessModel={businessModel}
            onCancel={() => onOpenChange(false)}
            onDone={(result) => {
              onDone(result)
              onOpenChange(false)
            }}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}
