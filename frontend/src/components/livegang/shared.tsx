import { Loader2, WifiOff } from "lucide-react"

import { Notice } from "@/components/klanten/zoekwoorden/Notice"
import {
  ACTIVE_STATUSES,
  AUTO_STATUS_LABELS,
  CWV_LABELS,
  SEVERITY_LABELS,
  STATUS_LABELS,
  type AutoStatus,
  type CwvRating,
  type IssueSeverity,
  type LaunchScanDetail,
  type ScanStatus,
} from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

const pill = "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium whitespace-nowrap"

const TONES = {
  green: "bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300",
  amber: "bg-amber-100 text-amber-800 dark:bg-amber-900/30 dark:text-amber-300",
  red: "bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-300",
  blue: "bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-300",
  muted: "bg-muted text-muted-foreground",
} as const

export type Tone = keyof typeof TONES

export function Pill({ tone = "muted", className, children }: { tone?: Tone; className?: string; children: React.ReactNode }) {
  return <span className={cn(pill, TONES[tone], className)}>{children}</span>
}

export function ScanStatusBadge({ status }: { status: ScanStatus }) {
  const tone: Tone =
    status === "completed" ? "green" : status === "failed" ? "red" : status === "canceled" ? "muted" : "blue"
  return <Pill tone={tone}>{STATUS_LABELS[status]}</Pill>
}

export function SeverityBadge({ severity }: { severity: IssueSeverity }) {
  const tone: Tone = severity === "hoog" ? "red" : severity === "middel" ? "amber" : "muted"
  return <Pill tone={tone}>{SEVERITY_LABELS[severity]}</Pill>
}

export function CwvBadge({ rating }: { rating: CwvRating | null | undefined }) {
  if (!rating) return <span className="text-xs text-muted-foreground">—</span>
  const tone: Tone = rating === "good" ? "green" : rating === "needs_improvement" ? "amber" : "red"
  return <Pill tone={tone}>{CWV_LABELS[rating]}</Pill>
}

export function HttpStatusBadge({ status, error }: { status: number | null; error?: string | null }) {
  if (status === null) return <Pill tone="red">{error ? "Fout" : "—"}</Pill>
  const tone: Tone = status < 300 ? "green" : status < 400 ? "blue" : "red"
  return <Pill tone={tone}>{status}</Pill>
}

/** Cijfergroep: losse tegels (CompactStat) in een raster; de kolommen geeft de aanroeper mee via `className`. */
export function StatGrid({ className, children }: { className?: string; children: React.ReactNode }) {
  return <div className={cn("grid gap-3", className)}>{children}</div>
}

export function CompactStat({
  label,
  value,
  hint,
  tone,
}: {
  label: string
  value: React.ReactNode
  hint?: string
  tone?: "good" | "warn" | "bad"
}) {
  return (
    <div className="min-w-0 rounded-xl border bg-card px-4 py-3">
      <p className="truncate text-[13px] font-medium text-muted-foreground" title={label}>
        {label}
      </p>
      <p
        className={cn(
          "text-2xl font-bold tabular-nums",
          tone === "good" && "text-green-700 dark:text-green-400",
          tone === "warn" && "text-amber-700 dark:text-amber-400",
          tone === "bad" && "text-red-700 dark:text-red-400",
          !tone && "text-foreground"
        )}
      >
        {value}
      </p>
      {hint && (
        <p className="truncate text-xs text-muted-foreground" title={hint}>
          {hint}
        </p>
      )}
    </div>
  )
}

export function AutoStatusBadge({ status }: { status: AutoStatus | null | undefined }) {
  if (!status) return <Pill>Niet gescand</Pill>
  const tone: Tone =
    status === "ok" ? "green" : status === "warning" ? "amber" : status === "error" ? "red" : status === "info" ? "blue" : "muted"
  return <Pill tone={tone}>{AUTO_STATUS_LABELS[status]}</Pill>
}

