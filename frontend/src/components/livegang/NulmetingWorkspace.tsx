"use client"

import { useSearchParams } from "next/navigation"
import { useCallback, useEffect, useState } from "react"

import { AiChecksTab } from "@/components/livegang/AiChecksTab"
import { isAiReviewActive } from "@/components/livegang/AiReviewStatus"
import { isBrowserCheckActive } from "@/components/livegang/BrowserCheckStatus"
import { OverviewTab } from "@/components/livegang/OverviewTab"
import { ScanChangesTab } from "@/components/livegang/ScanChangesTab"
import {
  LEGACY_PHASE1_TABS,
  PHASE1_TABS,
  type IssueFacets,
  type IssuesFocus,
  type PagesView,
  type Phase1TabKey,
} from "@/components/livegang/scan/contracts"
import { PagesTab } from "@/components/livegang/scan/PagesTab"
import { Phase1IssuesTab } from "@/components/livegang/scan/Phase1IssuesTab"
import { ScanRegel } from "@/components/livegang/scan/ScanRegel"
import { isActive, PanelTabs } from "@/components/livegang/shared"
import {
  apiFetch,
  ApiError,
  startAiReview,
  startBrowserCheck,
  type LaunchScan,
  type LaunchScanDetail,
  type LaunchScanIssueList,
} from "@/lib/launch-checklist"
import { customerHref } from "@/lib/active-customer"
import { usePolling } from "@/hooks/use-polling"
import { readUrlChoice, writeUrlParams } from "@/lib/url-state"

const TAB_KEYS = PHASE1_TABS.map((t) => t.key)
const PAGES_VIEWS: readonly PagesView[] = ["algemeen", "snelheid"]

/**
 * Tabblad (en weergave van Pagina's) uit het adres. Oude waarden van vóór het herontwerp worden omgezet
 * (`inventory`/`vitals` → Pagina's, `visibility` → Overzicht); `rewrite` zegt dat het adres moet worden bijgewerkt.
 */
function tabFromUrl(
  tabParam: string | null,
  viewParam: string | null
): { tab: Phase1TabKey; view: PagesView | undefined; rewrite: Record<string, string> | null } {
  const view = PAGES_VIEWS.includes(viewParam as PagesView) ? (viewParam as PagesView) : undefined
  if (tabParam && TAB_KEYS.includes(tabParam as Phase1TabKey)) {
    return { tab: tabParam as Phase1TabKey, view, rewrite: null }
  }
  if (tabParam && tabParam in LEGACY_PHASE1_TABS) {
    const tab = LEGACY_PHASE1_TABS[tabParam]
    if (tabParam === "vitals") return { tab, view: "snelheid", rewrite: { tab, weergave: "snelheid" } }
    return { tab, view, rewrite: { tab } }
  }
  return { tab: "overview", view, rewrite: null }
}

/** Hoofdregel uit `?hoofdregel=` (bijv. "T5", vanuit de checklist van fase 2), of null als die er niet (goed) staat. */
function groupFromUrl(value: string | null): string | null {
  const group = value?.trim().toUpperCase() ?? ""
  return /^[A-Z]{1,2}\d+$/.test(group) ? group : null
}

