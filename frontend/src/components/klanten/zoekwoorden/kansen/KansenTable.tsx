"use client"

import { useState } from "react"
import Link from "next/link"
import { ChevronDown, ChevronRight, Loader2 } from "lucide-react"

import { checkboxClass } from "@/components/klanten/analyses/form-controls"
import { formatEur, formatInt, shortUrl } from "@/components/klanten/analyses/result-parts"
import { Pill } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { analysisHref } from "@/lib/competitor-analysis"
import { briefHref } from "@/lib/content-brief"
import { keywordDetailHref } from "@/lib/keyword-detail"
import {
  OPPORTUNITY_ACTION_LABELS,
  OPPORTUNITY_TYPE_LABELS,
  OPPORTUNITY_TYPE_PILL,
  SOON_ACTIONS,
  scoreBand,
  type Opportunity,
  type ScoreBand,
} from "@/lib/keyword-opportunities"
import { cn } from "@/lib/utils"

/** Aantal rijen per stap ("Toon meer"). */
const PAGE_SIZE = 25

// Kolombreedtes in px (inclusief de opvulling van de cel); het zoekwoord krijgt de rest.
const RANK_WIDTH = 40
const CHECK_WIDTH = 36
const KEYWORD_MIN_WIDTH = 210
const TYPE_WIDTH = 124
const POSITION_WIDTH = 92
const VOLUME_WIDTH = 76
const POTENTIAL_WIDTH = 96
const KD_WIDTH = 48
const CPC_WIDTH = 78
const SCORE_WIDTH = 130
const ACTION_WIDTH = 176
const MIN_WIDTH =
  RANK_WIDTH +
  CHECK_WIDTH +
  KEYWORD_MIN_WIDTH +
  TYPE_WIDTH +
  POSITION_WIDTH +
  VOLUME_WIDTH +
  POTENTIAL_WIDTH +
  KD_WIDTH +
  CPC_WIDTH +
  SCORE_WIDTH +
  ACTION_WIDTH

const th = "bg-muted p-2 text-left text-xs font-semibold text-muted-foreground first:rounded-l-md last:rounded-r-md"
const td = "px-2 py-[11px] align-middle"
const num = cn(td, "tabular-nums")
const linkClass = "font-semibold whitespace-nowrap text-primary underline-offset-2 hover:underline"

const BAR_CLASSES: Record<ScoreBand, string> = {
  high: "bg-green-500",
  mid: "bg-amber-500",
  low: "bg-muted-foreground/50",
}

const muted = <span className="text-muted-foreground/60">—</span>

/** "#14"; bij Verloren "#4 → #9" (vorige → huidige positie). */
function Position({ row }: { row: Opportunity }) {
  const current = row.position == null ? "—" : `#${Math.round(row.position)}`
  if (row.type === "lost" && row.previous_position != null) {
    return (
      <span className="tabular-nums whitespace-nowrap">
        #{Math.round(row.previous_position)} <span aria-hidden="true">→</span>
        <span className="sr-only">naar</span> <span className="font-semibold text-orange-600 dark:text-orange-400">{current}</span>
      </span>
    )
  }
  if (row.position == null) return muted
  return <span className="tabular-nums">{current}</span>
}

/** Balk van 80px en het getal; de kleur volgt de score. */
function ScoreBar({ row }: { row: Opportunity }) {
  const score = Math.max(0, Math.min(100, Math.round(row.score)))
  const { traffic, feasibility, value } = row.components
  return (
    <span
      className="flex items-center gap-2"
      title={`Verkeerspotentieel ${Math.round(traffic)} · Haalbaarheid ${Math.round(feasibility)} · Waarde ${Math.round(value)}`}
    >
      <span className="h-1.5 w-20 shrink-0 overflow-hidden rounded-full bg-muted" aria-hidden="true">
        <span className={cn("block h-full rounded-full", BAR_CLASSES[scoreBand(score)])} style={{ width: `${score}%` }} />
      </span>
      <span className="font-semibold tabular-nums">{score}</span>
    </span>
  )
}

/**
 * De actie per rij: een lopende analyse voor een brief of een bestaande brief gaat voor; anders
 * volgt de actie het type.
 */
