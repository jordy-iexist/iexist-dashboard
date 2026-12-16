"use client"

import { useRouter, useSearchParams } from "next/navigation"
import { useCallback, useEffect, useMemo, useState } from "react"

import { EmptyState, ErrorNote } from "@/components/analytics/states"
import { Button } from "@/components/ui/button"
import { Board } from "@/components/werkvoorraad/Board"
import { BoardHeader } from "@/components/werkvoorraad/BoardHeader"
import { NewTaskDialog } from "@/components/werkvoorraad/NewTaskDialog"
import { BoardNotice, BoardSkeleton } from "@/components/werkvoorraad/parts"
import { SelectionBar } from "@/components/werkvoorraad/SelectionBar"
import { boardKeyOf, useWorkBoard } from "@/components/werkvoorraad/use-work-board"
import type { KansSelection } from "@/components/werkvoorraad/WorkCard"
import { WorkItemDialog } from "@/components/werkvoorraad/WorkItemDialog"
import { createProposal, MAX_PROPOSAL_CARDS, proposalHref, ProposalError } from "@/lib/proposals"
import { writeUrlParams } from "@/lib/url-state"
import {
  BOARD_PARAMS,
  isOpportunityStatus,
  parseBoardFilters,
  type BoardFilters,
  type WorkCard,
  type WorkColumn,
  type WorkStatus,
} from "@/lib/work-queue"
import { cn } from "@/lib/utils"

const NO_CARDS: WorkCard[] = []

