"use client"

import { AlertTriangle, ChevronDown, CircleAlert, Download, Loader2, Square, Trash2 } from "lucide-react"
import { useState } from "react"

import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { AiReviewStatus } from "@/components/livegang/AiReviewStatus"
import { BrowserCheckStatus } from "@/components/livegang/BrowserCheckStatus"
import { NewScanDialog } from "@/components/livegang/scan/NewScanDialog"
import { ActionMenu, Dot, SectionLabel, type ActionMenuItem, type DotTone } from "@/components/livegang/scan/ui"
import { isActive, PollingFailedNotice, ScanProgress } from "@/components/livegang/shared"
import {
  API_BASE,
  formatCount,
  formatDateTime,
  otherScanWarnings,
  scanBlockedInfo,
  STATUS_LABELS,
  type LaunchScan,
  type LaunchScanDetail,
} from "@/lib/launch-checklist"

export type ScanRegelProps = {
  /** Scans van fase 1 voor deze klant (nieuwste eerst); null = nog aan het laden. */
  scans: LaunchScan[] | null
  /** De gekozen scan met details; null zolang die laadt (of als er geen scans zijn). */
  scan: LaunchScanDetail | null
  selectedId: string | null
  onSelectScan: (id: string) => void
  /** Starten, annuleren of verwijderen loopt: knoppen uitgeschakeld. */
  busy: boolean
  /** Er loopt een scan van deze klant (ook als je een oudere bekijkt): geen nieuwe starten. */
  anyRunning: boolean
  /** Fout van laden of van een actie (annuleren, verwijderen, browsercontrole). */
  error: string | null
  /** Het verversen mislukt herhaaldelijk: de getoonde stand kan verouderd zijn. */
  pollingFailed: boolean
  /** Nieuwe scan starten; geeft bij een fout de melding terug (die blijft in het venster staan). */
  onStartScan: (maxPages: number, vitalsMax: number) => Promise<string | null>
  onCancelScan: () => void
  onDeleteScan: () => void
  browserCheck: { busy: boolean; notice: string | null; onStart: () => void }
  /** "Pagina's kiezen" bij de AI-beoordeling: naar de tab Pagina's. */
  onChooseAiReviewPages: () => void
}

const STATUS_LINE: Partial<Record<LaunchScan["status"], { tone: DotTone; label: string }>> = {
  completed: { tone: "green", label: "Scan voltooid" },
  failed: { tone: "red", label: "Scan mislukt" },
  canceled: { tone: "muted", label: "Scan geannuleerd" },
}

function pagesLabel(count: number): string {
  return count === 1 ? "1 pagina" : `${formatCount(count)} pagina's`
}

/** Regel onder de status: wanneer gescand, hoeveel pagina's en metingen. */
function scanFacts(scan: LaunchScanDetail): string {
  if (scan.status !== "completed") return `Gestart op ${formatDateTime(scan.created_at)}`
  const parts = [`Gescand op ${formatDateTime(scan.completed_at ?? scan.created_at)}`]
  const stats = scan.summary_stats
  if (stats) {
    parts.push(pagesLabel(stats.total_urls))
    parts.push(`${formatCount(stats.cwv.measured)} Core Web Vitals-${stats.cwv.measured === 1 ? "meting" : "metingen"}`)
  }
  return parts.join(" · ")
}

/**
 * Scanregel van fase 1 (boven de tabs): status van de gekozen scan, de knoppen "Meer" en "Nieuwe scan", de
 * voortgang van een lopende scan, vaste meldingen (scanner tegengehouden, mislukt) en onderaan de
 * aanvullende controles (browsercontrole en AI-beoordeling).
 */
