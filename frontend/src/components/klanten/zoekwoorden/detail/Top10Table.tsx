import { ResultCard, formatInt, shortUrl } from "@/components/klanten/analyses/result-parts"
import { Pill, type Tone } from "@/components/livegang/shared"
import { PAGE_TYPE_LABELS, type PageType } from "@/lib/competitor-analysis"
import type { KeywordDetailData, Top10Row } from "@/lib/keyword-detail"
import { cn } from "@/lib/utils"

// Kolombreedtes in px (inclusief de opvulling van de cel); de URL krijgt de rest.
const RANK_WIDTH = 40
const URL_MIN_WIDTH = 260
const DR_WIDTH = 56
const UR_WIDTH = 56
const REFDOMAINS_WIDTH = 116
const WORDS_WIDTH = 84
const TYPE_WIDTH = 128
const TRAFFIC_WIDTH = 84
const MIN_WIDTH =
  RANK_WIDTH + URL_MIN_WIDTH + DR_WIDTH + UR_WIDTH + REFDOMAINS_WIDTH + WORDS_WIDTH + TYPE_WIDTH + TRAFFIC_WIDTH

const th = "bg-muted p-2 text-left text-xs font-semibold text-muted-foreground first:rounded-l-md last:rounded-r-md"
const td = "px-2 py-[11px] align-middle"
const num = cn(td, "tabular-nums")

const dash = <span className="text-muted-foreground/60">—</span>

/** Kleur van de typebadge: gids en blog blauw, vergelijker amber, dienstpagina grijs. */
const PAGE_TYPE_PILL: Record<PageType, { tone: Tone; className?: string }> = {
  gids: { tone: "blue" },
  blog: { tone: "blue" },
  vergelijker: { tone: "amber" },
  dienst: { tone: "muted" },
  product: { tone: "green" },
  categorie: { tone: "green" },
  homepage: { tone: "muted", className: "bg-indigo-100 text-indigo-800 dark:bg-indigo-900/30 dark:text-indigo-300" },
  overig: { tone: "muted" },
}

function TypeBadge({ type }: { type: PageType | null }) {
  if (!type) return dash
  const pill = PAGE_TYPE_PILL[type] ?? { tone: "muted" as Tone }
  return (
    <Pill tone={pill.tone} className={pill.className}>
      {PAGE_TYPE_LABELS[type] ?? type}
    </Pill>
  )
}

function ResultRow({ row, customerName }: { row: Top10Row; customerName: string }) {
  return (
    <tr className={cn("border-b", row.is_own && "bg-blue-50/70 dark:bg-blue-950/30")}>
      <td className={cn(num, "text-muted-foreground")}>{row.position == null ? "—" : Math.round(row.position)}</td>
      <th scope="row" className={cn(td, "text-left font-normal")}>
        <a
          href={row.url}
          target="_blank"
          rel="noopener noreferrer"
          title={row.title ? `${row.title}\n${row.url}` : row.url}
          className="block truncate font-semibold underline-offset-2 hover:underline"
        >
          {shortUrl(row.url)}
        </a>
        {(row.is_own || row.is_aggregator) && (
          <span className="mt-0.5 block text-xs text-muted-foreground">
            {row.is_own ? `${customerName} · telt niet mee in de mediaan` : "Vergelijkingssite of gids"}
          </span>
        )}
      </th>
      <td className={num}>{formatInt(row.domain_rating)}</td>
      <td className={num}>{formatInt(row.url_rating)}</td>
      <td className={num}>{formatInt(row.refdomains)}</td>
      <td className={num} title={row.words == null ? "De pagina kon niet worden gelezen." : undefined}>
        {row.words == null ? dash : formatInt(row.words)}
      </td>
      <td className={td}>
        <TypeBadge type={row.page_type} />
      </td>
      <td className={num}>{formatInt(row.traffic)}</td>
    </tr>
  )
}

/** Kaart "Top 10 in Google": de SERP uit Ahrefs met DR, UR, ref. domeinen, woorden, type en verkeer. */
export function Top10Table({ data, customerName }: { data: KeywordDetailData; customerName: string }) {
  const { top10, median } = data
  return (
    <ResultCard
      id="top-10-google"
      title="Top 10 in Google"
      description="Uit het SERP-overzicht van Ahrefs. Woorden door de tool zelf geteld, paginatype uit Ahrefs."
    >
      {top10.length === 0 ? (
        <p className="rounded-lg border border-dashed px-4 py-5 text-[13px] text-muted-foreground">
          Ahrefs gaf geen zoekresultaten voor dit zoekwoord.
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full table-fixed text-[13px]" style={{ minWidth: MIN_WIDTH }}>
            <colgroup>
              <col style={{ width: RANK_WIDTH }} />
              <col />
              <col style={{ width: DR_WIDTH }} />
              <col style={{ width: UR_WIDTH }} />
              <col style={{ width: REFDOMAINS_WIDTH }} />
              <col style={{ width: WORDS_WIDTH }} />
              <col style={{ width: TYPE_WIDTH }} />
              <col style={{ width: TRAFFIC_WIDTH }} />
            </colgroup>
            <thead>
              <tr>
                <th scope="col" className={th}>
                  #
                </th>
                <th scope="col" className={th}>
                  URL
                </th>
                <th scope="col" className={th} title="Domain Rating">
                  DR
                </th>
                <th scope="col" className={th} title="URL Rating">
                  UR
                </th>
                <th scope="col" className={th}>
                  Ref. domeinen
                </th>
                <th scope="col" className={th}>
                  Woorden
                </th>
                <th scope="col" className={th}>
                  Type
                </th>
                <th scope="col" className={th} title="Geschat organisch verkeer per maand (Ahrefs)">
                  Verkeer
                </th>
              </tr>
            </thead>
            <tbody>
              {top10.map((row, index) => (
                <ResultRow key={`${row.position ?? index}-${row.url}`} row={row} customerName={customerName} />
              ))}
              <tr className="bg-muted/50 font-semibold">
                <td className={td} />
                <th
                  scope="row"
                  className={cn(td, "text-left")}
                  title={
                    median.count != null
                      ? `Mediaan over ${formatInt(median.count)} resultaten, zonder de eigen site.`
                      : "Zonder de eigen site."
                  }
                >
                  Mediaan top 10
                </th>
                <td className={num}>{formatInt(median.domain_rating)}</td>
                <td className={num}>{formatInt(median.url_rating)}</td>
                <td className={num}>{formatInt(median.refdomains)}</td>
                <td className={num}>{formatInt(median.words)}</td>
                <td className={cn(td, "text-muted-foreground/60")}>—</td>
                <td className={cn(td, "text-muted-foreground/60")}>—</td>
              </tr>
            </tbody>
          </table>
        </div>
      )}
    </ResultCard>
  )
}
