"use client"

import { ChevronDown, Loader2 } from "lucide-react"
import { useState } from "react"

import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import type { Checklist } from "@/lib/launch-checklist"

/** Keuze in het veld Webshop: automatisch herkennen of zelf vastzetten. */
export type WebshopChoice = "auto" | "ja" | "nee"

export function webshopChoiceOf(checklist: Pick<Checklist, "webshop_override"> | null): WebshopChoice {
  if (!checklist || checklist.webshop_override === null) return "auto"
  return checklist.webshop_override ? "ja" : "nee"
}

function detectedText(detected: boolean | null): string {
  return detected === null ? "nog niet gescand" : detected ? "webshop" : "geen webshop"
}

/**
 * Venster "Nieuwe GEO-scan starten": de webshop-keuze (automatisch of zelf vastzetten), waaraan de scan de
 * webshop herkende, en de knop om te starten. `onStart` krijgt de gekozen waarde, slaat die zo nodig op en
 * start de scan; bij een fout geeft hij de melding terug (die blijft in het venster staan).
 */
export function GeoNewScanDialog({
  open,
  onOpenChange,
  busy,
  checklist,
  nulmetingDate,
  onStart,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  busy: boolean
  checklist: Checklist | null
  /** Datum van de laatste voltooide nulmeting (kort), voor de uitleg; null = onbekend. */
  nulmetingDate: string | null
  onStart: (webshop: WebshopChoice) => Promise<string | null>
}) {
  const [choice, setChoice] = useState<WebshopChoice>(() => webshopChoiceOf(checklist))
  const [error, setError] = useState<string | null>(null)
  const reasons = checklist?.webshop_reasons ?? []

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    setError(null)
    const failure = await onStart(choice)
    if (failure) setError(failure)
    else onOpenChange(false)
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) setError(null)
        onOpenChange(next)
      }}
    >
      <DialogContent className="sm:max-w-md">
        <form onSubmit={submit} className="space-y-5">
          <DialogHeader>
            <DialogTitle className="text-base">Nieuwe GEO-scan starten</DialogTitle>
            <DialogDescription className="text-[13px]">
              Gebruikt de laatste nulmeting{nulmetingDate ? ` (${nulmetingDate})` : ""}. Afgevinkte punten en notities
              blijven staan.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4">
            <label className="block space-y-1.5">
              <span className="block text-[13px] font-medium">Webshop</span>
              <span className="relative block">
                <select
                  value={choice}
                  onChange={(e) => setChoice(e.target.value as WebshopChoice)}
                  disabled={busy}
                  className="h-9 w-full appearance-none rounded-md border bg-card pr-9 pl-3 text-sm shadow-xs outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50"
                >
                  <option value="auto">Automatisch (nu: {detectedText(checklist?.webshop_detected ?? null)})</option>
                  <option value="ja">Ja, webshop</option>
                  <option value="nee">Geen webshop</option>
                </select>
                <ChevronDown
                  className="pointer-events-none absolute top-1/2 right-3 size-4 -translate-y-1/2 text-muted-foreground"
                  aria-hidden="true"
                />
              </span>
            </label>
            <div className="space-y-1.5">
              <span className="block text-[13px] font-medium">Herkend aan</span>
              <p className="min-h-9 rounded-md border bg-muted/50 px-3 py-2 text-sm text-muted-foreground">
                {reasons.length > 0 ? reasons.join(", ") : "Nog niets herkend"}
              </p>
            </div>
          </div>

          {error && (
            <p role="alert" className="text-[13px] text-red-700 dark:text-red-400">
              {error}
            </p>
          )}

          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={busy}>
              Annuleren
            </Button>
            <Button type="submit" disabled={busy}>
              {busy && <Loader2 className="animate-spin" aria-hidden="true" />}
              Scan starten
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
