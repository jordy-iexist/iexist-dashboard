"use client"

import { ChevronRight, ExternalLink } from "lucide-react"
import { useEffect, useState } from "react"

import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import {
  aiReviewFindings,
  CWV_TONES,
  formatKilobytes,
  formatMegabytes,
  formatMetric,
  httpStatusTone,
  LENGTH_TEXT,
  lengthTone,
  META_RANGE,
  PAGE_TYPE_SOURCE_LABELS,
  pageFieldData,
  RATING_TEXT,
  rateMetric,
  rateScore,
  TITLE_RANGE,
  type CwvMetricKey,
} from "@/components/livegang/scan/pages-logic"
import { Dot, FieldRow, SectionLabel, SeverityDot } from "@/components/livegang/scan/ui"
import {
  apiFetch,
  CWV_LABELS,
  formatCount,
  formatDateTime,
  ISSUE_STATUS_LABELS,
  PAGE_TYPE_LABELS,
  type IssueSeverity,
  type LaunchScanIssue,
  type LaunchScanIssueList,
  type LaunchScanPage,
} from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

const SEVERITY_ORDER: Record<IssueSeverity, number> = { hoog: 0, middel: 1, laag: 2 }

const linkClass = "break-all underline-offset-2 hover:text-primary hover:underline"

/** Sectie in het paneel: klein kopje en regels met dunne lijnen ertussen. */
function Section({ title, aside, children }: { title: React.ReactNode; aside?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="space-y-1">
      <div className="flex items-baseline justify-between gap-3">
        <SectionLabel>{title}</SectionLabel>
        {aside}
      </div>
      <div className="divide-y">{children}</div>
    </section>
  )
}

/** Regel met het label boven de inhoud, voor lange teksten en lijsten (title, redirectketen, hreflang …). */
function BlockRow({ label, aside, children }: { label: React.ReactNode; aside?: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="space-y-1 py-2 text-[13px]">
      <div className="flex items-baseline justify-between gap-4">
        <span className="text-muted-foreground">{label}</span>
        {aside}
      </div>
      <div className="min-w-0 break-words">{children}</div>
    </div>
  )
}

function LengthText({ length, range }: { length: number | null; range: [number, number] }) {
  const tone = lengthTone(length, range[0], range[1])
  return (
    <span className={cn("tabular-nums whitespace-nowrap", tone ? LENGTH_TEXT[tone] : "text-muted-foreground")}>
      {formatCount(length ?? 0)} tekens
    </span>
  )
}

function MetricRow({ label, metric, value }: { label: string; metric: CwvMetricKey; value: number | null | undefined }) {
  const rating = rateMetric(metric, value)
  return (
    <FieldRow label={label}>
      <span className={cn("tabular-nums", rating && RATING_TEXT[rating])}>{formatMetric(metric, value)}</span>
    </FieldRow>
  )
}

type IssuesState = { forId: string; issues: LaunchScanIssue[] | null; error: string | null }

