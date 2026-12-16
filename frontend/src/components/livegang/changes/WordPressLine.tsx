"use client"

import { ArrowRight } from "lucide-react"
import Link from "next/link"

import { Dot, HollowDot } from "@/components/livegang/scan/ui"
import type { WordPressInfo } from "@/lib/site-changes"

export const WORDPRESS_SETTINGS_HREF = "/dashboard/settings/wordpress"

/** "Gekoppeld · Elementor V4 (MCP) · Rank Math · koppeling van Sanne" (zonder de toelichting erachter). */
export function wordpressFacts(wp: WordPressInfo): string {
  const parts = ["Gekoppeld"]
  if (wp.elementor_v4 === true) parts.push("Elementor V4 (MCP)")
  else if (wp.elementor_v4 === false) parts.push("Elementor V3")
  parts.push(wp.rank_math ? "Rank Math" : "Rank Math niet gevonden")
  if (wp.shared_by) parts.push(`koppeling van ${wp.shared_by}`)
  return parts.join(" · ")
}

/** Wat er vanuit het dashboard kan, als korte toelichting achter de feiten. */
function wordpressScope(wp: WordPressInfo): string | null {
  if (wp.rank_math && wp.elementor_v4 === true) return "alles kan vanuit hier, ook in bulk"
  if (wp.rank_math) return "alleen meta; inhoud vraagt Elementor V4"
  if (wp.elementor_v4 === true) return "alleen inhoud; meta vraagt Rank Math"
  return "doorvoeren gaat zelf in WordPress"
}

/** Regel "WordPress" onderin de paginakop: gekoppeld, deels, niet gekoppeld of een probleem. */
export function WordPressLine({ wordpress }: { wordpress: WordPressInfo }) {
  let dot: React.ReactNode
  let text: React.ReactNode
  let action = "Instellingen"
  if (wordpress.problem) {
    dot = <Dot tone="red" />
    text = <span className="text-[#d03b3b] dark:text-red-400">Koppeling werkt niet: {wordpress.problem}</span>
    action = "Controleer in Instellingen"
  } else if (!wordpress.connected) {
    dot = <HollowDot />
    text = "Niet gekoppeld — doorvoeren gaat zelf in WordPress"
    action = "Koppel WordPress"
  } else {
    const full = wordpress.rank_math && wordpress.elementor_v4 === true
    dot = <Dot tone={full ? "green" : "amber"} />
    const scope = wordpressScope(wordpress)
    text = (
      <>
        {wordpressFacts(wordpress)}
        {scope && <span className="text-muted-foreground"> — {scope}</span>}
      </>
    )
  }
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t bg-[#f9fafb] px-5 py-2.5 text-[13px] dark:bg-muted/40">
      <span className="font-medium text-muted-foreground">WordPress</span>
      <span className="inline-flex min-w-0 flex-1 items-center gap-2">
        {dot}
        <span className="min-w-0">{text}</span>
      </span>
      <Link href={WORDPRESS_SETTINGS_HREF} className="inline-flex items-center gap-1 font-medium hover:underline">
        {action} <ArrowRight className="size-3.5" aria-hidden="true" />
      </Link>
    </div>
  )
}
