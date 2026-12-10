"use client"

import { AlertTriangle, Check, ChevronDown, CircleAlert, Download, Loader2, Printer, Square, Trash2 } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { ActionMenu, Dot, type ActionMenuItem, type DotTone } from "@/components/livegang/scan/ui"
import { GEO_STEPS, isActive, PollingFailedNotice } from "@/components/livegang/shared"
import { formatDateTime, STATUS_LABELS, type LaunchScan, type LaunchScanDetail, type ScanStatus } from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

/** Namen van de stappen van de GEO-scan, zoals in de scanregel. */
const GEO_STEP_LABELS: Partial<Record<ScanStatus, string>> = {
  pending: "in de wachtrij",
  fetching: "gegevens ophalen",
  linking: "links leggen",
  checking: "controles uitvoeren",
  analyzing: "AI-rapport schrijven",
}

/** Zin met een punt erachter (behalve als hij al op een leesteken eindigt). */
function sentence(text: string): string {
  const trimmed = text.trim()
  return /[.!?]$/.test(trimmed) ? trimmed : `${trimmed}.`
}

function capitalize(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1)
}

/** "10 dec" (zonder jaar als het dit jaar is). */
export function shortDate(value: string | null | undefined): string | null {
  if (!value) return null
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return null
  const sameYear = date.getFullYear() === new Date().getFullYear()
  return date.toLocaleDateString("nl-NL", sameYear ? { day: "numeric", month: "short" } : { day: "numeric", month: "short", year: "numeric" })
}

function timeOf(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleTimeString("nl-NL", { hour: "2-digit", minute: "2-digit" })
}

