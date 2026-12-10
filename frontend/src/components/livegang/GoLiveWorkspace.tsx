"use client"

import { Download, ExternalLink, Loader2, Play, Printer, Square, Trash2 } from "lucide-react"
import Link from "next/link"
import { useCallback, useEffect, useState } from "react"

import { ResultCard } from "@/components/klanten/analyses/result-parts"
import { KpiCard } from "@/components/klanten/dashboard/KpiCard"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { Button } from "@/components/ui/button"
import { ChecklistView } from "@/components/livegang/scan/ChecklistView"
import { goLiveItemDetails } from "@/components/livegang/GoLiveDetails"
import { InventoryTab } from "@/components/livegang/InventoryTab"
import { MondayBoardSetting } from "@/components/livegang/MondayBoardSetting"
import {
  GOLIVE_STEPS,
  isActive,
  PanelTabs,
  PollingFailedNotice,
  ScanProgress,
  ScanStatusBadge,
} from "@/components/livegang/shared"
import { usePolling } from "@/hooks/use-polling"
import {
  API_BASE,
  apiFetch,
  formatDateTime,
  syncMondayLinks,
  type GoLiveChecklist,
  type LaunchScan,
  type LaunchScanDetail,
} from "@/lib/launch-checklist"
import { readUrlChoice, writeUrlParams } from "@/lib/url-state"

const TABS = [
  { key: "checklist", label: "Checklist" },
  { key: "pages", label: "Pagina's" },
] as const

type TabKey = (typeof TABS)[number]["key"]
const TAB_KEYS = TABS.map((t) => t.key)

/**
 * Livegangchecklist van één klant: controle direct na het live zetten van een
 * nieuwe website. Werkt zonder SEO/GEO-scan. De checklist blijft altijd
 * afvinkbaar, ook vóór de eerste scan en tijdens een scan; tijdens een nieuwe
 * scan staan de automatische resultaten van de vorige (voltooide) scan erbij.
 */
