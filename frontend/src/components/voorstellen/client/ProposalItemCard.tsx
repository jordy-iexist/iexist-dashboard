// Eén onderdeel van het voorstel op de klantpagina (Figma 137:5630: vier toestanden).
// Zonder hooks: werkt op de openbare pagina (interactief), in het voorbeeld (knoppen uitgeschakeld)
// en na het versturen (alleen-lezen).

import { Check, X } from "lucide-react"

import { CHOICES, COMMENT_MAX, type ProposalChoice, type PublicProposalItem } from "@/lib/proposal-share"
import { cn } from "@/lib/utils"

import { CHOICE_LABELS, type ClientTexts } from "./texts"

/** edit = klant kiest; disabled = voorbeeld (knoppen zichtbaar, uitgeschakeld); readonly = verstuurd. */
export type ItemCardMode = "edit" | "disabled" | "readonly"

export const focusRing =
  "outline-none focus-visible:ring-[3px] focus-visible:ring-indigo-500/50 focus-visible:ring-offset-1"

const CARD_BORDER: Record<ProposalChoice, string> = {
  akkoord: "border-green-500 ring-1 ring-green-500",
  niet_akkoord: "border-red-500 ring-1 ring-red-500",
  vraag: "border-orange-400 ring-1 ring-orange-400",
}

const STATUS_PILL: Record<ProposalChoice, string> = {
  akkoord: "bg-green-50 text-green-700",
  niet_akkoord: "bg-red-50 text-red-700",
  vraag: "bg-orange-50 text-orange-700",
}

const BUTTON_SELECTED: Record<ProposalChoice, string> = {
  akkoord: "border-green-700 bg-green-700 text-white hover:bg-green-800",
  niet_akkoord: "border-red-600 bg-red-600 text-white hover:bg-red-700",
  vraag: "border-orange-700 bg-orange-700 text-white hover:bg-orange-800",
}

export function ChoiceIcon({ choice, className }: { choice: ProposalChoice; className?: string }) {
  if (choice === "akkoord") return <Check aria-hidden="true" className={cn("size-3.5", className)} />
  if (choice === "niet_akkoord") return <X aria-hidden="true" className={cn("size-3.5", className)} />
  return (
    <span aria-hidden="true" className={cn("text-[13px] leading-none font-bold", className)}>
      ?
    </span>
  )
}

/** Statuslabel rechtsboven: "Nog niet beoordeeld", "✓ Akkoord", "✕ Niet akkoord" of "? Vraag". */
export function ChoicePill({ choice, className }: { choice: ProposalChoice | null; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold whitespace-nowrap",
        choice ? STATUS_PILL[choice] : "bg-slate-100 text-slate-600",
        className
      )}
    >
      {choice && <ChoiceIcon choice={choice} className="size-3" />}
      {choice ? CHOICE_LABELS[choice] : "Nog niet beoordeeld"}
    </span>
  )
}

function Comparison({ label, text, tone }: { label: string; text: string; tone: "now" | "proposal" }) {
  if (!text.trim()) return null
  return (
    <div
      className={cn(
        "flex flex-col gap-0.5 rounded-md px-3 py-2.5 @md:flex-row @md:gap-4",
        tone === "now" ? "bg-red-50" : "bg-green-50"
      )}
    >
      <dt
        className={cn(
          "shrink-0 text-xs font-semibold @md:w-16 @md:pt-px",
          tone === "now" ? "text-red-700" : "text-green-700"
        )}
      >
        {label}
      </dt>
      <dd className="min-w-0 text-[13px] leading-relaxed break-words whitespace-pre-line text-slate-800">{text}</dd>
    </div>
  )
}

type Props = {
  item: PublicProposalItem
  /** Volgnummer in het hele voorstel (1-based) en het totaal. */
  number: number
  total: number
  choice: ProposalChoice | null
  /** Waarde in het opmerkingenveld (concept); in alleen-lezen de opgeslagen opmerking. */
  comment: string
  texts: ClientTexts
  mode: ItemCardMode
  error?: string | null
  /** Vraag zonder opmerking na een poging tot versturen. */
  commentMissing?: boolean
  onChoose?: (choice: ProposalChoice) => void
  onCommentChange?: (value: string) => void
  onCommentBlur?: () => void
}

