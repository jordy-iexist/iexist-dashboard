import { ResultCard, formatInt } from "@/components/klanten/analyses/result-parts"
import { formatDelta, type AiVisibilityPlatform } from "@/lib/ai-visibility"
import { cn } from "@/lib/utils"

/** Kop- en celopmaak van de tabellen op dit scherm (ook Per onderwerp en Concurrenten volgens AI). */
export const th = "bg-muted p-2 text-left text-xs font-semibold text-muted-foreground first:rounded-l-md last:rounded-r-md"
export const td = "border-b border-[#eef0f3] px-2 py-[11px] align-middle dark:border-border"

function Trend({ value }: { value: number | null }) {
  if (value == null || value === 0) return <span className="text-muted-foreground">–</span>
  return (
    <span
      className={cn(
        "font-medium whitespace-nowrap",
        value > 0 ? "text-[#027a48] dark:text-green-400" : "text-[#b42318] dark:text-red-400"
      )}
      title="Genoemd nu ten opzichte van een week geleden"
    >
      {formatDelta(value)}
    </span>
  )
}

/** Kaart "Per platform" (Figma 11:1431): genoemd, geciteerd, meest geciteerde concurrent en trend per platform. */
export function PlatformTable({ platforms, ownDomain }: { platforms: AiVisibilityPlatform[]; ownDomain: string }) {
  return (
    <ResultCard
      id="ai-per-platform"
      title="Per platform"
      description={`Genoemd = merknaam in het antwoord. Geciteerd = link naar ${ownDomain} als bron.`}
    >
      {platforms.length === 0 ? (
        <p className="text-[13px] text-muted-foreground">Er worden nog geen platforms gevolgd.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full table-fixed text-[13px]" style={{ minWidth: 520 }}>
            <colgroup>
              <col style={{ width: 130 }} />
              <col style={{ width: 80 }} />
              <col style={{ width: 80 }} />
              <col />
              <col style={{ width: 60 }} />
            </colgroup>
            <thead>
              <tr>
                <th scope="col" className={th}>
                  Platform
                </th>
                <th scope="col" className={th}>
                  Genoemd
                </th>
                <th scope="col" className={th}>
                  Geciteerd
                </th>
                <th scope="col" className={th}>
                  Meest geciteerde concurrent
                </th>
                <th scope="col" className={th}>
                  Trend
                </th>
              </tr>
            </thead>
            <tbody>
              {platforms.map((platform) => (
                <tr key={platform.key}>
                  <th scope="row" className={cn(td, "text-left font-semibold")}>
                    {platform.label}
                  </th>
                  <td className={cn(td, "tabular-nums whitespace-nowrap")}>
                    {formatInt(platform.mentioned)} / {formatInt(platform.total)}
                  </td>
                  <td className={cn(td, "tabular-nums whitespace-nowrap")}>
                    {formatInt(platform.cited)} / {formatInt(platform.total)}
                  </td>
                  <td className={cn(td, "truncate")}>
                    {platform.top_competitor ? (
                      <span
                        title={`${platform.top_competitor.domain} wordt in ${platform.top_competitor.count} van ${platform.total} prompts geciteerd`}
                      >
                        {platform.top_competitor.domain}{" "}
                        <span className="tabular-nums">
                          ({formatInt(platform.top_competitor.count)} / {formatInt(platform.total)})
                        </span>
                      </span>
                    ) : (
                      <span className="text-muted-foreground">–</span>
                    )}
                  </td>
                  <td className={td}>
                    <Trend value={platform.trend_week} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </ResultCard>
  )
}
