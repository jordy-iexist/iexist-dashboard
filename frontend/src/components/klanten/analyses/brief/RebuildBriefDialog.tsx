"use client"

import { Info, RefreshCw } from "lucide-react"

import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

/**
 * Bevestiging voor "Brief opnieuw maken": de brief én de concepttekst worden vervangen, en dat
 * kost twee Claude-aanroepen. Bij bevestigen sluit het venster en start de aanroeper de run;
 * een fout verschijnt bovenaan de pagina.
 */
export function RebuildBriefDialog({
  open,
  conceptVersion,
  onClose,
  onConfirm,
}: {
  open: boolean
  /** Versie van de huidige concepttekst; null = er is nog geen tekst. */
  conceptVersion: number | null
  onClose: () => void
  onConfirm: () => void
}) {
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent>
        <div className="grid gap-4">
          <DialogHeader>
            <DialogTitle>Brief opnieuw maken?</DialogTitle>
            <DialogDescription>
              Claude stelt de brief opnieuw op uit de concurrentieanalyse (structuur met per sectie wat erin moet en
              een richtlengte) en schrijft daarna een nieuwe concepttekst. De huidige brief
              {conceptVersion !== null ? ` en concepttekst (versie ${conceptVersion})` : ""} worden daarbij vervangen.
            </DialogDescription>
          </DialogHeader>

          <p className="flex items-start gap-2 rounded-md border px-3 py-2 text-[13px] text-muted-foreground">
            <Info className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            <span className="min-w-0">
              Dit kost twee Claude-aanroepen. Tot de nieuwe versie klaar is, blijft de huidige zichtbaar.
            </span>
          </p>

          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Annuleren
            </Button>
            <Button
              type="button"
              onClick={() => {
                onClose()
                onConfirm()
              }}
            >
              <RefreshCw aria-hidden="true" />
              Brief opnieuw maken
            </Button>
          </DialogFooter>
        </div>
      </DialogContent>
    </Dialog>
  )
}
