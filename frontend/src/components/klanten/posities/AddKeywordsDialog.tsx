"use client"

import { ArrowRight, Check, ChevronDown, Copy, Loader2 } from "lucide-react"
import { useEffect, useState } from "react"

import { SoftPill, plural } from "@/components/klanten/posities/parts"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  DEVICE_LABELS,
  LOCATIONS,
  TRACKER_NAMES,
  addKeywords,
  previewAddKeywords,
  type AddKeywordsBody,
  type AddKeywordsPreview,
  type AddKeywordsResult,
  type Device,
  type SkipReason,
  type Tracker,
  type TrackedKeywordsResponse,
} from "@/lib/positions"
import { cn } from "@/lib/utils"

export type AddKeywordsPrefill = {
  keywords: string[]
  /** Voorstellen waar de zoekwoorden vandaan komen (krijgen status "added"). */
  suggestions: { id: string; keyword: string }[]
  tracker?: Tracker
}

const PREVIEW_DELAY_MS = 400

const SKIP_LABELS: Record<SkipReason, string> = {
  already_tracked: "wordt al gevolgd · overgeslagen",
  duplicate: "dubbel · overgeslagen",
  empty: "leeg · overgeslagen",
}

function normalize(value: string) {
  return value.trim().toLowerCase().replace(/\s+/g, " ")
}

function splitLines(text: string) {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
}

function errorMessage(err: unknown) {
  return err instanceof Error && err.message ? err.message : "Er ging iets mis."
}

const eur = new Intl.NumberFormat("nl-NL", { style: "currency", currency: "EUR", minimumFractionDigits: 2, maximumFractionDigits: 2 })

