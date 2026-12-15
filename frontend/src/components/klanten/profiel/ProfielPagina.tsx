"use client"

// Gedeelde opbouw van de pagina's Klantprofiel (bewerken) en Klant toevoegen (aanmaken):
// formulierstate met open kaarten, de kop, de melding en de kaarten in twee kolommen.

import Link from "next/link"
import { useEffect, useState } from "react"
import { Loader2, Sparkles } from "lucide-react"

import { Button } from "@/components/ui/button"
import type { ProfileSuggestionResponse } from "@/lib/customer-types"

import { BedrijfCard, BewijsCard, DienstenCard, UspsCard } from "./BedrijfKaarten"
import {
  cleanServices,
  mergeSuggestion,
  splitLines,
  suggestionMessage,
  type CardId,
  type ProfielForm,
  type UpdateField,
} from "./profiel-form"
import { RegelsCard, ToneCard } from "./SchrijfKaarten"
import { TrajectCard } from "./TrajectKaart"

// --- State ------------------------------------------------------------------------------------

/** Eén formulierstate voor de hele pagina, plus welke kaarten in bewerkstand staan. */
export function useProfielForm(initialForm: () => ProfielForm, initialOpen: CardId[] = []) {
  const [form, setForm] = useState<ProfielForm>(initialForm)
  const [openCards, setOpenCards] = useState<ReadonlySet<CardId>>(() => new Set(initialOpen))

  const update: UpdateField = (key, value) => {
    setForm((current) => ({ ...current, [key]: value }))
  }

  const toggleCard = (card: CardId) => {
    setOpenCards((current) => {
      const next = new Set(current)
      if (next.has(card)) next.delete(card)
      else next.add(card)
      return next
    })
  }

  return { form, setForm, update, openCards, setOpenCards, toggleCard }
}

/**
 * Standaardwaarschuwing van de browser bij sluiten of herladen zolang `active` waar is.
 * Navigatie binnen het dashboard wordt bewust niet onderschept.
 */
export function useBeforeUnloadWarning(active: boolean) {
  useEffect(() => {
    if (!active) return
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ""
    }
    window.addEventListener("beforeunload", warn)
    return () => window.removeEventListener("beforeunload", warn)
  }, [active])
}

// --- Meldingen --------------------------------------------------------------------------------

/**
 * "success" verdwijnt op het klantprofiel na een paar seconden; "info" blijft staan (zoals de
 * melding na het aanvullen vanuit de website), net als "error".
 */
export type Feedback = { type: "success" | "info" | "error"; message: string } | null

export type ErrorResponse = { error?: string }

export function getErrorMessage(payload: ErrorResponse | null, fallback: string): string {
  return payload?.error?.trim() ? payload.error : fallback
}

const FEEDBACK_STYLES: Record<NonNullable<Feedback>["type"], string> = {
  success: "bg-green-50 text-green-700 dark:bg-green-900/30 dark:text-green-300",
  info: "bg-muted/50 text-foreground",
  error: "bg-red-50 text-red-700 dark:bg-red-900/30 dark:text-red-300",
}

export function FeedbackMessage({ feedback }: { feedback: Feedback }) {
  if (!feedback) return null
  return (
    <div
      role={feedback.type === "error" ? "alert" : "status"}
      className={`rounded-xl px-4 py-3 text-sm ${FEEDBACK_STYLES[feedback.type]}`}
    >
      {feedback.message}
    </div>
  )
}

// --- Aanvullen vanuit website -----------------------------------------------------------------

/** Datum van vandaag als dd-mm-jjjj, voor de bron van de prijzen. */
function todayText() {
  const now = new Date()
  const pad = (value: number) => String(value).padStart(2, "0")
  return `${pad(now.getDate())}-${pad(now.getMonth() + 1)}-${now.getFullYear()}`
}

function isSuggestionResponse(payload: unknown): payload is ProfileSuggestionResponse {
  return !!payload && typeof payload === "object" && "profile" in payload
}

/**
 * "Aanvullen vanuit website (AI)": laat de backend de website lezen en voegt het voorstel
 * samen met het formulier (alleen aanvullen). Opent de gewijzigde kaarten en zet de melding;
 * opslaan blijft aan de gebruiker. `saveLabel` is de tekst van de opslaanknop, voor de melding.
 */
