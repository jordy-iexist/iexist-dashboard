"use client"

import { Bot, Eye, ExternalLink, Loader2, Search, Send, X } from "lucide-react"
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { FixPromptDialog } from "@/components/livegang/FixPromptDialog"
import type { IssuesFocus } from "@/components/livegang/scan/contracts"
import { IssueSheet, StatusSelect, type IssueSheetContext } from "@/components/livegang/scan/IssueSheet"
import {
  bucketExtent,
  buildRuleBlocks,
  buildSidebar,
  commonStatus,
  issuesLabel,
  matchesSearch,
  OTHER_RULE,
  OTHER_SECTION,
  pagesLabel,
  shownCode,
  unpushedIds,
  type IssueBucket,
  type SidebarSection,
} from "@/components/livegang/scan/issues-logic"
import { ActionMenu, Dot, FilterSelect, SeverityDot, type ActionMenuItem } from "@/components/livegang/scan/ui"
import {
  apiFetch,
  describeMondayPush,
  formatCount,
  pushToMonday,
  syncMondayLinks,
  type IssueSeverity,
  type IssueStatus,
  type LaunchScanIssue,
  type LaunchScanIssueList,
} from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

export type Phase1IssuesTabProps = {
  scanId: string
  customerId: string
  /** Bij een nieuwe waarde de lijst opnieuw ophalen (bijv. de browsercontrole is klaar). */
  refreshKey?: number
  /** Filter waarmee de tab opent als je er vanuit een andere tab heen springt; zie IssuesFocus. */
  focus?: IssuesFocus | null
  /** Na een wijziging van status of Monday: de tellingen (tabnaam, Overzicht) kloppen niet meer. */
  onChanged?: () => void
  /** Grijze voetregel onder de lijst (bijv. de Monitor: welke pagina's erin staan). */
  footnote?: ReactNode
  /** Bovenste regel van de zijlijst; standaard "Alle actiepunten". */
  allLabel?: string
  /** Extra's voor het paneel (de Monitor: wat er in de sitemap gebeurde); zonder: als in fase 1. */
  sheetContext?: IssueSheetContext
}

type StatusFilter = IssueStatus | "alle"
type SeverityFilter = IssueSeverity | "alle"

const STATUS_FILTER_OPTIONS: { value: StatusFilter; label: string }[] = [
  { value: "open", label: "open" },
  { value: "doorgezet", label: "doorgezet" },
  { value: "opgelost", label: "opgelost" },
  { value: "genegeerd", label: "genegeerd" },
  { value: "alle", label: "alle" },
]

const SEVERITY_FILTER_OPTIONS: { value: SeverityFilter; label: string }[] = [
  { value: "alle", label: "alle" },
  { value: "hoog", label: "hoog" },
  { value: "middel", label: "middel" },
  { value: "laag", label: "laag" },
]

/** Zonder blok of hoofdregel tonen we eerst zoveel hoofdregels. */
const RULE_LIMIT = 8
/** Zoveel actiepunten haalt de lijst in één keer op (maximum van de backend). */
const PAGE_LIMIT = 2000

type PushNotice = { text: string; details: string[]; boardUrl: string | null }

/** Open soort in het paneel: de punten van het moment van openen, ververst na elke wijziging. */
type SheetState = { issueType: string; ids: string[]; label: string }

/** Code (indien aanwezig) vóór een label, bijv. "T1 Pagina niet bereikbaar". */
function RuleTitle({ code, label }: { code: string; label: string }) {
  const shown = shownCode(code)
  return (
    <>
      {shown && <span className="mr-2 tabular-nums">{shown}</span>}
      {label}
    </>
  )
}

