"use client"

import { Check, ChevronRight, Lock } from "lucide-react"
import Link from "next/link"
import { usePathname } from "next/navigation"

import { Skeleton } from "@/components/ui/skeleton"
import { phaseLockReason, type PhaseScanInfo } from "@/components/livegang/LaunchScanWorkspace"
import type { ScanOverview, ScanOverviewProgress } from "@/lib/launch-checklist"
import { SEO_GEO_SECTIONS, seoGeoSectionHref, type SeoGeoPhase, type SeoGeoSlug } from "@/lib/seo-geo-sections"
import type { PagesResponse } from "@/lib/site-changes"
import { cn } from "@/lib/utils"

// Fasebalk direct onder de kop van de SEO/GEO-scan: de vier fases met hun stand, en los daarvan
// Monitor en Aanpassingen. Vervangt het derde niveau in het menu; op een smal scherm scrolt hij opzij.

type Tone = "default" | "done" | "locked" | "outdated" | "failed"

type Cell = {
  slug: SeoGeoSlug
  label: string
  status: string
  tone: Tone
}

const STATUS_TONES: Record<Tone, string> = {
  default: "text-muted-foreground",
  done: "text-muted-foreground",
  locked: "text-muted-foreground/80",
  outdated: "text-amber-800 dark:text-amber-300",
  failed: "text-red-700 dark:text-red-400",
}

/** "10 dec", met het jaar erbij als het niet dit jaar is. */
function formatShortDate(value: string): string | null {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return null
  const sameYear = date.getFullYear() === new Date().getFullYear()
  return new Intl.DateTimeFormat("nl-NL", { day: "numeric", month: "short", year: sameYear ? undefined : "numeric" })
    .format(date)
    .replace(".", "")
}

function progressOf(phase: SeoGeoPhase, overview: ScanOverview | null): ScanOverviewProgress | null {
  const progress = phase === 2 ? overview?.geo : phase === 3 ? overview?.content : phase === 4 ? overview?.quarterly : null
  return progress && progress.total > 0 ? progress : null
}

/** Stand van één fase in woorden, van belangrijk (op slot, loopt, mislukt) naar gewoon. */
function phaseStatus(
  phase: SeoGeoPhase,
  done: Record<number, boolean>,
  outdated: Record<number, boolean>,
  scan: PhaseScanInfo,
  overview: ScanOverview | null
): { status: string; tone: Tone } {
  if (phaseLockReason(phase, done)) return { status: `Op slot · eerst fase ${phase - 1}`, tone: "locked" }
  if (scan.running) {
    // Fase 3: de AI-analyse loopt op een al voltooide scan.
    return { status: phase === 3 && scan.status === "analyzing" ? "AI-analyse loopt…" : "Scan loopt…", tone: "default" }
  }
  if (scan.status === "failed") return { status: "Mislukt", tone: "failed" }
  if (outdated[phase]) return { status: "Verouderd · nieuwe nulmeting", tone: "outdated" }
  if (done[phase]) {
    const progress = progressOf(phase, overview)
    if (progress) {
      const points = `${progress.done} van ${progress.total} punten`
      return progress.done >= progress.total
        ? { status: `Klaar · ${points}`, tone: "done" }
        : { status: `Bezig · ${points}`, tone: "default" }
    }
    const date = scan.completedAt ? formatShortDate(scan.completedAt) : null
    return { status: date ? `Klaar · gescand op ${date}` : "Klaar", tone: "done" }
  }
  return { status: "Nog niet gestart", tone: "default" }
}

function monitorStatus(overview: ScanOverview | null): string {
  const monitor = overview?.monitor
  if (!monitor) return "Doorlopend"
  if (!monitor.enabled) return "Uit"
  const open = monitor.open_issues
  return `Aan · ${open === 0 ? "geen" : open} open ${open === 1 ? "punt" : "punten"}`
}

function changesStatus(totals: PagesResponse["totals"] | null): string {
  return totals ? `${totals.open} open · ${totals.done} gedaan` : "Per pagina"
}