export function useAiFill({
  form,
  setForm,
  setOpenCards,
  setFeedback,
  saveLabel,
}: {
  form: ProfielForm
  setForm: (form: ProfielForm) => void
  setOpenCards: React.Dispatch<React.SetStateAction<ReadonlySet<CardId>>>
  setFeedback: (feedback: Feedback) => void
  saveLabel: string
}) {
  const [filling, setFilling] = useState(false)

  const fill = async () => {
    const baseUrl = form.baseUrl.trim()
    if (!baseUrl || filling) return

    setFeedback(null)
    setFilling(true)
    try {
      const response = await fetch("/api/customers/profile-suggestion", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          base_url: baseUrl,
          existing: {
            services: cleanServices(form.services).map((service) => service.name),
            usps: splitLines(form.usps),
            cases: splitLines(form.cases),
          },
        }),
      })
      const payload = (await response.json().catch(() => null)) as unknown
      if (!response.ok) {
        throw new Error(
          getErrorMessage(payload as ErrorResponse | null, "Kon het profiel niet aanvullen vanuit de website.")
        )
      }
      if (!isSuggestionResponse(payload)) {
        throw new Error("Onverwacht antwoord van de server; het profiel is niet aangevuld.")
      }

      // Tijdens het laden staan de kaarten uit, dus `form` is nog dezelfde als bij de klik.
      const merged = mergeSuggestion(form, payload.profile, todayText())
      const pages = Array.isArray(payload.pages) ? payload.pages.length : 0
      const note = typeof payload.note === "string" ? payload.note : null
      if (merged.changedCards.length > 0) {
        setForm(merged.form)
        setOpenCards((current) => new Set([...current, ...merged.changedCards]))
      }
      setFeedback({ type: "info", message: suggestionMessage(merged.counts, pages, note, saveLabel) })
    } catch (error) {
      // Een netwerkfout geeft fetch als TypeError met een Engelse browsertekst.
      setFeedback({
        type: "error",
        message:
          error instanceof Error && !(error instanceof TypeError)
            ? error.message
            : "Kon de server niet bereiken; het profiel is niet aangevuld.",
      })
    } finally {
      setFilling(false)
    }
  }

  return { filling, fill }
}

// --- Kop --------------------------------------------------------------------------------------

export type Crumb = { label: string; href?: string }

/** Kruimelpad; het laatste item is de huidige pagina. */
export function Breadcrumb({ items }: { items: Crumb[] }) {
  const linkClass = "underline-offset-2 hover:text-foreground hover:underline"
  return (
    <nav aria-label="Kruimelpad">
      <ol className="flex flex-wrap items-center gap-1.5 text-[13px] text-muted-foreground">
        {items.map((item, index) => {
          const last = index === items.length - 1
          return (
            <li key={`${index}-${item.label}`} className="flex min-w-0 items-center gap-1.5">
              {index > 0 && <span aria-hidden="true">/</span>}
              {last || !item.href ? (
                <span aria-current={last ? "page" : undefined} className={last ? "text-foreground" : undefined}>
                  {item.label}
                </span>
              ) : (
                <Link href={item.href} className={`break-words ${linkClass}`}>
                  {item.label}
                </Link>
              )}
            </li>
          )
        })}
      </ol>
    </nav>
  )
}

/** Kop van de pagina: kruimelpad, titel en ondertitel links, knoppen rechts. */
export function ProfielHeader({
  crumbs,
  title,
  subtitle,
  actions,
}: {
  crumbs: Crumb[]
  title: React.ReactNode
  subtitle: React.ReactNode
  actions: React.ReactNode
}) {
  return (
    <header className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
      <div className="min-w-0 space-y-2">
        <Breadcrumb items={crumbs} />
        <h1 className="text-2xl font-bold tracking-tight break-words sm:text-[28px]">{title}</h1>
        <p className="text-[13px] text-muted-foreground">{subtitle}</p>
      </div>
      <div className="flex flex-wrap items-center gap-2">{actions}</div>
    </header>
  )
}

/** "Aanvullen vanuit website (AI)"; tijdens het lezen van de website een spinner. */
export function AiFillButton({
  onClick,
  loading,
  disabled,
  title,
}: {
  onClick: () => void
  loading: boolean
  disabled: boolean
  title?: string
}) {
  return (
    <Button variant="outline" onClick={onClick} disabled={disabled || loading} title={title}>
      {loading ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Sparkles aria-hidden="true" />}
      {loading ? "Website lezen…" : "Aanvullen vanuit website (AI)"}
    </Button>
  )
}

/** Aanduiding naast de opslaanknop. */
export function UnsavedNotice() {
  return <span className="text-[13px] text-amber-700 dark:text-amber-400">Niet-opgeslagen wijzigingen</span>
}

// --- Kaarten ----------------------------------------------------------------------------------

/** Alle profielkaarten: twee kolommen zoals het ontwerp, daaronder "Traject & afspraken". */
export function ProfielKaarten({
  form,
  update,
  openCards,
  toggleCard,
  disabled,
  categoryName,
  automation,
  connections,
}: {
  form: ProfielForm
  update: UpdateField
  openCards: ReadonlySet<CardId>
  toggleCard: (card: CardId) => void
  disabled: boolean
  /** Naam van de gekozen categorie voor de leesweergave; null = geen categorie. */
  categoryName: string | null
  /** Kaart "Automatische scans" boven Koppelingen; alleen bij een bestaande klant. */
  automation?: React.ReactNode
  /** Kaart "Koppelingen voor deze klant" onderaan de rechterkolom. */
  connections: React.ReactNode
}) {
  const cardProps = (card: CardId) => ({
    form,
    update,
    editing: openCards.has(card),
    onToggle: () => toggleCard(card),
    disabled,
  })

  return (
    <>
      <div className="grid items-start gap-6 xl:grid-cols-2">
        <div className="flex min-w-0 flex-col gap-6">
          <BedrijfCard {...cardProps("bedrijf")} />
          <DienstenCard {...cardProps("diensten")} />
          <UspsCard {...cardProps("usps")} />
          <BewijsCard {...cardProps("bewijs")} />
        </div>
        <div className="flex min-w-0 flex-col gap-6">
          <ToneCard {...cardProps("tone")} />
          <RegelsCard {...cardProps("regels")} />
          {automation}
          {connections}
        </div>
      </div>

      <TrajectCard {...cardProps("traject")} categoryName={categoryName} />
    </>
  )
}
