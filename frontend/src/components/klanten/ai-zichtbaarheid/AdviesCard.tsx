"use client"

import { useState } from "react"
import Link from "next/link"
import { ArrowRight, Check, ListPlus, Loader2 } from "lucide-react"

import { formatShortDate } from "@/components/klanten/analyses/result-parts"
import { Pill } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import {
  createAdviceTasks,
  type AiAdvice,
  type AiAdviceState,
  type AiVisibilityResponse,
} from "@/lib/ai-visibility"
import { cn } from "@/lib/utils"
import { workBoardHref } from "@/lib/work-queue"

function errorMessage(err: unknown) {
  return err instanceof Error && err.message ? err.message : "Er ging iets mis."
}

/**
 * Kaart "Advies (AI)" (Figma 11:1554): 3–5 concrete stappen van Claude om vaker genoemd te worden in
 * AI-antwoorden, en de knop "Maak taken (n)" die elk punt zonder kaart als kans (kolom Kans) op de
 * werkvoorraad zet. Punten die al op het bord staan krijgen een vinkje; staan ze er allemaal, dan
 * blijft alleen de link naar de werkvoorraad over. Het nieuwe antwoord gaat naar `onResponse`.
 */
export function AdviesCard({
  customerId,
  advice,
  state,
  message,
  onResponse,
}: {
  customerId: string
  advice: AiAdvice | null
  state: AiAdviceState | null
  message: string | null
  onResponse: (response: AiVisibilityResponse) => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const items = advice?.items ?? []
  const open = items.filter((item) => !item.task_id).length
  const onBoard = items.length - open
  const generatedAt = formatShortDate(advice?.generated_at)

  async function makeTasks() {
    setBusy(true)
    setError(null)
    try {
      onResponse(await createAdviceTasks(customerId))
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section
      aria-labelledby="ai-advies-title"
      className="flex min-w-0 flex-col gap-4 rounded-xl border border-[#e9d7fe] bg-[#f9f5ff] px-6 py-5 dark:border-violet-500/30 dark:bg-violet-950/20"
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <Pill className="bg-[#f4ebff] text-[#6941c6] dark:bg-violet-900/40 dark:text-violet-300">Advies (AI)</Pill>
        <h2 id="ai-advies-title" className="min-w-0 text-base font-semibold break-words">
          Zo word je vaker genoemd in AI-antwoorden
        </h2>
      </div>

      {state === "unavailable" && message && (
        <p className="text-[13px] text-amber-800 dark:text-amber-300">{message}</p>
      )}

      {items.length === 0 ? (
        state !== "unavailable" && (
          <p className="text-[13px] text-muted-foreground">
            Na de volgende meting stelt Claude hier 3 tot 5 concrete stappen voor om vaker genoemd en geciteerd te
            worden. Die zet je daarna met één klik als kansen op de werkvoorraad.
          </p>
        )
      ) : (
        <>
          <ul className="flex flex-col gap-2.5">
            {items.map((item) => (
              <li key={item.key} className="flex gap-2.5 text-[13px] leading-5">
                <span aria-hidden="true" className="shrink-0 font-semibold text-[#7f56d9] dark:text-violet-300">
                  →
                </span>
                <span className="min-w-0 flex-1 break-words">{item.text}</span>
                {item.task_id && (
                  <span
                    className="inline-flex shrink-0 items-center gap-1 self-start text-xs text-green-700 dark:text-green-400"
                    title="Staat op de werkvoorraad"
                  >
                    <Check className="size-3.5" aria-hidden="true" />
                    op het bord
                  </span>
                )}
              </li>
            ))}
          </ul>

          <div className="flex flex-wrap items-center gap-2">
            {open > 0 && (
              <Button
                onClick={() => void makeTasks()}
                disabled={busy}
                className="font-semibold"
                title="Zet de punten als kans in de kolom Kans van de werkvoorraad"
              >
                {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <ListPlus aria-hidden="true" />}
                Maak taken ({open})
              </Button>
            )}
            {onBoard > 0 && (
              <Button asChild variant="outline" className={cn(open === 0 && "font-semibold")}>
                <Link href={workBoardHref({ customerId })}>
                  Bekijk op de werkvoorraad
                  <ArrowRight aria-hidden="true" />
                </Link>
              </Button>
            )}
            {generatedAt && (
              <span className="text-xs text-muted-foreground">Opgesteld door Claude op {generatedAt}</span>
            )}
          </div>
        </>
      )}

      {error && (
        <p role="alert" className="text-[13px] text-red-700 dark:text-red-400">
          {error}
        </p>
      )}
    </section>
  )
}
