"use client"

import { ChevronDown, ChevronLeft, ChevronRight, ExternalLink } from "lucide-react"
import { useEffect, useState } from "react"

import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { Card, CardHeader, Dot, FilterSelect, Tile, type DotTone } from "@/components/livegang/scan/ui"
import {
  apiFetch,
  formatCount,
  formatDateTime,
  type ScanChangedPage,
  type ScanChangeFilter,
  type ScanChanges,
  type ScanChangeValue,
  type ScanPageChange,
  type ScanSiteChange,
} from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

const PAGE_SIZE = 50

const KIND_LABELS: Record<ScanChangedPage["kind"], { label: string; tone: DotTone; hint?: string }> = {
  changed: { label: "Gewijzigd", tone: "blue" },
  new: { label: "Nieuw", tone: "green", hint: "Staat alleen in deze nulmeting." },
  removed: { label: "Verdwenen", tone: "amber", hint: "Stond alleen in de vorige nulmeting." },
}

/** Soort wijziging als stip + woord. */
function KindLabel({ tone, label }: { tone: DotTone; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-xs whitespace-nowrap text-muted-foreground">
      <Dot tone={tone} />
      {label}
    </span>
  )
}

/** Velden met lange tekst: oud en nieuw onder elkaar in plaats van naast elkaar. */
const STACKED_FIELDS = new Set<string>(["title", "meta_description", "h1"])
/** Ook andere tekst (bijv. een lange canonical) gaat onder elkaar vanaf deze lengte. */
const LONG_VALUE = 60

/** Code vóór een label, bijv. "O1.10 Title gewijzigd" (zoals in Actiepunten). */
function CodeLabel({ code, label }: { code: string | null | undefined; label: string }) {
  return (
    <>
      {code && <span className="mr-1.5 tabular-nums text-muted-foreground">{code}</span>}
      {label}
    </>
  )
}

/** Pijl tussen oud en nieuw; schermlezers horen "wordt". */
function Arrow() {
  return (
    <>
      <span aria-hidden="true" className="mx-1.5 text-muted-foreground">→</span>
      <span className="sr-only"> wordt </span>
    </>
  )
}

function isEmpty(value: ScanChangeValue | undefined): boolean {
  return value === null || value === undefined || (typeof value === "string" && value.trim() === "")
}

function EmptyValue({ field }: { field: string }) {
  return (
    <span className="italic text-muted-foreground">{field === "redirect_target" ? "(geen redirect)" : "(leeg)"}</span>
  )
}

function PlainValue({ field, value }: { field: string; value: ScanChangeValue }) {
  if (isEmpty(value)) return <EmptyValue field={field} />
  if (typeof value === "boolean") return <>{value ? "Ja" : "Nee"}</>
  if (typeof value === "number") return <>{formatCount(value)}</>
  return <>{String(value)}</>
}

function indexableText(value: ScanChangeValue, reason: string | null | undefined): string {
  if (value === true) return "Indexeerbaar"
  if (value === false) return reason ? `Niet indexeerbaar (${reason})` : "Niet indexeerbaar"
  return "Onbekend"
}

function wordCount(value: ScanChangeValue): string {
  return typeof value === "number" ? formatCount(value) : "—"
}

/** Procentuele verandering van het woordaantal, bijv. "−50%"; null als de oude waarde 0 of onbekend is. */
function wordCountPercent(old: ScanChangeValue, next: ScanChangeValue): string | null {
  if (typeof old !== "number" || typeof next !== "number" || old <= 0) return null
  const pct = Math.round(((next - old) / old) * 100)
  return `${pct > 0 ? "+" : pct < 0 ? "−" : ""}${Math.abs(pct)}%`
}

