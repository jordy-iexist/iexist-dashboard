"use client"

import { useState } from "react"
import { ChevronDown, ChevronRight, Loader2, Undo2 } from "lucide-react"

import { Pill } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { EditableField, type FieldSaveState } from "@/components/voorstellen/EditableField"
import { PointPicker } from "@/components/voorstellen/PointPicker"
import { QuickLink } from "@/components/werkvoorraad/parts"
import {
  CARD_STATUS_LABELS,
  currentPoints,
  EARLIER_OUTCOME_LABELS,
  earlierOutcome,
  earlierPoints,
  isPageItem,
  PROPOSAL_LIMITS,
  proposalPointHref,
  proposalRound,
  type EarlierOutcome,
  type ProposalDetail,
  type ProposalItem,
  type ProposalItemField,
  type ProposalPointField,
  type ProposalPointText,
} from "@/lib/proposals"

/** Sleutel van een veld in de opslagstand: "intro" of "{itemId}:{veld}". */
export function fieldKey(itemId: string | null, field: ProposalItemField | "intro" | "points"): string {
  return itemId ? `${itemId}:${field}` : field
}

/** Sleutel van een veld van één punt in de opslagstand: "{itemId}:punt:{sleutel}:{veld}". */
export function pointFieldKey(itemId: string, pointKey: string, field: ProposalPointField): string {
  return `${itemId}:punt:${pointKey}:${field}`
}

