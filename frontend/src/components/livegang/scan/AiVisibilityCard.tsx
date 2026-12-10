"use client"

import { ArrowRight } from "lucide-react"
import Link from "next/link"

import { formatNumber } from "@/components/livegang/comparison-parts"
import { Card, CardHeader, SectionLabel } from "@/components/livegang/scan/ui"
import { PRT_PLATFORMS, type PrtPrompt, type ProRankTrackerSnapshot } from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

const PROMPTS_SHOWN = 3

const th = "px-3 py-2 text-left text-xs font-normal text-muted-foreground first:pl-5 last:pr-5"
const thRight = cn(th, "text-right")
const td = "border-t px-3 py-2.5 align-middle text-[13px] first:pl-5 last:pr-5"
const tdRight = cn(td, "text-right tabular-nums")

function shortDate(value: string | null | undefined): string | null {
  if (!value) return null
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return null
  return date.toLocaleDateString("nl-NL", { day: "numeric", month: "short", year: "numeric" })
}

/** Op hoeveel platforms de prompt de site toont. */
function shownOn(prompt: PrtPrompt): number {
  return PRT_PLATFORMS.filter((p) => prompt.platforms?.[p.key]?.status === "shown").length
}

function Figure({ label, value, hint }: { label: string; value: React.ReactNode; hint: string }) {
  return (
    <div className="min-w-0">
      <p className="truncate text-xs text-muted-foreground">{label}</p>
      <p className="mt-0.5 text-lg font-semibold tabular-nums">{value}</p>
      <p className="truncate text-[11px] text-muted-foreground" title={hint}>
        {hint}
      </p>
    </div>
  )
}

function AllPromptsLink({ href }: { href: string | null | undefined }) {
  if (!href) return null
  return (
    <Link
      href={href}
      className="inline-flex shrink-0 items-center gap-1.5 font-medium hover:text-primary focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
    >
      Alle prompts en het verloop <ArrowRight className="size-4" aria-hidden="true" />
    </Link>
  )
}

/**
 * Kaart AI-zichtbaarheid op het Overzicht van fase 2: de ProRankTracker-cijfers die de GEO-scan heeft
 * opgehaald (score, totalen, per platform en de beste drie prompts). De volledige lijst en het verloop
 * staan op de eigen pagina AI-zichtbaarheid van de klant.
 */
