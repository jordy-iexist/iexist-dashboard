"use client"

import { useEffect, useRef, useState } from "react"
import { usePathname, useRouter } from "next/navigation"
import { CircleCheck, RotateCcw } from "lucide-react"

import { Breadcrumb } from "@/components/klanten/profiel/ProfielPagina"
import { NextStepCard } from "@/components/klanten/werkwijze/NextStepCard"
import { PhaseList } from "@/components/klanten/werkwijze/PhaseList"
import { ZoWerktHet } from "@/components/klanten/werkwijze/ZoWerktHet"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { usePolling } from "@/hooks/use-polling"
import { customerHref } from "@/lib/active-customer"
import {
  fetchWerkwijze,
  hasRunningStep,
  isPhaseKey,
  knownPhases,
  resolveNext,
  type PhaseKey,
  type WorkflowOverview,
} from "@/lib/werkwijze"

/** Verversen zolang er een stap bezig is (alleen lezen; dit start nooit iets). */
const POLL_INTERVAL_MS = 5000

function errorMessage(err: unknown) {
  return err instanceof Error && err.message ? err.message : "Er ging iets mis."
}

/** De fase uit het anker van het adres (bijv. `#onderzoek` vanaf het oude Zoekwoorden-adres). */
function phaseFromHash(): PhaseKey | null {
  const hash = window.location.hash.slice(1)
  return isPhaseKey(hash) ? hash : null
}

/** Volgt de vorm van de pagina terwijl de stand voor het eerst wordt opgehaald: één kaart en 6 faseregels. */
function WerkwijzeSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Werkwijze laden">
      <div className="space-y-2 rounded-xl border bg-card px-6 py-5">
        <Skeleton className="h-3.5 w-64 max-w-full" />
        <Skeleton className="h-5 w-52 max-w-full" />
        <Skeleton className="h-3.5 w-full max-w-lg" />
      </div>
      <div className="divide-y rounded-xl border bg-card">
        {Array.from({ length: 6 }, (_, index) => (
          <div key={index} className="flex items-center gap-3 px-5 py-3.5">
            <Skeleton className="size-4 shrink-0 rounded-full" />
            <Skeleton className="h-4 w-40 max-w-full" />
            <Skeleton className="ml-auto h-3.5 w-20" />
          </div>
        ))}
      </div>
    </div>
  )
}

/**
 * Werkwijze van één klant: de 6 fases met de stand van elke stap en bovenaan de volgende stap.
 * De fases staan als inklapbare regels in één lijst; de huidige fase staat open.
 * De pagina linkt alleen naar de schermen; ophalen of starten gebeurt daar.
 */
export function WerkwijzeView({
  customerId,
  customerName,
  isNew,
}: {
  customerId: string
  customerName: string
  /** Net aangemaakte klant (`?nieuw=1`): toon "Zo werkt het". */
  isNew: boolean
}) {
  const router = useRouter()
  const pathname = usePathname()
  const [data, setData] = useState<WorkflowOverview | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  // Fase uit het anker van het adres bij het laden; die staat open, net als de huidige fase.
  const [hashPhase, setHashPhase] = useState<PhaseKey | null>(null)
  const [introHidden, setIntroHidden] = useState(false)
  const scrolledToHash = useRef(false)

  useEffect(() => {
    let ignore = false
    fetchWerkwijze(customerId)
      .then((next) => {
        if (ignore) return
        setData(next)
        setLoadError(null)
        // Een anker naar een ingeklapte fase klapt die fase open.
        setHashPhase(phaseFromHash())
      })
      .catch((err: unknown) => {
        if (!ignore) setLoadError(errorMessage(err))
      })
    return () => {
      ignore = true
    }
  }, [customerId, attempt])

  // De fases staan er pas na het ophalen: spring dan alsnog naar het anker uit het adres.
  useEffect(() => {
    if (!data || scrolledToHash.current) return
    scrolledToHash.current = true
    const target = phaseFromHash()
    if (target) document.getElementById(target)?.scrollIntoView({ block: "start" })
  }, [data])

  const { failing } = usePolling(
    async () => {
      setData(await fetchWerkwijze(customerId))
    },
    data !== null && hasRunningStep(data),
    POLL_INTERVAL_MS
  )

  const hideIntro = () => {
    setIntroHidden(true)
    router.replace(pathname, { scroll: false })
  }

  const phases = data ? knownPhases(data) : []
  const next = data ? resolveNext(data) : null
  const currentPhase = phases.find((phase) => phase.state === "current") ?? null
  const detailStep = phases.find((phase) => phase.key === "onderzoek")?.steps.find((step) => step.key === "detail") ?? null

  return (
    <div className="space-y-6">
      <header className="min-w-0 space-y-2">
        <Breadcrumb
          items={[
            { label: "Klanten", href: "/dashboard/klanten" },
            { label: customerName, href: customerHref("home", customerId) },
            { label: "Werkwijze" },
          ]}
        />
        <h1 className="text-2xl font-bold tracking-tight break-words sm:text-[28px]">Werkwijze</h1>
        <p className="text-[13px] text-muted-foreground">
          {isNew
            ? "Nieuwe klant, net aangemaakt. Hieronder staat de route die je voor elke klant volgt."
            : `De vaste route voor ${customerName}, van inrichten tot rapporteren. Elke stap toont de stand; bovenaan staat wat nu aan de beurt is.`}
        </p>
      </header>

      {isNew && !introHidden && <ZoWerktHet current={currentPhase?.key ?? null} onHide={hideIntro} />}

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
          De werkwijze kon niet worden opgehaald: {loadError}
        </Notice>
      ) : !data ? (
        <WerkwijzeSkeleton />
      ) : phases.length === 0 ? (
        <p className="rounded-xl border border-dashed bg-card px-6 py-10 text-center text-sm text-muted-foreground">
          Er zijn nog geen fases om te tonen.
        </p>
      ) : (
        <>
          {failing && (
            <Notice tone="amber">
              De stand wordt niet meer bijgewerkt. Controleer je verbinding; we blijven het proberen.
            </Notice>
          )}

          {next ? (
            <NextStepCard next={next} customerId={customerId} />
          ) : (
            <Notice
              tone="neutral"
              icon={<CircleCheck className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />}
            >
              Er staat geen stap open in fase 1 t/m 5. Uitvoeren en meten lopen door; elk kwartaal begint de
              nulmeting opnieuw.
            </Notice>
          )}

          <PhaseList
            phases={phases}
            customerId={customerId}
            nextStep={next?.step.key ?? null}
            hashPhase={hashPhase}
            detailStep={detailStep}
          />
        </>
      )}
    </div>
  )
}
