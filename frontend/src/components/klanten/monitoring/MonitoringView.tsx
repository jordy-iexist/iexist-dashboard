"use client"

import { useEffect, useState } from "react"
import Link from "next/link"
import { Binoculars, ListPlus, Loader2, Play, RotateCcw, Users } from "lucide-react"

import { formatInt } from "@/components/klanten/analyses/result-parts"
import { ChangeDetail } from "@/components/klanten/monitoring/ChangeDetail"
import { ChangeFilters, type ChangeFilter } from "@/components/klanten/monitoring/ChangeFilters"
import { ChangeList } from "@/components/klanten/monitoring/ChangeList"
import { ExcludedDomains } from "@/components/klanten/monitoring/ExcludedDomains"
import { KeywordPicker } from "@/components/klanten/monitoring/KeywordPicker"
import {
  FrequencyChoice,
  RUN_STATUS_LINES,
  RUN_STATUS_SHORT,
  errorMessage,
  formatRunMoment,
} from "@/components/klanten/monitoring/monitor-parts"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { Pill, PollingFailedNotice } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { usePolling } from "@/hooks/use-polling"
import { customerHref } from "@/lib/active-customer"
import {
  MonitorError,
  fetchExcludedDomains,
  fetchMonitor,
  saveMonitorSettings,
  startMonitorRun,
  type ExcludedDomain,
  type Frequency,
  type MonitorChange,
  type MonitorOverview,
} from "@/lib/competitor-monitor"

export type MonitoringViewProps = {
  customerId: string
  customerName: string
}

const POLL_INTERVAL_MS = 4000

/** Domeinen vergelijken zonder hoofdletters en zonder "www.". */
function domainKey(domain: string) {
  return domain.trim().toLowerCase().replace(/^www\./, "")
}

function plural(count: number, one: string, many: string) {
  return `${formatInt(count)} ${count === 1 ? one : many}`
}

/** "Wekelijkse snapshot van de top 10 voor 38 zoekwoorden · laatste run vandaag 06:00". */
function subtitle(overview: MonitorOverview) {
  if (overview.frequency === "off") {
    return "Monitoring staat uit voor deze klant. Kies Wekelijks of Maandelijks om de top 10 te volgen."
  }
  const kind = overview.frequency === "weekly" ? "Wekelijkse" : "Maandelijkse"
  const lastRun = formatRunMoment(overview.last_completed_at)
  return `${kind} snapshot van de top 10 voor ${plural(overview.keyword_count, "zoekwoord", "zoekwoorden")} · ${
    lastRun ? `laatste run ${lastRun}` : "nog geen run"
  }`
}

/** Lege toestand in de stijl van de andere schermen: icoon, kop, uitleg en eventueel knoppen. */
function EmptyCard({
  title,
  children,
  actions,
}: {
  title: string
  children: React.ReactNode
  actions?: React.ReactNode
}) {
  return (
    <section className="flex flex-col items-center gap-3 rounded-xl border border-dashed bg-card px-6 py-10 text-center">
      <span className="flex size-10 items-center justify-center rounded-full bg-muted">
        <Binoculars className="size-5 text-muted-foreground" aria-hidden="true" />
      </span>
      <h2 className="text-base font-semibold">{title}</h2>
      <div className="max-w-xl space-y-2 text-[13px] text-muted-foreground">{children}</div>
      {actions && <div className="mt-1 flex flex-wrap items-center justify-center gap-2">{actions}</div>}
    </section>
  )
}

function MonitoringSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Monitoring laden">
      <div className="flex gap-2">
        {Array.from({ length: 4 }, (_, index) => (
          <Skeleton key={index} className="h-8 w-24 rounded-full" />
        ))}
      </div>
      <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_470px]">
        <div className="flex flex-col gap-3 rounded-xl border bg-card px-6 py-5">
          <Skeleton className="h-5 w-48" />
          {Array.from({ length: 4 }, (_, index) => (
            <div key={index} className="space-y-2 rounded-[10px] border p-3.5">
              <Skeleton className="h-4 w-40" />
              <Skeleton className="h-4 w-56 max-w-full" />
              <Skeleton className="h-3 w-full opacity-70" />
            </div>
          ))}
        </div>
        <div className="flex flex-col gap-3 rounded-xl border bg-card px-6 py-5">
          <Skeleton className="h-5 w-40" />
          <Skeleton className="h-3.5 w-64 max-w-full" />
          <Skeleton className="h-48 w-full opacity-70" />
          <Skeleton className="h-16 w-full" />
        </div>
      </div>
    </div>
  )
}

