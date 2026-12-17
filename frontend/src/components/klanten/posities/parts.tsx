import { Dot, type DotTone } from "@/components/livegang/scan/ui"
import { TRACKER_FREQUENCY, TRACKER_LABELS, type Tracker } from "@/lib/positions"
import { cn } from "@/lib/utils"

// Kleine bouwstenen van het scherm Posities (Figma P1–P5).

const pill = "inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium whitespace-nowrap"

/** Kleuren uit het ontwerp: PRT paars-grijs, DataForSEO oranje, Ahrefs blauw. */
const TRACKER_CLASSES: Record<Tracker, string> = {
  prt: "bg-[#eef0fb] text-[#4b5bbf] dark:bg-indigo-900/30 dark:text-indigo-300",
  dataforseo: "bg-[#fff4e5] text-[#b54708] dark:bg-amber-900/30 dark:text-amber-300",
  ahrefs: "bg-[#eaf4ff] text-[#1d63c7] dark:bg-blue-900/30 dark:text-blue-300",
}

/** Label PRT / DataForSEO / Ahrefs met daaronder hoe vaak er gecontroleerd wordt (niet bij PRT). */
export function TrackerBadge({ tracker, withFrequency = true }: { tracker: Tracker; withFrequency?: boolean }) {
  return (
    <span className="inline-flex flex-col items-start gap-0.5">
      <span className={cn(pill, TRACKER_CLASSES[tracker])}>{TRACKER_LABELS[tracker]}</span>
      {withFrequency && tracker !== "prt" && (
        <span className="text-[11px] text-muted-foreground">{TRACKER_FREQUENCY[tracker]}</span>
      )}
    </span>
  )
}

/** Grijs label (herkomst van een voorstel, "in afwachting"). */
export function SoftPill({
  tone = "muted",
  className,
  children,
}: {
  tone?: "muted" | "amber" | "red" | "indigo"
  className?: string
  children: React.ReactNode
}) {
  const tones = {
    muted: "bg-[#f2f4f7] text-[#475467] dark:bg-muted dark:text-foreground/80",
    amber: "bg-[#fffaeb] text-[#b54708] dark:bg-amber-900/30 dark:text-amber-300",
    red: "bg-[#fef3f2] text-[#b42318] dark:bg-red-900/30 dark:text-red-300",
    indigo: "bg-[#eef0fb] text-[#4b5bbf] dark:bg-indigo-900/30 dark:text-indigo-300",
  } as const
  return <span className={cn(pill, tones[tone], className)}>{children}</span>
}

/**
 * Verschuiving in plekken: ▲ groen (gestegen = lagere positie), ▼ rood, — gelijk of niet te zeggen.
 * `isNew` = het zoekwoord werd toen niet gevonden en nu wel ("nieuw"). `atLeast` = de delta is een
 * ondergrens omdat één kant niet gevonden werd ("▼ 19+", minstens 19 plekken).
 */
export function DeltaCell({
  value,
  isNew = false,
  atLeast = false,
}: {
  value: number | null
  isNew?: boolean
  atLeast?: boolean
}) {
  if (isNew) return <span className="text-[13px] font-medium text-[#0b8a0b] dark:text-green-400">nieuw</span>
  if (value == null || value === 0) {
    return (
      <span className="text-muted-foreground" aria-label={value === 0 ? "gelijk" : "geen vergelijking"}>
        —
      </span>
    )
  }
  const up = value > 0
  const size = Math.abs(value)
  const places = `${size} ${size === 1 ? "plek" : "plekken"}`
  const direction = up ? "gestegen" : "gedaald"
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 text-[13px] font-medium tabular-nums",
        up ? "text-[#0b8a0b] dark:text-green-400" : "text-[#d03b3b] dark:text-red-400"
      )}
      aria-label={atLeast ? `minstens ${places} ${direction}` : `${direction} ${places}`}
    >
      <span aria-hidden="true" className="text-[10px]">
        {up ? "▲" : "▼"}
      </span>
      {size}
      {atLeast && "+"}
    </span>
  )
}

/** Witte statuskaart met stip, titel, regel uitleg en rechts een knop (de bronregel en de staten uit P3). */
export function StatusCard({
  tone,
  title,
  children,
  action,
  className,
}: {
  tone: DotTone
  title: React.ReactNode
  children?: React.ReactNode
  action?: React.ReactNode
  className?: string
}) {
  return (
    <section className={cn("flex flex-wrap items-center gap-x-6 gap-y-3 rounded-xl border bg-card px-5 py-4", className)}>
      <div className="min-w-0 flex-1">
        <p className="flex items-center gap-2 text-[15px] font-semibold">
          <Dot tone={tone} />
          {title}
        </p>
        {children && <div className="mt-1 text-[13px] text-muted-foreground">{children}</div>}
      </div>
      {action && <div className="flex flex-wrap items-center gap-2">{action}</div>}
    </section>
  )
}

/** Gecentreerde leegstaat in een kaart ("Nog geen verloop", "Geen zoekwoorden gevonden"). */
export function EmptyState({ title, children, className }: { title: React.ReactNode; children?: React.ReactNode; className?: string }) {
  return (
    <div className={cn("flex flex-col items-center gap-2 px-6 py-8 text-center", className)}>
      <p className="text-[15px] font-semibold">{title}</p>
      {children && <p className="max-w-xl text-[13px] text-muted-foreground">{children}</p>}
    </div>
  )
}

/** "1 zoekwoord" / "3 zoekwoorden". */
export function plural(count: number, one: string, many: string) {
  return `${count.toLocaleString("nl-NL")} ${count === 1 ? one : many}`
}
