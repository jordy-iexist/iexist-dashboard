import { formatInt } from "@/components/klanten/analyses/result-parts"
import { Pill } from "@/components/livegang/shared"
import { formatPosition, urlPath, type Cluster } from "@/lib/keyword-clusters"
import { cn } from "@/lib/utils"

/** Rood bij open problemen, paars bij een cluster zonder doelpagina; anders geen badge. */
function ClusterBadge({ cluster }: { cluster: Cluster }) {
  if (cluster.open_issue_count > 0) {
    return (
      <Pill className="bg-[#fef3f2] text-[#b42318] dark:bg-red-900/30 dark:text-red-300">
        {cluster.open_issue_count} {cluster.open_issue_count === 1 ? "probleem" : "problemen"}
      </Pill>
    )
  }
  if (!cluster.target_url && !cluster.is_rest) {
    return (
      <Pill className="bg-[#f4f3ff] text-[#5925dc] dark:bg-violet-900/30 dark:text-violet-300">nieuwe pagina</Pill>
    )
  }
  return null
}

/** "/seo · gem. positie 10,2", "nog geen doelpagina" of (restcluster) "zonder SERP-overlap". */
function targetLine(cluster: Cluster) {
  const target = cluster.is_rest
    ? "zonder SERP-overlap"
    : cluster.target_url
      ? urlPath(cluster.target_url)
      : "nog geen doelpagina"
  return cluster.avg_position != null ? `${target} · gem. positie ${formatPosition(cluster.avg_position)}` : target
}

/** Kolom met clusterkaarten (340 px in het ontwerp); de gekozen kaart heeft een paarse rand. */
export function ClusterList({
  clusters,
  selectedId,
  onSelect,
}: {
  clusters: Cluster[]
  selectedId: string | null
  onSelect: (id: string) => void
}) {
  return (
    <nav aria-label="Clusters">
      <ul className="flex flex-col gap-3">
        {clusters.map((cluster) => {
          const selected = cluster.id === selectedId
          return (
            <li key={cluster.id}>
              <button
                type="button"
                aria-pressed={selected}
                onClick={() => onSelect(cluster.id)}
                className={cn(
                  "w-full rounded-[10px] border bg-card px-4 py-3.5 text-left transition-colors outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50",
                  selected
                    ? "border-2 border-[#4f46e5] bg-[#f5f7ff] px-[15px] py-[13px] dark:border-indigo-400 dark:bg-indigo-950/40"
                    : "border-[#e4e7ec] hover:bg-muted/50 dark:border-border"
                )}
              >
                <span className="flex items-start justify-between gap-3">
                  <span className="min-w-0 text-[15px] font-semibold break-words">{cluster.name}</span>
                  <ClusterBadge cluster={cluster} />
                </span>
                <span className="mt-1 block text-xs text-[#475467] dark:text-foreground/70">
                  {formatInt(cluster.keyword_count)} {cluster.keyword_count === 1 ? "zoekwoord" : "zoekwoorden"}
                  {" · "}
                  {formatInt(cluster.volume_total)} /mnd
                </span>
                <span className="mt-0.5 block truncate text-xs text-muted-foreground">{targetLine(cluster)}</span>
              </button>
            </li>
          )
        })}
      </ul>
    </nav>
  )
}
