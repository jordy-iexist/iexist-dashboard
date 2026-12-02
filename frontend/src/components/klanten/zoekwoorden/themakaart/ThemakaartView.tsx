"use client"

import { useEffect, useState } from "react"
import Link from "next/link"
import { ArrowRight, ChevronDown, Loader2, Map as MapIcon, Play, RefreshCw, RotateCcw, UserRound, Users } from "lucide-react"

import { formatInt, formatShortDate } from "@/components/klanten/analyses/result-parts"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { AangrenzendeThemas } from "@/components/klanten/zoekwoorden/themakaart/AangrenzendeThemas"
import { ThemaDetailTable } from "@/components/klanten/zoekwoorden/themakaart/ThemaDetailTable"
import { ThemaKpis } from "@/components/klanten/zoekwoorden/themakaart/ThemaKpis"
import { ThemakaartSkeleton } from "@/components/klanten/zoekwoorden/themakaart/ThemakaartSkeleton"
import { ThemaVerdeling } from "@/components/klanten/zoekwoorden/themakaart/ThemaVerdeling"
import { UitbreidingsVoorstel } from "@/components/klanten/zoekwoorden/themakaart/UitbreidingsVoorstel"
import { Pill, PollingFailedNotice } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { usePolling } from "@/hooks/use-polling"
import { customerHref } from "@/lib/active-customer"
import {
  ThemeMapError,
  fetchThemeMap,
  isThemeMapActive,
  startThemeMap,
  type ThemeMapBlocked,
  type ThemeMapBlockedReason,
  type ThemeMapOverview,
  type ThemeMapStatus,
} from "@/lib/keyword-theme-map"

export type ThemakaartViewProps = {
  customerId: string
  customerName: string
  domain: string
}

const POLL_INTERVAL_MS = 3000

/** Wat er gebeurt tijdens een lopende run. */
const STATUS_LINES: Partial<Record<ThemeMapStatus, string>> = {
  pending: "In de wachtrij…",
  collecting: "Per domein de zoekwoorden met het meeste verkeer ophalen uit Ahrefs…",
  grouping: "Zoekwoorden indelen in thema's en koppelen aan de diensten uit het klantprofiel…",
}

/** Titel per reden waarom starten niet kan; `link` = verwijzen naar het Concurrenten-scherm. */
const BLOCKED_TITLES: Record<ThemeMapBlockedReason, { title: string; link: boolean }> = {
  no_scan: { title: "Eerst een concurrentenscan nodig", link: true },
  too_few_competitors: { title: "Te weinig concurrenten in de top 5", link: true },
  ahrefs_not_configured: { title: "Ahrefs is niet ingesteld", link: false },
}

function errorMessage(err: unknown) {
  return err instanceof Error && err.message ? err.message : "Er ging iets mis."
}

function ConcurrentenLink({ customerId, size }: { customerId: string; size?: "sm" }) {
  return (
    <Button asChild variant="outline" size={size}>
      <Link href={customerHref("zoekwoordConcurrenten", customerId)}>
        <Users aria-hidden="true" />
        Naar Concurrenten
      </Link>
    </Button>
  )
}

/** "Concurrenten: 5 ▾": de vijf domeinen uit de concurrentenscan en de weg naar dat scherm. */
function CompetitorsPopover({ competitors, customerId }: { competitors: string[]; customerId: string }) {
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button variant="outline" className="font-semibold">
          Concurrenten: {competitors.length}
          <ChevronDown aria-hidden="true" />
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-64 p-3">
        <p className="text-xs font-semibold text-muted-foreground">Uit de concurrentenscan</p>
        {competitors.length === 0 ? (
          <p className="mt-1.5 text-[13px] text-muted-foreground">Nog geen concurrenten.</p>
        ) : (
          <ol className="mt-1.5 space-y-1 text-[13px]">
            {competitors.map((competitor, index) => (
              <li key={competitor} className="flex gap-2">
                <span className="w-4 shrink-0 text-right text-muted-foreground tabular-nums">{index + 1}</span>
                <span className="min-w-0 break-all">{competitor}</span>
              </li>
            ))}
          </ol>
        )}
        <Link
          href={customerHref("zoekwoordConcurrenten", customerId)}
          className="mt-3 inline-flex items-center gap-1 text-[13px] font-semibold text-primary underline-offset-2 hover:underline"
        >
          Naar Concurrenten
          <ArrowRight className="size-3.5" aria-hidden="true" />
        </Link>
      </PopoverContent>
    </Popover>
  )
}

/** Geblokkeerd zonder themakaart: uitleg en (waar het helpt) de weg naar het Concurrenten-scherm. */
function BlockedCard({ blocked, customerId }: { blocked: ThemeMapBlocked; customerId: string }) {
  const { title, link } = BLOCKED_TITLES[blocked.reason]
  return (
    <section
      aria-labelledby="themakaart-geblokkeerd"
      className="flex flex-col items-center gap-3 rounded-xl border border-dashed bg-card px-6 py-10 text-center"
    >
      <span className="flex size-10 items-center justify-center rounded-full bg-muted">
        <MapIcon className="size-5 text-muted-foreground" aria-hidden="true" />
      </span>
      <h2 id="themakaart-geblokkeerd" className="text-base font-semibold">
        {title}
      </h2>
      <p className="max-w-xl text-[13px] text-muted-foreground">{blocked.message}</p>
      {link && (
        <div className="mt-1">
          <ConcurrentenLink customerId={customerId} />
        </div>
      )}
    </section>
  )
}

