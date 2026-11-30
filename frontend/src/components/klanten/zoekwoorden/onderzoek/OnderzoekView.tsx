"use client"

import { useEffect, useRef, useState } from "react"
import Link from "next/link"
import { FileText, Loader2, Play, Puzzle, RefreshCw, RotateCcw, SearchX, Send, Telescope, UserRound } from "lucide-react"

import { ResultCard, formatInt, formatShortDate } from "@/components/klanten/analyses/result-parts"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { ExportMenu } from "@/components/klanten/zoekwoorden/onderzoek/ExportMenu"
import { GroepenTable } from "@/components/klanten/zoekwoorden/onderzoek/GroepenTable"
import { OnderzoekKpis } from "@/components/klanten/zoekwoorden/onderzoek/OnderzoekKpis"
import { OnderzoekSkeleton } from "@/components/klanten/zoekwoorden/onderzoek/OnderzoekSkeleton"
import { Pill, PollingFailedNotice } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { usePolling } from "@/hooks/use-polling"
import { customerHref } from "@/lib/active-customer"
import {
  RESEARCH_SOURCE_LABELS,
  ResearchError,
  fetchResearch,
  hasManualEdits,
  isResearchActive,
  saveResearchEdits,
  startResearch,
  type KeywordResearchOverview,
  type ResearchBlocked,
  type ResearchEditsPatch,
  type ResearchGroup,
  type ResearchGroupEdit,
  type ResearchKeyword,
  type ResearchPriority,
  type ResearchStatus,
} from "@/lib/keyword-research"
import { clientVersionHref, fetchClientVersion, type ClientVersion } from "@/lib/keyword-research-client"

export type OnderzoekViewProps = {
  customerId: string
  customerName: string
  domain: string
}

const POLL_INTERVAL_MS = 3000

/** Wat er gebeurt tijdens een lopende run. */
const STATUS_LINES: Partial<Record<ResearchStatus, string>> = {
  pending: "In de wachtrij…",
  collecting:
    "Zoekwoorden verzamelen uit Content gap, Zoekwoordkansen, Search Console en de diensten uit het klantprofiel…",
  enriching: "Volume, KD en posities van de klant en de top 5-concurrenten ophalen uit Ahrefs…",
  grouping: "Claude deelt de zoekwoorden in op onderwerp en zoekintentie…",
}

const BLOCKED_TEXTS: Record<ResearchBlocked, { title: string; text: string }> = {
  ahrefs_not_configured: {
    title: "Ahrefs is niet ingesteld",
    text: "Het zoekwoordonderzoek haalt volumes, KD en posities uit Ahrefs. Stel eerst een Ahrefs-sleutel in.",
  },
  no_sources: {
    title: "Nog geen bronnen voor het onderzoek",
    text: "Er zijn geen diensten in het klantprofiel, geen content gap en geen zoekwoordkansen, en de site staat niet in Search Console. Vul de diensten in het klantprofiel aan of haal eerst de content gap op.",
  },
}

function errorMessage(err: unknown) {
  return err instanceof Error && err.message ? err.message : "Er ging iets mis."
}

/** Past een vinkje of prioriteit meteen toe (de tegel "Mee naar de klant" rekent mee). */
function applyGroupEdit(
  overview: KeywordResearchOverview,
  groupId: string,
  edit: ResearchGroupEdit
): KeywordResearchOverview {
  const groups = overview.groups.map((group) => {
    if (group.id !== groupId) return group
    const next = { ...group }
    if (typeof edit.included === "boolean") next.included = edit.included
    if (edit.priority === null) {
      next.priority = group.priority_auto
      next.priority_overridden = false
    } else if (edit.priority) {
      next.priority = edit.priority
      next.priority_overridden = true
    }
    return next
  })
  const included = groups.filter((group) => group.included)
  return {
    ...overview,
    groups,
    kpis: {
      ...overview.kpis,
      included_groups: included.length,
      included_keywords: included.reduce((sum, group) => sum + group.count, 0),
    },
  }
}

