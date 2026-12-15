"use client"

import { ArrowDown, ArrowRight, ArrowUp } from "lucide-react"

import { TrendLineChart } from "@/components/analytics/charts"
import { ChangesLink } from "@/components/livegang/ChangesWorkspace"
import { focusFacts } from "@/components/livegang/page/PageRegel"
import {
  changeText,
  cmpMedianShort,
  cmpOwn,
  focusSourceLabel,
  hostOf,
  isRewritten,
  nl,
  performanceStateText,
  sourceLabel,
  weeklyChart,
} from "@/components/livegang/page/page-logic"
import { plural, type ContentItemInfo } from "@/components/livegang/scan/content-logic"
import { issueSuggestions, itemTone, splitIssueKeys } from "@/components/livegang/scan/content-page-parts"
import { openScanSettings } from "@/components/livegang/scan/ScanSettingsDialog"
import { shortDate } from "@/components/livegang/scan/GeoScanRegel"
import { Card, CardHeader, Dot, Tile } from "@/components/livegang/scan/ui"
import type {
  ContentPageFull,
  PageCompetitors,
  PagePerformance,
  PageSections,
  PageTab,
  PerformanceKeyword,
} from "@/lib/content-page"
import { cn } from "@/lib/utils"

const CHART_HEIGHT = 200
const linkButton =
  "inline-flex items-center gap-1.5 text-[13px] font-medium hover:text-primary focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
const th = "px-2.5 py-2.5 text-left text-xs font-medium whitespace-nowrap text-muted-foreground first:pl-5 last:pr-5"
const td = "px-2.5 py-3 align-middle first:pl-5 last:pr-5"

function LinkButton({ onClick, children }: { onClick: () => void; children: React.ReactNode }) {
  return (
    <button type="button" onClick={onClick} className={linkButton}>
      {children} <ArrowRight className="size-4" aria-hidden="true" />
    </button>
  )
}

function ChangeCell({ change }: { change: PerformanceKeyword["change"] }) {
  if (change == null || change === 0) return <span className="text-muted-foreground">—</span>
  if (change > 0) {
    return (
      <span className="inline-flex items-center gap-1">
        <ArrowUp className="size-3.5" aria-label="gestegen" /> {nl(change)}
      </span>
    )
  }
  return (
    <span className="inline-flex items-center gap-1 text-red-700 dark:text-red-400">
      <ArrowDown className="size-3.5" aria-label="gedaald" /> {nl(-change)}
    </span>
  )
}

/**
 * Tab Overzicht (S38): vier tegels (klikken, vertoningen, gemiddelde positie, positie van het focuszoekwoord),
 * klikken per week met strepen voor doorgevoerde aanpassingen, de zoekwoorden van deze URL en kaarten rechts.
 */
