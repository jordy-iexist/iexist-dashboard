"use client"

import { useEffect, useState } from "react"
import Link from "next/link"
import { ArrowLeft } from "lucide-react"

import { PrintButton } from "@/components/klanten/zoekwoorden/onderzoek/klantversie/PrintButton"
import { Button } from "@/components/ui/button"
import {
  LET_OP_TEXT,
  fetchPotential,
  formatDecimalBand,
  formatEuro,
  formatEuroBand,
  formatNumber,
  formatNumberBand,
  formatPercent,
  formatPosition,
  gainingRows,
  labels,
  potentialHref,
  urlPath,
  type KeywordPotentialOverview,
  type PotentialRow,
} from "@/lib/keyword-potential"
import { cn } from "@/lib/utils"

/**
 * Print-CSS (A4): de dashboard-chrome verdwijnt, rijen breken niet over twee pagina's en de
 * achtergrondkleuren blijven staan (zoals de klantversie van het zoekwoordonderzoek).
 */
const PRINT_CSS = `
@media print {
  @page { size: A4; margin: 14mm; }
  html, body { background: #fff !important; }
  .offerte, .offerte * { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  [data-slot="sidebar"], [data-slot="sidebar-gap"], [data-slot="sidebar-container"], main > header { display: none !important; }
  [data-slot="sidebar-inset"] { margin: 0 !important; border-radius: 0 !important; box-shadow: none !important; background: #fff !important; }
  main > div { padding: 0 !important; }
  .offerte-keep { break-inside: avoid-page; }
  .offerte tr { break-inside: avoid; }
  .offerte h2 { break-after: avoid; }
}
`

const longDate = new Intl.DateTimeFormat("nl-NL", { day: "numeric", month: "long", year: "numeric" })

const th = "px-2 py-2 text-left text-[11px] font-medium text-slate-500"
const td = "border-b border-slate-100 px-2 py-2.5 align-top tabular-nums"

function Kpi({ value, label }: { value: string; label: string }) {
  return (
    <div className="offerte-keep min-w-0 rounded-xl bg-slate-100 px-4 py-3.5">
      <div className="text-xl leading-tight font-bold tracking-tight text-slate-900">{value}</div>
      <div className="mt-1 text-xs leading-snug text-slate-600">{label}</div>
    </div>
  )
}

/** Pagina in de offerte: het pad, "Nieuwe pagina" bij een kans, anders "–". */
function pageText(row: PotentialRow) {
  if (row.kind === "new_page") return "Nieuwe pagina"
  return row.url ? urlPath(row.url) : "–"
}

