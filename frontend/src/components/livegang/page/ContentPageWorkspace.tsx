"use client"

import { ExternalLink, Lock, RefreshCw } from "lucide-react"
import Link from "next/link"
import { useSearchParams } from "next/navigation"
import { useCallback, useEffect, useMemo, useState } from "react"

import { Button } from "@/components/ui/button"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { phaseLockReason, useScanHeader, useScanPhases } from "@/components/livegang/LaunchScanWorkspace"
import { PageCompetitorsTab } from "@/components/livegang/page/PageCompetitorsTab"
import { PageIssuesTab } from "@/components/livegang/page/PageIssuesTab"
import { PageOverviewTab } from "@/components/livegang/page/PageOverviewTab"
import { PageRegel } from "@/components/livegang/page/PageRegel"
import { PageRewriteTab } from "@/components/livegang/page/PageRewriteTab"
import { displayUrl } from "@/components/livegang/page/page-logic"
import { contentItems, isAnalysisBusy } from "@/components/livegang/scan/content-logic"
import { splitIssueKeys } from "@/components/livegang/scan/content-page-parts"
import { Card } from "@/components/livegang/scan/ui"
import { PanelTabs, PollingFailedNotice } from "@/components/livegang/shared"
import { setDomainExcluded } from "@/lib/competitor-monitor"
import {
  contentPageHref,
  fetchContentPage,
  fetchPageCompetitors,
  fetchPagePerformance,
  fetchPageSections,
  isInsightRunning,
  isJobRunning,
  startNewSection,
  startPageCompetitors,
  startRewrite,
  type ContentPageFull,
  type PageCompetitors,
  type PagePerformance,
  type PageSections,
  type PageTab,
} from "@/lib/content-page"
import {
  apiFetch,
  type ContentChecklist,
  type ContentPageDetail,
  type ContentSuggestion,
  type LaunchScanDetail,
} from "@/lib/launch-checklist"
import { seoGeoSectionHref, seoGeoSlugForPhase } from "@/lib/seo-geo-sections"
import { usePolling } from "@/hooks/use-polling"
import { pickUrlChoice, writeUrlParams } from "@/lib/url-state"

const TABS: { key: PageTab; label: string }[] = [
  { key: "overzicht", label: "Overzicht" },
  { key: "verbeterpunten", label: "Verbeterpunten" },
  { key: "concurrenten", label: "Concurrenten" },
  { key: "verbeteren", label: "Verbeteren" },
]
const TAB_KEYS = TABS.map((t) => t.key)

/** Gegevens die los laden; `error` alleen als ophalen mislukte. */
type Loaded<T> = { value: T | null; error: string | null }
const EMPTY = { value: null, error: null }

/**
 * Fase 3 › Pagina's › één URL: paginaregel en de tabs Overzicht, Verbeterpunten, Concurrenten en Verbeteren.
 * De kop van de scan toont het pad, de volledige URL en "Open pagina" (`useScanHeader`).
 */
