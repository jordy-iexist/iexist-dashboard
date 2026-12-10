"use client"

import { Download, Loader2, Play, Square, Trash2 } from "lucide-react"
import { useSearchParams } from "next/navigation"
import { useCallback, useEffect, useState } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { AiChecksTab } from "@/components/livegang/AiChecksTab"
import { AiReviewStatus, isAiReviewActive } from "@/components/livegang/AiReviewStatus"
import { AiVisibilityTab } from "@/components/livegang/AiVisibilityTab"
import { BrowserCheckStatus, isBrowserCheckActive } from "@/components/livegang/BrowserCheckStatus"
import { InventoryTab } from "@/components/livegang/InventoryTab"
import { IssuesTab } from "@/components/livegang/IssuesTab"
import { OverviewTab } from "@/components/livegang/OverviewTab"
import { ScanChangesTab } from "@/components/livegang/ScanChangesTab"
import {
  isActive,
  PanelRow,
  PanelTabs,
  PhasePanel,
  PollingFailedNotice,
  ScanProgress,
  ScanStatusBadge,
} from "@/components/livegang/shared"
import { VitalsTab } from "@/components/livegang/VitalsTab"
import {
  API_BASE,
  apiFetch,
  ApiError,
  formatDateTime,
  startAiReview,
  startBrowserCheck,
  STATUS_LABELS,
  type LaunchScan,
  type LaunchScanDetail,
} from "@/lib/launch-checklist"
import { usePolling } from "@/hooks/use-polling"
import { pickUrlChoice, writeUrlParams } from "@/lib/url-state"

const TABS = [
  { key: "overview", label: "Overzicht" },
  { key: "issues", label: "Actiepunten" },
  { key: "inventory", label: "Inventaris" },
  { key: "changes", label: "Wijzigingen" },
  { key: "vitals", label: "Core Web Vitals" },
  { key: "ai", label: "AI-vindbaarheid" },
  { key: "visibility", label: "AI-zichtbaarheid" },
] as const

type TabKey = (typeof TABS)[number]["key"]
const TAB_KEYS = TABS.map((t) => t.key)

