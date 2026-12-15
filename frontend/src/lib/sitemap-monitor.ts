import { apiFetch, type ScanStatus } from "@/lib/launch-checklist"

// --- sitemap-monitor (phase = 6) -------------------------------------------

export type SitemapChangeKind = "new" | "changed" | "removed"

export type SitemapChange = {
  kind: SitemapChangeKind
  url: string
  lastmod: string | null
  detected_at: string
}

/**
 * Uitkomst van één controle in het logboek:
 * - baseline: eerste controle, uitgangssituatie vastgelegd (niets gescand);
 * - unchanged: geen nieuwe, gewijzigde of verwijderde pagina's;
 * - changes: wijzigingen verwerkt (gescand en/of punten van verwijderde pagina's afgesloten);
 * - skipped: overgeslagen omdat er een andere scan voor de klant liep;
 * - error: sitemap leeg, onbereikbaar of niet opgehaald (vorige stand bewaard);
 * - stopped / failed: monitor-scan gestopt of mislukt.
 */
export type SitemapRunKind = "baseline" | "unchanged" | "changes" | "skipped" | "error" | "stopped" | "failed"

/** Eén regel in het logboek van controles. */
export type SitemapRunLogItem = {
  at: string
  kind: SitemapRunKind
  /** Nieuwe, gewijzigde en verwijderde pagina's die deze controle verwerkte. */
  new: number
  changed: number
  removed: number
  /** Pagina's die echt gescand zijn. */
  scanned: number
  /** Nieuwe open punten op de gescande pagina's. */
  issues_found: number
  /** Open punten afgesloten omdat hun pagina uit de sitemap verdween. */
  resolved: number
  /** Melding bij skipped / error / stopped / failed, of een sitemapprobleem bij een geslaagde controle. */
  error: string | null
}

export type SitemapMonitorStatus = {
  customer_id: string
  /** Schakelaar per klant voor de dagelijkse controle. */
  enabled: boolean
  /** Globale noodrem (SITEMAP_MONITOR_ENABLED); uit = geen dagelijkse controle voor wie dan ook. */
  global_enabled: boolean
  /** Voltooide nulmeting (fase 1) aanwezig; zonder die wordt de klant overgeslagen. */
  has_nulmeting: boolean
  /** De doorlopende monitor-scan; null tot de eerste run met nieuwe of gewijzigde pagina's. */
  scan_id: string | null
  scan_status: ScanStatus | null
  /** Alleen true zolang de monitor-scan echt pagina's verwerkt. */
  running: boolean
  checked_at: string | null
  changed_at: string | null
  last_error: string | null
  /** Aantal URL's in de laatst bekende sitemap-stand; 0 = nog geen uitgangssituatie. */
  total_urls: number
  has_lastmod: boolean
  /** Nieuwste eerst, hooguit 300. */
  recent_changes: SitemapChange[]
  open_issues: number
  // Onderstaande velden ontbreken bij een oudere backend; de schermen vallen dan terug op wat er wel is.
  /** Logboek van controles, nieuwste eerst, hooguit 60. */
  runs?: SitemapRunLogItem[]
  /** Uur (Europe/Amsterdam) van de dagelijkse controle. */
  check_hour?: number
  /** Plafond aan pagina's per controle; de rest komt de dag erna. */
  max_pages_per_run?: number
  /** Moment van de nulmeting die als uitgangspunt dient. */
  nulmeting_at?: string | null
  /** Voortgang van een lopende controle: verwerkte pagina's van `target_urls`. */
  processed_urls?: number
  target_urls?: number
}

export const SITEMAP_CHANGE_LABELS: Record<SitemapChangeKind, string> = {
  new: "Nieuw",
  changed: "Gewijzigd",
  removed: "Verwijderd",
}

function monitorPath(customerId: string) {
  return `/customers/${encodeURIComponent(customerId)}/sitemap-monitor`
}

export function fetchSitemapMonitor(customerId: string) {
  return apiFetch<SitemapMonitorStatus>(monitorPath(customerId))
}

export function updateSitemapMonitor(customerId: string, enabled: boolean) {
  return apiFetch<SitemapMonitorStatus>(monitorPath(customerId), {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ enabled }),
  })
}

/** Zet één controle in de wachtrij. Geeft de stand van vóór de run terug. */
export function runSitemapMonitor(customerId: string) {
  return apiFetch<SitemapMonitorStatus>(`${monitorPath(customerId)}/run`, { method: "POST" })
}
