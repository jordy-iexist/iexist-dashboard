"use client"

import { ArrowRight, ChevronDown, ChevronRight } from "lucide-react"
import { useState } from "react"
import ReactMarkdown from "react-markdown"

import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { AiVisibilityCard } from "@/components/livegang/scan/AiVisibilityCard"
import { itemKind, itemSeverity, type ChecklistStats } from "@/components/livegang/scan/checklist-logic"
import { schemaCoverage, schemaSummary } from "@/components/livegang/scan/geo-schema-logic"
import { Card, CardHeader, Dot, MeterBar, Tile } from "@/components/livegang/scan/ui"
import {
  formatCount,
  type AgentTrace,
  type Checklist,
  type ChecklistItem,
  type LaunchScanDetail,
  type LaunchScanPage,
} from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

/** Waar de tab Checklist op opent na een klik op het Overzicht. */
export type GeoChecklistFocus = { section?: string | null; group?: string | null }
/** Filter waarmee de tab Schema opent na een klik op het Overzicht. */
export type GeoSchemaFocus = { pageType: string | null; schemaType: string | null }

const FIRST_LIMIT = 5
const REPORT_PREVIEW_CHARS = 600

function plural(count: number, one: string, many: string) {
  return `${formatCount(count)} ${count === 1 ? one : many}`
}

const URL_LIKE = /^(https?:\/\/|\/)/i

/** Omvang van een punt: het aantal pagina's in het bewijs, anders sitebreed (of zelf doen bij handmatig). */
export function itemScope(item: ChecklistItem): string {
  const pages = (item.auto?.evidence ?? []).filter((e) => URL_LIKE.test(e.trim())).length
  if (pages > 0) return plural(pages, "pagina", "pagina's")
  const kind = itemKind(item)
  if (kind === "handmatig") return "Zelf controleren"
  if (kind === "hint" && !item.auto) return "Bevestigen"
  return "Sitebreed"
}

// --- Eerst oppakken -------------------------------------------------------------------------------------

type FirstRow = {
  key: string
  section: string
  group: string | null
  code: string
  label: string
  detail: string | null
  scope: string
  extra: number
}

/** Open punten met ernst hoog, per hoofdregel (de eerste als voorbeeld, de rest als "+n"). */
function firstRows(checklist: Checklist): FirstRow[] {
  const rows = new Map<string, FirstRow>()
  for (const section of checklist.sections) {
    for (const item of section.items) {
      if (itemSeverity(item) !== "hoog") continue
      const key = item.group ?? item.key
      const existing = rows.get(key)
      if (existing) {
        existing.extra += 1
        continue
      }
      rows.set(key, {
        key,
        section: section.key,
        group: item.group ?? null,
        code: item.group ?? item.code ?? "",
        label: item.group_label ?? item.label,
        detail: item.group_label && item.group_label !== item.label ? item.label : null,
        scope: itemScope(item),
        extra: 0,
      })
    }
  }
  return [...rows.values()]
}

