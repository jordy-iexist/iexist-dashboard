import { ResultCard } from "@/components/klanten/analyses/result-parts"
import { formatCount } from "@/components/klanten/zoekwoorden/CompetitorKpis"
import { Pill } from "@/components/livegang/shared"
import { THEME_STATUS_CLASSES, THEME_STATUS_LABELS, type ThemeDetail } from "@/lib/keyword-theme-map"
import { cn } from "@/lib/utils"

// Kolombreedtes in px (inclusief de opvulling van de cel); het thema krijgt de rest.
const THEME_MIN_WIDTH = 240
const DEPTH_WIDTH = 150
const STRONG_WIDTH = 150
const DEEPEST_WIDTH = 220
const STATUS_WIDTH = 120
const MIN_WIDTH = THEME_MIN_WIDTH + DEPTH_WIDTH + STRONG_WIDTH + DEEPEST_WIDTH + STATUS_WIDTH

const th = "bg-muted p-2 text-left text-xs font-semibold text-muted-foreground first:rounded-l-md last:rounded-r-md"
const td = "px-2 py-[11px] align-middle"

function pages(count: number) {
  return `${formatCount(count)} pag.`
}

/** "24 pag. · 96 zw.", of "0 pag." zonder pagina's. */
function depthLabel(row: ThemeDetail) {
  if (row.customer_pages === 0) return pages(0)
  return `${pages(row.customer_pages)} · ${formatCount(row.customer_keywords)} zw.`
}

/** Eén stip per concurrent; gevuld = sterk in dit thema. */
function StrongDots({ strong, total }: { strong: number; total: number }) {
  return (
    <span className="flex items-center gap-2 whitespace-nowrap">
      <span className="flex gap-1" aria-hidden="true">
        {Array.from({ length: total }, (_, index) => (
          <span
            key={index}
            className={cn("size-2 rounded-full", index < strong ? "bg-indigo-600 dark:bg-indigo-400" : "bg-muted-foreground/20")}
          />
        ))}
      </span>
      <span className="text-xs text-muted-foreground tabular-nums">
        {formatCount(strong)} / {formatCount(total)}
      </span>
      <span className="sr-only">concurrenten sterk</span>
    </span>
  )
}

/** Tabel "Thema's in detail": diepte van de klant, sterke concurrenten en de status per thema. */
export function ThemaDetailTable({ details, customerName }: { details: ThemeDetail[]; customerName: string }) {
  return (
    <ResultCard
      id="themas-in-detail"
      title="Thema's in detail"
      description="Diepte = aantal pagina's en zoekwoorden in de top 10 binnen het thema. Eén artikel maakt nog geen autoriteit."
    >
      {details.length === 0 ? (
        <p className="rounded-lg border border-dashed px-4 py-5 text-[13px] text-muted-foreground">
          Er zijn geen thema&apos;s gevonden in de zoekwoorden van de domeinen.
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full table-fixed text-[13px]" style={{ minWidth: MIN_WIDTH }}>
            <colgroup>
              <col />
              <col style={{ width: DEPTH_WIDTH }} />
              <col style={{ width: STRONG_WIDTH }} />
              <col style={{ width: DEEPEST_WIDTH }} />
              <col style={{ width: STATUS_WIDTH }} />
            </colgroup>
            <thead>
              <tr>
                <th scope="col" className={th}>
                  Thema
                </th>
                <th scope="col" className={th}>
                  {customerName}: diepte
                </th>
                <th scope="col" className={th}>
                  Concurrenten sterk
                </th>
                <th scope="col" className={th}>
                  Diepste concurrent
                </th>
                <th scope="col" className={th}>
                  Status
                </th>
              </tr>
            </thead>
            <tbody>
              {details.map((row) => (
                <tr key={row.theme_id} className="border-b last:border-b-0">
                  <th scope="row" className={cn(td, "text-left font-normal")}>
                    <span className="block font-semibold break-words">{row.name}</span>
                    <span className="block text-xs break-words text-muted-foreground">
                      {row.service ?? "geen dienst"}
                    </span>
                  </th>
                  <td className={cn(td, "tabular-nums whitespace-nowrap")}>{depthLabel(row)}</td>
                  <td className={td}>
                    <StrongDots strong={row.strong_competitors} total={row.competitor_count} />
                  </td>
                  <td className={td}>
                    {row.deepest ? (
                      <span className="block truncate" title={`${row.deepest.domain} · ${pages(row.deepest.pages)}`}>
                        {row.deepest.domain} · {pages(row.deepest.pages)}
                      </span>
                    ) : (
                      <span className="text-muted-foreground">—</span>
                    )}
                  </td>
                  <td className={td}>
                    <Pill className={THEME_STATUS_CLASSES[row.status]}>{THEME_STATUS_LABELS[row.status]}</Pill>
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
