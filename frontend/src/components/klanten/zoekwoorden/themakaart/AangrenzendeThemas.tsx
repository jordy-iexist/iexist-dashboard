import { ResultCard } from "@/components/klanten/analyses/result-parts"
import { formatCount } from "@/components/klanten/zoekwoorden/CompetitorKpis"
import type { AdjacentPair } from "@/lib/keyword-theme-map"

const badge =
  "inline-flex max-w-full items-center rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-medium break-words text-indigo-700 dark:bg-indigo-900/30 dark:text-indigo-300"

/** Bovenste paar: de hele zin; de rest kort "x van y". */
function pairText(pair: AdjacentPair, first: boolean) {
  if (first) {
    return `${formatCount(pair.both)} van ${formatCount(pair.strong_in_a)} concurrenten die sterk zijn in ${pair.a_name}, zijn ook sterk in ${pair.b_name}`
  }
  return `${formatCount(pair.both)} van ${formatCount(pair.total)}`
}

/** Paren thema's waarin dezelfde concurrenten sterk zijn. */
export function AangrenzendeThemas({ pairs }: { pairs: AdjacentPair[] }) {
  return (
    <ResultCard
      id="aangrenzende-themas"
      title="Aangrenzende thema's"
      description="Welke thema's komen bij concurrenten steeds samen voor? Die ziet Google kennelijk als verwant."
    >
      {pairs.length === 0 ? (
        <p className="rounded-lg border border-dashed px-4 py-5 text-[13px] text-muted-foreground">
          Geen concurrent is sterk in twee thema&apos;s tegelijk; er zijn dus nog geen aangrenzende thema&apos;s.
        </p>
      ) : (
        <ul className="space-y-4">
          {pairs.map((pair, index) => {
            const pct = pair.total > 0 ? Math.max(0, Math.min(100, (pair.both / pair.total) * 100)) : 0
            return (
              <li key={`${pair.a_theme_id}-${pair.b_theme_id}`} className="space-y-1.5">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className={badge}>{pair.a_name}</span>
                  <span className="text-xs text-muted-foreground" aria-hidden="true">
                    +
                  </span>
                  <span className="sr-only">en</span>
                  <span className={badge}>{pair.b_name}</span>
                </div>
                <div className="flex items-start gap-3">
                  <span className="mt-1.5 h-1.5 w-40 shrink-0 overflow-hidden rounded-full bg-muted" aria-hidden="true">
                    <span className="block h-full rounded-full bg-indigo-600 dark:bg-indigo-400" style={{ width: `${pct}%` }} />
                  </span>
                  <span className="min-w-0 text-xs text-muted-foreground">{pairText(pair, index === 0)}</span>
                </div>
              </li>
            )
          })}
        </ul>
      )}
    </ResultCard>
  )
}