function FirstToTackle({
  checklist,
  stats,
  onOpenChecklist,
}: {
  checklist: Checklist
  stats: ChecklistStats
  onOpenChecklist: (focus: GeoChecklistFocus | null) => void
}) {
  const rows = firstRows(checklist)
  const shown = rows.slice(0, FIRST_LIMIT)
  const restGroups = rows.length - shown.length

  // "Daarna": de handmatige punten, met het blok waar de meeste staan.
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
  } else if (stats.problems.middel + stats.problems.laag > 0) {
    after = `Daarna: ${plural(stats.problems.middel + stats.problems.laag, "punt", "punten")} met ernst Middel of Laag.`
  }
  if (restGroups > 0) after = `En nog ${plural(restGroups, "hoofdregel", "hoofdregels")} met ernst Hoog. ${after}`.trim()

  return (
    <Card flush>
      <CardHeader title="Eerst oppakken" description="Punten met ernst Hoog. Daarna volgen de handmatige punten." />
      {shown.length === 0 ? (
        <p className="px-5 py-4 text-[13px] text-muted-foreground">Geen open punten met ernst Hoog.</p>
      ) : (
        <ul className="divide-y">
          {shown.map((row) => (
            <li key={row.key}>
              <button
                type="button"
                onClick={() => onOpenChecklist({ section: row.section, group: row.group })}
                className="flex w-full items-center gap-3 px-5 py-3 text-left text-[13px] hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none"
              >
                <Dot tone="red" label="Ernst hoog" />
                {row.code && <span className="w-9 shrink-0 text-muted-foreground tabular-nums">{row.code}</span>}
                <span className="min-w-0 flex-1 truncate">
                  <span className="font-medium">{row.label}</span>
                  {row.detail && <span className="ml-3 text-muted-foreground">{row.detail}</span>}
                  {row.extra > 0 && <span className="ml-2 text-muted-foreground">+{row.extra}</span>}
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

// --- Rapport --------------------------------------------------------------------------------------------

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

function GeoReportCard({ report }: { report: LaunchScanDetail | null }) {
  const [open, setOpen] = useState(false)
  const trace = report?.agent_trace ?? null
  const stepCount = trace?.steps?.length ?? 0
  const summary = report?.ai_summary ?? null
  const written = report?.completed_at
    ? new Date(report.completed_at).toLocaleDateString("nl-NL", { day: "numeric", month: "short", year: "numeric" })
    : null
  const hasMore = (summary?.length ?? 0) > REPORT_PREVIEW_CHARS
  const steps = stepCount > 0 && trace ? <AgentSteps trace={trace} /> : null

  return (
    <Card flush>
      <CardHeader
        title="Rapport van de GEO-scan"
        description={
          summary
            ? [
                written ? `Geschreven door de AI-agent op ${written}` : "Geschreven door de AI-agent",
                stepCount > 0 ? plural(stepCount, "stap", "stappen") : null,
              ]
                .filter(Boolean)
                .join(" · ")
            : undefined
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
          {hasMore ? (
            <>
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
            Er is geen AI-rapport gegenereerd (zie de meldingen van de scan).
          </p>
          {steps}
        </>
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
  onOpenChecklist: (focus: GeoChecklistFocus | null) => void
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

function SchemaPerType({
  pages,
  onOpenSchema,
}: {
  pages: LaunchScanPage[] | null
  onOpenSchema: (focus: GeoSchemaFocus | null) => void
}) {
  const rows = pages ? schemaCoverage(pages) : []
  return (
    <Card flush>
      <CardHeader title="Schema per paginatype" description="Pagina's met het verwachte schema" />
      {!pages ? (
        <p className="px-5 py-4 text-[13px] text-muted-foreground">Laden…</p>
      ) : rows.length === 0 ? (
        <p className="px-5 py-4 text-[13px] text-muted-foreground">Geen paginatypes met een verwacht schema.</p>
      ) : (
        <ul className="divide-y">
          {rows.map((row) => (
            <li key={row.key}>
              <button
                type="button"
                onClick={() => onOpenSchema({ pageType: row.pageType, schemaType: row.schemaType })}
                className="flex w-full items-center gap-3 px-5 py-2.5 text-left text-[13px] hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none"
              >
                <span className="min-w-0 flex-1 truncate">{row.label}</span>
                <span
                  className={cn(
                    "shrink-0 tabular-nums",
                    row.have === 0 ? "text-red-700 dark:text-red-400" : row.have < row.total ? "font-medium" : ""
                  )}
                >
                  {formatCount(row.have)} van {formatCount(row.total)}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="flex justify-end border-t px-5 py-3 text-[13px]">
        <button
          type="button"
          onClick={() => onOpenSchema(null)}
          className="inline-flex items-center gap-1.5 font-medium hover:text-primary focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
        >
          Naar Schema <ArrowRight className="size-4" aria-hidden="true" />
        </button>
      </div>
    </Card>
  )
}

function WebshopCard({ checklist, onChange }: { checklist: Checklist; onChange: () => void }) {
  const manual = checklist.webshop_override !== null
  const reasons = checklist.webshop_reasons
  return (
    <Card>
      <div className="flex items-baseline justify-between gap-3">
        <h3 className="text-[15px] font-semibold">Webshop</h3>
        <span className="text-[15px] font-semibold">{checklist.is_webshop ? "Ja" : "Nee"}</span>
      </div>
      <p className="mt-1 text-[13px] text-muted-foreground">
        {manual ? "Zelf ingesteld" : "Automatisch herkend"}
        {reasons.length > 0 ? `: ${reasons.join(", ")}` : ""}.{" "}
        {checklist.is_webshop
          ? "De webshoppunten tellen mee in de checklist."
          : "De webshoppunten staan daarom op n.v.t."}
      </p>
      <button
        type="button"
        onClick={onChange}
        className="mt-3 inline-flex items-center gap-1.5 text-[13px] font-medium hover:text-primary focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
      >
        Wijzigen bij Nieuwe scan <ArrowRight className="size-4" aria-hidden="true" />
      </button>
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

export type GeoOverviewTabProps = {
  checklist: Checklist
  stats: ChecklistStats
  /** Detail van de voltooide scan (rapport, ProRankTracker); null zolang die laadt. */
  report: LaunchScanDetail | null
  /** Pagina's van de nulmeting voor het schema; null zolang ze laden (of zonder nulmeting). */
  schemaPages: LaunchScanPage[] | null
  /** Domein of naam van de klant, voor de uitleg bij AI-zichtbaarheid. */
  siteName: string
  aiVisibilityHref: string | null
  onOpenChecklist: (focus: GeoChecklistFocus | null) => void
  onOpenSchema: (focus: GeoSchemaFocus | null) => void
  /** "Wijzigen bij Nieuwe scan": opent het venster Nieuwe scan. */
  onChangeWebshop: () => void
}

/** Tab Overzicht van fase 2: tegels, eerst oppakken, rapport, AI-zichtbaarheid, stand per blok, schema en webshop. */
export function GeoOverviewTab({
  checklist,
  stats,
  report,
  schemaPages,
  siteName,
  aiVisibilityHref,
  onOpenChecklist,
  onOpenSchema,
  onChangeWebshop,
}: GeoOverviewTabProps) {
  const schema = schemaPages ? schemaSummary(schemaPages) : null
  const { problems } = stats

  return (
    <div className="space-y-5">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <TileButton onClick={() => onOpenChecklist(null)}>
          <Tile
            className="h-full"
            label="Punten afgerond"
            value={`${formatCount(stats.done)} van ${formatCount(stats.total)}`}
            hint={`${formatCount(stats.open)} open · ${formatCount(stats.nvt)} n.v.t.`}
          />
        </TileButton>
        <TileButton onClick={() => onOpenChecklist(null)}>
          <Tile
            className="h-full"
            label="Problemen uit de scan"
            value={formatCount(problems.total)}
            hint={`${formatCount(problems.hoog)} hoog · ${formatCount(problems.middel)} middel · ${formatCount(problems.laag)} laag`}
          />
        </TileButton>
        <TileButton onClick={() => onOpenChecklist(null)}>
          <Tile
            className="h-full"
            label="Handmatig te doen"
            value={formatCount(stats.manualOpen + stats.hintOpen)}
            hint={`${formatCount(stats.manualOpen)} handmatig · ${formatCount(stats.hintOpen)} hint om te bevestigen`}
          />
        </TileButton>
        <TileButton onClick={() => onOpenSchema(null)}>
          <Tile
            className="h-full"
            label="Schema op orde"
            value={schema ? `${formatCount(schema.ok)} van ${formatCount(schema.expected)}` : "—"}
            hint="pagina's met het verwachte schema"
          />
        </TileButton>
      </div>

      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,24rem)]">
        <div className="min-w-0 space-y-5">
          <FirstToTackle checklist={checklist} stats={stats} onOpenChecklist={onOpenChecklist} />
          <GeoReportCard key={report?.id ?? "none"} report={report} />
          {report && <AiVisibilityCard snapshot={report.proranktracker} siteName={siteName} href={aiVisibilityHref} />}
        </div>
        <div className="min-w-0 space-y-5">
          <BlockStand stats={stats} onOpenChecklist={onOpenChecklist} />
          <SchemaPerType pages={schemaPages} onOpenSchema={onOpenSchema} />
          <WebshopCard checklist={checklist} onChange={onChangeWebshop} />
        </div>
      </div>
    </div>
  )
}
