"use client"

import { useEffect, useRef, useState } from "react"
import Link from "next/link"
import { useRouter } from "next/navigation"
import { ArrowRight, FileSearch, FileText, FolderPlus, Loader2, Play, RefreshCw, RotateCcw, Search } from "lucide-react"

import { formatInt, formatShortDate } from "@/components/klanten/analyses/result-parts"
import { Breadcrumb, type Crumb } from "@/components/klanten/profiel/ProfielPagina"
import { AdviesCard } from "@/components/klanten/zoekwoorden/detail/AdviesCard"
import { DetailKpis } from "@/components/klanten/zoekwoorden/detail/DetailKpis"
import { HaalbaarheidCard } from "@/components/klanten/zoekwoorden/detail/HaalbaarheidCard"
import { IntentCard } from "@/components/klanten/zoekwoorden/detail/IntentCard"
import { Top10Table } from "@/components/klanten/zoekwoorden/detail/Top10Table"
import { VolumeChart } from "@/components/klanten/zoekwoorden/detail/VolumeChart"
import { BriefsConfirmDialog, type BriefTarget } from "@/components/klanten/zoekwoorden/kansen/BriefsConfirmDialog"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { Pill, PollingFailedNotice } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { usePolling } from "@/hooks/use-polling"
import { customerHref } from "@/lib/active-customer"
import { analysisHref } from "@/lib/competitor-analysis"
import { briefHref } from "@/lib/content-brief"
import { contentGapHref } from "@/lib/keyword-content-gap"
import {
  DETAIL_STATUS_LINES,
  KeywordDetailError,
  fetchKeywordDetail,
  fetchRecentDetails,
  isDetailActive,
  keywordDetailHref,
  startKeywordDetail,
  type KeywordDetailOverview,
  type RecentKeywordDetail,
} from "@/lib/keyword-detail"
import { isBriefInProgress, opportunitiesHref, type OpportunityBrief } from "@/lib/keyword-opportunities"
import { cn } from "@/lib/utils"

export type ZoekwoordDetailViewProps = {
  customerId: string
  customerName: string
  domain: string
  /** Leeg = zoekveld en recente zoekwoorden. */
  keyword: string
}

const POLL_INTERVAL_MS = 3000
/** Rustiger verversen zolang er alleen een analyse of brief loopt (dat duurt minuten). */
const BRIEF_POLL_INTERVAL_MS = 5000
/** Zoveel rondes nog verversen nadat de analyse voor een brief klaar is. */
const GRACE_ROUNDS = 2

const COUNTRY_LABELS: Record<string, string> = { nl: "Nederland", be: "België" }

function errorMessage(err: unknown) {
  return err instanceof Error && err.message ? err.message : "Er ging iets mis."
}

// --- Zonder zoekwoord: zoekveld en recente zoekwoorden ----------------------------------------

function RecentStatus({ item }: { item: RecentKeywordDetail }) {
  if (isDetailActive(item.status)) return <Pill tone="blue">Bezig</Pill>
  if (item.status === "failed") return <Pill tone="red">Mislukt</Pill>
  return <span className="text-xs text-muted-foreground">{formatShortDate(item.completed_at) ?? "—"}</span>
}

