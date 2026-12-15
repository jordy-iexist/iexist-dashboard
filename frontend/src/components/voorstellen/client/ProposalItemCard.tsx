// Eén onderdeel van het voorstel op de klantpagina (Figma 109:8662 kaart, 115:1995 toestanden).
// Zonder hooks: werkt op de openbare pagina (interactief), in het voorbeeld (knoppen uitgeschakeld)
// en na het versturen (alleen-lezen). Een onderdeel met punten (paginakaart) heeft per punt een
// eigen keuze en bovenaan de punten de knop "Alles akkoord"; de keuze voor het hele onderdeel
// valt dan weg.

import { Check, X } from "lucide-react"

import {
  CHOICES,
  COMMENT_MAX,
  hasPoints,
  pointUnitId,
  summaryChoice,
  type ProposalChoice,
  type PublicProposalItem,
  type PublicProposalPoint,
} from "@/lib/proposal-share"
import { cn } from "@/lib/utils"

import { CHOICE_LABELS, PENDING_LABEL, STATUS_LABELS, pointsProgressText, type ClientTexts } from "./texts"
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
export function ChoicePill({
  choice,
  label,
  className,
}: {
  choice: ProposalChoice | null
  /** Andere tekst dan het standaardlabel (bijv. "2 van 3 punten beoordeeld"). */
  label?: string
  className?: string
}) {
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
      {label ?? (choice ? STATUS_LABELS[choice] : PENDING_LABEL)}
    </span>
  )
}

