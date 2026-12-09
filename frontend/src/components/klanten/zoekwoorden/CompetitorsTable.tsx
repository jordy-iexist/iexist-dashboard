"use client"

import { useId, useState } from "react"
import Link from "next/link"
import { ChevronDown, Loader2, Trash2 } from "lucide-react"

import { CardMessage } from "@/components/klanten/analyses/result-parts"
import { selectClass } from "@/components/klanten/analyses/form-controls"
import { formatCount, formatPct } from "@/components/klanten/zoekwoorden/CompetitorKpis"
import { Pill } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { customerHref } from "@/lib/active-customer"
import {
  COMPETITOR_TYPE_LABELS,
  type CompetitorRow,
  type CompetitorType,
  type CompetitorsSection,
  type OverlapBasis,
  hasKeywordSample,
} from "@/lib/keyword-competitors"
import { cn } from "@/lib/utils"

/** Wat de view moet opslaan: altijd beide velden (`null` = oordeel van Claude). */
export type CompetitorChoice = {
  domain: string
  type: CompetitorType | null
  excluded: boolean | null
}

const COLUMNS: { label: string; width?: number; srOnly?: boolean; numeric?: boolean }[] = [
  { label: "Domein" },
  { label: "Type", width: 240 },
  { label: "DR", width: 56, numeric: true },
  { label: "Org. zoekwoorden", width: 128, numeric: true },
  { label: "In top 10", width: 88, numeric: true },
  { label: "Verkeer /mnd", width: 112, numeric: true },
  { label: "Gedeeld", width: 104, numeric: true },
  { label: "Overlap", width: 168 },
  { label: "Acties", width: 48, srOnly: true },
]

const TYPE_PILL: Record<CompetitorType, { tone: "blue" | "green" | "muted"; className?: string }> = {
  landelijk: { tone: "blue" },
  regio: { tone: "muted", className: "bg-indigo-100 text-indigo-800 dark:bg-indigo-900/30 dark:text-indigo-300" },
  lokaal: { tone: "green" },
}

const TYPES: CompetitorType[] = ["landelijk", "regio", "lokaal"]

const td = "px-2 py-3 align-middle"
const num = cn(td, "text-right tabular-nums")

const IN_COMPARISON_LABEL = "In vergelijking"
const IN_COMPARISON_TITLE = "Telt mee in de sterkte per onderwerp, de cijfers bovenaan en de content gap"

/**
 * Keuze in de lijst per rij → wat er opgeslagen wordt; houdt de andere handmatige keuze vast.
 * Uitgesloten rijen staan niet in de tabel; terugzetten gebeurt in Monitoring.
 */
function choiceFor(row: CompetitorRow, value: string): CompetitorChoice | null {
  const manualType = row.type_source === "manual" ? row.type : null
  const manualExcluded = row.excluded_source === "manual" ? row.excluded : null
  switch (value) {
    case "landelijk":
    case "regio":
    case "lokaal":
      return { domain: row.domain, type: value, excluded: manualExcluded }
    case "exclude":
      return { domain: row.domain, type: manualType, excluded: true }
    case "ai":
      return { domain: row.domain, type: null, excluded: null }
    default:
      return null
  }
}

function TypeCell({
  row,
  disabled,
  onChoice,
}: {
  row: CompetitorRow
  disabled: boolean
  onChoice: (choice: CompetitorChoice) => void
}) {
  const manual = row.type_source === "manual" || row.excluded_source === "manual"
  const manualTitle = [
    row.type_source === "manual" ? "Type handmatig gekozen" : null,
    // Uitgesloten rijen staan niet in de tabel: een handmatige keuze hier is "weer meegeteld".
    row.excluded_source === "manual" ? "Handmatig weer meegeteld" : null,
  ]
    .filter(Boolean)
    .join(" · ")

  return (
    <div className="flex items-center gap-1.5">
      {row.type ? (
        <Pill tone={TYPE_PILL[row.type].tone} className={TYPE_PILL[row.type].className}>
          {COMPETITOR_TYPE_LABELS[row.type]}
        </Pill>
      ) : (
        <span className="w-6 text-muted-foreground">–</span>
      )}
      {manual && (
        <span className="text-[11px] text-muted-foreground" title={manualTitle}>
          handmatig
        </span>
      )}
      {/* Werkt als een menu: de lijst springt na een keuze terug op "Wijzig". */}
      <select
        value=""
        disabled={disabled}
        aria-label={`Type van ${row.domain} wijzigen`}
        onChange={(event) => {
          const choice = choiceFor(row, event.target.value)
          if (choice) onChoice(choice)
        }}
        className={cn(
          selectClass,
          "ml-auto h-7 w-[4.5rem] shrink-0 border-transparent bg-transparent px-1.5 text-xs text-muted-foreground shadow-none hover:border-input dark:bg-transparent"
        )}
      >
        <option value="" disabled>
          Wijzig
        </option>
        {TYPES.map((type) => (
          <option key={type} value={type}>
            {COMPETITOR_TYPE_LABELS[type]}
            {row.type === type ? " ✓" : ""}
          </option>
        ))}
        <option value="exclude">Uitsluiten</option>
        <option value="ai" disabled={!manual}>
          Oordeel van Claude volgen
        </option>
      </select>
    </div>
  )
}

