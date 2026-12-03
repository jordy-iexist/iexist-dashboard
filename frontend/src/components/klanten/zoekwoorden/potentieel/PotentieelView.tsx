"use client"

import { useEffect, useState } from "react"
import Link from "next/link"
import { ArrowRight, BadgeEuro, FileOutput, ListPlus, Loader2, RefreshCw, RotateCcw } from "lucide-react"

import { ResultCard } from "@/components/klanten/analyses/result-parts"
import { AannamesCard } from "@/components/klanten/zoekwoorden/potentieel/AannamesCard"
import { BerekeningCard } from "@/components/klanten/zoekwoorden/potentieel/BerekeningCard"
import { LetOpBanner } from "@/components/klanten/zoekwoorden/potentieel/LetOpBanner"
import { PotentieelBronnen } from "@/components/klanten/zoekwoorden/potentieel/PotentieelBronnen"
import { PotentieelKpis } from "@/components/klanten/zoekwoorden/potentieel/PotentieelKpis"
import { PotentieelSkeleton } from "@/components/klanten/zoekwoorden/potentieel/PotentieelSkeleton"
import {
  PotentieelTable,
  type PotentialView,
  type SaveKeywordFn,
} from "@/components/klanten/zoekwoorden/potentieel/PotentieelTable"
import { TopDrieDialog } from "@/components/klanten/zoekwoorden/potentieel/TopDrieDialog"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { Button } from "@/components/ui/button"
import {
  fetchPotential,
  gainingRows,
  labels,
  offerteHref,
  saveKeyword,
  topThree,
  topThreePages,
  type KeywordPotentialOverview,
  type WorkQueueMode,
  type WorkQueueResult,
} from "@/lib/keyword-potential"
import { cn } from "@/lib/utils"
import { workBoardHref } from "@/lib/work-queue"

export type PotentieelViewProps = {
  customerId: string
  customerName: string
  domain: string
}

function errorMessage(err: unknown) {
  return err instanceof Error && err.message ? err.message : "Er ging iets mis."
}

function plural(count: number, one: string, many: string) {
  return `${count} ${count === 1 ? one : many}`
}

const VIEW_OPTIONS: { key: PotentialView; label: string }[] = [
  { key: "keywords", label: "Per zoekwoord" },
  { key: "pages", label: "Per pagina" },
]

/** Schakelaar "Per zoekwoord" / "Per pagina". */
function ViewToggle({ view, onChange }: { view: PotentialView; onChange: (view: PotentialView) => void }) {
  return (
    <div role="group" aria-label="Weergave van de tabel" className="inline-grid grid-cols-2 gap-1 rounded-lg border bg-card p-1">
      {VIEW_OPTIONS.map((option) => {
        const selected = option.key === view
        return (
          <button
            key={option.key}
            type="button"
            aria-pressed={selected}
            onClick={() => onChange(option.key)}
            className={cn(
              "cursor-pointer rounded-md px-3 py-1 text-[13px] whitespace-nowrap transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
              selected ? "bg-muted font-medium text-foreground shadow-xs" : "text-muted-foreground hover:text-foreground"
            )}
          >
            {option.label}
          </button>
        )
      })}
    </div>
  )
}

/** Geen enkel zoekwoord uit een van de bronnen: uitleg in plaats van de tabel. */
function NoPrtCard({ message }: { message: string | null }) {
  return (
    <section
      aria-labelledby="potentieel-geen-prt"
      className="flex flex-col items-center gap-3 rounded-xl border border-dashed bg-card px-6 py-10 text-center"
    >
      <span className="flex size-10 items-center justify-center rounded-full bg-muted">
        <BadgeEuro className="size-5 text-muted-foreground" aria-hidden="true" />
      </span>
      <h2 id="potentieel-geen-prt" className="text-base font-semibold">
        Geen zoekwoorden
      </h2>
      <p className="max-w-xl text-[13px] text-muted-foreground">
        {message ||
          "Het omzetpotentieel rekent met de zoekwoorden uit PRT, Search Console en Ahrefs, plus de nieuwe-paginakansen uit Zoekwoordkansen."}
      </p>
    </section>
  )
}

