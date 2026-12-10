"use client"

import { ChevronLeft, ChevronRight, ExternalLink } from "lucide-react"
import { useEffect, useState } from "react"

import { Button } from "@/components/ui/button"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { SectionTitle } from "@/components/livegang/comparison-parts"
import { CompactStat, Pill, SEGMENTED, StatGrid, type Tone } from "@/components/livegang/shared"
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

const KIND_LABELS: Record<ScanChangedPage["kind"], { label: string; tone: Tone; hint?: string }> = {
  changed: { label: "Gewijzigd", tone: "blue" },
  new: { label: "Nieuw", tone: "green", hint: "Staat alleen in deze nulmeting." },
  removed: { label: "Verdwenen", tone: "amber", hint: "Stond alleen in de vorige nulmeting." },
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
    <li className="space-y-2 px-4 py-3 text-[13px]">
      <div className="flex min-w-0 flex-wrap items-center gap-2">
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
        <Pill tone={kind.tone}>{kind.label}</Pill>
        {kind.hint && <span className="text-xs text-muted-foreground">{kind.hint}</span>}
      </div>
      {page.changes.length > 0 && (
        <ul className="space-y-2">
          {page.changes.map((change, index) => (
            <li key={`${change.field}-${index}`} className="grid gap-x-4 gap-y-1 sm:grid-cols-[14rem_minmax(0,1fr)]">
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

function SiteChanges({ items }: { items: ScanSiteChange[] }) {
  return (
    <section className="space-y-2">
      <SectionTitle>Sitebreed</SectionTitle>
      <ul className="divide-y rounded-xl border bg-card">
        {items.map((item) => (
          <li key={item.field} className="space-y-2 px-4 py-3 text-[13px]">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium">
                <CodeLabel code={item.code} label={item.label} />
              </span>
              <Pill tone={item.changed ? "blue" : "muted"}>{item.changed ? "Gewijzigd" : "Ongewijzigd"}</Pill>
            </div>
            {item.field === "robots_txt" && item.changed && (
              <RobotsDiff added={item.added ?? []} removed={item.removed ?? []} />
            )}
            {item.field === "sitemap_urls" && <SitemapCount item={item} />}
          </li>
        ))}
      </ul>
    </section>
  )
}

function FilterButton({
  active,
  disabled,
  onClick,
  children,
}: {
  active: boolean
  disabled?: boolean
  onClick: () => void
  children: React.ReactNode
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      disabled={disabled}
      onClick={onClick}
      className={cn(
        SEGMENTED.item,
        active ? SEGMENTED.active : SEGMENTED.inactive,
        disabled && "cursor-not-allowed opacity-50 hover:bg-transparent hover:text-muted-foreground"
      )}
    >
      {children}
    </button>
  )
}

function Count({ value }: { value: number }) {
  return <span className="ml-1.5 tabular-nums opacity-70">· {formatCount(value)}</span>
}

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

  function toggleFilter(next: ScanChangeFilter) {
    setField((current) => (current === next ? null : next))
    setOffset(0)
  }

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
      <div className="rounded-xl border bg-card px-6 py-8 text-center text-[13px] text-muted-foreground">
        Er is nog geen eerdere nulmeting om mee te vergelijken. Na de volgende nulmeting staan hier de wijzigingen.
      </div>
    )
  }

  const { summary } = data
  const allPages = summary.pages_changed + summary.pages_new + summary.pages_removed
  // Na een mislukt verzoek tonen we de fout in plaats van een lijst die blijft "laden".
  const loading = data.request !== request && !error

  return (
    <div className="space-y-6">
      <div className="space-y-3">
        <p className="text-[13px] text-muted-foreground">
          Vergeleken met de nulmeting van{" "}
          <span className="font-medium text-foreground">{formatDateTime(previous.completed_at)}</span> (
          {formatCount(previous.pages)} pagina&apos;s). Dit zijn geen actiepunten, alleen wat er sindsdien is veranderd.
        </p>
        <StatGrid className="sm:grid-cols-3">
          <CompactStat label="Gewijzigde pagina's" value={formatCount(summary.pages_changed)} />
          <CompactStat label="Nieuwe pagina's" value={formatCount(summary.pages_new)} />
          <CompactStat label="Verdwenen pagina's" value={formatCount(summary.pages_removed)} />
        </StatGrid>
      </div>

      {data.site.length > 0 && <SiteChanges items={data.site} />}

      <section className="space-y-3">
        <SectionTitle>Per pagina</SectionTitle>

        {allPages > 0 && (
          <div role="group" aria-label="Filter op soort wijziging" className={SEGMENTED.container}>
            <FilterButton
              active={field === null}
              onClick={() => {
                setField(null)
                setOffset(0)
              }}
            >
              Alle<Count value={allPages} />
            </FilterButton>
            {summary.by_field.map((entry) => (
              <FilterButton
                key={entry.field}
                active={field === entry.field}
                disabled={entry.count === 0}
                onClick={() => toggleFilter(entry.field)}
              >
                {entry.code && <span className="mr-1.5 tabular-nums opacity-70">{entry.code}</span>}
                {entry.label}
                <Count value={entry.count} />
              </FilterButton>
            ))}
            <FilterButton active={field === "new"} disabled={summary.pages_new === 0} onClick={() => toggleFilter("new")}>
              Nieuwe pagina&apos;s<Count value={summary.pages_new} />
            </FilterButton>
            <FilterButton
              active={field === "removed"}
              disabled={summary.pages_removed === 0}
              onClick={() => toggleFilter("removed")}
            >
              Verdwenen pagina&apos;s<Count value={summary.pages_removed} />
            </FilterButton>
          </div>
        )}

        {error && <Notice tone="red">{error}</Notice>}

        <ul
          aria-busy={loading}
          className={cn("divide-y overflow-hidden rounded-xl border bg-card transition-opacity", loading && "opacity-60")}
        >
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

        {data.total > PAGE_SIZE && (
          <div className="flex items-center justify-end gap-2 text-sm text-muted-foreground">
            <span>
              {offset + 1}–{Math.min(offset + PAGE_SIZE, data.total)} van {data.total}
            </span>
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
          </div>
        )}
      </section>
    </div>
  )
}
