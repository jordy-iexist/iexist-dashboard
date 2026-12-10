"use client"

import { ArrowRight, ChevronRight } from "lucide-react"
import { useEffect, useState } from "react"

import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import {
  AiChangeText,
  aiStatusText,
  BingCrawlIssueList,
  BingSitemapList,
  formatGscValue,
  formatSpan,
  formatSpanDay,
  gscCoverageText,
  GscNotIndexedList,
  GscRichResultsList,
  GscSitemapList,
  pathOf,
} from "@/components/livegang/QuarterlyDetails"
import { formatNumber } from "@/components/livegang/comparison-parts"
import {
  baseLabel,
  bingMissingConnection,
  bingStateLabel,
  dayLabel,
  newPagesDetails,
  plural,
  signed,
} from "@/components/livegang/scan/quarterly-logic"
import { Card, CardHeader } from "@/components/livegang/scan/ui"
import {
  CATEGORY_LABELS,
  formatDateTime,
  type GscMovers,
  type QuarterlyBingWebmaster,
  type QuarterlyChecklist,
  type QuarterlyComparison,
  type QuarterlySearchConsole,
} from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

// Tab Vergelijking van fase 4: zijlijst per onderdeel en een kaart per onderdeel. Rustig: verschillen als
// tekst ("+4", "−12"), alleen rood als het slechter werd.

const SECTIONS = [
  { key: "samenvatting", label: "Samenvatting" },
  { key: "ai", label: "AI-vindbaarheid" },
  { key: "posities", label: "Posities" },
  { key: "search-console", label: "Search Console" },
  { key: "bing", label: "Bing Webmaster" },
  { key: "backlinks", label: "Backlinks" },
  { key: "actiepunten", label: "Actiepunten per type" },
] as const

type SectionKey = (typeof SECTIONS)[number]["key"]

const sectionId = (key: SectionKey) => `vergelijking-${key}`

const RANKING_LIMIT = 10
const MOVERS_LIMIT = 10

// --- bouwstenen ----------------------------------------------------------------------------------------

/** Verschil als tekst met teken; rood als het slechter werd, anders gewoon. */
function DeltaText({
  value,
  higherIsBetter = true,
  digits = 0,
  suffix,
}: {
  value: number | null | undefined
  higherIsBetter?: boolean
  digits?: number
  suffix?: React.ReactNode
}) {
  if (value == null) return <span className="text-muted-foreground">—</span>
  const worse = value !== 0 && value > 0 !== higherIsBetter
  return (
    <span className={cn(value === 0 && "text-muted-foreground", worse && "text-red-700 dark:text-red-400")}>
      {signed(value, digits)}
      {suffix}
    </span>
  )
}

/** Procentueel verschil "(−18%)" achter een verschil. */
function pctSuffix(pct: number | null | undefined) {
  if (pct == null) return null
  return ` (${signed(pct, 1)}%)`
}

const TH = "px-5 py-2 text-left text-xs font-medium text-muted-foreground first:pl-5 last:pr-5"
const TH_R = "px-3 py-2 text-right text-xs font-medium text-muted-foreground last:pr-5"
const TD = "border-t px-5 py-2.5 align-top first:pl-5 last:pr-5"
const TD_R = "border-t px-3 py-2.5 text-right align-top tabular-nums last:pr-5"

/** Tabel zonder eigen rand, voor in een kaart (`Card flush`). */
function CardTable({ head, children }: { head: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[13px]">
        <thead className="bg-[#f9fafb] dark:bg-muted/40">{head}</thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  )
}

/** Cijfers naast elkaar met een scheidingslijn (samenvatting, posities). */
function NumberRow({ cells }: { cells: { label: string; value: React.ReactNode; hint?: React.ReactNode }[] }) {
  return (
    <div className="grid grid-cols-2 gap-y-4 px-5 py-4 sm:grid-cols-3 xl:grid-flow-col xl:auto-cols-fr xl:grid-cols-none">
      {cells.map((cell, index) => (
        <div key={cell.label} className={cn("min-w-0 pr-4", index > 0 && "xl:border-l xl:pl-4")}>
          <p className="text-xs text-muted-foreground">{cell.label}</p>
          <p className="mt-0.5 text-xl font-semibold tabular-nums">{cell.value}</p>
          {cell.hint && <p className="mt-0.5 truncate text-xs text-muted-foreground">{cell.hint}</p>}
        </div>
      ))}
    </div>
  )
}