/** Nog geen themakaart: uitleg en de knop om de eerste run te starten. */
function StartCard({
  overview,
  customerName,
  busy,
  onStart,
}: {
  overview: ThemeMapOverview
  customerName: string
  busy: boolean
  onStart: () => void
}) {
  const competitors = overview.competitors.length
  return (
    <section
      aria-labelledby="themakaart-starten"
      className="flex flex-col items-center gap-3 rounded-xl border border-dashed bg-card px-6 py-10 text-center"
    >
      <span className="flex size-10 items-center justify-center rounded-full bg-muted">
        <MapIcon className="size-5 text-muted-foreground" aria-hidden="true" />
      </span>
      <h2 id="themakaart-starten" className="text-base font-semibold">
        Nog geen themakaart gemaakt
      </h2>
      <p className="max-w-xl text-[13px] text-muted-foreground">
        Haal de zoekwoorden met het meeste verkeer op van {customerName} en{" "}
        {competitors > 0 ? `de ${competitors}` : "de"} {competitors === 1 ? "concurrent" : "concurrenten"} uit de
        concurrentenscan, deel ze in thema&apos;s in en zie
        waar {customerName} sterk is, te dun is of een gat heeft, en welke uitbreiding het meest oplevert.
      </p>
      <Button onClick={onStart} disabled={busy} className="mt-1 font-semibold">
        {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Play aria-hidden="true" />}
        {overview.status === "failed" ? "Opnieuw proberen" : "Themakaart maken"}
      </Button>
      <p className="text-xs text-muted-foreground">
        Kost naar schatting {formatInt(overview.unit_estimate)} Ahrefs-units.
      </p>
    </section>
  )
}

/**
 * Zoekwoorden › Themakaart van één klant (Figma 51 · Zoekwoorden – Themakaart).
 *
 * - Bij het openen wordt de stand opgehaald; nog nooit gedraaid is `status: "idle"`.
 * - Zolang er een run loopt wordt het elke 3 seconden ververst; een eerdere themakaart blijft
 *   dan zichtbaar met een balk "Wordt bijgewerkt…".
 * - Mislukt een run, dan blijft de vorige themakaart staan met een rode melding.
 */
