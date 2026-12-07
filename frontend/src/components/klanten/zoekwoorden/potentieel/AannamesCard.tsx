"use client"

import { useId, useState } from "react"
import { Check, Loader2, Pencil, RotateCcw, X } from "lucide-react"

import { ResultCard } from "@/components/klanten/analyses/result-parts"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import {
  formatEuro,
  formatPercent,
  labels,
  parseNumberInput,
  saveAssumptions,
  toInputText,
  type AssumptionsPatch,
  type BusinessModel,
  type BusinessModelSource,
  type CtrMode,
  type KeywordPotentialOverview,
  type PotentialCurve,
} from "@/lib/keyword-potential"
import { cn } from "@/lib/utils"

type SaveFn = (patch: AssumptionsPatch) => Promise<void>

function errorMessage(err: unknown) {
  return err instanceof Error && err.message ? err.message : "Er ging iets mis."
}

const tileClass = "flex min-w-0 flex-col gap-1 rounded-lg border px-4 py-3"

function EditButton({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon-sm"
      onClick={onClick}
      aria-label={`${label} aanpassen`}
      title="Aanpassen"
      className="size-7 text-muted-foreground hover:text-foreground"
    >
      <Pencil className="size-3.5" aria-hidden="true" />
    </Button>
  )
}

function ErrorLine({ error }: { error: string | null }) {
  if (!error) return null
  return (
    <p role="alert" className="text-xs text-red-700 dark:text-red-300">
      {error}
    </p>
  )
}

/**
 * Tegel met een getal (procent of euro) en ✎ om het in de tegel aan te passen. Procenten worden
 * als fractie opgeslagen. Leeg opslaan of "Standaard" zet de aanname terug (`null`).
 */
function NumberTile({
  label,
  display,
  source,
  value,
  unit,
  min,
  max,
  custom,
  resetLabel,
  toPatch,
  onSave,
}: {
  label: string
  display: string
  source: React.ReactNode
  /** De waarde zoals in het invoerveld (procent of euro); null = leeg. */
  value: number | null
  unit: "%" | "€"
  min: number
  max: number
  custom: boolean
  resetLabel: string
  /** Van het ingevoerde getal (of null) naar de PATCH. */
  toPatch: (value: number | null) => AssumptionsPatch
  onSave: SaveFn
}) {
  const id = useId()
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  function open() {
    setText(toInputText(value, unit === "%" ? 2 : 0))
    setError(null)
    setEditing(true)
  }

  async function save(next: number | null) {
    setBusy(true)
    setError(null)
    try {
      await onSave(toPatch(next))
      setEditing(false)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  function submit(event: React.FormEvent) {
    event.preventDefault()
    const parsed = parseNumberInput(text)
    if (text.trim() && parsed == null) {
      setError("Vul een getal in.")
      return
    }
    if (parsed != null && (parsed < min || parsed > max)) {
      setError(unit === "%" ? `Tussen ${min} en ${max}%.` : `Minimaal ${formatEuro(min)}.`)
      return
    }
    void save(parsed)
  }

  return (
    <div className={tileClass}>
      {editing ? (
        <label htmlFor={`${id}-input`} className="text-[13px] text-muted-foreground">
          {label}
        </label>
      ) : (
        <p className="text-[13px] text-muted-foreground">{label}</p>
      )}
      {editing ? (
        <form onSubmit={submit} className="flex flex-col gap-1.5">
          <div className="flex items-center gap-1">
            {unit === "€" && <span className="text-sm text-muted-foreground">€</span>}
            <Input
              id={`${id}-input`}
              inputMode="decimal"
              autoFocus
              value={text}
              onChange={(event) => setText(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Escape") setEditing(false)
              }}
              disabled={busy}
              placeholder={unit === "€" ? "bijv. 6000" : undefined}
              className="h-8 w-24 text-right tabular-nums"
            />
            {unit === "%" && <span className="text-sm text-muted-foreground">%</span>}
            <Button type="submit" size="icon-sm" disabled={busy} aria-label="Opslaan" title="Opslaan" className="ml-1">
              {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Check aria-hidden="true" />}
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              disabled={busy}
              onClick={() => setEditing(false)}
              aria-label="Annuleren"
              title="Annuleren"
            >
              <X aria-hidden="true" />
            </Button>
          </div>
          {custom && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void save(null)}
              className="inline-flex w-fit cursor-pointer items-center gap-1 text-xs text-muted-foreground hover:text-foreground disabled:cursor-not-allowed"
            >
              <RotateCcw className="size-3" aria-hidden="true" />
              {resetLabel}
            </button>
          )}
          <ErrorLine error={error} />
        </form>
      ) : (
        <>
          <p className="flex items-center gap-1 text-lg leading-tight font-bold tabular-nums">
            {display}
            <EditButton label={label} onClick={open} />
          </p>
          <p className="text-xs text-muted-foreground">{source}</p>
        </>
      )}
    </div>
  )
}

