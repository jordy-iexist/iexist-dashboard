"use client"

import { RefreshCw } from "lucide-react"
import { useRouter } from "next/navigation"
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react"

import { Button } from "@/components/ui/button"
import { ProfielHeader, type Crumb } from "@/components/klanten/profiel/ProfielPagina"
import { ChangesNavProvider } from "@/components/livegang/ChangesWorkspace"
import { PhaseBar, PhaseBarSkeleton } from "@/components/livegang/scan/PhaseBar"
import { ScanSettingsDialog } from "@/components/livegang/scan/ScanSettingsDialog"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import {
  ACTIVE_STATUSES,
  apiFetch,
  fetchScanOverview,
  type LaunchScan,
  type ScanOverview,
  type ScanStatus,
} from "@/lib/launch-checklist"
import { customerHref } from "@/lib/active-customer"
import { SEO_GEO_BASE_URL, seoGeoSlugForPhase, type SeoGeoPhase, type SeoGeoSlug } from "@/lib/seo-geo-sections"
import { changesHref, fetchPages, type PagesResponse } from "@/lib/site-changes"

/** Nieuwste scan van één fase, voor de stand in de fasebalk. */
export type PhaseScanInfo = {
  /** Status van de nieuwste scan (geannuleerde tellen niet mee); null = nog geen scan. */
  status: ScanStatus | null
  /** De nieuwste scan loopt nog (of, bij fase 3, de AI-analyse erop). */
  running: boolean
  /** `completed_at` van de laatst voltooide scan; null = nog nooit voltooid. */
  completedAt: string | null
}

function phaseScanInfo(scans: LaunchScan[], lastDone: LaunchScan | undefined): PhaseScanInfo {
  const newest = scans.find((s) => s.status !== "canceled")
  return {
    status: newest?.status ?? null,
    running: !!newest && ACTIVE_STATUSES.includes(newest.status),
    completedAt: lastDone?.completed_at ?? null,
  }
}

async function fetchPhaseState(customerId: string) {
  const query = `customer_website_id=${encodeURIComponent(customerId)}&limit=20`
  const [p1, p2, p3, p4] = await Promise.all([
    apiFetch<{ items: LaunchScan[] }>(`/scans?${query}&phase=1`),
    apiFetch<{ items: LaunchScan[] }>(`/scans?${query}&phase=2`),
    apiFetch<{ items: LaunchScan[] }>(`/scans?${query}&phase=3`),
    apiFetch<{ items: LaunchScan[] }>(`/scans?${query}&phase=4`),
  ])
  const phase1 = p1.items.filter((s) => (s.phase ?? 1) === 1)
  const phase2 = p2.items.filter((s) => s.phase === 2)
  const phase3 = p3.items.filter((s) => s.phase === 3)
  const phase4 = p4.items.filter((s) => s.phase === 4)
  // Lijsten zijn gesorteerd op created_at desc: find() geeft de nieuwste.
  const latest1 = phase1.find((s) => s.status === "completed")
  const latest2 = phase2.find((s) => s.status === "completed")
  // Tijdens een AI-analyse staat de (al voltooide) scan tijdelijk op 'analyzing'.
  const latest3 = phase3.find((s) => s.status === "completed" || s.status === "analyzing")
  // Verouderd: de fase is gebaseerd op een oudere nulmeting dan de nieuwste (ook lopende)
  // nulmeting. Mislukte of geannuleerde nulmetingen tellen niet mee.
  const newest1 = phase1.find((s) => s.status !== "failed" && s.status !== "canceled")
  const isOutdated = (scan: LaunchScan | undefined) =>
    !!scan && !!newest1 && scan.source_scan_id !== newest1.id
  return {
    scans: {
      1: phaseScanInfo(phase1, latest1),
      2: phaseScanInfo(phase2, latest2),
      3: phaseScanInfo(phase3, latest3),
      4: phaseScanInfo(phase4, phase4.find((s) => s.status === "completed")),
    } as Record<SeoGeoPhase, PhaseScanInfo>,
    done: {
      1: !!latest1,
      2: !!latest2,
      3: !!latest3,
      // Fase 4 is terugkerend: afgerond zodra er een voltooide kwartaalscan is.
      4: phase4.some((s) => s.status === "completed"),
    } as Record<number, boolean>,
    outdated: {
      2: isOutdated(latest2),
      3: isOutdated(latest3),
    } as Record<number, boolean>,
    hasGeoScans: phase2.length > 0,
    hasContentScans: phase3.length > 0,
    hasQuarterlyScans: phase4.length > 0,
  }
}

