"use client"

import { Loader2, Search, Sparkles } from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import {
  AI_REVIEW_EXPLAINER,
  AI_REVIEW_RUNNING,
  AI_REVIEW_UNAVAILABLE,
  notReviewableReason,
  type InventoryAiReview,
} from "@/components/livegang/InventoryTab"
import { PollingFailedNotice, SEGMENTED } from "@/components/livegang/shared"
import type { PagesView } from "@/components/livegang/scan/contracts"
import { PageSheet } from "@/components/livegang/scan/PageSheet"
import {
  AHREFS_FILTER_VALUES,
  AHREFS_FILTERS,
  aiReviewFindings,
  byScoreWorstFirst,
  CWV_TONES,
  formatMetric,
  GENERAL_FILTERS,
  httpStatusTone,
  LENGTH_TEXT,
  lengthTone,
  META_RANGE,
  PAGE_SIZE,
  pageFieldData,
  pagesLabel,
  rangeLabel,
  RATING_TEXT,
  rateMetric,
  rateScore,
  SPEED_FILTERS,
  TITLE_RANGE,
  type CwvMetricKey,
  type SpeedFilter,
} from "@/components/livegang/scan/pages-logic"
import { Dot, FilterSelect } from "@/components/livegang/scan/ui"
import { usePolling } from "@/hooks/use-polling"
import {
  AI_REVIEW_MAX_PAGES,
  apiFetch,
  ApiError,
  canAiReview,
  CWV_LABELS,
  formatCount,
  formatDateTime,
  type LaunchScanPage,
} from "@/lib/launch-checklist"
import { readUrlChoice, writeUrlParams } from "@/lib/url-state"
import { cn } from "@/lib/utils"

export type PagesTabProps = {
  scanId: string
  hasAhrefs?: boolean
  /** Bij een nieuwe waarde de bladzijde opnieuw ophalen (bijv. de AI-beoordeling is klaar). */
  refreshKey?: number
  /** Ontbreekt bij een backend zonder AI-beoordeling (of een scan die nog loopt): dan geen vinkjes. */
  aiReview?: InventoryAiReview
  /** De Core Web Vitals worden nog gemeten (status `vitals`): de weergave Snelheid ververst zichzelf. */
  measuring?: boolean
  /** Weergave bij het openen (uit `?weergave=`, of "snelheid" bij het oude `?tab=vitals`). */
  initialView?: PagesView
  /** Vanuit het paneel van een pagina naar de actiepunten van die pagina springen. */
  onOpenIssues?: (pageUrl: string) => void
}

const VIEWS: readonly PagesView[] = ["algemeen", "snelheid"]
const VIEW_LABELS: Record<PagesView, string> = { algemeen: "Algemeen", snelheid: "Snelheid" }

// Rustige tabel: gedempte kop, dunne lijnen tussen de rijen.
const th = "px-2.5 py-2.5 text-left text-xs font-medium whitespace-nowrap text-muted-foreground first:pl-4 last:pr-4"
const td = "px-2.5 py-3 align-middle first:pl-4 last:pr-4"
const num = "text-right tabular-nums"
const rowClass =
  "cursor-pointer border-t hover:bg-muted/40 focus-visible:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:ring-inset"

/** Rij opent met Enter of spatie het paneel (alleen als de rij zelf de focus heeft, niet een vinkje of link). */
function rowKeyDown(open: () => void) {
  return (e: React.KeyboardEvent<HTMLTableRowElement>) => {
    if (e.target !== e.currentTarget) return
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault()
      open()
    }
  }
}

