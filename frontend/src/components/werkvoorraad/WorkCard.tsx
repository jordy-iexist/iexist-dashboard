"use client"

import { Draggable } from "@hello-pangea/dnd"
import { FileText, MessageCircleQuestionMark } from "lucide-react"
import Link from "next/link"
import { memo } from "react"

import { checkboxClass } from "@/components/klanten/analyses/form-controls"
import { Pill, SeverityBadge } from "@/components/livegang/shared"
import { AssigneeAvatar, KindBadge } from "@/components/werkvoorraad/parts"
import { MAX_PROPOSAL_CARDS, PROPOSAL_STATUS_LABELS, proposalHref } from "@/lib/proposals"
import {
  cardMeta,
  cardPointsLine,
  isOpportunityStatus,
  type WorkCard as WorkCardData,
  type WorkCardProposal,
} from "@/lib/work-queue"
import { cn } from "@/lib/utils"

/**
 * Titel met het aantal erachter: "Meta description ontbreekt – 14 pagina's". Een paginakaart
 * ("Content verbeteren /pad") houdt de aantallen in de subregel (`cardPointsLine`).
 */
export function cardTitle(card: Pick<WorkCardData, "title" | "item_count" | "unit"> & { points?: WorkCardData["points"] }): string {
  if (card.item_count <= 0 || card.points) return card.title
  return card.unit ? `${card.title} – ${card.item_count} ${card.unit}` : `${card.title} – ${card.item_count}`
}

/** "Score 6 · moeite klein" op een kaart in Kans of In voorstel. */
export function ScoreLine({ card, className }: { card: Pick<WorkCardData, "score" | "effort">; className?: string }) {
  return (
    <p
      className={cn("truncate text-xs text-muted-foreground", className)}
      title={`Score ${card.score} van 9 (impact × gemak) · moeite ${card.effort}`}
    >
      Score <span className="font-semibold text-foreground tabular-nums">{card.score}</span> · moeite {card.effort}
    </p>
  )
}

/**
 * Keuzestand van een kaart in de selectiemodus (alleen in de kolom Kans):
 * `selected` gekozen, `available` te kiezen, `other_customer` hoort bij een andere klant dan de
 * eerste gekozen kaart, `in_proposal` zit al in een open voorstel, `full` het maximum is bereikt.
 */
export type PickState = "selected" | "available" | "other_customer" | "in_proposal" | "full"

/** Selectie in de kolom Kans; alleen die kolom krijgt hem, zodat de rest niet opnieuw rendert. */
export type KansSelection = {
  ids: ReadonlySet<string>
  /** Klant van de eerst gekozen kaart; null zolang er niets gekozen is. */
  customerId: string | null
  /** Het maximum aantal kaarten is gekozen. */
  full: boolean
  onToggle: (cardId: string) => void
}

export function pickOf(card: Pick<WorkCardData, "id" | "customer_id" | "proposal">, selection: KansSelection): PickState {
  if (selection.ids.has(card.id)) return "selected"
  if (card.proposal) return "in_proposal"
  if (selection.customerId && card.customer_id !== selection.customerId) return "other_customer"
  if (selection.full) return "full"
  return "available"
}

const PICK_TITLES: Partial<Record<PickState, string>> = {
  other_customer: "Een voorstel gaat over één klant",
  in_proposal: "Deze kaart zit al in een voorstel",
  full: `Hooguit ${MAX_PROPOSAL_CARDS} kansen per voorstel`,
}

/** Kleine verwijzing naar het voorstel van de kaart; breekt slepen en de klik op de kaart niet. */
function ProposalLink({ proposal }: { proposal: WorkCardProposal }) {
  return (
    <div className="mt-2 flex flex-wrap items-center gap-1.5">
      {proposal.open_question && (
        <Pill tone="amber" className="font-semibold">
          <MessageCircleQuestionMark className="size-3" aria-hidden />
          Vraag van klant
        </Pill>
      )}
      <Link
        href={proposalHref(proposal.id)}
        // De klik en Enter horen bij de link, niet bij de kaart (die opent anders de kaartmodal).
        onClick={(event) => event.stopPropagation()}
        onKeyDown={(event) => event.stopPropagation()}
        className="inline-flex min-w-0 items-center gap-1 rounded-sm text-xs font-medium text-primary underline-offset-2 outline-none hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/50"
      >
        <FileText className="size-3 shrink-0" aria-hidden />
        <span className="truncate">Voorstel · {PROPOSAL_STATUS_LABELS[proposal.status] ?? proposal.status}</span>
      </Link>
    </div>
  )
}

