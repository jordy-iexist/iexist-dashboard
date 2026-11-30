"use client"

import { Fragment, useState } from "react"
import Link from "next/link"
import { Check, ChevronDown, ChevronRight, ChevronUp, Loader2, Pencil } from "lucide-react"

import { checkboxClass, selectClass } from "@/components/klanten/analyses/form-controls"
import { formatInt, shortUrl } from "@/components/klanten/analyses/result-parts"
import { IntentPill } from "@/components/klanten/zoekwoorden/IntentPill"
import { Pill } from "@/components/livegang/shared"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { keywordDetailHref } from "@/lib/keyword-detail"
import {
  PRIORITY_LABELS,
  PRIORITY_ORDER,
  PRIORITY_PILL,
  isLandingMuted,
  type ResearchGroup,
  type ResearchKeyword,
  type ResearchPriority,
} from "@/lib/keyword-research"
import { cn } from "@/lib/utils"

/** Zoveel zoekwoorden staan er in een uitgeklapte groep voordat "+ n andere zoekwoorden" komt. */
const PREVIEW_SIZE = 5

// Kolombreedtes in px (inclusief de opvulling van de cel); de groep krijgt de rest.
const CHECK_WIDTH = 40
const GROUP_MIN_WIDTH = 240
const INTENT_WIDTH = 118
const COUNT_WIDTH = 68
const VOLUME_WIDTH = 80
const TOP10_WIDTH = 136
const PRIORITY_WIDTH = 96
const LANDING_WIDTH = 210
const MIN_WIDTH =
  CHECK_WIDTH + GROUP_MIN_WIDTH + INTENT_WIDTH + COUNT_WIDTH + VOLUME_WIDTH + TOP10_WIDTH + PRIORITY_WIDTH + LANDING_WIDTH

// Subtabel van een uitgeklapte groep.
const SUB_VOLUME_WIDTH = 86
const SUB_POSITION_WIDTH = 80
const SUB_COMPETITOR_WIDTH = 210
const SUB_MOVE_WIDTH = 190

const th = "bg-muted p-2 text-left text-xs font-semibold text-muted-foreground first:rounded-l-md last:rounded-r-md"
const subTh = "bg-muted/60 px-2 py-1.5 text-left text-xs font-semibold text-muted-foreground"
const td = "px-2 py-[11px] align-middle"
const subTd = "px-2 py-2 align-middle"
const num = "tabular-nums"

const muted = <span className="text-muted-foreground/60">—</span>

/** Balkje van 56px met "x / n"; de kleur volgt het aandeel in de top 10. */
function Top10Bar({ top10, count }: { top10: number; count: number }) {
  const share = count > 0 ? top10 / count : 0
  const color = share >= 0.5 ? "bg-green-500" : share >= 0.2 ? "bg-amber-500" : "bg-red-500"
  // Ook bij 0 een stipje, zodat de balk leesbaar blijft.
  const width = Math.max(4, Math.round(share * 100))
  return (
    <span className="flex items-center gap-2" title={`${formatInt(top10)} van ${formatInt(count)} zoekwoorden in de top 10`}>
      <span className="h-1.5 w-14 shrink-0 overflow-hidden rounded-full bg-muted" aria-hidden="true">
        <span className={cn("block h-full rounded-full", color)} style={{ width: `${width}%` }} />
      </span>
      <span className="whitespace-nowrap text-muted-foreground tabular-nums">
        {formatInt(top10)} / {formatInt(count)}
      </span>
    </span>
  )
}

function PriorityPill({ priority }: { priority: ResearchPriority | null }) {
  if (!priority) return muted
  const pill = PRIORITY_PILL[priority]
  return (
    <Pill tone={pill.tone} className={pill.className}>
      {PRIORITY_LABELS[priority]}
    </Pill>
  )
}

