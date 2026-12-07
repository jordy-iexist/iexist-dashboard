import Link from "next/link"

import { EmptyState } from "@/components/analytics/states"
import { ResultCard } from "@/components/klanten/analyses/result-parts"
import { Pill, type Tone } from "@/components/livegang/shared"
import { googleUpdatesHref, timelineMonth, type GoogleUpdateItem, type UpdateStatus } from "@/lib/google-updates"
import { cn } from "@/lib/utils"

/** Korte toestand voor in de tijdlijn. */
const STATUS_PILLS: Record<UpdateStatus, { label: string; tone: Tone }> = {
  announced: { label: "Aangekondigd", tone: "muted" },
  rolling: { label: "Loopt nog", tone: "amber" },
  done: { label: "Afgerond", tone: "green" },
}

/** Kaart "Recente updates": verticale tijdlijn; elke regel kiest de update in het adres. */
export function UpdatesTimeline({ updates, selectedId }: { updates: GoogleUpdateItem[]; selectedId: string | null }) {
  return (
    <ResultCard id="google-updates-tijdlijn" title="Recente updates">
      {updates.length === 0 ? (
        <EmptyState className="py-6">Nog geen updates</EmptyState>
      ) : (
        <ol className="relative">
          {updates.map((update, index) => {
            const selected = update.id === selectedId
            const status = STATUS_PILLS[update.status] ?? { label: update.status, tone: "muted" as Tone }
            const month = timelineMonth(update)
            const last = index === updates.length - 1
            return (
              <li key={update.id} className="relative pl-6">
                {/* Lijn naar de volgende stip; niet na de laatste. */}
                {!last && <span aria-hidden="true" className="absolute top-4 bottom-0 left-[5px] w-px bg-border" />}
                <span
                  aria-hidden="true"
                  className={cn(
                    "absolute top-[11px] left-0 size-[11px] rounded-full border-2 bg-card",
                    selected ? "border-primary bg-primary" : update.status === "rolling" ? "border-amber-500" : "border-border"
                  )}
                />
                <Link
                  href={googleUpdatesHref(update.id)}
                  scroll={false}
                  aria-current={selected ? "page" : undefined}
                  className={cn(
                    "mb-1 flex flex-col gap-1 rounded-md px-2 py-1.5 outline-none hover:bg-muted focus-visible:ring-[3px] focus-visible:ring-ring/50",
                    selected && "bg-muted"
                  )}
                >
                  {month && <span className="text-xs text-muted-foreground">{month}</span>}
                  <span className={cn("text-[13px] break-words", selected ? "font-semibold" : "font-medium")}>
                    {update.title}
                  </span>
                  <span>
                    <Pill tone={status.tone}>{status.label}</Pill>
                  </span>
                </Link>
              </li>
            )
          })}
        </ol>
      )}
    </ResultCard>
  )
}
