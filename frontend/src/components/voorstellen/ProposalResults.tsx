"use client"

// Reacties van de klant op een voorstel (Figma 137:6140): regel met verzonden/beantwoord, vier
// tegels en per onderdeel de keuze, de opmerking, het vervolg (waar de kaart nu staat, of de
// afhandeling van een Vraag) en de specialist. Een onderdeel met punten (pagina) heeft onder zijn
// regel een regel per punt met de keuze, de opmerking en de afhandeling van een vraag per punt.
// Het interne scherm toont dit bij status `answered` en voert `onResolve`/`onResolvePoint` uit.
// Bij een aanvulling (ronde 2 of later) staat er een tabel per ronde met een kop (datum en naam);
// de huidige ronde bovenaan, de tegels tellen alleen de huidige ronde.

import { Fragment } from "react"
import { Loader2 } from "lucide-react"

import { Button } from "@/components/ui/button"
import { ChoicePill } from "@/components/voorstellen/client/ProposalItemCard"
import { QuickLink } from "@/components/werkvoorraad/parts"
import {
  pointOutcome,
  proposalCardHref,
  proposalPointHref,
  proposalRound,
  roundOf,
  type ProposalChoice,
  type ProposalDetail,
  type ProposalPointText,
} from "@/lib/proposals"
import { STATUS_LABELS } from "@/lib/work-queue"
import { cn } from "@/lib/utils"

type Resolution = "akkoord" | "niet_akkoord"
type Item = ProposalDetail["items"][number]

type Props = {
  proposal: ProposalDetail
  /** Onderdeel-id, of `pointBusyId(onderdeel, punt)` bij een punt, waarvan de afhandeling loopt. */
  busyId: string | null
  onResolve: (itemId: string, resolution: Resolution) => void
  onResolvePoint: (itemId: string, pointKey: string, resolution: Resolution) => void
}

/** Id voor `busyId` bij de afhandeling van één punt. */
export function pointBusyId(itemId: string, pointKey: string): string {
  return `${itemId}::${pointKey}`
}

const RESOLUTION_LABELS: Record<Resolution, string> = {
  akkoord: "Akkoord na contact",
  niet_akkoord: "Niet akkoord na contact",
}

const COLUMNS: { label: string; width?: number }[] = [
  { label: "#", width: 44 },
  { label: "Aanpassing" },
  { label: "Keuze klant", width: 132 },
  { label: "Opmerking klant" },
  { label: "Vervolg", width: 250 },
  { label: "Specialist", width: 120 },
]

const td = "px-2 py-3 align-top"
const dash = <span className="text-muted-foreground">—</span>

const dayMonthFormat = new Intl.DateTimeFormat("nl-NL", {
  day: "numeric",
  month: "short",
  timeZone: "Europe/Amsterdam",
})
const timeFormat = new Intl.DateTimeFormat("nl-NL", {
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "Europe/Amsterdam",
})

function parse(value: string | null | undefined): Date | null {
  if (!value) return null
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : date
}

/** "25 nov" (zonder punt). */
function dayMonth(value: string | null | undefined): string {
  const date = parse(value)
  return date ? dayMonthFormat.format(date).replace(".", "") : ""
}

/** "27 nov 14:32" */
function dayMonthTime(value: string | null | undefined): string {
  const date = parse(value)
  return date ? `${dayMonth(value)} ${timeFormat.format(date)}` : ""
}

/** Hele dagen tussen delen en beantwoorden: "2 dagen", "1 dag", "Binnen een dag" of "–". */
function responseTime(sharedAt: string | null, submittedAt: string | null): string {
  const shared = parse(sharedAt)
  const submitted = parse(submittedAt)
  if (!shared || !submitted) return "–"
  const days = Math.floor((submitted.getTime() - shared.getTime()) / 86_400_000)
  if (days < 1) return "Binnen een dag"
  return days === 1 ? "1 dag" : `${days} dagen`
}

function Tile({ label, value, tone }: { label: string; value: string; tone?: string }) {
  return (
    <div className="flex min-w-0 flex-col gap-1 rounded-xl border bg-card px-5 py-4">
      <p className="text-[13px] text-muted-foreground">{label}</p>
      <p className={cn("text-2xl leading-8 font-bold tabular-nums", tone)}>{value}</p>
    </div>
  )
}

function cardLocation(item: Item): string {
  const card = item.card
  if (!card) return "Kaart bestaat niet meer"
  if (card.status === "removed") return "Kaart verwijderd van het bord"
  return STATUS_LABELS[card.status] ?? card.status
}

