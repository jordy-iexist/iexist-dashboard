"use client"

// Onderdelen van de verbeterpunten van één pagina in fase 3: focuszoekwoord, AI-voorstel en verbeterpunt.
// Gebruikt door de pagina per URL (paginaregel en tab Verbeterpunten).

import { ChevronDown, ChevronRight, ExternalLink, Loader2 } from "lucide-react"
import { useState } from "react"

import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Input } from "@/components/ui/input"
import { CheckDetails } from "@/components/livegang/CheckDetails"
import {
  copyText,
  EXTRA_ITEM_LABELS,
  isBad,
  plural,
  RULE_ONLY_KEYS,
  type ContentItemInfo,
} from "@/components/livegang/scan/content-logic"
import { Dot, type DotTone } from "@/components/livegang/scan/ui"
import {
  formatCount,
  INTENTS,
  KEYWORD_SOURCE_LABELS,
  SUGGESTION_STATUS_LABELS,
  updatePageKeyword,
  updateSuggestionStatus,
  type ContentCheck,
  type ContentPageDetail,
  type ContentSuggestion,
  type SuggestionStatus,
} from "@/lib/launch-checklist"
import { SECTION_REWRITE_KEY } from "@/lib/content-page"
import { cn } from "@/lib/utils"

export const textButton =
  "rounded-sm text-[13px] font-medium hover:text-primary hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none disabled:opacity-50"

// --- Focuszoekwoord ----------------------------------------------------------------------------------

/**
 * Focuszoekwoord tonen en handmatig wijzigen (leeg = weer automatisch). Met `view` een eigen weergave
 * (bijv. de paginaregel); die krijgt `startEdit` om het formulier te openen.
 */
