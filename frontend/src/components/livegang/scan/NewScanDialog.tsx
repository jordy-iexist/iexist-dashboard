"use client"

import { Loader2 } from "lucide-react"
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
import { Input } from "@/components/ui/input"

const DEFAULT_MAX_PAGES = 500
const DEFAULT_VITALS_MAX = 100

function clamp(raw: string, min: number, max: number, fallback: number): number {
  const value = Math.round(Number(raw))
  if (raw.trim() === "" || !Number.isFinite(value)) return fallback
  return Math.min(max, Math.max(min, value))
}

/**
 * Venster "Nieuwe scan starten": de twee grenzen van de nulmeting en de knop om te starten. `onStart` geeft
 * bij een fout de melding terug (die blijft in het venster staan); bij succes sluit het venster.
 */
export function NewScanDialog({
  open,
  onOpenChange,
  busy,
  onStart,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  busy: boolean
  onStart: (maxPages: number, vitalsMax: number) => Promise<string | null>
}) {
  const [maxPages, setMaxPages] = useState(String(DEFAULT_MAX_PAGES))
  const [vitalsMax, setVitalsMax] = useState(String(DEFAULT_VITALS_MAX))
  const [error, setError] = useState<string | null>(null)

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    const pages = clamp(maxPages, 1, 2000, DEFAULT_MAX_PAGES)
    const vitals = clamp(vitalsMax, 0, 500, DEFAULT_VITALS_MAX)
    setMaxPages(String(pages))
    setVitalsMax(String(vitals))
    setError(null)
    const failure = await onStart(pages, vitals)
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
            <DialogTitle className="text-base">Nieuwe scan starten</DialogTitle>
            <DialogDescription className="text-[13px]">
              De nulmeting haalt de sitemap op, maakt een inventaris van alle pagina&apos;s, meet de Core Web Vitals
              (mobiel), controleert de AI-vindbaarheid en laat de AI-agent een rapport met actiepunten schrijven. De
              huidige scan blijft bewaard in de scangeschiedenis.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4">
            <label className="block space-y-1.5">
              <span className="block text-[13px] font-medium">Max. pagina&apos;s</span>
              <Input
                type="number"
                inputMode="numeric"
                min={1}
                max={2000}
                value={maxPages}
                onChange={(e) => setMaxPages(e.target.value)}
              />
              <span className="block text-xs text-muted-foreground">1 tot 2.000.</span>
            </label>
            <label className="block space-y-1.5">
              <span className="block text-[13px] font-medium">Max. Core Web Vitals-metingen</span>
              <Input
                type="number"
                inputMode="numeric"
                min={0}
                max={500}
                value={vitalsMax}
                onChange={(e) => setVitalsMax(e.target.value)}
              />
              <span className="block text-xs text-muted-foreground">0 tot 500.</span>
            </label>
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