export function ContentPageWorkspace({ pageId }: { pageId: string }) {
  const { customerId, done, scans, refreshPhases } = useScanPhases()
  const lockReason = phaseLockReason(3, done)

  const searchParams = useSearchParams()
  const [tab, setTabState] = useState<PageTab>(() => pickUrlChoice(searchParams.get("tab"), TAB_KEYS, "overzicht"))
  const [focusItem] = useState<string | null>(() => searchParams.get("punt"))

  const [detail, setDetail] = useState<ContentPageFull | null>(null)
  const [detailError, setDetailError] = useState<string | null>(null)
  const [checklist, setChecklist] = useState<ContentChecklist | null>(null)
  const [performance, setPerformance] = useState<Loaded<PagePerformance>>(EMPTY)
  const [competitors, setCompetitors] = useState<Loaded<PageCompetitors>>(EMPTY)
  const [sections, setSections] = useState<Loaded<PageSections>>(EMPTY)
  const [analyseError, setAnalyseError] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)
  const [reloadKey, setReloadKey] = useState(0)

  const setTab = useCallback((next: PageTab) => {
    setTabState(next)
    writeUrlParams({ tab: next === "overzicht" ? null : next, punt: null })
  }, [])

  const loadDetail = useCallback(async () => {
    const data = await fetchContentPage(pageId)
    setDetail(data)
    setDetailError(null)
    return data
  }, [pageId])

  const loadCompetitors = useCallback(async () => {
    const value = await fetchPageCompetitors(pageId)
    setCompetitors({ value, error: null })
    return value
  }, [pageId])

  const loadSections = useCallback(async () => {
    const value = await fetchPageSections(pageId)
    setSections({ value, error: null })
    return value
  }, [pageId])

  useEffect(() => {
    if (lockReason) return
    loadDetail().catch((err: Error) => setDetailError(err.message))
    apiFetch<ContentChecklist>(`/customers/${customerId}/content-checklist`)
      .then(setChecklist)
      .catch(() => setChecklist(null))
    fetchPagePerformance(pageId)
      .then((value) => setPerformance({ value, error: null }))
      .catch((err: Error) => setPerformance({ value: null, error: err.message }))
    loadCompetitors().catch((err: Error) => setCompetitors({ value: null, error: err.message }))
    loadSections().catch((err: Error) => setSections({ value: null, error: err.message }))
  }, [lockReason, customerId, pageId, reloadKey, loadDetail, loadCompetitors, loadSections])

  // --- Pollen zolang er iets loopt -----------------------------------------------------------------

  const analysisBusy = !!detail && isAnalysisBusy(detail)
  const detailPoll = usePolling(
    async () => {
      const next = await loadDetail()
      if (!isAnalysisBusy(next)) refreshPhases(true)
    },
    analysisBusy,
    3000
  )
  const competitorsPoll = usePolling(
    async () => {
      const next = await loadCompetitors()
      // Klaar: de onderwerpen tellen mee voor de voorstellen van nieuwe secties.
      if (!isInsightRunning(next.status)) void loadSections().catch(() => {})
    },
    isInsightRunning(competitors.value?.status),
    5000
  )
  const sectionsPoll = usePolling(
    async () => {
      const next = await loadSections()
      if (!isJobRunning(next.job)) refreshPhases(true)
    },
    isJobRunning(sections.value?.job),
    3000
  )
  const pollingFailed = detailPoll.failing || competitorsPoll.failing || sectionsPoll.failing

  // --- Kop van de scan -----------------------------------------------------------------------------

  const contentHref = seoGeoSectionHref(customerId, "content")
  const header = useMemo(
    () => ({
      crumbs: [
        { label: "Content", href: contentHref },
        { label: "Pagina's", href: `${contentHref}?tab=pages` },
      ],
      title: detail?.path ?? (detailError ? "Pagina" : "Pagina laden…"),
      subtitle: detail ? (
        <a
          href={detail.url}
          target="_blank"
          rel="noreferrer noopener"
          className="inline-flex max-w-full items-center gap-1 underline-offset-4 hover:text-foreground hover:underline"
        >
          <span className="truncate">{displayUrl(detail.url)}</span>
          <ExternalLink className="size-3.5 shrink-0" aria-hidden="true" />
          <span className="sr-only">(opent in een nieuw tabblad)</span>
        </a>
      ) : (
        " "
      ),
      actions: detail ? (
        <Button variant="outline" asChild>
          <a href={detail.url} target="_blank" rel="noreferrer noopener">
            Open pagina
          </a>
        </Button>
      ) : null,
    }),
    [contentHref, detail, detailError]
  )
  useScanHeader(header)

  // --- Acties --------------------------------------------------------------------------------------

  const scanBusy = scans[3].running
  const items = useMemo(() => (checklist ? contentItems(checklist.sections) : []), [checklist])

  /** Na een wijziging aan een voorstel: de aantallen in de fasebalk verversen. */
  const onSuggestionChanged = useCallback(
    (next: ContentSuggestion) => {
      setDetail((current) =>
        current ? { ...current, suggestions: current.suggestions.map((s) => (s.id === next.id ? next : s)) } : current
      )
      setSections((current) => {
        if (!current.value) return current
        const swap = (s: ContentSuggestion | null) => (s && s.id === next.id ? next : s)
        return {
          ...current,
          value: {
            ...current.value,
            sections: current.value.sections.map((sec) => ({ ...sec, suggestion: swap(sec.suggestion) })),
            new_sections: current.value.new_sections.map((sec) => ({ ...sec, suggestion: swap(sec.suggestion) })),
          },
        }
      })
      refreshPhases(true)
    },
    [refreshPhases]
  )

  /** Focuszoekwoord gewijzigd: de vergelijking hoort bij het nieuwe zoekwoord. */
  const onKeywordSaved = useCallback(
    (next: ContentPageDetail) => {
      setDetail((current) => (current ? { ...current, ...next } : current))
      void loadCompetitors().catch(() => {})
      void fetchPagePerformance(pageId)
        .then((value) => setPerformance({ value, error: null }))
        .catch(() => {})
      refreshPhases(true)
    },
    [loadCompetitors, pageId, refreshPhases]
  )

  async function analyse() {
    if (!detail) return
    const question =
      "Deze pagina door de AI-agents laten analyseren?" +
      (detail.analysis_status === "done" ? "\n\nDe pagina is al geanalyseerd: open voorstellen worden vervangen." : "")
    if (!window.confirm(question)) return
    setStarting(true)
    setAnalyseError(null)
    try {
      await apiFetch<LaunchScanDetail>(`/scans/${detail.scan_id}/content-analysis`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ page_ids: [detail.id], run_gap: false }),
      })
      await loadDetail()
      refreshPhases()
    } catch (err) {
      setAnalyseError((err as Error).message)
    } finally {
      setStarting(false)
    }
  }

  /** Vergelijking met de top 10 starten; gooit bij een fout (de tab toont hem). */
  const runCompetitors = useCallback(
    async (fresh = false) => {
      const next = await startPageCompetitors(pageId, fresh)
      setCompetitors({ value: next, error: null })
    },
    [pageId]
  )

  /** "Geen concurrent" / "Toch concurrent": de gedeelde lijst van Monitoring en Zoekwoorden › Concurrenten. */
  const setExcluded = useCallback(
    async (domain: string, excluded: boolean) => {
      await setDomainExcluded(customerId, domain, excluded)
      await loadCompetitors()
    },
    [customerId, loadCompetitors]
  )

  const rewrite = useCallback(
    async (keys: string[] | "all", instruction?: string) => {
      const { job } = await startRewrite(pageId, keys, instruction)
      setSections((current) => (current.value ? { ...current, value: { ...current.value, job } } : current))
      await loadSections()
    },
    [pageId, loadSections]
  )

  const newSection = useCallback(
    async (topic: string) => {
      const { job } = await startNewSection(pageId, topic)
      setSections((current) => (current.value ? { ...current, value: { ...current.value, job } } : current))
      await loadSections()
    },
    [pageId, loadSections]
  )

  /** "Schrijf sectie" op Concurrenten: de nieuwe sectie starten en dan naar Verbeteren (een fout blijft op Concurrenten). */
  const writeSectionFromTopic = useCallback(
    async (topic: string) => {
      await newSection(topic)
      setTab("verbeteren")
    },
    [newSection, setTab]
  )

  // --- Weergave ------------------------------------------------------------------------------------

  if (lockReason) {
    return (
      <Card className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <div className="min-w-0 flex-1 space-y-0.5">
          <h2 className="flex items-center gap-2 text-[15px] font-semibold">
            <Lock className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
            Fase 3 zit nog op slot
          </h2>
          <p className="text-[13px] text-muted-foreground">{lockReason}</p>
        </div>
        <Button variant="outline" asChild>
          <Link href={seoGeoSectionHref(customerId, seoGeoSlugForPhase(2))}>Naar fase 2: GEO-checklist</Link>
        </Button>
      </Card>
    )
  }

  if (!detail) {
    return detailError ? (
      <Notice
        tone="red"
        action={
          <Button size="sm" variant="outline" onClick={() => setReloadKey((n) => n + 1)}>
            <RefreshCw aria-hidden="true" /> Opnieuw proberen
          </Button>
        }
      >
        Deze pagina kon niet worden geladen. ({detailError})
      </Notice>
    ) : (
      <div className="space-y-5" aria-busy="true">
        <div className="h-[86px] animate-pulse rounded-xl border bg-card" />
        <div className="h-10 w-96 max-w-full animate-pulse rounded-full border bg-card" />
        <div className="h-64 animate-pulse rounded-xl border bg-card" />
      </div>
    )
  }

  if (detail.customer_id && detail.customer_id !== customerId) {
    return (
      <Notice tone="amber">
        Deze pagina hoort bij een andere klant.{" "}
        <Link className="font-medium underline" href={contentPageHref(detail.customer_id, detail.id)}>
          Open hem bij die klant
        </Link>
      </Notice>
    )
  }

  const issueCount = splitIssueKeys(detail, items, null).todo.length

  return (
    <div className="space-y-5">
      {!detail.is_latest && (
        <Notice
          tone="amber"
          action={
            detail.latest_page_id ? (
              <Button size="sm" variant="outline" asChild>
                <Link href={contentPageHref(customerId, detail.latest_page_id, { tab })}>Naar de nieuwste scan</Link>
              </Button>
            ) : undefined
          }
        >
          {detail.latest_page_id
            ? "Deze pagina hoort bij een oudere content-scan. De nieuwste scan heeft nieuwere cijfers en verbeterpunten."
            : "Deze pagina hoort bij een oudere content-scan en staat niet in de nieuwste scan."}
        </Notice>
      )}

      <PageRegel
        detail={detail}
        performance={performance.value}
        analysing={analysisBusy}
        starting={starting}
        scanBusy={scanBusy}
        error={analyseError}
        customerId={customerId}
        onKeywordSaved={onKeywordSaved}
        onAnalyse={() => void analyse()}
      />
      <PollingFailedNotice failing={pollingFailed} />

      <PanelTabs
        tabs={TABS.map((t) => ({
          key: t.key,
          label: t.label,
          count: t.key === "verbeterpunten" ? issueCount : null,
        }))}
        active={tab}
        onSelect={setTab}
      />

      {tab === "overzicht" && (
        <PageOverviewTab
          detail={detail}
          items={items}
          performance={performance}
          competitors={competitors.value}
          sections={sections.value}
          onOpenTab={setTab}
        />
      )}
      {tab === "verbeterpunten" && (
        <PageIssuesTab
          detail={detail}
          items={items}
          focusItem={focusItem}
          analysing={analysisBusy}
          starting={starting}
          scanBusy={scanBusy}
          customerId={customerId}
          onAnalyse={() => void analyse()}
          onSuggestionChanged={onSuggestionChanged}
        />
      )}
      {tab === "concurrenten" && (
        <PageCompetitorsTab
          detail={detail}
          customerId={customerId}
          competitors={competitors}
          sections={sections.value}
          analysing={analysisBusy || starting}
          onKeywordSaved={onKeywordSaved}
          onAnalyse={() => void analyse()}
          onRun={runCompetitors}
          onSetExcluded={setExcluded}
          onWriteSection={writeSectionFromTopic}
        />
      )}
      {tab === "verbeteren" && (
        <PageRewriteTab
          detail={detail}
          customerId={customerId}
          sections={sections}
          competitors={competitors.value}
          onRewrite={rewrite}
          onNewSection={newSection}
          onSuggestionChanged={onSuggestionChanged}
          onOpenTab={setTab}
        />
      )}
    </div>
  )
}
