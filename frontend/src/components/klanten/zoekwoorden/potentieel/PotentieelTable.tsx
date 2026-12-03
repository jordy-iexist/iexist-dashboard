"use client"

import { useRef, useState } from "react"
import Link from "next/link"
import { ChevronDown, Loader2, RotateCcw } from "lucide-react"

import { Pill } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { keywordDetailHref } from "@/lib/keyword-detail"
import {
  DASH,
  HOURS_MAX,
  HOURS_MIN,
  TARGET_MAX,
  TARGET_MIN,
  formatDecimal,
  formatEuro,
  formatGain,
  formatNumber,
  formatPosition,
  labels,
  parseNumberInput,
  toInputText,
  type BusinessModel,
  type KeywordPatch,
  type PotentialRow,
  type PotentialTotals,
} from "@/lib/keyword-potential"
import { cn } from "@/lib/utils"

/** Aantal rijen per stap ("Toon meer"). */
const PAGE_SIZE = 25

// Kolombreedtes in px (inclusief de opvulling van de cel); het zoekwoord krijgt de rest.
const KEYWORD_MIN_WIDTH = 200
const VOLUME_WIDTH = 76
const NOW_WIDTH = 52
const TARGET_WIDTH = 84
const VISITS_WIDTH = 96
const LEADS_WIDTH = 88
const VALUE_WIDTH = 104
const HOURS_WIDTH = 84
const PER_HOUR_WIDTH = 140
const MIN_WIDTH =
  KEYWORD_MIN_WIDTH +
  VOLUME_WIDTH +
  NOW_WIDTH +
  TARGET_WIDTH +
  VISITS_WIDTH +
  LEADS_WIDTH +
  VALUE_WIDTH +
  HOURS_WIDTH +
  PER_HOUR_WIDTH

const th = "bg-muted p-2 text-left text-xs font-semibold text-muted-foreground first:rounded-l-md last:rounded-r-md"
const td = "px-2 py-[11px] align-middle"
const num = cn(td, "tabular-nums")

export type SaveKeywordFn = (keyword: string, patch: KeywordPatch) => Promise<void>

/**
 * Doel of uren in de cel: klik op het getal voor een invoerveld (Enter of verlaten = opslaan,
 * Escape = annuleren). Een eigen waarde krijgt een stip en een knop terug naar de regel.
 */
function EditableCell({
  value,
  custom,
  ruleValue,
  label,
  min,
  max,
  step,
  format,
  onSave,
}: {
  value: number
  custom: boolean
  ruleValue: number
  label: string
  min: number
  max: number
  step: number
  format: (value: number) => string
  /** null = terug naar de regel. Gooit bij een fout (de view toont die). */
  onSave: (value: number | null) => Promise<void>
}) {
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState("")
  const [busy, setBusy] = useState(false)
  const [invalid, setInvalid] = useState(false)
  // Voorkomt dubbel opslaan (Enter en daarna blur) en opslaan na Escape.
  const closedRef = useRef(false)

  function close() {
    closedRef.current = true
    setEditing(false)
  }

  async function save(next: number | null) {
    setBusy(true)
    try {
      await onSave(next)
      close()
    } catch {
      // De foutmelding staat boven de tabel; het veld blijft open.
      closedRef.current = false
    } finally {
      setBusy(false)
    }
  }

  function commit() {
    if (closedRef.current) return
    const parsed = parseNumberInput(text)
    if (parsed == null) {
      close()
      return
    }
    const rounded = step === 1 ? Math.round(parsed) : Math.round(parsed / step) * step
    if (rounded < min || rounded > max) {
      setInvalid(true)
      return
    }
    if (rounded === value) {
      close()
      return
    }
    closedRef.current = true
    void save(rounded)
  }

  if (editing) {
    return (
      <span className="flex items-center gap-1">
        <input
          autoFocus
          inputMode="decimal"
          value={text}
          disabled={busy}
          aria-label={`${label} (${formatDecimal(min)}–${formatDecimal(max)})`}
          aria-invalid={invalid || undefined}
          title={`${formatDecimal(min)}–${formatDecimal(max)}`}
          onChange={(event) => {
            setText(event.target.value)
            setInvalid(false)
          }}
          onBlur={commit}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault()
              commit()
            } else if (event.key === "Escape") {
              close()
            }
          }}
          className={cn(
            "h-7 w-14 rounded-md border bg-background px-1.5 text-right text-[13px] tabular-nums outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50",
            invalid && "border-red-500"
          )}
        />
        {busy && <Loader2 className="size-3.5 shrink-0 animate-spin text-muted-foreground" aria-hidden="true" />}
      </span>
    )
  }

  return (
    <span className="flex items-center gap-1">
      <button
        type="button"
        onClick={() => {
          setText(toInputText(value, 1))
          setInvalid(false)
          closedRef.current = false
          setEditing(true)
        }}
        disabled={busy}
        title={custom ? `Zelf ingesteld (regel: ${format(ruleValue)}). Klik om aan te passen.` : "Klik om aan te passen"}
        aria-label={`${label}: ${format(value)}${custom ? " (zelf ingesteld)" : ""}. Aanpassen`}
        className="inline-flex cursor-pointer items-center gap-1 rounded px-1 py-0.5 tabular-nums underline decoration-dotted decoration-muted-foreground/50 underline-offset-4 hover:bg-muted"
      >
        {format(value)}
        {custom && <span className="size-1.5 shrink-0 rounded-full bg-blue-600 dark:bg-blue-400" aria-hidden="true" />}
      </button>
      {custom &&
        (busy ? (
          <Loader2 className="size-3.5 shrink-0 animate-spin text-muted-foreground" aria-hidden="true" />
        ) : (
          <button
            type="button"
            onClick={() => void save(null)}
            title={`Terug naar de regel (${format(ruleValue)})`}
            aria-label={`${label} terug naar de regel (${format(ruleValue)})`}
            className="cursor-pointer rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground"
          >
            <RotateCcw className="size-3" aria-hidden="true" />
          </button>
        ))}
    </span>
  )
}

