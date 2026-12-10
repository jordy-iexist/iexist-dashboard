"use client"

import { Check, ChevronDown, Copy, ExternalLink } from "lucide-react"
import { useState } from "react"
import ReactMarkdown from "react-markdown"

import { Button } from "@/components/ui/button"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import {
  copyText,
  GAP_TYPE_LABELS,
  longDate,
  parseGapOutline,
  suggestionTitle,
} from "@/components/livegang/scan/content-logic"
import {
  SUGGESTION_STATUS_LABELS,
  updateSuggestionStatus,
  type ContentSuggestion,
  type SuggestionStatus,
} from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

const STATUSES: SuggestionStatus[] = ["open", "overgenomen", "afgewezen"]

/** Status van een voorstel als keuzelijst (Open / Overgenomen / Afgewezen), in de opmaak van een knop. */
export function SuggestionStatusSelect({
  value,
  disabled,
  outline = false,
  onChange,
  className,
}: {
  value: SuggestionStatus
  disabled?: boolean
  /** Met rand (onderaan een paneel); zonder rand in een lijst. */
  outline?: boolean
  onChange: (next: SuggestionStatus) => void
  className?: string
}) {
  return (
    <label
      className={cn(
        "relative inline-flex shrink-0 items-center gap-1 rounded-md text-[13px] whitespace-nowrap focus-within:ring-[3px] focus-within:ring-ring/50",
        outline ? "h-9 border bg-card pr-8 pl-3 font-medium" : "h-8 pr-6 pl-2 text-muted-foreground hover:text-foreground",
        disabled && "opacity-50",
        className
      )}
    >
      {SUGGESTION_STATUS_LABELS[value]}
      <ChevronDown
        className={cn("pointer-events-none absolute size-4 text-muted-foreground", outline ? "right-2.5" : "right-1")}
        aria-hidden="true"
      />
      <select
        aria-label="Status van het voorstel"
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value as SuggestionStatus)}
        onClick={(e) => e.stopPropagation()}
        className="absolute inset-0 size-full cursor-pointer opacity-0 disabled:cursor-not-allowed"
      >
        {STATUSES.map((status) => (
          <option key={status} value={status}>
            {SUGGESTION_STATUS_LABELS[status]}
          </option>
        ))}
      </select>
    </label>
  )
}

/** Hele opzet als platte tekst voor het klembord: titel en de markdown van het voorstel. */
export function gapCopyText(suggestion: ContentSuggestion): string {
  const title = suggestion.title ? `${suggestion.title}\n\n` : ""
  const why = suggestion.rationale ? `\n\nWaarom: ${suggestion.rationale}` : ""
  return `${title}${suggestion.proposed_value}${why}`
}

function FieldTable({ rows }: { rows: { label: string; value: React.ReactNode }[] }) {
  if (rows.length === 0) return null
  return (
    <dl className="divide-y rounded-xl border bg-card text-[13px]">
      {rows.map((row) => (
        <div key={row.label} className="grid grid-cols-[7.5rem_minmax(0,1fr)] gap-3 px-4 py-2.5">
          <dt className="text-muted-foreground">{row.label}</dt>
          <dd className="min-w-0 break-words">{row.value}</dd>
        </div>
      ))}
    </dl>
  )
}

export type ContentSuggestionSheetProps = {
  /** Voorstel dat open staat (actuele versie); null = dicht. */
  suggestion: ContentSuggestion | null
  /** Code en naam van het checklistpunt, voor de kop. */
  itemCode: string | null
  itemLabel: string | null
  onClose: () => void
  /** Na een statuswijziging: de lijst en de checklist bijwerken. */
  onUpdated: (next: ContentSuggestion) => void
}

/** Paneel rechts met één voorstel voor nieuwe content: zoekwoord, URL, tussenkoppen, aanleveren en waarom. */
export function ContentSuggestionSheet(props: ContentSuggestionSheetProps) {
  const { suggestion, onClose } = props
  return (
    <Sheet open={suggestion !== null} onOpenChange={(open) => !open && onClose()}>
      <SheetContent className="w-full gap-0 p-0 sm:max-w-[480px]">
        {suggestion && <SheetBody key={suggestion.id} {...props} suggestion={suggestion} />}
      </SheetContent>
    </Sheet>
  )
}