function Action({
  row,
  customerId,
  onBrief,
}: {
  row: Opportunity
  customerId: string
  onBrief: (row: Opportunity) => void
}) {
  if (row.brief?.status === "analysis") {
    return (
      <Link
        href={analysisHref(customerId, row.brief.analysis_id, row.brief.keyword_id)}
        className={cn(linkClass, "inline-flex items-center gap-1")}
        title="De concurrentieanalyse loopt; de brief start automatisch zodra die klaar is."
      >
        <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
        Analyse loopt…
      </Link>
    )
  }
  if (row.brief) {
    const label =
      row.brief.status === "completed"
        ? "Brief bekijken"
        : row.brief.status === "failed"
          ? "Brief mislukt"
          : "Brief wordt gemaakt"
    return (
      <Link href={briefHref(customerId, row.brief.analysis_id, row.brief.keyword_id)} className={linkClass}>
        {label}
      </Link>
    )
  }
  if (row.action === "brief") {
    return (
      <button type="button" onClick={() => onBrief(row)} className={cn(linkClass, "cursor-pointer")}>
        {OPPORTUNITY_ACTION_LABELS.brief}
      </button>
    )
  }
  if (SOON_ACTIONS.includes(row.action)) {
    return (
      <span
        title="Binnenkort"
        aria-disabled="true"
        className="cursor-not-allowed font-semibold whitespace-nowrap text-muted-foreground"
      >
        {OPPORTUNITY_ACTION_LABELS[row.action]}
        <span className="sr-only"> (binnenkort)</span>
      </span>
    )
  }
  return <span className="text-muted-foreground">{OPPORTUNITY_ACTION_LABELS.later}</span>
}

function OpportunityRow({
  row,
  rank,
  customerId,
  selected,
  selectable,
  expanded,
  onToggleExpanded,
  onSelectedChange,
  onBrief,
}: {
  row: Opportunity
  rank: number
  customerId: string
  selected: boolean
  /** Uit als het maximum bereikt is (aangevinkte rijen blijven uit te vinken). */
  selectable: boolean
  expanded: boolean
  onToggleExpanded: () => void
  onSelectedChange: (selected: boolean) => void
  onBrief: (row: Opportunity) => void
}) {
  const pill = OPPORTUNITY_TYPE_PILL[row.type]
  const variants = row.variants.length
  return (
    <tr className={cn("border-b", selected && "bg-blue-50/70 dark:bg-blue-950/30")}>
      <td className={cn(num, "text-muted-foreground")}>{rank}</td>
      <td className={td}>
        <input
          type="checkbox"
          checked={selected}
          disabled={!selected && !selectable}
          onChange={(event) => onSelectedChange(event.target.checked)}
          aria-label={`Selecteer ${row.keyword} voor een brief`}
          title={!selected && !selectable ? "Het maximum aantal zoekwoorden per analyse is bereikt." : undefined}
          className={checkboxClass}
        />
      </td>
      <th scope="row" className={cn(td, "text-left font-normal")}>
        <Link
          href={keywordDetailHref(customerId, row.keyword)}
          className="block font-semibold break-words underline-offset-2 hover:underline"
          title="Naar Zoekwoorddetail"
        >
          {row.keyword}
        </Link>
        {variants > 0 && (
          <button
            type="button"
            onClick={onToggleExpanded}
            aria-expanded={expanded}
            className="mt-0.5 inline-flex cursor-pointer items-center gap-0.5 text-xs text-muted-foreground hover:text-foreground"
            title={row.merged_by === "ai" ? "Samengevoegd door Claude" : "Zelfde parent topic in Ahrefs"}
          >
            {expanded ? (
              <ChevronDown className="size-3" aria-hidden="true" />
            ) : (
              <ChevronRight className="size-3" aria-hidden="true" />
            )}
            +{variants} {variants === 1 ? "variant" : "varianten"}
          </button>
        )}
        {expanded && variants > 0 && (
          <ul className="mt-1 space-y-0.5 text-xs text-muted-foreground">
            {row.variants.map((variant) => (
              <li key={variant.keyword} className="flex justify-between gap-2">
                <span className="min-w-0 break-words">{variant.keyword}</span>
                <span className="shrink-0 tabular-nums">{formatInt(variant.volume)}</span>
              </li>
            ))}
          </ul>
        )}
      </th>
      <td className={td}>
        <Pill tone={pill.tone} className={pill.className}>
          {OPPORTUNITY_TYPE_LABELS[row.type]}
        </Pill>
      </td>
      <td className={td} title={row.url ? `Rankt met ${shortUrl(row.url)}` : undefined}>
        <Position row={row} />
      </td>
      <td className={num}>{formatInt(row.volume)}</td>
      <td className={num}>{formatInt(row.traffic_potential)}</td>
      <td className={num}>{formatInt(row.kd)}</td>
      <td className={cn(num, "whitespace-nowrap")}>{row.cpc_eur == null ? muted : formatEur(row.cpc_eur)}</td>
      <td className={td}>
        <ScoreBar row={row} />
      </td>
      <td className={td}>
        <Action row={row} customerId={customerId} onBrief={onBrief} />
      </td>
    </tr>
  )
}

