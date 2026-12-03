/**
 * Clusters (zoekwoordclusters & kannibalisatie) per klant: types, labels en de API-aanroepen.
 * Alles loopt via de proxy onder `/api/keywords`.
 *
 * De types volgen het contract met `backend/app/features/keywords/cluster_schemas.py` één-op-één
 * (zelfde veldnamen, snake_case). Tijdstippen ISO met tijdzone.
 */

import { customerHref } from "@/lib/active-customer"
import { newAnalysisHref } from "@/lib/competitor-analysis"

// --- Statussen ------------------------------------------------------------------------------

/** `none` = nog nooit gedraaid. */
export type ClustersStatus = "none" | "pending" | "running" | "completed" | "failed"

export const ACTIVE_CLUSTERS_STATUSES: readonly ClustersStatus[] = ["pending", "running"]

/** Stand van de Search Console-koppeling bij de laatste run; null = nog geen voltooide run. */
export type ClustersGscState = "ok" | "no_property" | "not_configured" | "error"

export type ClusterKeywordStatus = "ok" | "wrong_page" | "cannibalization" | "no_ranking"

export type ClusterIssueType = "cannibalization" | "wrong_page"

// --- Antwoord -------------------------------------------------------------------------------

/** Eén volle week (ma–zo); oud → nieuw. */
export type ClustersWeek = {
  /** "2026-W40". */
  key: string
  /** "wk 40". */
  label: string
  /** Maandag, "2026-09-28". */
  start: string
}

export type ClustersSummary = {
  keyword_count: number
  /** Gevolgd in ProRankTracker; de rest komt uit Search Console. */
  tracked_count: number
  /** Zonder het restcluster "Overig". */
  cluster_count: number
  /** Doelpagina's over alle clusters. */
  page_count: number
  /** Alleen open problemen. */
  cannibalization_count: number
  /** Alleen open problemen. */
  wrong_page_count: number
  /** Altijd leeg (bleef staan voor het contract). */
  skipped_keywords: string[]
}

export type ClusterKeyword = {
  keyword: string
  keyword_key: string
  /** Zoekvolume per maand (ProRankTracker). */
  volume: number | null
  /** Vertoningen in Search Console over de laatste 90 dagen. */
  impressions: number | null
  clicks: number | null
  /** null = geen ranking. */
  position: number | null
  ranking_url: string | null
  /** Pagina die op dit zoekwoord zou moeten ranken; null = nog geen geschikte pagina. */
  target_page: string | null
  /** Gevolgd in ProRankTracker. */
  tracked: boolean
  /** Opgeloste problemen tellen niet mee. */
  status: ClusterKeywordStatus
  /** Alleen bij `cannibalization`. */
  competing: { positions: (number | null)[]; urls: string[] } | null
  /** Sleutel van het open probleem van dit zoekwoord. */
  issue_key: string | null
}

export type Cluster = {
  /** Stabiel: slug van de naam; restcluster "overig". */
  id: string
  name: string
  is_rest: boolean
  /** Eerste van `pages`; null = nog geen doelpagina (badge "nieuwe pagina"). */
  target_url: string | null
  /** Doelpagina's in het cluster, meeste zoekwoorden eerst. */
  pages: string[]
  keyword_count: number
  volume_total: number
  /** Vertoningen in Search Console (90 dagen). */
  impressions_total: number
  avg_position: number | null
  /** 0–100; open problemen tellen mee. */
  score: number
  open_issue_count: number
  /** Volume, daarna vertoningen aflopend. */
  keywords: ClusterKeyword[]
}

export type ClusterIssueWeek = {
  week_key: string
  label: string
  /** Bovenste pagina van die week; null = geen gegevens. */
  url: string | null
  position: number | null
  impressions: number | null
}

export type ClusterIssue = {
  /** 16 hex, URL-veilig. */
  key: string
  type: ClusterIssueType
  cluster_id: string
  keyword: string
  title: string
  explanation: string
  /** null als Claude niet beschikbaar was. */
  advice: string | null
  /** wrong_page: [rankende URL, doelpagina]. */
  urls: string[]
  /** Alleen bij kannibalisatie (volgorde = `weeks` van het overzicht), anders leeg. */
  weeks: ClusterIssueWeek[]
  resolved: boolean
  /** Id van de kaart op de Werkvoorraad als "Maak taak" gebruikt is. */
  task_id: string | null
}

export type ClustersOverview = {
  status: ClustersStatus
  error_message: string | null
  started_at: string | null
  completed_at: string | null
  /** Niet meer gebruikt (altijd 0). */
  ahrefs_units: number | null
  /** Niet meer gebruikt (altijd 0). */
  max_units: number
  gsc_state: ClustersGscState | null
  /** Nederlandse uitleg bij `gsc_state !== "ok"`. */
  gsc_message: string | null
  /** Leeg als `gsc_state !== "ok"`. */
  weeks: ClustersWeek[]
  summary: ClustersSummary
  clusters: Cluster[]
  /** Open én opgeloste problemen; het scherm toont alleen `resolved === false`. */
  issues: ClusterIssue[]
}

// --- Labels en kleuren ----------------------------------------------------------------------