function OverlapCell({ row }: { row: CompetitorRow }) {
  const width = Math.max(0, Math.min(100, row.overlap_pct))
  return (
    <div className="flex items-center gap-2">
      <div className="h-1.5 w-20 shrink-0 overflow-hidden rounded-full bg-muted" aria-hidden="true">
        <div className="h-full rounded-full bg-primary" style={{ width: `${width}%` }} />
      </div>
      <span className="tabular-nums">{formatPct(row.overlap_pct)}</span>
    </div>
  )
}

/** Uitgeklapte rij onder een concurrent: de gedeelde zoekwoorden met de positie van de concurrent. */
function SharedKeywordsRow({ id, row }: { id: string; row: CompetitorRow }) {
  return (
    <tr id={id} className="border-b bg-muted/30">
      <td colSpan={COLUMNS.length} className="px-4 py-3">
        <table className="w-full max-w-xl text-[13px]">
          <caption className="mb-1.5 text-left text-xs font-semibold text-muted-foreground">
            Zoekwoorden waarop {row.domain} in de top 10 staat
          </caption>
          <thead>
            <tr className="border-b text-xs text-muted-foreground">
              <th scope="col" className="py-1.5 pr-2 text-left font-semibold">
                Zoekwoord
              </th>
              <th scope="col" className="w-36 py-1.5 pl-2 text-right font-semibold">
                Positie concurrent
              </th>
            </tr>
          </thead>
          <tbody>
            {row.keywords.map((item) => (
              <tr key={item.keyword} className="border-b border-dashed last:border-b-0">
                <td className="py-1.5 pr-2 break-words">{item.keyword}</td>
                <td className="py-1.5 pl-2 text-right font-semibold tabular-nums">#{item.position}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </td>
    </tr>
  )
}

/** Cel "Gedeeld": bij een steekproef "7 van 20" als knop die de zoekwoorden uitklapt. */
function SharedCell({
  row,
  trackedSample,
  expandable,
  open,
  detailId,
  onToggle,
}: {
  row: CompetitorRow
  trackedSample: number
  expandable: boolean
  open: boolean
  detailId: string
  onToggle: () => void
}) {
  if (!expandable) return <>{formatCount(row.shared)}</>
  return (
    <button
      type="button"
      aria-expanded={open}
      aria-controls={detailId}
      onClick={onToggle}
      title={open ? "Zoekwoorden verbergen" : "Zoekwoorden tonen"}
      className="group inline-flex cursor-pointer items-center gap-1 rounded-sm whitespace-nowrap underline decoration-dotted underline-offset-2 outline-none hover:decoration-solid focus-visible:ring-[3px] focus-visible:ring-ring/50"
    >
      <ChevronDown
        className={cn("size-3.5 shrink-0 text-muted-foreground transition-transform", !open && "-rotate-90")}
        aria-hidden="true"
      />
      {formatCount(row.shared)} van {formatCount(trackedSample)}
      <span className="sr-only"> gedeelde zoekwoorden met {row.domain}</span>
    </button>
  )
}

function CompetitorTableRow({
  row,
  basis,
  trackedSample,
  detailId,
  open,
  onToggle,
  busy,
  disabled,
  onChoice,
  onRemove,
}: {
  row: CompetitorRow
  basis: OverlapBasis
  trackedSample: number
  /** Id van de uitklaprij (`aria-controls`). */
  detailId: string
  open: boolean
  onToggle: () => void
  busy: boolean
  disabled: boolean
  onChoice: (choice: CompetitorChoice) => void
  onRemove: (domain: string) => void
}) {
  const expandable = hasKeywordSample(basis) && row.keywords.length > 0
  return (
    <>
      <tr className="border-b" aria-busy={busy || undefined}>
        <td className={cn(td, "min-w-0")}>
          <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1">
            <a
              href={`https://${row.domain}`}
              target="_blank"
              rel="noreferrer noopener"
              className="min-w-0 font-semibold break-all text-foreground underline-offset-2 hover:underline"
            >
              {row.domain}
            </a>
            {row.in_top5 && (
              <span title={IN_COMPARISON_TITLE} className="shrink-0">
                <Pill tone="blue">{IN_COMPARISON_LABEL}</Pill>
              </span>
            )}
          </div>
          {row.origin === "tracked" && (
            <p className="text-[11px] text-muted-foreground">via gevolgde zoekwoorden</p>
          )}
          {row.origin === "monitor" && <p className="text-[11px] text-muted-foreground">via Monitoring</p>}
          {row.origin === "manual" && <p className="text-[11px] text-muted-foreground">handmatig toegevoegd</p>}
        </td>
        <td className={td}>
          <TypeCell row={row} disabled={disabled || busy} onChoice={onChoice} />
        </td>
        {row.pending ? (
          <td colSpan={6} className={cn(td, "text-[13px] text-muted-foreground italic")}>
            Nog geen cijfers – werk het overzicht bij
          </td>
        ) : (
          <>
            <td className={num}>{formatCount(row.domain_rating)}</td>
            <td className={num}>{formatCount(row.organic_keywords)}</td>
            <td className={num}>{formatCount(row.top10_keywords)}</td>
            <td className={num}>{formatCount(row.traffic)}</td>
            <td className={num}>
              <SharedCell
                row={row}
                trackedSample={trackedSample}
                expandable={expandable}
                open={open}
                detailId={detailId}
                onToggle={onToggle}
              />
            </td>
            <td className={td}>
              <OverlapCell row={row} />
            </td>
          </>
        )}
        <td className={cn(td, "text-right")}>
          {row.origin === "manual" && (
            <Button
              variant="ghost"
              size="icon-sm"
              disabled={disabled || busy}
              onClick={() => onRemove(row.domain)}
              aria-label={`${row.domain} verwijderen`}
              title="Verwijderen"
            >
              {busy ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Trash2 aria-hidden="true" />}
            </Button>
          )}
        </td>
      </tr>
      {expandable && open && !row.pending && (
        <SharedKeywordsRow id={detailId} row={row} />
      )}
    </>
  )
}

const EMPTY_TEXTS = {
  empty: "Ahrefs vond geen organische concurrenten voor dit domein. Voeg zelf een concurrent toe.",
  not_configured: "Ahrefs is niet ingesteld of de klant heeft geen website-adres.",
  unavailable: "De concurrenten konden niet worden opgehaald.",
}

/** Lege tabel omdat elk gevonden domein is uitgesloten. */
const ALL_EXCLUDED_TEXT = "Geen van de domeinen telt mee als concurrent. Voeg zelf een concurrent toe."

/**
 * Uitleg onder de tabel, alleen als er concurrenten buiten de vijf staan: wat "In vergelijking"
 * betekent en waarom alleen die rijen (en handmatige) Ahrefs-cijfers hebben.
 */
function ComparisonNote({ count }: { count: number }) {
  const subject =
    count === 1
      ? `De concurrent met '${IN_COMPARISON_LABEL}' bepaalt`
      : `De ${formatCount(count)} concurrenten met '${IN_COMPARISON_LABEL}' bepalen`
  return (
    <p className="text-xs text-muted-foreground">
      {`${subject} de sterkte per onderwerp, de cijfers bovenaan en de content gap. Ahrefs-cijfers zijn er alleen voor ${
        count === 1 ? "die concurrent" : "die concurrenten"
      } en voor handmatig toegevoegde.`}
    </p>
  )
}

/**
 * Grijze regel onder de tabel: hoeveel domeinen niet als concurrent tellen (zonder namen), met
 * een link naar Monitoring, waar ze in het blok "Niet als concurrent geteld" terug te zetten zijn.
 */
function ExcludedNote({ customerId, count }: { customerId: string; count: number }) {
  if (count === 0) return null
  return (
    <p className="text-xs text-muted-foreground">
      {count === 1
        ? "1 domein telt niet mee als concurrent."
        : `${formatCount(count)} domeinen tellen niet mee als concurrent.`}{" "}
      Terugzetten kan in{" "}
      <Link
        href={customerHref("monitoring", customerId)}
        className="font-medium text-foreground underline underline-offset-2 hover:no-underline"
      >
        Monitoring
      </Link>
      .
    </p>
  )
}

/**
 * Tabel "Wie concurreert er in Google?" met de keuzes per rij: alle concurrenten, de vijf met het
 * label "In vergelijking" bovenaan. Cijfers die Ahrefs niet leverde (buiten de vijf en de
 * handmatige) zijn een streepje. Uitgesloten domeinen (geen concurrent volgens Claude of
 * handmatig) worden niet getekend, alleen geteld onder de tabel.
 */
export function CompetitorsTable({
  customerId,
  section,
  overlapBasis,
  trackedSample,
  busyDomain,
  disabled,
  onChoice,
  onRemove,
}: {
  customerId: string
  section: CompetitorsSection
  overlapBasis: OverlapBasis
  trackedSample: number
  /** Domein waarvoor nu een wijziging wordt opgeslagen. */
  busyDomain: string | null
  /** Alle keuzes uit (bijv. tijdens een andere wijziging). */
  disabled: boolean
  onChoice: (choice: CompetitorChoice) => void
  onRemove: (domain: string) => void
}) {
  const rows = section.rows.filter((row) => !row.excluded)
  const excludedCount = section.rows.length - rows.length
  const idBase = useId()
  // Domeinen waarvan de gedeelde zoekwoorden zijn uitgeklapt; meerdere tegelijk mag.
  const [openDomains, setOpenDomains] = useState<string[]>([])

  function toggle(domain: string) {
    setOpenDomains((current) =>
      current.includes(domain) ? current.filter((item) => item !== domain) : [...current, domain]
    )
  }

  if (rows.length === 0 && excludedCount > 0) {
    return (
      <>
        {section.message && (section.state === "error" || section.state === "not_configured") && (
          <p className="text-[13px] text-muted-foreground">{section.message}</p>
        )}
        <CardMessage state="empty" texts={{ empty: ALL_EXCLUDED_TEXT }} />
        <ExcludedNote customerId={customerId} count={excludedCount} />
      </>
    )
  }

  if (rows.length === 0) {
    const state =
      section.state === "not_configured" ? "not_configured" : section.state === "error" ? "unavailable" : "empty"
    return (
      <CardMessage
        state={state}
        texts={section.message ? { ...EMPTY_TEXTS, [state]: section.message } : EMPTY_TEXTS}
        error={section.message}
      />
    )
  }

  const hasNumbers = rows.some((row) => !row.pending)
  const comparedCount = rows.filter((row) => row.in_top5).length
  const hasOthers = rows.some((row) => !row.in_top5)

  return (
    <>
      {section.message && (section.state === "error" || section.state === "not_configured") && (
        <p className="text-[13px] text-muted-foreground">{section.message}</p>
      )}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[1120px] table-fixed text-[13px]">
          <colgroup>
            {COLUMNS.map((column) => (
              <col key={column.label} style={column.width ? { width: column.width } : undefined} />
            ))}
          </colgroup>
          <thead>
            <tr>
              {COLUMNS.map((column) => (
                <th
                  key={column.label}
                  scope="col"
                  className={cn(
                    "bg-muted p-2 text-xs font-semibold text-muted-foreground first:rounded-l-md last:rounded-r-md",
                    column.numeric ? "text-right" : "text-left"
                  )}
                >
                  {column.srOnly ? <span className="sr-only">{column.label}</span> : column.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => (
              <CompetitorTableRow
                key={row.domain}
                row={row}
                basis={overlapBasis}
                trackedSample={trackedSample}
                detailId={`${idBase}-gedeeld-${index}`}
                open={openDomains.includes(row.domain)}
                onToggle={() => toggle(row.domain)}
                busy={busyDomain === row.domain}
                disabled={disabled}
                onChoice={onChoice}
                onRemove={onRemove}
              />
            ))}
          </tbody>
        </table>
      </div>
      {hasOthers && comparedCount > 0 && <ComparisonNote count={comparedCount} />}
      {overlapBasis === "tracked" && hasNumbers && (
        <p className="text-xs text-muted-foreground">
          Gedeeld en overlap op basis van {formatCount(trackedSample)} gevolgde zoekwoorden.
        </p>
      )}
      {overlapBasis === "monitor" && hasNumbers && (
        <p className="text-xs text-muted-foreground">
          Gedeeld en overlap op basis van {formatCount(trackedSample)} zoekwoorden uit Monitoring.
        </p>
      )}
      <ExcludedNote customerId={customerId} count={excludedCount} />
    </>
  )
}
