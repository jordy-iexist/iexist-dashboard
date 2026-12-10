"use client"

import { Settings } from "lucide-react"

import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog"
import { MondayBoardSetting } from "@/components/livegang/MondayBoardSetting"

/**
 * Knop "Instellingen" rechts in de kop van de SEO/GEO-scan: een venster met de instellingen van de scan
 * voor deze klant. Nu alleen het Monday-bord; de inhoud laadt pas als het venster opengaat.
 */
export function ScanSettingsDialog({ customerId }: { customerId: string }) {
  return (
    <Dialog>
      <DialogTrigger asChild>
        <Button variant="outline">
          <Settings aria-hidden="true" /> Instellingen
        </Button>
      </DialogTrigger>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Instellingen van de scan</DialogTitle>
          <DialogDescription>Geldt voor alle fases van de scan van deze klant.</DialogDescription>
        </DialogHeader>
        <section className="space-y-2 rounded-xl border bg-card px-4 py-3">
          <h3 className="text-[13px] font-semibold">Monday-bord</h3>
          <p className="text-xs text-muted-foreground">
            Actiepunten die je doorzet naar Monday komen op dit bord.
          </p>
          <MondayBoardSetting customerId={customerId} />
        </section>
      </DialogContent>
    </Dialog>
  )
}
