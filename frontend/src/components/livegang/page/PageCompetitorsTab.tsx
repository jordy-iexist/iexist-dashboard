"use client"

import { Ban, ExternalLink, Loader2, Search, Undo2 } from "lucide-react"
import { useState } from "react"

import { Button } from "@/components/ui/button"
import {
  cmpDiff,
  cmpMedian,
  cmpOwn,
  cmpTop3,
  dateTime,
  isCompetitor,
  isRead,
  nl,
  timeOf,
} from "@/components/livegang/page/page-logic"
import { plural } from "@/components/livegang/scan/content-logic"
import { KeywordEditor, textButton } from "@/components/livegang/scan/content-page-parts"
import { shortDate } from "@/components/livegang/scan/GeoScanRegel"
import { ActionMenu, Card, CardHeader } from "@/components/livegang/scan/ui"
import { customerHref } from "@/lib/active-customer"
import {
  isInsightRunning,
  isJobRunning,
  type ContentPageFull,
  type PageCompetitors,
  type PageSections,
  type Top10Row,
} from "@/lib/content-page"
import type { ContentPageDetail } from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

const th = "px-2.5 py-2.5 text-left text-xs font-medium whitespace-nowrap text-muted-foreground first:pl-5 last:pr-5"
const td = "px-2.5 py-3 align-middle first:pl-5 last:pr-5"

/** Standaardlabels per stap, als de backend geen label meestuurt. */
const STEP_LABELS: Record<string, string> = {
  queued: "in de wachtrij",
  serp: "top 10 ophalen",
  fetching: "pagina's van concurrenten lezen",
  analyzing: "onderwerpen bepalen met Claude",
}

function Bar({ pct }: { pct: number }) {
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted" aria-hidden="true">
      <div
        className="h-full rounded-full bg-[#344054] transition-all dark:bg-foreground/70"
        style={{ width: `${Math.max(4, Math.min(100, pct))}%` }}
      />
    </div>
  )
}

/**
 * Tab Concurrenten (S40): bronregel met ophalen, de vergelijking jij / mediaan / top 3, de onderwerpen
 * ("Schrijf sectie" gaat naar Verbeteren), de top 10 met "Geen concurrent" en "Mensen vragen ook".
 * Staten uit S42: geen focuszoekwoord, nog geen top 10, top 10 wordt opgehaald, pagina niet gelezen.
 */