/** Actiepunten van de pagina: open bovenaan, afgehandelde ingeklapt. */
function IssuesSection({
  scanId,
  page,
  onOpenIssues,
}: {
  scanId: string
  page: LaunchScanPage
  onOpenIssues?: (pageUrl: string) => void
}) {
  const [state, setState] = useState<IssuesState | null>(null)

  useEffect(() => {
    let cancelled = false
    apiFetch<LaunchScanIssueList>(`/scans/${scanId}/issues?page_id=${encodeURIComponent(page.id)}`)
      .then((r) => !cancelled && setState({ forId: page.id, issues: r.issues, error: null }))
      .catch((err: Error) => !cancelled && setState({ forId: page.id, issues: null, error: err.message }))
    return () => {
      cancelled = true
    }
  }, [scanId, page.id])

  const current = state?.forId === page.id ? state : null
  const link = onOpenIssues ? (
    <button type="button" onClick={() => onOpenIssues(page.url)} className="text-[13px] font-medium underline-offset-2 hover:underline">
      Bekijk in Actiepunten →
    </button>
  ) : null

  if (!current) {
    return (
      <Section title="Actiepunten">
        <p className="py-2 text-[13px] text-muted-foreground">Laden…</p>
      </Section>
    )
  }
  if (current.error) {
    return (
      <Section title="Actiepunten">
        <p className="py-2 text-[13px] text-red-700 dark:text-red-400">Actiepunten laden mislukt: {current.error}</p>
      </Section>
    )
  }
  const issues = current.issues ?? []
  if (issues.length === 0) return null

  // "Doorgezet" (naar Monday) is nog niet afgehandeld: die blijft bij de open punten.
  const open = issues
    .filter((i) => i.status === "open" || i.status === "doorgezet")
    .sort((a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity])
  const handled = issues.filter((i) => i.status === "opgelost" || i.status === "genegeerd")

  return (
    <Section title={`Actiepunten (${formatCount(open.length)} open)`}>
      {open.length === 0 ? (
        <p className="py-2 text-[13px] text-muted-foreground">Geen open actiepunten.</p>
      ) : (
        open.map((issue) => <IssueLine key={issue.id} issue={issue} />)
      )}
      {handled.length > 0 && (
        <Collapsible>
          <CollapsibleTrigger className="group flex w-full items-center gap-1 py-2 text-left text-[13px] text-muted-foreground hover:text-foreground">
            <ChevronRight className="size-4 transition-transform group-data-[state=open]:rotate-90" aria-hidden="true" />
            {formatCount(handled.length)} afgehandeld
          </CollapsibleTrigger>
          <CollapsibleContent className="divide-y border-t">
            {handled.map((issue) => (
              <IssueLine key={issue.id} issue={issue} muted />
            ))}
          </CollapsibleContent>
        </Collapsible>
      )}
      {link && <div className="py-2">{link}</div>}
    </Section>
  )
}

function IssueLine({ issue, muted = false }: { issue: LaunchScanIssue; muted?: boolean }) {
  return (
    <div className={cn("flex items-start gap-3 py-2 text-[13px]", muted && "text-muted-foreground")}>
      <SeverityDot severity={issue.severity} className="w-16 shrink-0" />
      {issue.code && <span className="w-12 shrink-0 text-muted-foreground tabular-nums">{issue.code}</span>}
      <span className="min-w-0 flex-1">{issue.title}</span>
      {issue.status !== "open" && (
        <span className="shrink-0 text-xs text-muted-foreground">{ISSUE_STATUS_LABELS[issue.status].toLowerCase()}</span>
      )}
    </div>
  )
}

export function PageSheet({
  scanId,
  page,
  onClose,
  onOpenIssues,
}: {
  scanId: string
  page: LaunchScanPage | null
  onClose: () => void
  /** Ontbreekt: geen link naar de tab Actiepunten. */
  onOpenIssues?: (pageUrl: string) => void
}) {
  return (
    <Sheet open={page !== null} onOpenChange={(open) => !open && onClose()}>
      <SheetContent className="w-full gap-0 overflow-y-auto sm:max-w-[540px]">
        {page && (
          <PageSheetBody
            scanId={scanId}
            page={page}
            onOpenIssues={
              onOpenIssues
                ? (url) => {
                    onClose()
                    onOpenIssues(url)
                  }
                : undefined
            }
          />
        )}
      </SheetContent>
    </Sheet>
  )
}

