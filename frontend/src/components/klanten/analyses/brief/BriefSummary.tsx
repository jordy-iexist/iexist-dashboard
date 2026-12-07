import Link from "next/link"

import { formatInt, ResultCard } from "@/components/klanten/analyses/result-parts"
import { customerHref } from "@/lib/active-customer"
import type { Brief, FormOfAddress } from "@/lib/content-brief"
import { cn } from "@/lib/utils"

const FORM_OF_ADDRESS_LABELS: Record<FormOfAddress, string> = {
  je: "je-vorm",
  u: "u-vorm",
}

/** Accentkleur van de opsommingstekens, zoals de blauwe pillen in de analyse. */
const ACCENT = "text-blue-600 dark:text-blue-400"

export function Bullets({ items, className }: { items: React.ReactNode[]; className?: string }) {
  return (
    <ul className={cn("space-y-1.5 text-[13px] leading-5", className)}>
      {items.map((item, index) => (
        <li key={index} className="flex gap-2">
          <span aria-hidden="true" className={cn("shrink-0", ACCENT)}>
            •
          </span>
          <span className="min-w-0 break-words">{item}</span>
        </li>
      ))}
    </ul>
  )
}

/**
 * De drie compacte kaarten boven "Structuur & tekst": doel en intentie, title en meta (als
 * Google-voorbeeld) en de randvoorwaarden. De structuur zelf staat in `ConceptCard`.
 */
export function BriefSummary({ brief, customerId }: { brief: Brief; customerId: string }) {
  const lengthLine = [
    `± ${formatInt(brief.word_count)} woorden`,
    brief.form_of_address ? FORM_OF_ADDRESS_LABELS[brief.form_of_address] : null,
  ]
    .filter(Boolean)
    .join(" · ")

  const profileLink = (
    <Link
      href={customerHref("profiel", customerId)}
      className="underline underline-offset-2 hover:text-foreground"
    >
      klantprofiel
    </Link>
  )

  const conditions: React.ReactNode[] = [
    brief.form_of_address ? (
      lengthLine
    ) : (
      <>
        {lengthLine} · <span className="text-muted-foreground">aanspreekvorm niet vastgelegd ({profileLink})</span>
      </>
    ),
    brief.tone_of_voice?.trim() ? (
      <>Tone of voice: {brief.tone_of_voice.trim()}</>
    ) : (
      <>
        Tone of voice: <span className="text-muted-foreground">niet ingevuld ({profileLink})</span>
      </>
    ),
    brief.internal_links.length > 0 ? (
      <>Interne links: {brief.internal_links.join(", ")}</>
    ) : (
      <>
        Interne links: <span className="text-muted-foreground">geen voorgesteld</span>
      </>
    ),
  ]
  if (brief.schema_types.length > 0) conditions.push(<>Schema: {brief.schema_types.join(" + ")}</>)

  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <ResultCard id="brief-goal" title="Doel & intentie">
        <Bullets items={brief.goal_intent} />
      </ResultCard>

      <ResultCard id="brief-title-meta" title="Title & meta">
        <div className="space-y-1 rounded-lg bg-muted px-3 py-2.5">
          <p className="text-sm leading-5 font-semibold break-words text-[#1a0dab] dark:text-[#8ab4f8]">{brief.title}</p>
          <p className="text-xs leading-[18px] break-words text-muted-foreground">{brief.meta_description}</p>
        </div>
      </ResultCard>

      <ResultCard id="brief-conditions" title="Randvoorwaarden">
        <Bullets items={conditions} />
      </ResultCard>
    </div>
  )
}
