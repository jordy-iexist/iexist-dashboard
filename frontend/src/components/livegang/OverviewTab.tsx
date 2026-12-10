"use client"

import { ArrowRight, ChevronDown, ChevronRight } from "lucide-react"
import Link from "next/link"
import { useState } from "react"
import ReactMarkdown from "react-markdown"

import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { countAiChecks } from "@/components/livegang/AiChecksTab"
import { openBySeverity, type IssueFacets, type IssuesFocus, type PagesView, type Phase1TabKey } from "@/components/livegang/scan/contracts"
import { Card, CardHeader, Dot, FieldRow, MeterBar, SectionLabel, Tile } from "@/components/livegang/scan/ui"
import {
  CATEGORY_LABELS,
  formatCount,
  type AgentTrace,
  type AhrefsScan,
  type IssueGroup,
  type IssueSeverity,
  type LaunchScanDetail,
  type SummaryStats,
} from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

export type OverviewTabProps = {
  scan: LaunchScanDetail
  /** Tellingen van de actiepunten over de hele scan; null = (nog) niet geladen of mislukt: blokken weglaten. */
  facets: IssueFacets | null
  /** Naar de tab Actiepunten met dit filter (de werkruimte zet er een nieuwe `nonce` bij). */
  onOpenIssues: (focus: Omit<IssuesFocus, "nonce">) => void
  /** Naar een andere tab; bij Pagina's eventueel meteen in een weergave. */
  onOpenTab: (tab: Phase1TabKey, pagesView?: PagesView) => void
  /** Eigen pagina AI-zichtbaarheid van de klant; zonder adres geen link. */
  aiVisibilityHref?: string | null
}

const FIRST_LIMIT = 5

function pct(part: number, total: number) {
  return total > 0 ? `${Math.round((part / total) * 100)}%` : "—"
}

function plural(count: number, one: string, many: string) {
  return `${formatCount(count)} ${count === 1 ? one : many}`
}

function sumSeverities(groups: IssueGroup[]): Record<IssueSeverity, number> {
  const total: Record<IssueSeverity, number> = { hoog: 0, middel: 0, laag: 0 }
  for (const group of groups) {
    const counts = openBySeverity(group)
    total.hoog += counts.hoog
    total.middel += counts.middel
    total.laag += counts.laag
  }
  return total
}

function errorPages(stats: SummaryStats): number {
  return (stats.status["4xx"] ?? 0) + (stats.status["5xx"] ?? 0) + (stats.status.error ?? 0)
}

// --- Eerst oppakken -------------------------------------------------------------------------------------

type FirstRow = {
  key: string
  /** Hoofdregel voor het filter op Actiepunten; null bij een oudere backend zonder scanlijst. */
  group: string | null
  /** Code van de hoofdregel ("T6"); leeg bij een oudere backend zonder scanlijst. */
  code: string
  label: string
  /** Tekst van de soort met de meeste open hoog-punten binnen de hoofdregel. */
  detail: string | null
  high: number
  topHigh: number
}

/** Hoofdregels met open actiepunten van ernst Hoog, meeste eerst. */
function firstRows(groups: IssueGroup[]): FirstRow[] {
  const byGroup = new Map<string, FirstRow>()
  for (const g of groups) {
    const high = openBySeverity(g).hoog
    if (high <= 0) continue
    const key = g.group ?? g.issue_type
    const detail = g.code_label ?? g.label
    const row = byGroup.get(key)
    if (!row) {
      byGroup.set(key, {
        key,
        group: g.group ?? null,
        code: g.group ?? g.code ?? "",
        label: g.group_label ?? g.label,
        detail,
        high,
        topHigh: high,
      })
    } else {
      row.high += high
      if (high > row.topHigh) {
        row.topHigh = high
        row.detail = detail
      }
    }
  }
  return [...byGroup.values()]
    .sort((a, b) => b.high - a.high || a.code.localeCompare(b.code, "nl", { numeric: true }))
    .map((row) => ({ ...row, detail: row.detail && row.detail !== row.label ? row.detail : null }))
}

