import { ResultCard, formatInt } from "@/components/klanten/analyses/result-parts"
import { Pill } from "@/components/livegang/shared"
import {
  KEYWORD_STATUS_CLASSES,
  KEYWORD_STATUS_LABELS,
  formatPosition,
  urlPath,
  type Cluster,
  type ClusterKeyword,
} from "@/lib/keyword-clusters"
import { cn } from "@/lib/utils"

// Kolombreedtes in px (inclusief de opvulling van de cel); zoekwoord en URL delen de rest.
const VOLUME_WIDTH = 72
const IMPRESSIONS_WIDTH = 96
const POSITION_WIDTH = 76
const STATUS_WIDTH = 140
const MIN_WIDTH = 760

/** Zoveel paden noemt de toelichting; de rest wordt "en n meer". */
const EXPLANATION_PAGES = 3

const th = "bg-muted p-2 text-left text-xs font-semibold text-muted-foreground first:rounded-l-md last:rounded-r-md"
const td = "px-2 py-[11px] align-middle"

/** ≥ 70 groen, 40–69 oranje, daaronder rood. */
export function scoreClass(score: number) {
  if (score >= 70) return "text-[#027a48] dark:text-green-400"
  if (score >= 40) return "text-[#b54708] dark:text-amber-400"
  return "text-[#b42318] dark:text-red-400"
}

/** "/a, /b, /c en 2 meer". */
function pageList(pages: string[]) {
  const shown = pages.slice(0, EXPLANATION_PAGES).map((page) => urlPath(page))
  const more = pages.length - shown.length
  return more > 0 ? `${shown.join(", ")} en ${formatInt(more)} meer` : shown.join(", ")
}

function explanation(cluster: Cluster) {
  const lead = cluster.is_rest
    ? "Deze zoekwoorden passen bij geen van de onderwerpen."
    : "Ingedeeld op onderwerp."
  const pages = cluster.pages.length > 0 ? cluster.pages : cluster.target_url ? [cluster.target_url] : []
  if (pages.length === 0) {
    return `${lead} Er is nog geen pagina die deze zoekwoorden kan bedienen.`
  }
  const label = pages.length === 1 ? "pagina in dit cluster" : "pagina’s in dit cluster"
  return `${lead} Per zoekwoord de pagina die erop zou moeten ranken; ${label}: ${pageList(pages)}.`
}

function KeywordCell({ keyword }: { keyword: ClusterKeyword }) {
  return (
    <>
      {keyword.keyword}
      {keyword.tracked && (
        <span
          className="ml-1.5 inline-block rounded bg-muted px-1.5 align-[1px] text-[11px] leading-[18px] text-muted-foreground"
          title="Gevolgd in ProRankTracker"
        >
          gevolgd
        </span>
      )}
    </>
  )
}

function PositionCell({ keyword }: { keyword: ClusterKeyword }) {
  if (keyword.status === "cannibalization" && keyword.competing?.positions.length) {
    return (
      <span className="font-semibold whitespace-nowrap text-[#b42318] dark:text-red-400">
        {keyword.competing.positions.map((position) => formatInt(position)).join(" ↔ ")}
      </span>
    )
  }
  return <span className="font-semibold">{keyword.position == null ? "–" : formatInt(keyword.position)}</span>
}

function UrlCell({ keyword }: { keyword: ClusterKeyword }) {
  if (keyword.status === "cannibalization" && keyword.competing?.urls.length) {
    const text = keyword.competing.urls.map((url) => urlPath(url)).join(" ↔ ")
    return (
      <span className="block break-words" title={keyword.competing.urls.join("\n")}>
        {text}
      </span>
    )
  }
  const target =
    keyword.status === "wrong_page" && keyword.target_page ? (
      <span className="mt-0.5 block truncate text-xs text-muted-foreground" title={`Doelpagina: ${keyword.target_page}`}>
        → {urlPath(keyword.target_page)}
      </span>
    ) : null
  if (!keyword.ranking_url || keyword.position == null) {
    return (
      <>
        <span className="text-muted-foreground">–</span>
        {target}
      </>
    )
  }
  return (
    <>
      <span className="block truncate" title={keyword.ranking_url}>
        {urlPath(keyword.ranking_url)}
      </span>
      {target}
    </>
  )
}

/**
 * Kaart "Cluster: {naam}" met de zoekwoorden (volume uit ProRankTracker, vertoningen uit Search Console),
 * hun rankende pagina (bij een verkeerde pagina met de doelpagina eronder) en status, en een totaalregel met score.
 */
export function ClusterTable({ cluster }: { cluster: Cluster }) {
  return (
    <ResultCard id="cluster-detail" title={`Cluster: ${cluster.name}`} description={explanation(cluster)}>
      <div className="overflow-x-auto">
        <table className="w-full table-fixed text-[13px]" style={{ minWidth: MIN_WIDTH }}>
          <colgroup>
            <col style={{ width: "28%" }} />
            <col style={{ width: VOLUME_WIDTH }} />
            <col style={{ width: IMPRESSIONS_WIDTH }} />
            <col style={{ width: POSITION_WIDTH }} />
            <col />
            <col style={{ width: STATUS_WIDTH }} />
          </colgroup>
          <thead>
            <tr>
              <th scope="col" className={th}>
                Zoekwoord
              </th>
              <th scope="col" className={th}>
                Volume
              </th>
              <th scope="col" className={th} title="Search Console, laatste 90 dagen">
                Vertoningen
              </th>
              <th scope="col" className={th}>
                Positie
              </th>
              <th scope="col" className={th}>
                Rankende URL
              </th>
              <th scope="col" className={th}>
                Status
              </th>
            </tr>
          </thead>
          <tbody>
            {cluster.keywords.map((keyword) => (
              <tr
                key={keyword.keyword_key}
                className={cn(
                  "border-b",
                  keyword.status === "cannibalization" && "bg-[#fffbfa] dark:bg-red-950/20"
                )}
              >
                <th scope="row" className={cn(td, "text-left font-normal break-words")}>
                  <KeywordCell keyword={keyword} />
                </th>
                <td className={cn(td, "tabular-nums")}>{keyword.volume == null ? "–" : formatInt(keyword.volume)}</td>
                <td className={cn(td, "tabular-nums")}>
                  {keyword.impressions == null ? "–" : formatInt(keyword.impressions)}
                </td>
                <td className={cn(td, "tabular-nums")}>
                  <PositionCell keyword={keyword} />
                </td>
                <td className={td}>
                  <UrlCell keyword={keyword} />
                </td>
                <td className={td}>
                  <Pill className={KEYWORD_STATUS_CLASSES[keyword.status]}>{KEYWORD_STATUS_LABELS[keyword.status]}</Pill>
                </td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="bg-[#f9fafb] font-semibold dark:bg-muted/50">
              <th scope="row" className={cn(td, "rounded-l-md text-left")}>
                Totaal cluster
              </th>
              <td className={cn(td, "tabular-nums")}>{formatInt(cluster.volume_total)}</td>
              <td className={cn(td, "tabular-nums")}>{formatInt(cluster.impressions_total)}</td>
              <td className={cn(td, "whitespace-nowrap tabular-nums")}>
                {cluster.avg_position == null ? "–" : `gem. ${formatPosition(cluster.avg_position)}`}
              </td>
              <td className={td} />
              <td className={cn(td, "rounded-r-md whitespace-nowrap", scoreClass(cluster.score))}>
                Score {formatInt(cluster.score)}/100
              </td>
            </tr>
          </tfoot>
        </table>
      </div>
    </ResultCard>
  )
}
