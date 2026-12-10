// Rekenwerk van het schema in fase 2 (tab Schema, tegel "Schema op orde", kaart "Schema per paginatype" en
// het aantal achter de tab). Geen React; de pagina's komen uit de nulmeting waar de GEO-scan op bouwt.

import { EXPECTED_SCHEMA, PAGE_TYPE_LABELS, type LaunchScanPage } from "@/lib/launch-checklist"

/** Types die bij een pagina horen maar niets zeggen over het verwachte schema; niet tonen bij "Aanwezig". */
const NOISE_TYPES = new Set([
  "ListItem",
  "ImageObject",
  "EntryPoint",
  "SearchAction",
  "ReadAction",
  "WebPage",
  "PropertyValue",
  "GeoCoordinates",
  "Country",
  "Place",
  "PostalAddress",
  "ContactPoint",
  "Language",
])

/** Leesbare naam van een verwacht type ("BlogPosting|Article" wordt "BlogPosting / Article"). */
export function schemaTypeLabel(type: string): string {
  return type.replace("|", " / ")
}

/** Staat (één van de varianten van) het verwachte type op de pagina? */
export function hasSchema(page: LaunchScanPage, expected: string): boolean {
  const types = page.schema_all ?? []
  return expected.split("|").some((t) => types.includes(t))
}

/** Verwachte types voor het paginatype van de pagina ([] = geen vaste verwachting, bijv. "Overig"). */
export function expectedTypes(page: Pick<LaunchScanPage, "page_type">): string[] {
  return EXPECTED_SCHEMA[page.page_type ?? "overig"] ?? []
}

/** Verwachte types die op de pagina ontbreken. */
export function missingTypes(page: LaunchScanPage): string[] {
  return expectedTypes(page).filter((t) => !hasSchema(page, t))
}

/** Telt mee voor "schema op orde": indexeerbaar en met een verwacht schema voor het paginatype. */
export function hasExpectation(page: LaunchScanPage): boolean {
  return !!page.indexable && expectedTypes(page).length > 0
}

/** Indexeerbare pagina met een verwachting waar minstens één verwacht type ontbreekt. */
export function isMissingSchema(page: LaunchScanPage): boolean {
  return hasExpectation(page) && missingTypes(page).length > 0
}

/** Schema-types op de pagina die iets zeggen (zonder hulptypes als ListItem of WebPage). */
export function presentTypes(page: LaunchScanPage): string[] {
  return (page.schema_all ?? []).filter((t) => !NOISE_TYPES.has(t))
}

/** Eigen keuze van schema-types voor een pagina; null = automatisch (of een oude backend zonder het veld). */
export function targetTypesOf(page: LaunchScanPage): string[] | null {
  return page.schema_target_types?.length ? page.schema_target_types : null
}

/** Wat er voor de pagina gemaakt wordt: de eigen keuze, anders de ontbrekende verwachte types. */
export function typesToMake(page: LaunchScanPage): { types: string[]; own: boolean } {
  const own = targetTypesOf(page)
  if (own) return { types: own, own: true }
  return { types: missingTypes(page).map(schemaTypeLabel), own: false }
}

/** "A", "A en B", "A, B en C". */
export function joinTypes(types: string[]): string {
  if (types.length <= 1) return types[0] ?? ""
  return `${types.slice(0, -1).join(", ")} en ${types[types.length - 1]}`
}

export type SchemaStand =
  | "placed"
  | "approved"
  | "rejected"
  | "waiting"
  | "todo"
  | "ok"
  | "none"

export const SCHEMA_STAND_LABELS: Record<SchemaStand, string> = {
  placed: "Geplaatst",
  approved: "Goedgekeurd, nog plaatsen",
  rejected: "Afgekeurd",
  waiting: "Wacht op akkoord",
  todo: "Nog niet gemaakt",
  ok: "In orde",
  none: "–",
}

