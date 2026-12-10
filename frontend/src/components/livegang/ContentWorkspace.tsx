"use client"

import { useSearchParams } from "next/navigation"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"

import { ContentGapTab } from "@/components/livegang/ContentGapTab"
import { ContentPagesTab } from "@/components/livegang/ContentPagesTab"
import { checklistStats } from "@/components/livegang/scan/checklist-logic"
import { ChecklistView, type ChecklistItemAction } from "@/components/livegang/scan/ChecklistView"
import {
  contentItems,
  GAP_TYPE_LABELS,
  isAnalysisBusy,
  NEW_CONTENT_SECTION,
  type ContentChecklistFocus,
  type ContentGapFocus,
  type ContentPagesFocus,
  type PagesFilter,
} from "@/components/livegang/scan/content-logic"
import { ContentItemPages, ContentItemSuggestions } from "@/components/livegang/scan/ContentItemPanel"
import { ContentOverviewTab } from "@/components/livegang/scan/ContentOverviewTab"
import { ContentScanRegel, type AnalysisProgress } from "@/components/livegang/scan/ContentScanRegel"
import { shortDate } from "@/components/livegang/scan/GeoScanRegel"
import { isActive, PanelTabs } from "@/components/livegang/shared"
import {
  API_BASE,
  apiFetch,
  phase1IssuesHref,
  syncMondayLinks,
  type ChecklistItem,
  type ContentChecklist,
  type ContentPage,
  type ContentSuggestion,
  type LaunchScan,
  type LaunchScanDetail,
} from "@/lib/launch-checklist"
import { usePolling } from "@/hooks/use-polling"
import { writeUrlParams } from "@/lib/url-state"