export function PercentRing({ percent, size = 56 }: { percent: number; size?: number }) {
  const stroke = 6
  const r = (size - stroke) / 2
  const c = 2 * Math.PI * r
  const tone = percent >= 80 ? "text-green-600" : percent >= 50 ? "text-amber-500" : "text-red-500"
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="shrink-0" role="img" aria-label={`${percent}% afgerond`}>
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" strokeWidth={stroke} className="stroke-muted" />
      <circle
        cx={size / 2}
        cy={size / 2}
        r={r}
        fill="none"
        strokeWidth={stroke}
        strokeLinecap="round"
        strokeDasharray={c}
        strokeDashoffset={c * (1 - percent / 100)}
        transform={`rotate(-90 ${size / 2} ${size / 2})`}
        className={cn("stroke-current transition-all", tone)}
      />
      <text x="50%" y="50%" dominantBaseline="central" textAnchor="middle" className="fill-foreground text-xs font-bold">
        {percent}%
      </text>
    </svg>
  )
}

export function ProgressBar({ value, max }: { value: number; max: number }) {
  const pct = max > 0 ? Math.min(100, Math.round((value / max) * 100)) : 0
  return (
    <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
      <div className="h-full rounded-full bg-primary transition-all" style={{ width: `${max > 0 ? pct : 15}%` }} />
    </div>
  )
}

export const PHASE1_STEPS: ScanStatus[] = ["discovering", "inventory", "vitals", "analyzing"]
export const GEO_STEPS: ScanStatus[] = ["fetching", "linking", "checking", "analyzing"]
/** Fase 3: de scan zelf (zonder AI); de AI-analyse start de gebruiker daarna per selectie. */
export const CONTENT_STEPS: ScanStatus[] = ["fetching", "linking", "checking"]
/** Fase 4: herhaalscan, opnieuw ophalen voor schema, vergelijken en conceptrapport. */
export const QUARTERLY_STEPS: ScanStatus[] = ["discovering", "inventory", "fetching", "checking", "analyzing"]
/** Livegang: sitemap, volledige inventaris, daarna probes en de checklist. */
export const GOLIVE_STEPS: ScanStatus[] = ["discovering", "inventory", "checking"]

export function isActive(status: ScanStatus) {
  return ACTIVE_STATUSES.includes(status)
}

