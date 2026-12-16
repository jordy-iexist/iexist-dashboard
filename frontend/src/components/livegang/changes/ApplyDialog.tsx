"use client"

import { ArrowUpRight, Check, Loader2, X } from "lucide-react"
import { useEffect, useMemo, useRef, useState } from "react"

import { Checkbox } from "@/components/livegang/changes/Checkbox"
import { usePreview, type WriteFlow } from "@/components/livegang/changes/context"
import { wordpressFacts } from "@/components/livegang/changes/WordPressLine"
import { Dot, HollowDot } from "@/components/livegang/scan/ui"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import {
  applyRef,
  canApply,
  clientApproval,
  confirmApply,
  confirmPublish,
  confirmRevert,
  fetchApproved,
  prepareApply,
  preparePublish,
  prepareRevert,
  shortDateTime,
  SiteChangesError,
  TOPIC_LABELS,
  type ApplyMode,
  type ApplyOutcome,
  type ApplyResponse,
  type ApplyResult,
  type ApprovedResponse,
  type ChangeItem,
  type PrepareItem,
  type PrepareResponse,
} from "@/lib/site-changes"
import { cn } from "@/lib/utils"

/** Zoveel punten mag één `prepare` bevatten (afspraak met de backend). */
const MAX_ITEMS = 60

/** Na het uitvinken zo lang wachten voordat het plan opnieuw wordt voorbereid. */
const REPREPARE_DELAY = 400

type Phase = "choose" | "preparing" | "review" | "running" | "result" | "error"

/** Samenvatting van een afgeronde schrijfactie, voor de regel in de paginakop. */
export type WriteSummary = {
  kind: WriteFlow["kind"]
  at: string
  text: string
  /** Pagina's waarop iets is gebeurd. */
  pageUrls: string[]
}

const OUTCOME_LABELS: Record<ApplyOutcome, string> = {
  live_verified: "Live gecontroleerd",
  live_not_seen: "Nog niet live teruggezien",
  concept: "Concept klaar",
  failed: "Mislukt",
  skipped: "Overgeslagen",
  changed: "Er is iets veranderd",
}

function plural(count: number, one: string, many: string) {
  return `${count} ${count === 1 ? one : many}`
}

/** "2 live gecontroleerd · 1 nog niet live · 2 concepten · 1 mislukt". */
export function resultSummary(results: ApplyResult[]) {
  const count = (outcome: ApplyOutcome) => results.filter((r) => r.outcome === outcome).length
  return [
    count("live_verified") ? `${count("live_verified")} live gecontroleerd` : null,
    count("live_not_seen") ? `${count("live_not_seen")} nog niet live` : null,
    count("concept") ? plural(count("concept"), "concept", "concepten") : null,
    count("failed") ? `${count("failed")} mislukt` : null,
    count("changed") ? `${count("changed")} veranderd` : null,
    count("skipped") ? `${count("skipped")} overgeslagen` : null,
  ]
    .filter(Boolean)
    .join(" · ")
}

function pathOf(url: string | null | undefined) {
  if (!url) return "Pagina"
  try {
    const parsed = new URL(url)
    return parsed.pathname + parsed.search || "/"
  } catch {
    return url
  }
}

function groupBy<T>(rows: T[], keyOf: (row: T) => string) {
  const groups = new Map<string, T[]>()
  for (const row of rows) {
    const key = keyOf(row)
    groups.set(key, [...(groups.get(key) ?? []), row])
  }
  return [...groups.entries()]
}

function itemName(item: ChangeItem | undefined, fallback: string) {
  if (!item) return fallback
  return item.title || TOPIC_LABELS[item.topic] || fallback
}

function modeOf(item: ChangeItem | undefined, prepared?: PrepareItem): ApplyMode | null {
  return prepared?.mode ?? item?.apply?.mode ?? null
}

/**
 * Venster voor elke schrijfactie naar WordPress. Altijd eerst `prepare` (alleen lezen) en het plan
 * tonen: site, pagina, route, nu live → wordt en wat niet kan. Pas "Ja, …" stuurt het
 * `confirm_token`; daarna de uitkomst per punt. Bij `choose` gaat daar het kiezen van punten
 * over alle pagina's aan vooraf.
 */