const TABS = [
  { key: "overview", label: "Overzicht" },
  { key: "checklist", label: "Checklist" },
  { key: "pages", label: "Pagina's" },
  { key: "new", label: "Nieuwe content" },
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

/** Gegevens die bij één scan horen; bij een andere scan tellen ze niet meer. */
type ScanData<T> = { scanId: string; value: T | null; error: string | null }

/** Pagina's van de lopende AI-analyse (ook die al klaar zijn), om de voortgang te tellen. */
type AnalysisRun = { scanId: string; ids: Set<string> }

/**
 * Fase 3 · Content & onpage: scanregel, tabs Overzicht / Checklist / Pagina's / Nieuwe content. Met `locked`
 * (fase 2 nog niet afgerond) alleen de Checklist, zonder scanregel: de punten zijn dan al te bekijken en af te vinken.
 */
export function ContentWorkspace({
  customerId,
  onChange,
  locked = false,
}: {
  customerId: string
  /** Fasestatus verversen; `true` = ook de aantallen in de fasebalk meteen (na een wijziging in de Checklist). */
  onChange: (counts?: boolean) => void
  locked?: boolean
}) {
  const [checklist, setChecklist] = useState<ContentChecklist | null>(null)
  // undefined = nog aan het laden; null = nog nooit gescand.
  const [latest, setLatest] = useState<LaunchScanDetail | null | undefined>(undefined)
  const [report, setReport] = useState<LaunchScanDetail | null>(null)
  const [nulmetingen, setNulmetingen] = useState<LaunchScan[] | null>(null)
  const [pagesState, setPagesState] = useState<ScanData<ContentPage[]> | null>(null)
  const [gapState, setGapState] = useState<ScanData<ContentSuggestion[]> | null>(null)
  const [run, setRun] = useState<AnalysisRun | null>(null)

  // Tabblad uit het adres van de router: bij navigeren binnen de app staat window.location
  // tijdens de eerste render nog op het vorige adres.
  const searchParams = useSearchParams()
  const [fromUrl] = useState(() => tabFromUrl(searchParams.get("tab")))
  const [storedTab, setTabState] = useState<TabKey>(fromUrl.tab)
  const [checklistFocus, setChecklistFocus] = useState<(ContentChecklistFocus & { nonce: number }) | null>(null)
  const [pagesFocus, setPagesFocus] = useState<ContentPagesFocus | null>(null)
  const [gapFocus, setGapFocus] = useState<ContentGapFocus | null>(null)

  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // Verhoogt na elke afgeronde scan/analyse, zodat pagina's en voorstellen opnieuw geladen worden.
  const [refreshKey, setRefreshKey] = useState(0)
  const reportKeyRef = useRef<string | null>(null)
  const nonceRef = useRef(0)

  // Oude `?tab=`-waarde omgezet: het adres één keer bijwerken.
  useEffect(() => {
    if (fromUrl.rewrite) writeUrlParams({ tab: fromUrl.tab })
  }, [fromUrl])

  const setTab = (next: TabKey) => {
    setTabState(next)
    writeUrlParams({ tab: next })
  }

  const loadChecklist = useCallback(async () => {
    const data = await apiFetch<ContentChecklist>(`/customers/${customerId}/content-checklist`)
    setChecklist(data)
    // Rapport, meldingen en tokens horen bij de scan en wijzigen na elke AI-analyse.
    const key = data.scan ? `${data.scan.id}:${data.scan.updated_at}` : null
    if (key === null) {
      reportKeyRef.current = null
      setReport(null)
    } else if (reportKeyRef.current !== key) {
      const detail = await apiFetch<LaunchScanDetail>(`/scans/${data.scan!.id}`)
      reportKeyRef.current = key
      setReport(detail)
    }
    return data
  }, [customerId])

  const loadLatest = useCallback(async () => {
    const result = await apiFetch<{ items: LaunchScan[] }>(
      `/scans?customer_website_id=${encodeURIComponent(customerId)}&phase=3&limit=20`
    )
    const first = result.items.find((s) => s.phase === 3)
    const detail = first ? await apiFetch<LaunchScanDetail>(`/scans/${first.id}`) : null
    setLatest(detail)
    return detail
  }, [customerId])

  /** Nulmetingen van de klant: datum van de bron en of de scan op een oudere nulmeting bouwt. */
  const loadNulmetingen = useCallback(async () => {
    const result = await apiFetch<{ items: LaunchScan[] }>(
      `/scans?customer_website_id=${encodeURIComponent(customerId)}&phase=1&limit=20`
    )
    setNulmetingen(result.items.filter((s) => (s.phase ?? 1) === 1))
  }, [customerId])

  const loadPages = useCallback(async (scanId: string) => {
    const data = await apiFetch<{ items: ContentPage[] }>(`/scans/${scanId}/content-pages`)
    setPagesState({ scanId, value: data.items, error: null })
    return data.items
  }, [])

  const loadGap = useCallback(async (scanId: string) => {
    const data = await apiFetch<{ items: ContentSuggestion[] }>(`/scans/${scanId}/suggestions?scope=new`)
    setGapState({ scanId, value: data.items, error: null })
  }, [])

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

  const scan = checklist?.scan ?? null
  const scanId = locked ? null : (scan?.id ?? null)

  // Pagina's en voorstellen voor nieuwe content van de scan: opnieuw bij een andere scan en na elke analyse.
  useEffect(() => {
    if (!scanId) return
    loadPages(scanId).catch((err: Error) => setPagesState({ scanId, value: null, error: err.message }))
    loadGap(scanId).catch((err: Error) => setGapState({ scanId, value: null, error: err.message }))
  }, [scanId, refreshKey, loadPages, loadGap])

  const pagesData = scanId && pagesState?.scanId === scanId ? pagesState : null
  const gapData = scanId && gapState?.scanId === scanId ? gapState : null
  const pages = pagesData?.value ?? null
  const gapSuggestions = gapData?.value ?? null

  const running = latest ? isActive(latest.status) : false
  // De AI-analyse draait op de al voltooide scan: de resultaten blijven zichtbaar.
  const analysing = running && latest?.status === "analyzing" && latest.id === scan?.id
  const scanning = running && !analysing

  /** Pagina's die in de wachtrij staan of geanalyseerd worden bij de lopende analyse optellen. */
  const trackRun = useCallback((id: string, items: ContentPage[]) => {
    const busyIds = items.filter(isAnalysisBusy).map((p) => p.id)
    setRun((current) => {
      if (current?.scanId === id && busyIds.every((pid) => current.ids.has(pid))) return current
      const ids = new Set(current?.scanId === id ? current.ids : [])
      busyIds.forEach((pid) => ids.add(pid))
      return { scanId: id, ids }
    })
  }, [])

  // Pollen zolang de scan of de AI-analyse loopt; tijdens de analyse ook de pagina's; daarna alles verversen.
  const { failing: pollingFailed } = usePolling(
    async () => {
      const next = await loadLatest()
      if (next && isActive(next.status)) {
        if (next.status === "analyzing" && scanId && next.id === scanId) trackRun(scanId, await loadPages(scanId))
        return
      }
      await loadChecklist()
      setRefreshKey((k) => k + 1)
      onChange()
    },
    !!latest && isActive(latest.status),
    3000
  )

  async function perform(action: () => Promise<unknown>) {
    setBusy(true)
    setError(null)
    try {
      await action()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const startScan = () =>
    perform(async () => {
      if (
        scan &&
        !window.confirm(
          "Opnieuw scannen? De site wordt opnieuw opgehaald en de checklist begint met een nieuwe scan. " +
            "AI-voorstellen van de huidige scan worden niet meegenomen; handmatige afvinkstatussen blijven bewaard."
        )
      )
        return
      await apiFetch<LaunchScanDetail>(`/customers/${customerId}/content-scans`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      })
      await loadLatest()
      onChange()
    })

  const cancelScan = () =>
    perform(async () => {
      if (!latest) return
      await apiFetch(`/scans/${latest.id}/cancel`, { method: "POST" })
      await Promise.all([loadLatest(), loadChecklist()])
      setRefreshKey((k) => k + 1)
      onChange()
    })

  const deleteScan = () =>
    perform(async () => {
      if (!latest || !window.confirm("Deze content-scan verwijderen? Handmatige afvinkstatussen blijven bewaard.")) return
      await apiFetch(`/scans/${latest.id}`, { method: "DELETE" })
      await Promise.all([loadLatest(), loadChecklist()])
      onChange()
    })

  // Geen try/catch: de aanroepende tab toont de foutmelding.
  const startAnalysis = useCallback(
    async (pageIds: string[], runGap: boolean) => {
      if (!scanId) return
      await apiFetch<LaunchScanDetail>(`/scans/${scanId}/content-analysis`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ page_ids: pageIds, run_gap: runGap }),
      })
      setRun({ scanId, ids: new Set(pageIds) })
      await Promise.all([loadLatest(), loadPages(scanId)])
    },
    [scanId, loadLatest, loadPages]
  )

  /** Na een wijziging in de Checklist of aan een voorstel: opnieuw laden en de aantallen in de fasebalk verversen. */
  const onChecklistChanged = useCallback(async () => {
    await loadChecklist()
    onChange(true)
  }, [loadChecklist, onChange])

  /** Na een wijziging in het paneel van een pagina: pagina's (open voorstellen) en checklist verversen. */
  const onPagesChanged = useCallback(() => {
    if (scanId) void loadPages(scanId).catch(() => {})
    void onChecklistChanged().catch(() => {})
  }, [scanId, loadPages, onChecklistChanged])

  const onGapUpdated = useCallback(
    (next: ContentSuggestion) => {
      setGapState((current) =>
        current?.value ? { ...current, value: current.value.map((s) => (s.id === next.id ? next : s)) } : current
      )
      void onChecklistChanged().catch(() => {})
    },
    [onChecklistChanged]
  )

  const stats = useMemo(() => (checklist ? checklistStats(checklist.sections) : null), [checklist])
  const items = useMemo(() => (checklist ? contentItems(checklist.sections) : []), [checklist])

  // Zonder voltooide scan, tijdens een nieuwe scan of op slot is alleen de Checklist beschikbaar.
  const tab: TabKey = scan && !locked && !scanning ? storedTab : "checklist"

  function nextNonce() {
    nonceRef.current += 1
    return nonceRef.current
  }

  // Zelf een tab kiezen: zonder het filter van een eerdere sprong.
  function selectTab(next: TabKey) {
    if (next === "checklist") setChecklistFocus(null)
    if (next === "pages") setPagesFocus(null)
    if (next === "new") setGapFocus(null)
    setTab(next)
  }

  function openChecklist(focus: ContentChecklistFocus | null) {
    setChecklistFocus({ section: focus?.section ?? null, group: focus?.group ?? null, nonce: nextNonce() })
    setTab("checklist")
  }

  function openPages(focus: Omit<ContentPagesFocus, "nonce">) {
    setPagesFocus({ ...focus, nonce: nextNonce() })
    setTab("pages")
  }

  function openNew(focus: Omit<ContentGapFocus, "nonce">) {
    setGapFocus({ ...focus, nonce: nextNonce() })
    setTab("new")
  }

  function sectionOf(item: ChecklistItem): string | undefined {
    return checklist?.sections.find((s) => s.items.some((i) => i.key === item.key))?.key
  }

  // Vanuit een checklistpunt (menu ⋯ en paneel) naar de plek waar de pagina's of voorstellen staan.
  function itemAction(item: ChecklistItem): ChecklistItemAction | null {
    if (!scan || locked || scanning || item.mode === "manual") return null
    const details = (item.auto?.details ?? {}) as { suggestions?: number; with_problems?: number }
    if (sectionOf(item) === NEW_CONTENT_SECTION) {
      return {
        label: details.suggestions ? `Bekijk ${details.suggestions} voorstellen` : "Naar Nieuwe content",
        onClick: () => openNew({ item: item.key }),
      }
    }
    if (!details.with_problems) return null
    return {
      label: "Bekijk de pagina's",
      onClick: () => openPages({ item: item.key }),
    }
  }

  // Paneel van een checklistpunt: de pagina's of voorstellen met dit punt.
  function itemDetails(item: ChecklistItem): React.ReactNode {
    if (!scan || locked || scanning || item.mode === "manual") return undefined
    if (sectionOf(item) === NEW_CONTENT_SECTION) {
      if (!(item.key in GAP_TYPE_LABELS)) return undefined
      return (
        <ContentItemSuggestions
          itemKey={item.key}
          suggestions={gapSuggestions}
          gapAnalysed={Boolean(checklist?.gap_analyzed_at)}
          onOpenSuggestion={(id) => openNew({ item: item.key, suggestionId: id })}
          onOpenAll={() => openNew({ item: item.key })}
        />
      )
    }
    // Punten die niet per pagina gelden (bijv. titels uit fase 1 opnieuw controleren): het bewijs van de scan.
    if (pages && !pages.some((p) => p.checks[item.key])) return undefined
    return (
      <ContentItemPages
        itemKey={item.key}
        pages={pages}
        onOpenPage={(pageId) => openPages({ item: item.key, pageId })}
        onOpenAll={() => openPages({ item: item.key })}
      />
    )
  }

  // Datums van de nulmetingen: waar de scan op bouwt en een eventuele nieuwere.
  const sourceNulmeting = scan ? nulmetingen?.find((s) => s.id === scan.source_scan_id) : undefined
  const sourceDate = sourceNulmeting ? shortDate(sourceNulmeting.completed_at ?? sourceNulmeting.created_at) : null
  const newest = nulmetingen?.find((s) => s.status !== "failed" && s.status !== "canceled")
  const stale =
    scan && newest && scan.source_scan_id !== newest.id ? { newerDate: shortDate(newest.completed_at ?? newest.created_at) } : null

  const analysis: AnalysisProgress = useMemo(() => {
    const pending = pages?.filter(isAnalysisBusy).length ?? 0
    if (!pages || !run || run.scanId !== scanId) return { total: 0, done: 0, pending }
    const inRun = pages.filter((p) => run.ids.has(p.id))
    return { total: inRun.length, done: inRun.filter((p) => !isAnalysisBusy(p)).length, pending }
  }, [pages, run, scanId])

  const reportForScan = report && scan && report.id === scan.id ? report : null
  const summary = checklist?.summary ?? null
  const gapOpen = gapSuggestions?.filter((s) => s.status === "open").length ?? null

  const noScanNotice = !scan ? (
    <p className="text-[13px] text-muted-foreground">
      {locked
        ? "De automatische punten worden gecontroleerd na de content-scan; handmatige punten kun je nu al afvinken."
        : "Nog geen content-scan. Start een scan om de automatische punten te laten controleren; handmatige punten kun je nu al afvinken."}
    </p>
  ) : undefined

  return (
    <div className="space-y-5">
      {!locked && (
        <ContentScanRegel
          latest={latest}
          completedScan={scan}
          analysing={analysing}
          analysis={analysis}
          pagesFetched={summary?.pages_fetched ?? null}
          pagesAnalysed={summary?.pages_analysed ?? null}
          sourceDate={sourceDate}
          stale={stale}
          warnings={reportForScan?.warnings ?? []}
          busy={busy}
          error={error}
          pollingFailed={pollingFailed}
          checklistCsvHref={scan ? `${API_BASE}/scans/${scan.id}/export?kind=checklist` : null}
          suggestionsCsvHref={scan ? `${API_BASE}/scans/${scan.id}/export?kind=suggestions` : null}
          printHref={`/dashboard/livegang/seo-geo/${customerId}/checklist/print?fase=3`}
          onNewScan={() => void startScan()}
          onCancel={() => void cancelScan()}
          onDelete={() => void deleteScan()}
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
                disabled: t.key !== "checklist" && (!scan || scanning),
                count:
                  t.key === "checklist"
                    ? stats.open
                    : t.key === "pages"
                      ? (summary?.pages_with_problems ?? null)
                      : t.key === "new"
                        ? gapOpen
                        : null,
              }))}
              active={tab}
              onSelect={selectTab}
            />
          )}

          {tab === "overview" && scan && (
            <ContentOverviewTab
              checklist={checklist}
              stats={stats}
              items={items}
              pages={pages}
              gapSuggestions={gapSuggestions}
              report={reportForScan}
              onOpenChecklist={openChecklist}
              onOpenPages={(filter: PagesFilter) => openPages({ filter })}
              onOpenNew={(item) => openNew({ item })}
            />
          )}

          {tab === "checklist" && (
            <ChecklistView
              checklist={checklist}
              customerId={customerId}
              path="content-checklist"
              itemAction={itemAction}
              itemDetails={itemDetails}
              phase1Href={(group) => phase1IssuesHref(customerId, group)}
              onChanged={onChecklistChanged}
              focus={checklistFocus}
              notice={noScanNotice}
            />
          )}

          {tab === "pages" && scan && (
            <ContentPagesTab
              key={scan.id}
              scanId={scan.id}
              customerId={customerId}
              pages={pages}
              loadError={pagesData?.error ?? null}
              items={items}
              analysing={running}
              gapAnalysed={Boolean(checklist.gap_analyzed_at)}
              maxPages={checklist.max_pages_per_analysis}
              focus={pagesFocus}
              onStart={startAnalysis}
              onChanged={onPagesChanged}
            />
          )}

          {tab === "new" && scan && (
            <ContentGapTab
              key={scan.id}
              suggestions={gapSuggestions}
              loadError={gapData?.error ?? null}
              items={items}
              analysed={Boolean(checklist.gap_analyzed_at)}
              analysing={running}
              focus={gapFocus}
              onRun={() => startAnalysis([], true)}
              onUpdated={onGapUpdated}
            />
          )}
        </>
      )}
    </div>
  )
}
