"use client"

import { useEffect, useState } from "react"
import Link from "next/link"
import { usePathname, useRouter, useSearchParams } from "next/navigation"
import { ArrowRight, Loader2, Network, Play, RefreshCw, RotateCcw } from "lucide-react"

import { formatInt, formatShortDate } from "@/components/klanten/analyses/result-parts"
import { ClusterList } from "@/components/klanten/clusters/ClusterList"
import { ClusterTable } from "@/components/klanten/clusters/ClusterTable"
import { ClustersSkeleton } from "@/components/klanten/clusters/ClustersSkeleton"
import { IssueCard } from "@/components/klanten/clusters/IssueCard"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { PollingFailedNotice } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { usePolling } from "@/hooks/use-polling"
import {
  ClustersError,
  analyseClusterHref,
  fetchClusters,
  isClustersActive,
  startClusters,
  type ClustersGscState,
  type ClustersOverview,
  type ClustersStatus,
  type ClustersSummary,
} from "@/lib/keyword-clusters"

export type ClustersViewProps = {
  customerId: string
  customerName: string
}

const POLL_INTERVAL_MS = 3000

/** Queryparameter met het gekozen cluster. */
const CLUSTER_PARAM = "cluster"

/** Wat er gebeurt tijdens een lopende run. */
const STATUS_LINES: Partial<Record<ClustersStatus, string>> = {
  pending: "In de wachtrij…",
  running: "Zoekwoorden ophalen, top 10's vergelijken en kannibalisatie controleren…",
}

/** Terugval als de backend geen eigen uitleg meegeeft. */
const GSC_FALLBACK: Record<Exclude<ClustersGscState, "ok">, string> = {
  no_property: "Deze site staat niet in Search Console; kannibalisatie kan niet worden bepaald.",
  not_configured: "Search Console is niet gekoppeld; kannibalisatie kan niet worden bepaald.",
  error: "Search Console gaf een fout; kannibalisatie kon deze keer niet worden bepaald.",
}

function errorMessage(err: unknown) {
  return err instanceof Error && err.message ? err.message : "Er ging iets mis."
}

function plural(count: number, one: string, many: string) {
  return `${formatInt(count)} ${count === 1 ? one : many}`
}

/** "38 zoekwoorden gegroepeerd in 6 clusters op basis van SERP-overlap · 1 kannibalisatieprobleem en … gevonden". */
function summaryLine(summary: ClustersSummary, gscOk: boolean) {
  const grouped = `${plural(summary.keyword_count, "zoekwoord", "zoekwoorden")} gegroepeerd in ${plural(
    summary.cluster_count,
    "cluster",
    "clusters"
  )} op basis van SERP-overlap`
  const problems: string[] = []
  if (summary.cannibalization_count > 0) {
    problems.push(plural(summary.cannibalization_count, "kannibalisatieprobleem", "kannibalisatieproblemen"))
  }
  if (summary.wrong_page_count > 0) {
    problems.push(plural(summary.wrong_page_count, "verkeerde rankende pagina", "verkeerde rankende pagina’s"))
  }
  const found =
    problems.length > 0
      ? `${problems.join(" en ")} gevonden`
      : gscOk
        ? "geen kannibalisatie of verkeerde rankende pagina’s gevonden"
        : "geen verkeerde rankende pagina’s gevonden"
  return `${grouped} · ${found}`
}

/** Nog geen clusters (of de eerste run is mislukt): uitleg en de knop om te starten. */
function StartCard({
  overview,
  customerName,
  busy,
  onStart,
}: {
  overview: ClustersOverview
  customerName: string
  busy: boolean
  onStart: () => void
}) {
  return (
    <section
      aria-labelledby="clusters-starten"
      className="flex flex-col items-center gap-3 rounded-xl border border-dashed bg-card px-6 py-10 text-center"
    >
      <span className="flex size-10 items-center justify-center rounded-full bg-muted">
        <Network className="size-5 text-muted-foreground" aria-hidden="true" />
      </span>
      <h2 id="clusters-starten" className="text-base font-semibold">
        Nog geen clusters berekend
      </h2>
      <p className="max-w-xl text-[13px] text-muted-foreground">
        Neem de gevolgde zoekwoorden van {customerName} uit ProRankTracker, haal per zoekwoord de top 10 op uit
        Ahrefs en groepeer de zoekwoorden die genoeg dezelfde URL&apos;s delen: die kan één pagina samen bedienen.
        Met Search Console wordt daarna per zoekwoord gekeken of meerdere eigen pagina&apos;s om dezelfde plek
        concurreren (kannibalisatie).
      </p>
      <Button onClick={onStart} disabled={busy} className="mt-1 font-semibold">
        {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Play aria-hidden="true" />}
        {overview.status === "failed" ? "Opnieuw proberen" : "Clusters berekenen"}
      </Button>
      <p className="text-xs text-muted-foreground">
        Kost hooguit {formatInt(overview.max_units)} Ahrefs-units.
      </p>
    </section>
  )
}

