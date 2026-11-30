"use client"

import { useEffect, useState } from "react"
import { Printer } from "lucide-react"

import { formatInt, formatShortDate } from "@/components/klanten/analyses/result-parts"
import { Button } from "@/components/ui/button"
import {
  PRIORITY_LABELS,
  RESEARCH_INTENT_LABELS,
  fetchResearch,
  type KeywordResearchOverview,
  type ResearchGroup,
} from "@/lib/keyword-research"

// Verberg de dashboard-chrome (sidebar, header) bij afdrukken, zoals de checklist-print.
const PRINT_CSS = `
@media print {
  [data-slot="sidebar"], [data-slot="sidebar-gap"], [data-slot="sidebar-container"], main > header { display: none !important; }
  main > div { padding: 0 !important; }
  .research-group { break-inside: avoid-page; }
  .research-group tr { break-inside: avoid; }
  @page { margin: 14mm; }
}
`

const th = "border-b px-2 py-1.5 text-left text-xs font-semibold text-muted-foreground"
const td = "border-b px-2 py-1.5 align-top"

const dash = <span className="text-muted-foreground">—</span>

function GroupSection({ group }: { group: ResearchGroup }) {
  return (
    <section className="research-group space-y-2">
      <div className="border-b pb-1">
        <h2 className="text-base font-semibold">{group.name}</h2>
        <p className="text-xs text-muted-foreground">
          {RESEARCH_INTENT_LABELS[group.intent]}
          {` · Prioriteit: ${group.priority ? PRIORITY_LABELS[group.priority] : "—"}`}
          {` · Landingspagina: ${group.landing.label}`}
          {` · ${formatInt(group.count)} ${group.count === 1 ? "zoekwoord" : "zoekwoorden"}, ${formatInt(group.volume)} zoekopdrachten per maand`}
        </p>
      </div>
      {group.keywords.length > 0 && (
        <table className="w-full text-[13px]">
          <thead>
            <tr>
              <th scope="col" className={th}>
                Zoekwoord
              </th>
              <th scope="col" className={`${th} w-24 text-right`}>
                Volume
              </th>
              <th scope="col" className={`${th} w-20 text-right`}>
                Positie
              </th>
              <th scope="col" className={`${th} w-56`}>
                Beste concurrent
              </th>
            </tr>
          </thead>
          <tbody>
            {group.keywords.map((keyword) => (
              <tr key={keyword.key}>
                <td className={td}>{keyword.keyword}</td>
                <td className={`${td} text-right tabular-nums`}>{formatInt(keyword.volume)}</td>
                <td className={`${td} text-right tabular-nums`}>
                  {keyword.position == null ? dash : `#${Math.round(keyword.position)}`}
                </td>
                <td className={td}>
                  {keyword.best_competitor ? (
                    <>
                      {keyword.best_competitor.domain}{" "}
                      <span className="text-muted-foreground tabular-nums">
                        #{Math.round(keyword.best_competitor.position)}
                      </span>
                    </>
                  ) : (
                    dash
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}

/**
 * Printversie van het zoekwoordonderzoek: alleen de aangevinkte groepen, per groep de intentie,
 * prioriteit en landingspagina en de zoekwoorden met volume, positie en beste concurrent. Geen
 * KD, DR of CPC. Een PDF maak je met "Opslaan als PDF" in het printvenster.
 */
export function OnderzoekPrint({
  customerId,
  customerName,
  domain,
}: {
  customerId: string
  customerName: string
  domain: string
}) {
  const [overview, setOverview] = useState<KeywordResearchOverview | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    fetchResearch(customerId)
      .then(setOverview)
      .catch((err: Error) => setError(err.message || "Het onderzoek kon niet worden opgehaald."))
  }, [customerId])

  if (error) return <p className="rounded-md border border-red-300 bg-card px-3 py-2 text-sm text-red-700">{error}</p>
  if (!overview) return <p className="text-sm text-muted-foreground">Zoekwoordonderzoek laden…</p>

  const groups = overview.groups.filter((group) => group.included)
  const keywords = groups.reduce((sum, group) => sum + group.count, 0)
  const volume = groups.reduce((sum, group) => sum + group.volume, 0)
  const completedAt = formatShortDate(overview.completed_at)
  const printedAt = formatShortDate(new Date().toISOString())

  return (
    <div className="mx-auto w-full max-w-4xl space-y-6 print:max-w-none">
      <style>{PRINT_CSS}</style>

      <header className="flex flex-wrap items-start gap-4 border-b pb-4">
        <div className="min-w-0 flex-1">
          <p className="text-xs tracking-wide text-muted-foreground uppercase">Zoekwoordonderzoek</p>
          <h1 className="text-2xl font-bold text-primary">{customerName}</h1>
          <p className="text-sm text-muted-foreground">{overview.customer_domain || domain}</p>
          <p className="mt-1 text-xs text-muted-foreground">
            {completedAt ? `Onderzoek: ${completedAt}` : "Nog geen onderzoek"}
            {printedAt ? ` · Afgedrukt: ${printedAt}` : ""}
          </p>
        </div>
        {overview.has_result && (
          <p className="text-sm">
            {formatInt(groups.length)} {groups.length === 1 ? "groep" : "groepen"}
            <br />
            <span className="text-xs text-muted-foreground">
              {formatInt(keywords)} zoekwoorden · {formatInt(volume)} /mnd
            </span>
          </p>
        )}
        <Button onClick={() => window.print()} className="print:hidden">
          <Printer /> Afdrukken / opslaan als PDF
        </Button>
      </header>

      {!overview.has_result ? (
        <p className="text-sm text-muted-foreground">Er is nog geen zoekwoordonderzoek voor deze klant.</p>
      ) : groups.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          Er zijn geen groepen aangevinkt. Vink op het scherm Zoekwoordonderzoek aan welke groepen naar de klant gaan.
        </p>
      ) : (
        groups.map((group) => <GroupSection key={group.id} group={group} />)
      )}
    </div>
  )
}
