"use client"

import { useMemo, useRef, useState } from "react"
import Link from "next/link"
import { ChevronDown, ChevronRight, Loader2, RotateCcw } from "lucide-react"

import { Pill } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { keywordDetailHref } from "@/lib/keyword-detail"
import {
  DASH,
  ESTIMATED_VOLUME_TITLE,
  HOURS_MAX,
  HOURS_MIN,
  SOURCE_BADGES,
  SOURCE_ORDER,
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
  urlPath,
  type BusinessModel,
  type KeywordPatch,
  type PotentialPage,
  type PotentialRow,
  type PotentialSource,
  type PotentialTotals,
} from "@/lib/keyword-potential"
import { cn } from "@/lib/utils"

/** Aantal rijen per stap ("Toon meer"). */
const PAGE_SIZE = 25

// Kolombreedtes in px (inclusief de opvulling van de cel); het zoekwoord krijgt de rest.
const KEYWORD_MIN_WIDTH = 200
const PAGE_WIDTH = 150
const SOURCE_WIDTH = 104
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
  PAGE_WIDTH +
  SOURCE_WIDTH +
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

/** Kolom Pagina: het pad als link (nieuw tabblad), "Nieuwe pagina" bij een kans, anders "–". */
function PageCell({ row }: { row: PotentialRow }) {
  if (row.kind === "new_page") return <Pill tone="amber">Nieuwe pagina</Pill>
  if (!row.url) return <span className="text-muted-foreground">{DASH}</span>
  return (
    <a
      href={row.url}
      target="_blank"
      rel="noopener noreferrer"
      title={row.url}
      className="block truncate text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
    >
      {urlPath(row.url)}
    </a>
  )
}

/** Kolom Bron: een badge per bron, in vaste volgorde. */
function SourceBadges({ sources }: { sources: PotentialSource[] }) {
  const present = SOURCE_ORDER.filter((source) => sources.includes(source))
  if (present.length === 0) return <span className="text-muted-foreground">{DASH}</span>
  return (
    <span className="flex flex-wrap gap-1">
      {present.map((source) => (
        <span key={source} title={SOURCE_BADGES[source].title}>
          <Pill tone="muted" className="px-1.5 text-[10px]">
            {SOURCE_BADGES[source].label}
          </Pill>
        </span>
      ))}
    </span>
  )
}

/** Waarom een zoekwoord geen extra bezoek oplevert. */
function noGainReason(row: PotentialRow) {
  if (row.position != null && row.position <= row.target) return "staat al op of boven het doel"
  if (!row.volume) return "geen zoekvolume bekend"
  return "geen extra bezoek volgens de CTR-curve"
}

function PotentialTableRow({
  row,
  customerId,
  hasValue,
  nested = false,
  onSave,
}: {
  row: PotentialRow
  customerId: string
  hasValue: boolean
  /** Onder een pagina (weergave "Per pagina"): ingesprongen, zonder top-badge. */
  nested?: boolean
  onSave: SaveKeywordFn
}) {
  const gaining = row.visits > 0
  const money = (value: number | null) => (hasValue && gaining ? formatEuro(value) : DASH)
  const showRank = row.rank != null && !nested
  return (
    <tr className={cn("border-b", !gaining && "text-muted-foreground", nested && "bg-muted/30")}>
      <th scope="row" className={cn(td, "text-left font-normal", nested && "pl-9")}>
        <Link
          href={keywordDetailHref(customerId, row.keyword)}
          className={cn("block break-words underline-offset-2 hover:underline", gaining ? "font-semibold" : "font-medium")}
          title="Naar Zoekwoorddetail"
        >
          {row.keyword}
        </Link>
        {!gaining && <span className="text-xs">{noGainReason(row)}</span>}
      </th>
      <td className={cn(td, "min-w-0")}>
        <PageCell row={row} />
      </td>
      <td className={td}>
        <SourceBadges sources={row.sources} />
      </td>
      <td className={cn(num, "whitespace-nowrap")}>
        {row.volume_estimated && row.volume != null ? (
          <span title={ESTIMATED_VOLUME_TITLE}>
            <span aria-hidden="true">≈ </span>
            <span className="sr-only">ongeveer </span>
            {formatNumber(row.volume)}
          </span>
        ) : (
          formatNumber(row.volume)
        )}
      </td>
      <td
        className={num}
        title={
          row.kind === "new_page"
            ? "Nieuwe pagina: nog niet in Google"
            : row.position != null && row.position > 20
              ? "Buiten de top 20: CTR 0%"
              : undefined
        }
      >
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
          <span className={cn(showRank && "font-semibold")}>{money(row.per_hour_eur)}</span>
          {showRank && <Pill tone="blue">top {row.rank}</Pill>}
        </span>
      </td>
    </tr>
  )
}

