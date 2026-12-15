"use client"

import { RefreshCw } from "lucide-react"
import { useSearchParams } from "next/navigation"
import { useCallback, useEffect, useMemo, useState } from "react"

import { Button } from "@/components/ui/button"
import type { IssuesFocus } from "@/components/livegang/scan/contracts"
import type { IssueSheetContext } from "@/components/livegang/scan/IssueSheet"
import {
  changeIndex,
  changeLine,
  changeSentence,
  urlKey,
  type MonitorOpenIssues,
  type SitemapFocus,
} from "@/components/livegang/scan/monitor-logic"
import { MonitorOverviewTab } from "@/components/livegang/scan/MonitorOverviewTab"
import { MonitorRegel } from "@/components/livegang/scan/MonitorRegel"
import { MonitorSitemapTab } from "@/components/livegang/scan/MonitorSitemapTab"
import { Phase1IssuesTab } from "@/components/livegang/scan/Phase1IssuesTab"
import { Card } from "@/components/livegang/scan/ui"
import { PanelTabs } from "@/components/livegang/shared"
import { usePolling } from "@/hooks/use-polling"
import { apiFetch, type LaunchScanIssueList } from "@/lib/launch-checklist"
import {
  fetchSitemapMonitor,
  runSitemapMonitor,
  updateSitemapMonitor,
  type SitemapMonitorStatus,
} from "@/lib/sitemap-monitor"
import { writeUrlParams } from "@/lib/url-state"

const POLL_INTERVAL_MS = 3000
/**
 * Zolang de run niet zichtbaar loopt (wachtrij, sitemap ophalen) wachten we hooguit zo lang
 * op een nieuwe `checked_at`. In een zeldzaam geval slaat de taak de klant over zonder die
 * te verversen; dan stoppen we met wachten in plaats van eindeloos te laden.
 */
const AWAIT_TIMEOUT_MS = 5 * 60 * 1000
/** Zoveel open punten halen we op voor Overzicht (paden en pagina's); de monitor scant per dag weinig pagina's. */
const OPEN_ISSUES_LIMIT = 500

const MONITOR_TABS = [
  { key: "overview", label: "Overzicht" },
  { key: "issues", label: "Actiepunten" },
  { key: "sitemap", label: "Sitemap" },
] as const

type MonitorTabKey = (typeof MONITOR_TABS)[number]["key"]
const TAB_KEYS: readonly string[] = MONITOR_TABS.map((t) => t.key)

function tabFromUrl(value: string | null): MonitorTabKey {
  return value && TAB_KEYS.includes(value) ? (value as MonitorTabKey) : "overview"
}

/** Zin met een punt erachter (behalve als hij al op een leesteken eindigt). */
function sentence(text: string): string {
  const trimmed = text.trim()
  return /[.!?]$/.test(trimmed) ? trimmed : `${trimmed}.`
}

/** "Nu controleren" is aangeklikt: wacht tot `checked_at` afwijkt van `since` en er niets meer loopt. */
type Awaiting = { since: string | null; deadline: number }

/**
 * Monitor · dagelijkse sitemapcontrole: controleregel, tabs Overzicht / Actiepunten / Sitemap.
 * `onChange` ververst de fasebalk (na een afgeronde controle en na een wijziging in Actiepunten).
 */
