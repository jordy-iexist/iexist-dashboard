"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { ExternalLink, RefreshCw } from "lucide-react"

import { EmptyState, ErrorNote } from "@/components/analytics/states"
import { GoogleUpdatesSkeleton } from "@/components/google-updates/GoogleUpdatesSkeleton"
import { ImpactTable } from "@/components/google-updates/ImpactTable"
import { UpdateSummaryCard } from "@/components/google-updates/UpdateSummaryCard"
import { UpdatesTimeline } from "@/components/google-updates/UpdatesTimeline"
import { ResultCard } from "@/components/klanten/analyses/result-parts"
import { KpiCard } from "@/components/klanten/dashboard/KpiCard"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { Pill, type Tone } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import {
  GOOGLE_UPDATES_URL,
  UPDATE_PARAM,
  fetchOverview,
  formatDateTime,
  kindLabel,
  measureUpdate,
  refreshFeed,
  statusLabel,
  updateDateLine,
  type GoogleUpdateDetail,
  type GoogleUpdatesOverview,
} from "@/lib/google-updates"
import { cn } from "@/lib/utils"

const HOW_IT_WORKS = [
  "Elke ochtend halen we de officiële lijst met updates van Google op.",
  "De AI vat alleen samen wat Google zelf zegt. Er staan geen eigen conclusies in.",
  "Per klant vergelijken we de klikken uit Search Console met dezelfde weekdagen ervoor.",
  "Een verschil in klikken bewijst nog geen oorzaak: seizoen, feestdagen en eigen wijzigingen tellen ook mee.",
]

function errorMessage(error: unknown) {
  return error instanceof Error && error.message ? error.message : "Er ging iets mis."
}

function isAbort(error: unknown) {
  return error instanceof DOMException && error.name === "AbortError"
}

type LoadState =
  | { status: "loading" }
  | { status: "error"; error: string }
  /** `requested` = de update uit het adres waarvoor dit antwoord is opgehaald (null = standaard). */
  | { status: "ready"; data: GoogleUpdatesOverview; requested: string | null }

/** Fout bij een actie, met de update waar hij bij hoort (weg na het kiezen van een andere update). */
type ActionError = { updateId: string | null; message: string }

function StatusPill({ update }: { update: GoogleUpdateDetail }) {
  let tone: Tone = "muted"
  let label = statusLabel(update.status)
  if (update.status === "rolling") {
    tone = "amber"
    if (update.day_number != null) label = `${label} · dag ${update.day_number}`
  } else if (update.status === "done") {
    tone = "green"
  }
  return <Pill tone={tone}>{label}</Pill>
}

/** Vier tegels met de verdeling van de klanten; alleen als er gemeten is. */
function ImpactTiles({ update }: { update: GoogleUpdateDetail }) {
  const { impact } = update
  if (impact.state !== "ok") return null
  const total = impact.rows.length
  const value = (count: number) => `${count.toLocaleString("nl-NL")} / ${total.toLocaleString("nl-NL")}`
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      <KpiCard
        label="Klanten gedaald"
        value={value(impact.counts.down)}
        hint="meer dan 10% minder klikken"
        tone={impact.counts.down > 0 ? "bad" : "muted"}
      />
      <KpiCard
        label="Klanten gestegen"
        value={value(impact.counts.up)}
        hint="meer dan 10% meer klikken"
        tone={impact.counts.up > 0 ? "good" : "muted"}
      />
      <KpiCard label="Gelijk gebleven" value={value(impact.counts.flat)} hint="binnen 10%" />
      <KpiCard
        label="Niet gemeten"
        value={value(impact.counts.unmeasured)}
        hint="geen Search Console of te weinig klikken"
      />
    </div>
  )
}

function HowItWorksCard() {
  return (
    <ResultCard id="google-updates-uitleg" title="Zo werkt deze pagina">
      <ul className="space-y-2.5 text-[13px] leading-relaxed">
        {HOW_IT_WORKS.map((line) => (
          <li key={line} className="flex gap-2">
            <span aria-hidden="true" className="shrink-0 font-semibold text-muted-foreground">
              →
            </span>
            <span className="min-w-0">{line}</span>
          </li>
        ))}
      </ul>
    </ResultCard>
  )
}

