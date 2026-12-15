"use client"

import { Settings } from "lucide-react"
import { useSearchParams } from "next/navigation"
import { useEffect, useState } from "react"

import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog"
import { BingWebmasterSetting } from "@/components/livegang/BingWebmasterSetting"
import { MondayBoardSetting } from "@/components/livegang/MondayBoardSetting"
import { SearchConsoleSetting } from "@/components/livegang/SearchConsoleSetting"

/** Event waarmee een fase het venster opent (bijv. "Koppelen in Instellingen" in de scanregel van fase 4). */
const OPEN_EVENT = "scan-settings:open"

/** Opent het venster Instellingen in de kop van de SEO/GEO-scan (als dat op de pagina staat). */
export function openScanSettings() {
  window.dispatchEvent(new Event(OPEN_EVENT))
}

/**
 * Knop "Instellingen" rechts in de kop van de SEO/GEO-scan: een venster met de instellingen van de scan
 * voor deze klant (Monday-bord, Search Console en Bing Webmaster). De inhoud laadt pas als het venster opengaat.
 * Na de Bing-koppeling (terug met `?bing=`) opent het venster vanzelf, zodat de melding daarvan zichtbaar is.
 */
export function ScanSettingsDialog({
  customerId,
  hideTrigger = false,
}: {
  customerId: string
  /** Zonder knop: alleen het venster, te openen met `openScanSettings()` (bijv. op de pagina van één URL). */
  hideTrigger?: boolean
}) {
  const searchParams = useSearchParams()
  const [open, setOpen] = useState(() => searchParams.has("bing"))

  useEffect(() => {
    const onOpen = () => setOpen(true)
    window.addEventListener(OPEN_EVENT, onOpen)
    return () => window.removeEventListener(OPEN_EVENT, onOpen)
  }, [])

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      {!hideTrigger && (
        <DialogTrigger asChild>
          <Button variant="outline">
            <Settings aria-hidden="true" /> Instellingen
          </Button>
        </DialogTrigger>
      )}
      <DialogContent className="max-h-[90vh] gap-0 overflow-y-auto p-0 sm:max-w-xl">
        <DialogHeader className="border-b px-6 pt-6 pb-4">
          <DialogTitle>Instellingen</DialogTitle>
          <DialogDescription>Geldt voor alle fases van de SEO/GEO-scan van deze klant.</DialogDescription>
        </DialogHeader>

        <section className="space-y-2 border-b px-6 py-4 text-[13px]">
          <h3 className="font-semibold">Monday-bord</h3>
          <p className="text-muted-foreground">Open punten uit alle fases die je doorzet naar Monday, komen op dit bord.</p>
          <MondayBoardSetting customerId={customerId} />
        </section>

        <section className="space-y-2 border-b px-6 py-4 text-[13px]">
          <SearchConsoleSetting customerId={customerId} />
          <p className="text-muted-foreground">
            Voor klikken, indexstatus en sitemaps in fase 4 (Kwartaal) en het menu Search Console.
          </p>
        </section>

        <section className="space-y-2 px-6 py-4 text-[13px]">
          <BingWebmasterSetting customerId={customerId} />
          <p className="text-muted-foreground">Voor crawlfouten en indexatie in Bing in fase 4 (Kwartaal).</p>
        </section>

        <DialogFooter className="border-t px-6 py-4">
          <DialogClose asChild>
            <Button>Klaar</Button>
          </DialogClose>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