/** Bron onder de CTR-curve: de Search Console-property, of waarom de standaardcurve geldt. */
function curveSource(curve: PotentialCurve) {
  if (curve.source === "own") {
    const property = curve.property_label || curve.property
    return property ? `Search Console ${property}` : "Search Console"
  }
  if (curve.message) return curve.message
  return curve.mode === "standard" ? "zelf gekozen" : "standaardcurve"
}

const CURVE_OPTIONS: { mode: CtrMode; label: string }[] = [
  { mode: "own", label: "Eigen data" },
  { mode: "standard", label: "Standaard" },
]

/** Tegel CTR-curve: ✎ toont de keuze Eigen data / Standaard; kiezen slaat direct op. */
function CurveTile({ curve, onSave }: { curve: PotentialCurve; onSave: SaveFn }) {
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState<CtrMode | null>(null)
  const [error, setError] = useState<string | null>(null)
  const own = curve.source === "own"

  async function choose(mode: CtrMode) {
    if (mode === curve.mode) {
      setEditing(false)
      return
    }
    setBusy(mode)
    setError(null)
    try {
      await onSave({ ctr_mode: mode })
      setEditing(false)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(null)
    }
  }

  const details =
    own && curve.days > 0
      ? `${curve.days} dagen, zonder merkzoektermen; ${curve.own_positions} van de 20 posities uit eigen data (minimaal ${curve.min_impressions.toLocaleString("nl-NL")} vertoningen, gemengd met de standaardcurve), de rest uit de standaardcurve.`
      : undefined

  return (
    <div className={tileClass}>
      <p className="text-[13px] text-muted-foreground">CTR-curve</p>
      {editing ? (
        <div className="flex flex-col gap-1.5">
          <div role="group" aria-label="CTR-curve kiezen" className="flex flex-wrap items-center gap-1">
            {CURVE_OPTIONS.map((option) => (
              <Button
                key={option.mode}
                type="button"
                size="sm"
                variant={curve.mode === option.mode ? "default" : "outline"}
                aria-pressed={curve.mode === option.mode}
                disabled={busy !== null}
                onClick={() => void choose(option.mode)}
                className="h-8"
              >
                {busy === option.mode && <Loader2 className="animate-spin" aria-hidden="true" />}
                {option.label}
              </Button>
            ))}
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              disabled={busy !== null}
              onClick={() => setEditing(false)}
              aria-label="Annuleren"
              title="Annuleren"
            >
              <X aria-hidden="true" />
            </Button>
          </div>
          {curve.mode === "own" && !own && (
            <p className="text-xs text-muted-foreground">Eigen data gekozen, maar nu niet beschikbaar.</p>
          )}
          <ErrorLine error={error} />
        </div>
      ) : (
        <>
          <p className="flex items-center gap-1 text-lg leading-tight font-bold">
            {own ? "Eigen data" : "Standaard"}
            <EditButton label="CTR-curve" onClick={() => setEditing(true)} />
          </p>
          <p className={cn("text-xs text-muted-foreground", details && "cursor-help")} title={details}>
            {curveSource(curve)}
          </p>
        </>
      )}
    </div>
  )
}

const MODEL_OPTIONS: BusinessModel[] = ["leads", "webshop"]

/**
 * Tegel Soort klant: ✎ toont de keuze Aanvragen / Webshop; kiezen slaat direct op. Zonder eigen
 * keuze volgt de tegel het webshop-vinkje uit het klantprofiel; "Terug naar klantprofiel" zet de
 * keuze terug (`null`).
 */
