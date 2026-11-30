import { ResultCard } from "@/components/klanten/analyses/result-parts"
import { SERIES_COLORS } from "@/components/analytics/charts/theme"
import type { DomainDistribution, Theme } from "@/lib/keyword-theme-map"
import { cn } from "@/lib/utils"

/**
 * Zes vaste kleuren voor `color_index` 0..5: de vijf van het grafiekpalet plus violet (het
 * palet heeft er maar vijf). De tekstkleur in het segment volgt de vulling, zodat het label
 * leesbaar blijft op de lichte tinten (aqua, geel, roze).
 */
const THEME_COLORS: readonly { fill: string; text: string }[] = [
  { fill: SERIES_COLORS[0], text: "text-white" },
  { fill: SERIES_COLORS[1], text: "text-white" },
  { fill: SERIES_COLORS[2], text: "text-neutral-950" },
  { fill: SERIES_COLORS[3], text: "text-neutral-950" },
  { fill: SERIES_COLORS[4], text: "text-neutral-950" },
  { fill: "#8b5cf6", text: "text-white" },
]

const OTHER_CLASSES = "bg-neutral-200 text-neutral-700 dark:bg-neutral-700 dark:text-neutral-200"
const OTHER_LABEL = "Overig"

/** Vanaf dit aandeel past het percentage in het segment. */
const MIN_LABEL_PCT = 7

type SegmentStyle = { name: string; fill: string | null; text: string }

function segmentStyle(themeId: string | null, themes: Map<string, Theme>): SegmentStyle {
  const theme = themeId ? themes.get(themeId) : undefined
  const color = theme?.color_index != null ? THEME_COLORS[theme.color_index] : undefined
  if (!theme || !color) return { name: theme?.name ?? OTHER_LABEL, fill: null, text: OTHER_CLASSES }
  return { name: theme.name, fill: color.fill, text: color.text }
}

function DomainRow({
  row,
  themes,
  label,
}: {
  row: DomainDistribution
  themes: Map<string, Theme>
  label: string
}) {
  const segments = row.segments.filter((segment) => segment.share_pct > 0)
  const summary = segments
    .map((segment) => `${segmentStyle(segment.theme_id, themes).name} ${Math.round(segment.share_pct)}%`)
    .join(", ")

  return (
    <li className="grid items-center gap-x-4 gap-y-1 sm:grid-cols-[180px_minmax(0,1fr)]">
      <span
        className={cn(
          "truncate text-[13px]",
          row.is_customer ? "font-semibold text-indigo-600 dark:text-indigo-400" : "font-medium"
        )}
        title={row.domain}
      >
        {label}
        {row.is_customer && <span className="sr-only"> (klant)</span>}
      </span>
      {segments.length === 0 ? (
        <span className="flex h-6 items-center rounded-md border border-dashed px-2 text-xs text-muted-foreground">
          Geen verkeer in de steekproef
        </span>
      ) : (
        <div className="flex h-6 gap-0.5 overflow-hidden rounded-md" role="img" aria-label={`${label}: ${summary}`}>
          {segments.map((segment, index) => {
            const style = segmentStyle(segment.theme_id, themes)
            const pct = Math.round(segment.share_pct)
            return (
              <div
                key={segment.theme_id ?? `overig-${index}`}
                aria-hidden="true"
                title={`${style.name}: ${pct}%`}
                className={cn(
                  "flex min-w-0 items-center justify-center overflow-hidden text-[11px] font-medium tabular-nums",
                  style.text,
                  style.fill === null && OTHER_CLASSES
                )}
                style={{ flexGrow: segment.share_pct, flexBasis: 0, backgroundColor: style.fill ?? undefined }}
              >
                {pct >= MIN_LABEL_PCT && `${pct}%`}
              </div>
            )
          })}
        </div>
      )}
    </li>
  )
}

/** Gestapelde balk per domein: aandeel van het verkeer per thema. */
export function ThemaVerdeling({
  distribution,
  themes,
  customerName,
}: {
  distribution: DomainDistribution[]
  themes: Theme[]
  customerName: string
}) {
  const themeById = new Map(themes.map((theme) => [theme.id, theme]))
  const legend = themes
    .filter((theme) => theme.color_index != null && THEME_COLORS[theme.color_index])
    .sort((a, b) => (a.color_index ?? 0) - (b.color_index ?? 0))
  const hasOther = distribution.some((row) =>
    row.segments.some((segment) => segment.share_pct > 0 && segmentStyle(segment.theme_id, themeById).fill === null)
  )

  return (
    <ResultCard
      id="themaverdeling"
      title="Themaverdeling per domein"
      description="Aandeel van het organische verkeer per thema. Lees per rij: waar haalt dit domein zijn bezoekers vandaan?"
    >
      {distribution.length === 0 ? (
        <p className="rounded-lg border border-dashed px-4 py-5 text-[13px] text-muted-foreground">
          Geen domeinen in deze themakaart.
        </p>
      ) : (
        <>
          <ul className="space-y-3">
            {distribution.map((row) => (
              <DomainRow
                key={row.domain}
                row={row}
                themes={themeById}
                label={row.is_customer ? customerName : row.domain}
              />
            ))}
          </ul>
          {(legend.length > 0 || hasOther) && (
            <ul className="flex flex-wrap gap-x-5 gap-y-1.5 text-xs text-muted-foreground" aria-label="Legenda">
              {legend.map((theme) => (
                <li key={theme.id} className="flex items-center gap-1.5">
                  <span
                    className="size-2.5 shrink-0 rounded-sm"
                    style={{ backgroundColor: THEME_COLORS[theme.color_index ?? 0].fill }}
                    aria-hidden="true"
                  />
                  {theme.name}
                </li>
              ))}
              {hasOther && (
                <li className="flex items-center gap-1.5">
                  <span className={cn("size-2.5 shrink-0 rounded-sm", OTHER_CLASSES)} aria-hidden="true" />
                  {OTHER_LABEL}
                </li>
              )}
            </ul>
          )}
        </>
      )}
    </ResultCard>
  )
}
