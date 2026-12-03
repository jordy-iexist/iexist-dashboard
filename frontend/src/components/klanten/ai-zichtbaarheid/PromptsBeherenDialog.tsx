"use client"

import { useState } from "react"
import { Check, Copy, Loader2, Sparkles } from "lucide-react"

import { formatInt, formatShortDate } from "@/components/klanten/analyses/result-parts"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  suggestPrompts,
  type AiVisibilityPrompt,
  type AiVisibilityQuota,
  type PromptSuggestion,
  type PromptSuggestions,
} from "@/lib/ai-visibility"

type IndexedSuggestion = PromptSuggestion & { index: number }

/** Voorstel per onderwerp, in de volgorde waarin de onderwerpen voor het eerst voorkomen. */
function groupByTopic(items: PromptSuggestion[]) {
  const groups = new Map<string, IndexedSuggestion[]>()
  items.forEach((item, index) => {
    const topic = item.topic.trim() || "Overig"
    const list = groups.get(topic) ?? []
    list.push({ ...item, index })
    groups.set(topic, list)
  })
  return [...groups.entries()]
}

function allIndexes(suggestions: PromptSuggestions | null) {
  return new Set(suggestions?.items.map((_, index) => index) ?? [])
}

function sourcesLine(suggestions: PromptSuggestions) {
  const { keywords, queries, existing_prompts } = suggestions.sources
  const parts = [
    `${formatInt(keywords)} gevolgde zoekwoorden`,
    `${formatInt(queries)} zoektermen uit Search Console`,
    `${formatInt(existing_prompts)} bestaande prompts`,
  ]
  const date = formatShortDate(suggestions.generated_at)
  return `Op basis van het klantprofiel, ${parts.join(", ")}${date ? ` · gemaakt op ${date}` : ""}`
}

/**
 * Dialoog "Prompts beheren": de prompts die nu in ProRankTracker gevolgd worden, en een voorstel van
 * Claude om toe te voegen. Het dashboard schrijft niets naar PRT: je kopieert de gekozen prompts en
 * zet ze zelf in de AI-tracking van ProRankTracker.
 */
