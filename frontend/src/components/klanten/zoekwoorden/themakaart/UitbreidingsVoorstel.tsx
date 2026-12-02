import Link from "next/link"
import { Network } from "lucide-react"

import { ResultCard } from "@/components/klanten/analyses/result-parts"
import { formatCount } from "@/components/klanten/zoekwoorden/CompetitorKpis"
import { Pill } from "@/components/livegang/shared"
import { Button } from "@/components/ui/button"
import { clustersHref } from "@/lib/keyword-clusters"
import type { ExpansionItem } from "@/lib/keyword-theme-map"
import { cn } from "@/lib/utils"

// Kolombreedtes in px (inclusief de opvulling van de cel); het thema krijgt de rest.
const THEME_MIN_WIDTH = 180
const CHECK_WIDTH = 64
const VALUE_WIDTH = 70
const SCORE_WIDTH = 120
const MIN_WIDTH = THEME_MIN_WIDTH + CHECK_WIDTH * 2 + VALUE_WIDTH + SCORE_WIDTH

const th = "bg-muted p-2 text-left text-xs font-semibold text-muted-foreground first:rounded-l-md last:rounded-r-md"
const td = "px-2 py-[11px] align-middle"

const VALUE_LABELS: Record<ExpansionItem["value_level"], string> = { 1: "laag", 2: "middel", 3: "hoog" }
const VALUE_CLASSES: Record<ExpansionItem["value_level"], string> = {
  1: "text-muted-foreground",
  2: "text-orange-600 dark:text-orange-400",
  3: "text-green-700 dark:text-green-400",
}

/** ≥ 80 groen, 50–79 oranje, daaronder grijs. */
function scoreBarClass(score: number) {
  if (score >= 80) return "bg-green-500"
  if (score >= 50) return "bg-amber-500"
  return "bg-muted-foreground/50"
}

function pagesLabel(count: number) {
  return `${formatCount(count)} ${count === 1 ? "pagina" : "pagina's"}`
}

/** "Webshops verdiepen (12 pagina's)", "Hosting (5 pagina's)", of alleen de naam zonder dienst. */
function themeLabel(item: ExpansionItem) {
  if (item.has_service === false) return item.name
  const name = item.status === "te_dun" ? `${item.name} verdiepen` : item.name
  return `${name} (${pagesLabel(item.pages_suggested)})`
}

/** ✓ groen of ✕ rood; null = "—". */
function Check({ value, yes, no }: { value: boolean | null; yes: string; no: string }) {
  if (value == null) {
    return (
      <span className="text-muted-foreground" title="Geen diensten in het klantprofiel">
        —<span className="sr-only">Onbekend</span>
      </span>
    )
  }
  return (
    <span
      className={cn("font-semibold", value ? "text-green-700 dark:text-green-400" : "text-red-600 dark:text-red-400")}
      title={value ? yes : no}
    >
      <span aria-hidden="true">{value ? "✓" : "✕"}</span>
      <span className="sr-only">{value ? yes : no}</span>
    </span>
  )
}

function ScoreBar({ score: raw }: { score: number }) {
  const score = Math.max(0, Math.min(100, Math.round(raw)))
  return (
    <span className="flex items-center gap-2">
      <span className="h-1.5 w-14 shrink-0 overflow-hidden rounded-full bg-muted" aria-hidden="true">
        <span className={cn("block h-full rounded-full", scoreBarClass(score))} style={{ width: `${score}%` }} />
      </span>
      <span className="font-semibold tabular-nums">{score}</span>
    </span>
  )
}

/** Uitgeschakelde knop met de uitleg op de omhulling (een uitgeschakelde knop krijgt geen hover). */
function SoonButton({ children, primary }: { children: React.ReactNode; primary?: boolean }) {
  return (
    <span title="Binnenkort">
      <Button variant={primary ? "default" : "outline"} disabled className="font-semibold">
        {children}
      </Button>
    </span>
  )
}

/** Voorstel welke thema's de klant als eerste uitbreidt, met de score en "Waarom niet alles?". */
export function UitbreidingsVoorstel({
  items,
  note,
  customerId,
}: {
  items: ExpansionItem[]
  note: string | null
  customerId: string
}) {
  return (
    <ResultCard
      id="uitbreidingsvoorstel"
      title="Uitbreidingsvoorstel (AI)"
      description="Score = past bij diensten × grenst aan een sterk thema × waarde (verkeer bij concurrenten)."
    >
      {items.length === 0 ? (
        <p className="rounded-lg border border-dashed px-4 py-5 text-[13px] text-muted-foreground">
          Geen thema om uit te breiden: er is geen thema dat te dun, een gap, opkomend of zonder dienst is.
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full table-fixed text-[13px]" style={{ minWidth: MIN_WIDTH }}>
            <colgroup>
              <col />
              <col style={{ width: CHECK_WIDTH }} />
              <col style={{ width: CHECK_WIDTH }} />
              <col style={{ width: VALUE_WIDTH }} />
              <col style={{ width: SCORE_WIDTH }} />
            </colgroup>
            <thead>
              <tr>
                <th scope="col" className={th}>
                  Thema
                </th>
                <th scope="col" className={th}>
                  Dienst
                </th>
                <th scope="col" className={th}>
                  Grenst
                </th>
                <th scope="col" className={th}>
                  Waarde
                </th>
                <th scope="col" className={th}>
                  Score
                </th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => {
                const dim = item.has_service === false
                return (
                  <tr key={item.theme_id} className={cn("border-b last:border-b-0", dim && "text-muted-foreground")}>
                    <th scope="row" className={cn(td, "text-left break-words", dim ? "font-normal" : "font-semibold")}>
                      {themeLabel(item)}
                    </th>
                    <td className={td}>
                      <Check value={item.has_service} yes="Past bij een dienst" no="Geen dienst" />
                    </td>
                    <td className={td}>
                      <Check
                        value={item.adjacent}
                        yes="Grenst aan een sterk thema"
                        no="Grenst niet aan een sterk thema"
                      />
                    </td>
                    <td className={cn(td, "font-semibold", dim ? "text-muted-foreground" : VALUE_CLASSES[item.value_level])}>
                      <span aria-hidden="true">{"€".repeat(item.value_level)}</span>
                      <span className="sr-only">Waarde {VALUE_LABELS[item.value_level]}</span>
                    </td>
                    <td className={td}>
                      <ScoreBar score={item.score} />
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      {note && (
        <div className="rounded-lg bg-indigo-50 px-4 py-3 text-[13px] dark:bg-indigo-900/20">
          <p className="font-semibold text-indigo-700 dark:text-indigo-300">Waarom niet alles?</p>
          <p className="mt-1 text-foreground/80">{note}</p>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <Button asChild variant="outline" className="font-semibold">
          <Link href={clustersHref(customerId)}>
            <Network aria-hidden="true" />
            Naar Clusters
          </Link>
        </Button>
        <SoonButton primary>Voorleggen via akkoordlijst</SoonButton>
        <Pill>Binnenkort</Pill>
      </div>
    </ResultCard>
  )
}