/**
 * Clusters (zoekwoordclusters & kannibalisatie) van één klant (Figma 06 · Clusters & kannibalisatie).
 *
 * - Bij het openen wordt de stand opgehaald; nog nooit gedraaid is `status: "none"`.
 * - Zolang er een run loopt wordt het elke 3 seconden ververst; de vorige clusters blijven
 *   dan zichtbaar met een balk "Wordt bijgewerkt…".
 * - Het gekozen cluster staat in de URL (`?cluster=<id>`); zonder (geldige) keuze het eerste.
 */
export function ClustersView({ customerId, customerName }: ClustersViewProps) {
  const router = useRouter()
  const pathname = usePathname()
  const searchParams = useSearchParams()

  const [overview, setOverview] = useState<ClustersOverview | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [actionInfo, setActionInfo] = useState<string | null>(null)

  useEffect(() => {
    let ignore = false
    fetchClusters(customerId)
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

  const active = overview !== null && isClustersActive(overview.status)

  // Is de lopende run klaar, dan is de melding "er loopt al een run" achterhaald.
  const [wasActive, setWasActive] = useState(active)
  if (active !== wasActive) {
    setWasActive(active)
    if (!active) setActionInfo(null)
  }

  const { failing } = usePolling(
    async () => {
      setOverview(await fetchClusters(customerId))
    },
    active,
    POLL_INTERVAL_MS
  )

  async function reload() {
    const latest = await fetchClusters(customerId).catch(() => null)
    if (latest) setOverview(latest)
  }

  async function start() {
    setBusy(true)
    setActionError(null)
    setActionInfo(null)
    try {
      setOverview(await startClusters(customerId))
    } catch (err) {
      // 409 = er loopt al een run: de actuele stand tonen.
      if (err instanceof ClustersError && err.status === 409) {
        setActionInfo(err.message)
      } else {
        setActionError(errorMessage(err))
      }
      await reload()
    } finally {
      setBusy(false)
    }
  }

  function selectCluster(id: string) {
    const params = new URLSearchParams(searchParams.toString())
    params.set(CLUSTER_PARAM, id)
    router.replace(`${pathname}?${params.toString()}`, { scroll: false })
  }

  const clusters = overview?.clusters ?? []
  const hasResult = overview !== null && (clusters.length > 0 || overview.status === "completed")
  const requestedId = searchParams.get(CLUSTER_PARAM)
  const selected = clusters.find((cluster) => cluster.id === requestedId) ?? clusters[0] ?? null
  const openIssues = selected
    ? (overview?.issues ?? []).filter((issue) => !issue.resolved && issue.cluster_id === selected.id)
    : []
  const gscState = overview?.gsc_state ?? null
  const gscNotice = gscState && gscState !== "ok" ? overview?.gsc_message || GSC_FALLBACK[gscState] : null
  const skipped = overview?.summary.skipped_keywords ?? []
  const statusLine = overview ? STATUS_LINES[overview.status] : undefined
  const completedAt = formatShortDate(overview?.completed_at)
  const startDisabled = !overview || active || busy
  const canAnalyse = selected !== null && !selected.is_rest && selected.keywords.length > 0

  const recalcButton = (size?: "sm", label = "Clusters herberekenen") => (
    <Button size={size} variant="outline" onClick={() => void start()} disabled={startDisabled}>
      {active || busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <RefreshCw aria-hidden="true" />}
      {label}
    </Button>
  )

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 max-w-3xl space-y-1">
          <p className="text-[13px] text-muted-foreground">
            Clusters <span aria-hidden="true">/</span> {customerName}
          </p>
          <h1 className="text-2xl font-bold tracking-tight break-words sm:text-[28px]">Zoekwoordclusters</h1>
          {overview && hasResult ? (
            <p className="text-[13px] text-muted-foreground">{summaryLine(overview.summary, gscState === "ok")}</p>
          ) : (
            <p className="text-[13px] text-muted-foreground">
              Welke gevolgde zoekwoorden kan één pagina samen bedienen, en waar concurreren eigen pagina&apos;s met
              elkaar of rankt de verkeerde pagina?
            </p>
          )}
          {overview && hasResult && (completedAt || skipped.length > 0) && (
            <p className="text-xs text-muted-foreground">
              {completedAt && (
                <>
                  {`Berekend op ${completedAt}`}
                  {overview.ahrefs_units != null &&
                    ` · ${formatInt(overview.ahrefs_units)} Ahrefs-units (plafond ${formatInt(overview.max_units)})`}
                </>
              )}
              {skipped.length > 0 && (
                <span className="text-amber-700 dark:text-amber-400" title={skipped.join("\n")}>
                  {completedAt && " · "}
                  {plural(skipped.length, "zoekwoord", "zoekwoorden")} overgeslagen (unitplafond)
                </span>
              )}
            </p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {hasResult && (
            <span
              title={
                active
                  ? "Er loopt al een berekening; wacht tot die klaar is."
                  : overview
                    ? `Berekent de clusters opnieuw (hooguit ${formatInt(overview.max_units)} Ahrefs-units).`
                    : undefined
              }
            >
              {recalcButton()}
            </span>
          )}
          {canAnalyse && overview ? (
            <Button asChild className="font-semibold">
              <Link href={analyseClusterHref(customerId, selected)}>
                Analyseer cluster
                <ArrowRight aria-hidden="true" />
              </Link>
            </Button>
          ) : (
            // Een uitgeschakelde knop krijgt geen muisgebeurtenissen; de uitleg staat op de omhulling.
            <span
              title={
                selected?.is_rest
                  ? "Losse zoekwoorden vormen geen cluster om samen te analyseren."
                  : "Kies eerst een cluster."
              }
            >
              <Button disabled className="font-semibold">
                Analyseer cluster
                <ArrowRight aria-hidden="true" />
              </Button>
            </span>
          )}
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
          De clusters konden niet worden opgehaald: {loadError}
        </Notice>
      ) : !overview ? (
        <ClustersSkeleton />
      ) : (
        <>
          {(actionError || actionInfo || failing || overview.status === "failed" || (active && hasResult)) && (
            <div className="space-y-2">
              {actionError && <Notice tone="red">{actionError}</Notice>}
              {actionInfo && <Notice tone="neutral">{actionInfo}</Notice>}
              <PollingFailedNotice failing={failing} />
              {overview.status === "failed" && (
                <Notice
                  tone="red"
                  // Zonder clusters staat de knop in de startkaart.
                  action={hasResult ? recalcButton("sm", "Opnieuw proberen") : undefined}
                >
                  {hasResult ? "De laatste berekening is mislukt: " : "Berekenen is mislukt: "}
                  {overview.error_message || "onbekende fout."}
                  {hasResult && completedAt && (
                    <span className="mt-0.5 block text-xs">De clusters hieronder zijn van {completedAt}.</span>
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
              <ClustersSkeleton label={statusLine ?? "Clusters berekenen"} />
            </div>
          ) : !hasResult ? (
            <StartCard overview={overview} customerName={customerName} busy={busy} onStart={() => void start()} />
          ) : clusters.length === 0 || !selected ? (
            <section className="rounded-xl border border-dashed bg-card px-6 py-10 text-center">
              <h2 className="text-base font-semibold">Geen zoekwoorden om te clusteren</h2>
              <p className="mx-auto mt-1 max-w-xl text-[13px] text-muted-foreground">
                Er zijn voor {customerName} geen gevolgde zoekwoorden in ProRankTracker gevonden. Voeg ze daar toe en
                bereken de clusters opnieuw.
              </p>
            </section>
          ) : (
            <div className="grid items-start gap-6 lg:grid-cols-[340px_minmax(0,1fr)]">
              <ClusterList clusters={clusters} selectedId={selected.id} onSelect={selectCluster} />
              <div className="flex min-w-0 flex-col gap-6">
                <ClusterTable cluster={selected} />
                {gscNotice && <Notice tone="neutral">{gscNotice}</Notice>}
                {openIssues.length > 0 ? (
                  openIssues.map((issue) => (
                    <IssueCard key={issue.key} issue={issue} customerId={customerId} onOverview={setOverview} />
                  ))
                ) : (
                  <p className="text-[13px] text-muted-foreground">Geen problemen in dit cluster.</p>
                )}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  )
}