/** Waar de kaart nu staat, als link naar de kaart op de werkvoorraad (als die nog op het bord staat). */
function CardLocation({ item, customerId }: { item: Item; customerId: string }) {
  const href = proposalCardHref(customerId, item)
  return (
    <QuickLink href={href} title={href ? "Open de kaart op de werkvoorraad" : undefined}>
      {cardLocation(item)}
    </QuickLink>
  )
}

function ResolveButtons({
  label,
  busy,
  onResolve,
}: {
  label: string
  busy: boolean
  onResolve: (resolution: Resolution) => void
}) {
  return (
    <div className="flex flex-col items-start gap-1.5">
      {(["akkoord", "niet_akkoord"] as const).map((resolution) => (
        <Button
          key={resolution}
          type="button"
          variant="outline"
          size="sm"
          disabled={busy}
          onClick={() => onResolve(resolution)}
          aria-label={`${RESOLUTION_LABELS[resolution]}: ${label}`}
        >
          {busy && <Loader2 aria-hidden="true" className="animate-spin" />}
          {RESOLUTION_LABELS[resolution]}
        </Button>
      ))}
    </div>
  )
}

function hasPoints(item: Item): item is Item & { points: ProposalPointText[] } {
  return Array.isArray(item.points) && item.points.length > 0
}

/** Eén regel in de tabel van een ronde: een onderdeel, bij punten alleen die van deze ronde. */
type Row = { item: Item; points: ProposalPointText[] | null; choice: ProposalChoice | null }

type RoundSection = {
  round: number
  sharedAt: string | null
  submittedAt: string | null
  submittedName: string | null
  rows: Row[]
}

/** Samenvatting van de keuzes per punt (zelfde regel als de backend). */
function summaryOf(points: ProposalPointText[]): ProposalChoice | null {
  const choices = points.map((point) => point.choice ?? null)
  if (choices.length === 0 || choices.some((choice) => !choice)) return null
  if (choices.includes("vraag")) return "vraag"
  return choices.includes("akkoord") ? "akkoord" : "niet_akkoord"
}

/** De onderdelen en punten verdeeld over de rondes; de huidige ronde eerst, daarna aflopend. */
function roundSections(proposal: ProposalDetail): RoundSection[] {
  const current = proposalRound(proposal)
  const items = [...proposal.items].sort((a, b) => a.position - b.position)
  const rows = new Map<number, Row[]>()
  const add = (round: number, row: Row) => {
    const list = rows.get(round)
    if (list) list.push(row)
    else rows.set(round, [row])
  }
  for (const item of items) {
    if (hasPoints(item)) {
      const byRound = new Map<number, ProposalPointText[]>()
      for (const point of item.points) {
        const round = Math.min(roundOf(point), current)
        byRound.set(round, [...(byRound.get(round) ?? []), point])
      }
      for (const [round, points] of byRound) add(round, { item, points, choice: summaryOf(points) })
    } else {
      add(item.locked ? Math.min(roundOf(item), current) : current, { item, points: null, choice: item.choice })
    }
  }
  return [...rows.entries()]
    .sort(([a], [b]) => b - a)
    .map(([round, list]) => {
      const earlier = round === current ? null : proposal.rounds?.find((entry) => entry.round === round)
      return {
        round,
        sharedAt: earlier ? earlier.shared_at : round === current ? proposal.shared_at : null,
        submittedAt: earlier ? earlier.submitted_at : round === current ? proposal.submitted_at : null,
        submittedName: earlier ? earlier.submitted_name : round === current ? proposal.submitted_name : null,
        rows: list,
      }
    })
}

/** "Verstuurd 25 nov · beantwoord 27 nov 14:32 door Jan" */
function metaText(sharedAt: string | null, submittedAt: string | null, submittedName: string | null): string {
  const shared = dayMonth(sharedAt)
  const answered = dayMonthTime(submittedAt)
  const name = submittedName?.trim()
  return [shared ? `Verstuurd ${shared}` : null, answered ? `beantwoord ${answered}${name ? ` door ${name}` : ""}` : null]
    .filter(Boolean)
    .join(" · ")
}

/** "3 van 5 punten akkoord" over de punten van deze regel (na contact meegeteld). */
function agreedText(points: ProposalPointText[]): string {
  const agreed = points.filter((point) => pointOutcome(point) === "akkoord").length
  return `${agreed} van ${points.length} ${points.length === 1 ? "punt" : "punten"} akkoord`
}