function PotentialTableRow({
  row,
  customerId,
  hasValue,
  onSave,
}: {
  row: PotentialRow
  customerId: string
  hasValue: boolean
  onSave: SaveKeywordFn
}) {
  const gaining = row.visits > 0
  const money = (value: number | null) => (hasValue && gaining ? formatEuro(value) : DASH)
  return (
    <tr className={cn("border-b", !gaining && "text-muted-foreground")}>
      <th scope="row" className={cn(td, "text-left font-normal")}>
        <Link
          href={keywordDetailHref(customerId, row.keyword)}
          className={cn("block break-words underline-offset-2 hover:underline", gaining ? "font-semibold" : "font-medium")}
          title="Naar Zoekwoorddetail"
        >
          {row.keyword}
        </Link>
        {!gaining && <span className="text-xs">staat al op of boven het doel</span>}
      </th>
      <td className={num}>{formatNumber(row.volume)}</td>
      <td className={num} title={row.position != null && row.position > 20 ? "Buiten de top 20: CTR 0%" : undefined}>
        {formatPosition(row.position)}
      </td>
      <td className={td}>
        <EditableCell
          value={row.target}
          custom={row.target_custom}
          ruleValue={row.target_default}
          label={`Doelpositie ${row.keyword}`}
          min={TARGET_MIN}
          max={TARGET_MAX}
          step={1}
          format={(value) => String(value)}
          onSave={(value) => onSave(row.keyword, { target: value })}
        />
      </td>
      <td className={num}>{formatGain(row.visits)}</td>
      <td className={num}>{gaining ? formatDecimal(row.leads) : "0"}</td>
      <td className={cn(num, "whitespace-nowrap", hasValue && gaining && "font-semibold text-green-700 dark:text-green-400")}>
        {money(row.value_eur)}
      </td>
      <td className={td}>
        <EditableCell
          value={row.hours}
          custom={row.hours_custom}
          ruleValue={row.hours_default}
          label={`Uren ${row.keyword}`}
          min={HOURS_MIN}
          max={HOURS_MAX}
          step={0.5}
          format={formatDecimal}
          onSave={(value) => onSave(row.keyword, { hours: value })}
        />
      </td>
      <td className={cn(num, "whitespace-nowrap")}>
        <span className="inline-flex items-center gap-2">
          <span className={cn(row.rank != null && "font-semibold")}>{money(row.per_hour_eur)}</span>
          {row.rank != null && <Pill tone="blue">top {row.rank}</Pill>}
        </span>
      </td>
    </tr>
  )
}

