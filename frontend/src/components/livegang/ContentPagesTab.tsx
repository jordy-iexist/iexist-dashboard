"use client"

import { ChevronRight, Loader2, Search, X } from "lucide-react"
import { useMemo, useState } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { SEGMENTED } from "@/components/livegang/shared"
import {
  isAnalysisBusy,
  matchesFilter,
  PAGE_FILTERS,
  PAGE_LIMIT,
  pageHasItem,
  pageTone,
  plural,
  type ContentItemInfo,
  type ContentPagesFocus,
  type PagesFilter,
} from "@/components/livegang/scan/content-logic"
import { ContentPageSheet } from "@/components/livegang/scan/ContentPageSheet"
import { shortDate } from "@/components/livegang/scan/GeoScanRegel"
import { Dot, FilterSelect } from "@/components/livegang/scan/ui"
import { formatCount, PAGE_TYPE_LABELS, type ContentPage } from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

// Rustige tabel, zoals Pagina's in fase 1: gedempte kop, dunne lijnen tussen de rijen.
const th = "px-2.5 py-2.5 text-left text-xs font-medium whitespace-nowrap text-muted-foreground first:pl-4 last:pr-4"
const td = "px-2.5 py-3 align-middle first:pl-4 last:pr-4"
const rowClass =
  "cursor-pointer border-t hover:bg-muted/40 focus-visible:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:ring-inset"

/** Rij opent met Enter of spatie het paneel (alleen als de rij zelf de focus heeft, niet een vinkje). */
function rowKeyDown(open: () => void) {
  return (e: React.KeyboardEvent<HTMLTableRowElement>) => {
    if (e.target !== e.currentTarget) return
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault()
      open()
    }
  }
}

function AnalysisCell({ page }: { page: ContentPage }) {
  if (isAnalysisBusy(page)) return <span className="text-muted-foreground">Analyse loopt…</span>
  if (page.analysis_status === "failed") return <span className="text-red-700 dark:text-red-400">Mislukt</span>
  if (page.analysis_status === "done") return <span>Geanalyseerd {shortDate(page.analyzed_at) ?? ""}</span>
  return <span className="text-muted-foreground">Nog niet</span>
}

function SuggestionsCell({ page }: { page: ContentPage }) {
  if (page.suggestions_total === 0) return <span className="text-muted-foreground">—</span>
  const handled = page.suggestions_total - page.suggestions_open
  return (
    <span className="whitespace-nowrap">
      {[page.suggestions_open > 0 ? `${page.suggestions_open} open` : null, handled > 0 ? `${handled} afgehandeld` : null]
        .filter(Boolean)
        .join(" · ")}
    </span>
  )
}

export type ContentPagesTabProps = {
  scanId: string
  customerId: string
  /** Pagina's van de scan; null zolang ze laden. */
  pages: ContentPage[] | null
  loadError: string | null
  /** Punten van de checklist in volgorde (codes en namen). */
  items: ContentItemInfo[]
  /** Er loopt een scan of AI-analyse. */
  analysing: boolean
  gapAnalysed: boolean
  maxPages: number
  /** Sprong vanuit het Overzicht of de Checklist: filter, punt en eventueel een pagina open. */
  focus: ContentPagesFocus | null
  /** Analyse starten; gooit bij een fout. */
  onStart: (pageIds: string[], runGap: boolean) => Promise<void>
  /** Na een wijziging in het paneel: pagina's en checklist verversen. */
  onChanged: () => void
}

/**
 * Tab Pagina's van fase 3: tabel met alle pagina's van de scan, filters, aanvinken voor de AI-analyse (donkere
 * balk) en een paneel rechts per pagina met de verbeterpunten en voorstellen.
 */