/** Regel die een onderdeel in- en uitklapt (stijgers/dalers, sitemaps, actiepunten per type). */
function FoldRow({ title, children, defaultOpen = false }: { title: React.ReactNode; children: React.ReactNode; defaultOpen?: boolean }) {
  return (
    <Collapsible defaultOpen={defaultOpen} className="group/fold border-t">
      <CollapsibleTrigger className="flex w-full items-center gap-3 px-5 py-3 text-left text-[13px] hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none">
        <span className="min-w-0 flex-1">{title}</span>
        <ChevronRight
          className="size-4 shrink-0 text-muted-foreground transition-transform group-data-[state=open]/fold:rotate-90"
          aria-hidden="true"
        />
      </CollapsibleTrigger>
      <CollapsibleContent className="border-t bg-[#fcfcfd] dark:bg-muted/20">{children}</CollapsibleContent>
    </Collapsible>
  )
}

function Section({ id, children }: { id: SectionKey; children: React.ReactNode }) {
  return (
    <div id={sectionId(id)} className="scroll-mt-4">
      {children}
    </div>
  )
}

// --- onderdelen ----------------------------------------------------------------------------------------

function SummaryCard({ checklist, comparison, base }: { checklist: QuarterlyChecklist; comparison: QuarterlyComparison; base: string }) {
  const { ai, issues, pages } = comparison
  const aiDelta = ai.before != null && ai.after != null ? ai.after - ai.before : null
  const broken = newPagesDetails(checklist)?.broken ?? []
  const baseDate = dayLabel(comparison.base?.completed_at)
  const baseText = comparison.base?.phase === 4 ? "de kwartaalscan" : "de nulmeting"
  return (
    <Card flush>
      <CardHeader
        title={`${checklist.period_label} t.o.v. ${base}`}
        description={`Basis: ${baseText}${baseDate ? ` van ${baseDate}` : ""}`}
      />
      <NumberRow
        cells={[
          {
            label: "AI-vindbaarheid",
            value: ai.after ?? "—",
            hint:
              ai.before != null ? (
                <>
                  <DeltaText value={aiDelta} /> · was {ai.before}
                </>
              ) : undefined,
          },
          {
            label: "Problemen op de site",
            value: formatNumber(issues.after),
            hint: (
              <span title={issues.not_compared ? `Excl. ${issues.not_compared} uit nieuwe controles` : undefined}>
                <DeltaText value={issues.after - issues.before} higherIsBetter={false} /> · was {formatNumber(issues.before)}
              </span>
            ),
          },
          { label: "Pagina's", value: formatNumber(pages.after), hint: `was ${formatNumber(pages.before)}` },
          { label: "Nieuwe pagina's", value: formatNumber(pages.new) },
          { label: "Niet meer gevonden", value: formatNumber(pages.removed) },
          {
            label: "Nu kapot",
            value: formatNumber(pages.broken),
            hint:
              broken.length > 0 ? (
                <span className="text-red-700 dark:text-red-400" title={broken.map((b) => b.path).join("\n")}>
                  {broken[0].path}
                  {broken.length > 1 ? ` +${broken.length - 1}` : ""}
                </span>
              ) : undefined,
          },
        ]}
      />
    </Card>
  )
}

function AiCard({ comparison, base, current }: { comparison: QuarterlyComparison; base: string; current: string }) {
  const checks = comparison.ai.checks
  const changed = checks.filter((c) => c.change !== "same")
  const same = checks.length - changed.length
  return (
    <Card flush>
      <CardHeader
        title="AI-vindbaarheid"
        description={
          changed.length
            ? `Alleen de controles die veranderden; ${plural(same, "bleef", "bleven")} gelijk`
            : checks.length
              ? `Geen veranderingen: alle ${checks.length} controles bleven gelijk`
              : "Geen AI-controles in deze scan"
        }
        divider={changed.length > 0}
      />
      {changed.length > 0 && (
        <CardTable
          head={
            <tr>
              <th scope="col" className={TH}>Controle</th>
              <th scope="col" className={TH}>{base}</th>
              <th scope="col" className={TH}>{current}</th>
              <th scope="col" className={TH}>Verandering</th>
            </tr>
          }
        >
          {changed.map((check) => (
            <tr key={check.key}>
              <td className={TD}>
                <p>{check.label}</p>
                {check.message && <p className="text-xs text-muted-foreground">{check.message}</p>}
              </td>
              <td className={TD}>{aiStatusText(check.before)}</td>
              <td className={cn(TD, check.change === "worse" && "text-red-700 dark:text-red-400")}>{aiStatusText(check.after)}</td>
              <td className={cn(TD, "whitespace-nowrap")}>
                <AiChangeText change={check.change} />
              </td>
            </tr>
          ))}
        </CardTable>
      )}
    </Card>
  )
}

