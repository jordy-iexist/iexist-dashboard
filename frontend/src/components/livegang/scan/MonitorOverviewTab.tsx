"use client"

import { ArrowRight, ChevronRight } from "lucide-react"

import type { IssuesFocus } from "@/components/livegang/scan/contracts"
import {
  controlRows,
  FIRST_LIMIT,
  MAX_RECENT_CHANGES,
  monitorFirstRows,
  openLow,
  openPageCount,
  plural,
  recentCounts,
  resolvedRecently,
  shortDay,
  type MonitorOpenIssues,
  type SitemapFocus,
} from "@/components/livegang/scan/monitor-logic"
import { Card, CardHeader, Dot, HollowDot, SEVERITY_TONES, Tile } from "@/components/livegang/scan/ui"
import { formatCount, SEVERITY_LABELS } from "@/lib/launch-checklist"
import type { SitemapMonitorStatus } from "@/lib/sitemap-monitor"

/** Zoveel dagen toont "Laatste controles". */
const CONTROL_LIMIT = 5

export type MonitorOverviewTabProps = {
  status: SitemapMonitorStatus
  /** Open punten van de monitor-scan; null = (nog) niet geladen, mislukt of nog geen monitor-scan. */
  openIssues: MonitorOpenIssues | null
  onOpenIssues: (focus: Omit<IssuesFocus, "nonce">) => void
  onOpenSitemap: (focus: Omit<SitemapFocus, "nonce">) => void
}

function TileButton({ onClick, children }: { onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="block min-w-0 rounded-xl text-left transition-colors hover:[&>div]:border-foreground/25 focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
    >
      {children}
    </button>
  )
}

const LINK_BUTTON =
  "inline-flex items-center gap-1.5 font-medium whitespace-nowrap hover:text-primary focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"

/** Tab Overzicht van de Monitor: tegels, eerst oppakken, laatste controles en hoe de monitor werkt. */
export function MonitorOverviewTab({ status, openIssues, onOpenIssues, onOpenSitemap }: MonitorOverviewTabProps) {
  const counts = recentCounts(status.recent_changes)
  const resolved = resolvedRecently(status.runs)
  const open = openIssues?.open ?? status.open_issues
  const pages = openIssues ? openPageCount(openIssues.issues) : null

  return (
    <div className="space-y-5">
      <p className="text-[13px] text-muted-foreground">
        Vergelijkt elke ochtend de sitemap met de vorige stand. Nieuwe en gewijzigde pagina&apos;s worden gescand met de
        regels van fase 1 en de inhoudscontroles van fase 3; open punten van verwijderde pagina&apos;s sluit de monitor
        zelf af.
      </p>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <TileButton onClick={() => onOpenIssues({})}>
          <Tile
            className="h-full"
            label="Open punten"
            value={formatCount(open)}
            hint={pages ? `op ${plural(pages, "nieuwe of gewijzigde pagina", "nieuwe of gewijzigde pagina's")}` : undefined}
          />
        </TileButton>
        <TileButton onClick={() => onOpenSitemap({ kind: "new" })}>
          <Tile className="h-full" label="Nieuwe pagina's" value={formatCount(counts.new)} hint="laatste 30 dagen" />
        </TileButton>
        <TileButton onClick={() => onOpenSitemap({ kind: "changed" })}>
          <Tile className="h-full" label="Gewijzigde pagina's" value={formatCount(counts.changed)} hint="laatste 30 dagen" />
        </TileButton>
        <TileButton onClick={() => onOpenSitemap({ kind: "removed" })}>
          <Tile
            className="h-full"
            label="Verwijderde pagina's"
            value={formatCount(counts.removed)}
            hint={resolved === null ? "laatste 30 dagen" : `${plural(resolved, "open punt", "open punten")} afgesloten`}
          />
        </TileButton>
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,24rem)]">
        <div className="min-w-0 space-y-5">
          <FirstToTackle openIssues={openIssues} open={open} onOpenIssues={onOpenIssues} />
          <LatestControls status={status} onOpenSitemap={onOpenSitemap} />
        </div>
        <div className="min-w-0 space-y-5">
          <HowItWorks status={status} />
          <WhatIsScanned />
        </div>
      </div>
    </div>
  )
}

