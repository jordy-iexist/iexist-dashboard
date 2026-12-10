"use client"

import { ArrowRight, Check, ChevronDown, CircleAlert, Copy, Download, Loader2, Printer, Square, Trash2 } from "lucide-react"

import { Button } from "@/components/ui/button"
import { shortDate } from "@/components/livegang/scan/GeoScanRegel"
import { ActionMenu, Dot, type ActionMenuItem, type DotTone } from "@/components/livegang/scan/ui"
import { isActive, PollingFailedNotice, QUARTERLY_STEPS } from "@/components/livegang/shared"
import {
  formatDateTime,
  periodLabel,
  STATUS_LABELS,
  type LaunchScanDetail,
  type QuarterlyChecklist,
  type ScanStatus,
} from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

/** Namen van de stappen van de kwartaalscan, zoals in de scanregel. */
const QUARTERLY_STEP_LABELS: Partial<Record<ScanStatus, string>> = {
  pending: "in de wachtrij",
  discovering: "pagina's zoeken",
  inventory: "nulmeting herhalen",
  fetching: "schema valideren",
  checking: "vergelijken met de vorige ronde",
  analyzing: "conceptrapport schrijven",
}

function capitalize(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1)
}

/** Zin met een punt erachter (behalve als hij al op een leesteken eindigt). */
function sentence(text: string): string {
  const trimmed = text.trim()
  return /[.!?]$/.test(trimmed) ? trimmed : `${trimmed}.`
}

function timeOf(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleTimeString("nl-NL", { hour: "2-digit", minute: "2-digit" })
}

/** Voortgang van een lopende kwartaalscan: balk over de vijf stappen en de stappen eronder. */
function QuarterlyProgress({ scan }: { scan: LaunchScanDetail }) {
  const index = QUARTERLY_STEPS.indexOf(scan.status)
  const counting = (scan.status === "inventory" || scan.status === "fetching") && scan.total_urls > 0
  const fraction = counting ? Math.min(1, scan.inventoried_urls / scan.total_urls) : 0
  const pct = index < 0 ? 4 : Math.max(4, ((index + fraction) / QUARTERLY_STEPS.length) * 100)
  return (
    <>
      <div className="px-5 pb-4">
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted" aria-hidden="true">
          <div className="h-full rounded-full bg-[#344054] transition-all dark:bg-foreground/70" style={{ width: `${pct}%` }} />
        </div>
        {counting && (
          <p className="mt-2 text-xs text-muted-foreground tabular-nums">
            {scan.inventoried_urls} / {scan.total_urls} pagina&apos;s
          </p>
        )}
      </div>
      <ol className="flex flex-wrap gap-x-8 gap-y-1 border-t bg-[#f9fafb] px-5 py-2.5 text-[13px] dark:bg-muted/40">
        {QUARTERLY_STEPS.map((step, i) => (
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
            {i + 1} {capitalize(QUARTERLY_STEP_LABELS[step] ?? STATUS_LABELS[step])}
          </li>
        ))}
      </ol>
    </>
  )
}

/** Regel onder de scanregel: tekst links, eventueel een actie rechts. */
function NoticeRow({
  children,
  action,
  tone = "muted",
}: {
  children: React.ReactNode
  action?: { label: string; onClick: () => void }
  tone?: "muted" | "warning"
}) {
  return (
    <div
      role="status"
      className={cn(
        "flex flex-wrap items-center gap-x-4 gap-y-2 border-t px-5 py-3 text-[13px]",
        tone === "muted" ? "bg-[#f9fafb] dark:bg-muted/40" : "bg-[#f9fafb] text-muted-foreground dark:bg-muted/40"
      )}
    >
      {tone === "warning" && <Dot tone="amber" />}
      <span className="min-w-0 flex-1">{children}</span>
      {action && (
        <button
          type="button"
          onClick={action.onClick}
          className="inline-flex shrink-0 items-center gap-1.5 font-medium text-foreground hover:text-primary focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
        >
          {action.label} <ArrowRight className="size-4" aria-hidden="true" />
        </button>
      )}
    </div>
  )
}