/** Tab Pagina's van fase 1: de oude tabs Inventaris (weergave Algemeen) en Core Web Vitals (weergave Snelheid). */
export function PagesTab({
  scanId,
  hasAhrefs = false,
  refreshKey = 0,
  aiReview,
  measuring = false,
  initialView,
  onOpenIssues,
}: PagesTabProps) {
  const [view, setView] = useState<PagesView>(() => initialView ?? readUrlChoice("weergave", VIEWS, "algemeen"))
  // Geeft de nulmeting later een andere beginweergave mee (bijv. een link naar Snelheid), dan die volgen.
  const [seenInitialView, setSeenInitialView] = useState(initialView)
  if (initialView !== seenInitialView) {
    setSeenInitialView(initialView)
    if (initialView) setView(initialView)
  }
  const [search, setSearch] = useState("")
  const [selected, setSelected] = useState<LaunchScanPage | null>(null)
  // Gekozen pagina's voor de AI-beoordeling; blijft staan bij bladeren, filteren en wisselen van weergave.
  const [chosen, setChosen] = useState<Set<string>>(() => new Set())

  function changeView(next: PagesView) {
    setView(next)
    writeUrlParams({ weergave: next })
  }

  const viewSwitch = (
    <div role="group" aria-label="Weergave" className={SEGMENTED.container}>
      {VIEWS.map((v) => (
        <button
          key={v}
          type="button"
          aria-pressed={view === v}
          onClick={() => changeView(v)}
          className={cn(SEGMENTED.item, view === v ? SEGMENTED.active : SEGMENTED.inactive)}
        >
          {VIEW_LABELS[v]}
        </button>
      ))}
    </div>
  )

  return (
    <div className="space-y-4">
      {view === "algemeen" ? (
        <GeneralView
          scanId={scanId}
          hasAhrefs={hasAhrefs}
          refreshKey={refreshKey}
          aiReview={aiReview}
          search={search}
          onSearch={setSearch}
          chosen={chosen}
          setChosen={setChosen}
          viewSwitch={viewSwitch}
          onOpen={setSelected}
        />
      ) : (
        <SpeedView
          scanId={scanId}
          refreshKey={refreshKey}
          measuring={measuring}
          search={search}
          onSearch={setSearch}
          viewSwitch={viewSwitch}
          onOpen={setSelected}
        />
      )}
      <PageSheet scanId={scanId} page={selected} onClose={() => setSelected(null)} onOpenIssues={onOpenIssues} />
    </div>
  )
}

// --- gedeelde onderdelen -------------------------------------------------------------------------

function Toolbar({
  viewSwitch,
  filter,
  search,
  onSearch,
  count,
}: {
  viewSwitch: React.ReactNode
  filter: React.ReactNode
  search: string
  onSearch: (value: string) => void
  count: React.ReactNode
}) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      {viewSwitch}
      {filter}
      <div className="relative min-w-48 flex-1">
        <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
        <Input
          type="search"
          value={search}
          onChange={(e) => onSearch(e.target.value)}
          placeholder="Zoek op URL of title"
          aria-label="Zoek op URL of title"
          className="h-9 bg-card pl-9 text-[13px]"
        />
      </div>
      <p className="ml-auto text-[13px] whitespace-nowrap text-muted-foreground tabular-nums" aria-live="polite">
        {count}
      </p>
    </div>
  )
}

/** Voet van de tabel: "1–50 van 412" en Vorige / Pagina x van y / Volgende. */
function Pager({
  offset,
  shown,
  total,
  noun,
  onChange,
}: {
  offset: number
  shown: number
  total: number
  noun?: string
  onChange: (offset: number) => void
}) {
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  const current = Math.floor(offset / PAGE_SIZE) + 1
  const link =
    "rounded-sm px-1 font-medium hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none disabled:cursor-default disabled:font-normal disabled:text-muted-foreground disabled:no-underline"
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-t px-4 py-3 text-[13px] text-muted-foreground">
      <span className="tabular-nums">{rangeLabel(offset, shown, total, noun)}</span>
      {total > PAGE_SIZE && (
        <div className="flex items-center gap-4">
          <button type="button" className={cn(link, "text-foreground")} disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - PAGE_SIZE))}>
            Vorige
          </button>
          <span className="tabular-nums">
            Pagina {current} van {pages}
          </span>
          <button
            type="button"
            className={cn(link, "text-foreground")}
            disabled={offset + PAGE_SIZE >= total}
            onClick={() => onChange(offset + PAGE_SIZE)}
          >
            Volgende
          </button>
        </div>
      )}
    </div>
  )
}

function EmptyRow({ colSpan, onClear }: { colSpan: number; onClear?: () => void }) {
  return (
    <tr className="border-t">
      <td colSpan={colSpan} className="px-4 py-10 text-center text-[13px] text-muted-foreground">
        <p>{"Geen pagina's voor deze keuze."}</p>
        {onClear && (
          <Button variant="outline" size="sm" className="mt-3" onClick={onClear}>
            Zoeken en filter wissen
          </Button>
        )}
      </td>
    </tr>
  )
}

