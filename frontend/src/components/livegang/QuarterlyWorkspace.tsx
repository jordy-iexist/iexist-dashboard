"use client"

import { useSearchParams } from "next/navigation"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"

import { quarterlyItemDetails } from "@/components/livegang/QuarterlyDetails"
import { checklistStats } from "@/components/livegang/scan/checklist-logic"
import { ChecklistView } from "@/components/livegang/scan/ChecklistView"
import { QuarterlyComparisonTab } from "@/components/livegang/scan/QuarterlyComparisonTab"
import { QuarterlyOverviewTab, type QuarterlyChecklistFocus } from "@/components/livegang/scan/QuarterlyOverviewTab"
import { QuarterlyScanRegel } from "@/components/livegang/scan/QuarterlyScanRegel"
import { baseLabel, bingMissingConnection, previousScannedPeriod } from "@/components/livegang/scan/quarterly-logic"
import { openScanSettings } from "@/components/livegang/scan/ScanSettingsDialog"
import { isActive, PanelTabs } from "@/components/livegang/shared"
import {
  API_BASE,
  apiFetch,
  periodQuery,
  syncMondayLinks,
  type ChecklistItem,
  type LaunchScan,
  type LaunchScanDetail,
  type QuarterlyChecklist,
} from "@/lib/launch-checklist"
import { usePolling } from "@/hooks/use-polling"
import { writeUrlParams } from "@/lib/url-state"

const TABS = [
  { key: "overview", label: "Overzicht" },
  { key: "checklist", label: "Checklist" },
  { key: "comparison", label: "Vergelijking" },
] as const

type TabKey = (typeof TABS)[number]["key"]
const TAB_KEYS: readonly string[] = TABS.map((t) => t.key)

/** Oude `?tab=`-waarden van vóór het herontwerp en waar ze nu uitkomen. */
const LEGACY_TABS: Record<string, TabKey> = {
  issues: "checklist",
  report: "overview",
}

function tabFromUrl(value: string | null): { tab: TabKey; rewrite: boolean } {
  if (value && TAB_KEYS.includes(value)) return { tab: value as TabKey, rewrite: false }
  if (value && value in LEGACY_TABS) return { tab: LEGACY_TABS[value], rewrite: true }
  return { tab: "overview", rewrite: false }
}

const PERIOD_PATTERN = /^\d{4}-Q[1-4]$/

function initialPeriod(value: string | null): string | null {
  return value && PERIOD_PATTERN.test(value) ? value : null
}

/**
 * Fase 4 · Kwartaal: scanregel met de ronde, tabs Overzicht / Checklist / Vergelijking. De afvinkstatus geldt
 * per ronde. Met `locked` (fase 3 nog niet klaar) alleen de Checklist van de huidige ronde, zonder scanregel.
 */