/** De prioriteit als pill; met `editable` een keuzemenu Hoog/Middel/Laag/Automatisch. */
function PriorityMenu({
  group,
  editable,
  onChange,
}: {
  group: ResearchGroup
  editable: boolean
  onChange: (priority: ResearchPriority | null) => void
}) {
  const [open, setOpen] = useState(false)
  if (!editable) return <PriorityPill priority={group.priority} />

  const autoLabel = group.priority_auto ? PRIORITY_LABELS[group.priority_auto] : "geen"
  const choose = (priority: ResearchPriority | null) => {
    setOpen(false)
    onChange(priority)
  }
  const option = (label: string, selected: boolean, onSelect: () => void) => (
    <button
      type="button"
      onClick={onSelect}
      className="flex w-full cursor-pointer items-center gap-2 rounded-sm px-2 py-1.5 text-left text-[13px] hover:bg-muted focus-visible:bg-muted focus-visible:outline-none"
    >
      <Check className={cn("size-3.5 shrink-0", !selected && "invisible")} aria-hidden="true" />
      {label}
    </button>
  )

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          className="inline-flex cursor-pointer items-center gap-1 rounded-full focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
          aria-label={`Prioriteit van ${group.name}: ${group.priority ? PRIORITY_LABELS[group.priority] : "geen"}${
            group.priority_overridden ? " (handmatig)" : ""
          }. Wijzigen`}
          title={group.priority_overridden ? `Handmatig aangepast (automatisch: ${autoLabel})` : "Prioriteit wijzigen"}
        >
          <PriorityPill priority={group.priority} />
          {group.priority_overridden && <Pencil className="size-3 text-muted-foreground" aria-hidden="true" />}
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-48 p-1">
        <div role="group" aria-label={`Prioriteit van ${group.name}`}>
          {PRIORITY_ORDER.map((priority) =>
            option(PRIORITY_LABELS[priority], group.priority_overridden && group.priority === priority, () =>
              choose(priority)
            )
          )}
          <div className="my-1 border-t" />
          {option(`Automatisch (${autoLabel})`, !group.priority_overridden, () => choose(null))}
        </div>
      </PopoverContent>
    </Popover>
  )
}

function KeywordPosition({ keyword }: { keyword: ResearchKeyword }) {
  if (keyword.position == null) return muted
  return (
    <span className={num} title={keyword.url ? `Rankt met ${shortUrl(keyword.url)}` : undefined}>
      #{Math.round(keyword.position)}
    </span>
  )
}

function BestCompetitor({ keyword }: { keyword: ResearchKeyword }) {
  const best = keyword.best_competitor
  if (!best) return muted
  return (
    <span className="flex min-w-0 items-baseline gap-1.5">
      <span className="min-w-0 truncate" title={best.domain}>
        {best.domain}
      </span>
      <span className="shrink-0 text-muted-foreground tabular-nums">#{Math.round(best.position)}</span>
    </span>
  )
}

/** Keuzelijst "Verplaatsen naar…" met de andere groepen. */
function MoveSelect({
  keyword,
  groupId,
  groups,
  editable,
  moving,
  onMove,
}: {
  keyword: ResearchKeyword
  groupId: string
  groups: ResearchGroup[]
  editable: boolean
  moving: boolean
  onMove: (target: string | null) => void
}) {
  if (moving) {
    return (
      <span role="status" className="flex items-center gap-1.5 text-xs text-muted-foreground">
        <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
        Verplaatsen…
      </span>
    )
  }
  return (
    <select
      value=""
      disabled={!editable}
      onChange={(event) => {
        const value = event.target.value
        if (!value) return
        onMove(value === "__original__" ? null : value)
      }}
      aria-label={`Verplaats ${keyword.keyword} naar een andere groep`}
      className={cn(selectClass, "h-8 px-2 text-xs")}
    >
      <option value="">Verplaatsen naar…</option>
      {keyword.moved && <option value="__original__">Terug naar oorspronkelijke groep</option>}
      {groups
        .filter((group) => group.id !== groupId)
        .map((group) => (
          <option key={group.id} value={group.id}>
            {group.name}
          </option>
        ))}
    </select>
  )
}