export function PageCompetitorsTab({
  detail,
  customerId,
  competitors,
  sections,
  analysing,
  onKeywordSaved,
  onAnalyse,
  onRun,
  onSetExcluded,
  onWriteSection,
}: {
  detail: ContentPageFull
  customerId: string
  competitors: { value: PageCompetitors | null; error: string | null }
  sections: PageSections | null
  analysing: boolean
  onKeywordSaved: (next: ContentPageDetail) => void
  onAnalyse: () => void
  /** `fresh` = altijd een nieuwe top 10 bij DataForSEO, ook als Monitoring er een heeft. */
  onRun: (fresh?: boolean) => Promise<void>
  onSetExcluded: (domain: string, excluded: boolean) => Promise<void>
  onWriteSection: (topic: string) => Promise<void>
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const data = competitors.value

  async function perform(action: () => Promise<void>) {
    setBusy(true)
    setError(null)
    try {
      await action()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const errorLine = error && (
    <p role="alert" className="text-[13px] text-red-700 dark:text-red-400">
      {error}
    </p>
  )

  // --- Geen focuszoekwoord ---
  if (!detail.focus_keyword) {
    return (
      <Card className="max-w-2xl space-y-3">
        <div className="space-y-1">
          <h3 className="text-[15px] font-semibold">Nog geen focuszoekwoord</h3>
          <p className="text-[13px] text-muted-foreground">
            Voor de vergelijking met de top 10 is een focuszoekwoord nodig. Laat de AI-analyse het bepalen of stel het zelf
            in.
          </p>
        </div>
        <KeywordEditor
          scanId={detail.scan_id}
          detail={detail}
          onSaved={onKeywordSaved}
          view={(startEdit) => (
            <div className="flex flex-wrap gap-2">
              <Button onClick={startEdit}>Zoekwoord instellen</Button>
              <Button variant="outline" onClick={onAnalyse} disabled={analysing || !detail.is_latest}>
                {analysing && <Loader2 className="animate-spin" aria-hidden="true" />}
                Analyseer met AI
              </Button>
            </div>
          )}
        />
      </Card>
    )
  }

  if (!data) {
    return competitors.error ? (
      <Card>
        <p role="alert" className="text-[13px] text-red-700 dark:text-red-400">
          Vergelijking laden mislukt: {competitors.error}
        </p>
      </Card>
    ) : (
      <div className="h-24 animate-pulse rounded-xl border bg-card" aria-busy="true" />
    )
  }

  const keyword = data.keyword ?? detail.focus_keyword
  const running = isInsightRunning(data.status)
  const hasResult = data.top10.length > 0 || data.comparison.length > 0
  const monitorList = !hasResult && data.monitor_top10 && data.monitor_top10.length > 0 ? data.monitor_top10 : null
  const list = hasResult ? data.top10 : (monitorList ?? [])

  // --- Nog geen top 10 en niets uit Monitoring ---
  if (!running && !hasResult && !monitorList && data.status !== "failed") {
    return (
      <Card className="max-w-2xl space-y-3">
        <div className="space-y-1">
          <h3 className="text-[15px] font-semibold">Nog geen top 10 voor &ldquo;{keyword}&rdquo;</h3>
          <p className="text-[13px] text-muted-foreground">
            Monitoring volgt dit zoekwoord niet. Ophalen via DataForSEO kost minder dan een cent en duurt ongeveer 5
            minuten; daarna leest de scan de pagina&apos;s van de concurrenten.
          </p>
        </div>
        <Button onClick={() => void perform(() => onRun())} disabled={busy}>
          {busy && <Loader2 className="animate-spin" aria-hidden="true" />}
          Top 10 ophalen
        </Button>
        {errorLine}
      </Card>
    )
  }

  const competitorsInList = list.filter(isCompetitor)
  const read = competitorsInList.filter(isRead).length
  const excluded = list.filter((r) => r.excluded && !r.is_own).map((r) => r.domain)
  const sourceText = data.source === "monitoring" || (!hasResult && monitorList) ? "uit Monitoring" : data.source === "dataforseo" ? "via DataForSEO" : null
  const facts = [
    [shortDate(hasResult ? data.fetched_at : (data.monitor_checked_at ?? data.fetched_at)), sourceText]
      .filter(Boolean)
      .join(", ") || null,
    hasResult && competitorsInList.length > 0 ? `${read} van ${plural(competitorsInList.length, "concurrent", "concurrenten")} gelezen` : null,
    excluded.length > 0
      ? `${excluded.slice(0, 2).join(", ")}${excluded.length > 2 ? ` en ${excluded.length - 2} meer` : ""} ${excluded.length === 1 ? "is" : "zijn"} geen concurrent`
      : null,
  ]
    .filter(Boolean)
    .join(" · ")

  const step = data.step
  const stepLabel = step?.label || STEP_LABELS[data.status] || ""
  const stepPct = step && step.total > 0 ? ((step.n - 0.5) / step.total) * 100 : 8

  const missing = data.topics?.missing ?? []
  const covered = data.topics?.covered ?? []
  const writing = isJobRunning(sections?.job)
  const unread = data.top10.filter((r) => isCompetitor(r) && r.fetch_status && !isRead(r))

  return (
    <div className="space-y-5">
      {/* Bronregel */}
      <section className="min-w-0 overflow-hidden rounded-xl border bg-card">
        <div className="flex flex-wrap items-center gap-x-6 gap-y-3 px-5 py-4">
          <div className="min-w-0 flex-1 basis-64">
            <p className="flex items-center gap-2 text-[15px] font-semibold">
              {running && <Loader2 className="size-4 shrink-0 animate-spin text-muted-foreground" aria-hidden="true" />}
              {running ? "Top 10 wordt opgehaald…" : `Top 10 voor “${keyword}”`}
            </p>
            <p className="mt-0.5 text-[13px] text-muted-foreground">
              {running
                ? `${data.started_at ? `Gestart om ${timeOf(data.started_at)}, meestal` : "Meestal"} klaar binnen 5 minuten. Je kunt deze pagina gerust verlaten.`
                : data.status === "failed"
                  ? `Ophalen mislukt${data.error ? `: ${data.error}` : "."}`
                  : !hasResult && monitorList
                    ? `${facts} · nog niet vergeleken`
                    : facts}
            </p>
          </div>
          {!running && (
            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant={hasResult ? "outline" : "default"}
                disabled={busy}
                onClick={() => void perform(() => onRun(hasResult && data.status !== "failed"))}
              >
                {busy && <Loader2 className="animate-spin" aria-hidden="true" />}
                {data.status === "failed" ? "Opnieuw proberen" : hasResult ? "Nieuwe top 10 ophalen" : "Vergelijken met top 10"}
              </Button>
              <ActionMenu
                label="Meer"
                items={[
                  {
                    label: "Zoekresultaten in Google",
                    icon: <Search aria-hidden="true" />,
                    href: `https://www.google.nl/search?${new URLSearchParams({ q: keyword })}`,
                    newTab: true,
                  },
                  {
                    label: "Geen-concurrentlijst in Monitoring",
                    hint: "Geldt voor de hele klant",
                    icon: <Ban aria-hidden="true" />,
                    href: customerHref("monitoring", customerId),
                  },
                ]}
              />
            </div>
          )}
        </div>
        {running && (
          <div className="space-y-2 px-5 pb-4">
            <Bar pct={stepPct} />
            {step && (
              <p className="text-xs text-muted-foreground">
                Stap {step.n} van {step.total}
                {stepLabel ? ` · ${stepLabel}` : ""}
              </p>
            )}
          </div>
        )}
        {error && <div className="border-t px-5 py-3">{errorLine}</div>}
      </section>

      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_380px]">
        <div className="min-w-0 space-y-5">
          {data.comparison.length > 0 ? (
            <Card flush className="overflow-hidden">
              <CardHeader
                title="Jij vs top 10"
                description={`Mediaan over de ${plural(read, "gelezen concurrent", "gelezen concurrenten")}; top 3 = posities 1 t/m 3`}
              />
              <div className="overflow-x-auto">
                <table className="w-full min-w-[560px] text-[13px]">
                  <thead>
                    <tr>
                      <th scope="col" className={th}>Kenmerk</th>
                      <th scope="col" className={th}>Jij</th>
                      <th scope="col" className={th}>Mediaan</th>
                      <th scope="col" className={th}>Top 3</th>
                      <th scope="col" className={th}>Verschil</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.comparison.map((row) => (
                      <tr key={row.key} className="border-t">
                        <td className={cn(td, "font-medium")}>{row.label}</td>
                        <td className={cn(td, "tabular-nums")}>{cmpOwn(row)}</td>
                        <td className={cn(td, "tabular-nums")}>{cmpMedian(row)}</td>
                        <td className={cn(td, "tabular-nums")}>{cmpTop3(row)}</td>
                        <td className={cn(td, row.flag ? "font-semibold" : "text-muted-foreground")}>{cmpDiff(row)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          ) : (
            !running &&
            monitorList && (
              <Card className="space-y-1">
                <h3 className="text-[15px] font-semibold">Nog niet vergeleken</h3>
                <p className="text-[13px] text-muted-foreground">
                  De top 10 uit Monitoring staat klaar. &ldquo;Vergelijken met top 10&rdquo; leest de pagina&apos;s van de
                  concurrenten en laat Claude de onderwerpen bepalen (ongeveer 2 minuten).
                </p>
              </Card>
            )
          )}

          {(missing.length > 0 || covered.length > 0) && (
            <Card flush>
              <CardHeader title="Onderwerpen" description="Door Claude afgeleid uit de koppen en teksten van de top 10" />
              {missing.length > 0 && (
                <div className="pt-3">
                  <p className="px-5 pb-1 text-[13px] font-semibold">Ontbreekt bij jou ({missing.length})</p>
                  <ul className="divide-y">
                    {missing.map((m) => {
                      const proposal = sections?.new_sections.find((s) => s.topic === m.topic)
                      return (
                        <li key={m.topic} className="flex items-center gap-4 px-5 py-2.5 text-[13px]">
                          <span className="min-w-0 flex-1">{m.topic}</span>
                          <span className="shrink-0 text-muted-foreground tabular-nums">
                            {m.covered} van {m.total}
                          </span>
                          {proposal?.suggestion ? (
                            <span className="w-24 shrink-0 text-right text-muted-foreground">Voorstel klaar</span>
                          ) : (
                            <button
                              type="button"
                              className={cn(textButton, "w-24 shrink-0 text-right")}
                              disabled={busy || writing}
                              title={writing ? "Claude schrijft al een sectie; wacht tot die klaar is." : undefined}
                              onClick={() => void perform(() => onWriteSection(m.topic))}
                            >
                              Schrijf sectie
                            </button>
                          )}
                        </li>
                      )
                    })}
                  </ul>
                </div>
              )}
              {covered.length > 0 && (
                <div className={cn("space-y-1 px-5 py-4", missing.length > 0 && "border-t")}>
                  <p className="text-[13px] font-semibold">Heb je al ({covered.length})</p>
                  <p className="text-[13px] text-muted-foreground">{covered.join(" · ")}</p>
                </div>
              )}
            </Card>
          )}
          {hasResult && missing.length === 0 && covered.length === 0 && data.status === "done" && (
            <Card>
              <p className="text-[13px] text-muted-foreground">
                {data.topics?.message ||
                  (data.topics?.state === "not_configured"
                    ? "De onderwerpen zijn niet bepaald: Claude is niet ingesteld."
                    : data.topics?.state === "error"
                      ? "De onderwerpen konden niet worden bepaald."
                      : "Claude vond geen onderwerpen in de pagina's van de top 10.")}
              </p>
            </Card>
          )}
        </div>

        <div className="min-w-0 space-y-5">
          {list.length > 0 && (
            <Card flush>
              <CardHeader
                title="Top 10"
                aside={
                  (hasResult ? data.fetched_at : data.monitor_checked_at) ? (
                    <span className="text-[13px] text-muted-foreground">
                      {shortDate(hasResult ? data.fetched_at : data.monitor_checked_at)}
                    </span>
                  ) : undefined
                }
              />
              <ol className="divide-y">
                {list.map((row) => (
                  <Top10Item
                    key={`${row.position ?? ""}-${row.url}`}
                    row={row}
                    showStats={hasResult}
                    busy={busy}
                    onSetExcluded={(value) => perform(() => onSetExcluded(row.domain, value))}
                  />
                ))}
              </ol>
              {(unread.length > 0 || hasResult) && (
                <div className="space-y-1 border-t px-5 py-3 text-xs text-muted-foreground">
                  {unread.map((r) => (
                    <p key={r.url}>
                      {r.domain}: {r.fetch_error || "pagina niet gelezen"}; telt niet mee in de mediaan.
                    </p>
                  ))}
                  {unread.length > 0 && !running && (
                    <button type="button" className={cn(textButton, "text-xs text-foreground")} disabled={busy} onClick={() => void perform(() => onRun())}>
                      Opnieuw proberen
                    </button>
                  )}
                  <p>&ldquo;Geen concurrent&rdquo; staat in het menu ⋯ en geldt voor de hele klant.</p>
                </div>
              )}
            </Card>
          )}

          {data.paa.length > 0 && (
            <Card flush>
              <CardHeader
                title="Mensen vragen ook"
                aside={<span className="text-[13px] text-muted-foreground">{plural(data.paa.length, "vraag", "vragen")}</span>}
              />
              <ul className="divide-y">
                {data.paa.map((q) => (
                  <li key={q.question} className="flex items-start gap-4 px-5 py-2.5 text-[13px]">
                    <span className="min-w-0 flex-1">{q.question}</span>
                    <span className="shrink-0 text-xs text-muted-foreground">{q.in_text ? "staat erin" : "niet in je tekst"}</span>
                  </li>
                ))}
              </ul>
            </Card>
          )}
          {data.fetched_at && hasResult && (
            <p className="text-xs text-muted-foreground">Vergelijking van {dateTime(data.fetched_at)}.</p>
          )}
        </div>
      </div>
    </div>
  )
}

function Top10Item({
  row,
  showStats,
  busy,
  onSetExcluded,
}: {
  row: Top10Row
  showStats: boolean
  busy: boolean
  onSetExcluded: (excluded: boolean) => Promise<void>
}) {
  const status = row.excluded && !row.is_own
    ? "geen concurrent"
    : !showStats
      ? null
      : row.words != null
        ? `${nl(row.words)} w${row.h2 != null ? ` · ${nl(row.h2)} H2` : ""}`
        : row.fetch_status && !isRead(row)
          ? "niet gelezen"
          : null
  return (
    <li className={cn("flex items-start gap-3 py-3 pr-3 pl-5 text-[13px]", row.is_own && "bg-muted/50")}>
      <span className="w-5 shrink-0 text-muted-foreground tabular-nums">{row.position ?? "—"}</span>
      <span className="min-w-0 flex-1">
        <a
          href={row.url}
          target="_blank"
          rel="noreferrer noopener"
          className="block truncate font-medium hover:underline"
          title={row.url}
        >
          {row.domain}
          {row.is_own && <span className="ml-1.5 font-normal text-muted-foreground">(jij)</span>}
        </a>
        {row.title && <span className="mt-0.5 line-clamp-2 block text-xs text-muted-foreground">{row.title}</span>}
      </span>
      {status && <span className="shrink-0 pt-px text-xs whitespace-nowrap text-muted-foreground tabular-nums">{status}</span>}
      {!row.is_own ? (
        <ActionMenu
          ariaLabel={`Acties voor ${row.domain}`}
          items={[
            row.excluded
              ? {
                  label: "Toch concurrent",
                  hint: "Telt weer mee, voor de hele klant",
                  icon: <Undo2 aria-hidden="true" />,
                  disabled: busy,
                  onSelect: () => void onSetExcluded(false),
                }
              : {
                  label: "Geen concurrent",
                  hint: "Geldt voor de hele klant, ook in Monitoring",
                  icon: <Ban aria-hidden="true" />,
                  disabled: busy,
                  onSelect: () => void onSetExcluded(true),
                },
            { label: "Open pagina", icon: <ExternalLink aria-hidden="true" />, href: row.url, newTab: true },
          ]}
        />
      ) : (
        <span className="size-8 shrink-0" aria-hidden="true" />
      )}
    </li>
  )
}

