"use client"

// "Punten toevoegen" aan een beantwoord voorstel (aanvulling): per pagina in het voorstel de punten
// die er nog bij kunnen (vinkjes per groep, zoals in `PointPicker`), daaronder de Kans-kaarten van
// dezelfde klant. Punten waarmee de klant eerder niet akkoord ging, staan per pagina in een eigen
// groepje ("Eerder niet akkoord: opnieuw voorleggen"). "Toevoegen en laten schrijven" start de
// nieuwe ronde; daarna schrijft Claude alleen het nieuwe en verloopt het zoals bij een nieuw
// voorstel (bewerken, opnieuw delen).

import { useEffect, useId, useState } from "react"
import { Loader2, Plus, RotateCcw } from "lucide-react"

import { checkboxClass } from "@/components/klanten/analyses/form-controls"
import { Pill } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Skeleton } from "@/components/ui/skeleton"
import { errorMessage } from "@/components/voorstellen/parts"
import {
  extendProposal,
  getExtendOptions,
  MAX_PROPOSAL_CARDS,
  type ExtendOptions,
  type ExtendPointOption,
  type ProposalDetail,
} from "@/lib/proposals"
import { groupPoints, POINT_GROUP_LABELS } from "@/lib/work-queue"
import { cn } from "@/lib/utils"

type Load = { state: "loading" } | { state: "ready"; options: ExtendOptions } | { state: "error"; message: string }

export function ExtendDialog({
  proposal,
  open,
  onOpenChange,
  onExtended,
}: {
  proposal: ProposalDetail
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Het voorstel na het aanvullen (status `writing`). */
  onExtended: (next: ProposalDetail) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[85vh] flex-col sm:max-w-2xl">
        {/* Inhoud alleen als de dialoog open is: elke keer verse opties en een lege keuze. */}
        {open && <ExtendForm proposal={proposal} onCancel={() => onOpenChange(false)} onExtended={onExtended} />}
      </DialogContent>
    </Dialog>
  )
}