export function ScanProgress({
  scan,
  steps = PHASE1_STEPS,
  bare = false,
}: {
  scan: LaunchScanDetail
  steps?: ScanStatus[]
  /** Zonder eigen kaartrand, voor gebruik binnen een PanelRow. */
  bare?: boolean
}) {
  const currentIndex = steps.indexOf(scan.status)
  let value = 0
  let max = 0
  let detail = ""
  if (scan.status === "inventory") {
    value = scan.inventoried_urls
    max = scan.total_urls
    detail = max ? `${value} / ${max} URL's` : `${value} URL's gecrawld`
  } else if (scan.status === "fetching") {
    value = scan.inventoried_urls
    max = scan.total_urls
    detail = `${value} / ${max} pagina's opgehaald`
  } else if (scan.status === "analyzing" && scan.phase === 3) {
    value = scan.vitals_measured
    max = scan.vitals_total
    detail = `${value} / ${max} pagina's geanalyseerd`
  } else if (scan.status === "vitals") {
    value = scan.vitals_measured
    max = scan.vitals_total
    detail = `${value} / ${max} pagina's gemeten`
  }

  return (
    <div className={cn("space-y-3", !bare && "rounded-xl border bg-card px-6 py-5")}>
      <div className="flex items-center gap-2 text-sm font-medium">
        <Loader2 className="size-4 animate-spin text-primary" aria-hidden="true" />
        {STATUS_LABELS[scan.status]}
        {detail && <span className="font-normal text-muted-foreground">· {detail}</span>}
      </div>
      <ProgressBar value={value} max={max} />
      <ol className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
        {steps.map((step, index) => (
          <li
            key={step}
            className={cn(
              index < currentIndex && "text-green-700 dark:text-green-400",
              index === currentIndex && "font-semibold text-foreground"
            )}
          >
            {index + 1}. {STATUS_LABELS[step]}
          </li>
        ))}
      </ol>
      {/* Meldingen van de lopende scan (bijv. een andere naam voor de scanner, of pagina's die opnieuw worden
          opgehaald); de scan wordt tijdens het lopen opnieuw opgehaald, dus ze verschijnen vanzelf. */}
      {scan.warnings && scan.warnings.length > 0 && (
        <Notice tone="amber">
          <ul className="space-y-1">
            {scan.warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </Notice>
      )}
    </div>
  )
}

/** Melding als het pollen herhaaldelijk mislukt: de getoonde status is mogelijk verouderd. */
export function PollingFailedNotice({ failing, className }: { failing: boolean; className?: string }) {
  if (!failing) return null
  return (
    <p
      role="status"
      className={cn("flex items-start gap-2 text-sm", ROW_TONES.warning, className)}
    >
      <WifiOff className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <span>
        De status wordt niet meer bijgewerkt: de server reageert niet. We blijven het op de achtergrond proberen; wat
        hier staat, kan verouderd zijn.
      </span>
    </p>
  )
}

/** Kaart per fase: kop met titel/omschrijving, daaronder rijen (PanelRow) en eventueel tabs (PanelTabs). */
export function PhasePanel({
  title,
  description,
  aside,
  children,
}: {
  title: React.ReactNode
  description: React.ReactNode
  aside?: React.ReactNode
  children?: React.ReactNode
}) {
  return (
    <section className="flex flex-col gap-4 rounded-xl border bg-card px-6 py-5">
      <div className="flex flex-wrap items-start gap-4">
        <div className="min-w-0 flex-1 space-y-1">
          <h2 className="text-base font-semibold">{title}</h2>
          <p className="text-[13px] text-muted-foreground">{description}</p>
        </div>
        {aside}
      </div>
      {children}
    </section>
  )
}

const ROW_TONES = {
  default: "",
  muted: "rounded-lg bg-[#f9fafb] px-4 py-3 dark:bg-muted/50",
  // Zelfde rand en kleuren als Notice (amber en red).
  warning:
    "rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-amber-900 dark:border-amber-500/50 dark:bg-amber-900/20 dark:text-amber-200",
  error: "rounded-md border border-red-300 bg-card px-3 py-2 text-red-700 dark:border-red-500/60 dark:text-red-300",
} as const

export function PanelRow({
  tone = "default",
  className,
  children,
}: {
  tone?: keyof typeof ROW_TONES
  className?: string
  children: React.ReactNode
}) {
  return <div className={cn("text-sm", ROW_TONES[tone], className)}>{children}</div>
}

/**
 * Classes van de pillenbalk (zoals de scope-filter op Blogs). Gedeeld door PanelTabs en de
 * filterknoppen in ChecklistTab en InventoryTab.
 */
export const SEGMENTED = {
  container: "inline-flex max-w-full items-center gap-0.5 overflow-x-auto rounded-full border bg-card p-0.5",
  item: "inline-flex h-8 shrink-0 items-center rounded-full px-3 text-sm font-medium whitespace-nowrap transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
  active: "bg-foreground text-background",
  inactive: "text-muted-foreground hover:bg-muted hover:text-foreground",
} as const

export function PanelTabs<K extends string>({
  tabs,
  active,
  onSelect,
}: {
  /** `count`: optioneel aantal achter de naam (gedempt), bijv. het aantal open actiepunten. */
  tabs: { key: K; label: React.ReactNode; disabled?: boolean; count?: number | null }[]
  active: K
  onSelect: (key: K) => void
}) {
  return (
    <div role="tablist" className={SEGMENTED.container}>
      {tabs.map((t) => (
        <button
          key={t.key}
          type="button"
          role="tab"
          aria-selected={active === t.key}
          disabled={t.disabled}
          onClick={() => onSelect(t.key)}
          className={cn(
            SEGMENTED.item,
            active === t.key ? SEGMENTED.active : SEGMENTED.inactive,
            t.disabled && "cursor-not-allowed opacity-50 hover:bg-transparent hover:text-muted-foreground"
          )}
        >
          {t.label}
          {typeof t.count === "number" && (
            <span className={cn("ml-1.5 text-xs font-normal tabular-nums", active === t.key ? "opacity-70" : "opacity-80")}>
              {t.count.toLocaleString("nl-NL")}
            </span>
          )}
        </button>
      ))}
    </div>
  )
}