/** Fase 1 · Nulmeting & AI scan. */
export function NulmetingWorkspace({ customerId, onChange }: { customerId: string; onChange: () => void }) {
  const [scans, setScans] = useState<LaunchScan[] | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [scan, setScan] = useState<LaunchScanDetail | null>(null)
  // Tabblad uit het adres van de router: bij navigeren binnen de app staat window.location
  // tijdens de eerste render nog op het vorige adres.
  const searchParams = useSearchParams()
  const [fromUrl] = useState(() => tabFromUrl(searchParams.get("tab"), searchParams.get("weergave")))
  // `?hoofdregel=T5`: Actiepunten openen, gefilterd op die hoofdregel.
  const [urlGroup] = useState(() => groupFromUrl(searchParams.get("hoofdregel")))
  const [tab, setTabState] = useState<Phase1TabKey>(urlGroup ? "issues" : fromUrl.tab)
  // Weergave waarmee de tab Pagina's opent (uit `?weergave=`, of "snelheid" bij het oude `?tab=vitals`).
  const [pagesView, setPagesView] = useState<PagesView | undefined>(fromUrl.view)
  // Filter waarmee de tab Actiepunten opent na een sprong vanuit Overzicht of Pagina's.
  const [issuesFocus, setIssuesFocus] = useState<IssuesFocus | null>(() =>
    urlGroup ? { group: urlGroup, nonce: 1 } : null
  )

  // Oude `?tab=`-waarde omgezet: het adres één keer bijwerken. `?hoofdregel=` is na het toepassen
  // weg uit het adres (het filter staat dan in de tab zelf).
  useEffect(() => {
    if (urlGroup) writeUrlParams({ tab: "issues", hoofdregel: null })
    else if (fromUrl.rewrite) writeUrlParams(fromUrl.rewrite)
  }, [fromUrl, urlGroup])

  const setTab = (next: Phase1TabKey, view?: PagesView) => {
    if (next === "pages") {
      // Zonder opgegeven weergave: wat er in het adres staat (de tab Pagina's houdt die zelf bij).
      setPagesView(view ?? readUrlChoice<PagesView>("weergave", PAGES_VIEWS, "algemeen"))
    }
    setTabState(next)
    writeUrlParams(next === "pages" && view ? { tab: next, weergave: view } : { tab: next })
  }
  /** Tab gekozen in de tabbalk: Actiepunten opent dan zonder filter van een eerdere sprong. */
  const selectTab = (next: Phase1TabKey) => {
    if (next === "issues") setIssuesFocus(null)
    setTab(next)
  }
  /** Naar Actiepunten met een filter; een nieuwe `nonce` past het opnieuw toe, ook bij hetzelfde filter. */
  const openIssues = (focus: Omit<IssuesFocus, "nonce">) => {
    setIssuesFocus((current) => ({ ...focus, nonce: (current?.nonce ?? 0) + 1 }))
    setTab("issues")
  }

  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // Browsercontrole: startverzoek loopt, melding na het starten (bij de scan waar hij bij hoort) en een
  // teller die de actiepunten laat verversen zodra de controle klaar is.
  const [browserBusy, setBrowserBusy] = useState(false)
  const [browserNotice, setBrowserNotice] = useState<{ scanId: string; text: string } | null>(null)
  const [issuesRefresh, setIssuesRefresh] = useState(0)
  // AI-beoordeling: teller die de inventaris (labels per pagina) laat verversen zodra de beoordeling klaar is.
  const [inventoryRefresh, setInventoryRefresh] = useState(0)
  // Tellingen van de actiepunten (tabnaam en Overzicht), per scan; `data` null = ophalen mislukt.
  const [facets, setFacets] = useState<{ scanId: string; data: IssueFacets | null } | null>(null)
  // Ophogen na een wijziging in Actiepunten (status, Monday): de tellingen opnieuw ophalen.
  const [facetsRefresh, setFacetsRefresh] = useState(0)

  const loadScans = useCallback(async () => {
    const result = await apiFetch<{ items: LaunchScan[] }>(
      `/scans?customer_website_id=${encodeURIComponent(customerId)}&phase=1&limit=20`
    )
    // Client-side ook filteren: een oudere backend negeert ?phase=.
    const items = result.items.filter((s) => (s.phase ?? 1) === 1)
    setScans(items)
    onChange()
    return items
  }, [customerId, onChange])

  useEffect(() => {
    loadScans()
      .then((items) => setSelectedId((current) => current ?? items[0]?.id ?? null))
      .catch((err: Error) => setError(err.message))
  }, [loadScans])

  const loadScan = useCallback(async (id: string) => {
    const detail = await apiFetch<LaunchScanDetail>(`/scans/${id}`)
    setScan(detail)
    return detail
  }, [])

  // Detail laden bij het wisselen van scan.
  useEffect(() => {
    if (!selectedId) {
      setScan(null)
      return
    }
    loadScan(selectedId).catch((err: Error) => setError(err.message))
  }, [selectedId, loadScan])

  // Pollen zolang de geselecteerde scan loopt; daarna de scanlijst verversen.
  const { failing: pollingFailed } = usePolling(
    async () => {
      if (!selectedId) return
      const next = await loadScan(selectedId)
      if (!isActive(next.status)) await loadScans()
    },
    scan !== null && scan.id === selectedId && isActive(scan.status),
    3000
  )

  // Browsercontrole en AI-beoordeling na een voltooide nulmeting: samen rustiger verversen (de browsercontrole
  // duurt bij 500 pagina's ca. 50 minuten). usePolling slaat rondes over als het tabblad verborgen is en stopt
  // bij het verlaten van het scherm. We vergelijken met de stand van vóór de ronde: alleen bij de overgang van
  // lopend naar klaar verversen we één keer de actiepunten (en bij de AI-beoordeling ook de inventaris) en de
  // scanlijst (tellingen). Zo ververst een al lang klare beoordeling niet bij elke ronde van de andere.
  const followActive = isBrowserCheckActive(scan?.browser_check) || isAiReviewActive(scan?.ai_review)
  const { failing: followPollingFailed } = usePolling(
    async () => {
      if (!selectedId) return
      const browserWasActive = isBrowserCheckActive(scan?.browser_check)
      const aiReviewWasActive = isAiReviewActive(scan?.ai_review)
      const next = await loadScan(selectedId)
      const browserDone = browserWasActive && next.browser_check?.status === "completed"
      // Ook na "mislukt": de pagina's die wel beoordeeld zijn, kunnen actiepunten hebben opgeleverd.
      const aiReviewDone = aiReviewWasActive && !isAiReviewActive(next.ai_review)
      if (aiReviewDone) setInventoryRefresh((n) => n + 1)
      if (browserDone || aiReviewDone) {
        setIssuesRefresh((n) => n + 1)
        await loadScans()
      }
    },
    scan !== null && scan.id === selectedId && scan.status === "completed" && followActive,
    10_000
  )

  async function runBrowserCheck() {
    if (!scan) return
    const scanId = scan.id
    setBrowserBusy(true)
    setBrowserNotice(null)
    setError(null)
    try {
      const result = await startBrowserCheck(scanId)
      // Direct de nieuwe stand tonen; het verversen neemt het daarna over.
      setScan((current) => (current && current.id === scanId ? { ...current, browser_check: result.browser_check } : current))
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setBrowserNotice({ scanId, text: "De browsercontrole loopt al." })
        await loadScan(scanId).catch((loadErr: Error) => setError(loadErr.message))
      } else {
        setError((err as Error).message)
      }
    } finally {
      setBrowserBusy(false)
    }
  }

  /**
   * AI-beoordeling starten voor de in de Inventaris gekozen pagina's. Fouten gaan naar de Inventaris (daar staat
   * de knop); bij 409 halen we eerst de scan opnieuw op, zodat de lopende beoordeling zichtbaar wordt.
   */
  async function runAiReview(pageIds: string[]) {
    if (!scan) return
    const scanId = scan.id
    try {
      const result = await startAiReview(scanId, pageIds)
      // Direct de nieuwe stand tonen; het verversen neemt het daarna over.
      setScan((current) => (current && current.id === scanId ? { ...current, ai_review: result.ai_review } : current))
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        await loadScan(scanId).catch(() => undefined)
      }
      throw err
    }
  }

  /** Nieuwe scan starten (vanuit het venster); geeft bij een fout de melding terug, die het venster toont. */
  async function startScan(maxPages: number, vitalsMax: number): Promise<string | null> {
    setBusy(true)
    setError(null)
    try {
      const created = await apiFetch<LaunchScanDetail>("/scans", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ customer_website_id: customerId, max_pages: maxPages, vitals_max_pages: vitalsMax }),
      })
      await loadScans()
      setTab("overview")
      setSelectedId(created.id)
      return null
    } catch (err) {
      return (err as Error).message
    } finally {
      setBusy(false)
    }
  }

  async function cancelScan() {
    if (!scan) return
    setBusy(true)
    try {
      await apiFetch(`/scans/${scan.id}/cancel`, { method: "POST" })
      await loadScan(scan.id)
      await loadScans()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function deleteScan() {
    if (!scan || !window.confirm("Deze scan en alle resultaten verwijderen?")) return
    setBusy(true)
    try {
      await apiFetch(`/scans/${scan.id}`, { method: "DELETE" })
      const items = await loadScans()
      setSelectedId(items[0]?.id ?? null)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const anyRunning = scans?.some((s) => isActive(s.status)) ?? false
  const hasResults = scan !== null && (scan.status === "completed" || scan.status === "analyzing" || scan.status === "vitals")
  const scanId = scan?.id ?? null
  const scanStatus = scan?.status ?? null

  // Tellingen van de actiepunten: één keer per scan, opnieuw bij een andere status (bijv. klaar met de
  // AI-analyse), na de browsercontrole of AI-beoordeling (issuesRefresh) en na een wijziging in Actiepunten.
  useEffect(() => {
    if (!scanId || !hasResults) return
    let cancelled = false
    apiFetch<LaunchScanIssueList>(`/scans/${scanId}/issues?limit=1`)
      .then((result) => {
        if (cancelled) return
        const groups = result.groups ?? []
        setFacets({ scanId, data: { groups, open: groups.reduce((sum, g) => sum + (g.open ?? 0), 0) } })
      })
      .catch(() => {
        // Geen harde fout: de tabnaam zonder aantal en het Overzicht zonder die blokken.
        if (!cancelled) setFacets({ scanId, data: null })
      })
    return () => {
      cancelled = true
    }
  }, [scanId, scanStatus, hasResults, issuesRefresh, facetsRefresh])

  const currentFacets = scan && facets?.scanId === scan.id ? facets.data : null
  const refreshFacets = useCallback(() => setFacetsRefresh((n) => n + 1), [])

  return (
    <div className="space-y-5">
      <ScanRegel
        scans={scans}
        scan={scan}
        selectedId={selectedId}
        onSelectScan={setSelectedId}
        busy={busy}
        anyRunning={anyRunning}
        error={error}
        pollingFailed={pollingFailed || followPollingFailed}
        onStartScan={startScan}
        onCancelScan={cancelScan}
        onDeleteScan={deleteScan}
        browserCheck={{
          busy: browserBusy,
          notice: scan && browserNotice?.scanId === scan.id ? browserNotice.text : null,
          onStart: runBrowserCheck,
        }}
        onChooseAiReviewPages={() => setTab("pages")}
      />

      {scan && hasResults && (
        <>
          <PanelTabs
            tabs={PHASE1_TABS.map((t) => ({
              key: t.key,
              label: t.label,
              count:
                t.key === "issues"
                  ? (currentFacets?.open ?? null)
                  : t.key === "pages"
                    ? (scan.summary_stats?.total_urls ?? null)
                    : null,
            }))}
            active={tab}
            onSelect={selectTab}
          />

          {tab === "overview" && (
            <OverviewTab
              scan={scan}
              facets={currentFacets}
              onOpenIssues={openIssues}
              onOpenTab={setTab}
              aiVisibilityHref={customerHref("aiZichtbaarheid", customerId)}
            />
          )}
          {tab === "issues" && (
            <Phase1IssuesTab
              scanId={scan.id}
              customerId={customerId}
              refreshKey={issuesRefresh}
              focus={issuesFocus}
              onChanged={refreshFacets}
            />
          )}
          {/* key: selectie, filter en bladzijde beginnen opnieuw bij een andere scan (de pagina-id's horen bij de scan). */}
          {tab === "pages" && (
            <PagesTab
              key={scan.id}
              scanId={scan.id}
              hasAhrefs={Boolean(scan.ahrefs)}
              refreshKey={inventoryRefresh}
              // Ontbreekt ai_review_available, dan kent de backend de AI-beoordeling niet: geen vinkjes en knop.
              aiReview={
                scan.status === "completed" && scan.ai_review_available !== undefined
                  ? {
                      available: scan.ai_review_available,
                      active: isAiReviewActive(scan.ai_review),
                      onStart: runAiReview,
                    }
                  : undefined
              }
              measuring={scan.status === "vitals"}
              initialView={pagesView}
              onOpenIssues={(pageUrl) => openIssues({ pageUrl })}
            />
          )}
          {tab === "ai" && <AiChecksTab checks={scan.ai_checks} />}
          {/* key: filter en bladzijde beginnen opnieuw bij een andere scan. */}
          {tab === "changes" && <ScanChangesTab key={scan.id} scanId={scan.id} />}
        </>
      )}
    </div>
  )
}