function RankingsCard({ comparison, base, current }: { comparison: QuarterlyComparison; base: string; current: string }) {
  const rankings = comparison.rankings
  const [all, setAll] = useState(false)
  if (!rankings) {
    return (
      <Card flush>
        <CardHeader
          title="Posities (SEO-tracker)"
          description="Geen posities: voor deze klant worden geen zoekwoorden gevolgd in de SEO-tracker."
          divider={false}
        />
      </Card>
    )
  }
  const rows = all ? rankings.rows : rankings.rows.slice(0, RANKING_LIMIT)
  const last = dayLabel(rankings.last_checked_at)
  return (
    <Card flush>
      <CardHeader title="Posities (SEO-tracker)" description={last ? `Laatste meting op ${last}` : undefined} />
      <NumberRow
        cells={[
          { label: "Zoekwoorden", value: formatNumber(rankings.keywords) },
          { label: "In top 3", value: formatNumber(rankings.top3) },
          { label: "In top 10", value: formatNumber(rankings.top10) },
          { label: "Gestegen", value: formatNumber(rankings.improved) },
          { label: "Gedaald", value: formatNumber(rankings.declined) },
        ]}
      />
      {rankings.compared === 0 && (
        <p className="border-t px-5 py-3 text-xs text-muted-foreground">
          Er zijn geen metingen van vóór {base} om mee te vergelijken.
        </p>
      )}
      {rows.length > 0 && (
        <CardTable
          head={
            <tr>
              <th scope="col" className={TH}>Zoekwoord</th>
              <th scope="col" className={TH_R}>{base}</th>
              <th scope="col" className={TH_R}>{current}</th>
              <th scope="col" className={TH_R}>Verschil</th>
              <th scope="col" className={TH}>Pagina</th>
            </tr>
          }
        >
          {rows.map((row) => (
            <tr key={row.keyword}>
              <td className={TD}>{row.keyword}</td>
              <td className={TD_R}>{row.before ?? ">100"}</td>
              <td className={TD_R}>{row.after ?? ">100"}</td>
              <td className={TD_R}>
                {row.before == null && row.after != null ? <span className="text-muted-foreground">nieuw</span> : <DeltaText value={row.delta} />}
              </td>
              <td className={cn(TD, "max-w-64 truncate")}>
                {row.url ? (
                  <a href={row.url} target="_blank" rel="noreferrer noopener" className="hover:underline" title={row.url}>
                    {pathOf(row.url)}
                  </a>
                ) : (
                  <span className="text-muted-foreground">—</span>
                )}
              </td>
            </tr>
          ))}
        </CardTable>
      )}
      {rankings.rows.length > RANKING_LIMIT && (
        <button
          type="button"
          onClick={() => setAll((v) => !v)}
          className="w-full border-t px-5 py-3 text-left text-[13px] font-medium hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none"
        >
          {all ? "Minder tonen" : `Alle ${formatNumber(rankings.rows.length)} zoekwoorden tonen`}
        </button>
      )}
    </Card>
  )
}