function SheetBody({
  suggestion,
  itemCode,
  itemLabel,
  onUpdated,
}: ContentSuggestionSheetProps & { suggestion: ContentSuggestion }) {
  const [busy, setBusy] = useState(false)
  const [copied, setCopied] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const outline = parseGapOutline(suggestion.proposed_value)
  const crumbs = ["Nieuwe content", [itemCode, itemLabel].filter(Boolean).join(" ")].filter(Boolean).join(" · ")
  const ref = suggestion.details?.ref

  async function setStatus(status: SuggestionStatus) {
    if (status === suggestion.status) return
    setBusy(true)
    setError(null)
    try {
      onUpdated(await updateSuggestionStatus(suggestion.id, status))
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function copy() {
    if (await copyText(gapCopyText(suggestion))) {
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } else {
      setError("Kopiëren is niet gelukt.")
    }
  }

  const rows: { label: string; value: React.ReactNode }[] = []
  if (outline.keyword) rows.push({ label: "Zoekwoord", value: outline.keyword })
  if (outline.intent) rows.push({ label: "Zoekintentie", value: outline.intent })
  if (outline.url) rows.push({ label: "URL", value: outline.url })
  if (outline.metaTitle) rows.push({ label: "Meta titel", value: outline.metaTitle })
  if (suggestion.current_value) rows.push({ label: "Vervangt", value: suggestion.current_value })
  if (ref) {
    rows.push({
      label: "Link vanaf",
      value: /^https?:\/\//.test(ref) ? (
        <a href={ref} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1 break-all hover:text-primary hover:underline">
          {ref} <ExternalLink className="size-3 shrink-0" aria-hidden="true" />
        </a>
      ) : (
        ref
      ),
    })
  }

  return (
    <>
      <SheetHeader className="gap-1 border-b px-6 pt-5 pb-4">
        <p className="pr-8 text-xs text-muted-foreground">{crumbs}</p>
        <SheetTitle className="pr-8 text-lg leading-snug">{suggestionTitle(suggestion)}</SheetTitle>
        <SheetDescription asChild>
          <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-[13px]">
            {GAP_TYPE_LABELS[suggestion.item_key] && (
              <span className="text-foreground">{GAP_TYPE_LABELS[suggestion.item_key]}</span>
            )}
            {longDate(suggestion.created_at) && <span>Voorgesteld op {longDate(suggestion.created_at)}</span>}
            {suggestion.status !== "open" && <span>{SUGGESTION_STATUS_LABELS[suggestion.status]}</span>}
          </div>
        </SheetDescription>
      </SheetHeader>

      <div className="min-h-0 flex-1 space-y-6 overflow-y-auto px-6 py-5 text-[13px]">
        {outline.parsed ? (
          <>
            <FieldTable rows={rows} />
            {outline.headings.length > 0 && (
              <section className="space-y-2">
                <h3 className="font-semibold">Tussenkoppen</h3>
                <ul className="space-y-1.5">
                  {outline.headings.map((heading, index) => (
                    <li key={`${index}-${heading}`} className="flex gap-3">
                      <span className="w-6 shrink-0 text-muted-foreground">H2</span>
                      <span className="min-w-0 break-words">{heading}</span>
                    </li>
                  ))}
                </ul>
              </section>
            )}
            {outline.deliver.length > 0 && (
              <section className="space-y-2">
                <h3 className="font-semibold">Aan te leveren door de klant</h3>
                <ul className="list-disc space-y-1.5 pl-5">
                  {outline.deliver.map((line, index) => (
                    <li key={`${index}-${line}`} className="break-words">
                      {line}
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </>
        ) : (
          <>
            <FieldTable rows={rows} />
            <article className="prose prose-sm max-w-none [overflow-wrap:anywhere] dark:prose-invert">
              <ReactMarkdown>{suggestion.proposed_value}</ReactMarkdown>
            </article>
          </>
        )}
        {suggestion.rationale && (
          <section className="space-y-1">
            <h3 className="font-semibold">Waarom</h3>
            <p className="leading-relaxed text-muted-foreground">{suggestion.rationale}</p>
          </section>
        )}
        {error && <p role="alert" className="text-red-700 dark:text-red-400">{error}</p>}
      </div>

      <div className="flex flex-wrap items-center gap-2 border-t px-6 py-4">
        <Button variant="outline" onClick={() => void copy()}>
          {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
          {copied ? "Gekopieerd" : "Kopiëren"}
        </Button>
        <SuggestionStatusSelect
          value={suggestion.status}
          outline
          disabled={busy}
          onChange={(next) => void setStatus(next)}
          className="ml-auto"
        />
      </div>
    </>
  )
}