/** Bureaubreed scherm: de ranking-updates van Google en de klikken per klant rond de gekozen update. */
export function GoogleUpdatesPage() {
  const router = useRouter()
  const searchParams = useSearchParams()
  const updateParam = searchParams.get(UPDATE_PARAM)?.trim() || null

  const [state, setState] = useState<LoadState>({ status: "loading" })
  const [refreshing, setRefreshing] = useState(false)
  const [refreshError, setRefreshError] = useState<string | null>(null)
  const [measuring, setMeasuring] = useState(false)
  const [measureError, setMeasureError] = useState<ActionError | null>(null)
  const controllerRef = useRef<AbortController | null>(null)

  /** Nieuwe AbortController; een nieuw verzoek breekt een lopend verzoek af. */
  const nextController = () => {
    controllerRef.current?.abort()
    const controller = new AbortController()
    controllerRef.current = controller
    return controller
  }

  /** Haalt het overzicht op voor de update uit het adres. */
  const load = useCallback(async (updateId: string | null) => {
    controllerRef.current?.abort()
    const controller = new AbortController()
    controllerRef.current = controller
    try {
      const data = await fetchOverview(updateId, controller.signal)
      setState({ status: "ready", data, requested: updateId })
    } catch (error) {
      if (isAbort(error)) return
      setState({ status: "error", error: errorMessage(error) })
    }
  }, [])

  // Opnieuw laden bij een andere update in het adres.
  useEffect(() => {
    void load(updateParam)
  }, [load, updateParam])

  // Afbreken bij weggaan.
  useEffect(() => () => controllerRef.current?.abort(), [])

  const retry = () => {
    setState({ status: "loading" })
    void load(updateParam)
  }

  /** Haalt de feed van Google nu op en toont daarna (weer) de update uit het adres. */
  const refresh = async () => {
    if (refreshing || measuring) return
    const controller = nextController()
    setRefreshing(true)
    setRefreshError(null)
    try {
      let data = await refreshFeed(controller.signal)
      // Het antwoord toont de standaardkeuze; houd de update uit het adres vast.
      if (updateParam && data.selected?.id !== updateParam) {
        data = await fetchOverview(updateParam, controller.signal)
      }
      setState({ status: "ready", data, requested: updateParam })
      // De stip in het menu komt uit de server-layout.
      router.refresh()
    } catch (error) {
      if (isAbort(error)) return
      setRefreshError(`Ophalen is mislukt: ${errorMessage(error)}`)
    } finally {
      setRefreshing(false)
    }
  }

  /** Meet de klikken rond de getoonde update nu (duurt ongeveer een halve minuut). */
  const measure = async (updateId: string) => {
    if (refreshing || measuring) return
    const controller = nextController()
    setMeasuring(true)
    setMeasureError(null)
    try {
      const data = await measureUpdate(updateId, controller.signal)
      setState({ status: "ready", data, requested: updateParam })
    } catch (error) {
      if (isAbort(error)) return
      setMeasureError({ updateId, message: `Meten is mislukt: ${errorMessage(error)}` })
    } finally {
      setMeasuring(false)
    }
  }

  if (state.status === "loading") return <GoogleUpdatesSkeleton />

  const data = state.status === "ready" ? state.data : null
  const selected = data?.selected ?? null
  // Een andere update gekozen en het antwoord is er nog niet: oude inhoud gedimd laten staan.
  const pending = state.status === "ready" && state.requested !== updateParam
  const lastChecked = data ? formatDateTime(data.checked_at) : null
  const dateLine = selected ? updateDateLine(selected) : null

  const refreshButton = (
    <Button
      type="button"
      size="sm"
      variant="secondary"
      onClick={() => void refresh()}
      disabled={refreshing || measuring}
      aria-busy={refreshing}
      title="Haalt de officiële lijst met updates nu op bij Google"
    >
      <RefreshCw className={cn(refreshing && "animate-spin")} aria-hidden="true" />
      {refreshing ? "Bezig…" : "Nu ophalen"}
    </Button>
  )

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 max-w-3xl space-y-1">
          <p className="text-[13px] text-muted-foreground">
            Bureau <span aria-hidden="true">/</span> Google-updates
          </p>
          <h1 className="text-2xl font-bold tracking-tight break-words sm:text-[28px]">
            {selected?.title || "Google-updates"}
          </h1>
          {dateLine && <p className="text-[13px] text-muted-foreground">{dateLine}</p>}
          {selected && (
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <Pill tone="blue">{kindLabel(selected.kind)}</Pill>
              <StatusPill update={selected} />
              {selected.source_url && (
                <a
                  href={selected.source_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 rounded-sm text-[13px] text-muted-foreground underline-offset-4 outline-none hover:text-foreground hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/50"
                >
                  Bron: aankondiging Google
                  <ExternalLink className="size-3.5" aria-hidden="true" />
                  <span className="sr-only">(opent in een nieuw tabblad)</span>
                </a>
              )}
            </div>
          )}
        </div>

        {data && (
          <div className="flex flex-col items-end gap-1">
            {refreshButton}
            <p className="text-xs text-muted-foreground">Laatst opgehaald: {lastChecked ?? "nog niet"}</p>
            {refreshError && (
              <p role="alert" className="max-w-xs text-right text-xs text-destructive">
                {refreshError}
              </p>
            )}
          </div>
        )}
      </header>

      {state.status === "error" ? (
        <ErrorNote>
          <span className="flex flex-wrap items-center gap-3">
            <span>De Google-updates konden niet geladen worden: {state.error}</span>
            <Button type="button" variant="outline" size="sm" onClick={retry}>
              Opnieuw proberen
            </Button>
            {updateParam && (
              <Link
                href={GOOGLE_UPDATES_URL}
                className="rounded-sm text-[13px] font-semibold underline-offset-4 outline-none hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/50"
              >
                Naar de nieuwste update
              </Link>
            )}
          </span>
        </ErrorNote>
      ) : (
        data && (
          <div
            aria-busy={pending || undefined}
            className={cn("space-y-6 transition-opacity", pending && "pointer-events-none opacity-60")}
          >
            {data.feed_stale && (
              <Notice tone="amber">
                De feed van Google is al even niet opgehaald. Wat je ziet kan achterlopen.
              </Notice>
            )}

            {!selected || data.updates.length === 0 ? (
              <EmptyState className="flex flex-col items-center gap-3">
                <span>Er zijn nog geen updates opgehaald.</span>
                {refreshButton}
              </EmptyState>
            ) : (
              <>
                <ImpactTiles update={selected} />

                <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
                  <div className="min-w-0 space-y-6">
                    <UpdateSummaryCard summary={selected.summary} notes={selected.notes} />
                    <ImpactTable
                      impact={selected.impact}
                      measuring={measuring}
                      measureError={measureError?.updateId === selected.id ? measureError.message : null}
                      onMeasure={() => void measure(selected.id)}
                    />
                  </div>
                  <div className="min-w-0 space-y-6">
                    <UpdatesTimeline updates={data.updates} selectedId={selected.id} />
                    <HowItWorksCard />
                  </div>
                </div>
              </>
            )}
          </div>
        )
      )}
    </div>
  )
}
