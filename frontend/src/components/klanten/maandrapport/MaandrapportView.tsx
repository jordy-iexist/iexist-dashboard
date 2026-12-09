"use client"

import { useEffect, useState } from "react"
import {
  Check,
  CircleAlert,
  Copy,
  Download,
  ExternalLink,
  Link2Off,
  Loader2,
  RefreshCw,
  RotateCcw,
  Share2,
  Sparkles,
} from "lucide-react"

import { formatShortDate } from "@/components/klanten/analyses/result-parts"
import {
  ClientMonthlyReport,
  MONTHLY_CLIENT_PRINT_CSS,
} from "@/components/klanten/maandrapport/klant/ClientMonthlyReport"
import { MonthPicker } from "@/components/klanten/maandrapport/MonthPicker"
import { ReportPreview } from "@/components/klanten/maandrapport/ReportPreview"
import { SectionsCard, SettingsCard, StatusCard } from "@/components/klanten/maandrapport/SideCards"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { Pill } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Skeleton } from "@/components/ui/skeleton"
import { usePolling } from "@/hooks/use-polling"
import {
  MonthlyReportError,
  fetchClientView,
  fetchReport,
  isReportActive,
  monthLabel,
  regenerateReport,
  setReportShared,
  sharePath,
  shareUrl,
  startReport,
  type ClientMonthlyReport as ClientMonthlyReportData,
  type MonthlyReport,
} from "@/lib/monthly-report"
import { cn } from "@/lib/utils"

export type MaandrapportViewProps = {
  customerId: string
  customerName: string
  domain: string
  /** "YYYY-MM"; al gecontroleerd door de pagina. */
  month: string
  /** null = de knop is uitgeschakeld (oudste maand). */
  previousMonth: string | null
  /** null = de knop is uitgeschakeld (lopende maand). */
  nextMonth: string | null
  formOfAddress: "je" | "u" | null
  toneOfVoice: string | null
}

type Tab = "rapport" | "klant"

const TABS: { key: Tab; label: string }[] = [
  { key: "rapport", label: "Rapport" },
  { key: "klant", label: "Klantpagina" },
]

const POLL_INTERVAL_MS = 3000
/** Zo lang wachten we hooguit tot de grafieken getekend zijn voordat het printvenster opent. */
const PRINT_WAIT_MS = 4000
const PRINT_CHECK_MS = 150

function errorMessage(err: unknown) {
  return err instanceof Error && err.message ? err.message : "Er ging iets mis."
}

async function copyToClipboard(text: string) {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    return false
  }
}

/** true als de klantpagina in beeld staat en elke grafiek getekend is (Recharts laadt los en meet eerst). */
function clientPageReady() {
  const page = document.querySelector(".client-report")
  if (!page) return false
  if (page.querySelector(".client-chart .animate-pulse")) return false
  return Array.from(page.querySelectorAll(".recharts-responsive-container")).every(
    (container) => container.querySelector("svg") !== null
  )
}

function ErrorBlock({ children, action }: { children: React.ReactNode; action?: React.ReactNode }) {
  return (
    <div
      role="alert"
      className="flex flex-wrap items-center gap-3 rounded-md border border-red-300 bg-card px-3 py-2 text-sm text-red-700 dark:text-red-300"
    >
      <CircleAlert className="size-4 shrink-0" aria-hidden="true" />
      <span className="min-w-0 flex-1">{children}</span>
      {action}
    </div>
  )
}