type PhaseState = Awaited<ReturnType<typeof fetchPhaseState>>

/** Waarom fase 2 t/m 4 nog dicht zit: de melding op de pagina van die fase. */
const LOCK_REASONS: Record<Exclude<SeoGeoPhase, 1>, string> = {
  2: "Voer eerst een voltooide nulmeting (fase 1) uit.",
  3: "Voer eerst een voltooide GEO/SEO-scan (fase 2) uit.",
  4: "Voer eerst een voltooide content-scan (fase 3) uit.",
}

/** Vergrendeltekst als de vorige fase nog niet is afgerond, anders undefined. */
export function phaseLockReason(phase: SeoGeoPhase, done: Record<number, boolean>): string | undefined {
  return phase === 1 || done[phase - 1] ? undefined : LOCK_REASONS[phase]
}

/** Verste fase die al gestart is: daar opent de scan zonder gekozen onderdeel. */
function furthestStartedPhase(state: PhaseState): SeoGeoPhase {
  return state.done[3] && state.hasQuarterlyScans
    ? 4
    : state.done[2] && state.hasContentScans
      ? 3
      : state.done[1] && state.hasGeoScans
        ? 2
        : 1
}

type ScanPhases = {
  customerId: string
  done: Record<number, boolean>
  /** Afgeronde fases (2 en 3) die op een oudere nulmeting dan de nieuwste zijn gebaseerd. */
  outdated: Record<number, boolean>
  /** Subpagina van de verste gestarte fase. */
  furthest: SeoGeoSlug
  /** Nieuwste scan per fase (status, loopt hij, laatst voltooid). */
  scans: Record<SeoGeoPhase, PhaseScanInfo>
  /**
   * Fasestatus opnieuw ophalen (na een scan, of als een fase iets wijzigt). Met `counts` (bijv. na een
   * afgevinkt checklistpunt) verversen de aantallen in de fasebalk meteen, ook als de fasestatus gelijk bleef.
   */
  refreshPhases: (counts?: boolean) => void
}

const ScanPhasesContext = createContext<ScanPhases | null>(null)

/** Fasestatus van de klant voor de subpagina's van de scan (alleen binnen `LaunchScanWorkspace`). */
export function useScanPhases(): ScanPhases {
  const value = useContext(ScanPhasesContext)
  if (!value) throw new Error("useScanPhases werkt alleen binnen LaunchScanWorkspace")
  return value
}

/**
 * Kop van een subpagina die de standaardkop van de scan vervangt (bijv. de pagina van één URL in fase 3).
 * Het kruimelpad begint altijd met Klanten / klant / SEO/GEO-scan; `crumbs` komt daarachter.
 */
export type ScanHeaderOverride = {
  crumbs: Crumb[]
  title: React.ReactNode
  subtitle: React.ReactNode
  actions: React.ReactNode
}

const ScanHeaderContext = createContext<((override: ScanHeaderOverride | null) => void) | null>(null)

/**
 * Vervangt zolang de aanroepende pagina open is de kop van de scan. Geef een met `useMemo` vaste waarde mee;
 * null = de standaardkop. Bij het verlaten van de pagina komt de standaardkop terug.
 */
export function useScanHeader(override: ScanHeaderOverride | null) {
  const setOverride = useContext(ScanHeaderContext)
  useEffect(() => {
    if (!setOverride) return
    setOverride(override)
    return () => setOverride(null)
  }, [setOverride, override])
}

/** Aantallen in de fasebalk ververst hooguit zo vaak, tenzij de fasestatus echt veranderd is. */
const OVERVIEW_MIN_INTERVAL_MS = 30_000

/**
 * Aantallen voor de fasebalk ("31 van 60 punten", Monitor, Aanpassingen). Los van de fasestatus en
 * nooit blokkerend: zolang ze laden of als ophalen mislukt, toont de balk de stand zonder aantallen.
 * - Aanpassingen (`fetchPages`, duur): één keer per bezoek en opnieuw bij een andere klant.
 * - Overzicht (`fetchScanOverview`): bij het openen, en daarna via `refresh` na een ververste fasestatus;
 *   direct als die veranderd is, anders hooguit eens per 30 s (met één nagekomen verversing).
 */
