"use client"

import { Search, X } from "lucide-react"
import { useMemo, useState } from "react"

import { Input } from "@/components/ui/input"
import { displayPath, formatDate } from "@/components/livegang/scan/issues-logic"
import {
  countChanges,
  dayKey,
  dayKeyLabel,
  dayTime,
  MAX_RECENT_CHANGES,
  recentCounts,
  type SitemapFocus,
} from "@/components/livegang/scan/monitor-logic"
import { FilterSelect, Tile } from "@/components/livegang/scan/ui"
import { formatCount } from "@/lib/launch-checklist"
import { SITEMAP_CHANGE_LABELS, type SitemapChange, type SitemapChangeKind } from "@/lib/sitemap-monitor"
import { cn } from "@/lib/utils"

/** Zoveel wijzigingen toont de tabel eerst. */
const SHOWN_LIMIT = 8

type KindFilter = SitemapChangeKind | "alle"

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

/** lastmod uit de sitemap als "14 dec 2026"; een waarde die geen datum is, tonen we zoals hij is. */
function lastmodLabel(lastmod: string | null): string {
  if (!lastmod) return "–"
  return formatDate(lastmod) ?? lastmod
}

/**
 * Tab Sitemap van de Monitor: wat de monitor in de sitemap zag (geen actiepunten). Tegels over de laatste
 * 30 dagen, filter op soort en dag, zoeken op URL en de tabel met wijzigingen.
 */
