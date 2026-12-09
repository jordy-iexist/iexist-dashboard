"use client"

import { useState } from "react"
import Link from "next/link"
import { ArrowRight, ArrowUp, Ban, EyeOff, Loader2 } from "lucide-react"

import { formatInt, shortUrl } from "@/components/klanten/analyses/result-parts"
import {
  errorMessage,
  formatDayMonth,
  formatPosition,
} from "@/components/klanten/monitoring/monitor-parts"
import { Pill } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import {
  ignoreChange,
  prioritizeChange,
  setDomainExcluded,
  type ChangeKeyword,
  type DiffLine,
  type ExcludedDomain,
  type Metric,
  type MonitorChange,
} from "@/lib/competitor-monitor"
import { cn } from "@/lib/utils"
import { workBoardHref } from "@/lib/work-queue"

const DIFF_ROW: Record<DiffLine["op"], { sign: string; label: string; row: string; sign_class: string }> = {
  add: {
    sign: "+",
    label: "Toegevoegd",
    row: "bg-[#ecfdf3] text-[#344054] dark:bg-green-950/40 dark:text-green-100",
    sign_class: "text-[#027a48] dark:text-green-300",
  },
  remove: {
    sign: "−",
    label: "Weggehaald",
    row: "bg-[#fef3f2] text-[#b42318] dark:bg-red-950/40 dark:text-red-300",
    sign_class: "text-[#b42318] dark:text-red-300",
  },
  context: {
    sign: " ",
    label: "Context",
    row: "text-[#344054] dark:text-foreground/80",
    sign_class: "text-[#98a2b3]",
  },
}

/** Eén regel in het verschilblok: teken (+, − of niets), een kenmerk bij koppen en de tekst. */
function DiffRow({ line }: { line: DiffLine }) {
  const style = DIFF_ROW[line.op]
  return (
    <li className={cn("flex items-start gap-2.5 px-2.5 py-1.5", style.row)}>
      <span aria-hidden="true" className={cn("w-2.5 shrink-0 text-[13px] leading-[18px] font-bold", style.sign_class)}>
        {style.sign}
      </span>
      {line.op !== "context" && <span className="sr-only">{style.label}: </span>}
      <span className="min-w-0 flex-1 text-xs leading-[18px] font-medium break-words">
        {line.heading && (
          <span className="mr-1.5 rounded bg-black/5 px-1 py-px text-[10px] font-semibold tracking-wide uppercase opacity-70 dark:bg-white/10">
            {line.level ? `H${line.level}` : "Kop"}
          </span>
        )}
        {line.text}
      </span>
    </li>
  )
}

function DiffBlock({ lines, truncated }: { lines: DiffLine[]; truncated: boolean }) {
  if (lines.length === 0) {
    return <p className="text-[13px] text-muted-foreground">Geen tekstregels om te tonen.</p>
  }
  return (
    <div className="space-y-1.5">
      <ul aria-label="Verschil in de tekst" className="flex flex-col gap-0.5 overflow-hidden rounded-lg border py-1.5">
        {lines.map((line, index) => (
          <DiffRow key={index} line={line} />
        ))}
      </ul>
      {truncated && (
        <p className="text-xs text-muted-foreground">Niet alle regels worden getoond; het verschil is langer.</p>
      )}
    </div>
  )
}

/** Oud → nieuw voor title of meta description, in dezelfde opmaak als het verschilblok. */
function BeforeAfter({ label, before, after }: { label: string; before: string | null; after: string | null }) {
  return (
    <div className="space-y-1">
      <p className="text-[11px] font-medium text-muted-foreground">{label}</p>
      <ul className="flex flex-col gap-0.5 overflow-hidden rounded-lg border py-1.5">
        <DiffRow line={{ op: "remove", text: before?.trim() || "(leeg)", heading: false, level: null }} />
        <DiffRow line={{ op: "add", text: after?.trim() || "(leeg)", heading: false, level: null }} />
      </ul>
    </div>
  )
}

function MetricCell({ label, metric }: { label: string; metric: Metric }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-[11px] text-muted-foreground">{label}</dt>
      <dd className="text-[13px] font-semibold tabular-nums">
        {formatInt(metric.before)} → {formatInt(metric.after)}
      </dd>
    </div>
  )
}

