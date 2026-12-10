"use client"

import { Loader2, MonitorCheck, RotateCw } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { formatCount, type BrowserCheck } from "@/lib/launch-checklist"

/** De browsercontrole loopt nog (of wacht op een plek in de wachtrij): het scherm blijft verversen. */
export function isBrowserCheckActive(check: BrowserCheck | null | undefined): boolean {
  return check?.status === "pending" || check?.status === "running"
}

function pagesLabel(count: number): string {
  return count === 1 ? "1 pagina" : `${formatCount(count)} pagina's`
}

/**
 * Regel over de browsercontrole van een voltooide nulmeting: voortgang, uitkomst of een knop om
 * (opnieuw) te starten. `check` null = nooit gestart (oudere nulmeting).
 */
export function BrowserCheckStatus({
  check,
  busy,
  notice,
  onStart,
}: {
  check: BrowserCheck | null
  /** Het startverzoek loopt: knop uitgeschakeld. */
  busy: boolean
  /** Korte melding na het starten, bijv. "De browsercontrole loopt al." */
  notice: string | null
  onStart: () => void
}) {
  const startButton = (label: string) => (
    <Button size="sm" variant="outline" onClick={onStart} disabled={busy}>
      {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <RotateCw aria-hidden="true" />}
      {label}
    </Button>
  )

  return (
    <div className="space-y-2">
      {check === null ? (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <span className="text-muted-foreground">Voor deze nulmeting is de browsercontrole nog niet gedraaid.</span>
          {startButton("Browsercontrole starten")}
        </div>
      ) : isBrowserCheckActive(check) ? (
        <BrowserCheckProgress check={check} />
      ) : check.status === "completed" ? (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <span className="flex items-center gap-2 text-muted-foreground">
            <MonitorCheck className="size-4 shrink-0" aria-hidden="true" />
            <span>
              Browsercontrole klaar: {pagesLabel(check.total)}
              {check.failed_pages > 0 && ` · ${formatCount(check.failed_pages)} niet geladen`}
            </span>
          </span>
          <Button size="sm" variant="ghost" onClick={onStart} disabled={busy}>
            {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <RotateCw aria-hidden="true" />}
            Opnieuw draaien
          </Button>
        </div>
      ) : check.status === "failed" ? (
        <Notice tone="amber" action={startButton("Opnieuw proberen")}>
          {/* Punt van de foutzin weg: we zetten er zelf een achter. */}
          Browsercontrole mislukt: {check.error?.trim().replace(/\.+$/, "") || "onbekende fout"}.{" "}
          {check.total > 0
            ? `${formatCount(Math.max(0, check.done - check.failed_pages))} van ${pagesLabel(check.total)} wel gelukt.`
            : "Er is geen pagina geladen."}
        </Notice>
      ) : (
        // skipped
        <span className="text-muted-foreground">Browsercontrole staat uit.</span>
      )}
      {notice && (
        <p role="status" className="text-xs text-muted-foreground">
          {notice}
        </p>
      )}
    </div>
  )
}

function BrowserCheckProgress({ check }: { check: BrowserCheck }) {
  // Zolang het aantal pagina's nog niet bekend is (wachtrij), zonder waarde: een onbepaalde balk.
  const known = check.total > 0
  const done = Math.min(check.done, check.total)
  const pct = known ? Math.round((done / check.total) * 100) : 0
  return (
    <div className="space-y-1.5">
      <div className="flex items-center gap-2 font-medium">
        <Loader2 className="size-4 animate-spin text-primary" aria-hidden="true" />
        Browsercontrole:
        <span className="font-normal text-muted-foreground">
          {known ? `${formatCount(done)} van ${pagesLabel(check.total)}` : "wacht op start…"}
        </span>
      </div>
      <div
        role="progressbar"
        aria-label="Voortgang browsercontrole"
        aria-valuemin={0}
        aria-valuemax={known ? check.total : undefined}
        aria-valuenow={known ? done : undefined}
        className="h-1.5 w-full overflow-hidden rounded-full bg-muted"
      >
        <div className="h-full rounded-full bg-primary transition-all" style={{ width: `${known ? pct : 15}%` }} />
      </div>
      <p className="text-xs text-muted-foreground">
        De pagina&apos;s worden ook in een browser geladen. De actiepunten daarvan komen erbij zodra de controle klaar is.
      </p>
    </div>
  )
}
