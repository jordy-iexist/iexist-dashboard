import { ResultCard, formatInt } from "@/components/klanten/analyses/result-parts"
import { formatPercent, type AiVisibilitySource } from "@/lib/ai-visibility"
import { cn } from "@/lib/utils"

/**
 * Kaart "Bronnen die AI het vaakst citeert" (Figma 11:1491): per domein een balk naar aandeel in
 * alle citaties. De langste balk is het grootste aandeel; het eigen domein staat er altijd in
 * (ook buiten de top 8) en krijgt de accentkleur.
 */
export function BronnenCard({ sources, promptCount }: { sources: AiVisibilitySource[]; promptCount: number }) {
  const max = Math.max(0, ...sources.map((source) => source.share))

  return (
    <ResultCard id="ai-bronnen" title="Bronnen die AI het vaakst citeert" description="Alle platforms, laatste meting.">
      {sources.length === 0 ? (
        <p className="text-[13px] text-muted-foreground">
          Er worden nog geen bronnen geciteerd. Na de volgende meting staan hier de domeinen die AI als bron gebruikt.
        </p>
      ) : (
        <ul className="flex flex-col gap-2.5">
          {sources.map((source) => {
            const width = max > 0 ? Math.max(0, Math.min(100, (source.share / max) * 100)) : 0
            return (
              <li
                key={source.domain}
                className="grid grid-cols-[minmax(0,1fr)_minmax(60px,180px)_48px] items-center gap-3 text-[13px]"
                title={`${source.domain}: ${formatPercent(source.share)} van alle citaties, in ${formatInt(source.prompts)} van ${formatInt(promptCount)} prompts`}
              >
                <span
                  className={cn("truncate", source.is_own && "font-semibold text-primary")}
                >
                  {source.domain}
                </span>
                <span className="h-2 overflow-hidden rounded-full bg-muted" aria-hidden="true">
                  <span
                    className={cn("block h-full rounded-full", source.is_own ? "bg-primary" : "bg-muted-foreground/45")}
                    style={{ width: `${width}%` }}
                  />
                </span>
                <span className={cn("text-right tabular-nums", source.is_own && "font-semibold text-primary")}>
                  {formatPercent(Math.round(source.share))}
                </span>
              </li>
            )
          })}
        </ul>
      )}
    </ResultCard>
  )
}