/** Tab Actiepunten van fase 1: zijlijst met de scanlijst, lijst per hoofdregel en soort, paneel rechts. */
export function Phase1IssuesTab({
  scanId,
  customerId,
  refreshKey = 0,
  focus = null,
  onChanged,
  footnote,
  allLabel = "Alle actiepunten",
  sheetContext,
}: Phase1IssuesTabProps) {
  const [data, setData] = useState<LaunchScanIssueList | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [status, setStatus] = useState<StatusFilter>("open")
  const [severity, setSeverity] = useState<SeverityFilter>("alle")
  // Blok en hoofdregel uit de zijlijst en de zoekterm filteren in de browser.
  const [section, setSection] = useState<string | null>(null)
  const [rule, setRule] = useState<string | null>(null)
  const [search, setSearch] = useState("")
  const [showAll, setShowAll] = useState(false)
  // Meer dan PAGE_LIMIT punten bij deze filters: een gekozen hoofdregel halen we dan apart op.
  const [overflow, setOverflow] = useState(false)
  // Aangevinkte soorten (issue_type) en het anker voor Shift+klik.
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [anchor, setAnchor] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [pushing, setPushing] = useState<string | null>(null)
  const [notice, setNotice] = useState<PushNotice | null>(null)
  const [promptIssue, setPromptIssue] = useState<LaunchScanIssue | null>(null)
  const [sheet, setSheet] = useState<SheetState | null>(null)
  const [sheetIssues, setSheetIssues] = useState<LaunchScanIssue[]>([])

  // Sprong vanuit een andere tab: bij elk nieuw focus-object het filter toepassen (status blijft open).
  const [focusNonce, setFocusNonce] = useState<number | null>(null)
  if (focus && focus.nonce !== focusNonce) {
    setFocusNonce(focus.nonce)
    setRule(focus.group ?? null)
    setSection(focus.section ?? null)
    setSeverity(focus.severity ?? "alle")
    setSearch(focus.pageUrl ?? "")
    setStatus("open")
    setAnchor(null)
    setShowAll(false)
  }

  const serverGroup = overflow ? rule : null
  // Alleen het antwoord op de laatste aanvraag telt (snel wisselen van filters).
  const requestRef = useRef(0)

  const load = useCallback(async () => {
    const params = new URLSearchParams({ limit: String(PAGE_LIMIT) })
    if (status !== "alle") params.set("status", status)
    if (severity !== "alle") params.set("severity", severity)
    if (serverGroup) params.set("issue_group", serverGroup)
    const request = ++requestRef.current
    try {
      const next = await apiFetch<LaunchScanIssueList>(`/scans/${scanId}/issues?${params}`)
      if (request !== requestRef.current) return
      setData(next)
      if (!serverGroup) setOverflow(next.total > next.issues.length)
      // Selectie behouden voor soorten die nog in de lijst staan.
      const types = new Set(next.issues.map((i) => i.issue_type))
      setSelected((prev) => new Set([...prev].filter((type) => types.has(type))))
      setError(null)
    } catch (err) {
      if (request === requestRef.current) setError((err as Error).message)
    }
  }, [scanId, status, severity, serverGroup])

  useEffect(() => {
    void load()
  }, [load])

  // Nieuwe actiepunten van buitenaf (de browsercontrole is klaar): één keer verversen, met de filters van nu.
  // Bij het openen van het tabblad laadt het effect hierboven al; dan niet nog eens.
  const seenRefreshKey = useRef(refreshKey)
  useEffect(() => {
    if (refreshKey === seenRefreshKey.current) return
    seenRefreshKey.current = refreshKey
    void load()
    // Alleen bij een nieuwe refreshKey, niet bij elke filterwijziging.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshKey])

  // In Monday verwijderde items: koppeling opruimen en de lijst verversen.
  useEffect(() => {
    let cancelled = false
    void syncMondayLinks(customerId).then((cleared) => {
      if (!cancelled && cleared > 0) void load()
    })
    return () => {
      cancelled = true
    }
    // Alleen bij openen van de lijst, niet bij elke filterwijziging.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [customerId, scanId])

  const groups = useMemo(() => data?.groups ?? [], [data])
  const groupInfo = useMemo(() => new Map(groups.map((g) => [g.issue_type, g])), [groups])
  const sidebar = useMemo(() => buildSidebar(groups), [groups])
  const totalOpen = useMemo(() => groups.reduce((n, g) => n + g.open, 0), [groups])

  const filteredIssues = useMemo(
    () =>
      (data?.issues ?? []).filter((issue) => {
        const info = groupInfo.get(issue.issue_type)
        if (rule && (issue.issue_group || info?.group || OTHER_RULE) !== rule) return false
        if (section && (issue.section || info?.section || OTHER_SECTION) !== section) return false
        return matchesSearch(issue, info, search)
      }),
    [data, groupInfo, rule, section, search]
  )
  const ruleBlocks = useMemo(() => buildRuleBlocks(filteredIssues, groupInfo), [filteredIssues, groupInfo])
  const limited = !rule && !section && !search.trim() && !showAll && ruleBlocks.length > RULE_LIMIT
  const shownBlocks = limited ? ruleBlocks.slice(0, RULE_LIMIT) : ruleBlocks
  const shownBuckets = shownBlocks.flatMap((block) => block.buckets)
  const selectedBuckets = shownBuckets.filter((b) => selected.has(b.issueType))
  const selectedIds = selectedBuckets.flatMap((b) => b.issues.map((i) => i.id))
  const pushable = unpushedIds(selectedBuckets.flatMap((b) => b.issues))
  const allShownSelected = shownBuckets.length > 0 && selectedBuckets.length === shownBuckets.length
  const filtersActive = status !== "open" || severity !== "alle" || !!rule || !!section || !!search.trim()

  // Paneel: de actuele punten van de open soort, met het label uit de lijst.
  const sheetBucket = useMemo<IssueBucket | null>(() => {
    if (!sheet || !sheetIssues.length) return null
    const built = buildRuleBlocks(sheetIssues, groupInfo)[0]?.buckets[0]
    return built ? { ...built, label: sheet.label } : null
  }, [sheet, sheetIssues, groupInfo])

  const refreshSheet = useCallback(
    async (current: SheetState | null) => {
      if (!current) return
      try {
        const params = new URLSearchParams({ issue_type: current.issueType, limit: String(PAGE_LIMIT) })
        const next = await apiFetch<LaunchScanIssueList>(`/scans/${scanId}/issues?${params}`)
        const wanted = new Set(current.ids)
        setSheetIssues(next.issues.filter((i) => wanted.has(i.id)))
      } catch {
        // Het paneel houdt dan de vorige stand; de foutmelding van de lijst is genoeg.
      }
    },
    [scanId]
  )

  async function updateStatus(ids: string[], next: IssueStatus) {
    if (!ids.length) return
    setBusy(true)
    try {
      await apiFetch("/issues/bulk", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ issue_ids: ids, status: next }),
      })
      await Promise.all([load(), refreshSheet(sheet)])
      onChanged?.()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  /** Bevestigingstekst bij doorzetten: per soort, of voor een (gemengde) selectie. */
  function confirmPushText(ids: string[], groupLabel?: string): string {
    if (groupLabel) return `${pagesLabel(ids.length)} doorzetten als subitems onder '${groupLabel}' in Monday?`
    const wanted = new Set(ids)
    const types = ruleBlocks.flatMap((b) => b.buckets).filter((b) => b.issues.some((i) => wanted.has(i.id)))
    if (types.length === 1) {
      return `${ids.length} actiepunten doorzetten als subitems onder '${types[0].label}' in Monday?`
    }
    return (
      `${ids.length} actiepunten (${types.length} soorten) naar Monday doorzetten? ` +
      "Punten van dezelfde soort komen als subitems onder één hoofditem."
    )
  }

  async function pushIssues(ids: string[], groupLabel?: string) {
    if (!ids.length) return
    if (ids.length > 1 && !window.confirm(confirmPushText(ids, groupLabel))) return
    setBusy(true)
    setNotice(null)
    setError(null)
    setPushing(`0 / ${ids.length}`)
    try {
      const summary = await pushToMonday({ kind: "issues" }, ids, (done, total) => setPushing(`${done} / ${total}`))
      setNotice({ text: describeMondayPush(summary), details: summary.messages, boardUrl: summary.board_url })
      await Promise.all([load(), refreshSheet(sheet)])
      onChanged?.()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setPushing(null)
      setBusy(false)
    }
  }

  // Na het maken van een prompt de markering direct bijwerken, zonder de lijst te herladen.
  const markFixPrompt = useCallback((issueId: string, generatedAt: string) => {
    const patch = (i: LaunchScanIssue) => (i.id === issueId ? { ...i, fix_prompt_at: generatedAt } : i)
    setData((prev) => prev && { ...prev, issues: prev.issues.map(patch) })
    setSheetIssues((prev) => prev.map(patch))
  }, [])

  function openSheet(bucket: IssueBucket) {
    setSheet({ issueType: bucket.issueType, ids: bucket.issues.map((i) => i.id), label: bucket.label })
    setSheetIssues(bucket.issues)
  }

  /** Bij één actiepunt direct de prompt; bij meer het paneel, waar de knop per pagina staat. */
  function promptFor(bucket: IssueBucket) {
    if (bucket.issues.length === 1) setPromptIssue(bucket.issues[0])
    else openSheet(bucket)
  }

  /**
   * Vinkje aangeklikt. Zonder Shift (of zonder geldig anker) één soort aan/uit en wordt dit het anker.
   * Met Shift krijgt alles tussen anker en klik de nieuwe stand van de aangeklikte soort; het anker blijft.
   */
  function handleSelect(type: string, shift: boolean) {
    const keys = shownBuckets.map((b) => b.issueType)
    const target = keys.indexOf(type)
    if (target < 0) return
    const from = shift && anchor ? keys.indexOf(anchor) : -1
    const range = from < 0 ? [type] : keys.slice(Math.min(from, target), Math.max(from, target) + 1)
    setSelected((prev) => {
      const next = new Set(prev)
      const deselect = prev.has(type)
      for (const key of range) {
        if (deselect) next.delete(key)
        else next.add(key)
      }
      return next
    })
    if (from < 0) setAnchor(type)
  }

  function toggleAllShown() {
    setSelected((prev) => {
      const next = new Set(prev)
      for (const bucket of shownBuckets) {
        if (allShownSelected) next.delete(bucket.issueType)
        else next.add(bucket.issueType)
      }
      return next
    })
    setAnchor(null)
  }

  function clearSelection() {
    setSelected(new Set())
    setAnchor(null)
  }

  function chooseFilter(next: { section?: string | null; rule?: string | null }) {
    setSection(next.section ?? null)
    setRule(next.rule ?? null)
    setAnchor(null)
  }

  function clearFilters() {
    chooseFilter({})
    setSearch("")
    setSeverity("alle")
    setStatus("open")
  }

  function bucketMenu(bucket: IssueBucket): ActionMenuItem[] {
    const unpushed = unpushedIds(bucket.issues)
    const current = commonStatus(bucket.issues)
    const mondayUrl = groupInfo.get(bucket.issueType)?.monday_url ?? null
    const ids = bucket.issues.map((i) => i.id)
    const items: ActionMenuItem[] = [
      { label: "Bekijken", icon: <Eye aria-hidden="true" />, onSelect: () => openSheet(bucket) },
      {
        label: unpushed.length ? `Doorzetten naar Monday (${unpushed.length})` : "Doorzetten naar Monday",
        icon: <Send aria-hidden="true" />,
        disabled: busy || unpushed.length === 0,
        title: unpushed.length === 0 ? "Alle punten staan al in Monday" : undefined,
        onSelect: () => void pushIssues(unpushed, bucket.label),
      },
    ]
    if (mondayUrl) {
      items.push({ label: "Monday-item openen", icon: <ExternalLink aria-hidden="true" />, href: mondayUrl, newTab: true })
    }
    items.push(
      {
        label: "Prompt voor Claude",
        hint: bucket.issues.length > 1 ? "Per pagina, in het paneel" : undefined,
        icon: <Bot aria-hidden="true" />,
        onSelect: () => promptFor(bucket),
      },
      { separator: true },
      {
        label: "Markeer opgelost",
        disabled: busy || current === "opgelost",
        onSelect: () => void updateStatus(ids, "opgelost"),
      },
      {
        label: "Markeer genegeerd",
        disabled: busy || current === "genegeerd",
        onSelect: () => void updateStatus(ids, "genegeerd"),
      },
      { label: "Zet terug op open", disabled: busy || current === "open", onSelect: () => void updateStatus(ids, "open") }
    )
    return items
  }

  const loaded = data?.issues.length ?? 0
  const notAllLoaded = data !== null && data.total > loaded

  return (
    <div className="grid items-start gap-6 lg:grid-cols-[320px_minmax(0,1fr)]">
      <IssuesSidebar
        sections={sidebar}
        totalOpen={totalOpen}
        allLabel={allLabel}
        section={section}
        rule={rule}
        onChoose={chooseFilter}
      />

      <div className="min-w-0 space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative min-w-56 flex-1">
            <Search
              className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
              aria-hidden="true"
            />
            <Input
              type="search"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value)
                setAnchor(null)
              }}
              placeholder="Zoek op code, titel of URL"
              aria-label="Zoek op code, titel of URL"
              className="rounded-lg bg-card pl-9 text-[13px] md:text-[13px]"
            />
          </div>
          <FilterSelect
            label="Ernst"
            value={severity}
            options={SEVERITY_FILTER_OPTIONS}
            onChange={(value) => {
              setSeverity(value)
              setAnchor(null)
            }}
          />
          <FilterSelect
            label="Status"
            value={status}
            options={STATUS_FILTER_OPTIONS}
            onChange={(value) => {
              setStatus(value)
              setAnchor(null)
            }}
          />
          <span className="ml-auto text-[13px] whitespace-nowrap text-muted-foreground tabular-nums">
            {issuesLabel(filteredIssues.length)}
          </span>
        </div>

        {notAllLoaded && (
          <p className="text-[13px] text-amber-800 dark:text-amber-300">
            Niet alles is geladen: {formatCount(loaded)} van {formatCount(data.total)} actiepunten.{" "}
            {serverGroup
              ? "Ook deze hoofdregel heeft meer punten dan de lijst in één keer toont."
              : "Kies links een hoofdregel om die volledig te laden; zoeken en tellingen gelden alleen voor wat geladen is."}
          </p>
        )}
        {!notAllLoaded && overflow && serverGroup && (
          <p className="text-[13px] text-muted-foreground">
            Deze scan heeft meer dan {formatCount(PAGE_LIMIT)} actiepunten; alleen hoofdregel {serverGroup} is geladen.
          </p>
        )}

        {error && <p className="text-[13px] text-red-700 dark:text-red-400">{error}</p>}

        {pushing && (
          <p className="flex items-center gap-2 text-[13px] text-muted-foreground">
            <Loader2 className="size-3.5 animate-spin" aria-hidden="true" /> Doorzetten naar Monday… {pushing}
          </p>
        )}
        {notice && (
          <div className="space-y-0.5" role="status">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px]">
              <Dot tone={notice.details.length ? "amber" : "green"} />
              <span>{notice.text}</span>
              {notice.boardUrl && (
                <a
                  href={notice.boardUrl}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="inline-flex items-center gap-1 text-primary hover:underline"
                >
                  Open het bord <ExternalLink className="size-3.5" aria-hidden="true" />
                </a>
              )}
              <button
                type="button"
                onClick={() => setNotice(null)}
                className="ml-auto rounded-md p-0.5 text-muted-foreground hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
                aria-label="Melding sluiten"
              >
                <X className="size-3.5" aria-hidden="true" />
              </button>
            </div>
            {notice.details.map((detail) => (
              <p key={detail} className="pl-4 text-xs text-red-700 dark:text-red-400">
                {detail}
              </p>
            ))}
          </div>
        )}

        {selectedBuckets.length > 0 && (
          <div className="sticky top-2 z-20 flex flex-wrap items-center gap-2 rounded-xl border bg-card px-4 py-2.5 shadow-sm">
            <span className="mr-2 text-[13px] font-semibold tabular-nums">
              {selectedBuckets.length === 1 ? "1 soort" : `${selectedBuckets.length} soorten`} geselecteerd (
              {issuesLabel(selectedIds.length)})
            </span>
            <Button size="sm" variant="outline" disabled={busy} onClick={() => void updateStatus(selectedIds, "opgelost")}>
              Markeer opgelost
            </Button>
            <Button size="sm" variant="outline" disabled={busy} onClick={() => void updateStatus(selectedIds, "genegeerd")}>
              Markeer genegeerd
            </Button>
            <Button size="sm" variant="outline" disabled={busy} onClick={() => void updateStatus(selectedIds, "open")}>
              Zet op open
            </Button>
            <Button size="sm" variant="outline" disabled={busy || pushable.length === 0} onClick={() => void pushIssues(pushable)}>
              {pushing ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Send aria-hidden="true" />}
              {pushing ? `Doorzetten… ${pushing}` : `Doorzetten naar Monday (${pushable.length})`}
            </Button>
            <span className="ml-auto hidden text-xs text-muted-foreground xl:inline">Tip: Shift+klik selecteert een reeks.</span>
            <Button size="sm" variant="link" className="px-1 text-[13px]" onClick={clearSelection}>
              Selectie wissen
            </Button>
          </div>
        )}

        {!data && !error && <p className="text-[13px] text-muted-foreground">Laden…</p>}

        {data && (
          <div className="rounded-xl border bg-card">
            {shownBuckets.length > 0 && (
              <div className="flex items-center gap-3 border-b px-4 py-2 text-xs text-muted-foreground">
                <input
                  type="checkbox"
                  className="size-4 cursor-pointer accent-foreground"
                  checked={allShownSelected}
                  onChange={toggleAllShown}
                  aria-label="Alle zichtbare soorten selecteren"
                  id="phase1-issues-select-all"
                />
                <label htmlFor="phase1-issues-select-all" className="cursor-pointer">
                  Alles selecteren
                </label>
                <span className="ml-auto">Shift+klik selecteert een reeks</span>
              </div>
            )}

            <ul>
              {shownBlocks.map((block) => (
                <li key={block.rule} className="border-b last:border-b-0">
                  <div className="flex items-baseline gap-3 bg-muted/40 px-4 py-2.5 text-[13px]">
                    <span className="min-w-0 flex-1 font-semibold">
                      <RuleTitle code={block.rule} label={block.label} />
                    </span>
                    <span className="shrink-0 text-xs text-muted-foreground tabular-nums">
                      {status === "open" ? `${formatCount(block.count)} open` : issuesLabel(block.count)}
                    </span>
                  </div>
                  <ul className="divide-y border-t">
                    {block.buckets.map((bucket) => (
                      <BucketRow
                        key={bucket.issueType}
                        bucket={bucket}
                        selected={selected.has(bucket.issueType)}
                        busy={busy}
                        menu={bucketMenu(bucket)}
                        onToggleSelected={(shift) => handleSelect(bucket.issueType, shift)}
                        onOpen={() => openSheet(bucket)}
                        onStatus={(next) => void updateStatus(bucket.issues.map((i) => i.id), next)}
                      />
                    ))}
                  </ul>
                </li>
              ))}
            </ul>

            {shownBuckets.length === 0 && (
              <div className="space-y-3 px-4 py-10 text-center text-[13px] text-muted-foreground">
                <p>Geen actiepunten voor deze filters.</p>
                {filtersActive && (
                  <Button size="sm" variant="outline" onClick={clearFilters}>
                    Filters wissen
                  </Button>
                )}
              </div>
            )}

            {limited && (
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t px-4 py-3 text-[13px] text-muted-foreground">
                <span>
                  Nog {ruleBlocks.length - RULE_LIMIT} hoofdregels. Kies links een blok of hoofdregel om de lijst korter te
                  maken.
                </span>
                <Button size="sm" variant="link" className="h-auto px-0 text-[13px]" onClick={() => setShowAll(true)}>
                  Alles tonen
                </Button>
              </div>
            )}

            {footnote && (
              <div className="rounded-b-xl border-t bg-[#f9fafb] px-4 py-3 text-xs text-muted-foreground dark:bg-muted/40">
                {footnote}
              </div>
            )}
          </div>
        )}
      </div>

      <IssueSheet
        bucket={sheetBucket}
        mondayUrl={sheet ? (groupInfo.get(sheet.issueType)?.monday_url ?? null) : null}
        busy={busy}
        pushing={pushing}
        onClose={() => setSheet(null)}
        onStatus={(ids, next) => void updateStatus(ids, next)}
        onPush={(ids, label) => void pushIssues(ids, label)}
        onPrompt={setPromptIssue}
        context={sheetContext}
      />

      {promptIssue && (
        <FixPromptDialog
          key={promptIssue.id}
          issue={promptIssue}
          onClose={() => setPromptIssue(null)}
          onGenerated={markFixPrompt}
        />
      )}
    </div>
  )
}

