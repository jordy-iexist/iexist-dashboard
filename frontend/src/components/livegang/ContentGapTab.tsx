"use client"

import { Check, Copy, Loader2, RotateCcw, Sparkles, X } from "lucide-react"
import { useMemo, useState } from "react"

import { Button } from "@/components/ui/button"
import {
  copyText,
  gapGroups,
  gapSubline,
  suggestionTitle,
  type ContentGapFocus,
  type ContentItemInfo,
} from "@/components/livegang/scan/content-logic"
import {
  ContentSuggestionSheet,
  gapCopyText,
  SuggestionStatusSelect,
} from "@/components/livegang/scan/ContentSuggestionSheet"
import { ActionMenu, Card, type ActionMenuItem } from "@/components/livegang/scan/ui"
import { updateSuggestionStatus, type ContentSuggestion, type SuggestionStatus } from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

export type ContentGapTabProps = {
  /** Voorstellen voor nieuwe content van de scan; null zolang ze laden. */
  suggestions: ContentSuggestion[] | null
  loadError: string | null
  /** Punten van de checklist (codes en namen, volgorde). */
  items: ContentItemInfo[]
  /** Is de contentgap-analyse al eens gedraaid voor deze scan? */
  analysed: boolean
  /** Er loopt een scan of AI-analyse. */
  analysing: boolean
  /** Sprong vanuit het Overzicht of de Checklist: punt bovenaan, eventueel een voorstel open. */
  focus: ContentGapFocus | null
  onRun: () => Promise<void>
  /** Na een statuswijziging: lijst bijwerken en de checklist verversen. */
  onUpdated: (next: ContentSuggestion) => void
}

