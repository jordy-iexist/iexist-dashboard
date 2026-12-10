"use client"

import { ChevronLeft, ChevronRight, ExternalLink, Loader2, Search, Sparkles } from "lucide-react"
import { useEffect, useState } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { CwvBadge, HttpStatusBadge, Pill, SEGMENTED } from "@/components/livegang/shared"
import {
  AI_REVIEW_MAX_PAGES,
  apiFetch,
  ApiError,
  canAiReview,
  formatCount,
  formatDateTime,
  type LaunchScanIssue,
  type LaunchScanPage,
  type PageAiReview,
} from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

const FILTERS: { value: string; label: string }[] = [
  { value: "", label: "Alle URL's" },
  { value: "indexable", label: "Indexeerbaar" },
  { value: "non_indexable", label: "Niet indexeerbaar" },
  { value: "errors", label: "Fouten" },
  { value: "redirects", label: "Redirects" },
  { value: "missing_title", label: "Zonder title" },
  { value: "missing_meta", label: "Zonder meta" },
  { value: "missing_h1", label: "Zonder H1" },
  { value: "multiple_h1", label: "Meerdere H1" },
]

/** Alleen zichtbaar als de scan Ahrefs-data heeft; deze filters sorteren op verkeer. */
const AHREFS_FILTERS: { value: string; label: string }[] = [
  { value: "value", label: "Met verkeer of backlinks" },
  { value: "value_lost", label: "Waarde, werkt niet" },
  { value: "ahrefs_only", label: "Niet in crawl (Ahrefs)" },
]
const AHREFS_FILTER_VALUES = new Set(AHREFS_FILTERS.map((f) => f.value))

const PAGE_SIZE = 50

// Tabelopmaak zoals de nieuwe tabellen in het dashboard (o.a. de lijst met analyses).
const th = "bg-muted p-2 text-left text-xs font-semibold text-muted-foreground first:rounded-l-md last:rounded-r-md"
const td = "border-b border-[#eef0f3] px-2 py-[11px] align-middle dark:border-border"

function lengthTone(length: number | null, min: number, max: number) {
  if (length === null || length === 0) return "text-red-600"
  if (length > max || length < min) return "text-amber-600"
  return "text-muted-foreground"
}

function pagesLabel(count: number): string {
  return count === 1 ? "1 pagina" : `${formatCount(count)} pagina's`
}

export const AI_REVIEW_EXPLAINER =
  "Claude leest de tekst van de gekozen pagina's en controleert spelling, AI-gehalte (een inschatting) en relevantie. De uitkomst komt bij de actiepunten."
export const AI_REVIEW_UNAVAILABLE = "AI-beoordeling is niet beschikbaar: er is geen Claude-sleutel ingesteld op de server."
export const AI_REVIEW_RUNNING = "Er loopt al een AI-beoordeling."

/** Waarom een rij geen vinkje voor de AI-beoordeling heeft (alleen HTML-pagina's met status 200). */
export function notReviewableReason(page: LaunchScanPage): string {
  if (page.status_code !== 200) {
    const status = page.status_code === null ? "Pagina niet geladen" : `Status ${page.status_code}`
    return `${status}: alleen pagina's met status 200 kunnen worden beoordeeld.`
  }
  return "Geen HTML-pagina: alleen HTML-pagina's met status 200 kunnen worden beoordeeld."
}

/** Label bij een al beoordeelde pagina, met alleen de uitkomsten die opvallen. */
function AiReviewLabels({ review }: { review: PageAiReview }) {
  const when = formatDateTime(review.reviewed_at)
  if (review.status === "failed") {
    return (
      <div className="mt-1 flex flex-wrap gap-1" title={`AI-beoordeling mislukt op ${when}`}>
        <Pill tone="red">Beoordeling mislukt</Pill>
      </div>
    )
  }
  const findings: { tone: "amber" | "red"; text: string }[] = []
  if (review.spelling_count > 0) {
    findings.push({ tone: "amber", text: review.spelling_count === 1 ? "1 taalfout" : `${formatCount(review.spelling_count)} taalfouten` })
  }
  if (review.ai_likelihood === "hoog") findings.push({ tone: "amber", text: "AI-gehalte hoog" })
  if (review.relevance === "laag") findings.push({ tone: "red", text: "relevantie laag" })
  else if (review.relevance === "matig") findings.push({ tone: "amber", text: "relevantie matig" })
  return (
    <div className="mt-1 flex flex-wrap gap-1" title={`AI-beoordeeld op ${when}`}>
      <Pill>AI-beoordeeld</Pill>
      {findings.map((f) => (
        <Pill key={f.text} tone={f.tone}>{f.text}</Pill>
      ))}
    </div>
  )
}

