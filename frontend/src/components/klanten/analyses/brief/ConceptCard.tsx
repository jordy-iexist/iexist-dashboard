"use client"

import { useState } from "react"
import ReactMarkdown from "react-markdown"
import { ChevronDown, ChevronsDownUp, ChevronsUpDown, Loader2, MessageSquare, RefreshCw } from "lucide-react"

import { CardMessage, formatInt } from "@/components/klanten/analyses/result-parts"
import { Pill } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import {
  briefSections,
  modelLabel,
  sectionWords,
  type Brief,
  type BriefSection,
  type BriefSectionPart,
  type Concept,
  type HeadingLevel,
} from "@/lib/content-brief"
import { cn } from "@/lib/utils"

const HEADING_LABELS: Record<HeadingLevel, string> = {
  h1: "H1",
  h2: "H2",
  h3: "H3",
}

// De lopende tekst is kleiner dan de titel van de rij (16px). Koppen die toch in de tekst staan
// (oude briefs) krijgen dezelfde maat als de tekst, zodat ze nooit groter zijn dan de rijtitel.
const BODY_CLASS =
  "prose prose-sm max-w-none text-sm leading-6 [overflow-wrap:anywhere] dark:prose-invert prose-headings:mt-4 prose-headings:mb-1 prose-headings:text-sm prose-headings:font-semibold prose-p:my-2.5 prose-li:my-1"

function wordsLabel(words: number) {
  return `± ${formatInt(words)} woorden`
}

/** Heeft de rij (of een van zijn H3's) een controlepunt voor de reviewer? */
function needsReview(row: BriefSection) {
  return [row, ...row.children].some((part) => Boolean(part.section?.review_note?.trim()))
}

/** De volledige tekst met echte kopniveaus en zonder review-meldingen, om te kopiëren. */
export function ConceptCopyText({ concept }: { concept: Concept }) {
  return (
    <>
      {concept.sections.map((section, index) => {
        const Heading = section.level
        return (
          <div key={index}>
            <Heading>{section.heading}</Heading>
            {section.body.trim() && <ReactMarkdown>{section.body.trim()}</ReactMarkdown>}
          </div>
        )
      })}
    </>
  )
}

/** Platte tekst (Markdown) van het concept, zonder review-meldingen. */
export function conceptMarkdown(concept: Concept) {
  return concept.sections
    .map((section) => {
      const hashes = "#".repeat(Number(section.level.slice(1)) || 2)
      const body = section.body.trim()
      return body ? `${hashes} ${section.heading}\n\n${body}` : `${hashes} ${section.heading}`
    })
    .join("\n\n")
}

/**
 * De inhoud van één kop: de geschreven tekst en het controlepunt eronder. De punten uit de brief
 * staan alleen als grijze regel onder de titel van een ingeklapte rij, niet bij de tekst.
 * `waitingForText` = de tekst wordt nog geschreven (geen melding per kop nodig).
 */
function PartBody({ part, stale, waitingForText }: { part: BriefSectionPart; stale: boolean; waitingForText: boolean }) {
  const body = part.section?.body.trim()
  const note = part.section?.review_note?.trim()
  return (
    <div className="space-y-3">
      {body ? (
        <div className={cn(BODY_CLASS, "transition-opacity", stale && "opacity-60")}>
          <ReactMarkdown>{body}</ReactMarkdown>
        </div>
      ) : (
        !waitingForText && (
          <p className="text-[13px] text-muted-foreground">
            {part.section ? "Bij deze kop staat geen tekst." : "Er is (nog) geen tekst bij deze kop."}
          </p>
        )
      )}
      {note && (
        <p className="flex items-start gap-1.5 rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:bg-amber-900/20 dark:text-amber-300">
          <MessageSquare className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
          <span className="min-w-0 break-words">Review: {note}</span>
        </p>
      )}
    </div>
  )
}