export function PromptsBeherenDialog({
  open,
  onOpenChange,
  customerId,
  prompts,
  quota,
  suggestions,
  onSuggestions,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  customerId: string
  prompts: AiVisibilityPrompt[]
  quota: AiVisibilityQuota | null
  suggestions: PromptSuggestions | null
  onSuggestions: (suggestions: PromptSuggestions) => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<Set<number>>(() => allIndexes(suggestions))
  const [copyState, setCopyState] = useState<"idle" | "copied" | "failed">("idle")

  // Een nieuw voorstel: alles weer aangevinkt.
  const [seenVersion, setSeenVersion] = useState(suggestions?.generated_at ?? null)
  const version = suggestions?.generated_at ?? null
  if (version !== seenVersion) {
    setSeenVersion(version)
    setSelected(allIndexes(suggestions))
    setCopyState("idle")
  }

  async function makeSuggestions() {
    setBusy(true)
    setError(null)
    try {
      onSuggestions(await suggestPrompts(customerId))
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : "Er ging iets mis.")
    } finally {
      setBusy(false)
    }
  }

  function toggle(index: number) {
    setSelected((previous) => {
      const next = new Set(previous)
      if (next.has(index)) next.delete(index)
      else next.add(index)
      return next
    })
    setCopyState("idle")
  }

  function toggleAll() {
    setSelected((previous) =>
      suggestions && previous.size === suggestions.items.length ? new Set() : allIndexes(suggestions)
    )
    setCopyState("idle")
  }

  async function copySelected() {
    if (!suggestions) return
    const text = suggestions.items
      .filter((_, index) => selected.has(index))
      .map((item) => item.prompt.trim())
      .join("\n")
    try {
      await navigator.clipboard.writeText(text)
      setCopyState("copied")
      setTimeout(() => setCopyState((state) => (state === "copied" ? "idle" : state)), 2500)
    } catch {
      setCopyState("failed")
    }
  }

  const groups = suggestions ? groupByTopic(suggestions.items) : []
  const allSelected = suggestions !== null && selected.size === suggestions.items.length

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[90vh] flex-col gap-4 sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Prompts beheren</DialogTitle>
          <DialogDescription>
            Voeg de prompts zelf toe in ProRankTracker (AI-tracking).
            {quota && <> Nog {formatInt(quota.remaining_terms)} termen vrij.</>} Daarna: Vernieuwen.
          </DialogDescription>
        </DialogHeader>

        <div className="-mx-6 flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto px-6">
          <section aria-labelledby="ai-prompts-huidig" className="flex flex-col gap-2">
            <h3 id="ai-prompts-huidig" className="text-sm font-semibold">
              Gevolgd in ProRankTracker ({formatInt(prompts.length)})
            </h3>
            {prompts.length === 0 ? (
              <p className="text-[13px] text-muted-foreground">Er worden nog geen prompts gevolgd.</p>
            ) : (
              <ul className="max-h-44 overflow-y-auto rounded-lg border px-3 py-1.5 text-[13px]">
                {prompts.map((prompt) => (
                  <li key={prompt.prompt_id} className="border-b py-1.5 break-words last:border-b-0">
                    “{prompt.prompt}”
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section aria-labelledby="ai-prompts-voorstel" className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 id="ai-prompts-voorstel" className="text-sm font-semibold">
                Voorstel van Claude
              </h3>
              <Button size="sm" variant="outline" onClick={() => void makeSuggestions()} disabled={busy}>
                {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Sparkles aria-hidden="true" />}
                {suggestions ? "Nieuw voorstel maken (AI)" : "Voorstel maken (AI)"}
              </Button>
            </div>

            {error && <Notice tone="red">{error}</Notice>}

            {busy ? (
              <p
                role="status"
                className="flex items-center gap-2 rounded-lg border border-dashed px-4 py-6 text-sm text-muted-foreground"
              >
                <Loader2 className="size-4 shrink-0 animate-spin" aria-hidden="true" />
                Claude stelt prompts voor op basis van het klantprofiel, de zoekwoorden en Search Console. Dit kan tot
                een minuut duren…
              </p>
            ) : !suggestions ? (
              <p className="rounded-lg border border-dashed px-4 py-5 text-[13px] text-muted-foreground">
                Nog geen voorstel. Claude stelt ongeveer twintig vragen voor zoals klanten ze aan een AI stellen, op
                basis van het klantprofiel, de gevolgde zoekwoorden en de zoektermen uit Search Console.
              </p>
            ) : suggestions.items.length === 0 ? (
              <p className="text-[13px] text-muted-foreground">Claude had geen nieuwe prompts om voor te stellen.</p>
            ) : (
              <>
                <p className="text-xs text-muted-foreground">{sourcesLine(suggestions)}</p>
                <label className="flex items-center gap-2 text-[13px] font-medium">
                  <input
                    type="checkbox"
                    className="size-4 accent-primary"
                    checked={allSelected}
                    onChange={toggleAll}
                  />
                  Alles selecteren ({formatInt(selected.size)} van {formatInt(suggestions.items.length)})
                </label>
                <div className="flex flex-col gap-4">
                  {groups.map(([topic, items]) => (
                    <fieldset key={topic} className="flex flex-col gap-1">
                      <legend className="mb-1 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                        {topic}
                      </legend>
                      {items.map((item) => (
                        <label
                          key={item.index}
                          className="flex cursor-pointer items-start gap-2.5 rounded-md px-2 py-1.5 hover:bg-muted/60"
                        >
                          <input
                            type="checkbox"
                            className="mt-0.5 size-4 shrink-0 accent-primary"
                            checked={selected.has(item.index)}
                            onChange={() => toggle(item.index)}
                          />
                          <span className="min-w-0 flex-1">
                            <span className="block text-[13px] font-medium break-words">“{item.prompt}”</span>
                            {item.reason && (
                              <span className="block text-xs text-muted-foreground">{item.reason}</span>
                            )}
                          </span>
                        </label>
                      ))}
                    </fieldset>
                  ))}
                </div>
              </>
            )}
          </section>
        </div>

        <DialogFooter className="items-center gap-2 sm:justify-between">
          <p role="status" className="text-[13px] text-muted-foreground">
            {copyState === "copied"
              ? `${formatInt(selected.size)} ${selected.size === 1 ? "prompt" : "prompts"} gekopieerd, één per regel.`
              : copyState === "failed"
                ? "Kopiëren lukte niet; selecteer de tekst en kopieer hem zelf."
                : ""}
          </p>
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="outline" onClick={() => onOpenChange(false)}>
              Sluiten
            </Button>
            <Button
              className="font-semibold"
              onClick={() => void copySelected()}
              disabled={!suggestions || selected.size === 0 || busy}
            >
              {copyState === "copied" ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
              Kopieer geselecteerde
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
