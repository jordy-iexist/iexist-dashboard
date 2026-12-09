"use client"

import { useEffect, useState } from "react"
import { CircleCheck, RotateCcw } from "lucide-react"

import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { StepCard } from "@/components/klanten/zoekwoorden/overzicht/StepCard"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { usePolling } from "@/hooks/use-polling"
import { STEP_INFO, fetchKeywordSteps, hasRunningStep, type StepsResponse } from "@/lib/keyword-steps"

/** Verversen zolang er een stap bezig is (alleen lezen; dit start nooit iets). */
const POLL_INTERVAL_MS = 5000

function errorMessage(err: unknown) {
  return err instanceof Error && err.message ? err.message : "Er ging iets mis."
}

/** Volgt de vorm van de kaarten terwijl de stand voor het eerst wordt opgehaald. */
function StepsSkeleton() {
  return (
    <div className="space-y-3" aria-busy="true" aria-label="Stappen laden">
      {Array.from({ length: 7 }, (_, index) => (
        <div key={index} className="flex gap-3.5 rounded-xl border bg-card px-5 py-4">
          <Skeleton className="size-8 shrink-0 rounded-full" />
          <div className="min-w-0 flex-1 space-y-2">
            <Skeleton className="h-4 w-56 max-w-full" />
            <Skeleton className="h-3.5 w-[28rem] max-w-full" />
            <Skeleton className="h-4 w-24" />
          </div>
        </div>
      ))}
    </div>
  )
}

/**
 * Zoekwoorden › overzicht van één klant: de schermen onder Zoekwoorden als kaarten, in de volgorde
 * waarin je ze doorloopt, elk met de stand. De eerstvolgende stap is gemarkeerd. De kaarten linken
 * alleen naar het scherm; ophalen of starten gebeurt daar.
 */
export function ZoekwoordenOverzicht({ customerId, customerName }: { customerId: string; customerName: string }) {
  const [data, setData] = useState<StepsResponse | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let ignore = false
    fetchKeywordSteps(customerId)
      .then((next) => {
        if (ignore) return
        setData(next)
        setLoadError(null)
      })
      .catch((err: unknown) => {
        if (!ignore) setLoadError(errorMessage(err))
      })
    return () => {
      ignore = true
    }
  }, [customerId, attempt])

  const { failing } = usePolling(
    async () => {
      setData(await fetchKeywordSteps(customerId))
    },
    data !== null && hasRunningStep(data),
    POLL_INTERVAL_MS
  )

  // Onbekende sleutels (een nieuwere backend) slaan we over; de rest volgt de volgorde van de backend.
  const known = data?.steps.filter((step) => step.key in STEP_INFO) ?? []
  const numbered = known.filter((step) => !STEP_INFO[step.key].unnumbered)
  const loose = known.filter((step) => STEP_INFO[step.key].unnumbered)

  return (
    <div className="space-y-6">
      <header className="min-w-0 max-w-3xl space-y-1">
        <p className="text-[13px] text-muted-foreground">
          Zoekwoorden <span aria-hidden="true">/</span> {customerName}
        </p>
        <h1 className="text-2xl font-bold tracking-tight break-words sm:text-[28px]">Zoekwoorden</h1>
        <p className="text-[13px] text-muted-foreground">
          Loop de schermen in deze volgorde door: elke stap bouwt voort op de uitkomst van de vorige. De kaarten tonen
          de stand en openen het scherm; ophalen of starten doe je op het scherm zelf.
        </p>
      </header>

      {loadError && !data ? (
        <Notice
          tone="red"
          action={
            <Button size="sm" variant="outline" onClick={() => setAttempt((value) => value + 1)}>
              <RotateCcw aria-hidden="true" />
              Opnieuw proberen
            </Button>
          }
        >
          De stappen konden niet worden opgehaald: {loadError}
        </Notice>
      ) : !data ? (
        <StepsSkeleton />
      ) : known.length === 0 ? (
        <p className="rounded-xl border border-dashed bg-card px-6 py-10 text-center text-sm text-muted-foreground">
          Er zijn nog geen stappen om te tonen.
        </p>
      ) : (
        <>
          {(failing || data.next === null) && (
            <div className="space-y-2">
              {failing && (
                <Notice tone="amber">
                  De stand wordt niet meer bijgewerkt. Controleer je verbinding; we blijven het proberen.
                </Notice>
              )}
              {data.next === null && (
                <Notice
                  tone="neutral"
                  icon={<CircleCheck className="size-4 shrink-0 text-green-600" aria-hidden="true" />}
                >
                  Alle stappen zijn gedaan. Werk een scherm bij als de gegevens verouderd raken; Zoekwoorddetail kun je
                  altijd gebruiken.
                </Notice>
              )}
            </div>
          )}

          {numbered.length > 0 && (
            <ol className="space-y-3" aria-label="Stappen in volgorde">
              {numbered.map((step, index) => (
                <li key={step.key}>
                  <StepCard step={step} number={index + 1} isNext={step.key === data.next} customerId={customerId} />
                </li>
              ))}
            </ol>
          )}

          {loose.length > 0 && (
            <section aria-labelledby="los-van-de-volgorde" className="space-y-3">
              <h2 id="los-van-de-volgorde" className="text-sm font-semibold text-muted-foreground">
                Los van de volgorde
              </h2>
              {loose.map((step) => (
                <StepCard
                  key={step.key}
                  step={step}
                  number={null}
                  isNext={step.key === data.next}
                  customerId={customerId}
                />
              ))}
            </section>
          )}
        </>
      )}
    </div>
  )
}