export function PageOverviewTab({
  detail,
  items,
  performance,
  competitors,
  sections,
  onOpenTab,
}: {
  detail: ContentPageFull
  items: ContentItemInfo[]
  performance: { value: PagePerformance | null; error: string | null }
  competitors: PageCompetitors | null
  sections: PageSections | null
  onOpenTab: (tab: PageTab) => void
}) {
  const perf = performance.value
  const gscOk = perf?.state === "ok"
  const totals = gscOk ? perf.totals : null
  const focus = focusFacts(detail, perf)
  const previousFocus = perf?.focus && perf.focus.keyword === detail.focus_keyword ? perf.focus : null
  const loading = !perf && !performance.error
  const domain = hostOf(detail.url)
  const ctr = totals && totals.impressions > 0 ? (totals.clicks / totals.impressions) * 100 : null

  return (
    <div className="space-y-5">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Tile
          label="Klikken · 90 dagen"
          value={loading ? "…" : nl(totals?.clicks)}
          hint={totals ? (changeText(totals.clicks, totals.prev?.clicks) ?? "Search Console") : gscOk || loading ? " " : "geen Search Console-gegevens"}
        />
        <Tile
          label="Vertoningen · 90 dagen"
          value={loading ? "…" : nl(totals?.impressions)}
          hint={ctr != null ? `CTR ${nl(ctr, 1)}%` : " "}
        />
        <Tile
          label="Gem. positie · 90 dagen"
          value={loading ? "…" : nl(totals?.position, 1)}
          hint={
            totals
              ? [totals.prev?.position != null ? `was ${nl(totals.prev.position, 1)}` : null, "Search Console"]
                  .filter(Boolean)
                  .join(" · ")
              : " "
          }
        />
        <Tile
          label={detail.focus_keyword ? `Positie “${detail.focus_keyword}”` : "Positie focuszoekwoord"}
          value={loading ? "…" : focus.position != null ? nl(focus.position) : "—"}
          hint={
            [
              previousFocus?.previous != null ? `was ${nl(previousFocus.previous)}` : null,
              [focus.positionSource ?? focusSourceLabel(previousFocus?.source), shortDate(previousFocus?.checked_at)]
                .filter(Boolean)
                .join(", ") || null,
            ]
              .filter(Boolean)
              .join(" · ") ||
            (!detail.focus_keyword
              ? "nog geen focuszoekwoord"
              : perf?.prt_state && perf.prt_state !== "ok"
                ? (perf.prt_message ?? (perf.prt_state === "not_tracked" ? "niet gevolgd in ProRankTracker" : "geen positie uit ProRankTracker"))
                : "geen positie bekend")
          }
        />
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_380px]">
        <div className="min-w-0 space-y-5">
          {performance.error ? (
            <Card>
              <p role="alert" className="text-[13px] text-red-700 dark:text-red-400">
                Prestaties laden mislukt: {performance.error}
              </p>
            </Card>
          ) : perf && !gscOk ? (
            <Card className="space-y-2">
              <h3 className="text-[15px] font-semibold">Geen Search Console-gegevens</h3>
              <p className="text-[13px] text-muted-foreground">{performanceStateText(perf.state, domain, perf.message)}</p>
              {perf.state !== "error" && (
                <LinkButton onClick={openScanSettings}>
                  {perf.state === "token_expired" ? "Opnieuw koppelen in Instellingen" : "Koppelen in Instellingen"}
                </LinkButton>
              )}
            </Card>
          ) : (
            <ClicksCard performance={perf} detailUrl={detail.url} />
          )}
          <KeywordsCard performance={perf} loading={loading} />
        </div>

        <div className="min-w-0 space-y-5">
          <CompareCard competitors={competitors} onOpenTab={onOpenTab} />
          <IssuesCard detail={detail} items={items} onOpenTab={onOpenTab} />
          <RewriteCard sections={sections} onOpenTab={onOpenTab} />
        </div>
      </div>
    </div>
  )
}

function ClicksCard({ performance, detailUrl }: { performance: PagePerformance | null; detailUrl: string }) {
  const { data, markers } = weeklyChart(performance?.weekly ?? [], performance?.markers ?? [])
  const known = data.filter((d) => typeof d.clicks === "number").length
  const markerText = (performance?.markers ?? [])
    .map((m) => `${m.label}${shortDate(m.date) ? ` op ${shortDate(m.date)}` : ""}`)
    .join(" · ")
  return (
    <Card flush>
      <CardHeader title="Klikken per week" aside={<span className="text-[13px] text-muted-foreground">Laatste 16 weken</span>} />
      <div className="px-5 pt-3 pb-4">
        <div style={{ height: CHART_HEIGHT }}>
          {!performance ? (
            <div className="h-full w-full animate-pulse rounded-md bg-muted/40" aria-hidden="true" />
          ) : known < 2 ? (
            <div className="flex h-full items-center justify-center rounded-md bg-muted/40 px-4 text-center text-[13px] text-muted-foreground">
              Te weinig weken met klikken voor een lijn.
            </div>
          ) : (
            <TrendLineChart
              data={data}
              series={[{ key: "clicks", label: "Klikken", color: "var(--foreground)" }]}
              formatValue={(value) => nl(value)}
              formatTick={(value) => nl(value)}
              integerTicks
              markers={markers}
              description="Klikken uit Google per week voor deze pagina, de laatste 16 weken"
            />
          )}
        </div>
        <div className="mt-3 flex flex-wrap items-start justify-between gap-x-6 gap-y-2 text-[13px]">
          <p className="min-w-0 flex-1 text-muted-foreground">
            {markerText ? `Streep = doorgevoerde aanpassing: ${markerText}` : "Nog geen doorgevoerde aanpassingen voor deze pagina."}
          </p>
          <ChangesLink url={detailUrl} className="text-[13px] font-medium text-foreground" />
        </div>
      </div>
    </Card>
  )
}