function ChangeValue({ change }: { change: ScanPageChange }) {
  if (change.field === "indexable") {
    // De reden hoort bij de kant die niet indexeerbaar is.
    return (
      <span>
        {indexableText(change.old, change.old === false ? change.reason : null)}
        <Arrow />
        {indexableText(change.new, change.new === false ? change.reason : null)}
      </span>
    )
  }

  if (change.field === "word_count") {
    const pct = wordCountPercent(change.old, change.new)
    return (
      <span className="tabular-nums">
        {wordCount(change.old)}
        <Arrow />
        {wordCount(change.new)} woorden{pct && ` (${pct})`}
      </span>
    )
  }

  const long =
    STACKED_FIELDS.has(change.field) ||
    [change.old, change.new].some((v) => typeof v === "string" && v.length > LONG_VALUE)
  if (long) {
    return (
      <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-3 gap-y-0.5">
        <dt className="text-xs leading-5 text-muted-foreground">Oud</dt>
        <dd className="break-words text-muted-foreground">
          <PlainValue field={change.field} value={change.old} />
        </dd>
        <dt className="text-xs leading-5 text-muted-foreground">Nieuw</dt>
        <dd className="break-words">
          <PlainValue field={change.field} value={change.new} />
        </dd>
      </dl>
    )
  }

  return (
    <span className="break-words">
      <span className="text-muted-foreground">
        <PlainValue field={change.field} value={change.old} />
      </span>
      <Arrow />
      <PlainValue field={change.field} value={change.new} />
    </span>
  )
}

function PageChanges({ page }: { page: ScanChangedPage }) {
  const kind = KIND_LABELS[page.kind]
  return (
    <li className="space-y-2 px-5 py-3 text-[13px]">
      <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
        <a
          href={page.url}
          target="_blank"
          rel="noopener noreferrer"
          title={page.url}
          className="inline-flex min-w-0 items-center gap-1 font-medium hover:text-primary hover:underline"
        >
          <span className="truncate">{page.path || page.url}</span>
          <ExternalLink className="size-3 shrink-0" aria-hidden="true" />
        </a>
        <KindLabel tone={kind.tone} label={kind.label} />
        {kind.hint && <span className="text-xs text-muted-foreground">{kind.hint}</span>}
      </div>
      {page.changes.length > 0 && (
        <ul className="space-y-2">
          {page.changes.map((change, index) => (
            <li key={`${change.field}-${index}`} className="grid gap-x-4 gap-y-1 sm:grid-cols-[16rem_minmax(0,1fr)]">
              <span className="font-medium">
                <CodeLabel code={change.code} label={change.label} />
              </span>
              <div className="min-w-0">
                <ChangeValue change={change} />
              </div>
            </li>
          ))}
        </ul>
      )}
    </li>
  )
}

function RobotsDiff({ added, removed }: { added: string[]; removed: string[] }) {
  if (added.length === 0 && removed.length === 0) {
    return <p className="text-xs text-muted-foreground">Geen regels toegevoegd of verwijderd.</p>
  }
  return (
    <ul
      aria-label="Gewijzigde regels in robots.txt"
      className="overflow-x-auto rounded-lg border bg-[#f9fafb] p-2 font-mono text-xs dark:bg-muted/50"
    >
      {removed.map((line, i) => (
        <li key={`r${i}`} className="whitespace-pre rounded px-1.5 text-red-700 dark:text-red-400">
          <span aria-hidden="true">- </span>
          <span className="sr-only">Verwijderd: </span>
          {line}
        </li>
      ))}
      {added.map((line, i) => (
        <li key={`a${i}`} className="whitespace-pre rounded px-1.5 text-green-700 dark:text-green-400">
          <span aria-hidden="true">+ </span>
          <span className="sr-only">Toegevoegd: </span>
          {line}
        </li>
      ))}
    </ul>
  )
}

function SitemapCount({ item }: { item: ScanSiteChange }) {
  const old = item.old ?? null
  const next = item.new ?? null
  if (!item.changed) return <p className="tabular-nums">{formatCount(next)} URL&apos;s</p>
  const diff = item.diff ?? (old !== null && next !== null ? next - old : null)
  return (
    <p className="tabular-nums">
      {formatCount(old)}
      <Arrow />
      {formatCount(next)} URL&apos;s
      {diff !== null && diff !== 0 && ` (${diff > 0 ? "+" : "−"}${formatCount(Math.abs(diff))})`}
    </p>
  )
}