/** De zoekwoorden van een uitgeklapte groep: eerst vijf, dan "+ n andere zoekwoorden". */
function GroupKeywords({
  group,
  groups,
  customerId,
  editable,
  movingKeys,
  onMove,
}: {
  group: ResearchGroup
  groups: ResearchGroup[]
  customerId: string
  editable: boolean
  movingKeys: ReadonlySet<string>
  onMove: (keyword: ResearchKeyword, target: string | null) => void
}) {
  const [showAll, setShowAll] = useState(false)
  const rest = group.keywords.slice(PREVIEW_SIZE)
  const shown = showAll ? group.keywords : group.keywords.slice(0, PREVIEW_SIZE)
  const restVolume = rest.reduce((sum, keyword) => sum + (keyword.volume ?? 0), 0)

  if (group.keywords.length === 0) {
    return <p className="px-2 py-3 text-[13px] text-muted-foreground">Deze groep heeft geen zoekwoorden meer.</p>
  }

  return (
    <table className="w-full table-fixed text-[13px]">
      <colgroup>
        <col />
        <col style={{ width: SUB_VOLUME_WIDTH }} />
        <col style={{ width: SUB_POSITION_WIDTH }} />
        <col style={{ width: SUB_COMPETITOR_WIDTH }} />
        <col style={{ width: SUB_MOVE_WIDTH }} />
      </colgroup>
      <thead>
        <tr>
          <th scope="col" className={cn(subTh, "rounded-l-md")}>
            Zoekwoord
          </th>
          <th scope="col" className={subTh}>
            Volume
          </th>
          <th scope="col" className={subTh}>
            Positie
          </th>
          <th scope="col" className={subTh} title="De best scorende van de top 5 uit de concurrentenscan">
            Beste concurrent
          </th>
          <th scope="col" className={cn(subTh, "rounded-r-md")}>
            <span className="sr-only">Verplaatsen</span>
          </th>
        </tr>
      </thead>
      <tbody>
        {shown.map((keyword) => (
          <tr key={keyword.key} className="border-b last:border-b-0">
            <th scope="row" className={cn(subTd, "text-left font-normal")}>
              <span className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5">
                <Link
                  href={keywordDetailHref(customerId, keyword.keyword)}
                  className="break-words underline-offset-2 hover:underline"
                  title="Naar Zoekwoorddetail"
                >
                  {keyword.keyword}
                </Link>
                {keyword.moved && <Pill>Verplaatst</Pill>}
              </span>
            </th>
            <td className={cn(subTd, num)}>{formatInt(keyword.volume)}</td>
            <td className={subTd}>
              <KeywordPosition keyword={keyword} />
            </td>
            <td className={subTd}>
              <BestCompetitor keyword={keyword} />
            </td>
            <td className={subTd}>
              <MoveSelect
                keyword={keyword}
                groupId={group.id}
                groups={groups}
                editable={editable}
                moving={movingKeys.has(keyword.key)}
                onMove={(target) => onMove(keyword, target)}
              />
            </td>
          </tr>
        ))}
        {rest.length > 0 && (
          <tr>
            <td className={subTd}>
              <button
                type="button"
                onClick={() => setShowAll((value) => !value)}
                aria-expanded={showAll}
                className="inline-flex cursor-pointer items-center gap-1 font-medium underline-offset-2 hover:underline"
              >
                {showAll ? (
                  <>
                    <ChevronUp className="size-3.5" aria-hidden="true" />
                    Minder tonen
                  </>
                ) : (
                  <>+ {formatInt(rest.length)} {rest.length === 1 ? "ander zoekwoord" : "andere zoekwoorden"}</>
                )}
              </button>
            </td>
            <td className={cn(subTd, num, "text-muted-foreground")}>{showAll ? null : formatInt(restVolume)}</td>
            <td className={subTd}>{showAll ? null : muted}</td>
            <td className={subTd}>{showAll ? null : muted}</td>
            <td className={subTd} />
          </tr>
        )}
      </tbody>
    </table>
  )
}

/**
 * Tabel "Zoekwoordgroepen". Per groep een vinkje (mee naar de klant), de prioriteit als
 * keuzemenu en uitklappen voor de zoekwoorden, die je naar een andere groep kunt verplaatsen.
 * Niet-aangevinkte groepen staan grijs. De view slaat elke wijziging op (PATCH edits).
 */