/**
 * Eén pagina (weergave "Per pagina"): opgetelde bezoeken, aanvragen en waarde; uren = het
 * hoogste aantal van de zoekwoorden (niet te bewerken). Uit te klappen naar de zoekwoorden.
 */
function PageGroupRows({
  page,
  rows,
  expanded,
  onToggle,
  customerId,
  hasValue,
  onSave,
}: {
  page: PotentialPage
  rows: PotentialRow[]
  expanded: boolean
  onToggle: () => void
  customerId: string
  hasValue: boolean
  onSave: SaveKeywordFn
}) {
  const gaining = page.visits > 0
  const money = (value: number | null) => (hasValue && gaining ? formatEuro(value) : DASH)
  return (
    <>
      <tr className={cn("border-b", !gaining && "text-muted-foreground")}>
        <th scope="row" colSpan={5} className={cn(td, "text-left font-normal")}>
          <span className="flex min-w-0 items-start gap-1.5">
            <button
              type="button"
              onClick={onToggle}
              aria-expanded={expanded}
              aria-label={`${expanded ? "Verberg" : "Toon"} de zoekwoorden van ${page.label}`}
              className="mt-px shrink-0 cursor-pointer rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground"
            >
              <ChevronRight className={cn("size-4 transition-transform", expanded && "rotate-90")} aria-hidden="true" />
            </button>
            <span className="min-w-0">
              <span className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5">
                {page.kind === "page" && page.url ? (
                  <a
                    href={page.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    title={page.url}
                    className={cn(
                      "min-w-0 truncate underline-offset-2 hover:underline",
                      gaining ? "font-semibold" : "font-medium"
                    )}
                  >
                    {page.label}
                  </a>
                ) : (
                  <span className={cn("min-w-0 break-words", gaining ? "font-semibold" : "font-medium")}>
                    {page.label}
                  </span>
                )}
                {page.kind === "new_page" && <Pill tone="amber">Nieuwe pagina</Pill>}
              </span>
              <button
                type="button"
                onClick={onToggle}
                className="cursor-pointer text-xs text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
              >
                {page.keyword_count === 1 ? "1 zoekwoord" : `${formatNumber(page.keyword_count)} zoekwoorden`}
                {!gaining && " · geen extra bezoek"}
              </button>
            </span>
          </span>
        </th>
        <td className={td} />
        <td className={num}>{formatGain(page.visits)}</td>
        <td className={num}>{gaining ? formatDecimal(page.leads) : "0"}</td>
        <td className={cn(num, "whitespace-nowrap", hasValue && gaining && "font-semibold text-green-700 dark:text-green-400")}>
          {money(page.value_eur)}
        </td>
        <td className={num} title="Het hoogste aantal uren van de zoekwoorden op deze pagina; pas de uren per zoekwoord aan">
          <span className="px-1">{formatDecimal(page.hours)}</span>
        </td>
        <td className={cn(num, "whitespace-nowrap")}>
          <span className="inline-flex items-center gap-2">
            <span className={cn(page.rank != null && "font-semibold")}>{money(page.per_hour_eur)}</span>
            {page.rank != null && <Pill tone="blue">top {page.rank}</Pill>}
          </span>
        </td>
      </tr>
      {expanded &&
        rows.map((row) => (
          <PotentialTableRow
            key={row.key}
            row={row}
            customerId={customerId}
            hasValue={hasValue}
            nested
            onSave={onSave}
          />
        ))}
    </>
  )
}

function ShowMore({ visible, total, noun, onMore }: { visible: number; total: number; noun: string; onMore: () => void }) {
  if (total <= visible) return null
  return (
    <div className="flex flex-wrap items-center justify-between gap-2">
      <p className="text-xs text-muted-foreground">
        {formatNumber(visible)} van {formatNumber(total)} {noun}
      </p>
      <Button variant="outline" size="sm" onClick={onMore}>
        Toon meer
        <ChevronDown aria-hidden="true" />
      </Button>
    </div>
  )
}

export type PotentialView = "keywords" | "pages"

/**
 * Tabel "Potentieel per zoekwoord" of "per pagina", in de volgorde van de backend (€ per uur
 * aflopend, zonder winst onderaan). Doel en Uren zijn per zoekwoord in de cel aan te passen (ook
 * onder een uitgeklapte pagina). De totaalrij telt alleen de rijen met winst. Toont 25 rijen
 * (zoekwoorden of pagina's) per keer.
 */
export function PotentieelTable({
  view,
  rows,
  pages,
  totals,
  customerId,
  hasValue,
  businessModel,
  onSave,
}: {
  view: PotentialView
  rows: PotentialRow[]
  pages: PotentialPage[]
  totals: PotentialTotals
  customerId: string
  hasValue: boolean
  businessModel: BusinessModel
  onSave: SaveKeywordFn
}) {
  const [visibleRows, setVisibleRows] = useState(PAGE_SIZE)
  const [visiblePages, setVisiblePages] = useState(PAGE_SIZE)
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set())
  const text = labels(businessModel)
  const byPage = view === "pages"

  const rowsByKey = useMemo(() => new Map(rows.map((row) => [row.key, row])), [rows])
  // In de paginaweergave: uren = som van de paginauren (het maximum per pagina) met winst.
  const pageTotals = useMemo(() => {
    const gaining = pages.filter((page) => page.visits > 0)
    const hours = gaining.reduce((sum, page) => sum + page.hours, 0)
    return { count: gaining.length, hours }
  }, [pages])

  function toggle(key: string) {
    setExpanded((current) => {
      const next = new Set(current)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  }

  const footHours = byPage ? pageTotals.hours : totals.hours
  const footAvg = byPage
    ? totals.value_eur != null && pageTotals.hours > 0
      ? totals.value_eur / pageTotals.hours
      : null
    : totals.avg_per_hour_eur
  const footCount = byPage
    ? `${formatNumber(pageTotals.count)} ${pageTotals.count === 1 ? "pagina" : "pagina's"} met potentieel`
    : `${formatNumber(totals.keywords)} ${totals.keywords === 1 ? "zoekwoord" : "zoekwoorden"} met potentieel`

  return (
    <div className="space-y-3">
      <div className="overflow-x-auto">
        <table className="w-full table-fixed text-[13px]" style={{ minWidth: MIN_WIDTH }}>
          <colgroup>
            <col />
            <col style={{ width: PAGE_WIDTH }} />
            <col style={{ width: SOURCE_WIDTH }} />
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
                {byPage ? "Pagina · zoekwoord" : "Zoekwoord"}
              </th>
              <th scope="col" className={th} title="De pagina die rankt (opent in een nieuw tabblad)">
                Pagina
              </th>
              <th scope="col" className={th} title="PRT, Search Console (GSC), Ahrefs of een Zoekwoordkans">
                Bron
              </th>
              <th scope="col" className={th} title="Zoekopdrachten per maand; ≈ = geschat uit Search Console-vertoningen">
                Volume
              </th>
              <th scope="col" className={th} title="Positie nu">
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
              <th
                scope="col"
                className={th}
                title={
                  byPage
                    ? "Uren werk: per pagina het hoogste aantal van de zoekwoorden; per zoekwoord aan te passen"
                    : "Uren werk; klik op het getal om aan te passen"
                }
              >
                Uren
              </th>
              <th scope="col" className={th}>
                € per uur werk
              </th>
            </tr>
          </thead>
          <tbody>
            {byPage
              ? pages.slice(0, visiblePages).map((page) => (
                  <PageGroupRows
                    key={page.key}
                    page={page}
                    rows={page.keys.map((key) => rowsByKey.get(key)).filter((row): row is PotentialRow => row != null)}
                    expanded={expanded.has(page.key)}
                    onToggle={() => toggle(page.key)}
                    customerId={customerId}
                    hasValue={hasValue}
                    onSave={onSave}
                  />
                ))
              : rows.slice(0, visibleRows).map((row) => (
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
              <th scope="row" colSpan={5} className={cn(td, "rounded-l-md text-left")}>
                Totaal
                <span className="ml-1.5 text-xs font-normal text-muted-foreground">{footCount}</span>
              </th>
              <td className={td} />
              <td className={num}>{formatGain(totals.visits)}</td>
              <td className={num}>{formatDecimal(totals.leads)}</td>
              <td className={cn(num, "whitespace-nowrap")}>{hasValue ? formatEuro(totals.value_eur) : DASH}</td>
              <td className={num}>{formatDecimal(footHours)}</td>
              <td className={cn(num, "rounded-r-md whitespace-nowrap")}>
                {hasValue && footAvg != null ? `${formatEuro(footAvg)} gem.` : DASH}
              </td>
            </tr>
          </tfoot>
        </table>
      </div>
      {byPage ? (
        <ShowMore
          visible={visiblePages}
          total={pages.length}
          noun="pagina's"
          onMore={() => setVisiblePages((value) => value + PAGE_SIZE)}
        />
      ) : (
        <ShowMore
          visible={visibleRows}
          total={rows.length}
          noun="zoekwoorden"
          onMore={() => setVisibleRows((value) => value + PAGE_SIZE)}
        />
      )}
    </div>
  )
}