function useScanCounts(customerId: string) {
  // Bewaard met de klant erbij, zodat er na wisselen nooit aantallen van de vorige klant staan.
  const [overview, setOverview] = useState<{ customerId: string; value: ScanOverview | null } | null>(null)
  const [changes, setChanges] = useState<{ customerId: string; totals: PagesResponse["totals"] | null } | null>(
    null
  )
  const lastOverviewAt = useRef(0)
  const overviewRequest = useRef(0)
  const trailingTimer = useRef<ReturnType<typeof setTimeout> | null>(null)

  const loadOverview = useCallback(() => {
    if (trailingTimer.current) {
      clearTimeout(trailingTimer.current)
      trailingTimer.current = null
    }
    lastOverviewAt.current = Date.now()
    const request = ++overviewRequest.current
    // fetchScanOverview geeft bij een fout null: dan gewoon geen aantallen.
    void fetchScanOverview(customerId).then((value) => {
      if (request === overviewRequest.current) setOverview({ customerId, value })
    })
  }, [customerId])

  useEffect(() => {
    loadOverview()
    const requests = overviewRequest
    const timer = trailingTimer
    return () => {
      requests.current++
      if (timer.current) clearTimeout(timer.current)
      timer.current = null
    }
  }, [loadOverview])

  useEffect(() => {
    let cancelled = false
    fetchPages(customerId)
      .then((response) => {
        if (!cancelled) setChanges({ customerId, totals: response.totals })
      })
      .catch(() => {
        if (!cancelled) setChanges({ customerId, totals: null })
      })
    return () => {
      cancelled = true
    }
  }, [customerId])

  /** Na een ververste fasestatus; `changed` = de fasestatus is anders dan de vorige keer. */
  const refresh = useCallback(
    (changed: boolean) => {
      const wait = OVERVIEW_MIN_INTERVAL_MS - (Date.now() - lastOverviewAt.current)
      if (changed || wait <= 0) loadOverview()
      else if (!trailingTimer.current) trailingTimer.current = setTimeout(loadOverview, wait)
    },
    [loadOverview]
  )

  return {
    overview: overview?.customerId === customerId ? overview.value : null,
    changeTotals: changes?.customerId === customerId ? changes.totals : null,
    refresh,
  }
}

/**
 * Schil om de subpagina's van de SEO/GEO-scan van een klant (layout): de kop, de fasebalk en de fasestatus.
 * Wisselen tussen de onderdelen gaat via de fasebalk (het menu heeft alleen het item SEO/GEO-scan).
 * De subpagina verschijnt pas als de fasestatus de eerste keer is geladen.
 */
