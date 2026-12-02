"use client"

import { ChevronRight, Loader2, Undo2 } from "lucide-react"

import { ResultCard, formatInt } from "@/components/klanten/analyses/result-parts"
import { CardNote } from "@/components/klanten/zoekwoorden/content-gap/TopicCard"
import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import type { GapExclusion, GapRestoredKeyword } from "@/lib/keyword-content-gap"

type RestoreProps = {
  /** Sleutel van het zoekwoord dat nu wordt opgeslagen. */
  pendingKey: string | null
  /** Uit tijdens een lopende run of een andere wijziging. */
  disabled: boolean
  onRestore: (key: string, included: boolean) => void
}

/** Eén zoekwoord met de knop om het weer mee te tellen of weer uit te sluiten. */
function KeywordRow({
  keyword,
  keywordKey,
  detail,
  included,
  pendingKey,
  disabled,
  onRestore,
}: RestoreProps & { keyword: string; keywordKey: string; detail: string; included: boolean }) {
  const pending = pendingKey === keywordKey
  return (
    <li className="flex items-center justify-between gap-3 py-1.5">
      <span className="min-w-0">
        <span className="block break-words font-medium">{keyword}</span>
        <span className="block text-xs text-muted-foreground">{detail}</span>
      </span>
      <Button
        size="sm"
        variant="ghost"
        className="shrink-0"
        disabled={disabled}
        onClick={() => onRestore(keywordKey, included)}
        aria-label={`${included ? "Weer meetellen" : "Weer uitsluiten"}: ${keyword}`}
      >
        {pending ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Undo2 aria-hidden="true" />}
        {included ? "Weer meetellen" : "Weer uitsluiten"}
      </Button>
    </li>
  )
}

const concurrenten = (count: number) => `${formatInt(count)} ${count === 1 ? "concurrent" : "concurrenten"} in de top 10`

/** Uitsluitingen van één reden, uitklapbaar met de zoekwoorden. */
function ExclusionGroup({ group, ...restore }: RestoreProps & { group: GapExclusion }) {
  return (
    <Collapsible asChild>
      <li>
        <CollapsibleTrigger className="group flex w-full items-center justify-between gap-3 rounded-md px-2 py-1.5 text-left text-[13px] transition-colors outline-none hover:bg-muted focus-visible:ring-[3px] focus-visible:ring-ring/50">
          <span className="flex min-w-0 items-center gap-1.5">
            <ChevronRight
              className="size-3.5 shrink-0 text-muted-foreground transition-transform group-data-[state=open]:rotate-90"
              aria-hidden="true"
            />
            <span className="min-w-0 break-words">
              {group.label}
              {group.example && <span className="text-muted-foreground"> (“{group.example}”)</span>}
            </span>
          </span>
          <span className="font-semibold tabular-nums">{formatInt(group.count)}</span>
        </CollapsibleTrigger>
        <CollapsibleContent>
          {group.keywords.length === 0 ? (
            <p className="px-2 pb-2 pl-7 text-xs text-muted-foreground">Geen zoekwoorden.</p>
          ) : (
            <ul className="max-h-64 divide-y overflow-y-auto pr-1 pl-7 text-[13px]">
              {group.keywords.map((row) => (
                <KeywordRow
                  key={row.key}
                  keyword={row.keyword}
                  keywordKey={row.key}
                  detail={concurrenten(row.competitors_count)}
                  included
                  {...restore}
                />
              ))}
            </ul>
          )}
        </CollapsibleContent>
      </li>
    </Collapsible>
  )
}

/**
 * Kaart "AI-relevantiefilter": de uitsluitingen per reden (uitklapbaar en per zoekwoord terug te
 * draaien), de weer meegetelde zoekwoorden en de "Let op" van Claude.
 */
export function AiFilterCard({
  customerName,
  aiApplied,
  noAiText,
  exclusions,
  restored,
  note,
  ...restore
}: RestoreProps & {
  customerName: string
  aiApplied: boolean
  /** Uitleg zonder AI-filter. */
  noAiText: string
  exclusions: GapExclusion[]
  restored: GapRestoredKeyword[]
  note: string | null
}) {
  return (
    // De omhulling draagt het anker voor de link in de tegel "Relevant na AI-filter".
    <div id="ai-relevantiefilter" className="min-w-0 scroll-mt-6">
      <ResultCard
        id="ai-relevantiefilter-kaart"
        title="AI-relevantiefilter"
        description={`Uitgesloten, omdat ${customerName} er geen dienst of klant mee wint. Elke uitsluiting is terug te draaien.`}
      >
        {!aiApplied ? (
          <CardNote>{noAiText}</CardNote>
        ) : (
          <>
            {exclusions.length === 0 ? (
              <CardNote>Claude heeft geen gap-zoekwoorden uitgesloten.</CardNote>
            ) : (
              <ul className="-mx-2 space-y-0.5">
                {exclusions.map((group) => (
                  <ExclusionGroup key={group.reason} group={group} {...restore} />
                ))}
              </ul>
            )}

            {restored.length > 0 && (
              <div className="space-y-1">
                <h3 className="text-[13px] font-semibold">Weer meegeteld</h3>
                <ul className="divide-y text-[13px]">
                  {restored.map((row) => (
                    <KeywordRow
                      key={row.key}
                      keyword={row.keyword}
                      keywordKey={row.key}
                      detail={`Uitgesloten als: ${row.label}`}
                      included={false}
                      {...restore}
                    />
                  ))}
                </ul>
              </div>
            )}

            {note && (
              <div className="rounded-lg bg-blue-50 px-4 py-3 text-[13px] text-blue-950 dark:bg-blue-900/20 dark:text-blue-100">
                <p className="font-semibold text-blue-800 dark:text-blue-300">Let op</p>
                <p className="mt-1">{note}</p>
              </div>
            )}
          </>
        )}
      </ResultCard>
    </div>
  )
}