type BucketRowProps = {
  bucket: IssueBucket
  selected: boolean
  busy: boolean
  menu: ActionMenuItem[]
  /** shift: Shift ingedrukt, dan selecteren we een reeks vanaf het anker. */
  onToggleSelected: (shift: boolean) => void
  onOpen: () => void
  onStatus: (status: IssueStatus) => void
}

/** Eén soort: vinkje, ernst, code, tekst, aantal pagina's, status en menu. Klik op de regel opent het paneel. */
function BucketRow({ bucket, selected, busy, menu, onToggleSelected, onOpen, onStatus }: BucketRowProps) {
  const code = shownCode(bucket.code)
  return (
    <li className={cn("flex items-center gap-3 px-4 py-1.5 transition-colors hover:bg-muted/40", selected && "bg-muted/50")}>
      <input
        type="checkbox"
        className="size-4 shrink-0 cursor-pointer accent-foreground"
        checked={selected}
        onClick={(e) => onToggleSelected(e.shiftKey)}
        onChange={() => {}}
        // Shift+klik mag geen tekst tussen de regels selecteren.
        onMouseDown={(e) => {
          if (e.shiftKey) e.preventDefault()
        }}
        aria-label={`${code ? `${code} ` : ""}${bucket.label} selecteren`}
      />
      <button
        type="button"
        onClick={onOpen}
        className="grid min-w-0 flex-1 grid-cols-[4.5rem_minmax(0,1fr)_auto] items-center gap-3 rounded-md py-1 text-left text-[13px] focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
      >
        <SeverityDot severity={bucket.severity} />
        <span className="flex min-w-0 items-baseline gap-3">
          {code && <span className="w-12 shrink-0 tabular-nums">{code}</span>}
          <span className="min-w-0 truncate" title={bucket.label}>
            {bucket.label}
          </span>
        </span>
        <span className="text-xs whitespace-nowrap text-muted-foreground tabular-nums">{bucketExtent(bucket)}</span>
      </button>
      <StatusSelect
        value={commonStatus(bucket.issues)}
        disabled={busy}
        onChange={onStatus}
        ariaLabel={`Status van ${bucket.label}`}
      />
      <ActionMenu items={menu} ariaLabel={`Acties voor ${bucket.label}`} />
    </li>
  )
}