function RecentList({ customerId, customerName }: { customerId: string; customerName: string }) {
  const [items, setItems] = useState<RecentKeywordDetail[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let ignore = false
    fetchRecentDetails(customerId)
      .then((next) => {
        if (ignore) return
        setItems(next)
        setError(null)
      })
      .catch((err: unknown) => {
        if (!ignore) setError(errorMessage(err))
      })
    return () => {
      ignore = true
    }
  }, [customerId, attempt])

  if (error && !items) {
    return (
      <Notice
        tone="red"
        action={
          <Button size="sm" variant="outline" onClick={() => setAttempt((value) => value + 1)}>
            <RotateCcw aria-hidden="true" />
            Opnieuw proberen
          </Button>
        }
      >
        De eerder bekeken zoekwoorden konden niet worden opgehaald: {error}
      </Notice>
    )
  }
  if (!items) {
    return (
      <div className="space-y-1" aria-busy="true" aria-label="Recente zoekwoorden laden">
        {Array.from({ length: 4 }, (_, index) => (
          <Skeleton key={index} className="h-10 w-full opacity-60" />
        ))}
      </div>
    )
  }
  if (items.length === 0) {
    return (
      <p className="rounded-lg border border-dashed px-4 py-5 text-[13px] text-muted-foreground">
        Voor {customerName} is nog geen zoekwoord bekeken.
      </p>
    )
  }
  return (
    <ul className="divide-y text-[13px]">
      {items.map((item) => (
        <li key={item.keyword_key}>
          <Link
            href={keywordDetailHref(customerId, item.keyword)}
            className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 rounded-md px-2 py-2.5 hover:bg-muted/60"
          >
            <span className="min-w-0 font-semibold break-words">{item.keyword}</span>
            <span className="flex items-center gap-4 text-xs text-muted-foreground tabular-nums">
              <span>Volume {formatInt(item.volume)}</span>
              <span>KD {formatInt(item.kd)}</span>
              <RecentStatus item={item} />
            </span>
          </Link>
        </li>
      ))}
    </ul>
  )
}

function KeywordSearch({ customerId, customerName }: { customerId: string; customerName: string }) {
  const router = useRouter()
  const [text, setText] = useState("")
  const value = text.trim()

  return (
    <div className="space-y-6">
      <header className="min-w-0 max-w-3xl space-y-1">
        <Breadcrumb
          items={[{ label: "Zoekwoorden" }, { label: customerName, href: customerHref("home", customerId) }]}
        />
        <h1 className="text-2xl font-bold tracking-tight break-words sm:text-[28px]">Zoekwoorddetail</h1>
        <p className="text-[13px] text-muted-foreground">
          Alles over één zoekwoord voor {customerName}: zoekvolume en seizoen, de top 10 in Google, haalbaarheid en
          advies. Of klik op een zoekwoord in{" "}
          <Link href={opportunitiesHref(customerId)} className="underline underline-offset-2 hover:text-foreground">
            Zoekwoordkansen
          </Link>{" "}
          of{" "}
          <Link href={contentGapHref(customerId)} className="underline underline-offset-2 hover:text-foreground">
            Content gap
          </Link>
          .
        </p>
      </header>

      <section aria-labelledby="zoekwoord-zoeken" className="flex flex-col gap-4 rounded-xl border bg-card px-6 py-5">
        <h2 id="zoekwoord-zoeken" className="text-base font-semibold">
          Zoekwoord bekijken
        </h2>
        <form
          className="flex flex-wrap gap-2"
          onSubmit={(event) => {
            event.preventDefault()
            if (value) router.push(keywordDetailHref(customerId, value))
          }}
        >
          <label htmlFor="zoekwoord-invoer" className="sr-only">
            Zoekwoord
          </label>
          <Input
            id="zoekwoord-invoer"
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder="bijv. webshop laten maken kosten"
            maxLength={200}
            autoFocus
            className="max-w-xl flex-1"
          />
          <Button type="submit" disabled={!value} className="font-semibold">
            <Search aria-hidden="true" />
            Bekijken
          </Button>
        </form>
        <p className="text-xs text-muted-foreground">
          Een nieuw zoekwoord wordt opgehaald uit Ahrefs (Nederland) en daarna bewaard; met Vernieuwen haal je het
          opnieuw op.
        </p>
      </section>

      <section aria-labelledby="recente-zoekwoorden" className="flex flex-col gap-4 rounded-xl border bg-card px-6 py-5">
        <div className="space-y-1">
          <h2 id="recente-zoekwoorden" className="text-base font-semibold">
            Eerder bekeken
          </h2>
          <p className="text-[13px] text-muted-foreground">De laatste 20 zoekwoorden van {customerName}, nieuwste eerst.</p>
        </div>
        <RecentList customerId={customerId} customerName={customerName} />
      </section>
    </div>
  )
}

