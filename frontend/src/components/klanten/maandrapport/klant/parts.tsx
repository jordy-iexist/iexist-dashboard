// Bouwstenen van de klantpagina (zonder "use client": ook bruikbaar vanuit de servercomponent).

import { cn } from "@/lib/utils"

import type { Trend } from "./format"

/** Onderdeel met kop en een grijze uitlegregel (Figma: "Gedaan deze periode"). */
export function Section({
  id,
  title,
  description,
  aside,
  className,
  children,
}: {
  id: string
  title: string
  description?: React.ReactNode
  aside?: React.ReactNode
  className?: string
  children: React.ReactNode
}) {
  return (
    <section aria-labelledby={id} className={cn("client-section", className)}>
      <div className="client-keep-with-next mb-4 flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
        <div className="min-w-0">
          <h2 id={id} className="text-xl font-bold tracking-tight text-slate-900 @2xl:text-[22px]">
            {title}
          </h2>
          {description && <p className="mt-1 text-[13px] leading-relaxed text-slate-500">{description}</p>}
        </div>
        {aside}
      </div>
      {children}
    </section>
  )
}

export function Card({ className, children }: { className?: string; children: React.ReactNode }) {
  return <div className={cn("rounded-xl border border-slate-200 bg-white", className)}>{children}</div>
}

/** Eén korte regel als een onderdeel deze maand geen cijfers heeft. */
export function StateLine({ children }: { children: React.ReactNode }) {
  return (
    <Card className="client-keep px-5 py-4">
      <p className="text-[13px] text-slate-500">{children}</p>
    </Card>
  )
}

const TREND_CLASSES: Record<Trend, string> = {
  up: "text-green-700",
  down: "text-red-700",
  flat: "text-slate-500",
}

/** Groen bij een stijging, rood bij een daling, grijs bij gelijk. */
export function TrendText({ trend, className, children }: { trend: Trend; className?: string; children: React.ReactNode }) {
  return <span className={cn("font-semibold", TREND_CLASSES[trend], className)}>{children}</span>
}

/** Klein, rond bolletje voor een label (Figma: de tegels). */
export function Dot({ color }: { color: string }) {
  return <span aria-hidden="true" className="inline-block size-2 shrink-0 rounded-full" style={{ backgroundColor: color }} />
}