/**
 * Eén kaart op het bord, sleepbaar. In Kans en In voorstel staat er een regel met score en moeite bij. Klik of Enter opent de kaartmodal; na een sleepactie blokkeert
 * de sleepbibliotheek de klik zelf. Spatie start slepen met het toetsenbord.
 *
 * In de selectiemodus (`selecting`) is slepen uit en openen klik, Enter en spatie de kaartmodal niet:
 * een kaart met `pick` (kolom Kans) wordt aan- of uitgevinkt, de rest is gedimd.
 */
export const WorkCard = memo(function WorkCard({
  card,
  index,
  onOpen,
  selecting = false,
  pick,
  onToggle,
}: {
  card: WorkCardData
  index: number
  onOpen: (cardId: string) => void
  selecting?: boolean
  pick?: PickState
  onToggle?: (cardId: string) => void
}) {
  const title = cardTitle(card)
  const pointsLine = cardPointsLine(card)
  const done = card.status === "done"
  const opportunity = isOpportunityStatus(card.status)
  const proposal = card.proposal ?? null
  const checked = pick === "selected"
  const pickable = selecting && (pick === "selected" || pick === "available")

  function activate() {
    if (!selecting) {
      onOpen(card.id)
      return
    }
    if (pickable) onToggle?.(card.id)
  }

  return (
    <Draggable draggableId={card.id} index={index} isDragDisabled={selecting}>
      {(provided, snapshot) => (
        <div
          ref={provided.innerRef}
          {...provided.draggableProps}
          {...provided.dragHandleProps}
          {...(selecting
            ? {
                role: pick ? "checkbox" : "button",
                "aria-checked": pick ? checked : undefined,
                "aria-disabled": !pickable || undefined,
                tabIndex: pickable ? 0 : -1,
              }
            : {})}
          title={selecting && pick ? PICK_TITLES[pick] : undefined}
          onClick={activate}
          onKeyDown={(event) => {
            if (selecting) {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault()
                activate()
              }
              return
            }
            if (event.key === "Enter" && !snapshot.isDragging) {
              event.preventDefault()
              onOpen(card.id)
            }
          }}
          className={cn(
            // Marge in plaats van `gap` op de lijst: de sleepbibliotheek rekent met marges.
            "mb-2 cursor-pointer rounded-lg border bg-card p-3 text-left shadow-xs outline-none transition-shadow select-none",
            "hover:border-foreground/20 focus-visible:ring-[3px] focus-visible:ring-ring/50",
            snapshot.isDragging && "shadow-lg ring-1 ring-foreground/10",
            selecting && !pickable && "cursor-default opacity-45 hover:border-border",
            checked && "border-primary ring-1 ring-primary"
          )}
        >
          <div className="flex flex-wrap items-center gap-1">
            {selecting && pick && (
              <input
                type="checkbox"
                checked={checked}
                disabled={!pickable}
                readOnly
                tabIndex={-1}
                aria-hidden
                className={cn(checkboxClass, "pointer-events-none mr-1")}
              />
            )}
            <KindBadge kind={card.kind} />
            {card.severity === "hoog" && <SeverityBadge severity="hoog" />}
          </div>
          <p className="mt-2 line-clamp-2 text-sm leading-snug font-semibold break-words" title={title}>
            {title}
          </p>
          {pointsLine && (
            <p className="mt-0.5 line-clamp-2 text-xs text-muted-foreground" title={pointsLine}>
              {pointsLine}
            </p>
          )}
          <p className="mt-0.5 truncate text-xs text-muted-foreground" title={card.customer_name}>
            {card.customer_name}
          </p>
          {opportunity && <ScoreLine card={card} className="mt-2" />}
          <div className={cn("flex items-center justify-between gap-2", opportunity ? "mt-1" : "mt-2")}>
            <span
              className={cn(
                "min-w-0 truncate text-xs",
                done ? "text-green-700 dark:text-green-400" : "text-muted-foreground"
              )}
            >
              {cardMeta(card)}
            </span>
            <AssigneeAvatar userId={card.assignee_id} name={card.assignee_name} />
          </div>
          {proposal ? (
            <ProposalLink proposal={proposal} />
          ) : (
            card.last_proposal && <ProposalLink proposal={card.last_proposal} />
          )}
        </div>
      )}
    </Draggable>
  )
})
