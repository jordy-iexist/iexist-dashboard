// Zijkolom van de klantpagina (Figma 112:760): "Jouw keuzes", "Wat gebeurt er daarna?" en het
// contactblok. Zonder hooks: de openbare pagina geeft naam en versturen mee, het voorbeeld laat ze weg.

import { ArrowRight, Loader2, Mail, Phone } from "lucide-react"

import { NAME_MAX, type ChoiceCounts, type ProposalChoice } from "@/lib/proposal-share"
import { cn } from "@/lib/utils"

import { CHOICE_LABELS, CONTACT, progressText, type ClientTexts } from "./texts"
import { CHOICE_TONE, PENDING_FILL, focusRing, kop, primaryButtonClass } from "./theme"

const DOT: Record<ProposalChoice | "pending", string> = {
  akkoord: CHOICE_TONE.akkoord.fill,
  niet_akkoord: CHOICE_TONE.niet_akkoord.fill,
  vraag: CHOICE_TONE.vraag.fill,
  pending: PENDING_FILL,
}

/** Label + wit pijlbolletje (of spinner) in de gele hoofdknop. */
export function SubmitButtonContent({ label, busy }: { label: string; busy: boolean }) {
  return (
    <>
      <span>{label}</span>
      <span aria-hidden="true" className="flex size-7 shrink-0 items-center justify-center rounded-full bg-white">
        {busy ? (
          <Loader2 className="size-4 animate-spin text-(--klant-navy)" />
        ) : (
          <ArrowRight className="size-4 text-(--klant-navy)" strokeWidth={2.5} />
        )}
      </span>
    </>
  )
}

function CountRow({ tone, label, value }: { tone: ProposalChoice | "pending"; label: string; value: number }) {
  return (
    <li className="flex items-center gap-2.5 text-[15px] leading-[22px] text-(--klant-navy)">
      <span aria-hidden="true" className={cn("size-2 rounded-full", DOT[tone])} />
      <span>{label}</span>
      <span className="ml-auto font-bold tabular-nums">{value}</span>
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
    <section
      aria-labelledby={titleId}
      className={cn("rounded-[15px] border border-(--klant-lijn) bg-white p-6", className)}
    >
      <h2 id={titleId} className={cn(kop, "text-lg leading-[26px] text-(--klant-navy)")}>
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
            className="mt-4 h-2 overflow-hidden rounded-full bg-(--klant-lijn)"
          >
            <div className="h-full rounded-full bg-(--klant-geel) transition-[width]" style={{ width: `${percent}%` }} />
          </div>
          <p className="mt-2 text-[13px] leading-[18px] text-(--klant-zacht)">{progressText(counts)}</p>

          <ul className="mt-4 space-y-1.5">
            <CountRow tone="akkoord" label={CHOICE_LABELS.akkoord} value={counts.akkoord} />
            <CountRow tone="niet_akkoord" label={CHOICE_LABELS.niet_akkoord} value={counts.niet_akkoord} />
            <CountRow tone="vraag" label={CHOICE_LABELS.vraag} value={counts.vraag} />
            <CountRow tone="pending" label="Nog open" value={counts.pending} />
          </ul>
        </>
      )}

      {onNameChange && (
        <div className={cn(showCounts ? "mt-5 border-t border-(--klant-lijn) pt-5" : "mt-4")}>
          <label htmlFor={nameId} className="text-[13px] leading-[18px] font-bold text-(--klant-navy)">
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
              "mt-2 block h-12 w-full rounded-[10px] border border-(--klant-rand) bg-white px-4 text-[15px] text-(--klant-navy) placeholder:text-(--klant-stil)",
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
        className={cn(primaryButtonClass, "mt-4 w-full justify-between")}
      >
        <SubmitButtonContent label={submitting ? "Bezig met versturen…" : "Keuzes versturen"} busy={submitting} />
      </button>

      {missing.length > 0 && (
        <ul id={missingId} className="mt-3 space-y-1 text-[13px] leading-[18px] text-(--klant-zacht)">
          {missing.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}

      {error && (
        <p role="alert" className="mt-3 text-[13px] leading-[18px] font-bold text-[#DC2626]">
          {error}
        </p>
      )}

      <p className="mt-4 text-xs leading-[18px] text-(--klant-stil)">{texts.autoSaved}</p>
    </section>
  )
}

/** "Wat gebeurt er daarna?": per soort keuze wat het bureau doet (navy blok). */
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
    <section
      aria-labelledby={titleId}
      className={cn(
        "rounded-[15px] bg-(--klant-navy) p-6 text-white print:border print:border-(--klant-lijn) print:bg-white print:text-(--klant-navy)",
        className
      )}
    >
      <h2 id={titleId} className={cn(kop, "text-lg leading-[26px]")}>
        Wat gebeurt er daarna?
      </h2>
      <dl className="mt-3 space-y-3">
        {(["akkoord", "niet_akkoord", "vraag"] as const).map((choice) => (
          <div key={choice}>
            <dt
              className={cn(
                kop,
                "text-xs leading-4 tracking-[1.5px] text-(--klant-geel) uppercase print:text-(--klant-navy)"
              )}
            >
              {CHOICE_LABELS[choice]}
            </dt>
            <dd className="mt-1 text-[15px] leading-[22px] text-white/75 print:text-(--klant-zacht)">
              {texts.afterChoice[choice]}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  )
}

/** Telefoon en e-mail van het bureau, elk met een icoon in een geel rondje. */
export function ContactLines({ className }: { className?: string }) {
  const line = cn(
    "inline-flex items-center gap-3 rounded-full text-[15px] leading-[22px] font-bold text-(--klant-navy) hover:underline",
    focusRing
  )
  const icon = "flex size-8 shrink-0 items-center justify-center rounded-full bg-(--klant-geel) text-(--klant-navy)"
  return (
    <ul className={cn("flex flex-col gap-3", className)}>
      <li>
        <a href={CONTACT.phoneHref} className={line}>
          <span aria-hidden="true" className={icon}>
            <Phone className="size-4" strokeWidth={2.25} />
          </span>
          {CONTACT.phoneLabel}
        </a>
      </li>
      <li>
        <a href={CONTACT.emailHref} className={line}>
          <span aria-hidden="true" className={icon}>
            <Mail className="size-4" strokeWidth={2.25} />
          </span>
          {CONTACT.emailLabel}
        </a>
      </li>
    </ul>
  )
}

/** Contactblok "Vragen over dit voorstel?" in de zijkolom. */
export function ContactCard({
  texts,
  preparedBy,
  idPrefix,
  className,
}: {
  texts: ClientTexts
  preparedBy: string | null
  idPrefix: string
  className?: string
}) {
  const titleId = `${idPrefix}-contact`
  return (
    <section
      aria-labelledby={titleId}
      className={cn("rounded-[15px] border border-(--klant-lijn) bg-white p-6", className)}
    >
      <h2 id={titleId} className={cn(kop, "text-lg leading-[26px] text-(--klant-navy)")}>
        Vragen over dit voorstel?
      </h2>
      <p className="mt-2 text-sm leading-[21px] text-(--klant-zacht)">{texts.contactText(preparedBy ?? "")}</p>
      <ContactLines className="mt-4" />
    </section>
  )
}
