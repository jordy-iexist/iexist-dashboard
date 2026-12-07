"use client"

import { useEffect, useMemo, useState } from "react"
import Link from "next/link"
import {
  ArrowRight,
  FileText,
  Lightbulb,
  Loader2,
  Play,
  Puzzle,
  RefreshCw,
  RotateCcw,
  SearchX,
  SlidersHorizontal,
  UserRound,
} from "lucide-react"

import { ResultCard, formatInt, formatShortDate } from "@/components/klanten/analyses/result-parts"
import { BriefsConfirmDialog } from "@/components/klanten/zoekwoorden/kansen/BriefsConfirmDialog"
import { DubbelBouwenCard } from "@/components/klanten/zoekwoorden/kansen/DubbelBouwenCard"
import { KansenKpis } from "@/components/klanten/zoekwoorden/kansen/KansenKpis"
import { KansenSkeleton } from "@/components/klanten/zoekwoorden/kansen/KansenSkeleton"
import { KansenTable } from "@/components/klanten/zoekwoorden/kansen/KansenTable"
import { ScoreSettingsDialog } from "@/components/klanten/zoekwoorden/kansen/ScoreSettingsDialog"
import { ScoreUitlegCard } from "@/components/klanten/zoekwoorden/kansen/ScoreUitlegCard"
import { TypeTabs } from "@/components/klanten/zoekwoorden/kansen/TypeTabs"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { PollingFailedNotice } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { usePolling } from "@/hooks/use-polling"
import { customerHref } from "@/lib/active-customer"
import { analysisHref } from "@/lib/competitor-analysis"
import {
  OpportunitiesError,
  defaultSelection,
  fetchOpportunities,
  filterOpportunities,
  isBriefInProgress,
  isOpportunitiesActive,
  startOpportunities,
  type KeywordOpportunitiesOverview,
  type OpportunitiesBlocked,
  type OpportunitiesStatus,
  type Opportunity,
  type OpportunityFilter,
} from "@/lib/keyword-opportunities"

export type KansenViewProps = {
  customerId: string
  customerName: string
  domain: string
}

const POLL_INTERVAL_MS = 3000
/** Rustiger verversen zolang er alleen een analyse of brief loopt (dat duurt minuten). */
const BRIEF_POLL_INTERVAL_MS = 5000
/** Zoveel rondes nog verversen nadat een analyse voor briefs klaar is. */
const GRACE_ROUNDS = 2

function hasBriefAnalysis(overview: KeywordOpportunitiesOverview | null) {
  return overview?.opportunities.some((item) => item.brief?.status === "analysis") ?? false
}

/** Wat er gebeurt tijdens een lopende run. */
const STATUS_LINES: Partial<Record<OpportunitiesStatus, string>> = {
  pending: "In de wachtrij…",
  collecting: "Content gap, posities 11–50 en verloren posities verzamelen uit Ahrefs en PRT…",
  enriching: "Traffic potential, CPC en parent topic ophalen uit Ahrefs…",
  grouping: "Gelijksoortige zoekwoorden samenvoegen en indelen op de diensten uit het klantprofiel…",
}

const BLOCKED_TEXTS: Record<OpportunitiesBlocked, { title: string; text: string }> = {
  ahrefs_not_configured: {
    title: "Ahrefs is niet ingesteld",
    text: "De zoekwoordkansen halen hun posities en cijfers uit Ahrefs. Stel eerst een Ahrefs-sleutel in.",
  },
}

function errorMessage(err: unknown) {
  return err instanceof Error && err.message ? err.message : "Er ging iets mis."
}

/** Basis van de standaardselectie: een nieuwe run of andere gewichten geven een nieuwe top 3. */
function selectionBasis(overview: KeywordOpportunitiesOverview) {
  const { traffic, feasibility, value } = overview.weights
  return `${overview.completed_at ?? ""}|${traffic}-${feasibility}-${value}`
}

function ContentGapLink({ customerId }: { customerId: string }) {
  return (
    <Button asChild variant="outline" size="sm">
      <Link href={customerHref("zoekwoordContentGap", customerId)}>
        <Puzzle aria-hidden="true" />
        Naar Content gap
      </Link>
    </Button>
  )
}

