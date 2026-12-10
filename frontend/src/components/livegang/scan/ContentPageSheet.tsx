"use client"

import { Check, ChevronDown, ChevronRight, Copy, ExternalLink, Loader2, Sparkles } from "lucide-react"
import { useEffect, useState } from "react"

import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Input } from "@/components/ui/input"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { ChangesLink } from "@/components/livegang/ChangesWorkspace"
import { CheckDetails } from "@/components/livegang/CheckDetails"
import {
  copyText,
  isAnalysisBusy,
  isBad,
  longDate,
  plural,
  RULE_ONLY_KEYS,
  type ContentItemInfo,
} from "@/components/livegang/scan/content-logic"
import { Dot, type DotTone } from "@/components/livegang/scan/ui"
import {
  apiFetch,
  formatCount,
  INTENTS,
  KEYWORD_SOURCE_LABELS,
  PAGE_TYPE_LABELS,
  SUGGESTION_STATUS_LABELS,
  updatePageKeyword,
  updateSuggestionStatus,
  type ContentCheck,
  type ContentPage,
  type ContentPageDetail,
  type ContentSuggestion,
  type SuggestionStatus,
} from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

const textButton =
  "rounded-sm text-[13px] font-medium hover:text-primary hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none disabled:opacity-50"

// --- Focuszoekwoord ----------------------------------------------------------------------------------

