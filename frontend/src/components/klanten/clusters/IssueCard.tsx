"use client"

import { useState } from "react"
import Link from "next/link"
import { ArrowRight, Check, ListPlus, Loader2 } from "lucide-react"

import { formatInt } from "@/components/klanten/analyses/result-parts"
import { Pill } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import {
  ISSUE_TYPE_LABELS,
  KEYWORD_STATUS_CLASSES,
  createClusterIssueTask,
  resolveClusterIssue,
  urlPath,
  type ClusterIssue,
  type ClusterIssueWeek,
  type ClustersOverview,
} from "@/lib/keyword-clusters"
import { cn } from "@/lib/utils"
import { workBoardHref } from "@/lib/work-queue"

/** Kleur van een weektegel per pagina, in volgorde van eerste optreden (eerste indigo, tweede rood, …). */
const PAGE_TILE_CLASSES = [
  "bg-[#eef2ff] text-[#3730a3] dark:bg-indigo-950/50 dark:text-indigo-300",
  "bg-[#fef3f2] text-[#b42318] dark:bg-red-950/40 dark:text-red-300",
  "bg-[#fffaeb] text-[#b54708] dark:bg-amber-950/40 dark:text-amber-300",
  "bg-[#ecfdf3] text-[#027a48] dark:bg-green-950/40 dark:text-green-300",
]
const EMPTY_TILE_CLASS = "bg-[#f2f4f7] text-[#667085] dark:bg-muted dark:text-muted-foreground"

/** Korte pagina-aanduiding voor een tegel: "/seo", "/" of bij een dieper pad het eerste deel ("blog"). */
function tileLabel(url: string) {
  const path = urlPath(url) ?? "/"
  const segments = path.split("?")[0].split("/").filter(Boolean)
  return segments.length <= 1 ? path : segments[0]
}

function errorMessage(err: unknown) {
  return err instanceof Error && err.message ? err.message : "Er ging iets mis."
}

/** Zes weektegels: per week de bovenste pagina en de gemiddelde positie. */
function WeekTiles({ weeks }: { weeks: ClusterIssueWeek[] }) {
  const pageOrder: string[] = []
  for (const week of weeks) {
    if (week.url && !pageOrder.includes(week.url)) pageOrder.push(week.url)
  }
  return (
    <ul className="flex flex-wrap gap-2" aria-label="Bovenste pagina per week">
      {weeks.map((week) => {
        const index = week.url ? pageOrder.indexOf(week.url) : -1
        const hasData = week.url != null && week.position != null
        const description = hasData
          ? `${week.label}: positie ${formatInt(week.position)} met ${urlPath(week.url)}`
          : `${week.label}: geen gegevens`
        return (
          <li
            key={week.week_key}
            title={hasData ? `${urlPath(week.url)}${week.impressions != null ? ` · ${formatInt(week.impressions)} vertoningen` : ""}` : "Geen gegevens"}
            className={cn(
              "flex w-[50px] flex-col items-center rounded-md px-1 py-1.5 text-center leading-tight",
              hasData ? PAGE_TILE_CLASSES[index % PAGE_TILE_CLASSES.length] : EMPTY_TILE_CLASS
            )}
          >
            <span className="sr-only">{description}</span>
            <span aria-hidden="true" className="text-[10px] opacity-80">
              {week.label}
            </span>
            <span aria-hidden="true" className="text-sm font-bold tabular-nums">
              {hasData ? `#${formatInt(week.position)}` : "–"}
            </span>
            <span aria-hidden="true" className="max-w-full truncate text-[10px]">
              {hasData && week.url ? tileLabel(week.url) : " "}
            </span>
          </li>
        )
      })}
    </ul>
  )
}

/**
 * Kaart voor één open probleem (kannibalisatie of verkeerde pagina) met de weektegels, het advies
 * van Claude en de knoppen "Maak taak" (komt als kans in de kolom Kans van de werkvoorraad) en
 * "Markeer als opgelost". Beide knoppen geven het nieuwe
 * overzicht door aan `onOverview`; na "opgelost" valt de kaart daardoor weg.
 */
export function IssueCard({
  issue,
  customerId,
  onOverview,
}: {
  issue: ClusterIssue
  customerId: string
  onOverview: (overview: ClustersOverview) => void
}) {
  const [busy, setBusy] = useState<"task" | "resolve" | null>(null)
  const [error, setError] = useState<string | null>(null)
  const cannibalization = issue.type === "cannibalization"
  const titleId = `probleem-${issue.key}`

  async function run(action: "task" | "resolve") {
    setBusy(action)
    setError(null)
    try {
      const next =
        action === "task"
          ? await createClusterIssueTask(customerId, issue.key)
          : await resolveClusterIssue(customerId, issue.key)
      onOverview(next)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(null)
    }
  }

  const [rankingUrl, targetUrl] = issue.urls

  return (
    <section
      aria-labelledby={titleId}
      className={cn(
        "flex min-w-0 flex-col gap-3 rounded-xl border bg-card px-6 py-5",
        cannibalization && "border-[#fda29b] dark:border-red-500/60"
      )}
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <Pill className={KEYWORD_STATUS_CLASSES[issue.type]}>{ISSUE_TYPE_LABELS[issue.type]}</Pill>
        <h3 id={titleId} className="min-w-0 text-base font-semibold break-words">
          {issue.title}
        </h3>
      </div>

      <p className="text-[13px] text-muted-foreground">{issue.explanation}</p>

      {cannibalization && issue.weeks.length > 0 && <WeekTiles weeks={issue.weeks} />}

      {!cannibalization && rankingUrl && (
        <p className="text-[13px]">
          <span className="text-muted-foreground">Rankt met </span>
          <span className="font-medium break-all" title={rankingUrl}>
            {urlPath(rankingUrl)}
          </span>
          {targetUrl && (
            <>
              <span className="text-muted-foreground"> · doelpagina </span>
              <span className="font-medium break-all" title={targetUrl}>
                {urlPath(targetUrl)}
              </span>
            </>
          )}
        </p>
      )}

      {issue.advice && (
        <div className="rounded-lg bg-[#f9fafb] px-4 py-3 text-[13px] dark:bg-muted/50">
          <p className="text-xs font-semibold text-muted-foreground">Advies (AI)</p>
          <p className="mt-1 whitespace-pre-line">{issue.advice}</p>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        {issue.task_id ? (
          <Button asChild variant="outline">
            <Link href={workBoardHref({ customerId, cardId: issue.task_id })}>
              Bekijk op de werkvoorraad
              <ArrowRight aria-hidden="true" />
            </Link>
          </Button>
        ) : (
          <Button
            onClick={() => void run("task")}
            disabled={busy !== null}
            className="font-semibold"
            title="Zet dit probleem als kans in de kolom Kans van de werkvoorraad"
          >
            {busy === "task" ? <Loader2 className="animate-spin" aria-hidden="true" /> : <ListPlus aria-hidden="true" />}
            Maak taak
          </Button>
        )}
        <Button variant="outline" onClick={() => void run("resolve")} disabled={busy !== null}>
          {busy === "resolve" ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Check aria-hidden="true" />}
          Markeer als opgelost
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