/** Bevestiging voor "Opnieuw genereren" terwijl de klant de link heeft. */
function RegenerateDialog({
  open,
  onOpenChange,
  onConfirm,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  onConfirm: () => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Rapport opnieuw genereren?</DialogTitle>
          <DialogDescription>
            Claude haalt de cijfers opnieuw op en schrijft een nieuwe tekst. Het rapport is gedeeld: de klant ziet daarna
            de nieuwe versie.
          </DialogDescription>
        </DialogHeader>
        <p className="text-[13px] text-muted-foreground">
          De link blijft hetzelfde. Tot de nieuwe versie klaar is, ziet de klant de huidige.
        </p>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            Annuleren
          </Button>
          <Button type="button" onClick={onConfirm}>
            <RefreshCw aria-hidden="true" />
            Opnieuw genereren
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** Stand van de klantpagina: `key` hoort bij de versie van het rapport waarvoor hij is opgehaald. */
type ClientState = { key: string; data: ClientMonthlyReportData | null; error: string | null }

/**
 * Maandrapport van één klant en maand (Figma 13 · Maandrapport).
 *
 * - Bij het openen wordt het rapport opgehaald; zonder rapport is de status `draft`.
 * - Zolang er een run loopt (`pending`/`collecting`/`writing`) wordt het elke 3 seconden ververst.
 * - "Genereren" start de eerste run; "Opnieuw genereren" haalt cijfers en tekst opnieuw op
 *   (met een bevestiging als het rapport gedeeld is).
 * - Aanvragen invullen kan altijd, ook zonder rapport en tijdens een run.
 * - Rechts twee tabs: het rapportvel en de klantpagina (zoals de klant hem via de link ziet).
 * - "Delen" zet de openbare link aan en kopieert hem; "Delen stoppen" maakt hem onbruikbaar.
 * - "Download PDF" opent de klantpagina en daarna het printvenster.
 */
export function MaandrapportView({
  customerId,
  customerName,
  domain,
  month,
  previousMonth,
  nextMonth,
  formOfAddress,
  toneOfVoice,
}: MaandrapportViewProps) {
  const [report, setReport] = useState<MonthlyReport | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [tab, setTab] = useState<Tab>("rapport")
  const [client, setClient] = useState<ClientState | null>(null)
  const [clientAttempt, setClientAttempt] = useState(0)
  const [shareBusy, setShareBusy] = useState(false)
  const [shareInfo, setShareInfo] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [printPending, setPrintPending] = useState(false)

  useEffect(() => {
    let ignore = false
    fetchReport(customerId, month)
      .then((next) => {
        if (ignore) return
        setReport(next)
        setLoadError(null)
      })
      .catch((err: unknown) => {
        if (!ignore) setLoadError(errorMessage(err))
      })
    return () => {
      ignore = true
    }
  }, [customerId, month, attempt])

  const active = report !== null && isReportActive(report.status)

  const { failing } = usePolling(
    async () => {
      setReport(await fetchReport(customerId, month))
    },
    active,
    POLL_INTERVAL_MS
  )

  const hasText = report?.report != null
  // Verandert bij een nieuwe voltooide tekst of andere aanvragen: dan de klantpagina opnieuw ophalen.
  const viewKey =
    report && hasText
      ? [report.id, report.completed_at, report.report?.version, report.leads.value, report.leads.previous].join("|")
      : null
  const fetchKey = viewKey ? `${viewKey}#${clientAttempt}` : null
  const clientLoading = fetchKey !== null && client?.key !== fetchKey

  // De klantpagina pas ophalen als de tab open is (en opnieuw na een nieuwe versie).
  useEffect(() => {
    if (tab !== "klant" || !fetchKey || client?.key === fetchKey) return
    let ignore = false
    fetchClientView(customerId, month)
      .then((data) => {
        if (!ignore) setClient({ key: fetchKey, data, error: null })
      })
      .catch((err: unknown) => {
        if (!ignore) setClient((current) => ({ key: fetchKey, data: current?.data ?? null, error: errorMessage(err) }))
      })
    return () => {
      ignore = true
    }
  }, [tab, fetchKey, client?.key, customerId, month])

  useEffect(() => {
    if (!copied) return
    const timer = setTimeout(() => setCopied(false), 2000)
    return () => clearTimeout(timer)
  }, [copied])

  // "Download PDF": wachten tot de klantpagina en de grafieken er staan, dan het printvenster.
  useEffect(() => {
    if (!printPending || tab !== "klant" || clientLoading) return
    const started = Date.now()
    const timer = setInterval(() => {
      const ready = client?.data != null && clientPageReady()
      if (!ready && Date.now() - started < PRINT_WAIT_MS) return
      clearInterval(timer)
      setPrintPending(false)
      // Twee frames, zodat de laatste opmaak (grafiekgrootte) verwerkt is.
      if (client?.data) requestAnimationFrame(() => requestAnimationFrame(() => window.print()))
    }, PRINT_CHECK_MS)
    return () => clearInterval(timer)
  }, [printPending, tab, clientLoading, client?.data])

  /** Eerste run vanuit `draft`, anders opnieuw (vanaf `completed` of `failed`). */
  async function generate() {
    if (!report) return
    setConfirmOpen(false)
    setBusy(true)
    setActionError(null)
    setShareInfo(null)
    try {
      setReport(
        report.status === "draft" ? await startReport(customerId, month) : await regenerateReport(customerId, month)
      )
    } catch (err) {
      // 409 = loopt al of bestaat al: dan alleen de actuele stand tonen.
      if (!(err instanceof MonthlyReportError && err.status === 409)) setActionError(errorMessage(err))
      const latest = await fetchReport(customerId, month).catch(() => null)
      if (latest) setReport(latest)
    } finally {
      setBusy(false)
    }
  }

  async function copyLink(token: string) {
    const ok = await copyToClipboard(shareUrl(token))
    if (ok) setCopied(true)
    return ok
  }

  async function share(next: boolean) {
    setShareBusy(true)
    setActionError(null)
    setShareInfo(null)
    try {
      const updated = await setReportShared(customerId, month, next)
      setReport(updated)
      if (next && updated.share_token) {
        const ok = await copyLink(updated.share_token)
        setShareInfo(
          ok
            ? "De link is actief en gekopieerd naar het klembord."
            : "De link is actief. Kopiëren naar het klembord lukte niet; kopieer hem hieronder."
        )
      } else if (!next) {
        setShareInfo("Delen is gestopt. De link werkt niet meer.")
      }
    } catch (err) {
      setActionError(errorMessage(err))
      const latest = await fetchReport(customerId, month).catch(() => null)
      if (latest) setReport(latest)
    } finally {
      setShareBusy(false)
    }
  }

  function downloadPdf() {
    setTab("klant")
    setPrintPending(true)
  }

  const label = monthLabel(month)
  const regenerates = hasText || report?.status === "completed" || report?.status === "failed"
  const generateDisabled = !report || active || busy
  const token = report?.share_token ?? null
  const shared = hasText && Boolean(report?.shared_at) && token !== null
  const sharedOn = formatShortDate(report?.shared_at)
  const viewedOn = formatShortDate(report?.first_viewed_at)
  const noTextTitle = "Kan zodra het rapport is gegenereerd."

  function onGenerateClick() {
    if (shared && regenerates) setConfirmOpen(true)
    else void generate()
  }

  return (
    <div className="space-y-6">
      <style>{MONTHLY_CLIENT_PRINT_CSS}</style>

      <header className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3 print:hidden">
        <div className="min-w-0 space-y-1">
          <p className="text-[13px] text-muted-foreground">
            Rapportage <span aria-hidden="true">/</span> {customerName}
          </p>
          <h1 className="flex flex-wrap items-center gap-2 text-2xl font-bold tracking-tight break-words sm:text-[28px]">
            Maandrapport {label}
            {hasText &&
              (shared ? (
                <Pill tone="green">{sharedOn ? `Gedeeld op ${sharedOn}` : "Gedeeld"}</Pill>
              ) : (
                <Pill>Concept – nog niet gedeeld</Pill>
              ))}
            {hasText && viewedOn && <Pill tone="blue">Bekeken op {viewedOn}</Pill>}
          </h1>
          <p className="text-[13px] text-muted-foreground">
            Automatisch opgesteld door Claude uit Search Console, ProRankTracker en het uitgevoerde werk · in
            begrijpelijke taal voor de klant
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <MonthPicker customerId={customerId} month={month} previousMonth={previousMonth} nextMonth={nextMonth} />
          <span title={active ? "Er wordt al een rapport geschreven; wacht tot dat klaar is." : undefined}>
            <Button onClick={onGenerateClick} disabled={generateDisabled}>
              {active || busy ? (
                <Loader2 className="animate-spin" aria-hidden="true" />
              ) : regenerates ? (
                <RefreshCw aria-hidden="true" />
              ) : (
                <Sparkles aria-hidden="true" />
              )}
              {regenerates ? "Opnieuw genereren" : "Genereren"}
            </Button>
          </span>
          {/* Een uitgeschakelde knop krijgt geen muisgebeurtenissen; de uitleg staat op de omhulling. */}
          <span title={!hasText ? noTextTitle : undefined}>
            <Button variant="outline" onClick={downloadPdf} disabled={!hasText || printPending}>
              {printPending ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Download aria-hidden="true" />}
              Download PDF
            </Button>
          </span>
          {shared && token ? (
            <>
              <Button variant="outline" onClick={() => void copyLink(token)}>
                {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
                {copied ? "Gekopieerd" : "Link kopiëren"}
              </Button>
              <Button asChild variant="outline">
                <a href={sharePath(token)} target="_blank" rel="noopener noreferrer">
                  <ExternalLink aria-hidden="true" />
                  Bekijk als klant
                </a>
              </Button>
              <Button variant="outline" onClick={() => void share(false)} disabled={shareBusy}>
                {shareBusy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Link2Off aria-hidden="true" />}
                Delen stoppen
              </Button>
            </>
          ) : (
            <span title={!hasText ? noTextTitle : undefined}>
              <Button className="font-semibold" onClick={() => void share(true)} disabled={!hasText || shareBusy}>
                {shareBusy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Share2 aria-hidden="true" />}
                Delen
              </Button>
            </span>
          )}
        </div>
      </header>

      <div className="space-y-2 empty:hidden print:hidden">
        {actionError && <ErrorBlock>{actionError}</ErrorBlock>}
        {shareInfo && <Notice tone="neutral">{shareInfo}</Notice>}
        {shared && token && (
          <Notice tone="neutral" icon={<Share2 className="size-4 shrink-0" aria-hidden="true" />}>
            <span className="text-muted-foreground">Openbare link: </span>
            <a href={sharePath(token)} target="_blank" rel="noopener noreferrer" className="break-all underline underline-offset-2">
              {shareUrl(token)}
            </a>
          </Notice>
        )}
      </div>

      {loadError && !report ? (
        <ErrorBlock
          action={
            <Button size="sm" variant="outline" onClick={() => setAttempt((value) => value + 1)}>
              <RotateCcw aria-hidden="true" />
              Opnieuw proberen
            </Button>
          }
        >
          Het maandrapport kon niet worden opgehaald: {loadError}
        </ErrorBlock>
      ) : (
        <div className="grid items-start gap-6 lg:grid-cols-[360px_minmax(0,1fr)] print:block">
          <div className="space-y-6 print:hidden">
            <SettingsCard
              customerName={customerName}
              domain={domain}
              month={month}
              report={report}
              formOfAddress={formOfAddress}
              toneOfVoice={toneOfVoice}
            />
            <SectionsCard />
            <StatusCard report={report} failing={failing} busy={busy} onRetry={generate} />
          </div>

          <div className="min-w-0 space-y-3">
            <div
              role="tablist"
              aria-label="Weergave"
              className="inline-grid grid-cols-2 gap-1 rounded-lg border bg-card p-1 print:hidden"
            >
              {TABS.map((item) => {
                const selected = item.key === tab
                return (
                  <button
                    key={item.key}
                    type="button"
                    role="tab"
                    id={`maandrapport-tab-${item.key}`}
                    aria-selected={selected}
                    aria-controls={`maandrapport-panel-${item.key}`}
                    onClick={() => {
                      setTab(item.key)
                      setPrintPending(false)
                    }}
                    className={cn(
                      "rounded-md px-3 py-1 text-[13px] whitespace-nowrap transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
                      selected ? "bg-muted font-medium text-foreground shadow-xs" : "text-muted-foreground hover:text-foreground"
                    )}
                  >
                    {item.label}
                  </button>
                )
              })}
            </div>

            <div role="tabpanel" id={`maandrapport-panel-${tab}`} aria-labelledby={`maandrapport-tab-${tab}`}>
              {tab === "rapport" ? (
                report ? (
                  <ReportPreview
                    customerId={customerId}
                    customerName={customerName}
                    month={month}
                    report={report}
                    busy={busy}
                    onGenerate={onGenerateClick}
                    onLeadsSaved={setReport}
                  />
                ) : (
                  <div aria-busy="true" className="rounded-xl bg-muted p-4 sm:p-6">
                    <p role="status" className="sr-only">
                      Maandrapport laden…
                    </p>
                    <Skeleton className="h-[560px] w-full rounded-md bg-card" />
                  </div>
                )
              ) : (
                <ClientPanel
                  report={report}
                  hasText={hasText}
                  active={active}
                  shared={shared}
                  client={client}
                  loading={clientLoading}
                  onRetry={() => setClientAttempt((value) => value + 1)}
                />
              )}
            </div>
          </div>
        </div>
      )}

      <RegenerateDialog open={confirmOpen} onOpenChange={setConfirmOpen} onConfirm={() => void generate()} />
    </div>
  )
}

/** De tab Klantpagina: de pagina zoals de klant hem ziet, of uitleg/laden/fout. */
function ClientPanel({
  report,
  hasText,
  active,
  shared,
  client,
  loading,
  onRetry,
}: {
  report: MonthlyReport | null
  hasText: boolean
  active: boolean
  shared: boolean
  client: ClientState | null
  loading: boolean
  onRetry: () => void
}) {
  if (!report) {
    return <Skeleton className="h-[560px] w-full rounded-xl" />
  }
  if (!hasText) {
    return (
      <div className="rounded-xl border border-dashed bg-card px-6 py-10 text-center text-[13px] text-muted-foreground">
        De klantpagina verschijnt zodra het rapport is gegenereerd.
      </div>
    )
  }

  const data = client?.data ?? null
  if (!data) {
    if (client?.error && !loading) {
      return (
        <ErrorBlock
          action={
            <Button size="sm" variant="outline" onClick={onRetry}>
              <RotateCcw aria-hidden="true" />
              Opnieuw proberen
            </Button>
          }
        >
          De klantpagina kon niet worden opgehaald: {client.error}
        </ErrorBlock>
      )
    }
    return (
      <div aria-busy="true">
        <p role="status" className="sr-only">
          Klantpagina laden…
        </p>
        <Skeleton className="h-[720px] w-full rounded-xl" />
      </div>
    )
  }

  return (
    <div className="space-y-3">
      <div className="space-y-2 empty:hidden print:hidden">
        {active && (
          <Notice tone="neutral" icon={<Loader2 className="size-4 shrink-0 animate-spin" aria-hidden="true" />}>
            Er wordt een nieuwe versie geschreven.{" "}
            <span className="text-muted-foreground">
              {shared ? "Tot die klaar is, ziet de klant deze versie." : "Hieronder staat de vorige versie."}
            </span>
          </Notice>
        )}
        {client?.error && !loading && (
          <ErrorBlock
            action={
              <Button size="sm" variant="outline" onClick={onRetry}>
                <RotateCcw aria-hidden="true" />
                Opnieuw proberen
              </Button>
            }
          >
            De nieuwste klantpagina kon niet worden opgehaald: {client.error}
          </ErrorBlock>
        )}
      </div>
      <div
        className={cn(
          "overflow-hidden rounded-xl border shadow-xs transition-opacity print:overflow-visible print:rounded-none print:border-0 print:shadow-none",
          loading && "opacity-60"
        )}
        aria-busy={loading}
      >
        <ClientMonthlyReport report={data} />
      </div>
    </div>
  )
}