export const KEYWORD_STATUS_LABELS: Record<ClusterKeywordStatus, string> = {
  ok: "OK",
  wrong_page: "Verkeerde pagina",
  cannibalization: "Kannibalisatie",
  no_ranking: "Geen ranking",
}

export const ISSUE_TYPE_LABELS: Record<ClusterIssueType, string> = {
  cannibalization: "Kannibalisatie",
  wrong_page: "Verkeerde pagina",
}

/** Badgekleuren uit het ontwerp (OK groen, Verkeerde pagina oranje, Kannibalisatie rood, Geen ranking grijs). */
export const KEYWORD_STATUS_CLASSES: Record<ClusterKeywordStatus, string> = {
  ok: "bg-[#ecfdf3] text-[#027a48] dark:bg-green-900/30 dark:text-green-300",
  wrong_page: "bg-[#fffaeb] text-[#b54708] dark:bg-amber-900/30 dark:text-amber-300",
  cannibalization: "bg-[#fef3f2] text-[#b42318] dark:bg-red-900/30 dark:text-red-300",
  no_ranking: "bg-[#f2f4f7] text-[#344054] dark:bg-muted dark:text-muted-foreground",
}

// --- Hulpfuncties ---------------------------------------------------------------------------

export function isClustersActive(status: ClustersStatus) {
  return ACTIVE_CLUSTERS_STATUSES.includes(status)
}

/** Adres van het Clusters-scherm van een klant. */
export function clustersHref(customerId: string) {
  return customerHref("clusters", customerId)
}

/** Maximaal aantal zoekwoorden dat de wizard van een nieuwe analyse aanneemt. */
export const ANALYSIS_MAX_KEYWORDS = 10

/** Wizard "Nieuwe analyse" met de zoekwoorden van het cluster (hoogste volume, dan vertoningen eerst; max 10). */
export function analyseClusterHref(customerId: string, cluster: Cluster) {
  const keywords = [...cluster.keywords]
    .sort((a, b) => (b.volume ?? -1) - (a.volume ?? -1) || (b.impressions ?? -1) - (a.impressions ?? -1))
    .slice(0, ANALYSIS_MAX_KEYWORDS)
    .map((keyword) => keyword.keyword)
  return newAnalysisHref(customerId, keywords)
}

/** Alleen het pad van een URL: "https://www.iexist.nl/seo/" → "/seo"; de homepage → "/". */
export function urlPath(url: string | null | undefined) {
  if (!url) return null
  try {
    const parsed = new URL(url)
    const path = parsed.pathname.replace(/\/+$/, "")
    return `${path || "/"}${parsed.search}`
  } catch {
    const rest = url.replace(/^https?:\/\/[^/]+/, "").replace(/\/+$/, "")
    return rest || "/"
  }
}

/** Nederlandse notatie met één decimaal: 10.2 → "10,2". */
export function formatPosition(value: number | null | undefined) {
  if (value == null) return "–"
  return value.toLocaleString("nl-NL", { minimumFractionDigits: 1, maximumFractionDigits: 1 })
}

// --- API ------------------------------------------------------------------------------------

const API_BASE = "/api/keywords"

export class ClustersError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
    this.name = "ClustersError"
  }
}

async function overviewFetch(path: string, init?: RequestInit): Promise<ClustersOverview> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, { cache: "no-store", ...init })
  } catch {
    throw new ClustersError("Geen verbinding met de server.", 0)
  }
  const payload = (await response.json().catch(() => null)) as
    | (ClustersOverview & { error?: string; detail?: unknown })
    | null
  if (!response.ok) {
    // De proxy zet de `detail` van de backend om naar `error`.
    const message = payload?.error?.trim() || (typeof payload?.detail === "string" ? payload.detail.trim() : "")
    throw new ClustersError(message || "Er ging iets mis.", response.status)
  }
  if (!payload) {
    throw new ClustersError("Onverwacht antwoord van de server.", response.status)
  }
  return payload
}

const clustersPath = (customerId: string) => `/customers/${encodeURIComponent(customerId)}/clusters`
const issuePath = (customerId: string, issueKey: string) =>
  `${clustersPath(customerId)}/issues/${encodeURIComponent(issueKey)}`

/** De clusters; nog nooit gedraaid = `status: "none"` met lege lijsten. */
export function fetchClusters(customerId: string) {
  return overviewFetch(clustersPath(customerId))
}

/** Start een run. 409 als er al een loopt, 503 als de taak niet in de wachtrij kan. */
export function startClusters(customerId: string) {
  return overviewFetch(`${clustersPath(customerId)}/start`, { method: "POST" })
}

/** Markeert een probleem als opgelost; het overzicht komt terug zonder dat probleem in de tellingen. */
export function resolveClusterIssue(customerId: string, issueKey: string) {
  return overviewFetch(`${issuePath(customerId, issueKey)}/resolve`, { method: "POST" })
}

/** Maakt een taak op de Werkvoorraad (of geeft de bestaande terug); `task_id` is daarna gevuld. */
export function createClusterIssueTask(customerId: string, issueKey: string) {
  return overviewFetch(`${issuePath(customerId, issueKey)}/task`, { method: "POST" })
}