/** Geblokkeerd zonder resultaat: uitleg. */
function BlockedCard({ reason }: { reason: OpportunitiesBlocked }) {
  const { title, text } = BLOCKED_TEXTS[reason]
  return (
    <section
      aria-labelledby="kansen-geblokkeerd"
      className="flex flex-col items-center gap-3 rounded-xl border border-dashed bg-card px-6 py-10 text-center"
    >
      <span className="flex size-10 items-center justify-center rounded-full bg-muted">
        <Lightbulb className="size-5 text-muted-foreground" aria-hidden="true" />
      </span>
      <h2 id="kansen-geblokkeerd" className="text-base font-semibold">
        {title}
      </h2>
      <p className="max-w-xl text-[13px] text-muted-foreground">{text}</p>
    </section>
  )
}

/** Nog geen resultaat: uitleg en de knop om de eerste run te starten. */
function StartCard({
  overview,
  customerName,
  busy,
  onStart,
}: {
  overview: KeywordOpportunitiesOverview
  customerName: string
  busy: boolean
  onStart: () => void
}) {
  return (
    <section
      aria-labelledby="kansen-starten"
      className="flex flex-col items-center gap-3 rounded-xl border border-dashed bg-card px-6 py-10 text-center"
    >
      <span className="flex size-10 items-center justify-center rounded-full bg-muted">
        <Lightbulb className="size-5 text-muted-foreground" aria-hidden="true" />
      </span>
      <h2 id="kansen-starten" className="text-base font-semibold">
        Nog geen zoekwoordkansen berekend
      </h2>
      <p className="max-w-xl text-[13px] text-muted-foreground">
        Zet de content gap, de zoekwoorden op positie 11–50 en de zoekwoorden die posities verliezen in één lijst.
        Elke kans krijgt een score op verkeerspotentieel, haalbaarheid en waarde voor {customerName}; gelijksoortige
        zoekwoorden worden samengevoegd tot één kans.
      </p>
      <Button onClick={onStart} disabled={busy} className="mt-1 font-semibold">
        {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Play aria-hidden="true" />}
        {overview.status === "failed" ? "Opnieuw berekenen" : "Kansen berekenen"}
      </Button>
      <p className="text-xs text-muted-foreground">Kost maximaal {formatInt(overview.max_units)} Ahrefs-units.</p>
    </section>
  )
}

/** Resultaat zonder kansen. */
function EmptyResult({ customerName }: { customerName: string }) {
  return (
    <div className="flex flex-col items-center gap-2 rounded-lg border border-dashed px-4 py-8 text-center">
      <SearchX className="size-5 text-muted-foreground" aria-hidden="true" />
      <p className="text-sm font-medium">Geen kansen gevonden</p>
      <p className="max-w-xl text-[13px] text-muted-foreground">
        Er is geen gap-zoekwoord, geen zoekwoord op positie 11–50 en geen zoekwoord waarop {customerName} posities
        verliest. Haal de content gap op of bereken de kansen later opnieuw.
      </p>
    </div>
  )
}

/**
 * Zoekwoorden › Zoekwoordkansen van één klant (Figma 47 · Zoekwoorden – Zoekwoordkansen).
 *
 * - Bij het openen wordt de stand opgehaald; zonder gegevens is de status `idle`.
 * - Zolang er een run loopt wordt het elke 3 seconden ververst; een eerder resultaat blijft
 *   dan zichtbaar met een balk "Wordt bijgewerkt…".
 * - De selectie voor een brief is standaard de top 3 (zonder "Later" en zonder bestaande brief);
 *   na een nieuwe run of andere gewichten begint die opnieuw.
 * - "Briefs maken" start een concurrentieanalyse met `auto_brief`; de briefs volgen vanzelf.
 *   Zolang een rij een lopende analyse (`analysis`) of een brief in de maak heeft, wordt elke
 *   5 seconden ververst, zodat de actie vanzelf "Brief bekijken" wordt.
 */