export function MonitorSitemapTab({ changes, focus }: { changes: SitemapChange[]; focus: SitemapFocus | null }) {
  const [kind, setKind] = useState<KindFilter>("alle")
  const [day, setDay] = useState<string | null>(null)
  const [search, setSearch] = useState("")
  const [showAll, setShowAll] = useState(false)

  // Sprong vanuit Overzicht (tegel of "Laatste controles"): bij elk nieuw focus-object het filter toepassen.
  const [focusNonce, setFocusNonce] = useState<number | null>(null)
  if (focus && focus.nonce !== focusNonce) {
    setFocusNonce(focus.nonce)
    setKind(focus.kind ?? "alle")
    setDay(focus.day ?? null)
    setSearch("")
    setShowAll(false)
  }

  const recent = useMemo(() => recentCounts(changes), [changes])
  const ofDay = useMemo(() => (day ? changes.filter((c) => dayKey(c.detected_at) === day) : changes), [changes, day])
  const counts = useMemo(() => countChanges(ofDay), [ofDay])
  const filtered = useMemo(() => {
    const needle = search.trim().toLowerCase()
    return ofDay.filter(
      (c) => (kind === "alle" || c.kind === kind) && (!needle || c.url.toLowerCase().includes(needle))
    )
  }, [ofDay, kind, search])
  const shown = showAll ? filtered : filtered.slice(0, SHOWN_LIMIT)

  function chooseKind(next: KindFilter) {
    setKind(next)
    setShowAll(false)
  }

  const kindOptions: { value: KindFilter; label: string }[] = [
    { value: "alle", label: `alle wijzigingen (${formatCount(ofDay.length)})` },
    { value: "new", label: `nieuw (${formatCount(counts.new)})` },
    { value: "changed", label: `gewijzigd (${formatCount(counts.changed)})` },
    { value: "removed", label: `verwijderd (${formatCount(counts.removed)})` },
  ]

  return (
    <div className="space-y-5">
      <p className="text-[13px] text-muted-foreground">
        Wat de monitor in de sitemap zag. Nieuwe en gewijzigde pagina&apos;s (andere lastmod) worden gescand;
        verwijderde pagina&apos;s niet meer. Dit zijn geen actiepunten.
      </p>

      <div className="grid gap-4 sm:grid-cols-3">
        <TileButton onClick={() => chooseKind("new")}>
          <Tile className="h-full" label="Nieuwe pagina's" value={formatCount(recent.new)} hint="laatste 30 dagen" />
        </TileButton>
        <TileButton onClick={() => chooseKind("changed")}>
          <Tile
            className="h-full"
            label="Gewijzigde pagina's"
            value={formatCount(recent.changed)}
            hint="laatste 30 dagen · andere lastmod"
          />
        </TileButton>
        <TileButton onClick={() => chooseKind("removed")}>
          <Tile
            className="h-full"
            label="Verwijderde pagina's"
            value={formatCount(recent.removed)}
            hint="open punten afgesloten"
          />
        </TileButton>
      </div>

      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <h3 className="text-[15px] font-semibold">Wijzigingen in de sitemap</h3>
          {day && (
            <span className="inline-flex items-center gap-1.5 text-[13px] text-muted-foreground">
              · Alleen {dayKeyLabel(day)}
              <button
                type="button"
                onClick={() => {
                  setDay(null)
                  setShowAll(false)
                }}
                className="inline-flex items-center gap-1 font-medium text-foreground hover:text-primary focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
              >
                <X className="size-3.5" aria-hidden="true" /> Alles tonen
              </button>
            </span>
          )}
          <div className="ml-auto flex flex-wrap items-center gap-2">
            <FilterSelect label="Toon" value={kind} options={kindOptions} onChange={chooseKind} />
            <div className="relative w-72 max-w-full">
              <Search
                className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
                aria-hidden="true"
              />
              <Input
                type="search"
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value)
                  setShowAll(false)
                }}
                placeholder="Zoek op URL"
                aria-label="Zoek op URL"
                className="rounded-lg bg-card pl-9 text-[13px] md:text-[13px]"
              />
            </div>
          </div>
        </div>

        <div className="overflow-hidden rounded-xl border bg-card">
          {filtered.length === 0 ? (
            <p className="px-5 py-10 text-center text-[13px] text-muted-foreground">
              {changes.length === 0 ? "Nog geen wijzigingen in de sitemap gezien." : "Geen wijzigingen voor dit filter."}
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[40rem] text-left text-[13px]">
                <thead className="border-b bg-[#f9fafb] text-muted-foreground dark:bg-muted/40">
                  <tr>
                    <th scope="col" className="px-5 py-2.5 font-normal">Pagina</th>
                    <th scope="col" className="w-32 px-3 py-2.5 font-normal">Wat</th>
                    <th scope="col" className="w-44 px-3 py-2.5 font-normal">lastmod in de sitemap</th>
                    <th scope="col" className="w-36 px-5 py-2.5 font-normal">Gezien op</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {shown.map((change, index) => {
                    const removed = change.kind === "removed"
                    return (
                      <tr key={`${change.kind}:${change.url}:${change.detected_at}:${index}`}>
                        <td className="max-w-0 px-5 py-2.5">
                          <a
                            href={change.url}
                            target="_blank"
                            rel="noreferrer noopener"
                            title={`${change.url} openen in een nieuw tabblad`}
                            className={cn(
                              "block truncate hover:text-primary hover:underline",
                              removed ? "text-muted-foreground line-through" : "font-medium"
                            )}
                          >
                            {displayPath(change.url)}
                          </a>
                        </td>
                        <td className={cn("px-3 py-2.5", removed && "text-muted-foreground")}>
                          {SITEMAP_CHANGE_LABELS[change.kind]}
                        </td>
                        <td className="px-3 py-2.5 text-muted-foreground tabular-nums">
                          {removed ? "–" : lastmodLabel(change.lastmod)}
                        </td>
                        <td className="px-5 py-2.5 text-muted-foreground tabular-nums">
                          {dayTime(change.detected_at) ?? "—"}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
          {filtered.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-3 border-t px-5 py-3 text-[13px]">
              <span className="text-muted-foreground">
                {shown.length < filtered.length
                  ? `${formatCount(shown.length)} van ${formatCount(filtered.length)} wijzigingen getoond`
                  : `${formatCount(filtered.length)} ${filtered.length === 1 ? "wijziging" : "wijzigingen"}`}{" "}
                · de laatste {MAX_RECENT_CHANGES} blijven bewaard
              </span>
              {shown.length < filtered.length && (
                <button
                  type="button"
                  onClick={() => setShowAll(true)}
                  className="font-medium hover:text-primary focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
                >
                  Alle {formatCount(filtered.length)} tonen
                </button>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
