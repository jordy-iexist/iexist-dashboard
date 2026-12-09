"use client"

import { DragDropContext, type BeforeCapture, type DropResult } from "@hello-pangea/dnd"
import { useCallback, useState } from "react"

import { BoardColumn, PAGE_SIZE } from "@/components/werkvoorraad/BoardColumn"
import { visibleToFullIndex } from "@/components/werkvoorraad/use-work-board"
import type { KansSelection } from "@/components/werkvoorraad/WorkCard"
import { isWorkStatus, STATUS_LABELS, type WorkColumn, type WorkStatus } from "@/lib/work-queue"
import { cn } from "@/lib/utils"

const INITIAL_LIMITS: Record<WorkStatus, number> = {
  kans: PAGE_SIZE,
  voorstel: PAGE_SIZE,
  todo: PAGE_SIZE,
  doing: PAGE_SIZE,
  review: PAGE_SIZE,
  done: PAGE_SIZE,
}

/**
 * De zes kolommen met slepen. `columns` zijn de volledige lijsten uit de backend, `filtered` dezelfde
 * kolommen na de browserfilters (soort, bron). Een drop in de zichtbare lijst wordt omgezet naar een
 * plek in de volledige lijst, zodat de buren kloppen. Kans staat op score: binnen Kans sleep je niet
 * (Kans is dan geen doel); vanuit een andere kolom naar Kans mag wel, de kaart komt op zijn score-plek.
 * In de selectiemodus (`selection` gezet) is slepen uit en vink je kaarten aan in Kans.
 */
export function Board({
  columns,
  filtered,
  busy,
  selection,
  onMove,
  onDraggingChange,
  onOpen,
  onAddTask,
}: {
  columns: WorkColumn[]
  filtered: WorkColumn[]
  busy: boolean
  selection: KansSelection | null
  onMove: (cardId: string, toStatus: WorkStatus, toIndex: number) => void
  onDraggingChange: (dragging: boolean) => void
  onOpen: (cardId: string) => void
  onAddTask: (status: WorkStatus) => void
}) {
  const [limits, setLimits] = useState(INITIAL_LIMITS)
  // Kolom waaruit de kaart gesleept wordt; gezet vóór de bibliotheek de kolommen opmeet.
  const [dragFrom, setDragFrom] = useState<WorkStatus | null>(null)

  const showMore = useCallback(
    (status: WorkStatus) => setLimits((current) => ({ ...current, [status]: current[status] + PAGE_SIZE })),
    []
  )

  function handleBeforeCapture({ draggableId }: BeforeCapture) {
    setDragFrom(columns.find((column) => column.cards.some((card) => card.id === draggableId))?.status ?? null)
  }

  function handleDragEnd(result: DropResult) {
    setDragFrom(null)
    onDraggingChange(false)
    const { destination, source, draggableId } = result
    if (!destination || !isWorkStatus(destination.droppableId)) return
    if (destination.droppableId === source.droppableId && destination.index === source.index) return
    if (destination.droppableId === "kans" && source.droppableId === "kans") return
    const toStatus = destination.droppableId
    const full = columns.find((column) => column.status === toStatus)?.cards ?? []
    const shown = filtered.find((column) => column.status === toStatus)?.cards ?? []
    const visible = shown.slice(0, limits[toStatus]).filter((card) => card.id !== draggableId)
    const toIndex = visibleToFullIndex(
      visible,
      full.filter((card) => card.id !== draggableId),
      destination.index
    )
    onMove(draggableId, toStatus, toIndex)
  }

  return (
    <DragDropContext
      onBeforeCapture={handleBeforeCapture}
      onDragStart={() => onDraggingChange(true)}
      onDragEnd={handleDragEnd}
    >
      <div
        aria-busy={busy || undefined}
        className={cn(
          "flex min-h-0 flex-1 items-start gap-3 overflow-x-auto pb-2 transition-opacity",
          busy && "pointer-events-none opacity-60"
        )}
      >
        {filtered.map((column) => (
          <BoardColumn
            key={column.status}
            status={column.status}
            label={STATUS_LABELS[column.status] ?? column.label}
            cards={column.cards}
            limit={limits[column.status]}
            dropDisabled={column.status === "kans" && dragFrom === "kans"}
            selecting={selection !== null}
            selection={column.status === "kans" ? (selection ?? undefined) : undefined}
            onShowMore={showMore}
            onOpen={onOpen}
            onAddTask={onAddTask}
          />
        ))}
      </div>
    </DragDropContext>
  )
}
