// Rekenwerk van de gedeelde Checklist (fase 2 GEO-checklist, fase 3 Content, fase 4 Kwartaal en Livegang).
// Geen React: de tab Checklist, het paneel en het Overzicht van fase 2 gebruiken dezelfde regels.

import type { ChecklistItem, ChecklistSection, IssueSeverity } from "@/lib/launch-checklist"

export type ChecklistKind = "auto" | "hint" | "handmatig"

/**
 * Ernst van een punt, zoals de backend (`generate_geo_issues`) hem bepaalt: alleen bij een open punt waarvan
 * de automatische controle een fout of waarschuwing gaf. Prioriteit "laag" geeft altijd laag; anders
 * fout → hoog en waarschuwing → middel.
 */
export function itemSeverity(item: ChecklistItem): IssueSeverity | null {
  if (item.effective !== "open") return null
  const status = item.auto?.status
  if (status !== "error" && status !== "warning") return null
  if (item.priority === "laag") return "laag"
  return status === "error" ? "hoog" : "middel"
}

/** Soort punt: automatisch (de scan beslist), hint (scan geeft een aanwijzing, jij bevestigt) of handmatig. */
export function itemKind(item: ChecklistItem): ChecklistKind {
  if (item.mode === "manual") return "handmatig"
  if (item.mode === "hybrid") return "hint"
  return "auto"
}

/** Open punt waar de scan een fout of waarschuwing bij gaf. */
export function isProblem(item: ChecklistItem): boolean {
  return item.effective === "open" && itemSeverity(item) !== null
}

export type ChecklistSectionStats = {
  key: string
  label: string
  done: number
  total: number
  open: number
  /** Open punten met ernst hoog. */
  hoog: number
}

export type ChecklistStats = {
  /** Volgens de sectie-telling van de backend (n.v.t. telt niet mee). */
  total: number
  done: number
  open: number
  nvt: number
  problems: { hoog: number; middel: number; laag: number; total: number }
  /** Open handmatige punten. */
  manualOpen: number
  /** Open hint-punten (half automatisch, nog te bevestigen). */
  hintOpen: number
  sections: ChecklistSectionStats[]
}

export function checklistStats(sections: ChecklistSection[]): ChecklistStats {
  const stats: ChecklistStats = {
    total: 0,
    done: 0,
    open: 0,
    nvt: 0,
    problems: { hoog: 0, middel: 0, laag: 0, total: 0 },
    manualOpen: 0,
    hintOpen: 0,
    sections: [],
  }
  for (const section of sections) {
    let open = 0
    let hoog = 0
    for (const item of section.items) {
      if (item.effective === "nvt") stats.nvt += 1
      if (item.effective !== "open") continue
      open += 1
      const kind = itemKind(item)
      if (kind === "handmatig") stats.manualOpen += 1
      if (kind === "hint") stats.hintOpen += 1
      const severity = itemSeverity(item)
      if (severity) {
        stats.problems[severity] += 1
        stats.problems.total += 1
        if (severity === "hoog") hoog += 1
      }
    }
    stats.total += section.total
    stats.done += section.done
    stats.open += open
    stats.sections.push({ key: section.key, label: section.label, done: section.done, total: section.total, open, hoog })
  }
  return stats
}

export type ChecklistGroup = {
  /** Hoofdregelcode uit de scanlijst, bijv. "S3"; null voor punten zonder hoofdregel. */
  code: string | null
  label: string | null
  items: ChecklistItem[]
}

export type ChecklistSectionGroups = {
  key: string
  label: string
  /** Hoofdregels in de volgorde van de punten; punten zonder hoofdregel staan los (code null) op hun plek. */
  groups: ChecklistGroup[]
}

/**
 * Per sectie de hoofdregels met hun punten, in de volgorde van de checklist. Punten zonder `group`
 * (bijv. Livegang) komen samen in één groep met code null.
 */
export function checklistGroups(sections: ChecklistSection[]): ChecklistSectionGroups[] {
  return sections.map((section) => {
    const groups: ChecklistGroup[] = []
    const byCode = new Map<string, ChecklistGroup>()
    let loose: ChecklistGroup | null = null
    for (const item of section.items) {
      const code = item.group ?? null
      if (!code) {
        if (!loose) {
          loose = { code: null, label: null, items: [] }
          groups.push(loose)
        }
        loose.items.push(item)
        continue
      }
      let group = byCode.get(code)
      if (!group) {
        group = { code, label: item.group_label ?? null, items: [] }
        byCode.set(code, group)
        groups.push(group)
      }
      if (!group.label && item.group_label) group.label = item.group_label
      group.items.push(item)
    }
    return { key: section.key, label: section.label, groups }
  })
}
