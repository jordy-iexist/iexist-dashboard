"use client"

import { useState } from "react"
import Link from "next/link"
import { Loader2 } from "lucide-react"

import { EmptyState } from "@/components/analytics/states"
import { moreButtonClass } from "@/components/bureau/SignalsCard"
import { ResultCard } from "@/components/klanten/analyses/result-parts"
import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import { Pill } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { customerHref } from "@/lib/active-customer"
import {
  formatDateTime,
  formatLongDate,
  formatRange,
  type ImpactRow,
  type ImpactRowState,
  type UpdateImpact,
} from "@/lib/google-updates"
import { cn } from "@/lib/utils"

// Klant en Toelichting delen de resterende ruimte; de rest heeft een vaste breedte.
const COLUMNS: { label: string; width?: number }[] = [
  { label: "Klant" },
  { label: "Klikken", width: 120 },
  { label: "Toelichting" },
  { label: "Actie", width: 150 },
]

/** Vaste toelichting per toestand; een `note` van de backend gaat voor. */
const EXPLANATIONS: Record<ImpactRowState, string> = {
  down: "Meer dan 10% minder klikken dan in de weken ervoor.",
  up: "Meer dan 10% meer klikken dan in de weken ervoor.",
  flat: "Binnen de normale schommeling.",
  low_volume: "Te weinig klikken om iets over te zeggen.",
  no_baseline: "Search Console heeft geen cijfers van vóór de update.",
  no_property: "Staat niet in Search Console.",
  property_inaccessible: "Geen toegang (meer) tot de Search Console-property.",
  error: "Klikken niet opgehaald.",
}

/** Aantal rijen dat zonder uitklappen zichtbaar is. */
const COLLAPSED_ROWS = 15
const TABLE_ID = "google-update-klanten"

const td = "px-2 py-3 align-middle"
const dash = <span className="text-muted-foreground">–</span>
const linkClass =
  "rounded-sm underline-offset-2 outline-none hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/50"
const actionLinkClass =
  "rounded-sm text-[13px] font-semibold text-primary underline-offset-4 outline-none hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/50"

/** "−18%", "+11%" of "0%"; null = "–". */
function formatDeltaPct(value: number | null) {
  if (value == null || Number.isNaN(value)) return null
  const rounded = Math.round(value)
  if (rounded === 0) return "0%"
  return `${rounded > 0 ? "+" : "−"}${Math.abs(rounded).toLocaleString("nl-NL")}%`
}

function Clicks({ row }: { row: ImpactRow }) {
  const delta = formatDeltaPct(row.delta_pct)
  const measured = row.state === "down" || row.state === "up" || row.state === "flat"
  if (!measured || !delta) return dash
  return (
    <span className="flex flex-col tabular-nums">
      <span
        className={cn(
          "font-semibold",
          row.state === "down" && "text-red-700 dark:text-red-400",
          row.state === "up" && "text-green-700 dark:text-green-400"
        )}
      >
        {delta}
      </span>
      {row.clicks_before != null && row.clicks != null && (
        <span className="text-xs text-muted-foreground">
          {row.clicks_before.toLocaleString("nl-NL")} → {row.clicks.toLocaleString("nl-NL")}
          <span className="sr-only"> klikken, voor en na</span>
        </span>
      )}
    </span>
  )
}

function Action({ row }: { row: ImpactRow }) {
  switch (row.state) {
    case "down":
      return (
        <Link href={customerHref("searchConsole", row.customer_id)} className={actionLinkClass}>
          Naar Search Console →
        </Link>
      )
    case "up":
      return <span>Vasthouden</span>
    case "flat":
      return <span className="text-muted-foreground">Afwachten</span>
    case "no_property":
    case "property_inaccessible":
      return (
        <Link href={customerHref("profiel", row.customer_id)} className={actionLinkClass}>
          Naar klantprofiel →
        </Link>
      )
    default:
      return dash
  }
}

function ImpactRowView({ row }: { row: ImpactRow }) {
  const explanation = row.note?.trim() || EXPLANATIONS[row.state] || "Klikken niet opgehaald."
  return (
    <tr className="border-b">
      <td className={cn(td, "font-semibold break-words")}>
        <Link href={customerHref("home", row.customer_id)} className={linkClass}>
          {row.customer_name || "Onbekende klant"}
        </Link>
      </td>
      <td className={td}>
        <Clicks row={row} />
      </td>
      <td className={cn(td, "break-words text-muted-foreground")}>{explanation}</td>
      <td className={td}>
        <Action row={row} />
      </td>
    </tr>
  )
}