function ErrorLine({ message }: { message: string }) {
  return (
    <p role="alert" className="text-[13px] text-red-700 dark:text-red-400">
      Laden mislukt: {message}
    </p>
  )
}

function CwvStatus({ page, withSource = false }: { page: LaunchScanPage; withSource?: boolean }) {
  if (!page.cwv_status) return <span className="text-muted-foreground">—</span>
  return (
    <span className="inline-flex items-center gap-2 whitespace-nowrap">
      <Dot tone={CWV_TONES[page.cwv_status]} />
      {CWV_LABELS[page.cwv_status]}
      {withSource && page.cwv?.source && (
        <span className="text-xs text-muted-foreground">{page.cwv.source === "field" ? "veld" : "lab"}</span>
      )}
    </span>
  )
}

// --- weergave Algemeen ---------------------------------------------------------------------------

function GeneralView({
  scanId,
  hasAhrefs,
  refreshKey,
  aiReview,
  search,
  onSearch,
  chosen,
  setChosen,
  viewSwitch,
  onOpen,
}: {
  scanId: string
  hasAhrefs: boolean
  refreshKey: number
  aiReview?: InventoryAiReview
  search: string
  onSearch: (value: string) => void
  chosen: Set<string>
  setChosen: React.Dispatch<React.SetStateAction<Set<string>>>
  viewSwitch: React.ReactNode
  onOpen: (page: LaunchScanPage) => void
}) {
  const [filter, setFilter] = useState("")
  const [debounced, setDebounced] = useState(search)
  const [offset, setOffset] = useState(0)
  const [data, setData] = useState<{ pages: LaunchScanPage[]; total: number } | null>(null)
  const [error, setError] = useState<string | null>(null)
  // Laatst gewoon aangeklikte rij; Shift+klik kiest vanaf hier (binnen deze bladzijde).
  const [anchor, setAnchor] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)
  const [startMessage, setStartMessage] = useState<{ tone: "neutral" | "amber" | "red"; text: string } | null>(null)
  // Is de beoordeling klaar (nieuwe refreshKey), dan klopt "gestart …" niet meer: melding weg.
  const [seenRefreshKey, setSeenRefreshKey] = useState(refreshKey)
  if (refreshKey !== seenRefreshKey) {
    setSeenRefreshKey(refreshKey)
    setStartMessage(null)
  }

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebounced(search)
      setOffset(0)
    }, 300)
    return () => clearTimeout(timer)
  }, [search])

  useEffect(() => {
    const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) })
    if (filter) params.set("filter", filter)
    if (AHREFS_FILTER_VALUES.has(filter)) params.set("sort", "traffic")
    if (debounced.trim()) params.set("search", debounced.trim())
    let cancelled = false
    apiFetch<{ pages: LaunchScanPage[]; total: number }>(`/scans/${scanId}/pages?${params}`)
      .then((result) => !cancelled && (setData(result), setError(null)))
      .catch((err: Error) => !cancelled && setError(err.message))
    return () => {
      cancelled = true
    }
  }, [scanId, filter, debounced, offset, refreshKey])

  const pages = data?.pages ?? []
  const reviewable = pages.filter(canAiReview)
  const pageChosenCount = reviewable.filter((p) => chosen.has(p.id)).length
  const allPageChosen = reviewable.length > 0 && pageChosenCount === reviewable.length
  const tooMany = chosen.size > AI_REVIEW_MAX_PAGES

  /**
   * Vinkje aangeklikt. Zonder Shift (of zonder anker op deze bladzijde) één rij aan/uit en wordt dit het anker.
   * Met Shift krijgen alle beoordeelbare rijen tussen anker en klik de nieuwe stand van de aangeklikte rij.
   */
  function toggleChosen(id: string, shift: boolean) {
    const ids = reviewable.map((p) => p.id)
    const target = ids.indexOf(id)
    if (target < 0) return
    const from = shift && anchor ? ids.indexOf(anchor) : -1
    const range = from < 0 ? [id] : ids.slice(Math.min(from, target), Math.max(from, target) + 1)
    setChosen((prev) => {
      const next = new Set(prev)
      const deselect = prev.has(id)
      for (const rangeId of range) {
        if (deselect) next.delete(rangeId)
        else next.add(rangeId)
      }
      return next
    })
    if (from < 0) setAnchor(id)
  }

  /** Vinkje in de kop: alle beoordeelbare rijen op deze bladzijde aan of uit. */
  function togglePageChosen() {
    setChosen((prev) => {
      const next = new Set(prev)
      for (const page of reviewable) {
        if (allPageChosen) next.delete(page.id)
        else next.add(page.id)
      }
      return next
    })
  }

  function clearChosen() {
    setChosen(new Set())
    setAnchor(null)
    setStartMessage(null)
  }

  async function startReview() {
    if (!aiReview || chosen.size === 0) return
    const ids = [...chosen]
    setStarting(true)
    setStartMessage(null)
    try {
      await aiReview.onStart(ids)
      setChosen(new Set())
      setAnchor(null)
      setStartMessage({
        tone: "neutral",
        text: `AI-beoordeling gestart voor ${pagesLabel(ids.length)}. De voortgang staat bovenaan bij de scan.`,
      })
    } catch (err) {
      setStartMessage(
        err instanceof ApiError && err.status === 409
          ? { tone: "amber", text: AI_REVIEW_RUNNING }
          : { tone: "red", text: (err as Error).message }
      )
    } finally {
      setStarting(false)
    }
  }

  const startDisabledReason = !aiReview
    ? null
    : !aiReview.available
      ? AI_REVIEW_UNAVAILABLE
      : aiReview.active
        ? `${AI_REVIEW_RUNNING} Wacht tot die klaar is.`
        : tooMany
          ? `Je hebt ${pagesLabel(chosen.size)} gekozen; maximaal ${AI_REVIEW_MAX_PAGES} per keer.`
          : null

  const filters = hasAhrefs ? [...GENERAL_FILTERS, ...AHREFS_FILTERS] : GENERAL_FILTERS
  const hasNarrowing = filter !== "" || search.trim() !== ""
  const columns = 10 + (hasAhrefs ? 2 : 0) + (aiReview ? 1 : 0)

  function clearNarrowing() {
    onSearch("")
    setDebounced("")
    setFilter("")
    setOffset(0)
  }

  return (
    <>
      <Toolbar
        viewSwitch={viewSwitch}
        filter={
          <FilterSelect
            label="Toon"
            value={filter}
            options={filters}
            onChange={(value) => {
              setFilter(value)
              setOffset(0)
            }}
          />
        }
        search={search}
        onSearch={onSearch}
        count={data ? rangeLabel(offset, pages.length, data.total) : null}
      />

      {aiReview && chosen.size > 0 && (
        <div className="space-y-1.5 rounded-xl border bg-card px-4 py-3 text-[13px]">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <span className="font-semibold">{pagesLabel(chosen.size)} gekozen</span>
            <Button
              size="sm"
              disabled={starting || startDisabledReason !== null}
              title={startDisabledReason ?? undefined}
              onClick={() => void startReview()}
            >
              {starting ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Sparkles aria-hidden="true" />}
              AI-beoordeling starten
            </Button>
            <button type="button" onClick={clearChosen} className="font-medium underline underline-offset-2 hover:text-primary">
              Selectie wissen
            </button>
            <p className="min-w-0 text-xs text-muted-foreground sm:ml-auto sm:max-w-md sm:text-right">
              {AI_REVIEW_EXPLAINER} Maximaal {AI_REVIEW_MAX_PAGES} pagina&apos;s per keer.
            </p>
          </div>
          {startDisabledReason && <p className="text-xs text-amber-700 dark:text-amber-400">{startDisabledReason}</p>}
          {chosen.size <= 1 && <p className="text-xs text-muted-foreground">Tip: Shift+klik kiest een reeks.</p>}
        </div>
      )}
      {aiReview && startMessage && <Notice tone={startMessage.tone}>{startMessage.text}</Notice>}

      {error && <ErrorLine message={error} />}

      {!data && !error ? (
        <p className="text-[13px] text-muted-foreground">Laden…</p>
      ) : data ? (
        <div className="overflow-hidden rounded-xl border bg-card">
          <div className="overflow-x-auto">
            <table className={cn("w-full text-[13px]", hasAhrefs ? "min-w-[1040px]" : "min-w-[920px]")}>
              <thead className="bg-muted/40">
                <tr>
                  {aiReview && (
                    <th scope="col" className={cn(th, "w-10")}>
                      <input
                        type="checkbox"
                        className="size-4 cursor-pointer align-middle accent-foreground disabled:cursor-not-allowed"
                        checked={allPageChosen}
                        ref={(el) => {
                          if (el) el.indeterminate = pageChosenCount > 0 && !allPageChosen
                        }}
                        disabled={reviewable.length === 0}
                        onChange={togglePageChosen}
                        aria-label="Kies alle beoordeelbare pagina's op deze bladzijde voor AI-beoordeling"
                        title="Kies alle beoordeelbare pagina's op deze bladzijde"
                      />
                    </th>
                  )}
                  <th scope="col" className={th}>URL</th>
                  <th scope="col" className={th}>Status</th>
                  <th scope="col" className={th}>Indexeerbaar</th>
                  <th scope="col" className={th} title="Lengte van de title (30–60 tekens)">Title</th>
                  <th scope="col" className={th} title="Lengte van de meta description (70–160 tekens)">Meta</th>
                  <th scope="col" className={cn(th, "text-right")} title="Aantal H1-koppen">H1</th>
                  <th scope="col" className={cn(th, "text-right")}>Woorden</th>
                  <th scope="col" className={th} title="Core Web Vitals (mobiel)">CWV</th>
                  {hasAhrefs && (
                    <>
                      <th scope="col" className={cn(th, "text-right")} title="Geschat organisch verkeer per maand (Ahrefs)">Verkeer</th>
                      <th scope="col" className={cn(th, "text-right")} title="Verwijzende domeinen (Ahrefs)">Ref. dom.</th>
                    </>
                  )}
                  <th scope="col" className={cn(th, "text-right")} title="Alle actiepunten van de pagina, ook afgehandelde">Actiepunten</th>
                </tr>
              </thead>
              <tbody>
                {pages.map((page) => (
                  <GeneralRow
                    key={page.id}
                    page={page}
                    hasAhrefs={hasAhrefs}
                    selectable={Boolean(aiReview)}
                    chosen={chosen.has(page.id)}
                    onToggle={(shift) => toggleChosen(page.id, shift)}
                    onOpen={() => onOpen(page)}
                  />
                ))}
                {pages.length === 0 && <EmptyRow colSpan={columns} onClear={hasNarrowing ? clearNarrowing : undefined} />}
              </tbody>
            </table>
          </div>
          {data.total > 0 && <Pager offset={offset} shown={pages.length} total={data.total} onChange={setOffset} />}
        </div>
      ) : null}
    </>
  )
}

