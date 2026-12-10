"use client"

import { ArrowRight, ChevronDown, ChevronRight } from "lucide-react"
import { useState } from "react"
import ReactMarkdown from "react-markdown"

import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleTrigger } from "@/components/ui/collapsible"
import { itemKind, itemSeverity, type ChecklistStats } from "@/components/livegang/scan/checklist-logic"
import {
  formatTokens,
  GAP_TYPE_LABELS,
  isAnalysisBusy,
  longDate,
  NEW_CONTENT_SECTION,
  pageHasItem,
  plural,
  type ContentChecklistFocus,
  type ContentItemInfo,
  type PagesFilter,
} from "@/components/livegang/scan/content-logic"
import { Card, CardHeader, Dot, MeterBar, SEVERITY_TONES, Tile } from "@/components/livegang/scan/ui"
import {
  formatCount,
  type ContentChecklist,
  type ContentPage,
  type ContentSuggestion,
  type IssueSeverity,
  type LaunchScanDetail,
} from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

const FIRST_LIMIT = 5
const REPORT_PREVIEW_CHARS = 600
const SEVERITY_ORDER: Record<IssueSeverity, number> = { hoog: 0, middel: 1, laag: 2 }

const linkButton =
  "inline-flex items-center gap-1.5 font-medium hover:text-primary focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
const rowButton =
  "flex w-full items-center gap-3 px-5 py-3 text-left text-[13px] hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none"

// --- Eerst oppakken -------------------------------------------------------------------------------------

type FirstRow = {
  key: string
  section: string
  group: string | null
  code: string
  label: string
  detail: string | null
  severity: IssueSeverity
  /** Pagina's met een van de punten van deze hoofdregel; null = niet per pagina (bijv. nieuwe content). */
  pages: number | null
  scope: string
}

/** Open punten met een probleem uit de scan, per hoofdregel; de hoofdregels met de meeste pagina's eerst. */
function firstRows(checklist: ContentChecklist, pages: ContentPage[] | null): FirstRow[] {
  const rows = new Map<string, FirstRow & { keys: string[]; fallback: number; suggestions: number }>()
  for (const section of checklist.sections) {
    for (const item of section.items) {
      const severity = itemSeverity(item)
      if (!severity) continue
      const key = item.group ?? item.key
      const details = (item.auto?.details ?? {}) as { with_problems?: number; suggestions?: number }
      const existing = rows.get(key)
      if (existing) {
        existing.keys.push(item.key)
        existing.fallback = Math.max(existing.fallback, details.with_problems ?? 0)
        existing.suggestions += details.suggestions ?? 0
        if (SEVERITY_ORDER[severity] < SEVERITY_ORDER[existing.severity]) existing.severity = severity
        continue
      }
      rows.set(key, {
        key,
        section: section.key,
        group: item.group ?? null,
        code: item.group ?? item.code ?? "",
        label: item.group_label ?? item.label,
        detail: item.group_label && item.group_label !== item.label ? item.label : null,
        severity,
        pages: null,
        scope: "",
        keys: [item.key],
        fallback: details.with_problems ?? 0,
        suggestions: details.suggestions ?? 0,
      })
    }
  }
  return [...rows.values()]
    .map((row) => {
      let count: number | null = null
      if (row.section !== NEW_CONTENT_SECTION) {
        count = pages ? pages.filter((p) => row.keys.some((k) => pageHasItem(p, k))).length : row.fallback
        if (count === 0 && row.fallback === 0) count = null
      }
      const scope =
        count !== null
          ? plural(count, "pagina", "pagina's")
          : row.suggestions > 0
            ? plural(row.suggestions, "voorstel", "voorstellen")
            : "Sitebreed"
      return { ...row, pages: count, scope }
    })
    .sort((a, b) => (b.pages ?? -1) - (a.pages ?? -1) || SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity])
}