export function LaunchScanWorkspace({
  customerId,
  customerName,
  header: defaultHeader,
  children,
}: {
  customerId: string
  /** Naam van de klant, voor het kruimelpad van een vervangende kop (`useScanHeader`). */
  customerName: string
  /** Kop van de pagina (een eigen `<header>`: kruimelpad, titel, domein en de knop Instellingen). */
  header: React.ReactNode
  children: React.ReactNode
}) {
  const router = useRouter()
  const [headerOverride, setHeaderOverride] = useState<ScanHeaderOverride | null>(null)
  // Vervangende kop van een subpagina; het venster Instellingen blijft (zonder knop) bereikbaar via openScanSettings().
  const header = headerOverride ? (
    <>
      <ProfielHeader
        crumbs={[
          { label: "Klanten", href: "/dashboard/klanten" },
          { label: customerName, href: customerHref("home", customerId) },
          { label: "SEO/GEO-scan", href: `${SEO_GEO_BASE_URL}/${encodeURIComponent(customerId)}` },
          ...headerOverride.crumbs,
        ]}
        title={headerOverride.title}
        subtitle={headerOverride.subtitle}
        actions={headerOverride.actions}
      />
      <ScanSettingsDialog customerId={customerId} hideTrigger />
    </>
  ) : (
    defaultHeader
  )
  const [phaseState, setPhaseState] = useState<PhaseState | null>(null)
  // Eerste keer laden mislukt: geen fase tonen (die zou ten onrechte "vergrendeld" lijken).
  const [loadError, setLoadError] = useState<string | null>(null)
  // Verversen na de eerste keer laden mislukt: de vorige fasestatus blijft staan.
  const [refreshError, setRefreshError] = useState(false)
  // Ophogen = de fasestatus opnieuw laden (knop "Opnieuw proberen").
  const [loadAttempt, setLoadAttempt] = useState(0)
  const counts = useScanCounts(customerId)
  const refreshCounts = counts.refresh
  // Vorige fasestatus als tekst: zo is te zien of een verversing echt iets veranderde.
  const phaseSignature = useRef<string | null>(null)

  // Na elke ververste fasestatus (niet de eerste keer laden) mogen de aantallen mee verversen.
  useEffect(() => {
    if (!phaseState) return
    const signature = JSON.stringify(phaseState)
    const previous = phaseSignature.current
    phaseSignature.current = signature
    if (previous !== null) refreshCounts(previous !== signature)
  }, [phaseState, refreshCounts])

  useEffect(() => {
    let cancelled = false
    fetchPhaseState(customerId)
      .then((state) => {
        if (cancelled) return
        setPhaseState(state)
        setLoadError(null)
        setRefreshError(false)
      })
      .catch((err: Error) => {
        if (!cancelled) setLoadError(err.message || "Onbekende fout")
      })
    return () => {
      cancelled = true
    }
  }, [customerId, loadAttempt])

  const refreshPhases = useCallback(
    (counts?: boolean) => {
      // De aantallen hangen niet aan de fasestatus: na een afgevinkt punt meteen opnieuw ophalen.
      if (counts) refreshCounts(true)
      fetchPhaseState(customerId)
        .then((state) => {
          setPhaseState(state)
          setRefreshError(false)
        })
        .catch(() => setRefreshError(true))
    },
    [customerId, refreshCounts]
  )

  // "Bekijk in Aanpassingen"-links: naar Aanpassingen, eventueel direct op één pagina.
  const openChanges = useCallback(
    (url: string | null) => router.push(changesHref(customerId, url)),
    [router, customerId]
  )

  const done = useMemo(() => phaseState?.done ?? {}, [phaseState])
  const outdated = useMemo(() => phaseState?.outdated ?? {}, [phaseState])
  const scans = phaseState?.scans ?? null
  const furthest = phaseState ? seoGeoSlugForPhase(furthestStartedPhase(phaseState)) : null

  const context = useMemo<ScanPhases | null>(
    () => (furthest && scans ? { customerId, done, outdated, furthest, scans, refreshPhases } : null),
    [customerId, done, outdated, furthest, scans, refreshPhases]
  )

  function retryLoad() {
    setLoadError(null)
    setLoadAttempt((n) => n + 1)
  }

  if (phaseState === null && loadError) {
    return (
      <div className="space-y-6">
        {header}
        <Notice
          tone="red"
          action={
            <Button size="sm" variant="outline" onClick={retryLoad}>
              <RefreshCw aria-hidden="true" /> Opnieuw proberen
            </Button>
          }
        >
          De fases van deze klant konden niet worden geladen, dus we weten niet welke fase klaar is. ({loadError})
        </Notice>
      </div>
    )
  }

  return (
    <div className="space-y-6">
      {header}
      <div className="space-y-2">
        {phaseState ? (
          <PhaseBar
            customerId={customerId}
            done={done}
            outdated={outdated}
            scans={phaseState.scans}
            overview={counts.overview}
            changeTotals={counts.changeTotals}
          />
        ) : (
          <PhaseBarSkeleton />
        )}
        {refreshError && (
          <p className="text-xs text-amber-800 dark:text-amber-300">
            De fasestatus kon niet worden ververst; of een fase open of verouderd is, kan achterlopen.
          </p>
        )}
      </div>
      {context && (
        <ScanPhasesContext.Provider value={context}>
          <ScanHeaderContext.Provider value={setHeaderOverride}>
            <ChangesNavProvider customerId={customerId} onOpen={openChanges}>
              {children}
            </ChangesNavProvider>
          </ScanHeaderContext.Provider>
        </ScanPhasesContext.Provider>
      )}
    </div>
  )
}