function FirstToTackle({
  openIssues,
  open,
  onOpenIssues,
}: {
  openIssues: MonitorOpenIssues | null
  open: number
  onOpenIssues: MonitorOverviewTabProps["onOpenIssues"]
}) {
  const rows = openIssues ? monitorFirstRows(openIssues.groups, openIssues.issues) : []
  const shown = rows.slice(0, FIRST_LIMIT)
  const restRules = rows.length - shown.length
  const low = openIssues ? openLow(openIssues.groups) : 0
  const after = [
    restRules > 0 ? `nog ${plural(restRules, "hoofdregel", "hoofdregels")} met ernst Hoog of Middel` : null,
    low > 0 ? `${plural(low, "punt", "punten")} met ernst Laag` : null,
  ].filter(Boolean)

  return (
    <Card flush className="overflow-hidden">
      <CardHeader title="Eerst oppakken" description="Open punten van de laatste controles, hoogste ernst eerst." />
      {shown.length === 0 ? (
        <p className="px-5 py-4 text-[13px] text-muted-foreground">
          {open === 0
            ? "Geen open punten uit de monitor."
            : openIssues
              ? "Geen open punten met ernst Hoog of Middel."
              : "Open punten laden…"}
        </p>
      ) : (
        <ul className="divide-y">
          {shown.map((row) => (
            <li key={row.key}>
              <button
                type="button"
                onClick={() => onOpenIssues({ group: row.group })}
                className="flex w-full items-center gap-3 px-5 py-3 text-left text-[13px] hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none"
              >
                <Dot tone={SEVERITY_TONES[row.severity]} label={`Ernst ${SEVERITY_LABELS[row.severity].toLowerCase()}`} />
                <span className="w-9 shrink-0 text-muted-foreground tabular-nums">{row.code}</span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium">{row.label}</span>
                  {row.detail && <span className="block truncate text-muted-foreground">{row.detail}</span>}
                </span>
                <span className="shrink-0 text-muted-foreground tabular-nums">
                  {row.pages > 0 ? plural(row.pages, "pagina", "pagina's") : plural(row.open, "punt", "punten")}
                </span>
                <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3 border-t bg-[#f9fafb] px-5 py-3 text-[13px] dark:bg-muted/40">
        <span className="text-muted-foreground">{after.length ? `Daarna: ${after.join(" en ")}.` : ""}</span>
        {open > 0 && (
          <button type="button" onClick={() => onOpenIssues({})} className={LINK_BUTTON}>
            Alle {formatCount(open)} open punten <ArrowRight className="size-4" aria-hidden="true" />
          </button>
        )}
      </div>
    </Card>
  )
}

function LatestControls({
  status,
  onOpenSitemap,
}: {
  status: SitemapMonitorStatus
  onOpenSitemap: MonitorOverviewTabProps["onOpenSitemap"]
}) {
  const rows = controlRows(status, CONTROL_LIMIT)
  return (
    <Card flush className="overflow-hidden">
      <CardHeader title="Laatste controles" description="Wat de monitor per ochtend in de sitemap zag." />
      {rows.length === 0 ? (
        <p className="px-5 py-4 text-[13px] text-muted-foreground">Nog geen controles.</p>
      ) : (
        <ul className="divide-y">
          {rows.map((row) => {
            const content = (
              <>
                <span className="w-20 shrink-0 font-semibold" title={new Date(row.at).toLocaleString("nl-NL")}>
                  {shortDay(row.at) ?? "—"}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="flex items-center gap-2">
                    {row.tone === "hollow" ? <HollowDot /> : row.tone ? <Dot tone={row.tone} /> : null}
                    <span className="min-w-0 truncate">{row.main}</span>
                  </span>
                  {row.sub && <span className="block truncate text-muted-foreground">{row.sub}</span>}
                </span>
              </>
            )
            const className = "flex w-full items-center gap-3 px-5 py-3 text-left text-[13px]"
            return (
              <li key={row.key}>
                {row.hasChanges && row.day ? (
                  <button
                    type="button"
                    onClick={() => onOpenSitemap({ day: row.day })}
                    className={`${className} hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none`}
                  >
                    {content}
                    <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                  </button>
                ) : (
                  <div className={className}>
                    {content}
                    <span className="size-4 shrink-0" aria-hidden="true" />
                  </div>
                )}
              </li>
            )
          })}
        </ul>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3 border-t bg-[#f9fafb] px-5 py-3 text-[13px] dark:bg-muted/40">
        <span className="text-muted-foreground">
          De lijst toont dagen met een controle; de laatste {MAX_RECENT_CHANGES} wijzigingen blijven bewaard.
        </span>
        <button type="button" onClick={() => onOpenSitemap({})} className={LINK_BUTTON}>
          Alle wijzigingen in Sitemap <ArrowRight className="size-4" aria-hidden="true" />
        </button>
      </div>
    </Card>
  )
}

function InfoRow({ label, value, dot }: { label: string; value: string; dot?: "green" | "hollow" }) {
  return (
    <li className="flex items-center gap-3 px-5 py-2.5 text-[13px]">
      {dot === "green" && <Dot tone="green" />}
      {dot === "hollow" && <HollowDot />}
      <span className="min-w-0 shrink-0 font-medium">{label}</span>
      <span className="min-w-0 flex-1 truncate text-right text-muted-foreground" title={value}>
        {value}
      </span>
    </li>
  )
}

function HowItWorks({ status }: { status: SitemapMonitorStatus }) {
  const hour = status.check_hour
  const nulmeting = shortDay(status.nulmeting_at)
  const max = status.max_pages_per_run
  const hasBaseline = status.total_urls > 0
  return (
    <Card flush className="overflow-hidden">
      <CardHeader title="Hoe de monitor werkt" />
      <ul className="divide-y">
        <InfoRow
          label="Controle"
          value={typeof hour === "number" ? `elke ochtend om ${String(hour).padStart(2, "0")}:00` : "elke ochtend"}
        />
        <InfoRow
          label="Uitgangspunt"
          value={nulmeting ? `nulmeting van ${nulmeting}` : status.has_nulmeting ? "de laatste nulmeting" : "nog geen nulmeting"}
        />
        {typeof max === "number" && max > 0 && (
          <InfoRow label="Per controle" value={`max. ${formatCount(max)} pagina's, rest de dag erna`} />
        )}
        <InfoRow
          label="Sitemap"
          value={
            hasBaseline
              ? `${formatCount(status.total_urls)} URL's · ${status.has_lastmod ? "met lastmod" : "zonder lastmod"}`
              : "nog niet vastgelegd"
          }
        />
        <InfoRow label="Verwijderde pagina's" value="open punten afgesloten" />
      </ul>
    </Card>
  )
}

function WhatIsScanned() {
  return (
    <Card flush className="overflow-hidden">
      <CardHeader title="Wat er gescand wordt" />
      <ul className="divide-y">
        <InfoRow dot="green" label="Regels van fase 1" value="techniek en on-page" />
        <InfoRow dot="green" label="Inhoudscontroles fase 3" value="woorden, koppen" />
        <InfoRow dot="hollow" label="AI-voorstellen" value="niet in de monitor" />
      </ul>
      <p className="border-t bg-[#f9fafb] px-5 py-3 text-[13px] text-muted-foreground dark:bg-muted/40">
        Voorstellen per pagina blijven in fase 3.
      </p>
    </Card>
  )
}
