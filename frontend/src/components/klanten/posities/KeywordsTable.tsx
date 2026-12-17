"use client"

import { ArrowRight, ChevronDown, ChevronRight, Loader2, Plus, RotateCcw, Search } from "lucide-react"
import { Fragment, useState } from "react"

import { KeywordExpanded } from "@/components/klanten/posities/KeywordExpanded"
import { DeltaCell, EmptyState, SoftPill, TrackerBadge, plural } from "@/components/klanten/posities/parts"
import { Sparkline } from "@/components/klanten/posities/Sparkline"
import { Card, FilterSelect } from "@/components/livegang/scan/ui"
import { Button } from "@/components/ui/button"
import {
  depthOn,
  formatPosition,
  isBeyondDepthLimit,
  searchConsoleEstimate,
  urlPath,
  type PositionAgo,
  type PositionKeyword,
  type PositionsPeriod,
  type PositionsResponse,
  type PositionsSearchConsoleResponse,
  type Tracker,
  type TrackedKeyword,
  needsPrtApproval,
} from "@/lib/positions"
import { cn } from "@/lib/utils"

type Filter =
  | "all"
  | "up"
  | "down"
  | "top3"
  | "top10"
  | "out"
  | "pending"
  | `tracker:${Tracker}`

const FILTER_OPTIONS: { value: Filter; label: string }[] = [
  { value: "all", label: "Alle zoekwoorden" },
  { value: "up", label: "Gestegen (30 d)" },
  { value: "down", label: "Gedaald (30 d)" },
  { value: "top3", label: "Top 3" },
  { value: "top10", label: "Top 10" },
  { value: "out", label: "Niet gevonden (30+)" },
  { value: "tracker:prt", label: "Via ProRankTracker" },
  { value: "tracker:dataforseo", label: "Via DataForSEO" },
  { value: "tracker:ahrefs", label: "Via Ahrefs" },
  { value: "pending", label: "In afwachting" },
]

/** Eerst zoveel rijen; daarna "Alle n tonen". */
const FIRST_ROWS = 25

/** Vergelijkt zoekwoorden los van hoofdletters en spaties. */
export function normalizeKeyword(value: string) {
  return value.trim().toLowerCase().replace(/\s+/g, " ")
}

/**
 * "nieuw": er is een vergelijking, toen niet gevonden en nu wel. Zonder delta is het niet te zeggen
 * (toen "30+", nu 44: hij kan er al gestaan hebben). Zonder `ago_*` (oudere backend) de oude
 * rekensom: toen niet in de top 100 (oud = nu + delta ≥ 101).
 */
function isNew(position: number | null, ago: PositionAgo | null | undefined, delta: number | null) {
  if (ago === undefined) return position != null && delta != null && position + delta >= 101
  return ago != null && ago.position == null && position != null && delta != null
}

function matchesFilter(keyword: PositionKeyword, filter: Filter) {
  switch (filter) {
    case "all":
      return true
    case "up":
      return (keyword.delta_30 ?? 0) > 0
    case "down":
      return (keyword.delta_30 ?? 0) < 0
    case "top3":
      return keyword.position != null && keyword.position <= 3
    case "top10":
      return keyword.position != null && keyword.position <= 10
    case "out":
      return keyword.position == null
    case "pending":
      return false
    default:
      return keyword.tracker === filter.slice("tracker:".length)
  }
}

/** "Gemiddelde positie in Search Console, laatste 28 dagen, 6 vertoningen". */
export function estimateTitle(impressions: number, days = 28) {
  return `Gemiddelde positie in Search Console, laatste ${days} dagen, ${plural(impressions, "vertoning", "vertoningen")}`
}

const GRID =
  "grid grid-cols-[minmax(0,1fr)_96px_72px_64px_48px_56px_128px_20px] items-center gap-x-3 px-5"

/**
 * Tabel Zoekwoorden (Figma P1/P2): filter, zoekveld, "+ Zoekwoord toevoegen"; per rij bron,
 * volume, positie, 7 d, 30 d en het mini-verloop. Klik op een rij voor het verloop per dag.
 * Zoekwoorden die nog geen positie hebben (in afwachting of mislukt) staan onderaan met een label.
 */