export function GoLiveWorkspace({
  customerId,
  customerName,
  domain,
  baseUrl,
}: {
  customerId: string
  /** Voor de kop: kruimelpad en domeinlink. */
  customerName: string
  domain: string
  baseUrl: string
}) {
  const [checklist, setChecklist] = useState<GoLiveChecklist | null>(null)
  const [latest, setLatest] = useState<LaunchScanDetail | null>(null)
  const [storedTab, setTabState] = useState<TabKey>(() => readUrlChoice("tab", TAB_KEYS, "checklist"))
  const setTab = (next: TabKey) => {
    setTabState(next)
    writeUrlParams({ tab: next })
  }
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const fetchChecklist = useCallback(
    () => apiFetch<GoLiveChecklist>(`/customers/${customerId}/golive-checklist`),
    [customerId]
  )

  // Laatste livegangscan, ook als die loopt of mislukt is (de checklist toont de laatste voltooide).
  const fetchLatest = useCallback(async () => {
    const result = await apiFetch<{ items: LaunchScan[] }>(
      `/scans?customer_website_id=${encodeURIComponent(customerId)}&phase=5&limit=1`
    )
    const first = result.items.find((s) => s.phase === 5)
    return first ? apiFetch<LaunchScanDetail>(`/scans/${first.id}`) : null
  }, [customerId])

  // Na een wijziging (afvinken, notitie, scan klaar) opnieuw ophalen.
  const loadChecklist = useCallback(async () => {
    const data = await fetchChecklist()
    setChecklist(data)
    return data
  }, [fetchChecklist])

  const loadLatest = useCallback(async () => {
    const detail = await fetchLatest()
    setLatest(detail)
    return detail
  }, [fetchLatest])

  useEffect(() => {
    let cancelled = false
    Promise.all([fetchChecklist(), fetchLatest()])
      .then(([data, detail]) => {
        if (cancelled) return
        setChecklist(data)
        setLatest(detail)
      })
      .catch((err: Error) => {
        if (!cancelled) setError(err.message)
      })
    return () => {
      cancelled = true
    }
  }, [fetchChecklist, fetchLatest])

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

  const running = latest ? isActive(latest.status) : false

  // Pollen zolang de scan loopt; daarna de checklist met de nieuwe resultaten ophalen.
  const { failing: pollingFailed } = usePolling(
    async () => {
      const next = await loadLatest()
      if (!next || !isActive(next.status)) await loadChecklist()
    },
    running,
    3000
  )

  async function startScan() {
    setBusy(true)
    setError(null)
    try {
      await apiFetch<LaunchScanDetail>(`/customers/${customerId}/golive-scans`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      })
      await loadLatest()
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
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function deleteScan() {
    if (!latest || !window.confirm("Deze livegangscan verwijderen? Handmatige afvinkstatussen blijven bewaard.")) return
    setBusy(true)
    try {
      await apiFetch(`/scans/${latest.id}`, { method: "DELETE" })
      await Promise.all([loadLatest(), loadChecklist()])
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const completedScan = checklist?.scan ?? null
  // De pagina's horen bij de laatste voltooide scan; zonder die scan alleen de checklist.
  const tab: TabKey = completedScan ? storedTab : "checklist"
  const warnings = completedScan?.warnings ?? []

  // Cijfers voor de KPI-rij, uit de checklist die al geladen is (zelfde regels als de filters in ChecklistView).
  const items = checklist?.sections.flatMap((s) => s.items) ?? []
  const openCount = items.filter((i) => i.effective === "open").length
  const problemCount = items.filter(
    (i) => i.effective === "open" && (i.auto?.status === "error" || i.auto?.status === "warning")
  ).length
  const percent = checklist?.percent ?? 0
  const percentTone = percent >= 80 ? "good" : percent >= 50 ? "warn" : "bad"

  const scanLine = latest
    ? latest.status === "completed"
      ? `Gescand ${formatDateTime(latest.completed_at ?? latest.created_at)}`
      : `Gestart ${formatDateTime(latest.created_at)}`
    : "Nog niet gescand"
  const failedOrCanceled = latest?.status === "failed" || latest?.status === "canceled"
  const noScanYet = !!checklist && !running && !completedScan
  const hasNotices =
    running || pollingFailed || latest?.status === "failed" || warnings.length > 0 || !!error || noScanYet

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 max-w-3xl space-y-1">
          <p className="text-[13px] text-muted-foreground">
            Website <span aria-hidden="true">/</span> {customerName}
          </p>
          <h1 className="text-2xl font-bold tracking-tight break-words sm:text-[28px]">Livegang</h1>
          <p className="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-[13px] text-muted-foreground">
            <a
              href={baseUrl}
              target="_blank"
              rel="noreferrer noopener"
              className="inline-flex items-center gap-1 underline-offset-4 hover:text-foreground hover:underline"
            >
              {domain}
              <ExternalLink className="size-3.5" aria-hidden="true" />
            </a>
            <span aria-hidden="true">·</span>
            <span>{scanLine}</span>
            {latest && (running || failedOrCanceled) && <ScanStatusBadge status={latest.status} />}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {latest && running && (
            <Button variant="ghost" onClick={cancelScan} disabled={busy}>
              <Square aria-hidden="true" /> Annuleren
            </Button>
          )}
          {latest && failedOrCanceled && (
            <Button variant="ghost" onClick={deleteScan} disabled={busy}>
              <Trash2 aria-hidden="true" /> Verwijderen
            </Button>
          )}
          {/* Per klant, niet per scan: de checklist bestaat ook zonder scan (alleen handmatige status). */}
          {checklist && (
            <Button variant="outline" asChild>
              <a href={`${API_BASE}/customers/${customerId}/golive-checklist/export`}>
                <Download aria-hidden="true" /> Checklist (CSV)
              </a>
            </Button>
          )}
          {checklist && (
            <Button variant="outline" asChild>
              <Link href={`/dashboard/livegang/oplevering/${customerId}/checklist/print`} target="_blank">
                <Printer aria-hidden="true" /> Printversie / PDF
              </Link>
            </Button>
          )}
          {/* Uitleg als title op een span: een uitgeschakelde knop toont zelf geen tooltip. */}
          <span title="Crawlt de live site (tot 500 pagina's) en controleert de automatische punten. Duurt een paar minuten.">
            <Button onClick={startScan} disabled={busy || running} className="font-semibold">
              {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Play aria-hidden="true" />}
              {running ? "Scan loopt…" : completedScan || latest ? "Opnieuw scannen" : "Start livegangscan"}
            </Button>
          </span>
        </div>
      </header>

      {hasNotices && (
        <div className="space-y-2">
          {latest && running && (
            <div className="space-y-3 rounded-xl border bg-card px-6 py-5">
              <ScanProgress scan={latest} steps={GOLIVE_STEPS} bare />
              {checklist && (
                <p className="text-[13px] text-muted-foreground">
                  {completedScan
                    ? `Er loopt een nieuwe scan. Hieronder staan de automatische resultaten van de vorige scan (${formatDateTime(
                        completedScan.completed_at ?? completedScan.created_at
                      )}); ze worden bijgewerkt zodra de scan klaar is. Afvinken kan gewoon.`
                    : "De scan loopt: de automatische resultaten verschijnen hier zodra hij klaar is. Afvinken kan nu al."}
                </p>
              )}
            </div>
          )}
          <PollingFailedNotice failing={pollingFailed} />
          {latest?.status === "failed" && (
            <Notice tone="red">Scan mislukt: {latest.error_message ?? "onbekende fout"}</Notice>
          )}
          {error && <Notice tone="red">{error}</Notice>}
          {warnings.length > 0 && (
            <Notice tone="amber">
              <ul className="space-y-1">
                {warnings.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            </Notice>
          )}
          {noScanYet && (
            <Notice tone="neutral">
              Nog geen livegangscan. Start een scan om de automatische punten te laten controleren, of vink de punten
              met de hand af. De uitleg per punt vertelt wat je controleert.
            </Notice>
          )}
        </div>
      )}

      {checklist && (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <KpiCard
            label="Voortgang"
            value={`${percent}%`}
            hint={`${checklist.done} / ${checklist.total} punten`}
            tone={percentTone}
          />
          <KpiCard label="Open punten" value={String(openCount)} />
          <KpiCard label="Problemen" value={String(problemCount)} />
          <KpiCard
            label="Laatste scan"
            value={completedScan ? formatDateTime(completedScan.completed_at ?? completedScan.created_at) : "—"}
          />
        </div>
      )}

      {/* Zelfde bord als de SEO/GEO-scan; de livegangchecklist heeft er een eigen groep op. */}
      <ResultCard
        id="golive-monday"
        title="Monday-bord"
        description={
          <>
            Controle direct na het live zetten van de nieuwe website, op het live domein: HTTPS en redirects,
            restanten van de testomgeving, indexatie, tracking en cookies, en formulieren. De scan vult de
            automatische punten; je status en notities blijven per klant bewaard.
          </>
        }
      >
        <MondayBoardSetting customerId={customerId} />
      </ResultCard>

      {checklist && (
        <PanelTabs
          tabs={TABS.map((t) => ({ key: t.key, label: t.label, disabled: t.key !== "checklist" && !completedScan }))}
          active={tab}
          onSelect={setTab}
        />
      )}

      {checklist && (
        <section className="space-y-4">
          {tab === "checklist" && (
            <ChecklistView
              checklist={checklist}
              customerId={customerId}
              path="golive-checklist"
              itemDetails={goLiveItemDetails}
              onChanged={loadChecklist}
            />
          )}
          {tab === "pages" && completedScan && <InventoryTab scanId={completedScan.id} />}
        </section>
      )}
    </div>
  )
}