/** Bediening van de AI-beoordeling; de nulmeting start hem en houdt de voortgang bij. */
export type InventoryAiReview = {
  /** Op de server is een Claude-sleutel ingesteld. */
  available: boolean
  /** Er loopt al een beoordeling: geen tweede starten. */
  active: boolean
  /** Start de beoordeling; gooit bij een fout (ApiError met de HTTP-status). */
  onStart: (pageIds: string[]) => Promise<void>
}

export function InventoryTab({
  scanId,
  hasAhrefs = false,
  refreshKey = 0,
  aiReview,
}: {
  scanId: string
  hasAhrefs?: boolean
  /** Bij een nieuwe waarde de bladzijde opnieuw ophalen (bijv. de AI-beoordeling is klaar). */
  refreshKey?: number
  /** Ontbreekt bij een backend zonder AI-beoordeling (of een scan die nog loopt): dan geen vinkjes. */
  aiReview?: InventoryAiReview
}) {
  const [filter, setFilter] = useState("")
  const [search, setSearch] = useState("")
  const [debounced, setDebounced] = useState("")
  const [offset, setOffset] = useState(0)
  const [data, setData] = useState<{ pages: LaunchScanPage[]; total: number } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<LaunchScanPage | null>(null)
  // Gekozen pagina's voor de AI-beoordeling; blijft staan bij bladeren en filteren.
  const [chosen, setChosen] = useState<Set<string>>(new Set())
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

  const reviewable = (data?.pages ?? []).filter(canAiReview)
  const pageChosenCount = reviewable.filter((p) => chosen.has(p.id)).length
  const allPageChosen = reviewable.length > 0 && pageChosenCount === reviewable.length
  const tooMany = chosen.size > AI_REVIEW_MAX_PAGES

  /**
   * Vinkje aangeklikt (zoals bij de actiepunten). Zonder Shift (of zonder anker op deze bladzijde) één rij
   * aan/uit en wordt dit het anker. Met Shift krijgen alle beoordeelbare rijen tussen anker en klik de nieuwe
   * stand van de aangeklikte rij; het anker blijft.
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
        ? AI_REVIEW_RUNNING
        : tooMany
          ? `Je hebt ${pagesLabel(chosen.size)} gekozen; maximaal ${AI_REVIEW_MAX_PAGES} per keer.`
          : null

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <div className={SEGMENTED.container}>
          {(hasAhrefs ? [...FILTERS, ...AHREFS_FILTERS] : FILTERS).map((f) => (
            <button
              key={f.value}
              type="button"
              aria-pressed={filter === f.value}
              onClick={() => {
                setFilter(f.value)
                setOffset(0)
              }}
              className={cn(SEGMENTED.item, filter === f.value ? SEGMENTED.active : SEGMENTED.inactive)}
            >
              {f.label}
            </button>
          ))}
        </div>
        <div className="relative ml-auto w-full sm:w-64">
          <Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
          <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Zoek URL of title…" className="pl-9" />
        </div>
      </div>

      {error && <Notice tone="red">{error}</Notice>}

      {aiReview && chosen.size > 0 && (
        <div className="space-y-1.5 rounded-xl border bg-[#f9fafb] px-4 py-2 text-sm dark:bg-muted/50">
          <div className="flex flex-wrap items-center gap-3">
            <span className="font-medium">{pagesLabel(chosen.size)} gekozen</span>
            <Button
              size="sm"
              className="font-semibold"
              disabled={starting || startDisabledReason !== null}
              title={startDisabledReason ?? undefined}
              onClick={() => void startReview()}
            >
              {starting ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Sparkles aria-hidden="true" />}
              {tooMany ? `Maximaal ${AI_REVIEW_MAX_PAGES} pagina's per keer` : "AI-beoordeling"}
            </Button>
            <Button size="sm" variant="ghost" className="h-7 px-2" onClick={clearChosen}>
              Selectie wissen
            </Button>
            {chosen.size <= 1 && <span className="text-xs text-muted-foreground">Tip: Shift+klik kiest een reeks</span>}
          </div>
          <p className="text-xs text-muted-foreground">{AI_REVIEW_EXPLAINER}</p>
          {!aiReview.available ? (
            <p className="text-xs text-amber-700 dark:text-amber-400">{AI_REVIEW_UNAVAILABLE}</p>
          ) : aiReview.active ? (
            <p className="text-xs text-muted-foreground">{AI_REVIEW_RUNNING} Wacht tot die klaar is.</p>
          ) : null}
        </div>
      )}
      {aiReview && startMessage && <Notice tone={startMessage.tone}>{startMessage.text}</Notice>}

      <div className="overflow-x-auto rounded-xl border bg-card p-2">
        <table className={cn("w-full text-[13px]", hasAhrefs ? "min-w-[1040px]" : "min-w-[900px]")}>
          <thead>
            <tr>
              {aiReview && (
                <th scope="col" className={cn(th, "w-8")}>
                  <input
                    type="checkbox"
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
              {hasAhrefs && (
                <>
                  <th scope="col" className={th} title="Geschat organisch verkeer per maand (Ahrefs)">Verkeer</th>
                  <th scope="col" className={th} title="Verwijzende domeinen (Ahrefs)">Ref. dom.</th>
                </>
              )}
              <th scope="col" className={th}>Indexeerbaar</th>
              <th scope="col" className={th}>Title</th>
              <th scope="col" className={th}>Meta</th>
              <th scope="col" className={th}>H1</th>
              <th scope="col" className={th}>Woorden</th>
              <th scope="col" className={th}>CWV</th>
              <th scope="col" className={th}>Issues</th>
            </tr>
          </thead>
          <tbody>
            {data?.pages.map((page) => (
              <tr
                key={page.id}
                onClick={() => setSelected(page)}
                className={cn("cursor-pointer hover:bg-muted/40", chosen.has(page.id) && "bg-primary/5")}
              >
                {aiReview && (
                  // Klikken in deze cel opent het detailpaneel niet.
                  <td className={cn(td, "w-8")} onClick={(e) => e.stopPropagation()}>
                    {canAiReview(page) ? (
                      <input
                        type="checkbox"
                        checked={chosen.has(page.id)}
                        onClick={(e) => toggleChosen(page.id, e.shiftKey)}
                        onChange={() => {}}
                        // Shift+klik mag geen tekst tussen de rijen selecteren.
                        onMouseDown={(e) => {
                          if (e.shiftKey) e.preventDefault()
                        }}
                        aria-label={`Kies ${page.path} voor AI-beoordeling`}
                      />
                    ) : (
                      // Een uitgeschakeld element toont in sommige browsers geen title: ook op de omhullende span.
                      <span title={notReviewableReason(page)} className="inline-flex">
                        <input
                          type="checkbox"
                          disabled
                          checked={false}
                          onChange={() => {}}
                          title={notReviewableReason(page)}
                          aria-label={`${page.path} kan niet worden beoordeeld: ${notReviewableReason(page)}`}
                        />
                      </span>
                    )}
                  </td>
                )}
                <td className={cn(td, "max-w-[280px]")}>
                  <p className="truncate font-medium" title={page.url}>{page.path}</p>
                  {page.final_url && page.redirect_chain?.length ? (
                    <p className="truncate text-xs text-muted-foreground">→ {page.final_url}</p>
                  ) : null}
                  {page.ahrefs?.source === "ahrefs" && <Pill tone="blue">Niet in crawl</Pill>}
                  {page.ai_review && <AiReviewLabels review={page.ai_review} />}
                </td>
                <td className={td}><HttpStatusBadge status={page.status_code} error={page.error} /></td>
                {hasAhrefs && (
                  <>
                    <td className={cn(td, "text-xs tabular-nums")} title={page.ahrefs?.top_keyword ? `Topzoekwoord: ${page.ahrefs.top_keyword}` : undefined}>
                      {page.org_traffic ? formatCount(page.org_traffic) : "—"}
                    </td>
                    <td className={cn(td, "text-xs tabular-nums")}>{page.refdomains ? formatCount(page.refdomains) : "—"}</td>
                  </>
                )}
                <td className={td}>
                  {page.indexable === true ? (
                    <Pill tone="green">Ja</Pill>
                  ) : page.indexable === false ? (
                    <Pill tone="red" className="max-w-[160px] truncate">{page.indexability_reason ?? "Nee"}</Pill>
                  ) : (
                    <span className="text-xs text-muted-foreground">{page.indexability_reason ?? "—"}</span>
                  )}
                </td>
                <td className={cn(td, "max-w-[240px]")}>
                  <p className="truncate" title={page.title ?? ""}>{page.title || "—"}</p>
                  {page.indexable && (
                    <p className={cn("text-xs", lengthTone(page.title_length, 30, 60))}>{page.title_length ?? 0} tekens</p>
                  )}
                </td>
                <td className={cn(td, "text-xs", page.indexable ? lengthTone(page.meta_description_length, 70, 160) : "text-muted-foreground")}>
                  {page.indexable ? `${page.meta_description_length ?? 0} tekens` : "—"}
                </td>
                <td className={cn(td, "text-xs", page.indexable && page.h1_count !== 1 && "font-semibold text-red-600")}>
                  {page.h1_count ?? "—"}
                </td>
                <td className={cn(td, "text-xs")}>{page.word_count ?? "—"}</td>
                <td className={td}><CwvBadge rating={page.cwv_status} /></td>
                <td className={cn(td, "text-xs")}>{page.issue_count || "—"}</td>
              </tr>
            ))}
            {data && data.pages.length === 0 && (
              <tr>
                <td colSpan={(hasAhrefs ? 11 : 9) + (aiReview ? 1 : 0)} className="px-2 py-8 text-center text-[13px] text-muted-foreground">Geen URL&apos;s voor dit filter.</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {data && data.total > PAGE_SIZE && (
        <div className="flex items-center justify-end gap-2 text-sm text-muted-foreground">
          <span>
            {offset + 1}–{Math.min(offset + PAGE_SIZE, data.total)} van {data.total}
          </span>
          <Button size="icon-sm" variant="ghost" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>
            <ChevronLeft />
          </Button>
          <Button size="icon-sm" variant="ghost" disabled={offset + PAGE_SIZE >= data.total} onClick={() => setOffset(offset + PAGE_SIZE)}>
            <ChevronRight />
          </Button>
        </div>
      )}

      <PageDetailSheet scanId={scanId} page={selected} onClose={() => setSelected(null)} />
    </div>
  )
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="space-y-0.5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="break-words text-sm">{children}</dd>
    </div>
  )
}

function PageDetailSheet({ scanId, page, onClose }: { scanId: string; page: LaunchScanPage | null; onClose: () => void }) {
  const [issues, setIssues] = useState<LaunchScanIssue[]>([])

  useEffect(() => {
    if (!page) return
    let cancelled = false
    apiFetch<{ issues: LaunchScanIssue[] }>(`/scans/${scanId}/issues?page_id=${page.id}`)
      .then((r) => !cancelled && setIssues(r.issues))
      .catch(() => !cancelled && setIssues([]))
    return () => {
      cancelled = true
    }
  }, [scanId, page])

  const lab = page?.cwv?.lab

  return (
    <Sheet open={page !== null} onOpenChange={(open) => !open && onClose()}>
      <SheetContent className="w-full overflow-y-auto sm:max-w-xl">
        {page && (
          <>
            <SheetHeader>
              <SheetTitle className="break-all pr-6">{page.path}</SheetTitle>
              <SheetDescription asChild>
                <a href={page.url} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1 break-all hover:underline">
                  {page.url} <ExternalLink className="size-3" />
                </a>
              </SheetDescription>
            </SheetHeader>
            <dl className="grid gap-4 px-4 pb-6 sm:grid-cols-2">
              <Field label="Status"><HttpStatusBadge status={page.status_code} error={page.error} /> {page.error}</Field>
              <Field label="Indexeerbaar">{page.indexable === null ? "—" : page.indexable ? "Ja" : `Nee: ${page.indexability_reason}`}</Field>
              <Field label="HTTP-versie / respons">{page.http_version ?? "—"} · {page.response_time_ms ?? "—"} ms · {page.size_bytes ? `${Math.round(page.size_bytes / 1024)} KB` : "—"}</Field>
              <Field label="In sitemap">{page.in_sitemap ? "Ja" : "Nee"}</Field>
              {page.redirect_chain && page.redirect_chain.length > 0 && (
                <Field label="Redirectketen">
                  <ol className="space-y-0.5 text-xs">
                    {page.redirect_chain.map((hop, i) => (
                      <li key={i}>{hop.status} · <a href={hop.url} target="_blank" rel="noreferrer noopener" className="break-all hover:text-primary hover:underline">{hop.url}</a></li>
                    ))}
                  </ol>
                </Field>
              )}
              {(page.ahrefs || page.org_traffic != null || page.refdomains != null) && (
                <>
                  <Field label="Organisch verkeer / mnd (Ahrefs)">
                    {formatCount(page.org_traffic)}
                    {page.ahrefs?.keywords ? ` · ${formatCount(page.ahrefs.keywords)} zoekwoorden` : ""}
                  </Field>
                  <Field label="Verwijzende domeinen (Ahrefs)">
                    {formatCount(page.refdomains)}
                    {page.ahrefs?.dofollow_backlinks ? ` · ${formatCount(page.ahrefs.dofollow_backlinks)} dofollow-links` : ""}
                  </Field>
                  {page.ahrefs?.top_keyword && (
                    <div className="sm:col-span-2">
                      <Field label="Topzoekwoord (Ahrefs)">
                        {page.ahrefs.top_keyword}
                        <span className="text-muted-foreground">
                          {" "}· positie {page.ahrefs.top_keyword_position ?? "—"} · volume {formatCount(page.ahrefs.top_keyword_volume)}
                        </span>
                      </Field>
                    </div>
                  )}
                  {page.ahrefs?.source === "ahrefs" && (
                    <div className="sm:col-span-2">
                      <Field label="Herkomst">
                        Deze URL zat niet in de sitemap of crawl, maar is bij Ahrefs bekend door verkeer of backlinks.
                      </Field>
                    </div>
                  )}
                  {page.ahrefs?.broken_backlinks && page.ahrefs.broken_backlinks.length > 0 && (
                    <div className="sm:col-span-2">
                      <Field label="Backlinks die hier op een kapotte pagina uitkomen">
                        <ul className="space-y-0.5 text-xs">
                          {page.ahrefs.broken_backlinks.map((link) => (
                            <li key={link.url_from} className="break-all">
                              DR {link.dr != null ? Math.round(link.dr) : "—"} · {link.url_from}
                              {link.anchor ? ` · "${link.anchor}"` : ""}
                            </li>
                          ))}
                        </ul>
                      </Field>
                    </div>
                  )}
                </>
              )}
              <div className="sm:col-span-2"><Field label={`Title (${page.title_length ?? 0})`}>{page.title || "—"}</Field></div>
              <div className="sm:col-span-2"><Field label={`Meta description (${page.meta_description_length ?? 0})`}>{page.meta_description || "—"}</Field></div>
              <div className="sm:col-span-2">
                <Field label={`H1 (${page.h1_count ?? 0})`}>{page.h1?.length ? page.h1.map((h, i) => <p key={i}>• {h || "(leeg)"}</p>) : "—"}</Field>
              </div>
              <Field label="Canonical">{page.canonical || "—"}</Field>
              <Field label="Meta robots">{page.meta_robots || "—"}</Field>
              <Field label="Lang">{page.lang || "—"}</Field>
              <Field label="Woorden">
                {page.word_count ?? "—"}
                {page.main_word_count != null && (
                  <span className="text-muted-foreground"> · {page.main_word_count} in de hoofdinhoud</span>
                )}
              </Field>
              <Field label="Links intern / extern">{page.internal_links ?? "—"} / {page.external_links ?? "—"}</Field>
              <Field label="Afbeeldingen (zonder alt)">{page.images_total ?? "—"} ({page.images_missing_alt ?? 0})</Field>
              {page.hreflang && page.hreflang.length > 0 && (
                <div className="sm:col-span-2">
                  <Field label={`hreflang (${page.hreflang.length})`}>
                    <ul className="space-y-0.5 text-xs">
                      {page.hreflang.map((h, i) => (
                        <li key={`${i}-${h.lang}`} className="flex min-w-0 gap-2">
                          <span className="shrink-0 font-mono">{h.lang}</span>
                          {/^https?:\/\//i.test(h.href) ? (
                            <a href={h.href} target="_blank" rel="noreferrer noopener" className="break-all hover:text-primary hover:underline">{h.href}</a>
                          ) : (
                            <span className="break-all">{h.href} <span className="text-muted-foreground">(relatief)</span></span>
                          )}
                        </li>
                      ))}
                    </ul>
                  </Field>
                </div>
              )}
              <div className="sm:col-span-2">
                <Field label="Open Graph">
                  {page.open_graph && Object.keys(page.open_graph).length > 0 ? (
                    <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-3 gap-y-0.5 text-xs">
                      {Object.entries(page.open_graph).map(([tag, value]) => (
                        <div key={tag} className="contents">
                          <dt className="font-mono text-muted-foreground">{tag}</dt>
                          <dd className="break-all">{value}</dd>
                        </div>
                      ))}
                    </dl>
                  ) : "Geen"}
                </Field>
              </div>
              <div className="sm:col-span-2"><Field label="Structured data">{page.schema_types?.length ? page.schema_types.join(", ") : "Geen"}</Field></div>
              {page.broken_links && page.broken_links.length > 0 && (
                <div className="sm:col-span-2">
                  <Field label="Kapotte links">
                    <ul className="space-y-0.5 text-xs">
                      {page.broken_links.map((l) => <li key={l.url}>{l.status ?? "fout"} · <a href={l.url} target="_blank" rel="noreferrer noopener" className="break-all hover:text-primary hover:underline">{l.url}</a></li>)}
                    </ul>
                  </Field>
                </div>
              )}
              {lab && (
                <div className="sm:col-span-2">
                  <Field label={`Core Web Vitals (mobiel, ${page.cwv?.source === "field" ? "velddata" : "labdata"})`}>
                    <span className="flex flex-wrap items-center gap-2">
                      <CwvBadge rating={page.cwv_status} />
                      Score {lab.performance_score ?? "—"} · LCP {lab.lcp ? (lab.lcp / 1000).toFixed(1) : "—"}s · CLS {lab.cls?.toFixed(2) ?? "—"} · TBT {lab.tbt ? Math.round(lab.tbt) : "—"} ms
                      {lab.total_byte_weight != null && ` · ${(lab.total_byte_weight / (1024 * 1024)).toLocaleString("nl-NL", { maximumFractionDigits: 1 })} MB`}
                    </span>
                  </Field>
                </div>
              )}
              {issues.length > 0 && (
                <div className="sm:col-span-2">
                  <Field label={`Actiepunten (${issues.length})`}>
                    <ul className="space-y-1">
                      {issues.map((i) => <li key={i.id} className="text-sm">• {i.title}</li>)}
                    </ul>
                  </Field>
                </div>
              )}
            </dl>
          </>
        )}
      </SheetContent>
    </Sheet>
  )
}