function MoversTable({ title, rows, isUrl }: { title: string; rows: GscMovers["risers"]; isUrl: boolean }) {
  if (!rows.length) return null
  return (
    <div className="min-w-0">
      <p className="px-5 pt-3 pb-1 text-xs font-medium text-muted-foreground">{title}</p>
      <CardTable
        head={
          <tr>
            <th scope="col" className={TH}>{isUrl ? "Pagina" : "Zoekopdracht"}</th>
            <th scope="col" className={TH_R}>Vorige</th>
            <th scope="col" className={TH_R}>Nu</th>
            <th scope="col" className={TH_R}>Verschil</th>
            <th scope="col" className={TH_R}>Positie</th>
          </tr>
        }
      >
        {rows.slice(0, MOVERS_LIMIT).map((row) => (
          <tr key={row.key}>
            <td className={cn(TD, "max-w-72 truncate")}>
              {isUrl ? (
                <a href={row.key} target="_blank" rel="noreferrer noopener" className="hover:underline" title={row.key}>
                  {pathOf(row.key)}
                </a>
              ) : (
                row.key
              )}
            </td>
            <td className={TD_R}>{formatNumber(row.clicks_prev)}</td>
            <td className={TD_R}>{formatNumber(row.clicks)}</td>
            <td className={TD_R}>
              <DeltaText value={row.delta} />
            </td>
            <td className={TD_R}>{formatNumber(row.position, 1)}</td>
          </tr>
        ))}
      </CardTable>
    </div>
  )
}

function MoversFold({ title, movers, isUrl, source }: { title: string; movers: GscMovers; isUrl: boolean; source: string }) {
  if (!movers.fallers.length && !movers.risers.length) return null
  return (
    <FoldRow title={title}>
      <div className="pb-3">
        <MoversTable title={`Grootste dalers in klikken (${source})`} rows={movers.fallers} isUrl={isUrl} />
        <MoversTable title={`Grootste stijgers in klikken (${source})`} rows={movers.risers} isUrl={isUrl} />
      </div>
    </FoldRow>
  )
}

function SearchConsoleCard({ gsc, onOpenSettings }: { gsc: QuarterlySearchConsole | null | undefined; onOpenSettings: () => void }) {
  if (!gsc) {
    return (
      <Card flush>
        <CardHeader
          title="Search Console (Google)"
          description="Geen Search Console-data in deze scan: de koppeling ontbreekt of er is geen property voor dit domein gevonden."
          divider={false}
          aside={<SettingsLink onClick={onOpenSettings} />}
        />
      </Card>
    )
  }
  const notIndexed = gsc.inspection?.not_indexed ?? []
  const richResults = gsc.inspection?.rich_results ?? []
  const sitemapProblems = gsc.sitemaps?.rows.filter((s) => s.errors || s.warnings) ?? []
  const indexTitle = [
    "Sitemaps en indexstatus",
    notIndexed.length ? `${notIndexed.length} niet geïndexeerd` : null,
    gsc.sitemaps?.with_errors ? plural(gsc.sitemaps.with_errors, "sitemap met fouten", "sitemaps met fouten") : null,
  ]
    .filter(Boolean)
    .join(" · ")
  return (
    <Card flush>
      <CardHeader
        title="Search Console (Google)"
        description={`${gsc.property} · ${formatSpan(gsc.period)} t.o.v. de ${gsc.previous.days} dagen ervoor`}
      />
      {gsc.has_performance ? (
        <CardTable
          head={
            <tr>
              <th scope="col" className={TH}>Cijfer</th>
              <th scope="col" className={TH_R}>Vorige</th>
              <th scope="col" className={TH_R}>Deze periode</th>
              <th scope="col" className={TH_R}>Verschil</th>
              <th scope="col" className={TH_R}>Vorig jaar</th>
            </tr>
          }
        >
          {gsc.metrics.map((metric) => {
            // CTR-verschil in procentpunten; de overige cijfers in hun eigen eenheid. Bij positie is lager beter.
            const delta = metric.delta == null ? null : metric.key === "ctr" ? metric.delta * 100 : metric.delta
            const counts = metric.key === "clicks" || metric.key === "impressions"
            return (
              <tr key={metric.key}>
                <td className={TD}>{metric.label}</td>
                <td className={TD_R}>{formatGscValue(metric.key, metric.before)}</td>
                <td className={TD_R}>{formatGscValue(metric.key, metric.after)}</td>
                <td className={TD_R}>
                  <DeltaText
                    value={delta}
                    higherIsBetter={metric.key !== "position"}
                    digits={metric.key === "ctr" || metric.key === "position" ? 1 : 0}
                    suffix={counts ? pctSuffix(metric.pct) : null}
                  />
                </td>
                <td className={TD_R}>{formatGscValue(metric.key, metric.last_year)}</td>
              </tr>
            )
          })}
        </CardTable>
      ) : (
        <p className="px-5 py-3 text-[13px] text-muted-foreground">De prestatiecijfers konden niet worden opgehaald (zie de meldingen van de scan).</p>
      )}
      <MoversFold title="Zoekopdrachten: grootste dalers en stijgers" movers={gsc.queries} isUrl={false} source="Google" />
      <MoversFold title="Pagina's: grootste dalers en stijgers" movers={gsc.pages} isUrl source="Google" />
      {(gsc.sitemaps || gsc.inspection) && (
        <FoldRow title={indexTitle}>
          <div className="space-y-4 px-5 py-4 text-[13px]">
            {gsc.sitemaps && (
              <div className="space-y-2">
                <p>
                  <span className="font-medium">Sitemaps:</span>{" "}
                  {gsc.sitemaps.total === 0
                    ? "er is geen sitemap ingediend in Search Console."
                    : `${gsc.sitemaps.total} ingediend, ${gsc.sitemaps.with_errors} met fouten, ${gsc.sitemaps.with_warnings} met waarschuwingen.`}
                </p>
                <GscSitemapList rows={sitemapProblems} />
              </div>
            )}
            {gsc.inspection && (
              <div className="space-y-2">
                <p>
                  <span className="font-medium">URL-inspectie:</span> {gscCoverageText(gsc.inspection)}
                </p>
                <GscNotIndexedList rows={notIndexed} />
              </div>
            )}
            {richResults.length > 0 && (
              <div className="space-y-2">
                <p>
                  <span className="font-medium">Rich results:</span> {richResults.filter((r) => r.errors > 0).length} pagina&apos;s
                  met fouten, {richResults.filter((r) => r.errors === 0).length} met alleen waarschuwingen.
                </p>
                <GscRichResultsList rows={richResults} />
              </div>
            )}
          </div>
        </FoldRow>
      )}
    </Card>
  )
}

