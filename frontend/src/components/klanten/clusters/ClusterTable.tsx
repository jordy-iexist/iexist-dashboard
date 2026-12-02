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
const VOLUME_WIDTH = 76
const POSITION_WIDTH = 76
const STATUS_WIDTH = 140
const MIN_WIDTH = 640

const th = "bg-muted p-2 text-left text-xs font-semibold text-muted-foreground first:rounded-l-md last:rounded-r-md"
const td = "px-2 py-[11px] align-middle"

/** ≥ 70 groen, 40–69 oranje, daaronder rood. */
export function scoreClass(score: number) {
  if (score >= 70) return "text-[#027a48] dark:text-green-400"
  if (score >= 40) return "text-[#b54708] dark:text-amber-400"
  return "text-[#b42318] dark:text-red-400"
}

function explanation(cluster: Cluster) {
  if (cluster.is_rest) {
    return `Deze zoekwoorden delen met geen ander gevolgd zoekwoord ≥ ${cluster.shared_urls} URL’s in de top 10; daarom staan ze los.`
  }
  const page = cluster.target_url ? `één pagina (${urlPath(cluster.target_url)})` : "één nieuwe pagina"
  return `Gegroepeerd op SERP-overlap: deze zoekwoorden delen ≥ ${cluster.shared_urls} URL’s in de top 10, dus ${page} kan ze samen bedienen.`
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
  if (!keyword.ranking_url || keyword.position == null) return <span className="text-muted-foreground">–</span>
  return (
    <span className="block truncate" title={keyword.ranking_url}>
      {urlPath(keyword.ranking_url)}
    </span>
  )
}

/** Kaart "Cluster: {naam}" met de zoekwoorden, hun rankende pagina en status, en een totaalregel met score. */
export function ClusterTable({ cluster }: { cluster: Cluster }) {
  return (
    <ResultCard id="cluster-detail" title={`Cluster: ${cluster.name}`} description={explanation(cluster)}>
      <div className="overflow-x-auto">
        <table className="w-full table-fixed text-[13px]" style={{ minWidth: MIN_WIDTH }}>
          <colgroup>
            <col style={{ width: "30%" }} />
            <col style={{ width: VOLUME_WIDTH }} />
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
                  {keyword.keyword}
                </th>
                <td className={cn(td, "tabular-nums")}>{keyword.volume == null ? "–" : formatInt(keyword.volume)}</td>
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