export function PhaseBar({
  customerId,
  done,
  outdated,
  scans,
  overview,
  changeTotals,
}: {
  customerId: string
  done: Record<number, boolean>
  outdated: Record<number, boolean>
  scans: Record<SeoGeoPhase, PhaseScanInfo>
  /** Aantallen per fase en de monitor; null = (nog) onbekend, dan de stand zonder aantallen. */
  overview: ScanOverview | null
  /** Totalen van Aanpassingen; null = (nog) onbekend. */
  changeTotals: PagesResponse["totals"] | null
}) {
  const pathname = usePathname()

  const phases: Cell[] = []
  const ongoing: Cell[] = []
  for (const section of SEO_GEO_SECTIONS) {
    if (section.phase !== null) {
      phases.push({
        slug: section.slug,
        label: `${section.phase} · ${section.barTitle}`,
        ...phaseStatus(section.phase, done, outdated, scans[section.phase], overview),
      })
    } else {
      ongoing.push({
        slug: section.slug,
        label: section.barTitle,
        status: section.slug === "monitor" ? monitorStatus(overview) : changesStatus(changeTotals),
        tone: "default",
      })
    }
  }

  const isActive = (slug: SeoGeoSlug) => {
    const href = seoGeoSectionHref(customerId, slug)
    return pathname === href || pathname.startsWith(`${href}/`)
  }

  return (
    <nav aria-label="Onderdelen van de scan" className="overflow-x-auto rounded-xl border bg-card">
      <ul className="flex min-w-max divide-x">
        {phases.map((cell) => (
          <PhaseCell key={cell.slug} customerId={customerId} cell={cell} active={isActive(cell.slug)} className="min-w-44 flex-[1.2]" />
        ))}
        {ongoing.map((cell, index) => (
          <PhaseCell
            key={cell.slug}
            customerId={customerId}
            cell={cell}
            active={isActive(cell.slug)}
            ongoing
            // Doorlopend, geen fase: lichte achtergrond en een dikkere lijn ervoor.
            className={cn("min-w-40 flex-1 bg-muted/40", index === 0 && "border-l")}
          />
        ))}
      </ul>
    </nav>
  )
}

function PhaseCell({
  customerId,
  cell,
  active,
  ongoing = false,
  className,
}: {
  customerId: string
  cell: Cell
  active: boolean
  ongoing?: boolean
  className?: string
}) {
  const locked = cell.tone === "locked"
  return (
    <li className={cn("flex", className)}>
      {/* Ook een fase op slot blijft aanklikbaar: de pagina legt uit waarom hij dicht zit. */}
      <Link
        href={seoGeoSectionHref(customerId, cell.slug)}
        aria-current={active ? "page" : undefined}
        className={cn(
          "relative flex w-full flex-col justify-center gap-0.5 px-4 py-3 whitespace-nowrap transition-colors outline-none hover:bg-muted/60 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset",
          active && "after:absolute after:inset-x-0 after:bottom-0 after:h-0.5 after:bg-foreground"
        )}
      >
        <span
          className={cn(
            "flex items-center gap-1.5 text-[13px] leading-5",
            active ? "font-semibold text-foreground" : "font-medium",
            locked && "text-muted-foreground"
          )}
        >
          {cell.tone === "done" && <Check className="size-3.5 shrink-0 text-[#0ca30c]" aria-hidden="true" />}
          {locked && <Lock className="size-3.5 shrink-0" aria-hidden="true" />}
          {cell.label}
          {ongoing && <ChevronRight className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />}
        </span>
        <span className={cn("text-xs leading-4", STATUS_TONES[cell.tone])}>{cell.status}</span>
      </Link>
    </li>
  )
}

/** Rustige plaatshouder van dezelfde hoogte zolang de fasestatus laadt. */
export function PhaseBarSkeleton() {
  return <Skeleton aria-hidden="true" className="h-16 rounded-xl" />
}
