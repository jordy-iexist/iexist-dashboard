import type { Metadata } from "next"
import { notFound } from "next/navigation"
import { unstable_noStore as noStore } from "next/cache"

import {
  ClientMonthlyReport,
  MONTHLY_CLIENT_PRINT_CSS,
} from "@/components/klanten/maandrapport/klant/ClientMonthlyReport"
import { getBackendApiUrl } from "@/lib/backend-api"
import { type ClientMonthlyReport as ClientMonthlyReportData } from "@/lib/monthly-report"

type SharePageProps = {
  params: Promise<{ token: string }>
}

const TOKEN_PATTERN = /^[A-Za-z0-9_-]{20,64}$/

export const metadata: Metadata = {
  title: "Maandrapport",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
}

/**
 * Openbare klantpagina van het maandrapport (zonder inloggen; `proxy.ts` raakt /share/* niet).
 * De backend geeft een 404 bij een onbekend token, een rapport dat niet (meer) gedeeld is of nog
 * geen tekst heeft, en legt bij de eerste opvraging vast dat de klant de pagina heeft bekeken.
 */
export default async function MonthlyReportSharePage({ params }: SharePageProps) {
  noStore()

  const { token } = await params
  if (!TOKEN_PATTERN.test(token)) {
    notFound()
  }

  let report: ClientMonthlyReportData | null = null
  try {
    const response = await fetch(`${getBackendApiUrl()}/api/monthly-report-share/${encodeURIComponent(token)}`, {
      cache: "no-store",
    })
    if (response.ok) {
      report = (await response.json().catch(() => null)) as ClientMonthlyReportData | null
    }
  } catch {
    report = null
  }

  if (!report?.month || !Array.isArray(report.tiles) || !Array.isArray(report.summary)) {
    notFound()
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <style>{MONTHLY_CLIENT_PRINT_CSS}</style>
      <ClientMonthlyReport report={report} />
    </div>
  )
}
