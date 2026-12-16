"use client"

import { AlertTriangle, Check, CircleAlert, Download, Loader2, Printer, Square, Trash2 } from "lucide-react"

import { Button } from "@/components/ui/button"
import { plural } from "@/components/livegang/scan/content-logic"
import { shortDate } from "@/components/livegang/scan/GeoScanRegel"
import { ActionMenu, Dot, type ActionMenuItem, type DotTone } from "@/components/livegang/scan/ui"
import { CONTENT_STEPS, isActive, PollingFailedNotice } from "@/components/livegang/shared"
import { formatDateTime, STATUS_LABELS, type LaunchScan, type LaunchScanDetail, type ScanStatus } from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

/** Namen van de stappen van de content-scan, zoals in de scanregel. */
const CONTENT_STEP_LABELS: Partial<Record<ScanStatus, string>> = {
  pending: "in de wachtrij",
  fetching: "pagina's ophalen",
  linking: "links controleren",
  checking: "regels controleren",
}

function sentence(text: string): string {
  const trimmed = text.trim()
  return /[.!?]$/.test(trimmed) ? trimmed : `${trimmed}.`
}

function capitalize(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1)
}

function timeOf(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleTimeString("nl-NL", { hour: "2-digit", minute: "2-digit" })
}

function Bar({ pct }: { pct: number }) {
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted" aria-hidden="true">
      <div
        className="h-full rounded-full bg-[#344054] transition-all dark:bg-foreground/70"
        style={{ width: `${Math.max(4, Math.min(100, pct))}%` }}
      />
    </div>
  )
}

/** Voortgang van een lopende content-scan: balk over de drie stappen en de stappen eronder. */
function ScanSteps({ scan }: { scan: LaunchScanDetail }) {
  const index = CONTENT_STEPS.indexOf(scan.status)
  const fraction =
    scan.status === "fetching" && scan.total_urls > 0 ? Math.min(1, scan.inventoried_urls / scan.total_urls) : 0
  const pct = index < 0 ? 4 : ((index + fraction) / CONTENT_STEPS.length) * 100
  return (
    <>
      <div className="px-5 pb-4">
        <Bar pct={pct} />
        {scan.status === "fetching" && scan.total_urls > 0 && (
          <p className="mt-2 text-xs text-muted-foreground tabular-nums">
            {scan.inventoried_urls} / {scan.total_urls} pagina&apos;s opgehaald
          </p>
        )}
      </div>
      <ol className="flex flex-wrap gap-x-8 gap-y-1 border-t bg-[#f9fafb] px-5 py-2.5 text-[13px] dark:bg-muted/40">
        {CONTENT_STEPS.map((step, i) => (
          <li
            key={step}
            className={cn(
              "inline-flex items-center gap-1.5",
              i < index && "text-foreground",
              i === index && "font-semibold text-foreground",
              (index < 0 || i > index) && "text-muted-foreground"
            )}
          >
            {i < index && <Check className="size-3.5 text-[#0ca30c]" aria-hidden="true" />}
            {i + 1} {capitalize(CONTENT_STEP_LABELS[step] ?? STATUS_LABELS[step])}
          </li>
        ))}
      </ol>
    </>
  )
}

/** Voortgang van de AI-analyse: pagina's van deze analyse die klaar zijn. */
export type AnalysisProgress = {
  /** Pagina's in deze analyse (0 = onbekend, bijv. alleen nieuwe content of na herladen). */
  total: number
  done: number
  /** Pagina's die nu nog in de wachtrij staan of geanalyseerd worden. */
  pending: number
}

export type ContentScanRegelProps = {
  /** Nieuwste content-scan (ook lopend of mislukt); null = nog nooit gescand; undefined = nog aan het laden. */
  latest: LaunchScanDetail | null | undefined
  /** De scan waar de checklist op staat (voltooid, of in AI-analyse); null = geen. */
  completedScan: LaunchScan | null
  /** De AI-analyse draait op de voltooide scan: de resultaten blijven zichtbaar. */
  analysing: boolean
  analysis: AnalysisProgress
  pagesFetched: number | null
  pagesAnalysed: number | null
  /** Datum (kort) van de nulmeting waar de voltooide scan op bouwt. */
  sourceDate: string | null
  /** Er is een nieuwere nulmeting dan die van de voltooide scan; met de datum daarvan. */
  stale: { newerDate: string | null } | null
  /** Meldingen van de voltooide scan. */
  warnings: string[]
  busy: boolean
  error: string | null
  pollingFailed: boolean
  checklistCsvHref: string | null
  suggestionsCsvHref: string | null
  printHref: string
  onNewScan: () => void
  onCancel: () => void
  onDelete: () => void
}

