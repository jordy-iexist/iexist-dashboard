"use client"

import { useSearchParams } from "next/navigation"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"

import { SchemaTab, type SchemaTabFocus } from "@/components/livegang/SchemaTab"
import { checklistStats } from "@/components/livegang/scan/checklist-logic"
import { ChecklistView } from "@/components/livegang/scan/ChecklistView"
import { schemaSummary } from "@/components/livegang/scan/geo-schema-logic"
import { GeoNewScanDialog, webshopChoiceOf, type WebshopChoice } from "@/components/livegang/scan/GeoNewScanDialog"
import { GeoOverviewTab, type GeoChecklistFocus } from "@/components/livegang/scan/GeoOverviewTab"
import { GeoScanRegel, shortDate } from "@/components/livegang/scan/GeoScanRegel"
import { isActive, PanelTabs } from "@/components/livegang/shared"
import { customerHref } from "@/lib/active-customer"
import {
  API_BASE,
  apiFetch,
  phase1IssuesHref,
  syncMondayLinks,
  type Checklist,
  type LaunchScan,
  type LaunchScanDetail,
  type LaunchScanPage,
} from "@/lib/launch-checklist"
import { usePolling } from "@/hooks/use-polling"
import { writeUrlParams } from "@/lib/url-state"

const GEO_TABS = [
  { key: "overview", label: "Overzicht" },
  { key: "checklist", label: "Checklist" },
  { key: "schema", label: "Schema" },
] as const

type GeoTabKey = (typeof GEO_TABS)[number]["key"]
const TAB_KEYS: readonly string[] = GEO_TABS.map((t) => t.key)

/** Oude `?tab=`-waarden van vóór het herontwerp en waar ze nu uitkomen. */
const LEGACY_TABS: Record<string, GeoTabKey> = {
  issues: "checklist",
  visibility: "overview",
  report: "overview",
}

function tabFromUrl(value: string | null): { tab: GeoTabKey; rewrite: boolean } {
  if (value && TAB_KEYS.includes(value)) return { tab: value as GeoTabKey, rewrite: false }
  if (value && value in LEGACY_TABS) return { tab: LEGACY_TABS[value], rewrite: true }
  return { tab: "overview", rewrite: false }
}

function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "")
  } catch {
    return url
  }
}

type SchemaPagesState = { sourceId: string; pages: LaunchScanPage[] | null; total: number; error: string | null }

/**
 * Fase 2 · GEO-checklist: scanregel, tabs Overzicht / Checklist / Schema. Met `locked` (nulmeting nog niet
 * voltooid) alleen de Checklist, zonder scanregel: de punten zijn dan al te bekijken en af te vinken.
 */
