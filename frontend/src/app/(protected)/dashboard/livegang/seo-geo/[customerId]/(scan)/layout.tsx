import { ExternalLink } from "lucide-react"

import { ProfielHeader } from "@/components/klanten/profiel/ProfielPagina"
import { LaunchScanWorkspace } from "@/components/livegang/LaunchScanWorkspace"
import { ScanSettingsDialog } from "@/components/livegang/scan/ScanSettingsDialog"
import { customerHref } from "@/lib/active-customer"
import { fetchCustomerDetail } from "@/lib/customer-api"

type SeoGeoScanLayoutProps = {
  children: React.ReactNode
  params: Promise<{ customerId: string }>
}

/**
 * Kop van de SEO/GEO-scan van een klant rond de subpagina's (fases, Monitor, Aanpassingen); de fasebalk
 * eronder komt uit `LaunchScanWorkspace`. In een route group, zodat de printpagina van de checklist erbuiten valt.
 */
export default async function SeoGeoScanLayout({ children, params }: SeoGeoScanLayoutProps) {
  const { customerId } = await params
  const customer = await fetchCustomerDetail(customerId)

  return (
    <LaunchScanWorkspace
      customerId={customer.id}
      customerName={customer.name}
      header={
        <ProfielHeader
          crumbs={[
            { label: "Klanten", href: "/dashboard/klanten" },
            { label: customer.name, href: customerHref("home", customer.id) },
            { label: "SEO/GEO-scan" },
          ]}
          title="SEO/GEO-scan"
          subtitle={
            <a
              href={customer.base_url}
              target="_blank"
              rel="noreferrer noopener"
              className="inline-flex items-center gap-1 underline-offset-4 hover:text-foreground hover:underline"
            >
              {customer.domain}
              <ExternalLink className="size-3.5" aria-hidden="true" />
              <span className="sr-only">(opent in een nieuw tabblad)</span>
            </a>
          }
          actions={<ScanSettingsDialog customerId={customer.id} />}
        />
      }
    >
      {children}
    </LaunchScanWorkspace>
  )
}