export function AiVisibilityCard({
  snapshot,
  siteName,
  href,
}: {
  /** Snapshot van de scan; undefined/null = scan van vóór de koppeling. */
  snapshot: ProRankTrackerSnapshot | null | undefined
  /** Naam of domein van de klant in de uitleg ("… iexist.nl noemen …"). */
  siteName: string
  /** Eigen pagina AI-zichtbaarheid van de klant. */
  href: string | null | undefined
}) {
  const fetched = shortDate(snapshot?.fetched_at)
  const description = `Of AI-zoekmachines ${siteName} noemen bij de prompts in ProRankTracker.${fetched ? ` Opgehaald op ${fetched}.` : ""}`

  // Lege en foutstaten: dezelfde gevallen als de eigen pagina, in één regel.
  let empty: { text: string; tone?: "red" } | null = null
  if (!snapshot) {
    empty = {
      text: "Deze scan is gemaakt vóór de ProRankTracker-koppeling en bevat geen AI-zichtbaarheid. Een nieuwe scan haalt de cijfers op.",
    }
  } else if (snapshot.state === "not_tracked") {
    empty = {
      text: "Deze site wordt (nog) niet getrackt in ProRankTracker. URL's en prompts voeg je daar toe; de volgende scan haalt de cijfers op.",
    }
  } else if (snapshot.state === "not_configured") {
    empty = { text: "ProRankTracker is niet gekoppeld: het API-token ontbreekt op de server." }
  } else if (snapshot.state === "error" || !snapshot.totals || !snapshot.platforms) {
    empty = { text: `ProRankTracker kon niet worden uitgelezen: ${snapshot.message ?? "onbekende fout"}`, tone: "red" }
  }

  if (empty || !snapshot?.totals || !snapshot.platforms) {
    return (
      <Card flush>
        <CardHeader title="AI-zichtbaarheid" description="Of AI-zoekmachines de klant noemen bij de prompts in ProRankTracker." />
        <p className={cn("px-5 py-4 text-[13px]", empty?.tone === "red" ? "text-red-700 dark:text-red-400" : "text-muted-foreground")}>
          {empty?.text}
        </p>
        {href && (
          <div className="flex justify-end border-t px-5 py-3 text-[13px]">
            <AllPromptsLink href={href} />
          </div>
        )}
      </Card>
    )
  }

  const { totals, platforms } = snapshot
  const prompts = [...snapshot.prompts].sort((a, b) => (b.visibility ?? -1) - (a.visibility ?? -1))
  const top = prompts.slice(0, PROMPTS_SHOWN)
  const rest = Math.max(0, prompts.length - top.length)

  return (
    <Card flush>
      <CardHeader
        title="AI-zichtbaarheid"
        description={description}
        aside={
          totals.visibility != null ? (
            <p className="shrink-0 text-right text-xl font-semibold tabular-nums">
              {formatNumber(totals.visibility, 0)} / 100
            </p>
          ) : undefined
        }
      />

      <div className="grid grid-cols-2 gap-4 px-5 py-4 sm:grid-cols-4">
        <Figure label="Vertoningen" value={formatNumber(totals.appearances)} hint="keer in een AI-antwoord" />
        <Figure label="Vermeldingen" value={formatNumber(totals.mentions)} hint="keer bij naam genoemd" />
        <Figure label="Links" value={formatNumber(totals.links)} hint={`keer gelinkt naar ${siteName}`} />
        <Figure label="Prompts" value={formatNumber(totals.prompts)} hint="getrackt in ProRankTracker" />
      </div>

      {snapshot.errors.length > 0 && (
        <ul className="space-y-1 border-t px-5 py-3 text-[13px] text-amber-800 dark:text-amber-300">
          {snapshot.errors.map((e) => (
            <li key={e}>{e}</li>
          ))}
        </ul>
      )}

      <div className="border-t">
        <SectionLabel className="px-5 pt-3 pb-1 text-[13px] font-semibold tracking-normal text-foreground normal-case">
          Per platform
        </SectionLabel>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[34rem]">
            <thead>
              <tr>
                <th scope="col" className={th}>Platform</th>
                <th scope="col" className={thRight}>Zichtbaarheid</th>
                <th scope="col" className={th}>Getoond bij</th>
                <th scope="col" className={thRight}>Vermeldingen</th>
                <th scope="col" className={thRight}>Links</th>
                <th scope="col" className={thRight}>Gem. linkpositie</th>
              </tr>
            </thead>
            <tbody>
              {PRT_PLATFORMS.map(({ key, label }) => {
                const stats = platforms[key]
                const tracked = !!stats && stats.prompts_tracked > 0
                return (
                  <tr key={key}>
                    <td className={cn(td, "font-medium whitespace-nowrap")}>{label}</td>
                    <td className={tdRight}>{tracked ? formatNumber(stats.visibility, 0) : "—"}</td>
                    <td className={cn(td, "whitespace-nowrap")}>
                      {tracked ? (
                        `${stats.prompts_shown} van ${stats.prompts_tracked} prompts`
                      ) : (
                        <span className="text-muted-foreground">niet getrackt</span>
                      )}
                    </td>
                    <td className={tdRight}>{tracked ? formatNumber(stats.mentions) : "—"}</td>
                    <td className={tdRight}>{tracked ? formatNumber(stats.links) : "—"}</td>
                    <td className={tdRight}>{tracked ? formatNumber(stats.links_avg, 1) : "—"}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>

      <div className="border-t">
        <SectionLabel className="px-5 pt-3 pb-1 text-[13px] font-semibold tracking-normal text-foreground normal-case">
          Prompts
        </SectionLabel>
        {top.length === 0 ? (
          <p className="px-5 pb-4 text-[13px] text-muted-foreground">
            Er staan voor deze site nog geen prompts in ProRankTracker.
          </p>
        ) : (
          <table className="w-full">
            <thead>
              <tr>
                <th scope="col" className={th}>Prompt</th>
                <th scope="col" className={thRight}>Score</th>
                <th scope="col" className={th}>Getoond op</th>
              </tr>
            </thead>
            <tbody>
              {top.map((prompt) => {
                const shown = shownOn(prompt)
                return (
                  <tr key={prompt.prompt_id}>
                    <td className={cn(td, "max-w-0 w-full")}>
                      <span className="block truncate" title={prompt.prompt}>
                        {prompt.prompt}
                      </span>
                    </td>
                    <td className={cn(tdRight, "font-medium")}>{formatNumber(prompt.visibility, 0)}</td>
                    <td className={cn(td, "text-xs whitespace-nowrap text-muted-foreground")}>
                      {shown > 0 ? `${shown} van ${PRT_PLATFORMS.length} platforms` : "nergens genoemd"}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 border-t px-5 py-3 text-[13px]">
        <span className="text-muted-foreground">
          {rest > 0 ? `Nog ${rest} ${rest === 1 ? "prompt" : "prompts"}. ` : ""}Prompts toevoegen doe je in ProRankTracker.
        </span>
        <AllPromptsLink href={href} />
      </div>
    </Card>
  )
}