function SettingsLink({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="inline-flex shrink-0 items-center gap-1.5 self-center text-[13px] font-medium hover:text-primary focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
    >
      Koppelen in Instellingen <ArrowRight className="size-4" aria-hidden="true" />
    </button>
  )
}

function BingCard({
  bing,
  comparison,
  onOpenSettings,
}: {
  bing: QuarterlyBingWebmaster | null | undefined
  comparison: QuarterlyComparison
  onOpenSettings: () => void
}) {
  if (!bing) {
    return (
      <Card flush>
        <CardHeader
          title="Bing Webmaster"
          description="Deze scan is van vóór de Bing-koppeling: er is geen Bing-data."
          divider={false}
        />
      </Card>
    )
  }
  if (bing.state !== "ok" || !bing.has_data) {
    return (
      <Card flush>
        <CardHeader
          title="Bing Webmaster"
          description={
            bing.state === "ok"
              ? (bing.message ?? "De site staat in Bing Webmaster Tools, maar Bing heeft nog geen data. Scan later opnieuw.")
              : `${bingStateLabel(bing.state)}${bing.message ? `: ${bing.message}` : " voor deze klant"}`
          }
          divider={false}
          aside={bingMissingConnection(comparison) || bing.state === "not_configured" ? <SettingsLink onClick={onOpenSettings} /> : undefined}
        />
      </Card>
    )
  }
  const index = bing.index
  const inIndex = index?.in_index
  const status = (index?.status ?? []).filter((row) => row.value)
  const issues = bing.crawl_issues
  const sitemaps = bing.sitemaps
  return (
    <Card flush>
      <CardHeader
        title="Bing Webmaster"
        description={[
          bing.site,
          bing.period && bing.previous ? `${formatSpan(bing.period)} t.o.v. de ${bing.previous.days} dagen ervoor` : null,
          "ChatGPT Search en Copilot gebruiken de Bing-index",
        ]
          .filter(Boolean)
          .join(" · ")}
      />
      {index && inIndex && (
        <NumberRow
          cells={[
            {
              label: "Pagina's in Bing-index",
              value: formatNumber(inIndex.after),
              hint:
                inIndex.before != null ? (
                  <>
                    <DeltaText value={inIndex.delta} /> · was {formatNumber(inIndex.before)}
                    {inIndex.before_source === "base" ? " in de vorige ronde" : ""}
                  </>
                ) : undefined,
            },
            { label: "Gecrawld in de periode", value: formatNumber(index.crawled_pages) },
            { label: "Inkomende links", value: formatNumber(index.in_links) },
            {
              label: "URL's met crawlfout",
              value: issues ? (
                <span className={cn(issues.total > 0 && "text-red-700 dark:text-red-400")}>{formatNumber(issues.total)}</span>
              ) : (
                "—"
              ),
            },
          ]}
        />
      )}
      {status.length > 0 && (
        <p className="border-t px-5 py-3 text-xs text-muted-foreground">
          Crawlstatus{index?.date ? ` op ${formatSpanDay(index.date)}` : ""}:{" "}
          {status.map((row) => `${row.label} ${formatNumber(row.value)}`).join(" · ")}
        </p>
      )}
      {bing.has_performance && bing.metrics ? (
        <CardTable
          head={
            <tr>
              <th scope="col" className={TH}>Cijfer</th>
              <th scope="col" className={TH_R}>Vorige</th>
              <th scope="col" className={TH_R}>Deze periode</th>
              <th scope="col" className={TH_R}>Verschil</th>
            </tr>
          }
        >
          {bing.metrics.map((metric) => {
            const delta = metric.delta == null ? null : metric.key === "ctr" ? metric.delta * 100 : metric.delta
            return (
              <tr key={metric.key}>
                <td className={TD}>{metric.label}</td>
                <td className={TD_R}>{formatGscValue(metric.key, metric.before)}</td>
                <td className={TD_R}>{formatGscValue(metric.key, metric.after)}</td>
                <td className={TD_R}>
                  <DeltaText value={delta} digits={metric.key === "ctr" ? 1 : 0} suffix={metric.key !== "ctr" ? pctSuffix(metric.pct) : null} />
                </td>
              </tr>
            )
          })}
        </CardTable>
      ) : (
        <p className="border-t px-5 py-3 text-[13px] text-muted-foreground">Bing heeft voor deze periode geen klikken en vertoningen.</p>
      )}
      {bing.queries && bing.queries.top.length > 0 && (
        <FoldRow title="Zoekopdrachten en pagina's met de meeste klikken in Bing">
          <div className="pb-3">
            <MoversTable title="Zoekopdrachten" rows={bing.queries.top} isUrl={false} />
            {bing.pages && <MoversTable title="Pagina's" rows={bing.pages.top} isUrl />}
          </div>
        </FoldRow>
      )}
      {bing.queries && <MoversFold title="Zoekopdrachten in Bing: grootste dalers en stijgers" movers={bing.queries} isUrl={false} source="Bing" />}
      {(sitemaps || (issues && issues.rows.length > 0)) && (
        <FoldRow
          title={[
            "Sitemaps en crawlfouten",
            sitemaps?.with_errors ? plural(sitemaps.with_errors, "sitemap met fouten", "sitemaps met fouten") : null,
            issues?.total ? plural(issues.total, "URL met crawlfout", "URL's met crawlfout") : null,
          ]
            .filter(Boolean)
            .join(" · ")}
        >
          <div className="space-y-4 px-5 py-4 text-[13px]">
            {sitemaps && (
              <div className="space-y-2">
                <p>
                  <span className="font-medium">Sitemaps:</span>{" "}
                  {sitemaps.total === 0
                    ? "er is geen sitemap ingediend in Bing Webmaster Tools."
                    : `${sitemaps.total} ingediend, ${sitemaps.with_errors} met fouten.`}
                </p>
                <BingSitemapList rows={sitemaps.rows} />
              </div>
            )}
            {issues && issues.rows.length > 0 && (
              <div className="space-y-2">
                <p>
                  <span className="font-medium">Crawlfouten:</span> Bing meldt {issues.total} {issues.total === 1 ? "URL" : "URL's"} met
                  een probleem.
                </p>
                <BingCrawlIssueList rows={issues.rows} />
              </div>
            )}
          </div>
        </FoldRow>
      )}
    </Card>
  )
}