/**
 * Scanregel van fase 3 (boven de tabs), in de stijl van fase 2: status met stip, een regel feiten, de knoppen
 * "Meer" en "Nieuwe scan", de voortgang van een lopende scan of AI-analyse, de staten verouderd, mislukt,
 * geannuleerd en nog geen scan, en eronder (niet wegklikbaar) de meldingen van de scan.
 */
export function ContentScanRegel({
  latest,
  completedScan,
  analysing,
  analysis,
  pagesFetched,
  pagesAnalysed,
  sourceDate,
  stale,
  warnings,
  busy,
  error,
  pollingFailed,
  checklistCsvHref,
  suggestionsCsvHref,
  printHref,
  onNewScan,
  onCancel,
  onDelete,
}: ContentScanRegelProps) {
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

  if (latest === undefined) {
    return (
      <section className="min-w-0 rounded-xl border bg-card">
        <p className="px-5 py-4 text-[13px] text-muted-foreground" aria-busy={!error}>
          {error ? "De scan kon niet worden geladen." : "Laden…"}
        </p>
        {errorRow}
      </section>
    )
  }

  if (latest === null) {
    return (
      <section className="min-w-0 rounded-xl border bg-card">
        <div className="flex flex-wrap items-center gap-x-6 gap-y-3 px-5 py-4">
          <div className="min-w-0 flex-1">
            <p className="flex items-center gap-2 text-[15px] font-semibold">
              <Dot tone="muted" />
              Nog geen content-scan voor deze klant
            </p>
            <p className="mt-0.5 text-[13px] text-muted-foreground">
              De scan haalt alle pagina&apos;s opnieuw op en controleert meta&apos;s, koppen, FAQ, afbeeldingen en
              interne links. De handmatige punten in de Checklist kun je nu al afvinken.
            </p>
          </div>
          <Button onClick={onNewScan} disabled={busy}>
            Scan starten
          </Button>
        </div>
        {errorRow}
      </section>
    )
  }

  const running = isActive(latest.status)
  const scanning = running && !analysing
  const previous = completedScan && completedScan.id !== latest.id ? completedScan : null
  const previousText = previous
    ? ` Hieronder staat nog de vorige scan van ${shortDate(previous.completed_at ?? previous.created_at)}.`
    : ""

  let tone: DotTone = "muted"
  let title: string = STATUS_LABELS[latest.status]
  let facts: string
  // Geen pagina's meer bezig: de worker werkt nog de contentgap en het rapport bij.
  const pagesDone = analysis.pending === 0 && (analysis.total === 0 || analysis.done >= analysis.total)
  if (analysing && pagesDone) {
    title = "Pagina's geanalyseerd · contentgap en rapport worden bijgewerkt"
    facts = "Dit duurt meestal een à twee minuten · de voorstellen per pagina staan al klaar"
  } else if (analysing) {
    title =
      analysis.total > 0
        ? `AI-analyse loopt: ${analysis.done} van ${plural(analysis.total, "pagina", "pagina's")} klaar`
        : analysis.pending > 0
          ? `AI-analyse loopt: nog ${plural(analysis.pending, "pagina", "pagina's")}`
          : "AI-analyse loopt"
    facts = "Voorstellen verschijnen per pagina zodra die klaar is · de resultaten van de scan blijven zichtbaar"
  } else if (scanning) {
    const index = CONTENT_STEPS.indexOf(latest.status)
    title = `Scan loopt: ${CONTENT_STEP_LABELS[latest.status] ?? STATUS_LABELS[latest.status].toLowerCase()}`
    facts = [
      `Gestart om ${timeOf(latest.created_at)}`,
      index >= 0 ? `stap ${index + 1} van ${CONTENT_STEPS.length}` : null,
      "de Checklist blijft bruikbaar",
    ]
      .filter(Boolean)
      .join(" · ")
  } else if (latest.status === "failed") {
    tone = "red"
    title = "Scan mislukt"
    facts = `${sentence(latest.error_message ?? "Onbekende fout")}${previousText}`
  } else if (latest.status === "canceled") {
    title = "Scan geannuleerd"
    facts = `Geannuleerd op ${formatDateTime(latest.updated_at)}.${previousText}`
  } else if (stale) {
    tone = "amber"
    title = "Scan voltooid, maar op basis van een oudere nulmeting"
    facts = `${stale.newerDate ? `Op ${stale.newerDate}` : "Sindsdien"} is een nieuwe nulmeting gedaan. Deze scan gaat nog uit van die${sourceDate ? ` van ${sourceDate}` : ""}.`
  } else {
    tone = "green"
    title = "Scan voltooid"
    facts = [
      `Gescand op ${formatDateTime(latest.completed_at ?? latest.created_at)}`,
      pagesFetched !== null ? plural(pagesFetched, "pagina", "pagina's") : null,
      pagesAnalysed !== null ? `${pagesAnalysed.toLocaleString("nl-NL")} door AI geanalyseerd` : null,
    ]
      .filter(Boolean)
      .join(" · ")
  }

  const menuItems: ActionMenuItem[] = []
  if (checklistCsvHref) menuItems.push({ label: "Checklist (CSV)", icon: <Download aria-hidden="true" />, href: checklistCsvHref })
  if (suggestionsCsvHref) menuItems.push({ label: "Voorstellen (CSV)", icon: <Download aria-hidden="true" />, href: suggestionsCsvHref })
  menuItems.push(
    { label: "Printversie / PDF", icon: <Printer aria-hidden="true" />, href: printHref, newTab: true },
    { separator: true },
    {
      label: "Scan verwijderen",
      icon: <Trash2 aria-hidden="true" />,
      danger: true,
      disabled: running || busy,
      title: running ? "Annuleer eerst de lopende scan." : undefined,
      onSelect: onDelete,
    }
  )

  const analysisPct = pagesDone ? 100 : analysis.total > 0 ? (analysis.done / analysis.total) * 100 : 4

  return (
    <div className="space-y-3">
      <section className="min-w-0 overflow-hidden rounded-xl border bg-card">
        <div className="flex flex-wrap items-center gap-x-6 gap-y-3 px-5 py-4">
          <div className="min-w-0 flex-1 basis-64">
            <p className="flex items-center gap-2 text-[15px] font-semibold">
              {running ? (
                <Loader2 className="size-4 shrink-0 animate-spin text-muted-foreground" aria-hidden="true" />
              ) : (
                <Dot tone={tone} />
              )}
              {title}
            </p>
            <p className="mt-0.5 text-[13px] text-muted-foreground">{facts}</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {running ? (
              <Button variant="outline" onClick={onCancel} disabled={busy}>
                <Square aria-hidden="true" /> {analysing ? "Analyse stoppen" : "Annuleren"}
              </Button>
            ) : (
              <>
                <ActionMenu label="Meer" items={menuItems} />
                <Button onClick={onNewScan} disabled={busy}>
                  {latest.status === "failed" ? "Opnieuw proberen" : "Nieuwe scan"}
                </Button>
              </>
            )}
          </div>
        </div>

        {scanning && <ScanSteps scan={latest} />}
        {analysing && (
          <div className="px-5 pb-4">
            <Bar pct={analysisPct} />
          </div>
        )}

        {/* Verouderd: vaste regel met de knop om opnieuw te scannen. */}
        {!running && stale && latest.status === "completed" && (
          <div
            role="status"
            className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-amber-200 bg-amber-50 px-5 py-3 text-[13px] text-amber-950 dark:border-amber-500/30 dark:bg-amber-900/20 dark:text-amber-100"
          >
            <AlertTriangle className="size-4 shrink-0 text-amber-600 dark:text-amber-400" aria-hidden="true" />
            <span className="min-w-0 flex-1">
              Scan opnieuw om bij te werken. Afgevinkte punten en notities blijven staan; AI-voorstellen van de huidige
              scan gaan niet mee.
            </span>
            <button
              type="button"
              onClick={onNewScan}
              disabled={busy}
              className="font-medium underline underline-offset-2 hover:no-underline disabled:opacity-50"
            >
              Nu opnieuw scannen
            </button>
          </div>
        )}

        {pollingRow}
        {errorRow}
      </section>

      {/* Meldingen van de scan: onder de scanregel, niet wegklikbaar. */}
      {!scanning && warnings.length > 0 && (
        <section className="min-w-0 rounded-xl border bg-card px-5 py-4" role="status">
          <p className="flex items-center gap-2 text-[15px] font-semibold">
            <Dot tone="amber" />
            {warnings.length === 1 ? "1 melding van de scan" : `${warnings.length} meldingen van de scan`}
          </p>
          <ul className="mt-1 space-y-0.5 pl-4 text-[13px] text-muted-foreground">
            {warnings.map((w, index) => (
              <li key={`${index}-${w}`}>{w}</li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}