/** Keuze van de ronde, links in de scanregel; een gewone `<select>` in de opmaak van een knop. */
function RondeSelect({
  checklist,
  disabled,
  onSelect,
}: {
  checklist: QuarterlyChecklist
  disabled: boolean
  onSelect: (period: string | null) => void
}) {
  return (
    <label
      className={cn(
        "relative inline-flex h-9 shrink-0 items-center gap-1.5 rounded-lg border bg-card pr-8 pl-3 text-[13px] font-medium focus-within:ring-[3px] focus-within:ring-ring/50",
        disabled && "opacity-60"
      )}
    >
      <span>Ronde {checklist.period_label}</span>
      <ChevronDown className="pointer-events-none absolute right-2.5 size-4 text-muted-foreground" aria-hidden="true" />
      <select
        aria-label="Ronde"
        value={checklist.period}
        disabled={disabled}
        onChange={(e) => onSelect(e.target.value === checklist.current_period ? null : e.target.value)}
        className="absolute inset-0 size-full cursor-pointer opacity-0 disabled:cursor-not-allowed"
      >
        {checklist.periods.map((option) => (
          <option key={option.period} value={option.period}>
            {option.label}
            {option.period === checklist.current_period ? " (huidig)" : ""}
            {option.scanned ? "" : " · niet gescand"}
          </option>
        ))}
      </select>
    </label>
  )
}

export type QuarterlyScanRegelProps = {
  /** Checklist van de bekeken ronde; null zolang die laadt. */
  checklist: QuarterlyChecklist | null
  /** Nieuwste kwartaalscan (ook lopend of mislukt); null = nog nooit gescand; undefined = nog aan het laden. */
  latest: LaunchScanDetail | null | undefined
  /** Ronde waar de vorige gescande ronde vóór de huidige bij hoort (voor "nog niet gescand"). */
  previousPeriod: string | null
  /** Korte naam van de basis van de vergelijking ("Q3 2026" of "de nulmeting"). */
  base: string | null
  /** Search Console en/of Bing ontbreken in de voltooide scan van deze ronde. */
  missing: { searchConsole: boolean; bing: boolean }
  /** Meldingen van de voltooide scan van deze ronde. */
  warnings: string[]
  hasReport: boolean
  busy: boolean
  error: string | null
  pollingFailed: boolean
  csvHref: string | null
  printHref: string
  onSelectPeriod: (period: string | null) => void
  onStart: () => void
  onCancel: () => void
  /** null = er is niets te verwijderen. */
  onDelete: (() => void) | null
  onCopyReport: () => void
  onOpenSettings: () => void
}

/**
 * Scanregel van fase 4 (boven de tabs): links de ronde, dan de status met een regel feiten, rechts "Meer" en
 * "Nieuwe scan" (of "Start ronde Qx"). Eronder de voortgang van een lopende scan en de meldingen: een eerdere
 * ronde bekijken, ontbrekende koppelingen en de meldingen van de scan.
 */