function ProfileLink({ customerId }: { customerId: string }) {
  return (
    <Button asChild variant="outline" size="sm">
      <Link href={customerHref("profiel", customerId)}>
        <UserRound aria-hidden="true" />
        Naar klantprofiel
      </Link>
    </Button>
  )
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

/** Geblokkeerd zonder resultaat: uitleg, en bij geen bronnen de weg naar profiel of gap. */
function BlockedCard({ reason, customerId }: { reason: ResearchBlocked; customerId: string }) {
  const { title, text } = BLOCKED_TEXTS[reason]
  return (
    <section
      aria-labelledby="onderzoek-geblokkeerd"
      className="flex flex-col items-center gap-3 rounded-xl border border-dashed bg-card px-6 py-10 text-center"
    >
      <span className="flex size-10 items-center justify-center rounded-full bg-muted">
        <Telescope className="size-5 text-muted-foreground" aria-hidden="true" />
      </span>
      <h2 id="onderzoek-geblokkeerd" className="text-base font-semibold">
        {title}
      </h2>
      <p className="max-w-xl text-[13px] text-muted-foreground">{text}</p>
      {reason === "no_sources" && (
        <div className="mt-1 flex flex-wrap justify-center gap-2">
          <ProfileLink customerId={customerId} />
          <ContentGapLink customerId={customerId} />
        </div>
      )}
    </section>
  )
}

/** Nog geen resultaat: uitleg en de knop om het eerste onderzoek te starten. */
function StartCard({
  overview,
  customerName,
  busy,
  onStart,
}: {
  overview: KeywordResearchOverview
  customerName: string
  busy: boolean
  onStart: () => void
}) {
  return (
    <section
      aria-labelledby="onderzoek-starten"
      className="flex flex-col items-center gap-3 rounded-xl border border-dashed bg-card px-6 py-10 text-center"
    >
      <span className="flex size-10 items-center justify-center rounded-full bg-muted">
        <Telescope className="size-5 text-muted-foreground" aria-hidden="true" />
      </span>
      <h2 id="onderzoek-starten" className="text-base font-semibold">
        Nog geen zoekwoordonderzoek
      </h2>
      <p className="max-w-xl text-[13px] text-muted-foreground">
        Verzamel de zoekwoorden uit Content gap, Zoekwoordkansen en Search Console, aangevuld met ideeën uit Ahrefs
        voor de diensten van {customerName}. Claude deelt ze in groepen op onderwerp en zoekintentie in; per groep
        komen er een prioriteit en een voorstel voor de landingspagina.
      </p>
      <Button onClick={onStart} disabled={busy} className="mt-1 font-semibold">
        {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Play aria-hidden="true" />}
        {overview.status === "failed" ? "Opnieuw starten" : "Onderzoek starten"}
      </Button>
      <p className="text-xs text-muted-foreground">
        Kost maximaal {formatInt(overview.max_units)} Ahrefs-units en één Claude-aanroep.
      </p>
    </section>
  )
}

/** Bevestiging voor "Opnieuw draaien": de handmatige keuzes verdwijnen. */
function RestartDialog({
  open,
  overview,
  onOpenChange,
  onConfirm,
}: {
  open: boolean
  overview: KeywordResearchOverview | null
  onOpenChange: (open: boolean) => void
  onConfirm: () => void
}) {
  const edited = overview ? hasManualEdits(overview) : false
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Onderzoek opnieuw draaien?</DialogTitle>
          <DialogDescription>
            Het onderzoek wordt opnieuw opgebouwd uit de bronnen en opnieuw gegroepeerd. Je handmatige keuzes (vinkjes,
            prioriteiten en verplaatste zoekwoorden) verdwijnen daarbij.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-1.5 text-[13px]">
          {edited && (
            <p className="font-medium text-amber-700 dark:text-amber-300">
              Je hebt in dit onderzoek handmatige keuzes gemaakt; die gaan verloren.
            </p>
          )}
          {overview && (
            <p className="text-muted-foreground">
              Kost maximaal {formatInt(overview.max_units)} Ahrefs-units en één Claude-aanroep.
            </p>
          )}
        </div>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            Annuleren
          </Button>
          <Button type="button" onClick={onConfirm}>
            <RefreshCw aria-hidden="true" />
            Opnieuw draaien
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** Kaart die nog niet gebouwd is: de inhoud uit het ontwerp ter illustratie, met 'Binnenkort'. */
function SoonCard({
  id,
  title,
  description,
  children,
}: {
  id: string
  title: string
  description: string
  children: React.ReactNode
}) {
  return (
    <ResultCard id={id} title={title} description={description} aside={<Pill>Binnenkort</Pill>}>
      <div className="rounded-lg border border-dashed px-4 py-4 text-[13px] text-muted-foreground">{children}</div>
    </ResultCard>
  )
}

/** Stand van de klantversie in één regel (pill + toelichting). */
function clientVersionState(version: ClientVersion | null): { pill: React.ReactNode; text: string } {
  if (!version) return { pill: <Pill>Laden…</Pill>, text: "" }
  const sharedOn = formatShortDate(version.shared_at)
  switch (version.status) {
    case "idle":
      return { pill: <Pill>Nog niet gemaakt</Pill>, text: "Er is nog geen klantversie." }
    case "writing":
      return { pill: <Pill tone="blue">Teksten worden geschreven</Pill>, text: "Claude schrijft de teksten…" }
    case "failed":
      return { pill: <Pill tone="red">Mislukt</Pill>, text: version.error || "Het maken van de klantversie is mislukt." }
    case "ready":
      return version.shared_at
        ? {
            pill: <Pill tone="green">{sharedOn ? `Gedeeld op ${sharedOn}` : "Gedeeld"}</Pill>,
            text: "De klant kan de klantversie via de link bekijken en als PDF downloaden.",
          }
        : { pill: <Pill>Concept – nog niet gedeeld</Pill>, text: "Pas de teksten aan en deel daarna de link." }
  }
}

/** Kaart "Klantversie": de stand van de klantversie en de weg ernaartoe. */
function ClientVersionCard({
  customerId,
  version,
  error,
}: {
  customerId: string
  version: ClientVersion | null
  error: string | null
}) {
  const state = clientVersionState(version)
  const createdAt = formatShortDate(version?.created_at)
  return (
    <ResultCard id="klantversie" title="Klantversie" description="Zo krijgt de klant het onderzoek te zien.">
      {error && !version ? (
        <p className="text-[13px] text-muted-foreground">De stand van de klantversie kon niet worden opgehaald.</p>
      ) : (
        <div className="space-y-2 text-[13px]">
          <p className="flex flex-wrap items-center gap-2">{state.pill}</p>
          {state.text && <p className="text-muted-foreground">{state.text}</p>}
          {version && version.status !== "idle" && createdAt && (
            <p className="text-xs text-muted-foreground">Gemaakt op {createdAt}</p>
          )}
          {version?.outdated && version.status !== "idle" && (
            <p className="text-xs font-medium text-amber-700 dark:text-amber-300">
              Het onderzoek is gewijzigd sinds deze klantversie; maak hem opnieuw om bij te werken.
            </p>
          )}
        </div>
      )}
      <div>
        <Button asChild variant="outline" size="sm">
          <Link href={clientVersionHref(customerId)}>
            <FileText aria-hidden="true" />
            Klantversie openen
          </Link>
        </Button>
      </div>
    </ResultCard>
  )
}

/**
 * Zoekwoorden › Zoekwoordonderzoek van één klant (Figma 49 · Zoekwoorden – Zoekwoordonderzoek).
 *
 * - Bij het openen wordt de stand opgehaald; zonder gegevens is de status `idle`.
 * - Zolang er een run loopt wordt het elke 3 seconden ververst; een eerder resultaat blijft
 *   dan zichtbaar (alleen-lezen) met een balk "Wordt bijgewerkt…".
 * - Vinkjes en prioriteit worden meteen getoond en daarna opgeslagen; verplaatsen toont een
 *   spinner. Wijzigingen gaan één voor één naar de server; het laatste antwoord vervangt de staat.
 * - "Opnieuw draaien" vraagt eerst om bevestiging, omdat een nieuwe run de keuzes wist.
 */
export function OnderzoekView({ customerId, customerName, domain }: OnderzoekViewProps) {
  const [overview, setOverview] = useState<KeywordResearchOverview | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [actionInfo, setActionInfo] = useState<string | null>(null)
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [saving, setSaving] = useState(false)
  const [movingKeys, setMovingKeys] = useState<ReadonlySet<string>>(new Set())
  // Wijzigingen gaan in volgorde naar de server; pas als de rij leeg is telt het antwoord.
  const queueRef = useRef<Promise<void>>(Promise.resolve())
  const pendingRef = useRef(0)
  const [clientVersion, setClientVersion] = useState<ClientVersion | null>(null)
  const [clientVersionError, setClientVersionError] = useState<string | null>(null)

  useEffect(() => {
    let ignore = false
    fetchClientVersion(customerId)
      .then((next) => {
        if (!ignore) setClientVersion(next)
      })
      .catch((err: unknown) => {
        if (!ignore) setClientVersionError(errorMessage(err))
      })
    return () => {
      ignore = true
    }
  }, [customerId])

  useEffect(() => {
    let ignore = false
    fetchResearch(customerId)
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

  const active = overview !== null && isResearchActive(overview.status)

  // Is de lopende run klaar, dan is de melding "er loopt al een run" achterhaald.
  const [wasActive, setWasActive] = useState(active)
  if (active !== wasActive) {
    setWasActive(active)
    if (!active) setActionInfo(null)
  }

  const { failing } = usePolling(
    async () => {
      setOverview(await fetchResearch(customerId))
    },
    active,
    POLL_INTERVAL_MS
  )

  async function reload() {
    const latest = await fetchResearch(customerId).catch(() => null)
    if (latest) setOverview(latest)
  }

  async function start() {
    setConfirmOpen(false)
    setBusy(true)
    setActionError(null)
    setActionInfo(null)
    try {
      setOverview(await startResearch(customerId))
    } catch (err) {
      // 409 = er loopt al een run: de actuele stand tonen (de polling neemt het over).
      if (err instanceof ResearchError && err.status === 409) {
        setActionInfo("Er loopt al een run; de voortgang hieronder wordt vanzelf bijgewerkt.")
      } else {
        setActionError(errorMessage(err))
      }
      await reload()
    } finally {
      setBusy(false)
    }
  }

  /** Zet een wijziging in de rij; het antwoord van de laatste vervangt de staat. */
  function queueEdit(patch: ResearchEditsPatch) {
    pendingRef.current += 1
    setSaving(true)
    setActionError(null)
    queueRef.current = queueRef.current.then(async () => {
      let next: KeywordResearchOverview | null = null
      try {
        next = await saveResearchEdits(customerId, patch)
      } catch (err) {
        setActionError(`Opslaan is mislukt: ${errorMessage(err)}`)
      }
      pendingRef.current -= 1
      if (pendingRef.current > 0) return
      // Mislukte de laatste, dan de echte stand ophalen (de directe weergave klopt dan niet).
      if (next) setOverview(next)
      else await reload()
      setMovingKeys(new Set())
      setSaving(false)
    })
  }

  function changeGroup(group: ResearchGroup, edit: ResearchGroupEdit) {
    setOverview((current) => (current ? applyGroupEdit(current, group.id, edit) : current))
    queueEdit({ groups: { [group.id]: edit } })
  }

  function moveKeyword(keyword: ResearchKeyword, target: string | null) {
    setMovingKeys((current) => new Set(current).add(keyword.key))
    queueEdit({ moves: { [keyword.key]: target } })
  }

  const hasResult = overview?.has_result ?? false
  const blocked = overview?.blocked ?? null
  const statusLine = overview ? STATUS_LINES[overview.status] : undefined
  const completedAt = formatShortDate(overview?.completed_at)
  const startDisabled = !overview || active || busy || blocked !== null || saving
  const editable = hasResult && !active && !busy
  const groups = overview?.groups ?? []

  // Met een resultaat eerst bevestigen (de keuzes verdwijnen); anders meteen starten.
  const requestStart = () => {
    if (hasResult) setConfirmOpen(true)
    else void start()
  }

  const restartButton = (label: string) => (
    <Button size="sm" onClick={requestStart} disabled={startDisabled}>
      {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <RefreshCw aria-hidden="true" />}
      {label}
    </Button>
  )

  const showNotices =
    overview !== null &&
    (actionError ||
      actionInfo ||
      failing ||
      (hasResult && blocked) ||
      overview.status === "failed" ||
      (hasResult && overview.stale && !active) ||
      (!overview.gsc_available && blocked !== "no_sources") ||
      (!overview.has_profile_services && blocked === null) ||
      overview.warnings.length > 0 ||
      (active && hasResult))

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 max-w-3xl space-y-1">
          <p className="text-[13px] text-muted-foreground">
            Zoekwoorden <span aria-hidden="true">/</span> {customerName}
          </p>
          <h1 className="text-2xl font-bold tracking-tight break-words sm:text-[28px]">Zoekwoordonderzoek</h1>
          <p className="text-[13px] text-muted-foreground">
            Zoekwoorden uit Content gap, Zoekwoordkansen en Search Console, automatisch gegroepeerd op onderwerp en
            zoekintentie. Kies welke groepen naar de klant gaan; vaktermen worden in de klantversie vertaald naar
            begrijpelijke taal.
          </p>
          <p className="text-xs text-muted-foreground">
            <span className="break-all">{overview?.customer_domain || domain}</span>
            {hasResult && completedAt && (
              <>
                {` · Bijgewerkt op ${completedAt}`}
                {` · ${formatInt(overview?.units)} Ahrefs-units`}
              </>
            )}
            {hasResult && overview && overview.sources_used.length > 0 && (
              <>{` · Bronnen: ${overview.sources_used.map((source) => RESEARCH_SOURCE_LABELS[source]).join(", ")}`}</>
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
                    ? `Draait het onderzoek opnieuw (maximaal ${formatInt(overview.max_units)} Ahrefs-units).`
                    : undefined
              }
            >
              <Button variant="outline" onClick={requestStart} disabled={startDisabled}>
                {active || busy ? (
                  <Loader2 className="animate-spin" aria-hidden="true" />
                ) : (
                  <RefreshCw aria-hidden="true" />
                )}
                Opnieuw draaien
              </Button>
            </span>
          )}
          <ExportMenu customerId={customerId} overview={overview} />
          <Button asChild className="font-semibold">
            <Link href={clientVersionHref(customerId)}>
              <Send aria-hidden="true" />
              Versturen naar klant
            </Link>
          </Button>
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
          Het zoekwoordonderzoek kon niet worden opgehaald: {loadError}
        </Notice>
      ) : !overview ? (
        <OnderzoekSkeleton />
      ) : (
        <>
          {showNotices && (
            <div className="space-y-2">
              {actionError && <Notice tone="red">{actionError}</Notice>}
              {actionInfo && <Notice tone="neutral">{actionInfo}</Notice>}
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
                  action={hasResult ? restartButton("Opnieuw draaien") : undefined}
                >
                  {hasResult ? "De laatste run is mislukt: " : "Het onderzoek is mislukt: "}
                  {overview.error || "onbekende fout."}
                  {hasResult && completedAt && (
                    <span className="mt-0.5 block text-xs">De groepen hieronder zijn van {completedAt}.</span>
                  )}
                </Notice>
              )}
              {hasResult && overview.stale && !active && (
                <Notice tone="amber" action={restartButton("Opnieuw draaien")}>
                  De content gap of de zoekwoordkansen zijn vernieuwd sinds dit onderzoek. Draai het opnieuw om de
                  nieuwe zoekwoorden mee te nemen; je handmatige keuzes verdwijnen dan.
                </Notice>
              )}
              {!overview.gsc_available && blocked !== "no_sources" && (
                <Notice tone="neutral">
                  {customerName} staat niet in Search Console (of de koppeling ontbreekt). Het onderzoek werkt zonder,
                  maar de zoektermen waarop de site nu al gevonden wordt, ontbreken dan.
                </Notice>
              )}
              {!overview.has_profile_services && blocked === null && (
                <Notice tone="neutral" action={<ProfileLink customerId={customerId} />}>
                  Het klantprofiel heeft nog geen diensten. Zonder diensten komen er geen zoekwoordideeën per dienst
                  uit Ahrefs en is de prioriteit minder scherp.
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
                  <span className="mt-0.5 block text-xs text-muted-foreground">
                    Tot de run klaar is, kun je de groepen hieronder niet aanpassen.
                  </span>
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
              <OnderzoekSkeleton label={statusLine ?? "Zoekwoordonderzoek draaien"} />
            </div>
          ) : !hasResult && blocked ? (
            <BlockedCard reason={blocked} customerId={customerId} />
          ) : !hasResult ? (
            <StartCard overview={overview} customerName={customerName} busy={busy} onStart={requestStart} />
          ) : (
            <>
              <OnderzoekKpis overview={overview} />

              <ResultCard
                id="zoekwoordgroepen"
                title="Zoekwoordgroepen"
                description="Vink aan wat in het onderzoek komt. Klik op een groep om de zoekwoorden te bekijken of te verplaatsen."
                aside={
                  saving ? (
                    <span role="status" className="flex items-center gap-1.5 text-xs text-muted-foreground">
                      <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
                      Opslaan…
                    </span>
                  ) : undefined
                }
              >
                {groups.length === 0 ? (
                  <div className="flex flex-col items-center gap-2 rounded-lg border border-dashed px-4 py-8 text-center">
                    <SearchX className="size-5 text-muted-foreground" aria-hidden="true" />
                    <p className="text-sm font-medium">Geen zoekwoorden gevonden</p>
                    <p className="max-w-xl text-[13px] text-muted-foreground">
                      De bronnen leverden geen bruikbare zoekwoorden op. Vul de diensten in het klantprofiel aan of
                      haal de content gap op, en draai het onderzoek opnieuw.
                    </p>
                  </div>
                ) : (
                  <GroepenTable
                    groups={groups}
                    customerId={customerId}
                    editable={editable}
                    movingKeys={movingKeys}
                    onIncludedChange={(group, included) => changeGroup(group, { included })}
                    onPriorityChange={(group, priority: ResearchPriority | null) => changeGroup(group, { priority })}
                    onMove={moveKeyword}
                  />
                )}
              </ResultCard>

              <div className="grid items-start gap-6 lg:grid-cols-2">
                <ClientVersionCard customerId={customerId} version={clientVersion} error={clientVersionError} />
                <SoonCard id="status" title="Status" description="Versturen naar de klant en akkoord per groep.">
                  <p className="flex flex-wrap items-center gap-2">
                    {clientVersion?.status === "ready" && clientVersion.shared_at ? (
                      <>
                        <Pill tone="green">Gedeeld</Pill>
                        op {formatShortDate(clientVersion.shared_at) ?? "onbekende datum"}
                      </>
                    ) : (
                      <>
                        <Pill>Concept</Pill>
                        nog niet gedeeld
                      </>
                    )}
                  </p>
                  <div className="mt-3 rounded-md bg-muted px-3 py-2.5">
                    <p className="text-xs font-semibold text-foreground/70">Akkoord per groep</p>
                    <p className="mt-0.5">
                      De klant geeft per groep akkoord of plaatst een opmerking. Goedgekeurde groepen gaan automatisch
                      naar Zoekwoordkansen en de Contentkalender.
                    </p>
                  </div>
                </SoonCard>
              </div>
            </>
          )}
        </>
      )}

      <RestartDialog
        open={confirmOpen}
        overview={overview}
        onOpenChange={setConfirmOpen}
        onConfirm={() => void start()}
      />
    </div>
  )
}
