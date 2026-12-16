"use client"

import { useEffect, useState } from "react"
import { Check, Copy, Eye, EyeOff, Link2Off, Loader2, TriangleAlert } from "lucide-react"

import { selectClass } from "@/components/klanten/analyses/form-controls"
import { Button } from "@/components/ui/button"
import { amsterdamIsoDate, formatProposalDate, progressText, shareUrl, type ProposalDetail } from "@/lib/proposals"
import { cn } from "@/lib/utils"

async function copyToClipboard(text: string) {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    return false
  }
}

/** Kopieerknop met "Gekopieerd" (2 seconden); geeft door of het lukte. */
export function useCopyLink() {
  const [copied, setCopied] = useState(false)
  useEffect(() => {
    if (!copied) return
    const timer = setTimeout(() => setCopied(false), 2000)
    return () => clearTimeout(timer)
  }, [copied])
  async function copy(token: string) {
    const ok = await copyToClipboard(shareUrl(token))
    if (ok) setCopied(true)
    return ok
  }
  return { copied, copy }
}

/**
 * De link voor de klant buiten de stand Gedeeld: na het antwoord van de klant (teruglezen) en
 * tijdens een aanvulling (dezelfde link werkt weer zodra je deelt). Altijd te kopiëren.
 */
export function ClientLinkBox({
  token,
  note,
  copied,
  onCopy,
}: {
  token: string
  note: string
  copied: boolean
  onCopy: () => void
}) {
  return (
    <section aria-label="Link voor de klant" className="space-y-2 rounded-xl border bg-card px-5 py-4">
      <div className="space-y-0.5">
        <h2 className="text-[15px] font-semibold">Link voor de klant</h2>
        <p className="text-[13px] text-muted-foreground">{note}</p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <input
          readOnly
          value={shareUrl(token)}
          aria-label="Link voor de klant"
          onFocus={(event) => event.currentTarget.select()}
          className={cn(selectClass, "min-w-0 flex-1 basis-72 font-mono text-xs")}
        />
        <Button type="button" size="sm" variant="outline" onClick={onCopy}>
          {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
          {copied ? "Gekopieerd" : "Link kopiëren"}
        </Button>
      </div>
    </section>
  )
}

/**
 * Deelpaneel van een gedeeld voorstel: de link (alleen kopiëren, bewust geen knop om hem te openen),
 * de reactiedatum (aanpasbaar), de voortgang van de klant, "Delen stoppen" en "Voorbeeld".
 */
export function SharePanel({
  proposal,
  copied,
  savingReplyBy,
  replyByError,
  busy,
  previewOpen,
  onCopy,
  onReplyByChange,
  onUnshare,
  onTogglePreview,
}: {
  proposal: ProposalDetail
  copied: boolean
  savingReplyBy: boolean
  replyByError: string | null
  busy: boolean
  previewOpen: boolean
  onCopy: () => void
  onReplyByChange: (date: string) => void
  onUnshare: () => void
  onTogglePreview: () => void
}) {
  const link = shareUrl(proposal.share_token)
  const counts = proposal.counts
  const done = Math.max(0, counts.total - counts.pending)
  const percentage = counts.total > 0 ? Math.round((done / counts.total) * 100) : 0
  const sharedOn = formatProposalDate(proposal.shared_at)

  return (
    <section aria-labelledby="voorstel-delen" className="space-y-4 rounded-xl border bg-card px-5 py-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-0.5">
          <h2 id="voorstel-delen" className="text-base font-semibold">
            Gedeeld met de klant
          </h2>
          <p className="text-[13px] text-muted-foreground">
            {sharedOn ? `Gedeeld op ${sharedOn}. ` : ""}Stuur de link zelf naar de klant; die hoeft niet in te loggen.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="button" variant="outline" size="sm" onClick={onTogglePreview} aria-pressed={previewOpen}>
            {previewOpen ? <EyeOff aria-hidden="true" /> : <Eye aria-hidden="true" />}
            Voorbeeld
          </Button>
          <Button type="button" variant="outline" size="sm" disabled={busy} onClick={onUnshare}>
            <Link2Off aria-hidden="true" />
            Delen stoppen
          </Button>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <input
          readOnly
          value={link}
          aria-label="Link voor de klant"
          onFocus={(event) => event.currentTarget.select()}
          className={cn(selectClass, "min-w-0 flex-1 basis-72 font-mono text-xs")}
        />
        <Button type="button" size="sm" className="font-semibold" onClick={onCopy}>
          {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
          {copied ? "Gekopieerd" : "Link kopiëren"}
        </Button>
      </div>

      <p className="flex items-start gap-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-[13px] text-amber-900 dark:border-amber-500/50 dark:bg-amber-900/20 dark:text-amber-200">
        <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
        <span>
          Open de echte link niet om te kijken: wie daar klikt, legt keuzes vast namens de klant. Wil je zien wat de klant
          ziet, gebruik dan &ldquo;Voorbeeld&rdquo;.
        </span>
      </p>

      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-1.5">
          <label htmlFor="voorstel-reactiedatum" className="text-xs font-semibold text-muted-foreground">
            Reageren vóór
          </label>
          <div className="flex items-center gap-2">
            <input
              id="voorstel-reactiedatum"
              type="date"
              className={cn(selectClass, "w-44")}
              value={proposal.reply_by ?? ""}
              min={amsterdamIsoDate()}
              disabled={savingReplyBy}
              onChange={(event) => {
                const value = event.target.value
                if (value && value !== proposal.reply_by) onReplyByChange(value)
              }}
            />
            {savingReplyBy && <Loader2 className="size-4 animate-spin text-muted-foreground" aria-label="Opslaan" />}
          </div>
          {proposal.overdue && (
            <p className="text-xs font-medium text-red-700 dark:text-red-400">
              De reactiedatum is verstreken. De klant kan nog wel reageren.
            </p>
          )}
          {replyByError && (
            <p role="alert" className="text-xs text-red-700 dark:text-red-400">
              {replyByError}
            </p>
          )}
        </div>
        <div className="space-y-1.5">
          <p className="text-xs font-semibold text-muted-foreground">Voortgang van de klant</p>
          <p className="text-sm font-medium">{progressText(counts)}</p>
          <div
            role="progressbar"
            aria-valuemin={0}
            aria-valuemax={counts.total}
            aria-valuenow={done}
            aria-label="Beoordeelde onderdelen"
            className="h-1.5 w-full overflow-hidden rounded-full bg-muted"
          >
            <div className="h-full rounded-full bg-primary transition-all" style={{ width: `${percentage}%` }} />
          </div>
          {done > 0 && (
            <p className="text-xs text-muted-foreground">
              {[
                counts.akkoord > 0 && `${counts.akkoord} akkoord`,
                counts.vraag > 0 && `${counts.vraag} vraag`,
                counts.niet_akkoord > 0 && `${counts.niet_akkoord} niet akkoord`,
              ]
                .filter(Boolean)
                .join(" · ")}{" "}
              · nog niet verstuurd
            </p>
          )}
        </div>
      </div>
    </section>
  )
}