/** "/diensten/seo/": het pad van `card.page_url`, anders uit de kaarttitel "Content verbeteren /diensten/seo/". */
function pagePathOf(item: ProposalItem): string | null {
  const url = item.card?.page_url?.trim()
  if (url) {
    try {
      return decodeURI(new URL(url).pathname) || "/"
    } catch {
      // Geen geldige URL: terugvallen op de titel.
    }
  }
  const title = item.card?.title?.trim()
  if (!title) return null
  return title.replace(/^Content verbeteren\s+/i, "") || null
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
        {isPageItem(item) && (
          <Pill tone="blue" className="max-w-full">
            <span className="truncate">Paginakaart{pagePathOf(item) ? ` · ${pagePathOf(item)}` : ""}</span>
          </Pill>
        )}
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
 *
 * Een onderdeel met een paginakaart krijgt de puntenkiezer (`PointPicker`) en, zodra Claude
 * geschreven heeft, "Teksten per punt" in plaats van de algemene Nu en Voorstel (Figma V6).
 * Met `writingItemId` schrijft Claude dat onderdeel opnieuw: alles is dan alleen-lezen en dat
 * onderdeel toont laadbalken.
 *
 * Bij een aanvulling (ronde 2 of later) staan onderdelen en punten uit eerdere rondes ingeklapt en
 * alleen-lezen onder "Eerder afgesproken"; alleen de huidige ronde is te bewerken.
 */
export function ProposalEditor({
  proposal,
  fields,
  removingItemId,
  writingItemId = null,
  rewriteBusyItemId = null,
  pendingPoints = {},
  onSaveIntro,
  onSaveItem,
  onSavePoints,
  onSavePoint,
  onRewriteItem,
  onRemoveItem,
}: {
  proposal: ProposalDetail
  fields: Record<string, FieldSaveState | undefined>
  removingItemId: string | null
  /** Onderdeel dat Claude nu opnieuw schrijft (voorstel `writing`); null = gewoon bewerken. */
  writingItemId?: string | null
  /** "Tekst opnieuw schrijven" is net ingedrukt bij dit onderdeel. */
  rewriteBusyItemId?: string | null
  /** Gekozen punten die nog naar de server gaan, per onderdeel. */
  pendingPoints?: Record<string, string[] | undefined>
  onSaveIntro: (value: string) => void
  onSaveItem: (itemId: string, field: ProposalItemField, value: string) => void
  onSavePoints: (itemId: string, keys: string[]) => void
  onSavePoint: (itemId: string, pointKey: string, field: ProposalPointField, value: string) => void
  onRewriteItem: (itemId: string) => void
  onRemoveItem: (item: ProposalItem) => void
}) {
  const sorted = [...proposal.items].sort((a, b) => a.position - b.position)
  // Alleen de huidige ronde is te bewerken; eerdere onderdelen staan in "Eerder afgesproken".
  const items = sorted.filter((item) => !item.locked)
  const canRemove = items.length > 1
  const readOnly = writingItemId !== null
  const round = proposalRound(proposal)

  return (
    <div className="space-y-4">
      <section aria-label="Inleiding" className="rounded-xl border bg-card px-5 py-4">
        <EditableField
          label="Inleiding"
          value={proposal.intro}
          maxLength={PROPOSAL_LIMITS.intro}
          placeholder="Een korte inleiding voor de klant"
          disabled={readOnly}
          save={fields[fieldKey(null, "intro")]}
          onSave={onSaveIntro}
        />
      </section>

      {round > 1 && <EarlierAgreedPanel items={sorted} round={round} customerId={proposal.customer_id} />}

      <ol className="space-y-4">
        {items.map((item, index) => {
          const save = (field: ProposalItemField) => fields[fieldKey(item.id, field)]
          const onSave = (field: ProposalItemField) => (value: string) => onSaveItem(item.id, field, value)
          const page = isPageItem(item)
          const lockedKeys = earlierPoints(item).map((point) => point.key)
          const locked = new Set(lockedKeys)
          const selected = pendingPoints[item.id] ?? item.point_keys ?? []
          const newSelected = selected.filter((key) => !locked.has(key))
          const current = currentPoints(item)
          const points = current.length > 0 ? current : null
          // Een onderdeel met eerdere punten blijft in het voorstel; alleen de nieuwe punten wijzigen.
          const removable = canRemove && lockedKeys.length === 0

          if (writingItemId === item.id) {
            return (
              <li key={item.id} className="space-y-3 rounded-xl border bg-card px-5 py-4">
                <ItemHeader item={item} index={index} canRemove={false} removing={false} />
                <RewritingState count={page ? newSelected.length : null} />
              </li>
            )
          }

          return (
            <li key={item.id} className="space-y-3 rounded-xl border bg-card px-5 py-4">
              <ItemHeader
                item={item}
                index={index}
                canRemove={removable && !readOnly}
                removing={removingItemId === item.id}
                onRemove={lockedKeys.length === 0 ? () => onRemoveItem(item) : undefined}
              />
              {page && (
                <PointPicker
                  item={item}
                  selected={selected}
                  disabled={readOnly}
                  save={fields[fieldKey(item.id, "points")]}
                  rewriting={rewriteBusyItemId === item.id}
                  lockedKeys={lockedKeys}
                  onChange={(keys) => onSavePoints(item.id, keys)}
                  onRewrite={() => onRewriteItem(item.id)}
                />
              )}
              <EditableField
                label="Titel"
                value={item.title}
                maxLength={PROPOSAL_LIMITS.title}
                required
                singleLine
                disabled={readOnly}
                className="text-base font-semibold"
                save={save("title")}
                onSave={onSave("title")}
              />
              <EditableField
                label="Uitleg"
                value={item.description}
                maxLength={PROPOSAL_LIMITS.description}
                placeholder="Wat is er aan de hand en waarom is het belangrijk? (verplicht om te delen)"
                disabled={readOnly}
                save={save("description")}
                onSave={onSave("description")}
              />
              {page && points ? (
                <PointTexts
                  itemId={item.id}
                  points={points}
                  fields={fields}
                  disabled={readOnly}
                  onSavePoint={onSavePoint}
                />
              ) : lockedKeys.length > 0 ? (
                // Aanvulling zonder geschreven nieuwe punten: Nu en Voorstel horen bij de eerdere ronde.
                <p className="text-[13px] text-muted-foreground">Nog geen tekst voor de nieuwe punten.</p>
              ) : (
                <div className="grid gap-4 md:grid-cols-2">
                  <EditableField
                    label="Nu"
                    value={item.current_text}
                    maxLength={PROPOSAL_LIMITS.current_text}
                    placeholder="Hoe het nu is"
                    disabled={readOnly}
                    save={save("current_text")}
                    onSave={onSave("current_text")}
                  />
                  <EditableField
                    label="Voorstel"
                    value={item.proposed_text}
                    maxLength={PROPOSAL_LIMITS.proposed_text}
                    placeholder="Wat we voorstellen"
                    disabled={readOnly}
                    save={save("proposed_text")}
                    onSave={onSave("proposed_text")}
                  />
                </div>
              )}
              <EditableField
                label="Verwachte impact"
                value={item.impact}
                maxLength={PROPOSAL_LIMITS.impact}
                placeholder="Wat het de klant oplevert"
                disabled={readOnly}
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

const OUTCOME_TONES: Record<Exclude<EarlierOutcome, null>, "green" | "red" | "amber" | "blue"> = {
  done: "blue",
  akkoord: "green",
  niet_akkoord: "red",
  vraag: "amber",
}

function OutcomePill({ outcome }: { outcome: EarlierOutcome }) {
  if (!outcome) return <Pill tone="muted">Geen keuze</Pill>
  return <Pill tone={OUTCOME_TONES[outcome]}>{EARLIER_OUTCOME_LABELS[outcome]}</Pill>
}

/** "ronde 1" of "ronde 1–2": de eerdere rondes bij een aanvulling in ronde `round`. */
export function earlierRoundsText(round: number): string {
  return round <= 2 ? "ronde 1" : `ronde 1–${round - 1}`
}

/**
 * "Eerder afgesproken (ronde N)": per onderdeel de eerdere punten (of het onderdeel zelf) met de
 * uitkomst (Akkoord, Niet akkoord, Doorgevoerd) en de opmerking van de klant. Ingeklapt en
 * alleen-lezen; er valt niets meer te kiezen of te bewerken.
 */
export function EarlierAgreedPanel({
  items,
  round,
  customerId,
}: {
  items: ProposalItem[]
  round: number
  customerId: string
}) {
  const [open, setOpen] = useState(false)
  const Chevron = open ? ChevronDown : ChevronRight
  const groups = items
    .map((item) => {
      const points = item.locked ? (item.points ?? []) : earlierPoints(item)
      return { item, points }
    })
    .filter(({ item, points }) => item.locked || points.length > 0)
  if (groups.length === 0) return null
  const total = groups.reduce((sum, group) => sum + (group.points.length || 1), 0)

  return (
    <section className="rounded-xl border bg-muted/30 px-5 py-4">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        className="inline-flex items-center gap-1 rounded-sm text-sm font-semibold outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50"
      >
        Eerder afgesproken ({earlierRoundsText(round)})
        <Chevron className="size-3.5" aria-hidden="true" />
      </button>
      <p className="mt-0.5 text-xs text-muted-foreground">
        {total === 1 ? "1 punt" : `${total} punten`} uit een eerdere ronde. Alleen-lezen: de klant kiest hier niet
        opnieuw over.
      </p>
      {open && (
        <ul className="mt-3 space-y-3">
          {groups.map(({ item, points }) => (
            <li key={item.id} className="space-y-1.5 rounded-lg border bg-card px-4 py-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="min-w-0 text-sm font-semibold break-words">{item.title}</p>
                {points.length === 0 && <OutcomePill outcome={earlierOutcome(item)} />}
              </div>
              {points.length === 0 && item.comment?.trim() && (
                <p className="text-xs break-words whitespace-pre-line text-muted-foreground">
                  Klant: &ldquo;{item.comment.trim()}&rdquo;
                </p>
              )}
              {points.length > 0 && (
                <ul className="space-y-1.5">
                  {points.map((point) => (
                    <li key={point.key} className="border-l-2 pl-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <QuickLink
                          href={proposalPointHref(customerId, item, point)}
                          className="min-w-0 text-[13px] break-words"
                        >
                          {point.label}
                        </QuickLink>
                        <OutcomePill outcome={earlierOutcome(point)} />
                      </div>
                      {point.comment?.trim() && (
                        <p className="text-xs break-words whitespace-pre-line text-muted-foreground">
                          Klant: &ldquo;{point.comment.trim()}&rdquo;
                        </p>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

/** Claude schrijft dit onderdeel opnieuw: melding en laadbalken (Figma V6, rechts). */
function RewritingState({ count }: { count: number | null }) {
  return (
    <div aria-busy="true" className="space-y-2">
      <p
        role="status"
        className="flex items-start gap-2 rounded-md bg-muted/60 px-3 py-2.5 text-[13px] text-muted-foreground"
      >
        <Loader2 className="mt-0.5 size-4 shrink-0 animate-spin" aria-hidden="true" />
        {count !== null
          ? `Claude schrijft titel, uitleg, Nu en Voorstel opnieuw voor ${count === 1 ? "het gekozen punt" : `de ${count} gekozen punten`}…`
          : "Claude schrijft dit onderdeel opnieuw…"}
      </p>
      <Skeleton className="h-6 w-full" />
      <Skeleton className="h-12 w-full" />
      <Skeleton className="h-12 w-full" />
      <p className="text-xs text-muted-foreground">
        Velden zijn tijdelijk niet te bewerken. Delen kan pas als het schrijven klaar is.
      </p>
    </div>
  )
}

/**
 * "Teksten per punt": per gekozen punt de naam en Nu + Voorstel, of Aanpak (een punt zonder
 * kant-en-klare tekst). Dit ziet de klant per punt; in te klappen.
 */
function PointTexts({
  itemId,
  points,
  fields,
  disabled,
  onSavePoint,
}: {
  itemId: string
  points: ProposalPointText[]
  fields: Record<string, FieldSaveState | undefined>
  disabled: boolean
  onSavePoint: (itemId: string, pointKey: string, field: ProposalPointField, value: string) => void
}) {
  const [open, setOpen] = useState(true)
  const Chevron = open ? ChevronDown : ChevronRight

  return (
    <section className="space-y-2">
      <div className="flex flex-wrap items-baseline gap-x-2">
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((value) => !value)}
          className="inline-flex items-center gap-1 rounded-sm text-sm font-semibold outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50"
        >
          Teksten per punt ({points.length})
          <Chevron className="size-3.5" aria-hidden="true" />
        </button>
        <span className="text-xs text-muted-foreground">Dit ziet de klant per punt</span>
      </div>
      {open && (
        <ol className="space-y-2">
          {points.map((point, index) => {
            const save = (field: ProposalPointField) => fields[pointFieldKey(itemId, point.key, field)]
            const onSave = (field: ProposalPointField) => (value: string) =>
              onSavePoint(itemId, point.key, field, value)
            const hasComparison = point.current_text.trim() !== "" || point.proposed_text.trim() !== ""
            const hasApproach = point.approach.trim() !== ""
            return (
              <li key={point.key} className="space-y-2 rounded-lg border bg-muted/30 px-4 py-3">
                <EditableField
                  label={`Punt ${index + 1}`}
                  value={point.label}
                  maxLength={PROPOSAL_LIMITS.point_label}
                  required
                  singleLine
                  disabled={disabled}
                  className="font-semibold"
                  save={save("label")}
                  onSave={onSave("label")}
                />
                {(hasComparison || !hasApproach) && (
                  <div className="grid gap-4 md:grid-cols-2">
                    <EditableField
                      label="Nu"
                      value={point.current_text}
                      maxLength={PROPOSAL_LIMITS.point_text}
                      placeholder="Hoe het nu is"
                      disabled={disabled}
                      save={save("current_text")}
                      onSave={onSave("current_text")}
                    />
                    <EditableField
                      label="Voorstel"
                      value={point.proposed_text}
                      maxLength={PROPOSAL_LIMITS.point_text}
                      placeholder="Wat we voorstellen"
                      disabled={disabled}
                      save={save("proposed_text")}
                      onSave={onSave("proposed_text")}
                    />
                  </div>
                )}
                {(hasApproach || !hasComparison) && (
                  <EditableField
                    label="Aanpak"
                    value={point.approach}
                    maxLength={PROPOSAL_LIMITS.point_text}
                    placeholder="Hoe we het aanpakken (als er geen kant-en-klare tekst is)"
                    disabled={disabled}
                    save={save("approach")}
                    onSave={onSave("approach")}
                  />
                )}
              </li>
            )
          })}
        </ol>
      )}
    </section>
  )
}
