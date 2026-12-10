"use client"

import { Check, Loader2, X } from "lucide-react"

import { formatCount, type BrowserCheck } from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

/** De browsercontrole loopt nog (of wacht op een plek in de wachtrij): het scherm blijft verversen. */
export function isBrowserCheckActive(check: BrowserCheck | null | undefined): boolean {
  return check?.status === "pending" || check?.status === "running"
}

function pagesLabel(count: number): string {
  return count === 1 ? "1 pagina" : `${formatCount(count)} pagina's`
}

/** Onderstreepte actie achter een regel in "Aanvullende controles". */
export function InlineAction({
  onClick,
  disabled,
  children,
}: {
  onClick: () => void
  disabled?: boolean
  children: React.ReactNode
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className="inline-flex items-center gap-1 font-medium text-foreground underline underline-offset-2 hover:text-primary focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-50"
    >
      {children}
    </button>
  )
}

/** Dun balkje voor de voortgang in één regel; zonder bekend totaal een vast stukje (wachtrij). */
export function InlineProgress({ done, total, label }: { done: number; total: number; label: string }) {
  const known = total > 0
  const value = Math.min(done, total)
  const pct = known ? Math.round((value / total) * 100) : 15
  return (
    <span
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={known ? total : undefined}
      aria-valuenow={known ? value : undefined}
      className="inline-block h-1 w-20 shrink-0 overflow-hidden rounded-full bg-muted"
    >
      <span className="block h-full rounded-full bg-primary transition-all" style={{ width: `${pct}%` }} />
    </span>
  )
}

/** Eén compacte regel: icoon, tekst en eventueel een actie. */
export function CheckLine({
  icon,
  tone = "default",
  title,
  children,
}: {
  icon: React.ReactNode
  tone?: "default" | "error"
  title?: string
  children: React.ReactNode
}) {
  return (
    <span
      title={title}
      className={cn(
        "inline-flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-[13px]",
        tone === "error" ? "text-red-700 dark:text-red-400" : "text-foreground"
      )}
    >
      <span className="shrink-0 [&_svg]:size-3.5">{icon}</span>
      {children}
    </span>
  )
}

export const ICON_OK = <Check className="text-green-600 dark:text-green-400" aria-hidden="true" />
export const ICON_FAILED = <X className="text-red-600 dark:text-red-400" aria-hidden="true" />
export const ICON_RUNNING = <Loader2 className="animate-spin text-primary" aria-hidden="true" />
export const ICON_IDLE = <span aria-hidden="true" className="mx-[3px] inline-block size-2 rounded-full bg-[#98a2b3]" />

/**
 * Compacte regel over de browsercontrole van een voltooide nulmeting (in de scanregel onder "Aanvullende
 * controles"): voortgang, uitkomst of een actie om (opnieuw) te starten. `check` null = nooit gestart.
 */
export function BrowserCheckStatus({
  check,
  busy,
  notice,
  onStart,
}: {
  check: BrowserCheck | null
  /** Het startverzoek loopt: actie uitgeschakeld. */
  busy: boolean
  /** Korte melding na het starten, bijv. "De browsercontrole loopt al." */
  notice: string | null
  onStart: () => void
}) {
  const action = (label: string) => (
    <InlineAction onClick={onStart} disabled={busy}>
      {busy && <Loader2 className="size-3 animate-spin" aria-hidden="true" />}
      {label}
    </InlineAction>
  )

  let line: React.ReactNode
  if (check === null) {
    line = (
      <CheckLine icon={ICON_IDLE}>
        <span>Browsercontrole: nog niet gedraaid</span>
        {action("Starten")}
      </CheckLine>
    )
  } else if (isBrowserCheckActive(check)) {
    const known = check.total > 0
    line = (
      <CheckLine
        icon={ICON_RUNNING}
        title="De pagina's worden ook in een browser geladen. De actiepunten daarvan komen erbij zodra de controle klaar is."
      >
        <span>
          Browsercontrole loopt ·{" "}
          {known ? `${formatCount(Math.min(check.done, check.total))} van ${pagesLabel(check.total)}` : "wacht op start…"}
        </span>
        <InlineProgress done={check.done} total={check.total} label="Voortgang browsercontrole" />
      </CheckLine>
    )
  } else if (check.status === "completed") {
    line = (
      <CheckLine icon={ICON_OK}>
        <span>
          Browsercontrole: {pagesLabel(check.total)}
          {check.failed_pages > 0 && `, ${formatCount(check.failed_pages)} niet geladen`}
        </span>
        {action("Opnieuw draaien")}
      </CheckLine>
    )
  } else if (check.status === "failed") {
    line = (
      <CheckLine icon={ICON_FAILED} tone="error">
        <span>
          {/* Punt van de foutzin weg: we zetten er zelf een achter. */}
          Browsercontrole mislukt: {check.error?.trim().replace(/\.+$/, "") || "onbekende fout"}.{" "}
          {check.total > 0
            ? `${formatCount(Math.max(0, check.done - check.failed_pages))} van ${pagesLabel(check.total)} wel gelukt.`
            : "Er is geen pagina geladen."}
        </span>
        {action("Opnieuw proberen")}
      </CheckLine>
    )
  } else {
    // skipped
    line = (
      <CheckLine icon={ICON_IDLE}>
        <span className="text-muted-foreground">Browsercontrole staat uit</span>
      </CheckLine>
    )
  }

  return (
    <span className="inline-flex min-w-0 flex-col gap-0.5">
      {line}
      {notice && (
        <span role="status" className="text-xs text-muted-foreground">
          {notice}
        </span>
      )}
    </span>
  )
}
