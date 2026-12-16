"use client"

// Openbare klantpagina van een voorstel in iExist-stijl (Figma 112:710 desktop, 113:1062/113:1481
// mobiel, 114:1752 bevestiging, 115:1995 staten).
// De klant kiest per onderdeel, of bij een onderdeel met punten (pagina) per punt; "Alles akkoord"
// zet alle punten van zo'n onderdeel in één keer op akkoord. Elke keuze wordt meteen opgeslagen
// (optimistisch, terugzetten bij een fout), een opmerking bij het verlaten van het veld. Versturen
// kan als alles beoordeeld is, elke Vraag een opmerking heeft en de naam is ingevuld; de backend
// controleert hetzelfde.
// Bij een aanvulling (ronde 2 of later) staat bovenaan "Eerder afgesproken" (alleen-lezen) en kiest
// de klant alleen over de nieuwe onderdelen en punten; tellen en versturen gaan alleen daarover.

import { useCallback, useMemo, useRef, useState } from "react"
import { useRouter } from "next/navigation"

import {
  ProposalShareError,
  choiceUnits,
  countChoices,
  currentRoundItems,
  isExtension,
  saveProposalChoice,
  saveProposalPointChoice,
  submitProposal,
  type ChoiceUnit,
  type ProposalChoice,
  type PublicProposal,
  type SavedChoice,
} from "@/lib/proposal-share"
import { cn } from "@/lib/utils"

import { EarlierAgreed, NewForApprovalHeading } from "./EarlierAgreed"
import { BrandBand, ProposalHeader, ProposalTopBar, StepsCard } from "./ProposalHeader"
import { choiceDomId } from "./ProposalItemCard"
import { ProposalItemList } from "./ProposalItemList"
import { ProposalPrintButton } from "./ProposalPrintButton"
import { ContactCard, NextSteps, ProposalSummary, SubmitButtonContent } from "./ProposalSummary"
import { SubmittedView } from "./SubmittedView"
import { clientTexts, missingRatingsText, progressText, shortCountsText } from "./texts"
import { klantThemeClass, klantThemeStyle, primaryButtonClass } from "./theme"

type Saved = { choice: ProposalChoice | null; comment: string | null }

const MOBILE_PREFIX = "mobiel"
const DESKTOP_PREFIX = "desktop"
const SAVE_FAILED = "Opslaan is niet gelukt. Probeer het opnieuw."

function takesComment(choice: ProposalChoice | null): boolean {
  return choice === "niet_akkoord" || choice === "vraag"
}

function messageOf(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback
}

/** Wat de backend voor deze keuze bevestigde (bij een punt uit de lijst per punt). */
function confirmedValue(unit: ChoiceUnit, saved: SavedChoice): Saved {
  if (unit.pointKey === null) return { choice: saved.choice, comment: saved.comment }
  const point = saved.points?.find((entry) => entry.key === unit.pointKey)
  return { choice: point?.choice ?? null, comment: point?.comment ?? null }
}

