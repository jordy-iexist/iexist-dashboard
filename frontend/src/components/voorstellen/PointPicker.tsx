"use client"

// Punten kiezen bij een onderdeel met een paginakaart ("Content verbeteren /pad"), Figma V6
// (123:2369): vinkjes per groep, de teller "5 van 9", "Alles aan · Alles uit", en "blijft als
// kans" bij een punt dat niet gekozen is. Een wijziging gaat meteen naar de server (de ouder regelt
// de wachtrij); minstens één punt blijft aan. Wijkt de keuze af van de geschreven tekst, dan komt
// de melding "Je keuze is gewijzigd" met de knop om dit onderdeel opnieuw te laten schrijven.
// Bij een aanvulling (`lockedKeys`: punten uit een eerdere ronde) toont de kiezer alleen de nieuwe
// punten; de eerdere sleutels gaan ongewijzigd mee naar de server en tellen niet mee.

import { useId, useState } from "react"
import { ChevronDown, ChevronUp, Loader2, RefreshCw } from "lucide-react"

import { checkboxClass } from "@/components/klanten/analyses/form-controls"
import { Pill } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import type { FieldSaveState } from "@/components/voorstellen/EditableField"
import { type ProposalItem } from "@/lib/proposals"
import { groupPoints, POINT_GROUP_LABELS } from "@/lib/work-queue"
import { cn } from "@/lib/utils"

const linkButton =
  "rounded-sm text-xs font-medium text-foreground underline-offset-2 outline-none hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:text-muted-foreground disabled:no-underline"