function Table({ rows }: { rows: ImpactRow[] }) {
  const [expanded, setExpanded] = useState(false)
  const hiddenCount = Math.max(0, rows.length - COLLAPSED_ROWS)
  const visible = expanded ? rows : rows.slice(0, COLLAPSED_ROWS)

  if (rows.length === 0) {
    return <EmptyState className="py-6">Er zijn geen klanten gemeten.</EmptyState>
  }

  return (
    <>
      <div id={TABLE_ID} className="overflow-x-auto">
        <table className="w-full min-w-[640px] table-fixed text-[13px]">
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
                  className="bg-muted p-2 text-left text-xs font-semibold text-muted-foreground first:rounded-l-md last:rounded-r-md"
                >
                  {column.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visible.map((row) => (
              <ImpactRowView key={row.customer_id} row={row} />
            ))}
          </tbody>
        </table>
      </div>

      {hiddenCount > 0 && (
        <button
          type="button"
          aria-expanded={expanded}
          aria-controls={TABLE_ID}
          onClick={() => setExpanded((current) => !current)}
          className={moreButtonClass}
        >
          {expanded
            ? "Minder tonen"
            : `+ ${hiddenCount} ${hiddenCount === 1 ? "andere klant" : "andere klanten"} tonen`}
        </button>
      )}
    </>
  )
}

/** Melding in plaats van de tabel (gestippeld, zoals een kaart zonder gegevens). */
function Message({ children, action }: { children: React.ReactNode; action?: React.ReactNode }) {
  return (
    <div className="flex flex-col items-start gap-3 rounded-lg border border-dashed px-4 py-5 text-sm">
      <p className="text-muted-foreground">{children}</p>
      {action}
    </div>
  )
}

/** Omschrijving van het meetvenster, of een algemene zin zonder venster. */
function describeWindow(impact: UpdateImpact) {
  const span = impact.window
  const current = span ? formatRange(span.current_start, span.current_end) : null
  const previous = span ? formatRange(span.previous_start, span.previous_end) : null
  if (current && previous) {
    return `Klikken uit Google van ${current}, vergeleken met dezelfde weekdagen van ${previous}.`
  }
  return "Klikken uit Google tijdens de uitrol, vergeleken met dezelfde weekdagen in de weken ervoor."
}

/** Kaart "Klikken bij onze klanten rond deze update": tabel per klant of een melding per toestand. */
export function ImpactTable({
  impact,
  measuring,
  measureError,
  onMeasure,
}: {
  impact: UpdateImpact
  measuring: boolean
  measureError: string | null
  onMeasure: () => void
}) {
  const measureButton = (label: string) =>
    measuring ? (
      <p role="status" className="flex items-center gap-2 text-[13px] text-muted-foreground">
        <Loader2 className="size-4 shrink-0 animate-spin" aria-hidden="true" />
        Bezig met meten, dit duurt ongeveer een halve minuut…
      </p>
    ) : (
      <Button type="button" size="sm" variant="secondary" onClick={onMeasure}>
        {label}
      </Button>
    )

  let content: React.ReactNode
  switch (impact.state) {
    case "ok":
      content = (
        <>
          <Table rows={impact.rows} />
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
            {impact.measured_at && <span>Gemeten op {formatDateTime(impact.measured_at)}</span>}
            {measuring ? (
              <span role="status" className="flex items-center gap-1.5">
                <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
                Bezig met meten, dit duurt ongeveer een halve minuut…
              </span>
            ) : (
              <button type="button" onClick={onMeasure} className={moreButtonClass}>
                Opnieuw meten
              </button>
            )}
          </div>
        </>
      )
      break
    case "not_started":
      content = (
        <Message>De uitrol is nog niet gestart. Zodra Google begint, meten we hier de klikken per klant.</Message>
      )
      break
    case "too_early": {
      const from = formatLongDate(impact.measurable_from)
      content = (
        <Message>
          Nog te vroeg om te meten. Search Console loopt een paar dagen achter;{" "}
          {from ? `de eerste cijfers staan er vanaf ${from}.` : "de eerste cijfers volgen binnenkort."}
        </Message>
      )
      break
    }
    case "not_applicable":
      content = (
        <Message>Deze update gaat over Discover. Dat staat niet in de klikcijfers die we per klant meten.</Message>
      )
      break
    case "not_configured":
      content = <Message action={measureButton("Opnieuw meten")}>Search Console is niet gekoppeld.</Message>
      break
    case "token_expired":
      content = (
        <Message action={measureButton("Opnieuw meten")}>De koppeling met Search Console is verlopen.</Message>
      )
      break
    case "error":
      content = (
        <Message action={measureButton("Opnieuw meten")}>
          {impact.message?.trim() || "De klikken konden niet worden gemeten."}
        </Message>
      )
      break
    default:
      // not_measured, none en een onbekende toestand.
      content = (
        <Message action={measureButton("Klikken meten")}>De klikken rond deze update zijn nog niet gemeten.</Message>
      )
  }

  return (
    <ResultCard
      id="google-update-klikken"
      title="Klikken bij onze klanten rond deze update"
      description={describeWindow(impact)}
      aside={impact.state === "ok" && impact.provisional ? <Pill tone="amber">Voorlopig</Pill> : undefined}
    >
      {impact.state === "ok" && impact.provisional && (
        <p className="-mt-2 text-[13px] text-muted-foreground">
          Het meetvenster groeit nog; de cijfers worden dagelijks bijgewerkt.
        </p>
      )}
      {measureError && <Notice tone="red">{measureError}</Notice>}
      {content}
    </ResultCard>
  )
}
