"use client"

import { ArrowRight, Check, ChevronDown, ChevronRight, Copy } from "lucide-react"
import { useState } from "react"
import ReactMarkdown from "react-markdown"

import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleTrigger } from "@/components/ui/collapsible"
import type { ChecklistStats } from "@/components/livegang/scan/checklist-logic"
import {
  baseLabel,
  dayLabel,
  findItem,
  newPagesDetails,
  openManualLabels,
  plural,
  quarterlyFirstRows,
  reportSources,
  reportToFill,
  signed,
  sourceRows,
} from "@/components/livegang/scan/quarterly-logic"
import { Card, CardHeader, Dot, MeterBar, SEVERITY_TONES, Tile } from "@/components/livegang/scan/ui"
import { formatCount, SEVERITY_LABELS, type LaunchScanDetail, type QuarterlyChecklist } from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

/** Waar de tab Checklist op opent na een klik op het Overzicht. */
export type QuarterlyChecklistFocus = { section?: string | null; group?: string | null }

const FIRST_LIMIT = 5
const REPORT_PREVIEW_CHARS = 600

// --- tegels --------------------------------------------------------------------------------------------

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

/** "+4 t.o.v. Q3 2026"; rood als het slechter werd. */
function deltaHint(delta: number | null, base: string | null, higherIsBetter: boolean): React.ReactNode {
  if (delta === null || !base) return base ? `t.o.v. ${base}` : undefined
  const worse = delta !== 0 && delta > 0 !== higherIsBetter
  return (
    <>
      <span className={cn(worse && "text-red-700 dark:text-red-400")}>{delta === 0 ? "Gelijk" : signed(delta)}</span> t.o.v. {base}
    </>
  )
}

// --- Eerst oppakken ------------------------------------------------------------------------------------

