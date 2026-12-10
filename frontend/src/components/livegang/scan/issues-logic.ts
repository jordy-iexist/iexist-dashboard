// Pure hulpfuncties voor de tab Actiepunten van fase 1 (Phase1IssuesTab + IssueSheet).
// Deels overgenomen uit de oude `IssuesTab.tsx` (die blijft voor fase 2, 3, 4 en Monitor).

import { DETAIL_ITEM_KEYS } from "@/components/livegang/CheckDetails"
import type { IssueGroup, IssueSeverity, IssueStatus, LaunchScanIssue } from "@/lib/launch-checklist"

export const STATUS_OPTIONS: IssueStatus[] = ["open", "doorgezet", "opgelost", "genegeerd"]
export const SEVERITY_RANK: Record<IssueSeverity, number> = { hoog: 0, middel: 1, laag: 2 }

/** Types zonder plek in de scanlijst (zoals de backend: groep "X", helemaal onderaan). */
export const OTHER_RULE = "X"
export const OTHER_LABEL = "Overig"
export const OTHER_SECTION = "overig"
export const OTHER_RANK = 1_000_000

/** Code om te tonen; "X" (Overig) en een ontbrekende code tonen we niet. */
export function shownCode(code: string | null | undefined): string | null {
  return code && code !== OTHER_RULE ? code : null
}

export function pagesLabel(count: number): string {
  return count === 1 ? "1 pagina" : `${count} pagina's`
}

export function issuesLabel(count: number): string {
  return count === 1 ? "1 actiepunt" : `${count} actiepunten`
}

/** Lijst met links/afbeeldingen van een fase-3 actiepunt, of null als we die niet als lijst tonen. */
export function issueDetailData(issue: LaunchScanIssue): unknown {
  if (!DETAIL_ITEM_KEYS.has(issue.issue_type)) return null
  const data = (issue.details as { data?: unknown } | null)?.data
  return data && typeof data === "object" ? data : null
}

/** Heeft dit actiepunt details om uit te klappen (naast `value_boost`, dat we apart tonen)? */
export function hasIssueDetails(issue: LaunchScanIssue): boolean {
  if (issueDetailData(issue) !== null) return true
  // Fase 4: de omschrijving bevat de bevindingen al; daar tonen we geen details (zoals de oude tab).
  if (issue.issue_type.startsWith("c4_")) return false
  const details = issue.details
  if (details == null) return false
  if (Array.isArray(details)) return details.length > 0
  if (typeof details === "object") return Object.keys(details).some((key) => key !== "value_boost")
  return String(details).trim() !== ""
}

/** Soort actiepunt (één `issue_type`) in de gefilterde lijst. */
export type IssueBucket = {
  issueType: string
  /** Tekst van de regel: `code_label`, of `issue_label` als twee soorten anders niet te onderscheiden zijn. */
  label: string
  code: string | null
  /** Hoofdregel ("T1") en het label daarvan. */
  rule: string
  ruleLabel: string
  section: string
  sectionLabel: string
  rank: number
  /** Zwaarste ernst van de punten in de soort. */
  severity: IssueSeverity
  issues: LaunchScanIssue[]
}

/** Hoofdregel in de lijst: kopregel met daaronder de soorten. */
export type RuleBlock = { rule: string; label: string; rank: number; buckets: IssueBucket[]; count: number }

/** Hoofdregel in de zijlijst; tellingen over de hele scan (uit `groups`). */
export type SidebarRule = { rule: string; label: string; rank: number; open: number; count: number }

/** Blok uit de scanlijst (Techniek, On-page, …) in de zijlijst. */
export type SidebarSection = { section: string; label: string; open: number; rules: SidebarRule[] }

export function groupRule(group: IssueGroup): string {
  return group.group || OTHER_RULE
}

export function groupSection(group: IssueGroup): string {
  return group.section || OTHER_SECTION
}

/** Zijlijst: per blok de hoofdregels, in de volgorde van de scanlijst. */
export function buildSidebar(groups: IssueGroup[]): SidebarSection[] {
  const sorted = [...groups].sort((a, b) => (a.rank ?? OTHER_RANK) - (b.rank ?? OTHER_RANK))
  const sections = new Map<string, SidebarSection>()
  for (const group of sorted) {
    const sectionKey = groupSection(group)
    let section = sections.get(sectionKey)
    if (!section) {
      section = { section: sectionKey, label: group.section_label || OTHER_LABEL, open: 0, rules: [] }
      sections.set(sectionKey, section)
    }
    const ruleKey = groupRule(group)
    let rule = section.rules.find((r) => r.rule === ruleKey)
    if (!rule) {
      rule = { rule: ruleKey, label: group.group_label || OTHER_LABEL, rank: group.rank ?? OTHER_RANK, open: 0, count: 0 }
      section.rules.push(rule)
    }
    rule.open += group.open
    rule.count += group.count
    section.open += group.open
  }
  return [...sections.values()]
}

