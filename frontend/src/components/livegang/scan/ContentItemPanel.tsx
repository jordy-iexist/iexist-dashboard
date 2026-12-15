"use client"

import { ArrowRight, ChevronRight } from "lucide-react"

import {
  gapSubline,
  isAnalysisBusy,
  pageHasItem,
  plural,
  suggestionTitle,
} from "@/components/livegang/scan/content-logic"
import { SUGGESTION_STATUS_LABELS, type ContentPage, type ContentSuggestion } from "@/lib/launch-checklist"

/** Zoveel regels in het paneel; de rest staat op de tab zelf. */
const PANEL_LIMIT = 5

const linkButton =
  "inline-flex items-center gap-1.5 font-medium hover:text-primary focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
const rowButton =
  "flex w-full items-center gap-3 px-4 py-2.5 text-left hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none"

/** Stand van de voorstellen voor dit punt op een pagina. */
function suggestionState(page: ContentPage, key: string): string {
  if (page.suggestion_items.includes(key)) return "Voorstel klaar"
  if (isAnalysisBusy(page)) return "Analyse loopt…"
  if (page.analysis_status === "failed") return "Analyse mislukt"
  if (page.analysis_status === "done") return "Geen open voorstel"
  return "Nog niet geanalyseerd"
}

/**
 * Paneel van een checklistpunt (tab Checklist): de pagina's van de scan met dit punt, met de melding van de
 * regelcontrole en de stand van de voorstellen. Een klik opent de eigen pagina van die URL, met dit punt open.
 */
export function ContentItemPages({
  itemKey,
  pages,
  onOpenPage,
  onOpenAll,
}: {
  itemKey: string
  /** null = de pagina's worden nog geladen. */
  pages: ContentPage[] | null
  onOpenPage: (pageId: string) => void
  onOpenAll: () => void
}) {
  if (!pages) return <p className="text-[13px] text-muted-foreground">Pagina&apos;s laden…</p>
  const matching = pages.filter((p) => pageHasItem(p, itemKey))
  if (matching.length === 0) {
    return (
      <div className="space-y-1">
        <h3 className="text-[13px] font-semibold">Pagina&apos;s met dit punt</h3>
        <p className="text-[13px] text-muted-foreground">Geen pagina&apos;s met dit punt in de laatste scan.</p>
      </div>
    )
  }
  const shown = matching.slice(0, PANEL_LIMIT)
  return (
    <div className="space-y-2">
      <h3 className="text-[13px] font-semibold">Pagina&apos;s met dit punt ({matching.length})</h3>
      <ul className="divide-y rounded-xl border bg-card">
        {shown.map((page) => {
          const check = page.checks[itemKey]
          return (
            <li key={page.id}>
              <button type="button" onClick={() => onOpenPage(page.id)} className={rowButton}>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[13px] font-medium" title={page.url}>
                    {page.path}
                  </span>
                  {check?.message && (
                    <span className="mt-0.5 block truncate text-xs text-muted-foreground" title={check.message}>
                      {check.message}
                    </span>
                  )}
                </span>
                <span className="shrink-0 text-xs text-muted-foreground">{suggestionState(page, itemKey)}</span>
                <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
              </button>
            </li>
          )
        })}
      </ul>
      <div className="flex flex-wrap items-center justify-between gap-3 text-[13px]">
        <span className="text-muted-foreground">
          {matching.length > shown.length ? `Nog ${plural(matching.length - shown.length, "pagina", "pagina's")}` : ""}
        </span>
        <button type="button" onClick={onOpenAll} className={linkButton}>
          Alle {matching.length} in Pagina&apos;s <ArrowRight className="size-4" aria-hidden="true" />
        </button>
      </div>
    </div>
  )
}

/** Paneel van een punt voor nieuwe content: de voorstellen van de contentgap-agent voor dit punt. */
export function ContentItemSuggestions({
  itemKey,
  suggestions,
  gapAnalysed,
  onOpenSuggestion,
  onOpenAll,
}: {
  itemKey: string
  /** null = de voorstellen worden nog geladen. */
  suggestions: ContentSuggestion[] | null
  gapAnalysed: boolean
  onOpenSuggestion: (id: string) => void
  onOpenAll: () => void
}) {
  if (!suggestions) return <p className="text-[13px] text-muted-foreground">Voorstellen laden…</p>
  const matching = suggestions.filter((s) => s.item_key === itemKey)
  if (matching.length === 0) {
    return (
      <div className="space-y-1">
        <h3 className="text-[13px] font-semibold">Voorstellen</h3>
        <p className="text-[13px] text-muted-foreground">
          {gapAnalysed
            ? "Geen voorstellen voor dit punt."
            : "Nog geen contentgap-analyse. Die draait mee met de eerste AI-analyse, of start hem op de tab Nieuwe content."}
        </p>
      </div>
    )
  }
  // Open voorstellen eerst.
  const sorted = [...matching].sort((a, b) => Number(a.status !== "open") - Number(b.status !== "open"))
  const shown = sorted.slice(0, PANEL_LIMIT)
  const open = matching.filter((s) => s.status === "open").length
  return (
    <div className="space-y-2">
      <h3 className="text-[13px] font-semibold">
        Voorstellen ({open} open{matching.length > open ? ` van ${matching.length}` : ""})
      </h3>
      <ul className="divide-y rounded-xl border bg-card">
        {shown.map((s) => {
          const sub = gapSubline(s)
          return (
            <li key={s.id}>
              <button type="button" onClick={() => onOpenSuggestion(s.id)} className={rowButton}>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[13px] font-medium">{suggestionTitle(s)}</span>
                  {sub && <span className="mt-0.5 block truncate text-xs text-muted-foreground">{sub}</span>}
                </span>
                <span className="shrink-0 text-xs text-muted-foreground">{SUGGESTION_STATUS_LABELS[s.status]}</span>
                <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
              </button>
            </li>
          )
        })}
      </ul>
      <div className="flex flex-wrap items-center justify-between gap-3 text-[13px]">
        <span className="text-muted-foreground">
          {matching.length > shown.length ? `Nog ${plural(matching.length - shown.length, "voorstel", "voorstellen")}` : ""}
        </span>
        <button type="button" onClick={onOpenAll} className={linkButton}>
          Alle {matching.length} in Nieuwe content <ArrowRight className="size-4" aria-hidden="true" />
        </button>
      </div>
    </div>
  )
}
