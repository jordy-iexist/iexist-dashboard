// Afspraken tussen de onderdelen van de vernieuwde nulmeting (fase 1). `NulmetingWorkspace` beheert de
// scan, het tabblad en de tellingen; de tabs krijgen wat ze nodig hebben via deze types.

import type { IssueGroup, IssueSeverity } from "@/lib/launch-checklist"

/** Tabs van fase 1, in de volgorde van het scherm. De sleutel staat in het adres als `?tab=`. */
export const PHASE1_TABS = [
  { key: "overview", label: "Overzicht" },
  { key: "issues", label: "Actiepunten" },
  { key: "pages", label: "Pagina's" },
  { key: "ai", label: "AI-vindbaarheid" },
  { key: "changes", label: "Wijzigingen" },
] as const

export type Phase1TabKey = (typeof PHASE1_TABS)[number]["key"]

/** Oude `?tab=`-waarden van vóór het herontwerp en waar ze nu uitkomen. */
export const LEGACY_PHASE1_TABS: Record<string, Phase1TabKey> = {
  inventory: "pages",
  vitals: "pages",
  visibility: "overview",
}

/** Weergave van de tab Pagina's. In het adres als `?weergave=`. */
export type PagesView = "algemeen" | "snelheid"

/**
 * Waar de tab Actiepunten op opent als je er vanuit een andere tab heen springt (Overzicht: "Eerst oppakken",
 * een blok, of de tegel met de ernst). Elk nieuw object (andere `nonce`) past het filter opnieuw toe.
 */
export type IssuesFocus = {
  /** Hoofdregel uit de scanlijst, bijv. "T6". */
  group?: string | null
  /** Blok uit de scanlijst, bijv. "techniek". */
  section?: string | null
  severity?: IssueSeverity | null
  /** Alleen actiepunten van deze pagina (vanuit het paneel van een pagina). */
  pageUrl?: string | null
  nonce: number
}

/** Facet-tellingen over de hele scan (uit `GET /scans/{id}/issues`), gedeeld door Overzicht en de tabnaam. */
export type IssueFacets = {
  groups: IssueGroup[]
  /** Aantal actiepunten met status open. */
  open: number
}

/** Open actiepunten van een groep per ernst; valt bij een oudere backend terug op de zwaarste ernst van de groep. */
export function openBySeverity(group: IssueGroup): Record<IssueSeverity, number> {
  const counts: Record<IssueSeverity, number> = { hoog: 0, middel: 0, laag: 0 }
  if (group.open_by_severity) {
    for (const severity of Object.keys(counts) as IssueSeverity[]) counts[severity] = group.open_by_severity[severity] ?? 0
  } else {
    counts[group.severity] = group.open
  }
  return counts
}
