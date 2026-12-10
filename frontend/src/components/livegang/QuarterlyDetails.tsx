"use client"

import { ArrowRight, ArrowUpRight } from "lucide-react"
import { useState } from "react"

import { Evidence } from "@/components/livegang/scan/ChecklistSheet"
import { Dot, type DotTone } from "@/components/livegang/scan/ui"
import { formatNumber } from "@/components/livegang/comparison-parts"
import {
  formatDateTime,
  type AiCheckChange,
  type BingCrawlIssue,
  type BingSitemap,
  type BingWebmasterDetails,
  type ChecklistItem,
  type GscMetricChange,
  type GscNotIndexed,
  type GscRichResultRow,
  type GscSitemap,
  type GscSpan,
  type NewPagesDetails,
  type SchemaValidationDetails,
  type SearchConsoleDetails,
} from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

// Details per checklistpunt van fase 4 (in het paneel rechts) en de lijsten die de Vergelijking ook gebruikt.
// Rustige stijl: een stip voor de ernst, pad en reden als tekst, geen gekleurde pillen.

/** Zoveel regels per lijst; de rest achter "Nog n …". */
const LIST_LIMIT = 8

export type QuarterlyItemDetailsOptions = {
  /** "Naar Vergelijking" onder de details van Search Console, Bing en de AI-scan. */
  onOpenComparison?: () => void
}

/**
 * Detailweergave van een fase 4-punt in de checklist; null = de standaard evidence-lijst.
 * Een gewone functie en geen component: alleen een echte null laat de checklist terugvallen op de evidence.
 */
export function quarterlyItemDetails(item: ChecklistItem, options: QuarterlyItemDetailsOptions = {}): React.ReactNode {
  const details = item.auto?.details
  if (!details || typeof details !== "object") return null
  const toComparison = (text: string) =>
    options.onOpenComparison ? <ComparisonLink text={text} onClick={options.onOpenComparison} /> : null
  if (item.key === "c4_new_pages") return <NewPagesList details={details as NewPagesDetails} />
  if (item.key === "c4_schema_validation") return <SchemaList details={details as SchemaValidationDetails} />
  if (item.key === "c4_search_console") {
    return (
      <div className="space-y-5">
        <SearchConsoleItemDetails details={details as SearchConsoleDetails} />
        {toComparison("Klikken, zoekopdrachten en stijgers/dalers staan bij Vergelijking.")}
      </div>
    )
  }
  if (item.key === "c4_bing_webmaster") {
    // Niet gekoppeld of nog geen data: de melding en evidence zeggen dan genoeg.
    const bing = details as BingWebmasterDetails
    if (bing.state !== "ok" || !hasBingFindings(bing)) return null
    return (
      <div className="space-y-5">
        <BingWebmasterItemDetails details={bing} />
        {toComparison("Klikken, index en zoekopdrachten in Bing staan bij Vergelijking.")}
      </div>
    )
  }
  if (item.key === "c4_ai_scan") {
    const checks = (details as { checks?: AiCheckChange[] }).checks ?? []
    const changed = checks.filter((c) => c.change !== "same")
    if (!changed.length) return <Evidence values={item.auto?.evidence ?? []} />
    return (
      <div className="space-y-5">
        <DetailBlock title={`Veranderd t.o.v. de vorige ronde (${changed.length})`}>
          <AiChangeList checks={changed} />
          {checks.length > changed.length && (
            <p className="mt-2 text-xs text-muted-foreground">{checks.length - changed.length} controles bleven gelijk.</p>
          )}
        </DetailBlock>
        {toComparison("De hele tabel met AI-controles staat bij Vergelijking.")}
      </div>
    )
  }
  return null
}

function ComparisonLink({ text, onClick }: { text: string; onClick: () => void }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1 text-xs">
      <p className="min-w-0 flex-1 text-muted-foreground">{text}</p>
      <button
        type="button"
        onClick={onClick}
        className="inline-flex shrink-0 items-center gap-1.5 text-[13px] font-medium hover:text-primary focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
      >
        Naar Vergelijking <ArrowRight className="size-4" aria-hidden="true" />
      </button>
    </div>
  )
}

