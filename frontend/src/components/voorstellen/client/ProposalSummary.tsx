// Samenvatting "Jouw keuzes" en het blok "Wat gebeurt er daarna?" (Figma 137:5631, rechterkolom).
// Zonder hooks: de openbare pagina geeft naam en versturen mee, het voorbeeld laat ze weg.

import { Loader2 } from "lucide-react"

import { NAME_MAX, type ChoiceCounts, type ProposalChoice } from "@/lib/proposal-share"
import { cn } from "@/lib/utils"

import { focusRing } from "./ProposalItemCard"
import { CHOICE_LABELS, progressText, type ClientTexts } from "./texts"

const DOT: Record<ProposalChoice | "pending", string> = {
  akkoord: "bg-green-500",
  niet_akkoord: "bg-red-500",
  vraag: "bg-orange-400",
  pending: "bg-slate-300",
}

export const submitButtonClass = cn(
  "inline-flex h-10 w-full items-center justify-center gap-2 rounded-lg bg-indigo-600 px-4 text-sm font-semibold text-white transition-colors hover:bg-indigo-700",
  "disabled:cursor-not-allowed disabled:bg-indigo-300",
  focusRing
)

function CountRow({ tone, label, value }: { tone: ProposalChoice | "pending"; label: string; value: number }) {
  return (
    <li className="flex items-center gap-2 text-[13px] text-slate-700">
      <span aria-hidden="true" className={cn("size-2 rounded-full", DOT[tone])} />
      <span>{label}</span>
      <span className="ml-auto font-semibold tabular-nums text-slate-900">{value}</span>
    </li>
  )
}

type SummaryProps = {
  counts: ChoiceCounts
  texts: ClientTexts
  /** Id-voorvoegsel: de samenvatting staat op desktop en mobiel elk één keer in de pagina. */
  idPrefix: string
  /** Zonder `onNameChange` geen naamveld (voorbeeld). */
  name?: string
  onNameChange?: (value: string) => void
  /** Zonder `onSubmit` is de knop uitgeschakeld (voorbeeld). */
  onSubmit?: () => void
  ready?: boolean
  submitting?: boolean
  /** Wat er nog ontbreekt voordat versturen kan. */
  missing?: string[]
  error?: string | null
  /** Toon voortgang en tellers (op mobiel staan die al in de vaste balk). */
  showCounts?: boolean
  className?: string
}

export function ProposalSummary({
  counts,
  texts,
  idPrefix,
  name,
  onNameChange,
  onSubmit,
  ready = false,
  submitting = false,
  missing = [],
  error,
  showCounts = true,
  className,
}: SummaryProps) {
  const done = counts.total - counts.pending
  const percent = counts.total > 0 ? Math.round((done / counts.total) * 100) : 0
  const nameId = `${idPrefix}-naam`
  const missingId = `${idPrefix}-ontbreekt`
  const titleId = `${idPrefix}-titel`

  return (
    <section aria-labelledby={titleId} className={cn("rounded-xl border border-slate-200 bg-white p-4", className)}>
      <h2 id={titleId} className="text-sm font-semibold text-slate-900">
        {texts.yourChoices}
      </h2>

      {showCounts && (
        <>
          <div
            role="progressbar"
            aria-valuemin={0}
            aria-valuemax={counts.total}
            aria-valuenow={done}
            aria-valuetext={progressText(counts)}
            aria-labelledby={titleId}
            className="mt-3 h-1.5 overflow-hidden rounded-full bg-slate-100"
          >
            <div className="h-full rounded-full bg-indigo-600 transition-[width]" style={{ width: `${percent}%` }} />
          </div>
          <p className="mt-1.5 text-xs text-slate-500">{progressText(counts)}</p>

          <ul className="mt-3 space-y-1.5">
            <CountRow tone="akkoord" label={CHOICE_LABELS.akkoord} value={counts.akkoord} />
            <CountRow tone="niet_akkoord" label={CHOICE_LABELS.niet_akkoord} value={counts.niet_akkoord} />
            <CountRow tone="vraag" label={CHOICE_LABELS.vraag} value={counts.vraag} />
            <CountRow tone="pending" label="Nog open" value={counts.pending} />
          </ul>
        </>
      )}

      {onNameChange && (
        <div className={cn(showCounts && "mt-4")}>
          <label htmlFor={nameId} className="text-xs font-semibold text-slate-900">
            {texts.yourName}
          </label>
          <input
            id={nameId}
            type="text"
            autoComplete="name"
            value={name ?? ""}
            maxLength={NAME_MAX}
            required
            aria-required="true"
            placeholder={texts.namePlaceholder}
            onChange={(event) => onNameChange(event.target.value)}
            className={cn(
              "mt-1.5 block h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900 placeholder:text-slate-400",
              focusRing
            )}
          />
        </div>
      )}

      <button
        type="button"
        disabled={!onSubmit || !ready || submitting}
        aria-describedby={missing.length > 0 ? missingId : undefined}
        onClick={() => onSubmit?.()}
        className={cn(submitButtonClass, "mt-3")}
      >
        {submitting && <Loader2 aria-hidden="true" className="size-4 animate-spin" />}
        {submitting ? "Bezig met versturen…" : "Keuzes versturen"}
      </button>

      {missing.length > 0 && (
        <ul id={missingId} className="mt-2 space-y-0.5 text-xs text-slate-600">
          {missing.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}

      {error && (
        <p role="alert" className="mt-2 text-xs font-medium text-red-700">
          {error}
        </p>
      )}

      <p className="mt-3 text-xs leading-relaxed text-slate-500">{texts.autoSaved}</p>
    </section>
  )
}

/** "Wat gebeurt er daarna?": per soort keuze wat het bureau doet. */
export function NextSteps({
  texts,
  idPrefix,
  className,
}: {
  texts: ClientTexts
  idPrefix: string
  className?: string
}) {
  const titleId = `${idPrefix}-daarna`
  return (
    <section aria-labelledby={titleId} className={cn("rounded-xl bg-indigo-50 p-4", className)}>
      <h2 id={titleId} className="text-sm font-semibold text-indigo-900">
        Wat gebeurt er daarna?
      </h2>
      <dl className="mt-2 space-y-1.5 text-xs leading-relaxed text-slate-700">
        {(["akkoord", "niet_akkoord", "vraag"] as const).map((choice) => (
          <div key={choice}>
            <dt className="inline font-semibold text-slate-900">{CHOICE_LABELS[choice]}: </dt>
            <dd className="inline">{texts.afterChoice[choice]}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}