/** Balk "Meldingen" uit het ontwerp; instellen komt later. */
function NotificationsBar() {
  return (
    <section
      aria-label="Meldingen"
      className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-[10px] border bg-card px-5 py-3 text-[13px] text-muted-foreground"
    >
      <span className="font-semibold">Meldingen</span>
      <span className="min-w-0 flex-1">
        Impact hoog → direct per e-mail en Slack · overige → wekelijkse samenvatting op maandag · wijzigingen &lt; 5%
        van de tekst worden genegeerd
      </span>
      <Pill>Binnenkort</Pill>
    </section>
  )
}

/**
 * Monitoring (concurrentmonitoring) van één klant (Figma 15 · Concurrentmonitoring).
 *
 * - Bij het openen wordt het overzicht opgehaald; zolang er een controle loopt elke 4 seconden.
 * - Frequentie (Wekelijks, Maandelijks, Uit) wordt direct opgeslagen; daarna laadt het overzicht
 *   opnieuw (de server vult bij de eerste keer aanzetten het voorstel uit het zoekwoordonderzoek).
 * - "Zoekwoorden kiezen" opent het zijpaneel; "Concurrenten beheren" gaat naar Zoekwoorden › Concurrenten.
 * - Links de wijzigingen (filter in de browser), rechts "Wat veranderde er?" voor de gekozen wijziging.
 * - Onder de wijzigingen het inklapbare blok "Niet als concurrent geteld"; "Geen concurrent" en
 *   "Toch concurrent" laden daarna het overzicht opnieuw (de server laat die domeinen weg).
 */