function BusinessModelTile({
  model,
  source,
  onSave,
}: {
  model: BusinessModel
  source: BusinessModelSource
  onSave: SaveFn
}) {
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState<BusinessModel | "profile" | null>(null)
  const [error, setError] = useState<string | null>(null)
  const custom = source === "custom"

  async function save(next: BusinessModel | null) {
    setBusy(next ?? "profile")
    setError(null)
    try {
      await onSave({ business_model: next })
      setEditing(false)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(null)
    }
  }

  function choose(next: BusinessModel) {
    if (next === model) {
      setEditing(false)
      return
    }
    void save(next)
  }

  return (
    <div className={tileClass}>
      <p className="text-[13px] text-muted-foreground">Soort klant</p>
      {editing ? (
        <div className="flex flex-col gap-1.5">
          <div role="group" aria-label="Soort klant kiezen" className="flex flex-wrap items-center gap-1">
            {MODEL_OPTIONS.map((option) => (
              <Button
                key={option}
                type="button"
                size="sm"
                variant={model === option ? "default" : "outline"}
                aria-pressed={model === option}
                disabled={busy !== null}
                onClick={() => choose(option)}
                className="h-8"
              >
                {busy === option && <Loader2 className="animate-spin" aria-hidden="true" />}
                {labels(option).model}
              </Button>
            ))}
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              disabled={busy !== null}
              onClick={() => setEditing(false)}
              aria-label="Annuleren"
              title="Annuleren"
            >
              <X aria-hidden="true" />
            </Button>
          </div>
          {custom && (
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => void save(null)}
              className="inline-flex w-fit cursor-pointer items-center gap-1 text-xs text-muted-foreground hover:text-foreground disabled:cursor-not-allowed"
            >
              {busy === "profile" ? (
                <Loader2 className="size-3 animate-spin" aria-hidden="true" />
              ) : (
                <RotateCcw className="size-3" aria-hidden="true" />
              )}
              Terug naar klantprofiel
            </button>
          )}
          <ErrorLine error={error} />
        </div>
      ) : (
        <>
          <p className="flex items-center gap-1 text-lg leading-tight font-bold">
            {labels(model).model}
            <EditButton label="Soort klant" onClick={() => setEditing(true)} />
          </p>
          <p className="text-xs text-muted-foreground">{custom ? "zelf ingesteld" : "uit klantprofiel"}</p>
        </>
      )}
    </div>
  )
}

const sourceText = (custom: boolean) => (custom ? "zelf ingesteld" : "standaardwaarde")

/**
 * Kaart "Aannames": soort klant, bezoek → aanvraag, aanvraag → klant, waarde nieuwe klant en de
 * CTR-curve, per klant opgeslagen. Bij een webshop heten de tegels anders (`labels`) en valt
 * aanvraag → klant weg (telt als 100%; de opgeslagen waarde blijft). Elke wijziging geeft het
 * hele overzicht terug (`onSaved`).
 */
export function AannamesCard({
  customerId,
  overview,
  onSaved,
}: {
  customerId: string
  overview: KeywordPotentialOverview
  onSaved: (overview: KeywordPotentialOverview) => void
}) {
  const { assumptions, curve } = overview
  const save: SaveFn = async (patch) => {
    onSaved(await saveAssumptions(customerId, patch))
  }
  const toFraction = (value: number | null) => (value == null ? null : value / 100)
  const toPercent = (fraction: number) => Math.round(fraction * 100 * 1000) / 1000
  const text = labels(assumptions.business_model)
  const valueSource = assumptions.client_value_eur == null ? "nog niet ingevuld" : "zelf ingesteld"

  return (
    <ResultCard
      id="potentieel-aannames"
      title="Aannames"
      description={
        curve.source === "own"
          ? "Per klant in te stellen. De CTR-curve komt uit Search Console."
          : "Per klant in te stellen. De CTR-curve is de standaardcurve."
      }
    >
      <div
        className={cn(
          "grid gap-4 sm:grid-cols-2",
          text.leadToClient ? "lg:grid-cols-3 2xl:grid-cols-5" : "xl:grid-cols-4"
        )}
      >
        <BusinessModelTile
          model={assumptions.business_model}
          source={assumptions.sources.business_model}
          onSave={save}
        />
        <NumberTile
          label={text.visitToLead}
          display={formatPercent(assumptions.visit_to_lead, 2)}
          source={sourceText(assumptions.sources.visit_to_lead === "custom")}
          value={toPercent(assumptions.visit_to_lead)}
          unit="%"
          min={0}
          max={100}
          custom={assumptions.sources.visit_to_lead === "custom"}
          resetLabel="Terug naar standaard (1,5%)"
          toPatch={(value) => ({ visit_to_lead: toFraction(value) })}
          onSave={save}
        />
        {text.leadToClient && (
          <NumberTile
            label={text.leadToClient}
            display={formatPercent(assumptions.lead_to_client, 2)}
            source={sourceText(assumptions.sources.lead_to_client === "custom")}
            value={toPercent(assumptions.lead_to_client)}
            unit="%"
            min={0}
            max={100}
            custom={assumptions.sources.lead_to_client === "custom"}
            resetLabel="Terug naar standaard (25%)"
            toPatch={(value) => ({ lead_to_client: toFraction(value) })}
            onSave={save}
          />
        )}
        <NumberTile
          label={text.value}
          display={assumptions.client_value_eur == null ? "Nog leeg" : formatEuro(assumptions.client_value_eur)}
          source={`${valueSource} · ${text.valueHint}`}
          value={assumptions.client_value_eur}
          unit="€"
          min={0}
          max={100_000_000}
          custom={assumptions.client_value_eur != null}
          resetLabel="Leegmaken"
          toPatch={(value) => ({ client_value_eur: value })}
          onSave={save}
        />
        <CurveTile curve={curve} onSave={save} />
      </div>
    </ResultCard>
  )
}