/**
 * Tabel "Potentieel per zoekwoord", in de volgorde van de backend (€ per uur aflopend, rijen
 * zonder winst onderaan). Doel en Uren zijn in de cel aan te passen. De totaalrij telt alleen
 * de rijen met winst. Toont 25 rijen per keer.
 */
export function PotentieelTable({
  rows,
  totals,
  customerId,
  hasValue,
  businessModel,
  onSave,
}: {
  rows: PotentialRow[]
  totals: PotentialTotals
  customerId: string
  hasValue: boolean
  businessModel: BusinessModel
  onSave: SaveKeywordFn
}) {
  const [visible, setVisible] = useState(PAGE_SIZE)
  const text = labels(businessModel)
  const shown = rows.slice(0, visible)

  return (
    <div className="space-y-3">
      <div className="overflow-x-auto">
        <table className="w-full table-fixed text-[13px]" style={{ minWidth: MIN_WIDTH }}>
          <colgroup>
            <col />
            <col style={{ width: VOLUME_WIDTH }} />
            <col style={{ width: NOW_WIDTH }} />
            <col style={{ width: TARGET_WIDTH }} />
            <col style={{ width: VISITS_WIDTH }} />
            <col style={{ width: LEADS_WIDTH }} />
            <col style={{ width: VALUE_WIDTH }} />
            <col style={{ width: HOURS_WIDTH }} />
            <col style={{ width: PER_HOUR_WIDTH }} />
          </colgroup>
          <thead>
            <tr>
              <th scope="col" className={th}>
                Zoekwoord
              </th>
              <th scope="col" className={th} title="Zoekopdrachten per maand">
                Volume
              </th>
              <th scope="col" className={th} title="Positie nu (PRT)">
                Nu
              </th>
              <th scope="col" className={th} title="Doelpositie; klik op het getal om aan te passen">
                Doel
              </th>
              <th scope="col" className={th} title="Extra bezoekers per maand">
                Extra bezoek
              </th>
              <th scope="col" className={th} title={`${text.extraLeads} per maand`}>
                {text.leadsColumn}
              </th>
              <th scope="col" className={th}>
                Waarde /mnd
              </th>
              <th scope="col" className={th} title="Uren werk; klik op het getal om aan te passen">
                Uren
              </th>
              <th scope="col" className={th}>
                € per uur werk
              </th>
            </tr>
          </thead>
          <tbody>
            {shown.map((row) => (
              <PotentialTableRow
                key={row.key}
                row={row}
                customerId={customerId}
                hasValue={hasValue}
                onSave={onSave}
              />
            ))}
          </tbody>
          <tfoot>
            <tr className="bg-muted/60 font-semibold">
              <th scope="row" className={cn(td, "rounded-l-md text-left")}>
                Totaal
                <span className="ml-1.5 text-xs font-normal text-muted-foreground">
                  {formatNumber(totals.keywords)} {totals.keywords === 1 ? "zoekwoord" : "zoekwoorden"} met potentieel
                </span>
              </th>
              <td className={td} />
              <td className={td} />
              <td className={td} />
              <td className={num}>{formatGain(totals.visits)}</td>
              <td className={num}>{formatDecimal(totals.leads)}</td>
              <td className={cn(num, "whitespace-nowrap")}>{hasValue ? formatEuro(totals.value_eur) : DASH}</td>
              <td className={num}>{formatDecimal(totals.hours)}</td>
              <td className={cn(num, "rounded-r-md whitespace-nowrap")}>
                {hasValue && totals.avg_per_hour_eur != null ? `${formatEuro(totals.avg_per_hour_eur)} gem.` : DASH}
              </td>
            </tr>
          </tfoot>
        </table>
      </div>
      {rows.length > visible && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-xs text-muted-foreground">
            {formatNumber(visible)} van {formatNumber(rows.length)} zoekwoorden
          </p>
          <Button variant="outline" size="sm" onClick={() => setVisible((value) => value + PAGE_SIZE)}>
            Toon meer
            <ChevronDown aria-hidden="true" />
          </Button>
        </div>
      )}
    </div>
  )
}