export function KeywordEditor({
  scanId,
  detail,
  onSaved,
  view,
}: {
  scanId: string
  detail: ContentPageDetail
  onSaved: (next: ContentPageDetail) => void
  view?: (startEdit: () => void, changed: boolean) => React.ReactNode
}) {
  const [editing, setEditing] = useState(false)
  const [keyword, setKeyword] = useState("")
  const [intent, setIntent] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // Voorstellen zijn gemaakt op het zoekwoord van de laatste analyse.
  const [changed, setChanged] = useState(false)

  async function save(value: string) {
    setBusy(true)
    setError(null)
    try {
      onSaved(await updatePageKeyword(scanId, detail.id, value, intent || null))
      setEditing(false)
      setChanged(true)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  function startEdit() {
    setKeyword(detail.focus_keyword ?? "")
    setIntent(detail.intent ?? "")
    setEditing(true)
  }

  const ranking = detail.ahrefs_keyword

  if (!editing && view) return <>{view(startEdit, changed && detail.analysis_status === "done")}</>

  if (!editing) {
    return (
      <div className="space-y-1">
        <div className="flex items-start gap-3">
          <div className="min-w-0 flex-1">
            {detail.focus_keyword ? (
              <>
                <span>{detail.focus_keyword}</span>
                <span className="ml-2 text-xs text-muted-foreground">
                  {[
                    detail.intent ?? "intentie onbekend",
                    detail.keyword_source ? (KEYWORD_SOURCE_LABELS[detail.keyword_source] ?? detail.keyword_source) : null,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
              </>
            ) : (
              <span className="text-muted-foreground">Nog niet bepaald; de AI leidt het af bij de analyse.</span>
            )}
          </div>
          <button type="button" className={textButton} onClick={startEdit}>
            {detail.focus_keyword ? "Wijzigen" : "Instellen"}
          </button>
        </div>
        {ranking && ranking.keyword === detail.focus_keyword && (
          <p className="text-xs text-muted-foreground">
            Positie {ranking.position ?? "—"} · volume {formatCount(ranking.volume)} (Ahrefs)
          </p>
        )}
        {ranking && ranking.keyword !== detail.focus_keyword && (
          <p className="text-xs text-muted-foreground">
            Ahrefs: de pagina krijgt nu het meeste verkeer via &ldquo;{ranking.keyword}&rdquo; (positie{" "}
            {ranking.position ?? "—"}, volume {formatCount(ranking.volume)}).
          </p>
        )}
        {changed && detail.analysis_status === "done" && (
          <p className="text-xs text-amber-700 dark:text-amber-400">
            Zoekwoord gewijzigd: analyseer deze pagina opnieuw om de voorstellen hierop te baseren.
          </p>
        )}
      </div>
    )
  }

  return (
    <form
      className="space-y-2"
      onSubmit={(e) => {
        e.preventDefault()
        void save(keyword.trim())
      }}
    >
      <div className="flex flex-wrap items-center gap-2">
        <Input
          autoFocus
          value={keyword}
          onChange={(e) => setKeyword(e.target.value)}
          maxLength={200}
          placeholder="Bijv. dakgoot reinigen utrecht"
          aria-label="Focuszoekwoord"
          className="h-8 min-w-0 flex-1 text-[13px]"
        />
        <select
          value={intent}
          onChange={(e) => setIntent(e.target.value)}
          className="h-8 rounded-md border bg-card px-2 text-[13px]"
          aria-label="Zoekintentie"
        >
          <option value="">Intentie: door AI</option>
          {INTENTS.map((value) => (
            <option key={value} value={value}>
              {value}
            </option>
          ))}
        </select>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" type="submit" disabled={busy || !keyword.trim()}>
          {busy && <Loader2 className="animate-spin" aria-hidden="true" />} Opslaan
        </Button>
        <Button size="sm" type="button" variant="ghost" disabled={busy} onClick={() => setEditing(false)}>
          Annuleren
        </Button>
        {detail.keyword_source === "manual" && (
          <Button size="sm" type="button" variant="ghost" disabled={busy} onClick={() => void save("")}>
            Terug naar automatisch
          </Button>
        )}
      </div>
      {error && <p className="text-xs text-red-700 dark:text-red-400">{error}</p>}
    </form>
  )
}

// --- Voorstel ----------------------------------------------------------------------------------------

/** Eén AI-voorstel: huidig, voorstel en waarom, met Overnemen / Afwijzen / Kopiëren (of heropenen). */
export function SuggestionLine({
  suggestion,
  onChanged,
}: {
  suggestion: ContentSuggestion
  onChanged: (next: ContentSuggestion) => void
}) {
  const [busy, setBusy] = useState(false)
  const [copied, setCopied] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const handled = suggestion.status !== "open"
  const size =
    suggestion.details?.length != null
      ? `${suggestion.details.length} tekens${suggestion.details.pixels != null ? ` · ±${suggestion.details.pixels} px` : ""}`
      : null
  const ref = suggestion.details?.ref

  async function setStatus(status: SuggestionStatus) {
    setBusy(true)
    setError(null)
    try {
      onChanged(await updateSuggestionStatus(suggestion.id, status))
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function copy() {
    if (await copyText(suggestion.proposed_value)) {
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } else {
      setError("Kopiëren is niet gelukt.")
    }
  }

  const label = "pt-px text-[13px] text-muted-foreground"
  return (
    <li className="space-y-3 py-3 pr-5 pl-12">
      {suggestion.title && <p className={cn("font-medium", handled && "text-muted-foreground")}>{suggestion.title}</p>}
      <dl className={cn("grid grid-cols-[5.5rem_minmax(0,1fr)] gap-x-3 gap-y-1.5", handled && "opacity-70")}>
        {suggestion.current_value && (
          <>
            <dt className={label}>Huidig</dt>
            <dd className="whitespace-pre-wrap [overflow-wrap:anywhere]">{suggestion.current_value}</dd>
          </>
        )}
        <dt className={label}>Voorstel</dt>
        <dd
          className={cn(
            "flex flex-wrap items-start justify-between gap-x-4 [overflow-wrap:anywhere]",
            suggestion.status === "afgewezen" && "line-through"
          )}
        >
          <span className="min-w-0 flex-1 font-medium whitespace-pre-wrap">{suggestion.proposed_value}</span>
          {size && <span className="shrink-0 text-xs text-muted-foreground">{size}</span>}
        </dd>
        {suggestion.rationale && (
          <>
            <dt className={label}>Waarom</dt>
            <dd>{suggestion.rationale}</dd>
          </>
        )}
        {ref && /^https?:\/\//.test(ref) && (
          <>
            <dt className={label}>Link</dt>
            <dd>
              <a
                href={ref}
                target="_blank"
                rel="noreferrer noopener"
                className="inline-flex max-w-full items-center gap-1 hover:text-primary hover:underline"
              >
                <span className="truncate">{ref}</span>
                <ExternalLink className="size-3 shrink-0" aria-hidden="true" />
              </a>
            </dd>
          </>
        )}
      </dl>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 pl-[6.25rem]">
        {handled ? (
          <>
            <span className="mr-2 text-[13px] text-muted-foreground">{SUGGESTION_STATUS_LABELS[suggestion.status]}</span>
            <button type="button" className={textButton} disabled={busy} onClick={() => void setStatus("open")}>
              Heropenen
            </button>
          </>
        ) : (
          <>
            <Button size="sm" disabled={busy} onClick={() => void setStatus("overgenomen")}>
              Overnemen
            </Button>
            <Button size="sm" variant="outline" disabled={busy} onClick={() => void setStatus("afgewezen")}>
              Afwijzen
            </Button>
          </>
        )}
        <button type="button" className={cn(textButton, "ml-2")} onClick={() => void copy()}>
          {copied ? "Gekopieerd" : "Kopiëren"}
        </button>
        {busy && <Loader2 className="size-3.5 animate-spin text-muted-foreground" aria-hidden="true" />}
      </div>
      {error && <p className="pl-[6.25rem] text-xs text-red-700 dark:text-red-400">{error}</p>}
    </li>
  )
}

// --- Verbeterpunt ------------------------------------------------------------------------------------

export function itemTone(check: ContentCheck, info: ContentItemInfo | undefined): DotTone {
  if (info?.item.priority === "laag") return "muted"
  if (check.status === "error") return "red"
  if (check.status === "warning") return "amber"
  return "muted"
}

/** Rechts in de kop van een punt: de stand van de voorstellen. */
export function itemState(key: string, suggestions: ContentSuggestion[], analysed: boolean): string {
  const open = suggestions.filter((s) => s.status === "open").length
  if (open > 0) return plural(open, "voorstel", "voorstellen")
  if (suggestions.length > 0) {
    if (suggestions.every((s) => s.status === "overgenomen")) return "Overgenomen"
    if (suggestions.every((s) => s.status === "afgewezen")) return "Afgewezen"
    return "Afgehandeld"
  }
  if (RULE_ONLY_KEYS.has(key)) return ""
  return analysed ? "Geen voorstel" : "Nog niet geanalyseerd"
}

/** Eén verbeterpunt van de pagina: kop met code, naam en melding; open de details en de voorstellen. */
export function ItemCard({
  itemKey,
  info,
  check,
  suggestions,
  analysed,
  open,
  onOpenChange,
  onSuggestionChanged,
}: {
  itemKey: string
  info: ContentItemInfo | undefined
  check: ContentCheck
  suggestions: ContentSuggestion[]
  analysed: boolean
  open: boolean
  onOpenChange: (open: boolean) => void
  onSuggestionChanged: (next: ContentSuggestion) => void
}) {
  const bad = isBad(check.status)
  const details = bad ? <CheckDetails itemKey={itemKey} details={check.details} className="px-5 py-3" /> : null
  return (
    <Collapsible
      id={`punt-${itemKey}`}
      open={open}
      onOpenChange={onOpenChange}
      className="scroll-mt-6 overflow-hidden rounded-xl border bg-card text-[13px]"
    >
      <CollapsibleTrigger className="flex w-full items-center gap-3 px-5 py-4 text-left hover:bg-muted/40 focus-visible:bg-muted/40 focus-visible:outline-none">
        {bad ? <Dot tone={itemTone(check, info)} /> : <span className="size-2 shrink-0" aria-hidden="true" />}
        <span className="w-10 shrink-0 text-muted-foreground tabular-nums">{info?.code ?? ""}</span>
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-medium">{info?.label ?? itemKey}</span>
          {check.message && <span className="mt-0.5 block text-xs text-muted-foreground">{check.message}</span>}
        </span>
        <span className="shrink-0 text-xs text-muted-foreground">{itemState(itemKey, suggestions, analysed)}</span>
        {open ? (
          <ChevronDown className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        ) : (
          <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        )}
      </CollapsibleTrigger>
      <CollapsibleContent className="border-t">
        {details}
        {suggestions.length > 0 ? (
          <ul className={cn("divide-y", details && "border-t")}>
            {suggestions.map((s) => (
              <SuggestionLine key={s.id} suggestion={s} onChanged={onSuggestionChanged} />
            ))}
          </ul>
        ) : (
          !details && (
            <p className="px-5 py-3 text-xs text-muted-foreground">
              {RULE_ONLY_KEYS.has(itemKey)
                ? "Dit punt los je op de site zelf op; de AI maakt er geen voorstel voor."
                : analysed
                  ? "Geen AI-voorstel voor dit punt."
                  : "Nog geen AI-voorstel: analyseer deze pagina met AI."}
            </p>
          )
        )}
      </CollapsibleContent>
    </Collapsible>
  )
}

// --- Rekenwerk ---------------------------------------------------------------------------------------

/** Voorstellen van de verbeterpunten (zonder herschreven secties: die staan onder Verbeteren). */
export function issueSuggestions(detail: ContentPageDetail): ContentSuggestion[] {
  return detail.suggestions.filter((s) => s.item_key !== SECTION_REWRITE_KEY)
}

/**
 * Punten van de pagina in de volgorde van de checklist (n.v.t. valt weg), gesplitst in punten met werk
 * (fout, waarschuwing of een voorstel) en punten zonder verbeterpunt. `focusItem` komt bovenaan.
 */
export function splitIssueKeys(detail: ContentPageDetail, items: ContentItemInfo[], focusItem: string | null) {
  const known = new Set(items.map((i) => i.key))
  const suggestions = issueSuggestions(detail)
  const keys = [
    ...items.map((i) => i.key).filter((key) => detail.checks[key]),
    ...Object.keys(detail.checks).filter((key) => !known.has(key)),
  ].filter((key) => detail.checks[key].status !== "nvt")
  const suggestionsOf = (key: string) => suggestions.filter((s) => s.item_key === key)
  const needsWork = (key: string) => isBad(detail.checks[key]?.status) || suggestionsOf(key).length > 0
  const todo = keys.filter(needsWork).sort((a, b) => Number(b === focusItem) - Number(a === focusItem))
  const fine = keys.filter((key) => !needsWork(key))
  return { todo, fine, suggestionsOf }
}

/** Alle open voorstellen als tekst om te kopiëren ("Naam\nvoorstel", met een witregel ertussen). */
export function openSuggestionsText(suggestions: ContentSuggestion[], items: ContentItemInfo[]): string {
  const info = new Map(items.map((i) => [i.key, i]))
  return suggestions
    .filter((s) => s.status === "open")
    .map((s) => `${info.get(s.item_key)?.label ?? EXTRA_ITEM_LABELS[s.item_key] ?? s.item_label}\n${s.proposed_value}`)
    .join("\n\n")
}