export function KeywordsTable({
  customerId,
  data,
  period,
  waiting,
  prtAddSupported,
  retrying,
  onRetry,
  onAdd,
  loadPeriod,
  searchConsole = null,
  searchConsoleLoading = false,
}: {
  customerId: string
  data: PositionsResponse
  period: PositionsPeriod
  /** Uit de zoekwoordenlijst: in afwachting of mislukt, en nog niet in de posities. */
  waiting: TrackedKeyword[]
  /** Of zoekwoorden direct (met akkoord) in ProRankTracker gezet worden. */
  prtAddSupported: boolean
  /** Id dat opnieuw wordt geprobeerd, of "*" voor meerdere. */
  retrying: string | null
  onRetry: (ids: string[]) => void
  onAdd: () => void
  loadPeriod: (days: PositionsPeriod) => Promise<PositionsResponse>
  /** Schatting uit Search Console bij "30+"; null = (nog) niet opgehaald of mislukt. */
  searchConsole?: PositionsSearchConsoleResponse | null
  searchConsoleLoading?: boolean
}) {
  const [filter, setFilter] = useState<Filter>("all")
  const [query, setQuery] = useState("")
  const [showAll, setShowAll] = useState(false)
  const [expanded, setExpanded] = useState<string | null>(null)

  const needle = normalizeKeyword(query)
  const matchesQuery = (text: string | null) => !needle || (text ?? "").toLowerCase().includes(needle)
  const rows = data.keywords.filter(
    (k) => matchesFilter(k, filter) && (matchesQuery(k.keyword) || matchesQuery(k.url))
  )
  const waitingRows = waiting.filter(
    (k) => (filter === "all" || filter === "pending" || filter === `tracker:${k.tracker}`) && matchesQuery(k.keyword)
  )
  const total = data.keywords.length + waiting.length
  const visible = showAll ? rows : rows.slice(0, FIRST_ROWS)
  const hidden = rows.length - visible.length
  const shown = visible.length + waitingRows.length
  const searching = needle.length > 0

  return (
    <Card flush>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3 border-b px-5 py-4">
        <div className="min-w-0 flex-1">
          <h3 className="text-[15px] font-semibold">Zoekwoorden</h3>
          <p className="mt-0.5 text-[13px] text-muted-foreground">
            {total.toLocaleString("nl-NL")} gevolgd · klik op een zoekwoord voor het verloop per dag
          </p>
        </div>
        <FilterSelect label="Toon" value={filter} options={FILTER_OPTIONS} onChange={setFilter} />
        <label className="relative flex h-9 w-full items-center sm:w-72">
          <Search className="pointer-events-none absolute left-3 size-4 text-muted-foreground" aria-hidden="true" />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Zoek een zoekwoord of URL"
            aria-label="Zoek een zoekwoord of URL"
            className="h-9 w-full rounded-lg border bg-card pr-3 pl-9 text-[13px] outline-none placeholder:text-muted-foreground focus-visible:ring-[3px] focus-visible:ring-ring/50"
          />
        </label>
        <Button onClick={onAdd} className="font-semibold">
          <Plus aria-hidden="true" />
          Zoekwoord toevoegen
        </Button>
      </div>

      {rows.length === 0 && waitingRows.length === 0 ? (
        searching ? (
          <EmptyState title="Geen zoekwoorden gevonden">
            Geen gevolgd zoekwoord of rankende URL bevat &quot;{query.trim()}&quot;. Voeg het toe met &quot;+ Zoekwoord
            toevoegen&quot;, of kijk bij Voorstellen.
          </EmptyState>
        ) : (
          <EmptyState title="Geen zoekwoorden">
            {total === 0
              ? "Er worden nog geen zoekwoorden gevolgd. Voeg ze toe met \"+ Zoekwoord toevoegen\", of kijk bij Voorstellen."
              : "Geen zoekwoorden in deze selectie."}
          </EmptyState>
        )
      ) : (
        <div className="overflow-x-auto">
          <div aria-label="Zoekwoorden" className="min-w-[860px]">
            <div
             
              className={cn(
                GRID,
                "border-b bg-[#f9fafb] py-2.5 text-[11px] font-semibold tracking-wide text-muted-foreground uppercase dark:bg-muted/40"
              )}
            >
              <span>Zoekwoord · rankende URL</span>
              <span>Bron</span>
              <span className="text-right">
                Volume
              </span>
              <span className="text-right">
                Positie
              </span>
              <span className="text-right">
                7 d
              </span>
              <span className="text-right">
                30 d
              </span>
              <span>Verloop {period === 365 ? "1 jaar" : `${period} d`}</span>
              <span aria-hidden="true" />
            </div>

            {visible.map((keyword) => {
              const open = expanded === keyword.key
              const path = urlPath(keyword.url)
              const depth = depthOn(keyword.checked_at, data.depth_limit)
              const estimate = isBeyondDepthLimit(keyword.position, keyword.checked_at, data.depth_limit)
                ? searchConsoleEstimate(searchConsole, keyword.key)
                : null
              return (
                <Fragment key={keyword.key}>
                  <div className={cn("border-b", open && "bg-[#f7f8fd] dark:bg-muted/30")}>
                    <button
                      type="button"
                      aria-expanded={open}
                      onClick={() => setExpanded(open ? null : keyword.key)}
                      className={cn(
                        GRID,
                        "w-full py-3 text-left transition-colors hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none"
                      )}
                    >
                      <span className="min-w-0">
                        <span className="block truncate text-sm font-medium">{keyword.keyword}</span>
                        <span className="block truncate text-xs text-muted-foreground">
                          {path ?? "geen rankende URL"}
                        </span>
                      </span>
                      <span>
                        <TrackerBadge tracker={keyword.tracker} />
                      </span>
                      <span className="text-right text-[13px] text-muted-foreground tabular-nums">
                        {keyword.volume != null ? keyword.volume.toLocaleString("nl-NL") : "—"}
                      </span>
                      <span
                        className={cn(
                          "flex flex-col items-end text-right tabular-nums",
                          keyword.position == null ? "text-[13px] text-muted-foreground" : "text-[15px] font-semibold"
                        )}
                      >
                        {formatPosition(keyword.position, depth)}
                        {estimate && (
                          <span
                            className="text-[11px] leading-tight whitespace-nowrap"
                            title={estimateTitle(estimate.impressions, searchConsole?.days)}
                          >
                            ≈ {Math.round(estimate.position)}
                          </span>
                        )}
                      </span>
                      <span className="text-right">
                        <DeltaCell
                          value={keyword.delta_7}
                          isNew={isNew(keyword.position, keyword.ago_7, keyword.delta_7)}
                          atLeast={keyword.delta_7_min ?? false}
                        />
                      </span>
                      <span className="text-right">
                        <DeltaCell
                          value={keyword.delta_30}
                          isNew={isNew(keyword.position, keyword.ago_30, keyword.delta_30)}
                          atLeast={keyword.delta_30_min ?? false}
                        />
                      </span>
                      <span>
                        <Sparkline points={keyword.series} trend={keyword.delta_30} depthLimit={data.depth_limit} />
                      </span>
                      <span aria-hidden="true" className="text-muted-foreground">
                        {open ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
                      </span>
                    </button>
                  </div>
                  {open && (
                    <div className="border-b">
                      <KeywordExpanded
                        customerId={customerId}
                        keyword={keyword}
                        initialPeriod={period}
                        updates={data.updates}
                        depthLimit={data.depth_limit ?? null}
                        loadPeriod={loadPeriod}
                        searchConsole={searchConsole}
                        searchConsoleLoading={searchConsoleLoading}
                      />
                    </div>
                  )}
                </Fragment>
              )
            })}

            {waitingRows.map((item) => (
              <div key={item.id} className={cn(GRID, "border-b py-3")}>
                <span className="min-w-0">
                  <span className="block truncate text-sm font-medium">{item.keyword}</span>
                  <span className="block truncate text-xs text-muted-foreground" title={item.last_error ?? undefined}>
                    {item.status === "failed"
                      ? `toevoegen mislukt${item.last_error ? `: ${item.last_error}` : ""}`
                      : needsPrtApproval(item, prtAddSupported)
                        ? "nog niet in ProRankTracker gezet"
                        : item.status === "active"
                          ? item.tracker === "prt"
                            ? "staat in ProRankTracker; wacht op de eerste meting"
                            : `eerste controle via ${item.tracker === "ahrefs" ? "Ahrefs" : "DataForSEO"} loopt`
                          : item.tracker === "prt"
                            ? "wacht tot het in ProRankTracker opduikt"
                            : "nog geen controle"}
                  </span>
                </span>
                <span>
                  <TrackerBadge tracker={item.tracker} />
                </span>
                <span className="col-span-5 flex items-center gap-2">
                  <SoftPill tone={item.status === "failed" ? "red" : "amber"}>
                    {item.status === "active" ? "nog geen positie" : "in afwachting"}
                  </SoftPill>
                  {(item.status === "failed" || needsPrtApproval(item, prtAddSupported)) && (
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => onRetry([item.id])}
                      disabled={retrying !== null}
                    >
                      {retrying === item.id || retrying === "*" ? (
                        <Loader2 className="animate-spin" aria-hidden="true" />
                      ) : (
                        <RotateCcw aria-hidden="true" />
                      )}
                      Opnieuw
                    </Button>
                  )}
                </span>
                <span aria-hidden="true" />
              </div>
            ))}
          </div>
        </div>
      )}

      {shown > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 bg-[#f9fafb] px-5 py-3 text-xs text-muted-foreground dark:bg-muted/40">
          <p>
            {shown.toLocaleString("nl-NL")} van {plural(total, "zoekwoord", "zoekwoorden")} · gesorteerd op volume ·{" "}
            <span aria-hidden="true">▲</span> = gestegen (lagere positie) · DataForSEO en Ahrefs tonen de laatste
            controle
          </p>
          {hidden > 0 && (
            <button
              type="button"
              onClick={() => setShowAll(true)}
              className="inline-flex items-center gap-1 text-[13px] font-semibold text-foreground underline-offset-4 hover:underline"
            >
              Alle {rows.length.toLocaleString("nl-NL")} tonen
              <ArrowRight className="size-3.5" aria-hidden="true" />
            </button>
          )}
        </div>
      )}
    </Card>
  )
}