/** Zijlijst: "Alle actiepunten", per blok een kopje en de hoofdregels met het aantal open. */
function IssuesSidebar({
  sections,
  totalOpen,
  allLabel,
  section,
  rule,
  onChoose,
}: {
  sections: SidebarSection[]
  totalOpen: number
  allLabel: string
  section: string | null
  rule: string | null
  onChoose: (next: { section?: string | null; rule?: string | null }) => void
}) {
  const allActive = !section && !rule
  return (
    <nav aria-label="Actiepunten per onderdeel" className="rounded-xl border bg-card p-2 lg:sticky lg:top-2">
      <button
        type="button"
        aria-pressed={allActive}
        onClick={() => onChoose({})}
        className={cn(
          "flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-[13px] transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
          allActive ? "bg-muted font-semibold text-foreground" : "font-medium hover:bg-muted/60"
        )}
      >
        {allLabel}
        <span className="text-xs font-normal text-muted-foreground tabular-nums">{formatCount(totalOpen)}</span>
      </button>
      {sections.map((s) => {
        const sectionActive = section === s.section && !rule
        return (
          <div key={s.section} className="pt-3">
            <button
              type="button"
              aria-pressed={sectionActive}
              onClick={() => onChoose({ section: s.section })}
              className={cn(
                "flex w-full items-center justify-between rounded-lg px-3 py-1.5 text-left text-[11px] font-semibold tracking-wide uppercase transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
                sectionActive ? "bg-muted text-foreground" : "text-muted-foreground hover:bg-muted/60 hover:text-foreground"
              )}
            >
              {s.label}
              <span className="tabular-nums">{formatCount(s.open)}</span>
            </button>
            <ul>
              {s.rules.map((r) => {
                const active = rule === r.rule
                const code = shownCode(r.rule)
                return (
                  <li key={r.rule}>
                    <button
                      type="button"
                      aria-pressed={active}
                      onClick={() => onChoose({ rule: r.rule })}
                      title={`${r.open} open van ${r.count}`}
                      className={cn(
                        "flex w-full items-center gap-3 rounded-lg px-3 py-1.5 text-left text-[13px] transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
                        active ? "bg-muted font-medium text-foreground" : "hover:bg-muted/60",
                        !active && r.open === 0 && "text-muted-foreground/70"
                      )}
                    >
                      <span className={cn("w-9 shrink-0 tabular-nums", !active && "text-muted-foreground")}>{code ?? ""}</span>
                      <span className="min-w-0 flex-1 truncate">{r.label}</span>
                      <span className="text-xs text-muted-foreground tabular-nums">{formatCount(r.open)}</span>
                    </button>
                  </li>
                )
              })}
            </ul>
          </div>
        )
      })}
    </nav>
  )
}