function ExtendForm({
  proposal,
  onCancel,
  onExtended,
}: {
  proposal: ProposalDetail
  onCancel: () => void
  onExtended: (next: ProposalDetail) => void
}) {
  const id = useId()
  const [load, setLoad] = useState<Load>({ state: "loading" })
  const [attempt, setAttempt] = useState(0)
  const [points, setPoints] = useState<Record<string, string[]>>({})
  const [cardIds, setCardIds] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    getExtendOptions(proposal.id, controller.signal)
      .then((options) => setLoad({ state: "ready", options }))
      .catch((err: unknown) => {
        if (controller.signal.aborted) return
        setLoad({ state: "error", message: errorMessage(err) })
      })
    return () => controller.abort()
  }, [proposal.id, attempt])

  const pointCount = Object.values(points).reduce((sum, keys) => sum + keys.length, 0)
  const total = pointCount + cardIds.length
  // Ruimte voor nieuwe onderdelen: de grens geldt per aanvulling (aangevulde pagina's tellen mee).
  const pagesChosen = Object.values(points).filter((keys) => keys.length > 0).length
  const cardRoom = Math.max(0, MAX_PROPOSAL_CARDS - pagesChosen)

  function togglePoint(itemId: string, key: string, order: string[]) {
    setPoints((current) => {
      const chosen = new Set(current[itemId] ?? [])
      if (chosen.has(key)) chosen.delete(key)
      else chosen.add(key)
      return { ...current, [itemId]: order.filter((entry) => chosen.has(entry)) }
    })
  }

  function toggleCard(cardId: string) {
    setCardIds((current) => (current.includes(cardId) ? current.filter((entry) => entry !== cardId) : [...current, cardId]))
  }

  async function submit() {
    setBusy(true)
    setError(null)
    try {
      const body = {
        points: Object.fromEntries(Object.entries(points).filter(([, keys]) => keys.length > 0)),
        card_ids: cardIds,
      }
      onExtended(await extendProposal(proposal.id, body))
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  const options = load.state === "ready" ? load.options : null
  const pages = options?.pages.filter((page) => page.points.length > 0) ?? []
  const cards = options?.cards ?? []
  const empty = options !== null && pages.length === 0 && cards.length === 0

  return (
    <>
      <DialogHeader>
        <DialogTitle>Punten toevoegen</DialogTitle>
        <DialogDescription>
          Kies wat er bij dit voorstel komt. Wat de klant eerder koos, blijft staan; de klant kiest daarna alleen over
          het nieuwe. Claude schrijft de nieuwe punten, jij past ze aan en deelt het voorstel opnieuw via dezelfde link.
        </DialogDescription>
      </DialogHeader>

      <div className="-mx-1 min-h-0 flex-1 space-y-5 overflow-y-auto px-1">
        {load.state === "loading" && (
          <div aria-busy="true" aria-label="Opties laden" className="space-y-2">
            <Skeleton className="h-5 w-48" />
            <Skeleton className="h-16 w-full" />
            <Skeleton className="h-16 w-full" />
          </div>
        )}

        {load.state === "error" && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-red-200 bg-red-50 px-3 py-2.5 text-sm text-red-800 dark:border-red-500/40 dark:bg-red-900/20 dark:text-red-200">
            <p className="min-w-0 flex-1">De opties konden niet worden opgehaald: {load.message}</p>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => {
                setLoad({ state: "loading" })
                setAttempt((value) => value + 1)
              }}
            >
              <RotateCcw aria-hidden="true" />
              Opnieuw proberen
            </Button>
          </div>
        )}

        {empty && (
          <div className="rounded-lg border bg-muted/30 px-4 py-4 text-sm">
            <p className="font-medium">Er is nu niets om toe te voegen.</p>
            <p className="mt-1 text-muted-foreground">
              Neem eerst iets over in fase 3 (bijvoorbeeld een sectie in de tab Verbeteren) op een pagina uit dit
              voorstel, of zet een kaart van deze klant in Kans op de werkvoorraad. Daarna verschijnt het hier.
            </p>
          </div>
        )}

        {pages.length > 0 && (
          <section aria-labelledby={`${id}-paginas`} className="space-y-3">
            <h3 id={`${id}-paginas`} className="text-sm font-semibold">
              Nieuwe punten op pagina&apos;s in dit voorstel
            </h3>
            {pages.map((page) => {
              const chosen = new Set(points[page.item_id] ?? [])
              const order = page.points.map((point) => point.key)
              const fresh = page.points.filter((point) => !point.previously_rejected)
              const rejected = page.points.filter((point) => point.previously_rejected)
              const renderPoint = (option: ExtendPointOption) => (
                <PointCheckbox
                  key={option.key}
                  label={option.label}
                  checked={chosen.has(option.key)}
                  busy={busy}
                  onToggle={() => togglePoint(page.item_id, option.key, order)}
                />
              )
              return (
                <div key={page.item_id} className="space-y-2 rounded-lg border bg-muted/30 px-4 py-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="min-w-0 text-sm font-semibold break-words">{page.title}</p>
                    <span className="rounded-full bg-foreground px-2 py-0.5 text-[11px] font-semibold text-background tabular-nums">
                      {chosen.size} van {page.points.length}
                    </span>
                  </div>
                  {groupPoints(fresh).map((group) => (
                    <fieldset key={group.group ?? "overig"} className="space-y-1">
                      <legend className="mb-1 text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
                        {group.group ? POINT_GROUP_LABELS[group.group] : "Overige punten"}
                      </legend>
                      {group.items.map(renderPoint)}
                    </fieldset>
                  ))}
                  {rejected.length > 0 && (
                    <fieldset className="space-y-1">
                      <legend className="mb-1 text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
                        Eerder niet akkoord: opnieuw voorleggen
                      </legend>
                      <p className="text-xs text-muted-foreground">
                        De klant ging hier eerder niet mee akkoord. Claude schrijft het punt opnieuw en de klant kiest
                        er nog een keer over.
                      </p>
                      {rejected.map(renderPoint)}
                    </fieldset>
                  )}
                </div>
              )
            })}
          </section>
        )}

        {cards.length > 0 && (
          <section aria-labelledby={`${id}-kansen`} className="space-y-2">
            <h3 id={`${id}-kansen`} className="text-sm font-semibold">
              Kansen van {proposal.customer_name}
            </h3>
            <p className="text-xs text-muted-foreground">
              Elke kaart wordt een nieuw onderdeel. De kaart gaat naar In voorstel tot de klant gekozen heeft.
            </p>
            <ul className="space-y-1 rounded-lg border bg-muted/30 px-4 py-3">
              {cards.map((card) => {
                const checked = cardIds.includes(card.id)
                const blocked = !checked && cardIds.length >= cardRoom
                return (
                  <li key={card.id}>
                    <label
                      title={blocked ? `Hooguit ${MAX_PROPOSAL_CARDS} onderdelen per voorstel` : undefined}
                      className={cn(
                        "flex items-start gap-2.5 rounded-md py-1 text-sm",
                        busy || blocked ? "cursor-default" : "cursor-pointer"
                      )}
                    >
                      <input
                        type="checkbox"
                        className={cn(checkboxClass, "mt-0.5")}
                        checked={checked}
                        disabled={busy || blocked}
                        onChange={() => toggleCard(card.id)}
                      />
                      <span className="min-w-0 flex-1 break-words">{card.title}</span>
                      <span className="flex shrink-0 flex-wrap items-center gap-1">
                        <Pill>{card.category_label}</Pill>
                        {card.is_page_card && <Pill tone="blue">Paginakaart</Pill>}
                      </span>
                    </label>
                  </li>
                )
              })}
            </ul>
          </section>
        )}
      </div>

      {error && (
        <p role="alert" className="text-[13px] text-red-700 dark:text-red-300">
          {error}
        </p>
      )}

      <DialogFooter>
        <Button type="button" variant="outline" disabled={busy} onClick={onCancel}>
          Annuleren
        </Button>
        <Button type="button" className="font-semibold" disabled={busy || total === 0} onClick={() => void submit()}>
          {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Plus aria-hidden="true" />}
          Toevoegen en laten schrijven
          {total > 0 && <span className="tabular-nums">({total})</span>}
        </Button>
      </DialogFooter>
    </>
  )
}

/** Eén punt met vinkje. */
function PointCheckbox({
  label,
  checked,
  busy,
  onToggle,
}: {
  label: string
  checked: boolean
  busy: boolean
  onToggle: () => void
}) {
  return (
    <label className={cn("flex items-start gap-2.5 rounded-md py-0.5 text-sm", busy ? "cursor-default" : "cursor-pointer")}>
      <input
        type="checkbox"
        className={cn(checkboxClass, "mt-0.5")}
        checked={checked}
        disabled={busy}
        onChange={onToggle}
      />
      <span className={cn("min-w-0 flex-1 break-words", !checked && "text-muted-foreground")}>{label}</span>
    </label>
  )
}
