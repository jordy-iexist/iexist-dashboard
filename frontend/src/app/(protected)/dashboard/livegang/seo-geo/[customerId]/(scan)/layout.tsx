import { ExternalLink } from "lucide-react"

import { LaunchScanWorkspace } from "@/components/livegang/LaunchScanWorkspace"
import { fetchCustomerDetail } from "@/lib/customer-api"

type SeoGeoScanLayoutProps = {
  children: React.ReactNode
  params: Promise<{ customerId: string }>
}

/**
 * Kop van de SEO/GEO-scan van een klant rond de subpagina's (fases, Monitor, Aanpassingen). In een route group, zodat de printpagina van de checklist erbuiten valt.
 */
export default async function SeoGeoScanLayout({ children, params }: SeoGeoScanLayoutProps) {
  const { customerId } = await params
  const customer = await fetchCustomerDetail(customerId)

  return (
    <LaunchScanWorkspace
      customerId={customer.id}
      header={
        <>
          <p className="text-[13px] text-muted-foreground">
            Vindbaarheid <span aria-hidden="true">/</span> {customer.name}
          </p>
          <h1 className="text-2xl font-bold tracking-tight break-words sm:text-[28px]">SEO/GEO-scan</h1>
          <p className="text-[13px] text-muted-foreground">
            <a
              href={customer.base_url}
              target="_blank"
              rel="noreferrer noopener"
              className="inline-flex items-center gap-1 underline-offset-4 hover:text-foreground hover:underline"
            >
              {customer.domain}
              <ExternalLink className="size-3.5" aria-hidden="true" />
            </a>
          </p>
        </>
      }
    >
      {children}
    </LaunchScanWorkspace>
  )
}
