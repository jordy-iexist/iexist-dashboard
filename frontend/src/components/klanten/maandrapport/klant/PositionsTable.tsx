"use client"

import { useState } from "react"
import { ArrowDown, ArrowUp, ChevronDown, ChevronUp, ChevronsUpDown } from "lucide-react"

import { Pill, type Tone } from "@/components/livegang/shared"
import type { KeywordRow, PositionSource } from "@/lib/monthly-report"
import { cn } from "@/lib/utils"

import { isDeclined, isImproved, nl, positionGain } from "./format"

type Filter = "all" | "up" | "down" | "top10"
type SortKey = "keyword" | "position" | "gain" | "clicks"
type Sort = { key: SortKey; dir: "asc" | "desc" } | null

const FILTERS: { key: Filter; label: string }[] = [
  { key: "all", label: "Alle" },
  { key: "up", label: "Gestegen" },
  { key: "down", label: "Gedaald" },
  { key: "top10", label: "Top 10" },
]

/** Eerste klik per kolom: zoekwoord A→Z, positie best eerst, verschil en klikken grootste eerst. */
const FIRST_DIR: Record<SortKey, "asc" | "desc"> = {
  keyword: "asc",
  position: "asc",
  gain: "desc",
  clicks: "desc",
}

const INITIAL_ROWS = 15

function matches(row: KeywordRow, filter: Filter) {
  if (filter === "up") return isImproved(row)
  if (filter === "down") return isDeclined(row)
  if (filter === "top10") return row.position != null && row.position <= 10
  return true
}

/** Waarde om op te sorteren; null staat altijd onderaan. */
function sortValue(row: KeywordRow, key: SortKey): number | string | null {
  if (key === "keyword") return row.keyword.toLocaleLowerCase("nl-NL")
  if (key === "position") return row.position
  if (key === "clicks") return row.clicks
  const gain = positionGain(row)
  if (gain != null) return gain
  // Nieuw gevonden of weggevallen zonder getal: net boven/onder de echte verschillen.
  if (row.status === "new") return 1000
  if (row.status === "lost") return -1000
  return null
}

function sortRows(rows: KeywordRow[], sort: Sort) {
  if (!sort) return rows
  const factor = sort.dir === "asc" ? 1 : -1
  return [...rows].sort((a, b) => {
    const left = sortValue(a, sort.key)
    const right = sortValue(b, sort.key)
    if (left == null && right == null) return 0
    if (left == null) return 1
    if (right == null) return -1
    if (typeof left === "string" && typeof right === "string") return left.localeCompare(right, "nl-NL") * factor
    return ((left as number) - (right as number)) * factor
  })
}

function positionTone(position: number): Tone {
  if (position <= 3) return "green"
  if (position <= 10) return "blue"
  if (position <= 20) return "amber"
  return "muted"
}

function PositionPill({ position, max }: { position: number | null; max: number }) {
  if (position == null) {
    return <span className="text-xs text-slate-400">niet in de top {max}</span>
  }
  return (
    <Pill tone={positionTone(position)} className="min-w-9 justify-center tabular-nums">
      {position}
    </Pill>
  )
}

function Change({ row, max }: { row: KeywordRow; max: number }) {
  const gain = positionGain(row)
  if (gain != null && gain !== 0) {
    const up = gain > 0
    const Icon = up ? ArrowUp : ArrowDown
    return (
      <span className={cn("inline-flex items-center gap-0.5 font-semibold tabular-nums", up ? "text-green-700" : "text-red-700")}>
        <Icon className="size-3.5" aria-hidden="true" />
        <span className="sr-only">{up ? "gestegen met" : "gedaald met"} </span>
        {nl(Math.abs(gain))}
      </span>
    )
  }
  if (gain === 0) return <span className="text-slate-400">gelijk</span>
  if (row.status === "new") return <span className="font-semibold text-green-700">nieuw in de top {max}</span>
  if (row.status === "lost") return <span className="font-semibold text-red-700">uit de top {max}</span>
  return <span className="text-slate-400">–</span>
}

function SortHeader({
  label,
  sortKey,
  sort,
  onSort,
  className,
}: {
  label: string
  sortKey: SortKey
  sort: Sort
  onSort: (key: SortKey) => void
  className?: string
}) {
  const active = sort?.key === sortKey
  const Icon = !active ? ChevronsUpDown : sort.dir === "asc" ? ChevronUp : ChevronDown
  return (
    <th
      scope="col"
      aria-sort={active ? (sort.dir === "asc" ? "ascending" : "descending") : "none"}
      className={cn("px-3 py-2.5 text-left text-[11px] font-medium text-slate-500", className)}
    >
      <button
        type="button"
        onClick={() => onSort(sortKey)}
        className="inline-flex items-center gap-1 rounded hover:text-slate-900 focus-visible:ring-2 focus-visible:ring-indigo-300 focus-visible:outline-none print:pointer-events-none"
      >
        {label}
        <Icon className={cn("size-3.5 print:hidden", active ? "text-slate-900" : "text-slate-300")} aria-hidden="true" />
      </button>
    </th>
  )
}

/** Pad van een URL zonder domein ("/diensten/seo"); null als het geen geldige URL is. */
function urlPath(url: string | null) {
  if (!url) return null
  try {
    const parsed = new URL(url)
    return decodeURIComponent(parsed.pathname) + parsed.search
  } catch {
    return url
  }
}

/**
 * De tabel met gevolgde zoekwoorden: filterchips, sorteerbare kolommen, eerst 15 rijen en dan
 * "Toon alle". Bij het afdrukken staan alle rijen er (ook die buiten het filter vallen).
 */