// --- Met zoekwoord: het detail ----------------------------------------------------------------

function DetailSkeleton({ label }: { label: string }) {
  return (
    <div className="space-y-6" aria-busy="true" aria-label={label}>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {Array.from({ length: 4 }, (_, index) => (
          <div key={index} className="flex flex-col gap-2.5 rounded-xl border bg-card px-5 py-[18px]">
            <Skeleton className="h-4 w-32 max-w-full" />
            <Skeleton className="h-8 w-24" />
            <Skeleton className="h-3 w-28 max-w-full" />
          </div>
        ))}
      </div>
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_400px]">
        <div className="flex flex-col gap-4 rounded-xl border bg-card px-6 py-5">
          <Skeleton className="h-5 w-56 max-w-full" />
          <Skeleton className="h-[200px] w-full opacity-60" />
        </div>
        <div className="flex flex-col gap-4 rounded-xl border bg-card px-6 py-5">
          <Skeleton className="h-5 w-44 max-w-full" />
          {Array.from({ length: 5 }, (_, row) => (
            <Skeleton key={row} className="h-5 w-full opacity-60" />
          ))}
        </div>
      </div>
      <div className="flex flex-col gap-4 rounded-xl border bg-card px-6 py-5">
        <Skeleton className="h-5 w-36 max-w-full" />
        <div className="space-y-1">
          <Skeleton className="h-8 w-full" />
          {Array.from({ length: 6 }, (_, index) => (
            <Skeleton key={index} className="h-10 w-full opacity-60" />
          ))}
        </div>
      </div>
    </div>
  )
}

/**
 * De brief zoals het scherm hem toont: die van de server, of direct na het starten (nog voor de
 * eerste verversing) een lopende analyse zonder zoekwoord-id.
 */
type BriefState = Omit<OpportunityBrief, "keyword_id"> & { keyword_id: string | null }

/**
 * "Content brief maken"; "Analyse loopt…" (link naar de analyse) zolang de concurrentieanalyse
 * voor de brief loopt; anders een link naar de bestaande brief.
 */
function BriefButton({
  brief,
  ready,
  customerId,
  onBrief,
  className,
}: {
  brief: BriefState | null
  /** Het zoekwoord is geladen. */
  ready: boolean
  customerId: string
  onBrief: () => void
  className?: string
}) {
  if (brief?.status === "analysis") {
    return (
      <Button asChild variant="outline" className={cn("font-semibold", className)}>
        <Link
          href={analysisHref(customerId, brief.analysis_id, brief.keyword_id)}
          title="De concurrentieanalyse loopt; de brief start automatisch zodra die klaar is."
        >
          <Loader2 className="animate-spin" aria-hidden="true" />
          Analyse loopt…
        </Link>
      </Button>
    )
  }
  if (brief && brief.keyword_id) {
    const label =
      brief.status === "completed" ? "Brief bekijken" : brief.status === "failed" ? "Brief mislukt" : "Brief wordt gemaakt"
    return (
      <Button asChild variant={brief.status === "completed" ? "default" : "outline"} className={cn("font-semibold", className)}>
        <Link href={briefHref(customerId, brief.analysis_id, brief.keyword_id)}>
          <FileText aria-hidden="true" />
          {label}
        </Link>
      </Button>
    )
  }
  return (
    <Button onClick={onBrief} disabled={!ready} className={cn("font-semibold", className)}>
      <FileText aria-hidden="true" />
      Content brief maken
    </Button>
  )
}