export function ScanRegel({
  scans,
  scan,
  selectedId,
  onSelectScan,
  busy,
  anyRunning,
  error,
  pollingFailed,
  onStartScan,
  onCancelScan,
  onDeleteScan,
  browserCheck,
  onChooseAiReviewPages,
}: ScanRegelProps) {
  const [dialogOpen, setDialogOpen] = useState(false)

  const dialog = (
    <NewScanDialog key={dialogOpen ? "open" : "closed"} open={dialogOpen} onOpenChange={setDialogOpen} busy={busy} onStart={onStartScan} />
  )
  const errorRow = error ? (
    <div role="alert" className="flex items-start gap-2 border-t px-5 py-3 text-[13px] text-red-700 dark:text-red-400">
      <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <span>{error}</span>
    </div>
  ) : null
  const pollingRow = pollingFailed ? (
    <div className="border-t px-5 py-3">
      <PollingFailedNotice failing />
    </div>
  ) : null

  // Nog geen scan: lege staat met de knop om de eerste te starten.
  if (scans !== null && scans.length === 0) {
    return (
      <section className="min-w-0 rounded-xl border bg-card">
        <div className="flex flex-wrap items-center gap-x-6 gap-y-3 px-5 py-4">
          <div className="min-w-0 flex-1">
            <p className="flex items-center gap-2 text-[15px] font-semibold">
              <Dot tone="muted" />
              Nog geen nulmeting voor deze klant
            </p>
            <p className="mt-0.5 text-[13px] text-muted-foreground">
              De nulmeting haalt de sitemap op, maakt een inventaris van alle pagina&apos;s, meet de Core Web Vitals en
              controleert de AI-vindbaarheid. De AI-agent schrijft er een rapport met actiepunten bij.
            </p>
          </div>
          <Button onClick={() => setDialogOpen(true)} disabled={busy}>
            Eerste scan starten
          </Button>
        </div>
        {errorRow}
        {dialog}
      </section>
    )
  }

  // Scanlijst of scan nog aan het laden.
  if (scans === null || !scan) {
    return (
      <section className="min-w-0 rounded-xl border bg-card">
        <p className="px-5 py-4 text-[13px] text-muted-foreground" aria-busy={!error}>
          {error ? "De scan kon niet worden geladen." : "Laden…"}
        </p>
        {errorRow}
      </section>
    )
  }

  const running = isActive(scan.status)
  const blocked = running ? null : scanBlockedInfo(scan)
  // Tijdens een lopende scan staan alle meldingen al onder de voortgangsbalk (ScanProgress).
  const warnings = running ? [] : otherScanWarnings(scan)
  const status =
    scan.status === "completed" && blocked
      ? { tone: "amber" as DotTone, label: "Scan voltooid, maar de site hield de scanner deels tegen" }
      : STATUS_LINE[scan.status]

  const menuItems: ActionMenuItem[] = [{ heading: "Scangeschiedenis" }]
  for (const s of scans) {
    menuItems.push({
      label: `${formatDateTime(s.created_at)} · ${STATUS_LABELS[s.status]}`,
      current: s.id === selectedId,
      onSelect: () => onSelectScan(s.id),
    })
  }
  if (scan.status === "completed") {
    menuItems.push(
      { separator: true },
      {
        label: "Inventaris (CSV)",
        icon: <Download aria-hidden="true" />,
        href: `${API_BASE}/scans/${scan.id}/export?kind=inventory`,
      },
      {
        label: "Actiepunten (CSV)",
        icon: <Download aria-hidden="true" />,
        href: `${API_BASE}/scans/${scan.id}/export?kind=issues`,
      }
    )
  }
  menuItems.push(
    { separator: true },
    {
      label: "Scan verwijderen",
      icon: <Trash2 aria-hidden="true" />,
      danger: true,
      disabled: running || busy,
      title: running ? "Annuleer eerst de lopende scan." : undefined,
      onSelect: onDeleteScan,
    }
  )

  const showBrowserCheck = scan.status === "completed" && scan.browser_check !== undefined
  const showAiReview = scan.status === "completed" && scan.ai_review_available !== undefined

  return (
    <section className="min-w-0 overflow-hidden rounded-xl border bg-card">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3 px-5 py-4">
        <div className="min-w-0 flex-1 basis-64">
          <p className="flex items-center gap-2 text-[15px] font-semibold">
            {running ? (
              <>
                <Loader2 className="size-4 shrink-0 animate-spin text-muted-foreground" aria-hidden="true" />
                Scan loopt
              </>
            ) : (
              <>
                <Dot tone={status?.tone ?? "muted"} />
                {status?.label ?? STATUS_LABELS[scan.status]}
              </>
            )}
          </p>
          <p className="mt-0.5 text-[13px] text-muted-foreground">{scanFacts(scan)}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <ActionMenu label="Meer" items={menuItems} className="max-h-[70vh] w-72 overflow-y-auto" />
          {running && (
            <Button variant="outline" onClick={onCancelScan} disabled={busy}>
              <Square aria-hidden="true" /> Annuleren
            </Button>
          )}
          <Button
            onClick={() => setDialogOpen(true)}
            disabled={busy || anyRunning}
            title={anyRunning ? "Er loopt al een scan voor deze klant." : undefined}
          >
            {scan.status === "failed" && !anyRunning ? "Opnieuw proberen" : "Nieuwe scan"}
          </Button>
        </div>
      </div>

      {running && (
        <div className="px-5 pb-4">
          <ScanProgress scan={scan} bare />
        </div>
      )}

      {scan.status === "failed" && (
        <div role="alert" className="flex items-start gap-2 border-t px-5 py-3 text-[13px] text-red-700 dark:text-red-400">
          <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span>Scan mislukt: {scan.error_message ?? "onbekende fout"}</span>
        </div>
      )}

      {/* Scanner tegengehouden: vaste regel, niet weg te klikken (de cijfers zijn dan niet compleet). */}
      {blocked && (
        <div
          role="status"
          className="flex items-start gap-2.5 border-t border-amber-200 bg-amber-50 px-5 py-3 text-[13px] text-amber-950 dark:border-amber-500/30 dark:bg-amber-900/20 dark:text-amber-100"
        >
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-amber-600 dark:text-amber-400" aria-hidden="true" />
          <div className="min-w-0 space-y-1">
            {blocked.pages !== null && (
              <p className="font-medium">
                De site hield de scanner tegen bij{" "}
                {blocked.total ? `${formatCount(blocked.pages)} van de ${pagesLabel(blocked.total)}` : pagesLabel(blocked.pages)}
                . De cijfers hieronder zijn daardoor niet compleet.
              </p>
            )}
            {blocked.text && <p>{blocked.text}</p>}
            <p>
              Waarschijnlijk een firewall of bot-protectie. Laat de scanner daar toe (of vraag de hoster dat te doen) en
              start daarna een nieuwe scan.
            </p>
          </div>
        </div>
      )}

      {warnings.length > 0 && (
        <Collapsible className="group/warnings border-t">
          <CollapsibleTrigger className="flex w-full items-center gap-2 px-5 py-2.5 text-left text-[13px] text-muted-foreground hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none">
            <Dot tone="amber" />
            <span className="flex-1">
              {warnings.length === 1 ? "1 melding van de scan" : `${warnings.length} meldingen van de scan`}
            </span>
            <ChevronDown
              className="size-4 transition-transform group-data-[state=open]/warnings:rotate-180"
              aria-hidden="true"
            />
          </CollapsibleTrigger>
          <CollapsibleContent>
            <ul className="list-disc space-y-1 px-5 pb-3 pl-10 text-[13px]">
              {warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          </CollapsibleContent>
        </Collapsible>
      )}

      {pollingRow}
      {errorRow}

      {(showBrowserCheck || showAiReview) && (
        <div className="flex flex-wrap items-start gap-x-8 gap-y-2 border-t bg-[#f9fafb] px-5 py-3 dark:bg-muted/40">
          <SectionLabel className="pt-0.5">Aanvullende controles</SectionLabel>
          {showBrowserCheck && (
            <BrowserCheckStatus
              check={scan.browser_check ?? null}
              busy={browserCheck.busy}
              notice={browserCheck.notice}
              onStart={browserCheck.onStart}
            />
          )}
          {showAiReview && (
            <AiReviewStatus
              review={scan.ai_review ?? null}
              available={scan.ai_review_available}
              onChoosePages={onChooseAiReviewPages}
            />
          )}
        </div>
      )}

      {dialog}
    </section>
  )
}