/** Bord met filters uit het adres (`klant`, `medewerker`, `soort`, `bron`, `taak`). */
export function WorkBoardPage({ currentUserId }: { currentUserId: string | null }) {
  const searchParams = useSearchParams()
  const filters = useMemo(() => parseBoardFilters(searchParams), [searchParams])
  const router = useRouter()
  const [newTaskStatus, setNewTaskStatus] = useState<WorkStatus | null>(null)
  // Selectiemodus voor een voorstel: gekozen kaarten (in volgorde van aanvinken) uit de kolom Kans.
  const [selecting, setSelecting] = useState(false)
  const [picked, setPicked] = useState<string[]>([])
  const [creating, setCreating] = useState(false)
  const [selectionError, setSelectionError] = useState<string | null>(null)

  const board = useWorkBoard({
    customerId: filters.customerId,
    assigneeId: filters.assigneeId,
    // Ook tijdens het kiezen niet verversen, anders verschuift het bord onder de selectie.
    paused: newTaskStatus !== null || filters.cardId !== null || selecting,
  })
  const { move, setDragging } = board

  const setFilters = useCallback(
    (patch: Partial<Pick<BoardFilters, "customerId" | "assigneeId" | "kind" | "source" | "cardId">>) => {
      const params: Record<string, string | null> = {}
      if ("customerId" in patch) params[BOARD_PARAMS.customer] = patch.customerId ?? null
      if ("assigneeId" in patch) params[BOARD_PARAMS.assignee] = patch.assigneeId ?? null
      if ("kind" in patch) params[BOARD_PARAMS.kind] = patch.kind ?? null
      if ("source" in patch) params[BOARD_PARAMS.source] = patch.source ?? null
      if ("cardId" in patch) params[BOARD_PARAMS.card] = patch.cardId ?? null
      // Met syncRouter loopt useSearchParams() mee (en daarmee het ophalen bij klant/medewerker).
      writeUrlParams(params, { syncRouter: true })
    },
    []
  )

  const openCard = useCallback((cardId: string) => setFilters({ cardId }), [setFilters])
  const closeCard = useCallback(() => setFilters({ cardId: null }), [setFilters])
  const handleMove = useCallback(
    (cardId: string, toStatus: WorkStatus, toIndex: number) => void move(cardId, toStatus, toIndex),
    [move]
  )
  const dialogMove = useCallback((cardId: string, toStatus: WorkStatus) => move(cardId, toStatus), [move])
  const { remove } = board
  const dialogDelete = useCallback(
    async (cardId: string) => {
      const result = await remove(cardId)
      if (result.ok) closeCard()
      return result
    },
    [remove, closeCard]
  )

  // Browserfilters (soort, bron); gefilterde kolommen houden hun identiteit als er niets wegvalt.
  const columns = board.board?.columns
  const filtered = useMemo<WorkColumn[]>(() => {
    if (!columns) return []
    if (!filters.kind && !filters.source) return columns
    return columns.map((column) => ({
      ...column,
      cards: column.cards.filter(
        (card) => (!filters.kind || card.kind === filters.kind) && (!filters.source || card.source === filters.source)
      ),
    }))
  }, [columns, filters.kind, filters.source])

  const counts = useMemo(() => {
    if (!columns) return null
    const open = filtered.filter((column) => column.status !== "done").flatMap((column) => column.cards)
    const opportunities = open.filter((card) => isOpportunityStatus(card.status)).length
    return {
      opportunities,
      tasks: open.length - opportunities,
      customers: new Set(open.map((card) => card.customer_id)).size,
      shown: filtered.reduce((sum, column) => sum + column.cards.length, 0),
      total: columns.reduce((sum, column) => sum + column.cards.length, 0),
    }
  }, [columns, filtered])

  // --- Selectiemodus ------------------------------------------------------------------------

  const kansCards = columns?.find((column) => column.status === "kans")?.cards ?? NO_CARDS
  // Snoeien tegen de actuele kolom Kans: weg als de kaart niet meer in Kans staat, in een voorstel
  // zit of bij een andere klant hoort dan de eerste gekozen kaart.
  const pruned = useMemo(() => {
    if (picked.length === 0) return picked
    const byId = new Map(kansCards.map((card) => [card.id, card]))
    let customer: string | null = null
    const next: string[] = []
    for (const id of picked) {
      const card = byId.get(id)
      if (!card || card.proposal) continue
      customer ??= card.customer_id
      if (card.customer_id === customer && next.length < MAX_PROPOSAL_CARDS) next.push(id)
    }
    return next.length === picked.length ? picked : next
  }, [picked, kansCards])
  if (pruned !== picked) setPicked(pruned)

  const firstPicked = picked.length ? kansCards.find((card) => card.id === picked[0]) : undefined
  const pickedCustomerId = firstPicked?.customer_id ?? null
  const pickedCustomerName = firstPicked?.customer_name ?? null

  const togglePick = useCallback((cardId: string) => {
    setSelectionError(null)
    setPicked((current) =>
      current.includes(cardId)
        ? current.filter((id) => id !== cardId)
        : current.length >= MAX_PROPOSAL_CARDS
          ? current
          : [...current, cardId]
    )
  }, [])

  const selection = useMemo<KansSelection | null>(
    () =>
      selecting
        ? {
            ids: new Set(picked),
            customerId: pickedCustomerId,
            full: picked.length >= MAX_PROPOSAL_CARDS,
            onToggle: togglePick,
          }
        : null,
    [selecting, picked, pickedCustomerId, togglePick]
  )

  const startSelecting = useCallback(() => {
    setSelecting(true)
    setPicked([])
    setSelectionError(null)
  }, [])

  const cancelSelecting = useCallback(() => {
    setSelecting(false)
    setPicked([])
    setSelectionError(null)
    setCreating(false)
  }, [])

  // Escape stopt het kiezen (niet tijdens het aanmaken).
  useEffect(() => {
    if (!selecting || creating) return
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape" && !event.defaultPrevented) cancelSelecting()
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [selecting, creating, cancelSelecting])

  const { reload } = board
  async function createFromSelection() {
    if (!pickedCustomerId || picked.length === 0 || creating) return
    setCreating(true)
    setSelectionError(null)
    try {
      const detail = await createProposal({ customer_id: pickedCustomerId, card_ids: picked })
      // Blijft "bezig" tot de detailpagina er is.
      router.push(proposalHref(detail.id))
    } catch (error) {
      setSelectionError(error instanceof Error && error.message ? error.message : "Er ging iets mis.")
      setCreating(false)
      // Een kaart staat niet meer in Kans of zit al in een voorstel: het bord bijwerken (de
      // selectie wordt daarna vanzelf gesnoeid).
      if (error instanceof ProposalError && error.status === 409) void reload({ background: true })
    }
  }

  // Vanuit de kaartmodal: een voorstel van alleen deze kaart (voor meer kaarten in één voorstel:
  // "Meer kaarten kiezen").
  async function proposeCard(card: WorkCard): Promise<string | null> {
    try {
      const detail = await createProposal({ customer_id: card.customer_id, card_ids: [card.id] })
      router.push(proposalHref(detail.id))
      return null
    } catch (error) {
      if (error instanceof ProposalError && error.status === 409) void reload({ background: true })
      return error instanceof Error && error.message ? error.message : "Voorstel maken mislukt."
    }
  }

  // Vanuit de kaartmodal: de modal sluiten en het kiezen starten met deze kaart al aangevinkt.
  function pickMoreFrom(card: WorkCard) {
    closeCard()
    setSelecting(true)
    setPicked([card.id])
    setSelectionError(null)
  }

  const selectedCard = useMemo(() => {
    if (!filters.cardId || !columns) return null
    for (const column of columns) {
      const card = column.cards.find((item) => item.id === filters.cardId)
      if (card) return card
    }
    return null
  }, [columns, filters.cardId])

  if (board.status === "loading" && !board.board) return <BoardSkeleton />

  // Het getoonde bord hoort (nog) bij andere klant- of medewerkerfilters: gedimd tot het nieuwe er is.
  const stale = board.boardKey !== null && board.boardKey !== boardKeyOf(filters.customerId, filters.assigneeId)
  const hasFilters = Boolean(filters.customerId || filters.assigneeId || filters.kind || filters.source)
  const notice = board.notice

  return (
    // Vaste hoogte (scherm min. mobiele balk/marges en padding van de layout): kolommen scrollen los.
    <div
      className={cn(
        "flex h-[calc(100svh-5rem)] min-h-[520px] flex-col gap-5 md:h-[calc(100svh-2.75rem)] lg:h-[calc(100svh-3.75rem)]",
        // Ruimte voor de selectiebalk, zodat hij de onderste kaarten niet afdekt.
        selecting && "pb-24"
      )}
    >
      <BoardHeader
        filters={filters}
        opportunityCount={counts?.opportunities ?? null}
        taskCount={counts?.tasks ?? null}
        customerCount={counts?.customers ?? null}
        customers={board.board?.customers ?? []}
        users={board.board?.users ?? []}
        currentUserId={currentUserId}
        refreshing={board.refreshing}
        selecting={selecting}
        onFiltersChange={setFilters}
        onRefresh={() => void board.reload()}
        onNewTask={() => setNewTaskStatus("todo")}
        onStartSelecting={startSelecting}
      />

      {board.status === "error" && !board.board ? (
        <ErrorNote>
          <span className="flex flex-wrap items-center gap-3">
            <span>Het bord kon niet geladen worden: {board.error}</span>
            <Button type="button" variant="outline" size="sm" onClick={() => void board.reload()}>
              Opnieuw proberen
            </Button>
          </span>
        </ErrorNote>
      ) : counts && counts.shown === 0 ? (
        <div aria-busy={stale || undefined} className={stale ? "opacity-60" : undefined}>
          {counts.total === 0 && !hasFilters ? (
            <EmptyState>
              <p className="font-medium text-foreground">Nog geen kansen of taken</p>
              <p className="mt-1">
                Kaarten komen hier vanzelf als kans binnen uit de SEO/GEO-scan, de top 10-analyses, Search
                Console en Aanpassingen; de hoogste score staat bovenaan. Met &ldquo;+ Taak&rdquo; zet je zelf een
                taak op het bord.
              </p>
            </EmptyState>
          ) : (
            <EmptyState>
              <p>Geen kansen of taken met deze filters.</p>
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="mt-3"
                onClick={() => setFilters({ customerId: null, assigneeId: null, kind: null, source: null })}
              >
                Filters wissen
              </Button>
            </EmptyState>
          )}
        </div>
      ) : (
        <Board
          columns={columns ?? []}
          filtered={filtered}
          busy={stale}
          selection={selection}
          onMove={handleMove}
          onDraggingChange={setDragging}
          onOpen={openCard}
          onAddTask={setNewTaskStatus}
        />
      )}

      {(notice || selecting) && (
        // Melding en selectiebalk onder elkaar in één vaste container, zodat ze niet overlappen.
        <div className="pointer-events-none fixed inset-x-0 bottom-4 z-40 flex flex-col items-center gap-2 px-4">
          {notice && (
            <div className="pointer-events-auto w-full max-w-md">
              <BoardNotice
                key={notice.id}
                tone={notice.tone}
                message={notice.message}
                actionLabel={notice.undo ? "Ongedaan maken" : undefined}
                onAction={notice.undo ? board.undo : undefined}
                onDismiss={board.dismissNotice}
              />
            </div>
          )}
          {selecting && (
            <div className="pointer-events-auto w-full max-w-xl">
              <SelectionBar
                count={picked.length}
                customerName={pickedCustomerName}
                creating={creating}
                error={selectionError}
                onCreate={() => void createFromSelection()}
                onCancel={cancelSelecting}
              />
            </div>
          )}
        </div>
      )}

      <WorkItemDialog
        cardId={filters.cardId}
        card={selectedCard}
        users={board.board?.users ?? []}
        onClose={closeCard}
        onPatch={board.patch}
        onMove={dialogMove}
        onDelete={dialogDelete}
        onPropose={proposeCard}
        onPickMore={pickMoreFrom}
      />

      <NewTaskDialog
        open={newTaskStatus !== null}
        onOpenChange={(open) => {
          if (!open) setNewTaskStatus(null)
        }}
        customers={board.board?.customers ?? []}
        users={board.board?.users ?? []}
        defaults={{
          customerId: filters.customerId,
          status: newTaskStatus ?? "todo",
          assigneeId: currentUserId,
        }}
        onCreate={board.create}
      />
    </div>
  )
}