export function GroepenTable({
  groups,
  customerId,
  editable,
  movingKeys,
  onIncludedChange,
  onPriorityChange,
  onMove,
}: {
  groups: ResearchGroup[]
  customerId: string
  /** Uit tijdens een lopende run: dan valt er niets te wijzigen. */
  editable: boolean
  /** Zoekwoorden die nu verplaatst worden (spinner). */
  movingKeys: ReadonlySet<string>
  onIncludedChange: (group: ResearchGroup, included: boolean) => void
  onPriorityChange: (group: ResearchGroup, priority: ResearchPriority | null) => void
  onMove: (keyword: ResearchKeyword, target: string | null) => void
}) {
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set())

  function toggleExpanded(id: string) {
    setExpanded((current) => {
      const next = new Set(current)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full table-fixed text-[13px]" style={{ minWidth: MIN_WIDTH }}>
        <colgroup>
          <col style={{ width: CHECK_WIDTH }} />
          <col />
          <col style={{ width: INTENT_WIDTH }} />
          <col style={{ width: COUNT_WIDTH }} />
          <col style={{ width: VOLUME_WIDTH }} />
          <col style={{ width: TOP10_WIDTH }} />
          <col style={{ width: PRIORITY_WIDTH }} />
          <col style={{ width: LANDING_WIDTH }} />
        </colgroup>
        <thead>
          <tr>
            <th scope="col" className={th}>
              <span className="sr-only">Mee naar de klant</span>
            </th>
            <th scope="col" className={th}>
              Groep
            </th>
            <th scope="col" className={th}>
              Intentie
            </th>
            <th scope="col" className={th}>
              Aantal
            </th>
            <th scope="col" className={th}>
              Volume
            </th>
            <th scope="col" className={th}>
              Top 10
            </th>
            <th scope="col" className={th}>
              Prioriteit
            </th>
            <th scope="col" className={th}>
              Landingspagina
            </th>
          </tr>
        </thead>
        <tbody>
          {groups.map((group) => {
            const isOpen = expanded.has(group.id)
            const dim = !group.included
            const panelId = `groep-${group.id}-zoekwoorden`
            return (
              <Fragment key={group.id}>
                <tr className={cn("border-b", isOpen && "bg-muted/40")}>
                  <td className={td}>
                    <input
                      type="checkbox"
                      checked={group.included}
                      disabled={!editable}
                      onChange={(event) => onIncludedChange(group, event.target.checked)}
                      aria-label={`${group.name} mee naar de klant`}
                      className={checkboxClass}
                    />
                  </td>
                  <th scope="row" className={cn(td, "text-left font-normal")}>
                    <button
                      type="button"
                      onClick={() => toggleExpanded(group.id)}
                      aria-expanded={isOpen}
                      aria-controls={panelId}
                      className={cn(
                        "flex w-full min-w-0 cursor-pointer items-start gap-1 text-left font-semibold",
                        dim && "font-medium text-muted-foreground"
                      )}
                      title={group.service ? `Dienst: ${group.service}` : undefined}
                    >
                      {isOpen ? (
                        <ChevronDown className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
                      ) : (
                        <ChevronRight className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
                      )}
                      <span className="min-w-0 break-words">{group.name}</span>
                    </button>
                  </th>
                  <td className={td}>
                    <IntentPill intent={group.intent} />
                  </td>
                  <td className={cn(td, num, dim && "text-muted-foreground")}>{formatInt(group.count)}</td>
                  <td className={cn(td, num, dim && "text-muted-foreground")}>{formatInt(group.volume)}</td>
                  <td className={td}>
                    <Top10Bar top10={group.top10} count={group.count} />
                  </td>
                  <td className={td}>
                    <PriorityMenu
                      group={group}
                      editable={editable}
                      onChange={(priority) => onPriorityChange(group, priority)}
                    />
                  </td>
                  <td
                    className={cn(td, "break-words", (dim || isLandingMuted(group.landing)) && "text-muted-foreground")}
                    title={group.landing.url ?? undefined}
                  >
                    {group.landing.label}
                  </td>
                </tr>
                {isOpen && (
                  <tr id={panelId} className="border-b">
                    <td />
                    <td colSpan={7} className="pt-1 pr-0 pb-3 pl-2">
                      <GroupKeywords
                        group={group}
                        groups={groups}
                        customerId={customerId}
                        editable={editable}
                        movingKeys={movingKeys}
                        onMove={onMove}
                      />
                    </td>
                  </tr>
                )}
              </Fragment>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