export function MonitorWorkspace({ customerId, onChange }: { customerId: string; onChange?: () => void }) {
  const [status, setStatus] = useState<SitemapMonitorStatus | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [toggling, setToggling] = useState(false)
  const [starting, setStarting] = useState(false)
  const [awaiting, setAwaiting] = useState<Awaiting | null>(null)
  const [timedOut, setTimedOut] = useState(false)
  // Ophogen na een afgeronde run: de actiepunten (lijst en tellingen) opnieuw laden.
  const [issuesVersion, setIssuesVersion] = useState(0)
  const [loadAttempt, setLoadAttempt] = useState(0)

  // Tabblad uit het adres van de router: bij navigeren binnen de app staat window.location
  // tijdens de eerste render nog op het vorige adres.
  const searchParams = useSearchParams()
  const [tab, setTabState] = useState<MonitorTabKey>(() => tabFromUrl(searchParams.get("tab")))
  const [issuesFocus, setIssuesFocus] = useState<IssuesFocus | null>(null)
  const [sitemapFocus, setSitemapFocus] = useState<SitemapFocus | null>(null)
  // Open punten van de monitor-scan (Overzicht en de tabnaam), per scan; `data` null = ophalen mislukt.
  const [openIssues, setOpenIssues] = useState<{ scanId: string; data: MonitorOpenIssues | null } | null>(null)
  // Ophogen na een wijziging in Actiepunten (status, Monday): de tellingen opnieuw ophalen.
  const [issuesRefresh, setIssuesRefresh] = useState(0)

  useEffect(() => {
    let cancelled = false
    fetchSitemapMonitor(customerId)
      .then((data) => {
        if (cancelled) return
        setStatus(data)
        setLoadError(null)
      })
      .catch((err: Error) => {
        if (!cancelled) setLoadError(err.message || "Onbekende fout")
      })
    return () => {
      cancelled = true
    }
  }, [customerId, loadAttempt])

  const tick = useCallback(async () => {
    const next = await fetchSitemapMonitor(customerId)
    setStatus(next)
    if (awaiting) {
      if (next.running) {
        // Er worden pagina's gescand: dat mag langer duren dan de wachttijd.
        setAwaiting({ ...awaiting, deadline: Date.now() + AWAIT_TIMEOUT_MS })
      } else if (next.checked_at !== awaiting.since) {
        setAwaiting(null)
        setIssuesVersion((n) => n + 1)
        onChange?.()
      } else if (Date.now() > awaiting.deadline) {
        setAwaiting(null)
        setTimedOut(true)
      }
    } else if (!next.running) {
      // Een (dagelijkse) run die al liep toen de pagina openging, is klaar.
      setIssuesVersion((n) => n + 1)
      onChange?.()
    }
  }, [customerId, awaiting, onChange])

  const { failing: pollingFailed } = usePolling(
    tick,
    status !== null && (awaiting !== null || status.running),
    POLL_INTERVAL_MS
  )

  const scanId = status?.scan_id ?? null

  // Open punten van de monitor-scan: bij een andere scan, na een afgeronde run en na een wijziging in Actiepunten.
  useEffect(() => {
    if (!scanId) return
    let cancelled = false
    apiFetch<LaunchScanIssueList>(`/scans/${scanId}/issues?status=open&limit=${OPEN_ISSUES_LIMIT}`)
      .then((result) => {
        if (cancelled) return
        const groups = result.groups ?? []
        setOpenIssues({
          scanId,
          data: { groups, issues: result.issues, open: groups.reduce((sum, g) => sum + (g.open ?? 0), 0) },
        })
      })
      .catch(() => {
        // Geen harde fout: de tabnaam en het Overzicht vallen terug op `open_issues` van de monitor.
        if (!cancelled) setOpenIssues({ scanId, data: null })
      })
    return () => {
      cancelled = true
    }
  }, [scanId, issuesVersion, issuesRefresh])

  const currentOpen = scanId && openIssues?.scanId === scanId ? openIssues.data : null

  const onIssuesChanged = useCallback(() => {
    setIssuesRefresh((n) => n + 1)
    onChange?.()
  }, [onChange])

  // Paneel van een actiepunt: wat de monitor voor die pagina in de sitemap zag.
  const changes = status?.recent_changes
  const sheetContext = useMemo<IssueSheetContext>(() => {
    const index = changeIndex(changes ?? [])
    return {
      descriptionTitle: "Wat de monitor zag",
      foundLabel: "Gevonden door de monitor op",
      pageEvent: (url) => {
        const change = index.get(urlKey(url))
        return change ? changeSentence(change) : null
      },
      pageContext: (url) => {
        const change = index.get(urlKey(url))
        return change ? changeLine(change) : null
      },
    }
  }, [changes])

  const setTab = (next: MonitorTabKey) => {
    setTabState(next)
    writeUrlParams({ tab: next })
  }
  /** Tab gekozen in de tabbalk: Actiepunten en Sitemap openen dan zonder filter van een eerdere sprong. */
  const selectTab = (next: MonitorTabKey) => {
    if (next === "issues") setIssuesFocus(null)
    if (next === "sitemap") setSitemapFocus((current) => ({ nonce: (current?.nonce ?? 0) + 1 }))
    setTab(next)
  }
  const openIssuesTab = (focus: Omit<IssuesFocus, "nonce">) => {
    setIssuesFocus((current) => ({ ...focus, nonce: (current?.nonce ?? 0) + 1 }))
    setTab("issues")
  }
  const openSitemapTab = (focus: Omit<SitemapFocus, "nonce">) => {
    setSitemapFocus((current) => ({ ...focus, nonce: (current?.nonce ?? 0) + 1 }))
    setTab("sitemap")
  }

  async function toggle() {
    if (!status) return
    setToggling(true)
    setError(null)
    try {
      setStatus(await updateSitemapMonitor(customerId, !status.enabled))
      onChange?.()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setToggling(false)
    }
  }

  async function runNow() {
    setStarting(true)
    setError(null)
    setTimedOut(false)
    try {
      const before = await runSitemapMonitor(customerId)
      setStatus(before)
      setAwaiting({ since: before.checked_at, deadline: Date.now() + AWAIT_TIMEOUT_MS })
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setStarting(false)
    }
  }

  if (!status) {
    return loadError ? (
      <Card className="flex flex-col items-center gap-3 py-8 text-center">
        <div className="space-y-1">
          <h2 className="text-[15px] font-semibold">De monitor kon niet worden geladen</h2>
          <p className="text-[13px] text-muted-foreground">{sentence(loadError)} Wat er stond, is niet gewijzigd.</p>
        </div>
        <Button
          variant="outline"
          onClick={() => {
            setLoadError(null)
            setLoadAttempt((n) => n + 1)
          }}
        >
          <RefreshCw aria-hidden="true" /> Opnieuw proberen
        </Button>
      </Card>
    ) : (
      <Card>
        <p className="text-[13px] text-muted-foreground" aria-busy="true">
          Monitor laden…
        </p>
      </Card>
    )
  }

  const openCount = currentOpen?.open ?? status.open_issues
  // Geen open punten (of nog geen monitor-scan): lege staat in plaats van de lijst.
  const noOpenIssues = !scanId || (currentOpen !== null && currentOpen.open === 0)
  const hasHandledIssues = currentOpen !== null && currentOpen.groups.some((g) => g.count > 0)

  return (
    <div className="space-y-5">
      <MonitorRegel
        customerId={customerId}
        status={status}
        waiting={awaiting !== null}
        toggling={toggling}
        starting={starting}
        timedOut={timedOut}
        pollingFailed={pollingFailed}
        error={error}
        onToggle={() => void toggle()}
        onRunNow={() => void runNow()}
      />

      <PanelTabs
        tabs={MONITOR_TABS.map((t) => ({
          key: t.key,
          label: t.label,
          count: t.key === "issues" ? openCount : t.key === "sitemap" ? status.recent_changes.length : null,
        }))}
        active={tab}
        onSelect={selectTab}
      />

      {tab === "overview" && (
        <MonitorOverviewTab
          status={status}
          openIssues={currentOpen}
          onOpenIssues={openIssuesTab}
          onOpenSitemap={openSitemapTab}
        />
      )}

      {tab === "issues" && (
        <MonitorIssues
          key={scanId ?? "none"}
          scanId={scanId}
          customerId={customerId}
          empty={noOpenIssues}
          hasHandled={hasHandledIssues}
          refreshKey={issuesVersion}
          focus={issuesFocus}
          onChanged={onIssuesChanged}
          sheetContext={sheetContext}
        />
      )}

      {tab === "sitemap" && <MonitorSitemapTab changes={status.recent_changes} focus={sitemapFocus} />}
    </div>
  )
}