function Content({ overview, customerName, domain }: { overview: KeywordPotentialOverview; customerName: string; domain: string }) {
  const rows = gainingRows(overview.rows)
  const { totals, assumptions, curve, has_value: hasValue } = overview
  const text = labels(assumptions.business_model)
  const today = longDate.format(new Date())

  return (
    <article className="offerte space-y-7 rounded-xl border bg-white px-8 py-8 text-slate-800 print:rounded-none print:border-0 print:p-0">
      <header className="offerte-keep space-y-1 border-b border-slate-200 pb-4">
        <p className="text-xs tracking-wide text-slate-500 uppercase">Omzetpotentieel uit Google</p>
        <h1 className="text-2xl font-bold text-slate-900">{customerName}</h1>
        <p className="text-sm text-slate-500">
          {overview.customer_domain || domain} · {today}
        </p>
      </header>

      <section className="offerte-keep space-y-3">
        <p className="text-sm leading-relaxed">
          Wat het oplevert als de zoekwoorden hieronder stijgen naar de doelpositie in Google, per maand. Alle
          getallen zijn een bandbreedte (70%–130% van de schatting), op basis van het zoekvolume, de klikkans per
          positie en de aannames onderaan.
        </p>
        <div className={cn("grid gap-3", hasValue ? "sm:grid-cols-3" : "sm:grid-cols-2")}>
          {hasValue && <Kpi value={formatEuroBand(totals.value_eur)} label="extra omzet per maand" />}
          <Kpi value={formatNumberBand(totals.visits)} label="extra bezoekers per maand" />
          <Kpi value={formatDecimalBand(totals.leads)} label={`${text.extraLeads.toLowerCase()} per maand`} />
        </div>
        {!hasValue && (
          <p className="rounded-lg border border-slate-200 px-3 py-2 text-xs text-slate-600">
            {text.value} is nog niet ingevuld; daarom staan hier alleen bezoekers en {text.leads}, zonder bedrag in
            euro&apos;s.
          </p>
        )}
      </section>

      <section className="space-y-2">
        <h2 className="text-base font-semibold text-slate-900">Per zoekwoord</h2>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[680px] text-[13px]">
            <thead>
              <tr className="bg-slate-50">
                <th scope="col" className={cn(th, "rounded-l-md")}>
                  Zoekwoord
                </th>
                <th scope="col" className={cn(th, "w-36")}>
                  Pagina
                </th>
                <th scope="col" className={cn(th, "w-24")}>
                  Positie nu → doel
                </th>
                <th scope="col" className={cn(th, "w-32")}>
                  Extra bezoekers
                </th>
                <th scope="col" className={cn(th, "w-28", !hasValue && "rounded-r-md")}>
                  {text.extraLeads}
                </th>
                {hasValue && (
                  <th scope="col" className={cn(th, "w-40 rounded-r-md")}>
                    Waarde per maand
                  </th>
                )}
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.key}>
                  <th scope="row" className={cn(td, "text-left font-semibold text-slate-900")}>
                    {row.keyword}
                  </th>
                  <td
                    className={cn(td, "text-xs break-all", row.kind === "new_page" ? "font-medium text-slate-900" : "text-slate-600")}
                  >
                    {pageText(row)}
                  </td>
                  <td className={cn(td, "whitespace-nowrap")}>
                    {formatPosition(row.position)} → {row.target}
                  </td>
                  <td className={cn(td, "whitespace-nowrap")}>{formatNumberBand(row.visits)}</td>
                  <td className={cn(td, "whitespace-nowrap")}>{formatDecimalBand(row.leads)}</td>
                  {hasValue && (
                    <td className={cn(td, "font-semibold whitespace-nowrap text-green-700")}>
                      {formatEuroBand(row.value_eur)}
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr className="bg-slate-50 font-semibold text-slate-900">
                <th scope="row" className={cn(td, "rounded-l-md border-b-0 text-left")}>
                  Totaal ({formatNumber(totals.keywords)} {totals.keywords === 1 ? "zoekwoord" : "zoekwoorden"})
                </th>
                <td className={cn(td, "border-b-0")} />
                <td className={cn(td, "border-b-0")} />
                <td className={cn(td, "border-b-0 whitespace-nowrap")}>{formatNumberBand(totals.visits)}</td>
                <td className={cn(td, "border-b-0 whitespace-nowrap", !hasValue && "rounded-r-md")}>
                  {formatDecimalBand(totals.leads)}
                </td>
                {hasValue && (
                  <td className={cn(td, "rounded-r-md border-b-0 whitespace-nowrap")}>
                    {formatEuroBand(totals.value_eur)}
                  </td>
                )}
              </tr>
            </tfoot>
          </table>
        </div>
        <p className="text-xs text-slate-500">
          Positie &quot;–&quot; = nu niet in de top 100 van Google. &quot;Nieuwe pagina&quot; = een pagina die nog
          gemaakt moet worden.
        </p>
      </section>

      <section className="offerte-keep space-y-2">
        <h2 className="text-base font-semibold text-slate-900">Gebruikte aannames</h2>
        <dl className="grid gap-x-6 gap-y-1.5 text-[13px] sm:grid-cols-2">
          <div className="flex justify-between gap-3 border-b border-slate-100 py-1">
            <dt className="text-slate-500">{text.visitToLead}</dt>
            <dd className="font-medium tabular-nums">{formatPercent(assumptions.visit_to_lead, 2)}</dd>
          </div>
          {text.leadToClient && (
            <div className="flex justify-between gap-3 border-b border-slate-100 py-1">
              <dt className="text-slate-500">{text.leadToClient}</dt>
              <dd className="font-medium tabular-nums">{formatPercent(assumptions.lead_to_client, 2)}</dd>
            </div>
          )}
          <div className="flex justify-between gap-3 border-b border-slate-100 py-1">
            <dt className="text-slate-500">{text.value}</dt>
            <dd className="font-medium tabular-nums">
              {assumptions.client_value_eur == null ? "niet ingevuld" : formatEuro(assumptions.client_value_eur)}
            </dd>
          </div>
          <div className="flex justify-between gap-3 border-b border-slate-100 py-1">
            <dt className="text-slate-500">Klikkans per positie</dt>
            <dd className="text-right font-medium">
              {curve.source === "own"
                ? `eigen Search Console-data${curve.days > 0 ? ` (${curve.days} dagen)` : ""}`
                : "standaardcurve"}
            </dd>
          </div>
        </dl>
      </section>

      <p className="offerte-keep rounded-xl border border-amber-300 bg-amber-50 px-5 py-3.5 text-[13px] text-amber-900">
        <span className="font-semibold">Let op</span> <span className="ml-2">{LET_OP_TEXT}</span>
      </p>
    </article>
  )
}

/**
 * Klantversie van het omzetpotentieel ("Exporteer naar offerte"): per zoekwoord nu → doel en
 * extra bezoekers, aanvragen (webshop: bestellingen) en waarde als bandbreedte (70%–130%), de totalen, de aannames en
 * de "Let op"-tekst. Zonder uren en € per uur (dat is intern). PDF via "Opslaan als PDF".
 */
export function OfferteView({
  customerId,
  customerName,
  domain,
}: {
  customerId: string
  customerName: string
  domain: string
}) {
  const [overview, setOverview] = useState<KeywordPotentialOverview | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let ignore = false
    fetchPotential(customerId)
      .then((next) => {
        if (!ignore) setOverview(next)
      })
      .catch((err: unknown) => {
        if (!ignore) setError(err instanceof Error && err.message ? err.message : "Het potentieel kon niet worden opgehaald.")
      })
    return () => {
      ignore = true
    }
  }, [customerId])

  const empty = overview !== null && (overview.state !== "ok" || gainingRows(overview.rows).length === 0)

  return (
    <div className="mx-auto w-full max-w-4xl space-y-4 print:max-w-none">
      <style>{PRINT_CSS}</style>

      <div className="flex flex-wrap items-center justify-between gap-2 print:hidden">
        <Button asChild variant="ghost" size="sm">
          <Link href={potentialHref(customerId)}>
            <ArrowLeft aria-hidden="true" />
            Terug naar Omzetpotentieel
          </Link>
        </Button>
        {overview && !empty && <PrintButton size="default" />}
      </div>

      {error ? (
        <p role="alert" className="rounded-md border border-red-300 bg-card px-3 py-2 text-sm text-red-700">
          {error}
        </p>
      ) : !overview ? (
        <p className="text-sm text-muted-foreground">Omzetpotentieel laden…</p>
      ) : empty ? (
        <p className="rounded-lg border border-dashed px-4 py-5 text-[13px] text-muted-foreground">
          {overview.state !== "ok" && overview.prt_message
            ? overview.prt_message
            : "Er zijn geen zoekwoorden met potentieel om in een offerte te zetten."}
        </p>
      ) : (
        <Content overview={overview} customerName={customerName} domain={domain} />
      )}
    </div>
  )
}
