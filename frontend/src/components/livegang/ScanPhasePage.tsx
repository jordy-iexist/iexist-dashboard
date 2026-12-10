"use client"

import { Lock } from "lucide-react"
import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { useEffect } from "react"

import { Button } from "@/components/ui/button"
import { ChangesWorkspace } from "@/components/livegang/ChangesWorkspace"
import { ContentWorkspace } from "@/components/livegang/ContentWorkspace"
import { GeoWorkspace } from "@/components/livegang/GeoWorkspace"
import { phaseLockReason, useScanPhases } from "@/components/livegang/LaunchScanWorkspace"
import { MonitorWorkspace } from "@/components/livegang/MonitorWorkspace"
import { NulmetingWorkspace } from "@/components/livegang/NulmetingWorkspace"
import { QuarterlyWorkspace } from "@/components/livegang/QuarterlyWorkspace"
import { PanelRow } from "@/components/livegang/shared"
import { Card } from "@/components/livegang/scan/ui"
import {
  SEO_GEO_SECTIONS,
  seoGeoSectionHref,
  seoGeoSlugForPhase,
  type SeoGeoPhase,
  type SeoGeoSlug,
} from "@/lib/seo-geo-sections"

/** Inhoud van één subpagina van de SEO/GEO-scan; de kop staat in de layout. */
export function ScanPhasePage({ slug }: { slug: SeoGeoSlug }) {
  const { customerId, done, outdated, refreshPhases } = useScanPhases()
  const phase = SEO_GEO_SECTIONS.find((section) => section.slug === slug)?.phase ?? null

  // Vorige fase nog niet afgerond: uitleggen waarom, niet stil doorsturen.
  const lockReason = phase === null ? undefined : phaseLockReason(phase, done)
  if (phase !== null && lockReason) {
    const previous = seoGeoSlugForPhase((phase - 1) as SeoGeoPhase)
    const previousTitle = SEO_GEO_SECTIONS.find((section) => section.slug === previous)?.barTitle
    // Fase 2: de punten van de checklist zijn al te bekijken en af te vinken, ook zonder nulmeting.
    const geoChecklist = slug === "geo-checklist"
    const lockCard = (
      <Card className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <div className="min-w-0 flex-1 space-y-0.5">
          <h2 className="flex items-center gap-2 text-[15px] font-semibold">
            <Lock className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
            {geoChecklist ? "Deze fase is nog op slot" : `Fase ${phase} zit nog op slot`}
          </h2>
          <p className="text-[13px] text-muted-foreground">
            {lockReason}
            {geoChecklist && " De punten van de checklist kun je al wel bekijken."}
          </p>
        </div>
        <Button variant="outline" asChild>
          <Link href={seoGeoSectionHref(customerId, previous)}>
            Naar fase {phase - 1}: {previousTitle}
          </Link>
        </Button>
      </Card>
    )
    if (!geoChecklist) return lockCard
    return (
      <div className="space-y-5">
        {lockCard}
        <GeoWorkspace customerId={customerId} onChange={refreshPhases} locked />
      </div>
    )
  }

  // Fase 3 bouwt op de nulmeting: melden als er sindsdien een nieuwere nulmeting is. Fase 2 toont dat zelf in
  // de scanregel (met "Nu opnieuw scannen").
  const outdatedNotice = phase !== null && outdated[phase] && (
    <PanelRow tone="warning">Deze fase is gebaseerd op een oudere nulmeting. Scan opnieuw om bij te werken.</PanelRow>
  )

  switch (slug) {
    case "nulmeting":
      return <NulmetingWorkspace customerId={customerId} onChange={refreshPhases} />
    case "geo-checklist":
      return <GeoWorkspace customerId={customerId} onChange={refreshPhases} />
    case "content":
      return (
        <>
          {outdatedNotice}
          <ContentWorkspace customerId={customerId} onChange={refreshPhases} />
        </>
      )
    case "kwartaal":
      return <QuarterlyWorkspace customerId={customerId} onChange={refreshPhases} />
    case "monitor":
      return <MonitorWorkspace customerId={customerId} />
    case "aanpassingen":
      return <ChangesWorkspace customerId={customerId} />
  }
}

/**
 * Adres van de klant zonder onderdeel: door naar de verste gestarte fase, met behoud van de
 * query-string (behalve een onbekende `fase`; bekende waarden stuurt de server al door).
 */
export function ScanIndexRedirect() {
  const { customerId, furthest } = useScanPhases()
  const router = useRouter()
  const searchParams = useSearchParams()

  useEffect(() => {
    const query = new URLSearchParams(searchParams.toString())
    query.delete("fase")
    const search = query.toString()
    router.replace(`${seoGeoSectionHref(customerId, furthest)}${search ? `?${search}` : ""}`)
  }, [customerId, furthest, router, searchParams])

  return null
}
