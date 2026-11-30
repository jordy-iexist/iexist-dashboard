"use client"

import { useId, useState } from "react"
import { CircleAlert, Loader2, RotateCcw } from "lucide-react"

import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import {
  DEFAULT_WEIGHTS,
  WEIGHT_LABELS,
  saveWeights,
  weightsTotal,
  type KeywordOpportunitiesOverview,
  type ScoreWeights,
} from "@/lib/keyword-opportunities"
import { cn } from "@/lib/utils"

const WEIGHT_KEYS = ["traffic", "feasibility", "value"] as const satisfies readonly (keyof ScoreWeights)[]

const WEIGHT_HINTS: Record<keyof ScoreWeights, string> = {
  traffic: "Ahrefs traffic potential",
  feasibility: "KD, DR, huidige positie en bestaande pagina",
  value: "CPC en dienst uit het klantprofiel",
}

/** Heel getal tussen 0 en 100; leeg of ongeldig telt als 0. */
function clampWeight(value: string | number) {
  const parsed = typeof value === "number" ? value : Number.parseInt(value, 10)
  if (!Number.isFinite(parsed)) return 0
  return Math.max(0, Math.min(100, Math.round(parsed)))
}

/** De velden met hun eigen staat; opnieuw gemonteerd bij elke keer openen. */
function SettingsForm({
  customerId,
  initial,
  onCancel,
  onSaved,
}: {
  customerId: string
  initial: ScoreWeights
  onCancel: () => void
  onSaved: (overview: KeywordOpportunitiesOverview) => void
}) {
  const id = useId()
  const [weights, setWeights] = useState<ScoreWeights>(initial)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const total = weightsTotal(weights)
  const valid = total === 100

  function change(key: keyof ScoreWeights, value: string | number) {
    setWeights((current) => ({ ...current, [key]: clampWeight(value) }))
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    if (!valid) return
    setBusy(true)
    setError(null)
    try {
      onSaved(await saveWeights(customerId, weights))
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : "Er ging iets mis.")
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>Score-instellingen</DialogTitle>
        <DialogDescription>
          Hoe zwaar elk deel meetelt in de score van deze klant. Samen 100%. De volgorde verandert direct; er is geen
          nieuwe berekening nodig.
        </DialogDescription>
      </DialogHeader>

      <div className="grid gap-4">
        {WEIGHT_KEYS.map((key) => (
          <div key={key} className="grid gap-1.5">
            <div className="flex items-baseline justify-between gap-3">
              <label htmlFor={`${id}-${key}`} className="text-sm font-medium">
                {WEIGHT_LABELS[key]}
              </label>
              <span className="text-xs text-muted-foreground">{WEIGHT_HINTS[key]}</span>
            </div>
            <div className="flex items-center gap-3">
              <input
                type="range"
                min={0}
                max={100}
                step={5}
                value={weights[key]}
                onChange={(event) => change(key, event.target.value)}
                disabled={busy}
                aria-label={`${WEIGHT_LABELS[key]} (schuif)`}
                className="h-2 min-w-0 flex-1 cursor-pointer accent-primary disabled:cursor-not-allowed"
              />
              <div className="flex shrink-0 items-center gap-1">
                <Input
                  id={`${id}-${key}`}
                  type="number"
                  inputMode="numeric"
                  min={0}
                  max={100}
                  step={1}
                  value={weights[key]}
                  onChange={(event) => change(key, event.target.value)}
                  disabled={busy}
                  className="w-20 text-right tabular-nums"
                />
                <span className="text-sm text-muted-foreground">%</span>
              </div>
            </div>
          </div>
        ))}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-muted px-3 py-2 text-sm">
        <span>
          Totaal:{" "}
          <span
            className={cn(
              "font-semibold tabular-nums",
              valid ? "text-green-700 dark:text-green-400" : "text-red-700 dark:text-red-400"
            )}
          >
            {total}%
          </span>
          {!valid && <span className="text-muted-foreground"> · moet 100% zijn</span>}
        </span>
        <Button type="button" variant="ghost" size="sm" onClick={() => setWeights(DEFAULT_WEIGHTS)} disabled={busy}>
          <RotateCcw aria-hidden="true" />
          Standaard (40/35/25)
        </Button>
      </div>

      {error && (
        <p
          role="alert"
          className="flex items-start gap-2 rounded-md border border-red-300 px-3 py-2 text-sm text-red-700 dark:text-red-300"
        >
          <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span className="min-w-0">{error}</span>
        </p>
      )}

      <DialogFooter>
        <Button type="button" variant="outline" onClick={onCancel} disabled={busy}>
          Annuleren
        </Button>
        <Button type="submit" disabled={busy || !valid}>
          {busy && <Loader2 className="animate-spin" aria-hidden="true" />}
          Opslaan
        </Button>
      </DialogFooter>
    </form>
  )
}

/** Venster "Score-instellingen": drie gewichten die samen 100 zijn, per klant opgeslagen. */
export function ScoreSettingsDialog({
  customerId,
  weights,
  open,
  onOpenChange,
  onSaved,
}: {
  customerId: string
  weights: ScoreWeights
  open: boolean
  onOpenChange: (open: boolean) => void
  onSaved: (overview: KeywordOpportunitiesOverview) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        {open && (
          <SettingsForm
            customerId={customerId}
            initial={weights}
            onCancel={() => onOpenChange(false)}
            onSaved={(overview) => {
              onSaved(overview)
              onOpenChange(false)
            }}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}
