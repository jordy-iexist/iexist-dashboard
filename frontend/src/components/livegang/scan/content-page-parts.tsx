"use client"

// Onderdelen van de verbeterpunten van één pagina in fase 3: focuszoekwoord, AI-voorstel en verbeterpunt.
// Gebruikt door de pagina per URL (paginaregel en tab Verbeterpunten).

import { ChevronDown, ChevronRight, ExternalLink, Loader2 } from "lucide-react"
import { useState } from "react"

import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Input } from "@/components/ui/input"
import { ChangesLink } from "@/components/livegang/ChangesWorkspace"
import { CheckDetails } from "@/components/livegang/CheckDetails"
import { Pill } from "@/components/livegang/shared"
import { stripHeading } from "@/components/livegang/page/page-logic"
import {
  copyText,
  EXTRA_ITEM_LABELS,
  isBad,
  plural,
  RULE_ONLY_KEYS,
  type ContentItemInfo,
} from "@/components/livegang/scan/content-logic"
import { shortDate } from "@/components/livegang/scan/GeoScanRegel"
import { Dot, type DotTone } from "@/components/livegang/scan/ui"
import {
  effectiveValue,
  formatCount,
  INTENTS,
  KEYWORD_SOURCE_LABELS,
  SUGGESTION_STATUS_LABELS,
  updatePageKeyword,
  updateSuggestionStatus,
  updateSuggestionValue,
  type ClientApproval,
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

/** Eén AI-voorstel: huidig, voorstel en waarom, met Overnemen / Afwijzen / Bewerken / Kopiëren (of heropenen). */
export function SuggestionLine({
  suggestion,
  onChanged,
  pageUrl,
  customerId,
}: {
  suggestion: ContentSuggestion
  onChanged: (next: ContentSuggestion) => void
  /** Voor de link naar Aanpassingen bij een akkoord van de klant. */
  pageUrl?: string
  customerId?: string
}) {
  const [busy, setBusy] = useState(false)
  const [copied, setCopied] = useState(false)
  const [editing, setEditing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const handled = suggestion.status !== "open"
  const approval = suggestion.client_approval ?? null
  const edited = !!suggestion.edited_value?.trim()
  const value = effectiveValue(suggestion)
  // Tekens en pixels gelden voor het AI-voorstel; na een aanpassing alleen de tekens van de eigen tekst.
  const size =
    suggestion.details?.length != null
      ? edited
        ? `${value.length} tekens`
        : `${suggestion.details.length} tekens${suggestion.details.pixels != null ? ` · ±${suggestion.details.pixels} px` : ""}`
      : null
  const ref = suggestion.details?.ref
  const canEdit = !handled && !approval

  async function run(action: () => Promise<ContentSuggestion>): Promise<boolean> {
    setBusy(true)
    setError(null)
    try {
      onChanged(await action())
      return true
    } catch (err) {
      setError((err as Error).message)
      return false
    } finally {
      setBusy(false)
    }
  }

  function setStatus(status: SuggestionStatus) {
    void run(() => updateSuggestionStatus(suggestion.id, status))
  }

  function startEdit() {
    setError(null)
    setEditing(true)
  }

  async function copy() {
    if (await copyText(value)) {
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } else {
      setError("Kopiëren is niet gelukt.")
    }
  }

  const label = "pt-px text-[13px] text-muted-foreground"
  return (
    <li className="space-y-3 py-3 pr-5 pl-12">
      {(suggestion.title || edited || approval) && (
        <div className="flex flex-wrap items-center gap-2">
          {suggestion.title && (
            <p className={cn("mr-auto font-medium", handled && "text-muted-foreground")}>{suggestion.title}</p>
          )}
          {edited && <Pill>Aangepast</Pill>}
          {approval && <ApprovalPill approval={approval} />}
        </div>
      )}
      <dl className={cn("grid grid-cols-[5.5rem_minmax(0,1fr)] gap-x-3 gap-y-1.5", handled && "opacity-70")}>
        {suggestion.current_value && (
          <>
            <dt className={label}>Huidig</dt>
            <dd className="whitespace-pre-wrap [overflow-wrap:anywhere]">{suggestion.current_value}</dd>
          </>
        )}
        <dt className={label}>Voorstel</dt>
        {editing ? (
          <dd className="min-w-0">
            <SuggestionValueEditor
              suggestion={suggestion}
              onSaved={(next) => {
                onChanged(next)
                setEditing(false)
              }}
              onCancel={() => setEditing(false)}
            />
          </dd>
        ) : (
          <dd
            className={cn(
              "flex flex-wrap items-start justify-between gap-x-4 [overflow-wrap:anywhere]",
              suggestion.status === "afgewezen" && "line-through"
            )}
          >
            <span className="min-w-0 flex-1 font-medium whitespace-pre-wrap">{value}</span>
            {size && <span className="shrink-0 text-xs text-muted-foreground">{size}</span>}
          </dd>
        )}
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
      {edited && !editing && (
        <EditedOriginal suggestion={suggestion} canRevert={canEdit} onChanged={onChanged} className="pl-[6.25rem]" />
      )}
      {!editing && (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 pl-[6.25rem]">
          {approval ? (
            <ChangesLink url={pageUrl ?? suggestion.page_url ?? ""} customerId={customerId} className="mr-2 text-[13px]" />
          ) : handled ? (
            <>
              <span className="mr-2 text-[13px] text-muted-foreground">{SUGGESTION_STATUS_LABELS[suggestion.status]}</span>
              <button type="button" className={textButton} disabled={busy} onClick={() => setStatus("open")}>
                Heropenen
              </button>
            </>
          ) : (
            <>
              <Button size="sm" disabled={busy} onClick={() => setStatus("overgenomen")}>
                Overnemen
              </Button>
              <Button size="sm" variant="outline" disabled={busy} onClick={() => setStatus("afgewezen")}>
                Afwijzen
              </Button>
            </>
          )}
          {canEdit && (
            <button type="button" className={cn(textButton, "ml-2")} disabled={busy} onClick={startEdit}>
              Bewerken
            </button>
          )}
          <button type="button" className={cn(textButton, canEdit ? "ml-1" : "ml-2")} onClick={() => void copy()}>
            {copied ? "Gekopieerd" : "Kopiëren"}
          </button>
          {busy && <Loader2 className="size-3.5 animate-spin text-muted-foreground" aria-hidden="true" />}
        </div>
      )}
      {error && <p className="pl-[6.25rem] text-xs text-red-700 dark:text-red-400">{error}</p>}
    </li>
  )
}

/** De kopregel ("# Kop") bovenaan een tekst als `stripHeading` die zou weghalen; anders null. */
function headingLine(text: string, heading: string | null): string | null {
  const first = text.replace(/\r\n/g, "\n").split("\n")[0]?.trim() ?? ""
  return first.startsWith("#") && stripHeading(text, heading) !== text.trim() ? first : null
}

/**
 * Een AI-voorstel bewerken: tekstvak met Opslaan/Annuleren (Escape annuleert, Cmd/Ctrl+Enter slaat op).
 * De eigen tekst komt naast het origineel (`edited_value`); leeg of gelijk aan het AI-voorstel wist de
 * aanpassing weer, zodat het punt niet als aangepast telt.
 *
 * `heading` (secties in de tab Verbeteren): de opgeslagen tekst begint daar met de kop ("# Kop\n\n…").
 * Die kopregel wordt niet mee bewerkt en bij opslaan weer ervoor gezet, zodat het formaat gelijk blijft.
 * Zonder `heading` wordt de hele waarde bewerkt.
 */
export function SuggestionValueEditor({
  suggestion,
  heading,
  onSaved,
  onCancel,
}: {
  suggestion: ContentSuggestion
  heading?: string | null
  onSaved: (next: ContentSuggestion) => void
  onCancel: () => void
}) {
  const withHeading = heading !== undefined
  const value = effectiveValue(suggestion)
  const [draft, setDraft] = useState(() => (withHeading ? stripHeading(value, heading) : value))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function save() {
    const text = draft.trim()
    const original = withHeading ? stripHeading(suggestion.proposed_value, heading) : suggestion.proposed_value.trim()
    const head = withHeading ? headingLine(value, heading) ?? headingLine(suggestion.proposed_value, heading) : null
    // Gelijk aan het AI-voorstel: de aanpassing wissen, zodat het niet als aangepast telt.
    const next = !text || text === original ? null : head ? `${head}\n\n${text}` : text
    setBusy(true)
    setError(null)
    try {
      onSaved(await updateSuggestionValue(suggestion.id, next))
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="min-w-0 space-y-2">
      <textarea
        autoFocus
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            e.preventDefault()
            onCancel()
          }
          if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
            e.preventDefault()
            void save()
          }
        }}
        readOnly={busy}
        rows={Math.min(12, Math.max(2, draft.split("\n").length + 1))}
        aria-label="Voorstel bewerken"
        className={cn(
          "block w-full resize-y rounded-lg border border-foreground bg-card px-3 py-2.5 text-[13px] leading-relaxed outline-none max-h-80 [field-sizing:content] focus-visible:ring-[3px] focus-visible:ring-ring/50",
          busy && "opacity-70"
        )}
      />
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" disabled={busy || !draft.trim()} onClick={() => void save()}>
          {busy && <Loader2 className="animate-spin" aria-hidden="true" />} Opslaan
        </Button>
        <Button size="sm" variant="ghost" disabled={busy} onClick={onCancel}>
          Annuleren
        </Button>
        <span className="ml-auto text-xs text-muted-foreground">{draft.trim().length} tekens</span>
      </div>
      {error && <p className="text-xs text-red-700 dark:text-red-400">{error}</p>}
    </div>
  )
}

