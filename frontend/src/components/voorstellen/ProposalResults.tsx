"use client"

// Reacties van de klant op een voorstel (Figma 137:6140): regel met verzonden/beantwoord, vier
// tegels en per onderdeel de keuze, de opmerking, het vervolg (waar de kaart nu staat, of de
// afhandeling van een Vraag) en de specialist. Het interne scherm toont dit bij status `answered`
// en voert `onResolve` uit.

import { Loader2 } from "lucide-react"

import { Button } from "@/components/ui/button"
import { ChoicePill } from "@/components/voorstellen/client/ProposalItemCard"
import type { ProposalDetail } from "@/lib/proposals"
import { STATUS_LABELS } from "@/lib/work-queue"
import { cn } from "@/lib/utils"

type Resolution = "akkoord" | "niet_akkoord"
type Item = ProposalDetail["items"][number]

type Props = {
  proposal: ProposalDetail
  busyItemId: string | null
  onResolve: (itemId: string, resolution: Resolution) => void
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

function FollowUp({
  item,
  busy,
  onResolve,
}: {
  item: Item
  busy: boolean
  onResolve: (itemId: string, resolution: Resolution) => void
}) {
  if (item.choice === "vraag" && !item.resolved_at) {
    return (
      <div className="flex flex-col items-start gap-1.5">
        {(["akkoord", "niet_akkoord"] as const).map((resolution) => (
          <Button
            key={resolution}
            type="button"
            variant="outline"
            size="sm"
            disabled={busy}
            onClick={() => onResolve(item.id, resolution)}
            aria-label={`${RESOLUTION_LABELS[resolution]}: ${item.title}`}
          >
            {busy && <Loader2 aria-hidden="true" className="animate-spin" />}
            {RESOLUTION_LABELS[resolution]}
          </Button>
        ))}
      </div>
    )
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
        <p className="text-xs text-muted-foreground">Kaart: {cardLocation(item)}</p>
      </div>
    )
  }

  return <span className={cn(!item.card && "text-muted-foreground")}>{cardLocation(item)}</span>
}

export function ProposalResults({ proposal, busyItemId, onResolve }: Props) {
  const items = [...proposal.items].sort((a, b) => a.position - b.position)
  const counts = { akkoord: 0, niet_akkoord: 0, vraag: 0 }
  for (const item of items) if (item.choice) counts[item.choice] += 1

  const shared = dayMonth(proposal.shared_at)
  const answered = dayMonthTime(proposal.submitted_at)
  const name = proposal.submitted_name?.trim()
  const meta = [
    shared ? `Verstuurd ${shared}` : null,
    answered ? `beantwoord ${answered}${name ? ` door ${name}` : ""}` : null,
  ]
    .filter(Boolean)
    .join(" · ")

  return (
    <div className="flex flex-col gap-4">
      {meta && <p className="text-[13px] text-muted-foreground">{meta}</p>}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Tile label="Akkoord" value={String(counts.akkoord)} tone="text-green-700 dark:text-green-400" />
        <Tile label="Vraag" value={String(counts.vraag)} tone="text-orange-700 dark:text-orange-400" />
        <Tile label="Niet akkoord" value={String(counts.niet_akkoord)} tone="text-red-700 dark:text-red-400" />
        <Tile label="Reactietijd" value={responseTime(proposal.shared_at, proposal.submitted_at)} />
      </div>

      <section
        aria-labelledby="voorstel-reacties-titel"
        className="flex flex-col gap-4 rounded-xl border bg-card px-6 py-5"
      >
        <h2 id="voorstel-reacties-titel" className="text-base font-semibold">
          Per onderdeel: keuze en vervolg
        </h2>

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
              {items.map((item, index) => (
                <tr key={item.id} className="border-b last:border-b-0">
                  <td className={cn(td, "text-muted-foreground tabular-nums")}>{index + 1}</td>
                  <td className={cn(td, "font-semibold break-words")}>{item.title}</td>
                  <td className={td}>
                    <ChoicePill choice={item.choice} />
                  </td>
                  <td className={cn(td, "break-words whitespace-pre-line")}>
                    {item.comment?.trim() ? <>&ldquo;{item.comment.trim()}&rdquo;</> : dash}
                  </td>
                  <td className={td}>
                    <FollowUp item={item} busy={busyItemId === item.id} onResolve={onResolve} />
                  </td>
                  <td className={cn(td, "font-medium break-words")}>{item.card?.assignee_name?.trim() || dash}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="rounded-lg bg-muted px-4 py-3">
          <p className="text-xs font-semibold">Vastgelegd</p>
          <p className="mt-0.5 text-xs text-muted-foreground">
            Elke keuze is vastgelegd met naam, datum en tijd. Zo is altijd terug te vinden wie waarvoor akkoord gaf.
          </p>
        </div>
      </section>
    </div>
  )
}