/** Tab Nieuwe content van fase 3: voorstellen van de contentgap-agent per checklistpunt, met een paneel per voorstel. */
export function ContentGapTab({
  suggestions,
  loadError,
  items,
  analysed,
  analysing,
  focus,
  onRun,
  onUpdated,
}: ContentGapTabProps) {
  const [showHandled, setShowHandled] = useState(false)
  const [openId, setOpenId] = useState<string | null>(null)
  const [focusItem, setFocusItem] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [copiedId, setCopiedId] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Sprong vanuit een andere tab: bij elke nieuwe nonce het punt bovenaan zetten en het voorstel openen.
  const [focusNonce, setFocusNonce] = useState<number | null>(null)
  if (focus && focus.nonce !== focusNonce) {
    setFocusNonce(focus.nonce)
    setFocusItem(focus.item ?? null)
    setOpenId(focus.suggestionId ?? null)
    const target = focus.suggestionId ? suggestions?.find((s) => s.id === focus.suggestionId) : null
    if (target && target.status !== "open") setShowHandled(true)
  }

  const groups = useMemo(() => {
    const all = gapGroups(suggestions ?? [], items)
    return focusItem ? [...all].sort((a, b) => Number(b.key === focusItem) - Number(a.key === focusItem)) : all
  }, [suggestions, items, focusItem])
  const handledCount = (suggestions ?? []).filter((s) => s.status !== "open").length
  const openSuggestion = suggestions?.find((s) => s.id === openId) ?? null
  const openInfo = openSuggestion ? items.find((i) => i.key === openSuggestion.item_key) : undefined

  async function run() {
    setStarting(true)
    setError(null)
    try {
      await onRun()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setStarting(false)
    }
  }

  async function setStatus(suggestion: ContentSuggestion, status: SuggestionStatus) {
    if (status === suggestion.status) return
    setBusyId(suggestion.id)
    setError(null)
    try {
      onUpdated(await updateSuggestionStatus(suggestion.id, status))
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusyId(null)
    }
  }

  async function copy(suggestion: ContentSuggestion) {
    if (await copyText(gapCopyText(suggestion))) {
      setCopiedId(suggestion.id)
      setTimeout(() => setCopiedId((current) => (current === suggestion.id ? null : current)), 1500)
    } else {
      setError("Kopiëren is niet gelukt.")
    }
  }

  function menu(suggestion: ContentSuggestion): ActionMenuItem[] {
    const busy = busyId === suggestion.id
    const items: ActionMenuItem[] = [
      {
        label: copiedId === suggestion.id ? "Gekopieerd" : "Kopiëren",
        icon: copiedId === suggestion.id ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />,
        onSelect: () => void copy(suggestion),
      },
    ]
    if (suggestion.status === "open") {
      items.push(
        {
          label: "Markeer overgenomen",
          icon: <Check aria-hidden="true" />,
          disabled: busy,
          onSelect: () => void setStatus(suggestion, "overgenomen"),
        },
        { label: "Afwijzen", icon: <X aria-hidden="true" />, disabled: busy, onSelect: () => void setStatus(suggestion, "afgewezen") }
      )
    } else {
      items.push({
        label: "Heropenen",
        icon: <RotateCcw aria-hidden="true" />,
        disabled: busy,
        onSelect: () => void setStatus(suggestion, "open"),
      })
    }
    return items
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start gap-x-4 gap-y-2">
        <p className="min-w-0 flex-1 basis-80 text-[13px] text-muted-foreground">
          Pagina&apos;s die nog ontbreken. De AI-agent stelt per voorstel het zoekwoord, de URL en de tussenkoppen
          voor; de inhoud zelf komt van de klant of een expert.
        </p>
        <div className="flex flex-wrap items-center gap-3">
          {handledCount > 0 && (
            <label className="flex cursor-pointer items-center gap-2 text-[13px] text-muted-foreground">
              <input
                type="checkbox"
                className="size-4 accent-foreground"
                checked={showHandled}
                onChange={(e) => setShowHandled(e.target.checked)}
              />
              Toon afgehandelde ({handledCount})
            </label>
          )}
          <Button
            variant="outline"
            disabled={analysing || starting}
            title={analysing ? "Er loopt al een scan of analyse." : undefined}
            onClick={() => void run()}
          >
            {starting ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Sparkles aria-hidden="true" />}
            {analysed ? "Opnieuw bepalen" : "Bepaal nieuwe content"}
          </Button>
        </div>
      </div>
      {(error || loadError) && (
        <p role="alert" className="text-[13px] text-red-700 dark:text-red-400">
          {error ?? `Laden mislukt: ${loadError}`}
        </p>
      )}

      {suggestions === null ? (
        !loadError && <p className="text-[13px] text-muted-foreground">Voorstellen laden…</p>
      ) : groups.length === 0 ? (
        <Card className="py-10 text-center text-[13px] text-muted-foreground">
          {analysing
            ? "De analyse loopt; voorstellen verschijnen hier zodra ze klaar zijn."
            : analysed
              ? "Geen voorstellen voor nieuwe content."
              : "Nog geen contentgap-analyse gedraaid. Die draait mee met de eerste AI-analyse, of start hem hier los."}
        </Card>
      ) : (
        groups.map((group) => {
          const rows = group.suggestions.filter((s) => showHandled || s.status === "open")
          return (
            <Card key={group.key} flush className="overflow-hidden">
              <div className="flex items-center gap-3 border-b bg-muted/30 px-5 py-3 text-[13px]">
                {group.code && <span className="w-12 shrink-0 text-muted-foreground tabular-nums">{group.code}</span>}
                <h3 className="min-w-0 flex-1 truncate font-semibold">{group.label}</h3>
                <span className="shrink-0 text-muted-foreground tabular-nums">
                  {group.open} open{group.suggestions.length > group.open ? ` van ${group.suggestions.length}` : ""}
                </span>
              </div>
              {rows.length === 0 ? (
                <p className="px-5 py-3 text-[13px] text-muted-foreground">Alle voorstellen zijn afgehandeld.</p>
              ) : (
                <ul className="divide-y">
                  {rows.map((s) => {
                    const sub = gapSubline(s)
                    const handled = s.status !== "open"
                    return (
                      <li key={s.id} className={cn("flex items-center gap-2 pr-3 hover:bg-muted/40", openId === s.id && "bg-muted/50")}>
                        <button
                          type="button"
                          onClick={() => setOpenId(s.id)}
                          className="min-w-0 flex-1 py-3 pl-5 text-left text-[13px] focus-visible:bg-muted/50 focus-visible:outline-none sm:pl-[4.75rem]"
                        >
                          <span
                            className={cn(
                              "block truncate font-medium",
                              handled && "text-muted-foreground",
                              s.status === "afgewezen" && "line-through"
                            )}
                          >
                            {suggestionTitle(s)}
                          </span>
                          {sub && <span className="mt-0.5 block truncate text-xs text-muted-foreground">{sub}</span>}
                        </button>
                        <SuggestionStatusSelect
                          value={s.status}
                          disabled={busyId === s.id}
                          onChange={(next) => void setStatus(s, next)}
                        />
                        <ActionMenu items={menu(s)} ariaLabel={`Acties voor ${suggestionTitle(s)}`} className="w-52" />
                      </li>
                    )
                  })}
                </ul>
              )}
            </Card>
          )
        })
      )}

      <ContentSuggestionSheet
        suggestion={openSuggestion}
        itemCode={openInfo?.code ?? null}
        itemLabel={openInfo?.label ?? openSuggestion?.item_label ?? null}
        onClose={() => setOpenId(null)}
        onUpdated={onUpdated}
      />
    </div>
  )
}