function FirstToTackle({
  checklist,
  stats,
  onOpenChecklist,
}: {
  checklist: QuarterlyChecklist
  stats: ChecklistStats
  onOpenChecklist: (focus: QuarterlyChecklistFocus | null) => void
}) {
  const rows = quarterlyFirstRows(checklist)
  const shown = rows.slice(0, FIRST_LIMIT)
  const restGroups = rows.length - shown.length
  const manual = openManualLabels(checklist)

  let after = ""
  if (manual.length) {
    const named = manual.slice(0, 2)
    const more = manual.length - named.length
    after = `Daarna: ${named.join(" en ")}${more > 0 ? ` en nog ${more}` : ""} (handmatig).`
  }
  if (restGroups > 0) after = `En nog ${plural(restGroups, "hoofdregel", "hoofdregels")} met een probleem. ${after}`.trim()

  return (
    <Card flush>
      <CardHeader title="Eerst oppakken" description="Wat deze ronde fout ging of verslechterde. Daarna de handmatige punten." />
      {shown.length === 0 ? (
        <p className="px-5 py-4 text-[13px] text-muted-foreground">Geen open punten met een probleem uit de scan.</p>
      ) : (
        <ul className="divide-y">
          {shown.map((row) => (
            <li key={row.key}>
              <button
                type="button"
                onClick={() => onOpenChecklist({ section: row.section, group: row.group })}
                className="flex w-full items-center gap-3 px-5 py-3 text-left text-[13px] hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none"
              >
                <Dot tone={SEVERITY_TONES[row.severity]} label={`Ernst ${SEVERITY_LABELS[row.severity].toLowerCase()}`} />
                {row.code && <span className="w-9 shrink-0 text-muted-foreground tabular-nums">{row.code}</span>}
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium">
                    {row.label}
                    {row.extra > 0 && <span className="ml-2 font-normal text-muted-foreground">+{row.extra}</span>}
                  </span>
                  {row.detail && <span className="block truncate text-muted-foreground">{row.detail}</span>}
                </span>
                <span className="shrink-0 text-muted-foreground tabular-nums">{row.scope}</span>
                <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3 border-t bg-[#f9fafb] px-5 py-3 text-[13px] dark:bg-muted/40">
        <span className="min-w-0 flex-1 text-muted-foreground">{after}</span>
        <button
          type="button"
          onClick={() => onOpenChecklist(null)}
          className="inline-flex items-center gap-1.5 font-medium hover:text-primary focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
        >
          Alle {formatCount(stats.open)} open punten <ArrowRight className="size-4" aria-hidden="true" />
        </button>
      </div>
    </Card>
  )
}

// --- Conceptrapport ------------------------------------------------------------------------------------

function ReportCard({
  checklist,
  report,
  copied,
  onCopy,
}: {
  checklist: QuarterlyChecklist
  report: LaunchScanDetail | null
  copied: boolean
  onCopy: () => void
}) {
  const [open, setOpen] = useState(false)
  const summary = report?.ai_summary ?? null
  const trace = report?.agent_trace ?? null
  const written = dayLabel(report?.completed_at)
  const hasMore = (summary?.length ?? 0) > REPORT_PREVIEW_CHARS
  const monthly = findItem(checklist, "c4_monthly_report")
  const monthlyName = `${monthly?.group ?? monthly?.code ?? ""} Maandrapportage`.trim()
  const traceText = trace
    ? [
        trace.model,
        plural(trace.steps?.length ?? 0, "tool-aanroep", "tool-aanroepen"),
        `${formatCount((trace.usage?.input_tokens ?? 0) + (trace.usage?.output_tokens ?? 0))} tokens`,
      ]
        .filter(Boolean)
        .join(" · ")
    : null

  return (
    <Card flush>
      <CardHeader
        title={`Conceptrapport ${checklist.period_label}`}
        description={`${written ? `Geschreven door de AI-agent op ${written}` : "Geschreven door de AI-agent"}, op basis van ${reportSources(checklist)}`}
        aside={
          summary ? (
            <Button variant="outline" onClick={onCopy}>
              {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />} {copied ? "Gekopieerd" : "Kopieer (Markdown)"}
            </Button>
          ) : undefined
        }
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
          <p className="border-t bg-[#f9fafb] px-5 py-3 text-[13px] text-muted-foreground dark:bg-muted/40">
            Zelf aanvullen: {reportToFill(checklist)}. Vink daarna {monthlyName} af.
          </p>
          <div className="flex flex-wrap items-center justify-between gap-3 border-t px-5 py-3 text-[13px]">
            <span className="min-w-0 flex-1 text-muted-foreground">{traceText}</span>
            {hasMore && (
              <CollapsibleTrigger className="inline-flex items-center gap-1.5 font-medium hover:text-primary focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none">
                {open ? "Minder tonen" : "Hele rapport lezen"}
                <ChevronDown className={cn("size-4 transition-transform", open && "rotate-180")} aria-hidden="true" />
              </CollapsibleTrigger>
            )}
          </div>
        </Collapsible>
      ) : (
        <>
          <p className="px-5 py-4 text-[13px] text-muted-foreground">
            Er is geen conceptrapport gegenereerd (zie de meldingen van de scan).
          </p>
          <p className="border-t bg-[#f9fafb] px-5 py-3 text-[13px] text-muted-foreground dark:bg-muted/40">
            Zelf aanvullen: {reportToFill(checklist)}. Vink daarna {monthlyName} af.
          </p>
          {traceText && <p className="border-t px-5 py-3 text-[13px] text-muted-foreground">{traceText}</p>}
        </>
      )}
    </Card>
  )
}

// --- rechterkolom --------------------------------------------------------------------------------------

function BlockStand({
  stats,
  onOpenChecklist,
}: {
  stats: ChecklistStats
  onOpenChecklist: (focus: QuarterlyChecklistFocus | null) => void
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

function SourcesCard({ checklist, onOpenSettings }: { checklist: QuarterlyChecklist; onOpenSettings: () => void }) {
  return (
    <Card flush>
      <CardHeader title="Bronnen deze ronde" />
      <ul className="divide-y">
        {sourceRows(checklist).map((row) => (
          <li key={row.key} className="flex items-center gap-3 px-5 py-2.5 text-[13px]">
            {row.connected ? (
              <Dot tone="green" label="Gekoppeld" />
            ) : (
              <span role="img" aria-label="Niet gekoppeld" className="inline-block size-2 shrink-0 rounded-full border border-[#98a2b3]" />
            )}
            <span className="min-w-0 flex-1 truncate">{row.label}</span>
            <span className="max-w-[55%] truncate text-right text-muted-foreground" title={row.value}>
              {row.value}
            </span>
          </li>
        ))}
      </ul>
      <div className="border-t bg-[#f9fafb] px-5 py-3 text-[13px] dark:bg-muted/40">
        <button
          type="button"
          onClick={onOpenSettings}
          className="inline-flex items-center gap-1.5 font-medium hover:text-primary focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
        >
          Koppelingen in Instellingen <ArrowRight className="size-4" aria-hidden="true" />
        </button>
      </div>
    </Card>
  )
}

function RondesCard({ checklist, onSelectPeriod }: { checklist: QuarterlyChecklist; onSelectPeriod: (period: string | null) => void }) {
  return (
    <Card flush>
      <CardHeader title="Rondes" />
      <ul className="divide-y">
        {checklist.periods.map((option) => {
          const viewing = option.period === checklist.period
          const isCurrent = option.period === checklist.current_period
          // De stand (x van y) kennen we alleen van de bekeken ronde.
          const facts = viewing
            ? [
                `${checklist.done} van ${checklist.total}`,
                checklist.scan ? `gescand op ${dayLabel(checklist.scan.completed_at ?? checklist.scan.created_at) ?? "—"}` : "niet gescand",
              ].join(" · ")
            : option.scanned
              ? "gescand"
              : "niet gescand"
          return (
            <li key={option.period}>
              <button
                type="button"
                aria-current={viewing ? "true" : undefined}
                onClick={() => onSelectPeriod(isCurrent ? null : option.period)}
                className="flex w-full items-center gap-3 px-5 py-2.5 text-left text-[13px] hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none"
              >
                <span className={cn("min-w-0 flex-1 truncate", viewing && "font-semibold")}>
                  {option.label}
                  {isCurrent ? " (huidig)" : ""}
                </span>
                <span className="shrink-0 text-muted-foreground tabular-nums">{facts}</span>
                <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
              </button>
            </li>
          )
        })}
      </ul>
    </Card>
  )
}

// --- tab -----------------------------------------------------------------------------------------------

export type QuarterlyOverviewTabProps = {
  checklist: QuarterlyChecklist
  stats: ChecklistStats
  /** Detail van de voltooide scan (conceptrapport); null zolang die laadt. */
  report: LaunchScanDetail | null
  copied: boolean
  onCopyReport: () => void
  onOpenChecklist: (focus: QuarterlyChecklistFocus | null) => void
  onOpenComparison: () => void
  onOpenSettings: () => void
  onSelectPeriod: (period: string | null) => void
}

/** Tab Overzicht van fase 4: tegels, eerst oppakken, conceptrapport, stand per blok, bronnen en rondes. */
export function QuarterlyOverviewTab({
  checklist,
  stats,
  report,
  copied,
  onCopyReport,
  onOpenChecklist,
  onOpenComparison,
  onOpenSettings,
  onSelectPeriod,
}: QuarterlyOverviewTabProps) {
  const comparison = checklist.comparison
  const base = baseLabel(comparison)
  const ai = comparison?.ai ?? null
  const issues = comparison?.issues ?? null
  const newPages = newPagesDetails(checklist)
  const newWithProblem = newPages ? newPages.new.filter((r) => r.result !== "ok").length : null
  const newCount = comparison?.pages.new ?? newPages?.new_total ?? null

  return (
    <div className="space-y-5">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <TileButton onClick={() => onOpenChecklist(null)}>
          <Tile
            className="h-full"
            label="Punten afgerond"
            value={`${formatCount(stats.done)} van ${formatCount(stats.total)}`}
            hint={`${formatCount(stats.open)} open in ${checklist.period_label}`}
          />
        </TileButton>
        <TileButton onClick={onOpenComparison}>
          <Tile
            className="h-full"
            label="AI-vindbaarheid"
            value={ai?.after ?? "—"}
            hint={deltaHint(ai && ai.before != null && ai.after != null ? ai.after - ai.before : null, base, true)}
          />
        </TileButton>
        <TileButton onClick={onOpenComparison}>
          <Tile
            className="h-full"
            label="Problemen op de site"
            value={issues ? formatCount(issues.after) : "—"}
            hint={issues ? deltaHint(issues.after - issues.before, base, false) : undefined}
          />
        </TileButton>
        <TileButton
          onClick={() => {
            const item = findItem(checklist, "c4_new_pages")
            const section = checklist.sections.find((s) => s.items.some((i) => i.key === "c4_new_pages"))
            onOpenChecklist(item ? { section: section?.key ?? null, group: item.group } : null)
          }}
        >
          <Tile
            className="h-full"
            label="Nieuwe pagina's"
            value={newCount === null ? "—" : formatCount(newCount)}
            hint={
              newWithProblem === null
                ? undefined
                : newWithProblem === 0
                  ? "geen met een probleem"
                  : `${formatCount(newWithProblem)} met een probleem`
            }
          />
        </TileButton>
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,24rem)]">
        <div className="min-w-0 space-y-5">
          <FirstToTackle checklist={checklist} stats={stats} onOpenChecklist={onOpenChecklist} />
          <ReportCard key={report?.id ?? "none"} checklist={checklist} report={report} copied={copied} onCopy={onCopyReport} />
        </div>
        <div className="min-w-0 space-y-5">
          <BlockStand stats={stats} onOpenChecklist={onOpenChecklist} />
          <SourcesCard checklist={checklist} onOpenSettings={onOpenSettings} />
          <RondesCard checklist={checklist} onSelectPeriod={onSelectPeriod} />
        </div>
      </div>
    </div>
  )
}