function KeywordRows({ keywords }: { keywords: ChangeKeyword[] }) {
  if (keywords.length === 0) return null
  return (
    <div className="space-y-1">
      <p className="text-[11px] font-medium text-muted-foreground">Zoekwoorden</p>
      <ul className="divide-y rounded-lg border text-[13px]">
        {keywords.map((keyword) => (
          <li key={keyword.keyword} className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 px-3 py-1.5">
            <span className="min-w-0 flex-1 font-medium break-words">{keyword.keyword}</span>
            <span className="tabular-nums">
              <span className="text-muted-foreground">deze pagina </span>#{keyword.position}
            </span>
            <span className="tabular-nums">
              <span className="text-muted-foreground">klant </span>
              {formatPosition(keyword.customer_position)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}

/** Uitleg bij een nieuwe concurrent: soort, positie en zoekwoord, en of het een contentkans raakt. */
function NewCompetitorInfo({ change, customerName }: { change: MonitorChange; customerName: string }) {
  const best = change.keywords[0]
  const knownDomain = change.detail.known_domain
  return (
    <div className="space-y-1.5 rounded-lg border px-4 py-3 text-[13px]">
      <p className="font-semibold">
        {knownDomain === true
          ? "Nieuwe pagina van een bekend domein"
          : knownDomain === false
            ? "Nieuw domein in de top 10"
            : "Nieuw in de top 10"}
      </p>
      {best && (
        <p>
          Staat op <span className="font-semibold tabular-nums">#{best.position}</span> voor “{best.keyword}”
          {change.keywords.length > 1 && (
            <span className="text-muted-foreground">
              {" "}
              (en nog {change.keywords.length - 1} {change.keywords.length - 1 === 1 ? "zoekwoord" : "zoekwoorden"})
            </span>
          )}
          .
        </p>
      )}
      {change.detail.opportunity && (
        <p className="flex flex-wrap items-center gap-1.5">
          <Pill className="bg-[#f4f3ff] text-[#5925dc] dark:bg-violet-900/30 dark:text-violet-300">Contentkans</Pill>
          <span>Dit zoekwoord is ook een contentkans van {customerName}.</span>
        </p>
      )}
    </div>
  )
}

/**
 * Paneel "Wat veranderde er?" voor de gekozen wijziging (470 px in het ontwerp).
 *
 * - Content: het verschilblok en de cijfers Woorden, H2’s en FAQ (voor → na).
 * - Title / meta: oud → nieuw voor wat er wijzigde.
 * - Nieuwe concurrent: nieuw domein of nieuwe pagina, positie en zoekwoord, en of het een contentkans is.
 * - "Prioriteit verhogen" zet een kaart in de werkvoorraad; daarna een link naar die kaart.
 * - "Negeren" verbergt de wijziging; de view haalt hem dan uit de lijst.
 * - "Geen concurrent" sluit het hele domein uit (ook bij Zoekwoorden › Concurrenten); de view haalt
 *   dan alle wijzigingen van dat domein weg en werkt het blok "Niet als concurrent geteld" bij.
 */
export function ChangeDetail({
  change,
  customerId,
  customerName,
  onUpdated,
  onIgnored,
  onDomainExcluded,
}: {
  change: MonitorChange
  customerId: string
  customerName: string
  onUpdated: (change: MonitorChange) => void
  onIgnored: (change: MonitorChange) => void
  /** Het domein is uitgesloten; `domains` is de bijgewerkte lijst van uitgesloten domeinen. */
  onDomainExcluded: (domain: string, domains: ExcludedDomain[]) => void
}) {
  const [busy, setBusy] = useState<"prioritize" | "ignore" | "exclude" | null>(null)
  const [error, setError] = useState<string | null>(null)
  const { detail } = change

  async function run(action: "prioritize" | "ignore" | "exclude") {
    setBusy(action)
    setError(null)
    try {
      if (action === "prioritize") {
        onUpdated(await prioritizeChange(customerId, change.id))
      } else if (action === "ignore") {
        await ignoreChange(customerId, change.id)
        onIgnored(change)
      } else {
        const { domains } = await setDomainExcluded(customerId, change.domain, true)
        onDomainExcluded(change.domain, domains)
      }
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(null)
    }
  }

  const comparedAt = formatDayMonth(detail.compared_at)
  const foundAt = formatDayMonth(change.detected_at)
  const metrics: { label: string; metric: Metric }[] = []
  if (detail.words) metrics.push({ label: "Woorden", metric: detail.words })
  if (detail.h2) metrics.push({ label: "H2’s", metric: detail.h2 })
  if (detail.faq) metrics.push({ label: "FAQ", metric: detail.faq })
  const titleChanged = detail.title_before !== null || detail.title_after !== null
  const metaChanged = detail.meta_before !== null || detail.meta_after !== null

  return (
    <section
      aria-labelledby="monitoring-detail"
      className="flex min-w-0 flex-col gap-3.5 rounded-xl border bg-card px-6 py-5"
    >
      <div className="space-y-1">
        <h2 id="monitoring-detail" className="text-base font-semibold">
          Wat veranderde er?
        </h2>
        <p className="text-[13px] text-muted-foreground">
          <a
            href={change.url}
            target="_blank"
            rel="noopener noreferrer"
            className="break-all text-foreground underline-offset-4 hover:underline"
          >
            {shortUrl(change.url)}
          </a>
          {comparedAt
            ? ` · vergeleken met snapshot van ${comparedAt}`
            : foundAt
              ? ` · voor het eerst gezien op ${foundAt}`
              : null}
        </p>
      </div>

      {change.kind === "content" && (
        <>
          <DiffBlock lines={detail.lines} truncated={detail.lines_truncated} />
          {(metrics.length > 0 || detail.change_pct !== null) && (
            <dl className="flex flex-wrap gap-x-4 gap-y-2">
              {metrics.map(({ label, metric }) => (
                <MetricCell key={label} label={label} metric={metric} />
              ))}
              {detail.change_pct !== null && (
                <div className="flex flex-col gap-0.5">
                  <dt className="text-[11px] text-muted-foreground">Tekst gewijzigd</dt>
                  <dd className="text-[13px] font-semibold tabular-nums">{formatInt(detail.change_pct)}%</dd>
                </div>
              )}
            </dl>
          )}
        </>
      )}

      {change.kind === "title_meta" && (
        <div className="space-y-3">
          {titleChanged && <BeforeAfter label="Title" before={detail.title_before} after={detail.title_after} />}
          {metaChanged && (
            <BeforeAfter label="Meta description" before={detail.meta_before} after={detail.meta_after} />
          )}
          {!titleChanged && !metaChanged && (
            <p className="text-[13px] text-muted-foreground">Geen oude en nieuwe tekst beschikbaar.</p>
          )}
        </div>
      )}

      {change.kind === "new_competitor" && <NewCompetitorInfo change={change} customerName={customerName} />}

      <KeywordRows keywords={change.keywords} />

      {change.advice?.trim() && (
        <div className="space-y-1.5 rounded-lg bg-[#f5f7ff] px-3.5 py-3 dark:bg-indigo-950/40">
          <p className="text-xs font-semibold text-[#3730a3] dark:text-indigo-300">Advies (AI)</p>
          <p className="text-[13px] font-medium whitespace-pre-line">{change.advice}</p>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2.5">
        {change.work_item_id || change.status === "prioritized" ? (
          <Button asChild variant="outline">
            <Link href={workBoardHref({ customerId, cardId: change.work_item_id })}>
              Bekijk in werkvoorraad
              <ArrowRight aria-hidden="true" />
            </Link>
          </Button>
        ) : (
          <Button onClick={() => void run("prioritize")} disabled={busy !== null} className="font-semibold">
            {busy === "prioritize" ? (
              <Loader2 className="animate-spin" aria-hidden="true" />
            ) : (
              <ArrowUp aria-hidden="true" />
            )}
            Prioriteit verhogen
          </Button>
        )}
        <Button variant="outline" onClick={() => void run("ignore")} disabled={busy !== null}>
          {busy === "ignore" ? <Loader2 className="animate-spin" aria-hidden="true" /> : <EyeOff aria-hidden="true" />}
          Negeren
        </Button>
        <Button
          variant="ghost"
          onClick={() => void run("exclude")}
          disabled={busy !== null}
          title={`Telt ${change.domain} niet meer als concurrent, ook bij Zoekwoorden › Concurrenten`}
        >
          {busy === "exclude" ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Ban aria-hidden="true" />}
          Geen concurrent
        </Button>
      </div>
      {error && (
        <p role="alert" className="text-[13px] text-red-700 dark:text-red-400">
          {error}
        </p>
      )}
    </section>
  )
}