export function QuarterlyScanRegel({
  checklist,
  latest,
  previousPeriod,
  base,
  missing,
  warnings,
  hasReport,
  busy,
  error,
  pollingFailed,
  csvHref,
  printHref,
  onSelectPeriod,
  onStart,
  onCancel,
  onDelete,
  onCopyReport,
  onOpenSettings,
}: QuarterlyScanRegelProps) {
  const errorRow = error ? (
    <div role="alert" className="flex items-start gap-2 border-t px-5 py-3 text-[13px] text-red-700 dark:text-red-400">
      <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <span>{error}</span>
    </div>
  ) : null

  if (latest === undefined || !checklist) {
    return (
      <section className="min-w-0 rounded-xl border bg-card">
        <p className="px-5 py-4 text-[13px] text-muted-foreground" aria-busy={!error}>
          {error ? "De kwartaalscan kon niet worden geladen." : "Laden…"}
        </p>
        {errorRow}
      </section>
    )
  }

  const running = !!latest && isActive(latest.status)
  const current = checklist.current_period
  const currentLabel = periodLabel(current)
  const viewingCurrent = checklist.period === current
  const completed = checklist.scan
  // Mislukt of geannuleerd telt alleen als de nieuwste scan bij de bekeken (huidige) ronde hoort.
  const latestHere = !!latest && viewingCurrent && (latest.period ?? current) === current
  const previousHere = completed && latest && completed.id !== latest.id ? completed : null
  const previousText = previousHere
    ? ` Hieronder staat nog de vorige scan van deze ronde (${shortDate(previousHere.completed_at ?? previousHere.created_at)}).`
    : ""
  const pointsText = `${checklist.done} van ${checklist.total} punten afgerond`

  let tone: DotTone | "ring" = "muted"
  let title: string
  let facts: string
  let primary: { label: string; onClick: () => void } | null = null

  if (running && latest) {
    const index = QUARTERLY_STEPS.indexOf(latest.status)
    title = `Scan loopt: ${QUARTERLY_STEP_LABELS[latest.status] ?? STATUS_LABELS[latest.status].toLowerCase()}`
    facts = [
      `Gestart om ${timeOf(latest.created_at)}`,
      index >= 0 ? `stap ${index + 1} van ${QUARTERLY_STEPS.length}` : null,
      "de Checklist blijft bruikbaar",
    ]
      .filter(Boolean)
      .join(" · ")
  } else if (latestHere && latest?.status === "failed") {
    tone = "red"
    title = "Scan mislukt"
    facts = `${sentence(latest.error_message ?? "Onbekende fout")}${previousText}`
    primary = { label: "Opnieuw proberen", onClick: onStart }
  } else if (latestHere && latest?.status === "canceled") {
    title = "Scan geannuleerd"
    facts = `Geannuleerd op ${formatDateTime(latest.updated_at)}.${previousText}`
    primary = { label: completed ? "Nieuwe scan" : `Start ronde ${currentLabel}`, onClick: onStart }
  } else if (completed) {
    tone = "green"
    title = "Scan voltooid"
    facts = [
      `Gescand op ${formatDateTime(completed.completed_at ?? completed.created_at)}`,
      viewingCurrent ? (base ? `vergeleken met ${base}` : null) : pointsText,
    ]
      .filter(Boolean)
      .join(" · ")
    if (viewingCurrent) primary = { label: "Nieuwe scan", onClick: onStart }
  } else if (viewingCurrent) {
    tone = "ring"
    title = `${checklist.period_label} is nog niet gescand`
    facts = previousPeriod
      ? `De vorige ronde was ${periodLabel(previousPeriod)}. De scan vergelijkt daarmee: AI-vindbaarheid, posities, Search Console en backlinks.`
      : "De scan vergelijkt met de nulmeting: AI-vindbaarheid, posities, Search Console en backlinks."
    primary = { label: `Start ronde ${currentLabel}`, onClick: onStart }
  } else {
    tone = "ring"
    title = `${checklist.period_label} is niet gescand`
    facts = `Er is in deze ronde geen kwartaalscan gedaan. ${pointsText}.`
  }

  const menuItems: ActionMenuItem[] = []
  if (csvHref) menuItems.push({ label: "Checklist (CSV)", icon: <Download aria-hidden="true" />, href: csvHref })
  menuItems.push({ label: "Printversie / PDF", icon: <Printer aria-hidden="true" />, href: printHref, newTab: true })
  if (hasReport) menuItems.push({ label: "Conceptrapport kopiëren", icon: <Copy aria-hidden="true" />, onSelect: onCopyReport })
  if (onDelete) {
    menuItems.push(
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
  }

  const showMenu = !running && (completed !== null || !!onDelete)
  const missingText =
    missing.searchConsole && missing.bing
      ? "Search Console en Bing Webmaster zijn niet gekoppeld. Klikken, indexstatus, sitemaps en de Bing-index ontbreken in de vergelijking; die punten kun je alleen zelf afvinken."
      : missing.searchConsole
        ? "Search Console is niet gekoppeld. Klikken, indexstatus en sitemaps ontbreken in de vergelijking; dat punt kun je alleen zelf afvinken."
        : missing.bing
          ? "Bing Webmaster is niet gekoppeld. Crawlfouten en de Bing-index ontbreken in de vergelijking; dat punt kun je alleen zelf afvinken."
          : null

  return (
    <section className="min-w-0 overflow-hidden rounded-xl border bg-card">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-3 px-5 py-4">
        <RondeSelect checklist={checklist} disabled={running || busy} onSelect={onSelectPeriod} />
        <div className="min-w-0 flex-1 basis-64">
          <p className="flex items-center gap-2 text-[15px] font-semibold">
            {running ? (
              <Loader2 className="size-4 shrink-0 animate-spin text-muted-foreground" aria-hidden="true" />
            ) : tone === "ring" ? (
              <span className="inline-block size-2 shrink-0 rounded-full border border-[#98a2b3]" aria-hidden="true" />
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
              {showMenu && <ActionMenu label="Meer" items={menuItems} />}
              {primary && (
                <Button onClick={primary.onClick} disabled={busy}>
                  {busy && <Loader2 className="animate-spin" aria-hidden="true" />}
                  {primary.label}
                </Button>
              )}
            </>
          )}
        </div>
      </div>

      {running && latest && <QuarterlyProgress scan={latest} />}

      {!viewingCurrent && !running && (
        <NoticeRow action={{ label: `Naar ${currentLabel}`, onClick: () => onSelectPeriod(null) }}>
          Je bekijkt {checklist.period_label}. Afvinken geldt voor die ronde; een nieuwe scan hoort bij {currentLabel}.
        </NoticeRow>
      )}

      {!running && completed && missingText && (
        <NoticeRow action={{ label: "Koppelen in Instellingen", onClick: onOpenSettings }}>{missingText}</NoticeRow>
      )}

      {!running &&
        warnings.map((warning) => (
          <NoticeRow key={warning} tone="warning">
            {warning}
          </NoticeRow>
        ))}

      {pollingFailed && (
        <div className="border-t px-5 py-3">
          <PollingFailedNotice failing />
        </div>
      )}
      {errorRow}
    </section>
  )
}