/**
 * Omzetpotentieel van één klant (Figma 14 · Omzetpotentieel): wat stijgen naar de
 * doelpositie oplevert in extra bezoek, aanvragen (webshop: bestellingen) en euro's per maand,
 * gedeeld door de uren werk.
 *
 * - Bij het openen wordt het overzicht opgehaald; "Vernieuwen" haalt PRT, Search Console en de
 *   CTR-curve opnieuw op (gratis). "Ahrefs vernieuwen" onder de tabel kost units (met bevestiging).
 * - Schakelaar "Per zoekwoord" / "Per pagina"; de top 3 voor de werkvoorraad volgt de weergave.
 * - Aannames en doel/uren per zoekwoord worden direct opgeslagen; het antwoord is het nieuwe
 *   overzicht (met de nieuwe volgorde).
 * - "Zet top 3 in werkvoorraad" maakt kaarten via de backend; "Exporteer naar offerte" opent de
 *   printbare klantversie met bandbreedtes.
 */
export function PotentieelView({ customerId, customerName, domain }: PotentieelViewProps) {
  const [overview, setOverview] = useState<KeywordPotentialOverview | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [refreshing, setRefreshing] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [dialogOpen, setDialogOpen] = useState(false)
  const [queued, setQueued] = useState<{ result: WorkQueueResult; mode: WorkQueueMode } | null>(null)
  const [view, setView] = useState<PotentialView>("keywords")

  useEffect(() => {
    let ignore = false
    fetchPotential(customerId)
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

  async function refresh() {
    setRefreshing(true)
    setActionError(null)
    try {
      setOverview(await fetchPotential(customerId, { refresh: true }))
    } catch (err) {
      setActionError(`Vernieuwen is mislukt: ${errorMessage(err)}`)
    } finally {
      setRefreshing(false)
    }
  }

  const saveRow: SaveKeywordFn = async (keyword, patch) => {
    setActionError(null)
    try {
      setOverview(await saveKeyword(customerId, keyword, patch))
    } catch (err) {
      setActionError(`Opslaan voor “${keyword}” is mislukt: ${errorMessage(err)}`)
      throw err
    }
  }

  const ready = overview !== null && overview.state === "ok"
  const byPage = view === "pages"
  const topRows = overview ? topThree(overview.rows) : []
  const topPages = overview ? topThreePages(overview.pages) : []
  const topCount = byPage ? topPages.length : topRows.length
  const text = labels(overview?.assumptions.business_model)
  const canExport = ready && gainingRows(overview.rows).length > 0
  const queueBlocked = !overview
    ? "Het potentieel wordt nog geladen."
    : overview.state !== "ok"
      ? "Er zijn geen zoekwoorden."
      : !overview.has_value
        ? `Vul eerst “${text.value}” in bij de aannames.`
        : topCount === 0
          ? byPage
            ? "Er zijn geen pagina's met potentieel."
            : "Er zijn geen zoekwoorden met potentieel."
          : null
  const ownCurve = overview?.curve.source === "own"

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 max-w-3xl space-y-1">
          <p className="text-[13px] text-muted-foreground">
            Klant <span aria-hidden="true">/</span> {customerName}
          </p>
          <h1 className="text-2xl font-bold tracking-tight break-words sm:text-[28px]">Omzetpotentieel</h1>
          <p className="text-[13px] text-muted-foreground">
            Wat stijgen in Google oplevert, in euro&apos;s · op basis van zoekvolume, CTR per positie (
            {overview && !ownCurve ? "standaard CTR-curve" : "eigen Search Console-data"}) en de aannames hieronder
          </p>
          <p className="flex flex-wrap items-center gap-x-1 text-xs text-muted-foreground">
            <span className="break-all">{overview?.customer_domain || domain}</span>
            <span aria-hidden="true">·</span>
            <button
              type="button"
              onClick={() => void refresh()}
              disabled={!overview || refreshing}
              title="Haalt PRT, Search Console en de CTR-curve opnieuw op (kost geen Ahrefs-units)"
              className="inline-flex cursor-pointer items-center gap-1 underline-offset-2 hover:text-foreground hover:underline disabled:cursor-not-allowed disabled:opacity-60"
            >
              {refreshing ? (
                <Loader2 className="size-3 animate-spin" aria-hidden="true" />
              ) : (
                <RefreshCw className="size-3" aria-hidden="true" />
              )}
              Vernieuwen
            </button>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span title={!canExport ? "Er zijn geen zoekwoorden met potentieel om te exporteren." : undefined}>
            {canExport ? (
              <Button asChild variant="outline">
                <Link href={offerteHref(customerId)}>
                  <FileOutput aria-hidden="true" />
                  Exporteer naar offerte
                </Link>
              </Button>
            ) : (
              <Button variant="outline" disabled>
                <FileOutput aria-hidden="true" />
                Exporteer naar offerte
              </Button>
            )}
          </span>
          <span title={queueBlocked ?? undefined}>
            <Button className="font-semibold" onClick={() => setDialogOpen(true)} disabled={queueBlocked !== null}>
              <ListPlus aria-hidden="true" />
              {byPage ? "Zet top 3 pagina's in werkvoorraad" : "Zet top 3 in werkvoorraad"}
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
          Het omzetpotentieel kon niet worden opgehaald: {loadError}
        </Notice>
      ) : !overview ? (
        <PotentieelSkeleton />
      ) : (
        <>
          {(actionError || queued) && (
            <div className="space-y-2">
              {actionError && <Notice tone="red">{actionError}</Notice>}
              {queued && (
                <Notice
                  tone="neutral"
                  action={
                    <Button asChild variant="outline" size="sm">
                      <Link href={workBoardHref({ customerId })}>
                        Naar de werkvoorraad
                        <ArrowRight aria-hidden="true" />
                      </Link>
                    </Button>
                  }
                >
                  <span className="font-medium">
                    {plural(queued.result.created, "kaart", "kaarten")} aangemaakt, {queued.result.skipped} overgeslagen.
                  </span>
                  {queued.result.skipped > 0 && (
                    <span className="text-muted-foreground">
                      {" "}
                      Overgeslagen {queued.mode === "pages" ? "pagina's" : "zoekwoorden"} hebben al een open kaart.
                    </span>
                  )}
                </Notice>
              )}
            </div>
          )}

          {overview.state === "no_prt" ? (
            <div className="space-y-3">
              <NoPrtCard message={overview.prt_message} />
              <PotentieelBronnen
                customerId={customerId}
                domain={overview.customer_domain || domain}
                states={overview.source_states}
                onRefreshed={setOverview}
              />
            </div>
          ) : (
            <PotentieelKpis overview={overview} />
          )}

          <AannamesCard customerId={customerId} overview={overview} onSaved={setOverview} />

          {overview.state === "ok" && (
            <ResultCard
              id="potentieel-per-zoekwoord"
              title={byPage ? "Potentieel per pagina" : "Potentieel per zoekwoord"}
              description={
                byPage
                  ? "Zoekwoorden per pagina opgeteld, gesorteerd op waarde per uur werk. Uren per pagina = het hoogste aantal van de zoekwoorden; klap een pagina uit om doel en uren per zoekwoord aan te passen."
                  : "Gesorteerd op waarde per uur werk: wat levert elk uur optimaliseren op? Doel en uren zijn per zoekwoord aan te passen."
              }
              aside={overview.rows.length > 0 ? <ViewToggle view={view} onChange={setView} /> : undefined}
            >
              {!overview.has_value && (
                <Notice tone="amber">{text.noValue}</Notice>
              )}
              {overview.rows.length === 0 ? (
                <p className="rounded-lg border border-dashed px-4 py-5 text-[13px] text-muted-foreground">
                  Geen zoekwoorden met een zoekvolume.
                </p>
              ) : (
                <PotentieelTable
                  view={view}
                  rows={overview.rows}
                  pages={overview.pages}
                  totals={overview.totals}
                  customerId={customerId}
                  hasValue={overview.has_value}
                  businessModel={overview.assumptions.business_model}
                  onSave={saveRow}
                />
              )}
              <PotentieelBronnen
                customerId={customerId}
                domain={overview.customer_domain || domain}
                states={overview.source_states}
                onRefreshed={setOverview}
              />
              {overview.example && <BerekeningCard example={overview.example} />}
            </ResultCard>
          )}

          <LetOpBanner />
        </>
      )}

      <TopDrieDialog
        customerId={customerId}
        mode={view}
        rows={topRows}
        pages={topPages}
        businessModel={overview?.assumptions.business_model ?? "leads"}
        open={dialogOpen}
        onOpenChange={setDialogOpen}
        onDone={(result) => setQueued({ result, mode: view })}
      />
    </div>
  )
}
