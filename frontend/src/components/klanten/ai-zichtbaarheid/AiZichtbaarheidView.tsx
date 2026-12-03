"use client"

import { useEffect, useState } from "react"
import { ListChecks, Loader2, RefreshCw, RotateCcw, Sparkles } from "lucide-react"

import { formatInt, formatShortDate } from "@/components/klanten/analyses/result-parts"
import { AdviesCard } from "@/components/klanten/ai-zichtbaarheid/AdviesCard"
import { AiZichtbaarheidSkeleton } from "@/components/klanten/ai-zichtbaarheid/AiZichtbaarheidSkeleton"
import { BetrouwbaarheidCard } from "@/components/klanten/ai-zichtbaarheid/BetrouwbaarheidCard"
import { BronnenCard } from "@/components/klanten/ai-zichtbaarheid/BronnenCard"
import { ConcurrentenCard } from "@/components/klanten/ai-zichtbaarheid/ConcurrentenCard"
import { KpiCards } from "@/components/klanten/ai-zichtbaarheid/KpiCards"
import { MentionDetail } from "@/components/klanten/ai-zichtbaarheid/MentionDetail"
import { OnderwerpenCard } from "@/components/klanten/ai-zichtbaarheid/OnderwerpenCard"
import { PlatformTable } from "@/components/klanten/ai-zichtbaarheid/PlatformTable"
import { PromptList } from "@/components/klanten/ai-zichtbaarheid/PromptList"
import { PromptsBeherenDialog } from "@/components/klanten/ai-zichtbaarheid/PromptsBeherenDialog"
import { TijdlijnCard } from "@/components/klanten/ai-zichtbaarheid/TijdlijnCard"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { PollingFailedNotice } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { usePolling } from "@/hooks/use-polling"
import {
  AiVisibilityError,
  fetchAiVisibility,
  isAiVisibilityActive,
  refreshAiVisibility,
  type AiVisibilityData,
  type AiVisibilityPrompt,
  type AiVisibilityResponse,
  type AiVisibilityStatus,
  type PromptSuggestions,
} from "@/lib/ai-visibility"

export type AiZichtbaarheidViewProps = {
  customerId: string
  customerName: string
}

const POLL_INTERVAL_MS = 3000

/** Wat er gebeurt tijdens een lopende run. */
const STATUS_LINES: Partial<Record<AiVisibilityStatus, string>> = {
  pending: "In de wachtrij…",
  running: "Prompts en antwoorden per platform ophalen uit ProRankTracker en nieuwe antwoorden laten lezen door Claude…",
}

/** Terugval als de backend geen eigen melding meegeeft. */
const STATE_FALLBACK: Record<Exclude<AiVisibilityData["state"], "ok">, string> = {
  not_tracked: "Deze site staat niet in de AI-tracking van ProRankTracker.",
  not_configured: "ProRankTracker is niet gekoppeld.",
  error: "ProRankTracker gaf een fout; de AI-zichtbaarheid kon niet worden opgehaald.",
}

function errorMessage(err: unknown) {
  return err instanceof Error && err.message ? err.message : "Er ging iets mis."
}

/** "ChatGPT, Perplexity en Gemini". */
function joinLabels(labels: string[]) {
  if (labels.length <= 1) return labels.join("")
  return `${labels.slice(0, -1).join(", ")} en ${labels[labels.length - 1]}`
}

/** Standaardkeuze: de eerste prompt waarin de klant genoemd wordt, dan geciteerd, anders de eerste. */
function defaultPrompt(prompts: AiVisibilityPrompt[]) {
  return (
    prompts.find((prompt) => prompt.badge.kind === "mentioned") ??
    prompts.find((prompt) => prompt.badge.kind === "cited") ??
    prompts[0] ??
    null
  )
}