export function QuarterlyWorkspace({
  customerId,
  onChange,
  locked = false,
}: {
  customerId: string
  /** Fasestatus verversen; `true` = ook de aantallen in de fasebalk meteen (na een wijziging in de Checklist). */
  onChange: (counts?: boolean) => void
  locked?: boolean
}) {
  const [checklist, setChecklist] = useState<QuarterlyChecklist | null>(null)
  // undefined = nog aan het laden; null = nog nooit gescand.
  const [latest, setLatest] = useState<LaunchScanDetail | null | undefined>(undefined)
  const [report, setReport] = useState<LaunchScanDetail | null>(null)

  // Ronde en tabblad uit het adres van de router: bij navigeren binnen de app staat
  // window.location tijdens de eerste render nog op het vorige adres.
  const searchParams = useSearchParams()
  // null = de huidige ronde (die bepaalt de backend). Op slot altijd de huidige ronde.
  const [period, setPeriodState] = useState<string | null>(() => (locked ? null : initialPeriod(searchParams.get("ronde"))))
  const [fromUrl] = useState(() => tabFromUrl(searchParams.get("tab")))
  const [storedTab, setTabState] = useState<TabKey>(fromUrl.tab)
  const [checklistFocus, setChecklistFocus] = useState<(QuarterlyChecklistFocus & { nonce: number }) | null>(null)

  const [busy, setBusy] = useState(false)
  const [copied, setCopied] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const reportIdRef = useRef<string | null>(null)

  // Oude `?tab=`-waarde omgezet: het adres één keer bijwerken.
  useEffect(() => {
    if (fromUrl.rewrite && !locked) writeUrlParams({ tab: fromUrl.tab })
  }, [fromUrl, locked])

  const setTab = useCallback((next: TabKey) => {
    setTabState(next)
    writeUrlParams({ tab: next })
  }, [])

  const setPeriod = useCallback((next: string | null) => {
    setPeriodState(next)
    writeUrlParams({ ronde: next })
  }, [])

  const loadChecklist = useCallback(async () => {
    const data = await apiFetch<QuarterlyChecklist>(`/customers/${customerId}/quarterly-checklist${periodQuery(period)}`)
    setChecklist(data)
    // Het rapport hoort bij de scan: alleen opnieuw ophalen als de scan wisselt, niet bij elke afgevinkte regel.
    const scanId = data.scan?.id ?? null
    if (scanId === null) {
      reportIdRef.current = null
      setReport(null)
    } else if (reportIdRef.current !== scanId) {
      const detail = await apiFetch<LaunchScanDetail>(`/scans/${scanId}`)
      reportIdRef.current = scanId
      setReport(detail)
    }
    return data
  }, [customerId, period])

  const loadLatest = useCallback(async () => {
    const result = await apiFetch<{ items: LaunchScan[] }>(
      `/scans?customer_website_id=${encodeURIComponent(customerId)}&phase=4&limit=20`
    )
    const first = result.items.find((s) => s.phase === 4)
    const detail = first ? await apiFetch<LaunchScanDetail>(`/scans/${first.id}`) : null
    setLatest(detail)
    return detail
  }, [customerId])

  useEffect(() => {
    Promise.all([loadChecklist(), loadLatest()]).catch((err: Error) => setError(err.message))
  }, [loadChecklist, loadLatest])

  // In Monday verwijderde items: koppeling opruimen en de checklist verversen.
  useEffect(() => {
    let cancelled = false
    void syncMondayLinks(customerId).then((cleared) => {
      if (!cancelled && cleared > 0) void loadChecklist().catch(() => {})
    })
    return () => {
      cancelled = true
    }
  }, [customerId, loadChecklist])

  // Pollen zolang de laatste scan loopt; daarna checklist en fasestatus verversen.
  const { failing: pollingFailed } = usePolling(
    async () => {
      const next = await loadLatest()
      if (!next || !isActive(next.status)) {
        await loadChecklist()
        onChange()
      }
    },
    !!latest && isActive(latest.status),
    3000
  )

  /** Na een wijziging in de Checklist: opnieuw laden en de aantallen in de fasebalk meteen verversen. */
  const onChecklistChanged = useCallback(async () => {
    await loadChecklist()
    onChange(true)
  }, [loadChecklist, onChange])

  async function startScan() {
    setBusy(true)
    setError(null)
    try {
      await apiFetch<LaunchScanDetail>(`/customers/${customerId}/quarterly-scans`, { method: "POST" })
      // Een nieuwe scan hoort altijd bij de huidige ronde.
      if (period !== null) setPeriod(null)
      await loadLatest()
      onChange()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function cancelScan() {
    if (!latest) return
    setBusy(true)
    try {
      await apiFetch(`/scans/${latest.id}/cancel`, { method: "POST" })
      await loadLatest()
      onChange()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function deleteScan(scanId: string) {
    if (!window.confirm("Deze kwartaalscan verwijderen? Afgevinkte punten en notities van de ronde blijven bewaard.")) return
    setBusy(true)
    try {
      await apiFetch(`/scans/${scanId}`, { method: "DELETE" })
      await Promise.all([loadLatest(), loadChecklist()])
      onChange()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const completedScan = checklist?.scan ?? null
  const reportForScan = report && completedScan && report.id === completedScan.id ? report : null

  async function copyReport() {
    const text = reportForScan?.ai_summary
    if (!text) return
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      setError("Kopiëren naar het klembord is mislukt.")
    }
  }
  const stats = useMemo(() => (checklist ? checklistStats(checklist.sections) : null), [checklist])

  // Zonder voltooide scan in deze ronde (of op slot) is alleen de checklist beschikbaar.
  const tab: TabKey = completedScan && !locked ? storedTab : "checklist"

  function selectTab(next: TabKey) {
    if (next === "checklist") setChecklistFocus(null)
    setTab(next)
  }

  function openChecklist(focus: QuarterlyChecklistFocus | null) {
    setChecklistFocus((current) => ({
      section: focus?.section ?? null,
      group: focus?.group ?? null,
      nonce: (current?.nonce ?? 0) + 1,
    }))
    setTab("checklist")
  }

  // Wat "Scan verwijderen" weghaalt: een mislukte of geannuleerde scan van de huidige ronde, anders de getoonde scan.
  const current = checklist?.current_period ?? null
  const viewingCurrent = !!checklist && checklist.period === checklist.current_period
  const failedHere =
    !!latest &&
    viewingCurrent &&
    (latest.status === "failed" || latest.status === "canceled") &&
    (latest.period ?? current) === current
  const deleteTarget = failedHere ? latest : completedScan

  const comparison = checklist?.comparison ?? null
  const itemDetails = (item: ChecklistItem) =>
    quarterlyItemDetails(item, { onOpenComparison: completedScan && !locked ? () => selectTab("comparison") : undefined })

  const noScanNotice =
    checklist && !completedScan ? (
      <p className="text-[13px] text-muted-foreground">
        {locked
          ? `Nog geen scan in ${checklist.period_label}. De ronde start je zodra fase 3 klaar is; handmatige punten kun je nu al afvinken.`
          : `Nog geen scan in ${checklist.period_label}. Start de ronde om de automatische punten te laten controleren; handmatige punten kun je nu al afvinken.`}
      </p>
    ) : undefined

  return (
    <div className="space-y-5">
      {!locked && (
        <QuarterlyScanRegel
          checklist={checklist}
          latest={latest}
          previousPeriod={checklist ? previousScannedPeriod(checklist, checklist.current_period) : null}
          base={baseLabel(comparison)}
          missing={{
            searchConsole: !!comparison && !comparison.search_console,
            bing: bingMissingConnection(comparison),
          }}
          warnings={reportForScan?.warnings ?? []}
          hasReport={!!reportForScan?.ai_summary}
          busy={busy}
          error={error}
          pollingFailed={pollingFailed}
          csvHref={completedScan ? `${API_BASE}/scans/${completedScan.id}/export?kind=checklist` : null}
          printHref={`/dashboard/livegang/seo-geo/${customerId}/checklist/print?fase=4&ronde=${checklist?.period ?? ""}`}
          onSelectPeriod={setPeriod}
          onStart={() => void startScan()}
          onCancel={() => void cancelScan()}
          onDelete={deleteTarget ? () => void deleteScan(deleteTarget.id) : null}
          onCopyReport={() => void copyReport()}
          onOpenSettings={openScanSettings}
        />
      )}
      {locked && error && (
        <p role="alert" className="text-[13px] text-red-700 dark:text-red-400">
          {error}
        </p>
      )}

      {checklist && stats && (
        <>
          {!locked && (
            <PanelTabs
              tabs={TABS.map((t) => ({
                key: t.key,
                label: t.label,
                disabled: t.key !== "checklist" && !completedScan,
                count: t.key === "checklist" ? stats.open : null,
              }))}
              active={tab}
              onSelect={selectTab}
            />
          )}

          {tab === "overview" && completedScan && (
            <QuarterlyOverviewTab
              checklist={checklist}
              stats={stats}
              report={reportForScan}
              copied={copied}
              onCopyReport={() => void copyReport()}
              onOpenChecklist={openChecklist}
              onOpenComparison={() => selectTab("comparison")}
              onOpenSettings={openScanSettings}
              onSelectPeriod={setPeriod}
            />
          )}

          {tab === "checklist" && (
            <ChecklistView
              key={checklist.period}
              checklist={checklist}
              customerId={customerId}
              path="quarterly-checklist"
              period={checklist.period}
              itemDetails={itemDetails}
              onChanged={onChecklistChanged}
              focus={checklistFocus}
              notice={noScanNotice}
            />
          )}

          {tab === "comparison" && completedScan && (
            <QuarterlyComparisonTab checklist={checklist} onOpenSettings={openScanSettings} />
          )}
        </>
      )}
    </div>
  )
}
