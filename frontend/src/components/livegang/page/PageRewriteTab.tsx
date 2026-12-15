"use client"

import { Check, ChevronDown, ChevronRight, Copy, ListChecks, Loader2 } from "lucide-react"
import { useState } from "react"

import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Input } from "@/components/ui/input"
import {
  cmpMedian,
  comparisonRow,
  fullText,
  isRewritten,
  relativeDayTime,
  stripHeading,
  wordsAfter,
} from "@/components/livegang/page/page-logic"
import { copyText, plural } from "@/components/livegang/scan/content-logic"
import { textButton } from "@/components/livegang/scan/content-page-parts"
import { ActionMenu, Card, CardHeader } from "@/components/livegang/scan/ui"
import {
  isJobRunning,
  rewriteDetails,
  type ContentPageFull,
  type NewSectionProposal,
  type PageCompetitors,
  type PageSection,
  type PageSections,
  type PageTab,
} from "@/lib/content-page"
import {
  formatCount,
  updateSuggestionStatus,
  type ContentSuggestion,
  type SuggestionStatus,
} from "@/lib/launch-checklist"
import { changesHref } from "@/lib/site-changes"
import { cn } from "@/lib/utils"

const KIND_LABELS: Record<PageSection["kind"], string> = { intro: "Intro", h2: "H2", whole: "Tekst", block: "Blok" }

/** Grijze balkjes terwijl Claude schrijft. */
function SkeletonLines() {
  return (
    <div className="space-y-2.5 px-5 py-5" aria-hidden="true">
      {[92, 86, 88, 62].map((w, i) => (
        <div key={i} className="h-2.5 animate-pulse rounded-full bg-muted" style={{ width: `${w}%` }} />
      ))}
    </div>
  )
}

/**
 * Tab Verbeteren (S41): Claude herschrijft de pagina per sectie. Per sectie huidig en voorstel naast elkaar,
 * met wat er veranderd is, Overnemen/Afwijzen (een overgenomen voorstel komt in Aanpassingen) en "Opnieuw
 * schrijven" met een extra instructie. Onderaan nieuwe secties uit de ontbrekende onderwerpen.
 */