/** Nog nooit vernieuwd (of de eerste run is mislukt): uitleg en de knop om te starten. */
function EmptyCard({
  customerName,
  failed,
  busy,
  onRefresh,
  onManage,
}: {
  customerName: string
  failed: boolean
  busy: boolean
  onRefresh: () => void
  onManage: () => void
}) {
  return (
    <section
      aria-labelledby="ai-zichtbaarheid-leeg"
      className="flex flex-col items-center gap-3 rounded-xl border border-dashed bg-card px-6 py-10 text-center"
    >
      <span className="flex size-10 items-center justify-center rounded-full bg-muted">
        <Sparkles className="size-5 text-muted-foreground" aria-hidden="true" />
      </span>
      <h2 id="ai-zichtbaarheid-leeg" className="text-base font-semibold">
        Nog geen AI-zichtbaarheid opgehaald
      </h2>
      <p className="max-w-xl text-[13px] text-muted-foreground">
        Haal de AI-tracking van {customerName} op uit ProRankTracker: per prompt het antwoord van AI-platforms zoals
        ChatGPT, Perplexity en Gemini, of {customerName} daarin genoemd wordt en welke bronnen geciteerd worden. Volgt
        ProRankTracker nog geen prompts voor deze site, kies ze dan eerst via &quot;Prompts beheren&quot;.
      </p>
      <div className="mt-1 flex flex-wrap justify-center gap-2">
        <Button variant="outline" onClick={onManage}>
          <ListChecks aria-hidden="true" />
          Prompts beheren
        </Button>
        <Button onClick={onRefresh} disabled={busy} className="font-semibold">
          {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <RefreshCw aria-hidden="true" />}
          {failed ? "Opnieuw proberen" : "Vernieuwen"}
        </Button>
      </div>
    </section>
  )
}

/** De site staat niet in PRT, het token ontbreekt of PRT gaf een fout. */
function StateCard({ data, onManage }: { data: AiVisibilityData; onManage: () => void }) {
  const state = data.state === "ok" ? null : data.state
  if (!state) return null
  return (
    <Notice
      tone={state === "error" ? "red" : "amber"}
      action={
        <Button size="sm" variant="outline" onClick={onManage}>
          <ListChecks aria-hidden="true" />
          Prompts beheren
        </Button>
      }
    >
      {data.message || STATE_FALLBACK[state]}
      {state === "not_tracked" && (
        <span className="mt-0.5 block text-xs">
          Kies prompts via &quot;Prompts beheren&quot;, zet ze in de AI-tracking van ProRankTracker en klik daarna op
          Vernieuwen.
        </span>
      )}
    </Notice>
  )
}

/** Onder dit aantal prompts zeggen de cijfers nog weinig. */
const FEW_PROMPTS = 10

/** Er staan maar een paar prompts in PRT: de cijfers zeggen dan weinig, dus wijs op Prompts beheren. */
function FewPromptsNotice({ count, onManage }: { count: number; onManage: () => void }) {
  if (count >= FEW_PROMPTS) return null
  return (
    <Notice
      tone="amber"
      action={
        <Button size="sm" variant="outline" onClick={onManage}>
          <ListChecks aria-hidden="true" />
          Prompts beheren
        </Button>
      }
    >
      Er {count === 1 ? "staat maar 1 prompt" : `staan maar ${count} prompts`} in ProRankTracker voor deze klant; de
      cijfers zeggen daardoor nog weinig.
      <span className="mt-0.5 block text-xs">
        Kies extra prompts via &quot;Prompts beheren&quot;, zet ze in de AI-tracking van ProRankTracker en klik na de
        volgende meting op Vernieuwen.
      </span>
    </Notice>
  )
}

/** Terugval als de backend geen eigen melding bij de Claude-analyse meegeeft. */
const ANALYSIS_FALLBACK = {
  partial: "Claude kon een deel van de antwoorden niet lezen; die worden bij de volgende meting opnieuw geprobeerd.",
  unavailable: "Claude kon de antwoorden niet lezen; merken, sentiment en onderwerpen komen uit de vorige analyse.",
} as const

/** De Claude-analyse is (deels) mislukt: de PRT-cijfers kloppen, merken en sentiment zijn mogelijk niet bijgewerkt. */
function AnalysisNotice({ data }: { data: AiVisibilityData }) {
  const state = data.analysis_state
  if (state !== "partial" && state !== "unavailable") return null
  return <Notice tone="amber">{data.analysis_message || ANALYSIS_FALLBACK[state]}</Notice>
}

/**
 * AI-zichtbaarheid van één klant (Figma 11:1328 · GEO – AI-zichtbaarheid).
 *
 * - Bij het openen wordt de stand opgehaald; nog nooit vernieuwd is `status: "none"`.
 * - "Vernieuwen" start een achtergrondtaak die de AI-tracking uit ProRankTracker ophaalt; zolang die
 *   loopt wordt elke 3 seconden ververst en blijven de vorige gegevens zichtbaar.
 * - Claude leest bij elke meting de nieuwe antwoorden (merken, sentiment, onderwerp); lukt dat niet,
 *   dan staat er een melding en blijven de PRT-cijfers gewoon staan.
 * - Onderaan het advies van Claude (3–5 stappen) met "Maak taken" voor de werkvoorraad.
 */
