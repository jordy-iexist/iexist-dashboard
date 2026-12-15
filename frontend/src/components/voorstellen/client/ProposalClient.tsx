"use client"

// Openbare klantpagina van een voorstel in iExist-stijl (Figma 112:710 desktop, 113:1062/113:1481
// mobiel, 114:1752 bevestiging, 115:1995 staten).
// Elke keuze wordt meteen opgeslagen (optimistisch, terugzetten bij een fout), een opmerking bij
// het verlaten van het veld. Versturen kan als alles beoordeeld is, elke Vraag een opmerking
// heeft en de naam is ingevuld; de backend controleert hetzelfde.

import { useCallback, useMemo, useRef, useState } from "react"
import { useRouter } from "next/navigation"

import {
  ProposalShareError,
  countChoices,
  saveProposalChoice,
  submitProposal,
  type ProposalChoice,
  type PublicProposal,
} from "@/lib/proposal-share"
import { cn } from "@/lib/utils"

import { BrandBand, ProposalHeader, ProposalTopBar, StepsCard } from "./ProposalHeader"
import { ProposalItemList } from "./ProposalItemList"
import { ProposalPrintButton } from "./ProposalPrintButton"
import { ContactCard, NextSteps, ProposalSummary, SubmitButtonContent } from "./ProposalSummary"
import { SubmittedView } from "./SubmittedView"
import { clientTexts, missingRatingsText, progressText, shortCountsText } from "./texts"
import { klantThemeClass, klantThemeStyle, primaryButtonClass } from "./theme"

type Saved = { choice: ProposalChoice | null; comment: string | null }

const MOBILE_PREFIX = "mobiel"
const DESKTOP_PREFIX = "desktop"

function takesComment(choice: ProposalChoice | null): boolean {
  return choice === "niet_akkoord" || choice === "vraag"
}

function messageOf(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback
}

export function ProposalClient({ token, proposal }: { token: string; proposal: PublicProposal }) {
  const router = useRouter()
  const texts = clientTexts(proposal.form_of_address)

  const [submitted, setSubmitted] = useState<PublicProposal | null>(
    proposal.state === "submitted" ? proposal : null
  )
  const [choices, setChoices] = useState<Record<string, ProposalChoice | null>>(() =>
    Object.fromEntries(proposal.items.map((item) => [item.id, item.choice]))
  )
  const [drafts, setDrafts] = useState<Record<string, string>>(() =>
    Object.fromEntries(proposal.items.map((item) => [item.id, item.comment ?? ""]))
  )
  const [errors, setErrors] = useState<Record<string, string | null>>({})
  const [touched, setTouched] = useState<ReadonlySet<string>>(() => new Set())
  const [attempted, setAttempted] = useState(false)
  const [name, setName] = useState("")
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState<string | null>(null)

  // Laatst bevestigd door de backend, laatst verstuurd (of ingepland), en de wachtrij per onderdeel:
  // verzoeken voor één onderdeel gaan op volgorde, zodat een oud antwoord een nieuwe keuze niet inhaalt.
  const initial = () =>
    Object.fromEntries(proposal.items.map((item) => [item.id, { choice: item.choice, comment: item.comment }]))
  const confirmedRef = useRef<Record<string, Saved>>(initial())
  const sentRef = useRef<Record<string, Saved>>(initial())
  const versionRef = useRef<Record<string, number>>({})
  const queueRef = useRef<Record<string, Promise<void>>>({})
  const failedRef = useRef<Set<string>>(new Set())

  const counts = useMemo(() => countChoices(proposal.items.map((item) => choices[item.id] ?? null)), [proposal.items, choices])
  const questionsWithoutComment = proposal.items.filter(
    (item) => choices[item.id] === "vraag" && !(drafts[item.id] ?? "").trim()
  )
  const missing = [
    missingRatingsText(counts.pending),
    questionsWithoutComment.length > 0 ? texts.missingQuestion(questionsWithoutComment.length) : "",
    name.trim() ? "" : texts.missingName,
  ].filter(Boolean)
  const ready = missing.length === 0
  const missingComments = new Set(
    questionsWithoutComment.filter((item) => attempted || touched.has(item.id)).map((item) => item.id)
  )

  const save = useCallback(
    (itemId: string, value: Saved) => {
      sentRef.current[itemId] = value
      const version = (versionRef.current[itemId] ?? 0) + 1
      versionRef.current[itemId] = version
      failedRef.current.delete(itemId)
      setErrors((current) => ({ ...current, [itemId]: null }))

      const run = async () => {
        try {
          const saved = await saveProposalChoice(token, itemId, value)
          confirmedRef.current[itemId] = { choice: saved.choice, comment: saved.comment }
        } catch (error) {
          if (error instanceof ProposalShareError && error.status === 409) {
            // Al verstuurd (bijvoorbeeld in een ander venster): de pagina toont dan de bevestiging.
            router.refresh()
            return
          }
          if (versionRef.current[itemId] !== version) return
          const back = confirmedRef.current[itemId] ?? { choice: null, comment: null }
          sentRef.current[itemId] = back
          failedRef.current.add(itemId)
          setChoices((current) => ({ ...current, [itemId]: back.choice }))
          setErrors((current) => ({
            ...current,
            [itemId]: messageOf(error, "Opslaan is niet gelukt. Probeer het opnieuw."),
          }))
        }
      }

      const next = (queueRef.current[itemId] ?? Promise.resolve()).then(run)
      queueRef.current[itemId] = next
      return next
    },
    [router, token]
  )

  const choose = (itemId: string, option: ProposalChoice) => {
    const next = choices[itemId] === option ? null : option
    const comment = takesComment(next) ? (drafts[itemId] ?? "").trim() || null : null
    setChoices((current) => ({ ...current, [itemId]: next }))
    void save(itemId, { choice: next, comment })
  }

  /** Opmerking opslaan als hij afwijkt van wat al verstuurd is; geeft de wachtrij terug. */
  const flushComment = (itemId: string): Promise<void> | null => {
    const choice = choices[itemId] ?? null
    if (!takesComment(choice)) return null
    const comment = (drafts[itemId] ?? "").trim() || null
    const sent = sentRef.current[itemId]
    if (sent && sent.choice === choice && sent.comment === comment) return null
    return save(itemId, { choice, comment })
  }

  const blurComment = (itemId: string) => {
    setTouched((current) => (current.has(itemId) ? current : new Set(current).add(itemId)))
    void flushComment(itemId)
  }

  /** Eerste onderdeel of veld dat nog ontbreekt in beeld brengen en focussen. */
  const focusFirstMissing = (prefix: string) => {
    const pending = proposal.items.find((item) => !choices[item.id])
    const question = questionsWithoutComment[0]
    let target: HTMLElement | null = null
    if (pending) {
      target = document.querySelector<HTMLElement>(`#onderdeel-${CSS.escape(pending.id)} [aria-pressed]`)
    } else if (question) {
      target = document.getElementById(`onderdeel-${question.id}-opmerking`)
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
      for (const item of proposal.items) flushComment(item.id)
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
            <ProposalItemList
              items={proposal.items}
              texts={texts}
              mode="edit"
              choices={choices}
              comments={drafts}
              errors={errors}
              missingComments={missingComments}
              onChoose={choose}
              onCommentChange={(itemId, value) => setDrafts((current) => ({ ...current, [itemId]: value }))}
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