/** Voortgang van een lopende GEO-scan: balk over de vier stappen en de stappen eronder. */
function GeoProgress({ scan }: { scan: LaunchScanDetail }) {
  const index = GEO_STEPS.indexOf(scan.status)
  const fraction =
    scan.status === "fetching" && scan.total_urls > 0 ? Math.min(1, scan.inventoried_urls / scan.total_urls) : 0
  const pct = index < 0 ? 4 : Math.max(4, ((index + fraction) / GEO_STEPS.length) * 100)
  return (
    <>
      <div className="px-5 pb-4">
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted" aria-hidden="true">
          <div className="h-full rounded-full bg-[#344054] transition-all dark:bg-foreground/70" style={{ width: `${pct}%` }} />
        </div>
        {scan.status === "fetching" && scan.total_urls > 0 && (
          <p className="mt-2 text-xs text-muted-foreground tabular-nums">
            {scan.inventoried_urls} / {scan.total_urls} pagina&apos;s opgehaald
          </p>
        )}
      </div>
      <ol className="flex flex-wrap gap-x-8 gap-y-1 border-t bg-[#f9fafb] px-5 py-2.5 text-[13px] dark:bg-muted/40">
        {GEO_STEPS.map((step, i) => (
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
            {i + 1} {capitalize(GEO_STEP_LABELS[step] ?? STATUS_LABELS[step])}
          </li>
        ))}
      </ol>
      {scan.warnings && scan.warnings.length > 0 && (
        <ul className="list-disc space-y-1 border-t px-5 py-3 pl-10 text-[13px] text-muted-foreground">
          {scan.warnings.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}
    </>
  )
}

export type GeoScanRegelProps = {
  /** Nieuwste GEO-scan (ook lopend of mislukt); null = nog nooit gescand; undefined = nog aan het laden. */
  latest: LaunchScanDetail | null | undefined
  /** De laatste voltooide scan waar de checklist op staat; null = geen. */
  completedScan: LaunchScan | null
  /** Webshop volgens de checklist; null = onbekend. */
  isWebshop: boolean | null
  /** Datum (kort) van de nulmeting waar de voltooide scan op bouwt. */
  sourceDate: string | null
  /** Er is een nieuwere nulmeting dan die van de voltooide scan; met de datum daarvan. */
  stale: { newerDate: string | null } | null
  /** Meldingen van de voltooide scan. */
  warnings: string[]
  busy: boolean
  error: string | null
  pollingFailed: boolean
  csvHref: string | null
  printHref: string
  onNewScan: () => void
  onCancel: () => void
  onDelete: () => void
}

/**
 * Scanregel van fase 2 (boven de tabs), in de stijl van fase 1: status met stip, een regel feiten, de knoppen
 * "Meer" en "Nieuwe scan", de voortgang van een lopende scan en de staten verouderd, mislukt en nog geen scan.
 */
export function GeoScanRegel({
  latest,
  completedScan,
  isWebshop,
  sourceDate,
  stale,
  warnings,
  busy,
  error,
  pollingFailed,
  csvHref,
  printHref,
  onNewScan,
  onCancel,
  onDelete,
}: GeoScanRegelProps) {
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

  // Nog geen scan: handmatige punten kun je al afvinken.
  if (latest === null) {
    return (
      <section className="min-w-0 rounded-xl border bg-card">
        <div className="flex flex-wrap items-center gap-x-6 gap-y-3 px-5 py-4">
          <div className="min-w-0 flex-1">
            <p className="flex items-center gap-2 text-[15px] font-semibold">
              <Dot tone="muted" />
              Nog geen GEO-scan voor deze klant
            </p>
            <p className="mt-0.5 text-[13px] text-muted-foreground">
              De scan controleert sitemaps, schema, entiteit, crawlbaarheid en AI-bots op basis van de nulmeting. De
              handmatige punten in de Checklist kun je nu al afvinken.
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
  const previous = completedScan && completedScan.id !== latest.id ? completedScan : null
  const previousText = previous
    ? ` Hieronder staat nog de vorige scan van ${shortDate(previous.completed_at ?? previous.created_at)}.`
    : ""

  let tone: DotTone = "muted"
  let title: string = STATUS_LABELS[latest.status]
  let facts: string
  if (running) {
    const index = GEO_STEPS.indexOf(latest.status)
    title = `Scan loopt: ${GEO_STEP_LABELS[latest.status] ?? STATUS_LABELS[latest.status].toLowerCase()}`
    facts = [
      `Gestart om ${timeOf(latest.created_at)}`,
      index >= 0 ? `stap ${index + 1} van ${GEO_STEPS.length}` : null,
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
    facts = `${stale.newerDate ? `Op ${stale.newerDate}` : "Sindsdien"} is een nieuwe nulmeting gedaan. Deze checklist gaat nog uit van die${sourceDate ? ` van ${sourceDate}` : ""}.`
  } else {
    tone = "green"
    title = "Scan voltooid"
    facts = [
      `Gescand op ${formatDateTime(latest.completed_at ?? latest.created_at)}`,
      sourceDate ? `op basis van de nulmeting van ${sourceDate}` : null,
      isWebshop === null ? null : isWebshop ? "webshop" : "geen webshop",
    ]
      .filter(Boolean)
      .join(" · ")
  }

  const menuItems: ActionMenuItem[] = []
  if (csvHref) menuItems.push({ label: "Checklist downloaden (CSV)", icon: <Download aria-hidden="true" />, href: csvHref })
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

  return (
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
              <Square aria-hidden="true" /> Annuleren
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

      {running && <GeoProgress scan={latest} />}

      {/* Verouderd: vaste regel met de knop om opnieuw te scannen. */}
      {!running && stale && latest.status === "completed" && (
        <div
          role="status"
          className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-amber-200 bg-amber-50 px-5 py-3 text-[13px] text-amber-950 dark:border-amber-500/30 dark:bg-amber-900/20 dark:text-amber-100"
        >
          <AlertTriangle className="size-4 shrink-0 text-amber-600 dark:text-amber-400" aria-hidden="true" />
          <span className="min-w-0 flex-1">
            Scan opnieuw om de checklist bij te werken. Afgevinkte punten en notities blijven staan.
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

      {!running && warnings.length > 0 && (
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
    </section>
  )
}