export function AiZichtbaarheidView({ customerId, customerName }: AiZichtbaarheidViewProps) {
  const [response, setResponse] = useState<AiVisibilityResponse | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [actionInfo, setActionInfo] = useState<string | null>(null)
  const [dialogOpen, setDialogOpen] = useState(false)
  const [selectedPromptId, setSelectedPromptId] = useState<number | null>(null)

  useEffect(() => {
    let ignore = false
    fetchAiVisibility(customerId)
      .then((next) => {
        if (ignore) return
        setResponse(next)
        setLoadError(null)
      })
      .catch((err: unknown) => {
        if (!ignore) setLoadError(errorMessage(err))
      })
    return () => {
      ignore = true
    }
  }, [customerId, attempt])

  const active = response !== null && isAiVisibilityActive(response.status)

  // Is de lopende run klaar, dan is de melding "er loopt al een run" achterhaald.
  const [wasActive, setWasActive] = useState(active)
  if (active !== wasActive) {
    setWasActive(active)
    if (!active) setActionInfo(null)
  }

  const { failing } = usePolling(
    async () => {
      setResponse(await fetchAiVisibility(customerId))
    },
    active,
    POLL_INTERVAL_MS
  )

  async function reload() {
    const latest = await fetchAiVisibility(customerId).catch(() => null)
    if (latest) setResponse(latest)
  }

  async function refresh() {
    setBusy(true)
    setActionError(null)
    setActionInfo(null)
    try {
      setResponse(await refreshAiVisibility(customerId))
    } catch (err) {
      // 409 = er loopt al een run: de actuele stand tonen.
      if (err instanceof AiVisibilityError && err.status === 409) {
        setActionInfo(err.message)
      } else {
        setActionError(errorMessage(err))
      }
      await reload()
    } finally {
      setBusy(false)
    }
  }

  function updateSuggestions(suggestions: PromptSuggestions) {
    setResponse((previous) => (previous ? { ...previous, suggestions } : previous))
  }

  function selectPrompt(promptId: number) {
    setSelectedPromptId(promptId)
    // Staat de detailkaart onder in beeld (of eronder), dan ernaartoe scrollen.
    const card = document.getElementById("ai-vermelding-title")?.closest("section")
    if (card && card.getBoundingClientRect().top > window.innerHeight * 0.6) {
      card.scrollIntoView({ behavior: "smooth", block: "start" })
    }
  }

  const data = response?.data ?? null
  const ok = data?.state === "ok"
  const brand = data?.brand || customerName
  const prompts = data?.prompts ?? []
  const selectedPrompt = prompts.find((prompt) => prompt.prompt_id === selectedPromptId) ?? defaultPrompt(prompts)
  const statusLine = response ? STATUS_LINES[response.status] : undefined
  const updatedAt = formatShortDate(data?.fetched_at ?? response?.completed_at)
  const refreshDisabled = !response || active || busy

  const subtitleParts: string[] = [`Hoe vaak ${brand} genoemd of geciteerd wordt in AI-antwoorden`]
  if (data && ok) {
    subtitleParts.push(`${formatInt(prompts.length)} ${prompts.length === 1 ? "prompt" : "prompts"} uit ProRankTracker`)
    // De wekelijkse meting (maandag 05:00) loopt voor alle klanten in de AI-tracking van PRT.
    subtitleParts.push("elke maandag gemeten")
    const labels = data.platforms_tracked.map((platform) => platform.label)
    if (labels.length > 0) subtitleParts.push(joinLabels(labels))
  }
  if (data && updatedAt) subtitleParts.push(`bijgewerkt ${updatedAt}`)

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 max-w-3xl space-y-1">
          <p className="text-[13px] text-muted-foreground">
            Vindbaarheid <span aria-hidden="true">/</span> {customerName}
          </p>
          <h1 className="text-2xl font-bold tracking-tight break-words sm:text-[28px]">AI-zichtbaarheid</h1>
          <p className="text-[13px] text-muted-foreground">{subtitleParts.join(" · ")}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="outline" onClick={() => setDialogOpen(true)} disabled={!response}>
            <ListChecks aria-hidden="true" />
            Prompts beheren
          </Button>
          <span
            title={
              active
                ? "Er wordt al vernieuwd; wacht tot dat klaar is."
                : "Haalt de AI-tracking opnieuw op uit ProRankTracker."
            }
          >
            <Button onClick={() => void refresh()} disabled={refreshDisabled} className="font-semibold">
              {active || busy ? (
                <Loader2 className="animate-spin" aria-hidden="true" />
              ) : (
                <RefreshCw aria-hidden="true" />
              )}
              Vernieuwen
            </Button>
          </span>
        </div>
      </header>

      {loadError && !response ? (
        <Notice
          tone="red"
          action={
            <Button size="sm" variant="outline" onClick={() => setAttempt((value) => value + 1)}>
              <RotateCcw aria-hidden="true" />
              Opnieuw proberen
            </Button>
          }
        >
          De AI-zichtbaarheid kon niet worden opgehaald: {loadError}
        </Notice>
      ) : !response ? (
        <AiZichtbaarheidSkeleton />
      ) : (
        <>
          {(actionError || actionInfo || failing || response.status === "failed" || (active && data)) && (
            <div className="space-y-2">
              {actionError && <Notice tone="red">{actionError}</Notice>}
              {actionInfo && <Notice tone="neutral">{actionInfo}</Notice>}
              <PollingFailedNotice failing={failing} />
              {response.status === "failed" && (
                <Notice tone="red">
                  {data ? "Het laatste vernieuwen is mislukt: " : "Vernieuwen is mislukt: "}
                  {response.error_message || "onbekende fout."}
                  {data && updatedAt && (
                    <span className="mt-0.5 block text-xs">De gegevens hieronder zijn van {updatedAt}.</span>
                  )}
                </Notice>
              )}
              {active && data && (
                <Notice tone="neutral" icon={<Loader2 className="size-4 shrink-0 animate-spin" aria-hidden="true" />}>
                  <span className="font-medium">Wordt bijgewerkt…</span>
                  {statusLine && <span className="text-muted-foreground"> {statusLine}</span>}
                </Notice>
              )}
            </div>
          )}

          {!data && active ? (
            <div className="space-y-3">
              <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
                <Loader2 className="size-4 shrink-0 animate-spin" aria-hidden="true" />
                {statusLine ?? "Bezig…"}
              </p>
              <AiZichtbaarheidSkeleton label={statusLine ?? "AI-zichtbaarheid ophalen"} />
            </div>
          ) : !data ? (
            <EmptyCard
              customerName={customerName}
              failed={response.status === "failed"}
              busy={busy}
              onRefresh={() => void refresh()}
              onManage={() => setDialogOpen(true)}
            />
          ) : !ok ? (
            <StateCard data={data} onManage={() => setDialogOpen(true)} />
          ) : (
            <div className="flex flex-col gap-6">
              <FewPromptsNotice count={data.prompts.length} onManage={() => setDialogOpen(true)} />
              <AnalysisNotice data={data} />
              {data.kpis && <KpiCards kpis={data.kpis} brand={brand} analysisState={data.analysis_state ?? null} />}

              <div className="grid items-stretch gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
                <TijdlijnCard timeline={data.timeline ?? null} brand={brand} />
                <BetrouwbaarheidCard
                  reliability={data.reliability ?? null}
                  message={data.reliability_message ?? null}
                />
              </div>

              <div className="grid items-stretch gap-6 lg:grid-cols-[minmax(0,1.55fr)_minmax(0,1fr)]">
                <PlatformTable platforms={data.platforms} ownDomain={data.own_domain} />
                <BronnenCard sources={data.sources ?? []} promptCount={prompts.length} />
              </div>

              <OnderwerpenCard topics={data.topics ?? []} brand={brand} analysisState={data.analysis_state ?? null} />
              <ConcurrentenCard
                competitors={data.competitors ?? []}
                note={data.competitors_note ?? null}
                brand={brand}
                analysisState={data.analysis_state ?? null}
              />

              <PromptList prompts={prompts} selectedId={selectedPrompt?.prompt_id ?? null} onSelect={selectPrompt} />

              {selectedPrompt && (
                <MentionDetail
                  // Per prompt en per run opnieuw ophalen; het gekozen platform begint dan opnieuw.
                  key={`${selectedPrompt.prompt_id}-${data.fetched_at}`}
                  customerId={customerId}
                  promptId={selectedPrompt.prompt_id}
                />
              )}

              <AdviesCard
                customerId={customerId}
                advice={data.advice ?? null}
                state={data.advice_state ?? null}
                message={data.advice_message ?? null}
                onResponse={setResponse}
              />
            </div>
          )}
        </>
      )}

      {response && (
        <PromptsBeherenDialog
          open={dialogOpen}
          onOpenChange={setDialogOpen}
          customerId={customerId}
          prompts={prompts}
          quota={data?.quota ?? null}
          suggestions={response.suggestions}
          onSuggestions={updateSuggestions}
        />
      )}
    </div>
  )
}
