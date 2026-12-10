"use client"

import { ArrowRight, Check, Eye, ExternalLink, Loader2, Minus, RotateCcw, Search, Send, X } from "lucide-react"
import { useMemo, useState } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { checklistGroups, itemKind, type ChecklistKind } from "@/components/livegang/scan/checklist-logic"
import {
  ChecklistSheet,
  ChecklistStatusSelect,
  ItemSeverity,
  itemExtent,
  type ChecklistStatusChoice,
} from "@/components/livegang/scan/ChecklistSheet"
import { ActionMenu, Dot, FilterSelect, type ActionMenuItem } from "@/components/livegang/scan/ui"
import {
  apiFetch,
  describeMondayPush,
  formatCount,
  periodQuery,
  pushToMonday,
  type ChecklistItem,
  type ChecklistPath,
  type ChecklistSection,
  type ManualStatus,
} from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

export type { ChecklistItemAction } from "@/components/livegang/scan/ChecklistSheet"

export type ChecklistViewProps = {
  checklist: { sections: ChecklistSection[] }
  customerId: string
  path?: ChecklistPath
  period?: string
  itemAction?: (item: ChecklistItem) => { label: string; onClick: () => void } | null
  itemDetails?: (item: ChecklistItem) => React.ReactNode
  phase1Href?: (group: string) => string | null
  onChanged: () => Promise<unknown>
  notice?: React.ReactNode
  focus?: { section?: string | null; group?: string | null; nonce: number } | null
}

type StatusFilter = ManualStatus | "alle"
type KindFilter = ChecklistKind | "alle"

const STATUS_FILTER_OPTIONS: { value: StatusFilter; label: string }[] = [
  { value: "open", label: "open" },
  { value: "afgerond", label: "afgerond" },
  { value: "nvt", label: "n.v.t." },
  { value: "alle", label: "alles" },
]

const KIND_FILTER_OPTIONS: { value: KindFilter; label: string }[] = [
  { value: "alle", label: "alle" },
  { value: "auto", label: "automatisch" },
  { value: "hint", label: "hint" },
  { value: "handmatig", label: "handmatig" },
]

const EFFECTIVE_FOR_FILTER: Record<ManualStatus, ChecklistItem["effective"]> = {
  open: "open",
  afgerond: "done",
  nvt: "nvt",
}

/** Zonder blok of hoofdregel tonen we eerst zoveel hoofdregels. */
const BLOCK_LIMIT = 8
/** Zoveel PATCH-verzoeken tegelijk bij een bulkactie (er is geen bulk-endpoint). */
const PATCH_CONCURRENCY = 4

type PushNotice = { text: string; details: string[]; boardUrl: string | null }

/** Eén kop in de lijst: een hoofdregel, of (zonder hoofdregels) een sectie. */
type Block = {
  id: string
  code: string | null
  label: string
  items: ChecklistItem[]
}

function pointsLabel(count: number): string {
  return count === 1 ? "1 punt" : `${formatCount(count)} punten`
}

function matchesSearch(item: ChecklistItem, query: string): boolean {
  const q = query.trim().toLowerCase()
  if (!q) return true
  return [item.code, item.group, item.group_label, item.label, item.description, item.auto?.message, item.note].some(
    (value) => value?.toLowerCase().includes(q)
  )
}

/** Code (indien aanwezig) vóór een label, bijv. "S3 Inhoud van de sitemap". */
function BlockTitle({ code, label }: { code: string | null; label: string }) {
  return (
    <>
      {code && <span className="mr-2 tabular-nums">{code}</span>}
      {label}
    </>
  )
}

/**
 * Gedeelde Checklist (fase 2 GEO-checklist, fase 3 Content, fase 4 Kwartaal en Livegang): zijlijst met blokken
 * en hoofdregels, lijst per hoofdregel met status per punt, bulkbalk na aanvinken en een paneel rechts per punt.
 */