function DetailScreen({ customerId, customerName, domain, keyword }: ZoekwoordDetailViewProps) {
  const [overview, setOverview] = useState<KeywordDetailOverview | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [actionInfo, setActionInfo] = useState<string | null>(null)
  const [briefTargets, setBriefTargets] = useState<BriefTarget[] | null>(null)
  // Net een brief gestart (analyse-id en tijdstip): overbrugt het gat tot de eerste verversing die
  // ná de start begon. Daarna bepaalt de serverstatus (`brief.status === "analysis"`) knop en melding.
  const [briefStarted, setBriefStarted] = useState<{ analysisId: string; at: number } | null>(null)
  // Na het einde van de analyse nog een paar rondes verversen: de worker maakt de brief pas direct
  // ná `completed` aan, dus een ronde daartussen ziet even geen brief.
  const [graceRounds, setGraceRounds] = useState(0)
  // Een nieuw zoekwoord (status `idle`) wordt één keer vanzelf opgehaald.
  const autoStarted = useRef(false)

  /** Nieuwe stand van de server; `requestedAt` = wanneer die is opgevraagd. */
  function applyOverview(next: KeywordDetailOverview, requestedAt: number) {
    const analysisEnded = overview?.brief?.status === "analysis" && !isBriefInProgress(next.brief)
    setOverview(next)
    setGraceRounds((rounds) => (analysisEnded ? GRACE_ROUNDS : Math.max(0, rounds - 1)))
    setBriefStarted((current) => (current && requestedAt >= current.at ? null : current))
  }

  async function reload() {
    const requestedAt = Date.now()
    const latest = await fetchKeywordDetail(customerId, keyword).catch(() => null)
    if (latest) applyOverview(latest, requestedAt)
  }

  async function start() {
    setBusy(true)
    setActionError(null)
    setActionInfo(null)
    try {
      setOverview(await startKeywordDetail(customerId, keyword))
    } catch (err) {
      // 409 = er loopt al een run voor dit zoekwoord: de actuele stand tonen (de polling neemt het over).
      if (err instanceof KeywordDetailError && err.status === 409) {
        setActionInfo("Dit zoekwoord wordt al opgehaald; de voortgang hieronder wordt vanzelf bijgewerkt.")
      } else {
        setActionError(errorMessage(err))
      }
      await reload()
    } finally {
      setBusy(false)
    }
  }

  // `start` hoort niet in de afhankelijkheden: alleen bij het (opnieuw) laden mag er vanzelf gestart worden.
  const startRef = useRef(start)
  useEffect(() => {
    startRef.current = start
  })

  useEffect(() => {
    let ignore = false
    fetchKeywordDetail(customerId, keyword)
      .then((next) => {
        if (ignore) return
        setOverview(next)
        setLoadError(null)
        if (next.status === "idle" && !autoStarted.current) {
          autoStarted.current = true
          void startRef.current()
        }
      })
      .catch((err: unknown) => {
        if (!ignore) setLoadError(errorMessage(err))
      })
    return () => {
      ignore = true
    }
  }, [customerId, keyword, attempt])

  const active = overview !== null && isDetailActive(overview.status)

  // Is de lopende run klaar, dan is de melding "wordt al opgehaald" achterhaald.
  const [wasActive, setWasActive] = useState(active)
  if (active !== wasActive) {
    setWasActive(active)
    if (!active) setActionInfo(null)
  }

  const serverBrief = overview?.brief ?? null
  // Direct na de start, zolang de server de analyse nog niet heeft gemeld: als lopende analyse tonen.
  const brief: BriefState | null =
    serverBrief ??
    (briefStarted ? { status: "analysis", analysis_id: briefStarted.analysisId, keyword_id: null } : null)
  const briefAnalysis = brief?.status === "analysis" ? brief : null

  // Ook verversen zolang de analyse voor de brief loopt of de brief nog wordt gemaakt, zodat de knop
  // vanzelf "Brief wordt gemaakt" en daarna "Brief bekijken" wordt.
  const briefPolling = briefStarted !== null || isBriefInProgress(serverBrief) || graceRounds > 0

  const { failing } = usePolling(
    async () => {
      const requestedAt = Date.now()
      applyOverview(await fetchKeywordDetail(customerId, keyword), requestedAt)
    },
    active || briefPolling,
    active ? POLL_INTERVAL_MS : BRIEF_POLL_INTERVAL_MS
  )

  const data = overview?.data ?? null
  const statusLine = overview ? DETAIL_STATUS_LINES[overview.status] : undefined
  const updatedAt = formatShortDate(overview?.completed_at)
  const country = overview?.country ?? "nl"
  const countryLabel = COUNTRY_LABELS[country.toLowerCase()] ?? country.toUpperCase()
  const title = overview?.keyword || keyword
  const name = overview?.customer_name || customerName

  const crumbs: Crumb[] = [
    { label: "Zoekwoorden", href: keywordDetailHref(customerId) },
    { label: name, href: customerHref("home", customerId) },
  ]
  if (overview?.opportunity_rank != null) {
    crumbs.push({ label: `kans #${overview.opportunity_rank}` })
  }

  function openBrief() {
    setBriefTargets([
      {
        key: overview?.keyword_key || keyword,
        keyword: title,
        url: data?.feasibility.existing_page?.url ?? null,
      },
    ])
  }

  const refreshDisabled = !overview || active || busy

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 max-w-3xl space-y-1">
          <Breadcrumb items={crumbs} />
          <h1 className="text-2xl font-bold tracking-tight break-words sm:text-[28px]">“{title}”</h1>
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] text-muted-foreground">
            <span>
              Ahrefs Keywords Explorer en SERP-overzicht · {countryLabel}
              {updatedAt && ` · bijgewerkt ${updatedAt}`}
            </span>
            {data && (
              <span
                title={
                  active
                    ? "Dit zoekwoord wordt al opgehaald; wacht tot dat klaar is."
                    : overview?.ahrefs_units != null
                      ? `Haalt alles opnieuw op uit Ahrefs (vorige keer ${formatInt(overview.ahrefs_units)} units).`
                      : "Haalt alles opnieuw op uit Ahrefs."
                }
              >
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => void start()}
                  disabled={refreshDisabled}
                  className="h-7 px-2 text-[13px]"
                >
                  {active || busy ? (
                    <Loader2 className="animate-spin" aria-hidden="true" />
                  ) : (
                    <RefreshCw aria-hidden="true" />
                  )}
                  Vernieuwen
                </Button>
              </span>
            )}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {/* Een uitgeschakelde knop krijgt geen muisgebeurtenissen; de uitleg staat op de omhulling. */}
          <span title="Binnenkort">
            <Button variant="outline" disabled className="font-semibold">
              <FolderPlus aria-hidden="true" />
              Toevoegen aan cluster
            </Button>
          </span>
          <BriefButton brief={brief} ready={overview !== null} customerId={customerId} onBrief={openBrief} />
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
          Het zoekwoord kon niet worden opgehaald: {loadError}
        </Notice>
      ) : !overview ? (
        <DetailSkeleton label="Zoekwoorddetail laden" />
      ) : (
        <>
          {(actionError || actionInfo || briefAnalysis || failing || overview.status === "failed" || (active && data)) && (
            <div className="space-y-2">
              {actionError && <Notice tone="red">{actionError}</Notice>}
              {actionInfo && <Notice tone="neutral">{actionInfo}</Notice>}
              {briefAnalysis && (
                <Notice
                  tone="neutral"
                  action={
                    <div className="flex flex-wrap gap-2">
                      <Button asChild variant="outline" size="sm">
                        <Link href={analysisHref(customerId, briefAnalysis.analysis_id, briefAnalysis.keyword_id)}>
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
                  <span className="font-medium">Concurrentieanalyse gestart voor “{title}”.</span> De brief start
                  automatisch zodra de analyse klaar is.
                </Notice>
              )}
              <PollingFailedNotice failing={failing} />
              {overview.status === "failed" && (
                <Notice
                  tone="red"
                  action={
                    <Button size="sm" variant="outline" onClick={() => void start()} disabled={busy}>
                      {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <RotateCcw aria-hidden="true" />}
                      Opnieuw proberen
                    </Button>
                  }
                >
                  {data ? "Vernieuwen is mislukt: " : "Ophalen is mislukt: "}
                  {overview.error || "onbekende fout."}
                  {data && updatedAt && (
                    <span className="mt-0.5 block text-xs">De cijfers hieronder zijn van {updatedAt}.</span>
                  )}
                </Notice>
              )}
              {active && data && (
                <Notice tone="neutral" icon={<Loader2 className="size-4 shrink-0 animate-spin" aria-hidden="true" />}>
                  <span className="font-medium">Wordt vernieuwd…</span>
                  {statusLine && <span className="text-muted-foreground"> {statusLine}</span>}
                </Notice>
              )}
            </div>
          )}

          {data ? (
            <>
              <DetailKpis data={data} customerName={name} />

              <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_400px]">
                <VolumeChart data={data} />
                <IntentCard data={data} customerName={name} />
              </div>

              <Top10Table data={data} customerName={name} />

              <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_440px]">
                <HaalbaarheidCard data={data} customerName={name} />
                <AdviesCard
                  data={data}
                  aiConfigured={overview.ai_configured}
                  action={
                    <BriefButton
                      brief={brief}
                      ready={overview !== null}
                      customerId={customerId}
                      onBrief={openBrief}
                      className="w-full"
                    />
                  }
                />
              </div>
            </>
          ) : active || busy || (overview.status === "idle" && !actionError) ? (
            <div className="space-y-3">
              <Notice tone="neutral" icon={<Loader2 className="size-4 shrink-0 animate-spin" aria-hidden="true" />}>
                <span className="font-medium">Zoekwoord ophalen…</span>{" "}
                <span className="text-muted-foreground">{statusLine ?? "Bezig met starten…"}</span>
              </Notice>
              <DetailSkeleton label={statusLine ?? "Zoekwoord ophalen"} />
            </div>
          ) : overview.status === "failed" ? null : (
            <section
              aria-labelledby="detail-starten"
              className="flex flex-col items-center gap-3 rounded-xl border border-dashed bg-card px-6 py-10 text-center"
            >
              <span className="flex size-10 items-center justify-center rounded-full bg-muted">
                <FileSearch className="size-5 text-muted-foreground" aria-hidden="true" />
              </span>
              <h2 id="detail-starten" className="text-base font-semibold">
                Nog niets opgehaald voor dit zoekwoord
              </h2>
              <p className="max-w-xl text-[13px] text-muted-foreground">
                Haal zoekvolume, de top 10 in Google en het advies voor {name} op uit Ahrefs ({domain}).
              </p>
              <Button onClick={() => void start()} disabled={busy} className="mt-1 font-semibold">
                {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Play aria-hidden="true" />}
                Ophalen
              </Button>
            </section>
          )}
        </>
      )}

      <BriefsConfirmDialog
        customerId={customerId}
        targets={briefTargets}
        estimate={overview?.brief_estimate ?? null}
        onClose={() => setBriefTargets(null)}
        onStarted={(analysis) => {
          setBriefStarted({ analysisId: analysis.id, at: Date.now() })
          void reload()
        }}
      />
    </div>
  )
}

/**
 * Zoekwoorden › Zoekwoorddetail van één klant (Figma 48 · Zoekwoorden – Zoekwoorddetail).
 *
 * - Zonder zoekwoord: een zoekveld en de eerder bekeken zoekwoorden van de klant.
 * - Met zoekwoord: de stand wordt opgehaald; is er nog niets (`idle`), dan start het ophalen
 *   vanzelf. Zolang er een run loopt wordt elke 3 seconden ververst; oude gegevens blijven dan
 *   zichtbaar met een balk "Wordt vernieuwd…".
 * - "Content brief maken" start een concurrentieanalyse met `auto_brief` (zoals bij Zoekwoordkansen);
 *   zolang die loopt (`brief.status === "analysis"`) staan er een link "Analyse loopt…" en de melding
 *   "Concurrentieanalyse gestart", ook na verversen. Bestaat er al een brief, dan wordt het een link
 *   naar die brief. Zolang de analyse of de brief loopt wordt elke 5 seconden ververst.
 */
export function ZoekwoordDetailView(props: ZoekwoordDetailViewProps) {
  if (!props.keyword) return <KeywordSearch customerId={props.customerId} customerName={props.customerName} />
  return <DetailScreen {...props} />
}