/** Tweede regel onder het pad: de title, of waar een redirect naartoe gaat. */
function UrlSubline({ page }: { page: LaunchScanPage }) {
  if (page.final_url && page.redirect_chain?.length) {
    return <p className="truncate text-xs text-muted-foreground" title={page.final_url}>Verwijst door naar {page.final_url}</p>
  }
  if (page.title) return <p className="truncate text-xs text-muted-foreground" title={page.title}>{page.title}</p>
  if (page.status_code !== null && page.status_code < 300) return <p className="text-xs text-muted-foreground">Geen title</p>
  return null
}

/** Rustige labels onder de URL: Niet in crawl en de uitkomst van de AI-beoordeling. */
function UrlLabels({ page }: { page: LaunchScanPage }) {
  const review = page.ai_review
  const parts: React.ReactNode[] = []
  if (page.ahrefs?.source === "ahrefs") parts.push(<span key="crawl">Niet in crawl (Ahrefs)</span>)
  if (review) {
    const when = formatDateTime(review.reviewed_at)
    if (review.status === "failed") {
      parts.push(
        <span key="ai" className="text-red-700 dark:text-red-400" title={`AI-beoordeling mislukt op ${when}`}>
          AI-beoordeling mislukt
        </span>
      )
    } else {
      const findings = aiReviewFindings(review)
      parts.push(
        <span key="ai" title={`AI-beoordeeld op ${when}`}>
          AI-beoordeeld
          {findings.length > 0 && ": "}
          {findings.map((f, i) => (
            <span key={f.text}>
              {i > 0 && ", "}
              <span className={LENGTH_TEXT[f.tone]}>{f.text}</span>
            </span>
          ))}
        </span>
      )
    }
  }
  if (parts.length === 0) return null
  return (
    <p className="mt-0.5 flex flex-wrap gap-x-2 text-xs text-muted-foreground">
      {parts.map((part, i) => (
        <span key={i} className="inline-flex gap-2">
          {i > 0 && <span aria-hidden="true">·</span>}
          {part}
        </span>
      ))}
    </p>
  )
}

