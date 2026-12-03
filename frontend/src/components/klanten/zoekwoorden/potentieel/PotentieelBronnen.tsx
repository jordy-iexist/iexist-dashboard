"use client"

import { useState } from "react"
import Link from "next/link"
import { CircleAlert, Loader2, RefreshCw } from "lucide-react"

import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { customerHref } from "@/lib/active-customer"
import {
  AHREFS_COST_TEXT,
  DASH,
  formatNumber,
  formatShortDate,
  refreshAhrefs,
  type KeywordPotentialOverview,
  type SourceState,
  type SourceStates,
} from "@/lib/keyword-potential"

type SourceKey = "prt" | "gsc" | "ahrefs" | "opportunities"

const SOURCE_NAMES: Record<SourceKey, string> = {
  prt: "PRT",
  gsc: "Search Console",
  ahrefs: "Ahrefs",
  opportunities: "Kansen",
}

const ORDER: SourceKey[] = ["prt", "gsc", "ahrefs", "opportunities"]

/** Aantal bij een bron: het getal als de bron werkt (of een oude stand heeft), anders "–". */
function count(state: SourceState) {
  return state.state === "ok" || state.keywords > 0 ? formatNumber(state.keywords) : DASH
}

function AhrefsDialog({
  customerId,
  domain,
  lastUnits,
  open,
  onOpenChange,
  onDone,
}: {
  customerId: string
  domain: string
  lastUnits: number
  open: boolean
  onOpenChange: (open: boolean) => void
  onDone: (overview: KeywordPotentialOverview) => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function confirm() {
    setBusy(true)
    setError(null)
    try {
      onDone(await refreshAhrefs(customerId))
      onOpenChange(false)
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : "Er ging iets mis.")
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (busy) return
        if (!next) setError(null)
        onOpenChange(next)
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Ahrefs vernieuwen</DialogTitle>
          <DialogDescription>
            Haalt de zoekwoorden van {domain || "deze klant"} op positie 1–50 opnieuw op uit Ahrefs. {AHREFS_COST_TEXT}
            {lastUnits > 0 && ` Vorige ophaling: ${formatNumber(lastUnits)} units.`}
          </DialogDescription>
        </DialogHeader>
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
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={busy}>
            Annuleren
          </Button>
          <Button type="button" onClick={() => void confirm()} disabled={busy}>
            {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <RefreshCw aria-hidden="true" />}
            Vernieuwen
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/**
 * Regel onder de tabel: per bron het aantal zoekwoorden ("PRT 21 · Search Console 87 · Ahrefs 3
 * (bijgewerkt 3 dec) · Kansen 18"), de meldingen per bron en de knop "Ahrefs vernieuwen" (met
 * bevestiging, want die kost units). Het antwoord van het vernieuwen is het hele overzicht.
 */
export function PotentieelBronnen({
  customerId,
  domain,
  states,
  onRefreshed,
}: {
  customerId: string
  domain: string
  states: SourceStates
  onRefreshed: (overview: KeywordPotentialOverview) => void
}) {
  const [dialogOpen, setDialogOpen] = useState(false)
  const ahrefsDate = formatShortDate(states.ahrefs_fetched_at)
  const ahrefsBlocked = states.ahrefs.state === "not_configured"
  const messages = ORDER.filter((key) => states[key].message)

  return (
    <div className="space-y-1.5 text-xs text-muted-foreground">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <p className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
          <span>Bronnen:</span>
          {ORDER.map((key, index) => (
            <span key={key} className="inline-flex items-center gap-1.5">
              {index > 0 && <span aria-hidden="true">·</span>}
              <span title={states[key].message ?? undefined}>
                {SOURCE_NAMES[key]} <span className="font-medium text-foreground tabular-nums">{count(states[key])}</span>
                {key === "ahrefs" && ahrefsDate && <> (bijgewerkt {ahrefsDate})</>}
              </span>
            </span>
          ))}
        </p>
        <span title={ahrefsBlocked ? states.ahrefs.message ?? "Ahrefs is niet ingesteld." : undefined}>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => setDialogOpen(true)}
            disabled={ahrefsBlocked}
          >
            <RefreshCw aria-hidden="true" />
            Ahrefs vernieuwen
          </Button>
        </span>
      </div>
      {messages.length > 0 && (
        <ul className="space-y-0.5">
          {messages.map((key) => (
            <li key={key}>
              <span className="font-medium">{SOURCE_NAMES[key]}:</span> {states[key].message}
              {key === "opportunities" && states.opportunities.state === "none" && (
                <>
                  {" "}
                  <Link
                    href={customerHref("zoekwoordKansen", customerId)}
                    className="font-medium text-foreground underline underline-offset-2"
                  >
                    Naar Zoekwoordkansen
                  </Link>
                </>
              )}
            </li>
          ))}
        </ul>
      )}
      <AhrefsDialog
        customerId={customerId}
        domain={domain}
        lastUnits={states.ahrefs_units}
        open={dialogOpen}
        onOpenChange={setDialogOpen}
        onDone={onRefreshed}
      />
    </div>
  )
}