function FollowUp({
  row,
  customerId,
  busy,
  onResolve,
}: {
  row: Row
  customerId: string
  busy: boolean
  onResolve: (itemId: string, resolution: Resolution) => void
}) {
  const { item, points } = row
  if (points) {
    const open = points.some((point) => point.choice === "vraag" && !point.resolution)
    if (open) {
      return (
        <p className="text-muted-foreground">
          Handel de vragen per punt af. Daarna gaat de kaart met de akkoordpunten naar Te doen.
        </p>
      )
    }
    if (row.choice === "vraag") {
      const by = item.resolved_by_name?.trim()
      const at = dayMonthTime(item.resolved_at)
      return (
        <div className="space-y-0.5">
          <p className="font-medium">Vragen afgehandeld</p>
          {(by || at) && (
            <p className="text-xs text-muted-foreground">
              Vastgelegd{by ? ` door ${by}` : ""}
              {at ? ` · ${at}` : ""}
            </p>
          )}
          <p className="text-xs text-muted-foreground">
            Kaart: <CardLocation item={item} customerId={customerId} />
          </p>
        </div>
      )
    }
    return <span className={cn(!item.card && "text-muted-foreground")}>
        <CardLocation item={item} customerId={customerId} />
      </span>
  }

  if (item.done) return <span className="font-medium">Doorgevoerd</span>

  if (item.choice === "vraag" && !item.resolved_at) {
    return <ResolveButtons label={item.title} busy={busy} onResolve={(resolution) => onResolve(item.id, resolution)} />
  }

  if (item.choice === "vraag" && item.resolution) {
    const by = item.resolved_by_name?.trim()
    const at = dayMonthTime(item.resolved_at)
    return (
      <div className="space-y-0.5">
        <p className="font-medium">{RESOLUTION_LABELS[item.resolution]}</p>
        {(by || at) && (
          <p className="text-xs text-muted-foreground">
            Vastgelegd{by ? ` door ${by}` : ""}
            {at ? ` · ${at}` : ""}
          </p>
        )}
        <p className="text-xs text-muted-foreground">
            Kaart: <CardLocation item={item} customerId={customerId} />
          </p>
      </div>
    )
  }

  return <span className={cn(!item.card && "text-muted-foreground")}>
        <CardLocation item={item} customerId={customerId} />
      </span>
}

/** Vervolg van één punt: knoppen bij een open vraag, anders de afhandeling of de uitkomst. */
function PointFollowUp({
  item,
  point,
  busy,
  onResolvePoint,
}: {
  item: Item
  point: ProposalPointText
  busy: boolean
  onResolvePoint: (itemId: string, pointKey: string, resolution: Resolution) => void
}) {
  if (point.choice === "vraag" && !point.resolution) {
    return (
      <ResolveButtons
        label={`${item.title}, ${point.label}`}
        busy={busy}
        onResolve={(resolution) => onResolvePoint(item.id, point.key, resolution)}
      />
    )
  }
  if (point.done) return <span className="font-medium">Doorgevoerd</span>
  const outcome = pointOutcome(point)
  if (!outcome) return dash
  const text = outcome === "akkoord" ? "Gaat mee in de opdracht" : "Komt terug als kans"
  if (point.choice !== "vraag") return <span className="text-muted-foreground">{text}</span>
  const at = dayMonthTime(point.resolved_at)
  return (
    <div className="space-y-0.5">
      <p className="font-medium">{RESOLUTION_LABELS[outcome]}</p>
      <p className="text-xs text-muted-foreground">
        {text}
        {at ? ` · ${at}` : ""}
      </p>
    </div>
  )
}

export function ProposalResults({ proposal, busyId, onResolve, onResolvePoint }: Props) {
  const sections = roundSections(proposal)
  const multiple = sections.length > 1
  // De tegels tellen de huidige ronde (bij een voorstel zonder aanvulling: alles).
  const currentRows = sections[0]?.rows ?? []
  const counts = { akkoord: 0, niet_akkoord: 0, vraag: 0 }
  for (const row of currentRows) if (row.choice) counts[row.choice] += 1

  const meta = metaText(proposal.shared_at, proposal.submitted_at, proposal.submitted_name)

  return (
    <div className="flex flex-col gap-4">
      {meta && !multiple && <p className="text-[13px] text-muted-foreground">{meta}</p>}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Tile label="Akkoord" value={String(counts.akkoord)} tone="text-green-700 dark:text-green-400" />
        <Tile label="Vraag" value={String(counts.vraag)} tone="text-orange-700 dark:text-orange-400" />
        <Tile label="Niet akkoord" value={String(counts.niet_akkoord)} tone="text-red-700 dark:text-red-400" />
        <Tile label="Reactietijd" value={responseTime(proposal.shared_at, proposal.submitted_at)} />
      </div>
      {multiple && (
        <p className="-mt-1 text-xs text-muted-foreground">De tellers gaan over de laatste ronde.</p>
      )}

      {sections.map((section, sectionIndex) => (
        <RoundTable
          key={section.round}
          section={section}
          title={
            multiple
              ? `Ronde ${section.round}${section.round > 1 ? " (aanvulling)" : ""}: keuze en vervolg`
              : "Per onderdeel: keuze en vervolg"
          }
          meta={multiple ? metaText(section.sharedAt, section.submittedAt, section.submittedName) : ""}
          footer={sectionIndex === sections.length - 1}
          customerId={proposal.customer_id}
          busyId={busyId}
          onResolve={onResolve}
          onResolvePoint={onResolvePoint}
        />
      ))}
    </div>
  )
}