function GeneralRow({
  page,
  hasAhrefs,
  selectable,
  chosen,
  onToggle,
  onOpen,
}: {
  page: LaunchScanPage
  hasAhrefs: boolean
  selectable: boolean
  chosen: boolean
  onToggle: (shift: boolean) => void
  onOpen: () => void
}) {
  const titleTone = lengthTone(page.title_length, TITLE_RANGE[0], TITLE_RANGE[1])
  const metaTone = lengthTone(page.meta_description_length, META_RANGE[0], META_RANGE[1])
  const reason = selectable && !canAiReview(page) ? notReviewableReason(page) : null
  return (
    <tr tabIndex={0} onClick={onOpen} onKeyDown={rowKeyDown(onOpen)} className={cn(rowClass, chosen && "bg-primary/5")}>
      {selectable && (
        // Klikken in deze cel opent het paneel niet.
        <td className={cn(td, "w-10")} onClick={(e) => e.stopPropagation()}>
          {reason === null ? (
            <input
              type="checkbox"
              className="size-4 cursor-pointer align-middle accent-foreground"
              checked={chosen}
              onClick={(e) => onToggle(e.shiftKey)}
              onChange={() => {}}
              // Shift+klik mag geen tekst tussen de rijen selecteren.
              onMouseDown={(e) => {
                if (e.shiftKey) e.preventDefault()
              }}
              aria-label={`Kies ${page.path} voor AI-beoordeling`}
            />
          ) : (
            <Tooltip>
              <TooltipTrigger asChild>
                <span className="inline-flex align-middle">
                  <input
                    type="checkbox"
                    disabled
                    checked={false}
                    onChange={() => {}}
                    className="size-4 cursor-not-allowed"
                    aria-label={`${page.path} kan niet worden beoordeeld: ${reason}`}
                  />
                </span>
              </TooltipTrigger>
              <TooltipContent className="max-w-64">{reason}</TooltipContent>
            </Tooltip>
          )}
        </td>
      )}
      <td className={cn(td, "max-w-[260px]")}>
        <p className="truncate font-medium" title={page.url}>{page.path}</p>
        <UrlSubline page={page} />
        <UrlLabels page={page} />
      </td>
      <td className={td}>
        <span className="inline-flex items-center gap-2 whitespace-nowrap" title={page.error ?? undefined}>
          <Dot tone={httpStatusTone(page.status_code)} />
          <span className="tabular-nums">{page.status_code ?? (page.error ? "Fout" : "—")}</span>
        </span>
      </td>
      <td className={cn(td, "max-w-[180px]")}>
        {page.indexable === true ? (
          "Ja"
        ) : page.indexable === false ? (
          <>
            <p>Nee</p>
            {page.indexability_reason && (
              <p className="truncate text-xs text-muted-foreground" title={page.indexability_reason}>{page.indexability_reason}</p>
            )}
          </>
        ) : (
          <span className="text-xs text-muted-foreground">{page.indexability_reason ?? "—"}</span>
        )}
      </td>
      <td className={cn(td, "whitespace-nowrap tabular-nums")}>
        {page.indexable ? (
          <span className={titleTone ? LENGTH_TEXT[titleTone] : "text-muted-foreground"}>{formatCount(page.title_length ?? 0)} tekens</span>
        ) : (
          <span className="text-muted-foreground">—</span>
        )}
      </td>
      <td className={cn(td, "whitespace-nowrap tabular-nums")}>
        {page.indexable ? (
          <span className={metaTone ? LENGTH_TEXT[metaTone] : "text-muted-foreground"}>
            {formatCount(page.meta_description_length ?? 0)} tekens
          </span>
        ) : (
          <span className="text-muted-foreground">—</span>
        )}
      </td>
      <td className={cn(td, num, page.indexable && page.h1_count !== 1 && "font-semibold text-red-700 dark:text-red-400")}>
        {page.h1_count ?? "—"}
      </td>
      <td className={cn(td, num)}>{formatCount(page.word_count)}</td>
      <td className={td}>
        <CwvStatus page={page} />
      </td>
      {hasAhrefs && (
        <>
          <td className={cn(td, num)} title={page.ahrefs?.top_keyword ? `Topzoekwoord: ${page.ahrefs.top_keyword}` : undefined}>
            {page.org_traffic ? formatCount(page.org_traffic) : "—"}
          </td>
          <td className={cn(td, num)}>{page.refdomains ? formatCount(page.refdomains) : "—"}</td>
        </>
      )}
      <td className={cn(td, num)}>{page.issue_count ? formatCount(page.issue_count) : "—"}</td>
    </tr>
  )
}