export function PositionsTable({
  keywords,
  source,
  maxPosition,
}: {
  keywords: KeywordRow[]
  source: PositionSource | null
  maxPosition: number
}) {
  const [filter, setFilter] = useState<Filter>("all")
  const [sort, setSort] = useState<Sort>(null)
  const [expanded, setExpanded] = useState(false)

  const showClicks = keywords.some((row) => row.clicks != null)
  const showVolume = source === "prt" && keywords.some((row) => row.volume != null)
  const sorted = sortRows(keywords, sort)
  const visibleCount = sorted.filter((row) => matches(row, filter)).length

  function changeSort(key: SortKey) {
    setSort((current) => {
      if (current?.key !== key) return { key, dir: FIRST_DIR[key] }
      // Derde klik: terug naar de standaardvolgorde (zoekvolume).
      if (current.dir !== FIRST_DIR[key]) return null
      return { key, dir: current.dir === "asc" ? "desc" : "asc" }
    })
  }

  // Per rij: staat hij op het scherm (binnen het filter en de eerste 15, of alles uitgeklapt)?
  const placed: { row: KeywordRow; onScreen: boolean }[] = []
  let shown = 0
  for (const row of sorted) {
    const onScreen = matches(row, filter) && (expanded || shown < INITIAL_ROWS)
    if (onScreen) shown += 1
    placed.push({ row, onScreen })
  }

  const rows = placed.map(({ row, onScreen }, index) => {
    const path = urlPath(row.url)
    return (
      <tr
        key={`${row.keyword}-${index}`}
        className={cn("border-t border-slate-100", !onScreen && "hidden print:table-row")}
      >
        <td className="px-3 py-2.5 align-top">
          <span className="font-medium text-slate-900">{row.keyword}</span>
          {path && (
            <span className="mt-0.5 block max-w-[320px] truncate text-[11px] text-slate-400" title={row.url ?? undefined}>
              {path}
            </span>
          )}
        </td>
        {showVolume && (
          <td className="px-3 py-2.5 text-right align-top text-slate-600 tabular-nums">
            {row.volume != null ? nl(row.volume) : "–"}
          </td>
        )}
        <td className="px-3 py-2.5 align-top">
          <PositionPill position={row.position} max={maxPosition} />
        </td>
        <td className="px-3 py-2.5 align-top text-[13px] whitespace-nowrap">
          <Change row={row} max={maxPosition} />
        </td>
        {showClicks && (
          <td className="px-3 py-2.5 text-right align-top text-slate-700 tabular-nums">
            {row.clicks != null ? nl(row.clicks) : "–"}
            {row.clicks != null && row.clicks_previous != null && row.clicks !== row.clicks_previous && (
              <span className="block text-[11px] text-slate-400">was {nl(row.clicks_previous)}</span>
            )}
          </td>
        )}
      </tr>
    )
  })

  const hiddenCount = visibleCount - shown

  return (
    <div>
      <div role="group" aria-label="Zoekwoorden filteren" className="mb-3 flex flex-wrap gap-2 print:hidden">
        {FILTERS.map((item) => {
          const selected = item.key === filter
          return (
            <button
              key={item.key}
              type="button"
              aria-pressed={selected}
              onClick={() => {
                setFilter(item.key)
                setExpanded(false)
              }}
              className={cn(
                "rounded-full border px-3 py-1 text-[13px] transition-colors focus-visible:ring-2 focus-visible:ring-indigo-300 focus-visible:outline-none",
                selected
                  ? "border-indigo-600 bg-indigo-600 font-medium text-white"
                  : "border-slate-200 bg-white text-slate-600 hover:border-slate-300 hover:text-slate-900"
              )}
            >
              {item.label}
            </button>
          )
        })}
      </div>

      <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
        <table className="w-full min-w-[520px] text-[13px]">
          <thead className="bg-slate-50">
            <tr>
              <SortHeader label="Zoekwoord" sortKey="keyword" sort={sort} onSort={changeSort} />
              {showVolume && (
                <th scope="col" className="w-28 px-3 py-2.5 text-right text-[11px] font-medium text-slate-500">
                  Zoekopdrachten per maand
                </th>
              )}
              <SortHeader label="Positie" sortKey="position" sort={sort} onSort={changeSort} className="w-32" />
              <SortHeader label="Verschil" sortKey="gain" sort={sort} onSort={changeSort} className="w-44" />
              {showClicks && (
                <SortHeader label="Klikken" sortKey="clicks" sort={sort} onSort={changeSort} className="w-24 text-right" />
              )}
            </tr>
          </thead>
          <tbody>
            {rows}
            {visibleCount === 0 && (
              <tr className="border-t border-slate-100 print:hidden">
                <td colSpan={5} className="px-3 py-6 text-center text-slate-500">
                  Geen zoekwoorden in deze selectie.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {(hiddenCount > 0 || (expanded && visibleCount > INITIAL_ROWS)) && (
        <div className="mt-3 text-center print:hidden">
          <button
            type="button"
            onClick={() => setExpanded((value) => !value)}
            aria-expanded={expanded}
            className="rounded-md px-3 py-1.5 text-[13px] font-medium text-indigo-700 hover:bg-indigo-50 focus-visible:ring-2 focus-visible:ring-indigo-300 focus-visible:outline-none"
          >
            {expanded ? "Toon minder" : `Toon alle ${nl(visibleCount)} zoekwoorden`}
          </button>
        </div>
      )}
    </div>
  )
}
