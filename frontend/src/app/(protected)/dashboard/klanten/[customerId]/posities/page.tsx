import { PositiesView } from "@/components/klanten/posities/PositiesView"
import { fetchCustomerDetail } from "@/lib/customer-api"
import { TAB_PARAM, parsePositionsTab } from "@/lib/positions"
import type { PageSearchParams } from "@/lib/search-params"

export const metadata = {
  title: "Posities",
}

type PositiesPageProps = {
  params: Promise<{ customerId: string }>
  searchParams: Promise<PageSearchParams>
}

/** Posities van één klant (Gevolgd en Voorstellen); de view haalt de gegevens zelf op. */
export default async function PositiesPage({ params, searchParams }: PositiesPageProps) {
  const [{ customerId }, query] = await Promise.all([params, searchParams])
  const customer = await fetchCustomerDetail(customerId)

  return (
    <PositiesView
      // Bij een andere klant begint de staat opnieuw.
      key={customer.id}
      customerId={customer.id}
      customerName={customer.name}
      domain={customer.domain}
      baseUrl={customer.base_url}
      initialTab={parsePositionsTab(query[TAB_PARAM])}
    />
  )
}