export function ProposalItemCard({
  item,
  number,
  total,
  choice,
  comment,
  texts,
  mode,
  error,
  commentMissing = false,
  onChoose,
  onCommentChange,
  onCommentBlur,
}: Props) {
  const titleId = `onderdeel-${item.id}-titel`
  const questionId = `onderdeel-${item.id}-vraag`
  const commentId = `onderdeel-${item.id}-opmerking`
  const commentHintId = `onderdeel-${item.id}-opmerking-hint`
  const showComparison = item.current_text.trim() !== "" || item.proposed_text.trim() !== ""
  const needsComment = choice === "niet_akkoord" || choice === "vraag"

  return (
    <article
      id={`onderdeel-${item.id}`}
      aria-labelledby={titleId}
      className={cn(
        "@container scroll-mt-24 rounded-xl border bg-white px-4 py-4 shadow-xs sm:px-5 print:break-inside-avoid print:shadow-none",
        choice ? CARD_BORDER[choice] : "border-slate-200"
      )}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-700">
          {item.category_label}
        </span>
        <span className="text-[11px] text-slate-500">
          Onderdeel {number} van {total}
        </span>
        <ChoicePill choice={choice} className="ml-auto" />
      </div>

      <h3 id={titleId} className="mt-2.5 text-base leading-snug font-semibold text-slate-900 @md:text-[17px]">
        {item.title}
      </h3>
      {item.description.trim() && (
        <p className="mt-1.5 text-[13px] leading-relaxed whitespace-pre-line text-slate-600">{item.description}</p>
      )}

      {showComparison && (
        <dl className="mt-3 space-y-1.5">
          <Comparison label="Nu" text={item.current_text} tone="now" />
          <Comparison label="Voorstel" text={item.proposed_text} tone="proposal" />
        </dl>
      )}

      {item.impact.trim() && (
        <p className="mt-2.5 text-xs leading-relaxed whitespace-pre-line text-slate-500">{item.impact}</p>
      )}

      {mode === "readonly" ? (
        <div className="mt-4 border-t border-slate-100 pt-3.5">
          <p className="text-[13px] text-slate-700">
            <span className="font-semibold text-slate-900">Gekozen: </span>
            {choice ? CHOICE_LABELS[choice] : "geen keuze"}
          </p>
          {comment.trim() && (
            <p className="mt-1.5 text-[13px] leading-relaxed whitespace-pre-line text-slate-700">
              <span className="font-semibold text-slate-900">Opmerking: </span>
              {comment}
            </p>
          )}
        </div>
      ) : (
        <div className="mt-4 border-t border-slate-100 pt-3.5">
          <div className="flex flex-col gap-2.5 @xl:flex-row @xl:items-center @xl:justify-between">
            <p id={questionId} className="text-sm font-semibold text-slate-900">
              Mogen we dit doorvoeren?
            </p>
            <div
              role="group"
              aria-labelledby={`${questionId} ${titleId}`}
              className="flex flex-col gap-2 @xl:flex-row"
            >
              {CHOICES.map((option) => {
                const selected = choice === option
                return (
                  <button
                    key={option}
                    type="button"
                    aria-pressed={selected}
                    disabled={mode === "disabled"}
                    onClick={() => onChoose?.(option)}
                    className={cn(
                      "inline-flex h-10 items-center justify-center gap-1.5 rounded-lg border px-3.5 text-[13px] font-semibold transition-colors @xl:h-9",
                      "disabled:cursor-not-allowed disabled:opacity-60",
                      focusRing,
                      selected
                        ? BUTTON_SELECTED[option]
                        : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
                    )}
                  >
                    <ChoiceIcon choice={option} />
                    {CHOICE_LABELS[option]}
                  </button>
                )
              })}
            </div>
          </div>

          {choice === "akkoord" && <p className="mt-2.5 text-xs text-green-700">{texts.afterChoice.akkoord}</p>}

          {needsComment && mode === "edit" && (
            <div className="mt-3">
              <label htmlFor={commentId} className="text-xs font-semibold text-slate-900">
                {choice === "vraag" ? texts.questionLabel : "Waarom niet? (optioneel)"}
              </label>
              <textarea
                id={commentId}
                value={comment}
                maxLength={COMMENT_MAX}
                rows={3}
                required={choice === "vraag"}
                aria-required={choice === "vraag"}
                aria-invalid={commentMissing || undefined}
                aria-describedby={commentMissing ? commentHintId : undefined}
                placeholder={texts.commentPlaceholder}
                onChange={(event) => onCommentChange?.(event.target.value)}
                onBlur={() => onCommentBlur?.()}
                className={cn(
                  "mt-1.5 block w-full resize-y rounded-lg border bg-white px-3 py-2 text-[13px] leading-relaxed text-slate-900 placeholder:text-slate-400",
                  focusRing,
                  commentMissing ? "border-red-500" : "border-slate-300"
                )}
              />
              {commentMissing && (
                <p id={commentHintId} className="mt-1 text-xs text-red-700">
                  {texts.questionLabel} Dit veld is verplicht bij een vraag.
                </p>
              )}
            </div>
          )}

          {needsComment && mode !== "edit" && comment.trim() && (
            <p className="mt-3 text-[13px] leading-relaxed whitespace-pre-line text-slate-700">
              <span className="font-semibold text-slate-900">Opmerking: </span>
              {comment}
            </p>
          )}

          {error && (
            <p role="alert" className="mt-2.5 text-xs font-medium text-red-700">
              {error}
            </p>
          )}
        </div>
      )}
    </article>
  )
}
