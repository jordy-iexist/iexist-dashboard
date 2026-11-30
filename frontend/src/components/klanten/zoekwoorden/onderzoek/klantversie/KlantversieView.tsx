"use client"

import { useEffect, useRef, useState } from "react"
import Link from "next/link"
import { ArrowLeft, Check, Copy, ExternalLink, FileText, Link2Off, Loader2, RefreshCw, RotateCcw, Share2 } from "lucide-react"

import { formatShortDate } from "@/components/klanten/analyses/result-parts"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import {
  CLIENT_PRINT_CSS,
  ClientReport,
  PrintButton,
} from "@/components/klanten/zoekwoorden/onderzoek/klantversie/ClientReport"
import { Pill, PollingFailedNotice } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { usePolling } from "@/hooks/use-polling"
import { researchHref } from "@/lib/keyword-research"
import {
  applyTextsPatch,
  fetchClientVersion,
  saveClientTexts,
  setClientShared,
  sharePath,
  shareUrl,
  startClientVersion,
  type ClientTextsPatch,
  type ClientVersion,
} from "@/lib/keyword-research-client"

const POLL_INTERVAL_MS = 3000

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

/** Bevestiging voor "Opnieuw maken": de eigen tekstaanpassingen gaan verloren. */
function RecreateDialog({
  open,
  shared,
  onOpenChange,
  onConfirm,
}: {
  open: boolean
  shared: boolean
  onOpenChange: (open: boolean) => void
  onConfirm: () => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Klantversie opnieuw maken?</DialogTitle>
          <DialogDescription>
            De klantversie wordt opnieuw opgebouwd uit de groepen die nu in het onderzoek aangevinkt staan, en Claude
            schrijft de teksten opnieuw.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-1.5 text-[13px]">
          <p className="font-medium text-amber-700 dark:text-amber-300">
            Teksten die je zelf hebt aangepast, gaan verloren.
          </p>
          {shared && (
            <p className="text-muted-foreground">
              De gedeelde link blijft hetzelfde; de klant ziet de nieuwe versie zodra de teksten klaar zijn.
            </p>
          )}
        </div>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            Annuleren
          </Button>
          <Button type="button" onClick={onConfirm}>
            <RefreshCw aria-hidden="true" />
            Opnieuw maken
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** Nog geen (bruikbare) klantversie: uitleg en de knop. */
function StartCard({
  version,
  customerName,
  busy,
  onStart,
}: {
  version: ClientVersion
  customerName: string
  busy: boolean
  onStart: () => void
}) {
  return (
    <section
      aria-labelledby="klantversie-maken"
      className="flex flex-col items-center gap-3 rounded-xl border border-dashed bg-card px-6 py-10 text-center"
    >
      <span className="flex size-10 items-center justify-center rounded-full bg-muted">
        <FileText className="size-5 text-muted-foreground" aria-hidden="true" />
      </span>
      <h2 id="klantversie-maken" className="text-base font-semibold">
        Nog geen klantversie
      </h2>
      <p className="max-w-xl text-[13px] text-muted-foreground">
        De klantversie is een begrijpelijke samenvatting van het onderzoek voor {customerName}: de aangevinkte groepen
        met afgeronde zoekvolumes, waar {customerName} nu staat, wie er bovenaan staat en ons voorstel. Zonder KD, DR of
        CPC. Claude schrijft een concept van de teksten; die pas je aan voordat je de link deelt of de PDF downloadt.
      </p>
      <span title={!version.can_start ? (version.blocked_reason ?? undefined) : undefined}>
        <Button onClick={onStart} disabled={busy || !version.can_start} className="mt-1 font-semibold">
          {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <FileText aria-hidden="true" />}
          {version.status === "failed" ? "Opnieuw proberen" : "Klantversie maken"}
        </Button>
      </span>
      {!version.can_start && version.blocked_reason && (
        <p className="text-xs text-muted-foreground">{version.blocked_reason}</p>
      )}
    </section>
  )
}

/**
 * Zoekwoordonderzoek › Klantversie (Figma 50).
 *
 * - "Klantversie maken" bevriest de aangevinkte groepen; Claude schrijft daarna de teksten
 *   (status `writing`, elke 3 seconden ververst).
 * - Klaar: de teksten zijn invoervelden en worden bij het verlaten van een veld opgeslagen
 *   (meteen getoond, één voor één naar de server).
 * - "Delen" zet de openbare link aan en kopieert hem; "Delen stoppen" maakt hem onbruikbaar.
 * - "Download PDF" via het printvenster.
 */
export function KlantversieView({ customerId, customerName }: { customerId: string; customerName: string }) {
  const [version, setVersion] = useState<ClientVersion | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [busy, setBusy] = useState<"start" | "share" | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [shareInfo, setShareInfo] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [saving, setSaving] = useState(false)
  // Tekstwijzigingen gaan in volgorde naar de server; pas als de rij leeg is telt het antwoord.
  const queueRef = useRef<Promise<void>>(Promise.resolve())
  const pendingRef = useRef(0)

  useEffect(() => {
    let ignore = false
    fetchClientVersion(customerId)
      .then((next) => {
        if (ignore) return
        setVersion(next)
        setLoadError(null)
      })
      .catch((err: unknown) => {
        if (!ignore) setLoadError(errorMessage(err))
      })
    return () => {
      ignore = true
    }
  }, [customerId, attempt])

  useEffect(() => {
    if (!copied) return
    const timer = setTimeout(() => setCopied(false), 2000)
    return () => clearTimeout(timer)
  }, [copied])

  const writing = version?.status === "writing"

  const { failing } = usePolling(
    async () => {
      setVersion(await fetchClientVersion(customerId))
    },
    writing,
    POLL_INTERVAL_MS
  )

  async function reload() {
    const latest = await fetchClientVersion(customerId).catch(() => null)
    if (latest) setVersion(latest)
  }

  async function start() {
    setConfirmOpen(false)
    setBusy("start")
    setActionError(null)
    setShareInfo(null)
    try {
      setVersion(await startClientVersion(customerId))
    } catch (err) {
      setActionError(errorMessage(err))
      await reload()
    } finally {
      setBusy(null)
    }
  }

  function saveTexts(patch: ClientTextsPatch) {
    setVersion((current) =>
      current?.content ? { ...current, content: applyTextsPatch(current.content, patch) } : current
    )
    pendingRef.current += 1
    setSaving(true)
    setActionError(null)
    queueRef.current = queueRef.current.then(async () => {
      let next: ClientVersion | null = null
      try {
        next = await saveClientTexts(customerId, patch)
      } catch (err) {
        setActionError(`Opslaan is mislukt: ${errorMessage(err)}`)
      }
      pendingRef.current -= 1
      if (pendingRef.current > 0) return
      // Mislukte de laatste, dan de echte stand ophalen (de directe weergave klopt dan niet).
      if (next) setVersion(next)
      else await reload()
      setSaving(false)
    })
  }

  async function copyLink(token: string) {
    const ok = await copyToClipboard(shareUrl(token))
    if (ok) setCopied(true)
    return ok
  }

  async function share(shared: boolean) {
    setBusy("share")
    setActionError(null)
    setShareInfo(null)
    try {
      const next = await setClientShared(customerId, shared)
      setVersion(next)
      if (shared && next.share_token) {
        const ok = await copyLink(next.share_token)
        setShareInfo(
          ok
            ? "De link is actief en gekopieerd naar het klembord."
            : "De link is actief. Kopiëren naar het klembord lukte niet; kopieer hem hieronder."
        )
      } else if (!shared) {
        setShareInfo("Delen is gestopt. De link werkt niet meer.")
      }
    } catch (err) {
      setActionError(errorMessage(err))
      await reload()
    } finally {
      setBusy(null)
    }
  }

  const status = version?.status
  const content = version?.content ?? null
  const ready = status === "ready" && content !== null
  const token = version?.share_token ?? null
  const shared = ready && Boolean(version?.shared_at) && token !== null
  const sharedOn = formatShortDate(version?.shared_at)
  const hasVersion = status === "ready" || status === "writing"
  const startTitle = version && !version.can_start ? (version.blocked_reason ?? undefined) : undefined

  const recreateButton = (variant: "outline" | "default" = "outline", size: "default" | "sm" = "default") => (
    <span title={startTitle}>
      <Button
        variant={variant}
        size={size}
        onClick={() => setConfirmOpen(true)}
        disabled={!version?.can_start || busy !== null || saving}
      >
        {busy === "start" || writing ? (
          <Loader2 className="animate-spin" aria-hidden="true" />
        ) : (
          <RefreshCw aria-hidden="true" />
        )}
        Opnieuw maken
      </Button>
    </span>
  )

  return (
    <div className="space-y-6">
      <style>{CLIENT_PRINT_CSS}</style>

      <header className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3 print:hidden">
        <div className="min-w-0 max-w-3xl space-y-1">
          <Link
            href={researchHref(customerId)}
            className="inline-flex items-center gap-1 text-[13px] text-muted-foreground hover:text-foreground"
          >
            <ArrowLeft className="size-3.5" aria-hidden="true" />
            Zoekwoordonderzoek <span aria-hidden="true">/</span> {customerName}
          </Link>
          <h1 className="flex flex-wrap items-center gap-2 text-2xl font-bold tracking-tight break-words sm:text-[28px]">
            Klantversie
            {ready &&
              (shared ? (
                <Pill tone="green">{sharedOn ? `Gedeeld op ${sharedOn}` : "Gedeeld"}</Pill>
              ) : (
                <Pill>Concept – nog niet gedeeld</Pill>
              ))}
          </h1>
          <p className="text-[13px] text-muted-foreground">
            Zo ziet {customerName} het onderzoek: begrijpelijke taal, afgeronde volumes en per groep ons voorstel. Pas de
            teksten aan waar nodig; ze worden opgeslagen zodra je een veld verlaat.
          </p>
        </div>
        {version && (
          <div className="flex flex-wrap items-center gap-2">
            {hasVersion
              ? recreateButton()
              : (
                  <span title={startTitle}>
                    <Button onClick={() => void start()} disabled={!version.can_start || busy !== null}>
                      {busy === "start" ? (
                        <Loader2 className="animate-spin" aria-hidden="true" />
                      ) : (
                        <FileText aria-hidden="true" />
                      )}
                      Klantversie maken
                    </Button>
                  </span>
                )}
            {ready && <PrintButton size="default" />}
            {ready && shared && token && (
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
                <Button variant="outline" onClick={() => void share(false)} disabled={busy !== null}>
                  {busy === "share" ? (
                    <Loader2 className="animate-spin" aria-hidden="true" />
                  ) : (
                    <Link2Off aria-hidden="true" />
                  )}
                  Delen stoppen
                </Button>
              </>
            )}
            {ready && !shared && (
              <Button className="font-semibold" onClick={() => void share(true)} disabled={busy !== null}>
                {busy === "share" ? (
                  <Loader2 className="animate-spin" aria-hidden="true" />
                ) : (
                  <Share2 aria-hidden="true" />
                )}
                Delen
              </Button>
            )}
          </div>
        )}
      </header>

      {loadError && !version ? (
        <Notice
          tone="red"
          action={
            <Button size="sm" variant="outline" onClick={() => setAttempt((value) => value + 1)}>
              <RotateCcw aria-hidden="true" />
              Opnieuw proberen
            </Button>
          }
        >
          De klantversie kon niet worden opgehaald: {loadError}
        </Notice>
      ) : !version ? (
        <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="size-4 shrink-0 animate-spin" aria-hidden="true" />
          Klantversie laden…
        </p>
      ) : (
        <>
          <div className="space-y-2 empty:hidden print:hidden">
            {actionError && <Notice tone="red">{actionError}</Notice>}
            <PollingFailedNotice failing={failing} />
            {shareInfo && <Notice tone="neutral">{shareInfo}</Notice>}
            {shared && token && (
              <Notice tone="neutral" icon={<Share2 className="size-4 shrink-0" aria-hidden="true" />}>
                <span className="text-muted-foreground">Openbare link: </span>
                <a
                  href={sharePath(token)}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="break-all underline underline-offset-2"
                >
                  {shareUrl(token)}
                </a>
              </Notice>
            )}
            {writing && (
              <Notice tone="neutral" icon={<Loader2 className="size-4 shrink-0 animate-spin" aria-hidden="true" />}>
                <span className="font-medium">Claude schrijft de teksten…</span>
                <span className="text-muted-foreground"> Dit duurt meestal minder dan een minuut.</span>
              </Notice>
            )}
            {status === "failed" && (
              <Notice tone="red">
                Het maken van de klantversie is mislukt: {version.error || "onbekende fout."}
              </Notice>
            )}
            {version.warning && status !== "failed" && <Notice tone="amber">{version.warning}</Notice>}
            {version.outdated && hasVersion && (
              <Notice tone="amber" action={!writing ? recreateButton("outline", "sm") : undefined}>
                Het onderzoek is gewijzigd sinds deze klantversie. Klik op Opnieuw maken om bij te werken.
              </Notice>
            )}
            {saving && (
              <p role="status" className="flex items-center gap-1.5 text-xs text-muted-foreground">
                <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
                Opslaan…
              </p>
            )}
          </div>

          {ready && content ? (
            <div className="rounded-xl border bg-white px-5 py-8 shadow-xs sm:px-10 sm:py-12 print:border-0 print:p-0 print:shadow-none">
              <ClientReport report={content} editable onChange={saveTexts} />
            </div>
          ) : writing && content ? (
            <div
              aria-busy="true"
              className="rounded-xl border bg-white px-5 py-8 opacity-70 shadow-xs sm:px-10 sm:py-12 print:hidden"
            >
              <ClientReport report={content} />
            </div>
          ) : writing ? null : (
            <StartCard version={version} customerName={customerName} busy={busy === "start"} onStart={() => void start()} />
          )}
        </>
      )}

      <RecreateDialog
        open={confirmOpen}
        shared={shared}
        onOpenChange={setConfirmOpen}
        onConfirm={() => void start()}
      />
    </div>
  )
}
