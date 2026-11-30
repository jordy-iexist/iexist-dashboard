import type { Metadata } from "next"
import { notFound } from "next/navigation"
import { unstable_noStore as noStore } from "next/cache"

import {
  CLIENT_PRINT_CSS,
  ClientReport,
  PrintButton,
} from "@/components/klanten/zoekwoorden/onderzoek/klantversie/ClientReport"
import { getBackendApiUrl } from "@/lib/backend-api"
import { type ClientReport as ClientReportData } from "@/lib/keyword-research-client"

type SharePageProps = {
  params: Promise<{ token: string }>
}

export const metadata: Metadata = {
  title: "Zoekwoordonderzoek",
  robots: { index: false, follow: false },
}

/**
 * Openbare klantversie van het zoekwoordonderzoek (zonder inloggen; `proxy.ts` raakt /share/*
 * niet). De backend geeft een 404 als de versie niet gedeeld of niet klaar is.
 */
export default async function ResearchSharePage({ params }: SharePageProps) {
  noStore()

  const { token } = await params

  let report: ClientReportData | null = null
  try {
    const response = await fetch(
      `${getBackendApiUrl()}/api/keywords/research-share/${encodeURIComponent(token)}`,
      { cache: "no-store" }
    )
    if (response.ok) {
      report = (await response.json().catch(() => null)) as ClientReportData | null
    }
  } catch {
    report = null
  }

  if (!report?.customer_name || !Array.isArray(report.groups)) {
    notFound()
  }

  return (
    <div className="min-h-screen bg-white text-slate-900">
      <style>{CLIENT_PRINT_CSS}</style>
      <main className="relative mx-auto w-full max-w-[928px] px-4 py-10 sm:px-6 sm:py-14 print:max-w-none print:p-0">
        <div className="absolute top-8 right-4 sm:top-12 sm:right-6 print:hidden">
          <PrintButton />
        </div>
        <ClientReport report={report} />
      </main>
    </div>
  )
}