function robotsSummary(added: number, removed: number): string {
  const parts: string[] = []
  if (added) parts.push(`${added} ${added === 1 ? "regel" : "regels"} toegevoegd`)
  if (removed) parts.push(`${removed} ${removed === 1 ? "regel" : "regels"} verwijderd`)
  return parts.length ? `${parts.join(", ")}.` : "Geen regels toegevoegd of verwijderd."
}

function SiteChangeRow({ item }: { item: ScanSiteChange }) {
  const added = item.added ?? []
  const removed = item.removed ?? []
  const status = (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap text-muted-foreground sm:justify-end">
      <Dot tone={item.changed ? "blue" : "muted"} />
      {item.changed ? "Gewijzigd" : "Ongewijzigd"}
    </span>
  )
  const label = (
    <>
      <span className="text-muted-foreground tabular-nums">{item.code ?? ""}</span>
      <span className="font-medium">{item.label}</span>
    </>
  )
  const grid = "grid gap-x-4 gap-y-1 px-5 py-3 text-[13px] sm:grid-cols-[3.5rem_minmax(0,14rem)_minmax(0,1fr)_auto] sm:items-baseline"

  if (item.field === "robots_txt" && item.changed) {
    return (
      <li>
        <Collapsible className="group/robots">
          <div className={grid}>
            {label}
            <span className="flex flex-wrap items-baseline gap-x-3">
              <span>{robotsSummary(added.length, removed.length)}</span>
              {(added.length > 0 || removed.length > 0) && (
                <CollapsibleTrigger className="inline-flex items-center gap-1 font-medium underline underline-offset-2 hover:text-primary focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none">
                  Verschil bekijken
                  <ChevronDown
                    className="size-3.5 transition-transform group-data-[state=open]/robots:rotate-180"
                    aria-hidden="true"
                  />
                </CollapsibleTrigger>
              )}
            </span>
            {status}
          </div>
          <CollapsibleContent className="px-5 pb-3">
            <RobotsDiff added={added} removed={removed} />
          </CollapsibleContent>
        </Collapsible>
      </li>
    )
  }

  return (
    <li className={grid}>
      {label}
      <span className="min-w-0">{item.field === "sitemap_urls" ? <SitemapCount item={item} /> : null}</span>
      {status}
    </li>
  )
}

type FilterValue = ScanChangeFilter | "all"

/**
 * Tabblad Wijzigingen: wat er per pagina is veranderd ten opzichte van de vorige voltooide
 * nulmeting van dezelfde klant. Alleen ter informatie: geen actiepunten, niets om af te vinken.
 */