function PageSheetBody({
  scanId,
  page,
  onOpenIssues,
}: {
  scanId: string
  page: LaunchScanPage
  onOpenIssues?: (pageUrl: string) => void
}) {
  const lab = page.cwv?.lab
  const field = pageFieldData(page)
  const hasAhrefs = Boolean(page.ahrefs) || page.org_traffic != null || page.refdomains != null
  const review = page.ai_review
  const scoreRating = rateScore(lab?.performance_score)

  return (
    <>
      <SheetHeader className="gap-1 border-b px-6 pt-5 pb-4">
        <p className="text-xs text-muted-foreground">Pagina</p>
        <SheetTitle className="pr-6 text-base break-all">{page.path}</SheetTitle>
        <SheetDescription className="text-[13px] break-all">{page.url}</SheetDescription>
        <a
          href={page.url}
          target="_blank"
          rel="noreferrer noopener"
          className="mt-1 inline-flex w-fit items-center gap-1 text-[13px] font-medium underline underline-offset-2 hover:text-primary"
        >
          Pagina openen <ExternalLink className="size-3.5" aria-hidden="true" />
        </a>
      </SheetHeader>

      <div className="space-y-6 px-6 py-5">
        <IssuesSection scanId={scanId} page={page} onOpenIssues={onOpenIssues} />

        <Section title="Bereikbaarheid">
          <FieldRow label="Status">
            <span className="inline-flex items-center gap-2">
              <Dot tone={httpStatusTone(page.status_code)} />
              {page.status_code ?? (page.error ? "Fout" : "—")}
            </span>
          </FieldRow>
          {page.error && (
            <FieldRow label="Fout">
              <span className="text-red-700 dark:text-red-400">{page.error}</span>
            </FieldRow>
          )}
          <FieldRow label="HTTP-versie">{page.http_version ?? "—"}</FieldRow>
          <FieldRow label="Responstijd">
            <span className="tabular-nums">{page.response_time_ms != null ? `${formatCount(page.response_time_ms)} ms` : "—"}</span>
          </FieldRow>
          <FieldRow label="Grootte">
            <span className="tabular-nums">{formatKilobytes(page.size_bytes)}</span>
          </FieldRow>
          <FieldRow label="In sitemap">{page.in_sitemap ? "Ja" : "Nee"}</FieldRow>
          {page.redirect_chain && page.redirect_chain.length > 0 && (
            <BlockRow label="Redirectketen">
              <ol className="space-y-0.5 text-xs">
                {page.redirect_chain.map((hop, i) => (
                  <li key={i}>
                    <span className="tabular-nums">{hop.status}</span> ·{" "}
                    <a href={hop.url} target="_blank" rel="noreferrer noopener" className={linkClass}>
                      {hop.url}
                    </a>
                  </li>
                ))}
              </ol>
            </BlockRow>
          )}
        </Section>

        <Section title="Indexering">
          <FieldRow label="Indexeerbaar">
            {page.indexable === null ? (page.indexability_reason ?? "—") : page.indexable ? "Ja" : `Nee: ${page.indexability_reason ?? "onbekende reden"}`}
          </FieldRow>
          <FieldRow label="Canonical">
            <span className="break-all">{page.canonical || "—"}</span>
          </FieldRow>
          <FieldRow label="Meta robots">{page.meta_robots || "—"}</FieldRow>
          <FieldRow label="Taal">{page.lang || "—"}</FieldRow>
          {page.hreflang && page.hreflang.length > 0 && (
            <BlockRow label={`hreflang (${page.hreflang.length})`}>
              <ul className="space-y-0.5 text-xs">
                {page.hreflang.map((h, i) => (
                  <li key={`${i}-${h.lang}`} className="flex min-w-0 gap-2">
                    <span className="shrink-0 font-mono">{h.lang}</span>
                    {/^https?:\/\//i.test(h.href) ? (
                      <a href={h.href} target="_blank" rel="noreferrer noopener" className={linkClass}>
                        {h.href}
                      </a>
                    ) : (
                      <span className="break-all">
                        {h.href} <span className="text-muted-foreground">(relatief)</span>
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            </BlockRow>
          )}
        </Section>

        <Section title="Inhoud">
          <BlockRow label="Title" aside={<LengthText length={page.title_length} range={TITLE_RANGE} />}>
            {page.title || <span className="text-muted-foreground">Geen title</span>}
          </BlockRow>
          <BlockRow label="Meta description" aside={<LengthText length={page.meta_description_length} range={META_RANGE} />}>
            {page.meta_description || <span className="text-muted-foreground">Geen meta description</span>}
          </BlockRow>
          <BlockRow
            label="H1"
            aside={
              <span className={cn("tabular-nums text-muted-foreground", page.indexable && page.h1_count !== 1 && "text-red-700 dark:text-red-400")}>
                {formatCount(page.h1_count ?? 0)}
              </span>
            }
          >
            {page.h1?.length ? (
              <ul className="space-y-0.5">
                {page.h1.map((h, i) => (
                  <li key={i}>{h || <span className="text-muted-foreground">(leeg)</span>}</li>
                ))}
              </ul>
            ) : (
              <span className="text-muted-foreground">Geen H1</span>
            )}
          </BlockRow>
          <FieldRow label="Woorden">
            <span className="tabular-nums">{formatCount(page.word_count)}</span>
            {page.main_word_count != null && (
              <span className="text-muted-foreground"> · {formatCount(page.main_word_count)} in de hoofdinhoud</span>
            )}
          </FieldRow>
          {page.page_type && (
            <FieldRow label="Paginatype">
              {PAGE_TYPE_LABELS[page.page_type] ?? page.page_type}
              {page.page_type_source && (
                <span className="text-muted-foreground"> · {PAGE_TYPE_SOURCE_LABELS[page.page_type_source] ?? page.page_type_source}</span>
              )}
            </FieldRow>
          )}
          <FieldRow label="Afbeeldingen">
            {page.images_total == null
              ? "—"
              : `${formatCount(page.images_total)}, waarvan ${formatCount(page.images_missing_alt ?? 0)} zonder alt`}
          </FieldRow>
          {page.open_graph && Object.keys(page.open_graph).length > 0 ? (
            <BlockRow label="Open Graph">
              <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-3 gap-y-0.5 text-xs">
                {Object.entries(page.open_graph).map(([tag, value]) => (
                  <div key={tag} className="contents">
                    <dt className="font-mono text-muted-foreground">{tag}</dt>
                    <dd className="break-all">{value}</dd>
                  </div>
                ))}
              </dl>
            </BlockRow>
          ) : (
            <FieldRow label="Open Graph">Geen</FieldRow>
          )}
          <FieldRow label="Structured data">{page.schema_types?.length ? page.schema_types.join(", ") : "Geen"}</FieldRow>
        </Section>

        <Section title="Links">
          <FieldRow label="Intern / extern">
            <span className="tabular-nums">
              {formatCount(page.internal_links)} intern · {formatCount(page.external_links)} extern
            </span>
          </FieldRow>
          {page.click_depth != null && (
            <FieldRow label="Klikdiepte">
              <span className="tabular-nums">{formatCount(page.click_depth)}</span>
            </FieldRow>
          )}
          {page.inlinks != null && (
            <FieldRow label="Inkomende links">
              <span className="tabular-nums">{formatCount(page.inlinks)}</span>
            </FieldRow>
          )}
          {page.broken_links && page.broken_links.length > 0 && (
            <BlockRow label={`Kapotte links (${page.broken_links.length})`}>
              <ul className="space-y-0.5 text-xs">
                {page.broken_links.map((l) => (
                  <li key={l.url}>
                    <span className="tabular-nums">{l.status ?? "fout"}</span> ·{" "}
                    <a href={l.url} target="_blank" rel="noreferrer noopener" className={linkClass}>
                      {l.url}
                    </a>
                  </li>
                ))}
              </ul>
            </BlockRow>
          )}
        </Section>

        {page.cwv && (lab || field || page.cwv.error || page.cwv_status) && (
          <Section title="Snelheid (mobiel)">
            <FieldRow label="Oordeel">
              {page.cwv_status ? (
                <span className="inline-flex items-center gap-2">
                  <Dot tone={CWV_TONES[page.cwv_status]} />
                  {CWV_LABELS[page.cwv_status]}
                  {page.cwv.source && (
                    <span className="text-muted-foreground">({page.cwv.source === "field" ? "velddata" : "labdata"})</span>
                  )}
                </span>
              ) : (
                "—"
              )}
            </FieldRow>
            {page.cwv.error && (
              <FieldRow label="Meetfout">
                <span className="text-red-700 dark:text-red-400">{page.cwv.error}</span>
              </FieldRow>
            )}
            {lab && (
              <>
                <FieldRow label="Score (lab)">
                  <span className={cn("tabular-nums", scoreRating && RATING_TEXT[scoreRating])}>{lab.performance_score ?? "—"}</span>
                </FieldRow>
                <MetricRow label="LCP (lab)" metric="lcp" value={lab.lcp} />
                <MetricRow label="CLS (lab)" metric="cls" value={lab.cls} />
                <MetricRow label="TBT (lab)" metric="tbt" value={lab.tbt} />
                <MetricRow label="FCP (lab)" metric="fcp" value={lab.fcp} />
                {lab.total_byte_weight != null && (
                  <FieldRow label="Paginagewicht">
                    <span className="tabular-nums">{formatMegabytes(lab.total_byte_weight)}</span>
                  </FieldRow>
                )}
              </>
            )}
            {field && (
              <>
                <MetricRow label="LCP (veld)" metric="lcp" value={field.lcp?.value} />
                <MetricRow label="INP (veld)" metric="inp" value={field.inp?.value} />
                <MetricRow label="CLS (veld)" metric="cls" value={field.cls?.value} />
              </>
            )}
          </Section>
        )}

        {review && (
          <Section title="AI-beoordeling">
            <FieldRow label="Beoordeeld op">{formatDateTime(review.reviewed_at)}</FieldRow>
            {review.status === "failed" ? (
              <FieldRow label="Uitkomst">
                <span className="text-red-700 dark:text-red-400">Beoordeling mislukt</span>
              </FieldRow>
            ) : (
              <>
                <FieldRow label="Taalfouten">
                  <span className={cn("tabular-nums", review.spelling_count > 0 && "text-amber-700 dark:text-amber-400")}>
                    {formatCount(review.spelling_count)}
                  </span>
                </FieldRow>
                <FieldRow label="AI-gehalte">
                  <span className={cn(review.ai_likelihood === "hoog" && "text-amber-700 dark:text-amber-400")}>
                    {review.ai_likelihood ?? "—"}
                  </span>
                </FieldRow>
                <FieldRow label="Relevantie">
                  <span
                    className={cn(
                      review.relevance === "laag" && "text-red-700 dark:text-red-400",
                      review.relevance === "matig" && "text-amber-700 dark:text-amber-400"
                    )}
                  >
                    {review.relevance ?? "—"}
                  </span>
                </FieldRow>
                {aiReviewFindings(review).length === 0 && (
                  <p className="py-2 text-[13px] text-muted-foreground">Niets opvallends gevonden.</p>
                )}
              </>
            )}
          </Section>
        )}

        {hasAhrefs && (
          <Section title="Ahrefs">
            <FieldRow label="Organisch verkeer">
              <span className="tabular-nums">{page.org_traffic != null ? `${formatCount(page.org_traffic)} / mnd` : "—"}</span>
            </FieldRow>
            {page.ahrefs?.keywords != null && (
              <FieldRow label="Zoekwoorden">
                <span className="tabular-nums">{formatCount(page.ahrefs.keywords)}</span>
              </FieldRow>
            )}
            <FieldRow label="Verwijzende domeinen">
              <span className="tabular-nums">{formatCount(page.refdomains)}</span>
            </FieldRow>
            {page.ahrefs?.dofollow_backlinks != null && (
              <FieldRow label="Dofollow-links">
                <span className="tabular-nums">{formatCount(page.ahrefs.dofollow_backlinks)}</span>
              </FieldRow>
            )}
            {page.ahrefs?.top_keyword && (
              <FieldRow label="Topzoekwoord">
                {page.ahrefs.top_keyword}
                <span className="text-muted-foreground">
                  {" "}
                  · positie {page.ahrefs.top_keyword_position ?? "—"} · volume {formatCount(page.ahrefs.top_keyword_volume)}
                </span>
              </FieldRow>
            )}
            {page.ahrefs?.source === "ahrefs" && (
              <BlockRow label="Herkomst">
                Deze URL zat niet in de sitemap of crawl, maar is bij Ahrefs bekend door verkeer of backlinks.
              </BlockRow>
            )}
            {page.ahrefs?.broken_backlinks && page.ahrefs.broken_backlinks.length > 0 && (
              <BlockRow label="Backlinks die hier op een kapotte pagina uitkomen">
                <ul className="space-y-0.5 text-xs">
                  {page.ahrefs.broken_backlinks.map((link) => (
                    <li key={link.url_from} className="break-all">
                      DR {link.dr != null ? Math.round(link.dr) : "—"} · {link.url_from}
                      {link.anchor ? ` · "${link.anchor}"` : ""}
                    </li>
                  ))}
                </ul>
              </BlockRow>
            )}
          </Section>
        )}
      </div>
    </>
  )
}