export function ThemakaartView({ customerId, customerName, domain }: ThemakaartViewProps) {
  const [overview, setOverview] = useState<ThemeMapOverview | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [actionInfo, setActionInfo] = useState<string | null>(null)

  useEffect(() => {
    let ignore = false
    fetchThemeMap(customerId)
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

  const active = overview !== null && isThemeMapActive(overview.status)

  // Is de lopende run klaar, dan is de melding "er loopt al een run" achterhaald.
  const [wasActive, setWasActive] = useState(active)
  if (active !== wasActive) {
    setWasActive(active)
    if (!active) setActionInfo(null)
  }

  const { failing } = usePolling(
    async () => {
      setOverview(await fetchThemeMap(customerId))
    },
    active,
    POLL_INTERVAL_MS
  )

  async function reload() {
    const latest = await fetchThemeMap(customerId).catch(() => null)
    if (latest) setOverview(latest)
  }

  async function start() {
    setBusy(true)
    setActionError(null)
    setActionInfo(null)
    try {
      setOverview(await startThemeMap(customerId))
    } catch (err) {
      // 409 = er loopt al een run (of starten is geblokkeerd): de actuele stand tonen.
      if (err instanceof ThemeMapError && err.status === 409) {
        setActionInfo(err.message)
      } else {
        setActionError(errorMessage(err))
      }
      await reload()
    } finally {
      setBusy(false)
    }
  }

  const snapshot = overview?.snapshot ?? null
  const blocked = overview?.blocked ?? null
  const statusLine = overview ? STATUS_LINES[overview.status] : undefined
  const completedAt = formatShortDate(overview?.completed_at)
  const startDisabled = !overview || active || busy || blocked !== null
  const showProfileNotice = overview !== null && !overview.has_profile_services && !(blocked && !snapshot)

  const refreshButton = (size?: "sm", label = "Vernieuwen") => (
    <Button size={size} variant={size ? "default" : "outline"} onClick={() => void start()} disabled={startDisabled}>
      {active || busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <RefreshCw aria-hidden="true" />}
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
          <h1 className="text-2xl font-bold tracking-tight break-words sm:text-[28px]">Themakaart</h1>
          <p className="text-[13px] text-muted-foreground">
            In welke thema&apos;s haalt {customerName} en de directe concurrenten verkeer? Gebaseerd op waarop ze
            ranken (Ahrefs, gewogen naar verkeer, zonder merkzoekwoorden).
          </p>
          <p className="text-xs text-muted-foreground">
            <span className="break-all">{snapshot?.customer_domain || overview?.domain || domain}</span>
            {snapshot && completedAt && (
              <>
                {` · Bijgewerkt op ${completedAt}`}
                {overview?.ahrefs_units != null && ` · ${formatInt(overview.ahrefs_units)} Ahrefs-units`}
                {` · ${formatInt(snapshot.sample.keywords_per_domain)} zoekwoorden per domein`}
              </>
            )}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {overview && <CompetitorsPopover competitors={overview.competitors} customerId={customerId} />}
          {snapshot && (
            <span
              title={
                active
                  ? "Er loopt al een run; wacht tot die klaar is."
                  : overview && !blocked
                    ? `Maakt de themakaart opnieuw (naar schatting ${formatInt(overview.unit_estimate)} Ahrefs-units).`
                    : undefined
              }
            >
              {refreshButton()}
            </span>
          )}
          <Pill>Binnenkort</Pill>
          {/* Een uitgeschakelde knop krijgt geen muisgebeurtenissen; de uitleg staat op de omhulling. */}
          <span title="Binnenkort">
            <Button disabled className="font-semibold">
              Uitbreiding voorleggen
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
          De themakaart kon niet worden opgehaald: {loadError}
        </Notice>
      ) : !overview ? (
        <ThemakaartSkeleton />
      ) : (
        <>
          {(actionError ||
            actionInfo ||
            failing ||
            (snapshot && blocked) ||
            overview.status === "failed" ||
            (snapshot && overview.stale && !active) ||
            showProfileNotice ||
            (active && snapshot)) && (
            <div className="space-y-2">
              {actionError && <Notice tone="red">{actionError}</Notice>}
              {actionInfo && <Notice tone="neutral">{actionInfo}</Notice>}
              <PollingFailedNotice failing={failing} />
              {/* Zonder themakaart staat de uitleg in de kaart hieronder. */}
              {snapshot && blocked && (
                <Notice
                  tone="amber"
                  action={
                    BLOCKED_TITLES[blocked.reason].link ? (
                      <ConcurrentenLink customerId={customerId} size="sm" />
                    ) : undefined
                  }
                >
                  <span className="font-medium">{BLOCKED_TITLES[blocked.reason].title}.</span> {blocked.message}
                </Notice>
              )}
              {overview.status === "failed" && (
                <Notice
                  tone="red"
                  // Zonder themakaart staat de knop in de startkaart.
                  action={snapshot ? refreshButton("sm", "Opnieuw proberen") : undefined}
                >
                  {snapshot ? "De laatste run is mislukt: " : "Maken is mislukt: "}
                  {overview.error_message || "onbekende fout."}
                  {snapshot && completedAt && (
                    <span className="mt-0.5 block text-xs">De themakaart hieronder is van {completedAt}.</span>
                  )}
                </Notice>
              )}
              {snapshot && overview.stale && !active && (
                <Notice tone="amber" action={refreshButton("sm")}>
                  De concurrenten zijn gewijzigd sinds deze themakaart — vernieuw.
                </Notice>
              )}
              {showProfileNotice && (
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
                  Het klantprofiel heeft nog geen diensten. De thema&apos;s worden daarom niet aan een dienst gekoppeld
                  en de score van de uitbreidingen telt de diensten niet mee.
                </Notice>
              )}
              {active && snapshot && (
                <Notice tone="neutral" icon={<Loader2 className="size-4 shrink-0 animate-spin" aria-hidden="true" />}>
                  <span className="font-medium">Wordt bijgewerkt…</span>
                  {statusLine && <span className="text-muted-foreground"> {statusLine}</span>}
                </Notice>
              )}
            </div>
          )}

          {!snapshot && active ? (
            <div className="space-y-3">
              <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
                <Loader2 className="size-4 shrink-0 animate-spin" aria-hidden="true" />
                {statusLine ?? "Bezig…"}
              </p>
              <ThemakaartSkeleton label={statusLine ?? "Themakaart maken"} />
            </div>
          ) : !snapshot && blocked ? (
            <BlockedCard blocked={blocked} customerId={customerId} />
          ) : !snapshot ? (
            <StartCard overview={overview} customerName={customerName} busy={busy} onStart={() => void start()} />
          ) : (
            <>
              <ThemaKpis kpis={snapshot.kpis} customerName={customerName} />
              <ThemaVerdeling
                distribution={snapshot.distribution}
                themes={snapshot.themes}
                customerName={customerName}
              />
              <ThemaDetailTable details={snapshot.details} customerName={customerName} />
              <div className="grid items-start gap-6 lg:grid-cols-2">
                <AangrenzendeThemas pairs={snapshot.adjacent} />
                <UitbreidingsVoorstel
                  items={snapshot.expansion}
                  note={snapshot.expansion_note}
                  customerId={customerId}
                />
              </div>
            </>
          )}
        </>
      )}
    </div>
  )
}
