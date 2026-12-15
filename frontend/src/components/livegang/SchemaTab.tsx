"use client"

import { MoreHorizontal, Search } from "lucide-react"
import { useMemo, useState } from "react"

import { Button } from "@/components/ui/button"
import { SchemaBulkDialog } from "@/components/livegang/SchemaBulkDialog"
import { SchemaTypePicker } from "@/components/livegang/SchemaTypePicker"
import {
  expectedTypes,
  hasExpectation,
  hasSchema,
  isMissingSchema,
  presentTypes,
  SCHEMA_STAND_LABELS,
  schemaColumns,
  schemaMatrix,
  schemaStand,
  schemaTypeLabel,
  targetTypesOf,
  typesToMake,
} from "@/components/livegang/scan/geo-schema-logic"
import { SchemaPageSheet } from "@/components/livegang/scan/SchemaPageSheet"
import { Card, CardHeader, FilterSelect } from "@/components/livegang/scan/ui"
import {
  apiFetch,
  formatCount,
  PAGE_TYPE_LABELS,
  setSchemaTargetTypes,
  type LaunchScanPage,
  type SchemaMarkupResponse,
} from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

const SOURCE_LABELS: Record<string, string> = { rule: "regel", ai: "AI", manual: "handmatig" }

/** Maximaal aantal pagina's per bulkronde (grens van het overzicht in de backend). */
const MAX_BULK = 200
/** Zoveel rijen tegelijk in de lijst; "Meer tonen" laat de volgende zien. */
const PAGE_SIZE = 50

const th = "px-3 py-2.5 text-left text-xs font-normal whitespace-nowrap text-muted-foreground first:pl-5 last:pr-5"
const td = "border-t px-3 py-3 align-middle text-[13px] first:pl-5 last:pr-5"

/** Schemafilter: ontbrekend (standaard), alles, of één ontbrekend type ("missing:Service"). */
type SchemaFilter = "missing" | "all" | `missing:${string}`

/** Filter waarmee de tab opent (vanuit het Overzicht); met `url` opent ook het paneel van die pagina (vanuit Aanpassingen). */
export type SchemaTabFocus = { pageType: string | null; schemaType: string | null; url?: string | null }