function SectionRow({
  row,
  open,
  onOpenChange,
  stale,
  waitingForText,
}: {
  row: BriefSection
  open: boolean
  onOpenChange: (open: boolean) => void
  stale: boolean
  waitingForText: boolean
}) {
  const words = sectionWords(row)
  const review = needsReview(row)

  return (
    <li>
      <Collapsible open={open} onOpenChange={onOpenChange} className="group/section">
        <h3>
          <CollapsibleTrigger className="flex w-full items-start gap-3 px-6 py-3 text-left transition-colors hover:bg-muted/40 focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none">
            <span className="mt-0.5 w-6 shrink-0 text-[11px] leading-5 font-medium text-muted-foreground">
              {HEADING_LABELS[row.level]}
            </span>
            <span className="min-w-0 flex-1">
              <span className="block text-base leading-6 font-semibold break-words">{row.heading}</span>
              {row.points.length > 0 && (
                <span
                  className="block truncate text-[13px] font-normal text-muted-foreground group-data-[state=open]/section:hidden"
                  title={row.points.join(" · ")}
                >
                  {row.points.join(" · ")}
                </span>
              )}
            </span>
            <span className="flex shrink-0 items-center gap-2 pt-0.5">
              {words !== null && (
                <span className="hidden text-xs font-normal whitespace-nowrap text-muted-foreground tabular-nums sm:inline">
                  {wordsLabel(words)}
                </span>
              )}
              {review && <Pill tone="amber">controleren</Pill>}
              <ChevronDown
                className="size-4 text-muted-foreground transition-transform group-data-[state=open]/section:rotate-180"
                aria-hidden="true"
              />
            </span>
          </CollapsibleTrigger>
        </h3>
        <CollapsibleContent>
          <div className="space-y-5 px-6 pb-6 sm:pl-15">
            {words !== null && <p className="text-xs text-muted-foreground sm:hidden">{wordsLabel(words)}</p>}
            <PartBody part={row} stale={stale} waitingForText={waitingForText} />
            {row.children.map((child, index) => (
              <div key={index} className="space-y-3 border-l-2 pl-4">
                <h4 className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
                  <span className="text-[11px] font-medium text-muted-foreground">{HEADING_LABELS[child.level]}</span>
                  <span className="min-w-0 flex-1 text-sm leading-snug font-semibold break-words">{child.heading}</span>
                  {child.words !== null && (
                    <span className="text-xs whitespace-nowrap text-muted-foreground tabular-nums">
                      {wordsLabel(child.words)}
                    </span>
                  )}
                </h4>
                <PartBody part={child} stale={stale} waitingForText={waitingForText} />
              </div>
            ))}
          </div>
        </CollapsibleContent>
      </Collapsible>
    </li>
  )
}

/** Melding boven de lijst tijdens een lopende run. */
function RunningNotice({ children }: { children: React.ReactNode }) {
  return (
    <p
      role="status"
      className="flex items-start gap-2 rounded-md border border-dashed px-3 py-2 text-sm text-muted-foreground"
    >
      <Loader2 className="mt-0.5 size-4 shrink-0 animate-spin" aria-hidden="true" />
      <span>{children}</span>
    </p>
  )
}

export type ConceptCardProps = {
  /** De brief (voor de structuur, punten en richtlengtes); null zolang die er niet is. */
  brief: Brief | null
  concept: Concept | null
  model: string | null
  /** Er loopt een run (brief of concept). */
  running: boolean
  /** Tekst bij een lopende run zonder concept (boven de lijst, of in plaats ervan zonder brief). */
  runningLabel: string
  /** De run is mislukt; de melding staat bovenaan de pagina. */
  failed: boolean
  errorMessage: string | null
  /** De knop "Tekst opnieuw schrijven" is net ingedrukt en de aanvraag loopt. */
  regenerating: boolean
  onRegenerate: () => void
}

/**
 * Kaart "Structuur & tekst": per H1/H2 één inklapbare rij met de richtlengte en de geschreven
 * tekst; de H3's staan in de rij van hun H2. De punten uit de brief staan als grijze regel onder
 * de titel van een ingeklapte rij. Controlepunten staan
 * als klein amber blokje onder de tekst waar ze bij horen.
 *
 * Tijdens een run blijven de vorige tekst en de rijen staan; tekst die niet bij een kop uit de
 * (nieuwe) brief past, wordt dan tijdelijk niet getoond. Zonder run verdwijnt er geen tekst: losse
 * secties krijgen een eigen rij (zie `briefSections`).
 */
