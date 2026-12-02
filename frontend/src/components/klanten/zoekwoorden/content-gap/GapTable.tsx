"use client"

import Link from "next/link"
import { Loader2, Undo2 } from "lucide-react"

import { checkboxClass } from "@/components/klanten/analyses/form-controls"
import { formatInt } from "@/components/klanten/analyses/result-parts"
import { IntentPill } from "@/components/klanten/zoekwoorden/IntentPill"
import { Pill } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { domainLabel, type GapExcludedRow, type GapKeyword } from "@/lib/keyword-content-gap"
import { keywordDetailHref } from "@/lib/keyword-detail"
import { cn } from "@/lib/utils"

// Kolombreedtes in px (inclusief de opvulling van de cel); het zoekwoord krijgt de rest.
const SELECT_WIDTH = 40
const KEYWORD_MIN_WIDTH = 260
const VOLUME_WIDTH = 86
const KD_WIDTH = 60
const INTENT_WIDTH = 126
const DOMAIN_WIDTH = 86
const CUSTOMER_WIDTH = 80

const th = "bg-muted p-2 text-left text-xs font-semibold text-muted-foreground first:rounded-l-md last:rounded-r-md"
const td = "px-2 py-[11px] align-middle"
const num = cn(td, "tabular-nums")

/**
 * Positie als "#4". Concurrenten: 1–3 groen, 4–10 donker. De klant staat hier per definitie
 * niet in de top 10: een positie daarbuiten is oranje. Geen positie: "—".
 */
function Position({ value, own = false }: { value: number | null; own?: boolean }) {
  if (value == null) {
    return (
      <span className="text-muted-foreground/60">
        —<span className="sr-only">{own ? "Niet gevonden" : "Niet in de top 10"}</span>
      </span>
    )
  }
  const rank = Math.round(value)
  const className =
    rank <= 3
      ? "font-semibold text-green-700 dark:text-green-400"
      : rank <= 10
        ? "font-semibold text-foreground"
        : own
          ? "font-semibold text-orange-600 dark:text-orange-400"
          : "text-muted-foreground"
  return <span className={cn("tabular-nums", className)}>#{rank}</span>
}

/** Kop met het domein zonder "www." en extensie; het volledige domein staat in de `title`. */
function DomainHeader({ domain, label }: { domain: string; label?: string }) {
  return (
    <th scope="col" className={th} title={domain}>
      <span className="block truncate">{label ?? domainLabel(domain)}</span>
    </th>
  )
}

/** Grijze rij voor een door Claude uitgesloten zoekwoord, met de reden en "Weer meetellen". */
function ExcludedTableRow({
  row,
  competitorCount,
  pending,
  disabled,
  onRestore,
}: {
  row: GapExcludedRow
  competitorCount: number
  pending: boolean
  disabled: boolean
  onRestore: (key: string, included: boolean) => void
}) {
  return (
    <tr className="border-b bg-muted/40 text-muted-foreground">
      <td className={td}>
        <span className="sr-only">Uitgesloten</span>
      </td>
      <th scope="row" className={cn(td, "text-left font-medium break-words")}>
        {row.keyword}
      </th>
      <td colSpan={3} className={td}>
        <span className="text-xs">Uitgesloten: {row.label}</span>
      </td>
      <td colSpan={competitorCount + 1} className={td}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-xs tabular-nums">{formatInt(row.competitors_count)} in de top 10</span>
          <Button
            size="sm"
            variant="outline"
            disabled={disabled}
            onClick={() => onRestore(row.key, true)}
            aria-label={`Weer meetellen: ${row.keyword}`}
          >
            {pending ? <Loader2 className="animate-spin" aria-hidden="true" /> : <Undo2 aria-hidden="true" />}
            Weer meetellen
          </Button>
        </div>
      </td>
    </tr>
  )
}

/**
 * Tabel "Gap-zoekwoorden": vinkjes voor de selectie, één kolom per concurrent en de klant als
 * laatste kolom. Met "Uitgesloten tonen" staan de uitgesloten zoekwoorden grijs onderaan.
 */
