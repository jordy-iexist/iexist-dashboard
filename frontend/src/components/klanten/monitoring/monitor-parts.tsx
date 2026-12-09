import { Pill } from "@/components/livegang/shared"
import type { ChangeKind, Frequency, Impact, RunStatus, RunTrigger } from "@/lib/competitor-monitor"
import { cn } from "@/lib/utils"

// --- Labels ---------------------------------------------------------------------------------

export const KIND_LABELS: Record<ChangeKind, string> = {
  content: "Content",
  title_meta: "Title / meta",
  new_competitor: "Nieuwe concurrent",
}

/** Kleuren uit het ontwerp: content paars, title/meta grijs, nieuwe concurrent oranje. */
const KIND_CLASSES: Record<ChangeKind, string> = {
  content: "bg-[#f4f3ff] text-[#5925dc] dark:bg-violet-900/30 dark:text-violet-300",
  title_meta: "bg-[#f2f4f7] text-[#344054] dark:bg-muted dark:text-foreground/80",
  new_competitor: "bg-[#fffaeb] text-[#b54708] dark:bg-amber-900/30 dark:text-amber-300",
}

const IMPACT_CLASSES: Record<Impact, string> = {
  hoog: "bg-[#fef3f2] text-[#b42318] dark:bg-red-900/30 dark:text-red-300",
  middel: "bg-[#fffaeb] text-[#b54708] dark:bg-amber-900/30 dark:text-amber-300",
  laag: "bg-[#f2f4f7] text-[#344054] dark:bg-muted dark:text-foreground/80",
}

export const FREQUENCY_LABELS: Record<Frequency, string> = {
  weekly: "Wekelijks",
  monthly: "Maandelijks",
  off: "Uit",
}

export const FREQUENCY_ORDER: readonly Frequency[] = ["weekly", "monthly", "off"]

/** Wat er gebeurt tijdens een lopende controle. */
export const RUN_STATUS_LINES: Partial<Record<RunStatus, string>> = {
  queued: "In de wachtrij…",
  serps: "Top 10 ophalen bij Google; dit duurt meestal een paar minuten…",
  pages: "Pagina’s van concurrenten ophalen en vergelijken…",
}

/** Korte tekst op de knop "Nu controleren" tijdens een run. */
export const RUN_STATUS_SHORT: Partial<Record<RunStatus, string>> = {
  queued: "In de wachtrij…",
  serps: "Top 10 ophalen…",
  pages: "Pagina’s vergelijken…",
}

export const TRIGGER_LABELS: Record<RunTrigger, string> = {
  scheduled: "Automatisch",
  manual: "Handmatig",
}

/** Status van een controle in de lijst en het detail: Geslaagd, Bezig of Mislukt. */
export function RunStatusBadge({ status }: { status: RunStatus }) {
  if (status === "done") return <Pill tone="green">Geslaagd</Pill>
  if (status === "failed") return <Pill tone="red">Mislukt</Pill>
  return <Pill tone="blue">{RUN_STATUS_SHORT[status] ?? "Bezig…"}</Pill>
}

export function BaselineBadge() {
  return (
    <span title="De eerste geslaagde controle: hiermee worden de volgende controles vergeleken.">
      <Pill className="bg-[#f4f3ff] text-[#5925dc] dark:bg-violet-900/30 dark:text-violet-300">Nulmeting</Pill>
    </span>
  )
}

export function KindBadge({ kind }: { kind: ChangeKind }) {
  return <Pill className={KIND_CLASSES[kind]}>{KIND_LABELS[kind]}</Pill>
}

export function ImpactBadge({ impact }: { impact: Impact }) {
  return <Pill className={IMPACT_CLASSES[impact]}>Impact {impact}</Pill>
}

/**
 * Keuze Frequentie: drie knoppen naast elkaar (Wekelijks, Maandelijks, Uit). `pending` is de
 * stand die nu wordt opgeslagen; dan zijn alle knoppen even uitgeschakeld.
 */