export function KansenView({ customerId, customerName, domain }: KansenViewProps) {
  const [overview, setOverview] = useState<KeywordOpportunitiesOverview | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [actionInfo, setActionInfo] = useState<string | null>(null)
  const [filter, setFilter] = useState<OpportunityFilter>("all")
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [briefTargets, setBriefTargets] = useState<Opportunity[] | null>(null)
  const [briefStarted, setBriefStarted] = useState<{ analysisId: string; count: number } | null>(null)
  // Na het einde van de analyse nog een paar rondes verversen: de worker maakt de briefs pas direct
  // ná `completed` aan, dus een ronde daartussen ziet even geen brief.
  const [graceRounds, setGraceRounds] = useState(0)
  const [selection, setSelection] = useState<{ basis: string | null; keys: ReadonlySet<string> }>({
    basis: null,
    keys: new Set(),
  })

  useEffect(() => {
    let ignore = false
    fetchOpportunities(customerId)
      .then((next) => {
        if (ignore) return
        setOverview(next)
        setLoadError(null)
      })
      .catch((err: unknown) => {
        if (!ignore) setLoadError(errorMessage(err))
      })
    return () => {
      ignore = true
    }
  }, [customerId, attempt])

  const active = overview !== null && isOpportunitiesActive(overview.status)

  // Is de lopende run klaar, dan is de melding "er loopt al een run" achterhaald.
  const [wasActive, setWasActive] = useState(active)
  if (active !== wasActive) {
    setWasActive(active)
    if (!active) setActionInfo(null)
  }

  // Nieuwe run of andere gewichten: de standaardselectie opnieuw zetten.
  if (overview?.has_result) {
    const basis = selectionBasis(overview)
    if (selection.basis !== basis) {
      setSelection({ basis, keys: new Set(defaultSelection(overview)) })
    }
  }

  const briefsInProgress = overview?.opportunities.some((item) => isBriefInProgress(item.brief)) ?? false

  const { failing } = usePolling(
    async () => {
      const next = await fetchOpportunities(customerId)
      const analysisEnded = hasBriefAnalysis(overview) && !hasBriefAnalysis(next)
      setOverview(next)
      setGraceRounds((rounds) => (analysisEnded ? GRACE_ROUNDS : Math.max(0, rounds - 1)))
    },
    active || briefsInProgress || graceRounds > 0,
    active ? POLL_INTERVAL_MS : BRIEF_POLL_INTERVAL_MS
  )

  const opportunities = useMemo(() => overview?.opportunities ?? [], [overview])
  const ranks = useMemo(() => new Map(opportunities.map((item, index) => [item.key, index + 1])), [opportunities])
  const filtered = useMemo(() => filterOpportunities(opportunities, filter), [opportunities, filter])
  // Alleen sleutels die nog in de lijst staan, in de volgorde van de score.
  const selectedRows = useMemo(
    () => opportunities.filter((item) => selection.keys.has(item.key)),
    [opportunities, selection.keys]
  )

  async function reload() {
    const latest = await fetchOpportunities(customerId).catch(() => null)
    if (latest) setOverview(latest)
  }

  async function start() {
    setBusy(true)
    setActionError(null)
    setActionInfo(null)
    try {
      setOverview(await startOpportunities(customerId))
    } catch (err) {
      // 409 = er loopt al een run: de actuele stand tonen (de polling neemt het over).
      if (err instanceof OpportunitiesError && err.status === 409) {
        setActionInfo("Er loopt al een run; de voortgang hieronder wordt vanzelf bijgewerkt.")
      } else {
        setActionError(errorMessage(err))
      }
      await reload()
    } finally {
      setBusy(false)
    }
  }

  function changeSelected(key: string, value: boolean) {
    setSelection((current) => {
      const keys = new Set(current.keys)
      if (value) keys.add(key)
      else keys.delete(key)
      return { ...current, keys }
    })
  }

  const hasResult = overview?.has_result ?? false
  const blocked = overview?.blocked ?? null
  const statusLine = overview ? STATUS_LINES[overview.status] : undefined
  const completedAt = formatShortDate(overview?.completed_at)
  const startDisabled = !overview || active || busy || blocked !== null
  const maxSelected = overview?.max_brief_keywords ?? 0

  const restartButton = (label: string) => (
    <Button size="sm" onClick={() => void start()} disabled={startDisabled}>
      {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <RefreshCw aria-hidden="true" />}
      {label}
    </Button>
  )

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 max-w-3xl space-y-1">
          <p className="text-[13px] text-muted-foreground">
            Zoekwoorden <span aria-hidden="true">/</span> {customerName}
          </p>
          <h1 className="text-2xl font-bold tracking-tight break-words sm:text-[28px]">Zoekwoordkansen</h1>
          <p className="text-[13px] text-muted-foreground">
            Drie bronnen samen: content gap, zoekwoorden op positie 11–20 (bijna in de top 10) en zoekwoorden die
            posities verliezen. Score = verkeerspotentieel × haalbaarheid × waarde voor {customerName}.
          </p>
          <p className="text-xs text-muted-foreground">
            <span className="break-all">{overview?.customer_domain || domain}</span>
            {hasResult && completedAt && (
              <>
                {` · Bijgewerkt op ${completedAt}`}
                {` · ${formatInt(overview?.units)} Ahrefs-units`}
              </>
            )}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {hasResult && (
            <span
              title={
                active
                  ? "Er loopt al een run; wacht tot die klaar is."
                  : overview && !blocked
                    ? `Berekent de kansen opnieuw (maximaal ${formatInt(overview.max_units)} Ahrefs-units).`
                    : undefined
              }
            >
              <Button variant="outline" onClick={() => void start()} disabled={startDisabled}>
                {active || busy ? (
                  <Loader2 className="animate-spin" aria-hidden="true" />
                ) : (
                  <RefreshCw aria-hidden="true" />
                )}
                Opnieuw berekenen
              </Button>
            </span>
          )}
          <Button variant="outline" onClick={() => setSettingsOpen(true)} disabled={!overview}>
            <SlidersHorizontal aria-hidden="true" />
            Score-instellingen
          </Button>
          <span title={hasResult && selectedRows.length === 0 ? "Vink eerst een of meer kansen aan." : undefined}>
            <Button
              className="font-semibold"
              onClick={() => setBriefTargets(selectedRows)}
              disabled={!hasResult || selectedRows.length === 0}
            >
              <FileText aria-hidden="true" />
              Briefs maken ({selectedRows.length})
            </Button>
          </span>
        </div>
      </header>

      {loadError && !overview ? (
        <Notice
          tone="red"
          action={
            <Button size="sm" variant="outline" onClick={() => setAttempt((value) => value + 1)}>
              <RotateCcw aria-hidden="true" />
              Opnieuw proberen
            </Button>
          }
        >
          De zoekwoordkansen konden niet worden opgehaald: {loadError}
        </Notice>
      ) : !overview ? (
        <KansenSkeleton />
      ) : (
        <>
          {(actionError ||
            actionInfo ||
            briefStarted ||
            failing ||
            (hasResult && blocked) ||
            overview.status === "failed" ||
            (hasResult && (overview.stale || overview.gap_selection_changed) && !active) ||
            !overview.gap_available ||
            (hasResult && !overview.has_profile_services) ||
            overview.warnings.length > 0 ||
            (active && hasResult)) && (
            <div className="space-y-2">
              {actionError && <Notice tone="red">{actionError}</Notice>}
              {actionInfo && <Notice tone="neutral">{actionInfo}</Notice>}
              {briefStarted && (
                <Notice
                  tone="neutral"
                  action={
                    <div className="flex flex-wrap gap-2">
                      <Button asChild variant="outline" size="sm">
                        <Link href={analysisHref(customerId, briefStarted.analysisId)}>
                          Naar de analyse
                          <ArrowRight aria-hidden="true" />
                        </Link>
                      </Button>
                      <Button asChild variant="outline" size="sm">
                        <Link href={customerHref("contentBriefs", customerId)}>
                          <FileText aria-hidden="true" />
                          Naar Content briefs
                        </Link>
                      </Button>
                    </div>
                  }
                >
                  <span className="font-medium">
                    Concurrentieanalyse gestart voor {briefStarted.count}{" "}
                    {briefStarted.count === 1 ? "zoekwoord" : "zoekwoorden"}.
                  </span>{" "}
                  De briefs starten automatisch zodra de analyse klaar is.
                </Notice>
              )}
              <PollingFailedNotice failing={failing} />
              {/* Zonder resultaat staat de uitleg in de kaart hieronder. */}
              {hasResult && blocked && (
                <Notice tone="amber">
                  <span className="font-medium">{BLOCKED_TEXTS[blocked].title}.</span> {BLOCKED_TEXTS[blocked].text}
                </Notice>
              )}
              {overview.status === "failed" && (
                <Notice
                  tone="red"
                  // Zonder resultaat staat de knop in de startkaart.
                  action={hasResult ? restartButton("Opnieuw berekenen") : undefined}
                >
                  {hasResult ? "De laatste run is mislukt: " : "Berekenen is mislukt: "}
                  {overview.error || "onbekende fout."}
                  {hasResult && completedAt && (
                    <span className="mt-0.5 block text-xs">De cijfers hieronder zijn van {completedAt}.</span>
                  )}
                </Notice>
              )}
              {hasResult && (overview.stale || overview.gap_selection_changed) && !active && (
                <Notice tone="amber" action={restartButton("Opnieuw berekenen")}>
                  {overview.gap_selection_changed
                    ? "De selectie of het AI-filter in de content gap is gewijzigd. Bereken de kansen opnieuw om die mee te nemen."
                    : "De content gap is vernieuwd sinds deze kansen zijn berekend. Bereken ze opnieuw om de nieuwe gap-zoekwoorden mee te nemen."}
                </Notice>
              )}
              {!overview.gap_available && (
                <Notice tone="amber" action={<ContentGapLink customerId={customerId} />}>
                  Er is nog geen content gap voor deze klant. Zonder die lijst ontbreken de kansen voor een nieuwe
                  pagina; de rest wordt wel berekend.
                </Notice>
              )}
              {hasResult && !overview.has_profile_services && (
                <Notice
                  tone="neutral"
                  action={
                    <Button asChild variant="outline" size="sm">
                      <Link href={customerHref("profiel", customerId)}>
                        <UserRound aria-hidden="true" />
                        Naar klantprofiel
                      </Link>
                    </Button>
                  }
                >
                  Het klantprofiel heeft nog geen diensten. Waarde bestaat daarom alleen uit de CPC; vul de diensten
                  aan en bereken de kansen opnieuw.
                </Notice>
              )}
              {overview.warnings.length > 0 && (
                <Notice tone="amber">
                  {overview.warnings.length === 1 ? (
                    overview.warnings[0]
                  ) : (
                    <ul className="list-disc space-y-0.5 pl-4">
                      {overview.warnings.map((warning, index) => (
                        <li key={index}>{warning}</li>
                      ))}
                    </ul>
                  )}
                </Notice>
              )}
              {active && hasResult && (
                <Notice tone="neutral" icon={<Loader2 className="size-4 shrink-0 animate-spin" aria-hidden="true" />}>
                  <span className="font-medium">Wordt bijgewerkt…</span>
                  {statusLine && <span className="text-muted-foreground"> {statusLine}</span>}
                </Notice>
              )}
            </div>
          )}

          {!hasResult && active ? (
            <div className="space-y-3">
              <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
                <Loader2 className="size-4 shrink-0 animate-spin" aria-hidden="true" />
                {statusLine ?? "Bezig…"}
              </p>
              <KansenSkeleton label={statusLine ?? "Kansen berekenen"} />
            </div>
          ) : !hasResult && blocked ? (
            <BlockedCard reason={blocked} />
          ) : !hasResult ? (
            <StartCard overview={overview} customerName={customerName} busy={busy} onStart={() => void start()} />
          ) : (
            <>
              <KansenKpis overview={overview} />

              <TypeTabs counts={overview.counts} value={filter} onChange={setFilter} />

              <ResultCard
                id="kansen-op-score"
                title="Gerangschikt op score"
                description={
                  <>
                    Geselecteerd voor een brief: standaard de bovenste drie, met de vinkjes aan te passen (maximaal{" "}
                    {formatInt(maxSelected)} per analyse). Gelijksoortige zoekwoorden zijn al samengevoegd tot één
                    kans.
                  </>
                }
              >
                {opportunities.length === 0 ? (
                  <EmptyResult customerName={customerName} />
                ) : filtered.length === 0 ? (
                  <p className="rounded-lg border border-dashed px-4 py-5 text-[13px] text-muted-foreground">
                    Geen kansen van dit type.
                  </p>
                ) : (
                  <KansenTable
                    // Een ander filter begint weer bij de eerste 25 rijen.
                    key={filter}
                    rows={filtered}
                    ranks={ranks}
                    customerId={customerId}
                    selected={selection.keys}
                    maxSelected={maxSelected}
                    onSelectedChange={changeSelected}
                    onBrief={(row) => setBriefTargets([row])}
                  />
                )}
              </ResultCard>

              <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_420px]">
                <ScoreUitlegCard
                  weights={overview.weights}
                  customerName={customerName}
                  customerDr={overview.customer_dr}
                />
                <DubbelBouwenCard example={overview.merged_example} />
              </div>
            </>
          )}
        </>
      )}

      {overview && (
        <ScoreSettingsDialog
          customerId={customerId}
          weights={overview.weights}
          open={settingsOpen}
          onOpenChange={setSettingsOpen}
          onSaved={setOverview}
        />
      )}
      <BriefsConfirmDialog
        customerId={customerId}
        targets={briefTargets}
        estimate={overview?.brief_estimate ?? null}
        onClose={() => setBriefTargets(null)}
        onStarted={(analysis, count) => {
          setBriefStarted({ analysisId: analysis.id, count })
          // Gestarte zoekwoorden uit de selectie halen, zodat "Briefs maken" ze niet nog eens start.
          const started = new Set((briefTargets ?? []).map((item) => item.key))
          setSelection((current) => ({
            ...current,
            keys: new Set([...current.keys].filter((key) => !started.has(key))),
          }))
          void reload()
        }}
      />
    </div>
  )
}
