"use client"

import { CircleAlert, Download, Settings } from "lucide-react"
import Link from "next/link"

import { Button } from "@/components/ui/button"
import { isFailedRun, shortDay } from "@/components/livegang/scan/monitor-logic"
import { openScanSettings } from "@/components/livegang/scan/ScanSettingsDialog"
import { ActionMenu, Dot, HollowDot, type ActionMenuItem, type DotTone } from "@/components/livegang/scan/ui"
import { PollingFailedNotice } from "@/components/livegang/shared"
import { API_BASE, formatCount, formatDateTime } from "@/lib/launch-checklist"
import { seoGeoSectionHref } from "@/lib/seo-geo-sections"
import type { SitemapMonitorStatus } from "@/lib/sitemap-monitor"
import { cn } from "@/lib/utils"

/** Zin met een punt erachter (behalve als hij al op een leesteken eindigt). */
function sentence(text: string): string {
  const trimmed = text.trim()
  return /[.!?]$/.test(trimmed) ? trimmed : `${trimmed}.`
}

function urlsLabel(count: number): string {
  return `${formatCount(count)} URL${count === 1 ? "" : "'s"} in de sitemap`
}

/** Schakelaar voor de dagelijkse controle (zelfde opmaak als voorheen, zonder tekst ernaast). */
function MonitorSwitch({ checked, disabled, onChange }: { checked: boolean; disabled: boolean; onChange: () => void }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label="Dagelijkse controle"
      disabled={disabled}
      onClick={onChange}
      className={cn(
        "relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:opacity-50",
        checked ? "bg-primary" : "bg-muted-foreground/30"
      )}
    >
      <span
        className={cn(
          "inline-block size-4 rounded-full bg-background shadow-xs transition-transform",
          checked ? "translate-x-4.5" : "translate-x-0.5"
        )}
      />
    </button>
  )
}

/** Vaste regel onderin de kaart (geen lastmod, noodrem, melding bij de laatste controle). */
function FooterLine({ tone, children }: { tone: DotTone; children: React.ReactNode }) {
  return (
    <div className="flex items-start gap-2.5 border-t bg-[#f9fafb] px-5 py-2.5 text-[13px] dark:bg-muted/40">
      <Dot tone={tone} className="mt-1.5" />
      <span className="min-w-0 flex-1">{children}</span>
    </div>
  )
}

export type MonitorRegelProps = {
  customerId: string
  status: SitemapMonitorStatus
  /** "Nu controleren" is aangeklikt en de run is nog niet zichtbaar gestart (wachtrij, sitemap ophalen). */
  waiting: boolean
  toggling: boolean
  starting: boolean
  timedOut: boolean
  pollingFailed: boolean
  error: string | null
  onToggle: () => void
  onRunNow: () => void
}

/**
 * Controleregel van de Monitor (boven de tabs): schakelaar, status met stip, een regel feiten, "Meer" en
 * "Nu controleren", de voortgang van een lopende controle en vaste regels voor lastmod, noodrem en meldingen.
 */