/** Zoekt in code, tekst van de controle, label, titel en URL (hoofdletterongevoelig). */
export function matchesSearch(issue: LaunchScanIssue, info: IssueGroup | undefined, term: string): boolean {
  const needle = term.trim().toLowerCase()
  if (!needle) return true
  const haystack = [
    issue.code ?? info?.code,
    issue.code_label ?? info?.code_label,
    issue.issue_label ?? info?.label,
    issue.title,
    issue.url,
  ]
  return haystack.some((value) => value != null && value.toLowerCase().includes(needle))
}

/**
 * Actiepunten per soort, gegroepeerd per hoofdregel. Hoofdregels in de volgorde van de scanlijst; binnen
 * een hoofdregel de zwaarste ernst eerst, dan de meeste punten, dan de scanlijst (zoals het ontwerp).
 */
export function buildRuleBlocks(issues: LaunchScanIssue[], groupInfo: Map<string, IssueGroup>): RuleBlock[] {
  const map = new Map<string, IssueBucket>()
  for (const issue of issues) {
    let bucket = map.get(issue.issue_type)
    if (!bucket) {
      const info = groupInfo.get(issue.issue_type)
      bucket = {
        issueType: issue.issue_type,
        label: issue.code_label ?? info?.code_label ?? issue.issue_label ?? info?.label ?? issue.issue_type,
        code: issue.code ?? info?.code ?? null,
        rule: issue.issue_group || info?.group || OTHER_RULE,
        ruleLabel: issue.issue_group_label || info?.group_label || OTHER_LABEL,
        section: issue.section || info?.section || OTHER_SECTION,
        sectionLabel: issue.section_label || info?.section_label || OTHER_LABEL,
        rank: info?.rank ?? OTHER_RANK,
        severity: issue.severity,
        issues: [],
      }
      map.set(issue.issue_type, bucket)
    }
    bucket.issues.push(issue)
    if (SEVERITY_RANK[issue.severity] < SEVERITY_RANK[bucket.severity]) bucket.severity = issue.severity
  }

  // Meerdere types kunnen dezelfde code en tekst hebben: dan het eigen label, zodat ze te onderscheiden zijn.
  const buckets = [...map.values()]
  const seen = new Map<string, number>()
  for (const bucket of buckets) {
    const key = `${bucket.code ?? ""}|${bucket.label}`
    seen.set(key, (seen.get(key) ?? 0) + 1)
  }
  for (const bucket of buckets) {
    if ((seen.get(`${bucket.code ?? ""}|${bucket.label}`) ?? 0) < 2) continue
    const own = bucket.issues[0].issue_label ?? groupInfo.get(bucket.issueType)?.label
    if (own) bucket.label = own
  }

  const blocks = new Map<string, RuleBlock>()
  for (const bucket of buckets) {
    let block = blocks.get(bucket.rule)
    if (!block) {
      block = { rule: bucket.rule, label: bucket.ruleLabel, rank: bucket.rank, buckets: [], count: 0 }
      blocks.set(bucket.rule, block)
    }
    block.buckets.push(bucket)
    block.count += bucket.issues.length
    block.rank = Math.min(block.rank, bucket.rank)
  }
  const sorted = [...blocks.values()].sort((a, b) => a.rank - b.rank)
  for (const block of sorted) {
    block.buckets.sort(
      (a, b) =>
        SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity] ||
        b.issues.length - a.issues.length ||
        a.rank - b.rank
    )
  }
  return sorted
}

/** Eén sitebreed punt (zonder URL). */
export function isSitewide(bucket: IssueBucket): boolean {
  return bucket.issues.length === 1 && !bucket.issues[0].url
}

/** "5 pagina's", "Sitebreed" of (zonder URL's) "3 punten". */
export function bucketExtent(bucket: IssueBucket): string {
  if (isSitewide(bucket)) return "Sitebreed"
  if (bucket.issues.every((i) => !i.url)) return `${bucket.issues.length} punten`
  return pagesLabel(bucket.issues.length)
}

/** Gezamenlijke status van een reeks punten, of null als ze verschillen. */
export function commonStatus(issues: LaunchScanIssue[]): IssueStatus | null {
  if (!issues.length) return null
  const first = issues[0].status
  return issues.every((i) => i.status === first) ? first : null
}

/** Punten die nog niet in Monday staan (al doorgezette slaat de backend toch over). */
export function unpushedIds(issues: LaunchScanIssue[]): string[] {
  return issues.filter((i) => !i.external_item_id).map((i) => i.id)
}

/** "/diensten/seo" voor in een lijst; valt terug op de volledige URL. */
export function displayPath(url: string): string {
  try {
    const parsed = new URL(url)
    return `${parsed.pathname}${parsed.search}` || url
  } catch {
    return url
  }
}

export function formatDate(value: string | null | undefined): string | null {
  if (!value) return null
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return null
  return new Intl.DateTimeFormat("nl-NL", { day: "numeric", month: "short", year: "numeric" }).format(date)
}