function KeywordsCard({ performance, loading }: { performance: PagePerformance | null; loading: boolean }) {
  const keywords = performance?.keywords ?? []
  const checked = shortDate(performance?.focus?.checked_at)
  return (
    <Card flush className="overflow-hidden">
      <CardHeader
        title="Zoekwoorden voor deze pagina"
        aside={<span className="text-[13px] text-muted-foreground">{plural(keywords.length, "zoekwoord", "zoekwoorden")}</span>}
      />
      {keywords.length === 0 ? (
        <p className="px-5 py-4 text-[13px] text-muted-foreground">
          {loading ? "Zoekwoorden laden…" : "Nog geen zoekwoorden waarvoor deze URL rankt."}
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[620px] text-[13px]">
            <thead>
              <tr>
                <th scope="col" className={th}>Zoekwoord</th>
                <th scope="col" className={th}>Positie</th>
                <th scope="col" className={th}>Verandering</th>
                <th scope="col" className={th}>Vertoningen</th>
                <th scope="col" className={th}>Klikken</th>
                <th scope="col" className={th}>Bron</th>
              </tr>
            </thead>
            <tbody>
              {keywords.map((k) => (
                <tr key={k.keyword} className="border-t">
                  <td className={cn(td, "font-medium")}>{k.keyword}</td>
                  <td className={cn(td, "tabular-nums")}>{k.position != null ? nl(k.position, Number.isInteger(k.position) ? 0 : 1) : "—"}</td>
                  <td className={cn(td, "tabular-nums")}>
                    <ChangeCell change={k.change} />
                  </td>
                  <td className={cn(td, "tabular-nums")}>{nl(k.impressions)}</td>
                  <td className={cn(td, "tabular-nums")}>{nl(k.clicks)}</td>
                  <td className={cn(td, "whitespace-nowrap")}>{sourceLabel(k.source)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="border-t px-5 py-3 text-xs text-muted-foreground">
        Posities uit ProRankTracker{checked ? ` (${checked})` : ""} en Search Console (90 dagen, gemiddelde positie).
        Alleen zoekwoorden waarvoor deze URL rankt.
      </p>
    </Card>
  )
}

const COMPARE_KEYS = ["words", "h2_count", "faq", "answer_first"]

function CompareCard({ competitors, onOpenTab }: { competitors: PageCompetitors | null; onOpenTab: (tab: PageTab) => void }) {
  const rows = competitors?.comparison ?? []
  const shown = COMPARE_KEYS.map((key) => rows.find((r) => r.key === key)).filter((r) => r !== undefined)
  const list = shown.length > 0 ? shown : rows.slice(0, 4)
  const missing = competitors?.topics?.missing ?? []
  return (
    <Card flush>
      <CardHeader
        title="Jij vs top 10"
        aside={
          competitors?.fetched_at ? (
            <span className="text-[13px] text-muted-foreground">{shortDate(competitors.fetched_at)}</span>
          ) : undefined
        }
      />
      {list.length === 0 ? (
        <div className="space-y-2 px-5 py-4 text-[13px]">
          <p className="text-muted-foreground">
            {competitors && competitors.status !== "none" && competitors.status !== "done" && competitors.status !== "failed"
              ? "De vergelijking met de top 10 loopt."
              : "Nog geen vergelijking met de top 10."}
          </p>
          <LinkButton onClick={() => onOpenTab("concurrenten")}>Naar Concurrenten</LinkButton>
        </div>
      ) : (
        <>
          <dl className="space-y-0.5 px-5 py-3">
            {list.map((row) => (
              <div key={row.key} className="flex items-baseline gap-3 py-1 text-[13px]">
                <dt className="min-w-0 flex-1">{row.label}</dt>
                <dd className="w-16 text-right font-semibold tabular-nums">{cmpOwn(row)}</dd>
                <dd className="w-28 text-muted-foreground tabular-nums">{cmpMedianShort(row)}</dd>
              </div>
            ))}
          </dl>
          <div className="space-y-2 border-t px-5 py-4 text-[13px]">
            {missing.length > 0 && (
              <p className="text-muted-foreground">
                {plural(missing.length, "onderwerp", "onderwerpen")} die de top 10 wel behandelt en jij niet, o.a.{" "}
                {missing
                  .slice(0, 3)
                  .map((m) => m.topic.toLowerCase())
                  .join(", ")}
                .
              </p>
            )}
            <LinkButton onClick={() => onOpenTab("concurrenten")}>Bekijk vergelijking</LinkButton>
          </div>
        </>
      )}
    </Card>
  )
}

function IssuesCard({
  detail,
  items,
  onOpenTab,
}: {
  detail: ContentPageFull
  items: ContentItemInfo[]
  onOpenTab: (tab: PageTab) => void
}) {
  const { todo } = splitIssueKeys(detail, items, null)
  const info = new Map(items.map((i) => [i.key, i]))
  const suggestions = issueSuggestions(detail)
  const open = suggestions.filter((s) => s.status === "open").length
  const taken = suggestions.filter((s) => s.status === "overgenomen").length
  // Rood eerst, dan oranje.
  const rank = { red: 0, amber: 1, green: 2, blue: 2, muted: 3 }
  const top = [...todo]
    .sort((a, b) => rank[itemTone(detail.checks[a], info.get(a))] - rank[itemTone(detail.checks[b], info.get(b))])
    .slice(0, 3)
  return (
    <Card flush>
      <CardHeader title="Verbeterpunten" aside={<span className="text-[13px] text-muted-foreground">{todo.length} open</span>} />
      {top.length === 0 ? (
        <p className="px-5 py-4 text-[13px] text-muted-foreground">Geen verbeterpunten voor deze pagina.</p>
      ) : (
        <ul className="space-y-1 px-5 py-3">
          {top.map((key) => (
            <li key={key} className="flex items-center gap-3 py-0.5 text-[13px]">
              <Dot tone={itemTone(detail.checks[key], info.get(key))} />
              <span className="w-10 shrink-0 text-muted-foreground tabular-nums">{info.get(key)?.code ?? ""}</span>
              <span className="min-w-0 flex-1 truncate">{info.get(key)?.label ?? key}</span>
            </li>
          ))}
        </ul>
      )}
      <div className="space-y-2 border-t px-5 py-4 text-[13px]">
        <p className="text-muted-foreground">
          {detail.analysis_status === "done"
            ? [plural(open, "voorstel open", "voorstellen open"), taken > 0 ? `${taken} overgenomen` : null].filter(Boolean).join(" · ")
            : "Nog niet door AI geanalyseerd"}
        </p>
        <LinkButton onClick={() => onOpenTab("verbeterpunten")}>Alle verbeterpunten</LinkButton>
      </div>
    </Card>
  )
}

function RewriteCard({ sections, onOpenTab }: { sections: PageSections | null; onOpenTab: (tab: PageTab) => void }) {
  const list = sections?.sections ?? []
  const rewritten = list.filter((s) => isRewritten(s.suggestion)).length
  const taken = list.filter((s) => s.suggestion?.status === "overgenomen").length
  const proposed = sections?.new_sections.filter((s) => isRewritten(s.suggestion)).length ?? 0
  return (
    <Card flush>
      <CardHeader
        title="Verbeteren"
        aside={
          list.length > 0 ? (
            <span className="text-[13px] text-muted-foreground">
              {rewritten} van {plural(list.length, "sectie", "secties")}
            </span>
          ) : undefined
        }
      />
      <div className="space-y-2 px-5 py-4 text-[13px]">
        <p className="text-muted-foreground">
          {!sections
            ? "Secties laden…"
            : rewritten === 0 && proposed === 0
              ? "Claude heeft nog geen secties herschreven. Laat per sectie een betere versie schrijven op basis van de top 10."
              : [
                  `Claude heeft ${plural(rewritten, "sectie", "secties")} herschreven${rewritten > 0 ? `; ${taken} ${taken === 1 ? "is" : "zijn"} overgenomen` : ""}.`,
                  proposed > 0 ? `${plural(proposed, "nieuwe sectie", "nieuwe secties")} voorgesteld uit ontbrekende onderwerpen.` : null,
                ]
                  .filter(Boolean)
                  .join(" ")}
        </p>
        <LinkButton onClick={() => onOpenTab("verbeteren")}>Naar Verbeteren</LinkButton>
      </div>
    </Card>
  )
}