export function PointPicker({
  item,
  selected,
  disabled,
  save,
  rewriting,
  lockedKeys = [],
  onChange,
  onRewrite,
}: {
  item: ProposalItem
  /** De gekozen sleutels (met een nog niet bevestigde wijziging erin verwerkt). */
  selected: readonly string[]
  /** Alleen-lezen (bijv. terwijl Claude een onderdeel schrijft). */
  disabled: boolean
  /** Uitkomst van het laatste opslaan van de keuze. */
  save?: FieldSaveState
  /** "Tekst opnieuw schrijven" is net ingedrukt. */
  rewriting: boolean
  /** Sleutels van punten uit een eerdere ronde: niet te kiezen, wel mee in elke nieuwe keuze. */
  lockedKeys?: readonly string[]
  onChange: (keys: string[]) => void
  onRewrite: () => void
}) {
  const id = useId()
  const locked = new Set(lockedKeys)
  const extension = locked.size > 0
  const options = (item.available_points ?? []).filter((option) => !locked.has(option.key))
  const chosen = new Set(selected)
  const count = options.filter((option) => chosen.has(option.key)).length
  const all = options.length > 0 && count === options.length
  const [open, setOpen] = useState(() => !all || Boolean(item.points_changed))
  const writtenCount = (item.points ?? []).filter((point) => !locked.has(point.key)).length

  /** Nieuwe keuze in de volgorde van de kaart; eerdere punten blijven vooraan staan. */
  function commit(next: Set<string>) {
    const keys = options.map((option) => option.key).filter((key) => next.has(key))
    if (keys.length === 0) return
    onChange([...lockedKeys, ...keys])
  }

  function toggle(key: string) {
    const next = new Set(chosen)
    if (next.has(key)) next.delete(key)
    else next.add(key)
    commit(next)
  }

  const allKeys = options.map((option) => option.key)

  return (
    <div className="space-y-2 rounded-lg border bg-muted/30 px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h4 id={`${id}-kop`} className="text-sm font-semibold">
            {extension ? "Nieuwe punten in deze aanvulling" : "Punten in dit voorstel"}
          </h4>
          <span className="rounded-full bg-foreground px-2 py-0.5 text-[11px] font-semibold text-background tabular-nums">
            {count} van {options.length}
          </span>
          {!open && all && (
            <span className="text-xs text-muted-foreground">
              {extension ? "Alle nieuwe punten van deze pagina" : "Alle punten van deze pagina"}
            </span>
          )}
          {extension && (
            <span className="text-xs text-muted-foreground">
              + {locked.size} eerder {locked.size === 1 ? "punt" : "punten"} (alleen-lezen)
            </span>
          )}
          {save?.state === "saving" && (
            <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
              <Loader2 className="size-3 animate-spin" aria-hidden="true" />
              Opslaan…
            </span>
          )}
        </div>
        <div className="flex items-center gap-2">
          {open && options.length > 1 && (
            <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <button
                type="button"
                className={linkButton}
                disabled={disabled || all}
                onClick={() => commit(new Set(allKeys))}
              >
                Alles aan
              </button>
              <span aria-hidden="true">·</span>
              <button
                type="button"
                className={linkButton}
                title="Minstens één punt blijft aan"
                disabled={disabled || count <= 1}
                onClick={() => commit(new Set([(options.find((option) => chosen.has(option.key)) ?? options[0]).key]))}
              >
                Alles uit
              </button>
            </span>
          )}
          <button
            type="button"
            className={cn(linkButton, "inline-flex items-center gap-0.5")}
            aria-expanded={open}
            aria-controls={`${id}-lijst`}
            onClick={() => setOpen((value) => !value)}
          >
            {open ? "Inklappen" : "Punten aanpassen"}
            {open ? <ChevronUp className="size-3.5" aria-hidden="true" /> : <ChevronDown className="size-3.5" aria-hidden="true" />}
          </button>
        </div>
      </div>

      {open && (
        <div id={`${id}-lijst`} className="space-y-2">
          {options.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              {extension ? "Er staan geen nieuwe punten meer op deze kaart." : "Er staan geen punten meer op deze kaart."}
            </p>
          ) : (
            groupPoints(options).map((group) => (
              <fieldset key={group.group ?? "overig"} className="space-y-1">
                <legend className="mb-1 text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
                  {group.group ? POINT_GROUP_LABELS[group.group] : "Overige punten"}
                </legend>
                {group.items.map((option) => {
                  const checked = chosen.has(option.key)
                  const last = checked && count <= 1
                  return (
                    <label
                      key={option.key}
                      title={last ? "Minstens één punt moet aan blijven" : undefined}
                      className={cn(
                        "flex items-start gap-2.5 rounded-md py-0.5 text-sm",
                        disabled || last ? "cursor-default" : "cursor-pointer"
                      )}
                    >
                      <input
                        type="checkbox"
                        className={cn(checkboxClass, "mt-0.5")}
                        checked={checked}
                        disabled={disabled || last}
                        onChange={() => toggle(option.key)}
                      />
                      <span className={cn("min-w-0 flex-1 break-words", !checked && "text-muted-foreground")}>
                        {option.label}
                      </span>
                      {!checked && (
                        <Pill tone="muted" className="shrink-0">
                          blijft als kans
                        </Pill>
                      )}
                    </label>
                  )
                })}
              </fieldset>
            ))
          )}
          <p className="text-xs text-muted-foreground">
            Wat je niet kiest, komt niet in het voorstel. Het blijft open in Aanpassingen en komt terug als nieuwe kans
            zodra deze kaart klaar is.
          </p>
        </div>
      )}

      {save?.state === "error" && (
        <p role="alert" className="text-xs text-red-700 dark:text-red-400">
          Keuze niet bewaard: {save.message}
        </p>
      )}

      {item.points_changed && (
        <div
          role="status"
          className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-amber-300 bg-amber-50 px-3 py-2.5 text-sm text-amber-900 dark:border-amber-500/50 dark:bg-amber-900/20 dark:text-amber-200"
        >
          <p className="min-w-0 flex-1">
            Je keuze is gewijzigd. De tekst hieronder gaat nog over {writtenCount}{" "}
            {writtenCount === 1 ? "punt" : "punten"}. Opnieuw schrijven overschrijft je eigen bewerkingen van dit
            onderdeel.
          </p>
          <Button
            type="button"
            size="sm"
            className="font-semibold"
            disabled={disabled || rewriting || save?.state === "saving"}
            onClick={onRewrite}
          >
            {rewriting ? <Loader2 className="animate-spin" aria-hidden="true" /> : <RefreshCw aria-hidden="true" />}
            Tekst opnieuw schrijven
          </Button>
        </div>
      )}
    </div>
  )
}