export function PageRewriteTab({
  detail,
  customerId,
  sections,
  competitors,
  onRewrite,
  onNewSection,
  onSuggestionChanged,
  onOpenTab,
}: {
  detail: ContentPageFull
  customerId: string
  sections: { value: PageSections | null; error: string | null }
  competitors: PageCompetitors | null
  onRewrite: (keys: string[] | "all", instruction?: string) => Promise<void>
  onNewSection: (topic: string) => Promise<void>
  onSuggestionChanged: (next: ContentSuggestion) => void
  onOpenTab: (tab: PageTab) => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)
  const data = sections.value

  // Open secties: standaard de eerste met een open voorstel.
  const [openKeys, setOpenKeys] = useState<Set<string> | null>(null)

  async function perform(action: () => Promise<void>) {
    setBusy(true)
    setError(null)
    try {
      await action()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  if (!data) {
    return sections.error ? (
      <Card>
        <p role="alert" className="text-[13px] text-red-700 dark:text-red-400">
          Secties laden mislukt: {sections.error}
        </p>
      </Card>
    ) : (
      <div className="h-24 animate-pulse rounded-xl border bg-card" aria-busy="true" />
    )
  }

  const job = data.job
  const running = isJobRunning(job)
  const list = data.sections
  // Herhaalde blokken (reviews, cases, sliders) staan in de lijst, maar tellen niet mee en worden niet herschreven.
  const rewritable = list.filter((s) => s.kind !== "block")
  const defaultOpen = rewritable.find((s) => s.suggestion?.status === "open")?.key
  const opened = openKeys ?? new Set(defaultOpen ? [defaultOpen] : [])
  const toggle = (key: string, open: boolean) => {
    const next = new Set(opened)
    if (open) next.add(key)
    else next.delete(key)
    setOpenKeys(next)
  }

  const rewritten = rewritable.filter((s) => isRewritten(s.suggestion)).length
  const taken = rewritable.filter((s) => s.suggestion?.status === "overgenomen").length
  const wordsBefore = rewritable.reduce((sum, s) => sum + s.words, 0)
  const wordsAfterAll =
    rewritable.reduce((sum, s) => sum + wordsAfter(s), 0) +
    data.new_sections.reduce((sum, s) => {
      if (!isRewritten(s.suggestion)) return sum
      return sum + (rewriteDetails(s.suggestion)?.words_after ?? 0)
    }, 0)
  const wordsRow = comparisonRow(competitors, "words")
  const summary = [
    rewritten > 0 ? `${rewritten} herschreven` : null,
    taken > 0 ? `${taken} overgenomen` : null,
    wordsAfterAll !== wordsBefore
      ? `${formatCount(wordsBefore)} → ${formatCount(wordsAfterAll)} woorden`
      : plural(wordsBefore, "woord", "woorden"),
  ]
    .filter(Boolean)
    .join(" · ")

  async function copyAll() {
    if (await copyText(fullText(list, data!.new_sections))) {
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } else {
      setError("Kopiëren is niet gelukt.")
    }
  }

  const missingCompare = !competitors || competitors.comparison.length === 0

  return (
    <div className="space-y-5">
      {running && job && job.total > 1 ? (
        <Card className="space-y-1">
          <h3 className="flex items-center gap-2 text-[15px] font-semibold">
            <Loader2 className="size-4 shrink-0 animate-spin text-muted-foreground" aria-hidden="true" />
            {job.done} van {plural(job.total, "sectie", "secties")} herschreven…
          </h3>
          <p className="text-[13px] text-muted-foreground">
            Voorstellen verschijnen per sectie zodra ze klaar zijn. Secties die al overgenomen zijn worden overgeslagen.
          </p>
        </Card>
      ) : (
        <section className="min-w-0 rounded-xl border bg-card">
          <div className="flex flex-wrap items-center gap-x-6 gap-y-3 px-5 py-4">
            <div className="min-w-0 flex-1 basis-72">
              <p className="text-[15px] font-semibold">Claude herschrijft per sectie</p>
              <p className="mt-0.5 text-[13px] text-muted-foreground">
                Op basis van {missingCompare ? "" : "de vergelijking met de top 10, "}het focuszoekwoord en het klantprofiel
                (toon en aanspreekvorm). Er wordt niets naar de site geschreven.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button
                disabled={busy || running || rewritable.length === 0}
                onClick={() => void perform(() => onRewrite("all"))}
              >
                {busy && <Loader2 className="animate-spin" aria-hidden="true" />}
                Verbeter alle secties
              </Button>
              <Button variant="outline" disabled={list.length === 0} onClick={() => void copyAll()}>
                {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
                {copied ? "Gekopieerd" : "Kopieer hele tekst"}
              </Button>
              <ActionMenu
                label="Meer"
                items={[
                  {
                    label: "Bekijk in Aanpassingen",
                    hint: "Overgenomen secties staan daar als voorstel",
                    icon: <ListChecks aria-hidden="true" />,
                    href: changesHref(customerId, detail.url),
                  },
                ]}
              />
            </div>
          </div>
          {missingCompare && (
            <p className="border-t px-5 py-3 text-[13px] text-muted-foreground">
              Tip: vergelijk eerst met de top 10 op het tabblad{" "}
              <button type="button" className={textButton} onClick={() => onOpenTab("concurrenten")}>
                Concurrenten
              </button>
              ; dan schrijft Claude gericht op wat de concurrenten wel behandelen.
            </p>
          )}
        </section>
      )}
      {error && (
        <p role="alert" className="text-[13px] text-red-700 dark:text-red-400">
          {error}
        </p>
      )}
      {job?.status === "failed" && job.error && (
        <p role="alert" className="text-[13px] text-red-700 dark:text-red-400">
          Herschrijven mislukt: {job.error}
        </p>
      )}

      <div className="space-y-3">
        <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <h2 className="text-[15px] font-semibold">Secties van de pagina ({rewritable.length})</h2>
          <span className="text-[13px] text-muted-foreground">
            {summary}
            {wordsRow?.median != null ? ` (mediaan top 10: ${cmpMedian(wordsRow)})` : ""}
          </span>
        </div>

        {list.length === 0 ? (
          <Card>
            <p className="text-[13px] text-muted-foreground">De scan heeft geen tekst van deze pagina gelezen.</p>
          </Card>
        ) : (
          list.map((section) =>
            section.kind === "block" ? (
              <BlockCard
                key={section.key}
                section={section}
                open={opened.has(section.key)}
                onOpenChange={(open) => toggle(section.key, open)}
              />
            ) : (
              <SectionCard
                key={section.key}
                section={section}
                writing={running && job?.current_key === section.key}
                queued={running}
                open={opened.has(section.key)}
                onOpenChange={(open) => toggle(section.key, open)}
                onRewrite={(instruction) => perform(() => onRewrite([section.key], instruction))}
                onSuggestionChanged={onSuggestionChanged}
              />
            )
          )
        )}
      </div>

      <NewSectionsCard
        proposals={data.new_sections}
        writingKey={running ? job?.current_key ?? null : null}
        running={running}
        busy={busy}
        hasCompare={!missingCompare}
        onWrite={(topic) => void perform(() => onNewSection(topic))}
        onSuggestionChanged={onSuggestionChanged}
        onOpenTab={onOpenTab}
      />
    </div>
  )
}

// --- Eén sectie ---------------------------------------------------------------------------------

/**
 * Herhaalde blokken onder een sectie (reviews, cases, sliders): ingeklapt, open te klappen om de tekst te lezen.
 * Geen herschrijfknop: dit is geen eigen tekst van de pagina. Reviews tellen wel mee als vertrouwenssignaal.
 */
function BlockCard({
  section,
  open,
  onOpenChange,
}: {
  section: PageSection
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const count = section.items ?? 0
  return (
    <Collapsible open={open} onOpenChange={onOpenChange} className="overflow-hidden rounded-xl border bg-card text-[13px]">
      <CollapsibleTrigger className="flex w-full items-center gap-4 px-5 py-4 text-left hover:bg-muted/40 focus-visible:bg-muted/40 focus-visible:outline-none">
        <span className="w-10 shrink-0 text-muted-foreground">{KIND_LABELS.block}</span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-medium">
            {section.heading || "Zonder kop"}
            <span className="font-normal text-muted-foreground"> · herhaalde blokken ({formatCount(count)})</span>
          </span>
          <span className="mt-0.5 block truncate text-xs text-muted-foreground">
            Reviews, cases of slider · wordt niet herschreven
          </span>
        </span>
        <span className="shrink-0 text-xs text-muted-foreground">Alleen lezen</span>
        {open ? (
          <ChevronDown className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        ) : (
          <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        )}
      </CollapsibleTrigger>
      <CollapsibleContent className="border-t">
        <p className="max-h-96 overflow-y-auto px-5 py-4 whitespace-pre-wrap text-muted-foreground [overflow-wrap:anywhere]">
          {section.text || "Geen tekst in dit blok."}
        </p>
      </CollapsibleContent>
    </Collapsible>
  )
}

function SectionCard({
  section,
  writing,
  queued,
  open,
  onOpenChange,
  onRewrite,
  onSuggestionChanged,
}: {
  section: PageSection
  /** Claude schrijft nu aan deze sectie. */
  writing: boolean
  /** Er loopt een taak (deze sectie kan nog aan de beurt komen): niet opnieuw starten. */
  queued: boolean
  open: boolean
  onOpenChange: (open: boolean) => void
  onRewrite: (instruction?: string) => Promise<void>
  onSuggestionChanged: (next: ContentSuggestion) => void
}) {
  const suggestion = section.suggestion
  const details = rewriteDetails(suggestion)
  const before = details?.words_before ?? section.words
  const after = suggestion ? wordsAfter(section) : null
  const heading = section.heading || (section.kind === "whole" ? "Hele tekst" : "Zonder kop")

  const subline = writing
    ? "Claude schrijft een nieuwe versie…"
    : !suggestion
      ? `Nog niet herschreven · ${plural(section.words, "woord", "woorden")}`
      : suggestion.status === "overgenomen"
        ? [details?.changes[0], `${formatCount(before)} → ${formatCount(after)} woorden`].filter(Boolean).join(" · ")
        : suggestion.status === "afgewezen"
          ? `Voorstel afgewezen · ${plural(section.words, "woord", "woorden")}`
          : `Voorstel van ${relativeDayTime(suggestion.created_at) ?? "—"} · ${formatCount(before)} → ${formatCount(after)} woorden`
  const state = writing
    ? "Wordt geschreven…"
    : !suggestion
      ? "Herschrijf"
      : suggestion.status === "open"
        ? "Voorstel klaar"
        : suggestion.status === "overgenomen"
          ? "Overgenomen"
          : "Afgewezen"

  return (
    <Collapsible open={open} onOpenChange={onOpenChange} className="overflow-hidden rounded-xl border bg-card text-[13px]">
      <CollapsibleTrigger className="flex w-full items-center gap-4 px-5 py-4 text-left hover:bg-muted/40 focus-visible:bg-muted/40 focus-visible:outline-none">
        <span className="w-10 shrink-0 text-muted-foreground">{KIND_LABELS[section.kind]}</span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-medium">{heading}</span>
          <span className="mt-0.5 block truncate text-xs text-muted-foreground">{subline}</span>
        </span>
        <span className={cn("shrink-0 text-xs", writing ? "text-muted-foreground" : "text-foreground")}>
          {writing && <Loader2 className="mr-1.5 inline size-3.5 animate-spin" aria-hidden="true" />}
          {state}
        </span>
        {open ? (
          <ChevronDown className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        ) : (
          <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        )}
      </CollapsibleTrigger>
      <CollapsibleContent className="border-t">
        {writing ? (
          <SkeletonLines />
        ) : suggestion ? (
          <SuggestionCompare
            currentHeading={heading}
            currentText={stripHeading(section.text, section.heading)}
            suggestion={suggestion}
            busy={queued}
            onRewrite={onRewrite}
            onSuggestionChanged={onSuggestionChanged}
          />
        ) : (
          <>
            <div className="px-5 py-4">
              <p className="mb-1.5 text-xs text-muted-foreground">Huidig</p>
              <p className="whitespace-pre-wrap text-muted-foreground [overflow-wrap:anywhere]">
                {stripHeading(section.text, section.heading) || "Geen tekst in deze sectie."}
              </p>
            </div>
            <InstructionRow label="Herschrijf" busy={queued} onSubmit={onRewrite} />
          </>
        )}
      </CollapsibleContent>
    </Collapsible>
  )
}

/** Huidig en voorstel naast elkaar, wat er veranderd is, en de acties. */
function SuggestionCompare({
  currentHeading,
  currentText,
  suggestion,
  busy,
  onRewrite,
  onSuggestionChanged,
}: {
  currentHeading: string | null
  currentText: string
  suggestion: ContentSuggestion
  busy: boolean
  onRewrite?: (instruction?: string) => Promise<void>
  onSuggestionChanged: (next: ContentSuggestion) => void
}) {
  const details = rewriteDetails(suggestion)
  const heading = details?.heading ?? currentHeading
  const proposed = stripHeading(suggestion.proposed_value, heading)
  const isNew = details?.kind === "new"

  return (
    <>
      <div className={cn("grid", !isNew && "md:grid-cols-2 md:divide-x")}>
        {!isNew && (
          <div className="space-y-2 px-5 py-4">
            <p className="text-xs text-muted-foreground">Huidig</p>
            {currentHeading && <p className="font-semibold">{currentHeading}</p>}
            <p className="whitespace-pre-wrap text-muted-foreground [overflow-wrap:anywhere]">{currentText || "—"}</p>
          </div>
        )}
        <div className={cn("space-y-2 px-5 py-4", !isNew && "border-t md:border-t-0")}>
          <p className="text-xs text-muted-foreground">Voorstel</p>
          {heading && <p className="font-semibold">{heading}</p>}
          <p
            className={cn(
              "leading-relaxed whitespace-pre-wrap [overflow-wrap:anywhere]",
              suggestion.status === "afgewezen" && "text-muted-foreground line-through"
            )}
          >
            {proposed}
          </p>
        </div>
      </div>
      {(details?.changes.length ?? 0) > 0 && (
        <p className="border-t bg-muted/40 px-5 py-3 text-xs text-muted-foreground">
          Wat is er veranderd: {details!.changes.join(" · ")}
        </p>
      )}
      {details?.instruction && (
        <p className="border-t px-5 py-2 text-xs text-muted-foreground">Extra instructie: {details.instruction}</p>
      )}
      <SuggestionActions
        suggestion={suggestion}
        busy={busy}
        onRewrite={onRewrite}
        onSuggestionChanged={onSuggestionChanged}
      />
    </>
  )
}

function SuggestionActions({
  suggestion,
  busy,
  onRewrite,
  onSuggestionChanged,
}: {
  suggestion: ContentSuggestion
  busy: boolean
  onRewrite?: (instruction?: string) => Promise<void>
  onSuggestionChanged: (next: ContentSuggestion) => void
}) {
  const [saving, setSaving] = useState(false)
  const [copied, setCopied] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const details = rewriteDetails(suggestion)

  async function setStatus(status: SuggestionStatus) {
    setSaving(true)
    setError(null)
    try {
      onSuggestionChanged(await updateSuggestionStatus(suggestion.id, status))
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setSaving(false)
    }
  }

  async function copy() {
    const heading = details?.heading
    const text = stripHeading(suggestion.proposed_value, heading ?? null)
    if (await copyText(heading ? `${heading}\n\n${text}` : text)) {
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } else {
      setError("Kopiëren is niet gelukt.")
    }
  }

  return (
    <div className="space-y-2 border-t px-5 py-4">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-2">
        {suggestion.status === "open" ? (
          <>
            <Button size="sm" disabled={saving} onClick={() => void setStatus("overgenomen")}>
              Overnemen
            </Button>
            <Button size="sm" variant="outline" disabled={saving} onClick={() => void setStatus("afgewezen")}>
              Afwijzen
            </Button>
          </>
        ) : (
          <>
            <span className="mr-1 text-muted-foreground">
              {suggestion.status === "overgenomen" ? "Overgenomen: staat als voorstel in Aanpassingen." : "Afgewezen."}
            </span>
            <button type="button" className={textButton} disabled={saving} onClick={() => void setStatus("open")}>
              Heropenen
            </button>
          </>
        )}
        <button type="button" className={cn(textButton, "ml-2")} onClick={() => void copy()}>
          {copied ? "Gekopieerd" : "Kopiëren"}
        </button>
        {saving && <Loader2 className="size-3.5 animate-spin text-muted-foreground" aria-hidden="true" />}
        {onRewrite && (
          <InstructionInline busy={busy} onSubmit={onRewrite} />
        )}
      </div>
      {error && <p className="text-xs text-red-700 dark:text-red-400">{error}</p>}
    </div>
  )
}

/** Veld "Extra instructie voor Claude (optioneel)" met "Opnieuw schrijven", rechts in de actieregel. */
function InstructionInline({ busy, onSubmit }: { busy: boolean; onSubmit: (instruction?: string) => Promise<void> }) {
  const [instruction, setInstruction] = useState("")
  return (
    <form
      className="ml-auto flex w-full min-w-0 flex-wrap items-center gap-2 sm:w-auto sm:flex-nowrap"
      onSubmit={(e) => {
        e.preventDefault()
        void onSubmit(instruction.trim() || undefined).then(() => setInstruction(""))
      }}
    >
      <Input
        value={instruction}
        onChange={(e) => setInstruction(e.target.value)}
        maxLength={500}
        placeholder="Extra instructie voor Claude (optioneel)"
        aria-label="Extra instructie voor Claude"
        className="h-9 min-w-0 flex-1 text-[13px] sm:w-80"
      />
      <Button type="submit" variant="outline" disabled={busy} title={busy ? "Claude is al aan het schrijven." : undefined}>
        Opnieuw schrijven
      </Button>
    </form>
  )
}

/** Regel onder een nog niet herschreven sectie: extra instructie en "Herschrijf". */
function InstructionRow({
  label,
  busy,
  onSubmit,
}: {
  label: string
  busy: boolean
  onSubmit: (instruction?: string) => Promise<void>
}) {
  const [instruction, setInstruction] = useState("")
  return (
    <form
      className="flex flex-wrap items-center gap-2 border-t px-5 py-4"
      onSubmit={(e) => {
        e.preventDefault()
        void onSubmit(instruction.trim() || undefined).then(() => setInstruction(""))
      }}
    >
      <Button type="submit" disabled={busy} title={busy ? "Claude is al aan het schrijven." : undefined}>
        {label}
      </Button>
      <Input
        value={instruction}
        onChange={(e) => setInstruction(e.target.value)}
        maxLength={500}
        placeholder="Extra instructie voor Claude (optioneel)"
        aria-label="Extra instructie voor Claude"
        className="h-9 min-w-0 flex-1 text-[13px]"
      />
    </form>
  )
}

// --- Nieuwe secties -----------------------------------------------------------------------------

function NewSectionsCard({
  proposals,
  writingKey,
  running,
  busy,
  hasCompare,
  onWrite,
  onSuggestionChanged,
  onOpenTab,
}: {
  proposals: NewSectionProposal[]
  writingKey: string | null
  running: boolean
  busy: boolean
  hasCompare: boolean
  onWrite: (topic: string) => void
  onSuggestionChanged: (next: ContentSuggestion) => void
  onOpenTab: (tab: PageTab) => void
}) {
  const [openTopic, setOpenTopic] = useState<string | null>(null)
  return (
    <Card flush>
      <CardHeader
        title="Nieuwe secties"
        description="Uit onderwerpen die de top 10 wel behandelt en jij niet. Claude kiest zelf waar de sectie het best past."
        aside={
          proposals.length > 0 ? (
            <span className="text-[13px] text-muted-foreground">{proposals.length} voorgesteld</span>
          ) : undefined
        }
      />
      {proposals.length === 0 ? (
        <p className="px-5 py-4 text-[13px] text-muted-foreground">
          {hasCompare
            ? "Geen ontbrekende onderwerpen: de pagina behandelt wat de top 10 ook behandelt."
            : "Vergelijk eerst met de top 10; daaruit komen de voorstellen voor nieuwe secties."}
        </p>
      ) : (
        <ul className="divide-y">
          {proposals.map((p) => {
            const writing = writingKey === p.key
            const open = openTopic === p.key && !!p.suggestion
            const heading = rewriteDetails(p.suggestion)?.heading ?? p.topic
            return (
              <li key={p.key} className="text-[13px]">
                <div className="flex items-center gap-4 px-5 py-3">
                  <span className="min-w-0 flex-1">
                    <span className="block font-medium">{heading}</span>
                    <span className="mt-0.5 block text-xs text-muted-foreground">
                      {[
                        p.covered != null && p.total != null ? `${p.covered} van ${p.total}` : null,
                        p.suggestion?.status === "overgenomen"
                          ? "overgenomen"
                          : p.suggestion?.status === "afgewezen"
                            ? "afgewezen"
                            : null,
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </span>
                  </span>
                  {writing ? (
                    <span className="inline-flex shrink-0 items-center gap-1.5 text-xs text-muted-foreground">
                      <Loader2 className="size-3.5 animate-spin" aria-hidden="true" /> Wordt geschreven…
                    </span>
                  ) : p.suggestion ? (
                    <button
                      type="button"
                      className="inline-flex shrink-0 items-center gap-1 text-xs hover:underline focus-visible:rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
                      aria-expanded={open}
                      onClick={() => setOpenTopic(open ? null : p.key)}
                    >
                      {p.suggestion.status === "open" ? "Voorstel klaar" : "Bekijk"}
                      {open ? (
                        <ChevronDown className="size-4 text-muted-foreground" aria-hidden="true" />
                      ) : (
                        <ChevronRight className="size-4 text-muted-foreground" aria-hidden="true" />
                      )}
                    </button>
                  ) : (
                    <button
                      type="button"
                      className={cn(textButton, "shrink-0")}
                      disabled={busy || running}
                      title={running ? "Claude is al aan het schrijven; wacht tot dat klaar is." : undefined}
                      onClick={() => onWrite(p.topic)}
                    >
                      Schrijf sectie
                    </button>
                  )}
                </div>
                {writing && <SkeletonLines />}
                {open && p.suggestion && (
                  <div className="border-t">
                    <SuggestionCompare
                      currentHeading={p.topic}
                      currentText=""
                      suggestion={p.suggestion}
                      busy={running}
                      onSuggestionChanged={onSuggestionChanged}
                    />
                  </div>
                )}
              </li>
            )
          })}
        </ul>
      )}
      <p className="border-t px-5 py-3 text-xs text-muted-foreground">
        Overige ontbrekende onderwerpen staan op het tabblad{" "}
        <button type="button" className={cn(textButton, "text-xs")} onClick={() => onOpenTab("concurrenten")}>
          Concurrenten
        </button>
        .
      </p>
    </Card>
  )
}
