"use client"

import { useState } from "react"
import { ChevronDown, Download, FileSpreadsheet, Printer } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import {
  PRIORITY_LABELS,
  RESEARCH_INTENT_LABELS,
  researchPrintHref,
  type KeywordResearchOverview,
} from "@/lib/keyword-research"

type Cell = string | number | null

const HEADERS = [
  "Groep",
  "Mee naar klant",
  "Intentie",
  "Prioriteit",
  "Landingspagina",
  "Zoekwoord",
  "Volume",
  "KD",
  "Positie",
  "URL klant",
  "Beste concurrent",
  "Positie concurrent",
]

/** Eén CSV-cel: formulebescherming en quotes waar nodig (zoals de export van CTR-kansen). */
function csvCell(value: Cell) {
  if (value == null) return ""
  let cell = String(value)
  // Tekst die met =, +, - of @ begint, zou Excel als formule uitvoeren.
  if (typeof value === "string" && /^[=+\-@]/.test(cell)) cell = `'${cell}`
  if (/[;"\r\n]/.test(cell)) cell = `"${cell.replace(/"/g, '""')}"`
  return cell
}

function round(value: number | null) {
  return value == null ? null : Math.round(value)
}

/** Eén regel per zoekwoord, in de volgorde van de groepen; ook de niet-aangevinkte groepen. */
function toCsv(overview: KeywordResearchOverview) {
  const lines: Cell[][] = [HEADERS]
  for (const group of overview.groups) {
    for (const keyword of group.keywords) {
      lines.push([
        group.name,
        group.included ? "ja" : "nee",
        RESEARCH_INTENT_LABELS[group.intent],
        group.priority ? PRIORITY_LABELS[group.priority] : null,
        group.landing.label,
        keyword.keyword,
        round(keyword.volume),
        round(keyword.kd),
        round(keyword.position),
        keyword.url,
        keyword.best_competitor?.domain ?? null,
        round(keyword.best_competitor?.position ?? null),
      ])
    }
  }
  return lines.map((line) => line.map(csvCell).join(";")).join("\r\n") + "\r\n"
}

/** Bestandsnaamdeel zonder tekens die een bestandssysteem niet lust. */
function safeName(value: string) {
  return value.replace(/[^a-zA-Z0-9.-]+/g, "-").replace(/^-+|-+$/g, "") || "site"
}

/**
 * "Exporteren (PDF / CSV)": CSV voor Excel of Google Sheets (`;` als scheidingsteken, UTF-8 met
 * BOM, CRLF), of de printpagina in een nieuw tabblad om als PDF op te slaan.
 */
export function ExportMenu({
  customerId,
  overview,
}: {
  customerId: string
  overview: KeywordResearchOverview | null
}) {
  const [open, setOpen] = useState(false)
  const disabled = !overview?.has_result || overview.groups.length === 0

  function downloadCsv() {
    if (!overview) return
    const date = (overview.completed_at ?? new Date().toISOString()).slice(0, 10)
    const filename = `zoekwoordonderzoek-${safeName(overview.customer_domain)}-${safeName(date)}.csv`
    const blob = new Blob(["﻿", toCsv(overview)], { type: "text/csv;charset=utf-8" })
    const url = URL.createObjectURL(blob)
    const link = document.createElement("a")
    link.href = url
    link.download = filename
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
    setOpen(false)
  }

  const itemClass =
    "flex w-full cursor-pointer items-start gap-2.5 rounded-sm px-2 py-2 text-left text-[13px] hover:bg-muted focus-visible:bg-muted focus-visible:outline-none"

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          variant="outline"
          disabled={disabled}
          title={disabled ? "Er is nog geen onderzoek om te exporteren." : undefined}
        >
          <Download aria-hidden="true" />
          Exporteren (PDF / CSV)
          <ChevronDown aria-hidden="true" />
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-72 p-1">
        <a
          href={researchPrintHref(customerId)}
          target="_blank"
          rel="noopener noreferrer"
          onClick={() => setOpen(false)}
          className={itemClass}
        >
          <Printer className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span>
            <span className="block font-medium">PDF</span>
            <span className="block text-xs text-muted-foreground">
              Printversie met de aangevinkte groepen; opslaan als PDF in het printvenster.
            </span>
          </span>
        </a>
        <button type="button" onClick={downloadCsv} className={itemClass}>
          <FileSpreadsheet className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span>
            <span className="block font-medium">CSV</span>
            <span className="block text-xs text-muted-foreground">
              Alle zoekwoorden, één regel per zoekwoord; te openen in Excel of Google Sheets.
            </span>
          </span>
        </button>
      </PopoverContent>
    </Popover>
  )
}