/** Focuszoekwoord tonen en handmatig wijzigen (leeg = weer automatisch). */
function KeywordEditor({
  scanId,
  detail,
  onSaved,
}: {
  scanId: string
  detail: ContentPageDetail
  onSaved: (next: ContentPageDetail) => void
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

  const ranking = detail.ahrefs_keyword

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
          <button
            type="button"
            className={textButton}
            onClick={() => {
              setKeyword(detail.focus_keyword ?? "")
              setIntent(detail.intent ?? "")
              setEditing(true)
            }}
          >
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
function SuggestionLine({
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

  const label = "pt-px text-[11px] font-semibold tracking-wide text-muted-foreground uppercase"
  return (
    <li className="space-y-2 px-4 py-3">
      {suggestion.title && <p className={cn("font-medium", handled && "text-muted-foreground")}>{suggestion.title}</p>}
      <dl className={cn("grid grid-cols-[5rem_minmax(0,1fr)] gap-x-3 gap-y-1.5", handled && "opacity-70")}>
        {suggestion.current_value && (
          <>
            <dt className={label}>Huidig</dt>
            <dd className="whitespace-pre-wrap text-muted-foreground [overflow-wrap:anywhere]">{suggestion.current_value}</dd>
          </>
        )}
        <dt className={label}>Voorstel</dt>
        <dd className={cn("[overflow-wrap:anywhere]", suggestion.status === "afgewezen" && "line-through")}>
          <span className="whitespace-pre-wrap">{suggestion.proposed_value}</span>
          {size && <span className="mt-0.5 block text-xs text-muted-foreground">{size}</span>}
        </dd>
        {suggestion.rationale && (
          <>
            <dt className={label}>Waarom</dt>
            <dd className="text-muted-foreground">{suggestion.rationale}</dd>
          </>
        )}
        {ref && /^https?:\/\//.test(ref) && (
          <>
            <dt className={label}>Link</dt>
            <dd>
              <a href={ref} target="_blank" rel="noreferrer noopener" className="inline-flex max-w-full items-center gap-1 hover:text-primary hover:underline">
                <span className="truncate">{ref}</span>
                <ExternalLink className="size-3 shrink-0" aria-hidden="true" />
              </a>
            </dd>
          </>
        )}
      </dl>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 pl-[5.75rem]">
        {handled ? (
          <>
            <span className="text-[13px] text-muted-foreground">{SUGGESTION_STATUS_LABELS[suggestion.status]}</span>
            <button type="button" className={textButton} disabled={busy} onClick={() => void setStatus("open")}>
              Heropenen
            </button>
          </>
        ) : (
          <>
            <button type="button" className={textButton} disabled={busy} onClick={() => void setStatus("overgenomen")}>
              Overnemen
            </button>
            <button type="button" className={textButton} disabled={busy} onClick={() => void setStatus("afgewezen")}>
              Afwijzen
            </button>
          </>
        )}
        <button type="button" className={textButton} onClick={() => void copy()}>
          {copied ? "Gekopieerd" : "Kopiëren"}
        </button>
        {busy && <Loader2 className="size-3.5 animate-spin text-muted-foreground" aria-hidden="true" />}
      </div>
      {error && <p className="pl-[5.75rem] text-xs text-red-700 dark:text-red-400">{error}</p>}
    </li>
  )
}

// --- Verbeterpunt ------------------------------------------------------------------------------------

function itemTone(check: ContentCheck, info: ContentItemInfo | undefined): DotTone {
  if (info?.item.priority === "laag") return "muted"
  if (check.status === "error") return "red"
  if (check.status === "warning") return "amber"
  return "muted"
}

/** Rechts in de kop van een punt: de stand van de voorstellen. */
function itemState(key: string, suggestions: ContentSuggestion[], analysed: boolean): string {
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

function ItemCard({
  itemKey,
  info,
  check,
  suggestions,
  analysed,
  defaultOpen,
  onSuggestionChanged,
}: {
  itemKey: string
  info: ContentItemInfo | undefined
  check: ContentCheck
  suggestions: ContentSuggestion[]
  analysed: boolean
  defaultOpen: boolean
  onSuggestionChanged: (next: ContentSuggestion) => void
}) {
  const [open, setOpen] = useState(defaultOpen)
  const bad = isBad(check.status)
  const details = bad ? <CheckDetails itemKey={itemKey} details={check.details} className="px-4 py-3" /> : null
  return (
    <Collapsible open={open} onOpenChange={setOpen} className="overflow-hidden rounded-xl border bg-card">
      <CollapsibleTrigger className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-muted/40 focus-visible:bg-muted/40 focus-visible:outline-none">
        {bad ? <Dot tone={itemTone(check, info)} /> : <span className="size-2 shrink-0" aria-hidden="true" />}
        {info?.code && <span className="w-10 shrink-0 text-muted-foreground tabular-nums">{info.code}</span>}
        <span className="min-w-0 flex-1">
          <span className="block font-medium">{info?.label ?? itemKey}</span>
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
            <p className="px-4 py-3 text-xs text-muted-foreground">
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

// --- Paneel ------------------------------------------------------------------------------------------

export type ContentPageSheetProps = {
  scanId: string
  customerId: string
  /** Pagina uit de lijst (actuele analysestatus); null = dicht. */
  page: ContentPage | null
  /** Punten van de checklist in volgorde (codes en namen). */
  items: ContentItemInfo[]
  /** Checklistpunt waar de gebruiker vandaan komt: staat bovenaan en open. */
  focusItem: string | null
  /** Er loopt een scan of AI-analyse: opnieuw analyseren kan niet. */
  analysing: boolean
  onClose: () => void
  /** Deze pagina (opnieuw) laten analyseren; de tab vraagt om bevestiging. Gooit bij een fout. */
  onAnalyse: (page: ContentPage) => Promise<void>
  /** Na een wijziging (voorstel, zoekwoord): lijst en checklist verversen. */
  onChanged: () => void
}

/**
 * Paneel rechts voor één pagina op de tab Pagina's: meta's, focuszoekwoord, leesbaarheid, de verbeterpunten
 * met hun AI-voorstellen (overnemen, afwijzen, kopiëren) en onderaan opnieuw analyseren.
 */
export function ContentPageSheet(props: ContentPageSheetProps) {
  const { page, onClose } = props
  return (
    <Sheet open={page !== null} onOpenChange={(open) => !open && onClose()}>
      <SheetContent className="w-full gap-0 p-0 sm:max-w-[560px]">
        {page && <SheetBody key={page.id} {...props} page={page} />}
      </SheetContent>
    </Sheet>
  )
}

function SheetBody({
  scanId,
  customerId,
  page,
  items,
  focusItem,
  analysing,
  onAnalyse,
  onChanged,
}: ContentPageSheetProps & { page: ContentPage }) {
  const [detail, setDetail] = useState<ContentPageDetail | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)
  const [copied, setCopied] = useState(false)
  const [showFine, setShowFine] = useState(false)

  // Opnieuw laden zodra de analyse van deze pagina klaar is.
  useEffect(() => {
    let cancelled = false
    apiFetch<ContentPageDetail>(`/scans/${scanId}/content-pages/${page.id}`)
      .then((data) => {
        if (!cancelled) setDetail(data)
      })
      .catch((err: Error) => {
        if (!cancelled) setLoadError(err.message)
      })
    return () => {
      cancelled = true
    }
  }, [scanId, page.id, page.analysis_status, page.analyzed_at])

  const info = new Map(items.map((i) => [i.key, i]))
  const analysed = (detail ?? page).analysis_status === "done"
  const busyHere = isAnalysisBusy(page)

  // Punten van de pagina in de volgorde van de checklist; n.v.t. valt weg.
  const keys = detail
    ? [
        ...items.map((i) => i.key).filter((key) => detail.checks[key]),
        ...Object.keys(detail.checks).filter((key) => !info.has(key)),
      ].filter((key) => detail.checks[key].status !== "nvt")
    : []
  const suggestionsOf = (key: string) => detail?.suggestions.filter((s) => s.item_key === key) ?? []
  const needsWork = (key: string) => isBad(detail?.checks[key]?.status) || suggestionsOf(key).length > 0
  const todo = keys.filter(needsWork).sort((a, b) => Number(b === focusItem) - Number(a === focusItem))
  const fine = keys.filter((key) => !needsWork(key))
  const openSuggestions = detail?.suggestions.filter((s) => s.status === "open") ?? []

  function suggestionChanged(next: ContentSuggestion) {
    setDetail((current) =>
      current ? { ...current, suggestions: current.suggestions.map((s) => (s.id === next.id ? next : s)) } : current
    )
    onChanged()
  }

  async function analyse() {
    setStarting(true)
    setError(null)
    try {
      await onAnalyse(page)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setStarting(false)
    }
  }

  async function copyAll() {
    const text = openSuggestions
      .map((s) => `${info.get(s.item_key)?.label ?? s.item_label}\n${s.proposed_value}`)
      .join("\n\n")
    if (await copyText(text)) {
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } else {
      setError("Kopiëren is niet gelukt.")
    }
  }

  const typeLabel = PAGE_TYPE_LABELS[page.page_type ?? "overig"] ?? page.page_type
  const crumbs = [
    typeLabel,
    busyHere
      ? "analyse loopt"
      : page.analysis_status === "done" && page.analyzed_at
        ? `geanalyseerd op ${longDate(page.analyzed_at)}`
        : page.analysis_status === "failed"
          ? "analyse mislukt"
          : "nog niet geanalyseerd",
  ]
    .filter(Boolean)
    .join(" · ")

  const fieldRow = "grid grid-cols-[8rem_minmax(0,1fr)] gap-3 px-4 py-2.5"
  const fieldLabel = "text-muted-foreground"

  return (
    <>
      <SheetHeader className="gap-1 border-b px-6 pt-5 pb-4">
        <p className="pr-8 text-xs text-muted-foreground">{crumbs}</p>
        <SheetTitle className="pr-8 text-lg leading-snug break-all">{page.path}</SheetTitle>
        <SheetDescription asChild>
          <div className="space-y-2 text-[13px]">
            <p className="truncate">{page.title || "Geen meta titel"}</p>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
              <span className="text-foreground">{plural(page.problem_count, "verbeterpunt", "verbeterpunten")}</span>
              {page.suggestions_open > 0 && (
                <span className="text-foreground">{plural(page.suggestions_open, "open voorstel", "open voorstellen")}</span>
              )}
              <a
                href={page.url}
                target="_blank"
                rel="noreferrer noopener"
                className="inline-flex items-center gap-1 hover:text-primary hover:underline"
              >
                Open pagina <ExternalLink className="size-3" aria-hidden="true" />
              </a>
              <ChangesLink url={page.url} customerId={customerId} className="text-[13px]" />
            </div>
          </div>
        </SheetDescription>
      </SheetHeader>

      <div className="min-h-0 flex-1 space-y-6 overflow-y-auto px-6 py-5 text-[13px] [overflow-wrap:anywhere]">
        {loadError ? (
          <p role="alert" className="text-red-700 dark:text-red-400">
            Laden mislukt: {loadError}
          </p>
        ) : !detail ? (
          <p className="text-muted-foreground">Pagina laden…</p>
        ) : (
          <>
            <dl className="divide-y rounded-xl border bg-card">
              <div className={fieldRow}>
                <dt className={fieldLabel}>Meta titel</dt>
                <dd className="min-w-0 break-words">{detail.title || "—"}</dd>
              </div>
              <div className={fieldRow}>
                <dt className={fieldLabel}>Meta description</dt>
                <dd className="min-w-0 break-words">{detail.meta_description || "—"}</dd>
              </div>
              <div className={fieldRow}>
                <dt className={fieldLabel}>Focuszoekwoord</dt>
                <dd className="min-w-0">
                  <KeywordEditor
                    scanId={scanId}
                    detail={detail}
                    onSaved={(next) => {
                      setDetail(next)
                      onChanged()
                    }}
                  />
                </dd>
              </div>
              {detail.readability && (
                <div className={fieldRow}>
                  <dt className={fieldLabel}>Leesbaarheid</dt>
                  <dd className="min-w-0">{detail.readability}</dd>
                </div>
              )}
              <div className={fieldRow}>
                <dt className={fieldLabel}>Pagina</dt>
                <dd className="min-w-0">
                  {[
                    detail.own_word_count != null && detail.own_word_count !== (detail.word_count ?? 0)
                      ? `${formatCount(detail.own_word_count)} woorden eigen tekst (${formatCount(detail.word_count ?? 0)} totaal)`
                      : `${formatCount(detail.word_count ?? 0)} woorden`,
                    plural(detail.images_total, "afbeelding", "afbeeldingen"),
                    plural(detail.links_total, "interne link", "interne links"),
                  ].join(" · ")}
                </dd>
              </div>
            </dl>
            {detail.analysis_error && (
              <p className="text-red-700 dark:text-red-400">AI-analyse mislukt: {detail.analysis_error}</p>
            )}

            <section className="space-y-2">
              <h3 className="font-semibold">Verbeterpunten ({todo.length})</h3>
              {todo.length === 0 ? (
                <p className="text-muted-foreground">Geen verbeterpunten of voorstellen voor deze pagina.</p>
              ) : (
                <div className="space-y-2">
                  {todo.map((key, index) => (
                    <ItemCard
                      key={key}
                      itemKey={key}
                      info={info.get(key)}
                      check={detail.checks[key]}
                      suggestions={suggestionsOf(key)}
                      analysed={analysed}
                      defaultOpen={focusItem ? key === focusItem : index === 0}
                      onSuggestionChanged={suggestionChanged}
                    />
                  ))}
                </div>
              )}
            </section>

            {fine.length > 0 && (
              <Collapsible open={showFine} onOpenChange={setShowFine} className="space-y-2">
                <CollapsibleTrigger className="flex items-center gap-1 text-muted-foreground hover:text-foreground focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none">
                  <ChevronRight className={cn("size-4 transition-transform", showFine && "rotate-90")} aria-hidden="true" />
                  {plural(fine.length, "punt", "punten")} zonder verbeterpunt
                </CollapsibleTrigger>
                <CollapsibleContent>
                  <ul className="divide-y rounded-xl border bg-card">
                    {fine.map((key) => (
                      <li key={key} className="flex items-start gap-3 px-4 py-2.5">
                        {info.get(key)?.code && (
                          <span className="w-10 shrink-0 text-muted-foreground tabular-nums">{info.get(key)?.code}</span>
                        )}
                        <span className="min-w-0 flex-1">
                          <span className="block">{info.get(key)?.label ?? key}</span>
                          {detail.checks[key].message && (
                            <span className="block text-xs text-muted-foreground">{detail.checks[key].message}</span>
                          )}
                        </span>
                      </li>
                    ))}
                  </ul>
                </CollapsibleContent>
              </Collapsible>
            )}
          </>
        )}
        {error && (
          <p role="alert" className="text-red-700 dark:text-red-400">
            {error}
          </p>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 border-t px-6 py-4">
        <Button
          variant="outline"
          disabled={analysing || starting || busyHere}
          title={analysing ? "Er loopt al een scan of analyse." : undefined}
          onClick={() => void analyse()}
        >
          {starting || busyHere ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Sparkles aria-hidden="true" />}
          {busyHere ? "Analyse loopt…" : page.analysis_status === "done" ? "Opnieuw analyseren" : "Analyseer met AI"}
        </Button>
        {openSuggestions.length > 0 && (
          <Button variant="outline" className="ml-auto" onClick={() => void copyAll()}>
            {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
            {copied ? "Gekopieerd" : "Kopieer alle voorstellen"}
          </Button>
        )}
      </div>
    </>
  )
}