function RoundTable({
  section,
  title,
  meta,
  footer,
  customerId,
  busyId,
  onResolve,
  onResolvePoint,
}: {
  section: RoundSection
  title: string
  meta: string
  /** "Vastgelegd" onder de laatste tabel. */
  footer: boolean
  customerId: string
  busyId: string | null
  onResolve: (itemId: string, resolution: Resolution) => void
  onResolvePoint: (itemId: string, pointKey: string, resolution: Resolution) => void
}) {
  const titleId = `voorstel-reacties-ronde-${section.round}`
  return (
    <section aria-labelledby={titleId} className="flex flex-col gap-4 rounded-xl border bg-card px-6 py-5">
      <div className="space-y-0.5">
        <h2 id={titleId} className="text-base font-semibold">
          {title}
        </h2>
        {meta && <p className="text-[13px] text-muted-foreground">{meta}</p>}
      </div>

      <div className="overflow-x-auto">
        <table className="w-full min-w-[880px] table-fixed text-[13px]">
          <colgroup>
            {COLUMNS.map((column) => (
              <col key={column.label} style={column.width ? { width: column.width } : undefined} />
            ))}
          </colgroup>
          <thead>
            <tr>
              {COLUMNS.map((column) => (
                <th
                  key={column.label}
                  scope="col"
                  className="bg-muted p-2 text-left text-xs font-semibold text-muted-foreground first:rounded-l-md last:rounded-r-md"
                >
                  {column.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {section.rows.map((row, index) => {
              const { item } = row
              const points = row.points
              const agreed = points ? agreedText(points) : null
              return (
                <Fragment key={item.id}>
                  <tr className={cn(!points && "border-b last:border-b-0")}>
                    <td className={cn(td, "text-muted-foreground tabular-nums")}>{index + 1}</td>
                    <td className={cn(td, "break-words")}>
                      <p className="font-semibold">{item.title}</p>
                      {agreed && <p className="mt-0.5 text-xs text-muted-foreground">{agreed}</p>}
                    </td>
                    <td className={td}>
                      <ChoicePill choice={row.choice} />
                    </td>
                    <td className={cn(td, "break-words whitespace-pre-line")}>
                      {points ? (
                        <span className="text-muted-foreground">Per punt hieronder</span>
                      ) : item.comment?.trim() ? (
                        <>&ldquo;{item.comment.trim()}&rdquo;</>
                      ) : (
                        dash
                      )}
                    </td>
                    <td className={td}>
                      <FollowUp row={row} customerId={customerId} busy={busyId === item.id} onResolve={onResolve} />
                    </td>
                    <td className={cn(td, "font-medium break-words")}>{item.card?.assignee_name?.trim() || dash}</td>
                  </tr>
                  {points &&
                    points.map((point, pointIndex) => (
                      <tr
                        key={point.key}
                        className={cn("bg-muted/40", pointIndex === points.length - 1 && "border-b last:border-b-0")}
                      >
                        <td className={cn(td, "py-2 text-right text-xs text-muted-foreground tabular-nums")}>
                          {index + 1}.{pointIndex + 1}
                        </td>
                        <td className={cn(td, "py-2 break-words")}>
                          <QuickLink href={proposalPointHref(customerId, item, point)}>{point.label}</QuickLink>
                        </td>
                        <td className={cn(td, "py-2")}>
                          <ChoicePill choice={point.choice ?? null} />
                        </td>
                        <td className={cn(td, "py-2 break-words whitespace-pre-line")}>
                          {point.comment?.trim() ? <>&ldquo;{point.comment.trim()}&rdquo;</> : dash}
                        </td>
                        <td className={cn(td, "py-2")}>
                          <PointFollowUp
                            item={item}
                            point={point}
                            busy={busyId === pointBusyId(item.id, point.key)}
                            onResolvePoint={onResolvePoint}
                          />
                        </td>
                        <td className={cn(td, "py-2")} />
                      </tr>
                    ))}
                </Fragment>
              )
            })}
          </tbody>
        </table>
      </div>

      {footer && (
        <div className="rounded-lg bg-muted px-4 py-3">
          <p className="text-xs font-semibold">Vastgelegd</p>
          <p className="mt-0.5 text-xs text-muted-foreground">
            Elke keuze is vastgelegd met naam, datum en tijd. Zo is altijd terug te vinden wie waarvoor akkoord gaf.
          </p>
        </div>
      )}
    </section>
  )
}