export function ApplyDialog({
  customerId,
  flow,
  onClose,
  onWritten,
}: {
  customerId: string
  flow: WriteFlow
  onClose: () => void
  /** Na een bevestigde schrijfactie (ook als die mislukte): verversen. */
  onWritten: (summary: WriteSummary | null) => void
}) {
  const [current, setCurrent] = useState<WriteFlow>(flow)
  const [phase, setPhase] = useState<Phase>(flow.kind === "choose" ? "choose" : "preparing")
  // Kiezen (venster "Doorvoeren op de site").
  const [approved, setApproved] = useState<ApprovedResponse | null>(null)
  const [chosen, setChosen] = useState<Set<string>>(new Set())
  // Voorbereid plan.
  const [planItems, setPlanItems] = useState<PrepareItem[]>([])
  const [included, setIncluded] = useState<Set<string>>(new Set())
  const [token, setToken] = useState<string | null>(null)
  const [reprepping, setReprepping] = useState(false)
  const [reviewError, setReviewError] = useState<string | null>(null)
  // Uitkomst.
  const [results, setResults] = useState<ApplyResult[]>([])
  const [finishedAt, setFinishedAt] = useState<string | null>(null)
  const [error, setError] = useState<{ message: string; changed: boolean } | null>(null)

  const request = useRef(0)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  // Alle bekende punten (voor titels en opnieuw proberen), op sleutel.
  const known = useRef(new Map<string, ChangeItem>())

  function remember(items: ChangeItem[]) {
    for (const item of items) known.current.set(item.key, item)
  }

  function runPrepare(target: WriteFlow, keys: string[] | null): Promise<PrepareResponse> {
    if (target.kind === "publish") return preparePublish(customerId, target.url)
    if (target.kind === "revert") return prepareRevert(customerId, target.item)
    if (target.kind === "apply") {
      const items = keys === null ? target.items : target.items.filter((item) => keys.includes(item.key))
      return prepareApply(customerId, items.map(applyRef))
    }
    return Promise.reject(new Error("Niets voor te bereiden."))
  }

  /** Laadt de punten (kiezen) of het plan. Zet pas state na het antwoord. */
  async function load(target: WriteFlow, keys: string[] | null) {
    const id = ++request.current
    try {
      if (target.kind === "choose") {
        const data = await fetchApproved(customerId)
        if (id !== request.current) return
        const items = data.pages.flatMap((p) => p.items)
        remember(items)
        setApproved(data)
        setChosen(new Set(items.filter(canApply).map((i) => i.key)))
        return
      }
      const plan = await runPrepare(target, keys)
      if (id !== request.current) return
      const items = plan.items ?? []
      setToken(plan.confirm_token)
      setReprepping(false)
      setReviewError(null)
      if (keys === null) {
        setPlanItems(items)
        setIncluded(new Set(items.filter((i) => i.can_apply).map((i) => i.source_key)))
      } else {
        // Opnieuw voorbereid na uitvinken: alleen de nog gekozen punten bijwerken; de rest blijft uitgevinkt staan.
        const fresh = new Map(items.map((i) => [i.source_key, i]))
        setPlanItems((prev) => prev.map((i) => fresh.get(i.source_key) ?? i))
      }
      setPhase("review")
    } catch (err) {
      if (id !== request.current) return
      const message = (err as Error).message
      if (keys !== null && target.kind !== "choose") {
        setReprepping(false)
        setReviewError(message)
        return
      }
      setError({ message, changed: isChanged(err) })
      setPhase("error")
    }
  }

  // Eerste keer: het venster opent met de meegegeven flow.
  const started = useRef(false)
  useEffect(() => {
    if (started.current) return
    started.current = true
    if (flow.kind === "apply") remember(flow.items)
    if (flow.kind === "revert") remember([flow.item])
    void load(flow, null)
    return () => {
      if (timer.current) clearTimeout(timer.current)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  /** Een nieuwe flow in hetzelfde venster (Publiceren vanuit de uitkomst, opnieuw proberen). */
  function begin(next: WriteFlow) {
    if (timer.current) clearTimeout(timer.current)
    if (next.kind === "apply") remember(next.items)
    if (next.kind === "revert") remember([next.item])
    setCurrent(next)
    setPhase(next.kind === "choose" ? "choose" : "preparing")
    setPlanItems([])
    setIncluded(new Set())
    setToken(null)
    setReprepping(false)
    setReviewError(null)
    setResults([])
    setError(null)
    void load(next, null)
  }

  function toggleIncluded(key: string, on: boolean) {
    const next = new Set(included)
    if (on) next.add(key)
    else next.delete(key)
    setIncluded(next)
    // Het token dekt precies de voorbereide set; na uitvinken opnieuw voorbereiden.
    setToken(null)
    setReviewError(null)
    if (timer.current) clearTimeout(timer.current)
    const keys = planItems.filter((i) => i.can_apply && next.has(i.source_key)).map((i) => i.source_key)
    if (keys.length === 0) {
      request.current++
      setReprepping(false)
      return
    }
    setReprepping(true)
    timer.current = setTimeout(() => void load(current, keys), REPREPARE_DELAY)
  }

  async function confirm() {
    if (!token) return
    setPhase("running")
    try {
      const response: ApplyResponse =
        current.kind === "publish"
          ? await confirmPublish(customerId, token)
          : current.kind === "revert"
            ? await confirmRevert(customerId, token)
            : await confirmApply(customerId, token)
      const list = response.results ?? []
      const at = new Date().toISOString()
      setResults(list)
      setFinishedAt(at)
      setPhase("result")
      const planPages = new Map(planItems.map((p) => [p.source_key, p.page_url]))
      const pageUrls = [
        ...new Set(list.map((r) => r.page_url || planPages.get(r.source_key) || "").filter(Boolean)),
      ]
      if (current.kind === "publish" && pageUrls.length === 0) pageUrls.push(current.url)
      onWritten({ kind: current.kind, at, text: resultSummary(list), pageUrls })
    } catch (err) {
      setError({ message: (err as Error).message, changed: isChanged(err) })
      setPhase("error")
      onWritten(null)
    }
  }

  const running = phase === "running"

  return (
    <Dialog open onOpenChange={(open) => !open && !running && onClose()}>
      <DialogContent
        className="flex max-h-[90vh] w-[96vw] flex-col gap-0 overflow-hidden p-0 sm:max-w-2xl"
        onInteractOutside={(e) => e.preventDefault()}
        onEscapeKeyDown={(e) => running && e.preventDefault()}
      >
        {phase === "choose" && (
          <ChoosePhase
            data={approved}
            chosen={chosen}
            onChange={setChosen}
            onCancel={onClose}
            onNext={(items) => begin({ kind: "apply", items, selectable: true })}
          />
        )}
        {phase === "preparing" && (
          <Waiting
            title={titleFor(current, [])}
            text="Het dashboard haalt op wat er nu live staat en wat er verandert. Er wordt nog niets geschreven."
          />
        )}
        {phase === "review" && (
          <ReviewPhase
            customerId={customerId}
            flow={current}
            known={known.current}
            items={planItems}
            included={included}
            onToggle={toggleIncluded}
            canConfirm={!!token && !reprepping}
            reprepping={reprepping}
            reviewError={reviewError}
            onCancel={onClose}
            onConfirm={() => void confirm()}
          />
        )}
        {phase === "running" && <Waiting title={runningTitle(current)} text={runningText(current)} />}
        {phase === "result" && (
          <ResultPhase
            customerId={customerId}
            flow={current}
            known={known.current}
            plan={planItems}
            results={results}
            at={finishedAt}
            onPublish={(url) => begin({ kind: "publish", url })}
            onRetry={(keys) => {
              if (current.kind === "apply") {
                const items = keys.map((k) => known.current.get(k)).filter((i): i is ChangeItem => !!i)
                begin({ kind: "apply", items, selectable: items.length > 1 })
              } else begin(current)
            }}
            onClose={onClose}
          />
        )}
        {phase === "error" && error && (
          <ErrorPhase
            flow={current}
            error={error}
            onRetry={() => begin(current)}
            onClose={onClose}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}

function isChanged(err: unknown) {
  const message = err instanceof Error ? err.message : ""
  return (err instanceof SiteChangesError && (err.status === 409 || err.status === 410)) || /veranderd|verlopen/i.test(message)
}

// --- titels --------------------------------------------------------------------

function titleFor(flow: WriteFlow, items: PrepareItem[], count?: number): string {
  if (flow.kind === "publish") return `${flow.path || pathOf(flow.url)} publiceren?`
  if (flow.kind === "revert") return "Terugdraaien naar de oude tekst?"
  if (flow.kind === "apply") {
    if (!flow.selectable && flow.items.length === 1) {
      const item = flow.items[0]
      const name = itemName(item, "Tekst")
      return modeOf(item, items[0]) === "elementor" ? `${name} als concept zetten?` : `${name} live zetten?`
    }
    const n = count ?? flow.items.length
    return `${plural(n, "punt", "punten")} doorvoeren?`
  }
  return "Doorvoeren op de site"
}

function runningTitle(flow: WriteFlow) {
  if (flow.kind === "publish") return "Bezig met publiceren…"
  if (flow.kind === "revert") return "Bezig met terugdraaien…"
  return "Bezig met doorvoeren…"
}

function runningText(flow: WriteFlow) {
  if (flow.kind === "publish") return "Elementor publiceert de pagina; daarna controleert het dashboard de live pagina."
  if (flow.kind === "revert") return "De oude tekst gaat terug; daarna controleert het dashboard de pagina."
  return "WordPress bijwerken… daarna controleert het dashboard de live pagina. Sluit dit venster niet."
}

// --- onderdelen ----------------------------------------------------------------

function Header({ title, description }: { title: React.ReactNode; description?: React.ReactNode }) {
  return (
    <DialogHeader className="border-b px-6 pt-5 pb-4 pr-12">
      <DialogTitle className="text-lg">{title}</DialogTitle>
      {description ? (
        <DialogDescription className="text-[13px]">{description}</DialogDescription>
      ) : (
        <DialogDescription className="sr-only">Doorvoeren via WordPress</DialogDescription>
      )}
    </DialogHeader>
  )
}

function Footer({ summary, children }: { summary?: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-3 border-t bg-[#f9fafb] px-6 py-4 dark:bg-muted/40">
      <div className="min-w-0 flex-1 basis-60 text-[13px]">{summary}</div>
      <div className="flex flex-wrap gap-2">{children}</div>
    </div>
  )
}

function Waiting({ title, text }: { title: string; text: string }) {
  return (
    <>
      <Header title={title} />
      <div className="flex items-center gap-3 px-6 py-8 text-[13px] text-muted-foreground">
        <Loader2 className="size-4 animate-spin" aria-hidden="true" />
        <span>{text}</span>
      </div>
    </>
  )
}

/** "Nu" (doorgestreept) → "Wordt". */
function NowBecomes({ now, next }: { now: string | null; next: string | null }) {
  return (
    <dl className="grid grid-cols-[3.5rem_minmax(0,1fr)] gap-x-3 gap-y-1 rounded-lg border bg-card px-3 py-2 text-xs">
      <dt className="text-muted-foreground">Nu</dt>
      <dd className="line-clamp-3 whitespace-pre-wrap text-muted-foreground line-through [overflow-wrap:anywhere]">
        {now || <span className="no-underline">leeg</span>}
      </dd>
      <dt className="text-muted-foreground">Wordt</dt>
      <dd className="line-clamp-4 whitespace-pre-wrap [overflow-wrap:anywhere]">{next || "leeg"}</dd>
    </dl>
  )
}

function PreviewButton({ customerId, url }: { customerId: string; url: string }) {
  const preview = usePreview(customerId, url)
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <Button size="sm" variant="outline" disabled={preview.busy} onClick={() => void preview.open()}>
        {preview.busy && <Loader2 className="animate-spin" aria-hidden="true" />}
        Preview bekijken <ArrowUpRight aria-hidden="true" />
      </Button>
      {preview.editUrl && (
        <a
          href={preview.editUrl}
          target="_blank"
          rel="noreferrer noopener"
          className="inline-flex items-center gap-1 text-xs font-medium hover:underline"
        >
          Open in Elementor <ArrowUpRight className="size-3" aria-hidden="true" />
        </a>
      )}
      {preview.error && <span className="text-xs text-red-700 dark:text-red-400">{preview.error}</span>}
    </span>
  )
}

// --- kiezen ----------------------------------------------------------------------

function ChoosePhase({
  data,
  chosen,
  onChange,
  onCancel,
  onNext,
}: {
  data: ApprovedResponse | null
  chosen: Set<string>
  onChange: (next: Set<string>) => void
  onCancel: () => void
  onNext: (items: ChangeItem[]) => void
}) {
  const pages = useMemo(() => (data?.pages ?? []).filter((p) => p.items.length > 0), [data])
  const all = useMemo(() => pages.flatMap((p) => p.items), [pages])
  const selectable = all.filter(canApply)
  const picked = selectable.filter((i) => chosen.has(i.key))
  const live = picked.filter((i) => i.apply?.mode === "rankmath").length
  const concept = picked.length - live
  const conceptPages = new Set(
    pages.filter((p) => p.items.some((i) => chosen.has(i.key) && i.apply?.mode === "elementor")).map((p) => p.url)
  ).size
  const wp = data?.wordpress ?? null
  const tooMany = picked.length > MAX_ITEMS

  function set(keys: string[], on: boolean) {
    const next = new Set(chosen)
    for (const key of keys) {
      if (on) next.add(key)
      else next.delete(key)
    }
    onChange(next)
  }

  const description = (
    <>
      {wp?.site_name ? `${wp.site_name} · ` : ""}
      {wp ? (wp.connected ? `WordPress ${wordpressFacts(wp).toLowerCase()}. ` : "WordPress niet gekoppeld. ") : ""}
      Alleen goedgekeurde punten met een tekst staan hier. Er gaat niets naar de site voordat je in de volgende stap
      bevestigt.
    </>
  )

  return (
    <>
      <Header title="Doorvoeren op de site" description={description} />
      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-4">
        {data === null ? (
          <p className="flex items-center gap-2 py-4 text-[13px] text-muted-foreground">
            <Loader2 className="size-4 animate-spin" aria-hidden="true" /> Goedgekeurde punten laden…
          </p>
        ) : all.length === 0 ? (
          <p className="py-4 text-[13px] text-muted-foreground">Er zijn geen goedgekeurde punten om door te voeren.</p>
        ) : (
          <div className="space-y-3">
            <div className="flex items-center gap-4 text-xs">
              <span className="min-w-0 flex-1 text-muted-foreground">
                {plural(all.length, "goedgekeurd punt", "goedgekeurde punten")} op{" "}
                {plural(pages.length, "pagina", "pagina's")}
              </span>
              <button type="button" className="font-medium hover:underline" onClick={() => set(selectable.map((i) => i.key), true)}>
                Alles aan
              </button>
              <button type="button" className="font-medium hover:underline" onClick={() => onChange(new Set())}>
                Alles uit
              </button>
            </div>
            {pages.map((page) => {
              const options = page.items.filter(canApply)
              const on = options.filter((i) => chosen.has(i.key)).length
              return (
                <section key={page.url} className="overflow-hidden rounded-lg border">
                  <div className="flex items-center gap-3 border-b bg-[#f9fafb] px-4 py-2.5 text-[13px] dark:bg-muted/40">
                    <Checkbox
                      label={`Alle punten op ${page.path || pathOf(page.url)}`}
                      checked={options.length > 0 && on === options.length}
                      indeterminate={on > 0}
                      disabled={options.length === 0}
                      onChange={(checked) => set(options.map((i) => i.key), checked)}
                    />
                    <span className="min-w-0 flex-1 truncate font-medium">{page.path || pathOf(page.url)}</span>
                    <span className="text-xs text-muted-foreground tabular-nums">
                      {on} van {options.length}
                    </span>
                  </div>
                  <ul className="divide-y">
                    {page.items.map((item) => {
                      const ok = canApply(item)
                      const value = item.approved_value ?? item.proposed_value
                      const right = item.applied?.concept
                        ? "Staat als concept"
                        : !ok
                          ? item.apply?.blocked_reason || "Zelf doorvoeren"
                          : item.apply?.mode === "elementor"
                            ? "Als concept"
                            : "Direct live"
                      return (
                        <li key={item.key} className="flex items-start gap-3 px-4 py-2.5 text-[13px]">
                          <Checkbox
                            className="mt-0.5"
                            label={item.title}
                            checked={ok && chosen.has(item.key)}
                            disabled={!ok}
                            onChange={(checked) => set([item.key], checked)}
                          />
                          <div className={cn("min-w-0 flex-1 space-y-0.5", !ok && "text-muted-foreground")}>
                            <p className="[overflow-wrap:anywhere]">
                              {item.title}
                              {clientApproval(item) ? <span className="text-muted-foreground"> · akkoord klant</span> : null}
                            </p>
                            {value && (
                              <p className="line-clamp-2 text-xs [overflow-wrap:anywhere]">
                                {item.current_value && (
                                  <>
                                    <span className="text-muted-foreground line-through">{item.current_value}</span>
                                    <span className="text-muted-foreground"> → </span>
                                  </>
                                )}
                                {value}
                              </p>
                            )}
                          </div>
                          <span className="max-w-48 shrink-0 text-right text-xs text-muted-foreground">{right}</span>
                        </li>
                      )
                    })}
                  </ul>
                </section>
              )
            })}
          </div>
        )}
      </div>
      <Footer
        summary={
          <>
            <p className="font-semibold">
              {picked.length} gekozen
              {live ? ` · ${live} direct live` : ""}
              {concept ? ` · ${concept} als concept op ${plural(conceptPages, "pagina", "pagina's")}` : ""}
            </p>
            <p className="text-xs text-muted-foreground">
              {tooMany
                ? `Kies maximaal ${MAX_ITEMS} punten per keer.`
                : "Hierna zie je per punt wat er nu live staat en wat het wordt; pas daarna bevestig je."}
            </p>
          </>
        }
      >
        <Button variant="outline" onClick={onCancel}>
          Annuleren
        </Button>
        <Button disabled={picked.length === 0 || tooMany} onClick={() => onNext(picked)}>
          Bekijk wat er verandert ({picked.length})
        </Button>
      </Footer>
    </>
  )
}

// --- bevestigen ------------------------------------------------------------------

function ReviewPhase({
  customerId,
  flow,
  known,
  items,
  included,
  onToggle,
  canConfirm,
  reprepping,
  reviewError,
  onCancel,
  onConfirm,
}: {
  customerId: string
  flow: WriteFlow
  known: Map<string, ChangeItem>
  items: PrepareItem[]
  included: Set<string>
  onToggle: (key: string, on: boolean) => void
  canConfirm: boolean
  reprepping: boolean
  reviewError: string | null
  onCancel: () => void
  onConfirm: () => void
}) {
  const selectable = flow.kind === "apply" && flow.selectable
  const go = items.filter((i) => i.can_apply && included.has(i.source_key))
  const n = go.length
  const live = go.filter((i) => modeOf(known.get(i.source_key), i) !== "elementor").length
  const concept = n - live
  const first = items.find((i) => i.site_name) ?? items[0]
  const site = first?.site_name
    ? `${first.site_name}${first.shared_by ? ` · koppeling van ${first.shared_by}` : ""}`
    : null

  let description: string
  if (flow.kind === "publish") {
    description =
      "Alle concepten op deze pagina gaan tegelijk live. Elementor publiceert per pagina, niet per wijziging. Daarna controleert het dashboard de live pagina."
  } else if (flow.kind === "revert") {
    const engine = flow.item.applied?.via === "elementor" ? "in Elementor" : "in Rank Math"
    description = `Het dashboard zet de oude tekst terug ${engine} en controleert de pagina. Het punt gaat terug naar Doorvoeren in WordPress.`
  } else {
    description = [
      live ? "Direct live: het dashboard schrijft in Rank Math en controleert daarna de live pagina. Terugdraaien kan vanuit Gedaan." : null,
      concept ? "Als concept: het dashboard zet de tekst in Elementor; de live pagina verandert pas als je na de preview publiceert." : null,
    ]
      .filter(Boolean)
      .join(" ")
  }

  const confirmLabel =
    flow.kind === "publish"
      ? "Ja, publiceren"
      : flow.kind === "revert"
        ? "Ja, terugdraaien"
        : !selectable && n === 1
          ? concept
            ? "Ja, zet als concept"
            : "Ja, zet live"
          : `Ja, doorvoeren (${n})`

  const nothing = items.length === 0
  const groups = groupBy(items, (i) => i.page_url || "")

  return (
    <>
      <Header title={titleFor(flow, items, n)} description={description} />
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-6 py-4">
        {site && (
          <p className="text-xs text-muted-foreground">
            Site: <span className="text-foreground">{site}</span>
          </p>
        )}
        {nothing && (
          <p className="text-[13px] text-muted-foreground">
            {flow.kind === "publish" ? "Er staan geen concepten op deze pagina." : "Er is niets door te voeren."}
          </p>
        )}
        {groups.map(([pageUrl, rows]) => (
          <section key={pageUrl} className="overflow-hidden rounded-lg border">
            <div className="flex items-center gap-3 border-b bg-[#f9fafb] px-4 py-2.5 text-[13px] dark:bg-muted/40">
              <span className="min-w-0 flex-1 truncate font-medium">{pathOf(pageUrl)}</span>
              {rows[0]?.post_id != null && (
                <span className="text-xs text-muted-foreground tabular-nums">post {rows[0].post_id}</span>
              )}
            </div>
            <ul className="divide-y">
              {rows.map((row) => {
                const item = known.get(row.source_key)
                const on = row.can_apply && included.has(row.source_key)
                return (
                  <li key={row.source_key} className="flex items-start gap-3 px-4 py-3 text-[13px]">
                    {selectable && (
                      <Checkbox
                        className="mt-0.5"
                        label={itemName(item, row.title || row.source_key)}
                        checked={on}
                        disabled={!row.can_apply}
                        onChange={(checked) => onToggle(row.source_key, checked)}
                      />
                    )}
                    <div className={cn("min-w-0 flex-1 space-y-1.5", !on && selectable && "opacity-60")}>
                      <div className="flex flex-wrap items-baseline gap-x-3">
                        <p className="min-w-0 flex-1 font-medium [overflow-wrap:anywhere]">
                          {row.title || itemName(item, row.target || "Punt")}
                        </p>
                        {(row.route || row.target) && (
                          <span className="text-xs text-muted-foreground">
                            {[row.route, row.route && row.target && row.route.includes(row.target) ? null : row.target]
                              .filter(Boolean)
                              .join(" · ")}
                          </span>
                        )}
                      </div>
                      {row.can_apply ? (
                        <NowBecomes now={row.live_value} next={row.new_value} />
                      ) : (
                        <p className="inline-flex items-start gap-2 text-xs text-muted-foreground">
                          <HollowDot className="mt-1" />
                          <span>Kan niet: {row.reason || "onbekende reden"}. Voer dit punt zelf door.</span>
                        </p>
                      )}
                    </div>
                  </li>
                )
              })}
            </ul>
          </section>
        ))}
      </div>
      <Footer
        summary={
          reviewError ? (
            <p role="alert" className="text-xs text-red-700 dark:text-red-400">
              Opnieuw voorbereiden is mislukt: {reviewError}
            </p>
          ) : reprepping ? (
            <p className="inline-flex items-center gap-2 text-xs text-muted-foreground">
              <Loader2 className="size-3.5 animate-spin" aria-hidden="true" /> Opnieuw voorbereiden…
            </p>
          ) : flow.kind === "apply" ? (
            <>
              <p className="font-semibold">
                {plural(n, "punt", "punten")}
                {live ? ` · ${live} direct live` : ""}
                {concept ? ` · ${concept} als concept` : ""}
              </p>
              <p className="text-xs text-muted-foreground">Er is nog niets geschreven.</p>
            </>
          ) : (
            <p className="text-xs text-muted-foreground">Er is nog niets geschreven.</p>
          )
        }
      >
        {flow.kind === "publish" && <PreviewButton customerId={customerId} url={flow.url} />}
        <Button variant="outline" onClick={onCancel}>
          Annuleren
        </Button>
        <Button disabled={!canConfirm || n === 0} onClick={onConfirm}>
          {confirmLabel}
        </Button>
      </Footer>
    </>
  )
}

// --- uitkomst --------------------------------------------------------------------

function OutcomeMark({ outcome }: { outcome: ApplyOutcome }) {
  if (outcome === "live_verified") return <Check className="mt-0.5 size-3.5 shrink-0 text-[#0ca30c]" aria-hidden="true" />
  if (outcome === "failed") return <X className="mt-0.5 size-3.5 shrink-0 text-[#d03b3b]" aria-hidden="true" />
  if (outcome === "live_not_seen" || outcome === "changed") return <Dot tone="amber" className="mt-1.5" />
  if (outcome === "concept") return <span aria-hidden="true" className="mt-1.5 inline-block size-2 shrink-0 rounded-full bg-foreground" />
  return <HollowDot className="mt-1.5" />
}

function ResultPhase({
  customerId,
  flow,
  known,
  plan,
  results,
  at,
  onPublish,
  onRetry,
  onClose,
}: {
  customerId: string
  flow: WriteFlow
  known: Map<string, ChangeItem>
  plan: PrepareItem[]
  results: ApplyResult[]
  at: string | null
  onPublish: (url: string) => void
  onRetry: (keys: string[]) => void
  onClose: () => void
}) {
  const planByKey = new Map(plan.map((p) => [p.source_key, p]))
  const pageOf = (r: ApplyResult) => r.page_url || planByKey.get(r.source_key)?.page_url || ""
  const groups = groupBy(results, pageOf)
  const retry = results.filter((r) => r.outcome === "failed" || r.outcome === "changed").map((r) => r.source_key)
  const anyChanged = results.some((r) => r.outcome === "changed")
  const verb = flow.kind === "publish" ? "Publiceren" : flow.kind === "revert" ? "Terugdraaien" : "Doorvoeren op de site"
  const pageCount = groups.length

  return (
    <>
      <Header
        title={`${verb} · klaar`}
        description={[shortDateTime(at), `${plural(results.length, "punt", "punten")} op ${plural(pageCount, "pagina", "pagina's")}`]
          .filter(Boolean)
          .join(" · ")}
      />
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-6 py-4">
        {results.length === 0 && <p className="text-[13px] text-muted-foreground">De backend gaf geen uitkomst per punt terug.</p>}
        {groups.map(([pageUrl, rows]) => {
          const concepts = rows.filter((r) => r.outcome === "concept").length
          return (
            <section key={pageUrl} className="overflow-hidden rounded-lg border">
              <div className="border-b bg-[#f9fafb] px-4 py-2.5 text-[13px] font-medium dark:bg-muted/40">{pathOf(pageUrl)}</div>
              <ul className="divide-y">
                {rows.map((row) => {
                  const item = known.get(row.source_key)
                  const prepared = planByKey.get(row.source_key)
                  const red = row.outcome === "failed"
                  return (
                    <li key={row.source_key} className="flex items-start gap-3 px-4 py-2.5 text-[13px]">
                      <OutcomeMark outcome={row.outcome} />
                      <div className="min-w-0 flex-1">
                        <p className="[overflow-wrap:anywhere]">{prepared?.title || itemName(item, row.source_key)}</p>
                        {row.message && (
                          <p className={cn("text-xs [overflow-wrap:anywhere]", red ? "text-red-700 dark:text-red-400" : "text-muted-foreground")}>
                            {row.message}
                          </p>
                        )}
                        {row.outcome === "changed" && !row.message && (
                          <p className="text-xs text-muted-foreground">Er is iets veranderd; bereid opnieuw voor.</p>
                        )}
                      </div>
                      <span className={cn("shrink-0 text-xs", red ? "text-[#d03b3b] dark:text-red-400" : "text-muted-foreground")}>
                        {OUTCOME_LABELS[row.outcome] ?? row.outcome}
                      </span>
                    </li>
                  )
                })}
              </ul>
              {concepts > 0 && flow.kind !== "publish" && pageUrl && (
                <div className="flex flex-wrap items-center gap-3 border-t px-4 py-2.5">
                  <span className="min-w-0 flex-1 text-xs text-muted-foreground">
                    {plural(concepts, "concept", "concepten")} op deze pagina
                  </span>
                  <PreviewButton customerId={customerId} url={pageUrl} />
                  <Button size="sm" onClick={() => onPublish(pageUrl)}>
                    Publiceren
                  </Button>
                </div>
              )}
            </section>
          )
        })}
      </div>
      <Footer
        summary={
          <>
            <p className="font-semibold">{resultSummary(results) || "Klaar"}</p>
            <p className="text-xs text-muted-foreground">
              Wat live staat, staat in Gedaan{flow.kind === "revert" ? "" : " (met Terugdraaien)"}. Wat mislukte of nog niet
              live is, blijft open in Aanpassingen.
            </p>
          </>
        }
      >
        {retry.length > 0 && (
          <Button variant="outline" onClick={() => onRetry(retry)}>
            {anyChanged ? `Opnieuw voorbereiden (${retry.length})` : `Mislukte opnieuw (${retry.length})`}
          </Button>
        )}
        <Button onClick={onClose}>Sluiten</Button>
      </Footer>
    </>
  )
}

function ErrorPhase({
  flow,
  error,
  onRetry,
  onClose,
}: {
  flow: WriteFlow
  error: { message: string; changed: boolean }
  onRetry: () => void
  onClose: () => void
}) {
  const verb = flow.kind === "publish" ? "Publiceren" : flow.kind === "revert" ? "Terugdraaien" : flow.kind === "choose" ? "Laden" : "Doorvoeren"
  return (
    <>
      <Header title={error.changed ? "Er is iets veranderd" : `${verb} is mislukt`} />
      <div className="flex items-start gap-3 px-6 py-6 text-[13px]">
        <Dot tone={error.changed ? "amber" : "red"} className="mt-1.5" />
        <div role="alert" className="min-w-0 flex-1 space-y-1">
          <p className={error.changed ? "" : "text-[#d03b3b] dark:text-red-400"}>{error.message}</p>
          <p className="text-muted-foreground">
            {error.changed
              ? "De tekst op de site of het goedgekeurde punt is veranderd sinds het voorbereiden. Bereid opnieuw voor en bevestig opnieuw."
              : "Bereid opnieuw voor om te zien wat er nu live staat."}
          </p>
        </div>
      </div>
      <Footer>
        <Button variant="outline" onClick={onClose}>
          Sluiten
        </Button>
        <Button onClick={onRetry}>{flow.kind === "choose" ? "Opnieuw proberen" : "Opnieuw voorbereiden"}</Button>
      </Footer>
    </>
  )
}