export function ProposalClient({ token, proposal }: { token: string; proposal: PublicProposal }) {
  const router = useRouter()
  const texts = clientTexts(proposal.form_of_address)
  const extension = isExtension(proposal)
  // Alleen de huidige ronde: eerdere punten en onderdelen liggen vast.
  const items = useMemo(() => currentRoundItems(proposal.items), [proposal.items])
  // Eén keuze per onderdeel zonder punten en per punt van een onderdeel met punten.
  const units = useMemo(() => choiceUnits(items), [items])
  const unitsById = useMemo(() => new Map(units.map((unit) => [unit.id, unit])), [units])

  const [submitted, setSubmitted] = useState<PublicProposal | null>(
    proposal.state === "submitted" ? proposal : null
  )
  const [choices, setChoices] = useState<Record<string, ProposalChoice | null>>(() =>
    Object.fromEntries(units.map((unit) => [unit.id, unit.choice]))
  )
  const [drafts, setDrafts] = useState<Record<string, string>>(() =>
    Object.fromEntries(units.map((unit) => [unit.id, unit.comment ?? ""]))
  )
  const [errors, setErrors] = useState<Record<string, string | null>>({})
  const [touched, setTouched] = useState<ReadonlySet<string>>(() => new Set())
  const [attempted, setAttempted] = useState(false)
  const [name, setName] = useState("")
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState<string | null>(null)

  // Per keuze: laatst bevestigd door de backend en laatst verstuurd (of ingepland). De wachtrij is
  // per onderdeel: verzoeken voor één onderdeel (ook "Alles akkoord" en de punten) gaan op volgorde,
  // zodat een oud antwoord een nieuwe keuze niet inhaalt. `failedRef` bevat keuze-ids en, na een
  // mislukt "Alles akkoord", het onderdeel-id.
  const initial = () => Object.fromEntries(units.map((unit) => [unit.id, { choice: unit.choice, comment: unit.comment }]))
  const confirmedRef = useRef<Record<string, Saved>>(initial())
  const sentRef = useRef<Record<string, Saved>>(initial())
  const versionRef = useRef<Record<string, number>>({})
  const queueRef = useRef<Record<string, Promise<void>>>({})
  const failedRef = useRef<Set<string>>(new Set())

  const counts = useMemo(() => countChoices(units.map((unit) => choices[unit.id] ?? null)), [units, choices])
  const pendingItems = units.filter((unit) => unit.pointKey === null && !choices[unit.id]).length
  const pendingPoints = units.filter((unit) => unit.pointKey !== null && !choices[unit.id]).length
  const questionsWithoutComment = units.filter(
    (unit) => choices[unit.id] === "vraag" && !(drafts[unit.id] ?? "").trim()
  )
  const missing = [
    missingRatingsText(pendingItems, pendingPoints),
    questionsWithoutComment.length > 0 ? texts.missingQuestion(questionsWithoutComment.length) : "",
    name.trim() ? "" : texts.missingName,
  ].filter(Boolean)
  const ready = missing.length === 0
  const missingComments = new Set(
    questionsWithoutComment.filter((unit) => attempted || touched.has(unit.id)).map((unit) => unit.id)
  )

  const enqueue = useCallback((itemId: string, run: () => Promise<void>) => {
    const next = (queueRef.current[itemId] ?? Promise.resolve()).then(run)
    queueRef.current[itemId] = next
    return next
  }, [])

  /** Nieuwe versie van een keuze: verstuurd, foutmelding weg; geeft het versienummer terug. */
  const markSent = useCallback((unitId: string, value: Saved) => {
    sentRef.current[unitId] = value
    const version = (versionRef.current[unitId] ?? 0) + 1
    versionRef.current[unitId] = version
    failedRef.current.delete(unitId)
    return version
  }, [])

  /** Terug naar wat de backend laatst bevestigde, als er intussen geen nieuwere keuze is. */
  const revert = useCallback((unitId: string, version: number) => {
    if (versionRef.current[unitId] !== version) return false
    const back = confirmedRef.current[unitId] ?? { choice: null, comment: null }
    sentRef.current[unitId] = back
    setChoices((current) => ({ ...current, [unitId]: back.choice }))
    return true
  }, [])

  const save = useCallback(
    (unitId: string, value: Saved) => {
      const unit = unitsById.get(unitId)
      if (!unit) return Promise.resolve()
      const version = markSent(unitId, value)
      // Bij een punt ook een oude melding van "Alles akkoord" weg.
      setErrors((current) => ({ ...current, [unitId]: null, [unit.itemId]: null }))

      return enqueue(unit.itemId, async () => {
        try {
          const saved =
            unit.pointKey === null
              ? await saveProposalChoice(token, unit.itemId, value)
              : await saveProposalPointChoice(token, unit.itemId, unit.pointKey, value)
          confirmedRef.current[unitId] = confirmedValue(unit, saved)
          failedRef.current.delete(unit.itemId)
        } catch (error) {
          if (error instanceof ProposalShareError && error.status === 409) {
            // Al verstuurd (bijvoorbeeld in een ander venster): de pagina toont dan de bevestiging.
            router.refresh()
            return
          }
          if (!revert(unitId, version)) return
          failedRef.current.add(unitId)
          setErrors((current) => ({ ...current, [unitId]: messageOf(error, SAVE_FAILED) }))
        }
      })
    },
    [enqueue, markSent, revert, router, token, unitsById]
  )

  const choose = (unitId: string, option: ProposalChoice) => {
    const next = choices[unitId] === option ? null : option
    const comment = takesComment(next) ? (drafts[unitId] ?? "").trim() || null : null
    setChoices((current) => ({ ...current, [unitId]: next }))
    void save(unitId, { choice: next, comment })
  }

  /** "Alles akkoord": elk punt van het onderdeel op akkoord, in één verzoek. */
  const chooseAll = (itemId: string) => {
    const pointUnits = units.filter((unit) => unit.itemId === itemId && unit.pointKey !== null)
    if (pointUnits.length === 0) return
    const value: Saved = { choice: "akkoord", comment: null }
    const versions = new Map(pointUnits.map((unit) => [unit.id, markSent(unit.id, value)]))
    failedRef.current.delete(itemId)
    setChoices((current) => ({ ...current, ...Object.fromEntries(pointUnits.map((unit) => [unit.id, "akkoord"])) }))
    setErrors((current) => ({
      ...current,
      [itemId]: null,
      ...Object.fromEntries(pointUnits.map((unit) => [unit.id, null])),
    }))

    void enqueue(itemId, async () => {
      try {
        const saved = await saveProposalChoice(token, itemId, value)
        for (const unit of pointUnits) confirmedRef.current[unit.id] = confirmedValue(unit, saved)
      } catch (error) {
        if (error instanceof ProposalShareError && error.status === 409) {
          router.refresh()
          return
        }
        let reverted = false
        for (const unit of pointUnits) reverted = revert(unit.id, versions.get(unit.id) ?? 0) || reverted
        if (!reverted) return
        failedRef.current.add(itemId)
        setErrors((current) => ({ ...current, [itemId]: messageOf(error, SAVE_FAILED) }))
      }
    })
  }

  /** Opmerking opslaan als hij afwijkt van wat al verstuurd is; geeft de wachtrij terug. */
  const flushComment = (unitId: string): Promise<void> | null => {
    const choice = choices[unitId] ?? null
    if (!takesComment(choice)) return null
    const comment = (drafts[unitId] ?? "").trim() || null
    const sent = sentRef.current[unitId]
    if (sent && sent.choice === choice && sent.comment === comment) return null
    return save(unitId, { choice, comment })
  }

  const blurComment = (unitId: string) => {
    setTouched((current) => (current.has(unitId) ? current : new Set(current).add(unitId)))
    void flushComment(unitId)
  }

  /** Eerste keuze of veld dat nog ontbreekt in beeld brengen en focussen. */
  const focusFirstMissing = (prefix: string) => {
    const pending = units.find((unit) => !choices[unit.id])
    const question = questionsWithoutComment[0]
    let target: HTMLElement | null = null
    if (pending) {
      const blockId = choiceDomId(pending.itemId, pending.pointIndex)
      target = document.querySelector<HTMLElement>(`#${CSS.escape(blockId)} [aria-pressed]`)
    } else if (question) {
      target = document.getElementById(`${choiceDomId(question.itemId, question.pointIndex)}-opmerking`)
    } else {
      target = document.getElementById(`${prefix}-naam`)
    }
    target?.scrollIntoView({ behavior: "smooth", block: "center" })
    target?.focus({ preventScroll: true })
  }

  const submit = async (prefix: string) => {
    setAttempted(true)
    setSubmitError(null)
    if (!ready) {
      focusFirstMissing(prefix)
      return
    }
    setSubmitting(true)
    try {
      for (const unit of units) flushComment(unit.id)
      await Promise.all(Object.values(queueRef.current))
      if (failedRef.current.size > 0) {
        setSubmitError("Niet alles is opgeslagen. Kijk bij de onderdelen met een foutmelding.")
        return
      }
      const result = await submitProposal(token, name.trim())
      if (result?.state === "submitted") {
        setSubmitted(result)
        window.scrollTo({ top: 0 })
      } else {
        router.refresh()
      }
    } catch (error) {
      if (error instanceof ProposalShareError && error.status === 409) {
        router.refresh()
        return
      }
      setSubmitError(messageOf(error, "Versturen is niet gelukt. Probeer het opnieuw."))
    } finally {
      setSubmitting(false)
    }
  }

  const wrapperClass = cn("@container min-h-screen bg-(--klant-bg) print:bg-white", klantThemeClass)

  if (submitted) {
    return (
      <div className={wrapperClass} style={klantThemeStyle}>
        <main>
          <SubmittedView proposal={submitted} actions={<ProposalPrintButton />} />
        </main>
      </div>
    )
  }

  const summaryProps = {
    counts,
    texts,
    name,
    onNameChange: setName,
    ready,
    submitting,
    missing,
    error: submitError,
  }

  return (
    <div className={wrapperClass} style={klantThemeStyle}>
      <BrandBand innerClassName="pb-20 @2xl:pb-28 print:pb-6">
        <ProposalTopBar />
        <ProposalHeader proposal={proposal} />
      </BrandBand>

      <main className="mx-auto w-full max-w-[1248px] px-5 pb-40 sm:px-6 lg:pb-20">
        <StepsCard texts={texts} className="-mt-10 @2xl:-mt-14" />

        <div className="mt-10 grid gap-10 lg:mt-12 lg:grid-cols-[minmax(0,1fr)_300px] print:mt-6">
          <div className="min-w-0">
            {extension && (
              <>
                <EarlierAgreed items={proposal.items} texts={texts} className="mb-10" />
                <NewForApprovalHeading texts={texts} className="mb-8" />
              </>
            )}
            <ProposalItemList
              items={items}
              texts={texts}
              mode="edit"
              choices={choices}
              comments={drafts}
              errors={errors}
              missingComments={missingComments}
              onChoose={choose}
              onChooseAll={chooseAll}
              onCommentChange={(unitId, value) => setDrafts((current) => ({ ...current, [unitId]: value }))}
              onCommentBlur={blurComment}
            />

            {/* Mobiel: naamveld, versturen, uitleg en contact onderaan de lijst. */}
            <div className="mt-10 space-y-4 lg:hidden print:hidden">
              <ProposalSummary
                {...summaryProps}
                idPrefix={MOBILE_PREFIX}
                showCounts={false}
                onSubmit={() => void submit(MOBILE_PREFIX)}
              />
              <NextSteps texts={texts} idPrefix={MOBILE_PREFIX} />
              <ContactCard texts={texts} preparedBy={proposal.prepared_by} idPrefix={MOBILE_PREFIX} />
            </div>
          </div>

          <aside className="hidden lg:block print:hidden">
            <div className="sticky top-6 space-y-4">
              <ProposalSummary
                {...summaryProps}
                idPrefix={DESKTOP_PREFIX}
                onSubmit={() => void submit(DESKTOP_PREFIX)}
              />
              <NextSteps texts={texts} idPrefix={DESKTOP_PREFIX} />
              <ContactCard texts={texts} preparedBy={proposal.prepared_by} idPrefix={DESKTOP_PREFIX} />
            </div>
          </aside>
        </div>
      </main>

      {/* Mobiel: vaste balk onderaan met de voortgang en de verstuurknop. */}
      <div className="fixed inset-x-0 bottom-0 z-20 border-t border-(--klant-lijn) bg-white px-4 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] shadow-[0_-4px_16px_rgba(22,29,53,0.08)] lg:hidden print:hidden">
        <div className="mx-auto flex max-w-[1200px] items-center gap-3">
          <div className="min-w-0 flex-1">
            <p className="text-[15px] leading-[22px] font-bold text-(--klant-navy)">{progressText(counts)}</p>
            <p className="truncate text-[13px] leading-[18px] text-(--klant-zacht)">{shortCountsText(counts)}</p>
          </div>
          <button
            type="button"
            disabled={submitting}
            onClick={() => void submit(MOBILE_PREFIX)}
            className={cn(primaryButtonClass, "shrink-0 py-2.5 pr-2.5 pl-5")}
          >
            <SubmitButtonContent label="Versturen" busy={submitting} />
          </button>
        </div>
      </div>
    </div>
  )
}
