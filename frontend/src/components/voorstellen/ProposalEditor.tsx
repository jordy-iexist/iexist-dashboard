"use client"

import { Loader2, Undo2 } from "lucide-react"

import { Pill } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { EditableField, type FieldSaveState } from "@/components/voorstellen/EditableField"
import {
  CARD_STATUS_LABELS,
  PROPOSAL_LIMITS,
  type ProposalDetail,
  type ProposalItem,
  type ProposalItemField,
} from "@/lib/proposals"

/** Sleutel van een veld in de opslagstand: "intro" of "{itemId}:{veld}". */
export function fieldKey(itemId: string | null, field: ProposalItemField | "intro"): string {
  return itemId ? `${itemId}:${field}` : field
}

/**
 * Waar de kaart van een onderdeel nu staat, als dat niet meer In voorstel is, en of de kaart
 * sinds het schrijven veranderd is. Niets als alles klopt.
 */
export function ItemCardNotes({ item }: { item: ProposalItem }) {
  const card = item.card
  if (!card) {
    return <Pill tone="muted">De kaart bestaat niet meer</Pill>
  }
  const moved = card.status !== "voorstel"
  if (!moved && !card.changed) return null
  return (
    <span className="flex flex-wrap items-center gap-1.5">
      {moved && (
        <Pill tone={card.status === "removed" ? "muted" : "blue"}>
          {card.status === "removed"
            ? "Kaart is verwijderd"
            : `Kaart staat nu in ${CARD_STATUS_LABELS[card.status] ?? card.status}${card.resolved_by_source ? " (opgelost door de bron)" : ""}`}
        </Pill>
      )}
      {card.changed && <Pill tone="amber">Kaart is sinds het schrijven veranderd</Pill>}
    </span>
  )
}

/** Kop van een onderdeel: nummer, categorie, kaartstand en "Uit voorstel halen". */
export function ItemHeader({
  item,
  index,
  canRemove,
  removing,
  onRemove,
}: {
  item: ProposalItem
  index: number
  canRemove: boolean
  removing: boolean
  onRemove?: () => void
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div className="flex min-w-0 flex-wrap items-center gap-1.5">
        <span className="text-xs font-semibold text-muted-foreground tabular-nums">{index + 1}.</span>
        <Pill>{item.category_label}</Pill>
        <ItemCardNotes item={item} />
      </div>
      {onRemove && (
        <span title={canRemove ? "De kaart gaat terug naar Kans" : "Een voorstel heeft minstens één onderdeel"}>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="text-muted-foreground"
            disabled={!canRemove || removing}
            onClick={onRemove}
          >
            {removing ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Undo2 aria-hidden="true" />}
            Uit voorstel halen
          </Button>
        </span>
      )}
    </div>
  )
}

/**
 * Het concept bewerken: de inleiding en per onderdeel titel, uitleg, "Nu", "Voorstel" en impact.
 * Elk veld wordt bij het verlaten opgeslagen (de ouder regelt de wachtrij en de stand per veld).
 */
export function ProposalEditor({
  proposal,
  fields,
  removingItemId,
  onSaveIntro,
  onSaveItem,
  onRemoveItem,
}: {
  proposal: ProposalDetail
  fields: Record<string, FieldSaveState | undefined>
  removingItemId: string | null
  onSaveIntro: (value: string) => void
  onSaveItem: (itemId: string, field: ProposalItemField, value: string) => void
  onRemoveItem: (item: ProposalItem) => void
}) {
  const items = [...proposal.items].sort((a, b) => a.position - b.position)
  const canRemove = items.length > 1

  return (
    <div className="space-y-4">
      <section aria-label="Inleiding" className="rounded-xl border bg-card px-5 py-4">
        <EditableField
          label="Inleiding"
          value={proposal.intro}
          maxLength={PROPOSAL_LIMITS.intro}
          placeholder="Een korte inleiding voor de klant"
          save={fields[fieldKey(null, "intro")]}
          onSave={onSaveIntro}
        />
      </section>

      <ol className="space-y-4">
        {items.map((item, index) => {
          const save = (field: ProposalItemField) => fields[fieldKey(item.id, field)]
          const onSave = (field: ProposalItemField) => (value: string) => onSaveItem(item.id, field, value)
          return (
            <li key={item.id} className="space-y-3 rounded-xl border bg-card px-5 py-4">
              <ItemHeader
                item={item}
                index={index}
                canRemove={canRemove}
                removing={removingItemId === item.id}
                onRemove={() => onRemoveItem(item)}
              />
              <EditableField
                label="Titel"
                value={item.title}
                maxLength={PROPOSAL_LIMITS.title}
                required
                singleLine
                className="text-base font-semibold"
                save={save("title")}
                onSave={onSave("title")}
              />
              <EditableField
                label="Uitleg"
                value={item.description}
                maxLength={PROPOSAL_LIMITS.description}
                placeholder="Wat is er aan de hand en waarom is het belangrijk? (verplicht om te delen)"
                save={save("description")}
                onSave={onSave("description")}
              />
              <div className="grid gap-4 md:grid-cols-2">
                <EditableField
                  label="Nu"
                  value={item.current_text}
                  maxLength={PROPOSAL_LIMITS.current_text}
                  placeholder="Hoe het nu is"
                  save={save("current_text")}
                  onSave={onSave("current_text")}
                />
                <EditableField
                  label="Voorstel"
                  value={item.proposed_text}
                  maxLength={PROPOSAL_LIMITS.proposed_text}
                  placeholder="Wat we voorstellen"
                  save={save("proposed_text")}
                  onSave={onSave("proposed_text")}
                />
              </div>
              <EditableField
                label="Verwachte impact"
                value={item.impact}
                maxLength={PROPOSAL_LIMITS.impact}
                placeholder="Wat het de klant oplevert"
                save={save("impact")}
                onSave={onSave("impact")}
              />
            </li>
          )
        })}
      </ol>
    </div>
  )
}