// --- bouwstenen ------------------------------------------------------------------------------------------

/** Kopje + inhoud in het paneel. */
export function DetailBlock({ title, children }: { title: React.ReactNode; children: React.ReactNode }) {
  return (
    <div>
      <h4 className="mb-2 text-[13px] font-semibold">{title}</h4>
      {children}
    </div>
  )
}

/** Regel met stip, pad (link naar de pagina) en een tweede regel uitleg. */
export function UrlRow({
  tone,
  toneLabel,
  url,
  label,
  sub,
}: {
  tone: DotTone
  toneLabel?: string
  url: string
  label?: string
  sub?: React.ReactNode
}) {
  return (
    <li className="flex min-w-0 items-start gap-3 px-3.5 py-2.5">
      <Dot tone={tone} label={toneLabel} className="mt-1.5" />
      <div className="min-w-0 flex-1">
        <a
          href={url}
          target="_blank"
          rel="noreferrer noopener"
          className="block truncate font-medium hover:underline focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
        >
          {label ?? pathOf(url)}
        </a>
        {sub && <div className="mt-0.5 text-xs break-words text-muted-foreground">{sub}</div>}
      </div>
      <a
        href={url}
        target="_blank"
        rel="noreferrer noopener"
        aria-label={`${label ?? url} openen (nieuw tabblad)`}
        className="mt-0.5 shrink-0 text-muted-foreground hover:text-foreground"
      >
        <ArrowUpRight className="size-4" aria-hidden="true" />
      </a>
    </li>
  )
}

/** Pad van een URL ("/diensten/seo"); bij iets dat geen URL is de waarde zelf. */
export function pathOf(url: string): string {
  try {
    const parsed = new URL(url)
    return `${parsed.pathname}${parsed.search}` || "/"
  } catch {
    return url
  }
}

/** Lijst in een kaart; na `LIST_LIMIT` regels een knop "Nog n …". */
export function LimitedList<T>({
  rows,
  render,
  noun,
}: {
  rows: T[]
  render: (row: T, index: number) => React.ReactNode
  /** Meervoud voor "Nog 2 pagina's"; enkelvoud is niet nodig: bij 1 tonen we hem gewoon. */
  noun: string
}) {
  const [all, setAll] = useState(false)
  if (!rows.length) return null
  const limit = rows.length > LIST_LIMIT + 1 && !all ? LIST_LIMIT : rows.length
  return (
    <>
      <ul className="divide-y rounded-xl border bg-card">{rows.slice(0, limit).map(render)}</ul>
      {limit < rows.length && (
        <button
          type="button"
          onClick={() => setAll(true)}
          className="mt-2 text-xs text-muted-foreground hover:text-foreground focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
        >
          Nog {rows.length - limit} {noun}
        </button>
      )}
    </>
  )
}

/** Status van een AI-controle als woord. */
export const AI_STATUS_TEXT: Record<AiCheckChange["after"], string> = { ok: "In orde", warning: "Let op", error: "Probleem" }

export function aiStatusText(status: AiCheckChange["before"]): string {
  return status ? AI_STATUS_TEXT[status] : "—"
}

/** Verandering van een AI-controle: pijl + woord, rood bij verslechterd. */
export function AiChangeText({ change }: { change: AiCheckChange["change"] }) {
  if (change === "worse") return <span className="text-red-700 dark:text-red-400">↓ Verslechterd</span>
  if (change === "better") return <span>↑ Verbeterd</span>
  if (change === "new") return <span className="text-muted-foreground">Nieuw</span>
  return <span className="text-muted-foreground">Gelijk</span>
}

// --- details per punt --------------------------------------------------------------------------------