export function ConceptCard({
  brief,
  concept,
  model,
  running,
  runningLabel,
  failed,
  errorMessage,
  regenerating,
  onRegenerate,
}: ConceptCardProps) {
  const rows = briefSections(brief, concept, { keepUnmatched: !running })
  // Standaard staat de eerste rij open.
  const [openRows, setOpenRows] = useState<ReadonlySet<number>>(() => new Set([0]))
  // Tijdens een nieuwe run blijft de vorige tekst staan tot de nieuwe er is.
  const stale = running && concept !== null
  const waitingForText = running && concept === null

  const allOpen = rows.length > 0 && rows.every((_, index) => openRows.has(index))
  const shownSections = rows.reduce(
    (count, row) => count + [row, ...row.children].filter((part) => part.section !== null).length,
    0
  )
  const hiddenSections = concept ? Math.max(0, concept.sections.length - shownSections) : 0

  function setRowOpen(index: number, open: boolean) {
    setOpenRows((current) => {
      const next = new Set(current)
      if (open) next.add(index)
      else next.delete(index)
      return next
    })
  }

  function toggleAll() {
    setOpenRows(allOpen ? new Set() : new Set(rows.map((_, index) => index)))
  }

  return (
    <section aria-labelledby="structure-title" className="flex min-w-0 flex-col overflow-hidden rounded-xl border bg-card">
      <div className="space-y-1 px-6 pt-5 pb-4">
        <h2 id="structure-title" className="text-base font-semibold">
          Structuur & tekst
        </h2>
        <p className="text-[13px] text-muted-foreground">
          Per sectie de richtlengte en de geschreven tekst. Klik op een sectie om die open of dicht te klappen.
        </p>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-y bg-muted/50 px-6 py-3">
        <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
          <Pill tone="blue">{concept ? `AI-concept v${concept.version}` : "AI-concept"}</Pill>
          <span className="text-[13px] text-muted-foreground">
            {modelLabel(model)}
            {concept && ` · ${formatInt(concept.word_count)} woorden`}
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {rows.length > 1 && (
            <Button size="sm" variant="ghost" onClick={toggleAll}>
              {allOpen ? <ChevronsDownUp aria-hidden="true" /> : <ChevronsUpDown aria-hidden="true" />}
              {allOpen ? "Alles inklappen" : "Alles openklappen"}
            </Button>
          )}
          {concept && (
            // Een uitgeschakelde knop krijgt geen muisgebeurtenissen; de uitleg staat op de omhulling.
            <span title={running ? "Er loopt al een run; wacht tot die klaar is." : "Schrijft alleen de concepttekst opnieuw; de brief blijft staan."}>
              <Button size="sm" variant="outline" onClick={onRegenerate} disabled={running || regenerating}>
                {regenerating ? <Loader2 className="animate-spin" aria-hidden="true" /> : <RefreshCw aria-hidden="true" />}
                Tekst opnieuw schrijven
              </Button>
            </span>
          )}
        </div>
      </div>

      {concept && concept.checks.length > 0 && (
        <ul aria-label="Controles" className="flex flex-wrap gap-1.5 border-b px-6 py-3">
          {concept.checks.map((check) => (
            <li key={check.key}>
              <Pill tone={check.ok ? "green" : "amber"}>
                <span aria-hidden="true">{check.ok ? "✓" : "!"}</span>
                {check.label}
                <span className="sr-only">{check.ok ? " (in orde)" : " (controleren)"}</span>
              </Pill>
            </li>
          ))}
        </ul>
      )}

      {rows.length > 0 ? (
        <>
          {(running || !concept) && (
            <div className="border-b px-6 py-3">
              {waitingForText ? (
                <RunningNotice>{runningLabel}</RunningNotice>
              ) : stale ? (
                <RunningNotice>
                  Er wordt een nieuwe versie geschreven. Hieronder staat nog versie {concept?.version}.
                  {hiddenSections > 0 &&
                    ` ${hiddenSections} ${hiddenSections === 1 ? "sectie past" : "secties passen"} niet bij de nieuwe structuur en ${hiddenSections === 1 ? "staat" : "staan"} tot dan niet in de lijst.`}
                </RunningNotice>
              ) : (
                <CardMessage
                  state={failed ? "unavailable" : "empty"}
                  error={errorMessage}
                  texts={{
                    unavailable: "De concepttekst kon niet worden geschreven.",
                    empty: "Er is nog geen concepttekst.",
                  }}
                />
              )}
            </div>
          )}
          <ul aria-label="Secties" className="divide-y">
            {rows.map((row, index) => (
              <SectionRow
                key={index}
                row={row}
                open={openRows.has(index)}
                onOpenChange={(open) => setRowOpen(index, open)}
                stale={stale}
                waitingForText={waitingForText}
              />
            ))}
          </ul>
        </>
      ) : (
        <div className="px-6 py-5">
          {running ? (
            <CardMessage state="pending" texts={{ pending: runningLabel }} />
          ) : (
            <CardMessage
              state={failed ? "unavailable" : "empty"}
              error={errorMessage}
              texts={{
                unavailable: "De brief kon niet worden opgesteld.",
                empty: "Er is nog geen brief of concepttekst.",
              }}
            />
          )}
        </div>
      )}
    </section>
  )
}