export function ChecklistView({
  checklist,
  customerId,
  path = "checklist",
  period,
  itemAction,
  itemDetails,
  phase1Href,
  onChanged,
  notice: extraNotice,
  focus = null,
}: ChecklistViewProps) {
  const [status, setStatus] = useState<StatusFilter>("open")
  const [kind, setKind] = useState<KindFilter>("alle")
  const [section, setSection] = useState<string | null>(null)
  const [group, setGroup] = useState<string | null>(null)
  const [search, setSearch] = useState("")
  const [showAll, setShowAll] = useState(false)
  // Aangevinkte punten (key) en het anker voor Shift+klik.
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [anchor, setAnchor] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [pushing, setPushing] = useState<string | null>(null)
  const [notice, setNotice] = useState<PushNotice | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [sheetKey, setSheetKey] = useState<string | null>(null)

  // Sprong vanuit een andere tab (fase 2 Overzicht, "Eerst oppakken"): bij elke nieuwe nonce het filter toepassen.
  const [focusNonce, setFocusNonce] = useState<number | null>(null)
  if (focus && focus.nonce !== focusNonce) {
    setFocusNonce(focus.nonce)
    setSection(focus.section ?? null)
    setGroup(focus.group ?? null)
    setSearch("")
    setStatus("open")
    setKind("alle")
    setAnchor(null)
    setShowAll(false)
  }

  const sections = checklist.sections
  const grouped = useMemo(() => checklistGroups(sections), [sections])
  const allItems = useMemo(() => sections.flatMap((s) => s.items), [sections])
  const sectionOf = useMemo(() => {
    const map = new Map<string, ChecklistSection>()
    for (const s of sections) for (const item of s.items) map.set(item.key, s)
    return map
  }, [sections])
  const hasCodes = useMemo(() => allItems.some((i) => i.code), [allItems])
  const totalOpen = useMemo(() => allItems.filter((i) => i.effective === "open").length, [allItems])
  // Moment van de scan, als het checklist-object het meegeeft (fase 2, 3, 4 en Livegang hebben `generated_at`).
  const scannedAt = (checklist as { generated_at?: string | null }).generated_at ?? null

  const blocks = useMemo<Block[]>(() => {
    const result: Block[] = []
    for (const s of grouped) {
      if (section && s.key !== section) continue
      for (const g of s.groups) {
        if (group && g.code !== group) continue
        const items = g.items.filter((item) => {
          if (status !== "alle" && item.effective !== EFFECTIVE_FOR_FILTER[status]) return false
          if (kind !== "alle" && itemKind(item) !== kind) return false
          return matchesSearch(item, search)
        })
        if (!items.length) continue
        result.push({
          id: `${s.key}:${g.code ?? ""}`,
          code: g.code,
          label: g.code ? (g.label ?? "") : s.label,
          items,
        })
      }
    }
    return result
  }, [grouped, section, group, status, kind, search])

  const filtersActive = status !== "open" || kind !== "alle" || !!section || !!group || !!search.trim()
  const limited = !section && !group && !search.trim() && !showAll && blocks.length > BLOCK_LIMIT
  const shownBlocks = limited ? blocks.slice(0, BLOCK_LIMIT) : blocks
  const shownItems = shownBlocks.flatMap((b) => b.items)
  const matchCount = blocks.reduce((n, b) => n + b.items.length, 0)
  const selectedItems = shownItems.filter((i) => selected.has(i.key))
  const selectedKeys = selectedItems.map((i) => i.key)
  const pushable = selectedItems.filter((i) => !i.external_url).map((i) => i.key)
  const allShownSelected = shownItems.length > 0 && selectedItems.length === shownItems.length
  const anyGroups = hasCodes && grouped.some((s) => s.groups.some((g) => g.code))

  const sheetItem = sheetKey ? (allItems.find((i) => i.key === sheetKey) ?? null) : null

  /** PATCH per punt (er is geen bulk-endpoint), een paar tegelijk; daarna één keer verversen. */
  async function patchItems(keys: string[], body: { manual_status?: ManualStatus | null; note?: string | null }) {
    if (!keys.length) return
    setBusy(true)
    setError(null)
    const failures: string[] = []
    const queue = [...keys]
    async function worker() {
      for (let key = queue.shift(); key !== undefined; key = queue.shift()) {
        try {
          await apiFetch(`/customers/${customerId}/${path}/${key}${periodQuery(period)}`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          })
        } catch (err) {
          failures.push((err as Error).message)
        }
      }
    }
    try {
      await Promise.all(Array.from({ length: Math.min(PATCH_CONCURRENCY, keys.length) }, worker))
      if (failures.length) {
        const unique = [...new Set(failures)]
        setError(
          keys.length > 1
            ? `${failures.length} van ${keys.length} punten niet bijgewerkt: ${unique.join(" ")}`
            : unique.join(" ")
        )
      }
      await onChanged()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  function changeStatus(keys: string[], choice: ChecklistStatusChoice) {
    return patchItems(keys, { manual_status: choice === "auto" ? null : choice })
  }

  async function bulkStatus(choice: ManualStatus) {
    await changeStatus(selectedKeys, choice)
    clearSelection()
  }

  async function pushItems(keys: string[]) {
    if (!keys.length) return
    if (keys.length > 1 && !window.confirm(`${keys.length} checklistpunten als items naar Monday doorzetten?`)) return
    setBusy(true)
    setNotice(null)
    setError(null)
    setPushing(`0 / ${keys.length}`)
    try {
      const summary = await pushToMonday({ kind: "checklist", customerId, path, period }, keys, (done, total) =>
        setPushing(`${done} / ${total}`)
      )
      setNotice({ text: describeMondayPush(summary), details: summary.messages, boardUrl: summary.board_url })
      await onChanged()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setPushing(null)
      setBusy(false)
    }
  }

  async function bulkPush() {
    await pushItems(pushable)
    clearSelection()
  }

  /**
   * Vinkje aangeklikt. Zonder Shift (of zonder geldig anker) één punt aan/uit en wordt dit het anker.
   * Met Shift krijgt alles tussen anker en klik de nieuwe stand van het aangeklikte punt; het anker blijft.
   */
  function handleSelect(key: string, shift: boolean) {
    const keys = shownItems.map((i) => i.key)
    const target = keys.indexOf(key)
    if (target < 0) return
    const from = shift && anchor ? keys.indexOf(anchor) : -1
    const range = from < 0 ? [key] : keys.slice(Math.min(from, target), Math.max(from, target) + 1)
    setSelected((prev) => {
      const next = new Set(prev)
      const deselect = prev.has(key)
      for (const k of range) {
        if (deselect) next.delete(k)
        else next.add(k)
      }
      return next
    })
    if (from < 0) setAnchor(key)
  }

  function toggleAllShown() {
    setSelected((prev) => {
      const next = new Set(prev)
      for (const item of shownItems) {
        if (allShownSelected) next.delete(item.key)
        else next.add(item.key)
      }
      return next
    })
    setAnchor(null)
  }

  function clearSelection() {
    setSelected(new Set())
    setAnchor(null)
  }

  function chooseFilter(next: { section?: string | null; group?: string | null }) {
    setSection(next.section ?? null)
    setGroup(next.group ?? null)
    setAnchor(null)
  }

  function clearFilters() {
    chooseFilter({})
    setSearch("")
    setKind("alle")
    setStatus("open")
  }

  function itemMenu(item: ChecklistItem): ActionMenuItem[] {
    const items: ActionMenuItem[] = [{ label: "Bekijken", icon: <Eye aria-hidden="true" />, onSelect: () => setSheetKey(item.key) }]
    const action = itemAction?.(item) ?? null
    if (action) items.push({ label: action.label, icon: <ArrowRight aria-hidden="true" />, onSelect: action.onClick })
    if (item.external_url) {
      items.push({ label: "Open in Monday", icon: <ExternalLink aria-hidden="true" />, href: item.external_url, newTab: true })
    } else {
      items.push({
        label: "Naar Monday",
        icon: <Send aria-hidden="true" />,
        disabled: busy,
        onSelect: () => void pushItems([item.key]),
      })
    }
    items.push(
      { separator: true },
      {
        label: "Markeer afgerond",
        icon: <Check aria-hidden="true" />,
        disabled: busy || item.effective === "done",
        onSelect: () => void changeStatus([item.key], "afgerond"),
      },
      {
        label: "Markeer n.v.t.",
        icon: <Minus aria-hidden="true" />,
        disabled: busy || item.effective === "nvt",
        onSelect: () => void changeStatus([item.key], "nvt"),
      }
    )
    if (item.effective !== "open") {
      items.push({
        label: "Zet terug op open",
        icon: <RotateCcw aria-hidden="true" />,
        disabled: busy,
        onSelect: () => void changeStatus([item.key], "open"),
      })
    }
    return items
  }

  return (
    <div className="grid items-start gap-6 lg:grid-cols-[320px_minmax(0,1fr)]">
      <ChecklistSidebar
        grouped={grouped}
        showGroups={anyGroups}
        totalOpen={totalOpen}
        section={section}
        group={group}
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
              placeholder={hasCodes ? "Zoek op code of tekst" : "Zoek op tekst"}
              aria-label={hasCodes ? "Zoek op code of tekst" : "Zoek op tekst"}
              className="rounded-lg bg-card pl-9 text-[13px] md:text-[13px]"
            />
          </div>
          <FilterSelect
            label="Status"
            value={status}
            options={STATUS_FILTER_OPTIONS}
            onChange={(value) => {
              setStatus(value)
              setAnchor(null)
            }}
          />
          <FilterSelect
            label="Soort"
            value={kind}
            options={KIND_FILTER_OPTIONS}
            onChange={(value) => {
              setKind(value)
              setAnchor(null)
            }}
          />
          <span className="ml-auto text-[13px] whitespace-nowrap text-muted-foreground tabular-nums">
            {pointsLabel(matchCount)}
          </span>
        </div>

        {extraNotice}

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

        {selectedItems.length > 0 && (
          <div className="sticky top-2 z-20 flex flex-wrap items-center gap-2 rounded-xl border bg-card px-4 py-2.5 shadow-sm">
            <span className="mr-2 text-[13px] font-semibold tabular-nums">{selectedItems.length} geselecteerd</span>
            <Button size="sm" variant="outline" disabled={busy} onClick={() => void bulkStatus("afgerond")}>
              Markeer afgerond
            </Button>
            <Button size="sm" variant="outline" disabled={busy} onClick={() => void bulkStatus("nvt")}>
              N.v.t.
            </Button>
            <Button size="sm" variant="outline" disabled={busy} onClick={() => void bulkStatus("open")}>
              Markeer open
            </Button>
            <Button size="sm" variant="outline" disabled={busy || pushable.length === 0} onClick={() => void bulkPush()}>
              {pushing ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Send aria-hidden="true" />}
              {pushing ? `Doorzetten… ${pushing}` : `Naar Monday (${pushable.length})`}
            </Button>
            {busy && !pushing && <Loader2 className="size-4 animate-spin text-muted-foreground" aria-label="Bezig" />}
            <span className="ml-auto hidden text-xs text-muted-foreground xl:inline">Tip: Shift+klik selecteert een reeks.</span>
            <Button size="sm" variant="link" className="px-1 text-[13px]" onClick={clearSelection}>
              Selectie wissen
            </Button>
          </div>
        )}

        <div className="rounded-xl border bg-card">
          {shownItems.length > 0 && (
            <div className="flex items-center gap-3 border-b px-4 py-2 text-xs text-muted-foreground">
              <input
                type="checkbox"
                className="size-4 cursor-pointer accent-foreground"
                checked={allShownSelected}
                onChange={toggleAllShown}
                aria-label="Alle zichtbare punten selecteren"
                id={`checklist-${path}-select-all`}
              />
              <label htmlFor={`checklist-${path}-select-all`} className="cursor-pointer">
                Alles selecteren
              </label>
              <span className="ml-auto">Shift+klik selecteert een reeks</span>
            </div>
          )}

          <ul>
            {shownBlocks.map((block) => (
              <li key={block.id} className="border-b last:border-b-0">
                <div className="flex items-baseline gap-3 bg-muted/40 px-4 py-2.5 text-[13px]">
                  <span className="min-w-0 flex-1 font-semibold">
                    <BlockTitle code={block.code} label={block.label} />
                  </span>
                  <span className="shrink-0 text-xs text-muted-foreground tabular-nums">
                    {status === "open" ? `${formatCount(block.items.length)} open` : pointsLabel(block.items.length)}
                  </span>
                </div>
                <ul className="divide-y border-t">
                  {block.items.map((item) => (
                    <ItemRow
                      key={item.key}
                      item={item}
                      showCode={hasCodes}
                      selected={selected.has(item.key)}
                      busy={busy}
                      menu={itemMenu(item)}
                      onToggleSelected={(shift) => handleSelect(item.key, shift)}
                      onOpen={() => setSheetKey(item.key)}
                      onStatus={(choice) => void changeStatus([item.key], choice)}
                    />
                  ))}
                </ul>
              </li>
            ))}
          </ul>

          {shownItems.length === 0 && (
            <div className="space-y-3 px-4 py-10 text-center text-[13px] text-muted-foreground">
              <p>Geen punten voor dit filter.</p>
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
                Nog {blocks.length - BLOCK_LIMIT} {anyGroups ? "hoofdregels" : "onderdelen"}. Kies links een blok
                {anyGroups ? " of hoofdregel" : ""} om de lijst korter te maken.
              </span>
              <Button size="sm" variant="link" className="h-auto px-0 text-[13px]" onClick={() => setShowAll(true)}>
                Alles tonen
              </Button>
            </div>
          )}
        </div>
      </div>

      <ChecklistSheet
        item={sheetItem}
        sectionLabel={sheetItem ? (sectionOf.get(sheetItem.key)?.label ?? null) : null}
        scannedAt={scannedAt}
        busy={busy}
        pushing={pushing}
        error={error}
        action={sheetItem ? (itemAction?.(sheetItem) ?? null) : null}
        details={sheetItem ? itemDetails?.(sheetItem) : undefined}
        phase1Href={phase1Href}
        onClose={() => setSheetKey(null)}
        onStatus={(choice) => sheetItem && void changeStatus([sheetItem.key], choice)}
        onNote={(note) => sheetItem && void patchItems([sheetItem.key], { note })}
        onPush={() => sheetItem && void pushItems([sheetItem.key])}
      />
    </div>
  )
}

type ItemRowProps = {
  item: ChecklistItem
  showCode: boolean
  selected: boolean
  busy: boolean
  menu: ActionMenuItem[]
  /** shift: Shift ingedrukt, dan selecteren we een reeks vanaf het anker. */
  onToggleSelected: (shift: boolean) => void
  onOpen: () => void
  onStatus: (choice: ChecklistStatusChoice) => void
}

/** Eén punt: vinkje, ernst, code, tekst, omvang, status en menu. Klik op de regel opent het paneel. */
function ItemRow({ item, showCode, selected, busy, menu, onToggleSelected, onOpen, onStatus }: ItemRowProps) {
  const code = item.code ?? null
  const muted = item.effective !== "open"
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
        aria-label={`${code ? `${code} ` : ""}${item.label} selecteren`}
      />
      <button
        type="button"
        onClick={onOpen}
        className={cn(
          "grid min-w-0 flex-1 items-center gap-3 rounded-md py-1 text-left text-[13px] focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
          showCode ? "grid-cols-[6.5rem_3.5rem_minmax(0,1fr)_auto]" : "grid-cols-[6.5rem_minmax(0,1fr)_auto]"
        )}
      >
        <ItemSeverity item={item} />
        {showCode && <span className="tabular-nums">{code ?? ""}</span>}
        <span className={cn("min-w-0 truncate", muted && "text-muted-foreground")} title={item.label}>
          {item.label}
        </span>
        <span className="text-xs whitespace-nowrap text-muted-foreground tabular-nums">{itemExtent(item)}</span>
      </button>
      <ChecklistStatusSelect item={item} disabled={busy} onChange={onStatus} />
      <ActionMenu items={menu} ariaLabel={`Acties voor ${item.label}`} />
    </li>
  )
}