function NewPagesList({ details }: { details: NewPagesDetails }) {
  const problems = details.new.filter((r) => r.result !== "ok")
  const fine = details.new_total - problems.length
  return (
    <div className="space-y-5">
      {details.broken.length > 0 && (
        <DetailBlock title={`Werkte eerder, geeft nu een fout (${details.broken_total})`}>
          <LimitedList
            rows={details.broken}
            noun="pagina's"
            render={(row) => (
              <UrlRow
                key={row.url}
                tone="red"
                toneLabel="Fout"
                url={row.url}
                label={row.path}
                sub={`Nu ${row.status_code ?? "geen antwoord"}, was ${row.before ?? "—"}`}
              />
            )}
          />
        </DetailBlock>
      )}
      {problems.length > 0 && (
        <DetailBlock title={`Nieuwe pagina's met een probleem (${problems.length})`}>
          <LimitedList
            rows={problems}
            noun="pagina's"
            render={(row) => (
              <UrlRow
                key={row.url}
                tone={row.result === "error" ? "red" : "amber"}
                toneLabel={row.result === "error" ? "Fout" : "Let op"}
                url={row.url}
                label={row.path}
                sub={row.problems.join(" · ")}
              />
            )}
          />
        </DetailBlock>
      )}
      {details.new_total > 0 && (
        <p className="text-xs text-muted-foreground">
          {details.new_total} nieuwe pagina&apos;s in totaal, waarvan {fine} zonder problemen.
        </p>
      )}
      {details.removed_total > 0 && (
        <details className="text-xs">
          <summary className="cursor-pointer text-muted-foreground hover:text-foreground">
            {details.removed_total} pagina&apos;s niet meer gevonden in deze scan
          </summary>
          <ul className="mt-2 space-y-1">
            {details.removed.map((url) => (
              <li key={url} className="truncate">
                <a href={url} target="_blank" rel="noreferrer noopener" className="hover:underline">
                  {pathOf(url)}
                </a>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}

function SchemaList({ details }: { details: SchemaValidationDetails }) {
  return (
    <div className="space-y-5">
      <p className="text-muted-foreground">
        {details.checked} pagina&apos;s gecontroleerd, {details.with_schema} met JSON-LD · {details.error_pages} met fouten ·{" "}
        {details.warning_pages} met een aandachtspunt.
      </p>
      {details.pages.length > 0 && (
        <DetailBlock title={`Pagina's met een melding (${details.pages.length})`}>
          <LimitedList
            rows={details.pages}
            noun="pagina's"
            render={(row) => (
              <UrlRow
                key={row.url}
                tone={row.result === "error" ? "red" : "amber"}
                toneLabel={row.result === "error" ? "Fout" : "Let op"}
                url={row.url}
                label={row.path}
                sub={
                  <ul className="space-y-0.5">
                    {row.invalid_blocks > 0 && <li>{row.invalid_blocks}× ongeldige JSON in een ld+json-blok</li>}
                    {row.problems.map((p, index) => (
                      <li key={index}>
                        <span className={cn("font-medium", p.severity === "error" && "text-red-700 dark:text-red-400")}>
                          {p.type}
                        </span>
                        {p.missing.length > 0 && <> · mist {p.missing.join(", ")}</>}
                        {p.problems.length > 0 && <> · {p.problems.join("; ")}</>}
                      </li>
                    ))}
                    {row.lost_types.length > 0 && <li>Verdwenen sinds de vorige ronde: {row.lost_types.join(", ")}</li>}
                  </ul>
                }
              />
            )}
          />
        </DetailBlock>
      )}
      <p className="text-xs text-muted-foreground">
        Controleer een pagina ook met de{" "}
        <a href="https://search.google.com/test/rich-results" target="_blank" rel="noreferrer noopener" className="underline underline-offset-2 hover:text-foreground">
          Rich Results Test
        </a>
        .
      </p>
    </div>
  )
}

function AiChangeList({ checks }: { checks: AiCheckChange[] }) {
  return (
    <ul className="divide-y rounded-xl border bg-card">
      {checks.map((check) => (
        <li key={check.key} className="space-y-0.5 px-3.5 py-2.5">
          <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
            <span className="font-medium">{check.label}</span>
            <AiChangeText change={check.change} />
          </div>
          <p className="text-xs text-muted-foreground">
            {aiStatusText(check.before)} → {aiStatusText(check.after)}
            {check.message ? ` · ${check.message}` : ""}
          </p>
        </li>
      ))}
    </ul>
  )
}

// --- Search Console ------------------------------------------------------------------------------------

const dayFormat = new Intl.DateTimeFormat("nl-NL", { day: "numeric", month: "short", year: "numeric" })

/** "2026-11-13" → "13 nov 2026". */
export function formatSpanDay(value: string) {
  return dayFormat.format(new Date(`${value}T00:00:00`))
}

export function formatSpan(span: GscSpan) {
  return `${formatSpanDay(span.start)} – ${formatSpanDay(span.end)}`
}

/** CTR is een fractie (0,035 = 3,5%); positie heeft één decimaal; de rest zijn aantallen. */
export function formatGscValue(key: GscMetricChange["key"], value: number | null | undefined) {
  if (value == null) return "—"
  if (key === "ctr") return `${formatNumber(value * 100, 1)}%`
  return formatNumber(value, key === "position" ? 1 : 0)
}

/** "12 van 40 indexeerbare pagina's geïnspecteerd, 11 geïndexeerd door Google." */
export function gscCoverageText(inspection: { eligible?: number | null; checked: number; indexed: number }) {
  const scope = inspection.eligible
    ? `${inspection.checked} van ${inspection.eligible} indexeerbare pagina's geïnspecteerd`
    : `${inspection.checked} URL's geïnspecteerd (homepage en nieuwe pagina's)`
  return `${scope}, ${inspection.indexed} geïndexeerd door Google.`
}

function SearchConsoleLink({ href }: { href: string | null }) {
  if (!href) return null
  return (
    <>
      {" · "}
      <a href={href} target="_blank" rel="noreferrer noopener" className="underline underline-offset-2 hover:text-foreground">
        Open in Search Console
      </a>
    </>
  )
}

export function GscSitemapList({ rows }: { rows: GscSitemap[] }) {
  return (
    <LimitedList
      rows={rows}
      noun="sitemaps"
      render={(sitemap) => (
        <UrlRow
          key={sitemap.path}
          tone={sitemap.errors ? "red" : "amber"}
          toneLabel={sitemap.errors ? "Fout" : "Waarschuwing"}
          url={sitemap.path}
          sub={`${sitemap.errors} ${sitemap.errors === 1 ? "fout" : "fouten"}, ${sitemap.warnings} ${sitemap.warnings === 1 ? "waarschuwing" : "waarschuwingen"}`}
        />
      )}
    />
  )
}

export function GscNotIndexedList({ rows }: { rows: GscNotIndexed[] }) {
  return (
    <LimitedList
      rows={rows}
      noun="pagina's"
      render={(row) => (
        <UrlRow
          key={row.url}
          tone={row.state === "blocked" ? "red" : "amber"}
          toneLabel={row.state === "blocked" ? "Geblokkeerd" : "Niet geïndexeerd"}
          url={row.url}
          sub={
            <>
              {row.reason ?? (row.state === "blocked" ? "Geblokkeerd" : "Niet geïndexeerd")}
              {row.last_crawl_time ? ` · laatst gecrawld ${formatDateTime(row.last_crawl_time)}` : ""}
              <SearchConsoleLink href={row.link} />
            </>
          }
        />
      )}
    />
  )
}

export function GscRichResultsList({ rows }: { rows: GscRichResultRow[] }) {
  return (
    <LimitedList
      rows={rows}
      noun="pagina's"
      render={(row) => (
        <UrlRow
          key={row.url}
          tone={row.errors ? "red" : "amber"}
          toneLabel={row.errors ? "Fout" : "Waarschuwing"}
          url={row.url}
          sub={
            <>
              <ul>
                {row.issues.map((issue, index) => (
                  <li key={index} className={issue.severity === "ERROR" ? "text-foreground" : undefined}>
                    {issue.type || "Rich result"}
                    {issue.item ? ` (${issue.item})` : ""}: {issue.message}
                  </li>
                ))}
              </ul>
              {row.link && (
                <a href={row.link} target="_blank" rel="noreferrer noopener" className="underline underline-offset-2 hover:text-foreground">
                  Open in Search Console
                </a>
              )}
            </>
          }
        />
      )}
    />
  )
}

/** Details bij het checklistpunt `c4_search_console`: wat de URL-inspectie en de sitemaps opleverden. */
function SearchConsoleItemDetails({ details }: { details: SearchConsoleDetails }) {
  const richResults = details.rich_results ?? []
  const withErrors = richResults.filter((r) => r.errors > 0)
  const onlyWarnings = richResults.filter((r) => r.errors === 0)
  return (
    <div className="space-y-5">
      {(details.inspection || details.clicks_drop_pct != null) && (
        <p className="text-muted-foreground">
          {details.inspection ? gscCoverageText(details.inspection) : ""}
          {details.clicks_drop_pct != null &&
            ` De klikken daalden ${formatNumber(Math.abs(details.clicks_drop_pct), 1)}% t.o.v. de periode ervoor.`}
        </p>
      )}
      {details.not_indexed.length > 0 && (
        <DetailBlock title={`Niet geïndexeerd door Google (${details.not_indexed.length})`}>
          <GscNotIndexedList rows={details.not_indexed} />
        </DetailBlock>
      )}
      {details.sitemaps.length > 0 && (
        <DetailBlock title="Sitemaps">
          <GscSitemapList rows={details.sitemaps} />
        </DetailBlock>
      )}
      {withErrors.length > 0 && (
        <DetailBlock title={`Rich results met fouten (${withErrors.length})`}>
          <GscRichResultsList rows={withErrors} />
        </DetailBlock>
      )}
      {onlyWarnings.length > 0 && (
        <details className="text-xs">
          <summary className="cursor-pointer text-muted-foreground hover:text-foreground">
            {onlyWarnings.length} pagina&apos;s met alleen rich-results-waarschuwingen (optionele velden, tellen niet mee)
          </summary>
          <div className="mt-2 text-[13px]">
            <GscRichResultsList rows={onlyWarnings} />
          </div>
        </details>
      )}
    </div>
  )
}

// --- Bing Webmaster ----------------------------------------------------------------------------------

export function BingSitemapList({ rows }: { rows: BingSitemap[] }) {
  return (
    <LimitedList
      rows={rows}
      noun="sitemaps"
      render={(sitemap) => (
        <UrlRow
          key={sitemap.url}
          tone={sitemap.state === "error" ? "red" : sitemap.state === "pending" ? "amber" : "muted"}
          toneLabel={sitemap.state === "error" ? "Fout" : sitemap.state === "pending" ? "In behandeling" : "Verwerkt"}
          url={sitemap.url}
          sub={[
            sitemap.state === "error" ? sitemap.status || "Fout" : sitemap.state === "pending" ? "In behandeling" : "Verwerkt",
            `${formatNumber(sitemap.url_count)} URL's`,
            sitemap.last_crawled ? `laatst gelezen ${formatDateTime(sitemap.last_crawled)}` : null,
          ]
            .filter(Boolean)
            .join(" · ")}
        />
      )}
    />
  )
}

export function BingCrawlIssueList({ rows }: { rows: BingCrawlIssue[] }) {
  return (
    <LimitedList
      rows={rows}
      noun="URL's"
      render={(row) => (
        <UrlRow
          key={row.url}
          tone={row.severe ? "red" : "amber"}
          toneLabel={row.severe ? "Ernstig" : "Let op"}
          url={row.url}
          sub={[
            row.issues.map((i) => i.label).join(", ") || "Crawlfout",
            row.in_links > 0 ? `${formatNumber(row.in_links)} inkomende links` : null,
          ]
            .filter(Boolean)
            .join(" · ")}
        />
      )}
    />
  )
}

/** Signalen uit `c4_bing_webmaster` die geen lijst zijn (dalingen, malware, serverfouten, geen sitemap). */
function bingSignals(details: BingWebmasterDetails): { tone: DotTone; label: string; text: string }[] {
  const signals: { tone: DotTone; label: string; text: string }[] = []
  if (details.malware) {
    signals.push({ tone: "red", label: "Malware", text: `Bing meldt malware op ${formatNumber(details.malware)} ${details.malware === 1 ? "URL" : "URL's"}.` })
  }
  if (details.server_errors) {
    signals.push({
      tone: "amber",
      label: "Serverfouten",
      text: `${formatNumber(details.server_errors)} ${details.server_errors === 1 ? "URL geeft" : "URL's geven"} een serverfout (5xx) aan Bingbot.`,
    })
  }
  if (details.index_drop_pct != null) {
    signals.push({
      tone: "amber",
      label: "Index gedaald",
      text: `Het aantal pagina's in de Bing-index is ${formatNumber(Math.abs(details.index_drop_pct), 1)}% gedaald.`,
    })
  }
  if (details.clicks_drop_pct != null) {
    signals.push({
      tone: "amber",
      label: "Klikken gedaald",
      text: `De klikken uit Bing zijn ${formatNumber(Math.abs(details.clicks_drop_pct), 1)}% gedaald t.o.v. de vorige periode.`,
    })
  }
  if (details.no_sitemap) {
    signals.push({ tone: "amber", label: "Geen sitemap", text: "Er is geen sitemap ingediend in Bing Webmaster Tools." })
  }
  return signals
}

function hasBingFindings(details: BingWebmasterDetails) {
  return bingSignals(details).length > 0 || !!details.sitemaps?.length || !!details.crawl_issues?.length
}

/** Details bij het checklistpunt `c4_bing_webmaster` (alleen als Bing data heeft): signalen, sitemaps en crawlfouten. */
function BingWebmasterItemDetails({ details }: { details: BingWebmasterDetails }) {
  const signals = bingSignals(details)
  const sitemaps = details.sitemaps ?? []
  const crawlIssues = details.crawl_issues ?? []
  const crawlTotal = details.crawl_issues_total ?? crawlIssues.length
  return (
    <div className="space-y-5">
      {details.site && (
        <p className="text-muted-foreground">
          <span className="font-mono text-xs">{details.site}</span> in Bing Webmaster Tools
        </p>
      )}
      {signals.length > 0 && (
        <ul className="divide-y rounded-xl border bg-card">
          {signals.map((signal) => (
            <li key={signal.label} className="flex min-w-0 items-start gap-3 px-3.5 py-2.5">
              <Dot tone={signal.tone} className="mt-1.5" />
              <div className="min-w-0 flex-1">
                <p className="font-medium">{signal.label}</p>
                <p className="text-xs text-muted-foreground">{signal.text}</p>
              </div>
            </li>
          ))}
        </ul>
      )}
      {sitemaps.length > 0 && (
        <DetailBlock title={`Sitemaps met fouten (${sitemaps.length})`}>
          <BingSitemapList rows={sitemaps} />
        </DetailBlock>
      )}
      {crawlIssues.length > 0 && (
        <DetailBlock title={`URL's met een crawlfout (${crawlTotal})`}>
          <BingCrawlIssueList rows={crawlIssues} />
          {crawlTotal > crawlIssues.length && (
            <p className="mt-2 text-xs text-muted-foreground">
              En nog {crawlTotal - crawlIssues.length} in Bing Webmaster Tools.
            </p>
          )}
        </DetailBlock>
      )}
    </div>
  )
}