export function MonitorRegel({
  customerId,
  status,
  waiting,
  toggling,
  starting,
  timedOut,
  pollingFailed,
  error,
  onToggle,
  onRunNow,
}: MonitorRegelProps) {
  const checking = waiting || status.running
  const latestRun = status.runs?.[0] ?? null
  const lastChecked = status.checked_at ? formatDateTime(status.checked_at) : null
  const hasBaseline = status.total_urls > 0
  // Overgeslagen (er liep een andere scan) is geen fout: de volgende controle pakt het op.
  const skipped = latestRun?.kind === "skipped"
  // Mislukt: volgens het logboek, of (oudere backend zonder logboek) zodra er een melding staat.
  const failed = latestRun ? isFailedRun(latestRun) && !skipped && !!status.last_error : !!status.last_error
  // Melding bij een geslaagde of overgeslagen controle (sitemapprobleem, pagina's niet gescand): als grijze
  // vaste regel, niet als fout.
  const runNote = latestRun && (!isFailedRun(latestRun) || skipped) ? latestRun.error : null
  const baselineOnly = latestRun
    ? latestRun.kind === "baseline"
    : status.scan_id === null && hasBaseline && status.recent_changes.length === 0
  const paused = status.enabled && !status.global_enabled

  type Line = { dot: DotTone | "hollow"; title: string; facts: string }
  let line: Line
  if (!status.has_nulmeting) {
    line = {
      dot: "hollow",
      title: "Nog geen nulmeting",
      facts: "De monitor gebruikt de nulmeting (fase 1) als uitgangspunt en slaat deze klant tot die tijd over.",
    }
  } else if (checking) {
    const target = status.target_urls ?? 0
    const processed = Math.min(status.processed_urls ?? 0, target)
    line = {
      dot: "amber",
      title: "Controle loopt…",
      facts: status.running
        ? [
            "Sitemap opgehaald",
            target > 0 ? `${formatCount(processed)} van ${formatCount(target)} nieuwe en gewijzigde pagina's gescand` : null,
            "de actiepunten worden bijgewerkt zodra dat klaar is",
          ]
            .filter(Boolean)
            .join(" · ")
        : "De controle staat in de wachtrij of haalt de sitemap op…",
    }
  } else if (failed) {
    line = {
      dot: "red",
      title: "Laatste controle mislukt",
      facts: [lastChecked, sentence(status.last_error ?? latestRun?.error ?? "Onbekende fout")].filter(Boolean).join(" · "),
    }
  } else if (!status.enabled) {
    line = {
      dot: "hollow",
      title: "Dagelijkse controle uit",
      facts: [
        lastChecked ? `Laatst gecontroleerd ${lastChecked}` : "Nog nooit gecontroleerd",
        "zet de schakelaar aan om elke ochtend te controleren",
      ].join(" · "),
    }
  } else if (paused) {
    line = {
      dot: "hollow",
      title: "Dagelijkse controle gepauzeerd",
      facts: "De schakelaar staat aan, maar de dagelijkse controle staat voor alle klanten uit.",
    }
  } else if (baselineOnly && hasBaseline) {
    line = {
      dot: "green",
      title: "Uitgangssituatie vastgelegd",
      facts: `De eerste controle legt alleen de sitemap vast (${formatCount(status.total_urls)} URL's) en scant nog niets. Vanaf de volgende ochtend zie je hier wat er verandert.`,
    }
  } else {
    line = {
      dot: "green",
      title: "Dagelijkse controle aan",
      facts: hasBaseline
        ? [
            lastChecked ? `Laatst gecontroleerd ${lastChecked}` : null,
            status.changed_at ? `laatste wijziging in de sitemap ${shortDay(status.changed_at)}` : null,
            urlsLabel(status.total_urls),
          ]
            .filter(Boolean)
            .join(" · ")
        : "Nog niet gecontroleerd · de eerste controle legt alleen de uitgangssituatie van de sitemap vast",
    }
  }

  const menuItems: ActionMenuItem[] = [
    { label: "Instellingen", icon: <Settings aria-hidden="true" />, onSelect: openScanSettings },
  ]
  if (status.scan_id) {
    menuItems.push({
      label: "Actiepunten exporteren (CSV)",
      icon: <Download aria-hidden="true" />,
      href: `${API_BASE}/scans/${status.scan_id}/export?kind=issues`,
    })
  }

  const target = status.target_urls ?? 0
  const pct = target > 0 ? Math.max(4, Math.min(100, ((status.processed_urls ?? 0) / target) * 100)) : null

  return (
    <section className="min-w-0 overflow-hidden rounded-xl border bg-card">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-3 px-5 py-4">
        <MonitorSwitch
          checked={status.enabled}
          disabled={toggling || !status.has_nulmeting}
          onChange={onToggle}
        />
        <div className="min-w-0 flex-1 basis-64">
          <p className="flex items-center gap-2 text-[15px] font-semibold">
            {line.dot === "hollow" ? <HollowDot /> : <Dot tone={line.dot} />}
            {line.title}
          </p>
          <p className="mt-0.5 text-[13px] text-muted-foreground">{line.facts}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {!status.has_nulmeting ? (
            <>
              <Button variant="outline" asChild>
                <Link href={seoGeoSectionHref(customerId, "nulmeting")}>Naar fase 1</Link>
              </Button>
              <Button disabled title="Voer eerst een voltooide nulmeting (fase 1) uit.">
                Nu controleren
              </Button>
            </>
          ) : (
            <>
              <ActionMenu label="Meer" items={menuItems} />
              <Button onClick={onRunNow} disabled={starting || checking}>
                {checking ? "Controle loopt…" : failed ? "Opnieuw controleren" : "Nu controleren"}
              </Button>
            </>
          )}
        </div>
      </div>

      {checking && (
        <div className="px-5 pb-4">
          <div
            className="relative h-1.5 w-full overflow-hidden rounded-full bg-muted"
            role="progressbar"
            aria-label="Voortgang van de controle"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={status.running && pct !== null ? Math.round(pct) : undefined}
          >
            {status.running && pct !== null ? (
              <div className="h-full rounded-full bg-[#344054] transition-all dark:bg-foreground/70" style={{ width: `${pct}%` }} />
            ) : (
              <div className="absolute inset-y-0 left-0 w-1/3 animate-pulse rounded-full bg-[#344054]/60 dark:bg-foreground/50" />
            )}
          </div>
        </div>
      )}

      {status.has_nulmeting && hasBaseline && !status.has_lastmod && (
        <FooterLine tone="amber">
          De sitemap heeft geen lastmod-datums. Gewijzigde pagina&apos;s worden daardoor niet herkend; alleen nieuwe en
          verwijderde pagina&apos;s.
        </FooterLine>
      )}
      {status.has_nulmeting && paused && (
        <FooterLine tone="amber">
          Noodrem SITEMAP_MONITOR_ENABLED staat uit. Handmatig controleren met &quot;Nu controleren&quot; kan wel.
        </FooterLine>
      )}
      {!checking && !failed && runNote && <FooterLine tone="muted">{sentence(runNote)}</FooterLine>}
      {timedOut && (
        <FooterLine tone="amber">
          De controle heeft na vijf minuten nog geen resultaat opgeleverd. Mogelijk staat hij nog in de wachtrij of is hij
          overgeslagen omdat er een andere scan liep. Kijk later opnieuw of probeer het nog eens.
        </FooterLine>
      )}
      {pollingFailed && (
        <div className="border-t px-5 py-3">
          <PollingFailedNotice failing />
        </div>
      )}
      {error && (
        <div role="alert" className="flex items-start gap-2 border-t px-5 py-3 text-[13px] text-red-700 dark:text-red-400">
          <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span>{error}</span>
        </div>
      )}
    </section>
  )
}