/** Stand van het schemavoorstel van een pagina, voor de kolom "Stand". */
export function schemaStand(page: LaunchScanPage): SchemaStand {
  if (!page.indexable) return "none"
  if (page.schema_placed_at) return "placed"
  if (page.schema_suggestion_at) {
    if (page.schema_review_status === "approved") return "approved"
    if (page.schema_review_status === "rejected") return "rejected"
    return "waiting"
  }
  if (targetTypesOf(page) || missingTypes(page).length > 0) return "todo"
  return expectedTypes(page).length > 0 ? "ok" : "none"
}

export type SchemaMatrixRow = { type: string; label: string; pages: LaunchScanPage[] }

/** Indexeerbare pagina's per paginatype (in de volgorde van PAGE_TYPE_LABELS), alleen types met pagina's. */
export function schemaMatrix(pages: LaunchScanPage[]): SchemaMatrixRow[] {
  const indexable = pages.filter((p) => p.indexable)
  const rows: SchemaMatrixRow[] = []
  for (const [type, label] of Object.entries(PAGE_TYPE_LABELS)) {
    const list = indexable.filter((p) => (p.page_type ?? "overig") === type)
    if (list.length) rows.push({ type, label, pages: list })
  }
  return rows
}

/** Kolommen van de matrix: alle verwachte types van de paginatypes in de matrix, in volgorde van voorkomen. */
export function schemaColumns(rows: SchemaMatrixRow[]): string[] {
  const set = new Set<string>()
  for (const row of rows) for (const t of EXPECTED_SCHEMA[row.type] ?? []) set.add(t)
  return [...set]
}

export type SchemaSummary = {
  /** Indexeerbare pagina's met een verwacht schema. */
  expected: number
  /** Daarvan met alle verwachte types. */
  ok: number
  /** Daarvan met minstens één ontbrekend type (het getal achter de tab Schema). */
  missing: number
}

export function schemaSummary(pages: LaunchScanPage[]): SchemaSummary {
  let expected = 0
  let ok = 0
  for (const page of pages) {
    if (!hasExpectation(page)) continue
    expected += 1
    if (missingTypes(page).length === 0) ok += 1
  }
  return { expected, ok, missing: expected - ok }
}

export type SchemaCoverageRow = {
  key: string
  label: string
  /** Verwacht type (sleutel uit EXPECTED_SCHEMA), voor het filter op de tab Schema. */
  schemaType: string
  /** Paginatype; null = samengenomen over alle paginatypes (BreadcrumbList). */
  pageType: string | null
  have: number
  total: number
}

const BREADCRUMB = "BreadcrumbList"

/**
 * Regels voor de kaart "Schema per paginatype": per paginatype het hoofdtype ("Dienstpagina's · Service"),
 * en BreadcrumbList één keer samen over alle subpagina's.
 */
export function schemaCoverage(pages: LaunchScanPage[]): SchemaCoverageRow[] {
  const rows: SchemaCoverageRow[] = []
  let crumbHave = 0
  let crumbTotal = 0
  for (const row of schemaMatrix(pages)) {
    for (const type of EXPECTED_SCHEMA[row.type] ?? []) {
      const have = row.pages.filter((p) => hasSchema(p, type)).length
      if (type === BREADCRUMB) {
        crumbHave += have
        crumbTotal += row.pages.length
        continue
      }
      rows.push({
        key: `${row.type}:${type}`,
        label: `${row.label} · ${schemaTypeLabel(type)}`,
        schemaType: type,
        pageType: row.type,
        have,
        total: row.pages.length,
      })
    }
  }
  if (crumbTotal > 0) {
    rows.push({
      key: `*:${BREADCRUMB}`,
      label: `Subpagina's · ${BREADCRUMB}`,
      schemaType: BREADCRUMB,
      pageType: null,
      have: crumbHave,
      total: crumbTotal,
    })
  }
  return rows
}