/** Zijlijst: "Alle open punten", per sectie een kopje en (als die er zijn) de hoofdregels met het aantal open. */
function ChecklistSidebar({
  grouped,
  showGroups,
  totalOpen,
  section,
  group,
  onChoose,
}: {
  grouped: ReturnType<typeof checklistGroups>
  showGroups: boolean
  totalOpen: number
  section: string | null
  group: string | null
  onChoose: (next: { section?: string | null; group?: string | null }) => void
}) {
  const allActive = !section && !group
  return (
    <nav aria-label="Checklist per onderdeel" className="rounded-xl border bg-card p-2 lg:sticky lg:top-2">
      <button
        type="button"
        aria-pressed={allActive}
        onClick={() => onChoose({})}
        className={cn(
          "flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-[13px] transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
          allActive ? "bg-muted font-semibold text-foreground" : "font-medium hover:bg-muted/60"
        )}
      >
        Alle open punten
        <span className="text-xs font-normal text-muted-foreground tabular-nums">{formatCount(totalOpen)}</span>
      </button>
      {grouped.map((s) => {
        const sectionActive = section === s.key && !group
        const sectionOpen = s.groups.reduce((n, g) => n + g.items.filter((i) => i.effective === "open").length, 0)
        const rules = showGroups ? s.groups.filter((g) => g.code) : []
        return (
          <div key={s.key} className="pt-3">
            <button
              type="button"
              aria-pressed={sectionActive}
              onClick={() => onChoose({ section: s.key })}
              className={cn(
                "flex w-full items-center justify-between gap-3 rounded-lg px-3 py-1.5 text-left text-[11px] font-semibold tracking-wide uppercase transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
                sectionActive ? "bg-muted text-foreground" : "text-muted-foreground hover:bg-muted/60 hover:text-foreground"
              )}
            >
              <span className="min-w-0 truncate">{s.label}</span>
              <span className="tabular-nums">{formatCount(sectionOpen)}</span>
            </button>
            {rules.length > 0 && (
              <ul>
                {rules.map((g) => {
                  const active = group === g.code
                  const open = g.items.filter((i) => i.effective === "open").length
                  return (
                    <li key={g.code}>
                      <button
                        type="button"
                        aria-pressed={active}
                        onClick={() => onChoose({ group: g.code })}
                        title={`${open} open van ${g.items.length}`}
                        className={cn(
                          "flex w-full items-center gap-3 rounded-lg px-3 py-1.5 text-left text-[13px] transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
                          active ? "bg-muted font-medium text-foreground" : "hover:bg-muted/60",
                          !active && open === 0 && "text-muted-foreground/70"
                        )}
                      >
                        <span className={cn("w-10 shrink-0 whitespace-nowrap tabular-nums", !active && "text-muted-foreground")}>
                          {g.code}
                        </span>
                        <span className="min-w-0 flex-1 truncate">{g.label ?? g.code}</span>
                        <span className="text-xs text-muted-foreground tabular-nums">{formatCount(open)}</span>
                      </button>
                    </li>
                  )
                })}
              </ul>
            )}
          </div>
        )
      })}
    </nav>
  )
}
