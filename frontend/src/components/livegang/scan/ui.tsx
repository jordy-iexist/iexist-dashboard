"use client"

import { ChevronDown, MoreHorizontal } from "lucide-react"
import { useState } from "react"

import { Button } from "@/components/ui/button"
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"
import { SEVERITY_LABELS, type IssueSeverity } from "@/lib/launch-checklist"
import { cn } from "@/lib/utils"

// Gedeelde bouwstenen van de vernieuwde SEO/GEO-scan (kop, fasebalk, scanregel en de tabs van fase 1).
// Rustige stijl: ernst en status als stip + woord, geen gekleurde pillen.

export type DotTone = "red" | "amber" | "green" | "muted" | "blue"

const DOT_TONES: Record<DotTone, string> = {
  red: "bg-[#d03b3b]",
  amber: "bg-[#fab219]",
  green: "bg-[#0ca30c]",
  blue: "bg-blue-500",
  muted: "bg-[#98a2b3]",
}

/** Gekleurde stip (8 px). Zet er altijd een woord naast, of geef `label` mee voor schermlezers. */
export function Dot({ tone, label, className }: { tone: DotTone; label?: string; className?: string }) {
  return (
    <span
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      className={cn("inline-block size-2 shrink-0 rounded-full", DOT_TONES[tone], className)}
    />
  )
}

/** Open grijze stip (8 px): uit, niet gekoppeld of overgeslagen. Zet er een woord naast of geef `label` mee. */
export function HollowDot({ label, className }: { label?: string; className?: string }) {
  return (
    <span
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      className={cn("inline-block size-2 shrink-0 rounded-full border border-[#98a2b3]", className)}
    />
  )
}

export const SEVERITY_TONES: Record<IssueSeverity, DotTone> = { hoog: "red", middel: "amber", laag: "muted" }

/** Ernst als stip + woord ("Hoog", "Middel", "Laag"); met `compact` alleen de stip. */
export function SeverityDot({
  severity,
  compact = false,
  className,
}: {
  severity: IssueSeverity
  compact?: boolean
  className?: string
}) {
  if (compact) return <Dot tone={SEVERITY_TONES[severity]} label={`Ernst ${SEVERITY_LABELS[severity].toLowerCase()}`} className={className} />
  return (
    <span className={cn("inline-flex items-center gap-2 text-[13px] whitespace-nowrap", className)}>
      <Dot tone={SEVERITY_TONES[severity]} />
      {SEVERITY_LABELS[severity]}
    </span>
  )
}

/** Witte kaart met rand; `flush` laat de binnenruimte weg (voor lijsten en tabellen met eigen rijen). */
export function Card({
  flush = false,
  className,
  children,
}: {
  flush?: boolean
  className?: string
  children: React.ReactNode
}) {
  return (
    <section className={cn("min-w-0 rounded-xl border bg-card", !flush && "px-5 py-4", className)}>{children}</section>
  )
}

/** Kop van een kaart: titel, regel uitleg en rechts een actie of getal. Met `divider` een lijn eronder. */
export function CardHeader({
  title,
  description,
  aside,
  divider = true,
  className,
}: {
  title: React.ReactNode
  description?: React.ReactNode
  aside?: React.ReactNode
  divider?: boolean
  className?: string
}) {
  return (
    <div className={cn("flex flex-wrap items-start gap-x-4 gap-y-2 px-5 py-4", divider && "border-b", className)}>
      <div className="min-w-0 flex-1">
        <h3 className="text-[15px] font-semibold">{title}</h3>
        {description && <p className="mt-0.5 text-[13px] text-muted-foreground">{description}</p>}
      </div>
      {aside}
    </div>
  )
}

/** Klein kopje in hoofdletters boven een groep regels (zijlijst, secties in een paneel). */
export function SectionLabel({ className, children }: { className?: string; children: React.ReactNode }) {
  return (
    <p className={cn("text-[11px] font-semibold tracking-wide text-muted-foreground uppercase", className)}>{children}</p>
  )
}

/** Tegel met één cijfer: label, groot getal en een regel toelichting. Zonder kleur; de toelichting vertelt het. */
export function Tile({
  label,
  value,
  hint,
  className,
}: {
  label: React.ReactNode
  value: React.ReactNode
  hint?: React.ReactNode
  className?: string
}) {
  return (
    <div className={cn("min-w-0 rounded-xl border bg-card px-5 py-4", className)}>
      <p className="truncate text-[13px] text-muted-foreground">{label}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums">{value}</p>
      {hint && <p className="mt-1 truncate text-[13px] text-muted-foreground">{hint}</p>}
    </div>
  )
}

export type ActionMenuItem =
  | {
      label: React.ReactNode
      /** Tweede regel onder het label. */
      hint?: React.ReactNode
      icon?: React.ReactNode
      /** Gewone link (bijv. een CSV-download of een externe pagina) in plaats van een knop. */
      href?: string
      newTab?: boolean
      onSelect?: () => void
      disabled?: boolean
      /** Reden bij `disabled`, als tooltip. */
      title?: string
      /** Rode tekst, voor verwijderen. */
      danger?: boolean
      /** Vinkje-achtige markering van de huidige keuze (bijv. de gekozen scan in de geschiedenis). */
      current?: boolean
    }
  | { separator: true }
  | { heading: React.ReactNode }

