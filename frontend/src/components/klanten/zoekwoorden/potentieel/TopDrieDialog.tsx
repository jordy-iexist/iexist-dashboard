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
  formatNumber,
  formatPosition,
  labels,
  toWorkQueue,
  type BusinessModel,
  type PotentialPage,
  type PotentialRow,
  type WorkQueueMode,
  type WorkQueueResult,
} from "@/lib/keyword-potential"

function ConfirmBody({
  customerId,
  mode,
  rows,
  pages,
  businessModel,
  onCancel,
  onDone,
}: {
  customerId: string
  mode: WorkQueueMode
  rows: PotentialRow[]
  pages: PotentialPage[]
  businessModel: BusinessModel
  onCancel: () => void
  onDone: (result: WorkQueueResult) => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const count = mode === "pages" ? pages.length : rows.length

  async function confirm() {
    setBusy(true)
    setError(null)
    try {
      onDone(await toWorkQueue(customerId, mode))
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
          {mode === "pages" ? (
            <>
              Per pagina komt er een kaart &quot;Optimaliseren&quot; (bij een nieuwe pagina &quot;Nieuwe
              pagina&quot;, soort Content) als kans in de kolom Kans bij deze klant. De zoekwoorden, de geschatte waarde, de uren, de € per uur
              en de extra {labels(businessModel).leads} staan in de notitie. Een pagina met al een open kaart wordt
              overgeslagen.
            </>
          ) : (
            <>
              Per zoekwoord komt er een kaart &quot;Optimaliseren&quot; (soort Content) als kans in de kolom Kans
              bij deze klant. De geschatte
              waarde, de uren, de € per uur en de extra {labels(businessModel).leads} staan in de notitie. Een
              zoekwoord met al een open kaart wordt overgeslagen.
            </>
          )}
        </DialogDescription>
      </DialogHeader>

      <ol className="divide-y rounded-lg border text-[13px]">
        {mode === "pages" && pages.map((page) => (
          <li key={page.key} className="flex items-center justify-between gap-3 px-3 py-2">
            <span className="min-w-0">
              <span className="block font-semibold break-words">{page.label}</span>
              <span className="text-xs text-muted-foreground tabular-nums">
                {page.keyword_count === 1 ? "1 zoekwoord" : `${formatNumber(page.keyword_count)} zoekwoorden`} ·{" "}
                {formatDecimal(page.leads)} {labels(businessModel).leads} · {formatDecimal(page.hours)} uur
              </span>
            </span>
            <span className="shrink-0 text-right tabular-nums">
              <span className="block font-semibold text-green-700 dark:text-green-400">
                {formatEuro(page.value_eur)} /mnd
              </span>
              <span className="text-xs text-muted-foreground">{formatEuro(page.per_hour_eur)} per uur</span>
            </span>
          </li>
        ))}
        {mode === "keywords" && rows.map((row) => (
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
          {count === 1 ? "Kaart aanmaken" : `${count} kaarten aanmaken`}
        </Button>
      </DialogFooter>
    </div>
  )
}

/**
 * Bevestiging voor "Zet top 3 in werkvoorraad"; volgt de weergave (zoekwoorden of pagina's). Na
 * afloop geeft `onDone` het resultaat.
 */
export function TopDrieDialog({
  customerId,
  mode,
  rows,
  pages,
  businessModel,
  open,
  onOpenChange,
  onDone,
}: {
  customerId: string
  mode: WorkQueueMode
  /** De huidige top 3 zoekwoorden (rijen met `rank`). */
  rows: PotentialRow[]
  /** De huidige top 3 pagina's (groepen met `rank`). */
  pages: PotentialPage[]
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
            mode={mode}
            rows={rows}
            pages={pages}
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