/** Fase 1 · Nulmeting & AI scan. */
export function NulmetingWorkspace({ customerId, onChange }: { customerId: string; onChange: () => void }) {
  const [scans, setScans] = useState<LaunchScan[] | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [scan, setScan] = useState<LaunchScanDetail | null>(null)
  // Tabblad uit het adres van de router: bij navigeren binnen de app staat window.location
  // tijdens de eerste render nog op het vorige adres.
  const searchParams = useSearchParams()
  const [tab, setTabState] = useState<TabKey>(() => pickUrlChoice(searchParams.get("tab"), TAB_KEYS, "overview"))
  const setTab = (next: TabKey) => {
    setTabState(next)
    writeUrlParams({ tab: next })
  }
  const [maxPages, setMaxPages] = useState(500)
  const [vitalsMax, setVitalsMax] = useState(100)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // Browsercontrole: startverzoek loopt, melding na het starten (bij de scan waar hij bij hoort) en een
  // teller die de actiepunten laat verversen zodra de controle klaar is.
  const [browserBusy, setBrowserBusy] = useState(false)
  const [browserNotice, setBrowserNotice] = useState<{ scanId: string; text: string } | null>(null)
  const [issuesRefresh, setIssuesRefresh] = useState(0)
  // AI-beoordeling: teller die de inventaris (labels per pagina) laat verversen zodra de beoordeling klaar is.
  const [inventoryRefresh, setInventoryRefresh] = useState(0)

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

  async function startScan() {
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
    } catch (err) {
      setError((err as Error).message)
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

  const running = scan ? isActive(scan.status) : false
  const anyRunning = scans?.some((s) => isActive(s.status)) ?? false
  const hasResults = scan !== null && (scan.status === "completed" || scan.status === "analyzing" || scan.status === "vitals")

  return (
    <div className="space-y-6">
      <PhasePanel
        title="Fase 1 · Nulmeting & AI scan"
        description={
          <>
            Haalt de sitemap op, maakt een site-inventaris (statuscodes, indexeerbaarheid, title/meta/H1, links,
            afbeeldingen, structured data), meet de Core Web Vitals per pagina (mobiel), controleert de
            AI-vindbaarheid en laat de Nulmeting-agent een rapport met actiepunten schrijven.
          </>
        }
      >
        {scans && scans.length === 0 && (
          <PanelRow>
            <span className="text-muted-foreground">Nog geen scans voor deze klant: start hieronder de eerste scan.</span>
          </PanelRow>
        )}

        {scan && (
          <PanelRow className="space-y-3">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
              <ScanStatusBadge status={scan.status} />
              <span className="text-muted-foreground">
                Gestart {formatDateTime(scan.created_at)}
                {scan.completed_at && ` · klaar ${formatDateTime(scan.completed_at)}`}
              </span>
              <div className="ml-auto flex flex-wrap items-center gap-2">
                {scans && scans.length > 1 && (
                  <select
                    value={selectedId ?? ""}
                    onChange={(e) => setSelectedId(e.target.value)}
                    aria-label="Scangeschiedenis"
                    title="Scangeschiedenis"
                    className="h-8 rounded-lg border bg-card px-2 text-[13px]"
                  >
                    {scans.map((s) => (
                      <option key={s.id} value={s.id}>
                        {formatDateTime(s.created_at)} · {STATUS_LABELS[s.status]}
                      </option>
                    ))}
                  </select>
                )}
                {running ? (
                  <Button size="sm" variant="ghost" onClick={cancelScan} disabled={busy}>
                    <Square aria-hidden="true" /> Annuleren
                  </Button>
                ) : (
                  <>
                    {scan.status === "completed" && (
                      <>
                        <Button size="sm" variant="outline" asChild>
                          <a href={`${API_BASE}/scans/${scan.id}/export?kind=inventory`}>
                            <Download aria-hidden="true" /> Inventaris (CSV)
                          </a>
                        </Button>
                        <Button size="sm" variant="outline" asChild>
                          <a href={`${API_BASE}/scans/${scan.id}/export?kind=issues`}>
                            <Download aria-hidden="true" /> Actiepunten (CSV)
                          </a>
                        </Button>
                      </>
                    )}
                    <Button size="sm" variant="ghost" onClick={deleteScan} disabled={busy} title="Scan verwijderen">
                      <Trash2 aria-hidden="true" /> Verwijderen
                    </Button>
                  </>
                )}
              </div>
            </div>
            {running && <ScanProgress scan={scan} bare />}
            <PollingFailedNotice failing={pollingFailed || followPollingFailed} />
            {scan.status === "failed" && (
              <Notice tone="red">Scan mislukt: {scan.error_message ?? "onbekende fout"}</Notice>
            )}
            {/* Ontbreekt het veld helemaal, dan kent de backend de browsercontrole niet: niets tonen. */}
            {scan.status === "completed" && scan.browser_check !== undefined && (
              <BrowserCheckStatus
                check={scan.browser_check}
                busy={browserBusy}
                notice={browserNotice?.scanId === scan.id ? browserNotice.text : null}
                onStart={runBrowserCheck}
              />
            )}
            {/* Alleen als de backend de AI-beoordeling kent en er ooit een is gestart; starten gaat vanuit de Inventaris. */}
            {scan.status === "completed" && scan.ai_review_available !== undefined && scan.ai_review && (
              <AiReviewStatus review={scan.ai_review} />
            )}
          </PanelRow>
        )}

        <PanelRow tone="muted">
          <div className="flex flex-wrap items-end gap-3">
            <label className="space-y-1">
              <span className="block text-xs text-muted-foreground">Max. pagina&apos;s</span>
              <Input type="number" min={1} max={2000} value={maxPages} onChange={(e) => setMaxPages(Number(e.target.value) || 1)} className="w-28 bg-card" />
            </label>
            <label className="space-y-1">
              <span className="block text-xs text-muted-foreground">Max. CWV-metingen</span>
              <Input type="number" min={0} max={500} value={vitalsMax} onChange={(e) => setVitalsMax(Math.max(0, Number(e.target.value) || 0))} className="w-28 bg-card" />
            </label>
            <Button onClick={startScan} disabled={busy || anyRunning} className="font-semibold">
              {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Play aria-hidden="true" />}
              {anyRunning ? "Scan loopt…" : "Start nieuwe scan"}
            </Button>
          </div>
        </PanelRow>

        {error && <PanelRow tone="error">{error}</PanelRow>}
      </PhasePanel>

      {hasResults && (
        <PanelTabs
          tabs={TABS.map((t) => ({
            key: t.key,
            label:
              t.key === "issues" && scan.summary_stats?.issues ? `${t.label} (${scan.summary_stats.issues.total})` : t.label,
          }))}
          active={tab}
          onSelect={setTab}
        />
      )}

      {scan && hasResults && (
        <>
          {tab === "overview" && <OverviewTab scan={scan} />}
          {tab === "issues" && <IssuesTab scanId={scan.id} customerId={customerId} refreshKey={issuesRefresh} />}
          {/* key: selectie, filter en bladzijde beginnen opnieuw bij een andere scan (de pagina-id's horen bij de scan). */}
          {tab === "inventory" && (
            <InventoryTab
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
            />
          )}
          {/* key: filter en bladzijde beginnen opnieuw bij een andere scan. */}
          {tab === "changes" && <ScanChangesTab key={scan.id} scanId={scan.id} />}
          {tab === "vitals" && <VitalsTab scanId={scan.id} measuring={scan.status === "vitals"} />}
          {tab === "ai" && <AiChecksTab checks={scan.ai_checks} />}
          {tab === "visibility" && <AiVisibilityTab scanId={scan.id} snapshot={scan.proranktracker} />}
        </>
      )}
    </div>
  )
}