const MENU_ITEM =
  "flex w-full cursor-pointer items-start gap-2.5 rounded-sm px-2 py-1.5 text-left text-[13px] hover:bg-muted focus-visible:bg-muted focus-visible:outline-none"

/**
 * Menu op basis van Popover (er is geen dropdown-menu in `components/ui`). Standaard een knop "⋯";
 * geef `label` mee voor een knop met tekst en pijltje (zoals "Meer"), of `trigger` voor een eigen knop.
 * Het menu sluit na een keuze.
 */
export function ActionMenu({
  items,
  label,
  trigger,
  ariaLabel = "Meer acties",
  align = "end",
  disabled = false,
  className,
}: {
  items: ActionMenuItem[]
  label?: React.ReactNode
  trigger?: React.ReactNode
  ariaLabel?: string
  align?: "start" | "end"
  disabled?: boolean
  /** Breedte en dergelijke van het menu zelf. */
  className?: string
}) {
  const [open, setOpen] = useState(false)
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        {trigger ??
          (label ? (
            <Button variant="outline" disabled={disabled}>
              {label}
              <ChevronDown aria-hidden="true" />
            </Button>
          ) : (
            <Button variant="ghost" size="icon" className="size-8" aria-label={ariaLabel} title={ariaLabel} disabled={disabled}>
              <MoreHorizontal aria-hidden="true" />
            </Button>
          ))}
      </PopoverTrigger>
      <PopoverContent align={align} className={cn("w-64 p-1", className)}>
        {items.map((item, index) => {
          if ("separator" in item) return <div key={index} role="separator" className="my-1 border-t" />
          if ("heading" in item) {
            return (
              <SectionLabel key={index} className="px-2 pt-2 pb-1">
                {item.heading}
              </SectionLabel>
            )
          }
          const content = (
            <>
              {item.icon && <span className="mt-0.5 shrink-0 [&_svg]:size-4">{item.icon}</span>}
              <span className="min-w-0 flex-1">
                <span className={cn("block", item.current && "font-semibold")}>{item.label}</span>
                {item.hint && <span className="block text-xs text-muted-foreground">{item.hint}</span>}
              </span>
            </>
          )
          const itemClass = cn(
            MENU_ITEM,
            item.danger && "text-red-700 dark:text-red-400",
            item.disabled && "cursor-not-allowed opacity-50 hover:bg-transparent"
          )
          if (item.href && !item.disabled) {
            return (
              <a
                key={index}
                href={item.href}
                target={item.newTab ? "_blank" : undefined}
                rel={item.newTab ? "noopener noreferrer" : undefined}
                onClick={() => setOpen(false)}
                className={itemClass}
              >
                {content}
              </a>
            )
          }
          return (
            <button
              key={index}
              type="button"
              disabled={item.disabled}
              title={item.title}
              onClick={() => {
                setOpen(false)
                item.onSelect?.()
              }}
              className={itemClass}
            >
              {content}
            </button>
          )
        })}
      </PopoverContent>
    </Popover>
  )
}

/**
 * Keuzelijst in de filterregel ("Ernst: alle", "Status: open", "Toon: alle pagina's"). Een gewone
 * `<select>` in de opmaak van een knop, zodat toetsenbord en mobiel vanzelf werken.
 */
export function FilterSelect<V extends string>({
  label,
  value,
  options,
  onChange,
  className,
}: {
  /** Staat vóór de keuze ("Ernst") en is ook het toegankelijke label. */
  label: string
  value: V
  options: { value: V; label: string; disabled?: boolean }[]
  onChange: (value: V) => void
  className?: string
}) {
  return (
    <label
      className={cn(
        "relative inline-flex h-9 shrink-0 items-center gap-1.5 rounded-lg border bg-card pr-8 pl-3 text-[13px] font-medium focus-within:ring-[3px] focus-within:ring-ring/50",
        className
      )}
    >
      <span className="text-muted-foreground">{label}:</span>
      <span className="max-w-48 truncate">{options.find((o) => o.value === value)?.label ?? ""}</span>
      <ChevronDown className="pointer-events-none absolute right-2.5 size-4 text-muted-foreground" aria-hidden="true" />
      <select
        aria-label={label}
        value={value}
        onChange={(e) => onChange(e.target.value as V)}
        className="absolute inset-0 size-full cursor-pointer opacity-0"
      >
        {options.map((o) => (
          <option key={o.value} value={o.value} disabled={o.disabled}>
            {o.label}
          </option>
        ))}
      </select>
    </label>
  )
}

/** Balkje met het aandeel `value` van `max` (bijv. open actiepunten per blok). */
export function MeterBar({ value, max, className }: { value: number; max: number; className?: string }) {
  const pct = max > 0 ? Math.max(0, Math.min(100, (value / max) * 100)) : 0
  return (
    <div className={cn("h-1.5 w-24 overflow-hidden rounded-full bg-muted", className)} aria-hidden="true">
      <div className="h-full rounded-full bg-[#344054] dark:bg-foreground/70" style={{ width: `${pct}%` }} />
    </div>
  )
}

/** Regel "label … waarde" voor de panelen rechts en de cijferlijsten. */
export function FieldRow({
  label,
  children,
  className,
}: {
  label: React.ReactNode
  children: React.ReactNode
  className?: string
}) {
  return (
    <div className={cn("flex items-start justify-between gap-4 py-2 text-[13px]", className)}>
      <span className="shrink-0 text-muted-foreground">{label}</span>
      <span className="min-w-0 text-right break-words">{children}</span>
    </div>
  )
}