export function GeoWorkspace({
  customerId,
  onChange,
  locked = false,
}: {
  customerId: string
  /** Fasestatus verversen; `true` = ook de aantallen in de fasebalk meteen (na een wijziging in de Checklist). */
  onChange: (counts?: boolean) => void
  locked?: boolean
}) {
  const [checklist, setChecklist] = useState<Checklist | null>(null)
  // undefined = nog aan het laden; null = nog nooit gescand.
  const [latest, setLatest] = useState<LaunchScanDetail | null | undefined>(undefined)
  const [report, setReport] = useState<LaunchScanDetail | null>(null)
  const [nulmetingen, setNulmetingen] = useState<LaunchScan[] | null>(null)
  const [schemaPages, setSchemaPages] = useState<SchemaPagesState | null>(null)

  // Tabblad uit het adres van de router: bij navigeren binnen de app staat window.location
  // tijdens de eerste render nog op het vorige adres.
  const searchParams = useSearchParams()
  const [fromUrl] = useState(() => tabFromUrl(searchParams.get("tab")))
  const [storedTab, setTabState] = useState<GeoTabKey>(fromUrl.tab)
  const [checklistFocus, setChecklistFocus] = useState<(GeoChecklistFocus & { nonce: number }) | null>(null)
  // `?tab=schema&url=<pagina>` (vanuit Aanpassingen): de tab Schema opent met het paneel van die pagina.
  const [schemaFocus, setSchemaFocus] = useState<SchemaTabFocus | null>(() => {
    const url = fromUrl.tab === "schema" ? searchParams.get("url") : null
    return url ? { pageType: null, schemaType: null, url } : null
  })

  const [dialogOpen, setDialogOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const reportIdRef = useRef<string | null>(null)

  // Oude `?tab=`-waarde omgezet: het adres één keer bijwerken.
  useEffect(() => {
    if (fromUrl.rewrite) writeUrlParams({ tab: fromUrl.tab })
  }, [fromUrl])

  const setTab = (next: GeoTabKey) => {
    setTabState(next)
    writeUrlParams({ tab: next })
  }

  const loadChecklist = useCallback(async () => {
    const data = await apiFetch<Checklist>(`/customers/${customerId}/checklist`)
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
  }, [customerId])

  const loadLatest = useCallback(async () => {
    const result = await apiFetch<{ items: LaunchScan[] }>(
      `/scans?customer_website_id=${encodeURIComponent(customerId)}&phase=2&limit=20`
    )
    const first = result.items.find((s) => s.phase === 2)
    const detail = first ? await apiFetch<LaunchScanDetail>(`/scans/${first.id}`) : null
    setLatest(detail)
    return detail
  }, [customerId])

  /** Nulmetingen van de klant: datum van de bron, de laatste nulmeting en of de checklist verouderd is. */
  const loadNulmetingen = useCallback(async () => {
    const result = await apiFetch<{ items: LaunchScan[] }>(
      `/scans?customer_website_id=${encodeURIComponent(customerId)}&phase=1&limit=20`
    )
    setNulmetingen(result.items.filter((s) => (s.phase ?? 1) === 1))
  }, [customerId])

  useEffect(() => {
    Promise.all([loadChecklist(), loadLatest()]).catch((err: Error) => setError(err.message))
    // Zonder nulmetingen alleen geen datums en geen melding "verouderd"; geen harde fout.
    loadNulmetingen().catch(() => setNulmetingen([]))
  }, [loadChecklist, loadLatest, loadNulmetingen])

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

  // Pagina's van de nulmeting voor de tab Schema en het Overzicht; opnieuw bij een andere bron.
  const sourceScanId = checklist?.source_scan_id ?? null
  useEffect(() => {
    if (!sourceScanId) return
    let cancelled = false
    apiFetch<{ pages: LaunchScanPage[]; total: number }>(`/scans/${sourceScanId}/pages?filter=classified&limit=500&sort=path`)
      .then((data) => {
        if (!cancelled) setSchemaPages({ sourceId: sourceScanId, pages: data.pages, total: data.total, error: null })
      })
      .catch((err: Error) => {
        if (!cancelled) setSchemaPages({ sourceId: sourceScanId, pages: null, total: 0, error: err.message })
      })
    return () => {
      cancelled = true
    }
  }, [sourceScanId])
  const schemaState = sourceScanId && schemaPages?.sourceId === sourceScanId ? schemaPages : null

  const updateSchemaPages = useCallback((update: (pages: LaunchScanPage[]) => LaunchScanPage[]) => {
    setSchemaPages((current) => (current?.pages ? { ...current, pages: update(current.pages) } : current))
  }, [])

  // Pollen zolang de laatste scan loopt; daarna checklist, nulmetingen en fasestatus verversen.
  const { failing: pollingFailed } = usePolling(
    async () => {
      const next = await loadLatest()
      if (!next || !isActive(next.status)) {
        await loadChecklist()
        await loadNulmetingen().catch(() => undefined)
        onChange()
      }
    },
    !!latest && isActive(latest.status),
    3000
  )

  /** Start een nieuwe scan vanuit het venster; slaat eerst een gewijzigde webshop-keuze op. */
  async function startScan(choice: WebshopChoice): Promise<string | null> {
    setBusy(true)
    setError(null)
    try {
      if (choice !== webshopChoiceOf(checklist)) {
        const is_webshop = choice === "auto" ? null : choice === "ja"
        setChecklist(
          await apiFetch<Checklist>(`/customers/${customerId}/webshop`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ is_webshop }),
          })
        )
      }
      await apiFetch<LaunchScanDetail>(`/customers/${customerId}/geo-scans`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      })
      await loadLatest()
      onChange()
      return null
    } catch (err) {
      return (err as Error).message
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

  async function deleteScan() {
    if (!latest || !window.confirm("Deze GEO-scan verwijderen? Afgevinkte punten en notities blijven bewaard.")) return
    setBusy(true)
    try {
      await apiFetch(`/scans/${latest.id}`, { method: "DELETE" })
      await Promise.all([loadLatest(), loadChecklist()])
      onChange()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  /** Na een wijziging in de Checklist: opnieuw laden en de fasebalk (aantallen) laten verversen. */
  const onChecklistChanged = useCallback(async () => {
    await loadChecklist()
    onChange(true)
  }, [loadChecklist, onChange])

  const completedScan = checklist?.scan ?? null
  const stats = useMemo(() => (checklist ? checklistStats(checklist.sections) : null), [checklist])
  const schemaCounts = useMemo(
    () => (schemaState?.pages ? schemaSummary(schemaState.pages) : null),
    [schemaState]
  )

  // Zonder voltooide scan (of op slot) is alleen de checklist beschikbaar.
  const tab: GeoTabKey = completedScan && !locked ? storedTab : "checklist"

  function selectTab(next: GeoTabKey) {
    if (next === "checklist") setChecklistFocus(null)
    if (next === "schema") setSchemaFocus(null)
    setTab(next)
  }

  function openChecklist(focus: GeoChecklistFocus | null) {
    setChecklistFocus((current) => ({
      section: focus?.section ?? null,
      group: focus?.group ?? null,
      nonce: (current?.nonce ?? 0) + 1,
    }))
    setTab("checklist")
  }

  function openSchema(focus: SchemaTabFocus | null) {
    setSchemaFocus(focus)
    setTab("schema")
  }

  // Datums van de nulmetingen: waar de scan op bouwt, de laatste voltooide en een eventuele nieuwere.
  const sourceNulmeting = completedScan ? nulmetingen?.find((s) => s.id === completedScan.source_scan_id) : undefined
  const sourceDate = sourceNulmeting ? shortDate(sourceNulmeting.completed_at ?? sourceNulmeting.created_at) : null
  const lastDone = nulmetingen?.find((s) => s.status === "completed")
  const newest = nulmetingen?.find((s) => s.status !== "failed" && s.status !== "canceled")
  const stale =
    completedScan && newest && completedScan.source_scan_id !== newest.id
      ? { newerDate: shortDate(newest.completed_at ?? newest.created_at) }
      : null

  const reportForScan = report && completedScan && report.id === completedScan.id ? report : null
  const noScanNotice = !completedScan ? (
    <p className="text-[13px] text-muted-foreground">
      {locked
        ? "De automatische punten worden gecontroleerd na de nulmeting en de GEO-scan; handmatige punten kun je nu al afvinken."
        : "Nog geen GEO-scan. Start een scan om de automatische punten te laten controleren; handmatige punten kun je nu al afvinken."}
    </p>
  ) : undefined

  return (
    <div className="space-y-5">
      {!locked && (
        <GeoScanRegel
          latest={latest}
          completedScan={completedScan}
          isWebshop={checklist ? checklist.is_webshop : null}
          sourceDate={sourceDate}
          stale={stale}
          warnings={reportForScan?.warnings ?? []}
          busy={busy}
          error={error}
          pollingFailed={pollingFailed}
          csvHref={completedScan ? `${API_BASE}/scans/${completedScan.id}/export?kind=checklist` : null}
          printHref={`/dashboard/livegang/seo-geo/${customerId}/checklist/print`}
          onNewScan={() => setDialogOpen(true)}
          onCancel={() => void cancelScan()}
          onDelete={() => void deleteScan()}
        />
      )}
      {locked && error && <p role="alert" className="text-[13px] text-red-700 dark:text-red-400">{error}</p>}

      {checklist && stats && (
        <>
          {!locked && (
            <PanelTabs
              tabs={GEO_TABS.map((t) => ({
                key: t.key,
                label: t.label,
                disabled: t.key !== "checklist" && !completedScan,
                count: t.key === "checklist" ? stats.open : t.key === "schema" ? (schemaCounts?.missing ?? null) : null,
              }))}
              active={tab}
              onSelect={selectTab}
            />
          )}

          {tab === "overview" && completedScan && (
            <GeoOverviewTab
              checklist={checklist}
              stats={stats}
              report={reportForScan}
              schemaPages={schemaState?.pages ?? null}
              siteName={checklist.base_url ? hostOf(checklist.base_url) : checklist.customer_name}
              aiVisibilityHref={customerHref("aiZichtbaarheid", customerId)}
              onOpenChecklist={openChecklist}
              onOpenSchema={openSchema}
              onChangeWebshop={() => setDialogOpen(true)}
            />
          )}

          {tab === "checklist" && (
            <ChecklistView
              checklist={checklist}
              customerId={customerId}
              onChanged={onChecklistChanged}
              phase1Href={(group) => phase1IssuesHref(customerId, group)}
              focus={checklistFocus}
              notice={noScanNotice}
            />
          )}

          {tab === "schema" && completedScan && sourceScanId && (
            <SchemaTab
              geoScanId={completedScan.id}
              sourceScanId={sourceScanId}
              pages={schemaState?.pages ?? null}
              total={schemaState?.total ?? 0}
              loadError={schemaState?.error ?? null}
              updatePages={updateSchemaPages}
              onChanged={onChecklistChanged}
              focus={schemaFocus}
            />
          )}
        </>
      )}

      {!locked && (
        <GeoNewScanDialog
          key={dialogOpen ? "open" : "closed"}
          open={dialogOpen}
          onOpenChange={setDialogOpen}
          busy={busy}
          checklist={checklist}
          nulmetingDate={lastDone ? shortDate(lastDone.completed_at ?? lastDone.created_at) : null}
          onStart={startScan}
        />
      )}
    </div>
  )
}
