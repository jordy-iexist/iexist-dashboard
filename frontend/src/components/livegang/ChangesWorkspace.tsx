"use client"

import { ArrowRight, ArrowUpRight, Check, ChevronRight, Loader2, Search, Settings } from "lucide-react"
import Link from "next/link"
import { useSearchParams } from "next/navigation"
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react"

import { Button } from "@/components/ui/button"
import { ChangeRow, DoneRow, RejectedRow } from "@/components/livegang/ChangeRow"
import { ApplyDialog, type WriteSummary } from "@/components/livegang/changes/ApplyDialog"
import { BulkBar } from "@/components/livegang/changes/BulkBar"
import { PageActionsProvider, type PageActions, type WriteFlow } from "@/components/livegang/changes/context"
import { WordPressLine } from "@/components/livegang/changes/WordPressLine"
import { PageProposalAction } from "@/components/livegang/page/PageProposalAction"
import { openScanSettings } from "@/components/livegang/scan/ScanSettingsDialog"
import { ActionMenu, Card, Dot, HollowDot } from "@/components/livegang/scan/ui"
import {
  canApply,
  changesHref,
  checkPage,
  fetchPageDetail,
  fetchPages,
  isIssueItem,
  SCHEMA_STATUS_LABELS,
  shortDate,
  shortDateTime,
  SiteChangesError,
  type ChangeItem,
  type PageCheckResponse,
  type PageDetail,
  type PagesResponse,
  type PageSummary,
  type SchemaSummary,
} from "@/lib/site-changes"
import { seoGeoSectionHref, seoGeoSlugForPhase } from "@/lib/seo-geo-sections"
import { writeUrlParams } from "@/lib/url-state"
import { cn } from "@/lib/utils"

// --- doorklikken vanuit andere fases -----------------------------------------

type ChangesNav = { customerId: string; open: (url: string | null) => void }

const ChangesNavContext = createContext<ChangesNav | null>(null)

/**
 * Laat "Bekijk in Aanpassingen"-links binnen de SEO/GEO-scan via de router naar de pagina
 * Aanpassingen gaan (zonder de pagina te herladen). `onOpen` navigeert; staat Aanpassingen al
 * open, dan volgt de gekozen pagina daar de nieuwe `?url=`.
 */
export function ChangesNavProvider({
  customerId,
  onOpen,
  children,
}: {
  customerId: string
  onOpen: (url: string | null) => void
  children: React.ReactNode
}) {
  const value = useMemo(() => ({ customerId, open: onOpen }), [customerId, onOpen])
  return <ChangesNavContext.Provider value={value}>{children}</ChangesNavContext.Provider>
}

/**
 * Onopvallende link naar het scherm Aanpassingen op één pagina. Binnen de SEO/GEO-scan gaat een
 * gewone klik via de router (`ChangesNavProvider`); nieuw tabblad (Cmd/Ctrl/middelklik) en gebruik
 * buiten de scan volgen de echte URL.
 */