export function ContentPagesTab({
  scanId,
  customerId,
  pages,
  loadError,
  items,
  analysing,
  gapAnalysed,
  maxPages,
  focus,
  onStart,
  onChanged,
}: ContentPagesTabProps) {
  const [filter, setFilter] = useState<PagesFilter>("problems")
  const [pageType, setPageType] = useState("")
  const [search, setSearch] = useState("")
  const [itemFilter, setItemFilter] = useState<string | null>(null)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [openId, setOpenId] = useState<string | null>(null)
  const [limit, setLimit] = useState(PAGE_LIMIT)
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Sprong vanuit een andere tab: bij elke nieuwe nonce het filter toepassen.
  const [focusNonce, setFocusNonce] = useState<number | null>(null)
  if (focus && focus.nonce !== focusNonce) {
    setFocusNonce(focus.nonce)
    setItemFilter(focus.item ?? null)
    // Met een punt alle pagina's tonen: ook pagina's met alleen een open voorstel horen erbij.
    setFilter(focus.filter ?? (focus.item ? "all" : "problems"))
    setOpenId(focus.pageId ?? null)
    setPageType("")
    setSearch("")
    setLimit(PAGE_LIMIT)
  }

  const itemInfo = itemFilter ? items.find((i) => i.key === itemFilter) : undefined

  // Eerst op paginatype, punt en zoekterm; de aantallen bij de filters gaan daarover.
  const narrowed = useMemo(() => {
    const needle = search.trim().toLowerCase()
    return (pages ?? []).filter(
      (p) =>
        (!itemFilter || pageHasItem(p, itemFilter)) &&
        (!pageType || (p.page_type ?? "overig") === pageType) &&
        (!needle || p.url.toLowerCase().includes(needle) || (p.title ?? "").toLowerCase().includes(needle))
    )
  }, [pages, itemFilter, pageType, search])
  const counts = useMemo(
    () =>
      Object.fromEntries(PAGE_FILTERS.map((f) => [f.key, narrowed.filter((p) => matchesFilter(p, f.key)).length])) as Record<
        PagesFilter,
        number
      >,
    [narrowed]
  )
  const visible = useMemo(() => narrowed.filter((p) => matchesFilter(p, filter)), [narrowed, filter])
  const shown = visible.slice(0, limit)
  const types = useMemo(() => [...new Set((pages ?? []).map((p) => p.page_type ?? "overig"))].sort(), [pages])

  const openPage = pages?.find((p) => p.id === openId) ?? null
  const remaining = maxPages - selected.size
  const tooMany = remaining < 0
  const selectable = shown.filter((p) => !isAnalysisBusy(p))
  const allShownSelected = selectable.length > 0 && selectable.every((p) => selected.has(p.id))
  const hasNarrowing = Boolean(itemFilter || pageType || search.trim())

  function toggle(id: string) {
    setSelected((current) => {
      const next = new Set(current)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  /** Alles in beeld aan of uit; aanvinken tot het maximum per analyse. */
  function toggleShown() {
    setSelected((current) => {
      const next = new Set(current)
      if (allShownSelected) {
        selectable.forEach((p) => next.delete(p.id))
      } else {
        for (const p of selectable) {
          if (next.size >= maxPages) break
          next.add(p.id)
        }
      }
      return next
    })
  }

  function clearNarrowing() {
    setItemFilter(null)
    setPageType("")
    setSearch("")
    setLimit(PAGE_LIMIT)
  }

  async function analyse(ids: string[]) {
    const redo = (pages ?? []).filter((p) => ids.includes(p.id) && p.analysis_status === "done").length
    const question =
      `${plural(ids.length, "pagina", "pagina's")} door de AI-agents laten analyseren?` +
      (redo ? `\n\n${redo === 1 ? "Eén daarvan is" : `${redo} daarvan zijn`} al geanalyseerd: open voorstellen van die pagina's worden vervangen.` : "")
    if (!window.confirm(question)) return false
    await onStart(ids, !gapAnalysed)
    return true
  }

  async function startSelected() {
    setStarting(true)
    setError(null)
    try {
      if (await analyse([...selected])) setSelected(new Set())
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setStarting(false)
    }
  }

  if (pages === null) {
    return loadError ? (
      <p role="alert" className="text-[13px] text-red-700 dark:text-red-400">
        Laden mislukt: {loadError}
      </p>
    ) : (
      <p className="text-[13px] text-muted-foreground">Pagina&apos;s laden…</p>
    )
  }

  return (
    <div className="space-y-4">
      <p className="text-[13px] text-muted-foreground">
        De regelcontrole heeft alle {formatCount(pages.length)} pagina&apos;s bekeken. Vink pagina&apos;s aan om ze
        door de AI-agents te laten beoordelen (maximaal {maxPages} per keer). Klik een pagina voor de bevindingen en de
        voorstellen.
      </p>

      <div className="flex flex-wrap items-center gap-2">
        <div role="group" aria-label="Filter" className={SEGMENTED.container}>
          {PAGE_FILTERS.map((f) => (
            <button
              key={f.key}
              type="button"
              aria-pressed={filter === f.key}
              onClick={() => {
                setFilter(f.key)
                setLimit(PAGE_LIMIT)
              }}
              className={cn(SEGMENTED.item, filter === f.key ? SEGMENTED.active : SEGMENTED.inactive)}
            >
              {f.label}
              <span className="ml-1.5 text-xs font-normal tabular-nums opacity-80">{formatCount(counts[f.key])}</span>
            </button>
          ))}
        </div>
        <FilterSelect
          label="Paginatype"
          value={pageType}
          options={[
            { value: "", label: "alle" },
            ...types.map((t) => ({ value: t, label: PAGE_TYPE_LABELS[t] ?? t })),
          ]}
          onChange={(value) => {
            setPageType(value)
            setLimit(PAGE_LIMIT)
          }}
        />
        {itemFilter && (
          <span className="inline-flex h-9 max-w-full items-center gap-1.5 rounded-lg border bg-card pr-1.5 pl-3 text-[13px]">
            <span className="text-muted-foreground">Punt:</span>
            <span className="truncate font-medium">
              {itemInfo?.code ? `${itemInfo.code} ` : ""}
              {itemInfo?.label ?? itemFilter}
            </span>
            <button
              type="button"
              onClick={() => setItemFilter(null)}
              aria-label="Punt-filter wissen"
              title="Punt-filter wissen"
              className="rounded-sm p-0.5 text-muted-foreground hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
            >
              <X className="size-4" aria-hidden="true" />
            </button>
          </span>
        )}
        <div className="relative min-w-48 flex-1">
          <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
          <Input
            type="search"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value)
              setLimit(PAGE_LIMIT)
            }}
            placeholder="Zoek op URL of titel"
            aria-label="Zoek op URL of titel"
            className="h-9 bg-card pl-9 text-[13px]"
          />
        </div>
      </div>

      {selected.size > 0 && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl bg-foreground px-4 py-3 text-[13px] text-background">
          <span className="font-semibold">{plural(selected.size, "pagina", "pagina's")} geselecteerd</span>
          <span className={cn("opacity-70", tooMany && "font-medium opacity-100")}>
            {tooMany
              ? `Maximaal ${maxPages} per analyse: haal er ${-remaining} weg`
              : analysing
                ? "Er loopt al een scan of analyse; wacht tot die klaar is"
                : `nog ${remaining} te kiezen in deze analyse`}
          </span>
          <div className="ml-auto flex items-center gap-3">
            <button
              type="button"
              onClick={() => setSelected(new Set())}
              className="rounded-sm font-medium hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
            >
              Selectie wissen
            </button>
            <Button
              variant="outline"
              className="border-transparent bg-background text-foreground hover:bg-background/90"
              disabled={analysing || starting || tooMany}
              onClick={() => void startSelected()}
            >
              {starting && <Loader2 className="animate-spin" aria-hidden="true" />}
              Analyseer met AI ({selected.size})
            </Button>
          </div>
        </div>
      )}
      {error && (
        <p role="alert" className="text-[13px] text-red-700 dark:text-red-400">
          {error}
        </p>
      )}

      <div className="overflow-hidden rounded-xl border bg-card">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[880px] text-[13px]">
            <thead className="bg-muted/40">
              <tr>
                <th scope="col" className={cn(th, "w-10")}>
                  <input
                    type="checkbox"
                    className="size-4 cursor-pointer align-middle accent-foreground disabled:cursor-not-allowed"
                    checked={allShownSelected}
                    disabled={selectable.length === 0}
                    onChange={toggleShown}
                    aria-label="Pagina's in beeld kiezen voor de AI-analyse"
                  />
                </th>
                <th scope="col" className={th}>Pagina</th>
                <th scope="col" className={th}>Type</th>
                <th scope="col" className={th} title="Fouten en waarschuwingen uit de regelcontrole">Verbeterpunten</th>
                <th scope="col" className={th}>AI-analyse</th>
                <th scope="col" className={th}>Voorstellen</th>
                <th scope="col" className={cn(th, "w-8")}>
                  <span className="sr-only">Openen</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {shown.map((page) => {
                const open = () => setOpenId(page.id)
                const chosen = selected.has(page.id)
                const busy = isAnalysisBusy(page)
                return (
                  <tr
                    key={page.id}
                    tabIndex={0}
                    onClick={open}
                    onKeyDown={rowKeyDown(open)}
                    className={cn(rowClass, (chosen || openId === page.id) && "bg-muted/50")}
                  >
                    {/* Klikken in deze cel opent het paneel niet. */}
                    <td className={cn(td, "w-10")} onClick={(e) => e.stopPropagation()}>
                      <input
                        type="checkbox"
                        className="size-4 cursor-pointer align-middle accent-foreground disabled:cursor-not-allowed"
                        checked={chosen}
                        disabled={busy}
                        title={busy ? "Deze pagina wordt al geanalyseerd." : undefined}
                        onChange={() => toggle(page.id)}
                        aria-label={`Kies ${page.path} voor de AI-analyse`}
                      />
                    </td>
                    <td className={cn(td, "max-w-[360px]")}>
                      <p className="truncate font-medium" title={page.url}>
                        {page.path}
                      </p>
                      <p className="truncate text-xs text-muted-foreground" title={page.title ?? undefined}>
                        {page.title || "Geen meta titel"}
                      </p>
                    </td>
                    <td className={cn(td, "whitespace-nowrap")}>{PAGE_TYPE_LABELS[page.page_type ?? "overig"] ?? page.page_type}</td>
                    <td className={cn(td, "tabular-nums")}>
                      {page.problem_count > 0 ? (
                        <span className="inline-flex items-center gap-2">
                          <Dot tone={pageTone(page)} />
                          {page.problem_count}
                        </span>
                      ) : (
                        <span className="text-muted-foreground">—</span>
                      )}
                    </td>
                    <td className={cn(td, "whitespace-nowrap")}>
                      <AnalysisCell page={page} />
                    </td>
                    <td className={td}>
                      <SuggestionsCell page={page} />
                    </td>
                    <td className={cn(td, "w-8 text-muted-foreground")}>
                      <ChevronRight className="size-4" aria-hidden="true" />
                    </td>
                  </tr>
                )
              })}
              {shown.length === 0 && (
                <tr className="border-t">
                  <td colSpan={7} className="px-4 py-10 text-center text-[13px] text-muted-foreground">
                    <p>Geen pagina&apos;s voor deze keuze.</p>
                    {hasNarrowing && (
                      <Button variant="outline" size="sm" className="mt-3" onClick={clearNarrowing}>
                        Zoeken en filters wissen
                      </Button>
                    )}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        {visible.length > 0 && (
          <div className="flex flex-wrap items-center justify-between gap-3 border-t px-4 py-3 text-[13px] text-muted-foreground">
            <span className="tabular-nums">
              {formatCount(shown.length)} van {plural(visible.length, "pagina", "pagina's")}
            </span>
            {visible.length > shown.length && (
              <button
                type="button"
                onClick={() => setLimit((n) => n + PAGE_LIMIT)}
                className="rounded-sm font-medium text-foreground hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
              >
                Meer tonen
              </button>
            )}
          </div>
        )}
      </div>

      <ContentPageSheet
        scanId={scanId}
        customerId={customerId}
        page={openPage}
        items={items}
        focusItem={itemFilter}
        analysing={analysing}
        onClose={() => setOpenId(null)}
        onAnalyse={async (page) => {
          await analyse([page.id])
        }}
        onChanged={onChanged}
      />
    </div>
  )
}
