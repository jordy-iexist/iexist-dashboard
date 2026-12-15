// Eén onderdeel van het voorstel op de klantpagina (Figma 109:8662 kaart, 115:1995 toestanden).
// Zonder hooks: werkt op de openbare pagina (interactief), in het voorbeeld (knoppen uitgeschakeld)
// en na het versturen (alleen-lezen).

import { Check, X } from "lucide-react"

import { CHOICES, COMMENT_MAX, type ProposalChoice, type PublicProposalItem } from "@/lib/proposal-share"
import { cn } from "@/lib/utils"

import { CHOICE_LABELS, PENDING_LABEL, STATUS_LABELS, type ClientTexts } from "./texts"
import { CHOICE_TONE, PENDING_FILL, focusRing, kop } from "./theme"

/** edit = klant kiest; disabled = voorbeeld (knoppen zichtbaar, uitgeschakeld); readonly = verstuurd. */
export type ItemCardMode = "edit" | "disabled" | "readonly"

export function ChoiceIcon({ choice, className }: { choice: ProposalChoice; className?: string }) {
  if (choice === "akkoord") return <Check aria-hidden="true" className={cn("size-4", className)} strokeWidth={3} />
  if (choice === "niet_akkoord") return <X aria-hidden="true" className={cn("size-4", className)} strokeWidth={3} />
  return (
    <span aria-hidden="true" className={cn("text-[15px] leading-none font-bold", className)}>
      ?
    </span>
  )
}

/**
 * Statuslabel: stip van 8px + tekst in de kleur van de keuze ("Nog niet beoordeeld", "Akkoord",
 * "Niet akkoord", "Vraag gesteld"). Ook gebruikt in het dashboard (ProposalResults), daarom met
 * vaste kleuren en zonder eigen lettertype.
 */
export function ChoicePill({ choice, className }: { choice: ProposalChoice | null; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 text-[13px] leading-[18px] font-bold whitespace-nowrap",
        choice ? CHOICE_TONE[choice].text : "text-[#575D6E]",
        className
      )}
    >
      <span
        aria-hidden="true"
        className={cn(
          "size-2 shrink-0 rounded-full [print-color-adjust:exact]",
          choice ? CHOICE_TONE[choice].fill : PENDING_FILL
        )}
      />
      {choice ? STATUS_LABELS[choice] : PENDING_LABEL}
    </span>
  )
}

function Comparison({ label, text, tone }: { label: string; text: string; tone: "now" | "proposal" }) {
  if (!text.trim()) return null
  return (
    <div className="flex flex-col gap-0.5 @md:flex-row @md:gap-4">
      <dt
        className={cn(
          "shrink-0 text-[13px] leading-[22px] @md:w-[72px]",
          tone === "now" ? "text-(--klant-stil)" : "font-bold text-(--klant-navy)"
        )}
      >
        {label}
      </dt>
      <dd
        className={cn(
          "min-w-0 text-[15px] leading-[22px] break-words whitespace-pre-line text-(--klant-navy)",
          tone === "proposal" && "font-bold"
        )}
      >
        {text}
      </dd>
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
  const savedComment = comment.trim()
  const commentLine = savedComment ? (
    <p className="mt-3 text-sm leading-[22px] break-words whitespace-pre-line text-(--klant-navy)">
      {texts.yourComment} &ldquo;{savedComment}&rdquo;
    </p>
  ) : null

  return (
    <article
      id={`onderdeel-${item.id}`}
      aria-labelledby={titleId}
      className="@container relative scroll-mt-24 overflow-hidden rounded-xl border border-(--klant-lijn) bg-white print:break-inside-avoid"
    >
      {choice && (
        <span
          aria-hidden="true"
          className={cn("absolute inset-y-0 left-0 w-1 [print-color-adjust:exact]", CHOICE_TONE[choice].fill)}
        />
      )}
      <div className="p-5 @xl:p-6">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <p className="text-[13px] leading-[18px]">
            <span className="font-bold text-(--klant-zacht)">{item.category_label}</span>
            <span aria-hidden="true" className="px-1.5 text-(--klant-stil)">
              ·
            </span>
            <span className="text-(--klant-stil)">
              Onderdeel {number} van {total}
            </span>
          </p>
          <ChoicePill choice={choice} className="ml-auto" />
        </div>

        <h3 id={titleId} className={cn(kop, "mt-3 text-lg leading-[26px] text-(--klant-navy)")}>
          {item.title}
        </h3>
        {item.description.trim() && (
          <p className="mt-2 text-[15px] leading-6 whitespace-pre-line text-(--klant-zacht)">{item.description}</p>
        )}

        {showComparison && (
          <dl className="mt-4 space-y-2 rounded-[10px] bg-(--klant-vlak) p-4 print:border print:border-(--klant-lijn)">
            <Comparison label="Nu" text={item.current_text} tone="now" />
            <Comparison label="Voorstel" text={item.proposed_text} tone="proposal" />
          </dl>
        )}

        {item.impact.trim() && (
          <p className="mt-3 text-[13px] leading-5 whitespace-pre-line text-(--klant-stil)">{item.impact}</p>
        )}

        {mode === "readonly" ? (
          (choice === "akkoord" || commentLine) && (
            <div className="mt-4 border-t border-(--klant-lijn) pt-1">
              {choice === "akkoord" && (
                <p className={cn("mt-3 text-sm leading-5", CHOICE_TONE.akkoord.text)}>{texts.afterChoice.akkoord}</p>
              )}
              {commentLine}
            </div>
          )
        ) : (
          <div className="mt-4 border-t border-(--klant-lijn) pt-4">
            <div className="flex flex-col gap-3 @xl:flex-row @xl:items-center @xl:justify-between">
              <p id={questionId} className="text-[15px] leading-[22px] font-bold text-(--klant-navy)">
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
                        "inline-flex h-11 items-center justify-center gap-2 rounded-full border px-4 text-sm font-bold transition-colors @xl:h-10",
                        "disabled:cursor-not-allowed",
                        !selected && "disabled:opacity-60",
                        focusRing,
                        selected
                          ? CHOICE_TONE[option].button
                          : "border-(--klant-rand) bg-white text-(--klant-navy) enabled:hover:bg-(--klant-vlak)"
                      )}
                    >
                      <ChoiceIcon choice={option} />
                      {CHOICE_LABELS[option]}
                    </button>
                  )
                })}
              </div>
            </div>

            {choice === "akkoord" && (
              <p className={cn("mt-3 text-sm leading-5", CHOICE_TONE.akkoord.text)}>{texts.afterChoice.akkoord}</p>
            )}

            {needsComment && mode === "edit" && (
              <div className="mt-4">
                <label htmlFor={commentId} className="text-[13px] leading-[18px] font-bold text-(--klant-navy)">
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
                    "mt-2 block w-full resize-y rounded-[10px] border bg-white px-4 py-3 text-[15px] leading-6 text-(--klant-navy) placeholder:text-(--klant-stil)",
                    focusRing,
                    commentMissing ? "border-[#DC2626]" : "border-(--klant-rand)"
                  )}
                />
                {commentMissing && (
                  <p id={commentHintId} className="mt-1.5 text-[13px] leading-[18px] font-bold text-[#DC2626]">
                    {texts.questionLabel} Dit veld is verplicht bij een vraag.
                  </p>
                )}
              </div>
            )}

            {needsComment && mode !== "edit" && commentLine}

            {error && (
              <p role="alert" className="mt-3 text-[13px] leading-[18px] font-bold text-[#DC2626]">
                {error}
              </p>
            )}
          </div>
        )}
      </div>
    </article>
  )
}