function Comparison({ label, text, tone }: { label: string; text: string; tone: "now" | "proposal" | "approach" }) {
  if (!text.trim()) return null
  return (
    <div className="flex flex-col gap-0.5 @md:flex-row @md:gap-4">
      <dt
        className={cn(
          "shrink-0 text-[13px] leading-[22px] @md:w-[72px]",
          tone === "proposal" ? "font-bold text-(--klant-navy)" : "text-(--klant-stil)"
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

/** Id van het blok met de keuze (onderdeel, of punt `pointIndex` van het onderdeel); ook voor focus. */
export function choiceDomId(itemId: string, pointIndex: number | null): string {
  return pointIndex === null ? `onderdeel-${itemId}` : `onderdeel-${itemId}-punt-${pointIndex}`
}

type ChoiceControlProps = {
  /** Basis voor de ids (`choiceDomId`). */
  idBase: string
  /** Id van de titel van het onderdeel of punt, voor de naam van de knoppengroep. */
  titleId: string
  question: string
  choice: ProposalChoice | null
  /** Waarde in het opmerkingenveld (concept); in alleen-lezen de opgeslagen opmerking. */
  comment: string
  texts: ClientTexts
  mode: ItemCardMode
  error?: string | null
  commentMissing?: boolean
  /** Kleiner, voor een punt binnen een onderdeel. */
  compact?: boolean
  onChoose?: (choice: ProposalChoice) => void
  onCommentChange?: (value: string) => void
  onCommentBlur?: () => void
}

/** Akkoord / Niet akkoord / Vraag met de opmerking eronder (voor een onderdeel of één punt). */
function ChoiceControl({
  idBase,
  titleId,
  question,
  choice,
  comment,
  texts,
  mode,
  error,
  commentMissing = false,
  compact = false,
  onChoose,
  onCommentChange,
  onCommentBlur,
}: ChoiceControlProps) {
  const questionId = `${idBase}-vraag`
  const commentId = `${idBase}-opmerking`
  const commentHintId = `${idBase}-opmerking-hint`
  const needsComment = choice === "niet_akkoord" || choice === "vraag"
  const savedComment = comment.trim()
  const commentLine = savedComment ? (
    <p className="mt-3 text-sm leading-[22px] break-words whitespace-pre-line text-(--klant-navy)">
      {texts.yourComment} &ldquo;{savedComment}&rdquo;
    </p>
  ) : null

  if (mode === "readonly") {
    if (compact) {
      return (
        <div className="mt-3 border-t border-(--klant-lijn) pt-3">
          <ChoicePill choice={choice} />
          {commentLine}
        </div>
      )
    }
    if (choice !== "akkoord" && !commentLine) return null
    return (
      <div className="mt-4 border-t border-(--klant-lijn) pt-1">
        {choice === "akkoord" && (
          <p className={cn("mt-3 text-sm leading-5", CHOICE_TONE.akkoord.text)}>{texts.afterChoice.akkoord}</p>
        )}
        {commentLine}
      </div>
    )
  }

  return (
    <div className={cn("border-t border-(--klant-lijn)", compact ? "mt-3 pt-3" : "mt-4 pt-4")}>
      <div className="flex flex-col gap-3 @xl:flex-row @xl:items-center @xl:justify-between">
        <p
          id={questionId}
          className={cn(
            "font-bold text-(--klant-navy)",
            compact ? "text-sm leading-5" : "text-[15px] leading-[22px]"
          )}
        >
          {question}
        </p>
        <div role="group" aria-labelledby={`${questionId} ${titleId}`} className="flex flex-col gap-2 @xl:flex-row">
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
  )
}

type Props = {
  item: PublicProposalItem
  /** Volgnummer in het hele voorstel (1-based) en het totaal. */
  number: number
  total: number
  texts: ClientTexts
  mode: ItemCardMode
  /**
   * Toestand per keuze: sleutel is het onderdeel-id, of `pointUnitId(onderdeel, punt)` bij een
   * punt. Ontbreekt een sleutel, dan geldt de waarde uit het onderdeel (of punt) zelf. In
   * alleen-lezen is `comments` de opgeslagen opmerking.
   */
  choices?: Record<string, ProposalChoice | null>
  comments?: Record<string, string>
  /** Foutmelding per keuze; onder het onderdeel-id ook de fout van "Alles akkoord". */
  errors?: Record<string, string | null>
  /** Keuzes met een vraag zonder opmerking na een poging tot versturen. */
  missingComments?: ReadonlySet<string>
  onChoose?: (unitId: string, choice: ProposalChoice) => void
  /** "Alles akkoord" bij een onderdeel met punten. */
  onChooseAll?: () => void
  onCommentChange?: (unitId: string, value: string) => void
  onCommentBlur?: (unitId: string) => void
}

export function ProposalItemCard({
  item,
  number,
  total,
  texts,
  mode,
  choices,
  comments,
  errors,
  missingComments,
  onChoose,
  onChooseAll,
  onCommentChange,
  onCommentBlur,
}: Props) {
  const titleId = `onderdeel-${item.id}-titel`
  const pointsHeadingId = `onderdeel-${item.id}-punten`
  const points = hasPoints(item) ? item.points : null
  // Met punten vallen de algemene Nu en Voorstel weg (de punten vervangen ze).
  const showComparison = !points && (item.current_text.trim() !== "" || item.proposed_text.trim() !== "")

  const choiceOf = (unitId: string, fallback: ProposalChoice | null) =>
    choices && unitId in choices ? choices[unitId] : fallback
  const commentOf = (unitId: string, fallback: string | null) =>
    comments && unitId in comments ? comments[unitId] : (fallback ?? "")
  const unitProps = (unitId: string) => ({
    texts,
    mode,
    error: errors?.[unitId] ?? null,
    commentMissing: missingComments?.has(unitId) ?? false,
    onChoose: onChoose ? (choice: ProposalChoice) => onChoose(unitId, choice) : undefined,
    onCommentChange: onCommentChange ? (value: string) => onCommentChange(unitId, value) : undefined,
    onCommentBlur: onCommentBlur ? () => onCommentBlur(unitId) : undefined,
  })

  const pointChoices = points?.map((point) => choiceOf(pointUnitId(item.id, point.key), point.choice)) ?? []
  const chosenPoints = pointChoices.filter(Boolean).length
  // Bij punten: de samenvatting (zelfde regel als de backend); zolang er punten open staan de voortgang.
  const choice = points ? summaryChoice(pointChoices) : choiceOf(item.id, item.choice)
  const pillLabel =
    points && !choice && chosenPoints > 0 ? pointsProgressText(chosenPoints, points.length) : undefined

  return (
    <article
      id={choiceDomId(item.id, null)}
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
          <ChoicePill choice={choice} label={pillLabel} className="ml-auto" />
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

        {points && (
          <section aria-labelledby={pointsHeadingId} className="mt-4">
            <div className="flex flex-col gap-3 @xl:flex-row @xl:items-center @xl:justify-between">
              <div>
                <h4 id={pointsHeadingId} className="text-sm leading-5 font-bold text-(--klant-zacht)">
                  Wat we op deze pagina aanpassen ({points.length})
                </h4>
                {mode !== "readonly" && (
                  <p className="mt-1 text-[13px] leading-[18px] text-(--klant-stil)">{texts.pointsHint}</p>
                )}
              </div>
              {mode !== "readonly" && (
                <button
                  type="button"
                  disabled={mode === "disabled"}
                  onClick={() => onChooseAll?.()}
                  aria-describedby={pointsHeadingId}
                  className={cn(
                    "inline-flex h-11 shrink-0 items-center justify-center gap-2 rounded-full border-[1.5px] px-4 text-sm font-bold transition-colors @xl:h-10",
                    "border-[#15803D] bg-white text-[#15803D] enabled:hover:bg-[#15803D]/8",
                    "disabled:cursor-not-allowed disabled:opacity-60",
                    focusRing
                  )}
                >
                  <Check aria-hidden="true" className="size-4" strokeWidth={3} />
                  {texts.allAgree}
                </button>
              )}
            </div>
            {errors?.[item.id] && (
              <p role="alert" className="mt-2 text-[13px] leading-[18px] font-bold text-[#DC2626]">
                {errors[item.id]}
              </p>
            )}
            <ol className="mt-3 space-y-3">
              {points.map((point: PublicProposalPoint, index) => {
                const unitId = pointUnitId(item.id, point.key)
                const idBase = choiceDomId(item.id, index)
                const pointTitleId = `${idBase}-titel`
                return (
                  <li
                    key={point.key}
                    id={idBase}
                    className="scroll-mt-24 rounded-[10px] bg-(--klant-vlak) p-4 print:break-inside-avoid print:border print:border-(--klant-lijn)"
                  >
                    <p
                      id={pointTitleId}
                      className="text-[15px] leading-[22px] font-bold break-words text-(--klant-navy)"
                    >
                      {index + 1}. {point.label}
                    </p>
                    <dl className="mt-2 space-y-2">
                      <Comparison label="Nu" text={point.current_text} tone="now" />
                      <Comparison label="Voorstel" text={point.proposed_text} tone="proposal" />
                      <Comparison label="Aanpak" text={point.approach} tone="approach" />
                    </dl>
                    <ChoiceControl
                      {...unitProps(unitId)}
                      idBase={idBase}
                      titleId={pointTitleId}
                      question={texts.pointQuestion}
                      choice={choiceOf(unitId, point.choice)}
                      comment={commentOf(unitId, point.comment)}
                      compact
                    />
                  </li>
                )
              })}
            </ol>
          </section>
        )}

        {item.impact.trim() && (
          <p className="mt-3 text-[13px] leading-5 whitespace-pre-line text-(--klant-stil)">{item.impact}</p>
        )}

        {!points && (
          <ChoiceControl
            {...unitProps(item.id)}
            idBase={choiceDomId(item.id, null)}
            titleId={titleId}
            question="Mogen we dit doorvoeren?"
            choice={choice}
            comment={commentOf(item.id, item.comment)}
          />
        )}
      </div>
    </article>
  )
}