export function GapTable({
  customerId,
  keywords,
  total,
  excluded,
  competitors,
  customerName,
  customerDomain,
  selection,
  onSelectionChange,
  selectionDisabled,
  pendingKey,
  restoreDisabled,
  onRestore,
}: {
  customerId: string
  /** De zichtbare (gefilterde) zoekwoorden. */
  keywords: GapKeyword[]
  /** Aantal zoekwoorden zonder filters; alleen meegeven als er gefilterd wordt ("{x} van {y}"). */
  total: number | null
  /** Uitgesloten zoekwoorden onderaan; leeg als "Uitgesloten tonen" uit staat. */
  excluded: GapExcludedRow[]
  /** Domeinen in kolomvolgorde. */
  competitors: string[]
  customerName: string
  customerDomain: string
  selection: ReadonlySet<string>
  onSelectionChange: (next: Set<string>) => void
  selectionDisabled: boolean
  pendingKey: string | null
  restoreDisabled: boolean
  onRestore: (key: string, included: boolean) => void
}) {
  const minWidth =
    SELECT_WIDTH +
    KEYWORD_MIN_WIDTH +
    VOLUME_WIDTH +
    KD_WIDTH +
    INTENT_WIDTH +
    DOMAIN_WIDTH * competitors.length +
    CUSTOMER_WIDTH

  const selectedVisible = keywords.filter((row) => selection.has(row.key)).length
  const allSelected = keywords.length > 0 && selectedVisible === keywords.length

  // Kop: alles wat zichtbaar is (de)selecteren; weggefilterde zoekwoorden blijven zoals ze zijn.
  function toggleAll(checked: boolean) {
    const next = new Set(selection)
    for (const row of keywords) {
      if (checked) next.add(row.key)
      else next.delete(row.key)
    }
    onSelectionChange(next)
  }

  function toggleOne(key: string, checked: boolean) {
    const next = new Set(selection)
    if (checked) next.add(key)
    else next.delete(key)
    onSelectionChange(next)
  }

  return (
    <div className="space-y-2">
      {total != null && (
        <p className="text-xs text-muted-foreground" aria-live="polite">
          {formatInt(keywords.length)} van {formatInt(total)} zoekwoorden
        </p>
      )}
      <div className="overflow-x-auto">
        <table className="w-full table-fixed text-[13px]" style={{ minWidth }}>
          <colgroup>
            <col style={{ width: SELECT_WIDTH }} />
            <col />
            <col style={{ width: VOLUME_WIDTH }} />
            <col style={{ width: KD_WIDTH }} />
            <col style={{ width: INTENT_WIDTH }} />
            {competitors.map((domain) => (
              <col key={domain} style={{ width: DOMAIN_WIDTH }} />
            ))}
            <col style={{ width: CUSTOMER_WIDTH }} />
          </colgroup>
          <thead>
            <tr>
              <th scope="col" className={th}>
                <input
                  type="checkbox"
                  className={checkboxClass}
                  aria-label={allSelected ? "Zichtbare zoekwoorden deselecteren" : "Zichtbare zoekwoorden selecteren"}
                  checked={allSelected}
                  ref={(element) => {
                    if (element) element.indeterminate = selectedVisible > 0 && !allSelected
                  }}
                  onChange={(event) => toggleAll(event.target.checked)}
                  disabled={selectionDisabled || keywords.length === 0}
                />
              </th>
              <th scope="col" className={th}>
                Zoekwoord
              </th>
              <th scope="col" className={th}>
                Volume
              </th>
              <th scope="col" className={th}>
                KD
              </th>
              <th scope="col" className={th}>
                Intentie
              </th>
              {competitors.map((domain) => (
                <DomainHeader key={domain} domain={domain} />
              ))}
              <DomainHeader domain={customerDomain || customerName} label={customerName} />
            </tr>
          </thead>
          <tbody>
            {keywords.length === 0 && (
              <tr className="border-b">
                <td colSpan={5 + competitors.length + 1} className={cn(td, "text-center text-muted-foreground")}>
                  Geen zoekwoorden die aan de filters voldoen.
                </td>
              </tr>
            )}
            {keywords.map((row) => (
              <tr key={row.key} className={cn("border-b", selection.has(row.key) && "bg-primary/5")}>
                <td className={td}>
                  <input
                    type="checkbox"
                    className={checkboxClass}
                    aria-label={`Selecteren: ${row.keyword}`}
                    checked={selection.has(row.key)}
                    onChange={(event) => toggleOne(row.key, event.target.checked)}
                    disabled={selectionDisabled}
                  />
                </td>
                <th scope="row" className={cn(td, "text-left font-semibold break-words")}>
                  <Link
                    href={keywordDetailHref(customerId, row.keyword)}
                    className="underline-offset-2 hover:underline"
                    title="Naar Zoekwoorddetail"
                  >
                    {row.keyword}
                  </Link>
                  {row.restored && (
                    <Pill tone="blue" className="ml-1.5 align-middle">
                      weer meegeteld
                    </Pill>
                  )}
                </th>
                <td className={num}>{formatInt(row.volume)}</td>
                <td className={num}>{formatInt(row.kd)}</td>
                <td className={td}>
                  <IntentPill intents={row.intents} />
                </td>
                {competitors.map((domain) => (
                  <td key={domain} className={td}>
                    <Position value={row.positions[domain] ?? null} />
                  </td>
                ))}
                <td className={td}>
                  <Position value={row.own_position} own />
                </td>
              </tr>
            ))}
            {excluded.map((row) => (
              <ExcludedTableRow
                key={`uitgesloten-${row.key}`}
                row={row}
                competitorCount={competitors.length}
                pending={pendingKey === row.key}
                disabled={restoreDisabled}
                onRestore={onRestore}
              />
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