function BacklinksCard({ comparison, base, current }: { comparison: QuarterlyComparison; base: string; current: string }) {
  const ahrefs = comparison.ahrefs
  if (!ahrefs) {
    return (
      <Card flush>
        <CardHeader title="Backlinks & autoriteit (Ahrefs)" description="Geen Ahrefs-data in deze of de vorige scan." divider={false} />
      </Card>
    )
  }
  const fetched = dayLabel(ahrefs.fetched_after)
  return (
    <Card flush>
      <CardHeader title="Backlinks & autoriteit (Ahrefs)" description={fetched ? `Opgehaald op ${fetched}` : undefined} />
      {ahrefs.same_snapshot && (
        <p className="border-b px-5 py-3 text-xs text-muted-foreground">
          Dezelfde Ahrefs-meting als {base} ({formatDateTime(ahrefs.fetched_after)}): de data is hergebruikt binnen de bewaartermijn,
          dus er is nog geen verschil te zien.
        </p>
      )}
      <CardTable
        head={
          <tr>
            <th scope="col" className={TH}>Cijfer</th>
            <th scope="col" className={TH_R}>{base}</th>
            <th scope="col" className={TH_R}>{current}</th>
            <th scope="col" className={TH_R}>Verschil</th>
          </tr>
        }
      >
        {ahrefs.metrics.map((metric) => (
          <tr key={metric.key}>
            <td className={TD}>{metric.label}</td>
            <td className={TD_R}>{formatNumber(metric.before, 1)}</td>
            <td className={TD_R}>{formatNumber(metric.after, 1)}</td>
            <td className={TD_R}>
              <DeltaText value={metric.delta} digits={1} />
            </td>
          </tr>
        ))}
      </CardTable>
      {!!ahrefs.lost_value_urls && (
        <p className="border-t px-5 py-3 text-xs text-muted-foreground">
          {ahrefs.lost_value_urls} pagina&apos;s met verkeer of backlinks werken niet meer (zie de Checklist).
        </p>
      )}
    </Card>
  )
}