export function ChangesLink({ url, customerId, className }: { url: string; customerId?: string; className?: string }) {
  const nav = useContext(ChangesNavContext)
  const id = nav?.customerId ?? customerId
  if (!id) return null
  return (
    <a
      href={changesHref(id, url)}
      onClick={(e) => {
        if (!nav || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
        e.preventDefault()
        nav.open(url)
      }}
      className={cn("inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-primary hover:underline", className)}
    >
      Bekijk in Aanpassingen
    </a>
  )
}

// --- scherm ------------------------------------------------------------------

/** Vergelijkingssleutel voor URL's: zonder hash, slash aan het eind en hoofdletters. */
function urlKey(url: string) {
  return url.trim().replace(/#.*$/, "").replace(/\/+$/, "").toLowerCase()
}

function plural(count: number, one: string, many: string) {
  return `${count} ${count === 1 ? one : many}`
}

function checkSummary(result: PageCheckResponse) {
  const parts: string[] = []
  if (result.checked > 0) {
    parts.push(
      `${result.verified} van ${plural(result.checked, "doorgevoerde tekst", "doorgevoerde teksten")} ${
        result.checked === 1 ? "staat" : "staan"
      } live`
    )
  } else {
    parts.push("Geen doorgevoerde teksten om te controleren")
  }
  parts.push(`${plural(result.resolved_issues, "actiepunt", "actiepunten")} opgelost`)
  return parts.join(" · ")
}

/** Item op de plek bijwerken; verwijderen als het naar een andere lijst verhuist. */
function applyLocal(detail: PageDetail, next: ChangeItem): PageDetail {
  const isOpen = next.status === "open" || next.status === "goedgekeurd"
  const replace = (items: ChangeItem[], keep: boolean) =>
    items.flatMap((item) => (item.key === next.key ? (keep ? [next] : []) : [item]))
  return {
    ...detail,
    groups: detail.groups
      .map((group) => ({ ...group, items: replace(group.items, isOpen) }))
      .filter((group) => group.items.length > 0),
    rejected: replace(detail.rejected, next.status === "afgewezen"),
    done: replace(detail.done, next.status === "doorgevoerd"),
  }
}

/** Zoveel regels toont Gedaan voordat "Alle n tonen" nodig is. */
const DONE_PREVIEW = 5

/** Vaste regel onderin de paginakaart (controle-uitkomst, fout, schema). */
function PageLine({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <div
      className={cn(
        "flex flex-wrap items-start gap-x-3 gap-y-1 border-t bg-[#f9fafb] px-5 py-2.5 text-[13px] dark:bg-muted/40",
        className
      )}
    >
      {children}
    </div>
  )
}

/** Tekst "Uitklappen ›" / "Inklappen ›" rechts in een inklapbare kop. */
function FoldLabel({ open }: { open: boolean }) {
  return (
    <span className="inline-flex shrink-0 items-center gap-0.5 self-center text-[13px] font-medium">
      {open ? "Inklappen" : "Uitklappen"}
      <ChevronRight className="size-3.5" aria-hidden="true" />
    </span>
  )
}

/** Kop van een inklapbare kaart: de hele kop is de knop. */
function FoldHeader({
  title,
  description,
  open,
  onToggle,
}: {
  title: React.ReactNode
  description?: React.ReactNode
  open: boolean
  onToggle: () => void
}) {
  return (
    <button
      type="button"
      onClick={onToggle}
      aria-expanded={open}
      className="flex w-full items-start gap-4 rounded-xl px-5 py-4 text-left outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50"
    >
      <span className="min-w-0 flex-1">
        <span className="block text-[15px] font-semibold">{title}</span>
        {description && <span className="mt-0.5 block text-[13px] text-muted-foreground">{description}</span>}
      </span>
      <FoldLabel open={open} />
    </button>
  )
}

function SchemaLine({
  customerId,
  url,
  schema,
}: {
  customerId: string
  url: string
  schema: SchemaSummary
}) {
  const label = SCHEMA_STATUS_LABELS[schema.status] ?? schema.status
  const href = `${seoGeoSectionHref(customerId, seoGeoSlugForPhase(2))}?${new URLSearchParams({ tab: "schema", url })}`
  return (
    <PageLine className="items-center">
      <span className="font-medium text-muted-foreground">Schema</span>
      <span className="inline-flex min-w-0 flex-1 items-center gap-2">
        {schema.status === "none" || schema.status === "rejected" ? (
          <HollowDot />
        ) : (
          <Dot tone={schema.status === "placed" ? "green" : "muted"} />
        )}
        <span className="min-w-0">
          {label}
          {schema.types.length > 0 && ` · ${schema.types.join(", ")}`}
          {schema.placed_at && ` · geplaatst ${shortDate(schema.placed_at)}`}
          {schema.verified === true && " · live teruggezien"}
        </span>
      </span>
      <Link href={href} className="inline-flex items-center gap-1 font-medium hover:underline">
        Beoordelen in fase 2 <ArrowRight className="size-3.5" aria-hidden="true" />
      </Link>
    </PageLine>
  )
}

/** "1 concept · 1 door te voeren · 1 te beoordelen · 1 actiepunt" voor de kop Open. */
function openSummary(items: ChangeItem[]) {
  let concepts = 0
  let approved = 0
  let proposals = 0
  let issues = 0
  for (const item of items) {
    if (isIssueItem(item)) issues++
    else if (item.status === "goedgekeurd" && item.applied?.concept) concepts++
    else if (item.status === "goedgekeurd") approved++
    else proposals++
  }
  return [
    concepts ? plural(concepts, "concept", "concepten") : null,
    approved ? `${approved} door te voeren` : null,
    proposals ? `${proposals} te beoordelen` : null,
    issues ? plural(issues, "actiepunt", "actiepunten") : null,
  ]
    .filter(Boolean)
    .join(" · ")
}

function DetailPanel({
  customerId,
  detail,
  onItemChanged,
  onChecked,
  onRefresh,
  startWrite,
  writeSummary,
}: {
  customerId: string
  detail: PageDetail
  onItemChanged: (next: ChangeItem) => void
  onChecked: (page: PageDetail) => void
  /** Pagina en tellers opnieuw ophalen. */
  onRefresh: () => void
  /** Schrijfactie starten; opent altijd eerst het bevestigingsvenster. */
  startWrite: (flow: WriteFlow) => void
  /** Uitkomst van de laatste schrijfactie op deze pagina. */
  writeSummary: WriteSummary | null
}) {
  const [checking, setChecking] = useState(false)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [checkResult, setCheckResult] = useState<{ text: string; at: string } | null>(null)
  const [checkError, setCheckError] = useState<string | null>(null)
  const [showOpen, setShowOpen] = useState(true)
  const [showDone, setShowDone] = useState(false)
  const [allDone, setAllDone] = useState(false)
  const [showRejected, setShowRejected] = useState(false)

  async function runCheck() {
    setChecking(true)
    setCheckResult(null)
    setCheckError(null)
    try {
      const result = await checkPage(customerId, detail.url)
      onChecked(result.page)
      setCheckResult({ text: checkSummary(result), at: result.page.last_checked_at ?? new Date().toISOString() })
    } catch (err) {
      setCheckError((err as Error).message)
    } finally {
      setChecking(false)
    }
  }

  const openItems = detail.groups.flatMap((g) => g.items)
  const openCount = openItems.length
  const summary = openSummary(openItems)
  const lastChecked = shortDateTime(detail.last_checked_at)
  const doneShown = allDone ? detail.done : detail.done.slice(0, DONE_PREVIEW)
  // Vinkjes alleen voor goedgekeurde punten die via WordPress kunnen; wat intussen niet meer kan, telt niet mee.
  const selectable = openItems.filter(canApply)
  const chosen = selectable.filter((item) => selected.has(item.key))
  const chosenLive = chosen.filter((item) => item.apply?.mode === "rankmath").length
  const allChosen = selectable.length > 0 && chosen.length === selectable.length

  const actions: PageActions = {
    customerId,
    pageUrl: detail.url,
    pagePath: detail.path,
    wordpress: detail.wordpress ?? null,
    checking,
    runCheck: () => void runCheck(),
    startWrite,
    refresh: onRefresh,
    selected,
    toggle: (key) =>
      setSelected((prev) => {
        const next = new Set(prev)
        if (next.has(key)) next.delete(key)
        else next.add(key)
        return next
      }),
  }

  function applyChosen() {
    if (chosen.length === 0) return
    startWrite({ kind: "apply", items: chosen, selectable: chosen.length > 1 })
  }

  return (
    <PageActionsProvider value={actions}>
      <div className="space-y-4 [overflow-wrap:anywhere]">
        {/* Pagina */}
        <Card flush className="overflow-hidden">
          <div className="flex flex-wrap items-start gap-x-4 gap-y-3 px-5 py-4">
            <div className="min-w-0 flex-1 basis-64">
              <h3 className="text-lg font-semibold break-all">{detail.path}</h3>
              <p className="mt-0.5 truncate text-[13px] text-muted-foreground">{detail.title || "Geen meta titel"}</p>
              <p className="mt-0.5 text-xs text-muted-foreground">
                {lastChecked ? `Laatst gecontroleerd ${lastChecked}` : "Nog niet gecontroleerd"}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-4">
              <a
                href={detail.url}
                target="_blank"
                rel="noreferrer noopener"
                className="inline-flex items-center gap-1 text-[13px] font-medium hover:underline"
              >
                Open pagina <ArrowUpRight className="size-3.5" aria-hidden="true" />
              </a>
              <Button variant="outline" disabled={checking} onClick={() => void runCheck()}>
                {checking && <Loader2 className="animate-spin" aria-hidden="true" />}
                {checking ? "Controleren…" : "Controleer pagina"}
              </Button>
              <PageProposalAction key={detail.url} customerId={customerId} url={detail.url} />
            </div>
          </div>
          {writeSummary && !checkResult && (
            <PageLine className="items-center">
              <Check className="size-4 shrink-0 text-[#0ca30c]" aria-hidden="true" />
              <span className="min-w-0 flex-1">
                {writeSummary.kind === "publish"
                  ? "Gepubliceerd via WordPress"
                  : writeSummary.kind === "revert"
                    ? "Teruggedraaid via WordPress"
                    : "Doorgevoerd via WordPress"}
                {writeSummary.text ? `: ${writeSummary.text}` : ""}
              </span>
              <span className="text-xs text-muted-foreground">{shortDateTime(writeSummary.at)}</span>
            </PageLine>
          )}
          {checkResult && (
            <PageLine className="items-center">
              <Check className="size-4 shrink-0 text-[#0ca30c]" aria-hidden="true" />
              <span className="min-w-0 flex-1">{checkResult.text}</span>
              <span className="text-xs text-muted-foreground">gecontroleerd {shortDateTime(checkResult.at)}</span>
            </PageLine>
          )}
          {checkError && (
            <PageLine>
              <Dot tone="red" className="mt-1.5" />
              <div role="alert" className="min-w-0 flex-1">
                <p className="font-medium text-[#d03b3b] dark:text-red-400">Controleren is mislukt</p>
                <p>
                  {checkError.replace(/\s*$/, "")}
                  {/[.!?]$/.test(checkError.trim()) ? "" : "."} Wat hier staat, is niet gewijzigd.
                </p>
              </div>
              <Button size="sm" variant="ghost" className="-my-1" disabled={checking} onClick={() => void runCheck()}>
                Opnieuw
              </Button>
            </PageLine>
          )}
          {detail.schema && <SchemaLine customerId={customerId} url={detail.url} schema={detail.schema} />}
          {detail.wordpress && <WordPressLine wordpress={detail.wordpress} />}
        </Card>

        {/* Open */}
        {openCount === 0 ? (
          <Card flush>
            <h3 className="border-b px-5 py-4 text-[15px] font-semibold">Open (0)</h3>
            <p className="px-5 py-4 text-[13px] text-muted-foreground">
              Niets open op deze pagina. Wat al gedaan is, staat onder Gedaan.
            </p>
          </Card>
        ) : showOpen ? (
          <section className="space-y-3">
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 pt-1">
              <button
                type="button"
                onClick={() => setShowOpen(false)}
                aria-expanded
                title="Inklappen"
                className="rounded-sm text-[15px] font-semibold outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50"
              >
                Open ({openCount})
              </button>
              <span className="ml-auto text-[13px] text-muted-foreground">{summary}</span>
              {selectable.length > 0 && (
                <button
                  type="button"
                  className="rounded-sm text-[13px] font-medium outline-none hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/50"
                  onClick={() => setSelected(allChosen ? new Set() : new Set(selectable.map((item) => item.key)))}
                >
                  {allChosen ? "Alles uitvinken" : "Alles aanvinken"}
                </button>
              )}
            </div>
            {chosen.length > 0 && (
              <div className="sticky top-2 z-10">
                <BulkBar
                  count={chosen.length}
                  live={chosenLive}
                  concept={chosen.length - chosenLive}
                  onClear={() => setSelected(new Set())}
                  onApply={applyChosen}
                />
              </div>
            )}
            {detail.groups.map((group) => (
              <Card key={group.topic} flush>
                <div className="flex items-center gap-4 border-b px-5 py-3.5">
                  <h4 className="min-w-0 flex-1 text-[13px] font-semibold">{group.label}</h4>
                  <span className="text-xs text-muted-foreground tabular-nums">{group.items.length}</span>
                </div>
                <ul className="divide-y">
                  {group.items.map((item) => (
                    <ChangeRow key={item.key} customerId={customerId} item={item} onChanged={onItemChanged} />
                  ))}
                </ul>
              </Card>
            ))}
          </section>
        ) : (
          <Card flush>
            <FoldHeader title={`Open (${openCount})`} description={summary} open={false} onToggle={() => setShowOpen(true)} />
          </Card>
        )}

        {/* Gedaan */}
        <Card flush className="overflow-hidden">
          {detail.done.length > 0 ? (
            <FoldHeader
              title={`Gedaan (${detail.done.length})`}
              description="Logboek: wat er is doorgevoerd en of het live is gecontroleerd, nieuwste eerst."
              open={showDone}
              onToggle={() => setShowDone(!showDone)}
            />
          ) : (
            <div className="px-5 py-4">
              <h3 className="text-[15px] font-semibold">Gedaan (0)</h3>
              <p className="mt-0.5 text-[13px] text-muted-foreground">Nog niets afgevinkt op deze pagina.</p>
            </div>
          )}
          {showDone && detail.done.length > 0 && (
            <>
              <ul className="divide-y border-t">
                {doneShown.map((item) => (
                  <DoneRow key={item.key} customerId={customerId} item={item} onChanged={onItemChanged} />
                ))}
              </ul>
              {detail.done.length > DONE_PREVIEW && (
                <PageLine className="items-center">
                  <span className="min-w-0 flex-1 text-muted-foreground">
                    {doneShown.length} van {detail.done.length} getoond
                  </span>
                  <Button size="sm" variant="ghost" className="-my-1" onClick={() => setAllDone(!allDone)}>
                    {allDone ? "Minder tonen" : `Alle ${detail.done.length} tonen`}
                  </Button>
                </PageLine>
              )}
            </>
          )}
        </Card>

        {/* Afgewezen */}
        {detail.rejected.length > 0 && (
          <Card flush className="overflow-hidden">
            <FoldHeader
              title={`Afgewezen (${detail.rejected.length})`}
              open={showRejected}
              onToggle={() => setShowRejected(!showRejected)}
            />
            {showRejected && (
              <ul className="divide-y border-t">
                {detail.rejected.map((item) => (
                  <RejectedRow key={item.key} customerId={customerId} item={item} onChanged={onItemChanged} />
                ))}
              </ul>
            )}
          </Card>
        )}
      </div>
    </PageActionsProvider>
  )
}

/** Bronregel bovenaan: tellers, waar de punten vandaan komen en het menu Meer. */
function SourceLine({ pages, onApply }: { pages: PagesResponse; onApply: () => void }) {
  const { totals } = pages
  const applyCount = pages.approved_count ?? 0
  const sources = (pages.sources ?? [])
    .map((s) => [s.label, shortDate(s.date)].filter(Boolean).join(" "))
    .filter(Boolean)
  const facts = sources.length
    ? `Bronnen: ${sources.join(" · ")} · alleen pagina's met een voorstel of actiepunt`
    : "Alleen pagina's met een voorstel of actiepunt"
  return (
    <Card flush>
      <div className="flex flex-wrap items-center gap-x-5 gap-y-3 px-5 py-4">
        <div className="min-w-0 flex-1 basis-64">
          <p className="text-[15px] font-semibold">
            {totals.open} open · {totals.approved} door te voeren · {totals.done} gedaan
          </p>
          <p className="mt-0.5 text-[13px] text-muted-foreground">{facts}</p>
        </div>
        {applyCount > 0 && <Button onClick={onApply}>Doorvoeren op de site ({applyCount})</Button>}
        <ActionMenu
          label="Meer"
          items={[{ label: "Instellingen", icon: <Settings aria-hidden="true" />, onSelect: openScanSettings }]}
        />
      </div>
    </Card>
  )
}

/** Melding met stip in een kaart (fouten bij laden). */
function ErrorCard({ title, message, onRetry }: { title: string; message: string; onRetry: () => void }) {
  return (
    <Card>
      <div role="alert" className="flex flex-wrap items-start gap-x-3 gap-y-2 text-[13px]">
        <Dot tone="red" className="mt-1.5" />
        <div className="min-w-0 flex-1">
          <p className="font-medium text-[#d03b3b] dark:text-red-400">{title}</p>
          <p className="text-muted-foreground">{message}</p>
        </div>
        <Button size="sm" variant="ghost" className="-my-1" onClick={onRetry}>
          Opnieuw proberen
        </Button>
      </div>
    </Card>
  )
}

const EXPLANATION =
  "Elk voorstel gaat door drie stappen: Beoordelen → Doorvoeren in WordPress → Live gecontroleerd. Doorvoeren doe je zelf in WordPress of hier met één klik als de site gekoppeld is, en er gaat niets naar de site zonder je bevestiging."

export function ChangesWorkspace({ customerId }: { customerId: string }) {
  const [pages, setPages] = useState<PagesResponse | null>(null)
  const [pagesError, setPagesError] = useState<string | null>(null)
  const [search, setSearch] = useState("")
  const [onlyOpen, setOnlyOpen] = useState(true)
  // Gekozen pagina volgt ?url= in het adres, zodat een link naar één pagina deelbaar is. Het menu en
  // "Bekijk in Aanpassingen" navigeren naar deze route met een andere (of geen) url zonder dat dit
  // scherm opnieuw mount; daarom bij elke adreswijziging de selectie overnemen. Een klik in de lijst
  // zet de selectie direct lokaal en schrijft daarna het adres (dat dan dezelfde waarde krijgt).
  const urlFromAddress = useSearchParams().get("url")
  const [selectedUrl, setSelectedUrl] = useState<string | null>(urlFromAddress)
  const [seenUrlFromAddress, setSeenUrlFromAddress] = useState<string | null>(urlFromAddress)
  if (urlFromAddress !== seenUrlFromAddress) {
    setSeenUrlFromAddress(urlFromAddress)
    setSelectedUrl(urlFromAddress)
  }
  // Detail en fout horen bij de URL waarvoor ze zijn opgehaald; bij wisselen tonen we niets ouds.
  const [loaded, setLoaded] = useState<{ url: string; page: PageDetail } | null>(null)
  const [failed, setFailed] = useState<{ url: string; error: SiteChangesError } | null>(null)
  const [refreshError, setRefreshError] = useState<string | null>(null)
  // Alleen het antwoord op het laatste verzoek telt (snel wisselen of meerdere acties achter elkaar).
  const detailRequest = useRef(0)
  // Open bevestigingsvenster voor een schrijfactie (doorvoeren, publiceren, terugdraaien).
  const [writeFlow, setWriteFlow] = useState<WriteFlow | null>(null)
  const [writeSummary, setWriteSummary] = useState<{ url: string; summary: WriteSummary } | null>(null)

  const loadPages = useCallback(
    () =>
      fetchPages(customerId)
        .then((data) => {
          setPages(data)
          setPagesError(null)
        })
        .catch((err: Error) => setPagesError(err.message)),
    [customerId]
  )

  useEffect(() => {
    void loadPages()
  }, [loadPages])

  const allPages = useMemo(() => pages?.pages ?? [], [pages])

  // Een URL uit een link kan net anders gespeld zijn (slash aan het eind); dan de lijstversie nemen.
  const selectedPage = useMemo(() => {
    if (!selectedUrl) return null
    const key = urlKey(selectedUrl)
    return allPages.find((p) => urlKey(p.url) === key) ?? null
  }, [allPages, selectedUrl])

  // De gekozen pagina blijft in de lijst staan, ook als het laatste punt net is afgevinkt.
  const hasOpen = useCallback(
    (p: PageSummary) => p === selectedPage || p.open_count + p.approved_count > 0,
    [selectedPage]
  )

  const visible = useMemo(() => {
    const needle = search.trim().toLowerCase()
    return allPages.filter(
      (p) =>
        (!onlyOpen || hasOpen(p)) &&
        (!needle || p.path.toLowerCase().includes(needle) || (p.title ?? "").toLowerCase().includes(needle))
    )
  }, [allPages, onlyOpen, search, hasOpen])

  const hiddenWithoutOpen = onlyOpen ? allPages.filter((p) => !hasOpen(p)).length : 0

  // Rechts staat altijd een pagina: de gekozen (ook als die niet in de lijst staat), anders de eerste.
  const activeUrl = selectedPage?.url ?? selectedUrl ?? visible[0]?.url ?? null

  const detail = loaded && activeUrl === loaded.url ? loaded.page : null
  const detailError = failed && activeUrl === failed.url ? failed.error : null

  const loadDetail = useCallback(
    (url: string, initial: boolean) => {
      const request = ++detailRequest.current
      return fetchPageDetail(customerId, url)
        .then((page) => {
          if (request !== detailRequest.current) return
          setLoaded({ url, page })
          setFailed(null)
          setRefreshError(null)
        })
        .catch((err: Error) => {
          if (request !== detailRequest.current) return
          const error = err instanceof SiteChangesError ? err : new SiteChangesError(err.message, 0)
          if (initial) setFailed({ url, error })
          else setRefreshError(error.message)
        })
    },
    [customerId]
  )

  useEffect(() => {
    if (!activeUrl || !pages?.has_sources) return
    void loadDetail(activeUrl, true)
  }, [activeUrl, pages?.has_sources, loadDetail])

  function selectPage(url: string) {
    setSelectedUrl(url)
    setRefreshError(null)
    // Met syncRouter: anders blijft de router (en useSearchParams) op de vorige url staan en zou een
    // latere navigatie naar dat adres de selectie niet meer terugzetten.
    writeUrlParams({ url }, { syncRouter: true })
  }

  // Na een actie: direct lokaal bijwerken, daarna pagina en tellers opnieuw ophalen
  // (een item kan van lijst wisselen, bijv. goedgekeurd → gedaan).
  const handleItemChanged = useCallback(
    (next: ChangeItem) => {
      setLoaded((current) => (current ? { ...current, page: applyLocal(current.page, next) } : current))
      if (activeUrl) void loadDetail(activeUrl, false)
      void loadPages()
    },
    [activeUrl, loadDetail, loadPages]
  )

  const refreshAll = useCallback(() => {
    if (activeUrl) void loadDetail(activeUrl, false)
    void loadPages()
  }, [activeUrl, loadDetail, loadPages])

  const handleWritten = useCallback(
    (summary: WriteSummary | null) => {
      // De regel in de paginakop alleen als alles op de open pagina gebeurde.
      if (summary && activeUrl && summary.pageUrls.length === 1 && urlKey(summary.pageUrls[0]) === urlKey(activeUrl)) {
        setWriteSummary({ url: activeUrl, summary })
      }
      refreshAll()
    },
    [activeUrl, refreshAll]
  )

  const handleChecked = useCallback(
    (page: PageDetail) => {
      if (!activeUrl) return
      detailRequest.current++ // een lopende verversing mag dit antwoord niet overschrijven
      setLoaded({ url: activeUrl, page })
      setFailed(null)
      setRefreshError(null)
      void loadPages()
    },
    [activeUrl, loadPages]
  )

  // Fout bij het laden van de lijst (nog niets binnen): alleen de melding.
  if (pagesError && !pages) {
    return (
      <ErrorCard
        title="De pagina's konden niet worden geladen"
        message={pagesError}
        onRetry={() => {
          setPagesError(null)
          void loadPages()
        }}
      />
    )
  }

  if (pages && !pages.has_sources) {
    return (
      <Card>
        <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
          <div className="min-w-0 flex-1 basis-64">
            <p className="flex items-center gap-2 text-[15px] font-semibold">
              <HollowDot />
              Nog geen voltooide scans
            </p>
            <p className="mt-0.5 text-[13px] text-muted-foreground">
              Voer eerst een nulmeting (fase 1) of een content-scan (fase 3) uit; daarna verschijnen hier per pagina de
              voorstellen en actiepunten.
            </p>
          </div>
          <Button variant="outline" asChild>
            <Link href={seoGeoSectionHref(customerId, "nulmeting")}>Naar fase 1</Link>
          </Button>
        </div>
      </Card>
    )
  }

  return (
    <div className="space-y-4">
      {pages && <SourceLine pages={pages} onApply={() => setWriteFlow({ kind: "choose" })} />}
      {writeFlow && (
        <ApplyDialog
          customerId={customerId}
          flow={writeFlow}
          onClose={() => setWriteFlow(null)}
          onWritten={handleWritten}
        />
      )}
      {pagesError && pages && (
        <ErrorCard title="De tellers konden niet worden ververst" message={pagesError} onRetry={() => void loadPages()} />
      )}
      <p className="text-[13px] text-muted-foreground">{EXPLANATION}</p>

      <div className="grid items-start gap-4 lg:grid-cols-[320px_1fr]">
        {/* Links: pagina's */}
        <Card flush className="lg:sticky lg:top-4">
          {pages === null ? (
            <p className="px-5 py-6 text-center text-[13px] text-muted-foreground">Pagina&apos;s laden…</p>
          ) : (
            <div className="space-y-2 p-3">
              <label className="relative block">
                <Search
                  className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
                  aria-hidden="true"
                />
                <input
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Zoek op pad of titel"
                  aria-label="Zoek op pad of titel"
                  className="h-9 w-full rounded-lg border bg-card pr-3 pl-9 text-[13px] outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50"
                />
              </label>
              <label className="flex cursor-pointer items-center gap-2 px-1 py-1 text-[13px]">
                <input
                  type="checkbox"
                  className="size-4 cursor-pointer accent-foreground"
                  checked={onlyOpen}
                  onChange={(e) => setOnlyOpen(e.target.checked)}
                />
                Alleen met open punten
              </label>
              {visible.length === 0 ? (
                <p className="px-1 py-1 text-xs text-muted-foreground">
                  {allPages.length === 0 ? "Geen pagina's met voorstellen of actiepunten." : "Geen pagina's voor dit filter."}
                </p>
              ) : (
                <ul className="max-h-[70vh] space-y-0.5 overflow-y-auto">
                  {visible.map((page) => {
                    const active = activeUrl !== null && urlKey(page.url) === urlKey(activeUrl)
                    const counts = [
                      page.open_count > 0 ? `${page.open_count} open` : null,
                      page.approved_count > 0 ? `${page.approved_count} door te voeren` : null,
                    ].filter(Boolean)
                    if (counts.length === 0 && page.done_count > 0) counts.push(`${page.done_count} gedaan`)
                    return (
                      <li key={page.url}>
                        <button
                          type="button"
                          onClick={() => selectPage(page.url)}
                          aria-current={active ? "page" : undefined}
                          className={cn(
                            "flex w-full items-start gap-3 rounded-lg px-2.5 py-2 text-left outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50",
                            active ? "bg-muted" : "hover:bg-muted/50"
                          )}
                        >
                          <span className="min-w-0 flex-1">
                            <span className="block truncate text-[13px]">{page.path}</span>
                            <span className="block truncate text-xs text-muted-foreground">
                              {page.title || "Geen meta titel"}
                            </span>
                          </span>
                          <span className="shrink-0 text-right text-xs text-muted-foreground tabular-nums">
                            {counts.map((c) => (
                              <span key={c} className="block">
                                {c}
                              </span>
                            ))}
                          </span>
                        </button>
                      </li>
                    )
                  })}
                </ul>
              )}
              {allPages.length > 0 && (
                <p className="px-2.5 pt-2 pb-1 text-xs text-muted-foreground">
                  {plural(allPages.length, "pagina", "pagina's")}
                  {hiddenWithoutOpen > 0 && ` · ${hiddenWithoutOpen} zonder open punten verborgen`}
                </p>
              )}
            </div>
          )}
        </Card>

        {/* Rechts: alle punten van de gekozen pagina */}
        <div className="min-w-0 space-y-4">
          {pages === null ? null : !activeUrl ? (
            <Card className="py-8 text-center text-[13px] text-muted-foreground">Kies links een pagina.</Card>
          ) : detailError ? (
            detailError.status === 404 ? (
              <Card className="py-8 text-center">
                <p className="text-[15px] font-semibold">Geen voorstellen of actiepunten</p>
                <p className="mt-1 text-[13px] text-muted-foreground">Voor deze pagina is niets gevonden in de scans.</p>
              </Card>
            ) : (
              <ErrorCard
                title="De pagina kon niet worden geladen"
                message={detailError.message}
                onRetry={() => void loadDetail(activeUrl, true)}
              />
            )
          ) : !detail ? (
            <Card className="py-8 text-center text-[13px] text-muted-foreground">Pagina laden…</Card>
          ) : (
            <>
              {refreshError && (
                <Card className="py-3">
                  <div role="alert" className="flex flex-wrap items-start gap-x-3 gap-y-2 text-[13px]">
                    <Dot tone="amber" className="mt-1.5" />
                    <span className="min-w-0 flex-1">
                      De pagina kon niet worden ververst; wat hier staat, kan verouderd zijn. ({refreshError})
                    </span>
                    <Button size="sm" variant="ghost" className="-my-1" onClick={() => void loadDetail(activeUrl, false)}>
                      Opnieuw
                    </Button>
                  </div>
                </Card>
              )}
              <DetailPanel
                key={activeUrl}
                customerId={customerId}
                detail={detail}
                onItemChanged={handleItemChanged}
                onChecked={handleChecked}
                onRefresh={refreshAll}
                startWrite={setWriteFlow}
                writeSummary={writeSummary && writeSummary.url === activeUrl ? writeSummary.summary : null}
              />
            </>
          )}
        </div>
      </div>
    </div>
  )
}