/**
 * Onder een aangepast voorstel: "Origineel AI-voorstel" om open te klappen, met "Terug naar AI-voorstel"
 * (wist de aanpassing) zolang het voorstel nog bewerkt mag worden. `heading` zoals bij `SuggestionValueEditor`.
 */
export function EditedOriginal({
  suggestion,
  heading,
  canRevert,
  onChanged,
  className,
}: {
  suggestion: ContentSuggestion
  heading?: string | null
  canRevert: boolean
  onChanged: (next: ContentSuggestion) => void
  className?: string
}) {
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const original = heading !== undefined ? stripHeading(suggestion.proposed_value, heading) : suggestion.proposed_value

  async function revert() {
    setBusy(true)
    setError(null)
    try {
      onChanged(await updateSuggestionValue(suggestion.id, null))
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Collapsible open={open} onOpenChange={setOpen} className={cn("space-y-1.5", className)}>
      <CollapsibleTrigger className="flex items-center gap-1 rounded-sm text-xs text-muted-foreground hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none">
        <ChevronRight className={cn("size-3.5 transition-transform", open && "rotate-90")} aria-hidden="true" />
        Origineel AI-voorstel
      </CollapsibleTrigger>
      <CollapsibleContent className="space-y-1.5">
        <p className="text-xs whitespace-pre-wrap text-muted-foreground [overflow-wrap:anywhere]">{original}</p>
        {canRevert && (
          <button type="button" className={cn(textButton, "text-xs")} disabled={busy} onClick={() => void revert()}>
            Terug naar AI-voorstel
          </button>
        )}
        {busy && <Loader2 className="inline size-3.5 animate-spin text-muted-foreground" aria-hidden="true" />}
        {error && <p className="text-xs text-red-700 dark:text-red-400">{error}</p>}
      </CollapsibleContent>
    </Collapsible>
  )
}

/** Groene pill bij een punt waar de klant akkoord op gaf: klaar om door te voeren. */
export function ApprovalPill({ approval, short = false }: { approval: ClientApproval; short?: boolean }) {
  const date = shortDate(approval.approved_at)
  return (
    <Pill tone="green">
      {short ? "Akkoord klant" : ["Akkoord klant", date, "klaar om door te voeren"].filter(Boolean).join(" · ")}
    </Pill>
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
  approval,
  pageUrl,
  customerId,
}: {
  itemKey: string
  info: ContentItemInfo | undefined
  check: ContentCheck
  suggestions: ContentSuggestion[]
  analysed: boolean
  open: boolean
  onOpenChange: (open: boolean) => void
  onSuggestionChanged: (next: ContentSuggestion) => void
  /** Akkoord van de klant op dit punt als actiepunt (zonder voorstel), uit `item_approvals`. */
  approval?: ClientApproval | null
  pageUrl?: string
  customerId?: string
}) {
  const bad = isBad(check.status)
  const approved = !!approval || suggestions.some((s) => s.client_approval)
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
        {approved ? (
          <Pill tone="green" className="shrink-0">
            Akkoord klant
          </Pill>
        ) : (
          <span className="shrink-0 text-xs text-muted-foreground">{itemState(itemKey, suggestions, analysed)}</span>
        )}
        {open ? (
          <ChevronDown className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        ) : (
          <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        )}
      </CollapsibleTrigger>
      <CollapsibleContent className="border-t">
        {approval && (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-5 pt-3 last:pb-3">
            <ApprovalPill approval={approval} />
            {pageUrl && <ChangesLink url={pageUrl} customerId={customerId} />}
          </div>
        )}
        {details}
        {suggestions.length > 0 ? (
          <ul className={cn("divide-y", details && "border-t")}>
            {suggestions.map((s) => (
              <SuggestionLine
                key={s.id}
                suggestion={s}
                onChanged={onSuggestionChanged}
                pageUrl={pageUrl}
                customerId={customerId}
              />
            ))}
          </ul>
        ) : (
          !details &&
          !approval && (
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
    .map((s) => `${info.get(s.item_key)?.label ?? EXTRA_ITEM_LABELS[s.item_key] ?? s.item_label}\n${effectiveValue(s)}`)
    .join("\n\n")
}