function FirstToTackle({
  checklist,
  stats,
  pages,
  onOpenChecklist,
}: {
  checklist: ContentChecklist
  stats: ChecklistStats
  pages: ContentPage[] | null
  onOpenChecklist: (focus: ContentChecklistFocus | null) => void
}) {
  const rows = firstRows(checklist, pages)
  const shown = rows.slice(0, FIRST_LIMIT)

  let after = ""
  if (stats.manualOpen > 0) {
    const top = checklist.sections
      .map((s) => ({
        label: s.label,
        count: s.items.filter((i) => i.effective === "open" && itemKind(i) === "handmatig").length,
      }))
      .filter((s) => s.count > 0)
      .sort((a, b) => b.count - a.count)[0]
    after = `Daarna: ${plural(stats.manualOpen, "handmatig punt", "handmatige punten")}${top ? `, vooral in ${top.label}` : ""}.`
  }
  if (rows.length > shown.length) {
    after = `En nog ${plural(rows.length - shown.length, "hoofdregel", "hoofdregels")} met verbeterpunten. ${after}`.trim()
  }

  return (
    <Card flush>
      <CardHeader
        title="Eerst oppakken"
        description="Hoofdregels met de meeste pagina's. Daarna volgen de handmatige punten."
      />
      {shown.length === 0 ? (
        <p className="px-5 py-4 text-[13px] text-muted-foreground">Geen open punten met verbeterpunten uit de scan.</p>
      ) : (
        <ul className="divide-y">
          {shown.map((row) => (
            <li key={row.key}>
              <button
                type="button"
                onClick={() => onOpenChecklist({ section: row.section, group: row.group })}
                className={rowButton}
              >
                <Dot tone={SEVERITY_TONES[row.severity]} label={`Ernst ${row.severity}`} />
                {row.code && <span className="w-9 shrink-0 text-muted-foreground tabular-nums">{row.code}</span>}
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium">{row.label}</span>
                  {row.detail && <span className="block truncate text-muted-foreground">{row.detail}</span>}
                </span>
                <span className="shrink-0 text-muted-foreground tabular-nums">{row.scope}</span>
                <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3 border-t px-5 py-3 text-[13px]">
        <span className="text-muted-foreground">{after}</span>
        <button type="button" onClick={() => onOpenChecklist(null)} className={linkButton}>
          Alle {formatCount(stats.open)} open punten <ArrowRight className="size-4" aria-hidden="true" />
        </button>
      </div>
    </Card>
  )
}

// --- AI-analyse -----------------------------------------------------------------------------------------

function AnalysisCard({
  pages,
  maxPages,
  onChoosePages,
}: {
  pages: ContentPage[] | null
  maxPages: number
  onChoosePages: () => void
}) {
  const analysed = pages?.filter((p) => p.analysis_status === "done") ?? []
  const busy = pages?.filter(isAnalysisBusy).length ?? 0
  const notYet = pages?.filter((p) => p.problem_count > 0 && p.analysis_status !== "done" && !isAnalysisBusy(p)).length ?? 0
  const clean = pages?.filter((p) => p.problem_count === 0 && p.analysis_status !== "done" && !isAnalysisBusy(p)).length ?? 0
  const last = analysed.reduce<string | null>((max, p) => (p.analyzed_at && (!max || p.analyzed_at > max) ? p.analyzed_at : max), null)

  const rows: { label: string; value: string }[] = [
    {
      label: "Geanalyseerd",
      value: [plural(analysed.length, "pagina", "pagina's"), last ? `laatst op ${longDate(last)}` : null].filter(Boolean).join(" · "),
    },
  ]
  if (busy > 0) rows.push({ label: "Analyse loopt", value: plural(busy, "pagina", "pagina's") })
  rows.push(
    { label: "Met verbeterpunten, nog niet geanalyseerd", value: plural(notYet, "pagina", "pagina's") },
    { label: "Zonder verbeterpunten", value: plural(clean, "pagina", "pagina's") }
  )

  return (
    <Card flush>
      <CardHeader
        title="AI-analyse"
        description={`De AI-agents maken per pagina voorstellen voor de punten van de checklist. Maximaal ${maxPages} pagina's per keer.`}
        aside={
          <Button variant="outline" onClick={onChoosePages}>
            Pagina&apos;s kiezen
          </Button>
        }
      />
      {!pages ? (
        <p className="px-5 py-4 text-[13px] text-muted-foreground">Laden…</p>
      ) : (
        <ul className="divide-y">
          {rows.map((row) => (
            <li key={row.label} className="flex items-center justify-between gap-4 px-5 py-3 text-[13px]">
              <span>{row.label}</span>
              <span className="text-right text-muted-foreground tabular-nums">{row.value}</span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

// --- Rapport --------------------------------------------------------------------------------------------

function ReportCard({ report }: { report: LaunchScanDetail | null }) {
  const [open, setOpen] = useState(false)
  const summary = report?.ai_summary ?? null
  const usage = report?.agent_trace?.analysis_usage
  const model = report?.agent_trace?.model
  const written = longDate(report?.updated_at)
  const hasMore = (summary?.length ?? 0) > REPORT_PREVIEW_CHARS
  const usageText = usage
    ? [model, plural(usage.calls, "AI-aanroep", "AI-aanroepen"), `${formatTokens(usage.input_tokens + usage.output_tokens)} tokens`]
        .filter(Boolean)
        .join(" · ")
    : null

  return (
    <Card flush>
      <CardHeader
        title="Rapport content & onpage"
        description={summary ? `Geschreven door de AI-agent na de laatste analyse${written ? ` op ${written}` : ""}` : undefined}
      />
      {!report ? (
        <p className="px-5 py-4 text-[13px] text-muted-foreground">Laden…</p>
      ) : summary ? (
        <Collapsible open={open} onOpenChange={setOpen}>
          <div className={cn("relative", hasMore && !open && "max-h-56 overflow-hidden")}>
            <article className="prose prose-sm max-w-none px-5 py-4 leading-6 dark:prose-invert">
              <ReactMarkdown>{summary}</ReactMarkdown>
            </article>
            {hasMore && !open && (
              <div
                className="pointer-events-none absolute inset-x-0 bottom-0 h-16 bg-gradient-to-t from-card to-transparent"
                aria-hidden="true"
              />
            )}
          </div>
          {(usageText || hasMore) && (
            <div className="flex flex-wrap items-center justify-between gap-3 border-t px-5 py-3 text-[13px]">
              <span className="text-muted-foreground">{usageText ? `${usageText} (alle analyses van deze scan)` : ""}</span>
              {hasMore && (
                <CollapsibleTrigger className={linkButton}>
                  {open ? "Minder tonen" : "Hele rapport lezen"}
                  <ChevronDown className={cn("size-4 transition-transform", open && "rotate-180")} aria-hidden="true" />
                </CollapsibleTrigger>
              )}
            </div>
          )}
        </Collapsible>
      ) : (
        <p className="px-5 py-4 text-[13px] text-muted-foreground">
          Het rapport wordt geschreven na de eerste AI-analyse. Kies daarvoor pagina&apos;s op de tab Pagina&apos;s.
        </p>
      )}
    </Card>
  )
}

// --- Rechterkolom ---------------------------------------------------------------------------------------

function BlockStand({
  stats,
  onOpenChecklist,
}: {
  stats: ChecklistStats
  onOpenChecklist: (focus: ContentChecklistFocus | null) => void
}) {
  return (
    <Card flush>
      <CardHeader title="Stand per blok" />
      <ul className="divide-y">
        {stats.sections.map((section) => (
          <li key={section.key}>
            <button
              type="button"
              onClick={() => onOpenChecklist({ section: section.key })}
              className="flex w-full items-center gap-3 px-5 py-2.5 text-left text-[13px] hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none"
            >
              <span className="min-w-0 flex-1 truncate font-medium">{section.label}</span>
              <MeterBar value={section.done} max={section.total} className="w-16 shrink-0" />
              <span className="w-12 shrink-0 text-right tabular-nums">
                {section.done} / {section.total}
              </span>
              <span className="w-14 shrink-0 text-right text-muted-foreground tabular-nums">
                {section.open > 0 ? `${section.open} open` : "–"}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </Card>
  )
}

function NewContentCard({
  items,
  suggestions,
  gapAnalysed,
  onOpenNew,
}: {
  items: ContentItemInfo[]
  suggestions: ContentSuggestion[] | null
  gapAnalysed: boolean
  onOpenNew: (item: string | null) => void
}) {
  // Punten waar de contentgap-agent voorstellen voor maakt (de rest van het blok is handmatig).
  const rows = items
    .filter((i) => i.section === NEW_CONTENT_SECTION)
    .map((i) => ({
      key: i.key,
      label: i.label,
      total: suggestions?.filter((s) => s.item_key === i.key).length ?? 0,
      open: suggestions?.filter((s) => s.item_key === i.key && s.status === "open").length ?? 0,
    }))
    .filter((row) => row.total > 0 || row.key in GAP_TYPE_LABELS)

  return (
    <Card flush>
      <CardHeader title="Nieuwe content" description="Voorstellen voor pagina's die nog ontbreken" />
      {suggestions === null ? (
        <p className="px-5 py-4 text-[13px] text-muted-foreground">Laden…</p>
      ) : !gapAnalysed && suggestions.length === 0 ? (
        <p className="px-5 py-4 text-[13px] text-muted-foreground">
          Nog niet bepaald. De contentgap-analyse draait mee met de eerste AI-analyse, of start hem los op de tab
          Nieuwe content.
        </p>
      ) : (
        <ul className="divide-y">
          {rows.map((row) => (
            <li key={row.key}>
              <button
                type="button"
                onClick={() => onOpenNew(row.key)}
                className="flex w-full items-center gap-3 px-5 py-2.5 text-left text-[13px] hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none"
              >
                <span className="min-w-0 flex-1 truncate">{row.label}</span>
                <span className="shrink-0 text-muted-foreground tabular-nums">
                  {row.open > 0 ? `${row.open} open` : row.total > 0 ? "afgehandeld" : "–"}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="border-t px-5 py-3 text-[13px]">
        <button type="button" onClick={() => onOpenNew(null)} className={linkButton}>
          Naar Nieuwe content <ArrowRight className="size-4" aria-hidden="true" />
        </button>
      </div>
    </Card>
  )
}

/** Tegel als knop naar de bijbehorende tab. */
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

export type ContentOverviewTabProps = {
  checklist: ContentChecklist
  stats: ChecklistStats
  items: ContentItemInfo[]
  /** Pagina's van de scan; null zolang ze laden. */
  pages: ContentPage[] | null
  /** Voorstellen voor nieuwe content; null zolang ze laden. */
  gapSuggestions: ContentSuggestion[] | null
  /** Detail van de scan (rapport en tokens); null zolang die laadt. */
  report: LaunchScanDetail | null
  onOpenChecklist: (focus: ContentChecklistFocus | null) => void
  onOpenPages: (filter: PagesFilter) => void
  onOpenNew: (item: string | null) => void
}

/** Tab Overzicht van fase 3: tegels, eerst oppakken, AI-analyse, rapport, stand per blok en nieuwe content. */
export function ContentOverviewTab({
  checklist,
  stats,
  items,
  pages,
  gapSuggestions,
  report,
  onOpenChecklist,
  onOpenPages,
  onOpenNew,
}: ContentOverviewTabProps) {
  const summary = checklist.summary
  const notYet = pages?.filter((p) => p.problem_count > 0 && p.analysis_status !== "done").length ?? null
  // Afgehandelde voorstellen: op pagina's (totaal min open) en voor nieuwe content.
  const handled =
    pages && gapSuggestions
      ? pages.reduce((sum, p) => sum + Math.max(0, p.suggestions_total - p.suggestions_open), 0) +
        gapSuggestions.filter((s) => s.status !== "open").length
      : null

  return (
    <div className="space-y-5">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <TileButton onClick={() => onOpenChecklist(null)}>
          <Tile
            className="h-full"
            label="Punten afgerond"
            value={`${formatCount(stats.done)} van ${formatCount(stats.total)}`}
            hint={`${formatCount(stats.open)} open`}
          />
        </TileButton>
        <TileButton onClick={() => onOpenPages("problems")}>
          <Tile
            className="h-full"
            label="Pagina's met verbeterpunten"
            value={formatCount(summary?.pages_with_problems ?? null)}
            hint={summary ? `van ${formatCount(summary.pages_fetched)} gescand` : undefined}
          />
        </TileButton>
        <TileButton onClick={() => onOpenPages("analysed")}>
          <Tile
            className="h-full"
            label="Door AI geanalyseerd"
            value={formatCount(summary?.pages_analysed ?? null)}
            hint={notYet !== null ? `${formatCount(notYet)} met verbeterpunten nog niet` : undefined}
          />
        </TileButton>
        <TileButton onClick={() => onOpenPages("analysed")}>
          <Tile
            className="h-full"
            label="Open voorstellen"
            value={formatCount(summary?.suggestions_open ?? null)}
            hint={handled !== null ? `${formatCount(handled)} afgehandeld` : undefined}
          />
        </TileButton>
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,24rem)]">
        <div className="min-w-0 space-y-5">
          <FirstToTackle checklist={checklist} stats={stats} pages={pages} onOpenChecklist={onOpenChecklist} />
          <AnalysisCard
            pages={pages}
            maxPages={checklist.max_pages_per_analysis}
            onChoosePages={() => onOpenPages("not_analysed")}
          />
          <ReportCard key={report?.id ?? "none"} report={report} />
        </div>
        <div className="min-w-0 space-y-5">
          <BlockStand stats={stats} onOpenChecklist={onOpenChecklist} />
          <NewContentCard
            items={items}
            suggestions={gapSuggestions}
            gapAnalysed={Boolean(checklist.gap_analyzed_at)}
            onOpenNew={onOpenNew}
          />
        </div>
      </div>
    </div>
  )
}