export function MonitoringView({ customerId, customerName }: MonitoringViewProps) {
  const [overview, setOverview] = useState<MonitorOverview | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [filter, setFilter] = useState<ChangeFilter>("all")
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [pickerOpen, setPickerOpen] = useState(false)
  const [pendingFrequency, setPendingFrequency] = useState<Frequency | null>(null)
  const [starting, setStarting] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [actionInfo, setActionInfo] = useState<string | null>(null)
  const [excludedDomains, setExcludedDomains] = useState<ExcludedDomain[]>([])

  // Lukt het ophalen van deze lijst niet, dan blijft het blok weg; de rest van het scherm werkt gewoon.
  useEffect(() => {
    let ignore = false
    fetchExcludedDomains(customerId)
      .then((next) => {
        if (!ignore) setExcludedDomains(next.domains)
      })
      .catch(() => {})
    return () => {
      ignore = true
    }
  }, [customerId])

  useEffect(() => {
    let ignore = false
    fetchMonitor(customerId)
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

  const running = overview?.running ?? false

  // Is de lopende controle klaar, dan is de melding "er loopt al een controle" achterhaald.
  const [wasRunning, setWasRunning] = useState(running)
  if (running !== wasRunning) {
    setWasRunning(running)
    if (!running) setActionInfo(null)
  }

  const { failing } = usePolling(
    async () => {
      setOverview(await fetchMonitor(customerId))
    },
    running,
    POLL_INTERVAL_MS
  )

  async function reload() {
    const latest = await fetchMonitor(customerId).catch((err: unknown) => {
      setActionError(errorMessage(err))
      return null
    })
    if (latest) setOverview(latest)
    return latest
  }

  async function changeFrequency(frequency: Frequency) {
    if (!overview) return
    const hadKeywords = overview.keyword_count > 0
    setPendingFrequency(frequency)
    setActionError(null)
    setActionInfo(null)
    try {
      await saveMonitorSettings(customerId, { frequency })
      const latest = await reload()
      // Bij de eerste keer aanzetten vult de server de lijst met het voorstel uit het onderzoek.
      if (latest && !hadKeywords && latest.keyword_count > 0 && frequency !== "off") {
        setActionInfo(
          `${plural(latest.keyword_count, "zoekwoord", "zoekwoorden")} uit het zoekwoordonderzoek gekozen als voorstel. Pas de lijst aan via Zoekwoorden kiezen.`
        )
      }
    } catch (err) {
      setActionError(errorMessage(err))
    } finally {
      setPendingFrequency(null)
    }
  }

  async function startRun() {
    setStarting(true)
    setActionError(null)
    setActionInfo(null)
    try {
      setOverview(await startMonitorRun(customerId))
    } catch (err) {
      // 409 = er loopt al een controle: de actuele stand tonen.
      if (err instanceof MonitorError && err.status === 409) {
        setActionInfo(err.message)
      } else {
        setActionError(errorMessage(err))
      }
      await reload()
    } finally {
      setStarting(false)
    }
  }

  function updateChange(next: MonitorChange) {
    setOverview((current) =>
      current
        ? { ...current, changes: current.changes.map((change) => (change.id === next.id ? next : change)) }
        : current
    )
  }

  /** Genegeerd: uit de lijst halen en de aantallen bijwerken. */
  function removeChange(ignored: MonitorChange) {
    setOverview((current) => {
      if (!current || !current.changes.some((change) => change.id === ignored.id)) return current
      return {
        ...current,
        changes: current.changes.filter((change) => change.id !== ignored.id),
        counts: {
          ...current.counts,
          all: Math.max(0, current.counts.all - 1),
          [ignored.kind]: Math.max(0, current.counts[ignored.kind] - 1),
        },
      }
    })
  }

  /** "Geen concurrent": alle wijzigingen van het domein meteen weghalen, daarna de echte stand ophalen. */
  function excludeDomain(domain: string, domains: ExcludedDomain[]) {
    setExcludedDomains(domains)
    const key = domainKey(domain)
    setOverview((current) => {
      if (!current) return current
      const removed = current.changes.filter((change) => domainKey(change.domain) === key)
      if (removed.length === 0) return current
      const counts = { ...current.counts, all: Math.max(0, current.counts.all - removed.length) }
      for (const change of removed) counts[change.kind] = Math.max(0, counts[change.kind] - 1)
      return { ...current, changes: current.changes.filter((change) => domainKey(change.domain) !== key), counts }
    })
    void reload()
  }

  /** "Toch concurrent": de wijzigingen van het domein komen terug na opnieuw ophalen. */
  function restoreDomains(domains: ExcludedDomain[]) {
    setExcludedDomains(domains)
    void reload()
  }

  const runStatus = overview?.last_run?.status ?? null
  const statusLine = runStatus ? RUN_STATUS_LINES[runStatus] : undefined
  const changes = overview?.changes ?? []
  const visible = filter === "all" ? changes : changes.filter((change) => change.kind === filter)
  const selected = visible.find((change) => change.id === selectedId) ?? visible[0] ?? null
  const periodWord = overview?.frequency === "monthly" ? "maand" : "week"

  const runBlocker = !overview
    ? "Laden…"
    : !overview.configured
      ? "DataForSEO is niet ingesteld."
      : overview.frequency === "off"
        ? "Kies eerst Wekelijks of Maandelijks."
        : overview.keyword_count === 0
          ? "Kies eerst zoekwoorden."
          : running
            ? "Er loopt al een controle; wacht tot die klaar is."
            : null

  const runButton = (size?: "sm") => (
    <span title={runBlocker ?? "Haalt nu de top 10 op en vergelijkt de pagina’s met de vorige snapshot."}>
      <Button
        size={size}
        onClick={() => void startRun()}
        disabled={runBlocker !== null || starting}
        className="font-semibold"
      >
        {running || starting ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Play aria-hidden="true" />}
        {running ? ((runStatus && RUN_STATUS_SHORT[runStatus]) ?? "Bezig…") : "Nu controleren"}
      </Button>
    </span>
  )

  const pickerButton = (variant: "outline" | "default" = "outline") => (
    <Button
      variant={variant}
      onClick={() => setPickerOpen(true)}
      disabled={!overview?.configured}
      className={variant === "default" ? "font-semibold" : undefined}
    >
      <ListPlus aria-hidden="true" />
      Zoekwoorden kiezen
    </Button>
  )

  function body(current: MonitorOverview) {
    if (!current.configured) {
      return (
        <EmptyCard title="DataForSEO is niet gekoppeld">
          <p>
            Voor de monitoring is een DataForSEO-inlog nodig (<code>DATAFORSEO_LOGIN</code> en{" "}
            <code>DATAFORSEO_PASSWORD</code> in de omgeving van de backend). Daarmee wordt de top 10 in Google opgehaald.
          </p>
        </EmptyCard>
      )
    }
    if (current.frequency === "off") {
      return (
        <EmptyCard
          title="Monitoring staat uit"
          actions={
            <FrequencyChoice
              value={current.frequency}
              pending={pendingFrequency}
              onChange={(frequency) => void changeFrequency(frequency)}
            />
          }
        >
          <p>
            Kies Wekelijks of Maandelijks. Dan wordt de top 10 van de gekozen zoekwoorden van {customerName} vastgelegd en
            zie je wat concurrenten aan hun pagina’s, titles en meta descriptions veranderen, en welke nieuwe pagina’s
            de top 10 binnenkomen.
          </p>
          <p>
            Bij de eerste keer aanzetten worden de belangrijkste zoekwoorden uit het zoekwoordonderzoek voorgesteld;
            de kosten per maand zie je onder Zoekwoorden kiezen.
            {current.completed_runs > 0 && " Eerdere wijzigingen blijven bewaard en zijn weer te zien als je de monitoring aanzet."}
          </p>
        </EmptyCard>
      )
    }
    if (current.keyword_count === 0) {
      return (
        <EmptyCard
          title="Nog geen zoekwoorden gekozen"
          actions={
            <>
              {pickerButton("default")}
              {!current.has_research && (
                <Button asChild variant="outline">
                  <Link href={customerHref("zoekwoordOnderzoek", customerId)}>Naar Zoekwoordonderzoek</Link>
                </Button>
              )}
            </>
          }
        >
          <p>
            Kies de zoekwoorden waarvan je de top 10 wilt volgen, maximaal {formatInt(current.max_keywords)}.
            {current.has_research
              ? " Je kunt het voorstel uit het zoekwoordonderzoek overnemen of zelf zoekwoorden toevoegen."
              : " Er is nog geen zoekwoordonderzoek; voeg zoekwoorden handmatig toe of doe eerst een onderzoek."}
          </p>
        </EmptyCard>
      )
    }
    if (current.completed_runs === 0) {
      if (running) {
        return (
          <EmptyCard title="Eerste controle loopt">
            <p role="status" className="inline-flex items-center gap-2">
              <Loader2 className="size-4 shrink-0 animate-spin" aria-hidden="true" />
              {statusLine ?? "Bezig…"}
            </p>
            <p>
              De eerste controle is de nulmeting: de top 10 en de pagina’s worden vastgelegd. Wijzigingen zie je vanaf de
              volgende controle.
            </p>
          </EmptyCard>
        )
      }
      return (
        <EmptyCard title="Nog geen controle gedaan" actions={runButton()}>
          <p>
            De automatische controle draait op maandag om 06:00
            {current.frequency === "monthly" ? " (de eerste maandag van de maand)" : ""}. Met “Nu controleren” maak je
            de nulmeting meteen. Wijzigingen zie je vanaf de controle daarna.
          </p>
        </EmptyCard>
      )
    }
    if (changes.length === 0) {
      return current.completed_runs === 1 ? (
        <EmptyCard title="Nulmeting gemaakt">
          <p>De nulmeting is gemaakt; bij de volgende run zie je hier wat er veranderd is.</p>
        </EmptyCard>
      ) : (
        <EmptyCard title={`Geen wijzigingen deze ${periodWord}`}>
          <p>
            In de laatste {plural(current.period_days, "dag", "dagen")} zijn er bij de concurrenten in de top 10 geen
            wijzigingen gevonden die de drempel halen (of ze zijn genegeerd).
          </p>
        </EmptyCard>
      )
    }
    return (
      <>
        <ChangeFilters counts={current.counts} active={filter} onSelect={setFilter} />
        <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_470px]">
          <ChangeList
            title={`Wijzigingen deze ${periodWord}`}
            changes={visible}
            selectedId={selected?.id ?? null}
            emptyText="Geen wijzigingen van deze soort."
            onSelect={setSelectedId}
          />
          {selected ? (
            <ChangeDetail
              // Bij een andere wijziging beginnen knoppen en foutmelding opnieuw.
              key={selected.id}
              change={selected}
              customerId={customerId}
              customerName={customerName}
              onUpdated={updateChange}
              onIgnored={removeChange}
              onDomainExcluded={excludeDomain}
            />
          ) : (
            <section className="rounded-xl border border-dashed bg-card px-6 py-10 text-center text-[13px] text-muted-foreground">
              Kies een wijziging om te zien wat er veranderde.
            </section>
          )}
        </div>
      </>
    )
  }

  const failedRun = overview?.last_run?.status === "failed" ? overview.last_run : null
  const lastRunMoment = formatRunMoment(failedRun?.finished_at ?? failedRun?.started_at)

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 max-w-3xl space-y-1">
          <p className="text-[13px] text-muted-foreground">
            Monitoring <span aria-hidden="true">/</span> {customerName}
          </p>
          <h1 className="text-2xl font-bold tracking-tight break-words sm:text-[28px]">Concurrentmonitoring</h1>
          <p className="text-[13px] text-muted-foreground">
            {overview
              ? subtitle(overview)
              : "Wat concurrenten in de top 10 van je zoekwoorden aan hun pagina’s veranderen."}
            {/* Ook in het paneel naast het menu; op mobiel is dit de weg naar de controles. */}
            {overview?.last_run && (
              <>
                {" "}
                <span aria-hidden="true">·</span>{" "}
                <Link
                  href={customerHref("monitoringRuns", customerId)}
                  className="font-medium text-foreground underline-offset-2 hover:underline"
                >
                  Alle controles
                </Link>
              </>
            )}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {overview && overview.configured && (
            <div className="flex items-center gap-2">
              <span className="text-[13px] text-muted-foreground">Frequentie</span>
              <FrequencyChoice
                value={overview.frequency}
                pending={pendingFrequency}
                disabled={running}
                onChange={(frequency) => void changeFrequency(frequency)}
              />
            </div>
          )}
          {pickerButton()}
          <Button asChild variant="outline">
            <Link href={customerHref("zoekwoordConcurrenten", customerId)}>
              <Users aria-hidden="true" />
              Concurrenten beheren
            </Link>
          </Button>
          {runButton()}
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
          De monitoring kon niet worden opgehaald: {loadError}
        </Notice>
      ) : !overview ? (
        <MonitoringSkeleton />
      ) : (
        <>
          {(actionError || actionInfo || failing || failedRun || (running && overview.completed_runs > 0)) && (
            <div className="space-y-2">
              {actionError && <Notice tone="red">{actionError}</Notice>}
              {actionInfo && <Notice tone="neutral">{actionInfo}</Notice>}
              <PollingFailedNotice failing={failing} />
              {failedRun && !running && (
                <Notice tone="red">
                  De laatste controle{lastRunMoment ? ` (${lastRunMoment})` : ""} is mislukt:{" "}
                  {failedRun.error || "onbekende fout."}
                  {overview.completed_runs > 0 && (
                    <span className="mt-0.5 block text-xs">De wijzigingen hieronder zijn van de controle daarvoor.</span>
                  )}
                </Notice>
              )}
              {running && overview.completed_runs > 0 && (
                <Notice tone="neutral" icon={<Loader2 className="size-4 shrink-0 animate-spin" aria-hidden="true" />}>
                  <span className="font-medium">Controle loopt…</span>
                  {statusLine && <span className="text-muted-foreground"> {statusLine}</span>}
                </Notice>
              )}
            </div>
          )}

          {body(overview)}

          <ExcludedDomains customerId={customerId} domains={excludedDomains} onChanged={restoreDomains} />

          {overview.configured && overview.frequency !== "off" && <NotificationsBar />}
        </>
      )}

      <KeywordPicker
        open={pickerOpen}
        onOpenChange={setPickerOpen}
        customerId={customerId}
        onSaved={() => void reload()}
      />
    </div>
  )
}