export function ScanChangesTab({ scanId }: { scanId: string }) {
  const [field, setField] = useState<ScanChangeFilter | null>(null)
  const [offset, setOffset] = useState(0)
  // Het antwoord onthoudt voor welk verzoek het was; zo zien we zonder extra state of er een nieuw onderweg is.
  const [data, setData] = useState<(ScanChanges & { request: string }) | null>(null)
  const [error, setError] = useState<string | null>(null)
  const request = `${field ?? ""}|${offset}`

  useEffect(() => {
    const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) })
    if (field) params.set("field", field)
    const key = `${field ?? ""}|${offset}`
    let cancelled = false
    apiFetch<ScanChanges>(`/scans/${scanId}/changes?${params}`)
      .then((result) => !cancelled && (setData({ ...result, request: key }), setError(null)))
      .catch((err: Error) => !cancelled && setError(err.message))
    return () => {
      cancelled = true
    }
  }, [scanId, field, offset])

  if (!data) {
    return error ? (
      <Notice tone="red">{error}</Notice>
    ) : (
      <p className="text-[13px] text-muted-foreground" aria-busy="true">Laden…</p>
    )
  }

  const previous = data.previous_scan
  if (!previous) {
    return (
      <Card className="px-6 py-8 text-center text-[13px] text-muted-foreground">
        Er is nog geen eerdere nulmeting om mee te vergelijken. Na de volgende nulmeting staan hier de wijzigingen.
      </Card>
    )
  }

  const { summary } = data
  const allPages = summary.pages_changed + summary.pages_new + summary.pages_removed
  // Na een mislukt verzoek tonen we de fout in plaats van een lijst die blijft "laden".
  const loading = data.request !== request && !error

  const filterOptions: { value: FilterValue; label: string; disabled?: boolean }[] = [
    { value: "all", label: `alle wijzigingen (${formatCount(allPages)})` },
    ...summary.by_field.map((entry) => ({
      value: entry.field as FilterValue,
      label: `${entry.code ? `${entry.code} ` : ""}${entry.label} (${formatCount(entry.count)})`,
      disabled: entry.count === 0,
    })),
    { value: "new", label: `nieuwe pagina's (${formatCount(summary.pages_new)})`, disabled: summary.pages_new === 0 },
    {
      value: "removed",
      label: `verdwenen pagina's (${formatCount(summary.pages_removed)})`,
      disabled: summary.pages_removed === 0,
    },
  ]

  return (
    <div className="space-y-5">
      <p className="text-[13px] text-muted-foreground">
        Vergeleken met de nulmeting van{" "}
        <span className="font-medium text-foreground">{formatDateTime(previous.completed_at)}</span>{" "}
        ({formatCount(previous.pages)} pagina&apos;s). Dit zijn geen actiepunten: je ziet hier alleen wat er sinds de
        vorige scan is veranderd.
      </p>

      <div className="grid gap-4 sm:grid-cols-3">
        <Tile
          label="Gewijzigde pagina's"
          value={formatCount(summary.pages_changed)}
          hint="title, meta, H1, canonical, redirect, indexeerbaarheid of tekst"
        />
        <Tile label="Nieuwe pagina's" value={formatCount(summary.pages_new)} hint="stonden niet in de vorige nulmeting" />
        <Tile
          label="Verdwenen pagina's"
          value={formatCount(summary.pages_removed)}
          hint="stonden er de vorige keer wel"
        />
      </div>

      {data.site.length > 0 && (
        <Card flush>
          <CardHeader title="Sitebreed" />
          <ul className="divide-y">
            {data.site.map((item) => (
              <SiteChangeRow key={item.field} item={item} />
            ))}
          </ul>
        </Card>
      )}

      <section className="space-y-3">
        <div className="flex flex-wrap items-center gap-3">
          <h3 className="flex-1 text-[15px] font-semibold">Per pagina</h3>
          {allPages > 0 && (
            <FilterSelect<FilterValue>
              label="Toon"
              value={field ?? "all"}
              options={filterOptions}
              onChange={(next) => {
                setField(next === "all" ? null : next)
                setOffset(0)
              }}
            />
          )}
        </div>

        {error && <Notice tone="red">{error}</Notice>}

        <Card flush className={cn("overflow-hidden transition-opacity", loading && "opacity-60")}>
          <ul aria-busy={loading} className="divide-y">
            {data.pages.map((page) => (
              <PageChanges key={`${page.kind}:${page.url}`} page={page} />
            ))}
            {data.pages.length === 0 && (
              <li className="px-6 py-8 text-center text-[13px] text-muted-foreground">
                {field
                  ? "Geen pagina's voor dit filter."
                  : "Geen pagina's gewijzigd, toegevoegd of verdwenen sinds de vorige nulmeting."}
              </li>
            )}
          </ul>

          {data.total > 0 && (
            <div className="flex items-center justify-between gap-2 border-t px-5 py-2 text-[13px] text-muted-foreground">
              <span>
                {data.total > PAGE_SIZE
                  ? `${offset + 1}–${Math.min(offset + PAGE_SIZE, data.total)} van ${formatCount(data.total)} pagina's`
                  : `${formatCount(data.total)} ${data.total === 1 ? "pagina" : "pagina's"}`}
              </span>
              {data.total > PAGE_SIZE && (
                <span className="flex items-center gap-1">
                  <Button
                    size="icon-sm"
                    variant="ghost"
                    aria-label="Vorige pagina's"
                    disabled={offset === 0}
                    onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                  >
                    <ChevronLeft />
                  </Button>
                  <Button
                    size="icon-sm"
                    variant="ghost"
                    aria-label="Volgende pagina's"
                    disabled={offset + PAGE_SIZE >= data.total}
                    onClick={() => setOffset(offset + PAGE_SIZE)}
                  >
                    <ChevronRight />
                  </Button>
                </span>
              )}
            </div>
          )}
        </Card>
      </section>
    </div>
  )
}