function IssuesCard({ comparison, base, current }: { comparison: QuarterlyComparison; base: string; current: string }) {
  const rows = comparison.issues.rows.filter((r) => r.comparable === false || r.delta !== 0)
  const newChecks = rows.filter((r) => r.comparable === false || r.before == null).length
  const changed = rows.length - newChecks
  const summary = [
    changed ? plural(changed, "type veranderd", "typen veranderd") : "Geen typen veranderd",
    newChecks ? plural(newChecks, "nieuwe controle zonder vorige meting", "nieuwe controles zonder vorige meting") : null,
  ]
    .filter(Boolean)
    .join(" · ")
  return (
    <Card flush className="overflow-hidden">
      <Collapsible className="group/issues">
        <CollapsibleTrigger
          disabled={rows.length === 0}
          className="flex w-full items-center gap-3 px-5 py-4 text-left hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none disabled:cursor-default disabled:hover:bg-transparent"
        >
          <span className="min-w-0 flex-1">
            <span className="block text-[15px] font-semibold">Actiepunten per type</span>
            <span className="mt-0.5 block text-[13px] text-muted-foreground">{summary}</span>
          </span>
          {rows.length > 0 && (
            <ChevronRight
              className="size-4 shrink-0 text-muted-foreground transition-transform group-data-[state=open]/issues:rotate-90"
              aria-hidden="true"
            />
          )}
        </CollapsibleTrigger>
        <CollapsibleContent className="border-t">
          <CardTable
            head={
              <tr>
                <th scope="col" className={TH}>Type</th>
                <th scope="col" className={TH}>Categorie</th>
                <th scope="col" className={TH_R}>{base}</th>
                <th scope="col" className={TH_R}>{current}</th>
                <th scope="col" className={TH_R}>Verschil</th>
              </tr>
            }
          >
            {rows.map((row) => {
              const isNew = row.comparable === false || row.before == null
              return (
                <tr key={row.issue_type}>
                  <td className={TD}>{row.label}</td>
                  <td className={cn(TD, "text-xs text-muted-foreground")}>{CATEGORY_LABELS[row.category] ?? row.category}</td>
                  <td className={TD_R}>{isNew ? <NewCheck base={base} /> : row.before}</td>
                  <td className={TD_R}>{row.after}</td>
                  <td className={TD_R}>{isNew ? <NewCheck base={base} /> : <DeltaText value={row.delta} higherIsBetter={false} />}</td>
                </tr>
              )
            })}
          </CardTable>
        </CollapsibleContent>
      </Collapsible>
    </Card>
  )
}