function FirstToTackle({
  facets,
  onOpenIssues,
}: {
  facets: IssueFacets
  onOpenIssues: OverviewTabProps["onOpenIssues"]
}) {
  const rows = firstRows(facets.groups)
  const shown = rows.slice(0, FIRST_LIMIT)
  const rest = rows.length - shown.length

  return (
    <Card flush>
      <CardHeader
        title="Eerst oppakken"
        description="De hoofdregels met ernst Hoog, gesorteerd op het aantal pagina's."
      />
      {shown.length === 0 ? (
        <p className="px-5 py-4 text-[13px] text-muted-foreground">Geen open actiepunten met ernst Hoog.</p>
      ) : (
        <ul className="divide-y">
          {shown.map((row) => (
            <li key={row.key}>
              <button
                type="button"
                onClick={() => onOpenIssues({ group: row.group, severity: "hoog" })}
                className="flex w-full items-center gap-3 px-5 py-3 text-left text-[13px] hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none"
              >
                <Dot tone="red" label="Ernst hoog" />
                {row.code && <span className="w-9 shrink-0 text-muted-foreground tabular-nums">{row.code}</span>}
                <span className="min-w-0 flex-1 truncate">
                  <span className="font-medium">{row.label}</span>
                  {row.detail && <span className="ml-3 text-muted-foreground">{row.detail}</span>}
                </span>
                <span className="shrink-0 text-muted-foreground tabular-nums">
                  {plural(row.high, "pagina", "pagina's")}
                </span>
                <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3 border-t px-5 py-3 text-[13px]">
        <span className="text-muted-foreground">
          {rest > 0 ? `En nog ${plural(rest, "hoofdregel", "hoofdregels")} met ernst Hoog.` : ""}
        </span>
        <button
          type="button"
          onClick={() => onOpenIssues({})}
          className="inline-flex items-center gap-1.5 font-medium hover:text-primary focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
        >
          Alle {formatCount(facets.open)} actiepunten <ArrowRight className="size-4" aria-hidden="true" />
        </button>
      </div>
    </Card>
  )
}

// --- Open actiepunten per blok --------------------------------------------------------------------------

type BlockRow = { key: string; section: string | null; label: string; open: number; high: number; rank: number }

function blockRows(groups: IssueGroup[]): BlockRow[] {
  const blocks = new Map<string, BlockRow>()
  groups.forEach((g, index) => {
    const key = g.section ?? g.category
    const counts = openBySeverity(g)
    const rank = g.rank ?? 10_000 + index
    const row = blocks.get(key)
    if (!row) {
      blocks.set(key, {
        key,
        section: g.section ?? null,
        label: g.section_label ?? CATEGORY_LABELS[g.category] ?? g.category,
        open: g.open,
        high: counts.hoog,
        rank,
      })
    } else {
      row.open += g.open
      row.high += counts.hoog
      row.rank = Math.min(row.rank, rank)
    }
  })
  return [...blocks.values()].filter((b) => b.open > 0).sort((a, b) => a.rank - b.rank)
}

function OpenPerBlock({ facets, onOpenIssues }: { facets: IssueFacets; onOpenIssues: OverviewTabProps["onOpenIssues"] }) {
  const rows = blockRows(facets.groups)
  const max = Math.max(0, ...rows.map((r) => r.open))
  return (
    <Card flush>
      <CardHeader title="Open actiepunten per blok" />
      {rows.length === 0 ? (
        <p className="px-5 py-4 text-[13px] text-muted-foreground">Geen open actiepunten.</p>
      ) : (
        <ul className="divide-y">
          {rows.map((row) => {
            const content = (
              <>
                <span className="min-w-0 flex-1 truncate">{row.label}</span>
                <MeterBar value={row.open} max={max} className="w-20 shrink-0 sm:w-24" />
                <span className="w-10 shrink-0 text-right tabular-nums">{formatCount(row.open)}</span>
                <span
                  className={cn(
                    "w-16 shrink-0 text-right tabular-nums",
                    row.high > 0 ? "text-red-700 dark:text-red-400" : "text-muted-foreground"
                  )}
                >
                  {row.high > 0 ? `${formatCount(row.high)} hoog` : "–"}
                </span>
              </>
            )
            const rowClass = "flex w-full items-center gap-3 px-5 py-2.5 text-left text-[13px]"
            return (
              <li key={row.key}>
                {row.section ? (
                  <button
                    type="button"
                    onClick={() => onOpenIssues({ section: row.section })}
                    className={cn(rowClass, "hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none")}
                  >
                    {content}
                  </button>
                ) : (
                  <div className={rowClass}>{content}</div>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </Card>
  )
}

// --- Ahrefs, AI-zichtbaarheid ---------------------------------------------------------------------------

function hasAhrefsData(data: AhrefsScan): boolean {
  const domain = data.domain ?? {}
  const hasDomain = domain.domain_rating != null || domain.refdomains != null || domain.org_traffic != null
  return hasDomain || Boolean(data.pages_with_traffic) || Boolean(data.pages_with_backlinks)
}

function AuthorityCard({ data }: { data: AhrefsScan }) {
  const domain = data.domain ?? {}
  return (
    <Card flush>
      <CardHeader title="Autoriteit en organisch" description="Uit Ahrefs" />
      <div className="divide-y px-5">
        <FieldRow label="Domain Rating">
          <span className="font-medium tabular-nums">
            {domain.domain_rating != null ? Math.round(domain.domain_rating) : "—"}
          </span>
        </FieldRow>
        <FieldRow label="Verwijzende domeinen">
          <span className="font-medium tabular-nums">{formatCount(domain.refdomains)}</span>
        </FieldRow>
        <FieldRow label="Organisch verkeer">
          <span className="font-medium tabular-nums">
            {domain.org_traffic != null ? `${formatCount(domain.org_traffic)} / mnd` : "—"}
          </span>
        </FieldRow>
        <FieldRow label="Zoekwoorden">
          <span className="font-medium tabular-nums">{formatCount(domain.org_keywords)}</span>
        </FieldRow>
      </div>
    </Card>
  )
}

function AiVisibilityCard({ scan, href }: { scan: LaunchScanDetail; href: string | null | undefined }) {
  const visibility = scan.proranktracker?.totals?.visibility ?? null
  return (
    <Card>
      <div className="flex items-baseline justify-between gap-3">
        <h3 className="text-[15px] font-semibold">AI-zichtbaarheid</h3>
        {visibility != null && (
          <span className="text-[15px] font-semibold tabular-nums">
            {visibility.toLocaleString("nl-NL", { maximumFractionDigits: 1 })} / 100
          </span>
        )}
      </div>
      <p className="mt-1 text-[13px] text-muted-foreground">
        Hoe vaak AI-zoekmachines deze klant noemen (ProRankTracker). Dit staat op een eigen pagina en niet meer als tab
        in de scan.
      </p>
      {href && (
        <Link
          href={href}
          className="mt-3 inline-flex items-center gap-1.5 text-[13px] font-medium hover:text-primary focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
        >
          AI-zichtbaarheid openen <ArrowRight className="size-4" aria-hidden="true" />
        </Link>
      )}
    </Card>
  )
}

// --- Rapport --------------------------------------------------------------------------------------------

/** Vanaf deze lengte (tekens) is het rapport ingeklapt: alleen het begin is zichtbaar. */
const REPORT_PREVIEW_CHARS = 600

function AgentSteps({ trace }: { trace: AgentTrace }) {
  const steps = trace.steps ?? []
  return (
    <Collapsible className="group/trace border-t">
      <CollapsibleTrigger className="flex w-full items-center justify-between gap-3 px-5 py-3 text-left text-[13px] text-muted-foreground hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none">
        <span>
          Agent-stappen: {steps.length} tool-aanroepen{trace.model ? ` · ${trace.model}` : ""} ·{" "}
          {formatCount((trace.usage?.input_tokens ?? 0) + (trace.usage?.output_tokens ?? 0))} tokens
        </span>
        <ChevronDown className="size-4 transition-transform group-data-[state=open]/trace:rotate-180" aria-hidden="true" />
      </CollapsibleTrigger>
      <CollapsibleContent>
        <ol className="space-y-2 border-t bg-[#f9fafb] px-5 py-3 text-xs dark:bg-muted/50">
          {steps.map((step, index) => (
            <li key={index} className="space-y-1">
              <p>
                <span className="font-mono font-semibold">{step.tool}</span>{" "}
                <span className="text-muted-foreground">{JSON.stringify(step.arguments)}</span>
              </p>
              <p className="line-clamp-2 font-mono break-all text-muted-foreground">{step.output_preview}</p>
            </li>
          ))}
        </ol>
      </CollapsibleContent>
    </Collapsible>
  )
}

function ReportCard({ scan }: { scan: LaunchScanDetail }) {
  const [open, setOpen] = useState(false)
  const trace = scan.agent_trace
  const stepCount = trace?.steps?.length ?? 0
  const written = scan.completed_at
    ? new Date(scan.completed_at).toLocaleDateString("nl-NL", { day: "numeric", month: "short", year: "numeric" })
    : null
  const hasMore = (scan.ai_summary?.length ?? 0) > REPORT_PREVIEW_CHARS
  const steps = stepCount > 0 && trace ? <AgentSteps trace={trace} /> : null

  return (
    <Card flush>
      <CardHeader
        title="Rapport van de nulmeting"
        description={
          scan.ai_summary
            ? [
                written ? `Geschreven door de AI-agent op ${written}` : "Geschreven door de AI-agent",
                stepCount > 0 ? plural(stepCount, "stap", "stappen") : null,
              ]
                .filter(Boolean)
                .join(" · ")
            : undefined
        }
      />
      {scan.ai_summary ? (
        <Collapsible open={open} onOpenChange={setOpen}>
          {/* Ingeklapt: alleen het begin, met een vervaging naar de knop eronder. */}
          <div className={cn("relative", hasMore && !open && "max-h-56 overflow-hidden")}>
            <article className="prose prose-sm max-w-none px-5 py-4 leading-6 dark:prose-invert">
              <ReactMarkdown>{scan.ai_summary}</ReactMarkdown>
            </article>
            {hasMore && !open && (
              <div className="pointer-events-none absolute inset-x-0 bottom-0 h-16 bg-gradient-to-t from-card to-transparent" aria-hidden="true" />
            )}
          </div>
          {hasMore ? (
            <>
              {/* Uitgeklapt: de rest van de tekst (hierboven) en de agent-stappen achter een tweede inklapper. */}
              <CollapsibleContent>{steps}</CollapsibleContent>
              <CollapsibleTrigger className="flex w-full items-center gap-1.5 border-t px-5 py-3 text-left text-[13px] font-medium hover:text-primary focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none">
                {open ? "Minder tonen" : "Hele rapport lezen"}
                <ChevronDown className={cn("size-4 transition-transform", open && "rotate-180")} aria-hidden="true" />
              </CollapsibleTrigger>
            </>
          ) : (
            steps
          )}
        </Collapsible>
      ) : (
        <>
          <p className="px-5 py-4 text-[13px] text-muted-foreground">
            {scan.status === "completed"
              ? "Er is geen AI-rapport gegenereerd (zie de meldingen van de scan)."
              : "Het rapport wordt geschreven zodra de scan klaar is."}
          </p>
          {steps}
        </>
      )}
    </Card>
  )
}

// --- Meer cijfers ---------------------------------------------------------------------------------------

function MoreFigures({ scan, stats }: { scan: LaunchScanDetail; stats: SummaryStats }) {
  const ahrefs = scan.ahrefs && hasAhrefsData(scan.ahrefs) ? scan.ahrefs : null
  const domain = ahrefs?.domain ?? {}
  const value = domain.org_cost != null ? Math.round(domain.org_cost / 100) : null
  const errors = errorPages(stats)

  return (
    <Collapsible className="group/more rounded-xl border bg-card">
      <CollapsibleTrigger className="flex w-full items-center justify-between gap-3 px-5 py-4 text-left focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none">
        <span>
          <span className="block text-[15px] font-semibold">Meer cijfers</span>
          <span className="block text-[13px] text-muted-foreground">
            Inventaris, Core Web Vitals, actiepunten{ahrefs ? " en Ahrefs" : ""} in detail.
          </span>
        </span>
        <ChevronDown className="size-4 shrink-0 transition-transform group-data-[state=open]/more:rotate-180" aria-hidden="true" />
      </CollapsibleTrigger>
      <CollapsibleContent>
        <div className="grid gap-x-10 gap-y-6 border-t px-5 py-4 md:grid-cols-2">
          <div>
            <SectionLabel className="pb-1">Inventaris</SectionLabel>
            <div className="divide-y">
              <FieldRow label="URL's gescand">
                {formatCount(stats.total_urls)}{" "}
                <span className="text-muted-foreground">
                  ({scan.discovery_source === "sitemap" ? "uit de sitemap" : "via crawl"})
                </span>
              </FieldRow>
              <FieldRow label="Indexeerbaar">{formatCount(stats.indexable)}</FieldRow>
              <FieldRow label="Niet indexeerbaar">{formatCount(stats.non_indexable)}</FieldRow>
              <FieldRow label="Fouten (4xx, 5xx of niet bereikbaar)">{formatCount(errors)}</FieldRow>
              <FieldRow label="Redirects">{formatCount(stats.redirects)}</FieldRow>
              <FieldRow label="HTTP/2">{pct(stats.http2_pages, stats.html_pages)}</FieldRow>
              <FieldRow label="Gem. scan-respons">
                {stats.avg_response_ms != null ? `${formatCount(stats.avg_response_ms)} ms` : "—"}
              </FieldRow>
              <FieldRow label="Title ontbreekt">{formatCount(stats.missing_title)}</FieldRow>
              <FieldRow label="Meta description ontbreekt">{formatCount(stats.missing_meta)}</FieldRow>
              <FieldRow label="H1 ontbreekt">{formatCount(stats.missing_h1)}</FieldRow>
              <FieldRow label="Meerdere H1's">{formatCount(stats.multiple_h1)}</FieldRow>
              <FieldRow label="Pagina's met kapotte links">{formatCount(stats.broken_link_pages)}</FieldRow>
              <FieldRow label="Afbeeldingen zonder alt">{formatCount(stats.images_missing_alt)}</FieldRow>
            </div>
          </div>

          <div className="space-y-6">
            <div>
              <SectionLabel className="pb-1">Core Web Vitals (mobiel)</SectionLabel>
              {stats.cwv.measured === 0 ? (
                <p className="py-2 text-[13px] text-muted-foreground">Er zijn geen Core Web Vitals gemeten.</p>
              ) : (
                <div className="divide-y">
                  <FieldRow label="Gemeten">{formatCount(stats.cwv.measured)}</FieldRow>
                  <FieldRow label="Gem. performancescore">{stats.cwv.avg_performance_score ?? "—"}</FieldRow>
                  <FieldRow label="Goed">{formatCount(stats.cwv.good)}</FieldRow>
                  <FieldRow label="Verbeteren">{formatCount(stats.cwv.needs_improvement)}</FieldRow>
                  <FieldRow label="Slecht">{formatCount(stats.cwv.poor)}</FieldRow>
                </div>
              )}
            </div>

            <div>
              <SectionLabel className="pb-1">Actiepunten bij de scan (alle statussen)</SectionLabel>
              <div className="divide-y">
                <FieldRow label="Totaal">{formatCount(stats.issues.total)}</FieldRow>
                <FieldRow label="Hoog">{formatCount(stats.issues.by_severity.hoog ?? 0)}</FieldRow>
                <FieldRow label="Middel">{formatCount(stats.issues.by_severity.middel ?? 0)}</FieldRow>
                <FieldRow label="Laag">{formatCount(stats.issues.by_severity.laag ?? 0)}</FieldRow>
              </div>
            </div>

            {ahrefs && (
              <div>
                <SectionLabel className="pb-1">Ahrefs</SectionLabel>
                <div className="divide-y">
                  <FieldRow label="Backlinks">{formatCount(domain.backlinks)}</FieldRow>
                  <FieldRow label="Waarde organisch verkeer">
                    {value != null ? `circa $${formatCount(value)} / mnd` : "—"}
                  </FieldRow>
                  <FieldRow label="Zoekwoorden in de top 3">{formatCount(domain.org_keywords_1_3)}</FieldRow>
                  <FieldRow label="Pagina's met verkeer">{formatCount(ahrefs.pages_with_traffic)}</FieldRow>
                  <FieldRow label="Pagina's met backlinks">{formatCount(ahrefs.pages_with_backlinks)}</FieldRow>
                  <FieldRow label="URL's met waarde die niet werken">
                    <span className={cn(ahrefs.lost_value_urls > 0 && "text-red-700 dark:text-red-400")}>
                      {formatCount(ahrefs.lost_value_urls)}
                    </span>
                  </FieldRow>
                  <FieldRow label="URL's niet in de crawl">{formatCount(ahrefs.extra_urls)}</FieldRow>
                </div>
                <p className="pt-2 text-[11px] text-muted-foreground">
                  Ahrefs · {ahrefs.target} · {ahrefs.country.toUpperCase()} · data van{" "}
                  {new Date(ahrefs.fetched_at).toLocaleDateString("nl-NL", {
                    day: "numeric",
                    month: "short",
                    year: "numeric",
                  })}{" "}
                  ·{" "}
                  {ahrefs.reused_from
                    ? "overgenomen van de vorige scan (0 units)"
                    : `${formatCount(ahrefs.units)} API-units`}
                </p>
              </div>
            )}
          </div>
        </div>
      </CollapsibleContent>
    </Collapsible>
  )
}

// --- Tegels ---------------------------------------------------------------------------------------------

/** Tegel als knop naar de bijbehorende tab; de tekst van de tegel is ook de naam van de knop. */
function TileButton({ onClick, children }: { onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="block min-w-0 rounded-xl text-left transition-colors hover:[&>div]:border-foreground/25 focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
    >
      {children}
    </button>
  )
}

/** Tab Overzicht van fase 1: tegels, eerst oppakken, per blok, Ahrefs, AI-zichtbaarheid, rapport en meer cijfers. */
export function OverviewTab({ scan, facets, onOpenIssues, onOpenTab, aiVisibilityHref }: OverviewTabProps) {
  const stats = scan.summary_stats
  const severities = facets ? sumSeverities(facets.groups) : null
  const aiCounts = scan.ai_checks ? countAiChecks(scan.ai_checks) : null
  const ahrefs = scan.ahrefs && hasAhrefsData(scan.ahrefs) ? scan.ahrefs : null

  return (
    <div className="space-y-5">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {facets && severities ? (
          <TileButton onClick={() => onOpenIssues({})}>
            <Tile
              className="h-full"
              label="Open actiepunten"
              value={formatCount(facets.open)}
              hint={`${formatCount(severities.hoog)} hoog · ${formatCount(severities.middel)} middel · ${formatCount(severities.laag)} laag`}
            />
          </TileButton>
        ) : stats ? (
          <TileButton onClick={() => onOpenTab("issues")}>
            <Tile
              className="h-full"
              label="Actiepunten"
              value={formatCount(stats.issues.total)}
              hint={`${formatCount(stats.issues.by_severity.hoog ?? 0)} hoog · ${formatCount(stats.issues.by_severity.middel ?? 0)} middel · ${formatCount(stats.issues.by_severity.laag ?? 0)} laag`}
            />
          </TileButton>
        ) : null}

        {stats && (
          <TileButton onClick={() => onOpenTab("pages")}>
            <Tile
              className="h-full"
              label="Pagina's"
              value={formatCount(stats.total_urls)}
              hint={`${formatCount(stats.indexable)} indexeerbaar · ${formatCount(errorPages(stats))} met een fout`}
            />
          </TileButton>
        )}

        {stats && (
          <TileButton onClick={() => onOpenTab("pages", "snelheid")}>
            {stats.cwv.measured === 0 ? (
              <Tile className="h-full" label="Core Web Vitals (mobiel)" value="—" hint="Er zijn geen metingen gedaan." />
            ) : (
              <Tile
                className="h-full"
                label="Core Web Vitals (mobiel)"
                value={`${formatCount(stats.cwv.good)} van ${formatCount(stats.cwv.measured)} goed`}
                hint={`${formatCount(stats.cwv.needs_improvement)} verbeteren · ${formatCount(stats.cwv.poor)} slecht`}
              />
            )}
          </TileButton>
        )}

        <TileButton onClick={() => onOpenTab("ai")}>
          {scan.ai_checks && aiCounts ? (
            <Tile
              className="h-full"
              label="AI-vindbaarheid"
              value={`${scan.ai_checks.score} / 100`}
              hint={`${aiCounts.ok} in orde · ${aiCounts.warning} aandacht · ${aiCounts.error} fout`}
            />
          ) : (
            <Tile className="h-full" label="AI-vindbaarheid" value="—" hint="Nog niet gecontroleerd." />
          )}
        </TileButton>
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,24rem)]">
        <div className="min-w-0 space-y-5">
          {facets && <FirstToTackle facets={facets} onOpenIssues={onOpenIssues} />}
          <ReportCard key={scan.id} scan={scan} />
        </div>
        <div className="min-w-0 space-y-5">
          {facets && <OpenPerBlock facets={facets} onOpenIssues={onOpenIssues} />}
          {ahrefs && <AuthorityCard data={ahrefs} />}
          <AiVisibilityCard scan={scan} href={aiVisibilityHref} />
        </div>
      </div>

      {stats && <MoreFigures scan={scan} stats={stats} />}
    </div>
  )
}