/** Vergelijkingssleutel voor URL's: zonder hash, slash aan het eind en hoofdletters. */
function urlKey(url: string) {
  return url.trim().replace(/#.*$/, "").replace(/\/+$/, "").toLowerCase()
}

export type SchemaTabProps = {
  geoScanId: string
  sourceScanId: string
  /** Pagina's van de nulmeting (de werkruimte laadt ze, ook voor het Overzicht); null = laden. */
  pages: LaunchScanPage[] | null
  /** Totaal aantal pagina's in de nulmeting (de lijst heeft er hooguit 500). */
  total: number
  loadError: string | null
  /** Pagina's bijwerken zonder te herladen. */
  updatePages: (update: (pages: LaunchScanPage[]) => LaunchScanPage[]) => void
  /** Na een gewijzigd paginatype: de checklist wordt herberekend. */
  onChanged: () => Promise<unknown>
  focus?: SchemaTabFocus | null
}

function matchesSchemaFilter(page: LaunchScanPage, filter: SchemaFilter): boolean {
  if (filter === "all") return true
  if (filter === "missing") return isMissingSchema(page)
  const type = filter.slice("missing:".length)
  return hasExpectation(page) && expectedTypes(page).includes(type) && !hasSchema(page, type)
}

/** Tab Schema van fase 2: matrix per paginatype, filters, bulkbalk na aanvinken en een paneel per pagina. */
export function SchemaTab({
  geoScanId,
  sourceScanId,
  pages,
  total,
  loadError,
  updatePages,
  onChanged,
  focus,
}: SchemaTabProps) {
  const [typeFilter, setTypeFilter] = useState(focus?.pageType ?? "")
  const [schemaFilter, setSchemaFilter] = useState<SchemaFilter>(
    focus?.schemaType ? `missing:${focus.schemaType}` : focus?.url ? "all" : "missing"
  )
  const [search, setSearch] = useState("")
  const [limit, setLimit] = useState(PAGE_SIZE)
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState<string | null>(null)
  const [openId, setOpenId] = useState<string | null>(null)
  const [selected, setSelected] = useState<Set<string>>(() => new Set())
  const [selectionNotice, setSelectionNotice] = useState<string | null>(null)
  const [bulkPages, setBulkPages] = useState<LaunchScanPage[] | null>(null)
  const [targetSaved, setTargetSaved] = useState<string | null>(null)

  const list = useMemo(() => pages ?? [], [pages])
  const matrix = useMemo(() => schemaMatrix(list), [list])
  const columns = useMemo(() => schemaColumns(matrix), [matrix])

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase()
    return list.filter(
      (p) =>
        (!typeFilter || (p.page_type ?? "overig") === typeFilter) &&
        matchesSchemaFilter(p, schemaFilter) &&
        (!q || p.url.toLowerCase().includes(q) || (p.title ?? "").toLowerCase().includes(q))
    )
  }, [list, typeFilter, schemaFilter, search])

  const shown = visible.slice(0, limit)
  const rest = visible.length - shown.length

  // Alleen indexeerbare pagina's zijn selecteerbaar voor schema in bulk.
  const visibleSelectable = useMemo(() => visible.filter((p) => p.indexable), [visible])
  const visibleSelectedCount = visibleSelectable.filter((p) => selected.has(p.id)).length
  const allVisibleSelected = visibleSelectable.length > 0 && visibleSelectedCount === visibleSelectable.length

  const selectedPages = useMemo(() => list.filter((p) => p.indexable && selected.has(p.id)), [list, selected])
  // Gezamenlijke keuze van de selectie; undefined = verschillende keuzes.
  const selectionTargets = useMemo(() => {
    const keys = new Set(selectedPages.map((p) => JSON.stringify(targetTypesOf(p))))
    return keys.size === 1 ? (targetTypesOf(selectedPages[0]) ?? null) : undefined
  }, [selectedPages])

  // Paneel van de pagina uit `focus.url` openen zodra de pagina's er zijn (één keer).
  const [pendingUrl, setPendingUrl] = useState(focus?.url ?? null)
  if (pendingUrl && pages) {
    const key = urlKey(pendingUrl)
    const match = pages.find((p) => urlKey(p.url) === key)
    setPendingUrl(null)
    if (match) setOpenId(match.id)
  }

  const openPage = openId ? (list.find((p) => p.id === openId) ?? null) : null

  function filterOn(pageType: string, filter: SchemaFilter) {
    setTypeFilter(pageType)
    setSchemaFilter(filter)
    setLimit(PAGE_SIZE)
  }

  function addToSelection(ids: string[]) {
    const next = new Set(selected)
    let skipped = 0
    for (const id of ids) {
      if (next.has(id)) continue
      if (next.size >= MAX_BULK) skipped++
      else next.add(id)
    }
    setSelected(next)
    setSelectionNotice(
      skipped
        ? `Je kunt maximaal ${MAX_BULK} pagina's tegelijk selecteren; ${skipped} pagina's zijn niet toegevoegd. Doe de rest in een volgende ronde.`
        : null
    )
  }

  function toggleSelected(id: string) {
    if (selected.has(id)) {
      const next = new Set(selected)
      next.delete(id)
      setSelected(next)
      setSelectionNotice(null)
    } else {
      addToSelection([id])
    }
  }

  function toggleVisibleSelected() {
    if (allVisibleSelected) {
      const next = new Set(selected)
      for (const p of visibleSelectable) next.delete(p.id)
      setSelected(next)
      setSelectionNotice(null)
    } else {
      addToSelection(visibleSelectable.map((p) => p.id))
    }
  }

  function clearSelection() {
    setSelected(new Set())
    setSelectionNotice(null)
    setTargetSaved(null)
  }

  // Na elk antwoord met een voorstel (bulkscherm of paneel) voorstel, beoordeling en plaatsing in de rij bijwerken.
  function applyResult(pageId: string, result: SchemaMarkupResponse) {
    const review = result.review_status === "approved" || result.review_status === "rejected" ? result.review_status : null
    updatePages((current) =>
      current.map((p) =>
        p.id === pageId
          ? {
              ...p,
              schema_suggestion_at: result.nothing_missing ? p.schema_suggestion_at : result.generated_at,
              schema_placed_at: result.placement?.placed_at ?? null,
              schema_review_status: result.nothing_missing ? null : review,
            }
          : p
      )
    )
  }

  /** Zet de eigen schema-types (null = automatisch) voor één of meer pagina's en werkt de rijen bij. Gooit bij een fout. */
  async function applyTargetTypes(pageIds: string[], types: string[] | null) {
    const data = await setSchemaTargetTypes(sourceScanId, pageIds, types)
    const byId = new Map<string, string[] | null>(pageIds.map((id) => [id, types]))
    for (const p of data?.pages ?? []) byId.set(p.page_id, p.schema_target_types)
    updatePages((current) =>
      current.map((p) => (byId.has(p.id) ? { ...p, schema_target_types: byId.get(p.id) ?? null } : p))
    )
    return data?.updated ?? pageIds.length
  }

  async function changeType(page: LaunchScanPage, pageType: string) {
    setSaving(page.id)
    setError(null)
    try {
      await apiFetch(`/scans/${geoScanId}/pages/${page.id}/page-type`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ page_type: pageType }),
      })
      updatePages((current) =>
        current.map((p) => (p.id === page.id ? { ...p, page_type: pageType, page_type_source: "manual" } : p))
      )
      await onChanged()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setSaving(null)
    }
  }

  function openBulk() {
    if (selectedPages.length) setBulkPages(selectedPages)
  }

  if (loadError && !pages) {
    return <p className="text-[13px] text-red-700 dark:text-red-400">Pagina&apos;s laden mislukt: {loadError}</p>
  }
  if (!pages) return <p className="text-[13px] text-muted-foreground">Pagina&apos;s laden…</p>

  const schemaOptions: { value: SchemaFilter; label: string }[] = [
    { value: "missing", label: "ontbreekt" },
    { value: "all", label: "alles" },
  ]
  if (schemaFilter.startsWith("missing:")) {
    schemaOptions.push({ value: schemaFilter, label: `${schemaTypeLabel(schemaFilter.slice(8))} ontbreekt` })
  }

  return (
    <div className="space-y-4">
      <Card flush>
        <CardHeader
          title="Verwacht schema per paginatype"
          description="Per paginatype: hoeveel pagina's het verwachte schema hebben. Klik op een getal om de lijst hieronder te filteren. Een streep betekent: niet verwacht voor dit type."
        />
        {matrix.length === 0 ? (
          <p className="px-5 py-4 text-[13px] text-muted-foreground">Geen indexeerbare pagina&apos;s met een paginatype.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead className="bg-[#f9fafb] dark:bg-muted/40">
                <tr>
                  <th scope="col" className={th}>Paginatype</th>
                  <th scope="col" className={th}>Pagina&apos;s</th>
                  {columns.map((c) => (
                    <th key={c} scope="col" className={th}>
                      {schemaTypeLabel(c)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {matrix.map((row) => (
                  <tr key={row.type}>
                    <td className={cn(td, "font-medium whitespace-nowrap")}>{row.label}</td>
                    <td className={cn(td, "tabular-nums")}>
                      <button
                        type="button"
                        onClick={() => filterOn(row.type, "all")}
                        className="rounded-sm hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
                        aria-label={`Alle ${row.pages.length} pagina's van type ${row.label} tonen`}
                      >
                        {formatCount(row.pages.length)}
                      </button>
                    </td>
                    {columns.map((c) => {
                      if (!expectedTypesForType(row.type).includes(c)) {
                        return (
                          <td key={c} className={cn(td, "text-muted-foreground/60")}>
                            –
                          </td>
                        )
                      }
                      const have = row.pages.filter((p) => hasSchema(p, c)).length
                      const all = have === row.pages.length
                      return (
                        <td key={c} className={cn(td, "whitespace-nowrap tabular-nums")}>
                          <button
                            type="button"
                            onClick={() => filterOn(row.type, all ? "all" : `missing:${c}`)}
                            className={cn(
                              "rounded-sm hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
                              have === 0 ? "text-red-700 dark:text-red-400" : !all && "font-semibold"
                            )}
                            title={all ? "Alle pagina's hebben dit type" : `Toon de pagina's zonder ${schemaTypeLabel(c)}`}
                          >
                            {formatCount(have)} van {formatCount(row.pages.length)}
                          </button>
                        </td>
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <div className="flex flex-wrap items-center gap-3">
        <label className="relative min-w-56 flex-1">
          <span className="sr-only">Zoek op URL of title</span>
          <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
          <input
            value={search}
            onChange={(e) => {
              setSearch(e.target.value)
              setLimit(PAGE_SIZE)
            }}
            placeholder="Zoek op URL of title"
            className="h-9 w-full rounded-lg border bg-card pr-3 pl-9 text-[13px] outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50"
          />
        </label>
        <FilterSelect
          label="Paginatype"
          value={typeFilter}
          options={[{ value: "", label: "alle" }, ...Object.entries(PAGE_TYPE_LABELS).map(([value, label]) => ({ value, label }))]}
          onChange={(value) => filterOn(value, schemaFilter)}
        />
        <FilterSelect
          label="Schema"
          value={schemaFilter}
          options={schemaOptions}
          onChange={(value) => filterOn(typeFilter, value)}
        />
        <span className="text-[13px] text-muted-foreground tabular-nums">
          {formatCount(visible.length)} {visible.length === 1 ? "pagina" : "pagina's"}
          {total > list.length ? ` (van de eerste ${formatCount(list.length)} van ${formatCount(total)})` : ""}
        </span>
      </div>

      {error && <p role="alert" className="text-[13px] text-red-700 dark:text-red-400">{error}</p>}

      {selected.size > 0 && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border bg-[#f9fafb] px-4 py-2.5 text-[13px] dark:bg-muted/40">
          <span className="font-semibold">
            {selected.size === 1 ? "1 pagina geselecteerd" : `${formatCount(selected.size)} pagina's geselecteerd`}
          </span>
          <button type="button" onClick={clearSelection} className="text-muted-foreground underline underline-offset-2 hover:text-foreground">
            Selectie wissen
          </button>
          {targetSaved && <span className="text-xs text-muted-foreground">{targetSaved}</span>}
          <span className="ml-auto" />
          <SchemaTypePicker
            value={selectionTargets}
            heading={`Schema-types voor ${selectedPages.length} pagina's`}
            onApply={async (types) => {
              const updated = await applyTargetTypes(
                selectedPages.map((p) => p.id),
                types
              )
              setTargetSaved(
                types ? `Schema-types ingesteld voor ${updated} pagina's.` : `${updated} pagina's staan weer op automatisch.`
              )
            }}
            autoHint="Automatisch volgen de types uit het paginatype van elke pagina (kolom Te maken)."
            note={
              selectionTargets === undefined
                ? "De geselecteerde pagina's hebben nu verschillende keuzes; Toepassen zet deze keuze voor allemaal."
                : "Bestaande voorstellen blijven staan; genereer daarna opnieuw voor de nieuwe types."
            }
            trigger={<Button variant="outline">Schema-types kiezen</Button>}
          />
          <Button onClick={openBulk}>Schema genereren</Button>
        </div>
      )}
      {selectionNotice && <p className="text-[13px] text-amber-800 dark:text-amber-300">{selectionNotice}</p>}

      <Card flush>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[52rem]">
            <thead>
              <tr>
                <th scope="col" className={cn(th, "w-10")}>
                  <input
                    type="checkbox"
                    checked={allVisibleSelected}
                    ref={(el) => {
                      if (el) el.indeterminate = visibleSelectedCount > 0 && !allVisibleSelected
                    }}
                    disabled={visibleSelectable.length === 0}
                    onChange={toggleVisibleSelected}
                    aria-label="Selecteer alle getoonde indexeerbare pagina's"
                    title="Selecteer alle getoonde indexeerbare pagina's"
                    className="size-4 align-middle accent-foreground"
                  />
                </th>
                <th scope="col" className={th}>Pagina</th>
                <th scope="col" className={th}>Type</th>
                <th scope="col" className={th}>Aanwezig</th>
                <th scope="col" className={th}>Te maken</th>
                <th scope="col" className={th}>Stand</th>
                <th scope="col" className={cn(th, "w-10")}>
                  <span className="sr-only">Schema-types</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {shown.length === 0 && (
                <tr>
                  <td colSpan={7} className={cn(td, "text-muted-foreground")}>
                    {schemaFilter === "all" && !typeFilter && !search
                      ? "Geen pagina's."
                      : "Geen pagina's met dit filter."}
                  </td>
                </tr>
              )}
              {shown.map((page) => {
                const present = presentTypes(page)
                const make = typesToMake(page)
                const stand = schemaStand(page)
                const isSelected = selected.has(page.id)
                return (
                  <tr
                    key={page.id}
                    onClick={() => setOpenId(page.id)}
                    className={cn(
                      "cursor-pointer hover:bg-muted/40",
                      isSelected && "bg-muted/40",
                      openId === page.id && "bg-muted/60",
                      !page.indexable && "text-muted-foreground"
                    )}
                  >
                    <td className={td} onClick={(e) => e.stopPropagation()}>
                      {page.indexable && (
                        <input
                          type="checkbox"
                          checked={isSelected}
                          onChange={() => toggleSelected(page.id)}
                          aria-label={`Selecteer ${page.path}`}
                          className="size-4 align-middle accent-foreground"
                        />
                      )}
                    </td>
                    <td className={cn(td, "max-w-72")}>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation()
                          setOpenId(page.id)
                        }}
                        className="block max-w-full truncate rounded-sm text-left font-medium focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
                        title={page.url}
                      >
                        {page.path}
                      </button>
                      {page.title && <p className="truncate text-xs text-muted-foreground">{page.title}</p>}
                      {!page.indexable && <p className="text-xs text-muted-foreground">niet indexeerbaar</p>}
                    </td>
                    <td className={cn(td, "whitespace-nowrap")}>
                      {PAGE_TYPE_LABELS[page.page_type ?? "overig"] ?? page.page_type}
                      {page.page_type_source && (
                        <p className="text-xs text-muted-foreground">
                          {page.page_type_source === "manual" ? "handmatig" : `via ${SOURCE_LABELS[page.page_type_source]}`}
                        </p>
                      )}
                    </td>
                    <td className={cn(td, "max-w-56")}>
                      {present.length > 0 ? (
                        <span className="line-clamp-2">{present.slice(0, 6).join(", ")}</span>
                      ) : (
                        <span className="text-muted-foreground">Geen schema</span>
                      )}
                    </td>
                    <td className={cn(td, "max-w-56")}>
                      {page.indexable && make.types.length > 0 ? (
                        <>
                          <span className="line-clamp-2 font-medium">{make.types.join(", ")}</span>
                          {make.own && <p className="text-xs text-muted-foreground">eigen keuze</p>}
                        </>
                      ) : (
                        <span className="text-muted-foreground">–</span>
                      )}
                    </td>
                    <td className={cn(td, "max-w-40", stand === "rejected" ? "text-red-700 dark:text-red-400" : "text-muted-foreground")}>
                      {SCHEMA_STAND_LABELS[stand]}
                    </td>
                    <td className={cn(td, "text-right")} onClick={(e) => e.stopPropagation()}>
                      {page.indexable && (
                        <SchemaTypePicker
                          value={targetTypesOf(page)}
                          heading="Schema-types voor deze pagina"
                          onApply={async (types) => {
                            await applyTargetTypes([page.id], types)
                          }}
                          autoHint={
                            <>
                              Automatisch voor {PAGE_TYPE_LABELS[page.page_type ?? "overig"] ?? page.page_type}:{" "}
                              {expectedTypes(page).map(schemaTypeLabel).join(", ") || "geen vaste types"}.
                            </>
                          }
                          note={
                            page.schema_suggestion_at
                              ? "Het bestaande voorstel blijft staan; genereer daarna opnieuw voor de nieuwe types."
                              : undefined
                          }
                          trigger={
                            <Button
                              variant="ghost"
                              size="icon"
                              className="size-8"
                              aria-label={`Schema-types voor ${page.path} kiezen`}
                              title="Schema-types kiezen"
                            >
                              <MoreHorizontal aria-hidden="true" />
                            </Button>
                          }
                        />
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3 border-t px-5 py-3 text-[13px] text-muted-foreground">
          <span>
            {rest > 0 ? `Nog ${formatCount(rest)} ${rest === 1 ? "pagina" : "pagina's"}. ` : ""}Klik op een pagina om het
            schema te bekijken, te maken of goed te keuren.
          </span>
          {rest > 0 && (
            <button
              type="button"
              onClick={() => setLimit((n) => n + PAGE_SIZE)}
              className="font-medium text-foreground hover:underline"
            >
              Meer tonen
            </button>
          )}
        </div>
      </Card>

      {openPage && (
        <SchemaPageSheet
          key={openPage.id}
          scanId={sourceScanId}
          page={openPage}
          onClose={() => setOpenId(null)}
          onResult={applyResult}
          onChangePageType={changeType}
          onApplyTargetTypes={applyTargetTypes}
          savingType={saving === openPage.id}
        />
      )}
      {bulkPages && (
        <SchemaBulkDialog scanId={sourceScanId} pages={bulkPages} onClose={() => setBulkPages(null)} onResult={applyResult} />
      )}
    </div>
  )
}

/** Verwachte types van een paginatype (sleutel). */
function expectedTypesForType(pageType: string): string[] {
  return expectedTypes({ page_type: pageType })
}