function NewCheck({ base }: { base: string }) {
  return (
    <span className="text-xs text-muted-foreground" title={`De scan van ${base} deed deze controle nog niet, of mat hem op een andere manier`}>
      nieuwe controle
    </span>
  )
}

// --- zijlijst ------------------------------------------------------------------------------------------

function SubNav({ active, onSelect }: { active: SectionKey; onSelect: (key: SectionKey) => void }) {
  return (
    <nav aria-label="Onderdelen van de vergelijking" className="lg:sticky lg:top-4">
      <Card flush className="p-2">
        <ul className="flex flex-wrap gap-1 lg:block lg:space-y-0.5">
          {SECTIONS.map((section) => (
            <li key={section.key}>
              <button
                type="button"
                aria-current={active === section.key ? "true" : undefined}
                onClick={() => onSelect(section.key)}
                className={cn(
                  "w-full rounded-lg px-3 py-2 text-left text-[13px] transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
                  active === section.key ? "bg-muted font-medium" : "text-muted-foreground hover:bg-muted/60 hover:text-foreground"
                )}
              >
                {section.label}
              </button>
            </li>
          ))}
        </ul>
      </Card>
    </nav>
  )
}

/** Het onderdeel dat bovenaan in beeld staat, voor de markering in de zijlijst. */
function useActiveSection(): [SectionKey, (key: SectionKey) => void] {
  const [active, setActive] = useState<SectionKey>("samenvatting")
  useEffect(() => {
    const elements = SECTIONS.map((s) => document.getElementById(sectionId(s.key))).filter((el): el is HTMLElement => !!el)
    if (!elements.length || typeof IntersectionObserver === "undefined") return
    const visible = new Map<string, boolean>()
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) visible.set(entry.target.id, entry.isIntersecting)
        const first = SECTIONS.find((s) => visible.get(sectionId(s.key)))
        if (first) setActive(first.key)
      },
      { rootMargin: "0px 0px -60% 0px" }
    )
    for (const el of elements) observer.observe(el)
    return () => observer.disconnect()
  }, [])
  return [active, setActive]
}

// --- tab -----------------------------------------------------------------------------------------------

export function QuarterlyComparisonTab({
  checklist,
  onOpenSettings,
}: {
  checklist: QuarterlyChecklist
  /** "Koppelen in Instellingen" bij Search Console en Bing. */
  onOpenSettings: () => void
}) {
  const [active, setActive] = useActiveSection()
  const comparison = checklist.comparison
  if (!comparison) {
    return <p className="text-[13px] text-muted-foreground">Nog geen vergelijking: start een scan voor deze ronde.</p>
  }
  const base = baseLabel(comparison) ?? "de vorige meting"
  const baseColumn = base === "de nulmeting" ? "Nulmeting" : base
  const current = checklist.period_label

  function select(key: SectionKey) {
    setActive(key)
    document.getElementById(sectionId(key))?.scrollIntoView({ behavior: "smooth", block: "start" })
  }

  return (
    <div className="grid items-start gap-5 lg:grid-cols-[13rem_minmax(0,1fr)]">
      <SubNav active={active} onSelect={select} />
      <div className="min-w-0 space-y-5">
        <Section id="samenvatting">
          <SummaryCard checklist={checklist} comparison={comparison} base={base} />
        </Section>
        <Section id="ai">
          <AiCard comparison={comparison} base={baseColumn} current={current} />
        </Section>
        <Section id="posities">
          <RankingsCard comparison={comparison} base={baseColumn} current={current} />
        </Section>
        <Section id="search-console">
          <SearchConsoleCard gsc={comparison.search_console} onOpenSettings={onOpenSettings} />
        </Section>
        <Section id="bing">
          <BingCard bing={comparison.bing_webmaster} comparison={comparison} onOpenSettings={onOpenSettings} />
        </Section>
        <Section id="backlinks">
          <BacklinksCard comparison={comparison} base={baseColumn} current={current} />
        </Section>
        <Section id="actiepunten">
          <IssuesCard comparison={comparison} base={baseColumn} current={current} />
        </Section>
      </div>
    </div>
  )
}
