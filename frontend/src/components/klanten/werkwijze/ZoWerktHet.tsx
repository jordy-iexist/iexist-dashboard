import { PHASE_INFO, type PhaseKey } from "@/lib/werkwijze"
import { cn } from "@/lib/utils"

const ORDER = Object.keys(PHASE_INFO) as PhaseKey[]

/**
 * Blok "Zo werkt het" voor een nieuwe klant (`?nieuw=1`): de 6 fases als genummerde lijst, met de
 * huidige fase vetgedrukt. "Verbergen" haalt de parameter weg.
 */
export function ZoWerktHet({ current, onHide }: { current: PhaseKey | null; onHide: () => void }) {
  return (
    <section aria-labelledby="zo-werkt-het-titel" className="space-y-3 rounded-xl border bg-card px-6 py-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="zo-werkt-het-titel" className="text-base font-semibold">
          Zo werkt het: zes fases, steeds in dezelfde volgorde
        </h2>
        <button
          type="button"
          onClick={onHide}
          className="text-[13px] text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
        >
          Verbergen
        </button>
      </div>
      <ol className="list-decimal space-y-1 pl-5 text-[13px] text-muted-foreground">
        {ORDER.map((key) => {
          const info = PHASE_INFO[key]
          const isCurrent = key === current
          return (
            <li key={key} aria-current={isCurrent ? "step" : undefined}>
              <span className={cn(isCurrent ? "font-semibold text-foreground" : "font-medium")}>{info.title}</span>
              <span aria-hidden="true"> · </span>
              {info.summary}
              <span aria-hidden="true"> · </span>
              {info.rhythm.toLowerCase()}
            </li>
          )
        })}
      </ol>
    </section>
  )
}