/** Keuzelijst in veldopmaak (Locatie, Apparaat). */
function SelectField<V extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value: V
  options: { value: V; label: string }[]
  onChange: (value: V) => void
}) {
  return (
    <label className="block min-w-0 flex-1 space-y-1.5">
      <span className="text-[13px] font-semibold">{label}</span>
      <span className="relative flex h-10 items-center rounded-lg border bg-card px-3 text-sm focus-within:ring-[3px] focus-within:ring-ring/50">
        <span className="truncate">{options.find((o) => o.value === value)?.label}</span>
        <ChevronDown className="ml-auto size-4 text-muted-foreground" aria-hidden="true" />
        <select
          aria-label={label}
          value={value}
          onChange={(e) => onChange(e.target.value as V)}
          className="absolute inset-0 size-full cursor-pointer opacity-0"
        >
          {options.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      </span>
    </label>
  )
}

function TrackerOption({
  tracker,
  checked,
  disabled,
  badge,
  onSelect,
  children,
  extra,
}: {
  tracker: Tracker
  checked: boolean
  disabled?: boolean
  badge?: React.ReactNode
  onSelect: () => void
  children: React.ReactNode
  /** Onder de uitleg, binnen de kaart (het akkoordvinkje bij ProRankTracker). */
  extra?: React.ReactNode
}) {
  return (
    <div
      className={cn(
        "rounded-xl border px-4 py-3 transition-colors",
        checked && "border-[#6172f3] bg-[#f5f6ff] dark:border-indigo-400 dark:bg-indigo-900/20",
        disabled && "bg-[#f9fafb] dark:bg-muted/40"
      )}
    >
      <label className={cn("flex items-start gap-3", disabled ? "cursor-not-allowed" : "cursor-pointer")}>
        <input
          type="radio"
          name="volgen-via"
          value={tracker}
          checked={checked}
          disabled={disabled}
          onChange={onSelect}
          className="mt-1 size-4 accent-foreground"
        />
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-2">
            <span className={cn("text-sm font-semibold", disabled && "text-muted-foreground")}>
              {TRACKER_NAMES[tracker]}
            </span>
            {badge}
          </span>
          <span className="mt-0.5 block text-[13px] text-muted-foreground">{children}</span>
        </span>
      </label>
      {extra && <div className="mt-2 space-y-2 pl-7">{extra}</div>}
    </div>
  )
}

function SummaryRow({ label, children }: { label: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 text-[13px]">
      <span className="text-muted-foreground">{label}</span>
      <span className="text-right tabular-nums">{children}</span>
    </div>
  )
}

function Change({ from, to }: { from: React.ReactNode; to: React.ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      {from}
      <ArrowRight className="size-3.5 text-muted-foreground" aria-label="wordt" />
      {to}
    </span>
  )
}

/**
 * Venster Zoekwoorden toevoegen (Figma P5). Tekstvak met één zoekwoord per regel, locatie en apparaat,
 * en de keuze Volgen via ProRankTracker (alleen met akkoordvinkje: kost termen uit het pakket),
 * DataForSEO of Ahrefs. "Wat er gebeurt" komt uit de preview van de backend en wordt bij elke
 * wijziging opnieuw opgevraagd.
 */
export function AddKeywordsDialog({
  open,
  onOpenChange,
  customerId,
  domain,
  prefill,
  list,
  onAdded,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  customerId: string
  domain: string
  prefill: AddKeywordsPrefill
  list: TrackedKeywordsResponse | null
  onAdded: (result: AddKeywordsResult) => void
}) {
  const quota = list?.prt_quota ?? null
  const prtUnavailable = quota !== null && !quota.available
  const initialFull = quota?.available === true && quota.free != null && quota.free < Math.max(1, prefill.keywords.length)

  const [text, setText] = useState(() => prefill.keywords.join("\n"))
  const [location, setLocation] = useState<string>(LOCATIONS[0])
  const [device, setDevice] = useState<Device>("desktop")
  const [tracker, setTracker] = useState<Tracker>(
    () => prefill.tracker ?? (initialFull || prtUnavailable ? "dataforseo" : "prt")
  )
  const [agreedFor, setAgreedFor] = useState<number | null>(null)
  const [preview, setPreview] = useState<{ key: string; data: AddKeywordsPreview } | null>(null)
  const [previewError, setPreviewError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)

  const lines = splitLines(text)
  const fromSuggestions = prefill.suggestions.filter((s) => lines.some((line) => normalize(line) === normalize(s.keyword)))
  const suggestionKeys = new Set(prefill.suggestions.map((s) => normalize(s.keyword)))
  const manualCount = lines.filter((line) => !suggestionKeys.has(normalize(line))).length

  const body: AddKeywordsBody = {
    keywords: lines,
    location,
    device,
    tracker,
    suggestion_ids: fromSuggestions.map((s) => s.id),
  }
  const bodyKey = JSON.stringify(body)

  useEffect(() => {
    if (!open) return
    const parsed = JSON.parse(bodyKey) as AddKeywordsBody
    if (parsed.keywords.length === 0) return
    const controller = new AbortController()
    const timer = setTimeout(() => {
      previewAddKeywords(customerId, parsed, controller.signal)
        .then((data) => {
          setPreview({ key: bodyKey, data })
          setPreviewError(null)
        })
        .catch((err: unknown) => {
          if (controller.signal.aborted) return
          setPreviewError(errorMessage(err))
        })
    }, PREVIEW_DELAY_MS)
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [open, customerId, bodyKey])

  const current = preview?.key === bodyKey ? preview.data : null
  const shown = lines.length > 0 ? (current ?? preview?.data ?? null) : null
  const newCount = current?.new.length ?? 0
  // Eén term per nieuw zoekwoord; het akkoord geldt precies voor dit aantal (approve_prt_terms = len(new)).
  const needed = newCount
  const prtSupported = current?.prt_add_supported ?? list?.prt_add_supported ?? false

  const free = current?.prt_free_before ?? quota?.free ?? null
  const total = quota?.total ?? null
  const prtFull = !prtUnavailable && free != null && (free === 0 || free < needed)
  const agreed = agreedFor !== null && agreedFor === needed && needed > 0

  // Pakket vol terwijl PRT gekozen is: DataForSEO voorselecteren.
  if (tracker === "prt" && (prtFull || prtUnavailable)) setTracker("dataforseo")

  const canSubmit =
    !submitting && current !== null && newCount > 0 && (tracker !== "prt" || (agreed && !prtFull))

  async function submit() {
    if (!current) return
    setSubmitting(true)
    setSubmitError(null)
    try {
      const result = await addKeywords(customerId, {
        ...body,
        approve_prt_terms: tracker === "prt" && agreed ? current.new.length : 0,
      })
      onAdded(result)
    } catch (err) {
      setSubmitError(errorMessage(err))
    } finally {
      setSubmitting(false)
    }
  }

  async function copyNew() {
    const words = current?.new ?? lines
    try {
      await navigator.clipboard.writeText(words.join("\n"))
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      setCopied(false)
    }
  }

  const prtCount = list?.by_tracker.prt ?? 0
  const quotaLine =
    free != null && total != null
      ? `nog ${free.toLocaleString("nl-NL")} van ${total.toLocaleString("nl-NL")} termen vrij`
      : free != null
        ? `nog ${free.toLocaleString("nl-NL")} termen vrij`
        : "het aantal vrije termen is onbekend"
  const eurMonth = shown?.estimate.dataforseo_eur_month
  const units = shown?.estimate.ahrefs_units_per_check
  const skippedAlready = shown?.skipped.filter((s) => s.reason === "already_tracked") ?? []

  const origin = [
    fromSuggestions.length > 0 ? `${fromSuggestions.length} uit Voorstellen` : null,
    manualCount > 0 ? `${manualCount} met de hand` : null,
  ]
    .filter(Boolean)
    .join(", ")
  const subtitle = origin ? `${domain} · ${origin}` : domain

  return (
    <Dialog open={open} onOpenChange={(next) => !submitting && onOpenChange(next)}>
      <DialogContent className="max-h-[92vh] gap-0 overflow-y-auto p-0 sm:max-w-[640px]">
        <DialogHeader className="border-b px-6 py-5">
          <DialogTitle className="text-xl">Zoekwoorden toevoegen</DialogTitle>
          <DialogDescription className="text-[13px]">{subtitle}</DialogDescription>
        </DialogHeader>

        <div className="space-y-4 border-b px-6 py-5">
          <label className="block space-y-1.5">
            <span className="text-[13px] font-semibold">Zoekwoorden (één per regel)</span>
            <textarea
              value={text}
              onChange={(e) => setText(e.target.value)}
              rows={Math.min(10, Math.max(5, lines.length + 1))}
              placeholder={"seo bureau amsterdam\nseo uitbesteden"}
              className="w-full resize-y rounded-lg border bg-card px-3 py-2 text-sm leading-6 outline-none placeholder:text-muted-foreground focus-visible:ring-[3px] focus-visible:ring-ring/50"
            />
          </label>
          {shown && shown.skipped.length > 0 && (
            <ul className="flex flex-wrap gap-1.5" aria-label="Overgeslagen">
              {shown.skipped
                .filter((s) => s.reason !== "empty")
                .map((s) => (
                  <li key={`${s.keyword}-${s.reason}`} className="flex items-center gap-1.5 text-[13px] text-muted-foreground">
                    {s.keyword}
                    <SoftPill tone="amber">{SKIP_LABELS[s.reason]}</SoftPill>
                  </li>
                ))}
            </ul>
          )}
          <div className="flex flex-col gap-3 sm:flex-row">
            <SelectField
              label="Locatie"
              value={location}
              options={LOCATIONS.map((l) => ({ value: l, label: l }))}
              onChange={setLocation}
            />
            <SelectField
              label="Apparaat"
              value={device}
              options={(Object.keys(DEVICE_LABELS) as Device[]).map((d) => ({ value: d, label: DEVICE_LABELS[d] }))}
              onChange={setDevice}
            />
          </div>
        </div>

        <fieldset className="space-y-3 border-b px-6 py-5">
          <legend className="sr-only">Volgen via</legend>
          <p className="text-[13px] font-semibold" aria-hidden="true">
            Volgen via
          </p>

          <TrackerOption
            tracker="prt"
            checked={tracker === "prt"}
            disabled={prtFull || prtUnavailable}
            onSelect={() => setTracker("prt")}
            extra={
              tracker === "prt" && !prtFull && !prtUnavailable ? (
                <>
              <label
                className={cn(
                  "flex items-center gap-2.5 rounded-lg border bg-card px-3 py-2 text-[13px] font-medium",
                  needed === 0 ? "cursor-not-allowed opacity-60" : "cursor-pointer"
                )}
              >
                <input
                  type="checkbox"
                  checked={agreed}
                  disabled={needed === 0}
                  onChange={(e) => setAgreedFor(e.target.checked ? needed : null)}
                  className="size-4 accent-foreground"
                />
                Ik geef akkoord om {plural(needed, "term", "termen")} in ProRankTracker te gebruiken
              </label>
              {prtSupported && (
                <p className="text-[13px] text-muted-foreground">
                  Na akkoord zet het dashboard de zoekwoorden direct in ProRankTracker, met dezelfde zoekmachine,
                  locatie en taal als de andere zoekwoorden van deze site.
                </p>
              )}
              {!prtSupported && (
                <div className="space-y-2 rounded-lg bg-[#fffaeb] px-3 py-2 text-[13px] text-[#93370d] dark:bg-amber-900/20 dark:text-amber-200">
                  <p>
                    Het dashboard kan nog geen zoekwoorden in ProRankTracker zetten. Ze komen &quot;in afwachting&quot;
                    te staan: zet ze zelf in ProRankTracker. Zodra ze daar opduiken, worden ze vanzelf actief.
                  </p>
                  <Button size="sm" variant="outline" onClick={() => void copyNew()} disabled={lines.length === 0}>
                    {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
                    {copied ? "Gekopieerd" : `Kopieer ${plural(current?.new.length ?? lines.length, "zoekwoord", "zoekwoorden")}`}
                  </Button>
                </div>
              )}
                </>
              ) : null
            }
            badge={
              prtUnavailable ? (
                <SoftPill>niet gekoppeld</SoftPill>
              ) : prtFull ? (
                <SoftPill tone="amber">
                  pakket vol · {quotaLine.replace("nog ", "").replace(" termen", "")}
                </SoftPill>
              ) : (
                <SoftPill tone="indigo">aanbevolen</SoftPill>
              )
            }
          >
            {prtUnavailable
              ? "ProRankTracker is niet gekoppeld; kies DataForSEO of Ahrefs."
              : prtFull
                ? "Er zijn geen termen meer vrij. Kies DataForSEO (wekelijks) of Ahrefs, of maak eerst ruimte in ProRankTracker. DataForSEO is al geselecteerd."
                : `Dagelijks gemeten, net als de andere ${prtCount.toLocaleString("nl-NL")} zoekwoorden. Kost 1 term per zoekwoord: ${quotaLine}.`}
          </TrackerOption>

          <TrackerOption tracker="dataforseo" checked={tracker === "dataforseo"} onSelect={() => setTracker("dataforseo")}>
            Wekelijks gecontroleerd, los van het PRT-pakket.
            {eurMonth != null && ` Geschat ${eur.format(eurMonth)} per maand voor ${plural(newCount || lines.length, "zoekwoord", "zoekwoorden")}.`}
          </TrackerOption>

          <TrackerOption tracker="ahrefs" checked={tracker === "ahrefs"} onSelect={() => setTracker("ahrefs")}>
            Eens per maand uit de Ahrefs-index; alleen voor zoekwoorden waarop de site al in de top 100 staat.
            {units != null && ` Geschat ${units.toLocaleString("nl-NL")} units per controle.`}
          </TrackerOption>
        </fieldset>

        <div className="space-y-1.5 border-b bg-[#f9fafb] px-6 py-4 dark:bg-muted/40" aria-live="polite">
          <p className="text-[13px] font-semibold">Wat er gebeurt</p>
          {lines.length === 0 ? (
            <p className="text-[13px] text-muted-foreground">Vul eerst een of meer zoekwoorden in.</p>
          ) : previewError && !current ? (
            <p className="text-[13px] text-red-700 dark:text-red-300">Kon niet berekenen wat er gebeurt: {previewError}</p>
          ) : !shown ? (
            <p className="flex items-center gap-2 text-[13px] text-muted-foreground">
              <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
              Berekenen…
            </p>
          ) : (
            <div className={cn("space-y-1", !current && "opacity-60")}>
              <SummaryRow label="Gevolgde zoekwoorden">
                <Change from={shown.tracked_before} to={shown.tracked_after} />
              </SummaryRow>
              <SummaryRow label={`Nieuw in ${TRACKER_NAMES[shown.tracker]}`}>{shown.new.length}</SummaryRow>
              {shown.tracker === "prt" && shown.prt_free_before != null && shown.prt_free_after != null && (
                <SummaryRow label="Termen vrij in ProRankTracker">
                  <Change from={shown.prt_free_before} to={shown.prt_free_after} />
                </SummaryRow>
              )}
              <SummaryRow label="Overgeslagen">
                {shown.skipped.length}
                {skippedAlready.length > 0 &&
                  ` (${skippedAlready.map((s) => s.keyword).join(", ")} ${skippedAlready.length === 1 ? "wordt" : "worden"} al gevolgd)`}
              </SummaryRow>
              <SummaryRow label="Eerste positie">{shown.first_check}</SummaryRow>
            </div>
          )}
        </div>

        {submitError && (
          <div className="px-6 pt-4">
            <Notice tone="red">{submitError}</Notice>
          </div>
        )}

        <div className="flex flex-col-reverse gap-2 px-6 py-4 sm:flex-row sm:justify-end">
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={submitting}>
            Annuleren
          </Button>
          <Button onClick={() => void submit()} disabled={!canSubmit} className="font-semibold">
            {submitting && <Loader2 className="animate-spin" aria-hidden="true" />}
            {newCount > 0 ? `${plural(newCount, "zoekwoord", "zoekwoorden")} toevoegen` : "Zoekwoorden toevoegen"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  )
}