// --- weergave Snelheid ---------------------------------------------------------------------------

function MetricCell({ metric, value }: { metric: CwvMetricKey; value: number | null | undefined }) {
  const rating = rateMetric(metric, value)
  return (
    <td className={cn(td, num, "whitespace-nowrap", rating ? RATING_TEXT[rating] : "text-muted-foreground")}>
      {formatMetric(metric, value)}
    </td>
  )
}

function SpeedView({
  scanId,
  refreshKey,
  measuring,
  search,
  onSearch,
  viewSwitch,
  onOpen,
}: {
  scanId: string
  refreshKey: number
  measuring: boolean
  search: string
  onSearch: (value: string) => void
  viewSwitch: React.ReactNode
  onOpen: (page: LaunchScanPage) => void
}) {
  const [pages, setPages] = useState<LaunchScanPage[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [filter, setFilter] = useState<SpeedFilter>("all")
  const [offset, setOffset] = useState(0)
  // Ander zoekwoord: terug naar de eerste bladzijde.
  const [seenSearch, setSeenSearch] = useState(search)
  if (search !== seenSearch) {
    setSeenSearch(search)
    setOffset(0)
  }

  // Er zijn hooguit 500 metingen per scan: in één keer ophalen, sorteren en filteren in de browser.
  const fetchPages = useCallback(
    () => apiFetch<{ pages: LaunchScanPage[] }>(`/scans/${scanId}/pages?filter=cwv_measured&limit=500`),
    [scanId]
  )

  // `measuring` in de afhankelijkheden: als het meten klaar is nog één keer ophalen.
  useEffect(() => {
    let cancelled = false
    fetchPages()
      .then((r) => !cancelled && (setPages(r.pages), setError(null)))
      .catch((err: Error) => !cancelled && setError(err.message))
    return () => {
      cancelled = true
    }
  }, [fetchPages, refreshKey, measuring])

  // Tijdens het meten elke 5 s verversen.
  const { failing: pollingFailed } = usePolling(async () => setPages((await fetchPages()).pages), measuring, 5000)

  const query = search.trim().toLowerCase()
  const visible = (pages ?? [])
    .filter((p) => filter === "all" || p.cwv_status === "poor")
    .filter((p) => !query || p.url.toLowerCase().includes(query) || (p.title ?? "").toLowerCase().includes(query))
    .sort(byScoreWorstFirst)
  // Kleiner geworden lijst (bijv. door het filter): niet op een lege bladzijde blijven staan.
  const start = offset < visible.length ? offset : Math.max(0, Math.floor((visible.length - 1) / PAGE_SIZE) * PAGE_SIZE)
  const shown = visible.slice(start, start + PAGE_SIZE)
  const hasNarrowing = filter !== "all" || query !== ""

  return (
    <>
      <Toolbar
        viewSwitch={viewSwitch}
        filter={
          <FilterSelect
            label="Toon"
            value={filter}
            options={SPEED_FILTERS}
            onChange={(value) => {
              setFilter(value)
              setOffset(0)
            }}
          />
        }
        search={search}
        onSearch={onSearch}
        count={pages ? rangeLabel(start, shown.length, visible.length, "gemeten pagina's") : null}
      />

      <p className="text-[13px] text-muted-foreground">
        Mobiel gemeten met Google PageSpeed Insights. Lab is een meting in een testomgeving (Lighthouse); veld is wat
        echte Chrome-bezoekers de afgelopen 28 dagen ervoeren en is er alleen bij genoeg bezoek. Het oordeel volgt de
        velddata als die er is. INP bestaat alleen als velddata; in het lab is TBT de vervanger.
      </p>

      {measuring && (
        <p className="flex items-center gap-2 text-[13px] text-muted-foreground" role="status">
          <Loader2 className="size-4 animate-spin" aria-hidden="true" />
          Metingen lopen… {pages ? `${formatCount(pages.length)} gemeten` : ""}
        </p>
      )}
      <PollingFailedNotice failing={pollingFailed} />
      {error && <ErrorLine message={error} />}

      {!pages && !error ? (
        <p className="text-[13px] text-muted-foreground">Laden…</p>
      ) : pages && pages.length === 0 ? (
        <div className="rounded-xl border bg-card px-5 py-10 text-center text-[13px]">
          <p className="font-medium">Nog geen metingen</p>
          <p className="mt-1 text-muted-foreground">
            {measuring
              ? "De Core Web Vitals worden nu gemeten; deze lijst vult zich vanzelf."
              : "In deze scan zijn geen Core Web Vitals gemeten. Start een nieuwe scan met metingen om de snelheid te zien."}
          </p>
        </div>
      ) : pages ? (
        <div className="overflow-hidden rounded-xl border bg-card">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[1000px] text-[13px]">
              <thead className="bg-muted/40">
                <tr>
                  <th scope="col" className={th}>Pagina</th>
                  <th scope="col" className={th}>Oordeel</th>
                  <th scope="col" className={cn(th, "text-right")} title="Lighthouse-score (lab)">Score</th>
                  <th scope="col" className={cn(th, "text-right")}>LCP</th>
                  <th scope="col" className={cn(th, "text-right")}>CLS</th>
                  <th scope="col" className={cn(th, "text-right")}>TBT</th>
                  <th scope="col" className={cn(th, "text-right")}>FCP</th>
                  <th scope="col" className={cn(th, "text-right")}>Veld LCP</th>
                  <th scope="col" className={cn(th, "text-right")}>Veld INP</th>
                  <th scope="col" className={cn(th, "text-right")}>Veld CLS</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((page) => {
                  const lab = page.cwv?.lab
                  const field = pageFieldData(page)
                  const score = rateScore(lab?.performance_score)
                  const open = () => onOpen(page)
                  return (
                    <tr key={page.id} tabIndex={0} onClick={open} onKeyDown={rowKeyDown(open)} className={rowClass}>
                      <td className={cn(td, "max-w-[320px]")}>
                        <a
                          href={page.url}
                          target="_blank"
                          rel="noreferrer noopener"
                          onClick={(e) => e.stopPropagation()}
                          className="block truncate font-medium underline-offset-2 hover:underline"
                          title={page.url}
                        >
                          {page.path}
                        </a>
                        {page.title && <p className="truncate text-xs text-muted-foreground" title={page.title}>{page.title}</p>}
                        {page.cwv?.error && (
                          <p className="truncate text-xs text-red-700 dark:text-red-400" title={page.cwv.error}>{page.cwv.error}</p>
                        )}
                      </td>
                      <td className={td}>
                        <CwvStatus page={page} withSource />
                      </td>
                      <td className={cn(td, num, "font-medium", score ? RATING_TEXT[score] : "text-muted-foreground")}>
                        {lab?.performance_score ?? "—"}
                      </td>
                      <MetricCell metric="lcp" value={lab?.lcp} />
                      <MetricCell metric="cls" value={lab?.cls} />
                      <MetricCell metric="tbt" value={lab?.tbt} />
                      <MetricCell metric="fcp" value={lab?.fcp} />
                      <MetricCell metric="lcp" value={field?.lcp?.value} />
                      <MetricCell metric="inp" value={field?.inp?.value} />
                      <MetricCell metric="cls" value={field?.cls?.value} />
                    </tr>
                  )
                })}
                {shown.length === 0 && (
                  <EmptyRow
                    colSpan={10}
                    onClear={
                      hasNarrowing
                        ? () => {
                            onSearch("")
                            setFilter("all")
                            setOffset(0)
                          }
                        : undefined
                    }
                  />
                )}
              </tbody>
            </table>
          </div>
          {visible.length > 0 && (
            <Pager offset={start} shown={shown.length} total={visible.length} noun="gemeten pagina's" onChange={setOffset} />
          )}
        </div>
      ) : null}
    </>
  )
}