/** Tab Actiepunten: de lijst van fase 1 op de monitor-scan, of een lege staat zonder open punten. */
function MonitorIssues({
  scanId,
  customerId,
  empty,
  hasHandled,
  refreshKey,
  focus,
  onChanged,
  sheetContext,
}: {
  scanId: string | null
  customerId: string
  empty: boolean
  /** Er zijn afgehandelde punten (opgelost, genegeerd, doorgezet) om alsnog te bekijken. */
  hasHandled: boolean
  refreshKey: number
  focus: IssuesFocus | null
  onChanged: () => void
  sheetContext: IssueSheetContext
}) {
  // Bij een lege staat kun je de afgehandelde punten toch openen.
  const [showList, setShowList] = useState(false)

  if (!scanId || (empty && !showList)) {
    return (
      <Card className="flex flex-col items-center gap-3 py-8 text-center">
        <div className="space-y-1">
          <h2 className="text-[15px] font-semibold">Geen open punten uit de monitor</h2>
          <p className="text-[13px] text-muted-foreground">
            Nieuwe en gewijzigde pagina&apos;s leverden geen actiepunten op.
          </p>
        </div>
        {scanId && hasHandled && (
          <Button variant="outline" onClick={() => setShowList(true)}>
            Afgehandelde punten bekijken
          </Button>
        )}
      </Card>
    )
  }

  return (
    <Phase1IssuesTab
      scanId={scanId}
      customerId={customerId}
      refreshKey={refreshKey}
      focus={focus}
      onChanged={onChanged}
      allLabel="Alle open punten"
      sheetContext={sheetContext}
      footnote={
        <>
          Alleen pagina&apos;s die sinds de nulmeting nieuw of gewijzigd zijn. Punten van verwijderde pagina&apos;s sluit
          de monitor zelf af; &quot;Bekijk in Aanpassingen&quot; staat per pagina in het paneel.
        </>
      }
    />
  )
}