/**
 * Tabel "Gerangschikt op score". Het rangnummer is de plek in de hele lijst, ook binnen een
 * filter. Toont 25 rijen per keer; de selectie (vinkjes) beheert de view.
 */
export function KansenTable({
  rows,
  ranks,
  customerId,
  selected,
  maxSelected,
  onSelectedChange,
  onBrief,
}: {
  rows: Opportunity[]
  /** Rangnummer per `key` in de hele lijst. */
  ranks: Map<string, number>
  customerId: string
  selected: ReadonlySet<string>
  maxSelected: number
  onSelectedChange: (key: string, selected: boolean) => void
  onBrief: (row: Opportunity) => void
}) {
  const [visible, setVisible] = useState(PAGE_SIZE)
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set())
  const selectable = selected.size < maxSelected
  const shown = rows.slice(0, visible)

  function toggleExpanded(key: string) {
    setExpanded((current) => {
      const next = new Set(current)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  }

  return (
    <div className="space-y-3">
      <div className="overflow-x-auto">
        <table className="w-full table-fixed text-[13px]" style={{ minWidth: MIN_WIDTH }}>
          <colgroup>
            <col style={{ width: RANK_WIDTH }} />
            <col style={{ width: CHECK_WIDTH }} />
            <col />
            <col style={{ width: TYPE_WIDTH }} />
            <col style={{ width: POSITION_WIDTH }} />
            <col style={{ width: VOLUME_WIDTH }} />
            <col style={{ width: POTENTIAL_WIDTH }} />
            <col style={{ width: KD_WIDTH }} />
            <col style={{ width: CPC_WIDTH }} />
            <col style={{ width: SCORE_WIDTH }} />
            <col style={{ width: ACTION_WIDTH }} />
          </colgroup>
          <thead>
            <tr>
              <th scope="col" className={th}>
                #
              </th>
              <th scope="col" className={th}>
                <span className="sr-only">Selectie voor een brief</span>
              </th>
              <th scope="col" className={th}>
                Zoekwoord
              </th>
              <th scope="col" className={th}>
                Type
              </th>
              <th scope="col" className={th}>
                Positie
              </th>
              <th scope="col" className={th}>
                Volume
              </th>
              <th scope="col" className={th} title="Ahrefs traffic potential">
                Verkeerspot.
              </th>
              <th scope="col" className={th}>
                KD
              </th>
              <th scope="col" className={th}>
                CPC
              </th>
              <th scope="col" className={th}>
                Score
              </th>
              <th scope="col" className={th}>
                Actie
              </th>
            </tr>
          </thead>
          <tbody>
            {shown.map((row) => (
              <OpportunityRow
                key={row.key}
                row={row}
                rank={ranks.get(row.key) ?? 0}
                customerId={customerId}
                selected={selected.has(row.key)}
                selectable={selectable}
                expanded={expanded.has(row.key)}
                onToggleExpanded={() => toggleExpanded(row.key)}
                onSelectedChange={(value) => onSelectedChange(row.key, value)}
                onBrief={onBrief}
              />
            ))}
          </tbody>
        </table>
      </div>
      {rows.length > visible && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-xs text-muted-foreground">
            {formatInt(visible)} van {formatInt(rows.length)} kansen
          </p>
          <Button variant="outline" size="sm" onClick={() => setVisible((value) => value + PAGE_SIZE)}>
            Toon meer
            <ChevronDown aria-hidden="true" />
          </Button>
        </div>
      )}
    </div>
  )
}