export function FrequencyChoice({
  value,
  pending,
  disabled,
  onChange,
}: {
  value: Frequency
  pending: Frequency | null
  disabled?: boolean
  onChange: (frequency: Frequency) => void
}) {
  return (
    <div role="group" aria-label="Frequentie" className="inline-grid grid-cols-3 gap-1 rounded-lg border bg-card p-1">
      {FREQUENCY_ORDER.map((frequency) => {
        const selected = (pending ?? value) === frequency
        return (
          <button
            key={frequency}
            type="button"
            aria-pressed={selected}
            disabled={disabled || pending !== null}
            onClick={() => {
              if (frequency !== value) onChange(frequency)
            }}
            className={cn(
              "cursor-pointer rounded-md px-3 py-1 text-[13px] whitespace-nowrap transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none disabled:cursor-not-allowed",
              selected
                ? "bg-muted font-medium text-foreground shadow-xs"
                : "text-muted-foreground hover:text-foreground disabled:hover:text-muted-foreground"
            )}
          >
            {FREQUENCY_LABELS[frequency]}
          </button>
        )
      })}
    </div>
  )
}

// --- Notaties -------------------------------------------------------------------------------

const TIME_ZONE = "Europe/Amsterdam"
const dayKeyFormat = new Intl.DateTimeFormat("en-CA", {
  timeZone: TIME_ZONE,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
})
const timeFormat = new Intl.DateTimeFormat("nl-NL", { timeZone: TIME_ZONE, hour: "2-digit", minute: "2-digit" })
const dayMonthFormat = new Intl.DateTimeFormat("nl-NL", { timeZone: TIME_ZONE, day: "numeric", month: "short" })
const dayMonthYearFormat = new Intl.DateTimeFormat("nl-NL", {
  timeZone: TIME_ZONE,
  day: "numeric",
  month: "short",
  year: "numeric",
})

function parseDate(value: string | null | undefined) {
  if (!value) return null
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : date
}

/** Dagnummer in Nederlandse tijd, zodat "gisteren" om middernacht omslaat en niet na 24 uur. */
function dayNumber(date: Date) {
  const [year, month, day] = dayKeyFormat.format(date).split("-").map(Number)
  return Date.UTC(year, month - 1, day) / 86_400_000
}

function daysBetween(date: Date, now: Date) {
  return dayNumber(now) - dayNumber(date)
}

/** "7 nov" (dit jaar) of "7 nov 2025" (ander jaar); null bij een lege of ongeldige waarde. */
export function formatDayMonth(value: string | null | undefined, now = new Date()) {
  const date = parseDate(value)
  if (!date) return null
  const sameYear = dayKeyFormat.format(date).slice(0, 4) === dayKeyFormat.format(now).slice(0, 4)
  return (sameYear ? dayMonthFormat : dayMonthYearFormat).format(date).replace(/\./g, "")
}

/** "vandaag", "gisteren" of "3 dagen geleden". */
export function daysAgoLabel(value: string, now = new Date()) {
  const date = parseDate(value)
  if (!date) return ""
  const days = daysBetween(date, now)
  if (days <= 0) return "vandaag"
  if (days === 1) return "gisteren"
  return `${days} dagen geleden`
}

/** "vandaag 06:00", "gisteren 06:00" of "7 nov 06:00". */
export function formatRunMoment(value: string | null | undefined, now = new Date()) {
  const date = parseDate(value)
  if (!date) return null
  const time = timeFormat.format(date)
  const days = daysBetween(date, now)
  if (days <= 0) return `vandaag ${time}`
  if (days === 1) return `gisteren ${time}`
  return `${formatDayMonth(value, now)} ${time}`
}

/** "9 dec 06:00" (dit jaar) of "9 dec 2025 06:00" (ander jaar); null bij een lege of ongeldige waarde. */
export function formatDateTime(value: string | null | undefined, now = new Date()) {
  const date = parseDate(value)
  if (!date) return null
  return `${formatDayMonth(value, now)} ${timeFormat.format(date)}`
}

/** Kosten van een controle: twee tot vier decimalen, zodat kleine bedragen zichtbaar blijven ($0,0234). */
export function formatCost(value: number) {
  return `$${value.toLocaleString("nl-NL", { minimumFractionDigits: 2, maximumFractionDigits: 4 })}`
}

/** Dollars met twee decimalen in Nederlandse notatie: 0.0936 → "$0,09". */
export function formatDollars(value: number) {
  if (value > 0 && value < 0.005) return "<$0,01"
  return `$${value.toLocaleString("nl-NL", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

/** "#3" of "buiten top 10". */
export function formatPosition(position: number | null | undefined) {
  return position == null ? "buiten top 10" : `#${position}`
}

export function errorMessage(err: unknown) {
  return err instanceof Error && err.message ? err.message : "Er ging iets mis."
}
